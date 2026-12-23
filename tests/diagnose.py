"""Diagnose validated synthetic trials. No request content or IDs in the report."""

import argparse
import json
from collections import Counter
from pathlib import Path

from report import DISCOVERY, report


def diagnose(rows):
    stats = Counter()
    for row in rows:
        stats["tasks"] += 1
        # Task boundaries are explicit in this fixture. Never use timestamps or
        # matching actors to group unrelated calls.
        values, seen = set(), set()
        if row["mode"] == "sidecar":
            for rank in row["search_ranks"]:
                if rank is None:
                    stats["no_search"] += 1
                elif rank == 0:
                    stats["not_in_first_five"] += 1
                else:
                    stats["first_five"] += 1
        if not row["ok"]:
            reason = (
                "failed_after_lookup"
                if row["completed_steps"] == row["steps"]
                else "incomplete_lookup"
            )
            stats[reason] += 1
        for event in row["trace"]:
            if event["code"] == "unknown_tool":
                stats["unknown_tool"] += 1
                continue
            name, args = event["name"], event["args"]
            if name in DISCOVERY:
                stats["directory_calls"] += 1
                if name == "search_capabilities" and isinstance(args, dict):
                    stats["searches"] += 1
                    if "resource" in args and "action" in args:
                        stats["resource_action_searches"] += 1
                continue
            if name == "run" and isinstance(args, dict):
                name, args = args.get("name"), args.get("arguments")
            stats["business_attempts"] += 1
            fingerprint = json.dumps([name, args], sort_keys=True)
            if fingerprint in seen:
                stats["identical_repeats"] += 1
            seen.add(fingerprint)
            key = args.get("id") if isinstance(args, dict) else None
            # This corpus distinguishes value from related.id on every step.
            if isinstance(key, str) and key in values:
                stats["prior_value_as_id"] += 1
            if event["code"] == "ok" and isinstance(event["value"], str):
                values.add(event["value"])
    return stats


def summarize(path):
    result = report(path)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    return {
        "suite": result["suite"],
        **{
            mode: diagnose(row for row in rows if row["mode"] == mode)
            for mode in ("direct", "sidecar")
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", type=Path)
    print(json.dumps(summarize(parser.parse_args().trials), indent=2, sort_keys=True))
