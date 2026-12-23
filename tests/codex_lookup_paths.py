"""Separate pre-read candidate visibility from the unchanged first-search score."""

import argparse
import contextlib
import json
import re
import tempfile
from collections import Counter
from pathlib import Path

from codex_inline_audit import first_searches, replay
from codex_local import GUIDE
from codex_local_report import contribution, local_report
from codex_paired_report import report
from codex_read_study import visibility
from codex_report import score, summarize
from codex_snapshot import check_inputs, sha, snapshot
from eval_fixture import setup
from replay_search import ALIASES
from vocabulary_cases import VOCABULARY, aliases

EXPERIMENTS = Path(__file__).resolve().parents[1] / "docs/experiments"
PROPOSAL = EXPERIMENTS / "codex-paired-guide-rc14.txt"
ORDER = [*range(16, 21), *range(1, 16)]


def guide():
    text = GUIDE + "\n" + PROPOSAL.read_text()
    for _, prompt, path, key in VOCABULARY:
        if any(x in text for x in (prompt, key, *path.split())):
            raise ValueError("guide contains a test prompt, key or target")
    return text


def checked_pilot(rows, baseline):
    if [r["task"] for r in rows] != ORDER:
        raise ValueError("expected full 20-task pilot in recorded order")
    if check_inputs(rows) != dict(
        baseline["inputs"], instructions=sha(guide().encode())
    ):
        raise ValueError("mismatched pilot build or guide")
    for row in rows:
        if (
            row["mode"] != "sidecar"
            or row["trial"] != 1
            or row["suite"] != "vocabulary"
            or row["model"] != baseline["model"]
            or contribution(row) not in baseline["tool_definition_tokens"]["sidecar"]
        ):
            raise ValueError("unexpected pilot settings")
    return rows


def paths(rows):
    totals, stages, seen, states = Counter(), Counter(), Counter(), Counter()
    for row in rows:
        if not row["task"] or row["mode"] != "sidecar":
            continue
        _, stats = score(row)
        totals.update(stats)
        stages.update(first_searches(row))
        seen.update(visibility(row))
        states.update([row["state"]])
    if (
        totals["steps"] != stages.total()
        or totals["steps"]
        != seen["visible_before_attempt"]
        + seen["not_visible_before_attempt"]
        + seen["unattempted"]
        or totals["steps"]
        != totals["first_top5"]
        + totals["no_search"]
        + stages["empty"]
        + stages["other_candidates"]
        + stages["failed_search"]
    ):
        raise ValueError("inconsistent lookup accounting")
    return {
        "steps": totals["steps"],
        "tasks": totals["tasks"],
        "success": totals["success"],
        "strict": totals["strict"],
        "calls": totals["calls"],
        "searches": totals["searches"],
        "paired_searches": totals["paired_searches"],
        "first_top5": totals["first_top5"],
        "unassigned": totals["no_search"],
        "states": states,
        "first_lookup": stages,
        "visibility": {
            name: seen[name]
            for name in (
                "visible_before_attempt",
                "not_visible_before_attempt",
                "unattempted",
                "followup_visible_before_first_read",
                "early_followup_without_assigned_search",
            )
        },
    }


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def compare_builds(pilot, candidate, digest):
    if any([row["task"] for row in data] != ORDER for data in (pilot, candidate)):
        raise ValueError("expected complete alternate build trial")
    primary = check_inputs(pilot)
    if digest == primary["sidecar"] or check_inputs(candidate) != dict(
        primary, sidecar=digest
    ):
        raise ValueError("mismatched alternate build, catalog or instructions")
    costs = set()
    for i, (a, b) in enumerate(zip(pilot, candidate, strict=True)):
        if (
            not re.fullmatch("[0-9a-f]{64}", a.get("outside_sha256", ""))
            or a["outside_sha256"] != b.get("outside_sha256")
            or (a.get("order"), b.get("order")) != (1 + i % 2, 2 - i % 2)
        ):
            raise ValueError("missing or mismatched paired first inputs or order")
        if (
            any(a[k] != b[k] for k in ("mode", "model", "trial", "suite", "task"))
            or a["initial"]["without_bench"] != b["initial"]["without_bench"]
        ):
            raise ValueError("different settings or first inputs outside MCP")
        costs.add(contribution(b))
    if len(costs) != 1:
        raise ValueError("inconsistent tool definition costs")
    return {
        "sidecar_sha256": digest,
        "matched_outside_inputs": len(pilot),
        "usage": usage(candidate),
        "first_tool_tokens": costs.pop(),
        "cli_reconciled": sum(row["cli_reconciled"] is True for row in candidate),
        "results": paths(candidate),
    }


