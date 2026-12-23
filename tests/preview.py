"""Renders every surface for both AIs into one picture:  python tests/preview.py out.png"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, ImageDraw  # noqa: E402

import render  # noqa: E402
import tray  # noqa: E402
import widget  # noqa: E402
from providers.common import build  # noqa: E402

t = time.time()
bars = [0, 0, 3, 5, 2, 0, 0, 1, 7, 9, 4, 0, 0, 2, 6, 8, 3, 5, 9, 4]
sw = [{"id": "claude", "name": "Claude", "pct": .12}, {"id": "openai", "name": "OpenAI", "pct": .34}]
C = build("claude", "Claude", [{"label": "5-hour limit", "kind": "session", "percent": 12, "resets_at": t + 7200},
          {"label": "Weekly · all models", "kind": "week", "percent": 10, "resets_at": t + 5 * 86400},
          {"label": "Weekly · Fable", "kind": "other", "percent": 0, "resets_at": t + 5 * 86400}], t, "ok",
          {"in": 40.6e6, "out": 141600, "top_model": "Opus 5.6", "bars": bars})
O = build("openai", "OpenAI", [{"label": "5-hour limit", "kind": "session", "percent": 34, "resets_at": t + 9000},
          {"label": "Weekly limit", "kind": "week", "percent": 58, "resets_at": t + 5.5 * 86400}], t, "ok",
          {"in": 2.1e6, "out": 48000, "top_model": "GPT-6.2-astra", "bars": bars[::-1]})
sheet = Image.new("RGB", (1320, 1130), (52, 60, 74))
mask = Image.new("L", (240, 240))
ImageDraw.Draw(mask).ellipse([0, 0, 239, 239], fill=255)
y = 10
need = dict(C, api_status="needs_login")
for s, f in ((C, 6), (O, 13)):
    s = dict(s, switch=sw, battery=100)
    a = time.time()
    fl, dk = widget.float_frames(s, 1.5, "Noodling" if s is not O and s["provider"] == "claude" else "Working"), None
    b = time.time()
    dk, cd = widget.dock_frames(s, 1.5, render.theme(s)["verbs"][0]), widget.card_frames(s, 1.5, render.theme(s)["verbs"][0])
    print(s["name"], f"float {b - a:.2f}s, dock+card {time.time() - b:.2f}s")
    kb = render.render_frames(s)
    sheet.paste(kb[f], (10, y), mask)
    sheet.paste(fl[f], (270, y))
    sheet.paste(dk[f], (270, y + 160))
    sheet.paste(cd[f], (800, y))
    for n in range(4):
        ic = tray._mascot_icon(s, n * 5)
        sheet.paste(ic, (20 + n * 70, y + 260), ic)
    for n in range(0, 20, 2):
        sheet.paste(kb[n].crop((55, 35, 185, 140)).resize((87, 70)), (10 + (n // 2 % 8) * 92, y + 340 + n // 16 * 74))
    y += 565
sheet.save(sys.argv[1] if len(sys.argv) > 1 else "preview.png")
