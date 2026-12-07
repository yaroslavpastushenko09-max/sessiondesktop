"""Session Desktop для Android (Kivy + Telethon): перегляд власного акаунта через наявний .session."""
from __future__ import annotations
import os, sys, traceback, logging
from pathlib import Path

PRIVATE = Path(os.environ.get("ANDROID_PRIVATE") or (Path.home() / ".session_android"))
PRIVATE.mkdir(parents=True, exist_ok=True)
os.environ["APPDATA"] = str(PRIVATE)               # config.settings зберігає дані у приватній папці застосунку
sys.path.insert(0, str(Path(__file__).resolve().parent))

import asyncio                                      # noqa: E402
from logging.handlers import RotatingFileHandler    # noqa: E402

(PRIVATE / "logs").mkdir(exist_ok=True)
_h = RotatingFileHandler(PRIVATE / "logs" / "app.log", maxBytes=800_000, backupCount=2, encoding="utf-8")
_h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
logging.getLogger().addHandler(_h)
logging.getLogger().setLevel(logging.INFO)
logging.getLogger("telethon").setLevel(logging.WARNING)
log = logging.getLogger("app")

from kivy.app import App                            # noqa: E402
from kivy.base import ExceptionHandler, ExceptionManager   # noqa: E402
from kivy.clock import Clock                        # noqa: E402
from kivy.core.clipboard import Clipboard           # noqa: E402
from kivy.core.window import Window                 # noqa: E402
from kivy.lang import Builder                       # noqa: E402
from kivy.metrics import dp, sp                     # noqa: E402
from kivy.uix.boxlayout import BoxLayout            # noqa: E402
from kivy.uix.button import Button                  # noqa: E402
from kivy.uix.image import Image                    # noqa: E402
from kivy.uix.label import Label                    # noqa: E402
from kivy.uix.modalview import ModalView            # noqa: E402
from kivy.uix.popup import Popup                    # noqa: E402
from kivy.uix.recycleview import RecycleView        # noqa: E402
from kivy.uix.screenmanager import NoTransition, Screen, ScreenManager   # noqa: E402
from kivy.uix.scrollview import ScrollView          # noqa: E402
from kivy.uix.spinner import Spinner                # noqa: E402
from kivy.uix.textinput import TextInput            # noqa: E402

from config.settings import Settings, data_dir      # noqa: E402
from core.media_manager import MediaManager         # noqa: E402
from core.message_manager import MessageManager     # noqa: E402
from core.search_manager import SearchManager       # noqa: E402
from core.session_manager import SessionManager, inspect_session_file   # noqa: E402
from core.telegram_client import SessionInvalid, TelegramService         # noqa: E402
from core.util import NETWORK_ERRORS, date_label, fmt_iso               # noqa: E402
from database.database import Database              # noqa: E402
from database.models import MEDIA_LABELS            # noqa: E402
import widgets                                      # noqa: E402,F401  (реєструє Bubble/ChatRow)
from widgets import (ACCENT, BG, BG1, BG2, MUTED, TEXT, image_tex, measure)   # noqa: E402
from chatlayout import OPENABLE, THUMB_TYPES, build_layout   # noqa: E402
from media_ui import MediaView, VoicePlayer, pick_session, save_to_downloads, IS_ANDROID   # noqa: E402

Builder.load_string("""
<BubbleRV>:
    viewclass: 'Bubble'
    bar_width: dp(3)
    RecycleBoxLayout:
        default_size: None, None
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: 'vertical'
<ChatsRV>:
    viewclass: 'ChatRow'
    bar_width: dp(3)
    RecycleBoxLayout:
        default_size: None, None
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: 'vertical'
""")


class BubbleRV(RecycleView):
    pass


class ChatsRV(RecycleView):
    pass


def spawn(coro, on_error=None, on_done=None):
    task = asyncio.ensure_future(coro)

    def fin(t):
        if t.cancelled():
            return
        exc = t.exception()
        if exc is not None:
            log.error("task failed: %s", type(exc).__name__, exc_info=exc)
            if on_error:
                on_error(exc)
        elif on_done:
            on_done(t.result())
    task.add_done_callback(fin)
    return task


def human_error(exc) -> str:
    n = type(exc).__name__
    if isinstance(exc, NETWORK_ERRORS):
        return "Немає з'єднання з Telegram. Перевірте інтернет."
    if n == "FloodWaitError":
        return f"Telegram просить зачекати {getattr(exc, 'seconds', '?')} с."
    if n in ("ChannelPrivateError", "ChatForbiddenError"):
        return "Немає доступу до цього чату."
    return f"Помилка: {n}"


# ---------------- UI-хелпери ----------------
def mk_label(text="", size=15, color=TEXT, bold=False, halign="left", **kw):
    lb = Label(text=text, font_size=sp(size), color=color, bold=bold, halign=halign, valign="middle", **kw)
    lb.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
    return lb


def mk_btn(text, primary=False, **kw):
    return Button(text=text, background_normal="", background_down="", color=(1, 1, 1, 1),
                  background_color=ACCENT if primary else BG2, font_size=sp(15), **kw)


