"""Taskbar (system tray) version of the meter: animated pixel Clawd that alternates with your usage %.

  pythonw tray.py

Hover: session %, reset time, weekly %, keyboard battery.
Right-click: Show on keyboard · Desktop widget · Quit.
"""
import subprocess
import sys
import threading
import time
from pathlib import Path

import pystray
from PIL import Image, ImageDraw, ImageFont

from config import TOKEN_BUDGET
from themes import theme
from render import CREAM, FRAMES, FRAME_DELAY, TZ, TRACK, _accent, sprites
from usage import meter_snapshot

ICON = 64            # drawn at 64px; Windows scales it down to the tray size
TICK = 0.25          # seconds per animation step
REFRESH = 60         # seconds between usage reads

def _mascot_icon(snap, step, color=None):
    """The selected AI's mascot (eyes see-through), tinted by how close it is to the limit."""
    img = Image.new("RGBA", (ICON, ICON), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ready = sprites(snap)
    if ready:
        pic = ready[step].copy()
        pic.thumbnail((ICON, ICON))
        img.paste(pic, ((ICON - pic.width) // 2, (ICON - pic.height) // 2))
        return img
    cells, eyes = theme(snap)["mascot"](step % 4)
    u, oy = 4, (ICON - 44) // 2
    for x, y in cells - eyes:
        d.rectangle([x * u, oy + y * u, x * u + u - 1, oy + y * u + u - 1], fill=color or theme(snap)["accent"])
    return img


def _pct_icon(pct, color):
    img = Image.new("RGBA", (ICON, ICON), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([2, 2, ICON - 3, ICON - 3], fill=(20, 19, 18, 255))
    d.arc([3, 3, ICON - 4, ICON - 4], 0, 360, fill=TRACK, width=7)
    if pct > 0:
        d.arc([3, 3, ICON - 4, ICON - 4], -90, -90 + 360 * pct, fill=color, width=7)
    n = str(round(pct * 100))
    f = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 30 if len(n) < 3 else 22)
    d.text((ICON / 2, ICON / 2 + 1), n, font=f, fill=CREAM, anchor="mm")
    return img


class Tray:
    def __init__(self):
        self.snap = None
        self.icon = pystray.Icon("claude-meter", _mascot_icon(None, 0), "Claude usage", menu=pystray.Menu(
            pystray.MenuItem("Show on keyboard", self._show_kb, default=True),
            pystray.MenuItem("Desktop widget", self._widget),
            pystray.MenuItem("Quit", lambda: self.icon.stop()),
        ))

    def _tooltip(self, s):
        lines = [f"Claude session {round(s['pct'] * 100)}%" + (" (estimated)" if s.get("source") == "estimate" else "")]
        if s.get("source") != "estimate" and s.get("reset_at"):
            lines.append("resets " + s["reset_at"].astimezone(TZ).strftime("%I:%M %p").lstrip("0"))
        if s.get("week_pct") is not None:
            lines.append(f"week {round(s['week_pct'] * 100)}%")
        if s.get("battery") is not None:
            lines.append(f"keyboard battery {s['battery']}%")
        return "\n".join(lines)[:127]

    def _refresh_loop(self):
        while True:
            try:
                self.snap = meter_snapshot(TOKEN_BUDGET)
                self.icon.title = self._tooltip(self.snap)
            except Exception as e:
                print("refresh failed:", e)
            time.sleep(REFRESH)

    def _animate(self):
        # 8 steps of Clawd walking (2 s), then the percentage ring (2 s).
        step = 0
        while True:
            s = self.snap
            color = _accent(s) if s else None
            phase = step % 16
            if phase < 8 or not s:
                self.icon.icon = _mascot_icon(s, phase % 4, color)
            elif phase == 8:
                self.icon.icon = _pct_icon(s["pct"], color)
            step += 1
            time.sleep(TICK)

    def _show_kb(self, *_):
        def go():
            try:
                from rk_screen import show
                show(FRAMES, FRAME_DELAY)
            except Exception:
                self.icon.notify("Plug in the keyboard's USB cable to show the meter on it.", "Claude meter")
        threading.Thread(target=go, daemon=True).start()

    def _widget(self, *_):
        exe = Path(sys.executable).with_name("pythonw.exe")
        subprocess.Popen([str(exe if exe.exists() else sys.executable), str(Path(__file__).with_name("widget.py"))])

    def run(self):
        threading.Thread(target=self._refresh_loop, daemon=True).start()
        threading.Thread(target=self._animate, daemon=True).start()
        self.icon.run()


if __name__ == "__main__":
    Tray().run()
