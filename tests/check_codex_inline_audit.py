"""Offline negative and counting fixtures for the local Codex audit."""

import unittest
from unittest.mock import Mock

from check_codex_inline import make_rows
from codex_inline_audit import check_denial, first_searches


class InlineSearchTests(unittest.TestCase):
    def setUp(self):
        self.row = next(
            r for r in make_rows(True) if r["mode"] == "sidecar" and r["task"] == 16
        )

    def test_pair_and_first_attempt_only(self):
        self.assertEqual(first_searches(self.row), {"hit": 2})
        earlier = {"tool": "search_capabilities", "status": "completed", "top5": []}
        self.row["trace"].insert(0, earlier)
        self.assertEqual(first_searches(self.row), {"empty": 1, "hit": 1})
        earlier["top5"] = ["other.get"]
        self.assertEqual(first_searches(self.row), {"other_candidates": 1, "hit": 1})
        earlier.update(status="failed", error="invalid_arguments")
        self.assertEqual(first_searches(self.row), {"failed_search": 1, "hit": 1})

    def test_skipped_and_unreached_have_different_meanings(self):
        self.row["trace"] = self.row["trace"][1:]
        self.assertEqual(first_searches(self.row), {"skipped": 2})
        self.row["trace"] = []
        self.assertEqual(first_searches(self.row), {"skipped": 1, "not_reached": 1})

    def test_denied_name_must_be_outside_catalog_and_still_denied(self):
        event = {
            "tool": "run",
            "status": "failed",
            "name": "unknown.get",
            "error": "denied",
            "key": "R-3",
            "returned_id": None,
            "related": None,
            "value": None,
        }
        call = Mock(return_value={"error_type": "denied"})
        with self.assertRaises(ValueError):
            check_denial(call, {"unknown.get"}, event)
        call.assert_not_called()
        check_denial(call, {}, event)
        call.assert_called_once_with("run", name="unknown.get", arguments={"id": "R-3"})
        call.return_value = {"error_type": "unavailable"}
        with self.assertRaises(ValueError):
            check_denial(call, {}, event)
