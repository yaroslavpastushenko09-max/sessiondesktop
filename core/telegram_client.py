"""Обгортка над Telethon: підключення до ІСНУЮЧОЇ сесії, діалоги, аватари, профілі.

Ніколи не запускає інтерактивний вхід, відправку коду чи QR — лише connect() + is_user_authorized().
Мережеві виклики мають обмежену кількість повторів і коректну обробку FloodWait.
"""
from __future__ import annotations
import asyncio, logging
from pathlib import Path
from telethon import TelegramClient, errors, functions, types

from config.settings import cache_dir
from database.models import DialogInfo
from .util import display_name, NETWORK_ERRORS

log = logging.getLogger(__name__)


class SessionInvalid(Exception):
    """Сесія недійсна, відкликана або використовується деінде."""


class TelegramService:
    MAX_FLOOD_WAIT = 120      # довші очікування не чекаємо, а повідомляємо користувача
    RETRIES = 3

    def __init__(self, api_id: int, api_hash: str, session_path: str):
        self.session_path = str(session_path)
        # session_path обов'язково існує і має .session (перевіряє session_manager) —
        # тому Telethon не створить нову порожню сесію.
        self.client = TelegramClient(self.session_path, int(api_id), api_hash,
                                     connection_retries=3, retry_delay=2, request_retries=3,
                                     flood_sleep_threshold=30, receive_updates=False)
        self.me = None
        self.entities: dict[int, object] = {}
        self.on_status = lambda text: None
        self._avatar_sem = asyncio.Semaphore(3)
        self._avatar_dir = cache_dir() / "avatars"
        self._avatar_dir.mkdir(parents=True, exist_ok=True)

    # ---------- підключення ----------
    async def connect(self):
        try:
            await self.client.connect()
            if not await self.client.is_user_authorized():
                raise SessionInvalid("Сесія недійсна або акаунт не авторизований у цьому файлі.")
            self.me = await self.client.get_me()
            if self.me is None:
                raise SessionInvalid("Не вдалося отримати дані акаунта.")
        except errors.AuthKeyDuplicatedError:
            await self._safe_disconnect()
            raise SessionInvalid("Telegram анулював цю сесію: той самий ключ одночасно використовувався з двох "
                                 "різних місць. Закрийте інші програми, що використовують цей файл, і авторизуйтесь заново.")
        except (errors.AuthKeyUnregisteredError, errors.SessionRevokedError, errors.SessionExpiredError,
                errors.UserDeactivatedError) as e:
            await self._safe_disconnect()
            raise SessionInvalid(f"Сесію відкликано або акаунт деактивовано ({type(e).__name__}).")
        except SessionInvalid:
            await self._safe_disconnect()
            raise
        return self.me

    async def _safe_disconnect(self):
        try:
            await self.client.disconnect()
        except Exception:
            pass

    async def disconnect(self):
        """Лише закриває локальне з'єднання. Сесія на сервері НЕ завершується (log_out не викликається)."""
        await self._safe_disconnect()

    def me_info(self) -> dict:
        m = self.me
        return {"id": m.id, "name": display_name(m), "username": m.username or "", "phone": m.phone or ""}

    # ---------- безпечні виклики ----------
    async def call(self, factory):
        delay = 2
        for attempt in range(self.RETRIES + 1):
            try:
                return await factory()
            except errors.FloodWaitError as e:
                if e.seconds > self.MAX_FLOOD_WAIT or attempt == self.RETRIES:
                    raise
                self.on_status(f"Telegram просить зачекати {e.seconds} с (FloodWait)…")
                log.warning("FloodWait %s s", e.seconds)
                await asyncio.sleep(e.seconds + 1)
            except NETWORK_ERRORS as e:
                if attempt == self.RETRIES:
                    raise
                self.on_status(f"Немає з'єднання, повторна спроба {attempt + 1}/{self.RETRIES}…")
                log.warning("network error: %s", type(e).__name__)
                await asyncio.sleep(delay)
                delay *= 2
                try:
                    if not self.client.is_connected():
                        await self.client.connect()
                except Exception:
                    pass

    async def input_entity(self, chat_id: int):
        ent = self.entities.get(chat_id)
        if ent is not None:
            return ent
        return await self.call(lambda: self.client.get_input_entity(chat_id))

    async def collect(self, entity=None, stop=None, **kw) -> list:
        """Збирає повідомлення iter_messages у список (з повторами/FloodWait)."""
        async def run():
            out = []
            async for m in self.client.iter_messages(entity, **kw):
                if stop and stop(m):
                    break
                out.append(m)
            return out
        return await self.call(run)

    async def fetch_messages(self, chat_id: int, **kw) -> list:
        ent = await self.input_entity(chat_id)
        return await self.collect(entity=ent, **kw)

    # ---------- діалоги ----------
    @staticmethod
    def dialog_info(d) -> DialogInfo:
        ent = d.entity
        if d.is_user:
            kind = "bot" if getattr(ent, "bot", False) else "user"
        elif d.is_group:
            kind = "group"
        else:
            kind = "channel"
        is_self = bool(getattr(ent, "is_self", False))
        m = d.message
        from .message_manager import preview_text
        return DialogInfo(
            id=d.id, title="Збережені повідомлення" if is_self else (d.name or display_name(ent) or str(d.id)),
            username=getattr(ent, "username", None) or "", kind=kind,
            last_text=preview_text(m) if m else "",
            last_date=int(d.date.timestamp()) if d.date else 0,
            unread=d.unread_count or 0, pinned=bool(d.pinned), archived=bool(d.archived), is_self=is_self)

    async def dialogs_batched(self, batch=100):
        """Асинхронний генератор пачок DialogInfo (не блокує UI; Telethon сам дотримується лімітів)."""
        buf = []
        it = self.client.iter_dialogs()
        try:
            async for d in it:
                try:
                    self.entities[d.id] = d.input_entity
                    buf.append(self.dialog_info(d))
                except Exception:
                    log.exception("dialog skipped")
                if len(buf) >= batch:
                    yield buf
                    buf = []
                    await asyncio.sleep(0)
        except errors.FloodWaitError as e:
            self.on_status(f"FloodWait {e.seconds} с під час завантаження чатів — показано частину списку.")
            log.warning("FloodWait in dialogs %s", e.seconds)
        if buf:
            yield buf

    # ---------- аватари ----------
    async def avatar(self, chat_id: int):
        path = self._avatar_dir / f"{chat_id}.jpg"
        marker = self._avatar_dir / f"{chat_id}.none"
        if path.exists():
            return path
        if marker.exists():
            return None
        async with self._avatar_sem:
            try:
                ent = await self.input_entity(chat_id)
                res = await self.call(lambda: self.client.download_profile_photo(ent, file=str(path), download_big=False))
            except Exception as e:
                log.info("avatar %s: %s", chat_id, type(e).__name__)
                return None
        if res:
            return Path(res)
        marker.touch()
        return None

    # ---------- профіль ----------
    async def profile(self, entity_id: int) -> dict:
        ent = await self.call(lambda: self.client.get_entity(self.entities.get(entity_id) or entity_id))
        info = {"id": entity_id, "type": type(ent).__name__, "title": display_name(ent),
                "username": getattr(ent, "username", "") or "", "first_name": getattr(ent, "first_name", "") or "",
                "last_name": getattr(ent, "last_name", "") or "", "phone": getattr(ent, "phone", "") or "",
                "about": "", "members": None, "link": "", "admins": []}
        if info["username"]:
            info["link"] = f"https://t.me/{info['username']}"
        try:
            if isinstance(ent, types.User):
                full = await self.call(lambda: self.client(functions.users.GetFullUserRequest(ent)))
                info["about"] = getattr(full.full_user, "about", "") or ""
            elif isinstance(ent, types.Channel):
                full = await self.call(lambda: self.client(functions.channels.GetFullChannelRequest(ent)))
                fc = full.full_chat
                info["about"] = getattr(fc, "about", "") or ""
                info["members"] = getattr(fc, "participants_count", None)
                inv = getattr(fc, "exported_invite", None)
                if not info["link"] and inv is not None and getattr(inv, "link", None):
                    info["link"] = inv.link
                try:
                    admins = await self.call(lambda: self.client.get_participants(
                        ent, filter=types.ChannelParticipantsAdmins(), limit=30))
                    info["admins"] = [{"name": display_name(a), "username": a.username or "", "id": a.id} for a in admins]
                except Exception:
                    pass   # немає прав — це нормально
            elif isinstance(ent, types.Chat):
                full = await self.call(lambda: self.client(functions.messages.GetFullChatRequest(ent.id)))
                info["about"] = getattr(full.full_chat, "about", "") or ""
                info["members"] = getattr(ent, "participants_count", None)
        except Exception as e:
            log.info("full profile unavailable: %s", type(e).__name__)
        return info

    async def message_link(self, chat_id: int, msg_id: int, username: str = "") -> str:
        ent = self.entities.get(chat_id)
        if username:
            return f"https://t.me/{username}/{msg_id}"
        try:
            if isinstance(ent, types.InputPeerChannel):
                res = await self.call(lambda: self.client(functions.channels.ExportMessageLinkRequest(
                    channel=ent, id=msg_id, thread=False)))
                return res.link
        except Exception:
            pass
        return ""
