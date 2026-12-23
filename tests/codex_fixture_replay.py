"""Check fresh and vocabulary paired traces against local Gateway builds without a model."""

import argparse
import contextlib
import hashlib
import json
import tempfile
from pathlib import Path

import vocabulary_cases as vocabulary
from codex_paired_report import validate
from eval_fixture import record, setup
from replay_search import ALIASES


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def check_lookup(call, event):
    if "pair" in event:
        expected = event["pair"]
        response = call(event["tool"], queries=[e["search"] for e in expected])
        actual = response["results"]
    else:
        expected = [event]
        actual = [call(event["tool"], **event["search"])]
    for entry, reply in zip(expected, actual, strict=True):
        hits = (
            [reply["name"]]
            if "name" in reply
            else [t["name"] for t in reply["matches"]][:5]
        )
        if hits != entry["top5"]:
            raise ValueError("search order differs from recorded top five")
    return len(expected)


def missing_search_input(row, event):
    # The compact recorder keeps only selected fields. An empty projection
    # cannot reconstruct a rejected query or its original invalid arguments.
    return (
        row["mode"] == "sidecar"
        and event["tool"] == "search_capabilities"
        and event["status"] == "failed"
        and event.get("error") == "invalid_arguments"
        and event.get("search") == {}
        and event.get("top5") == []
        and "pair" not in event
    )


def run(rows, binary, sidecar, *, allow_partial=False):
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        term_test = rows[0]["suite"] == "vocabulary"
        aliases = vocabulary.aliases(ALIASES) if term_test else ALIASES
        resources = (
            vocabulary.resources_for(rows[0]["inputs"], ALIASES) if term_test else None
        )
        routes = setup(
            Path(tmp),
            stack,
            sidecar,
            action_aliases=aliases,
            gateway_binary=binary,
            resources=resources,
        )
        direct, tools = routes["direct"]
        side = routes["sidecar"][0]
        catalog = {t["name"]: [t["description"], t["inputSchema"]] for t in tools}
        if term_test:
            vocabulary.verify_aliases(tools, ALIASES, resources)
            if fingerprint(catalog) != rows[0]["inputs"]["catalog"]:
                raise ValueError("catalog differs from recorded experiment")
        replies = {}
        for name in sorted(catalog):
            key = "PROBE-10"
            a = direct(name, id=key)
            b = side("run", name=name, arguments={"id": key})
            if a != b or a != record(name, key):
                raise ValueError("unexpected synthetic reply")
            replies[name] = a
        business = searches = lookups = diagnostics = 0
        excluded = []
        for row in rows:
            if not row["task"]:
                continue
            for index, event in enumerate(row["trace"], 1):
                if allow_partial and missing_search_input(row, event):
                    excluded.append(
                        {
                            "trial": row["trial"],
                            "task": row["task"],
                            "event": index,
                            "error": event["error"],
                            "reason": "missing_search_arguments",
                        }
                    )
                    continue
                if event["status"] != "completed" or "error" in event:
                    raise ValueError("failed events require a separate fault fixture")
                if event["tool"] in {"doctor", "status"} and row["mode"] == "sidecar":
                    # Only success is recorded in the compact trace. Verify the
                    # live diagnostic against our isolated, signed-in fixture.
                    info = side(event["tool"])
                    if event["tool"] == "doctor":
                        if info.get("protocol") != "ok" or info.get(
                            "visible_tools"
                        ) != len(catalog):
                            raise ValueError("unexpected diagnostic result")
                        info = info["session"]
                    if not info["logged_in"] or info["subject"] != "developer":
                        raise ValueError("unexpected replay session")
                    diagnostics += 1
                    continue
                if event["tool"] == "search_capabilities" and row["mode"] == "sidecar":
                    searches += 1
                    lookups += check_lookup(side, event)
                    continue
                name, key = event["name"], event["key"]
                if event["tool"] != ("run" if row["mode"] == "sidecar" else name):
                    raise ValueError("inconsistent business tool name")
                if name not in catalog:
                    raise ValueError("tool outside the synthetic catalog")
                result = (
                    direct(name, id=key)
                    if row["mode"] == "direct"
                    else side("run", name=name, arguments={"id": key})
                )
                if (
                    result != record(name, key)
                    or result["id"] != event["returned_id"]
                    or result["value"] != event["value"]
                    or result.get("related", {}).get("id") != event["related"]
                ):
                    raise ValueError("business result differs from trace")
                business += 1
        return {
            "tools": len(catalog),
            "catalog_sha256": fingerprint(catalog),
            "direct_and_sidecar_pairs": len(replies),
            "structured_results_sha256": fingerprint(replies),
            "business_calls": business,
            "search_calls": searches,
            "lookup_lists": lookups,
            **({"diagnostic_calls": diagnostics} if diagnostics else {}),
            **({"unreplayed_searches": excluded} if excluded else {}),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--gateway", type=Path, action="append", required=True)
    parser.add_argument("--sidecar", type=Path, required=True)
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="List rejected searches missing input fields separately in the report",
    )
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.data.read_text().splitlines()]
    term_test = bool(rows) and rows[0].get("suite") == "vocabulary"
    validate(rows, fresh=not term_test, vocabulary=term_test)
    with tempfile.TemporaryDirectory() as tmp:
        builds = {}
        for i, binary in enumerate([args.sidecar, *args.gateway]):
            # Copy each binary once before starting servers. Hash exactly those bytes.
            snapshot = Path(tmp) / str(i)
            snapshot.write_bytes(binary.read_bytes())
            snapshot.chmod(0o700)
            digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
            if i == 0:
                sidecar, side_digest = snapshot, digest
            elif digest in builds:
                raise ValueError("duplicate gateway")
            else:
                builds[digest] = run(
                    rows, snapshot, sidecar, allow_partial=args.allow_partial
                )
    if len({fingerprint(v) for v in builds.values()}) != 1:
        raise ValueError("inconsistent gateway builds")
    print(json.dumps({"sidecar_sha256": side_digest, "gateways": builds}, indent=2))


if __name__ == "__main__":
    main()
