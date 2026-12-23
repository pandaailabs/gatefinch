"""Offline checks for ordered two-step search evidence."""

import unittest

from codex_linked_report import report
from codex_report import score
from codex_trial import compact
from eval_fixture import LINKED, record


def example(task=1, trial=1, build="new"):
    _, _, names, key = LINKED[task - 1]
    pair = compact(
        {
            "tool": "search_capabilities",
            "status": "completed",
            "arguments": {"queries": [{"query": name} for name in names.split()]},
            "result": {
                "structured_content": {
                    "results": [{"matches": [{"name": name}]} for name in names.split()]
                }
            },
        }
    )
    trace = [pair]
    for name in names.split():
        data = record(name, key)
        trace.append(
            compact(
                {
                    "tool": "run",
                    "status": "completed",
                    "arguments": {"name": name, "arguments": {"id": key}},
                    "result": {"structured_content": data},
                }
            )
        )
        key = data.get("related", {}).get("id")
    return {
        "mode": "sidecar",
        "model": "fake",
        "build": build,
        "suite": "linked",
        "task": task,
        "trial": trial,
        "state": "completed",
        "seconds": 1,
        "values": [data["value"]],
        "value_only": True,
        "other_tool": False,
        "trace": trace,
        "samples": [[2, 0], [100, 15]],
        "usage": {"input_tokens": 100, "output_tokens": 15, "cached_input_tokens": 80},
    }


class LinkedChecks(unittest.TestCase):
    def test_two_search_results_one_call(self):
        row = example()
        counts = score(row)[1]
        self.assertEqual(
            (
                counts["success"],
                counts["first_top5"],
                counts["calls"],
                counts["searches"],
            ),
            (1, 2, 3, 1),
        )
        row["trace"][0]["pair"].reverse()
        self.assertEqual(score(row)[1]["first_top5"], 0)
        row["trace"][0]["pair"].pop()
        with self.assertRaises(ValueError):
            score(row)

    def test_failed_lookup_and_unrelated_record(self):
        row = example()
        row["trace"][0]["error"] = "invalid_arguments"
        row["trace"][2]["key"] = "wrong"
        counts = score(row)[1]
        self.assertEqual((counts["first_top5"], counts["success"]), (0, 0))

    def test_timeout_and_missing_evidence(self):
        rows = [
            example(i, t, v)
            for i in range(1, len(LINKED) + 1)
            for t in (1, 2, 3)
            for v in ("old", "new")
        ]
        rows[1].update(state="timeout", usage=None, trace=[], samples=[])
        new = report(rows)["versions"]["new"]
        self.assertEqual(new["success"], 14)
        self.assertEqual(new["timeouts"], 1)
        self.assertEqual(new["unreconciled"], [[1, 1]])
        self.assertIsNone(new["model_rounds"])
        for invalid in (
            rows[1:],
            rows + [rows[0]],
            rows[:-1] + [dict(rows[-1], model="different")],
        ):
            with self.assertRaises(ValueError):
                report(invalid)


if __name__ == "__main__":
    unittest.main()
