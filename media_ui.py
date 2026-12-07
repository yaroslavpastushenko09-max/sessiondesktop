"""Android-специфіка: вибір .session через системний провідник, голосові, перегляд фото/відео, збереження в Завантаження."""
from __future__ import annotations
import asyncio, logging, os, shutil
from pathlib import Path
from kivy.clock import Clock
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scatter import Scatter
from kivy.uix.slider import Slider
from kivy.utils import platform

log = logging.getLogger(__name__)
IS_ANDROID = platform == "android"
IMG = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
VID = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


# ---------------- вибір файлу сесії ----------------
def pick_session(dest_dir: Path, callback):
    """callback(path|None, error|None). На Android: системний вибір файлу (SAF) -> копія у приватну папку застосунку."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    if not IS_ANDROID:
        return _pick_desktop(dest_dir, callback)
    from android import activity
    from jnius import autoclass
    Intent = autoclass("android.content.Intent")
    PythonActivity = autoclass("org.kivy.android.PythonActivity")
    REQ = 4242
    intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType("*/*")

    def done(path, err):
        Clock.schedule_once(lambda dt: callback(path, err))

    def on_result(req, res, data):
        if req != REQ:
            return
        activity.unbind(on_activity_result=on_result)
        if res != -1 or data is None:
            return done(None, None)
        try:
            uri = data.getData()
            resolver = PythonActivity.mActivity.getContentResolver()
            name = "account.session"
            cur = resolver.query(uri, None, None, None, None)
            if cur is not None:
                if cur.moveToFirst():
                    idx = cur.getColumnIndex("_display_name")
                    if idx >= 0:
                        name = cur.getString(idx) or name
                cur.close()
            if not name.lower().endswith(".session"):
                return done(None, f"Вибрано «{name}». Потрібен файл з розширенням .session")
            target = dest_dir / os.path.basename(name)
            stream = resolver.openInputStream(uri)
            Array = autoclass("java.lang.reflect.Array")
            Byte = autoclass("java.lang.Byte")
            buf = Array.newInstance(Byte.TYPE, 65536)
            with open(target, "wb") as f:
                while True:
                    n = stream.read(buf)
                    if n <= 0:
                        break
                    f.write(bytes((b & 0xFF) for b in buf[:n]))
            stream.close()
            done(str(target), None)
        except Exception as e:
            log.exception("pick failed")
            done(None, f"Не вдалося прочитати файл: {type(e).__name__}")
    activity.bind(on_activity_result=on_result)
    PythonActivity.mActivity.startActivityForResult(intent, REQ)


def _pick_desktop(dest_dir, callback):
    from kivy.uix.filechooser import FileChooserListView
    from kivy.uix.popup import Popup
    box = BoxLayout(orientation="vertical")
    fc = FileChooserListView(filters=["*.session"], path=str(Path.home()))
    row = BoxLayout(size_hint_y=None, height=dp(48))
    ok, cancel = Button(text="Обрати"), Button(text="Скасувати")
    row.add_widget(ok); row.add_widget(cancel); box.add_widget(fc); box.add_widget(row)
    pop = Popup(title="Файл .session", content=box, size_hint=(.9, .9))

    def choose(*a):
        pop.dismiss()
        if fc.selection:
            target = dest_dir / Path(fc.selection[0]).name
            shutil.copy2(fc.selection[0], target)
            callback(str(target), None)
    ok.bind(on_release=choose); cancel.bind(on_release=lambda *a: (pop.dismiss(), callback(None, None)))
    pop.open()


# ---------------- збереження у "Завантаження" ----------------
def save_to_downloads(path: Path) -> str:
    if not IS_ANDROID:
        dst = Path.home() / "Downloads" / "SessionDesktop"
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dst / path.name)
        return str(dst / path.name)
    from jnius import autoclass
    PythonActivity = autoclass("org.kivy.android.PythonActivity")
    ContentValues = autoclass("android.content.ContentValues")
    MediaStore = autoclass("android.provider.MediaStore$Downloads")
    resolver = PythonActivity.mActivity.getContentResolver()
    import mimetypes
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    v = ContentValues()
    v.put("_display_name", path.name)
    v.put("mime_type", mime)
    v.put("relative_path", "Download/SessionDesktop")
    uri = resolver.insert(MediaStore.EXTERNAL_CONTENT_URI, v)
    out = resolver.openOutputStream(uri)
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
    out.close()
    return f"Download/SessionDesktop/{path.name}"


# ---------------- голосові ----------------
class VoicePlayer:
    """Один спільний програвач. Android: нативний MediaPlayer (підтримує ogg/opus)."""

    def __init__(self, media, on_change, on_error):
        self.media, self.on_change, self.on_error = media, on_change, on_error
        self.key = None
        self.playing = self.loading = False
        self.pos = self.dur = 0
        self.mp = None
        self._task = None
        self._tick = None

    def state(self, m):
        cur = self.key == (m.chat_id, m.msg_id)
        return cur, cur and self.playing, cur and self.loading, (self.pos / self.dur) if cur and self.dur else 0.0, self.pos if cur else 0

    def toggle(self, m):
        key = (m.chat_id, m.msg_id)
        if self.key == key and not self.loading and self.mp is not None:
            if self.playing:
                self._pause()
            else:
                self._resume()
            return
        self.stop()
        self.key, self.loading, self.pos = key, True, 0
        self.dur = int((m.extra.get("duration") or 0) * 1000)
        self.on_change()
        self._task = asyncio.ensure_future(self._start(m, key))

    async def _start(self, m, key):
        try:
            path = await self.media.download(m.chat_id, m.msg_id, None, None)
            if self.key != key:
                return
            self._open(str(path))
            self.loading = False
            self._resume()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("voice failed")
            self.loading, self.key = False, None
            self.on_change()
            self.on_error(f"Не вдалося відтворити: {type(e).__name__}")

    def _open(self, path):
        if IS_ANDROID:
            from jnius import autoclass
            MediaPlayer = autoclass("android.media.MediaPlayer")
            self.mp = MediaPlayer()
            self.mp.setDataSource(path)
            self.mp.prepare()
            self.dur = self.mp.getDuration()
        else:
            from kivy.core.audio import SoundLoader
            self.mp = SoundLoader.load(path)
            if self.mp is None:
                raise RuntimeError("audio provider unavailable")
            self.dur = int((self.mp.length or 0) * 1000)

    def _resume(self):
        if IS_ANDROID:
            self.mp.start()
        else:
            self.mp.play()
            if self.pos:
                self.mp.seek(self.pos / 1000)
        self.playing = True
        self._tick = self._tick or Clock.schedule_interval(self._update, 0.15)
        self.on_change()

    def _pause(self):
        if IS_ANDROID:
            self.mp.pause()
        else:
            self.pos = int(self.mp.get_pos() * 1000)
            self.mp.stop()
        self.playing = False
        self.on_change()

    def _update(self, dt):
        if self.mp is None:
            return False
        if IS_ANDROID:
            self.pos = self.mp.getCurrentPosition()
            alive = self.mp.isPlaying()
        else:
            self.pos = int(self.mp.get_pos() * 1000)
            alive = self.mp.state == "play"
        if not alive and self.playing:           # дограло до кінця
            self.playing, self.pos = False, 0
            if IS_ANDROID:
                self.mp.seekTo(0)
        self.on_change()
        return True

    def seek(self, frac):
        if self.mp is None or not self.dur or not 0 <= frac <= 1:
            return
        ms = int(self.dur * frac)
        if IS_ANDROID:
            self.mp.seekTo(ms)
        else:
            self.mp.seek(ms / 1000)
        self.pos = ms
        self.on_change()

    def stop(self):
        if self._task and not self._task.done():
            self._task.cancel()
        if self._tick:
            self._tick.cancel()
            self._tick = None
        if self.mp is not None:
            try:
                if IS_ANDROID:
                    self.mp.stop(); self.mp.release()
                else:
                    self.mp.stop()
            except Exception:
                pass
        self.mp, self.key, self.playing, self.loading, self.pos = None, None, False, False, 0
        self.on_change()


# ---------------- перегляд фото / відео ----------------
class MediaView(ModalView):
    """Повноекранний переглядач: фото з pinch-zoom, відео з перемоткою, інше — інформація + збереження."""

    def __init__(self, path: Path, title="", **kw):
        super().__init__(size_hint=(1, 1), background_color=(0, 0, 0, 1), auto_dismiss=False, **kw)
        self.path = path
        root = BoxLayout(orientation="vertical")
        bar = BoxLayout(size_hint_y=None, height=dp(52), padding=dp(6), spacing=dp(6))
        back = Button(text="Назад", size_hint_x=None, width=dp(90))
        back.bind(on_release=lambda *a: self.close())
        self.msg = Label(text=title, shorten=True, shorten_from="right")
        save = Button(text="Зберегти", size_hint_x=None, width=dp(110))
        save.bind(on_release=self._save)
        for w in (back, self.msg, save):
            bar.add_widget(w)
        self.body = BoxLayout()
        root.add_widget(bar); root.add_widget(self.body)
        self.add_widget(root)
        self.video = None
        ext = path.suffix.lower()
        if ext in IMG:
            self._image()
        elif ext in VID:
            self._video()
        else:
            self.body.add_widget(Label(text=f"{path.name}\nПерегляд недоступний. Натисніть «Зберегти».", halign="center"))

    def _image(self):
        img = Image(source=str(self.path), allow_stretch=True, keep_ratio=True, size_hint=(None, None))
        holder = BoxLayout()
        sc = Scatter(do_rotation=False, scale_min=.8, scale_max=10, auto_bring_to_front=False,
                     size_hint=(None, None))
        sc.add_widget(img)
        holder.add_widget(sc)

        def fit(*a):
            if holder.width < 10 or not img.texture:
                return
            tw, th = img.texture.size
            k = min(holder.width / tw, holder.height / th)
            img.size = sc.size = (tw * k, th * k)
            sc.center = holder.center
        holder.bind(size=fit, pos=fit); img.bind(texture=fit)
        Clock.schedule_once(fit, .2)
        self.body.add_widget(holder)

    def _video(self):
        try:
            from kivy.uix.video import Video
            self.video = Video(source=str(self.path), state="play", options={"eos": "loop"})
        except Exception:
            self.body.add_widget(Label(text="Вбудований відеоплеєр недоступний."))
            return
        col = BoxLayout(orientation="vertical")
        col.add_widget(self.video)
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8), padding=dp(6))
        pp = Button(text="Пауза", size_hint_x=None, width=dp(100))
        slider = Slider(min=0, max=1, value=0)
        pp.bind(on_release=lambda *a: self._toggle(pp))
        self._dragging = False
        slider.bind(on_touch_down=lambda s, t: setattr(self, "_dragging", s.collide_point(*t.pos)) or False)

        def seek(s, t):
            if self._dragging and self.video and self.video.duration > 0:
                self.video.seek(s.value)
            self._dragging = False
        slider.bind(on_touch_up=seek)
        self.video.bind(position=lambda v, p: (not self._dragging) and v.duration > 0 and setattr(slider, "value", min(1, p / v.duration)))
        row.add_widget(pp); row.add_widget(slider)
        col.add_widget(row)
        self.body.add_widget(col)

    def _toggle(self, btn):
        if self.video.state == "play":
            self.video.state = "pause"; btn.text = "Грати"
        else:
            self.video.state = "play"; btn.text = "Пауза"

    def _save(self, *a):
        try:
            self.msg.text = "Збережено: " + save_to_downloads(self.path)
        except Exception as e:
            log.exception("save failed")
            self.msg.text = f"Не вдалося зберегти: {type(e).__name__}"

    def close(self):
        if self.video:
            self.video.state = "stop"
            self.video.unload()
        self.dismiss()
