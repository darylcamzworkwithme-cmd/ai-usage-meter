"""Desktop meter: mascot, thinking line and usage of the selected AI. Two modes (right-click to change):

  Docked   - a slim pill sitting on the taskbar (slide it left/right along the taskbar)
  Floating - a larger pill you can drag anywhere

The switch on the pill (and on the card) flips between AIs. Clicking anywhere else opens the full card.

  pythonw app.py is the normal way to run it. Position, mode and selected AI are remembered.
"""
import ctypes
import json
import random
import threading
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageTk

import render as R
from evolve import evolve
from themes import THEMES, theme

STATE = Path(__file__).with_name("widget_state.json")
REFRESH_MS = 60_000
KEY_RGB, KEY_HEX = (255, 0, 254), "#ff00fe"
PANEL, BORDER = (22, 21, 20), (58, 54, 50)
FLOAT_SIZE = (330, 92)   # logical px
DOCK_SIZE = (244, 38)
DOCK_SWITCH = (204, 11, 232, 27)    # x0, y0, x1, y1 of the slide switch on the docked pill
FLOAT_SWITCH = (204, 12, 314, 32)   # segmented switch on the floating pill
CARD_SWITCH = (14, 12, 286, 38)     # segmented switch on the card
MASCOT = {"dock": (9, 5, 47, 34), "float": (9, 13, 83, 81), "card": (14, 43, 47, 69)}   # where the switch animation plays


def _dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class _RECT(ctypes.Structure):
    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]


class _MONINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("mon", _RECT), ("work", _RECT), ("flags", ctypes.c_ulong)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def monitor_at(x, y):
    """(monitor rect, work-area rect) of the display nearest (x, y), physical px. Multi-monitor aware."""
    u32 = ctypes.windll.user32
    u32.MonitorFromPoint.restype = ctypes.c_void_p
    u32.MonitorFromPoint.argtypes = [_POINT, ctypes.c_ulong]
    h = u32.MonitorFromPoint(_POINT(int(x), int(y)), 2)  # MONITOR_DEFAULTTONEAREST
    mi = _MONINFO()
    mi.cbSize = ctypes.sizeof(_MONINFO)
    u32.GetMonitorInfoW(ctypes.c_void_p(h), ctypes.byref(mi))
    return mi.mon, mi.work


