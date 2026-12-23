#!/usr/bin/env python3
"""Test only. Forward a disposable Sidecar, optionally adding one static MCP note."""

import json
import subprocess
import sys
from pathlib import Path

NOTE = (
    "Start with search_capabilities({resource,action}) or {name} for an exact schema. "
    "For two known steps use {queries:[{resource,action},{resource,action}]}. "
    "Review matches, refine missing or partial results. "
    "Then run({name,arguments}) once per approved step."
)


def amend(frame, enabled):
    result = frame.get("result")
    if not isinstance(result, dict) or "protocolVersion" not in result:
        return False
    if "instructions" in result or "serverInfo" not in result:
        raise ValueError("expected an unmodified initialize reply")
    if enabled:
        result["instructions"] = NOTE
    return True


def main():
    path = Path(__file__).resolve()
    if (
        path.name not in ("baseline", "note")
        or len(sys.argv) != 3
        or sys.argv[1] != "--demo"
    ):
        raise SystemExit("only for the temporary local experiment")
    with subprocess.Popen(
        [path.with_name("sidecar"), *sys.argv[1:]],
        stdin=sys.stdin,
        stdout=subprocess.PIPE,
        text=True,
    ) as child:
        try:
            initialized = False
            for line in child.stdout:
                frame = json.loads(line)
                if amend(frame, path.name == "note"):
                    if initialized:
                        raise ValueError("unexpected second initialize")
                    initialized = True
                print(json.dumps(frame), flush=True)
        finally:
            if child.poll() is None:
                child.terminate()


if __name__ == "__main__":
    main()
