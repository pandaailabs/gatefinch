"""Require distinct bilingual tasks, actual catalog aliases and matched controls."""

import collections
import re
import unittest
from unittest.mock import patch

from check_codex_acceptance import read
from check_codex_three import fixture
from codex_acceptance import evaluate
from codex_alias_replay import ADDITIONS
from codex_input_cost import split
from codex_paired import cases
from codex_paired_report import MODES, TRIALS, report
from eval_fixture import DOMAINS, LINKS, OPS, SUITES
from replay_search import ALIASES
from vocabulary_cases import VOCABULARY, aliases, fingerprint, verify_aliases


def comparison():
    probe = read("codex-deferred-rc14.json")
    probe["suite"] = "vocabulary"
    probe["model_label"] = "test"
    probe["inputs"]["vocabulary"] = fingerprint(ALIASES)
    rows = [
        dict(fixture(t, m, n, "vocabulary"), inputs=probe["inputs"].copy())
        for t in TRIALS
        for m, n in cases(t, MODES, len(VOCABULARY))
    ]
    return rows, probe


class VocabularyChecks(unittest.TestCase):
    def test_tasks(self):
        self.assertEqual(len(VOCABULARY), 20)
        self.assertEqual(len({t[3] for t in VOCABULARY}), 20)
        self.assertEqual({t[2].split(".")[0] for t in VOCABULARY}, set(DOMAINS))
        self.assertEqual(
            collections.Counter(t[0] for t in VOCABULARY),
            {"exact": 4, "natural": 6, "same_name": 5, "multi": 5},
        )
        self.assertEqual(sum(bool(re.search(r"[一-鿿]", t[1])) for t in VOCABULARY), 10)
        for kind, prompt, names, key in VOCABULARY:
            self.assertIn(key, prompt)
            for label, old in SUITES.items():
                if label != "vocabulary":
                    self.assertFalse(any(t[1] == prompt or t[3] == key for t in old))
            path = names.split()
            self.assertEqual(len(path), 2 if kind == "multi" else 1)
            for name in path:
                domain, operation = name.split(".")
                self.assertIn(domain, DOMAINS)
                self.assertIn(operation, OPS)
            if kind == "multi":
                domain, action = path[0].split(".")
                self.assertEqual(action, "get")
                self.assertEqual(LINKS[domain], path[1].split(".")[0])

    def test_actual_metadata_is_required(self):
        expected = aliases(ALIASES)
        self.assertEqual(
            expected,
            ALIASES | {key: ALIASES[key] + new for key, new in ADDITIONS.items()},
        )
        tools = [
            {"name": f"{domain}.{op}", "_meta": {"gatefinch/aliases": expected[op]}}
            for domain in DOMAINS
            for op in OPS
        ]
        verify_aliases(tools, ALIASES)
        for meta in [{}, {"gatefinch/aliases": ALIASES["owner"]}]:
            with self.assertRaisesRegex(ValueError, "unexpected aliases"):
                verify_aliases(tools + [{"name": "jobs.owner", "_meta": meta}], ALIASES)

    def test_scope_and_scoring(self):
        rows, probe = comparison()
        self.assertEqual(split(rows)["tasks_per_group"], 60)
        self.assertTrue(evaluate(rows, probe)["verified_for_pinned_inputs"])
        self.assertEqual(report(rows, vocabulary=True)["sidecar"]["first_top5"], 75)
        old = read("codex-deferred-rc14.json")
        old["model_label"] = "test"
        with self.assertRaisesRegex(ValueError, "different programs"):
            evaluate(rows, old)
        with self.assertRaises(ValueError):
            report(rows, fresh=True, vocabulary=True)
        rows[-1]["suite"] = "fresh"
        with self.assertRaises(ValueError):
            evaluate(rows, probe)

    def test_missing_stale_or_changed_evidence(self):
        rows, probe = comparison()
        with (
            patch("vocabulary_cases.VOCABULARY", VOCABULARY[::-1]),
            self.assertRaisesRegex(ValueError, "different tasks"),
        ):
            evaluate(rows, probe)
        with (
            patch.dict(ALIASES, owner=["changed"]),
            self.assertRaisesRegex(ValueError, "different tasks"),
        ):
            evaluate(rows, probe)
        rows[0].pop("inputs")
        with self.assertRaises(ValueError):
            evaluate(rows, probe)
        for row in rows:
            row.pop("inputs", None)
        with self.assertRaises(ValueError):
            evaluate(rows, probe)


if __name__ == "__main__":
    unittest.main()