def _taskbar_rect():
    """(left, top, right, bottom) of the screen area NOT covered by the taskbar, in physical px."""
    class RECT(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
    r = RECT()
    ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
    return r.l, r.t, r.r, r.b


# ---------- drawing ----------
class Pen:
    """Coordinates in logical px; k = supersample * dpi scale."""
    def __init__(self, scale):
        self.k = R.SS * scale

    def f(self, path, size):
        return ImageFont.truetype(path, max(1, int(size * self.k)))


def _choices(s):
    """AIs to switch between: [{"id", "name", "pct"}]; empty when only one is set up (then no switch is drawn)."""
    c = s.get("switch") or []
    return c if len(c) > 1 else []


def _color(pid):
    return THEMES.get(pid, THEMES["claude"])["accent"]


def _slide_switch(d, s, k):
    """Small on/off-style switch: the knob sits on the selected AI's side, in its colour."""
    ch = _choices(s)
    if not ch:
        return
    x0, y0, x1, y1 = (v * k for v in DOCK_SWITCH)
    h, i = y1 - y0, next((n for n, c in enumerate(ch) if c["id"] == s["provider"]), 0)
    col = _color(s["provider"])
    d.rounded_rectangle([x0, y0, x1, y1], radius=h / 2, fill=R._mix(PANEL, col, 0.35))
    m = 2 * k
    kx = x0 + m + (x1 - x0 - h) * i / (len(ch) - 1)
    d.ellipse([kx, y0 + m, kx + h - 2 * m, y1 - m], fill=col)


def _segments(d, p, s, rect, size, show_pct=False):
    """Segmented switch: one named segment per AI, the selected one filled with its colour."""
    ch, k = _choices(s), p.k
    if not ch:
        return
    x0, y0, x1, y1 = (v * k for v in rect)
    rad = (y1 - y0) / 2
    d.rounded_rectangle([x0, y0, x1, y1], radius=rad, fill=R.TRACK)
    w = (x1 - x0) / len(ch)
    for i, c in enumerate(ch):
        on, a = c["id"] == s["provider"], x0 + i * w
        if on:
            d.rounded_rectangle([a, y0, a + w, y1], radius=rad, fill=_color(c["id"]))
        text = c["name"] + (f"  {round(c['pct'] * 100)}%" if show_pct else "")
        d.text((a + w / 2, (y0 + y1) / 2), text, font=p.f(R.SANS_SB, size), fill=(24, 20, 18) if on else R.MUTED, anchor="mm")


def switch_hit(s, surface, x, y):
    """Which AI a click at logical (x, y) selects on "dock" / "float" / "card", or None if it's not on the switch."""
    ch = _choices(s or {})
    rect = {"dock": DOCK_SWITCH, "float": FLOAT_SWITCH, "card": CARD_SWITCH}[surface]
    pad = 8                                                   # forgiving click area
    if not ch or not (rect[0] - pad <= x <= rect[2] + pad and rect[1] - pad <= y <= rect[3] + pad):
        return None
    if surface == "dock":                                     # a switch: any click flips to the next AI
        ids = [c["id"] for c in ch]
        return ids[(ids.index(s["provider"]) + 1) % len(ids)] if s["provider"] in ids else ids[0]
    i = int((x - rect[0]) / (rect[2] - rect[0]) * len(ch))
    return ch[max(0, min(i, len(ch) - 1))]["id"]


def _login_verb(s, verb, accent):
    """When a real sign-in is needed, the thinking line says so (amber) instead of a random word."""
    if s.get("api_status") == "needs_login":
        return "Sign in needed", R.WARN
    return verb, accent


def _verb(d, p, x, y, verb, accent, i, frames, size, bg, spinner):
    k = p.k
    glyph = spinner[i % len(spinner)]
    d.text((x + size * 0.5 * k, y), glyph, font=p.f(R.SYMBOLS, size * (0.6 if glyph == "·" else 1.0)),
           fill=accent, anchor="mm")
    x += size * 1.35 * k
    text = verb + "…"
    tf = p.f(R.SANS_SB, size)
    pos = -2 + (len(text) + 4) * i / frames
    base = R._mix(accent, bg, 0.15)
    for n, ch in enumerate(text):
        t = max(0.0, 1 - abs(n - pos) / 2.2)
        d.text((x, y), ch, font=tf, fill=R._mix(base, R.CREAM, t), anchor="lm")
        x += d.textlength(ch, font=tf)


def _bar(d, x0, x1, y, h, frac, color):
    d.rounded_rectangle([x0, y, x1, y + h], radius=h / 2, fill=R.TRACK)
    if frac > 0:
        d.rounded_rectangle([x0, y, x0 + max((x1 - x0) * min(frac, 1), h), y + h], radius=h / 2, fill=color)


def _finish(img, w, h, radius):
    small = img.resize((w, h), Image.LANCZOS)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=255)
    out = Image.new("RGB", (w, h), KEY_RGB)
    out.paste(small, (0, 0), mask)
    return out


