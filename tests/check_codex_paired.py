"""Offline regression tests for paired Codex experiments."""

import unittest

from codex_meter import rounds
from codex_paired_report import MODES, TASKS, TRIALS, report
from eval_fixture import NATIVE, record


def sample(trial, mode, task):
    count = {"none": 100, "direct": 200, "sidecar": 120}[mode]
    row = {
        "mode": mode,
        "trial": trial,
        "task": task,
        "model": "test",
        "suite": "native",
        "state": "completed",
        "seconds": 1,
        "usage": {"input_tokens": count, "output_tokens": 5, "cached_input_tokens": 0},
        "samples": [[2, 0], [count, 5]],
    }
    if not task:
        return dict(row, clean=True)
    _, _, names, key = NATIVE[task - 1]
    trace = []
    for name in names.split():
        if mode == "sidecar":
            trace.append(
                {"tool": "search_capabilities", "status": "completed", "top5": [name]}
            )
        value = record(name, key)
        related = value.get("related", {}).get("id")
        trace.append(
            {
                "tool": "run" if mode == "sidecar" else name,
                "status": "completed",
                "key": key,
                "name": name,
                "value": value["value"],
                "returned_id": key,
                "related": related,
            }
        )
        key = related
    return dict(
        row, trace=trace, values=[value["value"]], value_only=True, other_tool=False
    )


def matrix():
    return [sample(t, m, n) for t in TRIALS for m in MODES for n in TASKS] + [
        sample(t, m, 0) for t in TRIALS for m in ("none", *MODES)
    ]


class PairedChecks(unittest.TestCase):
    def test_calibration_and_selection(self):
        rows = matrix()
        result = report(rows)
        self.assertTrue(all(result["criteria"].values()))
        self.assertEqual(result["sidecar"]["first_top5"], 75)
        self.assertEqual(result["direct"]["model_rounds"], 60)
        rows[-1]["usage"]["input_tokens"] = 121
        rows[-1]["samples"][-1][0] = 121
        self.assertFalse(report(rows)["criteria"]["initial_input_reduction_80pct"])
        rows[-1]["clean"] = False
        self.assertFalse(report(rows)["criteria"]["complete_metering"])

    def test_unreconciled_or_missing_cannot_pass(self):
        rows = matrix()
        rows[0]["samples"] = [[12, 3]]
        result = report(rows)
        self.assertIsNone(result["direct"]["model_rounds"])
        self.assertFalse(result["criteria"]["complete_metering"])
        self.assertEqual(result["paired_first_inputs"]["valid"], 59)
        for invalid in (
            rows[1:],
            rows + [rows[0]],
            rows[:-1] + [dict(rows[-1], model="other")],
        ):
            with self.assertRaises(ValueError):
                report(invalid)

    def test_failures_are_counted_and_thresholds_are_inclusive(self):
        rows = matrix()
        side = [r for r in rows if r["mode"] == "sidecar" and r["task"]]
        for r in side[:3]:
            r.update(state="timeout", usage=None, samples=[], trace=[], values=[])
        for r in side[3:7]:
            r["trace"][0]["top5"] = []
        result = report(rows)
        self.assertTrue(result["criteria"]["first_top5_90pct"])
        self.assertTrue(result["criteria"]["success_within_5pp"])
        self.assertEqual(result["sidecar"]["timeouts"], 3)
        self.assertEqual(result["sidecar"]["missing_usage"], 3)
        side[7].update(state="timeout", trace=[], values=[])
        result = report(rows)
        self.assertFalse(result["criteria"]["first_top5_90pct"])
        self.assertFalse(result["criteria"]["success_within_5pp"])

    def test_only_reconciled_leading_warmup_excluded(self):
        usage = {"input_tokens": 10, "output_tokens": 2}
        samples = [[2, 0], [10, 2]]
        self.assertEqual(rounds(samples, usage), samples[1:])
        self.assertIsNone(rounds(samples[::-1], usage))
        self.assertIsNone(rounds([[10, True], [0, 1]], usage))
        self.assertEqual(rounds([[2, 0], [8, 2]], usage), [[2, 0], [8, 2]])


if __name__ == "__main__":
    unittest.main()
