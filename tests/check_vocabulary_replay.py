"""Keep counterfactual rankings separate from the recorded model selections."""

import unittest

from check_codex_three import fixture
from vocabulary_replay import results


def reader(**mapping):
    def read(tool, *, query):
        if tool != "search_capabilities":
            raise ValueError("unexpected business request")
        return {"matches": [{"name": name} for name in mapping[query]]}

    return read


class ReplayChecks(unittest.TestCase):
    def test_gains_losses_and_missing_queries_are_distinct(self):
        rows = [fixture(1, "sidecar", n, "vocabulary") for n in [1, 2, 3]]
        rows[0]["trace"][0]["search"] = {"query": "first"}
        rows[1]["trace"][0].update(search={"query": "second"}, top5=[])
        rows[2]["trace"].pop(0)
        measured = reader(first=["tasks.notes"], second=[])
        control = reader(first=[], second=["traces.links"])
        counts = results(rows, measured, control)
        self.assertEqual(counts["steps"], 3)
        self.assertEqual(counts["unsearched"], 1)
        self.assertEqual(counts["with_additions"], 1)
        self.assertEqual(counts["without_additions"], 1)
        self.assertEqual(counts["gained_by_additions"], 1)
        self.assertEqual(counts["lost_by_additions"], 1)
        with self.assertRaisesRegex(ValueError, "reproduce"):
            results(rows, control, measured)

    def test_pair_order_checked_even_when_expected_tool_still_in_top_five(self):
        row = fixture(1, "sidecar", 16, "vocabulary")
        a, b = row["trace"][0]["pair"]
        a["search"] = {"query": "first"}
        b["search"] = {"query": "second"}
        measured = reader(first=a["top5"], second=b["top5"])
        control = reader(first=a["top5"], second=["deployments.notes", *b["top5"]])
        summary = results([row], measured, control)
        self.assertEqual(summary["steps"], 2)
        self.assertEqual(summary["gained_by_additions"], 0)
        self.assertEqual(summary["rank_changes"][0]["without_additions"], 2)
        with self.assertRaisesRegex(ValueError, "reproduce"):
            results([row], control, measured)


if __name__ == "__main__":
    unittest.main()
