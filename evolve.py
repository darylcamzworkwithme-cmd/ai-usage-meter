"""The switch animation: one AI's mascot turns into the other's, pixel block by pixel block.

Neither mascot is recoloured or reshaped: each block shows the old picture until it flips to the new one.
"""
import random

from PIL import ImageDraw

COLS = 13                              # blocks across the mascot
CREAM = (250, 249, 245)


def evolve(old, new, box, t, step, colors, bg):
    """`new` with its mascot area `box` part-way (t = 0..1) from `old`. step: animation tick; colors: (old, new) accents."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    b = max(2, round(w / COLS))
    a, c = old.crop(box), new.crop(box)
    area = a.copy()
    d = ImageDraw.Draw(area)
    order = random.Random(7)                                 # same order every tick, so blocks never flip back
    for y in range(0, h, b):
        for x in range(0, w, b):
            at = 0.08 + 0.84 * (0.65 * (1 - y / h) + 0.35 * order.random())     # sweeps up from the feet
            cell = (x, y, min(x + b, w), min(y + b, h))
            if t < at:
                continue
            piece = c.crop(cell)
            area.paste(piece, cell)
            fresh = t - at < 0.07
            drawn = any(p != bg for p in (piece.getpixel((piece.width // 2, piece.height // 2)), a.getpixel((x, y))))
            if fresh and drawn and (step + x // b + y // b) % 2:                # just flipped: glitter
                d.rectangle([x, y, cell[2] - 1, cell[3] - 1], fill=CREAM)
    spark, s = random.Random(step // 2), max(1, b // 2)
    for _ in range(5):                                       # a few loose pixels drifting around the change
        sx, sy = spark.randrange(0, max(1, w - s)), int(h * (1 - t) + spark.uniform(-.25, .25) * h)
        if 0 <= sy < h - s:
            d.rectangle([sx, sy, sx + s - 1, sy + s - 1], fill=colors[spark.random() < t])
    out = new.copy()
    out.paste(area, (x0, y0))
    return out
