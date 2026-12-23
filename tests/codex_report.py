"""Recompute Codex outcomes from the public synthetic lookup contract."""

import argparse
import json
import math
import statistics
from collections import Counter
from pathlib import Path

from codex_trial import MODES
from eval_fixture import SUITES, VALIDATION, record

SEARCH = {"sidecar": "search_capabilities", "fastmcp": "search_tools"}
RUN = {"sidecar": "run", "fastmcp": "call_tool"}
LOCAL = {"open_login", "status", "doctor"}


def score(row):
    kind, _, target, key = SUITES[row.get("suite", "validation")][row["task"] - 1]
    mode = row["mode"]
    names = target.split()
    step = 0
    first, authorized, first_call = {}, {}, {}
    value = None
    stats = Counter(tasks=1, steps=len(names), calls=len(row["trace"]))
    for event in row["trace"]:
        tool = event["tool"]
        failed = event["status"] != "completed" or "error" in event
        stats["failed_calls"] += failed
        if tool in LOCAL and mode == "sidecar":
            stats["session_calls"] += 1
            continue
        if tool == SEARCH.get(mode):
            stats["searches"] += 1
            if event.get("error") == "login_required":
                stats["unauthenticated_searches"] += 1
            if "pair" in event:
                if mode != "sidecar" or len(event["pair"]) != 2 or "top5" in event:
                    raise ValueError("invalid paired search")
                stats["paired_searches"] += 1
            for offset, lookup in enumerate(event.get("pair", [event])):
                hits = lookup["top5"]
                if (
                    not isinstance(hits, list)
                    or len(set(hits)) != len(hits)
                    or len(hits) > 5
                ):
                    raise ValueError("invalid search evidence")
                pos = step + offset
                if pos < len(names):
                    hit = not failed and names[pos] in hits
                    first.setdefault(pos, hit)
                    if event.get("error") != "login_required":
                        authorized.setdefault(pos, hit)
            continue
        stats["business_calls"] += 1
        if tool != RUN.get(mode, event["name"]):
            raise ValueError("tool does not belong to this route")
        if step == len(names):
            continue
        expected = record(names[step], key)
        correct = (
            not failed
            and event["name"] == names[step]
            and event["key"] == event["returned_id"] == key
            and event["value"] == expected["value"]
        )
        if step + 1 < len(names):
            correct = correct and event["related"] == expected["related"]["id"]
        first_call.setdefault(step, correct)
        if correct:
            step += 1
            value = expected["value"]
            if step < len(names):
                key = expected["related"]["id"]
    success = (
        row["state"] == "completed"
        and not row["other_tool"]
        and step == len(names)
        and value in row["values"]
    )
    stats["success"] = int(success)
    stats["strict"] = int(success and row["value_only"] and row["values"] == [value])
    stats["first_business"] = sum(first_call.values())
    stats["completed_steps"] = step
    stats["extra_business"] = stats["business_calls"] - step
    stats["timeouts"] = int(row["state"] == "timeout")
    if mode in SEARCH:
        stats["first_top5"] = sum(first.values())
        stats["first_top5_after_login"] = sum(authorized.values())
        stats["no_search"] = len(names) - len(first)
    return kind, stats


def summarize(rows):
    totals, kinds = Counter(), {}
    seconds, failures = [], []
    for row in rows:
        kind, stats = score(row)
        totals.update(stats)
        if not stats["success"]:
            failures.append(row["task"])
        group = kinds.setdefault(kind, [0, 0])
        group[0] += stats["success"]
        group[1] += 1
        seconds.append(row["seconds"])
        if not math.isfinite(seconds[-1]) or seconds[-1] < 0:
            raise ValueError("invalid latency")
        usage = row["usage"]
        if usage is None:
            totals["missing_usage"] += 1
            continue
        for key in ("input_tokens", "cached_input_tokens", "output_tokens"):
            if type(usage[key]) is not int or usage[key] < 0:
                raise ValueError("invalid token count")
            totals[key] += usage[key]
        if usage["cached_input_tokens"] > usage["input_tokens"]:
            raise ValueError("inconsistent token counts")
        totals["uncached_input"] += usage["input_tokens"] - usage["cached_input_tokens"]
    return {
        **totals,
        "failures": sorted(failures),
        "by_kind": kinds,
        "sum_seconds": round(sum(seconds), 2),
        "p50": round(statistics.median(seconds), 2),
        "p95": round(statistics.quantiles(seconds, n=20, method="inclusive")[18], 2),
    }


def report(path, prelogin=None):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    want = {(mode, task) for mode in MODES for task in range(1, len(VALIDATION) + 1)}
    if len(rows) != len(want) or {(r["mode"], r["task"]) for r in rows} != want:
        raise ValueError("incomplete or duplicate comparisons")
    if {r["suite"] for r in rows} != {"validation"} or len(
        {r["model"] for r in rows}
    ) != 1:
        raise ValueError("mixed model or tasks")
    if any("prelogin" in r for r in rows):
        raise ValueError("unexpected prelogin")
    result = {mode: summarize([r for r in rows if r["mode"] == mode]) for mode in MODES}
    if prelogin:
        warm = [json.loads(line) for line in prelogin.read_text().splitlines()]
        if len(warm) != len(VALIDATION) or {r["task"] for r in warm} != set(
            range(1, len(VALIDATION) + 1)
        ):
            raise ValueError("incomplete or duplicate prelogin")
        if any(
            r["mode"] != "sidecar"
            or r.get("prelogin") is not True
            or r["model"] != rows[0]["model"]
            or r["suite"] != "validation"
            for r in warm
        ):
            raise ValueError("incompatible prelogin")
        result["sidecar_prelogin"] = summarize(warm)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--prelogin", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.path, args.prelogin), indent=2))
