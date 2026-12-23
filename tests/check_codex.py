"""Offline Codex scorecard checks. No model, client, or other package required."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from codex_report import report, score, summarize
from codex_trial import compact
from eval_fixture import VALIDATION, record


def example(task=17):
    _, _, names, key = VALIDATION[task - 1]
    trace = []
    for name in names.split():
        data = record(name, key)
        related = data.get("related", {}).get("id")
        trace.extend(
            [
                {"tool": "search_capabilities", "status": "completed", "top5": [name]},
                {
                    "tool": "run",
                    "status": "completed",
                    "name": name,
                    "key": key,
                    "returned_id": key,
                    "value": data["value"],
                    "related": related,
                },
            ]
        )
        key = related
    return {
        "mode": "sidecar",
        "task": task,
        "trace": trace,
        "values": [data["value"]],
        "value_only": True,
        "state": "completed",
        "other_tool": False,
        "seconds": 1.0,
        "usage": {"input_tokens": 100, "cached_input_tokens": 60, "output_tokens": 10},
    }


class CodexChecks(unittest.TestCase):
    def test_initial_login_failure_is_counted(self):
        row = example()
        row["trace"][:0] = [
            {
                "tool": "search_capabilities",
                "status": "failed",
                "error": "login_required",
                "top5": [],
            },
            {"tool": "open_login", "status": "completed"},
        ]
        _, result = score(row)
        self.assertEqual(result["first_top5"], 1)
        self.assertEqual(result["first_top5_after_login"], 2)
        self.assertEqual(result["success"], 1)
        self.assertEqual(result["calls"], 6)

    def test_failed_search_is_not_replaced(self):
        row = example()
        row["trace"].insert(0, dict(row["trace"][0], top5=[]))
        _, result = score(row)
        self.assertEqual(result["first_top5"], 1)
        self.assertEqual(result["first_top5_after_login"], 1)
        self.assertEqual(result["success"], 1)

    def test_unsupported_success_rejected(self):
        self.assertEqual(score(example())[1]["success"], 1)
        for field in ("name", "key", "returned_id", "value", "related"):
            with self.subTest(field=field):
                row = example()
                row["trace"][1][field] = "changed"
                self.assertEqual(score(row)[1]["success"], 0)
        for change in ({"other_tool": True}, {"values": []}, {"state": "timeout"}):
            self.assertEqual(score(example() | change)[1]["success"], 0)

    def test_direct_and_fastmcp(self):
        row = example(1)
        direct = copy.deepcopy(row)
        direct["mode"] = "direct"
        call = direct["trace"].pop()
        direct["trace"] = [dict(call, tool=call["name"])]
        self.assertEqual(score(direct)[1]["first_business"], 1)
        row["mode"] = "fastmcp"
        row["trace"][0] = compact(
            {
                "tool": "search_tools",
                "status": "completed",
                "arguments": {"query": "abc"},
                "result": {
                    "structured_content": {"result": [{"name": call["name"]}]},
                    "_meta": {"private-marker": "ignored"},
                },
            }
        )
        row["trace"][1]["tool"] = "call_tool"
        self.assertNotIn("private-marker", json.dumps(row))
        _, result = score(row)
        self.assertEqual((result["success"], result["first_top5"]), (1, 1))

    def test_timeout_and_usage(self):
        rows = [
            example(),
            example() | {"state": "timeout", "usage": None, "seconds": 120.0},
        ]
        summary = summarize(rows)
        self.assertEqual(summary["missing_usage"], 1)
        self.assertEqual(summary["timeouts"], 1)
        self.assertEqual(summary["sum_seconds"], 121.0)
        self.assertEqual(summary["uncached_input"], 40)
        rows[0]["usage"]["cached_input_tokens"] = 200
        with self.assertRaises(ValueError):
            summarize(rows)

    def test_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            partial = Path(tmp) / "partial.jsonl"
            partial.write_text(json.dumps(example()) + "\n")
            with self.assertRaises(ValueError):
                report(partial)


if __name__ == "__main__":
    unittest.main()
