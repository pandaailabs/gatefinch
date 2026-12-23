"""Post-hoc diagnostic only. Replay recorded first searches, never business calls."""

import argparse
import contextlib
import json
import tempfile
from pathlib import Path

from eval_fixture import SUITES, record, setup
from report import report

# The same action vocabulary is applied to every domain. No task IDs or special cases.
ALIASES = {
    "get": ["detail", "lookup", "详细信息"],
    "owner": ["maintainer", "maintains", "维护者"],
    "history": ["timeline", "历史记录"],
    "labels": ["tags", "标记"],
    "errors": ["failures", "失败"],
    "status": ["state", "运行状态"],
    "events": ["activity", "活动"],
    "metrics": ["measurements", "度量"],
    "notes": ["comments", "说明"],
    "links": ["references", "链接"],
}


def queries(row):
    _, _, names, key = SUITES[row.get("suite", "baseline")][row["task"] - 1]
    steps = names.split()
    i = 0
    first = [None] * len(steps)
    for entry in row["trace"]:
        if i == len(steps):
            break
        if entry["name"] == "search_capabilities" and first[i] is None:
            first[i] = entry["args"]
        if entry["name"] == "run" and entry["args"].get("name") == steps[i]:
            expected = record(steps[i], key)
            if entry["value"] == expected["value"] and entry["args"].get(
                "arguments"
            ) == {"id": key}:
                i += 1
                if i < len(steps):
                    key = expected["related"]["id"]
    yield from zip(steps, first, row["search_ranks"], strict=True)


def replay(sample, sidecar, aliases):
    output = []
    with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
        client, _ = setup(Path(temp), stack, sidecar, action_aliases=aliases)["sidecar"]
        for expected, args, _ in sample:
            if args is None:
                output.append(None)
                continue
            result = client("search_capabilities", **args)
            names = (
                [result["name"]]
                if result.get("name")
                else [t["name"] for t in result.get("matches", [])][:5]
            )
            output.append(names.index(expected) + 1 if expected in names else 0)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--sidecar", type=Path)
    args = parser.parse_args()
    report(args.path)
    rows = [json.loads(line) for line in args.path.read_text().splitlines()]
    sample = [item for row in rows if row["mode"] == "sidecar" for item in queries(row)]
    original = replay(sample, args.sidecar, None)
    changed = replay(sample, args.sidecar, ALIASES)
    observed = changed if rows[0].get("aliases") else original
    if observed != [rank for _, _, rank in sample]:
        raise ValueError(
            "recorded ranks could not be reproduced under the original configuration"
        )
    print(
        json.dumps(
            {
                "steps": len(sample),
                "original": sum(map(bool, original)),
                "with_aliases": sum(map(bool, changed)),
                "gained": sum(not a and bool(b) for a, b in zip(original, changed)),
                "lost": sum(bool(a) and not b for a, b in zip(original, changed)),
            },
            indent=2,
        )
    )
