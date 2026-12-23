"""Exercise exposure-specific acceptance without calling a model."""

import json
import unittest
from pathlib import Path

from codex_acceptance import evaluate

ROOT = Path(__file__).resolve().parents[1] / "docs/experiments"


def read(name):
    return json.loads((ROOT / name).read_text())


def records(name):
    return [json.loads(line) for line in (ROOT / name).read_text().splitlines()]


def adjust_first(row, change):
    i = int(row["samples"][0] == [2, 0])
    row["samples"][i][0] += change
    row["usage"]["input_tokens"] += change


class ExposureChecks(unittest.TestCase):
    def setUp(self):
        self.rows = records("codex-rc10.jsonl")
        self.probe = read("codex-discovery-rc10.json")

    def test_history_is_not_version_proof(self):
        stats = evaluate(self.rows, self.probe)
        self.assertFalse(stats["original_criteria"]["initial_input_reduction_80pct"])
        self.assertTrue(stats["observed_thresholds_met"])
        self.assertFalse(stats["verified_for_pinned_inputs"])
        self.assertEqual(stats["first_request"]["equal_first_input"], 60)
        self.assertIsNone(stats["first_request"]["tool_definition_reduction_pct"])
        with self.assertRaisesRegex(ValueError, "unpinned"):
            evaluate(self.rows, read("codex-deferred-rc14.json"))

    def test_a_single_increase_cannot_be_hidden_by_savings(self):
        side = [r for r in self.rows if r["task"] and r["mode"] == "sidecar"]
        adjust_first(side[0], 1)
        adjust_first(side[1], -2)
        stats = evaluate(self.rows, self.probe)
        self.assertEqual(stats["first_request"]["larger_first_input"], 1)
        self.assertFalse(stats["observed_thresholds_met"])

    def test_zero_delta_needs_no_ratio_and_bad_calibration_still_fails(self):
        for r in self.rows:
            if not r["task"] and r["mode"] == "none":
                adjust_first(r, 6)
        stats = evaluate(self.rows, self.probe)
        self.assertTrue(stats["observed_thresholds_met"])
        bad = next(r for r in self.rows if not r["task"] and r["mode"] == "sidecar")
        adjust_first(bad, 1)
        self.assertFalse(evaluate(self.rows, self.probe)["criteria"]["first_request"])
        bad["clean"] = False
        with self.assertRaisesRegex(ValueError, "calibration"):
            evaluate(self.rows, self.probe)

    def test_equal_counts_do_not_prove_deferred_loading(self):
        for observation in [None, read("codex-inline-rc14.json")]:
            with self.assertRaises(ValueError):
                evaluate(self.rows, observation)
        self.probe["routes"]["sidecar"]["initial_tools_equal_control"] = False
        with self.assertRaisesRegex(ValueError, "deferred loading"):
            evaluate(self.rows, self.probe)

    def test_reject_mismatched_artifact_and_missing_measurements(self):
        with self.assertRaisesRegex(ValueError, "different programs"):
            evaluate(
                records("codex-rc11-native.jsonl"), read("codex-deferred-rc14.json")
            )
        with self.assertRaises(ValueError):
            evaluate(self.rows[1:], self.probe)
        self.rows[0]["samples"] = []
        with self.assertRaisesRegex(ValueError, "incomplete first-request"):
            evaluate(self.rows, self.probe)

    def test_inline_cost_and_quality_gates_stay_independent(self):
        rows = records("codex-local-rc13.jsonl")
        with self.assertRaisesRegex(ValueError, "override"):
            evaluate(rows, self.probe)
        stats = evaluate(rows)
        self.assertEqual(stats["first_request"]["tool_definition_reduction_pct"], 94.53)
        self.assertTrue(stats["criteria"]["first_request"])
        self.assertFalse(stats["criteria"]["first_top5_90pct"])
        self.assertFalse(stats["observed_thresholds_met"])
        self.assertFalse(stats["criteria"]["all_cli_totals_match"])


if __name__ == "__main__":
    unittest.main()
