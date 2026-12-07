"""Потоковий експорт історії: TXT, HTML, JSON, CSV (без залежності від Telethon)."""
from __future__ import annotations
import csv, html, json
from pathlib import Path
from database.models import Msg, MEDIA_LABELS
from .util import date_label, fmt_iso, fmt_time, fmt_size, local_dt


def attachment_text(m: Msg) -> str:
    if not m.media_type:
        return ""
    label = MEDIA_LABELS.get(m.media_type, "Вкладення")
    parts = [label]
    if m.media_name:
        parts.append(m.media_name)
    if m.media_size:
        parts.append(fmt_size(m.media_size))
    return " · ".join(parts)


class BaseWriter:
    ext = ""

    def __init__(self, path, chat_title=""):
        self.path = Path(path)
        self.chat_title = chat_title
        self.count = 0

    def open(self): ...
    def write(self, m: Msg): self.count += 1
    def close(self): ...


class TxtWriter(BaseWriter):
    ext = "txt"
    SEP = "━" * 20

    def open(self):
        self.f = open(self.path, "w", encoding="utf-8")
        self.f.write(f"Експорт чату: {self.chat_title}\n\n")
        self._day = None

    def write(self, m):
        super().write(m)
        day = local_dt(m.date).date()
        if day != self._day:
            self._day = day
            self.f.write(f"{self.SEP}\n{date_label(m.date)}\n\n")
        self.f.write(m.sender_name or "(невідомо)")
        if m.sender_username:
            self.f.write(f"\n@{m.sender_username}")
        self.f.write(f"\n{fmt_time(m.date)}{'  (редаговано)' if m.edited else ''}\n")
        if m.fwd:
            self.f.write(f"[Переслано від: {m.fwd}]\n")
        if m.reply_to:
            self.f.write(f"[У відповідь на повідомлення #{m.reply_to}]\n")
        if m.media_type:
            self.f.write(f"[{attachment_text(m)}]\n")
        if m.text:
            self.f.write(m.text + "\n")
        self.f.write(f"\nID повідомлення: {m.msg_id} · ID відправника: {m.sender_id} · "
                     f"{'вихідне' if m.out else 'вхідне'}\n\n")

    def close(self):
        self.f.write(self.SEP + "\n")
        self.f.close()


class HtmlWriter(BaseWriter):
    ext = "html"
    CSS = ("body{font-family:Segoe UI,Arial,sans-serif;background:#14161b;color:#e6e9ef;max-width:820px;margin:0 auto;padding:24px}"
           "h1{font-size:20px}.day{text-align:center;color:#8b93a3;margin:24px 0 8px}"
           ".m{background:#232833;border-radius:12px;padding:10px 14px;margin:8px 0}.m.out{background:#1f4f9c}"
           ".n{font-weight:600;color:#6cb0ff}.u,.meta{color:#8b93a3;font-size:12px}.t{white-space:pre-wrap;margin:6px 0}"
           ".q{color:#6cb0ff;font-size:13px}.att{background:#00000030;border-radius:8px;padding:6px 10px;margin:6px 0;font-size:13px}")

    def open(self):
        self.f = open(self.path, "w", encoding="utf-8")
        self.f.write(f"<!doctype html><html lang='uk'><head><meta charset='utf-8'><title>{html.escape(self.chat_title)}</title>"
                     f"<style>{self.CSS}</style></head><body><h1>{html.escape(self.chat_title)}</h1>")
        self._day = None

    def write(self, m):
        super().write(m)
        day = local_dt(m.date).date()
        if day != self._day:
            self._day = day
            self.f.write(f"<div class='day'>{date_label(m.date)}</div>")
        e = html.escape
        h = [f"<div class='m{' out' if m.out else ''}' id='m{m.msg_id}'>",
             f"<span class='n'>{e(m.sender_name or '(невідомо)')}</span> "]
        if m.sender_username:
            h.append(f"<span class='u'>@{e(m.sender_username)}</span> ")
        h.append(f"<span class='meta'>{fmt_time(m.date)}{' · редаговано' if m.edited else ''}</span>")
        if m.fwd:
            h.append(f"<div class='q'>↪ Переслано від {e(m.fwd)}</div>")
        if m.reply_to:
            h.append(f"<div class='q'><a href='#m{m.reply_to}' style='color:inherit'>↩ У відповідь на #{m.reply_to}</a></div>")
        if m.media_type:
            h.append(f"<div class='att'>📎 {e(attachment_text(m))}</div>")
        if m.text:
            h.append(f"<div class='t'>{e(m.text)}</div>")
        h.append(f"<div class='meta'>ID повідомлення: {m.msg_id} · ID відправника: {m.sender_id}</div></div>")
        self.f.write("".join(h))

    def close(self):
        self.f.write("</body></html>")
        self.f.close()


class JsonWriter(BaseWriter):
    ext = "json"

    def open(self):
        self.f = open(self.path, "w", encoding="utf-8")
        self.f.write('{\n"chat": %s,\n"messages": [\n' % json.dumps(self.chat_title, ensure_ascii=False))
        self._first = True

    def write(self, m):
        super().write(m)
        d = m.to_dict()
        d["date_iso"] = fmt_iso(m.date)
        d["attachment"] = attachment_text(m)
        self.f.write(("" if self._first else ",\n") + json.dumps(d, ensure_ascii=False))
        self._first = False

    def close(self):
        self.f.write("\n]\n}\n")
        self.f.close()


class CsvWriter(BaseWriter):
    ext = "csv"
    HEAD = ["msg_id", "date", "time", "sender_id", "sender_name", "sender_username", "direction",
            "text", "edited", "reply_to", "forwarded_from", "attachment"]

    def open(self):
        self.f = open(self.path, "w", encoding="utf-8-sig", newline="")
        self.w = csv.writer(self.f)
        self.w.writerow(self.HEAD)

    def write(self, m):
        super().write(m)
        d = local_dt(m.date)
        self.w.writerow([m.msg_id, d.strftime("%Y-%m-%d"), d.strftime("%H:%M:%S"), m.sender_id, m.sender_name,
                         m.sender_username, "out" if m.out else "in", m.text,
                         fmt_iso(m.edited) if m.edited else "", m.reply_to or "", m.fwd, attachment_text(m)])

    def close(self):
        self.f.close()


WRITERS = {"txt": TxtWriter, "html": HtmlWriter, "json": JsonWriter, "csv": CsvWriter}


async def export_history(source, writer: BaseWriter, progress=None, is_cancelled=lambda: False) -> int:
    """source — асинхронний ітератор Msg (за зростанням дати). Файл завжди коректно закривається."""
    writer.open()
    try:
        async for m in source:
            if is_cancelled():
                break
            writer.write(m)
            if progress and writer.count % 50 == 0:
                progress(writer.count)
    finally:
        writer.close()
    if progress:
        progress(writer.count)
    return writer.count
