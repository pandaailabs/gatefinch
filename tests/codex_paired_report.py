"""Score three matched Codex trials. Recompute locally without model access."""

import argparse
import json
from pathlib import Path

from codex_meter import rounds
from codex_report import score, summarize
from codex_snapshot import check_inputs
from codex_trial import MODES as THREE_MODES
from eval_fixture import NATIVE, SUITES

MODES = ("direct", "sidecar")
TRIALS = (1, 2, 3)
TASKS = range(1, len(NATIVE) + 1)


def validate(rows, *, three_way=False, fresh=False, vocabulary=False):
    modes = THREE_MODES if three_way else MODES
    if sum([fresh, three_way, vocabulary]) > 1:
        raise ValueError("incompatible sample options")
    suite = "three_way" if three_way else "fresh" if fresh else "native"
    if vocabulary:
        suite = "vocabulary"
        check_inputs(rows)
    if len(SUITES[suite]) != len(TASKS):
        raise ValueError("wrong task count")
    expected = {(t, m, n) for t in TRIALS for m in modes for n in TASKS}
    expected.update((t, m, 0) for t in TRIALS for m in ("none", *modes))
    data = {}
    for r in rows:
        k = (r["trial"], r["mode"], r["task"])
        if type(k[0]) is not int or type(k[2]) is not int or k in data:
            raise ValueError("invalid or duplicate sample")
        if r["suite"] != suite or "prelogin" in r or not r["model"]:
            raise ValueError("wrong suite or login setup")
        data[k] = r
    if data.keys() != expected or len({r["model"] for r in rows}) != 1:
        raise ValueError("incomplete or mixed comparison")
    return data


def calibration(data, measured, t, modes):
    inputs = {}
    for mode in ("none", *modes):
        key = (t, mode, 0)
        row, counts = data[key], measured[key]
        if (
            row["state"] != "completed"
            or row["clean"] is not True
            or not counts
            or len(counts) != 1
        ):
            return {"trial": t, "valid": False}
        inputs[mode] = counts[0][0]
    direct, side = (inputs[m] - inputs["none"] for m in MODES)
    valid = direct > 0 and side >= 0
    result = {
        "trial": t,
        "valid": valid,
        "input": inputs,
        "direct_delta": direct,
        "sidecar_delta": side,
        "reduction_pct": round(100 * (direct - side) / direct, 2) if valid else None,
    }

    if "fastmcp" in inputs:
        result["fastmcp_delta"] = inputs["fastmcp"] - inputs["none"]
    return result


def report(rows, *, three_way=False, fresh=False, vocabulary=False):
    data = validate(rows, three_way=three_way, fresh=fresh, vocabulary=vocabulary)
    modes = THREE_MODES if three_way else MODES
    measured = {k: rounds(r["samples"], r["usage"]) for k, r in data.items()}
    probes = [calibration(data, measured, t, modes) for t in TRIALS]
    result = {"model": rows[0]["model"], "calibration": probes}
    inputs = check_inputs(rows)
    if inputs is not None:
        result["inputs"] = inputs
    pairs = [
        (measured[t, "direct", n], measured[t, "sidecar", n])
        for t in TRIALS
        for n in TASKS
    ]
    result["paired_first_inputs"] = {
        "valid": sum(bool(a and b) for a, b in pairs),
        "equal": sum(a[0][0] == b[0][0] for a, b in pairs if a and b),
    }
    result["faster"] = {
        m: sum(
            data[t, m, n]["seconds"] < data[t, other, n]["seconds"]
            for t in TRIALS
            for n in TASKS
        )
        for m, other in (MODES, MODES[::-1])
    }
    misses = []
    for t in TRIALS:
        for n in TASKS:
            _, counts = score(data[t, "sidecar", n])
            if counts["first_top5"] < counts["steps"]:
                misses.append([t, n, counts["steps"] - counts["first_top5"]])
    result["missed_first_searches"] = misses
    for mode in modes:
        keys = [(t, mode, n) for t in TRIALS for n in TASKS]
        stats = summarize([data[k] for k in keys])
        del stats["failures"]
        stats["trials"] = []
        for trial in TRIALS:
            sub = summarize([data[k] for k in keys if k[0] == trial])
            stats["trials"].append(
                {
                    k: sub[k]
                    for k in (
                        "success",
                        "first_business",
                        "failures",
                        "timeouts",
                        "first_top5",
                    )
                    if k in sub
                }
            )
        stats["unreconciled"] = [[t, n] for t, m, n in keys if not measured[t, m, n]]
        stats["model_rounds"] = (
            None if stats["unreconciled"] else sum(len(measured[k]) for k in keys)
        )
        result[mode] = stats
    d, s = (result[m] for m in MODES)
    result["criteria"] = {
        "complete_metering": all(measured.values()) and all(p["valid"] for p in probes),
        "initial_input_reduction_80pct": all(
            p["valid"] and p["sidecar_delta"] * 5 <= p["direct_delta"] for p in probes
        ),
        "first_top5_90pct": s["first_top5"] * 10 >= s["steps"] * 9,
        "success_within_5pp": (d["success"] - s["success"]) * 20 <= d["tasks"],
    }
    if three_way or fresh or vocabulary:
        from codex_breakdown import breakdown

        result.update(breakdown(data, measured, modes))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--check", action="store_true")
    sample = parser.add_mutually_exclusive_group()
    sample.add_argument("--three-way", action="store_true")
    sample.add_argument("--fresh", action="store_true")
    sample.add_argument("--vocabulary", action="store_true")
    args = parser.parse_args()
    result = report(
        [json.loads(line) for line in args.path.read_text().splitlines()],
        three_way=args.three_way,
        fresh=args.fresh,
        vocabulary=args.vocabulary,
    )
    print(json.dumps(result, indent=2))
    if args.check and not all(result["criteria"].values()):
        raise SystemExit(1)
