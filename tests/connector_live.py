"""Run bilingual discovery through real disposable Redis and MySQL processes."""

import argparse
import contextlib
import copy
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import threading
from collections import Counter
from pathlib import Path

import yaml
from connector_search import samples, search
from disposable_db import READS, WRITES, config, initialize
from http_demo import ROOT, Client, start
from sidecar import Sidecar, eventually, stop

EXAMPLE = ROOT / "examples/dev.yaml"
KEY = "demo:connector-live"
MARKER = "private-marker-中文"
ROW = {"table": "items", "key": 73}


def discover(side):
    names = {}
    hits = Counter()
    for target, query in samples():
        if target not in READS + WRITES:
            continue
        reply = search(side, **query)
        assert reply["total"] == 1 and not reply.get("partial")
        (hit,) = reply["matches"]
        assert hit["name"] == target
        assert hit.get("may_write", False) == (target in WRITES)
        detail = search(side, name=hit["name"])
        assert detail["name"] == target and detail["inputSchema"]["type"] == "object"
        assert detail.get("may_write", False) == (target in WRITES)
        names[target] = detail["name"]
        hits[target] += 1
    assert hits == Counter({name: 2 for name in READS + WRITES})
    return names, sum(hits.values())


def exercise(root, stack, env, gateway, sidecar):
    path, profile = root / "demo.json", root / "profile"
    dev = yaml.safe_load(EXAMPLE.read_text())
    expected = config()
    if {k: v["backend"] for k, v in dev["sources"].items()} != {
        k: v["backend"] for k, v in expected["sources"].items()
    }:
        raise ValueError("example must match the two disposable backends")
    dev["roles"] = expected["roles"]

    def install(settings):
        candidate = path.with_suffix(".next")
        candidate.write_text(json.dumps(settings))
        candidate.replace(path)

    install(dev)
    proc = start(path, profile, binary=gateway, **env)
    stack.callback(stop, proc)
    logs = []
    rejected = threading.Event()

    def drain():
        for line in proc.stderr:
            logs.append(line)
            if "reload rejected" in line:
                rejected.set()

    thread = threading.Thread(target=drain, daemon=True)
    thread.start()

    def connect(subject, tools):
        direct = Client(profile, subject).initialize()
        assert set(direct.tools()) == set(tools)
        (profile / "account").write_text(subject)
        side = Sidecar(stack, profile, binary=sidecar)
        assert side.call("open_login")["subject"] == subject
        assert side.call("doctor")["visible_tools"] == len(tools)
        return direct, side

    reader, guest = connect("guest", READS)
    direct, side = connect("developer", READS + WRITES)
    saved, hits = discover(side)
    used = set()

    def run(target, **args):
        result = side.run(saved[target], **args)
        assert "error_type" not in result, target
        used.add(target)
        return result

    def unchanged(call):
        assert call("db.query", **ROW)["rows"] == [{"id": "73", "title": MARKER}]
        assert not call("db.query", table="items", key=74)["rows"]
        assert call("cache.get", key=KEY)["value"] == MARKER

    assert run("db.schema")["tables"]["items"]["primary_key"] == "id"
    assert (
        run("db.insert", table="items", values={"id": 73, "title": "before"})[
            "affected_rows"
        ]
        == 1
    )
    assert direct.call("db.query", **ROW)["rows"] == [{"id": "73", "title": "before"}]
    assert run("db.update", **ROW, values={"title": MARKER})["affected_rows"] == 1
    assert run("cache.set", key=KEY, value=MARKER, ttl_seconds=300)["stored"]
    assert 0 < run("cache.ttl", key=KEY)["ttl_seconds"] <= 300
    unchanged(run)
    unchanged(reader.call)

    writes = {
        "db.insert": {"table": "items", "values": {"id": 74, "title": "blocked"}},
        "db.update": {**ROW, "values": {"title": "blocked"}},
        "db.delete": ROW,
        "cache.set": {"key": KEY, "value": "blocked", "ttl_seconds": 300},
        "cache.delete": {"key": KEY},
    }
    assert set(writes) == set(WRITES)
    denied = {}

    def deny(subject, client, proxy, phase):
        # Use the saved names before asking either client to refresh its catalog.
        for route in ("sidecar", "direct"):
            for target, args in writes.items():
                params = {"name": saved[target], "arguments": args}
                if route == "sidecar":
                    reply = proxy.request(
                        "tools/call", {"name": "run", "arguments": params}
                    )
                else:
                    reply = client.send("tools/call", params)
                result = reply["structuredContent"]
                request = reply["_meta"]["gatefinch/requestId"]
                assert (
                    result["error_type"] == "denied"
                    and result["stage"] == "authorization"
                )
                assert result["request_id"] == request and request not in denied
                denied[request] = (subject, route, phase)
        for name in WRITES:
            assert search(proxy, name=name)["total"] == 0
        unchanged(client.call)
        unchanged(proxy.run)

    deny("guest", reader, guest, "guest")
    readonly = copy.deepcopy(dev)
    for source in readonly["sources"].values():
        source["backend"].update(environment="production", write=False)
    install(readonly)
    # Observe the commit out-of-band. Keep both developer clients untouched.
    eventually(lambda: any("installed revision" in line for line in logs))
    deny("developer", direct, side, "production")
    assert set(direct.tools()) == set(READS)

    invalid = copy.deepcopy(dev)
    invalid["sources"]["db"]["aliases"]["unknown_tool"] = ["invalid"]
    install(invalid)
    assert rejected.wait(6)
    assert set(direct.tools()) == set(READS)
    deny("developer", direct, side, "rejected_reload")
    install(dev)
    eventually(lambda: set(direct.tools()) == set(READS + WRITES))
    eventually(lambda: search(side, name="cache.delete").get("name") == "cache.delete")
    assert discover(side) == (saved, hits)
    assert run("db.delete", **ROW)["affected_rows"] == 1
    assert run("cache.delete", key=KEY)["deleted"] == 1
    assert not direct.call("db.query", **ROW)["rows"]
    assert direct.call("cache.get", key=KEY)["error_type"] == "not_found"
    assert used == set(saved)

    def audit():
        return [json.loads(line) for line in logs[:] if line.startswith("{")]

    eventually(
        lambda: (
            len([a for a in audit() if a.get("event", {}).get("failure") == "denied"])
            >= len(denied)
        )
    )
    stop(proc)
    thread.join(timeout=4)
    assert not thread.is_alive()
    assert all(value not in "".join(logs) for value in [KEY, MARKER, *env.values()])
    counts = Counter()
    phases = Counter()
    attempts = 0
    for entry in audit():
        event = entry.get("event", {})
        if event.get("failure") == "denied":
            subject, route, phase = denied.pop(event["request_id"])
            assert entry["principal"] == subject and entry["issuer"] == "demo"
            assert event["stage"] == "authorization" and entry["dropped"] == 0
            counts[f"{subject}_{route}"] += 1
            phases[phase] += 1
            attempts += event["attempts"]
    assert not denied and attempts == 0
    assert phases == {"guest": 10, "production": 10, "rejected_reload": 10}
    return {
        "initial_unique_queries": hits,
        "restored_unique_queries": hits,
        "executed_tools": sorted(used),
        "denials_by_identity_and_route": dict(counts),
        "denials_by_phase": dict(phases),
        "denied_dispatch_attempts": attempts,
        "invalid_reload_retained_read_only": True,
        "verified_cleanup": True,
    }


