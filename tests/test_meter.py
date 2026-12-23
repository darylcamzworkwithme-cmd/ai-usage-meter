"""python -m unittest discover tests     (no network, no real login, nothing written outside a temp folder)"""
import json
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: E402
import widget  # noqa: E402
from providers import claude, codex, common  # noqa: E402
from render import status_note  # noqa: E402

UTC = timezone.utc
NEW = """You are currently using your subscription to power your Claude Code usage

Current session: 11% used \u00b7 2h 4m of 5h \u00b7 resets Dec 23, 11:30pm (Asia/Taipei)
Current week (all models): 10% used \u00b7 day 2 of 7 \u00b7 resets Dec 29, 8am (Asia/Taipei)
Current week (Fable): 0% used \u00b7 resets Dec 29, 8am (Asia/Taipei)
Last 24h \u00b7 222 requests \u00b7 3 sessions
  71%  Start fresh when you switch tasks"""
OLD = "Current session: 8% used \u00b7 resets Dec 10, 5:09am (Asia/Taipei)"
SIGNED_OUT = "Estimated cost:        $0.0000\nUsage:                 0 input, 0 output"


class ClaudeText(unittest.TestCase):
    def test_both_known_wordings(self):
        now = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
        rows = claude.parse(NEW, now)
        self.assertEqual([(r["label"], r["kind"], r["percent"]) for r in rows],
                         [("5-hour limit", "session", 11), ("Weekly \u00b7 all models", "week", 10), ("Weekly \u00b7 Fable", "other", 0)])
        self.assertAlmostEqual(rows[0]["resets_at"], datetime.fromisoformat("2026-12-23T23:30").astimezone().timestamp(), delta=61)
        self.assertEqual(claude.parse(OLD, datetime(2026, 12, 9, 17, tzinfo=UTC))[0]["percent"], 8)

    def test_signed_out_and_junk_give_nothing(self):
        for t in (SIGNED_OUT, "", None, "hello"):
            self.assertEqual(claude.parse(t), [])

    def test_year_rollover_and_time_only(self):
        now = datetime(2026, 12, 30, 4, 0, tzinfo=UTC)
        r = claude.parse("Current week (all models): 5% used \u00b7 resets Jan 5, 8am", now)[0]["resets_at"]
        self.assertEqual(datetime.fromtimestamp(r).year, 2027)
        r = claude.parse("Current session: 5% used \u00b7 resets 3am", now)[0]["resets_at"]
        self.assertTrue(0 < r - now.timestamp() <= 86400)


