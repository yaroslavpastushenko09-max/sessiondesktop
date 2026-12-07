"""Завантаження вкладень: асинхронно, з прогресом, з кешем для перегляду."""
from __future__ import annotations
import asyncio, logging, os
from pathlib import Path
from config.settings import cache_dir

log = logging.getLogger(__name__)


class MediaManager:
    def __init__(self, service, settings):
        self.service, self.settings = service, settings
        self._locks: dict[tuple, asyncio.Lock] = {}
        self._thumb_sem = asyncio.Semaphore(3)
        self.thumb_dir = cache_dir() / "thumbs"
        self.thumb_dir.mkdir(parents=True, exist_ok=True)

    def thumb_path(self, chat_id, msg_id) -> Path:
        return self.thumb_dir / f"{chat_id}_{msg_id}.jpg"

    async def _message(self, chat_id, msg_id):
        ent = await self.service.input_entity(chat_id)
        msg = await self.service.call(lambda: self.service.client.get_messages(ent, ids=msg_id))
        if msg is None or not getattr(msg, "media", None):
            raise FileNotFoundError("Повідомлення або вкладення більше недоступне.")
        return msg

    async def thumbnail(self, chat_id, msg_id):
        p = self.thumb_path(chat_id, msg_id)
        if p.exists():
            return p
        async with self._thumb_sem:
            try:
                msg = await self._message(chat_id, msg_id)
                f = getattr(msg, "file", None)
                full = bool(getattr(msg, "photo", None)) or (
                    bool(getattr(msg, "sticker", None)) and (getattr(f, "mime_type", "") or "") == "image/webp")
                if full:        # фото і статичні стікери показуємо у повній якості
                    res = await self.service.call(lambda: msg.download_media(file=str(p)))
                else:           # відео, GIF, кружечки — мініатюра
                    res = await self.service.call(lambda: msg.download_media(file=str(p), thumb=-1))
                return Path(res) if res else None
            except Exception as e:
                log.info("thumb %s/%s: %s", chat_id, msg_id, type(e).__name__)
                return None

    async def download(self, chat_id, msg_id, dest_dir=None, progress=None) -> Path:
        """dest_dir=None → кеш для перегляду; інакше — папка користувача (повторне завантаження пропускається)."""
        folder = Path(dest_dir) if dest_dir else cache_dir() / "media" / f"{chat_id}_{msg_id}"
        folder.mkdir(parents=True, exist_ok=True)
        lock = self._locks.setdefault((chat_id, msg_id, str(folder)), asyncio.Lock())
        async with lock:
            if dest_dir is None:
                done = [p for p in folder.iterdir() if p.is_file() and not p.name.endswith(".part")]
                if done:
                    return done[0]
            msg = await self._message(chat_id, msg_id)
            res = await self.service.call(lambda: msg.download_media(file=str(folder) + os.sep, progress_callback=progress))
            if not res:
                raise FileNotFoundError("Telegram не віддав файл.")
            return Path(res)

    def cache_size(self) -> int:
        return sum(f.stat().st_size for f in cache_dir().rglob("*") if f.is_file())

    def clear_cache(self, keep_avatars=True):
        import shutil
        for sub in ("media", "thumbs") + (() if keep_avatars else ("avatars",)):
            shutil.rmtree(cache_dir() / sub, ignore_errors=True)
        self.thumb_dir.mkdir(parents=True, exist_ok=True)

    def enforce_limit(self):
        """Видаляє найстаріші файли кешу медіа, якщо перевищено ліміт з налаштувань."""
        limit = int(self.settings.get("cache_limit_mb", 500)) * 1024 * 1024
        files = sorted((f for sub in ("media", "thumbs") for f in (cache_dir() / sub).rglob("*") if f.is_file()),
                       key=lambda f: f.stat().st_mtime)
        total = sum(f.stat().st_size for f in files)
        for f in files:
            if total <= limit:
                break
            total -= f.stat().st_size
            f.unlink(missing_ok=True)
