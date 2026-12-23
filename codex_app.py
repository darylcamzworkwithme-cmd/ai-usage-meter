"""Finds the installed Codex app (Windows) and borrows two things from it, read-only:

  exe()      its command-line program, which can report your limits live
  pet()      frames of its built-in "Codex" pet, or its app icon if the pet isn't there

The artwork belongs to OpenAI. It is read from your own installation when the meter starts and is never
copied into this project or saved to disk.
"""
import io
import json
import re
import shutil
import struct
import sys
from functools import lru_cache
from pathlib import Path

CELL = (192, 208)          # sprite cell of the pet sheet (Codex's codex-pet-contract.md)
# (row, column) for each of the 20 animation frames: walk x3, wave, then stand and blink
STEPS = [(1, 1), (1, 2), (1, 3), (1, 4)] * 3 + [(3, 0), (3, 1), (3, 2), (3, 1)] + [(0, 0), (0, 0), (0, 1), (0, 0)]


@lru_cache(maxsize=1)
def root():
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg
        base = (r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel"
                r"\Repository\Packages")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as k:
            names = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
            for n in sorted((n for n in names if n.startswith("OpenAI.Codex_")), reverse=True):
                with winreg.OpenKey(k, n) as pk:
                    p = Path(winreg.QueryValueEx(pk, "PackageRootFolder")[0])
                if (p / "app").is_dir():
                    return p
    except OSError:
        pass
    return None


def exe():
    found = shutil.which("codex")
    if found:
        return found
    p = root() and root() / "app/resources/codex.exe"
    return str(p) if p and p.exists() else None


def _sheet():
    from PIL import Image
    with open(root() / "app/resources/webview.asar", "rb") as f:
        _, head, _, size = struct.unpack("<4I", f.read(16))
        assets = json.loads(f.read(size))["files"]["webview"]["files"]["assets"]["files"]
        hits = [v for n, v in assets.items() if re.fullmatch(r"codex-spritesheet-v\d+\.\w+\.webp", n)]
        best = max(hits, key=lambda v: v["size"])            # the full sheet (there's also an idle-only strip)
        f.seek(8 + head + int(best["offset"]))
        return Image.open(io.BytesIO(f.read(best["size"]))).convert("RGBA")


@lru_cache(maxsize=1)
def pet():
    """20 RGBA frames, all cropped alike, or None if this computer has no Codex app."""
    if not root():
        return None
    from PIL import Image
    try:
        sheet, (w, h) = _sheet(), CELL
        cells = {rc: sheet.crop((rc[1] * w, rc[0] * h, (rc[1] + 1) * w, (rc[0] + 1) * h)) for rc in set(STEPS)}
        boxes = [c.getbbox() for c in cells.values()]
        if not all(boxes):
            raise ValueError("empty sprite cell")
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        cells = {rc: c.crop(box) for rc, c in cells.items()}
        return [cells[rc] for rc in STEPS]
    except Exception as e:                                   # layout changed in an update: use the plain icon
        print("Codex pet not readable:", type(e).__name__, e, flush=True)
    try:
        icon = Image.open(root() / "assets/Square44x44Logo.targetsize-256_altform-unplated.png").convert("RGBA")
        return [icon] * len(STEPS)
    except Exception:
        return None