class ClaudeRefresh(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.auth = {"loggedIn": True, "loginExpiresAt": "2027-01-21T08:20:00Z"}
        self.answer = {"num_turns": 0, "total_cost_usd": 0, "result": NEW}
        self.t = time.time()
        for p in (mock.patch.object(claude, "CACHE", d / "c.json"), mock.patch.object(claude, "EVENTS", d / "e.log"),
                  mock.patch.object(claude, "find_cli", lambda: "claude"), mock.patch("builtins.print"),
                  mock.patch.object(claude, "_ask_usage", side_effect=lambda: self._give(self.answer)),
                  mock.patch.object(claude, "_ask_auth", side_effect=lambda: self._give(self.auth)),
                  mock.patch.object(claude.time, "time", lambda: self.t)):
            p.start()
            self.addCleanup(p.stop)

    def _give(self, x):
        if isinstance(x, Exception):
            raise x
        return x

    def after(self, seconds):
        self.t += seconds
        return claude.refresh()

    def test_ok_then_asks_only_every_5_minutes(self):
        self.assertEqual(self.after(0)["status"], "ok")
        self.after(60), self.after(60)
        self.assertEqual(claude._ask_usage.call_count, 1)
        self.after(200)
        self.assertEqual(claude._ask_usage.call_count, 2)

    def test_offline_after_sleep_keeps_numbers_and_never_nags(self):
        self.after(0)
        self.answer = OSError("offline")
        c = self.after(301)
        self.assertEqual((c["status"], len(c["limits"])), ("renewing", 3))
        self.answer = {"num_turns": 0, "total_cost_usd": 0, "result": NEW}
        self.assertEqual(self.after(31)["status"], "ok")

    def test_signed_out_is_noticed_at_once(self):
        self.answer, self.auth = {"num_turns": 0, "result": SIGNED_OUT}, {"loggedIn": False}
        self.assertEqual(self.after(0)["status"], "needs_login")

    def test_long_failure_ends_as_sign_in(self):
        self.answer = OSError("x")
        self.after(0)
        for _ in range(12):
            c = self.after(300)
        self.assertEqual(c["status"], "needs_login")

    def test_stops_if_it_ever_costs_money(self):
        self.answer = {"num_turns": 1, "total_cost_usd": 0.01, "result": "hi"}
        self.after(0)
        for _ in range(20):
            self.after(3600)
        self.assertEqual(claude._ask_usage.call_count, 1)


def codex_line(ts, p5, pw, reset5, resetw, limit="codex"):
    return json.dumps({"timestamp": ts.isoformat().replace("+00:00", "Z"), "type": "event_msg", "payload": {
        "type": "token_count", "info": {"last_token_usage": {"input_tokens": 1000, "cached_input_tokens": 400, "output_tokens": 50},
                                        "total_token_usage": {"total_tokens": int(ts.timestamp())}},
        "rate_limits": {"limit_id": limit, "primary": {"used_percent": p5, "window_minutes": 300, "resets_at": reset5},
                        "secondary": {"used_percent": pw, "window_minutes": 10080, "resets_at": resetw}}}})


class Codex(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "sessions").mkdir()
        p = mock.patch.object(codex, "ROOT", self.root)
        p.start()
        self.addCleanup(p.stop)
        codex._files.clear()
        codex._live.update(next=0.0, at=0.0, limits={}, error=None)
        self.now = datetime.now(UTC)

    def write(self, *lines):
        (self.root / "sessions/a.jsonl").write_text("\n".join(lines) + '\n{"broken', encoding="utf-8")

    def test_newest_reading_wins_and_old_is_labelled(self):
        t = self.now.timestamp()
        self.write(codex_line(self.now - timedelta(hours=1), 12, 4, t + 3600, t + 9e4),
                   codex_line(self.now - timedelta(hours=2), 9, 3, t + 3600, t + 9e4))
        s = codex.snapshot(live=False)
        self.assertEqual((s["pct"], s["week_pct"]), (.12, .04))
        self.assertTrue(status_note(s)[0].startswith("as of"))

    def test_window_over_reads_zero_and_idle(self):
        t = self.now.timestamp()
        self.write(codex_line(self.now - timedelta(hours=6), 80, 40, t - 60, t + 9e4))
        s = codex.snapshot(live=False)
        self.assertEqual((s["pct"], s["week_pct"], s["idle"]), (0, .4, True))

    def test_live_beats_files_and_failure_falls_back(self):
        t = self.now.timestamp()
        self.write(codex_line(self.now - timedelta(hours=1), 12, 4, t + 3600, t + 9e4))
        live = {"codex": {"limitId": "codex", "primary": {"usedPercent": 33, "windowDurationMins": 300, "resetsAt": t + 3600},
                          "secondary": {"usedPercent": 7, "windowDurationMins": 10080, "resetsAt": t + 9e4}}}
        with mock.patch.object(codex.codex_app, "exe", lambda: "codex"), mock.patch("builtins.print"):
            with mock.patch.object(codex, "_ask_live", side_effect=OSError("no")):
                self.assertEqual(codex.snapshot()["pct"], .12)
            codex._live["next"] = 0
            with mock.patch.object(codex, "_ask_live", return_value=live):
                s = codex.snapshot()
        self.assertEqual((s["pct"], s["stale"], status_note(s)), (.33, False, None))

    def test_no_data(self):
        self.assertEqual(status_note(codex.snapshot(live=False))[0], "no usage yet")


class Switch(unittest.TestCase):
    S = {"provider": "claude", "switch": [{"id": "claude", "name": "Claude", "pct": 0}, {"id": "openai", "name": "OpenAI", "pct": 0}]}

    def test_hits(self):
        hit = widget.switch_hit
        self.assertEqual(hit(self.S, "dock", 218, 19), "openai")
        self.assertEqual(hit(dict(self.S, provider="openai"), "dock", 218, 19), "claude")
        self.assertIsNone(hit(self.S, "dock", 100, 19))
        self.assertEqual((hit(self.S, "float", 230, 22), hit(self.S, "float", 290, 22)), ("claude", "openai"))
        self.assertIsNone(hit(self.S, "float", 60, 50))
        self.assertEqual(hit(self.S, "card", 250, 25), "openai")
        self.assertIsNone(hit(dict(self.S, switch=self.S["switch"][:1]), "dock", 218, 19))


class Alerts(unittest.TestCase):
    def test_once_per_level_and_no_false_resets(self):
        a = app.App.__new__(app.App)
        a._alerted, a._session, a.tray = {}, {}, mock.Mock()
        said = lambda: [c.args[0] for c in a.tray.notify.call_args_list]
        end = datetime.now(UTC) + timedelta(hours=1)
        snap = lambda pid, pct, reset: {"provider": pid, "name": pid, "pct": pct, "reset_at": reset, "source": "real"}
        for jitter in range(5):                                      # reset time wobbling must not count as a reset
            a._alerts(snap("claude", .02, end + timedelta(seconds=jitter)))
        self.assertEqual(said(), [])
        for pct in (.76, .80, .92, .95):
            a._alerts(snap("claude", pct, end))
        self.assertEqual(said(), ["claude session at 76%.", "claude session at 92%."])
        a._alerts(snap("openai", .95, end))                          # separate per AI, one message for both levels
        self.assertEqual(len(said()), 3)
        a._session["claude"] = (.95, datetime.now(UTC) - timedelta(seconds=1))
        a._alerts(snap("claude", 0, None))
        self.assertIn("reset", said()[-1])
        a._alerts(snap("claude", 0, None))
        self.assertEqual(len(said()), 4)


class TrayMenu(unittest.TestCase):
    def test_builds_and_each_ai_row_switches_to_its_own_ai(self):
        a = app.App.__new__(app.App)
        a.providers, a.snaps, a.kb_sync = [claude, codex], {}, True
        a.widget = mock.Mock(state={"mode": "dock", "provider": "claude"}, visible=True)
        a._switch = mock.Mock()
        rows = [i for i in a._menu().items if i.text in ("Claude", "OpenAI")]
        self.assertEqual([(r.text, r.checked) for r in rows], [("Claude", True), ("OpenAI", False)])
        for r in rows:
            r(None)
        self.assertEqual([c.args[0] for c in a._switch.call_args_list], ["claude", "openai"])


class KeyboardUpload(unittest.TestCase):
    def upload(self, cancel):
        import rk_screen
        from PIL import Image
        dev = mock.Mock()
        dev.write_frame.side_effect = lambda n, px, progress: progress(1, 1)
        dev.read_id.return_value = rk_screen.EXPECTED_ID
        with mock.patch.object(rk_screen, "N99Screen", return_value=dev), mock.patch.object(rk_screen.time, "sleep"):
            try:
                rk_screen.upload_frames([Image.new("RGB", (240, 240))] * 4, verbose=False, cancel=cancel)
            except rk_screen.Cancelled:
                pass
        return dev

    def test_switching_stops_an_outdated_upload_without_showing_it(self):
        answers = iter([False, False, True])
        dev = self.upload(lambda: next(answers))
        self.assertEqual(dev.write_frame.call_count, 3)   # stopped inside the third frame
        self.assertNotIn(0, [c.kwargs.get("flag") for c in dev.set_gif_param.call_args_list])   # never committed
        self.assertTrue(dev.close.called)

    def test_full_upload_is_committed(self):
        dev = self.upload(lambda: False)
        self.assertEqual(dev.write_frame.call_count, 4)
        self.assertEqual(dev.set_gif_param.call_args.kwargs["flag"], 0)


class Evolution(unittest.TestCase):
    def app(self, ago, **kw):
        a = app.App.__new__(app.App)
        a.providers, a.widget = [claude, codex], mock.Mock(state={"provider": "openai"})
        a.switched_at = time.time() - ago
        a.kb_connected, a.kb_sync, a.kb_shows, a.kb_done = True, True, None, 0.5
        for k, v in kw.items():
            setattr(a, k, v)
        return a._evolution()

    def test_follows_the_upload_and_ends_when_it_is_done(self):
        self.assertEqual(self.app(5), 0.5)
        self.assertEqual(self.app(9, kb_done=1.0), 0.99)            # sent, but not confirmed yet
        self.assertIsNone(self.app(9, kb_shows="openai"))

    def test_is_short_without_a_keyboard_and_never_gets_stuck(self):
        self.assertAlmostEqual(self.app(0.9, kb_connected=False), 0.5, delta=.05)
        self.assertIsNone(self.app(3, kb_connected=False))
        self.assertIsNone(self.app(60))                             # upload hung

    def test_starts_as_the_old_picture_and_ends_as_the_new_one(self):
        from PIL import Image
        from evolve import evolve
        a, b, bg = Image.new("RGB", (80, 60), "red"), Image.new("RGB", (80, 60), "blue"), (0, 0, 0)
        mix = lambda t: evolve(a, b, (10, 10, 50, 50), t, 1, ((255, 0, 0), (0, 0, 255)), bg)
        count = lambda im, c: sum(p == c for p in im.crop((10, 10, 50, 50)).getdata())
        self.assertGreater(count(mix(0), (255, 0, 0)), 1500)
        self.assertGreater(count(mix(1), (0, 0, 255)), 1500)
        self.assertEqual(mix(.5).getpixel((70, 30)), (0, 0, 255))   # outside the mascot: always the new picture


class Common(unittest.TestCase):
    def test_clamps(self):
        s = common.build("x", "X", [{"label": "a", "kind": "session", "percent": 130, "resets_at": None}], time.time())
        self.assertEqual(s["pct"], 1.0)


if __name__ == "__main__":
    unittest.main()
