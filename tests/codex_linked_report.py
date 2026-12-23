"""Recompute the matched two-step Sidecar comparison without running Codex."""

import argparse
import json
from pathlib import Path

from codex_meter import rounds
from codex_report import summarize
from eval_fixture import LINKED


def report(rows):
    versions = sorted({r["build"] for r in rows})
    if len(versions) != 2 or len({r["model"] for r in rows}) != 1:
        raise ValueError("expected one model and two distinct builds")
    if any(
        r["mode"] != "sidecar"
        or r["suite"] != "linked"
        or "prelogin" in r
        or type(r["task"]) is not int
        or type(r["trial"]) is not int
        for r in rows
    ):
        raise ValueError("incompatible study")
    keys = {(t, n) for t in (1, 2, 3) for n in range(1, len(LINKED) + 1)}
    result = {"model": rows[0]["model"], "versions": {}}
    seconds = {}
    for v in versions:
        group = [r for r in rows if r["build"] == v]
        pairs = {(r["trial"], r["task"]): r for r in group}
        if len(group) != len(keys) or pairs.keys() != keys:
            raise ValueError("duplicate or missing trials")
        stats = summarize(group)
        stats.pop("failures")
        stats["trials"] = []
        for trial in (1, 2, 3):
            subset = [r for r in group if r["trial"] == trial]
            tally = summarize(subset)
            stats["trials"].append(
                {k: tally[k] for k in ("success", "first_top5", "calls", "failures")}
            )
        measured = {key: rounds(r["samples"], r["usage"]) for key, r in pairs.items()}
        stats["unreconciled"] = [list(k) for k in sorted(keys) if not measured[k]]
        stats["model_rounds"] = (
            None if stats["unreconciled"] else sum(map(len, measured.values()))
        )
        stats["tasks_using_pair"] = sum(
            any("pair" in e for e in r["trace"]) for r in group
        )
        result["versions"][v] = stats
        seconds[v] = {k: r["seconds"] for k, r in pairs.items()}
    for v, other in (versions, versions[::-1]):
        result["versions"][v]["faster"] = sum(
            seconds[v][k] < seconds[other][k] for k in keys
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            report([json.loads(line) for line in args.path.read_text().splitlines()]),
            indent=2,
        )
    )
