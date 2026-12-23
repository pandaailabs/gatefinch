"""One matched pass over 20 synthetic tasks. Uses real Codex, only when run explicitly."""

import argparse
import concurrent.futures
import contextlib
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

from codex_intro_proxy import NOTE
from codex_meter import rounds
from codex_paired import run
from codex_snapshot import DEFAULT_GATEWAY, sha, snapshot
from codex_trial import ALIASES, HERE, setup
from eval_fixture import FRESH

VARIANTS = ("baseline", "note")


def pair(experiment, task, pool):
    order = VARIANTS if task % 2 == 0 else VARIANTS[::-1]
    jobs = [pool.submit(experiment, variant, task) for variant in order]
    for job in jobs:
        yield job.result()


def execute(args):
    with (
        args.output.open("x") as out,
        snapshot(args.gateway, args.sidecar) as pinned,
        tempfile.TemporaryDirectory() as tmp,
        contextlib.ExitStack() as stack,
    ):
        root = Path(tmp)
        cwd = root / "empty"
        pinned.workspace(cwd)
        proxy = (HERE / "codex_intro_proxy.py").read_bytes()
        programs = {}
        for variant in VARIANTS:
            program = pinned.sidecar.with_name(variant)
            program.write_bytes(proxy)
            program.chmod(0o500)
            programs[variant] = program
        clients = setup(
            root,
            stack,
            pinned.sidecar,
            action_aliases=ALIASES,
            gateway_binary=pinned.gateway,
        )
        catalog = {
            tool["name"]: (tool.get("description"), tool["inputSchema"])
            for tool in clients["direct"][1]
        }
        inputs = pinned.inputs(catalog)
        if len(catalog) != 200 or len(clients["sidecar"][1]) != 5:
            raise ValueError("unexpected catalog")

        def experiment(variant, task):
            cmd = SimpleNamespace(
                sidecar=programs[variant], suite="fresh", model=args.model
            )
            row = run(cmd, 1, "sidecar", task, root, sorted(catalog), cwd)
            return dict(
                row,
                inputs=inputs,
                variant=variant,
                proxy=sha(proxy),
                note=sha(NOTE.encode()) if variant == "note" else None,
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            errors = 0
            for index in range(len(FRESH) + 1):
                for row in pair(experiment, index, pool):
                    print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
                    measured = rounds(row["samples"], row["usage"])
                    print(
                        index,
                        row["variant"],
                        row["state"],
                        len(measured or []),
                        row["seconds"],
                        flush=True,
                    )
                    errors += int(row["state"] == "client_error")
                    if not index and (not row["clean"] or len(measured or []) != 1):
                        raise RuntimeError("calibration failed")
                if errors >= 2:
                    raise RuntimeError("client errors, stopping paired test")
        if any(program.read_bytes() != proxy for program in programs.values()):
            raise ValueError("proxy changed during test")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    parser.add_argument("--sidecar", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    execute(parser.parse_args())