def mk_input(hint="", password=False, filt=None):
    return TextInput(hint_text=hint, password=password, multiline=False, input_filter=filt, font_size=sp(16),
                     background_color=BG2, foreground_color=TEXT, hint_text_color=MUTED, cursor_color=ACCENT,
                     padding=[dp(12), dp(12)], size_hint_y=None, height=dp(48))


def topbar(title_widget, *buttons):
    bar = BoxLayout(size_hint_y=None, height=dp(54), padding=[dp(6), dp(4)], spacing=dp(6))
    from kivy.graphics import Color, Rectangle
    with bar.canvas.before:
        Color(*BG1)
        rect = Rectangle(pos=bar.pos, size=bar.size)
    bar.bind(pos=lambda w, v: setattr(rect, "pos", v), size=lambda w, v: setattr(rect, "size", v))
    for b in buttons[:1]:
        bar.add_widget(b)
    bar.add_widget(title_widget)
    for b in buttons[1:]:
        bar.add_widget(b)
    return bar


# ---------------- список повідомлень (чат / результати пошуку) ----------------
class MessageList(BoxLayout):
    def __init__(self, with_dates=True, **kw):
        super().__init__(**kw)
        self.with_dates = with_dates
        self.rv = BubbleRV()
        self.add_widget(self.rv)
        self.msgs = []
        self._w = 0
        self.rv.bind(width=self._on_width)

    def _on_width(self, rv, w):
        if abs(w - self._w) > 2 and self.msgs:
            self._w = w
            Clock.unschedule(self._rebuild)
            Clock.schedule_once(self._rebuild, .2)

    def _rebuild(self, dt):
        self.rv.data = self.build_items(self.msgs)

    def item(self, m):
        app = App.get_running_app()
        nat = None
        tp = app.thumb_for(m) if m.media_type in THUMB_TYPES else None
        tex = image_tex(tp) if tp else None
        if tex is not None:
            nat = tex.size
        rt = ""
        if m.reply_to:
            r = app.db.get_message(m.chat_id, m.reply_to)
            if r:
                rt = (r.text or MEDIA_LABELS.get(r.media_type, ""))[:60]
        lay = build_layout(m, self.rv.width or Window.width, measure, sp(15), dp(1), nat=nat, reply_text=rt)
        return {"lay": lay, "m": m, "size_hint_y": None, "height": lay["h"] + dp(8), "key": m.msg_id}

    def build_items(self, msgs):
        items, last = [], None
        for m in msgs:
            if self.with_dates:
                day = date_label(m.date)
                if day != last:
                    last = day
                    items.append({"lay": {"kind": "date", "h": dp(36), "text": day}, "m": None,
                                  "size_hint_y": None, "height": dp(36), "key": f"d{day}"})
            items.append(self.item(m))
        return items

    def set_messages(self, msgs):
        self.msgs = list(msgs)
        self.rv.data = self.build_items(self.msgs)

    def total_height(self):
        return sum(i["height"] for i in self.rv.data)

    def scroll_bottom(self):
        for t in (0, .15, .5):
            Clock.schedule_once(lambda dt: setattr(self.rv, "scroll_y", 0), t)

    def scroll_top(self):
        for t in (0, .15, .5):
            Clock.schedule_once(lambda dt: setattr(self.rv, "scroll_y", 1), t)

    def scroll_to(self, msg_id):
        H, h, cum = self.total_height(), self.rv.height, 0
        for it in self.rv.data:
            if it.get("key") == msg_id:
                off = max(0, min(cum - (h - it["height"]) / 2, max(H - h, 1)))
                y = 1 - off / max(H - h, 1)
                for t in (0, .15, .5):
                    Clock.schedule_once(lambda dt, y=y: setattr(self.rv, "scroll_y", y), t)
                return
            cum += it["height"]

    def update_item(self, chat_id, msg_id):
        for i, it in enumerate(self.rv.data):
            m = it.get("m")
            if m is not None and m.msg_id == msg_id and m.chat_id == chat_id:
                self.rv.data[i] = self.item(m)
                self.rv.refresh_from_data()
                return

    def redraw_visible(self):
        lm = self.rv.layout_manager
        if lm:
            for w in lm.children:
                w.redraw()


