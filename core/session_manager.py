"""Перевірка .session-файлів Telethon та список збережених сесій."""
from __future__ import annotations
import sqlite3
from pathlib import Path
from . import secure_store


def inspect_session_file(path: str) -> tuple[bool, str]:
    """Повертає (ok, повідомлення). Файл відкривається лише на читання; нічого не копіюється."""
    p = Path(path)
    if not path or not p.exists():
        return False, "Файл не знайдено."
    if not p.is_file():
        return False, "Вказаний шлях не є файлом."
    if p.suffix.lower() != ".session":
        return False, "Очікується файл з розширенням .session (створений Telethon)."
    if p.stat().st_size == 0:
        return False, "Файл порожній."
    try:
        con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "sessions" not in tables:
                return False, "Це не сесія Telethon (немає таблиці sessions)."
            cols = {r[1] for r in con.execute("PRAGMA table_info(sessions)")}
            row = None
            if {"dc_id", "auth_key"} <= cols:
                row = con.execute("SELECT dc_id, auth_key FROM sessions LIMIT 1").fetchone()
        finally:
            con.close()
    except sqlite3.DatabaseError:
        return False, "Файл не є базою SQLite — формат не підтримується (потрібна сесія Telethon у форматі SQLite)."
    if "api_id" in cols and "server_address" not in cols:
        return False, "Схоже на сесію Pyrogram. Підтримуються лише сесії Telethon."
    if not {"dc_id", "server_address", "port", "auth_key"} <= cols:
        return False, "Невідома структура таблиці sessions — сумісність не підтверджена."
    if not row or not row[1]:
        return False, "У сесії немає ключа авторизації (акаунт не входив)."
    return True, "Формат сумісний (Telethon, SQLite)."


class SessionManager:
    def __init__(self, settings):
        self.settings = settings

    def list(self) -> list[dict]:
        return list(self.settings.get("sessions", []))

    def remember(self, name: str, path: str, api_id: int, api_hash: str):
        items = [s for s in self.list() if s["path"] != path]
        items.insert(0, {"name": name, "path": path, "api_id": api_id,
                         "api_hash_enc": secure_store.protect(api_hash)})
        self.settings.set("sessions", items, save=False)
        self.settings.set("last_session", path)

    def forget(self, path: str):
        self.settings.set("sessions", [s for s in self.list() if s["path"] != path], save=False)
        if self.settings.get("last_session") == path:
            self.settings.set("last_session", "", save=False)
        self.settings.save()

    def api_hash(self, entry: dict) -> str:
        try:
            return secure_store.unprotect(entry.get("api_hash_enc", ""))
        except Exception:
            return ""
