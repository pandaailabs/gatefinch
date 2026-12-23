"""Compare two local Codex front ends and retain failed steps and capped sessions."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from codex_local_report import after_result
from codex_local_search import FAST_VERSION, GUIDE, MODEL, MODES
from codex_lookup_paths import EXPERIMENTS, read
from codex_meter import rounds
from codex_report import SEARCH, score, summarize
from codex_snapshot import check_inputs, sha
from eval_fixture import record
from vocabulary_cases import VOCABULARY


def first_steps(row):
    """Keep the original score. Extract query text for a separate retrieval test."""
    targets = VOCABULARY[row["task"] - 1][2].split()
    lookups = {}
    for i, event in enumerate(row["trace"]):
        if event["tool"] != SEARCH[row["mode"]]:
            continue
        cursor = score(dict(row, trace=row["trace"][:i]))[1]["completed_steps"]
        for pos, piece in enumerate(event.get("pair", [event]), cursor):
            if pos in lookups or pos >= len(targets):
                continue
            fields = piece["search"]
            text = fields.get("name") or " ".join(
                fields[k] for k in ("resource", "action", "query") if k in fields
            )
            if "error" in event or event["status"] != "completed":
                outcome = "failed"
            elif targets[pos] in piece["top5"]:
                outcome = "hit"
            else:
                outcome = "other" if piece["top5"] else "empty"
            lookups[pos] = (outcome, text)
    entries = [
        (name, *lookups.get(i, ("unassigned", ""))) for i, name in enumerate(targets)
    ]
    counted = Counter(entry[1] for entry in entries)
    stats = score(row)[1]
    if (
        counted["hit"] != stats["first_top5"]
        or counted["unassigned"] != stats["no_search"]
    ):
        raise ValueError("lookup attribution differs from scorer")
    return entries


def paired(rows):
    expected = [
        (n, k, m)
        for n in range(1, len(VOCABULARY) + 1)
        for k, m in enumerate(MODES if n % 2 else MODES[::-1], 1)
    ]
    if [(r["task"], r["order"], r["mode"]) for r in rows] != expected:
        raise ValueError("missing or reordered pairs")
    pins = check_inputs(rows)
    if pins["instructions"] != sha(GUIDE.encode()):
        raise ValueError("non-neutral instructions")
    for a, b in zip(rows[::2], rows[1::2], strict=True):
        if (
            not re.fullmatch("[0-9a-f]{64}", a["outside_sha256"])
            or a["outside_sha256"] != b["outside_sha256"]
            or a["initial"]["without_bench"] != b["initial"]["without_bench"]
        ):
            raise ValueError("different first input outside benchmark")
    costs = {m: set() for m in MODES}
    for row in rows:
        mode = row["mode"]
        first = row["initial"]
        exposed = first["with_bench"] - first["without_bench"]
        counted = rounds(row["samples"], row["usage"])
        if (
            row["trial"] != 1
            or row["model"] != MODEL
            or row["suite"] != "vocabulary"
            or row["fastmcp"] != FAST_VERSION
            or not counted
            or len(counted) > 9
            or row["state"] == "provider_error"
            or (row["state"] == "round_limit" and len(counted) != 9)
            or first["definitions"] != {"sidecar": 5, "fastmcp": 2}[mode]
            or counted[0][0] != first["with_bench"]
            or first["without_bench"] <= 0
            or exposed <= 0
            or first["open_input"] is not (True if mode == "sidecar" else None)
        ):
            raise ValueError("inconsistent client, settings or usage")
        costs[mode].add(exposed)
    if any(len(c) != 1 for c in costs.values()):
        raise ValueError("unstable exposure")
    return pins, {k: v.pop() for k, v in costs.items()}


def breakdown(rows):
    result = summarize(rows)
    outcomes = Counter()
    followup = Counter()
    stopped = Counter()
    after_tasks = []
    titles = Counter()
    for r in rows:
        for e in r["trace"]:
            if (
                e["tool"] not in ("run", "call_tool")
                or e["status"] != "completed"
                or "error" in e
            ):
                continue
            expected = record(e["name"], e["key"])
            if (
                expected["id"] != e["returned_id"]
                or expected["value"] != e["value"]
                or expected.get("related", {}).get("id") != e["related"]
            ):
                raise ValueError("recorded business response differs from fixture")
        first = first_steps(r)
        outcomes.update([outcome for _, outcome, _ in first])
        followup.update([outcome for _, outcome, _ in first[1:]])
        if all(outcome == "hit" for _, outcome, _ in first):
            titles["all_steps_hit"] += 1
            titles["also_succeeded"] += score(r)[1]["success"]
        extra = after_result(r)
        if extra is None:
            stopped["never_read_final"] += 1
        elif score(r)[1]["success"]:
            stopped["succeeded"] += 1
        else:
            after_tasks.append(r["task"])
            stopped["read_final_but_failed"] += 1
            stopped["later_calls_on_failed_tasks"] += extra
    return {
        **result,
        "model_rounds": sum(len(r["samples"]) for r in rows),
        "cli_reconciled": sum(r["cli_reconciled"] is True for r in rows),
        "states": Counter(r["state"] for r in rows),
        "first": outcomes,
        "followup": followup,
        "after_read": stopped,
        "failed_after_read_tasks": after_tasks,
        "first_and_success": titles,
    }


def report(rows):
    pins, costs = paired(rows)
    groups = {m: [r for r in rows if r["mode"] == m] for m in MODES}
    stats = {m: breakdown(group) for m, group in groups.items()}
    a, b = [set(stats[m]["failures"]) for m in MODES]
    return {
        "model": MODEL,
        "fastmcp_version": FAST_VERSION,
        "inputs": pins,
        "pairs": len(rows) // 2,
        "tool_tokens": costs,
        "both_failed": sorted(a & b),
        "both_succeeded": len(rows) // 2 - len(a | b),
        **stats,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--replay", nargs=2, metavar=("GATEWAY", "SIDECAR"), type=Path)
    args = parser.parse_args()
    rows = read(args.data)
    result = report(rows)
    if args.replay:
        import asyncio

        from codex_local_search_replay import replay

        result["replay"] = asyncio.run(replay(rows, EXPERIMENTS, *args.replay))
    print(json.dumps(result, indent=2, sort_keys=True))
