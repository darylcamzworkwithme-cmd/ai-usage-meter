"""Claude: asks Claude Code itself (`claude -p "/usage"`).

That command is answered locally by Claude Code: no model call, no cost. Claude Code uses and renews its own
login, so this app never reads, stores or sends a token. As a safety net the command runs with the cheapest
model and a $0.02 cap, and if a future version ever did send it to a model we stop using it for a day.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .common import build

ID, NAME = "claude", "Claude"
HOME = Path.home() / ".claude"
CACHE = HOME / "ai-usage-claude.json"
EVENTS = HOME / "ai-usage-events.log"
STATUSLINE = HOME / "rk-usage.json"      # written by statusline.py, if you use it

EVERY = 300                              # ask at most every 5 minutes
RETRY = (30, 60, 120, 300)               # after a failure, then every 5 minutes
SIGN_IN_GRACE = 45 * 60                  # only call it a sign-in problem after failing this long
AUTH_EVERY = 12 * 3600                   # how often to look up when the 30-day login ends
_WIN = sys.platform.startswith("win")
_HIDE = 0x08000000 if _WIN else 0        # no console flash

_LINE = re.compile(r"^\s*Current (session|week)(?:\s*\(([^)]*)\))?\s*:\s*([\d.]+)\s*%\s*used(.*)$", re.I | re.M)
_RESET = re.compile(r"resets\s+(?:([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(?:at\s+)?)?"
                    r"(\d{1,2})(?::(\d{2}))?\s*([ap]m)(?:\s*\(([^)]+)\))?", re.I)
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


# ---------- parsing ----------
def _reset_epoch(text, now):
    m = _RESET.search(text)
    if not m:
        return None
    mon, day, hour, minute, ap, zone = m.groups()
    tz = None
    if zone:
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(zone)
        except Exception:                # Windows without tzdata: it's this computer's own zone anyway
            tz = None
    local = now.astimezone(tz)
    h = int(hour) % 12 + (12 if ap.lower() == "pm" else 0)
    try:
        if mon:
            t = datetime(local.year, _MONTHS.index(mon.lower()) + 1, int(day), h, int(minute or 0))
            if t < local.replace(tzinfo=None) - timedelta(days=30):   # "Jan 2" read in December
                t = t.replace(year=t.year + 1)
        else:
            t = local.replace(tzinfo=None, hour=h, minute=int(minute or 0), second=0, microsecond=0)
            if t < local.replace(tzinfo=None):
                t += timedelta(days=1)
    except ValueError:
        return None
    return (t.replace(tzinfo=tz) if tz else t.astimezone()).timestamp()


def parse(text, now=None):
    """`/usage` text -> list of limits (empty if there are none, e.g. signed out). Tolerates extra words."""
    now = now or datetime.now(timezone.utc)
    out = []
    for kind, scope, pct, rest in _LINE.findall(text or ""):
        kind, scope = kind.lower(), scope.strip()
        every = scope.lower() in ("", "all models")
        label = "5-hour limit" if kind == "session" else "Weekly · all models" if every else f"Weekly · {scope}"
        out.append({"label": label, "kind": "session" if kind == "session" else "week" if every else "other",
                    "percent": float(pct), "resets_at": _reset_epoch(rest, now)})
    return out


# ---------- talking to Claude Code ----------
def find_cli():
    exe = shutil.which("claude")
    if exe:
        return exe
    home = Path.home()
    for p in (Path(os.environ.get("APPDATA", "")) / "npm" / "claude.cmd", home / ".local/bin/claude.exe",
              home / ".local/bin/claude", Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")):
        if p.exists():
            return str(p)
    return None


def _run(args, timeout=60):
    r = subprocess.run([find_cli()] + args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, cwd=tempfile.gettempdir(), stdin=subprocess.DEVNULL, creationflags=_HIDE)
    return json.loads(r.stdout)


def _ask_usage():
    return _run(["-p", "/usage", "--model", "claude-haiku-5-5", "--max-budget-usd", "0.02", "--no-session-persistence",
                 "--strict-mcp-config", "--setting-sources", "", "--output-format", "json"])


def _ask_auth():
    return _run(["auth", "status", "--json"])


def event(msg):
    try:
        print(time.strftime("%H:%M:%S"), "claude:", msg, flush=True)
    except Exception:
        pass
    try:
        with EVENTS.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
        if EVENTS.stat().st_size > 60_000:
            EVENTS.write_text("\n".join(EVENTS.read_text(encoding="utf-8").splitlines()[-300:]) + "\n", encoding="utf-8")
    except OSError:
        pass


def _load():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(c):
    try:
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(c), encoding="utf-8")
        tmp.replace(CACHE)
    except OSError:
        pass


def _set_status(c, new):
    if c.get("status") != new:
        event(f"status {c.get('status')} -> {new}")
        c["status"] = new


def _refresh_auth(c, now):
    a = _ask_auth()
    c["signed_in"], c["auth_at"] = bool(a.get("loggedIn")), now
    if a.get("loginExpiresAt"):
        c["login_expires_at"] = datetime.fromisoformat(a["loginExpiresAt"].replace("Z", "+00:00")).timestamp()


def refresh(force=False):
    """Update the cache if it's due. Never raises. Returns the cache."""
    c, now = _load(), time.time()
    if not force and now < c.get("next_try", 0):
        return c
    if find_cli() is None:
        _set_status(c, "no_cli")
        c["next_try"] = now + EVERY
        _save(c)
        return c
    why = None
    try:
        r = _ask_usage()
        if r.get("num_turns") or r.get("total_cost_usd"):
            event(f"/usage was sent to a model (cost ${r.get('total_cost_usd')}); not asking again for 24 h")
            c["next_try"] = now + 86400
            _set_status(c, "error")
            _save(c)
            return c
        limits = parse(r.get("result"))
        if limits:
            if c.get("fails"):
                event(f"usage readable again after {c['fails']} failed tries")
            c.update(limits=limits, fetched_at=now, next_try=now + EVERY, fails=0, fail_since=0)
            _set_status(c, "ok")
            try:
                if now - c.get("auth_at", 0) > AUTH_EVERY:
                    _refresh_auth(c, now)
            except Exception:
                pass
            _save(c)
            return c
        why = "no limits in the answer"
    except Exception as e:
        why = type(e).__name__
    # Failed: network not back after sleep, signed out, or an unexpected format. Find out which.
    c["fails"] = c.get("fails", 0) + 1
    c["fail_since"] = c.get("fail_since") or now
    try:
        _refresh_auth(c, now)
    except Exception:
        c["signed_in"] = None
    gone = c["signed_in"] is False or now - c["fail_since"] > SIGN_IN_GRACE
    event(f"try {c['fails']} failed ({why}; signed in: {c['signed_in']})")
    _set_status(c, "needs_login" if gone else "renewing")
    c["next_try"] = now + RETRY[min(c["fails"], len(RETRY)) - 1]
    _save(c)
    return c


