"""Probe wakeup and transport dispatch after a late synthetic acknowledgement."""

import contextlib
import json
import tempfile
import time
from pathlib import Path

from http_demo import Client, start
from sidecar import Sidecar, eventually, launch, stop
from team_routes import remote


def run():
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        root = Path(tmp)
        events = root / "events"
        _, port = launch(stack, "extra", events, True)
        config = root / "config.json"
        config.write_text(
            json.dumps(
                {
                    "version": 1,
                    "sources": {
                        "extra": remote(
                            port, "get", "slow_write", concurrency=1, timeout_ms=350
                        )
                    },
                    "roles": {
                        "staff": {
                            "members": [{"issuer": "demo", "subject": "developer"}],
                            "allow": ["extra.get", "extra.slow_write"],
                        }
                    },
                }
            )
        )
        profile = root / "demo"
        gateway = start(config, profile)
        stack.callback(stop, gateway)
        client = Client(profile, "developer").initialize()
        eventually(lambda: len(client.tools()) == 2)
        (profile / "account").write_text("developer")
        side = Sidecar(stack, profile)
        assert side.call("open_login")["subject"] == "developer"
        for call in (client.call, side.run):
            write = call("extra.slow_write")
            assert (
                write["error_type"] == "upstream_timeout"
                and write["outcome_unknown"]
                and not write["auto_retry"]
            )
            start_time = time.monotonic()
            read = call("extra.get", id="test")
            print(
                call.__name__,
                read.get("error_type", "ok"),
                round(time.monotonic() - start_time, 3),
                "s, events at return",
                len(events.read_text().splitlines()),
                flush=True,
            )
            time.sleep(1.3)
            print(
                "events after delayed acknowledgement",
                len(events.read_text().splitlines()),
                flush=True,
            )
            assert read.get("id") == "extra", read.get("error_type")
        assert [json.loads(line)[1] for line in events.read_text().splitlines()] == [
            "slow_write",
            "get",
        ] * 2


if __name__ == "__main__":
    run()
