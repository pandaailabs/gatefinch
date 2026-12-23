"""Keep text replay separate from full tasks and require identical inventories."""

import unittest
from unittest.mock import patch

from codex_keyword_replay import ENGINES, controls, queries, summarize


class KeywordReplay(unittest.TestCase):
    def setUp(self):
        self.catalog = {"issues.get": {}, "jobs.get": {}}
        self.items = [("step", t, 1, 1, "issues.get", "issue") for t in (1, 2)]
        self.results = {k: [[], []] for k in ENGINES}
        self.results["toolhive"] = [["jobs.get", "issues.get"]] * 2
        self.results["gatefinch_aliases"] = [["issues.get"]] * 2

    def summarize(self):
        return summarize(
            self.items, {"step": {"failed": 1}}, self.results, self.catalog
        )

    def test_compare_without_aliases_first_and_keep_repetitions(self):
        result = self.summarize()
        self.assertEqual(result["distinct_queries"], 1)
        self.assertEqual(result["queries"], 2)
        group = result["groups"]["step"]
        self.assertEqual(group["ranks"][0], [1, 1, 1, 0, 0, 2, 1])
        self.assertEqual(group["only_other"], 2)
        self.assertEqual(group["excluded"], {"failed": 1})

    def test_controls_are_independent_and_score_the_first_target_only(self):
        rows = list(controls(self.catalog))
        self.assertEqual(len(rows), 22)
        self.assertEqual(rows[19][:5], ("raw_prompt", 0, 20, 1, "issues.get"))
        self.assertEqual([r[-1] for r in rows[20:]], sorted(self.catalog))

    def test_reject_drift_or_inconsistent_results_on_same_text(self):
        for bad in (
            [["other"], []],
            [["issues.get"], []],
            [["issues.get"] * 2, []],
            [[]],
        ):
            self.results["fastmcp"] = bad
            with self.assertRaises(ValueError):
                self.summarize()

    def test_retained_missing_and_failed_steps_are_never_empty_queries(self):
        with patch(
            "codex_keyword_replay.first_steps",
            return_value=[
                ("issues.get", "failed", "issue"),
                ("jobs.get", "unassigned", ""),
            ],
        ):
            items, excluded = queries({"step": [{}]})
        self.assertFalse(items)
        self.assertEqual(excluded["step"], {"failed": 1, "unassigned": 1})
