"""Пошук: Telegram API (де підтримується) + локальний індекс завантажених повідомлень."""
from __future__ import annotations
import logging
from telethon import types
from database.models import Msg
from .message_manager import convert_message

log = logging.getLogger(__name__)

SERVER_FILTERS = {
    "photo": types.InputMessagesFilterPhotos, "video": types.InputMessagesFilterVideo,
    "voice": types.InputMessagesFilterVoice, "video_note": types.InputMessagesFilterRoundVideo,
    "audio": types.InputMessagesFilterMusic, "document": types.InputMessagesFilterDocument,
    "pdf": types.InputMessagesFilterDocument, "archive": types.InputMessagesFilterDocument,
    "gif": types.InputMessagesFilterGif, "geo": types.InputMessagesFilterGeo,
    "contact": types.InputMessagesFilterContacts,
}


class SearchManager:
    def __init__(self, service, db):
        self.service, self.db = service, db

    async def search(self, query="", chat_id=None, sender="", date_from=None, date_to=None,
                     media_type=None, limit=100, include_local=True):
        """date_from/date_to — datetime (naive = локальний час). Повертає список Msg, найновіші першими."""
        found: dict[tuple, Msg] = {}
        error = None
        try:
            kw = {"limit": limit}
            if query:
                kw["search"] = query
            if media_type in SERVER_FILTERS:
                kw["filter"] = SERVER_FILTERS[media_type]
            if date_to:
                kw["offset_date"] = date_to
            if sender and chat_id is not None:
                kw["from_user"] = sender.lstrip("@")
            stop = (lambda m: bool(m.date) and m.date.timestamp() < date_from.timestamp()) if date_from else None
            entity = await self.service.input_entity(chat_id) if chat_id is not None else None
            if chat_id is not None or query:       # глобальний пошук потребує тексту
                raws = await self.service.collect(entity=entity, stop=stop, **kw)
                msgs = [convert_message(m, chat_id) for m in raws if m is not None and getattr(m, "date", None)]
                self.db.upsert_messages(msgs)
                for m in msgs:
                    if media_type and media_type != "any" and m.media_type != media_type:
                        continue
                    if sender and chat_id is None and sender.lower().lstrip("@") not in (m.sender_name + " " + m.sender_username).lower():
                        continue
                    found[(m.chat_id, m.msg_id)] = m
        except Exception as e:          # офлайн / FloodWait / помилка API — лишається локальний індекс
            error = e
            log.info("server search failed: %s", type(e).__name__)
        if include_local or error is not None:
            ts = lambda d: int(d.timestamp()) if d else None
            for m in self.db.search(query, chat_id, sender, ts(date_from), ts(date_to), media_type, limit):
                found.setdefault((m.chat_id, m.msg_id), m)
        res = sorted(found.values(), key=lambda m: (m.date, m.msg_id), reverse=True)[:max(limit, 1)]
        return res, error

    async def pinned(self, chat_id, limit=100):
        raws = await self.service.fetch_messages(chat_id, filter=types.InputMessagesFilterPinned, limit=limit)
        msgs = [convert_message(m, chat_id) for m in raws if getattr(m, "date", None)]
        self.db.upsert_messages(msgs)
        return msgs

    async def thread(self, chat_id, msg_id, limit=200):
        raws = await self.service.fetch_messages(chat_id, reply_to=msg_id, limit=limit)
        msgs = [convert_message(m, chat_id) for m in raws if getattr(m, "date", None)]
        self.db.upsert_messages(msgs)
        return sorted(msgs, key=lambda m: m.msg_id)
