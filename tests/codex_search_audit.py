"""Replay historical Codex searches against two Sidecars. No inferred model actions."""

import argparse
import contextlib
import json
import tempfile
from collections import Counter
from pathlib import Path

from codex_fixture_replay import missing_search_input
from codex_paired_report import validate
from codex_report import score
from codex_snapshot import DEFAULT_GATEWAY, digest, snapshot
from eval_fixture import SUITES, setup
from replay_search import ALIASES
from sidecar import Sidecar


def lookup(call, event):
    if "pair" in event:
        rows = call(
            "search_capabilities", queries=[f["search"] for f in event["pair"]]
        )["results"]
    else:
        rows = [call("search_capabilities", **event["search"])]
    return [
        (
            [r["name"]] if "name" in r else [t["name"] for t in r["matches"]][:5],
            bool(r.get("partial")),
        )
        for r in rows
    ]


def place(names, target):
    return names.index(target) + 1 if target in names else 0


def compare(rows, old, new, historical=None):
    suite = rows[0]["suite"]
    validate(rows, fresh=suite == "fresh", three_way=suite == "three_way")
    total = Counter()
    changes = []
    for row in rows:
        if row["mode"] != "sidecar" or not row["task"]:
            continue
        targets = SUITES[suite][row["task"] - 1][2].split()
        seen = set()
        for i, event in enumerate(row["trace"]):
            if event["tool"] != "search_capabilities":
                continue
            pos = score(dict(row, trace=row["trace"][:i]))[1]["completed_steps"]
            if missing_search_input(row, event):
                total["unreplayed_invalid"] += 1
                if pos < len(targets):
                    seen.add(pos)
                continue
            if "error" in event or event["status"] != "completed":
                raise ValueError("unexpected failed lookup")
            before, after = lookup(old, event), lookup(new, event)
            original = lookup(historical, event) if historical else before
            total["calls"] += 1
            for offset, (field, reference, a, b) in enumerate(
                zip(event.get("pair", [event]), original, before, after, strict=True)
            ):
                if field["top5"] != reference[0]:
                    raise ValueError(
                        f"control mismatch {row['trial']}/{row['task']}/{i}"
                    )
                total["lists"] += 1
                total["differences_before_this_change"] += reference[0] != a[0]
                step = pos + offset
                first = step < len(targets) and step not in seen
                if first:
                    seen.add(step)
                    x, y = (place(r[0], targets[step]) for r in (a, b))
                    total.update(
                        original=targets[step] in reference[0],
                        before=bool(x),
                        after=bool(y),
                        gained=not x and bool(y),
                        lost=bool(x) and not y,
                        rank_drops=bool(x) and (not y or y > x),
                        first_before=x == 1,
                        first_after=y == 1,
                    )
                if a != b:
                    changes.append(
                        {
                            "trial": row["trial"],
                            "task": row["task"],
                            "event": i + 1,
                            "offset": offset,
                            "first": first,
                            "before": a[0],
                            "after": b[0],
                            "partial_before": a[1],
                            "partial_after": b[1],
                        }
                    )
        stats = score(row)[1]
        total.update(
            steps=stats["steps"],
            unsearched=stats["no_search"],
            recorded=stats["first_top5"],
        )
    if total["steps"] != 75 or total["original"] != total["recorded"]:
        raise ValueError("historical first-search total mismatch")
    return {**total, "changes": changes}


def main(args):
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.ExitStack() as stack,
        snapshot(args.gateway, args.control) as orig,
        snapshot(args.gateway, args.sidecar) as changed,
    ):
        if orig.manifest["gateway"] != changed.manifest["gateway"]:
            raise ValueError("gateway changed between snapshots")
        root = Path(tmp)
        routes = setup(
            root,
            stack,
            orig.sidecar,
            action_aliases=ALIASES,
            gateway_binary=orig.gateway,
        )
        other = Sidecar(stack, root / "profile", binary=changed.sidecar)
        if other.call("doctor")["visible_tools"] != 200:
            raise ValueError("unexpected authorized directory")
        references = dict(args.reference)
        if len(references) != len(args.reference) or not references.keys() <= {
            p.name for p in args.data
        }:
            raise ValueError("unmatched or duplicate historical reference")
        results = {}
        for path in args.data:
            if path.name in results:
                raise ValueError("duplicate input name")
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            history = None
            reference = orig
            if path.name in references:
                reference = stack.enter_context(
                    snapshot(args.gateway, Path(references[path.name]))
                )
                history = Sidecar(stack, root / "profile", binary=reference.sidecar)
                if history.call("doctor")["visible_tools"] != 200:
                    raise ValueError("unexpected historical catalog")
            results[path.name] = {
                "sha256": digest(path),
                "reference": reference.manifest["sidecar"],
                **compare(
                    rows,
                    routes["sidecar"][0],
                    other.call,
                    history.call if history else None,
                ),
            }
        return {
            "method": "replay_recorded_queries_with_fixed_business_history_no_model",
            "gateway": orig.manifest["gateway"],
            "control": orig.manifest["sidecar"],
            "candidate": changed.manifest["sidecar"],
            "results": results,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, nargs="+")
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--sidecar", type=Path, required=True)
    parser.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    parser.add_argument(
        "--reference",
        nargs=2,
        action="append",
        default=[],
        metavar=("DATA_NAME", "BINARY"),
    )
    print(json.dumps(main(parser.parse_args()), indent=2))
