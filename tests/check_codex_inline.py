"""Offline regression tests for vocabulary tasks through Codex inline discovery."""

import unittest

from check_codex_vocabulary import comparison
from codex_acceptance import evaluate
from codex_local import GUIDE, instructions
from codex_local_report import local_report
from codex_snapshot import sha
from vocabulary_cases import VOCABULARY


def make_rows(guide):
    rows, _ = comparison()
    for row in rows:
        mode = row["mode"]
        row["model"] = "Qwen3.5-4B-Q4_K_M"
        row["inputs"]["instructions"] = sha(instructions(guide).encode())
        row["cli_reconciled"] = True
        row["initial"] = {
            "without_bench": 100,
            "with_bench": row["samples"][0][0],
            "definitions": {"none": 0, "direct": 200, "sidecar": 5}[mode],
            "open_input": True if mode == "sidecar" else None,
        }
    return rows


class InlineVocabulary(unittest.TestCase):
    def test_guide_has_no_fixture_answers_or_identifiers(self):
        self.assertEqual(instructions(False), GUIDE)
        extra = instructions(True).removeprefix(GUIDE)
        self.assertIn("search_capabilities", extra)
        for _, prompt, path, key in VOCABULARY:
            for item in (key, prompt, *path.split()):
                self.assertNotIn(item, extra)

    def test_same_inline_rules_for_both_guides(self):
        for guide in (False, True):
            rows = make_rows(guide)
            result = local_report(rows)
            self.assertIs(result["inline_guide"], guide)
            self.assertEqual(result["sidecar"]["first_top5"], 75)
            self.assertEqual(result["minimum_tool_reduction_pct"], 80)
            self.assertTrue(evaluate(rows)["verified_for_pinned_inputs"])
            rows[-1]["cli_reconciled"] = False
            self.assertFalse(evaluate(rows)["observed_thresholds_met"])

    def test_wrong_guides_or_altered_baseline_cannot_pass(self):
        rows = make_rows(True)
        for row in rows:
            row["inputs"]["instructions"] = sha(b"unknown")
        with self.assertRaisesRegex(ValueError, "lookup instructions"):
            evaluate(rows)
        rows = make_rows(True)
        rows[1]["initial"]["without_bench"] += 1
        with self.assertRaisesRegex(ValueError, "paired first inputs"):
            evaluate(rows)


if __name__ == "__main__":
    unittest.main()
