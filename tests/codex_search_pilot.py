"""One exploratory Sidecar trial with an alternate guide on the same local model."""

import argparse
import contextlib
import json
import tempfile
from pathlib import Path

import codex_local as client
import vocabulary_cases as suite
from codex_local_report import contribution
from codex_lookup_paths import ORDER, guide
from codex_snapshot import DEFAULT_GATEWAY, snapshot


def shape(item):
    def fields(arg):
        if not isinstance(arg, dict):
            return type(arg).__name__
        known = {"resource", "action", "query", "source", "limit", "name", "queries"}
        return {
            k if k in known else "unknown": type(v).__name__ for k, v in arg.items()
        }

    args = item.get("arguments")
    shape = {"status": item["status"], "arguments": fields(args)}
    pair = args.get("queries") if isinstance(args, dict) else None
    if isinstance(pair, str):
        try:
            pair = json.loads(pair)
        except ValueError:
            pair = None
    if isinstance(pair, list):
        shape["length"] = len(pair)
        shape["items"] = [fields(value) for value in pair[:2]]
    return shape


def shapes(data):
    out = []
    for line in data.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        item = event.get("item", {})
        if (
            event.get("type") == "item.completed"
            and item.get("type") == "mcp_tool_call"
            and item.get("server") == "bench"
            and item.get("tool") == "search_capabilities"
        ):
            out.append(shape(item))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--sidecar", type=Path, required=True)
    parser.add_argument("--variant", type=Path)
    parser.add_argument("--variant-output", type=Path)
    parser.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--inspect",
        type=int,
        choices=sorted(ORDER),
        nargs="+",
        help="Repeat specific tasks to observe argument shapes only. Exclude from scores.",
    )
    args = parser.parse_args()
    if bool(args.variant) != bool(args.variant_output) or (
        args.variant and args.inspect
    ):
        parser.error("paired trials need both variant options and no --inspect")
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.ExitStack() as stack,
        args.output.open("x") as out,
    ):
        root = Path(tmp)
        (root / "empty").mkdir()
        (root / "lookup.md").write_text(guide())
        pin = stack.enter_context(
            snapshot(args.gateway, args.sidecar, root / "lookup.md")
        )
        routes = client.setup(
            root,
            stack,
            pin.sidecar,
            action_aliases=suite.aliases(client.ALIASES),
            gateway_binary=pin.gateway,
        )
        tools = routes["direct"][1]
        suite.verify_aliases(tools, client.ALIASES)
        catalog = {t["name"]: (t["description"], t["inputSchema"]) for t in tools}
        expected = [t["name"].replace(".", "_") for t in routes["sidecar"][1]]
        variants = [(pin, out)]
        if args.variant:
            candidate = stack.enter_context(
                snapshot(args.gateway, args.variant, root / "lookup.md")
            )
            variants.append(
                (candidate, stack.enter_context(args.variant_output.open("x")))
            )
        for i, task in enumerate(args.inspect or ORDER):
            prompt = suite.VOCABULARY[task - 1][1]
            hashes = set()
            for order, (build, destination) in enumerate(
                variants[::-1] if i % 2 else variants, 1
            ):
                inputs = build.inputs(catalog)
                inputs["vocabulary"] = suite.fingerprint(client.ALIASES)
                with client.endpoint(args.port, 1, expected) as server:
                    server.compare_inputs = bool(args.variant)
                    result = client.invoke(
                        "sidecar", root, build.sidecar, sorted(catalog), prompt, server
                    )
                    row = client.result(server, *result)
                row.update(
                    mode="sidecar",
                    trial=1,
                    task=task,
                    suite="vocabulary",
                    model="Qwen3.5-4B-Q4_K_M",
                    inputs=inputs,
                )
                contribution(row)
                if args.variant:
                    hashes.add(server.comparison_hash)
                    row["outside_sha256"] = server.comparison_hash
                    row["order"] = order
                if args.inspect:
                    row = {
                        "inspection_only": True,
                        "task": task,
                        "inputs": inputs,
                        "state": row["state"],
                        "searches": shapes(result[1]),
                    }
                print(json.dumps(row, ensure_ascii=False), file=destination, flush=True)
                print(task, row["state"], flush=True)

            if len(hashes) > 1:
                raise ValueError("different first inputs outside MCP")


if __name__ == "__main__":
    main()
