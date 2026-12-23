"""Verify the paired diagnostic independently of local model and Docker access."""

import json
import unittest
from pathlib import Path

from codex_search_audit import compare
from codex_wording_report import report

RECORDS = Path(__file__).resolve().parents[1] / "docs/experiments"


def load_rows(filename):
    return [json.loads(line) for line in (RECORDS / filename).read_text().splitlines()]


class WordingChecks(unittest.TestCase):
    def setUp(self):
        self.rows = load_rows("codex-wording-rc14.jsonl")

    def test_early_failures_and_mixed_outcomes_remain_in_denominator(self):
        stats = report(self.rows)
        self.assertEqual(
            stats["paired_success"],
            {"both": 7, "neither": 1, "control": 7, "candidate": 5},
        )
        self.assertEqual(stats["candidate"]["first_invalid"], 18)
        self.assertEqual(stats["candidate"]["steps"], 25)
        self.assertEqual(stats["candidate"]["states"]["round_limit"], 8)
        self.assertEqual(stats["candidate"]["calls"], 127)

    def test_missing_swapped_and_unpaired_inputs_rejected(self):
        with self.assertRaises(ValueError):
            report(self.rows[:-1])
        with self.assertRaises(ValueError):
            report([self.rows[1], self.rows[0], *self.rows[2:]])
        self.rows[0]["initial"]["without_bench"] += 1
        with self.assertRaisesRegex(ValueError, "other inputs"):
            report(self.rows)

    def test_reject_client_or_instruction_change(self):
        for row in self.rows:
            if row["variant"] == "candidate":
                row["inputs"]["instructions"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "same client"):
            report(self.rows)


class HistoryChecks(unittest.TestCase):
    def test_missing_search_cannot_move_first_credit_to_next_call(self):
        rows = load_rows("codex-local-rc13.jsonl")
        searches = [
            event["top5"]
            for row in rows
            if row["task"] and row["mode"] == "sidecar"
            for event in row["trace"]
            if event["tool"] == "search_capabilities" and "error" not in event
        ]

        def playback():
            replies = iter(searches)
            return lambda *a, **kw: {"matches": [{"name": n} for n in next(replies)]}

        checked = compare(rows, playback(), playback())
        self.assertEqual(checked["unreplayed_invalid"], 3)
        self.assertEqual(checked["before"], 44)
        self.assertEqual(checked["after"], 44)
        self.assertEqual(checked["steps"], 75)
        self.assertEqual(checked["changes"], [])
        searches[0] = ["incorrect.result"]
        with self.assertRaisesRegex(ValueError, "control mismatch"):
            compare(rows, playback(), playback())


if __name__ == "__main__":
    unittest.main()
