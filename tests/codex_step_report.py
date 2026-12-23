"""Check the alternating guide pairs and separate first-search gains from final answers."""

import argparse
import json
import re
from pathlib import Path

from codex_local_report import contribution
from codex_local_search_report import breakdown, first_steps
from codex_lookup_paths import paths, read, replay_checked
from codex_report import score
from codex_snapshot import check_inputs, sha
from codex_step_guide import ARMS, MODEL, ORDER, guides


def paired(rows):
    expected = [
        (task, label, order)
        for i, task in enumerate(ORDER)
        for order, label in enumerate(ARMS if i % 2 == 0 else ARMS[::-1], 1)
    ]
    if [(r["task"], r["arm"], r["order"]) for r in rows] != expected:
        raise ValueError("expected all 20 alternating pairs")
    groups = {arm: [r for r in rows if r["arm"] == arm] for arm in ARMS}
    inputs = check_inputs(groups["inline"])
    costs = set()
    for arm, text in guides().items():
        if check_inputs(groups[arm]) != dict(inputs, instructions=sha(text.encode())):
            raise ValueError("guide, client, catalog or binary mismatch")
    unique = set()
    for a, b in zip(rows[::2], rows[1::2], strict=True):
        digest = a["masked_input_sha256"]
        if (
            not re.fullmatch("[a-f0-9]{64}", digest)
            or b["masked_input_sha256"] != digest
            or digest in unique
        ):
            raise ValueError("first model input differs beyond guide or was reused")
        unique.add(digest)
        for r in (a, b):
            if (
                r["mode"] != "sidecar"
                or r["suite"] != "vocabulary"
                or r["model"] != MODEL
                or r["trial"] != 1
                or r["state"] == "provider_error"
            ):
                raise ValueError("invalid local guide run")
            costs.add(contribution(r))
    if len(costs) != 1:
        raise ValueError("unstable tool definition cost")
    return groups, costs.pop()


def outcomes(group):
    results = breakdown(group)
    visibility = paths(group)["visibility"]
    outcomes = {}
    for r in group:
        stats = score(r)[1]
        outcomes[r["task"]] = {
            "success": bool(stats["success"]),
            "searches": [state for _, state, _ in first_steps(r)],
        }
    return {
        "inputs": check_inputs(group),
        "metrics": results,
        "visibility": visibility,
        "by_task": outcomes,
    }


def report(rows, replay=None):
    groups, cost = paired(rows)
    before, after = (outcomes(groups[arm]) for arm in ARMS)
    diff = {
        "gained_answers": [],
        "lost_answers": [],
        "gained_steps": [],
        "lost_steps": [],
    }
    for task in sorted(ORDER):
        a, b = (result["by_task"][task] for result in (before, after))
        if a["success"] != b["success"]:
            diff["gained_answers" if b["success"] else "lost_answers"].append(task)
        for pos, (x, y) in enumerate(zip(a["searches"], b["searches"], strict=True), 1):
            if (x == "hit") != (y == "hit"):
                diff["gained_steps" if y == "hit" else "lost_steps"].append([task, pos])
    data = {
        "model": MODEL,
        "paired_first_inputs_excluding_guide": len(ORDER),
        "tool_tokens": cost,
        "inline": before,
        "step": after,
        "change": diff,
    }
    if replay:
        data["replay"] = {
            arm: replay_checked(group, *replay) for arm, group in groups.items()
        }
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", type=Path)
    parser.add_argument("--replay", nargs=2, type=Path, metavar=("GATEWAY", "SIDECAR"))
    args = parser.parse_args()
    print(json.dumps(report(read(args.records), args.replay), indent=2))
