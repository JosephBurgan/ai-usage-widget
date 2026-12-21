import io
import json
import subprocess
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import claude_widget as widget


class ChatGPTTests(unittest.TestCase):
    def test_shared_meter_keeps_existing_tray_selection(self):
        ui = MagicMock()
        ui._tray_meter.return_value = ("chatgpt", "Codex 7d")
        for plan in ("prolite", "pro", "plus"):
            rows, title = widget.parse_chatgpt_usage({
                "planType": plan, "primary": {"windowDurationMins": 10080, "usedPercent": 2},
            })
            ui._panels = {"chatgpt": ("ok", rows, title)}
            ui._readout_rows = [widget.UsageWidget._tray_row(ui)]
            heading, body = widget.UsageWidget._readout_tip(ui, "usage")
            self.assertEqual("ChatGPT + Codex 7d" in body, plan != "plus")
            self.assertEqual("Shared" in heading, plan != "plus")
            self.assertEqual(body.count("2%"), 1)

    def test_clock_advances_without_polling(self):
        ui = MagicMock()
        ui._source = "chatgpt"
        ui._tray_meter.return_value = ("chatgpt", "Codex 7d")
        limits = {"primary": {"usedPercent": 2, "windowDurationMins": 10080,
                              "resetsAt": 2000000000}}
        with patch.object(widget, "datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime.fromtimestamp(2000000000 - 600000, timezone.utc)
            rows, plan = widget.parse_chatgpt_usage(limits)
            ui._panels = {"chatgpt": ("ok", rows, plan, limits)}
            clock.now.return_value = datetime.fromtimestamp(2000000000 - 599940, timezone.utc)
            widget.UsageWidget._tick_codex_clock(ui)
        row = ui._panels["chatgpt"][1][0]
        self.assertEqual(row[1], .02)
        self.assertNotEqual(row[2], rows[0][2])
        self.assertAlmostEqual(row[3] - rows[0][3], 1 / 10080)
        ui._update_tray_icon.assert_called_once()
        ui._render.assert_called_once()
        ui._after_safe.assert_called_once_with(60000, ui._tick_codex_clock)

    def test_small_reset_progress_is_visible(self):
        def icon(progress):
            return widget.render_tray_icon(.01, "bars", 7, progress).tobytes()
        self.assertNotEqual(icon(0), icon(.01))

    @patch.object(widget, "source_has_creds", return_value=True)
    @patch.object(widget, "fetch_usage", side_effect=RuntimeError("limited"))
    @patch.object(widget, "retry_after_seconds", return_value=3600)
    @patch.object(widget, "fetch_chatgpt_usage")
    def test_other_provider_backoff_does_not_delay_codex(self, fetch, retry, claude, creds):
        ui = MagicMock()
        ui._refresh_min = 10
        ui._enabled_sources.return_value = ["claude", "chatgpt"]
        ui._signed_out_set.return_value = set()
        ui._retry_at = {}
        fetch.side_effect = [{"primary": {"usedPercent": n}} for n in (1, 2)]
        for n in (1, 2):
            widget.UsageWidget._fetch(ui)
            _, _, ui._panels, delay = ui._after_safe.call_args.args
            self.assertEqual(delay, 600)
            self.assertEqual(ui._panels["chatgpt"][1][0][1], n / 100)
        claude.assert_called_once()

    def test_windows(self):
        rows, plan = widget.parse_chatgpt_usage({
            "planType": "plus",
            "primary": {"usedPercent": 0, "windowDurationMins": 300},
            "secondary": {"usedPercent": 78, "windowDurationMins": 10080,
                          "resetsAt": 2000000000},
        })
        self.assertEqual(plan, "Plus")
        self.assertEqual(rows[0][:3], ("Codex 5h", 0.0, ""))
        self.assertEqual(rows[1][:2], ("Codex 7d", .78))
        self.assertEqual(rows[1][4], 7)
        self.assertTrue(rows[1][2])

    def test_week_only(self):
        rows, plan = widget.parse_chatgpt_usage({
            "planType": "prolite",
            "primary": {"usedPercent": 1, "windowDurationMins": 10080},
            "secondary": None,
        })
        self.assertEqual(plan, "Pro Lite")
        self.assertEqual([r[:2] for r in rows], [("Codex 7d", .01)])

    def test_empty(self):
        with self.assertRaises(RuntimeError):
            widget.parse_chatgpt_usage({})

    def server(self, account, response):
        proc = MagicMock()
        proc.stdout = io.StringIO("".join(json.dumps(m) + "\n" for m in [
            {"id": 1, "result": {}}, {"method": "initialized"},
            {"id": 2, "result": {"account": account}}, {"id": 3, **response},
        ]))
        with patch.object(widget, "find_codex_cli", return_value="codex.exe"), \
                patch.object(subprocess, "Popen") as launch:
            launch.return_value.__enter__.return_value = proc
            return widget.fetch_chatgpt_usage()

    def test_account_required(self):
        for account in (None, {"type": "apiKey"}):
            with self.assertRaises(widget.CodexLoginRequired):
                self.server(account, {})
        with self.assertRaises(widget.CodexLoginRequired):
            self.server({"type": "chatgpt"}, {"error": {"message": "401"}})

    def test_limits(self):
        limits = {"primary": {"usedPercent": 43}}
        self.assertEqual(self.server({"type": "chatgpt"},
                                     {"result": {"rateLimits": limits}}), limits)

    @patch.object(widget, "find_codex_cli", return_value="codex.exe")
    @patch.object(subprocess, "run")
    def test_login_completion(self, run, find):
        ui = MagicMock()
        ui._after_safe.side_effect = lambda ms, cb, *args: cb(*args)
        ui._finish_chatgpt_login.side_effect = lambda msg: widget.UsageWidget._finish_chatgpt_login(ui, msg)
        widget.UsageWidget._login_chatgpt(ui)
        self.assertEqual(run.call_args.args[0], ["codex.exe", "login"])
        ui._manual_refresh.assert_called_once()
        self.assertFalse(ui._chatgpt_pending)
        run.side_effect = subprocess.TimeoutExpired("codex", 600)
        widget.UsageWidget._login_chatgpt(ui)
        self.assertIn("timed out", ui._chatgpt_notice)
        ui._manual_refresh.assert_called_once()

    @patch.object(widget, "save_settings")
    def test_local_disconnect(self, save):
        ui = MagicMock()
        ui._settings = {}
        ui._signed_out_set.return_value = set()
        ui._panels = {"chatgpt": ("ok", [], "Plus")}
        widget.UsageWidget._sign_out(ui, "chatgpt")
        self.assertEqual(ui._settings["signed_out"], ["chatgpt"])
        self.assertEqual(ui._panels["chatgpt"], ("auth",))
        widget.UsageWidget._sign_in(ui, "chatgpt")
        self.assertEqual(ui._settings["signed_out"], [])
        self.assertEqual(ui._manual_refresh.call_count, 2)
