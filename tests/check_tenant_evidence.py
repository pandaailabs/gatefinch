"""Tenant evidence must distinguish scripted rejections, human confirmation and errors."""

import contextlib
import io
import json
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tenant_evidence import Attempt, execute


class TenantEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / "attempt.json"

    def failed(self, op):
        stream = io.StringIO()
        with (
            contextlib.redirect_stdout(stream),
            self.assertRaises(SystemExit) as failure,
        ):
            execute(op, True, self.out)
        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.out.read_text(), stream.getvalue())
        self.assertNotIn("private-marker", stream.getvalue())
        result = json.loads(stream.getvalue())
        self.assertEqual(result["status"], "incomplete")
        self.assertNotIn("unauthorized_dispatches", result)
        return result

    def test_interruption_and_error_are_redacted(self):
        for error, category in (
            (KeyboardInterrupt(), "interrupted"),
            (queue.Empty(), "timeout"),
            (AssertionError("private-marker"), "unexpected_result"),
            (FileNotFoundError("private-marker"), "local_io"),
            (ValueError("private-marker"), "invalid_input"),
            (RuntimeError("private-marker"), "incomplete_run"),
        ):
            with self.subTest(category=category):
                result = self.failed(Mock(side_effect=error))
                self.assertEqual(result["failure"], category)
                self.assertEqual(result["stage"], "setup")
                self.out.unlink()

    def test_declined_or_cancelled_browser_selection_does_not_pass(self):
        def trial(attempt):
            attempt.provider = "google"
            attempt.rejection("foreign", "direct", "code")
            attempt.rejection("foreign", "sidecar", "provider_error")
            return {}

        with patch("builtins.input", side_effect=["yes", ""]):
            result = self.failed(trial)
        self.assertEqual(result["failure"], "account_not_confirmed")
        self.assertEqual(result["stage"], "confirm_foreign_sidecar")
        self.assertEqual(
            result["operator_confirmed_selection"]["foreign"],
            {"direct": True, "sidecar": False},
        )
        self.assertEqual(
            result["rejected_login_callback"]["foreign"],
            {"direct": "code", "sidecar": "provider_error"},
        )

    def test_report_cannot_be_overwritten(self):
        self.out.write_text("first attempt")
        op = Mock()
        with self.assertRaises(SystemExit):
            execute(op, True, self.out)
        op.assert_not_called()
        self.assertEqual(self.out.read_text(), "first attempt")

    def test_unrecognized_callback_never_becomes_evidence(self):
        attempt = Attempt(True)
        with self.assertRaises(ValueError):
            attempt.rejection("foreign", "direct", "private-marker")
        self.assertEqual(attempt.rejections, {})

    def test_loopback_is_distinct(self):
        def op(attempt):
            attempt.rejection("wrong_realm", "direct", "code")
            return {"audited_denials": 4}

        with (
            contextlib.redirect_stdout(io.StringIO()),
            patch("builtins.input") as prompt,
        ):
            execute(op, False, self.out)
        prompt.assert_not_called()
        result = json.loads(self.out.read_text())
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["measurement"], "loopback_simulation")
        self.assertNotIn("operator_confirmed_selection", result)
