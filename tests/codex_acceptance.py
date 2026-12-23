"""Evaluate initial input according to observed tool loading. Never infer it from token counts."""

import argparse
import json
from pathlib import Path

from codex_local_report import local_report
from codex_meter import rounds
from codex_paired_report import MODES, TASKS, TRIALS, report, validate
from codex_snapshot import check_inputs


def deferred_catalog(probe, model):
    if (
        not probe
        or probe["source"] != "loopback_simulation"
        or probe["model_turns"] != 0
        or probe["model_label"] != model
        or not probe["codex"]
    ):
        raise ValueError("missing or mismatched discovery observation")
    for mode, n in [("none", 0), ("direct", 200), ("sidecar", 5)]:
        route = probe["routes"][mode]
        if (
            route.get("initial_tools_equal_control") is not True
            or route.get("developer_text_equal_without_marker") is not True
            or route.get("initial_namespace_markers") != int(n > 0)
            or route.get("verified_deferred_names") != n
            or "verified_inline_definitions" in route
        ):
            raise ValueError("deferred loading not demonstrated")
    return check_inputs([probe])


def deferred_comparison(rows, probe):
    suite = rows[0]["suite"]
    flags = {
        "fresh": suite == "fresh",
        "three_way": suite == "three_way",
        "vocabulary": suite == "vocabulary",
    }
    data = validate(rows, **flags)
    stats = report(rows, **flags)
    measured = stats.get("inputs")
    observed = deferred_catalog(probe, stats["model"])
    if bool(observed) != bool(measured):
        raise ValueError("cannot combine pinned and unpinned records")
    if measured and measured["client"] != probe["codex"]:
        raise ValueError("different CLI versions")
    if observed and (
        observed["client"] != probe["codex"] or (measured and observed != measured)
    ):
        raise ValueError("different programs, instructions or catalogs")
    pairs = []
    calibrations = []
    modes = (*MODES, "fastmcp") if flags["three_way"] else MODES
    for trial in TRIALS:
        for task in (0, *TASKS):
            inputs = {}
            for mode in modes if task else ("none", *modes):
                row = data[trial, mode, task]
                counts = rounds(row["samples"], row["usage"])
                if not counts or counts[0][0] <= 0:
                    raise ValueError("incomplete first-request measurement")
                if not task and (
                    row["state"] != "completed"
                    or row["clean"] is not True
                    or len(counts) != 1
                ):
                    raise ValueError("invalid single-request calibration")
                inputs[mode] = counts[0][0]
            delta = inputs["sidecar"] - inputs["direct"]
            if task:
                pairs.append(delta)
            else:
                calibrations.append(delta)
    return stats, {
        "loading": "deferred",
        "tool_definition_reduction_pct": None,
        "calibration_deltas": calibrations,
        "paired_tasks": len(pairs),
        "equal_first_input": pairs.count(0),
        "larger_first_input": sum(d > 0 for d in pairs),
        "largest_delta": max(pairs),
        "pinned_comparison": bool(observed and measured),
        "first_request_passed": max(pairs + calibrations) <= 0,
    }


def evaluate(rows, probe=None):
    if not rows:
        raise ValueError("missing real model measurements")
    if any("initial" in r for r in rows):
        if probe is not None or not all("initial" in r for r in rows):
            raise ValueError("inline measurements cannot use a discovery override")
        stats = local_report(rows)
        initial = {
            "loading": "inline",
            "pinned_comparison": True,
            "tool_definition_reduction_pct": stats["minimum_tool_reduction_pct"],
            "first_request_passed": stats["criteria"]["tool_definitions_reduced_80pct"],
        }
    else:
        stats, initial = deferred_comparison(rows, probe)
    original = stats["criteria"]
    criteria = {
        "first_request": initial["first_request_passed"],
        "first_top5_90pct": original["first_top5_90pct"],
        "success_within_5pp": original["success_within_5pp"],
        # A zero MCP delta invalidates the old percentage, not the counters.
        # The deferred path has already checked each request and calibration.
        "complete_metering": initial["loading"] == "deferred"
        or original["complete_metering"],
    }
    if "all_cli_totals_match" in original:
        criteria["all_cli_totals_match"] = original["all_cli_totals_match"]
    return {
        "model": stats["model"],
        "inputs": stats.get("inputs"),
        "first_request": initial,
        "original_criteria": original,
        "criteria": criteria,
        "observed_thresholds_met": all(criteria.values()),
        "verified_for_pinned_inputs": all(criteria.values())
        and initial["pinned_comparison"],
        **{mode: stats[mode] for mode in MODES},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--discovery", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = evaluate(
        [json.loads(line) for line in args.data.read_text().splitlines()],
        json.loads(args.discovery.read_text()) if args.discovery else None,
    )
    print(json.dumps(result, indent=2))
    if args.check and not result["observed_thresholds_met"]:
        raise SystemExit(1)