# ---------------- екрани ----------------
class LoginScreen(Screen):
    def __init__(self, app, **kw):
        super().__init__(name="login", **kw)
        self.app_ = app
        self.svc = None
        self.creds = None
        self.session_path = ""
        sv = ScrollView()
        col = BoxLayout(orientation="vertical", padding=dp(22), spacing=dp(12), size_hint_y=None)
        col.bind(minimum_height=col.setter("height"))
        col.add_widget(mk_label("Session Desktop", 26, TEXT, True, "center", size_hint_y=None, height=dp(60)))
        col.add_widget(mk_label("Відкрийте свій акаунт Telegram через наявний файл .session (Telethon). "
                                "Повторна авторизація не потрібна.", 14, MUTED, False, "center", size_hint_y=None, height=dp(64)))
        self.saved = Spinner(text="Збережені сесії…", values=[], size_hint_y=None, height=dp(44),
                             background_normal="", background_color=BG2, font_size=sp(14))
        self.saved.bind(text=self._pick_saved)
        col.add_widget(self.saved)
        self.api_id = mk_input("API ID", filt="int")
        self.api_hash = mk_input("API HASH (32 символи)", password=True)
        self.path_lbl = mk_label("Файл .session не вибрано", 13, MUTED, size_hint_y=None, height=dp(40))
        pick = mk_btn("Вибрати файл .session", size_hint_y=None, height=dp(50))
        pick.bind(on_release=self._pick)
        self.connect_btn = mk_btn("Підключити", True, size_hint_y=None, height=dp(54))
        self.connect_btn.bind(on_release=self._connect)
        self.status = mk_label("", 14, MUTED, False, "center", size_hint_y=None, height=dp(70))
        self.info = mk_label("", 16, TEXT, True, "center", size_hint_y=None, height=dp(80))
        self.open_btn = mk_btn("Перейти в Telegram", True, size_hint_y=None, height=dp(56), opacity=0, disabled=True)
        self.open_btn.bind(on_release=self._open)
        warn = mk_label("Файл .session дає повний доступ до акаунта. Він копіюється лише у приватну пам'ять цього "
                        "застосунку і нікуди не відправляється. Не використовуйте цю ж сесію одночасно на іншому "
                        "пристрої з іншої IP-адреси — Telegram може її анулювати. API ID/HASH: my.telegram.org/apps",
                        12, MUTED, size_hint_y=None, height=dp(120))
        for w in (self.api_id, self.api_hash, self.path_lbl, pick, self.connect_btn, self.status, self.info,
                  self.open_btn, warn):
            col.add_widget(w)
        sv.add_widget(col)
        self.add_widget(sv)

    def on_pre_enter(self, *a):
        items = self.app_.sessions.list()
        self.saved.values = [f"{e['name']} — {Path(e['path']).name}" for e in items]
        last = next((e for e in items if e["path"] == self.app_.settings.get("last_session")), None)
        if last and not self.api_id.text:
            self._fill(last)

    def _fill(self, e):
        self.api_id.text = str(e["api_id"])
        self.api_hash.text = self.app_.sessions.api_hash(e)
        self._set_path(e["path"])

    def _pick_saved(self, spinner, text):
        for e in self.app_.sessions.list():
            if text.startswith(e["name"]):
                self._fill(e)

    def _set_path(self, p):
        self.session_path = p
        self.path_lbl.text = f"Файл: {Path(p).name}" if p else "Файл .session не вибрано"
        self.path_lbl.color = TEXT if p else MUTED

    def _pick(self, *a):
        self.status.text = ""
        try:
            pick_session(self.app_.sessions_dir, self._picked)
        except Exception as e:
            log.exception("pick")
            self.status.text = f"Не вдалося відкрити вибір файлу: {type(e).__name__}"

    def _picked(self, path, err):
        if err:
            self.status.text, self.status.color = err, (0.94, 0.42, 0.42, 1)
        elif path:
            self._set_path(path)
            self.status.text, self.status.color = "Файл вибрано.", MUTED

    def _err(self, text):
        self.status.text, self.status.color = text, (0.94, 0.42, 0.42, 1)
        self.connect_btn.disabled = False

    def _connect(self, *a):
        self.open_btn.opacity, self.open_btn.disabled, self.info.text = 0, True, ""
        ok, msg = inspect_session_file(self.session_path)
        if not ok:
            return self._err(msg)
        h = self.api_hash.text.strip()
        if not self.api_id.text.strip() or len(h) != 32:
            return self._err("Вкажіть API ID та API HASH (32 символи).")
        self.connect_btn.disabled = True
        self.status.text, self.status.color = "Підключення до Telegram…", MUTED
        spawn(self._do(self.session_path, int(self.api_id.text), h), on_error=lambda e: self._err(human_error(e)))

    async def _do(self, path, api_id, h):
        if self.svc:
            await self.svc.disconnect()
        svc = TelegramService(api_id, h, path)
        try:
            await asyncio.wait_for(svc.connect(), 45)
        except SessionInvalid as e:
            return self._err(f"{e}\nАвторизуйте акаунт офіційним способом і виберіть оновлений файл.")
        except (asyncio.TimeoutError,) + NETWORK_ERRORS:
            await svc.disconnect()
            return self._err("Не вдалося з'єднатися з Telegram. Перевірте інтернет.")
        except Exception as e:
            await svc.disconnect()
            return self._err(f"Помилка підключення: {type(e).__name__}. Перевірте API ID/HASH.")
        self.svc, self.creds = svc, (path, api_id, h)
        i = svc.me_info()
        self.info.text = f"{i['name']}\n{'@' + i['username'] if i['username'] else 'без username'}   ID {i['id']}"
        self.status.text, self.status.color = "Сесія дійсна. Повторна авторизація не потрібна.", (0.3, 0.76, 0.54, 1)
        self.connect_btn.disabled = False
        self.open_btn.opacity, self.open_btn.disabled = 1, False

    def _open(self, *a):
        svc, self.svc = self.svc, None
        self.app_.on_connected(svc, svc.me_info(), *self.creds)


