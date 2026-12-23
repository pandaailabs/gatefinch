"""Paired Codex request accounting for both comparison designs."""

import unittest

from check_codex_intro import inputs
from check_codex_three import fixture
from codex_input_cost import MODES, split
from codex_paired import cases
from codex_paired_report import TRIALS


def extend(row, amount):
    row["samples"].append([amount, 0])
    row["usage"]["input_tokens"] += amount


class Costs(unittest.TestCase):
    def test_align_by_task_and_trial_including_failures(self):
        rows = [
            fixture(t, mode, n, suite="fresh")
            for t in TRIALS
            for mode, n in cases(t, MODES, 20)
        ]
        for row in rows:
            if row["task"] != 2:
                continue
            if row["trial"] == 1 and row["mode"] == "direct":
                extend(row, 40)
            if row["trial"] == 2 and row["mode"] == "sidecar":
                row["state"] = "timeout"
                extend(row, 25)
            if row["trial"] == 3:
                extend(row, 50)
        stats = split(rows[::-1])
        self.assertEqual(stats["tasks_per_group"], 60)
        self.assertEqual(stats["first_input_deltas"], {"-80": 60})
        self.assertEqual(stats["groups"]["direct"]["paired_rounds"], 61)
        self.assertEqual(stats["change"]["extra_input"], -15)
        self.assertEqual(stats["change"]["total_input"], -4815)

    def test_one_trial_excludes_calibration_and_warmup(self):
        rows = inputs()
        row = next(r for r in rows if r["variant"] == "note" and r["task"] == 2)
        row["samples"].insert(0, [2, 0])
        extend(row, 35)
        stats = split(rows, intro=True)
        self.assertEqual(stats["groups"]["note"]["first_input"], 20 * 120)
        self.assertEqual(stats["change"]["paired_input"], 0)
        self.assertEqual(stats["change"]["extra_rounds"], 1)
        self.assertEqual(stats["change"]["total_input"], 35)

    def test_incomplete_or_inconsistent_measurement(self):
        rows = inputs()
        with self.assertRaises(ValueError):
            split(rows[:-1], intro=True)
        rows[-1]["usage"]["input_tokens"] += 1
        with self.assertRaisesRegex(ValueError, "unreconciled"):
            split(rows, intro=True)


if __name__ == "__main__":
    unittest.main()
