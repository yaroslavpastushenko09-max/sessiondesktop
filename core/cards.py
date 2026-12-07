"""Тексти для карток дзвінків і подарунків (чиста логіка, без Qt)."""
from __future__ import annotations
from database.models import Msg


def endpoints(m: Msg) -> tuple[str, str]:
    """Хто → кому."""
    if m.out:
        return "Ви", m.chat_title or "—"
    return (m.sender_name or m.chat_title or "—"), "Ви"


def call_info(m: Msg):
    """-> (заголовок, пропущений/скасований?, тривалість у секундах)"""
    ex = m.extra
    dur = int(ex.get("duration") or 0)
    base = "відеодзвінок" if ex.get("video") else "дзвінок"
    if dur > 0:
        return ("Вихідний " if m.out else "Вхідний ") + base, False, dur
    if m.out:
        return ("Зайнято" if ex.get("reason") == "Busy" else "Скасований " + base), True, 0
    return "Пропущений " + base, True, 0


def gift_info(m: Msg):
    """-> (назва подарунка, коментар, зірки)"""
    ex = m.extra
    stars = int(ex.get("stars") or 0)
    months = int(ex.get("months") or 0)
    title = ex.get("title") or ""
    if months:
        head = f"Telegram Premium на {months} міс."
    elif title:
        head = title + (f" #{ex['num']}" if ex.get("num") else "")
    elif ex.get("kind") == "MessageActionGiftStars" and stars:
        head = f"{stars} зірок"
    else:
        head = "Подарунок"
    return head, ex.get("comment") or "", stars
