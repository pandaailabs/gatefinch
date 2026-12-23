"""Additional Codex control with a pre-selected developer demo identity.

Uses the same release binary, model, prompt and tasks. On initialized, the
test client issues one open_login before forwarding Codex's next message.
Only intended for the read-only disposable profile created by this script.
"""

import argparse
import concurrent.futures
import contextlib
import json
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from codex_trial import ALIASES, SUITES, setup, task


def relay(binary, profile):
    if (profile / "account").read_text().strip() != "developer":
        raise RuntimeError("unexpected demo identity")
    with subprocess.Popen(
        [binary, "--demo", profile], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as proc:
        try:
            for line in sys.stdin.buffer:
                message = json.loads(line)
                proc.stdin.write(line)
                proc.stdin.flush()
                if message.get("method") == "notifications/initialized":
                    request = {
                        "jsonrpc": "2.0",
                        "id": "demo-init",
                        "method": "tools/call",
                        "params": {"name": "open_login", "arguments": {}},
                    }
                    proc.stdin.write(json.dumps(request).encode() + b"\n")
                    proc.stdin.flush()
                    reply = json.loads(proc.stdout.readline())
                    data = reply["result"]["structuredContent"]
                    if reply["id"] != "demo-init" or data["subject"] != "developer":
                        raise RuntimeError("demo login failed")
                elif "id" in message:
                    while True:
                        reply = proc.stdout.readline()
                        if not reply:
                            raise RuntimeError("sidecar quit")
                        sys.stdout.buffer.write(reply)
                        sys.stdout.buffer.flush()
                        if json.loads(reply).get("id") == message["id"]:
                            break
        finally:
            proc.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--sidecar", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=[1, 2], default=1)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        root = Path(tmp)
        binary = args.sidecar.resolve(strict=True)
        routes = setup(root, stack, binary, action_aliases=ALIASES)
        names = sorted(t["name"] for t in routes["direct"][1])
        args.sidecar = root / "demo-ready"
        cmd = [sys.executable, str(Path(__file__).resolve()), "relay", str(binary)]
        args.sidecar.write_text("#!/bin/sh\nexec " + shlex.join(cmd) + ' "$@"\n')
        args.sidecar.chmod(0o700)
        with (
            args.output.open("x") as out,
            concurrent.futures.ThreadPoolExecutor(args.workers) as pool,
        ):
            jobs = [
                pool.submit(task, "sidecar", root, args, names, index)
                for index in range(1, len(SUITES["validation"]) + 1)
            ]
            try:
                errors = 0
                for future in concurrent.futures.as_completed(jobs):
                    row = future.result()
                    row["prelogin"] = True
                    print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
                    print(
                        row["task"],
                        row["state"],
                        len(row["trace"]),
                        row["seconds"],
                        flush=True,
                    )
                    errors += int(row["state"] == "client_error")
                    if errors >= 2:
                        raise RuntimeError("Codex prelogin client errors")
            finally:
                for job in jobs:
                    job.cancel()


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "relay" and sys.argv[3] == "--demo":
        relay(sys.argv[2], Path(sys.argv[4]))
    else:
        main()