def version(program, *args):
    output = subprocess.check_output(
        [program, *args, "--version"], timeout=90, text=True
    )
    return re.search(r"(?:Ver |v=)([0-9.]+)", output).group(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mysqld", type=Path)
    parser.add_argument("--redis", type=Path, default=shutil.which("redis-server"))
    parser.add_argument("--gateway", type=Path, default=ROOT / "target/debug/gatefinch")
    parser.add_argument(
        "--sidecar", type=Path, default=ROOT / "target/debug/gatefinch-sidecar"
    )
    args = parser.parse_args()
    if not args.redis:
        parser.error("redis-server is required")
    with (
        tempfile.TemporaryDirectory(prefix="gfdb-", dir="/tmp") as tmp,
        contextlib.ExitStack() as stack,
    ):
        root = Path(tmp)
        mysql, redis = args.mysqld.resolve(), args.redis.resolve()
        report = {
            "mode": "loopback_disposable_databases_no_model",
            "mysql": version(mysql, "--no-defaults"),
            "redis": version(redis),
            "sha256": {
                name: hashlib.sha256(path.read_bytes()).hexdigest()
                for name, path in (
                    ("gateway", args.gateway),
                    ("sidecar", args.sidecar),
                    ("example", EXAMPLE),
                )
            },
        }
        env = initialize(stack, root, mysql, redis)
        report.update(exercise(root, stack, env, args.gateway, args.sidecar))
    print(json.dumps(report, indent=2))