class ChatsScreen(Screen):
    FILTERS = [("Усі", "all"), ("Особисті", "user"), ("Групи", "group"), ("Канали", "channel"), ("Боти", "bot"),
               ("Непрочитані", "unread"), ("Архів", "archive")]

    def __init__(self, app, **kw):
        super().__init__(name="chats", **kw)
        self.app_, self.kind, self.query = app, "all", ""
        root = BoxLayout(orientation="vertical")
        self.title = mk_label("Чати", 20, TEXT, True)
        b_search = mk_btn("Пошук", size_hint_x=None, width=dp(84))
        b_me = mk_btn("Профіль", size_hint_x=None, width=dp(92))
        b_menu = mk_btn("Ще", size_hint_x=None, width=dp(64))
        b_search.bind(on_release=lambda *a: app.open_search())
        b_me.bind(on_release=lambda *a: app.show_profile(app.svc.me.id))
        b_menu.bind(on_release=lambda *a: app.settings_popup())
        root.add_widget(topbar(self.title, Widget_placeholder(), b_search, b_me, b_menu))
        self.search = mk_input("Пошук серед чатів…")
        self.search.bind(text=self._q)
        root.add_widget(self.search)
        chips = ScrollView(size_hint_y=None, height=dp(46), do_scroll_y=False)
        row = BoxLayout(size_hint_x=None, spacing=dp(6), padding=[dp(8), dp(4)])
        row.bind(minimum_width=row.setter("width"))
        self.chips = {}
        for label, key in self.FILTERS:
            b = mk_btn(label, key == "all", size_hint=(None, 1), width=dp(24) + len(label) * dp(9))
            b.bind(on_release=lambda w, k=key: self.set_kind(k))
            self.chips[key] = b
            row.add_widget(b)
        chips.add_widget(row)
        root.add_widget(chips)
        self.rv = ChatsRV()
        root.add_widget(self.rv)
        self.status = mk_label("", 12, MUTED, size_hint_y=None, height=dp(22))
        root.add_widget(self.status)
        self.add_widget(root)

    def _q(self, w, t):
        self.query = t.strip().lower()
        self.refresh()

    def set_kind(self, k):
        self.kind = k
        for key, b in self.chips.items():
            b.background_color = ACCENT if key == k else BG2
        self.refresh()

    def refresh(self):
        a = self.app_
        def ok(d):
            if (self.kind == "archive") != d.archived:
                return False
            if self.kind in ("user", "group", "channel", "bot") and d.kind != self.kind:
                return False
            if self.kind == "unread" and not d.unread:
                return False
            return not self.query or self.query in d.title.lower() or self.query in d.username.lower()
        rows = sorted((d for d in a.dialogs.values() if ok(d)), key=lambda d: (not d.pinned, -d.last_date))
        self.rv.data = [{"dlg": d, "avatar": a.avatars.get(d.id), "size_hint_y": None, "height": dp(76)} for d in rows]

    def refresh_avatar(self, cid):
        self.refresh()


def Widget_placeholder():
    from kivy.uix.widget import Widget
    return Widget(size_hint_x=None, width=0)


