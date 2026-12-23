"""Keep tenant attempts separate and avoid recording account or request data."""

import contextlib
import json
import os
import queue
import subprocess
import time
from pathlib import Path


class InconclusiveLogin(Exception):
    """The tester could not confirm which account was actually selected."""


class Attempt:
    def __init__(self, interactive):
        self.interactive = interactive
        self.provider = None if interactive else "loopback"
        self.stage = "setup"
        self.started = time.monotonic()
        self.rejections = {}
        self.confirmed = {}

    def rejection(self, role, route, outcome):
        if outcome not in ("provider_error", "code"):
            raise ValueError("unexpected callback")
        self.rejections.setdefault(role, {})[route] = outcome
        if self.interactive:
            self.stage = f"confirm_{role}_{route}"
            selected = input(
                f"Did you select the isolated {role} account for {route} and see "
                "it rejected, without cancelling? [y/N] "
            ).strip().lower() in ("y", "yes")
            self.confirmed.setdefault(role, {})[route] = selected
            if not selected:
                raise InconclusiveLogin

    def report(self, failure=None):
        data = {
            "measurement": "interactive_tenant"
            if self.interactive
            else "loopback_simulation",
            "provider": self.provider,
            "status": "incomplete" if failure else "completed",
            "stage": self.stage,
            "elapsed_seconds": round(time.monotonic() - self.started, 3),
            "rejected_login_callback": self.rejections,
        }
        if self.interactive:
            data["operator_confirmed_selection"] = self.confirmed
        if failure is not None:
            # Never serialize exception text, identifiers, URLs or local paths.
            data["failure"] = failure
        return data


def reason(error):
    for cls, name in (
        (InconclusiveLogin, "account_not_confirmed"),
        ((KeyboardInterrupt, EOFError), "interrupted"),
        ((TimeoutError, queue.Empty, subprocess.TimeoutExpired), "timeout"),
        (AssertionError, "unexpected_result"),
        (OSError, "local_io"),
        (ValueError, "invalid_input"),
    ):
        if isinstance(error, cls):
            return name
    return "incomplete_run"


def execute(operation, interactive, output: Path | None):
    """Reserve a new report before invoking a browser or starting test services."""
    attempt = Attempt(interactive)
    with contextlib.ExitStack() as stack:
        out = None
        if output:
            try:
                out = stack.enter_context(
                    open(
                        output,
                        "x",
                        encoding="utf-8",
                        opener=lambda name, flags: os.open(name, flags, 0o600),
                    )
                )
            except OSError:
                raise SystemExit("Choose a new, writable result file.") from None
        try:
            metrics = operation(attempt)
        except (Exception, KeyboardInterrupt) as error:  # noqa: BLE001 - sanitize live failures
            result = attempt.report(reason(error))
        else:
            attempt.stage = "finished"
            result = attempt.report() | metrics
        data = json.dumps(result, indent=2)
        if out is not None:
            print(data, file=out)
        print(data)
        if result["status"] != "completed":
            raise SystemExit(1)
