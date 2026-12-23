"""Three native Codex trials with separate one-turn input calibrations."""

import argparse
import concurrent.futures
import contextlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import vocabulary_cases as vocabulary
from codex_meter import measure, rounds
from codex_snapshot import DEFAULT_GATEWAY, GUIDE, snapshot
from codex_trial import ALIASES, HERE, MODES, invoke, setup, task
from eval_fixture import SUITES

PROBE = "This is a calibration message only. Do not use any tools. Reply exactly OK."


def run(args, trial, mode, index, root, names, cwd):
    with measure() as meter:
        if index:
            row = task(
                mode,
                root,
                args,
                names,
                index,
                suite=args.suite,
                metering=meter,
                cwd=cwd,
            )
        else:
            state, events, answer, elapsed, usage, extra = invoke(
                mode,
                root,
                args.sidecar,
                names,
                args.model,
                PROBE,
                metering=meter,
                cwd=cwd,
            )
            row = {
                "mode": mode,
                "task": 0,
                "model": args.model,
                "suite": args.suite,
                "state": state,
                "clean": not extra and not events and answer.strip() == "OK",
                "seconds": elapsed,
                "usage": usage,
            }
    row.update(trial=trial, samples=meter.counts())
    return row


def cases(trial, modes, count):
    # Rotate each task through every submission position across three trials.
    for n in range(count + 1):
        if n == 0:
            yield "none", n
        if len(modes) == 2:
            shift = (trial - 1 + (n > 0 and n % 2 == 0)) % 2
        else:
            shift = (trial - 1 + n) % len(modes)
        for mode in modes[shift:] + modes[:shift]:
            yield mode, n


def inventory(root, names):
    result = subprocess.run(
        [sys.executable, HERE / "codex_fastmcp.py", root / "profile", "--inventory"],
        timeout=30,
        capture_output=True,
        text=True,
        check=True,
    )
    if result.stdout.splitlines() != names:
        raise ValueError("inconsistent FastMCP inventory")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--sidecar", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    guide = parser.add_mutually_exclusive_group()
    guide.add_argument(
        "--compose-reads",
        action="store_const",
        dest="guide",
        const=GUIDE,
        help="Use the same optional Codex read-only instructions for all routes",
    )
    guide.add_argument(
        "--inspect-reads",
        action="store_const",
        dest="guide",
        const=GUIDE.with_name("inspect.md"),
        help="Review discovery results before selecting approved reads on both routes",
    )
    parser.add_argument("--workers", type=int, choices=range(1, 7), default=3)
    sample = parser.add_mutually_exclusive_group()
    sample.add_argument(
        "--vocabulary",
        action="store_true",
        help="Bilingual tasks with fixed action aliases",
    )
    sample.add_argument(
        "--fresh", action="store_true", help="use the fresh rc.10 paired tasks"
    )
    sample.add_argument(
        "--three-way",
        action="store_true",
        help="use new prompts and include FastMCP BM25",
    )
    args = parser.parse_args()
    if args.three_way and args.guide:
        parser.error("the read-only guides cover Gatefinch routes only")
    args.suite = "three_way" if args.three_way else "fresh" if args.fresh else "native"
    if args.vocabulary:
        args.suite = "vocabulary"
    modes = MODES if args.three_way else MODES[:2]
    if args.three_way:
        from importlib.metadata import version as installed

        print("FastMCP", installed("fastmcp"), flush=True)
    args.sidecar = args.sidecar.resolve(strict=True)
    from opentelemetry.proto import version

    print("OTLP", version.__version__, flush=True)
    with snapshot(args.gateway, args.sidecar, args.guide) as pinned:
        print(pinned.manifest["client"], flush=True)
        args.sidecar = pinned.sidecar
        experiment(args, modes, pinned)


def experiment(args, modes, pinned):
    term_test = args.suite == "vocabulary"
    aliases = vocabulary.aliases(ALIASES) if term_test else ALIASES
    errors = 0
    first = None
    with args.output.open("x") as out:
        for trial in (1, 2, 3):
            with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
                folder = Path(tmp)
                cwd = folder / "empty"
                pinned.workspace(cwd)
                order = modes if trial % 2 else modes[::-1]
                definitions = {}
                routes = {}
                for mode in order:
                    root = folder / mode
                    root.mkdir()
                    catalog = setup(
                        root,
                        stack,
                        args.sidecar,
                        action_aliases=aliases,
                        gateway_binary=pinned.gateway,
                    )
                    if term_test:
                        vocabulary.verify_aliases(catalog["direct"][1], ALIASES)
                    names = sorted(t["name"] for t in catalog["direct"][1])
                    routes[mode] = (root, names)
                    definitions[mode] = {
                        tool["name"]: (tool.get("description"), tool["inputSchema"])
                        for tool in catalog["direct"][1]
                    }
                    if mode == "fastmcp":
                        inventory(root, names)
                if len(names) != 200 or any(
                    d != definitions["direct"] for d in definitions.values()
                ):
                    raise ValueError("mismatched catalogs")
                inputs = pinned.inputs(definitions["direct"])
                if term_test:
                    inputs["vocabulary"] = vocabulary.fingerprint(ALIASES)
                if first is not None and inputs != first:
                    raise ValueError("catalog changed between trials")
                first = inputs
                pinned.verify()
                routes["none"] = routes["direct"]
                schedule = cases(trial, modes, len(SUITES[args.suite]))
                with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
                    jobs = [
                        pool.submit(run, args, trial, m, i, *routes[m], cwd)
                        for m, i in schedule
                    ]
                    try:
                        for job in concurrent.futures.as_completed(jobs):
                            row = dict(job.result(), inputs=inputs)
                            print(
                                json.dumps(row, separators=(",", ":")),
                                file=out,
                                flush=True,
                            )
                            usage = rounds(row["samples"], row["usage"])
                            print(
                                trial,
                                row["mode"],
                                row["task"],
                                row["state"],
                                len(usage or []),
                                row["seconds"],
                                flush=True,
                            )
                            errors += int(row["state"] == "client_error")
                            if errors >= 3:
                                raise RuntimeError(
                                    "Codex service errors, stopped before further trials"
                                )
                    finally:
                        for job in jobs:
                            job.cancel()


if __name__ == "__main__":
    main()
