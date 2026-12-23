"""Compare two local Sidecar binaries on recorded searches. No business or model calls."""

import argparse
import contextlib
import json
import subprocess
import tempfile
from pathlib import Path

from codex_paired_report import report
from codex_report import score
from eval_fixture import SUITES, setup
from replay_search import ALIASES


def steps(row):
    targets = SUITES[row["suite"]][row["task"] - 1][2].split()
    lookups = [None] * len(targets)
    for pos, event in enumerate(row["trace"]):
        if event["tool"] != "search_capabilities":
            continue
        cursor = score(dict(row, trace=row["trace"][:pos]))[1]["completed_steps"]
        for offset, field in enumerate(event.get("pair", [event])):
            index = cursor + offset
            if index < len(targets) and lookups[index] is None:
                if event["status"] != "completed" or "error" in event:
                    raise ValueError(
                        "a failed lookup cannot be reproduced by text alone"
                    )
                lookups[index] = field
    return list(zip(targets, lookups, strict=True))


def rerun(old, new, row):
    for target, item in steps(row):
        if item is None:
            yield None, None
            continue
        ranks = []
        for call in (old, new):
            reply = call("search_capabilities", **item["search"])
            if "error_type" in reply:
                raise ValueError("search unavailable")
            names = (
                [reply["name"]]
                if "name" in reply
                else [tool["name"] for tool in reply["matches"]][:5]
            )
            if not ranks and names != item["top5"]:
                raise ValueError("control must reproduce all recorded top-five names")
            ranks.append(names.index(target) + 1 if target in names else 0)
        yield tuple(ranks)


def compare(paths, control, candidate):
    results = {}
    for mode, binary in [("control", control), ("candidate", candidate)]:
        results[mode] = subprocess.check_output(
            [binary, "--version"], text=True
        ).strip()
    if results["control"] == results["candidate"]:
        raise ValueError("distinct versions required")
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        clients = []
        for i, binary in enumerate((control, candidate)):
            root = Path(tmp) / str(i)
            root.mkdir()
            clients.append(
                setup(root, stack, binary, action_aliases=ALIASES)["sidecar"][0]
            )
        for path in paths:
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            suite = rows[0]["suite"]
            if suite in results:
                raise ValueError("duplicate suite")
            reference = report(
                rows, three_way=suite == "three_way", fresh=suite == "fresh"
            )
            pairs = [
                item
                for row in rows
                if row["mode"] == "sidecar" and row["task"]
                for item in rerun(*clients, row)
            ]
            prior = sum(bool(a) for a, b in pairs)
            if prior != reference["sidecar"]["first_top5"]:
                raise ValueError("unmatched control score")
            results[suite] = {
                "steps": len(pairs),
                "unsearched": pairs.count((None, None)),
                "prior": prior,
                "updated": sum(bool(b) for a, b in pairs),
                "gained": sum(not a and bool(b) for a, b in pairs),
                "lost": sum(bool(a) and not b for a, b in pairs),
                "rank_drops": sum(bool(a) and (not b or b > a) for a, b in pairs),
                "first_before": sum(a == 1 for a, b in pairs),
                "first_after": sum(b == 1 for a, b in pairs),
            }
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("data", nargs="+", type=Path)
    p.add_argument("--control", type=Path, required=True)
    p.add_argument("--candidate", type=Path, required=True)
    args = p.parse_args()
    print(
        json.dumps(
            compare(
                args.data,
                args.control.resolve(strict=True),
                args.candidate.resolve(strict=True),
            ),
            indent=2,
        )
    )
