"""Draws the README pictures, both AIs, with made-up numbers:  python tests/readme_images.py

OpenAI is drawn with this project's own stand-in robot, so its artwork is never published here.
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PIL import Image, ImageDraw  # noqa: E402

import render  # noqa: E402
import themes  # noqa: E402
import tray  # noqa: E402
import widget  # noqa: E402
from providers.common import build  # noqa: E402

themes.THEMES["openai"].pop("sprites", None)      # never the real Codex pet
OUT = ROOT / "docs/images"
BG = (38, 45, 58)
GAP = 24


def demo(pid, name, pct, week, week_label, tokens, model, bars):
    noon = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    now = datetime.now().timestamp()
    s = build(pid, name, [
        {"label": "5-hour limit", "kind": "session", "percent": pct, "resets_at": now + 2 * 3600},
        {"label": week_label, "kind": "week", "percent": week, "resets_at": (noon + timedelta(days=4)).timestamp()},
    ], now, "ok", {"in": tokens[0], "out": tokens[1], "top_model": model, "bars": bars})
    return dict(s, battery=100, projected=0, switch=[{"id": "claude", "name": "Claude", "pct": .45},
                                                     {"id": "openai", "name": "OpenAI", "pct": .20}])


BARS = [0, 0, 3, 5, 2, 0, 0, 1, 7, 9, 4, 0, 0, 2, 6, 8, 3, 5, 9, 4]
BOTH = [(demo("claude", "Claude", 45, 30, "Weekly \u00b7 all models", (12.4e6, 96000), "Opus 5.6", BARS), "Noodling"),
        (demo("openai", "OpenAI", 20, 35, "Weekly limit", (2.1e6, 48000), "GPT-6.2-astra", BARS[::-1]), "Working")]


def corners(pic):
    """The widget marks its see-through corners in magenta; show the backdrop there."""
    pic = pic.convert("RGB")
    pic.putdata([BG if c == widget.KEY_RGB else c for c in pic.getdata()])
    return pic


def desktop():
    cols = []
    for s, verb in BOTH:
        pics = [corners(f(s, 2, verb)[6]) for f in (widget.dock_frames, widget.float_frames, widget.card_frames)]
        col = Image.new("RGB", (max(p.width for p in pics), sum(p.height for p in pics) + GAP * 2), BG)
        y = 0
        for p in pics:
            col.paste(p, ((col.width - p.width) // 2, y))
            y += p.height + GAP
        cols.append(col)
    sheet = Image.new("RGB", (sum(c.width for c in cols) + GAP * 4, max(c.height for c in cols) + GAP * 2), BG)
    x = GAP
    for c in cols:
        sheet.paste(c, (x, GAP))
        x += c.width + GAP * 2
    sheet.save(OUT / "desktop-widget.png")


def keyboard():
    mask = Image.new("L", (960, 960))
    ImageDraw.Draw(mask).ellipse([0, 0, 959, 959], fill=255)
    mask = mask.resize((240, 240), Image.LANCZOS)
    sheet = Image.new("RGB", (240 * 2 + GAP * 3, 240 + GAP * 2), BG)
    for n, (s, verb) in enumerate(BOTH):
        sheet.paste(render.render_frames(dict(s, verb=verb))[0], (GAP + n * (240 + GAP), GAP), mask)
    sheet.save(OUT / "keyboard-screen.png")


def tray_icons():
    size, step = tray.ICON, tray.ICON + GAP
    sheet = Image.new("RGB", (step * 5 + GAP, step * 2 + GAP), BG)
    for row, (s, _) in enumerate(BOTH):
        icons = [tray._mascot_icon(s, n) for n in range(4)] + [tray._pct_icon(s["pct"], render._accent(s))]
        for n, ic in enumerate(icons):
            sheet.paste(ic, (GAP + n * step, GAP + row * (size + GAP)), ic)
    sheet.save(OUT / "tray-icon.png")


desktop()
keyboard()
tray_icons()
for f in ("desktop-widget", "keyboard-screen", "tray-icon"):
    print(f, Image.open(OUT / f"{f}.png").size)
