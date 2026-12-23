"""Summarize all attempts, including failures. Never silently drop a trial."""

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

from eval_fixture import SUITES, record

FINAL_REASONS = {"ok", "missing_lookup", "wrong_answer", "round_limit"}
DISCOVERY = {"search_capabilities", "doctor", "status", "open_login"}


def validate(row):
    kind, _, names, key = SUITES[row.get("suite", "baseline")][row["task"] - 1]
    expected = names.split()
    if (
        row["kind"] != kind
        or row["steps"] != len(expected)
        or len(row["search_ranks"]) != len(expected)
    ):
        raise ValueError("unexpected task shape")
    if any(v is not None and v not in range(6) for v in row["search_ranks"]):
        raise ValueError("invalid search rank")
    if len(row["trace"]) != len(row["calls"]) and row["reason"] in FINAL_REASONS:
        raise ValueError("incomplete trace")
    step, value = 0, None
    ranks = [None] * len(expected)
    for action, event in zip(row["calls"], row["trace"]):
        name = event["name"]
        args = event["args"]
        if "suite" in row:
            first = (
                row["mode"] == "sidecar"
                and name == "search_capabilities"
                and step < len(expected)
                and ranks[step] is None
            )
            if first:
                hits = event.get("top5")
                if (
                    not isinstance(hits, list)
                    or len(hits) > 5
                    or not all(isinstance(hit, str) for hit in hits)
                    or len(set(hits)) != len(hits)
                    or (event["code"] != "ok" and hits)
                ):
                    raise ValueError("invalid first search evidence")
                ranks[step] = (
                    hits.index(expected[step]) + 1 if expected[step] in hits else 0
                )
            elif "top5" in event:
                raise ValueError("unexpected search evidence")
        if row["mode"] == "sidecar" and name == "run":
            name = args.get("name", "")
            args = args.get("arguments")
        if name != action:
            raise ValueError("inconsistent tool name")
        if step == len(expected) or action != expected[step] or event["code"] != "ok":
            continue
        correct = record(action, key)
        if args != {"id": key} or event["value"] != correct["value"]:
            continue
        step += 1
        value = correct["value"]
        if step < len(expected):
            key = correct["related"]["id"]
    if "suite" in row and ranks != row["search_ranks"]:
        raise ValueError("rank does not match the first returned names")
    if step != row["completed_steps"]:
        raise ValueError("incorrect lookup sequence")
    if row["reason"] in FINAL_REASONS:
        success = step == len(expected) and value in row.get("answer", "")
        if success != row["ok"] or success != (row["reason"] == "ok"):
            raise ValueError("wrong business outcome")
    elif row["ok"]:
        raise ValueError("unexpected success on error")


def detail(rows):
    tools = {}
    groups = {}
    for row in rows:
        for name, event in zip(row["calls"], row["trace"]):
            code = event["code"]
            if code == "unknown_tool":
                group = "unknown"
            elif event["name"] in DISCOVERY:
                group = "discovery"
            else:
                group = "business"
            groups.setdefault(group, Counter())[code] += 1
            tools.setdefault(name, Counter())[code] += 1
    # This corpus has exactly one end user. Do not extrapolate service accounts.
    return {"identity": "demo/developer", "requests": groups, "by_tool": tools}


