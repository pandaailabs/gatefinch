"""Replay the vocabulary suite's first searches with the extra aliases removed."""

import argparse
import contextlib
import json
import tempfile
from pathlib import Path

from codex_fixture_replay import fingerprint
from codex_paired_report import report
from codex_snapshot import DEFAULT_GATEWAY, sha, snapshot
from eval_fixture import setup
from replay_search import ALIASES
from search_regression import rerun
from vocabulary_cases import ADDITIONS, aliases, verify_aliases


def results(rows, measured, control):
    """Validate the recorded ranking first. A missing search still counts as a miss."""
    rankings = [
        (row["trial"], row["task"], i, with_extra, without_extra)
        for row in rows
        if row["mode"] == "sidecar" and row["task"]
        for i, (with_extra, without_extra) in enumerate(
            rerun(measured, control, row), 1
        )
    ]
    return {
        "steps": len(rankings),
        "unsearched": sum(a is None for _, _, _, a, _ in rankings),
        "with_additions": sum(bool(a) for _, _, _, a, _ in rankings),
        "without_additions": sum(bool(b) for _, _, _, _, b in rankings),
        "gained_by_additions": sum(bool(a) and not b for _, _, _, a, b in rankings),
        "lost_by_additions": sum(bool(b) and not a for _, _, _, a, b in rankings),
        "rank_changes": [
            {
                "trial": t,
                "task": n,
                "step": i,
                "with_additions": a,
                "without_additions": b,
            }
            for t, n, i, a, b in sorted(rankings)
            if a != b
        ],
    }


def replay(path, gateway, sidecar):
    data = path.read_bytes()
    rows = [json.loads(line) for line in data.splitlines()]
    original = report(rows, vocabulary=True)
    inputs = original["inputs"]
    with (
        snapshot(gateway, sidecar) as binaries,
        tempfile.TemporaryDirectory() as tmp,
        contextlib.ExitStack() as stack,
    ):
        if any(binaries.manifest[k] != inputs[k] for k in ("gateway", "sidecar")):
            raise ValueError("different programs from the measured run")
        calls = []
        for label, terms in [("measured", aliases(ALIASES)), ("control", ALIASES)]:
            root = Path(tmp) / label
            root.mkdir()
            routes = setup(
                root,
                stack,
                binaries.sidecar,
                action_aliases=terms,
                gateway_binary=binaries.gateway,
            )
            tools = routes["direct"][1]
            inventory = {t["name"]: [t["description"], t["inputSchema"]] for t in tools}
            if fingerprint(inventory) != inputs["catalog"]:
                raise ValueError("catalog differs from measured run")
            if label == "measured":
                verify_aliases(tools, ALIASES)
            elif any(
                t["_meta"]["gatefinch/aliases"] != terms[t["name"].split(".")[1]]
                for t in tools
            ):
                raise ValueError("control alias mismatch")
            calls.append(routes["sidecar"][0])
        summary = results(rows, *calls)
    if (
        summary["steps"] != original["sidecar"]["steps"]
        or summary["with_additions"] != original["sidecar"]["first_top5"]
    ):
        raise ValueError("incorrect first-search replay")
    return {
        "measurement": "fixed_query_replay",
        "model_turns": 0,
        "business_calls": 0,
        "data_sha256": sha(data),
        "removed_from_control": ADDITIONS,
        **summary,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    parser.add_argument("--sidecar", type=Path, required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            replay(args.data, args.gateway, args.sidecar), indent=2, ensure_ascii=False
        )
    )
