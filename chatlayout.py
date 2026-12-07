"""Розкладка повідомлень для Android (чиста логіка: вимірювання тексту передається ззовні -> тестується без Kivy)."""
from __future__ import annotations
from core.cards import call_info, endpoints, gift_info
from core.util import fmt_duration, fmt_time
from database.models import MEDIA_LABELS, Msg

VISUAL, ROUND, STICKER, VOICE = ("photo", "video", "gif"), ("video_note",), ("sticker",), ("voice", "audio")
OPENABLE = ("photo", "video", "voice", "video_note", "audio", "document", "pdf", "archive", "sticker", "gif")
THUMB_TYPES = ("photo", "sticker", "video", "gif", "video_note")


def classify(m: Msg) -> str:
    t = m.media_type
    if t == "service":
        return "service"
    if t in ("call", "gift"):
        return "card"
    return ("visual" if t in VISUAL else "round" if t in ROUND else "sticker" if t in STICKER
            else "voice" if t in VOICE else "text")


def header_text(m: Msg) -> str:
    s = m.sender_name or m.chat_title or "(невідомо)"
    if m.sender_username:
        s += f"  @{m.sender_username}"
    if m.sender_id:
        s += f"  ID {m.sender_id}"
    return s


def footer_text(m: Msg) -> str:
    s = f"{fmt_time(m.date)}  ·  ID {m.msg_id}  ·  {'вихідне' if m.out else 'вхідне'}"
    return s + ("  ·  змінено" if m.edited else "")


def sub_text(m: Msg, reply_text: str = "") -> str:
    parts = []
    if m.fwd:
        parts.append(f"Переслано від {m.fwd}")
    if m.reply_to:
        parts.append(f"Відповідь на #{m.reply_to}" + (f": {reply_text}" if reply_text else ""))
    return "\n".join(parts)


def attachment_card_text(m: Msg) -> str:
    """Для документів, геолокацій, контактів, опитувань."""
    ex = m.extra
    bits = [MEDIA_LABELS.get(m.media_type, "Вкладення")]
    if m.media_name:
        bits.append(m.media_name)
    if m.media_size:
        from core.util import fmt_size
        bits.append(fmt_size(m.media_size))
    if m.media_type == "geo" and ex.get("lat") is not None:
        bits.append(f'{ex["lat"]:.5f}, {ex["lon"]:.5f}')
    if m.media_type == "contact" and ex.get("phone"):
        bits.append(ex["phone"])
    s = " · ".join(bits)
    if m.media_type == "poll" and ex.get("options"):
        s += "\n" + "\n".join("○ " + str(o) for o in ex["options"])
    return s


def build_layout(m: Msg, width: float, measure, fs: float, d: float = 1.0, nat=None, reply_text: str = "") -> dict:
    """measure(text, max_width, size, bold) -> (w, h). nat — природний розмір зображення (w, h) або None."""
    kind = classify(m)
    small = fs * 0.78
    if kind == "service":
        return {"kind": kind, "h": 36 * d, "text": m.text}
    if kind == "card":
        w = min(width - 40 * d, 320 * d)
        lines = []
        if m.media_type == "call":
            title, missed, dur = call_info(m)
            src, dst = endpoints(m)
            when = fmt_time(m.date) + (f" · Тривалість: {fmt_duration(dur)}" if dur else (" · Без відповіді" if missed else ""))
            lines = [(title, fs * 1.15, True, "text"), (f"{src} → {dst}", small, False, "muted"), (when, small, False, "muted")]
            icon = ("video" if m.extra.get("video") else "phone", "danger" if missed else "ok")
        else:
            head, note, stars = gift_info(m)
            src, dst = endpoints(m)
            lines = [(f"{src} надіслав(ла) подарунок → {dst}", small, False, "muted"), (head, fs * 1.2, True, "text")]
            if note:
                lines.append((note, fs, False, "text"))
            if stars:
                lines.append((f"{stars} зірок", small, False, "muted"))
            lines.append((f"ID {m.msg_id} · {fmt_time(m.date)}", small * 0.9, False, "muted"))
            icon = ("gift", "purple")
        sized, th = [], 0
        for text, size, bold, color in lines:
            _, h = measure(text, w - 24 * d, size, bold)
            sized.append((text, size, bold, color, h)); th += h + 4 * d
        return {"kind": kind, "w": w, "lines": sized, "icon": icon, "h": 14 * d + 48 * d + 8 * d + th + 14 * d}

    out = bool(m.out)
    maxbw = width * 0.84
    pad = 10 * d
    lay = {"kind": kind, "out": out, "pad": pad, "mw": 0, "mh": 0, "fs": fs, "small": small}
    lay["bubble"] = kind in ("text", "visual", "voice")
    if kind == "visual":
        nw, nh = nat or (m.extra.get("w") or 4, m.extra.get("h") or 3)
        mw = maxbw - 8 * d
        mh = min(mw * nh / max(nw, 1), width * 1.1)
        lay["mw"], lay["mh"], bw = mw, max(mh, 80 * d), maxbw
    elif kind == "voice":
        bw, lay["mh"] = min(maxbw, 290 * d), 48 * d
    elif kind == "round":
        lay["mw"] = lay["mh"] = min(width * 0.6, 260 * d); bw = lay["mw"]
    elif kind == "sticker":
        nw, nh = nat or (m.extra.get("w") or 1, m.extra.get("h") or 1)
        sz = min(width * 0.5, 200 * d)
        lay["mw"], lay["mh"] = (sz, max(sz * nh / nw, 60 * d)) if nw >= nh else (max(sz * nw / nh, 60 * d), sz); bw = lay["mw"]
    else:
        bw = 0
    inner = (maxbw if kind == "text" else bw) - (2 * pad if lay["bubble"] else 0)
    hdr, sub, foot = header_text(m), sub_text(m, reply_text), footer_text(m)
    body = m.text or ""
    card = attachment_card_text(m) if kind == "text" and m.media_type else ""
    lay.update(hdr=hdr, sub=sub, foot=foot, body=body, card=card)
    w_hdr, lay["hdr_h"] = measure(hdr, inner, small, True)
    w_sub, lay["sub_h"] = measure(sub, inner, small, False) if sub else (0, 0)
    w_card, lay["card_h"] = measure(card, inner, fs, False) if card else (0, 0)
    w_body, lay["body_h"] = measure(body, inner, fs, False) if body else (0, 0)
    w_foot, lay["foot_h"] = measure(foot, inner, small * 0.92, False)
    if kind == "text":
        bw = min(maxbw, max(w_hdr, w_sub, w_card, w_body, w_foot, 120 * d) + 2 * pad)
    lay["bw"] = bw
    gap = 4 * d
    stack = lay["hdr_h"] + (lay["sub_h"] + gap if sub else 0) + (lay["card_h"] + gap if card else 0) \
        + (lay["body_h"] + gap if body else 0) + lay["foot_h"]
    if kind in ("visual", "voice"):
        stack += lay["mh"] + 2 * gap
    elif kind in ("round", "sticker"):
        stack += lay["mh"] + 2 * gap
    lay["h"] = stack + (2 * pad if lay["bubble"] else 0)
    return lay
