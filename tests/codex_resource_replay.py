"""Replay archived first searches after changing resource terms on read-only fixtures."""

import argparse
import contextlib
import copy
import json
import tempfile
from pathlib import Path

from alias_reload import change, names
from codex_local_report import local_report
from codex_lookup_paths import EXPERIMENTS, read
from codex_paired_report import report
from codex_snapshot import DEFAULT_GATEWAY, snapshot
from eval_fixture import OPS, setup
from replay_search import ALIASES
from search_regression import steps
from vocabulary_cases import RESOURCES, aliases, fingerprint, verify_aliases

COLLISION = RESOURCES | {"issues": "ticket"}


def config(original, words):
    """Apply each noun to all actions of that fixture, independent of target tasks."""
    data = copy.deepcopy(original)
    for source, word in words.items():
        spec = data["sources"][source]
        if set(spec["backend"]["tools"]) != set(OPS) or spec["aliases"] != aliases(
            ALIASES
        ):
            raise ValueError("unexpected read-only fixture")
        for action in OPS:
            spec["aliases"][action].append(word)
    return data


def samples(inputs):
    groups = {}
    for key, suffix in (("local", "local-"), ("hosted", "")):
        rows = read(EXPERIMENTS / f"codex-{suffix}vocabulary-rc14.jsonl")
        stats = local_report(rows) if suffix else report(rows, vocabulary=True)
        if any(
            inputs[k] != v for k, v in stats["inputs"].items() if k != "instructions"
        ):
            raise ValueError("mismatched experiment inputs")
        group = [
            ((r["trial"], r["task"], pos), target, lookup)
            for r in rows
            if r["mode"] == "sidecar" and r["task"]
            for pos, (target, lookup) in enumerate(steps(r), 1)
        ]
        hits = sum(item is not None and name in item["top5"] for _, name, item in group)
        if len(group) != 75 or hits != stats["sidecar"]["first_top5"]:
            raise ValueError("incorrect baseline attribution")
        groups[key] = group
    return groups


def collect(call, group, *, original=False):
    results = {}
    for slot, target, item in group:
        if item is None:
            continue
        matches = names(call, **item["search"])
        if original and matches != item["top5"]:
            raise ValueError("first five differ from recorded results")
        results[slot] = (target, matches)
    return results


def differences(before, after):
    if before.keys() != after.keys():
        raise ValueError("lost replay input")
    count = {"queries": len(before), "top1": 0, "top5": 0, "unique_target": 0}
    moves = {
        "gained_first": [],
        "gained_top5": [],
        "lower_or_lost": [],
        "lost_unique": [],
    }
    for slot, (name, hits) in after.items():
        target, prev = before[slot]
        if name != target:
            raise ValueError("different search target")
        count["top1"] += hits[:1] == [name]
        count["top5"] += name in hits
        count["unique_target"] += hits == [name]
        if hits[:1] == [name] and prev[:1] != [name]:
            moves["gained_first"].append(slot)
        if name in hits and name not in prev:
            moves["gained_top5"].append(slot)
        if name in prev and (name not in hits or hits.index(name) > prev.index(name)):
            moves["lower_or_lost"].append(slot)
        if prev == [name] and hits != prev:
            moves["lost_unique"].append(slot)
    return {**count, **moves}


def run(root, stack, pin):
    routes = setup(
        root,
        stack,
        pin.sidecar,
        action_aliases=aliases(ALIASES),
        gateway_binary=pin.gateway,
    )
    tools = routes["direct"][1]
    verify_aliases(tools, ALIASES)
    catalog = {t["name"]: (t["description"], t["inputSchema"]) for t in tools}
    inputs = pin.inputs(catalog) | {"vocabulary": fingerprint(ALIASES)}
    groups = samples(inputs)
    call = routes["sidecar"][0]
    file = root / "work.json"
    original = json.loads(file.read_bytes())
    before = {k: collect(call, g, original=True) for k, g in groups.items()}
    result = {
        "inputs": inputs,
        "model_turns": 0,
        "steps_per_dataset": 75,
        "before": {k: differences(v, v) for k, v in before.items()},
    }
    for label, words in (
        ("resource", RESOURCES),
        ("collision", COLLISION),
        ("restored", {}),
    ):

        def ready(terms=words):
            version = names(call, resource="version", action="details")
            ticket = names(call, resource="ticket", action="labels")
            return ("releases.get" in version) == ("releases" in terms) and (
                "issues.labels" in ticket
            ) == ("issues" in terms)

        elapsed = change(file, config(original, words), pin.gateway, ready)
        phase = {"aliases": words, "reload_seconds": elapsed}
        for key, group in groups.items():
            actual = collect(call, group)
            if not words and actual != before[key]:
                raise ValueError("rollback did not restore the entire first five")
            phase[key] = differences(before[key], actual)
        phase["ticket_labels"] = names(call, resource="ticket", action="labels")
        result[label] = phase
    pin.verify()
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    p.add_argument("--sidecar", type=Path, required=True)
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        pin = stack.enter_context(snapshot(args.gateway, args.sidecar))
        print(json.dumps(run(Path(tmp), stack, pin), indent=2))
