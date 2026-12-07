from __future__ import annotations
from dataclasses import dataclass, asdict
import json

MEDIA_LABELS = {
    "photo": "Фото", "video": "Відео", "voice": "Голосове повідомлення",
    "video_note": "Відеоповідомлення", "audio": "Аудіо", "document": "Документ",
    "pdf": "PDF", "archive": "Архів", "sticker": "Стікер", "gif": "GIF",
    "geo": "Геолокація", "contact": "Контакт", "poll": "Опитування",
    "service": "Службове", "call": "Дзвінок", "gift": "Подарунок", "other": "Вкладення",
}


@dataclass
class Msg:
    chat_id: int
    msg_id: int
    date: int = 0                 # UTC timestamp
    sender_id: int = 0
    sender_name: str = ""
    sender_username: str = ""
    text: str = ""
    out: bool = False
    edited: int = 0               # timestamp редагування, 0 = не редагувалось
    reply_to: int = 0
    fwd: str = ""
    media_type: str = ""
    media_name: str = ""
    media_size: int = 0
    media_extra: str = ""         # JSON
    post_author: str = ""
    chat_title: str = ""

    @property
    def extra(self) -> dict:
        try:
            return json.loads(self.media_extra) if self.media_extra else {}
        except ValueError:
            return {}

    def to_dict(self) -> dict:
        d = asdict(self)
        d["extra"] = self.extra
        d.pop("media_extra", None)
        return d


@dataclass
class DialogInfo:
    id: int
    title: str
    username: str = ""
    kind: str = "user"            # user | group | channel | bot
    last_text: str = ""
    last_date: int = 0
    unread: int = 0
    pinned: bool = False
    archived: bool = False
    is_self: bool = False
