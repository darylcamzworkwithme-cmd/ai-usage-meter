"""OpenAI: your Codex limits.

  1. Live, by asking the installed Codex program (`codex app-server`, account/rateLimits/read) every 5 minutes.
     Codex uses its own login; this app never reads, stores or sends a token. No model call, no usage.
  2. Otherwise the last reading Codex saved in its own session files (~/.codex/sessions), shown with its time.

Today's tokens and the activity graph always come from those files. Covers Codex, not ordinary ChatGPT chats.
"""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import codex_app

from .common import build

ID, NAME = "openai", "OpenAI"
ROOT = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
KEEP_DAYS = 8                    # weekly window + a day
LIVE_EVERY = 300
_live = {"next": 0.0, "at": 0.0, "limits": {}, "error": None}
_files = {}                      # path -> (size, mtime, parsed): unchanged files are never re-read


def available():
    return (ROOT / "sessions").is_dir()


def _ask_live(timeout=25):
    """Limits by id, straight from Codex. Raises if it can't be asked."""
    p = subprocess.Popen([codex_app.exe(), "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                         creationflags=0x08000000 if sys.platform.startswith("win") else 0)
    killer = threading.Timer(timeout, p.kill)
    killer.start()

    def send(o):
        p.stdin.write(json.dumps(o) + "\n")
        p.stdin.flush()
    try:
        send({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "ai-usage-meter", "version": "1.0"}}})
        for line in p.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("id") == 1:
                send({"method": "initialized"})
                send({"id": 2, "method": "account/rateLimits/read"})
            elif m.get("id") == 2:
                if "result" not in m:
                    raise RuntimeError(str((m.get("error") or {}).get("message"))[:120])
                r = m["result"]
                return r.get("rateLimitsByLimitId") or {"codex": r["rateLimits"]}
        raise RuntimeError("no answer")
    finally:
        killer.cancel()
        p.kill()
        p.wait()


def _norm(rl):
    """Live answers use camelCase; session files use snake_case."""
    win = lambda w: w and {"used_percent": w.get("usedPercent"), "window_minutes": w.get("windowDurationMins"),
                           "resets_at": w.get("resetsAt")}
    return {"limit_id": rl.get("limitId"), "limit_name": rl.get("limitName"),
            "primary": win(rl.get("primary")), "secondary": win(rl.get("secondary"))}


def _refresh_live():
    now = time.time()
    if now < _live["next"] or not codex_app.exe():
        return
    _live["next"] = now + LIVE_EVERY
    try:
        _live.update(limits={k: _norm(v) for k, v in _ask_live().items() if v}, at=now)
        err = None
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
    if err != _live["error"]:
        print(time.strftime("%H:%M:%S"), "openai:", f"live limits unavailable ({err}); using Codex's saved readings"
              if err else "live limits working again", flush=True)
        _live["error"] = err


def _parse_file(path):
    limits, tokens, model = [], [], None
    with open(path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if '"turn_context"' not in line and '"token_count"' not in line:
                continue
            try:
                j = json.loads(line)
                p = j.get("payload") or {}
                if j.get("type") == "turn_context":
                    model = p.get("model") or model
                    continue
                if p.get("type") != "token_count":
                    continue
                ts = datetime.fromisoformat(j["timestamp"].replace("Z", "+00:00"))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if p.get("rate_limits"):
                limits.append((ts, p["rate_limits"]))
            use = (p.get("info") or {}).get("last_token_usage")
            total = ((p.get("info") or {}).get("total_token_usage") or {}).get("total_tokens")
            if use and not (tokens and total is not None and tokens[-1][3] == total):   # skip repeated events
                tokens.append((ts, model, use, total))
    return limits, tokens


def _read():
    limits, tokens, cutoff, seen = [], [], time.time() - KEEP_DAYS * 86400, set()
    for p in (ROOT / "sessions").rglob("*.jsonl"):
        try:
            st = p.stat()
            if st.st_mtime < cutoff:
                continue
            seen.add(p)
            hit = _files.get(p)
            if not hit or hit[:2] != (st.st_size, st.st_mtime):
                hit = _files[p] = (st.st_size, st.st_mtime, _parse_file(p))
        except OSError:
            continue
        limits += hit[2][0]
        tokens += hit[2][1]
    for p in set(_files) - seen:
        del _files[p]
    return limits, tokens


def _rows(rl, prefix=""):
    out = []
    for key in ("primary", "secondary"):
        w = rl.get(key)
        if not w or w.get("used_percent") is None:
            continue
        mins = w.get("window_minutes") or 0
        kind = "week" if mins >= 7 * 1440 else "session"
        name = "Weekly limit" if kind == "week" else f"{round(mins / 60) or 5}-hour limit"
        out.append({"label": f"{prefix}{name}", "kind": "other" if prefix else kind,
                    "percent": float(w["used_percent"]), "resets_at": w.get("resets_at")})
    return out


def _stats(tokens, now):
    today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    tin = tout = 0
    models, bars = {}, [0] * 20
    for ts, model, u, _ in tokens:
        inp, out, cached = u.get("input_tokens", 0), u.get("output_tokens", 0), u.get("cached_input_tokens", 0)
        fresh = max(inp - cached, 0) + out
        if ts >= today:
            tin, tout = tin + inp, tout + out
            models[model] = models.get(model, 0) + fresh
        age = (now - ts).total_seconds()
        if 0 <= age < 5 * 3600:
            bars[19 - int(age // 900)] += fresh
    top = max(models, key=models.get) if models else None
    return {"in": tin, "out": tout, "top_model": top.replace("gpt-", "GPT-") if top else None, "bars": bars}


def snapshot(now=None, live=True):
    now = now or datetime.now(timezone.utc)
    limits, tokens = _read()
    newest = {}                                  # latest reading per limit ("codex", and any model-specific ones)
    for ts, rl in limits:
        k = rl.get("limit_id") or "codex"
        if k not in newest or ts > newest[k][0]:
            newest[k] = (ts, rl)
    if live:
        _refresh_live()
        ts = datetime.fromtimestamp(_live["at"], timezone.utc)
        for k, rl in _live["limits"].items():
            if k not in newest or ts > newest[k][0]:
                newest[k] = (ts, rl)
    rows, at = [], None
    if "codex" in newest:
        at = newest["codex"][0].timestamp()
        rows = _rows(newest["codex"][1])
    for k, (ts, rl) in newest.items():
        if k != "codex" and now - ts < timedelta(days=7):
            rows += _rows(rl, f"{rl.get('limit_name') or k} · ")
    return build(ID, NAME, rows, at, "ok" if rows else "no_data", _stats(tokens, now), passive=True, now=now)