def float_frames(s, scale, verb):
    p, k = Pen(scale), R.SS * scale
    W, H = FLOAT_SIZE
    accent, pct = R._accent(s), s["pct"]
    base = Image.new("RGB", (int(W * k), int(H * k)), BORDER)  # outside = border color: no magenta fringe
    d = ImageDraw.Draw(base)
    d.rounded_rectangle([0, 0, W * k - 1, H * k - 1], radius=22 * k, fill=PANEL, outline=BORDER, width=int(k))
    tx, right = 92 * k, (W - 18) * k
    num = f"{round(pct * 100)}%"
    nf = p.f(R.SERIF_B, 24)
    d.text((tx, 52 * k), num, font=nf, fill=R.CREAM, anchor="ls")
    d.text((tx + d.textlength(num, font=nf) + 6 * k, 51 * k), "session", font=p.f(R.SANS_SB, 10), fill=R.MUTED, anchor="ls")
    note = R.status_note(s)
    if note:
        side = note[0] + (" \u203a" if note[0] == "sign in needed" else "")
    else:
        side = "resets " + s["reset_at"].astimezone(R.TZ).strftime("%I:%M %p").lstrip("0") if s.get("reset_at") else ""
    d.text((right, 51 * k), side, font=p.f(R.SANS_SB, 10), fill=R.WARN if (note and note[1] == "warn") else R.MUTED, anchor="rs")
    _bar(d, tx, right, 60 * k, 6 * k, pct, accent)
    _segments(d, p, s, FLOAT_SWITCH, 9.5)
    wk = s.get("week_pct")
    if wk is not None:
        lab = f"week {round(wk * 100)}%"
        lf = p.f(R.SANS_SB, 9)
        _bar(d, tx, right - d.textlength(lab, font=lf) - 8 * k, 74 * k, 3 * k, wk, R.CREAM if wk < 0.9 else R.HOT)
        d.text((right, 76 * k), lab, font=lf, fill=R.MUTED, anchor="rm")
    out = []
    for i in range(R.FRAMES):
        img = base.copy()
        dd = ImageDraw.Draw(img)
        R.draw_mascot(img, s, 14 * k, 24 * k, 4 * k, i)
        _verb(dd, p, tx - 2 * k, 22 * k, *_login_verb(s, verb, accent), i, R.FRAMES, 12, PANEL, theme(s)["spinner"])
        out.append(_finish(img, round(W * scale), round(H * scale), round(22 * scale)))
    return out


def dock_frames(s, scale, verb):
    p, k = Pen(scale), R.SS * scale
    W, H = DOCK_SIZE
    accent, pct = R._accent(s), s["pct"]
    base = Image.new("RGB", (int(W * k), int(H * k)), BORDER)  # outside = border color: no magenta fringe
    d = ImageDraw.Draw(base)
    d.rounded_rectangle([0, 0, W * k - 1, H * k - 1], radius=H / 2 * k, fill=PANEL, outline=BORDER, width=int(k))
    tx, right = 50 * k, ((DOCK_SWITCH[0] - 10) if _choices(s) else (W - 14)) * k
    num = f"{round(pct * 100)}%"
    nf = p.f("C:/Windows/Fonts/segoeuib.ttf", 12)
    d.text((right, 13 * k), num, font=nf, fill=R.CREAM, anchor="rm")
    _bar(d, tx, right, 25 * k, 4 * k, pct, accent)
    _slide_switch(d, s, k)
    out = []
    for i in range(R.FRAMES):
        img = base.copy()
        dd = ImageDraw.Draw(img)
        R.draw_mascot(img, s, 12 * k, 8 * k, 2 * k, i)
        _verb(dd, p, tx - 1 * k, 13 * k, *_login_verb(s, verb, accent), i, R.FRAMES, 10, PANEL, theme(s)["spinner"])
        out.append(_finish(img, round(W * scale), round(H * scale), round(H / 2 * scale)))
    return out


def _human(n):
    for unit, div in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if n >= div:
            return f"{n / div:.1f}".rstrip("0").rstrip(".") + unit
    return str(int(n))


CARD_W = 300
REGULAR = "C:/Windows/Fonts/segoeui.ttf"


def _reset_text(ra):
    import datetime as dt
    ra = ra.astimezone(R.TZ)
    if ra - dt.datetime.now(dt.timezone.utc) > dt.timedelta(days=6):      # a weekday alone would be ambiguous
        return f"Resets {ra:%b} {ra.day}"
    if ra.date() == dt.datetime.now(R.TZ).date():
        return "Resets " + ra.strftime("%I:%M %p").lstrip("0")
    return "Resets " + ra.strftime("%a ") + ra.strftime("%I:%M %p").lstrip("0")


