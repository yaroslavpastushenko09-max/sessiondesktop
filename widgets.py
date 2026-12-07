"""Kivy-віджети: бульбашки повідомлень та рядки чатів (малюються на canvas, віртуалізовані через RecycleView)."""
from __future__ import annotations
import logging, time
from collections import OrderedDict
from kivy.app import App
from kivy.core.image import Image as CoreImage
from kivy.core.text import Label as CoreLabel
from kivy.factory import Factory
from kivy.graphics import Color, Ellipse, Rectangle, RoundedRectangle, Triangle
from kivy.metrics import dp, sp
from kivy.uix.recycleview.views import RecycleDataViewBehavior
from kivy.uix.widget import Widget
from core.util import fmt_dialog_date, fmt_duration
from chatlayout import THUMB_TYPES

log = logging.getLogger(__name__)
BG, BG1, BG2 = (0.078, 0.086, 0.106, 1), (0.106, 0.118, 0.145, 1), (0.145, 0.165, 0.204, 1)
BUBBLE_IN, BUBBLE_OUT = (0.137, 0.157, 0.2, 1), (0.122, 0.31, 0.612, 1)
TEXT, MUTED, ACCENT = (0.9, 0.914, 0.937, 1), (0.545, 0.576, 0.639, 1), (0.231, 0.51, 0.965, 1)
COLORS = {"text": TEXT, "muted": MUTED, "danger": (0.94, 0.42, 0.42, 1), "ok": (0.3, 0.76, 0.54, 1),
          "purple": (0.77, 0.42, 1, 1), "accent": ACCENT}
AVATAR = [(0.88, 0.44, 0.46, 1), (0.93, 0.66, 0.42, 1), (0.65, 0.58, 0.9, 1), (0.48, 0.78, 0.38, 1),
          (0.43, 0.79, 0.8, 1), (0.4, 0.67, 0.87, 1), (0.93, 0.48, 0.68, 1)]

_tex: OrderedDict = OrderedDict()
_img: OrderedDict = OrderedDict()


def _lru(cache, key, make, limit):
    v = cache.get(key)
    if v is not None:
        cache.move_to_end(key)
        return v
    v = make()
    if v is not None:
        cache[key] = v
        if len(cache) > limit:
            cache.popitem(last=False)
    return v


def text_tex(text, size, color=TEXT, width=None, bold=False, halign="left"):
    def make():
        l = CoreLabel(text=text, font_size=size, bold=bold, color=color, halign=halign,
                      text_size=(width, None) if width else (None, None))
        l.refresh()
        return l.texture
    return _lru(_tex, (text, round(size, 1), color, width and round(width), bold, halign), make, 400) if text else None


def measure(text, width, size, bold=False):
    """(ширина, висота) тексту з переносами у межах width."""
    if not text:
        return 0, 0
    nat = CoreLabel(text=text, font_size=size, bold=bold)
    nat.refresh()
    wrapped = CoreLabel(text=text, font_size=size, bold=bold, text_size=(width, None))
    wrapped.refresh()
    return min(nat.texture.width, width), wrapped.texture.height


def image_tex(path):
    def make():
        try:
            return CoreImage(str(path)).texture
        except Exception:
            return None
    return _lru(_img, str(path), make, 80) if path else None


def crop_cover(tex, w, h):
    tw, th = tex.size
    k = max(w / tw, h / th)
    cw, ch = w / k, h / k
    return tex.get_region((tw - cw) / 2, (th - ch) / 2, cw, ch)


class TapMixin:
    LONG = 0.5

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            touch.ud[id(self)] = (touch.pos, time.time())
        return False

    def on_touch_up(self, touch):
        st = touch.ud.get(id(self))
        if not st or not self.collide_point(*touch.pos) or touch.is_mouse_scrolling:
            return False
        (x0, y0), t0 = st
        if abs(touch.x - x0) > dp(12) or abs(touch.y - y0) > dp(12):
            return False                         # це прокручування
        try:
            (self.on_long if time.time() - t0 > self.LONG else self.on_tap)(touch)
        except Exception:
            log.exception("tap failed")
        return True


