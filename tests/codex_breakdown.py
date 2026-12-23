"""Analyze identical Codex tasks across transports after scoring, including failures."""

import itertools
import re
from collections import Counter, defaultdict

from codex_report import SEARCH, score
from eval_fixture import SUITES


def discovery_calls(trace, mode):
    """Count returned search lists separately from MCP calls and requests by name."""
    total = Counter()
    seen, schemas = set(), set()
    for event in trace:
        if event["tool"] != SEARCH.get(mode):
            continue
        total["search_calls"] += 1
        for lookup in event.get("pair", [event]):
            total["lookups"] += 1
            if event["status"] == "completed" and "error" not in event:
                total["no_candidates"] += not lookup["top5"]
            fields = lookup.get("search")
            if fields is None:
                continue
            key = tuple(sorted(fields.items()))
            total["repeated_fields"] += key in seen
            seen.add(key)
            if "name" in fields:
                total["name_requests"] += 1
                total["repeated_name"] += fields["name"] in schemas
                schemas.add(fields["name"])
    return total


def breakdown(data, measured, modes):
    grouped = defaultdict(Counter)
    lengths = defaultdict(list)
    discovery = {m: Counter() for m in modes if m in SEARCH}
    first = {}
    results = {}
    for k, row in sorted(data.items()):
        _, mode, task = k
        if not task:
            continue
        kind, counts = score(row)
        results[k] = counts
        if mode in SEARCH:
            discovery[mode].update(discovery_calls(row["trace"], mode))
        language = (
            "zh"
            if re.search(r"[\u4e00-\u9fff]", SUITES[row["suite"]][task - 1][1])
            else "en"
        )
        for tag in (kind, language):
            total = grouped[mode, tag]
            total.update(counts)
            total["tasks_with_pair"] += counts["paired_searches"] > 0
            if measured[k]:
                total["measured"] += 1
                total["model_rounds"] += len(measured[k])
                total["input_tokens"] += row["usage"]["input_tokens"]
            lengths[mode, tag].append(row["seconds"])
        first[k] = measured[k][0][0] if measured[k] else None
    by_mode = {}
    for mode in modes:
        groups = {}
        for (m, tag), total in grouped.items():
            if m != mode:
                continue
            groups[tag] = {
                key: total[key]
                for key in (
                    "tasks",
                    "steps",
                    "success",
                    "strict",
                    "calls",
                    "searches",
                    "business_calls",
                    "extra_business",
                    "paired_searches",
                    "tasks_with_pair",
                    "timeouts",
                )
            }
            if m in SEARCH:
                groups[tag]["first_top5"] = total["first_top5"]
            for key in ("model_rounds", "input_tokens"):
                groups[tag][key] = (
                    total[key] if total["measured"] == total["tasks"] else None
                )
            groups[tag]["sum_seconds"] = round(sum(lengths[m, tag]), 2)
        by_mode[mode] = groups

    pairs = {}
    for a, b in itertools.combinations(modes, 2):
        comparison = Counter()
        for k, stats in results.items():
            t, m, n = k
            if m != a:
                continue
            other = t, b, n
            comparison["tasks"] += 1
            if first[k] is not None and first[other] is not None:
                comparison["metered"] += 1
                comparison["equal_first_input"] += first[k] == first[other]
            if stats["success"] and results[other]["success"]:
                comparison["both_succeeded"] += 1
                for key, field in (("seconds", "faster"), ("calls", "fewer_calls")):
                    x, y = (
                        (data[k][key], data[other][key])
                        if key == "seconds"
                        else (stats[key], results[other][key])
                    )
                    comparison[a + "_" + field] += x < y
                    comparison[b + "_" + field] += y < x
                    comparison[field + "_ties"] += x == y
        pairs[f"{a}_vs_{b}"] = comparison
    return {"groups": by_mode, "matched": pairs, "discovery": discovery}
