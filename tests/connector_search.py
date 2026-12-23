"""Check discovery against real connector definitions, without connecting to data stores."""

import argparse
import contextlib
import copy
import hashlib
import json
import socket
import tempfile
from pathlib import Path

import yaml
from http_demo import ROOT, Client, start
from sidecar import Sidecar, eventually, stop

WRITES = {"cache.set", "cache.delete", "db.insert", "db.update", "db.delete"}
CASES = {
    "cache": (
        "redis",
        "缓存",
        {"get": "读取", "set": "写入", "ttl": "有效期", "delete": "删除"},
    ),
    "db": (
        "mysql",
        "数据库",
        {
            "query": "查询",
            "schema": "表结构",
            "insert": "插入",
            "update": "修改",
            "delete": "删除",
        },
    ),
    "journal": ("loki", "loki", {"query": "查询日志", "services": "服务列表"}),
    "index": (
        "elasticsearch",
        "elasticsearch",
        {"query": "查询日志", "services": "服务列表"},
    ),
}


def samples():
    for source, (name, zh, actions) in CASES.items():
        for action, translated in actions.items():
            for resource, verb in ((name, action), (zh, translated)):
                yield source + "." + action, {"resource": resource, "action": verb}


def config(host):
    def parse(filename):
        return yaml.safe_load((ROOT / "examples" / filename).read_text())["sources"]

    sources = parse("dev.yaml")
    for filename, name in (("logs.yaml", "journal"), ("indexed-logs.yaml", "index")):
        source = parse(filename)["logs"]
        source["backend"]["url"] = "http://" + host
        source["backend"].pop("authorization_env", None)
        sources[name] = source
    allowed = {name for name, _ in samples()}

    def grant(member, tools):
        return {
            "members": [{"issuer": "demo", "subject": member}],
            "allow": sorted(tools),
        }

    return {
        "version": 1,
        "sources": sources,
        "roles": {
            "staff": grant("developer", allowed),
            "reader": grant("guest", allowed - WRITES),
        },
    }


def search(client, **args):
    reply = client.call("search_capabilities", **args)
    if "error_type" in reply:
        raise ValueError(reply["error_type"])
    return reply


def measure(client, *, check=False):
    counts = {"queries": 0, "only_target": 0, "top5": 0, "partial": 0}
    for name, args in samples():
        reply = search(client, **args)
        hits = [item["name"] for item in reply["matches"]]
        counts["queries"] += 1
        counts["only_target"] += int(hits == [name] and reply["total"] == 1)
        counts["top5"] += int(name in hits)
        counts["partial"] += int(reply.get("partial", False))
        if check:
            assert hits == [name] and reply["total"] == 1 and not reply.get("partial")
            assert reply["matches"][0].get("may_write", False) == (name in WRITES)
            assert search(client, name=name).get("may_write", False) == (name in WRITES)
    return counts


def write_probes(client):
    """Search for fragments or qualified operations without executing a tool."""
    queries = [
        {"resource": resource, "action": action}
        for resource, action in (
            ("数据库", "禁止删除一行"),
            ("数据库", "只看数据库删除历史"),
            ("缓存", "不要删除缓存键"),
            ("缓存", "禁止写入缓存"),
            ("MySQL", "date"),
            ("MySQL", "in"),
            ("MySQL", "edit"),
            ("Redis", "del"),
            ("cache", "deleted"),
            ("db", "inserting"),
        )
    ]
    queries.extend({"query": term} for term in ("db.up", "elete", "reset Redis"))
    replies = [search(client, **q) for q in queries]
    replies.extend(search(client, queries=[queries[0], queries[2]])["results"])
    offered = [
        sorted(t["name"] for t in reply["matches"] if t["name"] in WRITES)
        for reply in replies
    ]
    return {
        "lookups": len(replies),
        "with_declared_writes": sum(map(bool, offered)),
        "write_candidates": sum(map(len, offered)),
    }


