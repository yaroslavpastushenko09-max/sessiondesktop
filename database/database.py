"""SQLite-кеш повідомлень з повнотекстовим індексом (FTS5, з запасним LIKE)."""
from __future__ import annotations
import re, sqlite3, threading
from pathlib import Path
from .models import Msg

COLS = ["chat_id", "msg_id", "date", "sender_id", "sender_name", "sender_username", "text",
        "out", "edited", "reply_to", "fwd", "media_type", "media_name", "media_size",
        "media_extra", "post_author", "chat_title"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages(
  rid INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id INTEGER NOT NULL, msg_id INTEGER NOT NULL,
  date INTEGER NOT NULL DEFAULT 0, sender_id INTEGER DEFAULT 0,
  sender_name TEXT DEFAULT '', sender_username TEXT DEFAULT '',
  text TEXT NOT NULL DEFAULT '', out INTEGER DEFAULT 0, edited INTEGER DEFAULT 0,
  reply_to INTEGER DEFAULT 0, fwd TEXT DEFAULT '', media_type TEXT DEFAULT '',
  media_name TEXT DEFAULT '', media_size INTEGER DEFAULT 0, media_extra TEXT DEFAULT '',
  post_author TEXT DEFAULT '', chat_title TEXT DEFAULT '',
  UNIQUE(chat_id, msg_id));
CREATE INDEX IF NOT EXISTS idx_msg_chat_id ON messages(chat_id, msg_id);
CREATE INDEX IF NOT EXISTS idx_msg_date ON messages(date);
"""

FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(text, content='messages', content_rowid='rid');
CREATE TRIGGER IF NOT EXISTS m_ai AFTER INSERT ON messages BEGIN
  INSERT INTO messages_fts(rowid, text) VALUES (new.rid, new.text); END;
CREATE TRIGGER IF NOT EXISTS m_ad AFTER DELETE ON messages BEGIN
  INSERT INTO messages_fts(messages_fts, rowid, text) VALUES('delete', old.rid, old.text); END;
CREATE TRIGGER IF NOT EXISTS m_au AFTER UPDATE ON messages BEGIN
  INSERT INTO messages_fts(messages_fts, rowid, text) VALUES('delete', old.rid, old.text);
  INSERT INTO messages_fts(rowid, text) VALUES (new.rid, new.text); END;
"""

UPSERT = (f"INSERT INTO messages({','.join(COLS)}) VALUES({','.join('?' * len(COLS))}) "
          "ON CONFLICT(chat_id, msg_id) DO UPDATE SET " +
          ",".join(f"{c}=excluded.{c}" for c in COLS if c not in ("chat_id", "msg_id")))


def fts_query(q: str) -> str:
    """Перетворює запит користувача на безпечний FTS5-вираз: "фрази" та слова-префікси."""
    parts = []
    for phrase, word in re.findall(r'"([^"]+)"|(\S+)', q):
        if phrase:
            parts.append('"' + phrase.replace('"', '""') + '"')
        elif word:
            w = word.replace('"', '""')
            parts.append(f'"{w}"*' if len(word) >= 2 else f'"{w}"')
    return " ".join(parts)


class Database:
    def __init__(self, path):
        self.path = str(path)
        self._lock = threading.RLock()
        self.con = sqlite3.connect(self.path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.create_function("ulower", 1, lambda s: s.lower() if isinstance(s, str) else s)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.executescript(SCHEMA)
        self.fts = True
        try:
            self.con.executescript(FTS)
        except sqlite3.OperationalError:
            self.fts = False
        self.con.commit()

    def close(self):
        with self._lock:
            self.con.close()

    @staticmethod
    def _row(r) -> Msg:
        d = {c: r[c] for c in COLS}
        d["out"] = bool(d["out"])
        return Msg(**d)

    def upsert_messages(self, msgs):
        rows = [tuple(int(getattr(m, c)) if c == "out" else getattr(m, c) for c in COLS) for m in msgs]
        if not rows:
            return
        with self._lock:
            self.con.executemany(UPSERT, rows)
            self.con.commit()

    def get_message(self, chat_id, msg_id):
        with self._lock:
            r = self.con.execute("SELECT * FROM messages WHERE chat_id=? AND msg_id=?", (chat_id, msg_id)).fetchone()
        return self._row(r) if r else None

    def get_before(self, chat_id, before_id, limit):
        with self._lock:
            rs = self.con.execute("SELECT * FROM messages WHERE chat_id=? AND msg_id<? ORDER BY msg_id DESC LIMIT ?",
                                  (chat_id, before_id, limit)).fetchall()
        return [self._row(r) for r in rs]

    def get_after(self, chat_id, after_id, limit):
        with self._lock:
            rs = self.con.execute("SELECT * FROM messages WHERE chat_id=? AND msg_id>? ORDER BY msg_id ASC LIMIT ?",
                                  (chat_id, after_id, limit)).fetchall()
        return [self._row(r) for r in rs]

    def get_latest(self, chat_id, limit):
        return self.get_before(chat_id, 2 ** 62, limit)

    def count(self, chat_id=None) -> int:
        with self._lock:
            if chat_id is None:
                return self.con.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            return self.con.execute("SELECT COUNT(*) FROM messages WHERE chat_id=?", (chat_id,)).fetchone()[0]

    def search(self, query="", chat_id=None, sender="", date_from=None, date_to=None,
               media_type=None, limit=200):
        where, args = [], []
        join = ""
        query = (query or "").strip()
        use_fts = bool(query) and self.fts
        if use_fts:
            join = "JOIN messages_fts ON messages_fts.rowid = m.rid"
            where.append("messages_fts MATCH ?")
            args.append(fts_query(query))
        elif query:
            for w in query.replace('"', "").split():
                where.append("ulower(m.text) LIKE ?")
                args.append(f"%{w.lower()}%")
        if chat_id is not None:
            where.append("m.chat_id=?"); args.append(chat_id)
        if sender:
            s = f"%{sender.lower().lstrip('@')}%"
            where.append("(ulower(m.sender_name) LIKE ? OR ulower(m.sender_username) LIKE ?)")
            args += [s, s]
        if date_from is not None:
            where.append("m.date>=?"); args.append(int(date_from))
        if date_to is not None:
            where.append("m.date<=?"); args.append(int(date_to))
        if media_type and media_type != "any":
            where.append("m.media_type=?"); args.append(media_type)
        sql = f"SELECT m.* FROM messages m {join} " + ("WHERE " + " AND ".join(where) if where else "") + \
              " ORDER BY m.date DESC, m.msg_id DESC LIMIT ?"
        args.append(limit)
        try:
            with self._lock:
                rs = self.con.execute(sql, args).fetchall()
        except sqlite3.OperationalError:
            if use_fts:          # некоректний FTS-вираз → запасний LIKE
                self.fts = False
                try:
                    return self.search(query, chat_id, sender, date_from, date_to, media_type, limit)
                finally:
                    self.fts = True
            raise
        return [self._row(r) for r in rs]

    def clear_chat(self, chat_id):
        with self._lock:
            self.con.execute("DELETE FROM messages WHERE chat_id=?", (chat_id,))
            self.con.commit()

    def clear_all(self):
        with self._lock:
            self.con.execute("DELETE FROM messages")
            self.con.commit()
            try:
                self.con.execute("VACUUM")
            except sqlite3.OperationalError:
                pass

    def file_size(self) -> int:
        try:
            return Path(self.path).stat().st_size
        except OSError:
            return 0
