"""Isolate how Codex and a local model handle a dynamic run.arguments schema."""

import argparse
import contextlib
import copy
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import codex_discovery
from codex_local_transport import BENCH, MODEL, flatten
from codex_snapshot import DEFAULT_GATEWAY, snapshot
from codex_trial import ALIASES, setup
from compare import post

CASES = (
    ("tickets.metrics", {"id": "HELP-1536"}),
    ("logs.query", {"service": "checkout", "limit": 3}),
    ("inventory.list", {"filter": {"active": True}, "tags": ["a", "b"]}),
)


def observe(gateway, sidecar, *, capability="run"):
    """Keep only the requested synthetic tool signature. No request bodies leave memory."""
    definitions = []
    initial = codex_discovery.initial

    def collect(request, *, inline):
        checked = initial(request, inline=inline)
        tools, names = flatten(request["tools"])
        definitions.extend(
            t for t in tools if names[t["function"]["name"]] == (BENCH, capability)
        )
        return checked

    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.ExitStack() as stack,
        snapshot(gateway, sidecar) as pinned,
    ):
        root = Path(tmp)
        pinned.workspace(root / "empty")
        routes = setup(
            root,
            stack,
            pinned.sidecar,
            action_aliases=ALIASES,
            gateway_binary=pinned.gateway,
        )
        direct = sorted(t["name"] for t in routes["direct"][1])
        inline = sorted(t["name"] for t in routes["sidecar"][1])
        with patch.object(codex_discovery, "initial", collect):
            codex_discovery.probe(
                root, "sidecar", pinned.sidecar, direct, MODEL, inline=inline
            )
        (tool,) = definitions
        return tool, pinned.manifest


def nested(tool):
    return tool["function"]["parameters"]["properties"]["arguments"]


def variants(before, after):
    expected = copy.deepcopy(before)
    inner = nested(expected)
    if inner.get("properties") != {} or "additionalProperties" in inner:
        raise ValueError("expected empty properties in original client request")
    inner["additionalProperties"] = True
    if after != expected or nested(after)["additionalProperties"] is not True:
        raise ValueError("unexpected difference beyond additionalProperties")
    omitted = copy.deepcopy(before)
    del nested(omitted)["properties"]
    closed = copy.deepcopy(after)
    nested(closed)["additionalProperties"] = False
    return {"rc12": before, "rc13": after, "no_properties": omitted, "closed": closed}


def check(port, tool, target, arguments, seed):
    name = tool["function"]["name"]
    prompt = f"Call {name} with name {target} and arguments {json.dumps(arguments)}."
    response = post(
        port,
        "/v1/chat/completions",
        {
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "tools": [tool],
            "seed": seed,
            "temperature": 0.15,
            "max_tokens": 128,
            "parallel_tool_calls": False,
            "stream": False,
        },
    )
    # Never execute a generated tool call. Compare the whole object, including types.
    calls = response["choices"][0]["message"].get("tool_calls") or []
    if len(calls) != 1 or calls[0]["function"]["name"] != name:
        return "wrong_call"
    try:
        params = json.loads(calls[0]["function"]["arguments"])
    except (ValueError, TypeError):
        return "invalid_json"
    if params == {"name": target, "arguments": {}}:
        return "empty"
    expected = {"name": target, "arguments": arguments}
    return (
        "exact"
        if json.dumps(params, sort_keys=True) == json.dumps(expected, sort_keys=True)
        else "different"
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--control", type=Path, required=True)
    p.add_argument("--sidecar", type=Path, required=True)
    p.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    args = p.parse_args()
    old, original = observe(args.gateway, args.control)
    new, current = observe(args.gateway, args.sidecar)
    if (
        original["client"] != current["client"]
        or original["gateway"] != current["gateway"]
    ):
        raise ValueError("client or gateway changed")
    tools = variants(old, new)
    records = []
    for seed in (7124, 7125, 7126):
        for i, (name, args_object) in enumerate(CASES):
            order = list(tools)
            if (seed + i) % 2:
                order.reverse()
            outcomes = {
                k: check(args.port, tools[k], name, args_object, seed) for k in order
            }
            records.append({"seed": seed, "tool": name, "results": outcomes})
    report = {
        "mode": "captured_codex_schema_then_local_inference_no_execution",
        "before": original,
        "after": current,
        "only_change": "run.arguments.additionalProperties=true",
        "model": "Qwen3.5-4B-Q4_K_M",
        "records": records,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
