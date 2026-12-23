"""Replay exactly the recorded first searches on two builds, with identical aliases."""

import argparse
import json
from pathlib import Path

from replay_search import ALIASES, queries, replay
from report import report


def compare(path, control, candidate):
    report(path)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    aliases = ALIASES if rows[0].get("aliases") else None
    sample = [item for row in rows if row["mode"] == "sidecar" for item in queries(row)]
    before = replay(sample, control, aliases)
    if before != [rank for _, _, rank in sample]:
        raise ValueError("control did not reproduce every recorded first-search rank")
    after = replay(sample, candidate, aliases)
    counts = {"steps": len(sample), "unsearched": before.count(None)}
    counts.update(
        prior=sum(map(bool, before)),
        updated=sum(map(bool, after)),
        gained=sum(not a and bool(b) for a, b in zip(before, after, strict=True)),
        lost=sum(bool(a) and not b for a, b in zip(before, after, strict=True)),
    )
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--control", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.path, args.control, args.candidate), indent=2))
