"""Налаштування програми (JSON у %APPDATA%\\TelegramSessionDesktop)."""
from __future__ import annotations
import json, os, sys, threading
from pathlib import Path

APP_NAME = "TelegramSessionDesktop"
APP_TITLE = "Session Desktop"


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def cache_dir() -> Path:
    p = data_dir() / "cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


def logs_dir() -> Path:
    p = data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def resource_path(rel: str) -> Path:
    """Шлях до ресурсу і в режимі розробки, і в зібраному PyInstaller-EXE."""
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        base = Path(__file__).resolve().parent.parent
    return Path(base) / rel


DEFAULTS = {
    "theme": "dark",
    "font_size": 10,
    "download_dir": str(Path.home() / "Downloads" / "TelegramSessionDesktop"),
    "cache_limit_mb": 500,
    "auto_refresh_min": 5,          # 0 = вимкнено
    "minimize_to_tray": True,
    "auto_thumbnails": True,        # мініатюри фото/відео підвантажуються для видимих повідомлень
    "geometry": "",
    "splitter": [],
    "sessions": [],                 # [{name, path, api_id, api_hash_enc}]
    "last_session": "",
    "ui_version": 2,
}


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else data_dir() / "settings.json"
        self._lock = threading.Lock()
        self.data = dict(DEFAULTS)
        self.load()

    def load(self):
        try:
            if self.path.exists():
                loaded = json.loads(self.path.read_text("utf-8"))
                if isinstance(loaded, dict):
                    if loaded.get("ui_version", 1) < 2:      # міграція: нові превʼю медіа у чаті
                        loaded["auto_thumbnails"] = True
                    self.data.update(loaded)
        except Exception:
            # пошкоджений файл не повинен ламати запуск
            self.data = dict(DEFAULTS)

    def save(self):
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), "utf-8")
            os.replace(tmp, self.path)

    def get(self, key, default=None):
        return self.data.get(key, DEFAULTS.get(key, default))

    def set(self, key, value, save=True):
        self.data[key] = value
        if save:
            self.save()
