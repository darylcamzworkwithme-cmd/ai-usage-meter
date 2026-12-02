"""OPTIONAL real-usage source: the same endpoint Claude Code's /usage screen calls.

Disabled by default (config.USE_USAGE_API = False); see SECURITY.md. It is undocumented by Anthropic and may change.
When enabled it reads Claude Code's own login token from ~/.claude/.credentials.json and sends it
only to api.anthropic.com (exactly what Claude Code itself does). Nothing is stored or sent elsewhere.
Approach used by e.g. github.com/jens-duttke/usage-monitor-for-claude.
"""
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = "https://api.anthropic.com/api/oauth/usage"
CREDS = Path.home() / ".claude" / ".credentials.json"
CACHE = Path.home() / ".claude" / "rk-usage-api.json"  # last good response + backoff state

MIN_INTERVAL = 300       # ask Anthropic at most every 5 minutes (the endpoint is rate-limited)
STALE_OK = 8 * 86400     # keep the last real numbers (shown 'as of <time>') rather than a misleading estimate
NUDGE_BEFORE = 20 * 60   # when the login has < 20 min left (or expired), ask Claude Code to renew it
NUDGE_EVERY = 10 * 60    # ...at most every 10 minutes


def _when(v):
    if not v:
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v, timezone.utc)
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _load_cache():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_cache(c):
    try:
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(c), encoding="utf-8")
        tmp.replace(CACHE)
    except OSError:
        pass


def _token_info():
    """(access token, expires_at seconds or None). Uses the platform layer when present (macOS Keychain)."""
    try:
        from platform_support import claude_access_token  # public/macOS build
        tok = claude_access_token()
        exp = None
        if CREDS.exists():
            exp = json.loads(CREDS.read_text(encoding="utf-8"))["claudeAiOauth"].get("expiresAt")
    except ImportError:
        o = json.loads(CREDS.read_text(encoding="utf-8"))["claudeAiOauth"]
        tok, exp = o["accessToken"], o.get("expiresAt")
    return tok, (exp / 1000 if exp else None)


def _nudge_claude_code():
    """Ask Claude Code itself to check its login (`claude auth status`).

    No prompt is sent and no usage is consumed; Claude Code manages its own token, so this app never
    refreshes, rotates or stores tokens itself. Returns True if the command ran.
    """
    import shutil
    import subprocess
    exe = shutil.which("claude")
    if not exe:
        return False
    try:
        flags = 0x08000000 if sys.platform.startswith("win") else 0  # CREATE_NO_WINDOW: no console flash
        subprocess.run([exe, "auth", "status", "--json"], capture_output=True, timeout=60, creationflags=flags)
        return True
    except Exception:
        return False


def status():
    """Why real numbers are or aren't available: ok | login_expired | rate_limited | error | unknown."""
    return _load_cache().get("status", "unknown")


def fetch():
    """Cached, rate-limit-aware wrapper: returns the latest real usage (adds "fetched_at"), or None.

    Claude Code's login token lasts a few hours and is renewed only while Claude Code is in use.
    If it has expired we don't call Anthropic at all (no pointless errors or backoff); the moment
    Claude Code renews it, the next check succeeds.
    """
    import time
    c = _load_cache()
    now = time.time()
    good = c.get("data")
    fresh = good and now - c.get("fetched_at", 0) < MIN_INTERVAL
    try:
        tok, exp = _token_info()
    except Exception:
        tok, exp = None, None
    if (tok is None or (exp is not None and exp - now < NUDGE_BEFORE)) and now - c.get("nudged_at", 0) > NUDGE_EVERY:
        c["nudged_at"] = now
        if _nudge_claude_code():
            try:
                tok, exp = _token_info()
            except Exception:
                pass
        c["nudge_result"] = "renewed" if (exp and exp - now > NUDGE_BEFORE) else "not renewed"
        _save_cache(c)
    if tok is None or (exp is not None and exp <= now):
        if c.get("status") != "login_expired":
            c["status"] = "login_expired"
            _save_cache(c)
        tok = None
    elif exp is not None and exp != c.get("token_exp"):
        # a renewed login: forget any backoff from the old one
        c["token_exp"] = exp
        c["retry_after_until"] = 0
    blocked = now < c.get("retry_after_until", 0)
    if tok and not fresh and not blocked:
        try:
            data = _fetch_live(tok)
            if data:
                c.update(data=data, fetched_at=now, retry_after_until=0, status="ok")
                good = data
        except urllib.error.HTTPError as e:
            if e.code == 429:
                c["status"] = "rate_limited"
                c["retry_after_until"] = now + max(int(e.headers.get("retry-after") or 300), 60)
            elif e.code in (401, 403):
                c["status"] = "login_expired"
                c["retry_after_until"] = now + 60
            else:
                c["status"] = "error"
                c["retry_after_until"] = now + 300
        except Exception:
            c["status"] = "error"
            c["retry_after_until"] = now + 120
        _save_cache(c)
    elif fresh and c.get("status") != "ok" and tok:
        c["status"] = "ok"
        _save_cache(c)
    if good and now - c.get("fetched_at", 0) < STALE_OK:
        return dict(good, fetched_at=c.get("fetched_at"))
    return None


def _fetch_live(tok):
    """One request. Returns {"five_hour": {"used_percentage", "resets_at"}, "seven_day": {...}, "limits": [...]}."""
    req = urllib.request.Request(URL, headers={
        "Authorization": f"Bearer {tok}",
        "Content-Type": "application/json",
        "User-Agent": "claude-code/2.1.318",
        "anthropic-beta": "oauth-2025-04-20",
    })
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.load(r)
    out = {}
    # Generic list of every limit on the plan (session, weekly, per-model weekly...), as /usage shows them.
    names = {"session": "5-hour limit", "weekly_all": "Weekly · all models"}
    lims = []
    for l in data.get("limits") or []:
        label = names.get(l.get("kind"))
        model = ((l.get("scope") or {}).get("model") or {}).get("display_name")
        if not label:
            label = f"Weekly · {model}" if model else str(l.get("kind", "limit")).replace("_", " ").title()
        reset = _when(l.get("resets_at"))
        lims.append({"label": label, "percent": float(l.get("percent") or 0),
                     "resets_at": reset.timestamp() if reset else None, "severity": l.get("severity")})
    if lims:
        out["limits"] = lims
    for key in ("five_hour", "seven_day"):
        w = data.get(key) or {}
        pct = w.get("utilization", w.get("used_percentage"))
        if pct is not None:
            reset = _when(w.get("resets_at"))
            out[key] = {"used_percentage": float(pct), "resets_at": reset.timestamp() if reset else None}
    return out or None
