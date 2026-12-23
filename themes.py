"""Look of each AI: colour, mascot, spinner and status words. The key is the provider's ID.

"sprites" (optional) is a function returning 20 ready-made RGBA frames, or None to draw the mascot instead.
A mascot is a function step -> (cells, eyes), sets of (x, y) on a 16 x 11 grid; it has 4 poses.
"""
import codex_app

CLAY = (222, 122, 88)
BLUE = (104, 146, 255)     # the Codex pet's blue


def clawd(step):
    """Claude's pixel crab: legs shuffle, body bobs, arms take turns waving."""
    by = 1 if step in (1, 3) else 0
    cells = {(x, y + by) for x in range(2, 14) for y in range(8)}
    for side, xs in enumerate(((0, 1), (14, 15))):
        up = 1 if (step == 0 and side == 0) or (step == 2 and side == 1) else 0
        cells |= {(x, y + by - up) for x in xs for y in (4, 5)}
    lifted = {0: (3, 10), 2: (5, 12)}.get(step, ())
    for lx in (3, 5, 10, 12):
        cells |= {(lx, 8 + by + y) for y in range(1 if (lx in lifted or by) else 2)}
    return cells, {(x, y + by) for x in (4, 11) for y in (2, 3)}


def bot(step):
    """Stand-in for OpenAI when the Codex app isn't installed: a plain little robot, not OpenAI artwork."""
    by = 1 if step in (1, 3) else 0
    head = {(x, y + by) for x in range(2, 14) for y in range(2, 9)}
    head -= {(x, y + by) for x in (2, 13) for y in (2, 8)}                       # rounded corners
    cells = head | {(x, y + by) for x in (1, 14) for y in (4, 5, 6)}             # ears
    cells |= {(7, 1 + by), (8, 1 + by)} | ({(7, 0), (8, 0)} if step in (0, 3) and not by else set())
    cells |= {(x, 9 + by) for x in ((3, 4, 11, 12) if by else (4, 5, 10, 11))}   # feet
    look = {0: 0, 1: 0, 2: 1, 3: 1}[step]
    return cells, {(x + look, y + by) for x in (4, 5, 9, 10) for y in (4, 5)}


THEMES = {
    "claude": {
        "accent": CLAY, "mascot": clawd,
        "spinner": ["\u00b7", "\u2722", "\u2733", "\u2736", "\u273b", "\u273d", "\u273b", "\u2736", "\u2733", "\u2722"],
        "verbs": ["Unfurling", "Clauding", "Noodling", "Pondering", "Percolating", "Tinkering", "Brewing", "Musing",
                  "Conjuring", "Simmering", "Moseying", "Spelunking", "Combobulating", "Finagling", "Marinating",
                  "Ruminating", "Schlepping", "Whirring", "Wrangling", "Zigzagging", "Cogitating", "Mulling",
                  "Puttering", "Scheming", "Synthesizing", "Vibing", "Wibbling", "Doodling"],
    },
    "openai": {
        "accent": BLUE, "mascot": bot, "sprites": codex_app.pet,     # the real Codex pet, if installed
        "spinner": ["\u2022"] * 5 + ["\u25e6"] * 5,                   # Codex's own pulsing dot
        "verbs": ["Working", "Thinking"],
    },
}


def theme(s):
    return THEMES.get((s or {}).get("provider"), THEMES["claude"])
