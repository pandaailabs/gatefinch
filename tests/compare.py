"""Run a paired model experiment against a dedicated loopback llama-server."""

import argparse
import contextlib
import http.client
import json
import tempfile
import time
from pathlib import Path

from eval_fixture import SUITES, record, setup

SYSTEM = """Look up the requested data using tools. Each business lookup takes {"id":"..."}.
When search_capabilities is available, FIRST search by resource + action (query like "invoice status" or "发票状态", never an ID), then invoke run with the chosen name and just {"id":"..."} as arguments. Do this for each lookup. You are signed in.
Use the resource and action in the user's original language. A successful business lookup contains a value, which is the final answer. Stop immediately and copy it exactly. Never use value as an ID. Only if the user explicitly asked for a linked resource, follow related.id to perform the next requested action."""


def post(port, path, data):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=100)
    try:
        conn.request(
            "POST", path, json.dumps(data), {"Content-Type": "application/json"}
        )
        with conn.getresponse() as response:
            if response.status != 200:
                raise RuntimeError(f"HTTP {response.status} on {path}")
            return json.load(response)
    finally:
        conn.close()


def wire_tools(items):
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["inputSchema"],
            },
        }
        for t in items
    ]


def tokens(port, messages, tools):
    body = {"messages": messages, "add_generation_prompt": True}
    if tools:
        body["tools"] = tools
    template = post(port, "/apply-template", body)["prompt"]
    return len(
        post(
            port,
            "/tokenize",
            {"content": template, "add_special": True, "parse_special": True},
        )["tokens"]
    )


def run_task(port, mode, client, tools, index, trial, suite):
    kind, prompt, names, key = SUITES[suite][index]
    expected = names.split()
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": prompt},
    ]
    entry = {
        "mode": mode,
        "suite": suite,
        "trial": trial,
        "task": index + 1,
        "kind": kind,
        "rounds": 0,
        "input": 0,
        "output": 0,
        "first_input": None,
        "calls": [],
        "trace": [],
        "steps": len(expected),
        "completed_steps": 0,
        "search_ranks": [None] * len(expected),
        "ok": False,
        "reason": "round_limit",
    }
    timeout = 150
    step = 0
    last = None
    start = time.monotonic()
    try:
        for _ in range(9):
            if time.monotonic() - start > timeout:
                raise TimeoutError()
            entry["rounds"] += 1
            data = post(
                port,
                "/v1/chat/completions",
                {
                    "model": "local-gatefinch",
                    "messages": messages,
                    "tools": tools,
                    "temperature": 0.15,
                    "seed": 7123 + trial,
                    "max_tokens": 192,
                    "parallel_tool_calls": False,
                    "stream": False,
                },
            )
            usage = data["usage"]
            entry["input"] += usage["prompt_tokens"]
            entry["output"] += usage["completion_tokens"]
            if entry["first_input"] is None:
                entry["first_input"] = usage["prompt_tokens"]
            message = data["choices"][0]["message"]
            messages.append(message)
            if not message.get("tool_calls"):
                answer = (message.get("content") or "").strip()
                entry["answer"] = answer
                entry["exact_format"] = answer == last
                entry["ok"] = step == len(expected) and last in answer
                entry["reason"] = (
                    "ok"
                    if entry["ok"]
                    else ("wrong_answer" if step == len(expected) else "missing_lookup")
                )
                break
            for tc in message["tool_calls"]:
                name = tc["function"]["name"]
                args = json.loads(tc["function"]["arguments"])
                action = name
                if mode == "sidecar" and name == "run":
                    action = args.get("name", "")
                entry["calls"].append(action)
                if name in {t["function"]["name"] for t in tools}:
                    result = client(name, **args)
                else:
                    result = {"error_type": "unknown_tool"}
                entry["trace"].append(
                    {
                        "name": name,
                        "args": args,
                        "code": result.get("error_type", "ok"),
                        "value": result.get("value"),
                    }
                )
                if step < len(expected):
                    if (
                        mode == "sidecar"
                        and name == "search_capabilities"
                        and entry["search_ranks"][step] is None
                    ):
                        hits = [r["name"] for r in result.get("matches", [])][:5]
                        if result.get("name"):
                            hits = [result["name"]]
                        entry["trace"][-1]["top5"] = hits
                        entry["search_ranks"][step] = (
                            hits.index(expected[step]) + 1
                            if expected[step] in hits
                            else 0
                        )
                    if action == expected[step] and result == record(action, key):
                        step += 1
                        entry["completed_steps"] = step
                        last = result["value"]
                        if step < len(expected):
                            key = result["related"]["id"]
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(result, separators=(",", ":")),
                    }
                )
        if time.monotonic() - start > timeout:
            raise TimeoutError()
    except (
        AssertionError,
        TimeoutError,
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        http.client.HTTPException,
    ) as error:
        entry.update(reason=type(error).__name__, ok=False)
    entry["seconds"] = round(time.monotonic() - start, 3)
    return entry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument(
        "--aliases",
        action="store_true",
        help="Separate follow-up with action aliases on every source",
    )
    parser.add_argument("--sidecar", type=Path)
    parser.add_argument("--suite", choices=SUITES, default="baseline")
    args = parser.parse_args()
    tasks = SUITES[args.suite]
    aliases = None
    if args.aliases:
        from replay_search import ALIASES

        aliases = ALIASES
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": tasks[0][1]},
    ]
    baseline = tokens(args.port, messages, None)
    with args.output.open("x") as out:
        for trial in range(1, 2 if args.smoke else 4):
            for mode in ["direct", "sidecar"] if trial % 2 else ["sidecar", "direct"]:
                # No session, directory cache, or upstream is carried between arms.
                with (
                    tempfile.TemporaryDirectory() as tmp,
                    contextlib.ExitStack() as stack,
                ):
                    routes = setup(
                        Path(tmp), stack, args.sidecar, action_aliases=aliases
                    )
                    client, items = routes[mode]
                    sizes = {
                        mode: tokens(args.port, messages, wire_tools(items)) - baseline
                    }
                    assert sizes[mode] > 0
                    tools = wire_tools(items)
                    for i in [0, 15] if args.smoke else range(len(tasks)):
                        entry = run_task(
                            args.port, mode, client, tools, i, trial, args.suite
                        )
                        entry["tool_tokens"] = sizes[mode]
                        entry["aliases"] = args.aliases
                        print(
                            json.dumps(entry, separators=(",", ":")),
                            file=out,
                            flush=True,
                        )
                        print(
                            mode,
                            trial,
                            i + 1,
                            entry["reason"],
                            entry["rounds"],
                            entry["seconds"],
                            flush=True,
                        )


if __name__ == "__main__":
    main()
