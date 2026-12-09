"""Claude Meter — one app for everything (replaces running meter.py, widget.py and tray.py separately).

  pythonw app.py

  Tray icon     walking Clawd ⇄ usage ring; hover for details; right-click for the menu
  Widget        docked on the taskbar, floating, or hidden            (Ctrl+Alt+W)
  Keyboard      keeps the RK N99 screen updated while the cable is in   (Ctrl+Alt+C shows it)
  Alerts        Windows notification at 75% / 90% and when the session resets

Usage is read once a minute and shared by all three.
"""
import json
import sys
import threading
import time
import traceback
from datetime import date, datetime, timezone
from pathlib import Path

import hid
import pystray

from config import ALERT_LEVELS, HOTKEY, TOKEN_BUDGET, UPDATE_EVERY
from hotkey import listen
from render import CLAY, FRAME_DELAY, FRAMES, TZ, _accent, render_frames, status_note
from rk_screen import PID, VID, ScreenError, show, upload_frames
from tray import _clawd_icon, _pct_icon
from usage import meter_snapshot
from usage_api import reset_state, sign_in
from widget import Widget

DATA_EVERY = 60
CABLE_POLL = 15
LOGIN_WARN_DAYS = 3  # heads-up this many days before Claude's 30-day login runs out


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class App:
    def __init__(self):
        self.snap = None
        self.lock = threading.Lock()
        self.kb_sync = True
        self.kb_connected = False
        self._alerted = set()
        self._last_reset = None
        self._told_login = False
        self._warned_day = None
        self._signing_in = False

        self.widget = Widget(provider=lambda: self.snap, on_sign_in=self._sign_in)
        self.root = self.widget.root
        self.tray = pystray.Icon("claude-meter", _clawd_icon(0, CLAY), "Claude Meter", menu=self._menu())

    # ---------- menu ----------
    def _menu(self):
        mode = lambda m: (lambda item: (self.widget.state["mode"] == m and self.widget.visible)
                          if m != "hidden" else not self.widget.visible)
        set_mode = lambda m: (lambda icon, item: self.root.after(0, self.widget.set_mode, m))
        return pystray.Menu(
            pystray.MenuItem(lambda item: self._summary(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Widget", pystray.Menu(
                pystray.MenuItem("Docked on taskbar", set_mode("dock"), checked=mode("dock"), radio=True),
                pystray.MenuItem("Floating", set_mode("float"), checked=mode("float"), radio=True),
                pystray.MenuItem("Hidden", set_mode("hidden"), checked=mode("hidden"), radio=True),
            )),
            pystray.MenuItem("Show on keyboard", lambda: self._show_kb(), default=True),
            pystray.MenuItem("Update keyboard now", lambda: setattr(self, "_force_kb", True)),
            pystray.MenuItem("Keep keyboard updated", lambda: setattr(self, "kb_sync", not self.kb_sync),
                             checked=lambda item: self.kb_sync),
            pystray.MenuItem("Refresh now", lambda: threading.Thread(target=self._fetch, daemon=True).start()),
            pystray.MenuItem(lambda item: "Sign in to Claude\u2026  (needed)" if self._needs_login() else "Sign in to Claude\u2026",
                             lambda: self._sign_in()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda: self.root.after(0, self._quit)),
        )

    def _summary(self):
        s = self.snap
        if not s:
            return "Loading…"
        t = f"Session {round(s['pct'] * 100)}%"
        note = status_note(s)
        if note:
            t += f" ({note[0]})"
        elif s.get("reset_at"):
            t += " · resets " + s["reset_at"].astimezone(TZ).strftime("%I:%M %p").lstrip("0")
        if s.get("week_pct") is not None:
            t += f" · week {round(s['week_pct'] * 100)}%"
        return t

    def _tooltip(self):
        s = self.snap
        lines = [self._summary()]
        if s and s.get("battery") is not None:
            lines.append(f"Keyboard battery {s['battery']}%")
        lines.append("Keyboard screen: " + ("connected" if self.kb_connected else "cable unplugged"))
        return "\n".join(lines)[:127]

    # ---------- data ----------
    def _fetch(self):
        try:
            s = meter_snapshot(TOKEN_BUDGET)
        except Exception:
            traceback.print_exc()
            return
        self.snap = s
        try:
            self.root.after(0, self.widget._refresh_once)
        except RuntimeError:
            pass
        self.tray.title = self._tooltip()
        self.tray.update_menu()
        self._alerts(s)
        self._login_notices(s)

    def _needs_login(self):
        return bool(self.snap) and self.snap.get("api_status") == "needs_login"

    def _login_notices(self, s):
        """Notify only for a real sign-in need (never for a routine token renewal), plus a heads-up before the 30-day login ends."""
        st = s.get("api_status")
        if st == "needs_login":
            if not self._told_login:
                self._told_login = True
                self.tray.notify("Claude needs you to sign in again. Click the widget, or right-click the tray icon "
                                 "and choose Sign in to Claude.", "Claude Meter")
        elif st == "ok":
            self._told_login = False
        le = s.get("login_expires_at")
        if le and st in ("ok", "renewing"):
            days = (le - datetime.now(timezone.utc)).total_seconds() / 86400
            if 0 < days <= LOGIN_WARN_DAYS and self._warned_day != date.today():
                self._warned_day = date.today()
                left = f"{max(1, round(days))} day(s)" if days >= 1 else f"{max(1, int(days * 24))} hour(s)"
                self.tray.notify(f"Your Claude login runs out in about {left}. Sign in again from the tray menu "
                                 "to avoid a gap in the meter.", "Claude Meter")

    def _sign_in(self, *_):
        """Open Claude Code's own browser sign-in, wait for it, then refresh. We never see the credentials."""
        if self._signing_in:
            return
        self._signing_in = True

        def go():
            try:
                proc = sign_in()
                if proc is None:
                    self.tray.notify("Couldn't find the Claude Code command. Install Claude Code, or run /login inside it.",
                                     "Claude Meter")
                    return
                self.tray.notify("Finish signing in in the browser window that just opened.", "Claude Meter")
                proc.wait()
                reset_state()
                self._fetch()
                live = (self.snap or {}).get("api_status") == "ok"
                self.tray.notify("Signed in. The meter is live again." if live else "Sign-in finished. Checking your usage\u2026",
                                 "Claude Meter")
            except Exception as e:
                log("sign-in failed:", e)
            finally:
                self._signing_in = False
        threading.Thread(target=go, daemon=True).start()

    def _data_loop(self):
        while True:
            self._fetch()
            time.sleep(DATA_EVERY)

    def _alerts(self, s):
        pct = s["pct"]
        reset = s.get("reset_at")
        if reset != self._last_reset and self._last_reset is not None and pct < 0.05:
            self.tray.notify("Your Claude session has reset. Fresh limit.", "Claude Meter")
            self._alerted.clear()
        self._last_reset = reset
        for lvl in ALERT_LEVELS:
            if pct >= lvl and lvl not in self._alerted:
                self._alerted.add(lvl)
                tail = " (estimated)" if s.get("source") == "estimate" else ""
                self.tray.notify(f"Claude session at {round(pct * 100)}%{tail}.", "Claude Meter")
        if pct < min(ALERT_LEVELS):
            self._alerted.clear()

    # ---------- tray animation ----------
    def _tray_loop(self):
        step = 0
        while True:
            try:
                s = self.snap
                color = _accent(s) if s else CLAY
                phase = step % 16
                if phase < 8 or not s:
                    self.tray.icon = _clawd_icon(phase % 4, color)
                elif phase == 8:
                    self.tray.icon = _pct_icon(s["pct"], color)
            except Exception as e:  # a failed icon update must never stop the animation thread
                log("tray icon update failed:", type(e).__name__, e)
                time.sleep(2)
            step += 1
            time.sleep(0.25)

    # ---------- keyboard ----------
    @staticmethod
    def _cable():
        return any(d["usage_page"] == 0xFF03 for d in hid.enumerate(VID, PID))

    @staticmethod
    def _fp(s):
        # Only meaningful changes re-upload (each upload shows the keyboard's loading screen ~80 s):
        # usage in 5% steps, color state, reset time, weekly in 5% steps, battery in 25% steps, data source.
        reset_at = s["reset_at"].strftime("%H:%M") if s.get("reset_at") else None
        week = int(s["week_pct"] * 20) if s.get("week_pct") is not None else None
        batt = s["battery"] // 25 if s.get("battery") is not None else None
        asof = s["updated"].strftime("%H:%M") if s.get("stale") and s.get("updated") else None
        return [int(s["pct"] * 20), str(_accent(s)), reset_at, week, batt, s.get("source"), asof,
                s.get("api_status") == "needs_login"]

    KB_STATE = Path(__file__).with_name("kb_state.json")

    def _load_kb_fp(self):
        try:
            return json.loads(self.KB_STATE.read_text(encoding="utf-8")).get("fp")
        except (OSError, ValueError):
            return None

    def _save_kb_fp(self, fp):
        try:
            self.KB_STATE.write_text(json.dumps({"fp": fp}), encoding="utf-8")
        except OSError:
            pass

    def _keyboard_loop(self):
        # The screen keeps its image while unplugged, so remember what's on it: a reconnect with
        # unchanged numbers just shows it (instant) instead of a ~80 s re-upload.
        last_fp, last_push = self._load_kb_fp(), 0.0
        self._force_kb = False
        while True:
            try:
                connected = self._cable()
                if connected != self.kb_connected:
                    log("keyboard cable", "connected" if connected else "removed")
                    self.kb_connected = connected
                    self.tray.title = self._tooltip()
                    if connected and self.snap and self._fp(self.snap) == last_fp:
                        try:
                            with self.lock:
                                show(FRAMES, FRAME_DELAY)
                            log("keyboard: unchanged, showing stored meter")
                        except Exception as e:
                            log("keyboard: show failed:", e)
                s = self.snap
                if connected and self.kb_sync and s:
                    fp = self._fp(s)
                    due = fp != last_fp and (last_fp is None or time.time() - last_push >= UPDATE_EVERY)
                    if due or self._force_kb:
                        self._force_kb = False
                        try:
                            with self.lock:
                                upload_frames(render_frames(s), delay=FRAME_DELAY, verbose=False)
                        except OSError:
                            log("keyboard: upload interrupted (cable removed?); will retry")
                            last_fp = None
                            time.sleep(CABLE_POLL)
                            continue
                        last_fp, last_push = fp, time.time()
                        self._save_kb_fp(fp)
                        log(f"keyboard updated: {round(s['pct'] * 100)}%")
            except ScreenError as e:
                log("keyboard:", e)
            except Exception:
                traceback.print_exc()
            time.sleep(CABLE_POLL)

    def _show_kb(self):
        def go():
            if not self.kb_connected:
                self.tray.notify("Plug in the keyboard's USB cable to show the meter on it.", "Claude Meter")
                return
            try:
                with self.lock:
                    show(FRAMES, FRAME_DELAY)
            except Exception as e:
                log("show failed:", e)
        threading.Thread(target=go, daemon=True).start()

    # ---------- lifecycle ----------
    def _quit(self):
        self.tray.stop()
        self.root.destroy()

    def run(self):
        if listen(HOTKEY, self._show_kb):
            log(f"hotkey {HOTKEY} -> show on keyboard")
        for target in (self._data_loop, self._tray_loop, self._keyboard_loop):
            threading.Thread(target=target, daemon=True).start()
        self.tray.run_detached()
        self.widget.run()  # Tk main loop on the main thread


if __name__ == "__main__":
    if sys.stdout is None:  # pythonw: log to a file next to the script
        sys.stdout = sys.stderr = open(Path(__file__).with_name("app.log"), "a", encoding="utf-8", buffering=1)
    App().run()
