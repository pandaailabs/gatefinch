"""Replay rc.10 first searches before and after a live alias change, without a model."""

import argparse
import contextlib
import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path

from codex_paired_report import report
from eval_fixture import DOMAINS, record, setup
from http_demo import ROOT
from replay_search import ALIASES
from search_regression import steps
from sidecar import eventually

ADDED = {"errors": "报错", "owner": "维护人"}
PROBES = {"errors": "故障报错", "owner": "日常维护人"}


def names(call, **query):
    reply = call("search_capabilities", **query)
    if "name" in reply:
        return [reply["name"]]
    return [item["name"] for item in reply["matches"]][:5]


def load(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    expected = report(rows, fresh=True)["sidecar"]["first_top5"]
    sample = [
        (target, item)
        for row in rows
        if row["mode"] == "sidecar" and row["task"]
        for target, item in steps(row)
    ]
    assert all(item is not None for _, item in sample)
    assert sum(target in item["top5"] for target, item in sample) == expected
    return sample


def measure(call, sample, control=False):
    ranks = []
    for target, item in sample:
        hits = names(call, **item["search"])
        if control and hits != item["top5"]:
            raise ValueError("original top five could not be reproduced")
        ranks.append(hits.index(target) + 1 if target in hits else 0)
    return ranks


def change(config, data, gateway, ready):
    candidate = config.with_suffix(".next")
    candidate.write_text(json.dumps(data))
    subprocess.run([gateway, candidate, "--check"], check=True, capture_output=True)
    start = time.monotonic()
    candidate.replace(config)
    eventually(ready)
    return round(time.monotonic() - start, 3)


def replay(root, stack, gateway, sidecar):
    samples = {
        mode: load(ROOT / "docs/experiments" / f"codex-rc10{suffix}.jsonl")
        for mode, suffix in [("default", ""), ("combined", "-reads")]
    }
    routes = setup(root, stack, sidecar, action_aliases=ALIASES, gateway_binary=gateway)
    direct = routes["direct"][0]
    call = routes["sidecar"][0]
    before = {key: measure(call, sample, True) for key, sample in samples.items()}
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
    scores = {}
    for key, sample in samples.items():
        old, new = before[key], measure(call, sample)
        pairs = list(zip(old, new, strict=True))
        scores[key] = {
            "steps": len(pairs),
            "top5_before": sum(map(bool, old)),
            "top5_after": sum(map(bool, new)),
            "gained": sum(not a and bool(b) for a, b in pairs),
            "rank_drops": sum(bool(a) and (not b or b > a) for a, b in pairs),
        }
        assert not scores[key]["rank_drops"]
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
    for key, sample in samples.items():
        assert measure(call, sample, True) == before[key]
    return {
        "mode": "post_hoc_replay_no_model",
        "aliases_added_per_source": ADDED,
        "recorded_queries": scores,
        "synthetic_action_probes": len(DOMAINS) * len(PROBES),
        "observed_seconds": {"add": elapsed, "revoke": revoked, "restore": restored},
        "denied_after_revocation": ["direct", "sidecar"],
        "original_top5_restored": True,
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
