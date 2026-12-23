"""Validate the transport and metering without starting Codex or a model."""

import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from codex_argument_check import check, nested, variants
from codex_local import result
from codex_local_report import after_result, contribution, paired_usage
from codex_local_transport import BENCH, MODEL, flatten, infer, messages_for
from eval_fixture import record


def definition():
    return {
        "type": "function",
        "name": "run",
        "strict": False,
        "description": "Invoke the selected tool.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "name": {"type": "string"},
                "arguments": {"type": "object", "properties": {}},
            },
            "required": ["name", "arguments"],
        },
    }


class SchemaChecks(unittest.TestCase):
    def test_only_nested_flag_is_allowed_to_differ(self):
        old = {"type": "function", "function": definition()}
        new = copy.deepcopy(old)
        nested(new)["additionalProperties"] = True
        groups = variants(old, new)
        self.assertFalse(nested(groups["closed"])["additionalProperties"])
        self.assertNotIn("properties", nested(groups["no_properties"]))
        self.assertNotIn("additionalProperties", nested(old))
        new["function"]["parameters"]["additionalProperties"] = True
        with self.assertRaises(ValueError):
            variants(old, new)

    def test_reversible_names_and_unchanged_schema(self):
        fn = definition()
        group = {"type": "namespace", "name": BENCH, "tools": [fn]}
        flattened, names = flatten([group])
        self.assertEqual(names, {"mcp__bench__run": (BENCH, "run")})
        self.assertEqual(flattened[0]["function"]["parameters"], fn["parameters"])
        self.assertFalse(flattened[0]["function"]["strict"])
        with self.assertRaises(ValueError):
            flatten([group, dict(fn, name="mcp__bench__run")])
        with self.assertRaises(ValueError):
            flatten([dict(fn, defer_loading=True)])

    def test_argument_comparison_retains_types(self):
        target = "inventory.list"
        params = {"name": target, "arguments": {"active": 1}}
        call = {"function": {"name": "run", "arguments": json.dumps(params)}}
        mock = {"choices": [{"message": {"tool_calls": [call]}}]}
        with patch("codex_argument_check.post", return_value=mock):
            self.assertEqual(check(1, call, target, {"active": True}, 1), "different")
            self.assertEqual(check(1, call, target, {"active": 1}, 1), "exact")

    def test_keep_call_and_output_as_data(self):
        request = {
            "input": [
                {
                    "type": "message",
                    "role": "developer",
                    "content": [{"type": "input_text", "text": "read only"}],
                },
                {"type": "message", "role": "user", "content": "lookup"},
                {
                    "type": "function_call",
                    "namespace": BENCH,
                    "name": "run",
                    "arguments": "{}",
                    "call_id": "c1",
                },
                {
                    "type": "function_call_output",
                    "call_id": "c1",
                    "output": [{"type": "input_text", "text": "data"}],
                },
            ]
        }
        messages = messages_for(request)
        self.assertEqual(
            [m["role"] for m in messages], ["system", "user", "assistant", "tool"]
        )
        self.assertEqual(
            messages[2]["tool_calls"][0]["function"]["name"], "mcp__bench__run"
        )
        self.assertEqual(
            messages[3], {"role": "tool", "content": "data", "tool_call_id": "c1"}
        )
        request["input"][2]["namespace"] = "foreign"
        with self.assertRaises(ValueError):
            messages_for(request)


class MeterChecks(unittest.TestCase):
    def test_joint_success_excludes_unfinished_reply_but_keeps_trailing_calls(self):
        name, key = "tickets.metrics", "HELP-1536"
        value = record(name, key)["value"]
        event = {
            "tool": name,
            "status": "completed",
            "name": name,
            "key": key,
            "returned_id": key,
            "value": value,
        }
        row = {
            "mode": "direct",
            "task": 1,
            "suite": "fresh",
            "state": "completed",
            "trace": [event],
            "other_tool": False,
            "value_only": True,
            "values": [value],
            "usage": {"input_tokens": 90},
            "samples": [[40, 1], [50, 2]],
        }
        call = dict(event, tool="run")
        side = dict(row, mode="sidecar", trace=[call])
        failed = dict(side, state="round_limit", trace=[call, call, call])
        self.assertIsNone(after_result(dict(side, trace=[dict(call, key="wrong")])))
        self.assertEqual(after_result(side), 0)
        data = {
            (1, "direct", 1): row,
            (1, "sidecar", 1): side,
            (2, "direct", 1): row,
            (2, "sidecar", 1): failed,
        }
        with (
            patch("codex_local_report.TRIALS", (1, 2)),
            patch("codex_local_report.TASKS", (1,)),
        ):
            stats = paired_usage(data)
        self.assertEqual(stats["both_succeeded_usage"]["direct"]["input_tokens"], 90)
        self.assertEqual(stats["both_succeeded_usage"]["sidecar"]["tasks"], 1)
        self.assertEqual(stats["after_result"]["sidecar"]["later_calls"], 2)
        self.assertEqual(stats["after_result"]["sidecar"]["continued_and_failed"], 1)

    def test_never_forward_a_non_bench_call(self):
        state = SimpleNamespace(
            count=1, tools=[], names={}, port=1, trial=1, cached=0, samples=[]
        )
        reply = {
            "usage": {"prompt_tokens": 20, "completion_tokens": 3},
            "choices": [
                {"message": {"tool_calls": [{"function": {"name": "unknown"}}]}}
            ],
        }
        with (
            patch("codex_local_transport.post", return_value=reply),
            self.assertRaises(ValueError),
        ):
            infer(state, {"model": MODEL, "input": []})
        self.assertEqual(state.failure, "other_tool")
        self.assertEqual(state.samples, [[20, 3]])

    def test_cli_and_model_totals_independent(self):
        state = SimpleNamespace(
            failure=None,
            expected=["run"] * 5,
            baseline=10,
            template=30,
            open_input=True,
            cached=8,
            samples=[[30, 4]],
        )
        usage = {"input_tokens": 30, "output_tokens": 4, "cached_input_tokens": 8}
        event = {"type": "turn.completed", "usage": usage}
        result_row = result(state, "incomplete", json.dumps(event).encode(), 0.1)
        self.assertTrue(result_row["cli_reconciled"])
        row = dict(result_row, mode="sidecar")
        self.assertEqual(contribution(row), 20)
        for wrong in (
            {"samples": [[29, 4]]},
            {"state": "round_limit"},
            {"initial": dict(row["initial"], open_input=None)},
        ):
            with self.assertRaises(ValueError):
                contribution(row | wrong)
        usage["input_tokens"] = 31
        mismatch = result(state, "incomplete", json.dumps(event).encode(), 0.1)
        self.assertFalse(mismatch["cli_reconciled"])
        self.assertEqual(mismatch["usage"]["input_tokens"], 30)

    def test_cap_has_no_invented_assistant_or_cli_finish(self):
        state = SimpleNamespace(
            count=9,
            expected=[],
            baseline=12,
            template=12,
            open_input=None,
            cached=0,
            samples=[[12, 1]] * 9,
        )
        with self.assertRaises(ValueError):
            infer(state, {"model": MODEL})
        row = result(state, "client_error", b"", 2.0)
        self.assertEqual(row["state"], "round_limit")
        self.assertEqual(row["usage"]["input_tokens"], 108)
        self.assertFalse(row["cli_reconciled"])
        self.assertFalse(row["clean"])
        self.assertEqual(row["values"], [])


if __name__ == "__main__":
    unittest.main()
