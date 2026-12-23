"""Run both MCP paths against three disposable log stores in the same Gateway."""

import argparse
import contextlib
import copy
import hashlib
import json
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

from http_demo import ROOT, Client, start
from log_stack_fixture import LONG_MESSAGE, PROVIDERS, Store
from request_metrics import summarize
from sidecar import Sidecar, eventually, stop


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def install(path, config):
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(config))
    tmp.replace(path)


def verify_audit(rows, lines):
    records = [json.loads(line) for line in lines if line.startswith("{")]
    assert len({row["request"] for row in rows}) == len(rows) == len(records)
    expected = {row["request"]: row for row in rows}
    for record in records:
        event = record["event"]
        row = expected.pop(event["request_id"])
        assert not record["dropped"] and record["issuer"] == "demo"
        assert (record["principal"], record["tool"]) == (row["subject"], row["tool"])
        assert (event["failure"] or "ok") == row["result"]
        assert event["stage"] == row["stage"]
        assert event["attempts"] == int(row["stage"] != "authorization")
    assert not expected
    for marker in ("checkout", "test-trace", "signal", "password=synthetic"):
        assert marker not in "".join(lines)


class Probe:
    def __init__(self, root, stack, stores):
        self.stores = stores
        self.rows = []
        self.wide = {}
        self.path = root / "gateway.json"
        self.config = {
            "version": 1,
            "sources": {k: store.config for k, store in stores.items()},
            "roles": {
                "dev": {
                    "members": [{"issuer": "demo", "subject": "developer"}],
                    "allow": [
                        k + "." + op for k in stores for op in ("services", "query")
                    ],
                },
                "guest": {
                    "members": [{"issuer": "demo", "subject": "guest"}],
                    "allow": [],
                },
            },
        }
        install(self.path, self.config)
        directory = root / "demo"
        self.gateway = start(self.path, directory)
        stack.callback(stop, self.gateway)
        self.lines = []
        self.reader = threading.Thread(
            target=self.lines.extend, args=(self.gateway.stderr,), daemon=True
        )
        self.reader.start()
        self.clients = {}
        for subject in ("developer", "guest"):
            direct = Client(directory, subject).initialize()
            (directory / "account").write_text(subject)
            side = Sidecar(stack, directory)
            assert side.call("open_login")["subject"] == subject
            self.clients[subject] = direct, side
        assert not self.clients["guest"][0].tools()
        assert self.clients["guest"][1].call("doctor")["visible_tools"] == 0
        self.direct, self.side = self.clients["developer"]
        assert set(self.direct.tools()) == set(self.config["roles"]["dev"]["allow"])
        self.check_search()

    def check_search(self):
        for source in self.stores:
            found = self.side.call(
                "search_capabilities", resource=PROVIDERS[source], action="query"
            )
            assert [m["name"] for m in found["matches"]] == [source + ".query"]
            assert not found.get("partial")

    def reload(self, config, rejected=False):
        # Only watch the process here. Do not refresh either client before calling.
        before = len(self.lines)
        install(self.path, config)
        marker = "reload rejected" if rejected else "installed revision"
        eventually(lambda: any(marker in s for s in self.lines[before:]))

    def both(
        self, source, *, expected="ok", subject="developer", operation="query", **args
    ):
        direct, side = self.clients[subject]
        tool = source + "." + operation
        arguments = {"service": "checkout", **args} if operation == "query" else {}
        params = {"name": tool, "arguments": arguments}
        actions = {
            "denied": "check_access",
            "invalid_arguments": "inspect_input_schema",
            "unavailable": "check_source_health",
        }
        for route in ("direct", "sidecar"):
            before = Counter({k: s.meter.received for k, s in self.stores.items()})
            t = time.monotonic()
            if route == "direct":
                response = direct.send("tools/call", params)
            else:
                response = side.request(
                    "tools/call", {"name": "run", "arguments": params}
                )
            elapsed = (time.monotonic() - t) * 1000
            result = response["structuredContent"]
            key = response["_meta"]["gatefinch/requestId"]
            assert result.get("error_type", "ok") == expected, (source, route, expected)
            encoded = json.dumps(
                response, ensure_ascii=False, separators=(",", ":")
            ).encode()
            assert b"password=synthetic" not in encoded
            assert len(encoded) <= 16384
            if args.get("trace_id") == "wide":
                self.wide.setdefault(source, {})[route] = {
                    "bytes": len(encoded),
                    "rows": result["count"],
                }
            if expected != "ok":
                assert result["request_id"] == key and not result["auto_retry"]
                assert result["next_action"] == actions[expected]
            if operation == "query" and expected in ("ok", "unavailable"):
                before[source] += 1
            assert before == {k: s.meter.received for k, s in self.stores.items()}
            self.rows.append(
                {
                    "request": key,
                    "tool": tool,
                    "path": route,
                    "subject": subject,
                    "stage": "authorization" if expected == "denied" else "tool",
                    "result": expected,
                    "elapsed": elapsed,
                }
            )
            yield result

    def signal(self, source):
        label = self.stores[source].label
        for result in self.both(source, level="ERROR", trace_id=label, phrase="signal"):
            assert result["count"] == 1 and not result["truncated"]
            (event,) = result["events"]
            assert event["message"] == "checkout signal " + label
            assert event["trace_id"] == label and event["level"] == "ERROR"

    def access(self):
        for source in self.stores:
            for result in self.both(source, operation="services"):
                assert result == {"services": ["checkout"]}
            self.signal(source)
            for result in self.both(source, limit=2):
                assert result["count"] == 2 and result["truncated"]
                first, last = result["events"]
                assert first["timestamp_ms"] > last["timestamp_ms"]
                assert last["message"] == "[redacted]" and last["shortened"]
                assert result["next_action"] == "narrow_time_range_or_add_filters"
            for result in self.both(source, trace_id="wide", limit=50):
                assert 0 < result["count"] == len(result["events"]) < 12
                assert result["truncated"] and result["sample_levels"] == {
                    "INFO": result["count"]
                }
                assert all(
                    item["message"] == LONG_MESSAGE[:512] and item["shortened"]
                    for item in result["events"]
                )
            list(self.both(source, expected="denied", subject="guest"))
            list(self.both(source, expected="invalid_arguments", service="billing"))

    def permissions(self):
        denied = copy.deepcopy(self.config)
        denied["roles"]["dev"]["allow"].remove("journal.query")
        self.reload(denied)
        started = time.monotonic()
        list(self.both("journal", expected="denied"))
        assert "journal.query" not in self.direct.tools()
        eventually(
            lambda: (
                self.side.call("search_capabilities", name="journal.query").get(
                    "matches"
                )
                == []
            ),
            60,
        )
        elapsed = time.monotonic() - started
        assert elapsed <= 60
        invalid = copy.deepcopy(self.config)
        invalid["sources"]["journal"]["backend"]["services"] = []
        self.reload(invalid, rejected=True)
        list(self.both("journal", expected="denied"))
        self.reload(self.config)
        eventually(
            lambda: (
                self.side.call("search_capabilities", name="journal.query").get("name")
                == "journal.query"
            )
        )
        self.signal("journal")
        return round(elapsed, 3)

    def finish(self):
        eventually(
            lambda: (
                sum(s.startswith("{") and s.endswith("\n") for s in self.lines)
                >= len(self.rows)
            )
        )
        stop(self.gateway)
        self.reader.join(4)
        assert not self.reader.is_alive()
        verify_audit(self.rows, self.lines)
        return summarize(self.rows)