# ---------- provider interface ----------
def available():
    return HOME.exists() or find_cli() is not None


def _statusline():
    try:
        d = json.loads(STATUSLINE.read_text(encoding="utf-8"))
        lims = [{"label": lab, "kind": k, "percent": d[key]["used_percentage"], "resets_at": d[key].get("resets_at")}
                for key, k, lab in (("five_hour", "session", "5-hour limit"), ("seven_day", "week", "Weekly · all models"))
                if d.get(key)]
        return lims, d.get("updated", 0)
    except (OSError, ValueError, KeyError, TypeError):
        return [], 0


def snapshot():
    import usage
    from config import TOKEN_BUDGET
    c = refresh()
    limits, at, status = c.get("limits") or [], c.get("fetched_at", 0), c.get("status", "unknown")
    sl, sl_at = _statusline()
    if sl and sl_at > at:
        limits, at, status = sl, sl_at, "ok"
    try:
        stats = usage.stats()
    except Exception:
        stats = None
    if limits:
        s = build(ID, NAME, limits, at, status, stats)
    else:                                                    # nothing real yet: rough estimate from local logs
        est = usage.snapshot(TOKEN_BUDGET)
        s = build(ID, NAME, [], None, status, stats)
        s.update(pct=est["pct"], projected=est["projected"], source="estimate")
    if c.get("login_expires_at"):
        s["login_expires_at"] = datetime.fromtimestamp(c["login_expires_at"], timezone.utc)
    return s


def sign_in():
    """Open Claude Code's own browser sign-in. Returns the process, or None if Claude Code isn't installed."""
    from config import SIGN_IN_ARGS
    exe = find_cli()
    if not exe:
        return None
    event("sign-in started")
    return subprocess.Popen([exe, "auth", "login", *SIGN_IN_ARGS], creationflags=0x10 if _WIN else 0)


def after_sign_in():
    c = _load()
    c.update(fails=0, fail_since=0, next_try=0, auth_at=0)
    _save(c)
    refresh(force=True)