def verify_read_only(side, direct):
    assert set(direct.tools()) == {t for t, _ in samples()} - WRITES
    for name in WRITES:
        assert search(side, name=name)["total"] == 0
        assert side.run(name)["error_type"] == "denied"
        assert direct.call(name)["error_type"] == "denied"
    for _, args in samples():
        assert all(row["name"] not in WRITES for row in search(side, **args)["matches"])


def run(root, stack, gateway, binary, control):
    # Reserve a closed loopback port so no customer service can receive calls.
    sock = stack.enter_context(socket.socket())
    sock.bind(("127.0.0.1", 0))
    host = "127.0.0.1:" + str(sock.getsockname()[1])
    example = config(host)
    plain = copy.deepcopy(example)
    for source in plain["sources"].values():
        del source["aliases"]
    path, profile = root / "demo.json", root / "profile"
    path.write_text(json.dumps(plain))
    gateway_proc = start(
        path,
        profile,
        binary=gateway,
        GATEFINCH_MYSQL_URL=f"mysql://tester@{host}/trial",
        GATEFINCH_REDIS_URL=f"redis://{host}/",
    )
    stack.callback(stop, gateway_proc)
    direct = Client(profile, "developer").initialize()
    reader = Client(profile, "guest").initialize()
    (profile / "account").write_text("developer")
    client = Sidecar(stack, profile, binary=binary)
    old = Sidecar(stack, profile, binary=control) if control else None
    if old:
        assert old.call("doctor")["visible_tools"] == 13
    assert client.call("doctor")["visible_tools"] == 13
    (profile / "account").write_text("guest")
    guest = Sidecar(stack, profile, binary=binary)
    assert guest.call("doctor")["visible_tools"] == 8

    def apply(settings, ready):
        candidate = root / "next.json"
        candidate.write_text(json.dumps(settings))
        candidate.replace(path)
        eventually(ready, 12)

    def ready(side):
        return search(side, resource="数据库", action="表结构")["total"] == 1

    result = {"without_aliases": measure(client)}
    if old:
        result["previous_without_aliases"] = measure(old)
    apply(example, lambda: ready(client) and ready(guest) and (not old or ready(old)))
    result["with_aliases"] = measure(client, check=True)
    result["ambiguous"] = write_probes(client)
    assert result["ambiguous"]["write_candidates"] == 0
    if old:
        result["previous_with_aliases"] = measure(old)
        result["previous_ambiguous"] = write_probes(old)
    verify_read_only(guest, reader)
    incomplete = (
        ("redis", "drop"),
        ("mysql", "drop"),
        ("cache", "truncate"),
        ("postgresql", "query"),
        ("mongodb", "delete"),
    )
    for resource, action in incomplete:
        reply = search(client, resource=resource, action=action)
        assert not reply["total"] or (reply["partial"] and reply["hint"])
        assert not any(item["name"] in WRITES for item in reply["matches"])
    result["no_declared_writes_on_partial"] = len(incomplete)
    production = copy.deepcopy(example)
    for name in ("cache", "db"):
        production["sources"][name]["backend"].update(
            environment="production", write=False
        )
    apply(production, lambda: not search(client, name="cache.set").get("name"))
    verify_read_only(client, direct)
    apply(example, lambda: search(client, name="cache.set").get("name") == "cache.set")
    assert measure(client, check=True) == result["with_aliases"]
    apply(plain, lambda: not ready(client))
    assert measure(client) == result["without_aliases"]
    result["denied_per_read_only_identity_and_route"] = len(WRITES)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", type=Path, default=ROOT / "target/debug/gatefinch")
    parser.add_argument(
        "--sidecar", type=Path, default=ROOT / "target/debug/gatefinch-sidecar"
    )
    parser.add_argument("--control", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        hashes = {
            name: hashlib.sha256(path.read_bytes()).hexdigest()
            for name, path in vars(args).items()
            if path
        }
        result = run(Path(tmp), stack, args.gateway, args.sidecar, args.control)
        print(
            json.dumps(
                {
                    "mode": "local_discovery_no_model_no_databases",
                    "sha256": hashes,
                    **result,
                },
                indent=2,
            )
        )