class ChatScreen(Screen):
    PAGE, MAX_KEEP, TRIM = 50, 1500, 1000

    def __init__(self, app, **kw):
        super().__init__(name="chat", **kw)
        self.app_ = app
        self.dlg = None
        self.msgs, self.has_older, self.has_newer = [], False, False
        self.busy, self.token, self.suppress, self.gen = False, 0, True, 0
        root = BoxLayout(orientation="vertical")
        back = mk_btn("Назад", size_hint_x=None, width=dp(78))
        back.bind(on_release=lambda *a: app.go_back())
        self.title = mk_label("", 17, TEXT, True, shorten=True, shorten_from="right")
        b_media = mk_btn("Медіа", size_hint_x=None, width=dp(74))
        b_search = mk_btn("Пошук", size_hint_x=None, width=dp(80))
        b_info = mk_btn("Інфо", size_hint_x=None, width=dp(66))
        b_media.bind(on_release=lambda *a: self.media_menu())
        b_search.bind(on_release=lambda *a: app.open_search(self.dlg))
        b_info.bind(on_release=lambda *a: self.dlg and app.show_profile(self.dlg.id))
        root.add_widget(topbar(self.title, back, b_media, b_search, b_info))
        self.list = MessageList(True)
        self.list.rv.bind(scroll_y=self._on_scroll)
        root.add_widget(self.list)
        bar = BoxLayout(size_hint_y=None, height=dp(38), padding=[dp(8), 0], spacing=dp(6))
        self.info = mk_label("", 12, MUTED)
        b_first = mk_btn("На початок", size_hint_x=None, width=dp(104))
        b_last = mk_btn("Вниз", size_hint_x=None, width=dp(70))
        b_first.bind(on_release=lambda *a: self.go("first"))
        b_last.bind(on_release=lambda *a: self.go("latest"))
        for w in (self.info, b_first, b_last):
            bar.add_widget(w)
        root.add_widget(bar)
        self.add_widget(root)

    def media_menu(self):
        if not self.dlg:
            return
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(10))
        pop = Popup(title="Усі медіа чату", content=box, size_hint=(.85, None), height=dp(460),
                    separator_color=ACCENT)
        for label, kind in [("Фото", "photo"), ("Відео", "video"), ("Голосові повідомлення", "voice"),
                            ("Відеоповідомлення (кружечки)", "video_note"), ("Аудіо", "audio"),
                            ("Документи", "document"), ("GIF", "gif")]:
            b = mk_btn(label)
            b.bind(on_release=lambda w, k=kind: (pop.dismiss(), self.app_.open_search(self.dlg, media=k)))
            box.add_widget(b)
        pop.open()

    # ----- завантаження -----
    def open(self, dlg, jump=None):
        self.token += 1
        self.dlg, self.msgs = dlg, []
        self.has_older = self.has_newer = False
        self.busy = False
        self.title.text = dlg.title
        self.info.text = ""
        self.app_.voice.stop()
        self.list.set_messages([])
        spawn(self._start(self.token, jump), on_error=lambda e: self.app_.toast(human_error(e)))

    async def _start(self, token, jump):
        await self._load("around" if jump else "latest", jump)
        if token != self.token:
            return
        dlg = self.dlg
        self.info.text = "Завантаження повної історії…"
        try:
            total = await self.app_.mm.sync_all(dlg.id, dlg.title, lambda n: self._sync(token, n),
                                                lambda: token != self.token)
            if token == self.token:
                self.info.text = f"Історію завантажено повністю: {total}"
        except Exception as e:
            if token == self.token:
                self.info.text = ""
                self.app_.toast("Повну історію не вдалося догрузити: " + human_error(e))

    def _sync(self, token, n):
        if token == self.token:
            self.info.text = f"Завантаження повної історії: {n}"

    def go(self, mode):
        if self.dlg:
            spawn(self._load(mode), on_error=lambda e: self.app_.toast(human_error(e)))

    async def _load(self, mode, target=None):
        if not self.dlg or (self.busy and mode in ("older", "newer")):
            return
        if mode in ("latest", "first", "around"):
            self.gen += 1                        # скасовує результати попередніх запитів
        mm, d, tok, gen = self.app_.mm, self.dlg, self.token, self.gen
        self.busy = True
        try:
            if mode == "latest":
                msgs, cached = await mm.latest(d.id, d.title, self.PAGE)
            elif mode == "older":
                msgs, cached = await mm.older(d.id, self.msgs[0].msg_id, d.title, self.PAGE)
            elif mode == "newer":
                msgs, cached = await mm.newer(d.id, self.msgs[-1].msg_id, d.title, self.PAGE)
            elif mode == "first":
                msgs, cached = await mm.first(d.id, d.title, self.PAGE)
            else:
                msgs, cached = await mm.around(d.id, target, d.title, self.PAGE)
            if tok != self.token or gen != self.gen:
                return
            if cached:
                self.app_.toast("Немає з'єднання — показано збережену копію.")
            self._merge(msgs, mode, target)
        finally:
            self.busy = False

    def _merge(self, fetched, mode, target):
        n, rv, lst = len(fetched), self.list.rv, self.list
        H, h = lst.total_height(), rv.height
        off_bottom = rv.scroll_y * max(H - h, 0)
        off_top = (1 - rv.scroll_y) * max(H - h, 0)
        if mode in ("latest", "first", "around"):
            self.msgs = list(fetched)
        else:
            dct = {m.msg_id: m for m in self.msgs}
            dct.update({m.msg_id: m for m in fetched})
            self.msgs = [dct[k] for k in sorted(dct)]
        if mode == "latest":
            self.has_newer, self.has_older = False, n >= self.PAGE
        elif mode == "first":
            self.has_older, self.has_newer = False, n >= self.PAGE
        elif mode == "around":
            self.has_older = self.has_newer = True
        elif mode == "older":
            self.has_older = n >= self.PAGE
            if len(self.msgs) > self.MAX_KEEP:
                self.msgs, self.has_newer = self.msgs[:self.TRIM], True
        else:
            self.has_newer = n >= self.PAGE
            if len(self.msgs) > self.MAX_KEEP:
                self.msgs, self.has_older = self.msgs[-self.TRIM:], True
        self.suppress = True
        lst.set_messages(self.msgs)
        if mode == "latest":
            lst.scroll_bottom()
        elif mode == "first":
            lst.scroll_top()
        elif mode == "around":
            lst.scroll_to(target)
        else:
            H2 = lst.total_height()

            def fix(dt):
                if mode == "older":
                    rv.scroll_y = max(0, min(1, off_bottom / max(H2 - h, 1)))
                else:
                    rv.scroll_y = max(0, min(1, 1 - off_top / max(H2 - h, 1)))
            for t in (0, .15):
                Clock.schedule_once(fix, t)
        Clock.schedule_once(self._release, .8)

    def _release(self, dt):
        self.suppress = False
        self._on_scroll(self.list.rv, self.list.rv.scroll_y)

    def _on_scroll(self, rv, y):
        if self.suppress or self.busy or not self.msgs:
            return
        short = self.list.total_height() <= rv.height
        if (y > 0.97 or short) and self.has_older:
            self.go("older")
        elif (y < 0.03 or short) and self.has_newer:
            self.go("newer")


