"""Конвертація повідомлень Telethon у Msg, пакетне завантаження історії, кеш та офлайн-режим."""
from __future__ import annotations
import asyncio, json, logging
from datetime import datetime
from database.models import Msg, MEDIA_LABELS
from .util import display_name, NETWORK_ERRORS

log = logging.getLogger(__name__)

ACTIONS = {
    "MessageActionChatAddUser": "додано учасників", "MessageActionChatDeleteUser": "учасника видалено",
    "MessageActionChatJoinedByLink": "приєднався за посиланням", "MessageActionChatJoinedByRequest": "приєднався за запитом",
    "MessageActionPinMessage": "повідомлення закріплено", "MessageActionChatEditTitle": "змінено назву",
    "MessageActionChatEditPhoto": "змінено фото", "MessageActionChatCreate": "групу створено",
    "MessageActionChannelCreate": "канал створено", "MessageActionHistoryClear": "історію очищено",
    "MessageActionPhoneCall": "дзвінок", "MessageActionContactSignUp": "приєднався до Telegram",
}
ARCHIVE_EXT = {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz"}


def _ts(dt) -> int:
    return int(dt.timestamp()) if isinstance(dt, datetime) else 0


def decode_waveform(data: bytes, bars: int = 48) -> list[int]:
    """Хвиля голосового: 5-бітні значення (0..31), little-endian, стиснута до `bars` стовпчиків."""
    if not data:
        return []
    bits = int.from_bytes(data, "little")
    vals = [(bits >> (i * 5)) & 31 for i in range(len(data) * 8 // 5)]
    if len(vals) <= bars:
        return vals
    step = len(vals) / bars
    return [max(vals[int(i * step):max(int((i + 1) * step), int(i * step) + 1)]) for i in range(bars)]


def describe_media(m):
    """-> (media_type, name, size, extra_dict). Duck typing — працює з об'єктами Telethon Message."""
    f = getattr(m, "file", None)
    size = int(getattr(f, "size", 0) or 0) if f else 0
    name = (getattr(f, "name", "") or "") if f else ""
    dur = getattr(f, "duration", None) if f else None
    extra = {}
    if dur:
        extra["duration"] = dur
    mime = (getattr(f, "mime_type", "") or "") if f else ""
    if mime:
        extra["mime"] = mime
    for k in ("width", "height"):
        try:
            v = getattr(f, k, None) if f else None
            if v:
                extra[k[0]] = int(v)
        except Exception:
            pass
    if getattr(m, "voice", None) or getattr(m, "audio", None):
        try:
            for a in getattr(getattr(m, "document", None), "attributes", None) or []:
                wf = getattr(a, "waveform", None)
                if wf:
                    extra["waveform"] = decode_waveform(bytes(wf))
        except Exception:
            pass
    if getattr(m, "photo", None):
        return "photo", "", size, extra
    if getattr(m, "sticker", None):
        extra["emoji"] = getattr(f, "emoji", "") or ""
        return "sticker", extra["emoji"], size, extra
    if getattr(m, "gif", None):
        return "gif", name, size, extra
    if getattr(m, "voice", None):
        return "voice", "", size, extra
    if getattr(m, "video_note", None):
        return "video_note", "", size, extra
    if getattr(m, "video", None):
        return "video", name, size, extra
    if getattr(m, "audio", None):
        title = getattr(f, "title", "") or ""
        perf = getattr(f, "performer", "") or ""
        return "audio", name or " — ".join(x for x in (perf, title) if x), size, extra
    if getattr(m, "document", None):
        ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
        if mime == "application/pdf" or ext == ".pdf":
            return "pdf", name, size, extra
        if ext in ARCHIVE_EXT or "zip" in mime or "rar" in mime:
            return "archive", name, size, extra
        return "document", name, size, extra
    geo = getattr(m, "geo", None)
    if geo is not None:
        extra["lat"], extra["lon"] = getattr(geo, "lat", None), getattr(geo, "long", None)
        return "geo", "", 0, extra
    contact = getattr(m, "contact", None)
    if contact is not None:
        extra["phone"] = getattr(contact, "phone_number", "") or ""
        nm = " ".join(x for x in (getattr(contact, "first_name", ""), getattr(contact, "last_name", "")) if x)
        return "contact", nm, 0, extra
    poll = getattr(m, "poll", None)
    if poll is not None:
        p = getattr(poll, "poll", poll)
        q = getattr(p, "question", "")
        q = getattr(q, "text", q) or ""
        opts = []
        for a in getattr(p, "answers", []) or []:
            t = getattr(a, "text", "")
            opts.append(getattr(t, "text", t))
        extra["options"] = opts
        return "poll", str(q), 0, extra
    media = getattr(m, "media", None)
    if media is not None and type(media).__name__ not in ("MessageMediaWebPage", "MessageMediaEmpty"):
        return "other", type(media).__name__, size, extra
    return "", "", 0, extra


def preview_text(m) -> str:
    text = (getattr(m, "message", "") or "").replace("\n", " ")
    action = getattr(m, "action", None)
    if action is not None:
        an = type(action).__name__
        if an == "MessageActionPhoneCall":
            return "[Дзвінок]"
        if "Gift" in an:
            return "[Подарунок]"
        return "[" + ACTIONS.get(an, "службова подія") + "]"
    mt, name, _, _ = describe_media(m)
    if mt:
        label = MEDIA_LABELS.get(mt, "Вкладення")
        return f"[{label}] {text}".strip() if text else f"[{label}]" + (f" {name}" if name and mt in ("document", "pdf", "archive", "audio") else "")
    return text


def convert_message(m, chat_id=None, chat_title="") -> Msg:
    sender = getattr(m, "sender", None)
    name = display_name(sender)
    uname = getattr(sender, "username", None) or ""
    chat = getattr(m, "chat", None)
    title = chat_title or display_name(chat)
    if not name and getattr(m, "post", False):
        name = title
    fwd = ""
    f = getattr(m, "fwd_from", None)
    if f is not None:
        fwd = getattr(f, "from_name", "") or ""
        if not fwd:
            fw = getattr(m, "forward", None)
            ent = (getattr(fw, "sender", None) or getattr(fw, "chat", None)) if fw else None
            fwd = display_name(ent) or "приховано"
    reply = getattr(m, "reply_to", None)
    reply_to = int(getattr(reply, "reply_to_msg_id", 0) or 0) if reply else 0
    media_type, media_name, media_size, extra = describe_media(m)
    text = getattr(m, "message", "") or ""
    action = getattr(m, "action", None)
    if action is not None:
        an = type(action).__name__
        if an == "MessageActionPhoneCall":
            reason = type(getattr(action, "reason", None)).__name__.replace("PhoneCallDiscardReason", "")
            media_type, text, media_name, media_size = "call", "", "", 0
            extra = {"video": bool(getattr(action, "video", False)), "reason": reason,
                     "duration": int(getattr(action, "duration", 0) or 0)}
        elif "Gift" in an:
            gift = getattr(action, "gift", None)
            note = getattr(action, "message", None)
            note = getattr(note, "text", note) if note else ""
            media_type, text, media_name, media_size = "gift", "", "", 0
            extra = {"kind": an, "title": str(getattr(gift, "title", "") or ""),
                     "stars": int(getattr(gift, "stars", 0) or getattr(action, "stars", 0) or 0),
                     "months": int(getattr(action, "months", 0) or 0),
                     "num": getattr(gift, "num", None) if isinstance(getattr(gift, "num", None), int) else None,
                     "comment": str(note or "")}
        else:
            media_type, text = "service", "[" + ACTIONS.get(an, "службова подія: " + an) + "]"
    cid = chat_id if chat_id is not None else getattr(m, "chat_id", 0)
    return Msg(chat_id=cid, msg_id=m.id, date=_ts(m.date), sender_id=int(getattr(m, "sender_id", 0) or 0),
               sender_name=name or "", sender_username=uname, text=text, out=bool(getattr(m, "out", False)),
               edited=_ts(getattr(m, "edit_date", None)), reply_to=reply_to, fwd=fwd,
               media_type=media_type, media_name=media_name, media_size=media_size,
               media_extra=json.dumps(extra, ensure_ascii=False) if extra else "",
               post_author=getattr(m, "post_author", "") or "", chat_title=title or "")


class MessageManager:
    PAGE = 60

    def __init__(self, service, db):
        self.service, self.db = service, db

    def _convert(self, raws, chat_id, title):
        out = []
        for m in raws:
            if m is None or not getattr(m, "date", None):
                continue                      # MessageEmpty
            try:
                out.append(convert_message(m, chat_id, title))
            except Exception:
                log.exception("message %s skipped", getattr(m, "id", "?"))
        return out

    async def _fetch(self, chat_id, title, **kw) -> list[Msg]:
        raws = await self.service.fetch_messages(chat_id, **kw)
        msgs = self._convert(raws, chat_id, title)
        self.db.upsert_messages(msgs)
        return msgs

    # Усі методи повертають (повідомлення за зростанням id, з_кешу: bool)
    async def latest(self, chat_id, title="", n=PAGE):
        try:
            return sorted(await self._fetch(chat_id, title, limit=n), key=lambda m: m.msg_id), False
        except self._offline:
            return sorted(self.db.get_latest(chat_id, n), key=lambda m: m.msg_id), True

    async def older(self, chat_id, before_id, title="", n=PAGE):
        try:
            return sorted(await self._fetch(chat_id, title, limit=n, offset_id=before_id), key=lambda m: m.msg_id), False
        except self._offline:
            return sorted(self.db.get_before(chat_id, before_id, n), key=lambda m: m.msg_id), True

    async def newer(self, chat_id, after_id, title="", n=PAGE):
        try:
            return sorted(await self._fetch(chat_id, title, limit=n, offset_id=after_id, reverse=True),
                          key=lambda m: m.msg_id), False
        except self._offline:
            return self.db.get_after(chat_id, after_id, n), True

    async def first(self, chat_id, title="", n=PAGE):
        try:
            return sorted(await self._fetch(chat_id, title, limit=n, reverse=True, offset_id=0),
                          key=lambda m: m.msg_id), False
        except self._offline:
            return self.db.get_after(chat_id, 0, n), True

    async def around(self, chat_id, msg_id, title="", n=PAGE):
        try:
            return sorted(await self._fetch(chat_id, title, limit=n, offset_id=msg_id + 1, add_offset=-(n // 2)),
                          key=lambda m: m.msg_id), False
        except self._offline:
            half = n // 2
            msgs = self.db.get_before(chat_id, msg_id + 1, half) + self.db.get_after(chat_id, msg_id, half)
            return sorted(msgs, key=lambda m: m.msg_id), True

    async def sync_all(self, chat_id, title="", progress=None, cancelled=lambda: False, page=100):
        """Поступово завантажує ВСЮ доступну історію чату в локальний кеш (від нових до старих)."""
        offset = 0
        while not cancelled():
            msgs = await self._fetch(chat_id, title, limit=page, offset_id=offset)
            if progress:
                progress(self.db.count(chat_id))
            if len(msgs) < page:
                break
            offset = min(m.msg_id for m in msgs)
            await asyncio.sleep(0.35)              # не перевищуємо ліміти Telegram
        return self.db.count(chat_id)

    async def iter_history(self, chat_id, title="", date_from=None, date_to=None):
        """Повна історія за зростанням дати для експорту (date_from/date_to — datetime у UTC-aware або naive-local)."""
        ent = await self.service.input_entity(chat_id)
        kw = {"reverse": True}
        if date_from:
            kw["offset_date"] = date_from
        buf = []
        async for raw in self.service.client.iter_messages(ent, **kw):
            if date_to and raw.date and raw.date.timestamp() > date_to.timestamp():
                break
            for msg in self._convert([raw], chat_id, title):
                buf.append(msg)
                yield msg
            if len(buf) >= 200:
                self.db.upsert_messages(buf)
                buf = []
        self.db.upsert_messages(buf)

    _offline = NETWORK_ERRORS
