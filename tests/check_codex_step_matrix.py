"""Keep the sequential guide, resource aliases and controls paired."""

import unittest

from check_codex_inline import make_rows
from codex_acceptance import evaluate
from codex_local import instructions
from codex_local_report import local_report
from codex_snapshot import sha
from codex_step_stability import analyze
from replay_search import ALIASES
from vocabulary_cases import RESOURCES, aliases, fingerprint, verify_aliases


def matrix():
    rows = make_rows(True)
    guide = sha(instructions(False, step_resources=True).encode())
    terms = fingerprint(ALIASES, RESOURCES)
    for r in rows:
        r["inputs"].update(instructions=guide, vocabulary=terms)
        r["outside_sha256"] = sha(str((r["trial"], r["task"])).encode())
    return rows


class StepMatrix(unittest.TestCase):
    def test_all_pairs_include_calibration_and_cli_failures_count(self):
        rows = matrix()
        stats = local_report(rows)
        self.assertEqual(stats["paired_without_bench"], 63)
        self.assertEqual(
            stats["step_resources"], {"releases": "version", "packages": "pkg"}
        )
        self.assertTrue(evaluate(rows)["verified_for_pinned_inputs"])
        rows[-1]["cli_reconciled"] = False
        self.assertFalse(evaluate(rows)["observed_thresholds_met"])

    def test_messages_and_non_fixture_tools_must_match_even_at_equal_cost(self):
        for task in (0, 19):
            rows = matrix()
            row = next(r for r in rows if r["mode"] == "direct" and r["task"] == task)
            row["outside_sha256"] = sha(b"changed")
            with self.assertRaisesRegex(ValueError, "paired first inputs"):
                evaluate(rows)
        for invalid in (None, "x" * 64, "0" * 63):
            rows[0]["outside_sha256"] = invalid
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                evaluate(rows)
        rows = matrix()
        for row in rows:
            row["outside_sha256"] = sha(b"same")
        with self.assertRaisesRegex(ValueError, "reused first request"):
            evaluate(rows)

    def test_distinguish_missed_search_from_failure_after_read(self):
        rows = matrix()
        for r in rows:
            if r["mode"] != "sidecar" or not r["task"]:
                continue
            event = r["trace"][0]
            for item in event.get("pair", [event]):
                item["search"] = {"name": item["top5"][0]}
            if r["trial"] == 1:
                if r["task"] == 1:
                    r["values"] = []
                if r["task"] == 2:
                    r["trace"].pop()
                if r["task"] == 3:
                    r["trace"].clear()
        counts = analyze(rows)
        self.assertEqual(
            counts["failed_tasks"],
            {"read_final": 1, "all_hit_no_final_read": 1, "first_gap_unassigned": 1},
        )
        self.assertEqual(counts["steps_by_number_of_first_hits"], [0, 0, 1, 24])
        self.assertEqual(
            counts["tasks_by_number_of_successes"]["sidecar"], [0, 0, 3, 17]
        )

    def test_reject_mixed_conditions(self):
        with self.assertRaisesRegex(ValueError, "single guide"):
            instructions(True, step_resources=True)
        for field, digest in (
            ("instructions", sha(instructions(True).encode())),
            ("vocabulary", fingerprint(ALIASES)),
            ("vocabulary", fingerprint(ALIASES, {"issues": "ticket"})),
        ):
            rows = matrix()
            for r in rows:
                r["inputs"][field] = digest
            with self.assertRaisesRegex(
                ValueError, "lookup instructions|tasks or aliases"
            ):
                evaluate(rows)

    def test_replay_requires_actual_aliases_on_each_action(self):
        tools = [
            {"name": f"{name}.{op}", "_meta": {"gatefinch/aliases": words + [noun]}}
            for name, noun in RESOURCES.items()
            for op, words in aliases(ALIASES).items()
        ]
        verify_aliases(tools, ALIASES, RESOURCES)
        with self.assertRaisesRegex(ValueError, "missing resource"):
            verify_aliases(tools[:1], ALIASES, RESOURCES)
        tools[-1]["_meta"]["gatefinch/aliases"].pop()
        with self.assertRaisesRegex(ValueError, "unexpected aliases"):
            verify_aliases(tools, ALIASES, RESOURCES)