class SearchScreen(Screen):
    SCOPES = ["У всіх чатах", "У цьому чаті"]
    TYPES = [("Будь-які", "any")] + [(MEDIA_LABELS[k], k) for k in
                                      ("photo", "video", "voice", "video_note", "audio", "document", "pdf", "gif", "sticker")]

    def __init__(self, app, **kw):
        super().__init__(name="search", **kw)
        self.app_, self.chat = app, None
        root = BoxLayout(orientation="vertical")
        back = mk_btn("Назад", size_hint_x=None, width=dp(78))
        back.bind(on_release=lambda *a: app.go_back())
        self.title = mk_label("Пошук", 18, TEXT, True)
        root.add_widget(topbar(self.title, back))
        form = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(200), padding=dp(8), spacing=dp(6))
        self.q = mk_input("Слова або фраза")
        self.q.bind(on_text_validate=lambda *a: self.run())
        row = BoxLayout(spacing=dp(6), size_hint_y=None, height=dp(44))
        self.scope = Spinner(text=self.SCOPES[0], values=self.SCOPES, background_normal="", background_color=BG2)
        self.type = Spinner(text="Будь-які", values=[t[0] for t in self.TYPES], background_normal="", background_color=BG2)
        row.add_widget(self.scope); row.add_widget(self.type)
        self.author = mk_input("Автор (ім'я або @username, необов'язково)")
        go = mk_btn("Шукати", True, size_hint_y=None, height=dp(48))
        go.bind(on_release=lambda *a: self.run())
        for w in (self.q, row, self.author, go):
            form.add_widget(w)
        root.add_widget(form)
        self.status = mk_label("Довге натискання на повідомленні — меню (перейти до повідомлення тощо).", 12, MUTED,
                               size_hint_y=None, height=dp(36))
        root.add_widget(self.status)
        self.list = MessageList(False)
        root.add_widget(self.list)
        self.add_widget(root)

    def prepare(self, chat=None, media=None):
        self.chat = chat
        self.scope.text = self.SCOPES[1] if chat else self.SCOPES[0]
        self.title.text = f"Пошук: {chat.title}" if chat else "Пошук"
        if media:
            self.type.text = MEDIA_LABELS.get(media, "Будь-які")
            self.q.text = ""
            self.run()

    def run(self):
        q, a = self.q.text.strip(), self.app_
        kind = dict(self.TYPES).get(self.type.text, "any")
        in_chat = self.scope.text == self.SCOPES[1] and self.chat is not None
        if not in_chat and not q:
            self.status.text = "Для пошуку по всіх чатах введіть слово або фразу."
            return
        self.status.text = "Пошук…"
        spawn(self._run(q, self.chat.id if in_chat else None, self.author.text.strip(), None if kind == "any" else kind),
              on_error=lambda e: setattr(self.status, "text", human_error(e)))

    async def _run(self, q, chat_id, author, media):
        res, err = await self.app_.search_mgr.search(q, chat_id, author, None, None, media, limit=200)
        self.list.set_messages(res)
        self.list.scroll_top()
        note = " (сервер недоступний — лише локальний індекс)" if err else ""
        self.status.text = f"Знайдено: {len(res)}{note}. Довге натискання — перейти до повідомлення."


class ProfileScreen(Screen):
    def __init__(self, app, **kw):
        super().__init__(name="profile", **kw)
        self.app_ = app
        root = BoxLayout(orientation="vertical")
        back = mk_btn("Назад", size_hint_x=None, width=dp(78))
        back.bind(on_release=lambda *a: app.go_back())
        root.add_widget(topbar(mk_label("Профіль", 18, TEXT, True), back))
        self.avatar = Image(size_hint_y=None, height=dp(140))
        self.name = mk_label("", 20, TEXT, True, "center", size_hint_y=None, height=dp(40))
        sv = ScrollView()
        self.body = mk_label("", 15, TEXT, size_hint_y=None)
        self.body.bind(texture_size=lambda w, s: setattr(w, "height", s[1] + dp(20)))
        sv.add_widget(self.body)
        for w in (self.avatar, self.name, sv):
            root.add_widget(w)
        self.add_widget(root)

    def show(self, entity_id):
        self.avatar.source, self.name.text, self.body.text = "", "", "Завантаження…"

        async def go():
            info = await self.app_.svc.profile(entity_id)
            self.name.text = info["title"] or "—"
            lines = []
            if info["type"] == "User":
                lines += [f"Ім'я: {info['first_name']}", f"Прізвище: {info['last_name']}"]
            lines += [f"Username: @{info['username']}" if info["username"] else "Username: —", f"ID: {info['id']}"]
            if info["type"] == "User":
                lines.append(f"Телефон: {info['phone'] or 'недоступний'}")
            if info.get("about"):
                lines.append(f"\nОпис:\n{info['about']}")
            if info.get("members") is not None:
                lines.append(f"Учасників: {info['members']}")
            if info.get("link"):
                lines.append(f"Посилання: {info['link']}")
            if info.get("admins"):
                lines.append("\nАдміністратори:\n" + "\n".join(
                    a["name"] + (f" (@{a['username']})" if a["username"] else "") for a in info["admins"]))
            self.body.text = "\n".join(lines)
            p = await self.app_.svc.avatar(entity_id)
            if p:
                self.avatar.source = str(p)
        spawn(go(), on_error=lambda e: setattr(self.body, "text", "Профіль недоступний: " + human_error(e)))


