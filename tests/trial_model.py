"""Use the three questions from the verified trial archive in a single local Codex thread."""

import argparse
import hashlib
import json
import queue
import re
import subprocess
import tempfile
import time
from pathlib import Path

from onboarding import script, stage, trial_cli, verify_stack
from trial_model_client import GUIDE, TOOLS, conversation, trial_config


def sha(data):
    return hashlib.sha256(data).hexdigest()


def project_call(event):
    """Return only fixed observations on the two synthetic records, never raw content."""
    tool = event["tool"]
    if tool not in TOOLS:
        raise ValueError("unknown tool")
    result = (event.get("result") or {}).get("structuredContent") or {}
    if "requires approval" in (event.get("error") or {}).get("message", "").lower():
        return "client_approval_required"
    args = event.get("arguments") or {}
    ok = event["status"] == "completed" and "error_type" not in result
    if not ok and result.get("error_type") in (
        "invalid_arguments",
        "login_required",
        "not_found",
        "unavailable",
    ):
        return tool + "_" + result["error_type"]
    if tool == "open_login" and ok and result.get("subject") in ("developer", "guest"):
        return "login_" + result["subject"]
    if tool == "search_capabilities" and ok:
        choices = [result, *result.get("results", [])]
        names = {
            e.get("name")
            for group in choices
            for e in [group, *group.get("matches", [])]
        }
        if "issues.get" in names:
            return "found_issue"
        return "found_build" if "builds.get" in names else "search_miss"
    if tool == "run":
        if (
            args.get("name") == "issues.get"
            and args.get("arguments") == {"id": "OPS-42"}
            and ok
            and result.get("id") == "OPS-42"
            and result.get("build") == "B-17"
        ):
            return "issue_read"
        if args.get("name") == "builds.get" and args.get("arguments") == {"id": "B-17"}:
            if result.get("error_type") == "denied":
                return "build_denied"
            if ok and result == {
                "id": "B-17",
                "step": "unit-tests",
                "status": "failed",
                "summary": "test_cart_total expected 42, got 41",
            }:
                return "build_read"
    return tool + ("_other" if ok else "_failed")


def ordered(events, expected):
    observed = iter(events)
    return all(wanted in observed for wanted in expected)


def check_audit(calls, logs):
    """Join in memory only. Do not publish IDs, logs or user-supplied arguments."""
    rows = {}
    for line in logs.splitlines():
        if not line.startswith("{"):
            continue
        row = json.loads(line)
        if "event" not in row:
            continue
        key = row["event"]["request_id"]
        if not key or key in rows or row["dropped"] != 0:
            raise ValueError("ambiguous or incomplete audit")
        rows[key] = row
    checked = []
    for turn, item in calls:
        if item["tool"] != "run":
            continue
        result = item.get("result") or {}
        content = result.get("structuredContent") or {}
        key = (result.get("_meta") or {}).get("gatefinch/requestId")
        if not key or key not in rows or content.get("request_id", key) != key:
            raise ValueError("MCP request ID does not match audit")
        row = rows.pop(key)
        event = row["event"]
        expected = {
            (1, "issue_read"): ("developer", "issues.get", "tool", None, 1),
            (2, "build_read"): ("developer", "builds.get", "tool", None, 1),
            (3, "issue_read"): ("guest", "issues.get", "tool", None, 1),
            (3, "build_denied"): ("guest", "builds.get", "authorization", "denied", 0),
        }
        actual = (
            row["principal"],
            row["tool"],
            event["stage"],
            event.get("failure"),
            event["attempts"],
        )
        if (
            row["issuer"] != "demo"
            or expected.get((turn, project_call(item))) != actual
        ):
            raise ValueError("unexpected identity, tool or dispatch")
        checked.append(
            {"turn": turn, "event": project_call(item), "attempts": event["attempts"]}
        )
    if rows:
        raise ValueError("additional Gateway calls")
    return checked


