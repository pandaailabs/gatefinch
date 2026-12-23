"""Compare three rc.10 workflows. Never recalculate first-search credit from later hits."""

import argparse
import json
from collections import Counter
from pathlib import Path

from codex_meter import rounds
from codex_paired_report import MODES, report
from codex_read_cost import compare, load, segment
from codex_report import score
from codex_snapshot import GUIDE, digest
from eval_fixture import SUITES


def visibility(row):
    """Describe what had been returned before each step, independent of search intent."""
    targets = SUITES[row["suite"]][row["task"] - 1][2].split()
    trace = row["trace"]
    result = Counter()
    returned, early, attempted = set(), set(), set()
    for index, event in enumerate(trace):
        if event["tool"] == "search_capabilities":
            if "error" in event or event["status"] != "completed":
                continue
            for item in event.get("pair", [event]):
                returned.update(item["top5"])
            continue
        if event["tool"] != "run":
            continue
        # Score only the prefix. The tool about to be called cannot change
        # which step we are counting, even if its result is incorrect.
        cursor = score(dict(row, trace=trace[:index]))[1]["completed_steps"]
        if cursor >= len(targets) or cursor in attempted:
            continue
        attempted.add(cursor)
        if cursor == 0:
            early = returned.copy()
        if targets[cursor] in returned:
            result["visible_before_attempt"] += 1
            if cursor and targets[cursor] in early:
                result["followup_visible_before_first_read"] += 1
        else:
            result["not_visible_before_attempt"] += 1
    result["unattempted"] += len(targets) - len(attempted)
    if result["followup_visible_before_first_read"] and score(row)[1]["no_search"]:
        # The first step had at least one search, so the unassigned position
        # in this two-step task is the follow-up. This does not infer intent.
        result["early_followup_without_assigned_search"] += 1
    return result


def workflow(rows, mode):
    jobs = [r for r in rows if r["task"] and r["mode"] == mode]
    stats = segment(jobs)
    samples = [rounds(r["samples"], r["usage"]) for r in jobs]
    if all(samples):
        initial = sum(item[0][0] for item in samples)
        later = sum(pair[0] for item in samples for pair in item[1:])
        if stats["input_tokens"] != initial + later:
            raise ValueError("inconsistent request totals")
        # One response can issue several calls. The trace doesn't identify
        # the specific response, so report a lower bound for each task.
        minimum = sum(
            max(0, len(measured) - len(row["trace"]))
            for measured, row in zip(samples, jobs, strict=True)
        )
        stats.update(
            first_inputs=initial,
            subsequent_inputs=later,
            min_rounds_without_recorded_mcp=minimum,
        )
    else:
        stats.update(
            first_inputs=None,
            subsequent_inputs=None,
            min_rounds_without_recorded_mcp=None,
        )
    if mode == "sidecar":
        seen = Counter()
        for row in jobs:
            seen.update(visibility(row))
        stats["candidate_visibility"] = {
            field: seen[field]
            for field in (
                "visible_before_attempt",
                "not_visible_before_attempt",
                "unattempted",
                "followup_visible_before_first_read",
                "early_followup_without_assigned_search",
            )
        }
    return stats


def study(original, combined, inspected):
    # Includes the complete default/combined matrices and the combined guide hash.
    compare(original, combined)
    before = report(combined, fresh=True)
    after = report(inspected, fresh=True)
    expected = dict(
        before["inputs"], instructions=digest(GUIDE.with_name("inspect.md"))
    )
    if after.get("inputs") != expected or after["model"] != before["model"]:
        raise ValueError("changed model, build, catalog or inspection guide")
    results = {}
    for label, rows in [
        ("default", original),
        ("combined", combined),
        ("inspected", inspected),
    ]:
        run = report(rows, fresh=True)
        results[label] = {
            "pinned": "inputs" in run,
            "criteria": run["criteria"],
            "discovery": run["discovery"]["sidecar"],
            **{mode: workflow(rows, mode) for mode in MODES},
        }
    return {"model": after["model"], "workflows": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for group in ("original", "combined", "inspected"):
        parser.add_argument(group, type=Path)
    args = parser.parse_args()
    result = study(load(args.original), load(args.combined), load(args.inspected))
    print(json.dumps(result, indent=2))
