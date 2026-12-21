import io
import json
import subprocess
import unittest
from unittest.mock import MagicMock, patch

import claude_widget as widget


class ChatGPTTests(unittest.TestCase):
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
