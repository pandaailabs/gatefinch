"""Paired local Codex diagnostic. Isolate five-tool wording from ranking changes."""

import argparse
import contextlib
import hashlib
import json
import tempfile
from pathlib import Path

from codex_local import GUIDE, invoke, result
from codex_local_transport import endpoint
from codex_snapshot import DEFAULT_GATEWAY, snapshot
from codex_trial import ALIASES, setup
from fresh_cases import FRESH
from sidecar import Sidecar

VARIANTS = ("control", "candidate")
TRIAL = 4


def contract(value):
    if isinstance(value, dict):
        return {k: contract(v) for k, v in value.items() if k != "description"}
    if isinstance(value, list):
        return [contract(v) for v in value]
    return value


def run(args, root, stack, output):
    (root / "empty").mkdir()
    guide = root / "lookup.md"
    guide.write_text(GUIDE)
    binaries = {
        k: stack.enter_context(snapshot(args.gateway, getattr(args, k), guide))
        for k in VARIANTS
    }
    base = binaries["control"]
    routes = setup(
        root, stack, base.sidecar, action_aliases=ALIASES, gateway_binary=base.gateway
    )
    catalog = {
        t["name"]: (t["description"], t["inputSchema"]) for t in routes["direct"][1]
    }
    baseline = routes["sidecar"][1]
    alternate = Sidecar(stack, root / "profile", binary=binaries["candidate"].sidecar)
    if alternate.call("doctor")["visible_tools"] != 200:
        raise ValueError("candidate has a different catalog")
    changed = alternate.request("tools/list")["tools"]
    if baseline == changed or contract(baseline) != contract(changed):
        raise ValueError("expected a description-only difference")
    definitions = dict(zip(VARIANTS, (baseline, changed), strict=True))
    expected = [t["name"] for t in baseline]
    for task, (_, prompt, _, _) in enumerate(FRESH, 1):
        for variant in VARIANTS if task % 2 else VARIANTS[::-1]:
            pinned = binaries[variant]
            with endpoint(args.port, TRIAL, expected) as server:
                outcome = invoke(
                    "sidecar", root, pinned.sidecar, sorted(catalog), prompt, server
                )
                row = result(server, *outcome)
            row.update(
                variant=variant,
                task=task,
                mode="sidecar",
                suite="fresh",
                trial=TRIAL,
                model="Qwen3.5-4B-Q4_K_M",
                inputs=pinned.inputs(catalog),
                definition_sha256=hashlib.sha256(
                    json.dumps(definitions[variant], sort_keys=True).encode()
                ).hexdigest(),
            )
            print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
            print(
                task,
                variant,
                row["state"],
                len(row["samples"]),
                row["seconds"],
                flush=True,
            )
            if row["state"] == "provider_error" or not row["samples"]:
                raise RuntimeError("missing usage, prior records kept")
    for binary in binaries.values():
        binary.verify()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.ExitStack() as stack,
        args.output.open("x") as out,
    ):
        run(args, Path(tmp), stack, out)