def card_frames(s, scale, verb):
    """Expanded /usage-style card: every plan limit with reset + bar, then today's stats and a 5-hour activity graph."""
    p, k = Pen(scale), R.SS * scale
    lims = s.get("limits") or [{"label": "5-hour limit", "pct": s["pct"], "reset_at": s.get("reset_at")}]
    st = s.get("stats")
    W, top = CARD_W, 34 if _choices(s) else 0      # room for the switch
    H = top + 46 + 38 * len(lims) + (92 if st else 8)
    accent = R._accent(s)
    base = Image.new("RGB", (int(W * k), int(H * k)), BORDER)  # outside = border color: no magenta fringe
    d = ImageDraw.Draw(base)
    d.rounded_rectangle([0, 0, W * k - 1, H * k - 1], radius=18 * k, fill=PANEL, outline=BORDER, width=int(k))
    L, Rr = 18 * k, (W - 18) * k
    _segments(d, p, s, CARD_SWITCH, 11, show_pct=True)
    lf = p.f(R.SANS_SB, 10.5)
    y = (top + 46) * k
    for n, l in enumerate(lims):
        pct = l["pct"]
        col = R.HOT if pct >= 0.9 else R.WARN if pct >= 0.75 else (accent if n == 0 else theme(s)["accent"])
        d.text((L, y), l["label"], font=lf, fill=R.CREAM, anchor="ls")
        pt = f"{round(pct * 100)}%"
        pw = d.textlength(pt, font=lf)
        d.text((Rr, y), pt, font=lf, fill=R.CREAM, anchor="rs")
        if l.get("reset_at") and s.get("source") != "estimate":
            d.text((Rr - pw - 8 * k, y), _reset_text(l["reset_at"]), font=p.f(REGULAR, 9.5), fill=R.MUTED, anchor="rs")
        _bar(d, L, Rr, y + 7 * k, 5 * k, pct, col)
        y += 38 * k
    if st:
        y += 2 * k
        d.line([L, y - 14 * k, Rr, y - 14 * k], fill=BORDER, width=int(k))
        d.text((L, y), {"openai": "Codex today"}.get(s.get("provider"), "Today"), font=p.f(R.SANS_SB, 9.5), fill=R.MUTED, anchor="ls")
        d.text((Rr, y), st.get("top_model") or "", font=p.f(R.SANS_SB, 9.5), fill=R.MUTED, anchor="rs")
        y += 18 * k
        d.text((L, y), f"{_human(st['in'])} in  \u00b7  {_human(st['out'])} out", font=p.f(R.SANS_SB, 12),
               fill=R.CREAM, anchor="ls")
        y += 10 * k
        gh = 26 * k
        bars = st["bars"]
        mx = max(bars) or 1
        gap = 3 * k
        bw = (Rr - L - gap * (len(bars) - 1)) / len(bars)
        for i, v in enumerate(bars):
            x0 = L + i * (bw + gap)
            hh = max(gh * v / mx, 2 * k)
            d.rounded_rectangle([x0, y + gh - hh, x0 + bw, y + gh], radius=min(bw / 2, 2 * k),
                                fill=theme(s)["accent"] if v else R.TRACK)
        d.text((L, y + gh + 12 * k), "5h ago", font=p.f(REGULAR, 8.5), fill=R.MUTED, anchor="ls")
        d.text((Rr, y + gh + 12 * k), "now", font=p.f(REGULAR, 8.5), fill=R.MUTED, anchor="rs")
    out = []
    for i in range(R.FRAMES):
        img = base.copy()
        dd = ImageDraw.Draw(img)
        R.draw_mascot(img, s, 18 * k, (top + 13) * k, 1.5 * k, i)
        _verb(dd, p, 50 * k, (top + 20) * k, *_login_verb(s, verb, accent), i, R.FRAMES, 11, PANEL, theme(s)["spinner"])
        note = R.status_note(s)
        if note:
            dd.text((Rr, (top + 20) * k), note[0] + (" \u203a" if note[0] == "sign in needed" else ""), font=p.f(REGULAR, 9),
                    fill=R.WARN if note[1] == "warn" else R.MUTED, anchor="rm")
        elif s.get("updated"):
            import datetime as dt
            mins = int((dt.datetime.now(dt.timezone.utc) - s["updated"]).total_seconds() // 60)
            ago = "just now" if mins < 1 else f"{mins}m ago" if mins < 120 else f"{mins // 60}h ago"
            dd.text((Rr, (top + 20) * k), ago, font=p.f(REGULAR, 9), fill=R.MUTED, anchor="rm")
        out.append(_finish(img, round(W * scale), round(H * scale), round(18 * scale)))
    return out


# ---------- window ----------
class Widget:
    def __init__(self, provider, on_sign_in, on_switch, evolution=lambda: None):
        """provider: returns the selected AI's latest snapshot. on_switch(id): the user picked another AI.
        evolution: how far the switch animation is (0..1), or None."""
        _dpi_aware()
        self.provider, self.evolution = provider, evolution
        self.pics, self.old = {}, {}     # surface -> (AI, plain frames) now shown / shown before the switch
        self.evolving, self.mix, self.pill = False, {}, None
        self._sign_in, self.on_switch = on_sign_in, on_switch
        self.root = tk.Tk()
        self.scale = self.root.winfo_fpixels("1i") / 96
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=KEY_HEX)
        self.root.attributes("-transparentcolor", KEY_HEX)
        self.label = tk.Label(self.root, bg=KEY_HEX, bd=0)
        self.label.pack()
        try:
            self.state = json.loads(STATE.read_text())
        except (OSError, ValueError):
            self.state = {"mode": "dock"}
        self.frames, self.i, self.pending, self.snap, self.visible = [], 0, None, None, True
        self.card = None            # expanded /usage card (Toplevel), toggled by clicking the pill
        self.card_frames, self.card_pending = [], None
        self.verbs = {pid: random.choice(t["verbs"]) for pid, t in THEMES.items()}

        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="", command=self._switch_mode)
        self.menu.add_command(label="Show on keyboard", command=self._show_on_keyboard)
        self.menu.add_command(label="Refresh now", command=self._refresh_once)
        self.menu.add_command(label="Sign in to Claude\u2026", command=self._sign_in)
        self.menu.add_separator()
        self.menu.add_command(label="Hide (Ctrl+Alt+W)", command=self._toggle)
        self.menu.add_command(label="Close", command=self.close)

        self.label.bind("<ButtonPress-1>", self._start_drag)
        self.label.bind("<B1-Motion>", self._drag)
        self.label.bind("<ButtonRelease-1>", self._drop)
        self.label.bind("<Button-3>", self._popup)

        from config import WIDGET_HOTKEY
        from hotkey import listen
        if listen(WIDGET_HOTKEY, lambda: self.root.after(0, self._toggle)):
            print(f"hotkey {WIDGET_HOTKEY} -> show/hide widget", flush=True)
        else:
            print(f"hotkey {WIDGET_HOTKEY} is taken; change WIDGET_HOTKEY in config.py", flush=True)

        self._place()
        self._refresh()
        self._tick()
        self._keep_on_top()

    # geometry
    def _size(self):
        w, h = DOCK_SIZE if self.state["mode"] == "dock" else FLOAT_SIZE
        return round(w * self.scale), round(h * self.scale)

    def _place(self, x=None, y=None):
        """Put the widget on the monitor at (x, y) (or its saved spot): on that monitor's taskbar when docked."""
        w, h = self._size()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if self.state["mode"] == "dock":
            if x is None:
                x = self.state.get("dock_x", sw - w - round(260 * self.scale))
                y = self.state.get("dock_y", sh - h // 2)
            mon, work = monitor_at(x + w // 2, y)
            tb_h = max(mon.b - work.b, h)
            y = work.b + (tb_h - h) // 2
        else:
            if x is None:
                x = self.state.get("float_x", sw - w - round(20 * self.scale))
                y = self.state.get("float_y", sh - h - round(70 * self.scale))
            mon, work = monitor_at(x + w // 2, y + h // 2)
            y = max(work.t, min(y, work.b - h))
        x = max(mon.l, min(x, mon.r - w))
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _switch_mode(self):
        self.state["mode"] = "float" if self.state["mode"] == "dock" else "dock"
        self._save()
        self._place()
        self._rebuild_frames()

    def _popup(self, e):
        self.menu.entryconfigure(0, label="Float on desktop" if self.state["mode"] == "dock" else "Dock to taskbar")
        self.menu.update_idletasks()
        mw, mh = self.menu.winfo_reqwidth(), self.menu.winfo_reqheight()
        wx, wy = self.root.winfo_x(), self.root.winfo_y()
        ww, wh = self.root.winfo_width(), self.root.winfo_height()
        mon, _ = monitor_at(wx + ww // 2, wy + wh // 2)
        # open the menu above the widget (right-aligned), on the same monitor, never on top of it
        x = min(max(wx + ww - mw, mon.l), mon.r - mw)
        y = wy - mh - 4
        if y < mon.t:  # no room above: open below instead
            y = wy + wh + 4
        self.menu_open = True
        try:
            self.menu.tk_popup(x, y)
        finally:
            self.menu.grab_release()
            self.menu_open = False

    def _start_drag(self, e):
        self.menu.unpost()  # a left-click closes the menu instead of hiding it behind the widget
        self._dx, self._dy = e.x, e.y
        self._press = (e.x_root, e.y_root)

    def _drag(self, e):
        x = self.root.winfo_x() + e.x - self._dx
        if self.state["mode"] == "dock":  # slide along the taskbar; drop on another monitor to move there
            self.root.geometry(f"+{x}+{self.root.winfo_y() + e.y - self._dy}")
        else:
            self.root.geometry(f"+{x}+{self.root.winfo_y() + e.y - self._dy}")

    def _drop(self, e):
        px, py = getattr(self, "_press", (e.x_root, e.y_root))
        if abs(e.x_root - px) < 4 and abs(e.y_root - py) < 4:  # a click, not a drag
            pick = switch_hit(self.snap, self.state["mode"], e.x / self.scale, e.y / self.scale)
            if pick:
                self.on_switch(pick)
                return
            if self.card is None and (self.snap or {}).get("api_status") == "needs_login":
                self._sign_in()  # the pill says "sign in needed": one click starts it
                return
            self._toggle_card()
            return
        if self.card is not None:
            self._toggle_card()
        if self.state["mode"] == "dock":
            self._place(self.root.winfo_x(), e.y_root)  # snap to the taskbar of the monitor under the cursor
        self._save()

    def _save(self):
        if self.state["mode"] == "dock":
            self.state["dock_x"], self.state["dock_y"] = self.root.winfo_x(), self.root.winfo_y()
        else:
            self.state["float_x"], self.state["float_y"] = self.root.winfo_x(), self.root.winfo_y()
        try:
            STATE.write_text(json.dumps(self.state))
        except OSError:
            pass

    # ---------- expanded card ----------
    def _card_click(self, e):
        pick = switch_hit(self.snap, "card", e.x / self.scale, e.y / self.scale)
        if pick:
            self.on_switch(pick)                              # stays open, shows the other AI
            return
        if (self.snap or {}).get("api_status") == "needs_login":
            self._toggle_card()
            self._sign_in()
        else:
            self._toggle_card()

    def _toggle_card(self):
        if self.card is not None:
            self.card.destroy()
            self.card, self.card_frames = None, []
            return
        if self.snap is None:
            return
        self.card = tk.Toplevel(self.root)
        self.card.overrideredirect(True)
        self.card.attributes("-topmost", True)
        self.card.configure(bg=KEY_HEX)
        self.card.attributes("-transparentcolor", KEY_HEX)
        self.card.geometry("+-10000+-10000")
        self.card_label = tk.Label(self.card, bg=KEY_HEX, bd=0)
        self.card_label.pack()
        self.card_label.bind("<Button-1>", self._card_click)
        self.card_label.bind("<Button-3>", self._popup)
        self._rebuild_card()

    def _rebuild_card(self):
        if self.card is None or self.snap is None:
            return
        self.card_pending = ("card", self.snap.get("provider"), card_frames(self.snap, self.scale, self._word()))

    def _place_card(self, w, h):
        wx, wy = self.root.winfo_x(), self.root.winfo_y()
        ww, wh = self.root.winfo_width(), self.root.winfo_height()
        mon, work = monitor_at(wx + ww // 2, wy + wh // 2)
        x = min(max(wx + ww - w, mon.l), mon.r - w)
        y = wy - h - round(8 * self.scale)            # open above the pill
        if y < work.t:
            y = wy + wh + round(8 * self.scale)       # no room above: open below
        self.card.geometry(f"{w}x{h}+{x}+{y}")

    def _keep_on_top(self):
        # the taskbar raises itself when clicked; re-assert so the docked pill stays visible
        if self.visible and not getattr(self, "menu_open", False):
            self.root.attributes("-topmost", True)
            self.root.lift()
        self.root.after(1500, self._keep_on_top)

    def close(self):
        if self.visible:          # just hide; the tray icon keeps running
            self._toggle()

    def set_mode(self, mode):
        if mode == "hidden":
            if self.visible:
                self._toggle()
            return
        if not self.visible:
            self._toggle()
        if self.state["mode"] != mode:
            self._switch_mode()

    def _toggle(self):
        if self.visible:
            if self.card is not None:
                self._toggle_card()
            self.root.withdraw()
        else:
            self.root.deiconify()
            self._place()
            self._refresh_once()
        self.visible = not self.visible

    # data + animation
    def _refresh_once(self):
        threading.Thread(target=self._build, daemon=True).start()

    def _refresh(self):
        self._refresh_once()
        self.root.after(REFRESH_MS, self._refresh)

    def _build(self):
        try:
            snap = self.provider()
            if snap is not None:
                self.snap = snap
                self._rebuild_frames()
        except Exception as e:
            print("refresh failed:", e, flush=True)

    def _word(self):
        if self.evolution() is not None:
            return "Evolving"
        return self.verbs.get(self.snap.get("provider"), "Thinking")

    def _load(self, pending):
        """New frames arrived: keep the other AI's last ones, for the switch animation to start from."""
        surface, pid, frames = pending
        before = self.pics.get(surface)
        if before and before[0] != pid:
            self.old[surface] = before
        self.pics[surface] = (pid, frames)
        return [ImageTk.PhotoImage(f) for f in frames]

    def _picture(self, surface, ready, t):
        """The image to show this tick: a ready frame, or a mix of both mascots while switching."""
        n = self.i % len(ready)
        old, now = self.old.get(surface), self.pics[surface]
        if t is None or not old or old[0] == now[0]:
            return ready[n]
        box = tuple(round(v * self.scale) for v in MASCOT[surface])
        self.mix[surface] = ImageTk.PhotoImage(evolve(old[1][n], now[1][n], box, t, self.i,
                                                      (_color(old[0]), _color(now[0])), PANEL))
        return self.mix[surface]                              # kept in self.mix: Tk doesn't hold a reference

    def _rebuild_frames(self):
        if self.snap is None:
            return
        make = dock_frames if self.state["mode"] == "dock" else float_frames
        self.pending = (self.state["mode"], self.snap.get("provider"), make(self.snap, self.scale, self._word()))
        self._rebuild_card()

    def _tick(self):
        t = self.evolution()
        if self.evolving and t is None:
            self.old.clear()
            self._refresh_once()                              # back to the usual words
        self.evolving = t is not None
        if self.pending is not None:
            pending, self.pending = self.pending, None
            self.pill, self.frames = pending[0], self._load(pending)
        if self.frames:
            self.label.configure(image=self._picture(self.pill, self.frames, t))
            self.i += 1
        if self.card is not None:
            if self.card_pending is not None:
                pending, self.card_pending = self.card_pending, None
                self.card_frames = self._load(pending)
                f0 = self.card_frames[0]
                self._place_card(f0.width(), f0.height())
            if self.card_frames:
                self.card_label.configure(image=self._picture("card", self.card_frames, t))
        self.root.after(R.FRAME_DELAY, self._tick)

    def _show_on_keyboard(self):
        def go():
            try:
                from rk_screen import show
                show(R.KB_FRAMES, R.KB_DELAY)
            except Exception as e:
                print("keyboard show failed:", e, flush=True)
        threading.Thread(target=go, daemon=True).start()

    def run(self):
        self.root.mainloop()
