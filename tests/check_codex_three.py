"""Offline correctness checks for the three-way experiment and its comparisons."""

import collections
import unittest

from codex_breakdown import discovery_calls
from codex_paired import MODES, cases
from codex_paired_report import TRIALS, report
from codex_report import RUN, SEARCH
from eval_fixture import DOMAINS, LINKS, OPS, SUITES, THREE_WAY, record


def fixture(t, m, n, suite="three_way"):
    count = {"none": 100, "direct": 200, "sidecar": 120, "fastmcp": 180}[m]
    r = {
        "model": "test",
        "mode": m,
        "trial": t,
        "task": n,
        "suite": suite,
        "state": "completed",
        "seconds": MODES.index(m) + 1 if n else 1,
        "usage": {"input_tokens": count, "output_tokens": 8, "cached_input_tokens": 0},
        "samples": [[count, 8]],
    }
    if not n:
        return dict(r, clean=True)
    _, _, names, key = SUITES[suite][n - 1]
    trace = []
    paired = m == "sidecar" and " " in names
    if paired:
        trace.append(
            {
                "tool": SEARCH[m],
                "status": "completed",
                "pair": [{"top5": [name]} for name in names.split()],
            }
        )
    for name in names.split():
        if m in SEARCH and not paired:
            trace.append({"tool": SEARCH[m], "status": "completed", "top5": [name]})
        response = record(name, key)
        next_id = response.get("related", {}).get("id")
        trace.append(
            {
                "tool": RUN.get(m, name),
                "status": "completed",
                "name": name,
                "key": key,
                "value": response["value"],
                "returned_id": key,
                "related": next_id,
            }
        )
        key = next_id
    return dict(
        r, trace=trace, values=[response["value"]], value_only=True, other_tool=False
    )


def matrix():
    return [fixture(t, m, n) for t in TRIALS for m, n in cases(t, MODES, 20)]