def usage(rows):
    metrics = summarize(rows)
    return {
        **{
            k: metrics[k]
            for k in (
                "input_tokens",
                "uncached_input",
                "output_tokens",
                "sum_seconds",
                "p50",
                "p95",
                "failures",
                "by_kind",
                "failed_calls",
            )
        },
        "model_rounds": sum(len(row["samples"]) for row in rows),
        "invalid_searches_by_task": Counter(
            row["task"]
            for row in rows
            for event in row["trace"]
            if event["tool"] == "search_capabilities"
            and event.get("error") == "invalid_arguments"
        ),
        "tasks_with_successful_pair": [
            row["task"]
            for row in rows
            if any(
                "pair" in event
                and event["status"] == "completed"
                and "error" not in event
                for event in row["trace"]
            )
        ],
    }


def study(local, hosted, pilot):
    baseline = local_report(local)
    official = report(hosted, vocabulary=True)
    for key in ("gateway", "sidecar", "catalog", "client", "vocabulary"):
        if baseline["inputs"][key] != official["inputs"][key]:
            raise ValueError("different catalog, program or client")
    first = [r for r in local if r["trial"] == 1]
    checked_pilot(pilot, baseline)
    return {
        "local": paths(local),
        "hosted": paths(hosted),
        "local_first_trial": paths(first),
        "sidecar_only_pilot": paths(pilot),
        "pilot_usage": usage(pilot),
        "pilot_first_tool_tokens": baseline["tool_definition_tokens"]["sidecar"],
        "pilot_instructions_sha256": pilot[0]["inputs"]["instructions"],
        "pilot_cli_reconciled": sum(r["cli_reconciled"] is True for r in pilot),
    }


def projected_failure(event):
    """Only query text fields survive recording. Do not assume a lossless replay."""
    terms = event.get("search")
    return (
        event["tool"] == "search_capabilities"
        and event["status"] == "failed"
        and event.get("error") == "invalid_arguments"
        and event.get("top5") == []
        and "pair" not in event
        and isinstance(terms, dict)
        and bool(terms)
        and terms.keys() <= {"resource", "action", "query", "source", "name"}
        and all(isinstance(v, str) and len(v) <= 128 for v in terms.values())
    )


def replay_checked(rows, gateway, sidecar):
    manifest = check_inputs(rows)
    with snapshot(gateway, sidecar) as binaries:
        for key in ("gateway", "sidecar"):
            if binaries.manifest[key] != manifest[key]:
                raise ValueError(f"mismatch in {key} for replay")
        if not any(projected_failure(e) for r in rows for e in r["trace"]):
            return replay(rows, binaries)
        partial = []
        ordinary = []
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            routes = setup(
                Path(tmp),
                stack,
                binaries.sidecar,
                action_aliases=aliases(ALIASES),
                gateway_binary=binaries.gateway,
            )
            for row in rows:
                events = []
                for i, event in enumerate(row["trace"], 1):
                    if not projected_failure(event):
                        events.append(event)
                        continue
                    reply = routes["sidecar"][0](
                        "search_capabilities", **event["search"]
                    )
                    partial.append(
                        {
                            "task": row["task"],
                            "event": i,
                            "recorded_error": event["error"],
                            "projection_error": reply.get("error_type"),
                            "projection_matches": len(reply.get("matches", [])),
                        }
                    )
                # Other unreplayed events must keep their original indices.
                if len(events) != len(row["trace"]) and any(
                    "error" in e for e in events
                ):
                    raise ValueError("ambiguous failure positions after projection")
                ordinary.append({**row, "trace": events})
        proof = replay(ordinary, binaries)
        return {**proof, "incomplete_argument_projections": partial}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pilot", type=Path)
    parser.add_argument("--variant", type=Path)
    parser.add_argument("--sidecar-sha256")
    parser.add_argument(
        "--replay", type=Path, nargs=3, metavar=("GATEWAY", "CONTROL", "CANDIDATE")
    )
    args = parser.parse_args()
    pilot = read(args.pilot)
    result = study(
        read(EXPERIMENTS / "codex-local-vocabulary-rc14.jsonl"),
        read(EXPERIMENTS / "codex-vocabulary-rc14.jsonl"),
        pilot,
    )
    if bool(args.variant) != bool(args.sidecar_sha256):
        parser.error("provide both --variant and --sidecar-sha256")
    if args.variant:
        candidate = read(args.variant)
        result["variant"] = compare_builds(pilot, candidate, args.sidecar_sha256)
    if args.replay:
        if not args.variant:
            parser.error("replay requires a paired variant")
        gateway, sidecar, alternate = args.replay
        result["replay"] = {
            "control": replay_checked(pilot, gateway, sidecar),
            "branches": replay_checked(candidate, gateway, alternate),
        }
    print(json.dumps(result, indent=2, sort_keys=True))
