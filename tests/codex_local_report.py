"""Check real llama-server counts and paired inputs before scoring local Codex tasks."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from codex_local import instructions
from codex_meter import rounds
from codex_paired_report import MODES, TASKS, TRIALS, report, validate
from codex_report import score
from codex_snapshot import sha
from replay_search import ALIASES
from vocabulary_cases import resources_for


def contribution(row):
    first = row["initial"]
    n, base = first["with_bench"], first["without_bench"]
    mode = row["mode"]
    if (
        type(n) is not int
        or type(base) is not int
        or not 0 < base <= n
        or (n == base) != (mode == "none")
        or first["definitions"] != {"none": 0, "direct": 200, "sidecar": 5}[mode]
        or first["open_input"] is not (True if mode == "sidecar" else None)
    ):
        raise ValueError("invalid initial tool exposure")
    samples = rounds(row["samples"], row["usage"])
    if not samples or len(samples) > 9 or samples[0][0] != n:
        raise ValueError("model usage differs from tokenized first request or totals")
    if row["state"] == "round_limit" and len(samples) != 9:
        raise ValueError("incomplete capped session")
    return n - base


def after_result(row):
    """Count MCP calls after the final correct lookup, even if the CLI failed."""
    trace = row["trace"]
    for i in range(1, len(trace) + 1):
        _, metrics = score(dict(row, trace=trace[:i]))
        if metrics["completed_steps"] == metrics["steps"]:
            return len(trace) - i
    return None


def paired_usage(data):
    """Keep the all-task totals primary. Compare jointly successful pairs separately."""
    shared = {m: Counter() for m in MODES}
    trailing = {m: Counter() for m in MODES}
    for t in TRIALS:
        for task in TASKS:
            pair = {m: data[t, m, task] for m in MODES}
            both = all(score(r)[1]["success"] for r in pair.values())
            for mode, row in pair.items():
                extra = after_result(row)
                if extra is not None:
                    trailing[mode].update(
                        reached_answer=1,
                        continued=extra > 0,
                        later_calls=extra,
                        continued_and_failed=extra > 0 and not score(row)[1]["success"],
                    )
                if both:
                    shared[mode].update(
                        tasks=1,
                        input_tokens=row["usage"]["input_tokens"],
                        model_rounds=len(row["samples"]),
                        calls=len(row["trace"]),
                    )
    return {"both_succeeded_usage": shared, "after_result": trailing}


def local_report(rows):
    vocabulary = bool(rows) and rows[0].get("suite") == "vocabulary"
    selection = {"fresh": not vocabulary, "vocabulary": vocabulary}
    data = validate(rows, **selection)
    if {r["model"] for r in rows} != {"Qwen3.5-4B-Q4_K_M"}:
        raise ValueError("unexpected local model")
    costs = {k: contribution(r) for k, r in data.items()}
    result = report(rows, **selection)
    result.update(paired_usage(data))
    if not result.get("inputs", {}).get("instructions"):
        raise ValueError("missing pinned inputs")
    if vocabulary:
        resources = resources_for(result["inputs"], ALIASES)
        if resources:
            guides = {sha(instructions(False, step_resources=True).encode()): False}
            if any(
                not isinstance(r.get("outside_sha256"), str)
                or not re.fullmatch("[0-9a-f]{64}", r["outside_sha256"])
                for r in rows
            ):
                raise ValueError("missing first request fingerprint")
            result["step_resources"] = resources
        else:
            guides = {sha(instructions(on).encode()): on for on in (False, True)}
        digest = result["inputs"]["instructions"]
        if digest not in guides:
            raise ValueError("unexpected local lookup instructions")
        result["inline_guide"] = guides[digest]
    result["source"] = "codex_cli_local_llama_server"
    result["cli_reconciled"] = sum(r["cli_reconciled"] is True for r in rows)
    result["states"] = dict(Counter(r["state"] for r in rows))
    result["states_without_cli_totals"] = dict(
        Counter(r["state"] for r in rows if not r["cli_reconciled"])
    )
    for m in MODES:
        traces = [r["trace"] for r in rows if r["mode"] == m and r["task"]]
        result[m]["empty_run_arguments"] = sum(
            e.get("empty_arguments") is True for trace in traces for e in trace
        )
        result[m]["invalid_arguments"] = sum(
            e.get("error") == "invalid_arguments" for trace in traces for e in trace
        )
    reductions = []
    for t in TRIALS:
        seen = set()
        for task in (0, *TASKS):
            d, s = (data[t, m, task] for m in MODES)
            if d["initial"]["without_bench"] != s["initial"]["without_bench"] or (
                result.get("step_resources")
                and d["outside_sha256"] != s["outside_sha256"]
            ):
                raise ValueError("paired first inputs differ outside bench tools")
            if result.get("step_resources"):
                if d["outside_sha256"] in seen:
                    raise ValueError("reused first request fingerprint within trial")
                seen.add(d["outside_sha256"])
            direct, sidecar = (costs[t, m, task] for m in MODES)
            reductions.append((direct - sidecar) / direct)
    result["tool_definition_tokens"] = {
        m: sorted({n for (_, mode, _), n in costs.items() if mode == m}) for m in MODES
    }
    result["minimum_tool_reduction_pct"] = round(100 * min(reductions), 2)
    result["paired_without_bench"] = len(reductions)
    # Provider results retain failed/capped generations even if the CLI did not
    # finish. Keep the stricter cross-check explicit for release decisions.
    result["criteria"].update(
        tool_definitions_reduced_80pct=min(reductions) >= 0.8,
        all_cli_totals_match=result["cli_reconciled"] == len(rows),
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    stats = local_report(
        [json.loads(line) for line in args.path.read_text().splitlines()]
    )
    print(json.dumps(stats, indent=2))
    if args.check and not all(stats["criteria"].values()):
        raise SystemExit(1)
