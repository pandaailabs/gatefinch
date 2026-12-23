"""Offline accounting for the isolated rc.11 initialize.instructions comparison."""

import argparse
import json
import tempfile
from collections import Counter
from pathlib import Path

from codex_fixture_replay import run as replay
from codex_intro import VARIANTS
from codex_intro_proxy import NOTE
from codex_meter import rounds
from codex_read_cost import segment
from codex_report import score
from codex_snapshot import check_inputs, digest, sha
from eval_fixture import FRESH

PROXY = Path(__file__).with_name("codex_intro_proxy.py")
NOTE_HASH = sha(NOTE.encode())


def matrix(rows):
    pinned = check_inputs(rows)
    if not pinned or pinned["instructions"] is not None:
        raise ValueError("need the same pinned programs with no project guide")
    expected = {(v, index) for v in VARIANTS for index in range(len(FRESH) + 1)}
    records = {}
    proxy = digest(PROXY)
    for row in rows:
        key = variant, task = row["variant"], row["task"]
        if (
            key not in expected
            or key in records
            or type(task) is not int
            or "prelogin" in row
            or row["mode"] != "sidecar"
            or row["suite"] != "fresh"
            or type(row["trial"]) is not int
            or row["trial"] != 1
            or row["proxy"] != proxy
            or not row["model"]
            or row["model"] != rows[0]["model"]
            or row["note"] != (None if variant == "baseline" else NOTE_HASH)
        ):
            raise ValueError("duplicate, mixed or unexpected observation")
        records[key] = row
    if records.keys() != expected:
        raise ValueError("missing observation")
    return pinned, records


def lookups(items):
    totals = Counter()
    for row in items:
        schemas = set()
        for event in row["trace"]:
            if event["tool"] != "search_capabilities":
                if event["tool"] != "run":
                    totals["session_checks"] += 1
                continue
            if event["status"] != "completed" or "error" in event:
                totals["rejected_searches"] += 1
            elif "pair" in event:
                totals["paired_searches"] += 1
            elif (name := event.get("search", {}).get("name")) and event["top5"] == [
                name
            ]:
                totals["exact_names"] += 1
                totals["repeat_exact_names"] += name in schemas
                schemas.add(name)
            else:
                totals["other_single_searches"] += 1
            if event["status"] == "completed" and "error" not in event:
                totals["empty_groups"] += sum(
                    not part["top5"] for part in event.get("pair", [event])
                )
    return {
        key: totals[key]
        for key in [
            "paired_searches",
            "exact_names",
            "repeat_exact_names",
            "other_single_searches",
            "rejected_searches",
            "session_checks",
            "empty_groups",
        ]
    }


def summarize(records, variant):
    control = records[variant, 0]
    measured = rounds(control["samples"], control["usage"])
    if (
        control["state"] != "completed"
        or control["clean"] is not True
        or not measured
        or len(measured) != 1
    ):
        raise ValueError("calibration failed")
    tasks = [records[variant, n] for n in range(1, len(FRESH) + 1)]
    groups = {}
    for kind in ("exact", "natural", "same_name", "multi"):
        current = [r for r in tasks if FRESH[r["task"] - 1][0] == kind]
        groups[kind] = segment(current)
    overall = segment(tasks)
    breakdown = lookups(tasks)
    if overall["searches"] != sum(
        breakdown[k]
        for k in (
            "paired_searches",
            "exact_names",
            "other_single_searches",
            "rejected_searches",
        )
    ):
        raise ValueError("search counts disagree")
    if (
        overall["mcp_calls"]
        != overall["searches"] + overall["business_calls"] + breakdown["session_checks"]
    ):
        raise ValueError("call counts disagree")
    return {
        "calibration_input": measured[0][0],
        "overall": overall,
        "discovery": breakdown,
        "by_kind": groups,
    }


def compare(rows):
    pinned, data = matrix(rows)
    result = {variant: summarize(data, variant) for variant in VARIANTS}
    a, b = (result[v]["overall"] for v in VARIANTS)
    deltas = {}
    for key in [
        "model_rounds",
        "input_tokens",
        "uncached_input",
        "output_tokens",
        "sum_seconds",
        "mcp_calls",
    ]:
        deltas[key] = (
            round(100 * (b[key] / a[key] - 1), 2)
            if a[key] and b[key] is not None
            else None
        )
    counts = Counter()
    first = Counter()
    for index in range(1, len(FRESH) + 1):
        left, right = [data[v, index] for v in VARIANTS]
        u, v = [rounds(r["samples"], r["usage"]) for r in (left, right)]
        if score(left)[1]["success"] and score(right)[1]["success"]:
            counts["both_success"] += 1
            counts["note_faster_among_both_success"] += (
                right["seconds"] < left["seconds"]
            )
        if not u or not v:
            counts["unreconciled"] += 1
            continue
        first[v[0][0] - u[0][0]] += 1
        counts["note_fewer_rounds"] += len(v) < len(u)
        counts["rounds_equal"] += len(v) == len(u)
        counts["note_more_rounds"] += len(v) > len(u)
    return {
        "experiment": "one_paired_pass_initialize_instructions_only",
        "model": rows[0]["model"],
        "inputs": pinned,
        "proxy_sha256": digest(PROXY),
        "note_sha256": NOTE_HASH,
        "calibration_delta": result["note"]["calibration_input"]
        - result["baseline"]["calibration_input"],
        "paired_first_input_deltas": {str(k): n for k, n in sorted(first.items())},
        "pairs": {
            k: counts[k]
            for k in (
                "both_success",
                "note_faster_among_both_success",
                "unreconciled",
                "note_fewer_rounds",
                "rounds_equal",
                "note_more_rounds",
            )
        },
        "change_pct": deltas,
        **result,
    }


def verify_replay(rows, gateways, sidecar):
    pinned, _ = matrix(rows)
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        for i, path in enumerate([sidecar, *gateways]):
            binary = Path(tmp) / str(i)
            binary.write_bytes(path.read_bytes())
            binary.chmod(0o500)
            checksum = digest(binary)
            if i == 0:
                proxy = binary
                if checksum != pinned["sidecar"]:
                    raise ValueError("replay requires the recorded Sidecar")
                continue
            if checksum in results:
                raise ValueError("duplicate Gateway build")
            result = replay(rows, binary, proxy)
            if result["catalog_sha256"] != pinned["catalog"]:
                raise ValueError("different synthetic catalog")
            results[checksum] = result
    if pinned["gateway"] not in results or any(
        r != results[pinned["gateway"]] for r in results.values()
    ):
        raise ValueError("missing original Gateway or inconsistent replay")
    return {"sidecar_sha256": pinned["sidecar"], "gateways": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--gateway", type=Path, action="append")
    parser.add_argument("--sidecar", type=Path)
    args = parser.parse_args()
    if bool(args.gateway) != bool(args.sidecar):
        parser.error("supply both --gateway and --sidecar to replay")
    observations = [json.loads(line) for line in args.input.read_text().splitlines()]
    report = compare(observations)
    if args.gateway:
        report["replay"] = verify_replay(observations, args.gateway, args.sidecar)
    print(json.dumps(report, indent=2))
