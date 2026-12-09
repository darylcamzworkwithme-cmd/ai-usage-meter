"""OPTIONAL real-usage source: the same endpoint Claude Code's /usage screen calls.

Disabled by default (config.USE_USAGE_API = False). It is undocumented by Anthropic and may change.
When enabled it reads Claude Code's own login token from ~/.claude/.credentials.json and sends it
only to api.anthropic.com (exactly what Claude Code itself does). Nothing is stored or sent elsewhere.
Approach used by e.g. github.com/jens-duttke/usage-monitor-for-claude.

Login handling (this app never refreshes, rotates or stores tokens itself; Claude Code does that):
  - The access token lasts ~8 h. Shortly before it ends (and after sleep/wake or a restart) we ask
    Claude Code to renew it by running `claude auth status` (no prompt, no usage). If that doesn't work
    straight away (network not back yet after wake, etc.) we retry quickly, then every 10 minutes,
    and the meter says "refreshing", never "sign in".
  - Only when Claude Code says it is signed out, the 30-day login has run out, or renewals keep failing
    for 45 minutes does the status become "needs_login", and `sign_in()` opens Claude Code's own browser
    sign-in. Every renewal/sign-in event is written to ~/.claude/rk-usage-events.log.

status(): ok | renewing | needs_login | no_cli | rate_limited | error | unknown
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = "https://api.anthropic.com/api/oauth/usage"
CREDS = Path.home() / ".claude" / ".credentials.json"
CACHE = Path.home() / ".claude" / "rk-usage-api.json"       # last good response + login/backoff state
EVENTS = Path.home() / ".claude" / "rk-usage-events.log"    # history of renewals / sign-ins, for diagnosis

MIN_INTERVAL = 300        # ask Anthropic at most every 5 minutes (the endpoint is rate-limited)
STALE_OK = 8 * 86400      # keep the last real numbers (shown "as of <time>") rather than a misleading estimate
RENEW_BEFORE = 20 * 60    # start renewing when the access token has < 20 min left (or is already expired)
RENEW_RETRY = (0, 30, 60, 120, 300)   # seconds between renewal attempts, then every 10 minutes
RENEW_GRACE = 45 * 60     # trouble renewing is "refreshing", not "sign in", for this long
_WIN = sys.platform.startswith("win")


def _when(v):
    if not v:
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v, timezone.utc)
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _hhmm(ts):
    return datetime.fromtimestamp(ts).strftime("%m-%d %H:%M") if ts else "?"


# ---------- history log ----------
def _event(msg):
    print(time.strftime("%H:%M:%S"), "auth:", msg, flush=True) if sys.stdout else None
    try:
        EVENTS.parent.mkdir(parents=True, exist_ok=True)
        with EVENTS.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
        if EVENTS.stat().st_size > 60_000:  # keep the file small: last 300 lines
            lines = EVENTS.read_text(encoding="utf-8").splitlines()[-300:]
            EVENTS.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


# ---------- cache ----------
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


# ---------- Claude Code login ----------
def _token_state():
    """(access token or None, access-token expiry seconds or None, 30-day login expiry seconds or None). Never raises."""
    tok = exp = refresh_exp = None
    try:
        o = json.loads(CREDS.read_text(encoding="utf-8"))["claudeAiOauth"]
        tok, exp, refresh_exp = o.get("accessToken"), o.get("expiresAt"), o.get("refreshTokenExpiresAt")
    except Exception:
        try:  # macOS keeps the login in the Keychain (public/macOS build)
            from platform_support import claude_access_token
            tok = claude_access_token()
        except Exception:
            pass
    return tok, (exp / 1000 if exp else None), (refresh_exp / 1000 if refresh_exp else None)


def _find_claude():
    exe = shutil.which("claude")
    if exe:
        return exe
    home = Path.home()
    for p in (Path(os.environ.get("APPDATA", "")) / "npm" / "claude.cmd", home / ".local" / "bin" / "claude.exe",
              home / ".local" / "bin" / "claude", Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "claude" / "claude.exe",
              Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")):
        if p.exists():
            return str(p)
    return None


def _auth_status():
    """`claude auth status --json` -> (dict or None, error text or None).

    Claude Code renews its own access token as a side effect when it's near expiry. No prompt is sent and
    no usage is consumed.
    """
    exe = _find_claude()
    if not exe:
        return None, "Claude Code command not found"
    try:
        r = subprocess.run([exe, "auth", "status", "--json"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=90, creationflags=0x08000000 if _WIN else 0)  # no console flash
        return json.loads(r.stdout), None
    except subprocess.TimeoutExpired:
        return None, "timed out"
    except Exception as e:
        return None, type(e).__name__


def _sign_in_args():
    try:
        from config import SIGN_IN_ARGS
        return list(SIGN_IN_ARGS)
    except Exception:
        return ["--claudeai"]


def sign_in():
    """Open Claude Code's own browser sign-in (OAuth redirect). We never see the credentials.

    Returns the running process (wait() on it, then call reset_state()), or None if Claude Code isn't installed.
    On Windows a console window shows progress, in case the browser asks you to paste a code back.
    """
    exe = _find_claude()
    if not exe:
        _event("sign-in: Claude Code command not found")
        return None
    args = [exe, "auth", "login"] + _sign_in_args()
    _event("sign-in started: claude " + " ".join(args[1:]))
    return subprocess.Popen(args, creationflags=0x00000010 if _WIN else 0)  # CREATE_NEW_CONSOLE


def reset_state():
    """Forget backoff/renewal state (after a sign-in) so the next check goes straight to Anthropic."""
    c = _load_cache()
    for k in ("renew_since", "renew_tries", "renew_last", "retry_after_until", "force_renew"):
        c[k] = 0
    c["force_fetch"] = True
    c["status"] = "renewing"
    _save_cache(c)
    _event("state reset after sign-in")


def status():
    """ok | renewing | needs_login | no_cli | rate_limited | error | unknown"""
    s = _load_cache().get("status", "unknown")
    return "needs_login" if s == "login_expired" else s  # old cache value


def login_info():
    """{'status': ..., 'login_expires_at': seconds or None} (the 30-day login, not the 8-hour token)."""
    c = _load_cache()
    return {"status": status(), "login_expires_at": c.get("login_expires_at")}


def fetch():
    """Cached, rate-limit-aware wrapper: returns the latest real usage (adds "fetched_at"), or None."""
    c = _load_cache()
    now = time.time()
    good = c.get("data")
    fresh = bool(good) and now - c.get("fetched_at", 0) < MIN_INTERVAL and not c.pop("force_fetch", False)

    tok, exp, refresh_exp = _token_state()
    if refresh_exp:
        c["login_expires_at"] = refresh_exp
    usable = bool(tok) and (exp is None or exp > now)
    wants_renewal = (not tok) or (exp is not None and exp - now < RENEW_BEFORE) or bool(c.get("force_renew"))

    if wants_renewal:
        if not c.get("renew_since"):
            c["renew_since"], c["renew_tries"], c["renew_last"] = now, 0, 0
            _event(f"token needs renewing (valid until {_hhmm(exp)}); asking Claude Code to renew it")
        n = c.get("renew_tries", 0)
        gap = RENEW_RETRY[n] if n < len(RENEW_RETRY) else 600
        if now - c.get("renew_last", 0) >= gap:
            c["renew_last"], c["renew_tries"], c["force_renew"] = now, n + 1, False
            auth, err = _auth_status()
            if auth is not None:
                c["cli_logged_in"] = bool(auth.get("loggedIn"))
                le = _when(auth.get("loginExpiresAt"))
                if le:
                    c["login_expires_at"] = le.timestamp()
            tok, exp, refresh_exp = _token_state()
            usable = bool(tok) and (exp is None or exp > time.time())
            renewed = usable and exp is not None and exp - time.time() > RENEW_BEFORE
            who = (f"Claude Code says {'signed in' if c.get('cli_logged_in') else 'SIGNED OUT'}" if auth is not None
                   else f"could not ask Claude Code: {err}")
            _event(f"renewal attempt #{n + 1}: " + (f"renewed, valid until {_hhmm(exp)}" if renewed else f"not renewed ({who})"))
            if renewed:
                c["renew_since"], c["renew_tries"] = 0, 0
    elif c.get("renew_since"):
        _event(f"login healthy again (valid until {_hhmm(exp)})")
        c["renew_since"], c["renew_tries"] = 0, 0

    if not usable:
        since = c.get("renew_since") or now
        le = c.get("login_expires_at")
        signed_out = c.get("cli_logged_in") is False or bool(le and le <= now)
        if _find_claude() is None:
            new = "no_cli"
        elif signed_out or now - since > RENEW_GRACE:
            new = "needs_login"
        else:
            new = "renewing"
        if new != c.get("status"):
            _event(f"status -> {new}")
        c["status"] = new
        _save_cache(c)
    else:
        blocked = now < c.get("retry_after_until", 0)
        if not fresh and not blocked:
            try:
                data = _fetch_live(tok)
                if data:
                    c.update(data=data, fetched_at=now, retry_after_until=0)
                    good = data
                    if c.get("status") != "ok":
                        _event("status -> ok")
                    c["status"] = "ok"
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    c["status"] = "rate_limited"
                    c["retry_after_until"] = now + max(int(e.headers.get("retry-after") or 300), 60)
                elif e.code in (401, 403):  # token not accepted although unexpired: renew it, then judge
                    c["status"], c["force_renew"] = "renewing", True
                    c["renew_since"] = c.get("renew_since") or now
                    _event(f"Anthropic rejected the token (HTTP {e.code}); will renew it")
                else:
                    c["status"], c["retry_after_until"] = "error", now + 300
            except Exception:
                c["status"], c["retry_after_until"] = "error", now + 120
        elif fresh and c.get("status") not in ("ok", "rate_limited"):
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
