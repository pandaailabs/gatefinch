"""Offline regression cases for the experiment accounting."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from diagnose import diagnose, summarize
from report import criteria, report

DATA = Path(__file__).resolve().parents[1] / "docs/experiments"


class CheckReport(unittest.TestCase):
    def setUp(self):
        self.rows = [
            json.loads(line) for line in (DATA / "first.jsonl").read_text().splitlines()
        ]

    def evaluate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "example.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in self.rows))
            return report(path, details=True)

    def test_complete(self):
        result = self.evaluate()
        self.assertEqual(result["direct"]["success"], 51)
        self.assertEqual(result["sidecar"]["success"], 35)
        self.assertEqual(result["sidecar"]["steps"], 75)
        self.assertEqual(result["sidecar"]["first_top5"], 29)
        for key in ("sidecar", "direct"):
            arm = result[key]
            self.assertEqual(
                sum(sum(by_code.values()) for by_code in arm["requests"].values()),
                arm["calls"],
            )

    def test_incomplete_and_duplicate(self):
        with self.assertRaises(ValueError):
            report(DATA / "interrupted.jsonl")
        self.rows[1] = copy.deepcopy(self.rows[0])
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_wrong_id(self):
        self.rows[0]["trace"][0]["args"]["id"] = "OTHER"
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_wrong_answer(self):
        self.rows[0]["answer"] = "no value"
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_timeout_cost_not_claimed(self):
        self.rows[0].update(reason="TimeoutError", ok=False, first_input=None)
        result = self.evaluate()
        self.assertFalse(result["complete_usage"])
        self.assertIsNone(result["input_reduction_pct"])
        self.assertEqual(result["direct"]["timeouts"], 1)
        self.assertEqual(result["direct"]["tasks"], 60)

    def test_holdout_evidence(self):
        self.rows = [
            json.loads(line)
            for line in (DATA / "rc3-holdout.jsonl").read_text().splitlines()
        ]
        result = self.evaluate()
        self.assertEqual(result["sidecar"]["first_top5"], 57)
        self.assertEqual(result["success_delta_pp"], -15)
        event = next(
            e
            for r in self.rows
            if r["mode"] == "sidecar" and r["search_ranks"][0] == 1
            for e in r["trace"]
            if "top5" in e
        )
        event["top5"] = []
        with self.assertRaisesRegex(ValueError, "rank"):
            self.evaluate()

    def test_diagnostic_separates_misses_from_missing_lookups(self):
        result = summarize(DATA / "rc5-transfer.jsonl")
        side = result["sidecar"]
        self.assertEqual(side["no_search"], 3)
        self.assertEqual(side["not_in_first_five"], 10)
        self.assertEqual(side["first_five"], 62)
        self.assertEqual(side["incomplete_lookup"], 8)
        self.assertEqual(side["failed_after_lookup"], 4)
        self.assertEqual(side["prior_value_as_id"], 24)
        with self.assertRaises(ValueError):
            summarize(DATA / "interrupted.jsonl")

    def test_diagnostic_counts_repeats_only_inside_explicit_task(self):
        def run(key, value):
            return {
                "name": "run",
                "args": {"name": "ledger.get", "arguments": {"id": key}},
                "code": "ok",
                "value": value,
            }

        row = {
            "mode": "sidecar",
            "search_ranks": [1],
            "ok": True,
            "trace": [
                {
                    "name": "search_capabilities",
                    "args": {"resource": "ledger", "action": "details"},
                    "code": "ok",
                },
                run("A", "B"),
                run("B", "C"),
                run("B", "C"),
                run("REF-7", "A"),
            ],
        }
        result = diagnose([row, row])
        self.assertEqual(result["business_attempts"], 8)
        self.assertEqual(result["resource_action_searches"], 2)
        self.assertEqual(result["identical_repeats"], 2)
        self.assertEqual(result["prior_value_as_id"], 4)
        self.assertNotIn("REF-7", json.dumps(result))

    def test_mix_suites(self):
        self.rows[0]["suite"] = "holdout"
        with self.assertRaisesRegex(ValueError, "mixed"):
            self.evaluate()

    def test_thresholds_are_inclusive_and_independent(self):
        direct = {"tasks": 60, "success": 55, "tool_tokens": 1000}
        side = {"success": 52, "first_top5": 68, "steps": 75, "tool_tokens": 200}
        self.assertTrue(all(criteria(direct, side, True).values()))
        for changes in [{"first_top5": 67}, {"success": 51}, {"tool_tokens": 201}]:
            self.assertFalse(all(criteria(direct, side | changes, True).values()))
        self.assertFalse(all(criteria(direct, side, False).values()))

    def test_invalid_usage(self):
        for field in ("tool_tokens", "input", "output", "first_input", "rounds"):
            with self.subTest(field=field):
                old = self.rows[0][field]
                self.rows[0][field] = -1
                with self.assertRaisesRegex(ValueError, "usage"):
                    self.evaluate()
                self.rows[0][field] = old

    def test_mismatched_prompts(self):
        self.rows[0]["first_input"] += 1
        with self.assertRaises(ValueError):
            self.evaluate()


if __name__ == "__main__":
    unittest.main()
