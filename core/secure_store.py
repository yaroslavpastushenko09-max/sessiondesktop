"""Локальне шифрування API HASH.

На Windows використовується DPAPI (прив'язка до облікового запису користувача ОС).
На інших ОС (лише для розробки/тестів) — base64 без шифрування, з позначкою plain:.
"""
from __future__ import annotations
import base64, sys


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    inb = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if encrypt else ctypes.windll.crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(out))
    if not ok:
        raise OSError("DPAPI error")
    addr = ctypes.cast(out.pbData, ctypes.c_void_p).value
    try:
        return ctypes.string_at(addr, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(addr))


def protect(text: str) -> str:
    raw = text.encode("utf-8")
    if sys.platform == "win32":
        try:
            return "dpapi:" + base64.b64encode(_dpapi(raw, True)).decode()
        except Exception:
            pass
    return "plain:" + base64.b64encode(raw).decode()


def unprotect(token: str) -> str:
    if token.startswith("dpapi:"):
        return _dpapi(base64.b64decode(token[6:]), False).decode("utf-8")
    if token.startswith("plain:"):
        return base64.b64decode(token[6:]).decode("utf-8")
    return token