# ---------------- застосунок ----------------
class SessionApp(App):
    title = "Session Desktop"

    def build(self):
        Window.clearcolor = BG
        Window.softinput_mode = "below_target"
        self.settings = Settings()
        self.sessions = SessionManager(self.settings)
        self.sessions_dir = PRIVATE / "sessions"
        self.svc = self.db = self.mm = self.search_mgr = self.media = None
        self.dialogs, self.avatars = {}, {}
        self._asked_av, self._asked_th, self._thumb_ok = set(), set(), set()
        self.voice = VoicePlayer(None, self.on_voice_change, self.toast)
        self.history = ["login"]
        self.sm = ScreenManager(transition=NoTransition())
        self.s_login, self.s_chats = LoginScreen(self), ChatsScreen(self)
        self.s_chat, self.s_search, self.s_profile = ChatScreen(self), SearchScreen(self), ProfileScreen(self)
        for s in (self.s_login, self.s_chats, self.s_chat, self.s_search, self.s_profile):
            self.sm.add_widget(s)
        self.sm.current = "login"
        Window.bind(on_keyboard=self._on_key)
        return self.sm

    def on_pause(self):
        return True

    # ----- навігація -----
    def goto(self, name):
        if self.sm.current != name:
            self.history.append(name)
            self.sm.current = name

    def go_back(self):
        if len(self.history) > 1:
            self.history.pop()
        name = self.history[-1]
        if name == "login":
            name = "chats"
        if self.sm.current == "chat":
            self.voice.stop()
        self.sm.current = name

    def _on_key(self, win, key, *a):
        if key == 27:
            if self.sm.current in ("chats", "login"):
                return False
            self.go_back()
            return True
        return False

    # ----- підключення -----
    def on_connected(self, svc, info, path, api_id, api_hash):
        self.sessions.remember(info["name"] or str(info["id"]), path, api_id, api_hash)
        self.svc = svc
        svc.on_status = self.toast
        self.db = Database(data_dir() / f"cache_{info['id']}.db")
        self.mm, self.search_mgr = MessageManager(svc, self.db), SearchManager(svc, self.db)
        self.media = MediaManager(svc, self.settings)
        self.voice.media = self.media
        self.dialogs.clear(); self.avatars.clear(); self._asked_av.clear()
        self.history = ["chats"]
        self.sm.current = "chats"
        spawn(self.load_dialogs(), on_error=lambda e: self.toast(human_error(e)))
        Clock.schedule_interval(lambda dt: spawn(self.load_dialogs(), on_error=lambda e: None), 300)

    async def load_dialogs(self):
        n = 0
        self.s_chats.status.text = "Завантаження чатів…"
        async for batch in self.svc.dialogs_batched(100):
            for d in batch:
                self.dialogs[d.id] = d
            n += len(batch)
            self.s_chats.status.text = f"Завантажено чатів: {n}…"
            self.s_chats.refresh()
        self.s_chats.status.text = f"Чатів: {n}"

    # ----- чати / пошук / профіль -----
    def open_chat(self, cid, jump=None):
        d = self.dialogs.get(cid)
        if d is None:
            return self.toast("Цього чату немає у списку.")
        self.goto("chat")
        self.s_chat.open(d, jump)

    def open_search(self, chat=None, media=None):
        self.goto("search")
        self.s_search.prepare(chat, media)

    def show_profile(self, eid):
        self.goto("profile")
        self.s_profile.show(eid)

    # ----- мініатюри / аватари -----
    def thumb_for(self, m):
        k = (m.chat_id, m.msg_id)
        if k in self._thumb_ok:
            return str(self.media.thumb_path(*k))
        p = self.media.thumb_path(*k)
        if p.exists():
            self._thumb_ok.add(k)
            return str(p)
        return None

    def request_thumb(self, m):
        k = (m.chat_id, m.msg_id)
        if k in self._asked_th or self.media is None:
            return
        self._asked_th.add(k)

        async def go():
            p = await self.media.thumbnail(*k)
            if p:
                self._thumb_ok.add(k)
                for lst in (self.s_chat.list, self.s_search.list):
                    lst.update_item(m.chat_id, m.msg_id)
        spawn(go(), on_error=lambda e: None)

    def request_avatar(self, cid):
        if cid in self._asked_av or self.svc is None:
            return
        self._asked_av.add(cid)

        async def go():
            p = await self.svc.avatar(cid)
            self.avatars[cid] = str(p) if p else ""
            self.s_chats.refresh_avatar(cid)
        spawn(go(), on_error=lambda e: None)

    # ----- медіа -----
    def on_voice_change(self):
        self.s_chat.list.redraw_visible()
        self.s_search.list.redraw_visible()

    def on_media_tap(self, m, frac):
        if m.media_type in ("voice", "audio"):
            cur = self.voice.state(m)[0]
            if frac >= 0 and cur and not self.voice.loading:
                self.voice.seek(frac)
            else:
                self.voice.toggle(m)
        elif m.media_type in OPENABLE:
            spawn(self.open_media(m), on_error=lambda e: self.toast(human_error(e)))

    async def open_media(self, m, save=False):
        lb = mk_label("Завантаження…", 16, TEXT, False, "center")
        pop = Popup(title=MEDIA_LABELS.get(m.media_type, "Файл"), content=lb, size_hint=(.8, None), height=dp(150))
        pop.open()
        task = asyncio.current_task()
        pop.bind(on_dismiss=lambda *a: task.cancel() if not task.done() else None)

        def prog(done, total):
            if total:
                lb.text = f"Завантаження… {int(done * 100 / total)}%"
        try:
            path = await self.media.download(m.chat_id, m.msg_id, None, prog)
        except BaseException:
            pop.dismiss()
            raise
        pop.dismiss()
        if save:
            self.toast("Збережено: " + save_to_downloads(Path(path)))
        else:
            MediaView(Path(path), m.media_name or MEDIA_LABELS.get(m.media_type, "")).open()

    def message_menu(self, m):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(10))
        pop = Popup(title=f"Повідомлення #{m.msg_id}", content=box, size_hint=(.88, None), height=dp(470),
                    separator_color=ACCENT)

        def add(text, fn, enabled=True):
            b = mk_btn(text, disabled=not enabled)
            b.bind(on_release=lambda *a: (pop.dismiss(), fn()))
            box.add_widget(b)
        add("Копіювати текст", lambda: Clipboard.copy(m.text), bool(m.text))
        add("Копіювати ID повідомлення", lambda: Clipboard.copy(str(m.msg_id)))
        add("Копіювати посилання", lambda: spawn(self._copy_link(m), on_error=lambda e: self.toast(human_error(e))))
        add("Перейти до повідомлення в чаті", lambda: self.open_chat(m.chat_id, m.msg_id))
        if m.reply_to:
            add("Перейти до оригіналу (відповідь)", lambda: self.open_chat(m.chat_id, m.reply_to))
        add("Профіль автора", lambda: self.show_profile(m.sender_id), bool(m.sender_id))
        add("Зберегти вкладення у Завантаження",
            lambda: spawn(self.open_media(m, True), on_error=lambda e: self.toast(human_error(e))),
            m.media_type in OPENABLE)
        pop.open()

    async def _copy_link(self, m):
        d = self.dialogs.get(m.chat_id)
        link = await self.svc.message_link(m.chat_id, m.msg_id, d.username if d else "")
        if link:
            Clipboard.copy(link)
            self.toast("Посилання скопійовано.")
        else:
            self.toast("Telegram не надає посилання на це повідомлення.")

    # ----- налаштування -----
    def settings_popup(self):
        box = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(12))
        pop = Popup(title="Налаштування", content=box, size_hint=(.88, None), height=dp(400), separator_color=ACCENT)

        def add(text, fn, primary=False):
            b = mk_btn(text, primary)
            b.bind(on_release=lambda *a: (pop.dismiss(), fn()))
            box.add_widget(b)
        add("Оновити чати", lambda: spawn(self.load_dialogs(), on_error=lambda e: self.toast(human_error(e))))
        add("Очистити кеш медіа", self._clear_cache)
        add("Видалити всі локальні дані", self._wipe)
        add("Від'єднати акаунт", lambda: spawn(self.disconnect(), on_error=lambda e: None), True)
        box.add_widget(mk_label("Від'єднання лише закриває з'єднання у застосунку. Сесія в Telegram не завершується.",
                                12, MUTED, size_hint_y=None, height=dp(60)))
        pop.open()

    def _clear_cache(self):
        self.media.clear_cache()
        self._thumb_ok.clear(); self._asked_th.clear()
        self.toast("Кеш медіа очищено.")

    def _wipe(self):
        import shutil
        self.db.clear_all()
        self.media.clear_cache(keep_avatars=False)
        shutil.rmtree(self.sessions_dir, ignore_errors=True)
        self.settings.set("sessions", [], save=False)
        self.settings.set("last_session", "")
        self.toast("Локальні дані видалено (включно з копіями .session).")

    async def disconnect(self):
        self.voice.stop()
        if self.svc:
            await self.svc.disconnect()
        if self.db:
            self.db.close()
        self.svc = self.db = None
        self.history = ["login"]
        self.sm.current = "login"

    def toast(self, text):
        mv = ModalView(size_hint=(.9, None), height=dp(64), auto_dismiss=True, background_color=(0, 0, 0, .8),
                       pos_hint={"center_x": .5, "y": .06})
        mv.add_widget(mk_label(text, 14, TEXT, False, "center"))
        mv.open()
        Clock.schedule_once(lambda dt: mv.dismiss(), 3)


class CrashHandler(ExceptionHandler):
    def handle_exception(self, inst):
        log.error("UNHANDLED", exc_info=inst)
        try:
            txt = "".join(traceback.format_exception(type(inst), inst, inst.__traceback__))[-900:]
            Clock.schedule_once(lambda dt: Popup(title="Помилка", content=mk_label(f"{type(inst).__name__}: {inst}\n\n{txt}\n\nЛог: {PRIVATE / 'logs' / 'app.log'}", 11),
                                                  size_hint=(.95, .8)).open())
        except Exception:
            pass
        return ExceptionManager.PASS


ExceptionManager.add_handler(CrashHandler())

if __name__ == "__main__":
    try:
        asyncio.run(SessionApp().async_run(async_lib="asyncio"))
    except Exception:
        log.exception("fatal")
        raise