class ThreeWay(unittest.TestCase):
    def test_balanced_schedule(self):
        self.assertEqual(len(THREE_WAY), 20)
        self.assertEqual(len(matrix()), 192)
        self.assertEqual(
            collections.Counter(r[0] for r in THREE_WAY),
            {"exact": 4, "natural": 6, "same_name": 5, "multi": 5},
        )
        self.assertEqual({r[2].split(".")[0] for r in THREE_WAY}, set(DOMAINS))
        for n, (_, prompt, path, key) in enumerate(THREE_WAY, start=1):
            self.assertIn(key, prompt)
            for label, tasks in SUITES.items():
                if label != "three_way":
                    self.assertFalse(any(r[1] == prompt or r[3] == key for r in tasks))
            for name in path.split():
                source, op = name.split(".")
                self.assertIn(source, DOMAINS)
                self.assertIn(op, OPS)
            if " " in path:
                self.assertEqual(
                    LINKS[path.split(".")[0]], path.split()[1].split(".")[0]
                )
            orders = [[m for m, i in cases(t, MODES, 20) if i == n] for t in TRIALS]
            for position in zip(*orders, strict=True):
                self.assertCountEqual(position, MODES)

    def test_fresh_sample_and_paired_scoring(self):
        tasks = SUITES["fresh"]
        self.assertEqual(len(tasks), 20)
        self.assertEqual(len({r[3] for r in tasks}), 20)
        self.assertEqual(
            collections.Counter(r[0] for r in tasks),
            {"exact": 4, "natural": 6, "same_name": 5, "multi": 5},
        )
        self.assertEqual({r[2].split(".")[0] for r in tasks}, set(DOMAINS))
        for _, prompt, path, key in tasks:
            self.assertIn(key, prompt)
            for label, old in SUITES.items():
                if label != "fresh":
                    self.assertFalse(any(r[1] == prompt or r[3] == key for r in old))
            if " " in path:
                first, second = path.split()
                self.assertEqual(LINKS[first.split(".")[0]], second.split(".")[0])
        rows = [
            fixture(t, m, n, "fresh")
            for t in TRIALS
            for m, n in cases(t, MODES[:2], len(tasks))
        ]
        self.assertEqual(len(rows), 129)
        result = report(rows, fresh=True)
        self.assertTrue(all(result["criteria"].values()))
        self.assertEqual(result["sidecar"]["first_top5"], 75)
        self.assertEqual(result["groups"]["sidecar"]["multi"]["calls"], 45)
        self.assertEqual(result["groups"]["direct"]["zh"]["tasks"], 30)
        for invalid in (
            rows[:-1],
            [dict(rows[0], suite="native"), *rows[1:]],
            matrix(),
        ):
            with self.assertRaises(ValueError):
                report(invalid, fresh=True)
        with self.assertRaises(ValueError):
            report(rows, fresh=True, three_way=True)

    def test_paired_search_is_one_call_two_scores(self):
        rows = matrix()
        result = report(rows, three_way=True)
        self.assertTrue(all(result["criteria"].values()))
        self.assertEqual(result["sidecar"]["first_top5"], 75)
        self.assertEqual(result["fastmcp"]["first_top5"], 75)
        self.assertEqual(result["groups"]["sidecar"]["multi"]["calls"], 45)
        self.assertEqual(result["groups"]["sidecar"]["multi"]["tasks_with_pair"], 15)
        self.assertEqual(result["groups"]["sidecar"]["natural"]["tasks_with_pair"], 0)
        self.assertEqual(result["groups"]["fastmcp"]["multi"]["calls"], 60)
        self.assertEqual(result["groups"]["fastmcp"]["zh"]["tasks"], 30)
        pair = result["matched"]["sidecar_vs_fastmcp"]
        self.assertEqual(pair["sidecar_faster"], 60)
        self.assertEqual(pair["sidecar_fewer_calls"], 15)
        self.assertEqual(pair["fewer_calls_ties"], 45)
        for row in rows:
            if row["mode"] == "sidecar" and row["task"] >= 16:
                row["trace"][0]["pair"].reverse()
        result = report(rows, three_way=True)
        self.assertEqual(result["sidecar"]["first_top5"], 45)
        self.assertFalse(result["criteria"]["first_top5_90pct"])

    def test_schema_queries_and_empty_results(self):
        event = {
            "tool": "search_capabilities",
            "status": "completed",
            "top5": ["issues.get"],
            "search": {"name": "issues.get"},
        }
        missed = {"search": {"query": "unknown"}, "top5": []}
        pair = {"tool": event["tool"], "status": "completed", "pair": [missed, missed]}
        result = discovery_calls([event, event, pair], "sidecar")
        self.assertEqual(
            result,
            {
                "search_calls": 3,
                "lookups": 4,
                "repeated_fields": 2,
                "name_requests": 2,
                "repeated_name": 1,
                "no_candidates": 2,
            },
        )
        self.assertEqual(discovery_calls([event], "direct"), {})

    def test_missing_competitor_and_mixed_inputs_rejected(self):
        rows = matrix()
        with self.assertRaises(ValueError):
            report(rows)
        for invalid in (
            rows[1:],
            rows + [rows[0]],
            [r for r in rows if r["mode"] != "fastmcp"],
            [dict(rows[0], suite="native"), *rows[1:]],
            [dict(rows[0], model="other"), *rows[1:]],
        ):
            with self.assertRaises(ValueError):
                report(invalid, three_way=True)

    def test_no_credit_for_meter_loss_or_faster_failure(self):
        rows = matrix()
        failed = next(r for r in rows if r["mode"] == "fastmcp" and r["task"] == 1)
        failed.update(
            seconds=0.01, state="timeout", usage=None, samples=[], trace=[], values=[]
        )
        result = report(rows, three_way=True)
        self.assertEqual(result["fastmcp"]["success"], 59)
        self.assertEqual(result["fastmcp"]["timeouts"], 1)
        self.assertIsNone(result["groups"]["fastmcp"]["exact"]["model_rounds"])
        self.assertFalse(result["criteria"]["complete_metering"])
        pair = result["matched"]["direct_vs_fastmcp"]
        self.assertEqual(pair["both_succeeded"], 59)
        self.assertEqual(pair["fastmcp_faster"], 0)
        self.assertEqual(pair["tasks"], 60)

    def test_impure_probe_cannot_pass(self):
        rows = matrix()
        next(r for r in rows if r["mode"] == "fastmcp" and r["task"] == 0)["clean"] = (
            False
        )
        result = report(rows, three_way=True)
        self.assertFalse(result["criteria"]["initial_input_reduction_80pct"])
        self.assertFalse(result["criteria"]["complete_metering"])


if __name__ == "__main__":
    unittest.main()
