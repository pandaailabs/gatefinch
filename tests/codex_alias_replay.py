"""Post-hoc rc.11 first-lookup comparison. No model or business requests."""

import argparse
import contextlib
import json
import tempfile
from pathlib import Path

from codex_paired_report import report
from codex_snapshot import digest
from eval_fixture import setup
from replay_search import ALIASES
from search_regression import rerun

# An operator can add these aliases per source. Keep the measured catalog unchanged.
ADDITIONS = {"errors": ["故障", "报错"], "owner": ["维护人"]}


def replay(path, gateway, sidecar):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    reference = report(rows, fresh=True)
    hashes = {"gateway": digest(gateway), "sidecar": digest(sidecar)}
    if any(h != reference["inputs"][k] for k, h in hashes.items()):
        raise ValueError("expected the binaries used in the recorded experiment")
    extra = {key: ALIASES[key] + values for key, values in ADDITIONS.items()}
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        clients = []
        for i, aliases in enumerate([ALIASES, ALIASES | extra]):
            root = Path(tmp) / str(i)
            root.mkdir()
            routes = setup(
                root, stack, sidecar, action_aliases=aliases, gateway_binary=gateway
            )
            clients.append(routes["sidecar"][0])
        pairs = [
            (row["trial"], row["task"], index, before, after)
            for row in rows
            if row["mode"] == "sidecar" and row["task"]
            for index, (before, after) in enumerate(rerun(*clients, row), 1)
        ]
    prior = sum(bool(a) for _, _, _, a, _ in pairs)
    updated = sum(bool(b) for _, _, _, _, b in pairs)
    if (
        prior != reference["sidecar"]["first_top5"]
        or len(pairs) != reference["sidecar"]["steps"]
    ):
        raise ValueError("replay did not recover original score")
    return {
        "post_hoc": True,
        "model_requests": 0,
        "business_calls": 0,
        "inputs": hashes | {"data": digest(path)},
        "extra_action_aliases": ADDITIONS,
        "steps": len(pairs),
        "absent_search": sum(a is None for _, _, _, a, _ in pairs),
        "original_top5": prior,
        "updated_top5": updated,
        "lost": sum(bool(a) and not b for _, _, _, a, b in pairs),
        "changes": [
            {"trial": t, "task": n, "step": i, "before": a, "after": b}
            for t, n, i, a, b in sorted(pairs)
            if a != b
        ],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("data", type=Path)
    p.add_argument("--gateway", type=Path, required=True)
    p.add_argument("--sidecar", type=Path, required=True)
    args = p.parse_args()
    print(
        json.dumps(
            replay(args.data, args.gateway, args.sidecar), indent=2, ensure_ascii=False
        )
    )
