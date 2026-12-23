"""Compare two captures of the same 20 read-only tasks. Retain every failure."""

import argparse
import json
from pathlib import Path

from codex_meter import rounds
from codex_paired_report import MODES, report
from codex_report import score, summarize
from codex_snapshot import GUIDE, digest
from eval_fixture import FRESH


def segment(records):
    stats = summarize(records)
    measurements = [rounds(r["samples"], r["usage"]) for r in records]
    complete = all(measurements)
    totals = {
        "tasks": len(records),
        "success": stats["success"],
        "strict": stats["strict"],
        "timeouts": stats["timeouts"],
        "mcp_calls": stats["calls"],
        "business_calls": stats["business_calls"],
        "searches": stats.get("searches", 0),
        "steps": stats["steps"],
        "first_business": stats["first_business"],
        "failed_tasks": [
            [r["trial"], r["task"]] for r in records if not score(r)[1]["success"]
        ],
        "model_rounds": sum(map(len, measurements)) if complete else None,
        "two_round_successes": sum(
            len(m) == 2 and score(r)[1]["success"]
            for m, r in zip(measurements, records, strict=True)
        )
        if complete
        else None,
        "sum_seconds": stats["sum_seconds"],
        "p50": stats["p50"],
        "p95": stats["p95"],
    }
    if records[0]["mode"] == "sidecar":
        totals["first_top5"] = stats["first_top5"]
        missed = [
            counts
            for row in records
            if (counts := score(row)[1])["first_top5"] < counts["steps"]
        ]
        totals["tasks_with_missed_step"] = len(missed)
        totals["success_with_missed_step"] = sum(c["success"] for c in missed)
    for key in ("input_tokens", "uncached_input", "output_tokens"):
        totals[key] = stats[key] if complete else None
    return totals


def partition(rows, mode):
    tasks = [r for r in rows if r["task"] and r["mode"] == mode]
    return {
        group: segment(
            [
                r
                for r in tasks
                if group == "all"
                or (FRESH[r["task"] - 1][0] == "multi") == (group == "linked")
            ]
        )
        for group in ("all", "single", "linked")
    }


def compare(previous, guided):
    before = report(previous, fresh=True)
    after = report(guided, fresh=True)
    if before["model"] != after["model"]:
        raise ValueError("different models")
    pinned = after.get("inputs", {})
    if pinned.get("instructions") != digest(GUIDE):
        raise ValueError("expected the bundled read-only instructions")
    if "inputs" in before and before["inputs"] != dict(pinned, instructions=None):
        raise ValueError("expected the same inputs without instructions")
    output = {
        "model": before["model"],
        "baseline_pinned": "inputs" in before,
        "groups": {},
    }
    for mode in MODES:
        old, new = partition(previous, mode), partition(guided, mode)
        groups = {}
        for group, prior in old.items():
            current = new[group]
            changes = {}
            for k in (
                "model_rounds",
                "input_tokens",
                "uncached_input",
                "output_tokens",
                "mcp_calls",
                "sum_seconds",
            ):
                changes[k] = (
                    round(100 * (current[k] / prior[k] - 1), 2)
                    if prior[k] and current[k] is not None
                    else None
                )
            groups[group] = {
                "previous": prior,
                "guided": current,
                "change_pct": changes,
            }
        output["groups"][mode] = groups
    return output


def load(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path)
    parser.add_argument("guided", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(load(args.previous), load(args.guided)), indent=2))
