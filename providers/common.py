"""Shared shape for every provider's snapshot, so the widget, tray and keyboard can draw any of them."""
from datetime import datetime, timezone

STALE_AFTER = 15 * 60  # seconds; older numbers are always labelled with their time


def _dt(ts):
    return datetime.fromtimestamp(ts, timezone.utc) if ts else None


def build(pid, name, limits, fetched_at, status="ok", stats=None, passive=False, now=None):
    """limits: [{"label", "kind": "session"|"week"|"other", "percent", "resets_at": epoch|None}].

    passive=True: the numbers only change when this AI is used on this computer (e.g. Codex), so being old
    is normal rather than a warning.
    """
    now = now or datetime.now(timezone.utc)
    rows, session, week, session_over = [], None, None, False
    for l in limits:
        reset = _dt(l.get("resets_at"))
        over = bool(reset and reset <= now)          # that window has reset since we last heard: back to 0
        row = {"label": l["label"], "pct": 0.0 if over else min(max(l["percent"], 0) / 100, 1.0),
               "reset_at": None if over else reset}
        rows.append(row)
        if l["kind"] == "session" and session is None:
            session, session_over = row, over
        elif l["kind"] == "week" and week is None:
            week = row
    main = session or week or {"pct": 0.0, "reset_at": None}
    updated = _dt(fetched_at)
    stale = bool(updated and (now - updated).total_seconds() > STALE_AFTER)
    return {
        "provider": pid, "name": name, "source": "real", "api_status": status, "passive": passive,
        "pct": main["pct"], "reset_at": main["reset_at"], "projected": 0.0,
        "week_pct": week["pct"] if week else None, "week_reset_at": week["reset_at"] if week else None,
        "limits": rows, "updated": updated, "stale": stale, "idle": stale and passive and session_over,
        "stats": stats, "login_expires_at": None, "battery": None,
    }
