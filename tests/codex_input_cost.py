"""Split paired input usage by request index. No assumptions about tool ordering."""

import argparse
import json
from collections import Counter
from pathlib import Path

from codex_intro_report import VARIANTS, compare
from codex_meter import rounds
from codex_paired_report import MODES, report


def split(rows, *, intro=False):
    """Reconcile complete experiments before comparing any token counts."""
    labels = VARIANTS if intro else MODES
    column = "variant" if intro else "mode"
    if intro:
        compare(rows)
    else:
        vocabulary = bool(rows) and rows[0].get("suite") == "vocabulary"
        report(rows, fresh=not vocabulary, vocabulary=vocabulary)
    pairs = {}
    for row in rows:
        usage = rounds(row["samples"], row["usage"])
        if not usage:
            raise ValueError("unreconciled metering")
        if not row["task"]:
            continue
        group = pairs.setdefault((row["trial"], row["task"]), {})
        group[row[column]] = [sample[0] for sample in usage]

    totals = {label: Counter() for label in labels}
    first = Counter()
    for pair in pairs.values():
        common = min(map(len, pair.values()))
        first[pair[labels[1]][0] - pair[labels[0]][0]] += 1
        for label, requests in pair.items():
            totals[label].update(
                first_input=requests[0],
                paired_rounds=common,
                paired_input=sum(requests[:common]),
                extra_rounds=len(requests) - common,
                extra_input=sum(requests[common:]),
                total_input=sum(requests),
            )
    a, b = (totals[label] for label in labels)
    return {
        "tasks_per_group": len(pairs),
        "first_input_deltas": {str(k): v for k, v in sorted(first.items())},
        "groups": totals,
        "change": {key: b[key] - a[key] for key in a},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument(
        "--intro", action="store_true", help="Sidecar vs Sidecar with note"
    )
    args = parser.parse_args()
    data = [json.loads(line) for line in args.path.read_text().splitlines()]
    print(json.dumps(split(data, intro=args.intro), indent=2))
