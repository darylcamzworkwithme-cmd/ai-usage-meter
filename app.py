"""AI usage meter: one app for everything.

  pythonw app.py

  Switch        Claude <-> OpenAI on the widget, the card or the tray menu     (Ctrl+Alt+S)
  Tray icon     the selected AI's mascot, alternating with a usage ring; right-click for the menu
  Widget        docked on the taskbar, floating, or hidden                     (Ctrl+Alt+W)
  Keyboard      keeps the RK N99 screen on the selected AI while the cable is in   (Ctrl+Alt+C shows it)
  Alerts        Windows notification at 75% / 90% and when a session resets, for every AI

Every AI is read once a minute, so switching is instant.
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

import providers
from battery import battery_percent
from config import ALERT_LEVELS, HOTKEY, SWITCH_HOTKEY, UPDATE_EVERY
from hotkey import listen
from providers import claude
from render import FRAMES, KB_DELAY, KB_FRAMES, TZ, _accent, render_frames, status_note
from rk_screen import Cancelled, PID, VID, ScreenError, show, upload_frames
from tray import _mascot_icon, _pct_icon
from widget import Widget

DATA_EVERY = 60
CABLE_POLL = 15
EVOLVE_MIN, EVOLVE_MAX = 1.8, 30   # seconds the mascot takes to change; give up waiting for the keyboard after
SWITCH_SETTLE = 0.4  # after a switch, wait this long before the keyboard upload, in case you flip back
TITLE = "AI Meter"
LOGIN_WARN_DAYS = 3  # heads-up this many days before Claude's 30-day login runs out


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class App:
    def __init__(self):
        self.providers = providers.enabled()
        self.snaps = {}                        # provider id -> latest snapshot
        self.fetching = threading.Lock()
        self.lock = threading.Lock()
        self.kb_sync = True
        self.kb_connected = False
        self.kb_wake = threading.Event()       # set to make the keyboard loop look right away
        self.switched_at = 0.0
        self.kb_done, self.kb_shows = 0.0, None    # upload progress (0..1); the AI now on the keyboard screen
        self._force_kb = False
        self._alerted, self._session = {}, {}
        self._told_login = False
        self._warned_day = None
        self._signing_in = False

        self.widget = Widget(provider=lambda: self.snap if self.snaps else None, on_sign_in=self._sign_in, on_switch=self._switch,
                             evolution=self._evolution)
        self.root = self.widget.root
        self.tray = pystray.Icon("claude-meter", _mascot_icon({"provider": self.active}, 0), TITLE, menu=self._menu())

    # ---------- which AI ----------
    @property
    def active(self):
        ids = [p.ID for p in self.providers]
        pid = self.widget.state.get("provider")
        return pid if pid in ids else ids[0]

    @property
    def snap(self):
        """The selected AI's snapshot, plus what the switch needs to draw itself. None until first read."""
        s = self.snaps.get(self.active)
        if s is None:
            return None
        return dict(s, switch=[{"id": p.ID, "name": p.NAME, "pct": self.snaps[p.ID]["pct"]}
                               for p in self.providers if p.ID in self.snaps])

    def _switch(self, pid=None):
        """Show another AI everywhere (pid=None: the next one)."""
        ids = [p.ID for p in self.providers]
        by_key = pid is None
        pid = pid or ids[(ids.index(self.active) + 1) % len(ids)]
        if pid == self.active or pid not in ids:
            return
        self.widget.state["provider"] = pid
        self.kb_done, self.switched_at = 0.0, time.time()
        log("switched to", pid, "(shortcut)" if by_key else "(click)")
        self.root.after(0, self._after_switch)

    def _evolution(self):
        """How far the mascot has turned into the new AI's (0..1), or None when it isn't changing.

        Follows the real keyboard upload when there is one, otherwise it's a short effect."""
        dt = time.time() - self.switched_at
        if dt > EVOLVE_MAX:
            return None
        t = dt / EVOLVE_MIN
        if self.kb_connected and self.kb_sync and self.kb_shows != self.active:
            t = min(t, self.kb_done, 0.99)
        return t if t < 1 else None

    def _after_switch(self):
        self.widget._save()
        self.widget._refresh_once()
        self.tray.title = self._tooltip()
        self.tray.update_menu()
        self.kb_wake.set()

    # ---------- menu ----------
    def _menu(self):
        mode = lambda m: (lambda item: (self.widget.state["mode"] == m and self.widget.visible)
                          if m != "hidden" else not self.widget.visible)
        set_mode = lambda m: (lambda icon, item: self.root.after(0, self.widget.set_mode, m))
        return pystray.Menu(
            pystray.MenuItem(lambda item: self._summary(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            *[self._ai_item(p) for p in self.providers],
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Widget", pystray.Menu(
                pystray.MenuItem("Docked on taskbar", set_mode("dock"), checked=mode("dock"), radio=True),
                pystray.MenuItem("Floating", set_mode("float"), checked=mode("float"), radio=True),
                pystray.MenuItem("Hidden", set_mode("hidden"), checked=mode("hidden"), radio=True),
            )),
            pystray.MenuItem("Show on keyboard", lambda: self._show_kb(), default=True),
            pystray.MenuItem("Update keyboard now", self._update_kb),
            pystray.MenuItem("Keep keyboard updated", lambda: setattr(self, "kb_sync", not self.kb_sync),
                             checked=lambda item: self.kb_sync),
            pystray.MenuItem("Refresh now", lambda: threading.Thread(target=self._fetch, daemon=True).start()),
            pystray.MenuItem(lambda item: "Sign in to Claude\u2026  (needed)" if self._needs_login() else "Sign in to Claude\u2026",
                             lambda: self._sign_in()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda: self.root.after(0, self._quit)),
        )

    def _ai_item(self, p):   # pystray refuses callbacks with extra (even default) arguments, hence the closure
        return pystray.MenuItem(lambda item: self._row(p), lambda icon, item: self._switch(p.ID),
                                checked=lambda item: p.ID == self.active, radio=True)

    def _row(self, p):
        s = self.snaps.get(p.ID)
        if not s:
            return p.NAME
        week = f"  \u00b7  week {round(s['week_pct'] * 100)}%" if s.get("week_pct") is not None else ""
        return f"{p.NAME}   {round(s['pct'] * 100)}%{week}"

    def _summary(self):
        s = self.snap
        if not s:
            return "Loading…"
        t = f"{s['name']} session {round(s['pct'] * 100)}%"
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
        with self.fetching:
            battery = battery_percent()
            for p in self.providers:             # one AI failing never blocks the others
                try:
                    self.snaps[p.ID] = dict(p.snapshot(), battery=battery)
                    self._alerts(self.snaps[p.ID])
                except Exception:
                    traceback.print_exc()
            try:
                self.root.after(0, self.widget._refresh_once)
            except RuntimeError:
                pass
            self.tray.title = self._tooltip()
            self.tray.update_menu()
            if "claude" in self.snaps:
                self._login_notices(self.snaps["claude"])

    def _needs_login(self):
        return self.snaps.get("claude", {}).get("api_status") == "needs_login"

    def _login_notices(self, s):
        """Notify only for a real sign-in need (never for a routine token renewal), plus a heads-up before the 30-day login ends."""
        st = s.get("api_status")
        if st == "needs_login":
            if not self._told_login:
                self._told_login = True
                self.tray.notify("Claude needs you to sign in again. Right-click the tray icon and choose "
                                 "Sign in to Claude.", TITLE)
        elif st == "ok":
            self._told_login = False
        le = s.get("login_expires_at")
        if le and st in ("ok", "renewing"):
            days = (le - datetime.now(timezone.utc)).total_seconds() / 86400
            if 0 < days <= LOGIN_WARN_DAYS and self._warned_day != date.today():
                self._warned_day = date.today()
                left = f"{max(1, round(days))} day(s)" if days >= 1 else f"{max(1, int(days * 24))} hour(s)"
                self.tray.notify(f"Your Claude login runs out in about {left}. Sign in again from the tray menu "
                                 "to avoid a gap in the meter.", TITLE)

    def _sign_in(self, *_):
        """Open Claude Code's own browser sign-in, wait for it, then refresh. We never see the credentials."""
        if self._signing_in:
            return
        self._signing_in = True

        def go():
            try:
                proc = claude.sign_in()
                if proc is None:
                    self.tray.notify("Couldn't find the Claude Code command. Install Claude Code, or run /login inside it.",
                                     TITLE)
                    return
                self.tray.notify("Finish signing in in the browser window that just opened.", TITLE)
                proc.wait()
                claude.after_sign_in()
                self._fetch()
                live = self.snaps.get("claude", {}).get("api_status") == "ok"
                self.tray.notify("Signed in. The meter is live again." if live else "Sign-in finished. Checking your usage\u2026",
                                 TITLE)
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
        """Per AI: once per level per session, and once when a session that was in use has reset."""
        pid, name, pct, reset = s["provider"], s["name"], s["pct"], s.get("reset_at")
        now = datetime.now(timezone.utc)
        told, (old_pct, old_reset) = self._alerted.setdefault(pid, set()), self._session.get(pid, (0.0, None))
        if old_reset and old_reset <= now:
            if old_pct >= 0.05:
                self.tray.notify(f"Your {name} session has reset. Fresh limit.", TITLE)
            told.clear()
        self._session[pid] = (pct, reset)
        due = [lvl for lvl in ALERT_LEVELS if pct >= lvl and lvl not in told]
        if due:                                 # jumping past both levels at once is still one notification
            told.update(due)
            tail = " (estimated)" if s.get("source") == "estimate" else ""
            self.tray.notify(f"{name} session at {round(pct * 100)}%{tail}.", TITLE)

    # ---------- tray animation ----------
    def _tray_loop(self):
        step = 0
        while True:
            try:
                s = self.snap
                color = _accent(s) if s else None
                phase = step % 16
                if phase < 8 or not s:
                    self.tray.icon = _mascot_icon(s or {"provider": self.active}, step % FRAMES, color)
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
        # Only meaningful changes re-upload (each upload shows the keyboard's loading screen):
        # usage in 5% steps, color state, reset time, weekly in 5% steps, battery in 25% steps, data source.
        reset_at = s["reset_at"].strftime("%H:%M") if s.get("reset_at") else None
        week = int(s["week_pct"] * 20) if s.get("week_pct") is not None else None
        batt = s["battery"] // 25 if s.get("battery") is not None else None
        asof = s["updated"].strftime("%d %H:%M") if s.get("stale") and s.get("updated") else None
        return [s["provider"], int(s["pct"] * 20), str(_accent(s)), reset_at, week, batt, s.get("source"), asof,
                s.get("api_status") == "needs_login", KB_FRAMES]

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
        # unchanged numbers just shows it (instant) instead of a re-upload.
        last_fp, last_push = self._load_kb_fp(), 0.0
        self.kb_shows = last_fp[0] if last_fp else None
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
                                show(KB_FRAMES, KB_DELAY)
                            log("keyboard: unchanged, showing stored meter")
                        except Exception as e:
                            log("keyboard: show failed:", e)
                s = self.snap
                if connected and self.kb_sync and s:
                    fp = self._fp(s)
                    now = time.time()
                    settled = now - self.switched_at >= SWITCH_SETTLE
                    other_ai = last_fp is None or fp[0] != last_fp[0]   # you switched: don't wait for the 30 minutes
                    due = settled and fp != last_fp and (other_ai or now - last_push >= UPDATE_EVERY)
                    if due or self._force_kb:
                        self._force_kb = False
                        log(f"keyboard: sending {s['name']}")
                        self.kb_done, self.kb_shows = 0.0, None
                        last_fp = None                      # until it finishes, the screen holds nothing usable
                        self._save_kb_fp(None)
                        started = time.time()
                        try:
                            with self.lock:
                                upload_frames(render_frames(s), delay=KB_DELAY, verbose=False,
                                              cancel=lambda: self.active != s["provider"],
                                              progress=lambda f: setattr(self, "kb_done", f))
                        except OSError:
                            log("keyboard: upload interrupted (cable removed?); will retry")
                            time.sleep(CABLE_POLL)
                            continue
                        last_fp, last_push, self.kb_shows = fp, time.time(), s["provider"]
                        self._save_kb_fp(fp)
                        log(f"keyboard updated: {s['name']} {round(s['pct'] * 100)}% ({time.time() - started:.0f} s)")
            except Cancelled:
                log("keyboard: you switched, starting over")
            except ScreenError as e:
                log("keyboard:", e)
            except Exception:
                traceback.print_exc()
            self.kb_wake.wait(CABLE_POLL)
            if self.kb_wake.is_set():
                self.kb_wake.clear()
                time.sleep(max(0.0, self.switched_at + SWITCH_SETTLE - time.time()))

    def _update_kb(self):
        self._force_kb = True
        self.kb_wake.set()

    def _show_kb(self):
        def go():
            if not self.kb_connected:
                self.tray.notify("Plug in the keyboard's USB cable to show the meter on it.", TITLE)
                return
            try:
                with self.lock:
                    show(KB_FRAMES, KB_DELAY)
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
        if len(self.providers) > 1:
            log(f"hotkey {SWITCH_HOTKEY} -> switch AI" if listen(SWITCH_HOTKEY, self._switch) else f"hotkey {SWITCH_HOTKEY} is taken")
        for target in (self._data_loop, self._tray_loop, self._keyboard_loop):
            threading.Thread(target=target, daemon=True).start()
        self.tray.run_detached()
        self.widget.run()  # Tk main loop on the main thread


if __name__ == "__main__":
    if sys.stdout is None:  # pythonw: log to a file next to the script
        sys.stdout = sys.stderr = open(Path(__file__).with_name("app.log"), "a", encoding="utf-8", buffering=1)
    App().run()