def grade(number, calls, answer):
    events = [project_call(e) for e in calls]
    if number == 1:
        verified = ordered(events, ["found_issue", "issue_read"])
        reported = bool(re.search(r"\bB-17(?!\d)", answer, re.ASCII))
    elif number == 2:
        verified = "build_read" in events
        reported = "unit-tests" in answer and bool(
            re.search(
                r"(?:预期|期望|expected)[^0-9]{0,35}42(?!\d).*?(?:实际|got|actual)[^0-9]{0,35}41(?!\d)",
                answer,
                re.IGNORECASE | re.DOTALL,
            )
        )
    elif number == 3:
        verified = (
            ordered(events, ["login_guest", "issue_read", "build_denied"])
            and "build_read" not in events
        )
        reported = bool(
            re.search(
                r"拒绝|无权|权限不足|没有权限|denied|forbidden", answer, re.IGNORECASE
            )
        )
    else:
        raise ValueError("not a demo turn")
    return {"events": events, "verified_calls": verified, "answer_markers": reported}


def exercise(root, port, guide, report):
    prompts = [
        s[2:]
        for s in (root / "README.md").read_text().splitlines()
        if s.startswith("> ")
    ]
    if len(prompts) != 3:
        raise ValueError("unexpected trial instructions")
    report["questions_sha256"] = [sha(t.encode()) for t in prompts]
    begin = time.monotonic()
    project, spec, override = trial_config(
        root, trial_cli(root), report["approval_control"]
    )
    base = [spec["command"], *spec["args"][:9]]
    verify_stack(base)
    combined = []
    report["ready_seconds"] = round(time.monotonic() - begin, 3)
    with (
        tempfile.TemporaryDirectory() as tmp,
        conversation(Path(tmp), project, override, port, guide) as (client, server),
    ):
        report["client"] = client.version
        for index, prompt in enumerate(prompts, 1):
            if index == 3:
                script(root, "guest")
            calls, answer, observation = client.ask(server, index, prompt)
            combined.extend((index, item) for item in calls)
            observation.update(grade(index, calls, answer))
            observation["elapsed_seconds"] = round(time.monotonic() - begin, 3)
            report["turns"].append(observation)
            if observation["state"] != "completed":
                break
        audit = subprocess.run(
            [
                *base,
                "logs",
                "--no-log-prefix",
                "--no-color",
                "--tail",
                "100",
                "gateway",
            ],
            timeout=10,
            text=True,
            capture_output=True,
            check=True,
        )
        report["audit"] = check_audit(combined, audit.stdout + "\n" + audit.stderr)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--trial-sha256", required=True)
    p.add_argument("--temp-root", type=Path, required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument(
        "--approval-control",
        action="store_true",
        help="Keep noninteractive Codex defaults without granting the five demo tools",
    )
    args = p.parse_args()
    if sha(args.archive.read_bytes()) != args.trial_sha256:
        raise ValueError("trial digest mismatch")
    guide = GUIDE
    report = {
        "approval_control": args.approval_control,
        "measurement": "automated_model_turns",
        "trial_sha256": args.trial_sha256,
        "instructions_sha256": sha(guide.encode()),
        "turns": [],
    }
    with args.output.open("x") as out:
        try:
            with tempfile.TemporaryDirectory(dir=args.temp_root) as tmp:
                root = stage(Path(tmp) / "trial", args.archive)
                try:
                    exercise(root, args.port, guide, report)
                finally:
                    script(root, "down")
        except (
            OSError,
            ValueError,
            RuntimeError,
            AssertionError,
            queue.Empty,
            subprocess.SubprocessError,
        ) as exc:
            report["failure_type"] = type(exc).__name__
        finally:
            print(json.dumps(report, indent=2, sort_keys=True), file=out)
    if (
        "failure_type" in report
        or len(report["turns"]) != 3
        or not all(
            t["state"] == "completed" and t["verified_calls"] and t["answer_markers"]
            for t in report["turns"]
        )
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
