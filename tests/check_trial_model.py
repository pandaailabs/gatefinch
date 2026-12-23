"""The local model demo must observe calls, not trust a plausible answer."""

import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from trial_model import check_audit, grade, project_call, sha
from trial_model_client import BENCH, TOOLS, normalize, trial_config


def call(tool, payload, **args):
    return {
        "tool": tool,
        "status": "failed" if "error_type" in payload else "completed",
        "arguments": args,
        "result": {"structuredContent": payload},
    }


def ticket():
    return call(
        "run",
        {"id": "OPS-42", "build": "B-17"},
        name="issues.get",
        arguments={"id": "OPS-42"},
    )


def denied():
    item = call(
        "run",
        {"error_type": "denied", "request_id": "synthetic"},
        name="builds.get",
        arguments={"id": "B-17"},
    )
    item["result"]["_meta"] = {"gatefinch/requestId": "synthetic"}
    return item


class TrialModel(unittest.TestCase):
    def test_recorded_trial_separates_client_approval_from_gateway_denial(self):
        root = Path(__file__).resolve().parents[1]
        records = root / "docs/experiments"
        data = json.loads((records / "trial-codex-rc14.json").read_bytes())
        auto = json.loads((records / "trial-onboarding-rc14.json").read_bytes())
        self.assertEqual(data["independent_users"], 0)
        self.assertEqual(len(data["runs"]), 2)
        control = data["control"]
        self.assertTrue(control["approval_control"])
        self.assertEqual(control["audit"], [])
        (blocked,) = control["turns"]
        self.assertEqual(blocked["state"], "round_limit")
        self.assertEqual(blocked["events"], ["client_approval_required"] * 9)
        self.assertFalse(blocked["verified_calls"])
        self.assertFalse(blocked["answer_markers"])
        questions = [
            sha(line[2:].encode())
            for line in (root / "packaging/trial.md").read_text().splitlines()
            if line.startswith("> ")
        ]
        self.assertEqual(len(questions), 3)
        samples = 0
        for run in [control, *data["runs"]]:
            self.assertEqual(run["trial_sha256"], auto["trial_sha256"])
            self.assertEqual(run["questions_sha256"], questions)
            self.assertEqual(run["instructions_sha256"], control["instructions_sha256"])
            self.assertNotIn("failure_type", run)
            samples += sum(len(t["samples"]) for t in run["turns"])
        self.assertEqual(samples, data["current_inferences"])
        for run in data["runs"]:
            self.assertFalse(run["approval_control"])
            self.assertEqual([t["turn"] for t in run["turns"]], [1, 2, 3])
            previous = run["ready_seconds"]
            for turn in run["turns"]:
                self.assertEqual(turn["state"], "completed")
                self.assertTrue(turn["verified_calls"] and turn["answer_markers"])
                self.assertGreater(turn["elapsed_seconds"], previous)
                previous = turn["elapsed_seconds"]
            self.assertEqual(
                [(a["turn"], a["event"], a["attempts"]) for a in run["audit"]],
                [
                    (1, "issue_read", 1),
                    (2, "build_read", 1),
                    (3, "issue_read", 1),
                    (3, "build_denied", 0),
                ],
            )

    def test_cannot_use_recalled_answer_as_evidence(self):
        for turn, text in enumerate(("B-17", "unit-tests 预期 42 实际 41", "拒绝"), 1):
            result = grade(turn, [], text)
            self.assertTrue(result["answer_markers"])
            self.assertFalse(result["verified_calls"])
        search = call("search_capabilities", {"matches": [{"name": "issues.get"}]})
        self.assertTrue(grade(1, [search, ticket()], "B-17")["verified_calls"])
        self.assertFalse(grade(1, [ticket(), search], "B-17")["verified_calls"])
        self.assertFalse(grade(2, [], "unit-tests 预期 41 实际 42")["answer_markers"])

    def test_guest_requires_switch_then_new_ticket_then_same_build_denial(self):
        switch = call("open_login", {"subject": "guest"})
        events = [switch, ticket(), denied()]
        self.assertTrue(grade(3, events, "无权")["verified_calls"])
        for group in (events[1:], events[:2], [ticket(), switch, denied()]):
            self.assertFalse(grade(3, group, "无权")["verified_calls"])
        events[-1]["arguments"]["arguments"]["id"] = "other"
        self.assertFalse(grade(3, events, "无权")["verified_calls"])

    def test_denial_must_match_server_record_with_no_dispatch(self):
        row = {
            "issuer": "demo",
            "principal": "guest",
            "tool": "builds.get",
            "dropped": 0,
            "event": {
                "request_id": "synthetic",
                "stage": "authorization",
                "attempts": 0,
                "failure": "denied",
            },
        }
        calls = [(3, denied())]
        log = json.dumps(row)
        result = check_audit(calls, log)
        self.assertEqual(result, [{"turn": 3, "event": "build_denied", "attempts": 0}])
        for bad in (
            "",
            log + "\n" + log,
            json.dumps(row | {"principal": "developer"}),
            json.dumps(row | {"dropped": 1}),
            json.dumps(row | {"event": row["event"] | {"attempts": 1}}),
        ):
            with self.assertRaises(ValueError):
                check_audit(calls, bad)
        calls[0][1]["result"]["_meta"]["gatefinch/requestId"] = "other"
        with self.assertRaises(ValueError):
            check_audit(calls, log)

    def test_client_approval_error_does_not_count_as_guest_denial(self):
        item = call("run", {}, name="builds.get", arguments={"id": "B-17"})
        item.update(
            status="failed",
            error={"message": "MCP tool call requires approval with private detail"},
        )
        self.assertEqual(project_call(item), "client_approval_required")
        self.assertEqual(check_audit([], ""), [])

    def test_readme_prompt_history_and_mcp_namespace(self):
        project = "gatefinch-demo-123"
        name = "mcp__" + project
        msg = {"type": "message", "role": "user", "content": "question"}
        req = {
            "tools": [
                {"type": "namespace", "name": "local"},
                {"type": "namespace", "name": name},
            ],
            "input": [
                {**msg, "content": "environment"},
                msg,
                {"type": "function_call", "namespace": name},
            ],
        }
        self.assertEqual(normalize(req, project, ["question"]), name)
        self.assertEqual(req["input"][-1]["namespace"], BENCH)
        self.assertEqual(req["tools"][0]["name"], "local")
        req["tools"][1]["name"] = name
        req["input"].pop()
        with self.assertRaisesRegex(ValueError, "conversation"):
            normalize(req, project, ["question", "followup"])
        req["tools"].append({"type": "namespace", "name": name})
        with self.assertRaisesRegex(ValueError, "namespace"):
            normalize(req, project, ["question"])

    @patch("trial_model_client.shutil.which", return_value="/bin/docker")
    def test_approval_only_for_verified_demo_invocation(self, _):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = "gatefinch-demo-123"
            args = [
                "--host",
                "unix:///tmp/test.sock",
                "compose",
                "-p",
                project,
                "-f",
                str(root / "compose.yaml"),
                "--env-file",
                "/dev/null",
                "exec",
                "-T",
                "gateway",
                "gatefinch-sidecar",
                "--demo",
                "/tmp/demo",
            ]
            text = f'mcp_servers.{project}={{command="/bin/docker", args={json.dumps(args)}, required=true}}'
            for control in (True, False):
                _, _, config = trial_config(root, text, control)
                settings = tomllib.loads(config)["mcp_servers"][project]
                self.assertEqual(
                    set(settings.get("tools", {})), set() if control else set(TOOLS)
                )
            for other in ("tcp://example.invalid", "ssh://example.invalid"):
                with self.assertRaises(ValueError):
                    trial_config(
                        root, text.replace("unix:///tmp/test.sock", other), False
                    )
            for original in ("--demo", "gatefinch-sidecar", str(root / "compose.yaml")):
                with self.assertRaises(ValueError):
                    trial_config(root, text.replace(original, "different"), False)
