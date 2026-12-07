from __future__ import annotations
import asyncio
from datetime import datetime

NETWORK_ERRORS = (ConnectionError, OSError, asyncio.TimeoutError, TimeoutError)

MONTHS = ["січня", "лютого", "березня", "квітня", "травня", "червня",
          "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "нд"]


def local_dt(ts: int) -> datetime:
    return datetime.fromtimestamp(ts)


def date_label(ts: int) -> str:
    d = local_dt(ts)
    return f"{d.day:02d} {MONTHS[d.month - 1]} {d.year} року"


def fmt_time(ts: int) -> str:
    return local_dt(ts).strftime("%H:%M:%S")


def fmt_iso(ts: int) -> str:
    return local_dt(ts).strftime("%Y-%m-%d %H:%M:%S")


def fmt_dialog_date(ts: int, now: datetime | None = None) -> str:
    if not ts:
        return ""
    now = now or datetime.now()
    d = local_dt(ts)
    if d.date() == now.date():
        return d.strftime("%H:%M")
    delta = (now.date() - d.date()).days
    if 0 < delta < 7:
        return WEEKDAYS[d.weekday()]
    return d.strftime("%d.%m.%y")


def fmt_size(n: int) -> str:
    if not n:
        return ""
    size = float(n)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if size < 1024 or unit == "ГБ":
            return f"{int(size)} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def fmt_duration(sec: float) -> str:
    sec = int(sec or 0)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def display_name(ent) -> str:
    """Ім'я сутності Telegram без залежності від Telethon (duck typing)."""
    if ent is None:
        return ""
    title = getattr(ent, "title", None)
    if title:
        return title
    parts = [getattr(ent, "first_name", None), getattr(ent, "last_name", None)]
    name = " ".join(p for p in parts if p)
    return name or getattr(ent, "username", None) or ""


def snippet(text: str, query: str = "", width: int = 120) -> str:
    text = " ".join((text or "").split())
    if len(text) <= width:
        return text
    pos = text.lower().find(query.lower()) if query else -1
    start = max(0, pos - width // 3) if pos >= 0 else 0
    out = text[start:start + width]
    return ("…" if start else "") + out + ("…" if start + width < len(text) else "")
