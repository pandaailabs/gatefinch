"""Guard instruction isolation, step attribution and ranking changes."""

import copy
import unittest

import codex_local_transport as transport
from check_codex_local_search import synthetic
from codex_resource_replay import differences
from codex_snapshot import sha
from codex_step_guide import ARMS, ORDER, guides, observe
from codex_step_report import paired, report


def fixture():
    sample = {r["task"]: r for r in synthetic() if r["mode"] == "sidecar"}
    texts = guides()
    data = []
    for i, task in enumerate(ORDER):
        for index, arm in enumerate(ARMS if i % 2 == 0 else ARMS[::-1], 1):
            row = copy.deepcopy(sample[task])
            row.update(
                arm=arm, order=index, masked_input_sha256=sha(str(task).encode())
            )
            row["inputs"]["instructions"] = sha(texts[arm].encode())
            data.append(row)
    return data


class StepGuide(unittest.TestCase):
    def test_mask_only_affects_the_measurement(self):
        def observed(guide, prompt, tool):
            req = {
                "instructions": guide,
                "input": [{"type": "message", "content": prompt, "role": "user"}],
                "tools": [{"type": "function", "name": tool}],
            }
            before = transport.messages_for(req)
            seen = []
            with observe(guide, seen):
                self.assertEqual(transport.messages_for(req), before)
                self.assertEqual(transport.messages_for(req), before)
            self.assertEqual(len(seen), 1)
            return seen[0]

        digest = observed("one", "prompt", "lookup")
        self.assertEqual(digest, observed("two", "prompt", "lookup"))
        self.assertNotEqual(digest, observed("one", "other", "lookup"))
        self.assertNotEqual(digest, observed("one", "prompt", "extra"))

    def test_missing_or_reused_first_input_is_invalid(self):
        rows = fixture()
        for group in (rows[1:], rows[::-1]):
            with self.assertRaises(ValueError):
                paired(group)
        for field, value in (
            ("masked_input_sha256", "a" * 64),
            ("state", "provider_error"),
            ("trial", 2),
            ("inputs", rows[1]["inputs"]),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                paired([dict(rows[0], **{field: value}), *rows[1:]])
        for row in rows[2:4]:
            row["masked_input_sha256"] = rows[0]["masked_input_sha256"]
        with self.assertRaises(ValueError):
            paired(rows)

    def test_two_search_hits_do_not_imply_a_correct_answer(self):
        rows = fixture()
        original, alternate = rows[:2]
        original["trace"][0]["pair"][1]["top5"] = []
        alternate["values"] = []
        result = report(rows)
        self.assertEqual(result["change"]["gained_steps"], [[16, 2]])
        self.assertEqual(result["change"]["lost_answers"], [16])
        self.assertEqual(result["step"]["metrics"]["first_top5"], 25)
        self.assertEqual(result["step"]["metrics"]["success"], 19)

    def test_more_top_five_hits_can_hide_an_ambiguous_match(self):
        before = {1: ("A", ["A"]), 2: ("B", ["A"]), 3: ("C", ["C"])}
        after = {1: ("A", ["A", "B"]), 2: ("B", ["A", "B"]), 3: ("C", ["A", "C"])}
        changes = differences(before, after)
        self.assertEqual(changes["top5"], 3)
        self.assertEqual(changes["top1"], 1)
        self.assertEqual(changes["gained_top5"], [2])
        self.assertEqual(changes["lost_unique"], [1, 3])
        self.assertEqual(changes["lower_or_lost"], [3])
        del after[2]
        with self.assertRaises(ValueError):
            differences(before, after)
