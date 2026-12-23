"""Measure paired argument generation on local synthetic inputs. No calls are executed."""

import argparse
import copy
import json
from collections import Counter
from pathlib import Path

from codex_argument_check import observe
from codex_local_transport import MODEL
from codex_snapshot import DEFAULT_GATEWAY
from compare import post

EXAMPLES = [
    [
        {"resource": "invoice", "action": "read"},
        {"resource": "account", "action": "balance"},
    ],
    [{"query": "product category"}, {"query": "category region"}],
    [{"resource": "订单", "action": "金额"}, {"resource": "客户", "action": "余额"}],
]
SEEDS = (7124, 7125, 7126)


def variants(control, candidate):
    observed = copy.deepcopy(control)
    flat = copy.deepcopy(control)
    filled = copy.deepcopy(control)

    def items(t):
        return t["function"]["parameters"]["properties"]["queries"]["items"]

    del items(flat)["anyOf"]
    group = items(filled)
    if [b.get("required") for b in group["anyOf"]] != [
        ["query"],
        ["resource"],
        ["action"],
    ]:
        raise ValueError("unexpected alternative requirements")
    for branch in group["anyOf"]:
        if branch.get("properties") != {}:
            raise ValueError("expected empty branch properties on the observed client")
        branch["properties"] = copy.deepcopy(group["properties"])
    if filled != candidate:
        raise ValueError("other differences in the paired discovery signature")
    return {"observed": observed, "flat": flat, "branches": candidate}


def measure(port, tool, queries, seed):
    name = tool["function"]["name"]
    expected = {"queries": queries}
    prompt = f"Call {name} once with {json.dumps(expected, ensure_ascii=False)}."
    result = post(
        port,
        "/v1/chat/completions",
        {
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "tools": [tool],
            "seed": seed,
            "temperature": 0.15,
            "max_tokens": 192,
            "parallel_tool_calls": False,
            "stream": False,
        },
    )
    calls = result["choices"][0]["message"].get("tool_calls") or []
    if len(calls) == 1 and calls[0]["function"]["name"] == name:
        try:
            args = json.loads(calls[0]["function"]["arguments"])
        except ValueError:
            return "other"
        if args == expected:
            return "exact"
        if args == {"queries": [{}, {}]}:
            return "empty"
    return "other"


def summarize(rows):
    groups = {k: Counter() for k in ("observed", "flat", "branches")}
    todo = {(s, i, k) for s in SEEDS for i in range(len(EXAMPLES)) for k in groups}
    for r in rows:
        key = r["seed"], r["case"], r["variant"]
        if key not in todo or r["outcome"] not in {"exact", "empty", "other"}:
            raise ValueError("unexpected or duplicate probe")
        todo.remove(key)
        groups[key[2]][r["outcome"]] += 1
    if todo:
        raise ValueError("missing probes")
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    parser.add_argument("--control", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--results", type=Path, required=True)
    args = parser.parse_args()
    if any((args.control, args.candidate, args.port)):
        if not all((args.control, args.candidate, args.port)):
            parser.error("new probes require --control, --candidate and --port")
        a, old = observe(args.gateway, args.control, capability="search_capabilities")
        b, new = observe(args.gateway, args.candidate, capability="search_capabilities")
        if old["client"] != new["client"] or old["gateway"] != new["gateway"]:
            raise ValueError("gateway or CLI changed")
        tools = variants(a, b)
        with args.results.open("x") as out:
            for seed in SEEDS:
                for i, queries in enumerate(EXAMPLES):
                    for version, tool in tools.items():
                        outcome = measure(args.port, tool, queries, seed)
                        print(
                            json.dumps(
                                {
                                    "seed": seed,
                                    "case": i,
                                    "variant": version,
                                    "outcome": outcome,
                                }
                            ),
                            file=out,
                            flush=True,
                        )
    print(
        json.dumps(
            summarize([json.loads(l) for l in args.results.read_text().splitlines()]),
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
