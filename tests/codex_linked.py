"""Compare two Sidecar builds using identical two-step prompts and Gateway."""

import argparse
import concurrent.futures
import contextlib
import json
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

from codex_meter import measure
from codex_trial import ALIASES, setup, task
from eval_fixture import LINKED


def invoke(version, trial, index, model, binary, fixture, cwd):
    root, names = fixture
    with measure() as meter:
        row = task(
            "sidecar",
            root,
            SimpleNamespace(model=model, sidecar=binary),
            names,
            index,
            suite="linked",
            metering=meter,
            cwd=cwd,
        )
    return dict(row, trial=trial, build=version, samples=meter.counts())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    builds = {}
    for file in (args.before, args.after):
        file = file.resolve(strict=True)
        version = subprocess.check_output([file, "--version"], text=True).strip()
        if version in builds or not version.startswith("gatefinch-sidecar "):
            raise ValueError("expected distinct Sidecar versions")
        builds[version] = file
    errors = 0
    with args.output.open("x") as out:
        for trial in (1, 2, 3):
            with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
                base = Path(tmp)
                cwd = base / "empty"
                cwd.mkdir()
                fixtures = {}
                for label, (version, binary) in enumerate(builds.items()):
                    root = base / str(label)
                    root.mkdir()
                    routes = setup(root, stack, binary, action_aliases=ALIASES)
                    names = sorted(t["name"] for t in routes["direct"][1])
                    fixtures[version] = (root, names)
                if len(names) != 200 or any(v[1] != names for v in fixtures.values()):
                    raise ValueError("mismatched catalogs")
                order = list(builds)
                jobs = []
                with concurrent.futures.ThreadPoolExecutor(4) as pool:
                    for n in range(1, len(LINKED) + 1):
                        for version in order if (n + trial) % 2 == 0 else order[::-1]:
                            jobs.append(
                                pool.submit(
                                    invoke,
                                    version,
                                    trial,
                                    n,
                                    args.model,
                                    builds[version],
                                    fixtures[version],
                                    cwd,
                                )
                            )
                    for job in concurrent.futures.as_completed(jobs):
                        row = job.result()
                        print(
                            json.dumps(row, separators=(",", ":")), file=out, flush=True
                        )
                        print(
                            trial,
                            row["build"],
                            row["task"],
                            row["state"],
                            len(row["trace"]),
                            row["seconds"],
                            flush=True,
                        )
                        errors += int(row["state"] == "client_error")
                        if errors >= 3:
                            for remaining in jobs:
                                remaining.cancel()
                            raise RuntimeError("client errors, stopped comparison")


if __name__ == "__main__":
    main()
