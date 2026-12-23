"""Read Claude Code usage from local session logs (~/.claude/projects/**/*.jsonl)."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECTS = Path.home() / ".claude" / "projects"
WINDOW = timedelta(hours=5)


def _entries(since):
    seen = set()
    for f in PROJECTS.rglob("*.jsonl"):
        if datetime.fromtimestamp(f.stat().st_mtime, timezone.utc) < since:
            continue
        with f.open(encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    d = json.loads(line)
                    msg = d["message"]
                    u = msg["usage"]
                    ts = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00"))
                except (ValueError, KeyError, TypeError):
                    continue
                if ts < since:
                    continue
                key = (msg.get("id"), d.get("requestId"))
                if key in seen:
                    continue
                seen.add(key)
                yield ts, msg.get("model", ""), u


def snapshot(token_budget):
    """Usage in the current 5-hour block and today (local time)."""
    now = datetime.now(timezone.utc)
    today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    since = min(now - WINDOW * 2, today.astimezone(timezone.utc))
    rows = sorted(_entries(since))

    # 5h blocks start at the first message after the previous block expired (floored to the hour).
    block_start = None
    for ts, _, _ in rows:
        if block_start is None or ts >= block_start + WINDOW:
            block_start = ts.replace(minute=0, second=0, microsecond=0)
    active = block_start is not None and now < block_start + WINDOW

    def tok(u):  # tokens that count toward usage; cache reads are cheap, so excluded
        return u.get("input_tokens", 0) + u.get("output_tokens", 0) + u.get("cache_creation_input_tokens", 0)

    block = [r for r in rows if active and r[0] >= block_start]
    block_tokens = sum(tok(u) for _, _, u in block)
    today_tokens = sum(tok(u) for ts, _, u in rows if ts >= today)
    models = {}
    for _, m, u in block:
        models[m] = models.get(m, 0) + tok(u)

    # Pace: where this block ends up if you keep the current burn rate until reset.
    projected = 0.0
    if active and token_budget:
        elapsed = max((now - block_start).total_seconds(), 15 * 60)  # damp the first minutes
        projected = min(block_tokens / elapsed * WINDOW.total_seconds() / token_budget, 1.5)

    return {
        "block_tokens": block_tokens,
        "pct": min(block_tokens / token_budget, 1.0) if token_budget else 0.0,
        "projected": projected,
        "reset_at": (block_start + WINDOW).astimezone() if active else None,
        "reset_in": (block_start + WINDOW - now) if active else None,
        "today_tokens": today_tokens,
        "messages": len(block),
        "top_model": max(models, key=models.get) if models else None,
    }


def _nice_model(m):
    if not m:
        return None
    parts = m.replace("claude-", "").split("-")
    return parts[0].capitalize() + (" " + ".".join(parts[1:]) if len(parts) > 1 else "")


def stats(now=None):
    """Today's local Claude Code stats: tokens in/out, top model, last-5h activity (15-min bars)."""
    now = now or datetime.now(timezone.utc)
    today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    since = min(today.astimezone(timezone.utc), now - WINDOW)
    tin = tout = 0
    by_model = {}
    bars = [0] * 20
    for ts, model, u in _entries(since):
        cw = u.get("cache_creation_input_tokens", 0)
        inp, out, cr = u.get("input_tokens", 0), u.get("output_tokens", 0), u.get("cache_read_input_tokens", 0)
        if ts >= today:
            tin += inp + cw + cr
            tout += out
            by_model[model] = by_model.get(model, 0) + inp + cw + out
        age = (now - ts).total_seconds()
        if 0 <= age < WINDOW.total_seconds():
            bars[19 - int(age // 900)] += inp + cw + out
    top = max(by_model, key=by_model.get) if by_model else None
    return {"in": tin, "out": tout, "top_model": _nice_model(top), "bars": bars}


def meter_snapshot(_token_budget=None):
    """Claude's snapshot plus keyboard battery, for running meter.py or tray.py on their own."""
    from battery import battery_percent
    from providers import claude
    return dict(claude.snapshot(), battery=battery_percent())


if __name__ == "__main__":
    from config import TOKEN_BUDGET
    print(snapshot(TOKEN_BUDGET))
