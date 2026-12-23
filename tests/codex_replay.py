"""Query-only cross-check on synthetic catalogs. No Codex turn or business call."""

import argparse
import asyncio
import contextlib
import json
import os
import statistics
import tempfile
from pathlib import Path

from codex_linked_report import report as linked_report
from codex_paired_report import report as paired_report
from codex_report import report
from eval_fixture import SUITES, record, setup
from fastmcp import Client
from fastmcp.client.transports.http import StreamableHttpTransport
from fastmcp.server import create_proxy
from fastmcp.server.transforms.search import BM25SearchTransform
from replay_search import ALIASES


def first_queries(row):
    _, _, names, key = SUITES[row["suite"]][row["task"] - 1]
    names = names.split()
    queries = [None] * len(names)
    step = 0
    for event in row["trace"]:
        if step == len(names):
            break
        if event.get("error") == "login_required":
            continue
        for offset, lookup in enumerate(event.get("pair", [event])):
            pos = step + offset
            if pos >= len(names) or "search" not in lookup or queries[pos] is not None:
                continue
            fields = lookup["search"]
            queries[pos] = fields.get("name") or " ".join(
                fields[k] for k in ("resource", "action", "query") if k in fields
            )
        expected = record(names[step], key)
        if (
            event.get("name") == names[step]
            and event["status"] == "completed"
            and event["key"] == event["returned_id"] == key
            and event["value"] == expected["value"]
        ):
            step += 1
            if step < len(names):
                key = expected["related"]["id"]
    yield from zip(names, queries, strict=True)


def summary(sizes):
    return {
        "calls": len(sizes),
        "total_bytes": sum(sizes),
        "median_bytes": statistics.median(sizes),
        "max_bytes": max(sizes),
    }


def names(result):
    if "name" in result:
        return [result["name"]]
    options = result.get("matches", result.get("result", []))
    return [tool["name"] for tool in options[:5]]


async def payloads(rows, call, client):
    """Replay saved search fields only. Report structured JSON size, never infer tokens."""
    sizes = {}
    skipped = 0
    for row in rows:
        for event in row["trace"]:
            if event["tool"] not in ("search_capabilities", "search_tools"):
                continue
            if event["status"] != "completed" or "error" in event:
                skipped += 1
                continue
            if "pair" in event:
                kind = "sidecar_pair"
                lookups = event["pair"]
                result = call(
                    "search_capabilities", queries=[q["search"] for q in lookups]
                )
                answers = result.get("results", [])
            else:
                lookups = [event]
                fields = event["search"]
                if row["mode"] == "sidecar":
                    kind = "sidecar_schema" if "name" in fields else "sidecar_search"
                    result = call("search_capabilities", **fields)
                else:
                    kind = "fastmcp_search"
                    reply = await client.call_tool("search_tools", fields)
                    if reply.is_error:
                        raise RuntimeError("search replay failed")
                    result = reply.structured_content
                answers = [result]
            if "error_type" in result or [names(a) for a in answers] != [
                q["top5"] for q in lookups
            ]:
                skipped += 1
                continue
            data = json.dumps(result, separators=(",", ":"), ensure_ascii=False).encode(
                "utf-8"
            )
            sizes.setdefault(kind, []).append(len(data))
    return {
        "unmatched_or_failed": skipped,
        "matching_top5": {
            key: summary(values) for key, values in sorted(sizes.items())
        },
    }


async def replay(rows, sidecar, aliases, *, size_report=False):
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        root = Path(tmp)
        routes = setup(root, stack, sidecar, action_aliases=aliases)
        call = routes["sidecar"][0]
        profile = root / "profile"
        transport = StreamableHttpTransport(
            (profile / "endpoint").read_text().strip(),
            auth=(profile / "developer.token").read_text().strip(),
        )
        proxy = create_proxy(transport, name="bench")
        inventory = sorted(t.name for t in await proxy.list_tools())
        if inventory != sorted(t["name"] for t in routes["direct"][1]):
            raise RuntimeError("inconsistent catalogs")
        proxy.add_transform(BM25SearchTransform(max_results=5))
        result = {}
        async with Client(proxy) as client:
            for origin, group in rows.items():
                steps = [pair for row in group for pair in first_queries(row)]
                hits = {"steps": len(steps), "absent": 0, "sidecar": 0, "fastmcp": 0}
                for target, text in steps:
                    if text is None:
                        hits["absent"] += 1
                        continue
                    sc = call("search_capabilities", query=text)
                    fm = await client.call_tool("search_tools", {"query": text})
                    if fm.is_error or "error_type" in sc:
                        raise RuntimeError("search failed")
                    hits["sidecar"] += target in [t["name"] for t in sc["matches"][:5]]
                    hits["fastmcp"] += target in [
                        t["name"] for t in fm.structured_content["result"][:5]
                    ]
                result[origin] = hits
            if size_report:
                result["replayed_bytes"] = await payloads(
                    rows["sidecar"] + rows["fastmcp"], call, client
                )
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--prelogin", type=Path)
    source.add_argument("--paired", action="store_true")
    source.add_argument("--linked", action="store_true")
    source.add_argument("--three-way", action="store_true")
    parser.add_argument("--sidecar", required=True, type=Path)
    args = parser.parse_args()
    dataset = list(map(json.loads, args.path.read_text().splitlines()))
    if args.three_way:
        paired_report(dataset, three_way=True)
        rows = {
            mode: [r for r in dataset if r["mode"] == mode and r["task"]]
            for mode in ("sidecar", "fastmcp")
        }
    elif args.linked:
        versions = linked_report(dataset)["versions"]
        rows = {v: [r for r in dataset if r["build"] == v] for v in versions}
    elif args.paired:
        paired_report(dataset)
        rows = {"sidecar": [r for r in dataset if r["mode"] == "sidecar" and r["task"]]}
    else:
        report(args.path, args.prelogin)
        rows = {
            "fastmcp": [r for r in dataset if r["mode"] == "fastmcp"],
            "sidecar_prelogin": list(
                map(json.loads, args.prelogin.read_text().splitlines())
            ),
        }
    for name in list(os.environ):
        if name.lower() in ("http_proxy", "https_proxy", "all_proxy"):
            del os.environ[name]
    print(
        json.dumps(
            {
                config: asyncio.run(
                    replay(
                        rows,
                        args.sidecar,
                        aliases,
                        size_report=args.three_way and aliases is not None,
                    )
                )
                for config, aliases in [
                    ("with_aliases", ALIASES),
                    ("without_aliases", None),
                ]
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
