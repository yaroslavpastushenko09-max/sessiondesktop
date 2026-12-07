"""Запускає app_main.py; якщо той падає, показує текст помилки на екрані."""
import os
import sys
import traceback
from pathlib import Path

try:
    import runpy
    runpy.run_module("app_main", run_name="__main__")
except Exception:
    tb = traceback.format_exc()
    try:
        base = Path(os.environ.get("ANDROID_PRIVATE") or ".")
        (base / "crash.txt").write_text(tb, encoding="utf-8")
    except Exception:
        pass
    from kivy.app import App
    from kivy.uix.textinput import TextInput

    class CrashApp(App):
        def build(self):
            return TextInput(text=tb, readonly=True, font_size="11sp",
                             background_color=(0, 0, 0, 1),
                             foreground_color=(1, 1, 1, 1))

    CrashApp().run()
