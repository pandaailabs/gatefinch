"""Account for every expected lookup and replay local Codex read-only traces."""

import argparse
import contextlib
import json
import tempfile
from collections import Counter
from pathlib import Path

import vocabulary_cases as vocabulary
from codex_fixture_replay import fingerprint, run
from codex_local_report import local_report
from codex_report import score
from codex_snapshot import snapshot
from eval_fixture import SUITES, setup
from replay_search import ALIASES


def first_searches(row):
    """Use the scorer's step boundaries. Include paired searches and missing steps."""
    targets = SUITES[row["suite"]][row["task"] - 1][2].split()
    states = {}
    for i, event in enumerate(row["trace"]):
        if event["tool"] != "search_capabilities":
            continue
        step = score({**row, "trace": row["trace"][:i]})[1]["completed_steps"]
        for pos, field in enumerate(event.get("pair", [event]), step):
            if pos >= len(targets) or pos in states:
                continue
            if "error" in event or event["status"] != "completed":
                states[pos] = "failed_search"
            elif targets[pos] in field["top5"]:
                states[pos] = "hit"
            elif field["top5"]:
                states[pos] = "other_candidates"
            else:
                states[pos] = "empty"
    stats = score(row)[1]
    counts = Counter(states.values())
    for pos in range(len(targets)):
        if pos not in states:
            counts["not_reached" if pos > stats["completed_steps"] else "skipped"] += 1
    if (
        counts["hit"] != stats["first_top5"]
        or counts["skipped"] + counts["not_reached"] != stats["no_search"]
        or counts.total() != stats["steps"]
    ):
        raise ValueError("first searches differ from score")
    return counts


def check_denial(call, catalog, event):
    # Only a projected synthetic id survives recording. Do not dispatch any
    # actual catalog tool as part of this negative check.
    if (
        event["tool"] != "run"
        or event["status"] != "failed"
        or event.get("error") != "denied"
        or event["name"] in catalog
        or not event["name"]
        or not event["key"]
        or event["returned_id"] is not None
        or event["value"] is not None
        or event["related"] is not None
    ):
        raise ValueError("unexpected failed run")
    reply = call("run", name=event["name"], arguments={"id": event["key"]})
    if reply.get("error_type") != "denied":
        raise ValueError("unknown synthetic name was not denied")


def replay(rows, binaries):
    resources = vocabulary.resources_for(rows[0]["inputs"], ALIASES)
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        routes = setup(
            Path(tmp),
            stack,
            binaries.sidecar,
            action_aliases=vocabulary.aliases(ALIASES),
            gateway_binary=binaries.gateway,
            resources=resources,
        )
        tools = routes["direct"][1]
        vocabulary.verify_aliases(tools, ALIASES, resources)
        catalog = {t["name"]: [t["description"], t["inputSchema"]] for t in tools}
        if fingerprint(catalog) != rows[0]["inputs"]["catalog"]:
            raise ValueError("unexpected catalog")
        ordinary, denials = [], []
        for row in rows:
            events = []
            for i, event in enumerate(row["trace"], 1):
                if row["mode"] == "sidecar" and event.get("error") == "denied":
                    check_denial(routes["sidecar"][0], catalog, event)
                    denials.append([row["trial"], row["task"], i])
                else:
                    events.append(event)
            ordinary.append({**row, "trace": events})
    proof = run(ordinary, binaries.gateway, binaries.sidecar, allow_partial=True)
    checked = (
        proof["business_calls"]
        + proof["search_calls"]
        + proof.get("diagnostic_calls", 0)
        + len(denials)
        + len(proof.get("unreplayed_searches", []))
    )
    if checked != sum(len(r["trace"]) for r in rows):
        raise ValueError("unaccounted event")
    return {**proof, "projected_denials_trial_task_event": denials}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--gateway", type=Path)
    parser.add_argument("--sidecar", type=Path)
    args = parser.parse_args()
    if bool(args.gateway) != bool(args.sidecar):
        parser.error("supply both executables for optional replay")
    rows = [json.loads(line) for line in args.path.read_text().splitlines()]
    scored = local_report(rows)
    if not (scored.get("inline_guide") or scored.get("step_resources")):
        raise ValueError("expected local vocabulary tasks with inline instructions")
    totals, trials = Counter(), {}
    for row in rows:
        if row["mode"] == "sidecar" and row["task"]:
            counts = first_searches(row)
            totals.update(counts)
            trials.setdefault(row["trial"], Counter()).update(counts)
    result = {"first_searches": totals, "trials": trials, "inputs": scored["inputs"]}
    if args.gateway:
        with snapshot(args.gateway, args.sidecar) as binaries:
            for name in ("gateway", "sidecar"):
                if binaries.manifest[name] != scored["inputs"][name]:
                    raise ValueError(f"mismatched {name} executable")
            result["fixture"] = replay(rows, binaries)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