def summary(rows):
    ranks = [v for r in rows for v in r["search_ranks"]]
    for row in rows:
        for name in ("tool_tokens", "input", "output", "rounds"):
            n = row[name]
            if type(n) is not int or n < 0 or (name == "tool_tokens" and n == 0):
                raise ValueError("invalid model usage")
        if row["reason"] in FINAL_REASONS and (
            type(row["first_input"]) is not int
            or not row["tool_tokens"] <= row["first_input"] <= row["input"]
            or not 1 <= row["rounds"] <= 9
        ):
            raise ValueError("inconsistent model usage")
    if len({r["tool_tokens"] for r in rows}) != 1:
        raise ValueError("tool definitions changed during the experiment")
    return {
        "tasks": len(rows),
        "success": sum(r["ok"] for r in rows),
        "strict_value_only": sum(
            r["ok"] and r.get("exact_format", False) for r in rows
        ),
        "tool_tokens": rows[0]["tool_tokens"],
        "input": sum(r["input"] for r in rows),
        "output": sum(r["output"] for r in rows),
        "timeouts": sum(r["reason"] == "TimeoutError" for r in rows),
        "business_by_kind": {
            kind: [
                sum(r["ok"] for r in rows if r["kind"] == kind),
                sum(r["kind"] == kind for r in rows),
            ]
            for kind in sorted({r["kind"] for r in rows})
        },
        "rounds": sum(r["rounds"] for r in rows),
        "calls": sum(len(r["calls"]) for r in rows),
        "seconds": round(sum(r["seconds"] for r in rows), 2),
        "median_seconds": round(statistics.median(r["seconds"] for r in rows), 2),
        "p95_seconds": round(
            statistics.quantiles(
                [r["seconds"] for r in rows], n=20, method="inclusive"
            )[18],
            2,
        ),
        "steps": len(ranks),
        "correct_lookups": sum(r["completed_steps"] for r in rows),
        "first_top5": sum(x is not None and 1 <= x <= 5 for x in ranks),
        "no_search": ranks.count(None),
        "outcomes": dict(Counter(r["reason"] for r in rows)),
        "per_trial": [sum(r["ok"] for r in rows if r["trial"] == i) for i in (1, 2, 3)],
    }


def criteria(direct, sidecar, complete_usage):
    # Use integer counts, never rounded percentages. A missing first search
    # remains in the denominator, even after an earlier failed lookup.
    return {
        "tool_tokens_reduced_at_least_80_pct": sidecar["tool_tokens"] * 5
        <= direct["tool_tokens"],
        "first_top5_at_least_90_pct": sidecar["first_top5"] * 10
        >= 9 * sidecar["steps"],
        "success_within_5_pp": (direct["success"] - sidecar["success"]) * 20
        <= direct["tasks"],
        "complete_usage": complete_usage,
    }


def report(path, details=False):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if len({"suite" in r for r in rows}) != 1:
        raise ValueError("mixed trace formats")
    suites = {r.get("suite", "baseline") for r in rows}
    if len(suites) != 1 or not suites.issubset(SUITES):
        raise ValueError("mixed or unknown suites")
    suite = next(iter(suites))
    expected = {
        (mode, i, t)
        for mode in ["direct", "sidecar"]
        for i in range(1, 4)
        for t in range(1, len(SUITES[suite]) + 1)
    }
    if (
        len(rows) != len(expected)
        or {(r["mode"], r["trial"], r["task"]) for r in rows} != expected
    ):
        raise ValueError("incomplete or duplicate trials")
    if len({r.get("aliases", False) for r in rows}) != 1:
        raise ValueError("mixed catalogs")
    for row in rows:
        validate(row)
    modes = {
        mode: [r for r in rows if r["mode"] == mode] for mode in ("direct", "sidecar")
    }
    d, s = (summary(modes[m]) for m in ("direct", "sidecar"))
    if details:
        d.update(detail(modes["direct"]))
        s.update(detail(modes["sidecar"]))
    complete = all(r["first_input"] and r["reason"] in FINAL_REASONS for r in rows)
    if complete:
        sizes = {
            (r["mode"], r["trial"], r["task"]): r["first_input"] - r["tool_tokens"]
            for r in rows
        }
        if any(sizes["direct", i, t] != sizes["sidecar", i, t] for _, i, t in expected):
            raise ValueError("prompt length mismatch between arms")
    return {
        "suite": suite,
        "criteria": criteria(d, s, complete),
        "direct": d,
        "sidecar": s,
        "tool_reduction_pct": round((1 - s["tool_tokens"] / d["tool_tokens"]) * 100, 2),
        "input_reduction_pct": round((1 - s["input"] / d["input"]) * 100, 2)
        if complete
        else None,
        "first_top5_pct": round(100 * s["first_top5"] / s["steps"], 2),
        "success_delta_pp": round((s["success"] - d["success"]) * 100 / s["tasks"], 2),
        "complete_usage": complete,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("trials", type=Path)
    parser.add_argument("--details", action="store_true")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit unsuccessfully on missing usage or failed model comparison thresholds",
    )
    args = parser.parse_args()
    result = report(args.trials, args.details)
    print(json.dumps(result, indent=2))
    if args.check and not all(result["criteria"].values()):
        raise SystemExit(1)
