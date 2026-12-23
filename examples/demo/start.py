"""Run two synthetic upstreams and a private local Gateway for a host Sidecar."""

import argparse
import contextlib
import json
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BIN = HERE.parents[1] / "target/debug"


def shutdown(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def launch(stack, *argv, **kwargs):
    proc = subprocess.Popen(argv, text=True, **kwargs)
    stack.callback(shutdown, proc)
    return proc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--account", choices=["developer", "guest"], default="developer"
    )
    parser.add_argument("--bin-dir", type=Path, default=BIN)
    args = parser.parse_args()
    binaries = args.bin_dir.resolve()
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        root = Path(tmp)
        config = root / "gateway.yaml"
        text = (HERE / "gateway.yaml").read_text()
        upstreams = []
        for kind, old in [("issues", "18801"), ("builds", "18802")]:
            proc = launch(
                stack,
                sys.executable,
                "-u",
                HERE / "upstream.py",
                kind,
                stdout=subprocess.PIPE,
            )
            upstreams.append(proc)
            port = int(proc.stdout.readline())
            text = text.replace(f":{old}/mcp", f":{port}/mcp")
        config.write_text(text)
        session = root / "session"
        gateway = launch(
            stack, binaries / "gatefinch", config, "--demo-http", "0", session
        )
        for _ in range(120):
            if gateway.poll() is not None:
                raise SystemExit("Gateway startup failed")
            if (session / "endpoint").is_file():
                break
            time.sleep(0.05)
        else:
            raise SystemExit("Gateway did not become ready")
        (session / "account").write_text(args.account)
        print(
            json.dumps(
                {
                    "mcpServers": {
                        "gatefinch-demo": {
                            "command": str(binaries / "gatefinch-sidecar"),
                            "args": ["--demo", str(session)],
                        }
                    }
                }
            ),
            flush=True,
        )
        while gateway.poll() is None and all(p.poll() is None for p in upstreams):
            time.sleep(1)
        raise SystemExit("Demo process stopped")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        main()
    except KeyboardInterrupt:
        pass
