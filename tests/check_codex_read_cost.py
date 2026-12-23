"""Cost comparisons include unsuccessful and unmetered tasks in their cohorts."""

import unittest

from check_codex_three import fixture
from codex_paired import cases
from codex_paired_report import MODES, TRIALS
from codex_read_cost import compare
from codex_snapshot import GUIDE, digest


class ReadCost(unittest.TestCase):
    def setUp(self):
        self.original = [
            fixture(t, mode, n, "fresh")
            for t in TRIALS
            for mode, n in cases(t, MODES, 20)
        ]
        inputs = {
            "client": "client",
            "gateway": "a" * 64,
            "sidecar": "b" * 64,
            "catalog": "c" * 64,
            "instructions": digest(GUIDE),
        }
        self.guided = [dict(row, inputs=inputs) for row in self.original]

    def test_complete_matrix(self):
        result = compare(self.original, self.guided)
        self.assertFalse(result["baseline_pinned"])
        for mode in MODES:
            group = result["groups"][mode]
            self.assertEqual(group["single"]["guided"]["tasks"], 45)
            self.assertEqual(group["linked"]["guided"]["steps"], 30)
            self.assertEqual(group["all"]["guided"]["success"], 60)
            self.assertEqual(group["all"]["change_pct"]["model_rounds"], 0)

    def test_failed_link_and_missing_measurement(self):
        row = next(r for r in self.guided if r["mode"] == "sidecar" and r["task"] == 19)
        row.update(state="timeout", samples=[], usage=None, trace=[], values=[])
        result = compare(self.original, self.guided)["groups"]["sidecar"]
        self.assertEqual(result["linked"]["guided"]["failed_tasks"], [[1, 19]])
        self.assertEqual(result["linked"]["guided"]["first_top5"], 28)
        self.assertEqual(result["all"]["guided"]["timeouts"], 1)
        self.assertEqual(result["single"]["guided"]["success"], 45)
        self.assertIsNone(result["all"]["change_pct"]["model_rounds"])
        self.assertIsNone(result["linked"]["guided"]["input_tokens"])

    def test_recovery_uses_tasks_even_when_two_steps_miss(self):
        row = next(r for r in self.guided if r["mode"] == "sidecar" and r["task"] == 18)
        row["trace"] = [
            dict(row["trace"][0], pair=[{"top5": []}, {"top5": []}]),
            *row["trace"][1:],
        ]
        linked = compare(self.original, self.guided)["groups"]["sidecar"]["linked"]
        self.assertEqual(linked["guided"]["first_top5"], 28)
        self.assertEqual(linked["guided"]["tasks_with_missed_step"], 1)
        self.assertEqual(linked["guided"]["success_with_missed_step"], 1)
        self.assertEqual(linked["previous"]["tasks_with_missed_step"], 0)

    def test_incompatible_records_rejected(self):
        for wrong in (
            self.guided,
            self.original[:-1],
            [dict(r, model="another") for r in self.original],
        ):
            with self.assertRaises(ValueError):
                compare(wrong, self.guided)
        with self.assertRaises(ValueError):
            compare(self.original, self.original)


if __name__ == "__main__":
    unittest.main()
