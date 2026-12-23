"""Offline checks for candidate visibility and request totals across read workflows."""

import unittest

from check_codex_three import fixture
from codex_fixture_replay import missing_search_input
from codex_paired import cases
from codex_paired_report import MODES, TRIALS
from codex_read_study import study, visibility
from codex_report import score
from codex_snapshot import GUIDE, digest


class ReadStudy(unittest.TestCase):
    def test_partial_replay_requires_an_unreconstructable_failed_search(self):
        row = {"mode": "sidecar"}
        search = {
            "tool": "search_capabilities",
            "status": "failed",
            "error": "invalid_arguments",
            "search": {},
            "top5": [],
        }
        self.assertTrue(missing_search_input(row, search))
        self.assertFalse(missing_search_input({"mode": "direct"}, search))
        for event in (
            dict(search, status="completed"),
            dict(search, tool="run"),
            dict(search, error="denied"),
            dict(search, search={"query": "host owner"}),
            dict(search, top5=["hosts.owner"]),
            dict(search, pair=[]),
        ):
            self.assertFalse(missing_search_input(row, event))

    def test_early_separate_search_is_visible_without_extra_first_hit(self):
        row = fixture(1, "sidecar", 16, "fresh")
        batch, first, second = row["trace"]
        items = [
            {"tool": batch["tool"], "status": "completed", **item}
            for item in batch["pair"]
        ]
        row["trace"] = [*items, first, second]
        self.assertEqual(score(row)[1]["first_top5"], 1)
        self.assertEqual(visibility(row)["visible_before_attempt"], 2)
        self.assertEqual(visibility(row)["followup_visible_before_first_read"], 1)
        self.assertEqual(visibility(row)["early_followup_without_assigned_search"], 1)
        row["trace"] = [items[0], first, items[1], second]
        self.assertEqual(score(row)[1]["first_top5"], 2)
        self.assertEqual(visibility(row)["visible_before_attempt"], 2)
        self.assertEqual(visibility(row)["followup_visible_before_first_read"], 0)
        self.assertEqual(visibility(row)["early_followup_without_assigned_search"], 0)
        row["trace"] = [batch, first, second]
        self.assertEqual(visibility(row)["early_followup_without_assigned_search"], 0)

    def test_attempts_errors_and_missing_steps(self):
        row = fixture(1, "sidecar", 16, "fresh")
        batch, first, second = row["trace"]
        row["trace"] = [dict(batch, error="denied"), dict(first, status="failed")]
        result = visibility(row)
        self.assertEqual(result["not_visible_before_attempt"], 1)
        self.assertEqual(result["unattempted"], 1)
        row["trace"] += [batch, first, second]
        result = visibility(row)
        self.assertEqual(result["not_visible_before_attempt"], 1)
        self.assertEqual(result["visible_before_attempt"], 1)
        self.assertEqual(result["followup_visible_before_first_read"], 0)
        self.assertEqual(result["unattempted"], 0)

    def setUp(self):
        self.original = [
            fixture(t, m, n, "fresh") for t in TRIALS for m, n in cases(t, MODES, 20)
        ]
        inputs = {
            "client": "codex",
            "gateway": "a" * 64,
            "sidecar": "b" * 64,
            "catalog": "c" * 64,
            "instructions": digest(GUIDE),
        }
        self.combined = [dict(row, inputs=inputs) for row in self.original]
        updated = dict(inputs, instructions=digest(GUIDE.with_name("inspect.md")))
        self.inspected = [dict(row, inputs=updated) for row in self.original]

    def test_initial_inputs_exclude_calibration_and_reconcile(self):
        row = next(r for r in self.inspected if r["task"] and r["mode"] == "sidecar")
        row.update(samples=[[2, 0], [52, 4], [32, 2], [36, 2]])
        stats = study(self.original, self.combined, self.inspected)["workflows"]
        side = stats["inspected"]["sidecar"]
        self.assertEqual(side["first_inputs"], 59 * 120 + 52)
        self.assertEqual(side["subsequent_inputs"], 68)
        self.assertEqual(side["min_rounds_without_recorded_mcp"], 1)
        self.assertEqual(side["input_tokens"], 60 * 120)
        self.assertEqual(side["candidate_visibility"]["visible_before_attempt"], 75)
        row.update(samples=[], usage=None, state="timeout", trace=[])
        stats = study(self.original, self.combined, self.inspected)["workflows"]
        side = stats["inspected"]["sidecar"]
        self.assertEqual(side["success"], 59)
        self.assertEqual(side["timeouts"], 1)
        self.assertIsNone(side["first_inputs"])
        self.assertIsNone(side["subsequent_inputs"])
        self.assertIsNone(side["min_rounds_without_recorded_mcp"])
        self.assertFalse(stats["inspected"]["criteria"]["complete_metering"])

    def test_different_guide_model_or_binary_cannot_be_pooled(self):
        for bad in (
            self.combined,
            self.original,
            [dict(row, model="other") for row in self.inspected],
            [
                dict(row, inputs=dict(row["inputs"], gateway="d" * 64))
                for row in self.inspected
            ],
        ):
            with self.assertRaises(ValueError):
                study(self.original, self.combined, bad)


if __name__ == "__main__":
    unittest.main()
