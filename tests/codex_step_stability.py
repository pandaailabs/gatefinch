"""Distinguish repeated misses, mixed first searches and failures after a read."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from codex_local_report import after_result, local_report
from codex_local_search_report import first_steps
from codex_lookup_paths import EXPERIMENTS, paths, read
from codex_paired_report import MODES, TASKS, TRIALS
from codex_report import score


def distribution(samples):
    """Bin tasks or steps by how many of the three trials succeeded."""
    counts = Counter()
    for values in samples.values():
        if sorted(values) != list(TRIALS):
            raise ValueError("incomplete trials")
        counts[sum(values.values())] += 1
    return [counts[i] for i in range(len(TRIALS) + 1)]


def analyze(rows):
    summary = local_report(rows)
    side = [r for r in rows if r["mode"] == "sidecar" and r["task"]]
    steps = defaultdict(dict)
    queries = defaultdict(set)
    failures = Counter()
    followup = Counter()
    results = {}
    for mode in MODES:
        jobs = defaultdict(dict)
        for row in rows:
            if row["mode"] != mode or not row["task"]:
                continue
            trial, task = row["trial"], row["task"]
            stats = score(row)[1]
            jobs[task][trial] = stats["success"]
            if mode != "sidecar":
                continue
            first = first_steps(row)
            for position, (_, outcome, text) in enumerate(first, 1):
                key = (task, position)
                steps[key][trial] = outcome == "hit"
                if outcome not in ("failed", "unassigned") and text.strip():
                    queries[key].add(text)
                if position == 2:
                    followup[outcome] += 1
            if not stats["success"]:
                if after_result(row) is not None:
                    failures["read_final"] += 1
                else:
                    miss = next((o for _, o, _ in first if o != "hit"), None)
                    failures[
                        "first_gap_" + miss if miss else "all_hit_no_final_read"
                    ] += 1
        results[mode] = distribution(jobs)
    details = paths(side)
    hits = distribution(steps)
    if (
        sum(hits) != 25
        or sum(n * i for i, n in enumerate(hits)) != details["first_top5"]
        or failures.total() + details["success"] != len(side)
        or any(sum(v) != len(TASKS) for v in results.values())
    ):
        raise ValueError("inconsistent trial counts")
    return {
        "inputs": summary["inputs"],
        "tasks_by_number_of_successes": results,
        "steps_by_number_of_first_hits": hits,
        "steps_with_multiple_query_texts": sum(len(q) > 1 for q in queries.values()),
        "followup": followup,
        "failed_tasks": failures,
        "visibility": details["visibility"],
        "step_hits_in_trial_order": {
            f"{task}.{pos}": [int(samples[t]) for t in TRIALS]
            for (task, pos), samples in sorted(steps.items())
        },
    }


def compare(rows):
    previous = analyze(read(EXPERIMENTS / "codex-local-vocabulary-rc14.jsonl"))
    current = analyze(rows)
    if not local_report(rows).get("step_resources") or any(
        current["inputs"][k] != previous["inputs"][k]
        for k in ("client", "catalog", "gateway", "sidecar")
    ):
        raise ValueError("not a matched step matrix")
    return {"original": previous, "step": current}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    print(json.dumps(compare(read(parser.parse_args().path)), indent=2, sort_keys=True))
