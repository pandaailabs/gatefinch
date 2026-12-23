"""Synthetic fault mix. Join MCP replies to Gateway audit by request ID only."""

import contextlib
import json
import statistics
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

from http_demo import Client, start
from sidecar import Sidecar, eventually, launch, stop

ACTIONS = {
    "denied": "check_access",
    "invalid_arguments": "inspect_input_schema",
    "not_found": "verify_target",
    "rate_limited": "wait_before_retry",
    "tool_error": "inspect_tool_contract",
    "upstream_timeout": "verify_outcome_before_retry",
}


def summarize(rows):
    def breakdown(key):
        return {
            k: dict(Counter(r["result"] for r in rows if r[key] == k))
            for k in sorted({r[key] for r in rows})
        }

    identities = breakdown("subject")
    rates = [v.get("ok", 0) / sum(v.values()) for v in identities.values()]
    return {
        "requests": len(rows),
        "success_pct": round(
            100 * sum(r["result"] == "ok" for r in rows) / len(rows), 2
        ),
        "identity_mean_pct": round(statistics.mean(rates) * 100, 2),
        "by_subject": identities,
        "by_tool": breakdown("tool"),
        "by_path": breakdown("path"),
        "by_stage": breakdown("stage"),
        "latency_ms": {
            "p50": round(statistics.median(r["elapsed"] for r in rows), 2),
            "p95": round(
                statistics.quantiles(
                    [r["elapsed"] for r in rows], n=20, method="inclusive"
                )[18],
                2,
            ),
        },
        "timeouts": sum(r["result"] == "upstream_timeout" for r in rows),
    }


def exercise(root, stack):
    events = root / "upstream"
    sources = {}
    for source in ["issues", "builds", "extra"]:
        _, port = launch(stack, source, events, True)
        sources[source] = {
            "backend": {
                "kind": "mcp",
                "url": f"http://127.0.0.1:{port}/mcp",
                "tools": ["slow_write" if source == "extra" else "get"],
            },
            "timeout_ms": 250 if source == "extra" else 2000,
        }
    permissions = {
        "developer": ["issues.get", "builds.get", "extra.slow_write"],
        "guest": ["issues.get"],
    }
    roles = {
        subject: {"members": [{"issuer": "demo", "subject": subject}], "allow": allow}
        for subject, allow in permissions.items()
    }
    config = root / "config.json"
    config.write_text(json.dumps({"version": 1, "sources": sources, "roles": roles}))
    directory = root / "credentials"
    gateway = start(config, directory)
    stack.callback(stop, gateway)
    audit = {}

    def drain():
        for line in gateway.stderr:
            if line.startswith("{"):
                item = json.loads(line)
                if "event" in item:
                    audit[item["event"]["request_id"]] = item

    threading.Thread(target=drain, daemon=True).start()
    side = Sidecar(stack, directory)
    rows = []
    corrections = Counter()
    for subject, allowed in permissions.items():
        direct = Client(directory, subject).initialize()
        eventually(
            lambda direct=direct, allowed=allowed: (
                sorted(direct.tools()) == sorted(allowed)
            )
        )
        (directory / "account").write_text(subject)
        assert side.call("open_login")["subject"] == subject
        assert side.call("doctor")["visible_tools"] == len(allowed)
        for path in ("direct", "sidecar"):

            def invoke(
                name,
                expected,
                *,
                previous=None,
                stage="tool",
                path=path,
                direct=direct,
                subject=subject,
                **args,
            ):
                params = {"name": name, "arguments": args}
                start_time = time.perf_counter()
                if path == "direct":
                    response = direct.send("tools/call", params)
                else:
                    response = side.request(
                        "tools/call", {"name": "run", "arguments": params}
                    )
                elapsed = (time.perf_counter() - start_time) * 1000
                result = response["structuredContent"]
                request = response["_meta"]["gatefinch/requestId"]
                assert result.get("error_type", "ok") == expected
                if expected != "ok":
                    assert result["request_id"] == request and not result["auto_retry"]
                    assert result["next_action"] == ACTIONS[expected]
                    assert result["stage"] == stage
                    assert "private-marker" not in json.dumps(response)
                if expected == "upstream_timeout":
                    assert result["outcome_unknown"]
                if previous is not None:
                    # Explicit links only. Compare synthetic inputs in memory, never persist them.
                    earlier, old_args = previous
                    assert earlier["request"] != request
                    assert earlier["result"] == "invalid_arguments"
                    assert (earlier["tool"], earlier["path"], earlier["subject"]) == (
                        name,
                        path,
                        subject,
                    )
                    if args == old_args:
                        corrections["unchanged_failed"] += int(expected != "ok")
                    else:
                        corrections["changed"] += 1
                        corrections["changed_succeeded"] += int(expected == "ok")
                rows.append(
                    {
                        "subject": subject,
                        "path": path,
                        "tool": name,
                        "result": expected,
                        "stage": stage,
                        "predecessor": previous[0]["request"] if previous else None,
                        "elapsed": elapsed,
                        "request": request,
                    }
                )
                return rows[-1], args

            invoke("issues.get", "ok", id="OPS-42")
            if subject == "guest":
                invoke("builds.get", "denied", id="B-17", stage="authorization")
                continue
            invoke("builds.get", "ok", id="B-17")
            bad = invoke("issues.get", "invalid_arguments")
            repeated = invoke("issues.get", "invalid_arguments", previous=bad)
            invoke("issues.get", "ok", id="OPS-42", previous=repeated)
            invoke("issues.get", "denied", id="forbidden")
            invoke("issues.get", "tool_error", id="text-only")
            invoke("issues.get", "tool_error", id="unknown-error")
            invoke("issues.get", "rate_limited", id="limited")
            invoke("issues.get", "not_found", id="unknown")
            invoke("extra.slow_write", "upstream_timeout", stage="transport")
    eventually(lambda: len(audit) == len(rows))
    time.sleep(1.3)
    assert len(rows) == len({r["request"] for r in rows}) == len(audit) == 26
    for r in rows:
        entry = audit[r["request"]]
        assert entry["principal"] == r["subject"] and entry["issuer"] == "demo"
        assert entry["tool"] == r["tool"] and entry["dropped"] == 0
        assert (entry["event"]["failure"] or "ok") == r["result"]
        assert entry["event"]["stage"] == r["stage"]
        assert entry["event"]["attempts"] == int(r["stage"] != "authorization")
    assert corrections == {"changed": 2, "changed_succeeded": 2, "unchanged_failed": 2}
    assert sum(r["predecessor"] is not None for r in rows) == 4
    assert all(
        v not in json.dumps(audit)
        for v in ("OPS-42", "B-17", "private-marker", "unit-tests")
    )
    upstream = Counter(
        ".".join(json.loads(line)) for line in events.read_text().splitlines()
    )
    assert upstream == Counter(r["tool"] for r in rows if r["stage"] != "authorization")
    return {**summarize(rows), "corrections": corrections, "upstream": upstream}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        print(json.dumps(exercise(Path(tmp), stack), indent=2))
