"""Recompute the local description experiment, including unsuccessful model turns."""

import argparse
import json
from collections import Counter
from pathlib import Path

from codex_local_report import contribution
from codex_report import score, summarize
from codex_snapshot import check_inputs
from codex_wording import TRIAL, VARIANTS
from fresh_cases import FRESH


def report(rows):
    expected = [
        (n, v)
        for n in range(1, len(FRESH) + 1)
        for v in (VARIANTS if n % 2 else VARIANTS[::-1])
    ]
    if [(r["task"], r["variant"]) for r in rows] != expected:
        raise ValueError("incorrect sample or run order")
    if any(
        (r["trial"], r["mode"], r["suite"], r["model"])
        != (TRIAL, "sidecar", "fresh", "Qwen3.5-4B-Q4_K_M")
        for r in rows
    ):
        raise ValueError("unexpected local run")
    result = {"seed": 7123 + TRIAL}
    for variant in VARIANTS:
        group = [r for r in rows if r["variant"] == variant]
        inputs = check_inputs(group)
        definitions = {r["definition_sha256"] for r in group}
        if len(definitions) != 1 or not inputs or not inputs["instructions"]:
            raise ValueError("unverified inputs")
        stats = summarize(group)
        stats.update(
            inputs=inputs,
            definition_sha256=definitions.pop(),
            tool_tokens=sorted({contribution(r) for r in group}),
            states=dict(Counter(r["state"] for r in group)),
            model_rounds=sum(len(r["samples"]) for r in group),
            cli_reconciled=sum(r["cli_reconciled"] is True for r in group),
            first_invalid=sum(
                bool(r["trace"]) and r["trace"][0].get("error") == "invalid_arguments"
                for r in group
            ),
            empty_arguments=sum(
                e.get("empty_arguments") is True for r in group for e in r["trace"]
            ),
        )
        result[variant] = stats
    a, b = (result[k] for k in VARIANTS)
    if a["definition_sha256"] == b["definition_sha256"] or {
        k for k in a["inputs"] if a["inputs"][k] != b["inputs"][k]
    } != {"sidecar"}:
        raise ValueError(
            "expected distinct Sidecars with the same client, catalog, instructions and Gateway"
        )
    paired = Counter()
    for i in range(0, len(rows), 2):
        pair = {r["variant"]: r for r in rows[i : i + 2]}
        if len({r["initial"]["without_bench"] for r in pair.values()}) != 1:
            raise ValueError("other inputs differ")
        successes = [k for k in VARIANTS if score(pair[k])[1]["success"]]
        paired[
            ("both" if len(successes) == 2 else successes[0])
            if successes
            else "neither"
        ] += 1
    result["paired_success"] = dict(paired)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    print(
        json.dumps(
            report(
                [json.loads(l) for l in p.parse_args().path.read_text().splitlines()]
            ),
            indent=2,
        )
    )
