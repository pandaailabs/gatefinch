"""Replay only recorded first-search text on the same isolated 200-tool inventory."""

import contextlib
import os
import tempfile
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

import vocabulary_cases as suite
from codex_local_report import local_report
from codex_local_search import FAST_VERSION, MODES
from codex_local_search_report import first_steps, paired
from codex_lookup_paths import read
from codex_paired_report import report
from codex_replay import names, payloads
from codex_snapshot import snapshot
from eval_fixture import setup
from fastmcp import Client
from fastmcp.client.transports.http import StreamableHttpTransport
from fastmcp.server import create_proxy
from fastmcp.server.transforms.search import BM25SearchTransform
from replay_search import ALIASES


def history(directory, inputs):
    old = read(directory / "codex-local-vocabulary-rc14.jsonl")
    strong = read(directory / "codex-vocabulary-rc14.jsonl")
    for source in (local_report(old), report(strong, vocabulary=True)):
        for key in ("gateway", "sidecar", "client", "catalog", "vocabulary"):
            if inputs[key] != source["inputs"][key]:
                raise ValueError("different historical benchmark")
    return {
        label: [r for r in rows if r["mode"] == "sidecar" and r["task"]]
        for label, rows in (("local_original", old), ("hosted_original", strong))
    }


async def run_group(rows, call, fast):
    counts = Counter()
    for row in rows:
        for target, outcome, query in first_steps(row):
            counts["steps"] += 1
            if outcome == "unassigned" or not query.strip() or outcome == "failed":
                counts["excluded_" + outcome] += 1
                continue
            counts["observed_hits"] += outcome == "hit"
            counts["text_queries"] += 1
            side = call("search_capabilities", query=query)
            reply = await fast.call_tool("search_tools", {"query": query})
            if reply.is_error or "error_type" in side:
                raise RuntimeError("failed shared-text replay")
            a = target in names(side)
            b = target in names(reply.structured_content)
            counts["sidecar_hits"] += a
            counts["fastmcp_hits"] += b
            counts["both_hit"] += a and b
            counts["neither_hit"] += not a and not b
    return counts


@contextlib.asynccontextmanager
async def registry(pin, inputs, enable_aliases, *, resources=None):
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        root = Path(tmp)
        config = suite.aliases(ALIASES) if enable_aliases else None
        routes = setup(
            root,
            stack,
            pin.sidecar,
            action_aliases=config,
            gateway_binary=pin.gateway,
            resources=resources,
        )
        tools = routes["direct"][1]
        if enable_aliases:
            suite.verify_aliases(tools, ALIASES, resources)
        elif any(t.get("_meta", {}).get("gatefinch/aliases") for t in tools):
            raise ValueError("unexpected alias")
        catalog = {t["name"]: (t["description"], t["inputSchema"]) for t in tools}
        if len(catalog) != 200 or pin.inputs(catalog)["catalog"] != inputs["catalog"]:
            raise ValueError("different replay catalog")
        profile = root / "profile"
        url = (profile / "endpoint").read_text().strip()
        if not url.startswith("http://127.0.0.1:"):
            raise ValueError("expected loopback fixture")
        transport = StreamableHttpTransport(
            url, auth=(profile / "developer.token").read_text().strip()
        )
        proxy = create_proxy(transport, name="bench")
        inventory = await proxy.list_tools()
        if sorted(t.name for t in inventory) != sorted(catalog) or any(
            t.description != catalog[t.name][0] for t in inventory
        ):
            raise ValueError("different FastMCP names or descriptions")
        proxy.add_transform(BM25SearchTransform(max_results=5))
        async with Client(proxy) as fast:
            yield catalog, routes["sidecar"][0], fast


async def compare(collection, pin, inputs, enable_aliases):
    async with registry(pin, inputs, enable_aliases) as (_, call, fast):
        matched = {
            label: await run_group(rows, call, fast)
            for label, rows in collection.items()
        }
        if enable_aliases:
            matched["native_search_replay"] = {
                m: await payloads(collection[m], call, fast) for m in MODES
            }
        return matched


async def replay(rows, directory, gateway, sidecar):
    inputs, _ = paired(rows)
    collection = {mode: [r for r in rows if r["mode"] == mode] for mode in MODES}
    collection.update(history(directory, inputs))
    if version("fastmcp") != FAST_VERSION:
        raise ValueError("unexpected FastMCP version")
    with snapshot(gateway, sidecar) as pin:
        if any(pin.manifest[k] != inputs[k] for k in ("gateway", "sidecar")):
            raise ValueError("different local executable")
        with patch.dict(
            os.environ, NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost"
        ):
            for key in list(os.environ):
                if key.lower() in ("http_proxy", "https_proxy", "all_proxy"):
                    del os.environ[key]
            return {
                label: await compare(collection, pin, inputs, enabled)
                for label, enabled in (("aliases", True), ("no_aliases", False))
            }