class Bubble(TapMixin, RecycleDataViewBehavior, Widget):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.d = None
        self.rects = {}
        self.bind(pos=self._redraw, size=self._redraw)

    def refresh_view_attrs(self, rv, index, data):
        self.d, self.index = data, index
        r = super().refresh_view_attrs(rv, index, data)
        self.redraw()
        return r

    def _redraw(self, *a):
        self.redraw()

    # ---------- малювання ----------
    def redraw(self):
        d = self.d
        if not d or not self.width:
            return
        self.canvas.clear()
        self.rects = {}
        try:
            lay, m, app = d["lay"], d.get("m"), App.get_running_app()
            kind = lay["kind"]
            if kind == "date" or kind == "service":
                self._pill(lay["text"])
            elif kind == "card":
                self._card(lay)
            else:
                self._message(lay, m, app)
        except Exception:
            log.exception("bubble redraw failed")

    def _blit(self, tex, x, o, h=None, w=None):
        if tex is None:
            return
        w = w or tex.width
        h = h or tex.height
        with self.canvas:
            Color(1, 1, 1, 1)
            Rectangle(texture=tex, pos=(x, self.top - o - h), size=(w, h))

    def _pill(self, text):
        tex = text_tex(text, sp(12), MUTED)
        if tex is None:
            return
        w, h = tex.width + dp(24), dp(24)
        x, y = self.center_x - w / 2, self.center_y - h / 2
        with self.canvas:
            Color(*BG2)
            RoundedRectangle(pos=(x, y), size=(w, h), radius=[h / 2])
            Color(1, 1, 1, 1)
            Rectangle(texture=tex, pos=(x + dp(12), y + (h - tex.height) / 2), size=tex.size)

    def _icon_glyph(self, name, cx, cy, r):
        with self.canvas:
            Color(1, 1, 1, 1)
            if name == "gift":
                Rectangle(pos=(cx - r * .5, cy - r * .45), size=(r, r * .7))
                Color(*COLORS["purple"]); Rectangle(pos=(cx - r * .08, cy - r * .45), size=(r * .16, r * .7))
                Color(1, 1, 1, 1); Rectangle(pos=(cx - r * .6, cy + r * .25), size=(r * 1.2, r * .25))
            elif name == "video":
                Rectangle(pos=(cx - r * .55, cy - r * .3), size=(r * .75, r * .6))
                Triangle(points=[cx + r * .25, cy, cx + r * .6, cy + r * .3, cx + r * .6, cy - r * .3])
            else:   # телефон: проста трубка
                Ellipse(pos=(cx - r * .45, cy - r * .45), size=(r * .9, r * .9))
                Color(0, 0, 0, .35); Ellipse(pos=(cx - r * .2, cy - r * .2), size=(r * .4, r * .4))

    def _card(self, lay):
        w, h = lay["w"], lay["h"]
        x, y = self.center_x - w / 2, self.top - dp(3) - h
        icon, ckey = lay["icon"]
        with self.canvas:
            Color(*BG2)
            RoundedRectangle(pos=(x, y), size=(w, h), radius=[dp(16)])
            Color(*COLORS[ckey])
            Ellipse(pos=(self.center_x - dp(24), self.top - dp(3) - dp(14) - dp(48)), size=(dp(48), dp(48)))
        self._icon_glyph(icon, self.center_x, self.top - dp(3) - dp(14) - dp(24), dp(15))
        o = dp(3) + dp(14) + dp(48) + dp(8)
        for text, size, bold, color, th in lay["lines"]:
            tex = text_tex(text, size, COLORS[color], width=w - dp(24), bold=bold, halign="center")
            if tex:
                self._blit(tex, x + dp(12), o)
            o += th + dp(4)

    def _message(self, lay, m, app):
        out, bw, kind = lay["out"], lay["bw"], lay["kind"]
        pad = lay["pad"] if lay["bubble"] else 0
        gap, mg = dp(4), dp(8)
        x = self.right - bw - mg if out else self.x + mg
        o = dp(3)
        if lay["bubble"]:
            with self.canvas:
                Color(*(BUBBLE_OUT if out else BUBBLE_IN))
                RoundedRectangle(pos=(x, self.top - o - lay["h"]), size=(bw, lay["h"]), radius=[dp(14)])
        ix, iw = x + pad, bw - 2 * pad
        o += pad
        small, fs = lay["small"], lay["fs"]
        col = AVATAR[abs(m.sender_id) % len(AVATAR)]
        tex = text_tex(lay["hdr"], small, col, width=iw, bold=True)
        self._blit(tex, ix, o)
        self.rects["hdr"] = (ix, self.top - o - lay["hdr_h"], iw, lay["hdr_h"])
        o += lay["hdr_h"]
        if lay["sub"]:
            o += gap
            self._blit(text_tex(lay["sub"], small, ACCENT, width=iw), ix, o)
            o += lay["sub_h"]
        if kind in ("visual", "voice", "round", "sticker"):
            o += gap
            mx = x + dp(4) if kind == "visual" else (ix if kind == "voice" else x)
            mw = lay["mw"] if kind != "voice" else iw
            mh = lay["mh"]
            my = self.top - o - mh
            self.rects["media"] = (mx, my, mw, mh)
            if kind == "voice":
                self._voice(m, app, mx, my, mw, mh, out)
            else:
                self._media(m, app, kind, mx, my, mw, mh)
            o += mh + gap
        if lay["card"]:
            o += gap
            with self.canvas:
                Color(*BG2)
                RoundedRectangle(pos=(ix, self.top - o - lay["card_h"] - dp(8)), size=(iw, lay["card_h"] + dp(8)), radius=[dp(8)])
            self._blit(text_tex(lay["card"], fs, TEXT, width=iw - dp(12)), ix + dp(6), o + dp(4))
            o += lay["card_h"] + dp(4)
            self.rects["media"] = (ix, self.top - o - dp(4), iw, lay["card_h"] + dp(8))
        if lay["body"]:
            o += gap
            self._blit(text_tex(lay["body"], fs, TEXT, width=iw), ix, o)
            o += lay["body_h"]
        ft = text_tex(lay["foot"], small * .92, (0.8, 0.86, 0.96, 1) if out else MUTED, width=iw, halign="right")
        self._blit(ft, ix, o, w=iw)

    def _media(self, m, app, kind, x, y, w, h):
        thumb = app.thumb_for(m)
        tex = image_tex(thumb) if thumb else None
        if thumb is None and m.media_type in THUMB_TYPES:
            app.request_thumb(m)
        with self.canvas:
            if tex is not None:
                Color(1, 1, 1, 1)
                if kind == "sticker":
                    Rectangle(texture=tex, pos=(x, y), size=(w, h))
                elif kind == "round":
                    Ellipse(texture=crop_cover(tex, w, h), pos=(x, y), size=(w, h))
                else:
                    Rectangle(texture=crop_cover(tex, w, h), pos=(x, y), size=(w, h))
            else:
                Color(*BG2)
                (Ellipse if kind == "round" else RoundedRectangle)(pos=(x, y), size=(w, h), **({} if kind == "round" else {"radius": [dp(10)]}))
        if tex is None and kind in ("visual", "round"):
            self._blit_abs(text_tex("Завантаження…" if m.media_type in THUMB_TYPES else "", sp(12), MUTED), x + w / 2, y + h / 2)
        if m.media_type in ("video", "gif", "video_note"):
            cx, cy, r = x + w / 2, y + h / 2, dp(27)
            with self.canvas:
                Color(0, 0, 0, .55); Ellipse(pos=(cx - r, cy - r), size=(2 * r, 2 * r))
                Color(1, 1, 1, 1); Triangle(points=[cx - dp(8), cy - dp(13), cx - dp(8), cy + dp(13), cx + dp(14), cy])
            label = "GIF" if m.media_type == "gif" else fmt_duration(m.extra.get("duration") or 0)
            pt = text_tex(label, sp(11), (1, 1, 1, 1))
            if pt:
                with self.canvas:
                    Color(0, 0, 0, .6)
                    RoundedRectangle(pos=(x + dp(8), y + h - dp(26)), size=(pt.width + dp(12), dp(20)), radius=[dp(10)])
                    Color(1, 1, 1, 1)
                    Rectangle(texture=pt, pos=(x + dp(14), y + h - dp(26) + (dp(20) - pt.height) / 2), size=pt.size)

    def _blit_abs(self, tex, cx, cy):
        if tex is not None:
            with self.canvas:
                Color(1, 1, 1, 1)
                Rectangle(texture=tex, pos=(cx - tex.width / 2, cy - tex.height / 2), size=tex.size)

    def _voice(self, m, app, x, y, w, h, out):
        cur, playing, loading, frac, pos = app.voice.state(m)
        r = dp(20)
        cx, cy = x + r, y + h / 2
        base = (1, 1, 1, 1) if out else ACCENT
        glyph = BUBBLE_OUT if out else (1, 1, 1, 1)
        with self.canvas:
            Color(*base); Ellipse(pos=(cx - r, cy - r), size=(2 * r, 2 * r))
            Color(*glyph)
            if loading:
                for i in (-1, 0, 1):
                    Ellipse(pos=(cx + i * dp(7) - dp(2), cy - dp(2)), size=(dp(4), dp(4)))
            elif playing:
                Rectangle(pos=(cx - dp(7), cy - dp(8)), size=(dp(5), dp(16)))
                Rectangle(pos=(cx + dp(2), cy - dp(8)), size=(dp(5), dp(16)))
            else:
                Triangle(points=[cx - dp(5), cy - dp(9), cx - dp(5), cy + dp(9), cx + dp(9), cy])
        wx, ww = x + 2 * r + dp(10), w - 2 * r - dp(10) - dp(52)
        self.rects["wave"] = (wx, y, ww, h)
        if m.media_type == "audio":
            self._blit_abs_left(text_tex(m.media_name or "Аудіо", sp(14), TEXT, width=ww, bold=True), wx, cy)
        else:
            import random
            data = m.extra.get("waveform") or []
            if not data:
                rnd = random.Random(m.msg_id)
                data = [rnd.randint(4, 28) for _ in range(48)]
            n = max(10, int(ww // dp(5)))
            top = max(max(data), 31)
            played = (1, 1, 1, 1) if out else ACCENT
            rest = (1, 1, 1, .45) if out else MUTED
            with self.canvas:
                for i in range(n):
                    v = data[min(len(data) - 1, int(i * len(data) / n))]
                    bh = dp(4) + v / top * dp(24)
                    Color(*(played if cur and i / n <= frac else rest))
                    RoundedRectangle(pos=(wx + i * dp(5), cy - bh / 2), size=(dp(3), bh), radius=[dp(1.5)])
        dur = m.extra.get("duration") or 0
        t = text_tex(fmt_duration(pos / 1000) if cur and (playing or pos) else fmt_duration(dur), sp(12),
                     (0.9, 0.94, 1, 1) if out else MUTED)
        self._blit_abs_left(t, x + w - dp(48), cy)

    def _blit_abs_left(self, tex, x, cy):
        if tex is not None:
            with self.canvas:
                Color(1, 1, 1, 1)
                Rectangle(texture=tex, pos=(x, cy - tex.height / 2), size=tex.size)

    # ---------- дотики ----------
    def _hit(self, name, touch):
        r = self.rects.get(name)
        return bool(r) and r[0] <= touch.x <= r[0] + r[2] and r[1] <= touch.y <= r[1] + r[3]

    def on_tap(self, touch):
        m, app = self.d.get("m"), App.get_running_app()
        if m is None or self.d["lay"]["kind"] in ("date", "service", "card"):
            return
        if self._hit("media", touch):
            frac = -1.0
            if "wave" in self.rects and self._hit("wave", touch):
                wx, _, ww, _ = self.rects["wave"]
                frac = (touch.x - wx) / max(ww, 1)
            app.on_media_tap(m, frac)
        elif self._hit("hdr", touch) and m.sender_id:
            app.show_profile(m.sender_id)

    def on_long(self, touch):
        m = self.d.get("m")
        if m is not None:
            App.get_running_app().message_menu(m)


class ChatRow(TapMixin, RecycleDataViewBehavior, Widget):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.d = None
        self.bind(pos=self._r, size=self._r)

    def _r(self, *a):
        self.redraw()

    def refresh_view_attrs(self, rv, index, data):
        self.d = data
        r = super().refresh_view_attrs(rv, index, data)
        self.redraw()
        return r

    def redraw(self):
        d = self.d
        if not d or not self.width:
            return
        dlg, app = d["dlg"], App.get_running_app()
        self.canvas.clear()
        av = dp(52)
        ax, ay = self.x + dp(12), self.center_y - av / 2
        tex = image_tex(d.get("avatar")) if d.get("avatar") else None
        if d.get("avatar") is None:
            app.request_avatar(dlg.id)
        with self.canvas:
            if tex is not None:
                Color(1, 1, 1, 1)
                Ellipse(texture=crop_cover(tex, av, av), pos=(ax, ay), size=(av, av))
            else:
                Color(*AVATAR[abs(dlg.id) % len(AVATAR)])
                Ellipse(pos=(ax, ay), size=(av, av))
        if tex is None:
            ini = "".join(w[0] for w in dlg.title.split()[:2]).upper() or "?"
            self._center(text_tex(ini, sp(18), (1, 1, 1, 1), bold=True), ax + av / 2, ay + av / 2)
        tx = ax + av + dp(12)
        right = self.right - dp(14)
        date = text_tex(fmt_dialog_date(dlg.last_date), sp(11), MUTED)
        dw = date.width if date else 0
        if date:
            self._left(date, right - dw, self.top - dp(24))
        badge_w = 0
        if dlg.unread:
            t = text_tex(str(dlg.unread) if dlg.unread < 1000 else "999+", sp(11), (1, 1, 1, 1), bold=True)
            badge_w = max(dp(22), t.width + dp(14))
            by = self.y + dp(12)
            with self.canvas:
                Color(*ACCENT)
                RoundedRectangle(pos=(right - badge_w, by), size=(badge_w, dp(22)), radius=[dp(11)])
            self._center(t, right - badge_w / 2, by + dp(11))
        elif dlg.pinned:
            badge_w = dp(14)
            with self.canvas:
                Color(*MUTED); Ellipse(pos=(right - dp(10), self.y + dp(16)), size=(dp(8), dp(8)))
        prefix = {"group": "[група] ", "channel": "[канал] ", "bot": "[бот] "}.get(dlg.kind, "")
        title = text_tex(prefix + dlg.title, sp(16), TEXT, bold=True)
        if title:
            self._clip_left(title, tx, self.top - dp(26), right - dw - dp(10) - tx)
        sub = text_tex(dlg.last_text or (f"@{dlg.username}" if dlg.username else ""), sp(14), MUTED)
        if sub:
            self._clip_left(sub, tx, self.y + dp(22), right - badge_w - dp(8) - tx)

    def _center(self, tex, cx, cy):
        if tex:
            with self.canvas:
                Color(1, 1, 1, 1)
                Rectangle(texture=tex, pos=(cx - tex.width / 2, cy - tex.height / 2), size=tex.size)

    def _left(self, tex, x, cy):
        if tex:
            with self.canvas:
                Color(1, 1, 1, 1)
                Rectangle(texture=tex, pos=(x, cy - tex.height / 2), size=tex.size)

    def _clip_left(self, tex, x, cy, max_w):
        """Обрізає занадто довгий текст по ширині (без переносів)."""
        if max_w <= 0:
            return
        w = min(tex.width, max_w)
        region = tex.get_region(0, 0, w, tex.height)
        with self.canvas:
            Color(1, 1, 1, 1)
            Rectangle(texture=region, pos=(x, cy - tex.height / 2), size=(w, tex.height))

    def on_tap(self, touch):
        if self.d:
            App.get_running_app().open_chat(self.d["dlg"].id)


Factory.register("Bubble", cls=Bubble)
Factory.register("ChatRow", cls=ChatRow)
