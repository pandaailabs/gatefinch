"""Exercise alias updates, revocation and rollback with an isolated catalog."""

import argparse
import contextlib
import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path

from catalog_fixture import DOMAINS, record, setup
from http_demo import ROOT
from sidecar import eventually

ALIASES = {"errors": ["失败"], "owner": ["维护者"]}
ADDED = {"errors": "报错", "owner": "维护人"}
PROBES = {"errors": "故障报错", "owner": "日常维护人"}


def names(call, **query):
    reply = call("search_capabilities", **query)
    if "name" in reply:
        return [reply["name"]]
    return [item["name"] for item in reply["matches"]][:5]


def change(config, data, gateway, ready):
    candidate = config.with_suffix(".next")
    candidate.write_text(json.dumps(data))
    subprocess.run([gateway, candidate, "--check"], check=True, capture_output=True)
    start = time.monotonic()
    candidate.replace(config)
    eventually(ready)
    return round(time.monotonic() - start, 3)


def replay(root, stack, gateway, sidecar):
    routes = setup(root, stack, sidecar, action_aliases=ALIASES, gateway_binary=gateway)
    direct = routes["direct"][0]
    call = routes["sidecar"][0]
    config = root / "work.json"
    original = json.loads(config.read_text())
    updated = json.loads(config.read_text())
    for source in updated["sources"].values():
        for action, term in ADDED.items():
            source["aliases"][action].append(term)

    def probe():
        return names(call, resource="主机", action=PROBES["owner"])

    assert not probe()
    elapsed = change(config, updated, gateway, lambda: probe() == ["hosts.owner"])
    for source, label in DOMAINS.items():
        for action, term in PROBES.items():
            assert names(call, resource=label, action=term) == [f"{source}.{action}"]

    def read(name):
        key = "ALIAS-34"
        a = direct(name, id=key)
        b = call("run", name=name, arguments={"id": key})
        return a, b

    target = "hosts.owner"
    assert read(target) == (record(target, "ALIAS-34"),) * 2
    updated["roles"]["staff"]["allow"].remove(target)
    revoked = change(config, updated, gateway, lambda: not probe())
    assert not names(call, name=target)
    assert not names(call, source="hosts", query="维护人")
    assert all(result["error_type"] == "denied" for result in read(target))
    assert names(call, resource="主机", action=PROBES["errors"]) == ["hosts.errors"]
    restored = change(config, original, gateway, lambda: names(call, name=target))
    assert not probe()
    return {
        "mode": "loopback_alias_reload",
        "aliases_added_per_source": ADDED,
        "synthetic_action_probes": len(DOMAINS) * len(PROBES),
        "observed_seconds": {"add": elapsed, "revoke": revoked, "restore": restored},
        "denied_after_revocation": ["direct", "sidecar"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["gatefinch", "gatefinch-sidecar"]:
        parser.add_argument(
            "--" + name, type=Path, default=ROOT / "target/debug" / name
        )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        binaries = [args.gatefinch.resolve(), args.gatefinch_sidecar.resolve()]
        hashes = {b.name: hashlib.sha256(b.read_bytes()).hexdigest() for b in binaries}
        result = replay(Path(tmp), stack, *binaries)
        assert all(
            hashlib.sha256(b.read_bytes()).hexdigest() == hashes[b.name]
            for b in binaries
        )
        print(json.dumps({"sha256": hashes, **result}, indent=2, ensure_ascii=False))