def exercise(root, stack, paths):
    stores = {
        k: Store(stack, root, paths[provider], k, k)
        for k, provider in PROVIDERS.items()
    }
    check = Probe(root, stack, stores)
    check.access()
    elapsed = check.permissions()
    old = stores["journal"]
    old.service.close()
    list(check.both("journal", expected="unavailable"))
    assert old.meter.refused == 2
    check.signal("index")
    check.signal("archive")
    new = Store(stack, root, paths["loki"], "journal", "replacement")
    assert new.version == old.version
    stores["journal"] = new
    check.config["sources"]["journal"] = new.config
    check.reload(check.config)
    check.check_search()
    check.signal("journal")
    list(check.both("journal", expected="denied", subject="guest"))
    metrics = check.finish()
    return {
        "measurement": "disposable_log_servers",
        "versions": {PROVIDERS[k]: v.version for k, v in stores.items()},
        "revocation_sync_seconds": elapsed,
        "metrics": metrics,
        "meter": {s.label: s.counts() for s in [old, *stores.values()]},
        "audits_verified": len(check.rows),
        "wide_results": check.wide,
        "inputs_sha256": {
            name: digest(ROOT / name)
            for name in (
                "target/debug/gatefinch",
                "target/debug/gatefinch-sidecar",
                "examples/logs.yaml",
                "examples/indexed-logs.yaml",
                "tests/log_live.py",
                "tests/log_stack.py",
                "tests/log_stack_fixture.py",
                "tests/sidecar.py",
                "tests/http_demo.py",
                "tests/request_metrics.py",
            )
        },
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    for name in PROVIDERS.values():
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        print(json.dumps(exercise(Path(tmp), stack, vars(args)), indent=2))
