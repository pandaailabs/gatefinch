"""Replay model-written first queries, without letting another model rewrite them."""

import argparse
import asyncio
import json
import os
import subprocess
import tempfile
import zipfile
from collections import Counter, defaultdict
from importlib.metadata import version
from pathlib import Path

from codex_local_report import local_report
from codex_local_search import FAST_VERSION, MODES
from codex_local_search_report import first_steps, paired
from codex_lookup_paths import EXPERIMENTS, read
from codex_snapshot import sha, snapshot
from vocabulary_cases import RESOURCES, VOCABULARY

TOOLHIVE = "v0.81.0"
SOURCE = "452dcd87f17bc7193c78f2427b781c4da112d3e6a0588b62d0fa2c6d97bcdeea"
ENGINES = ("gatefinch", "fastmcp", "toolhive", "gatefinch_aliases")


def build(source, root):
    """Use the original Go module and go.sum in a disposable directory."""
    if sha(source.read_bytes()) != SOURCE:
        raise ValueError("unexpected ToolHive module zip")
    optimizer = "pkg/vmcp/optimizer/"
    with zipfile.ZipFile(source) as archive:
        for name in archive.namelist():
            rel = name.removeprefix(f"github.com/stacklok/toolhive@{TOOLHIVE}/")
            if rel in ("go.mod", "go.sum") or rel.startswith(optimizer + "internal/"):
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(archive.read(name))
    adapter = Path(__file__).with_name("toolhive_keyword.go")
    (root / optimizer / adapter.name).write_bytes(adapter.read_bytes())
    binary = root / "search"
    subprocess.run(
        [
            "go",
            "build",
            "-mod=readonly",
            "-trimpath",
            "-o",
            binary,
            optimizer + adapter.name,
        ],
        cwd=root,
        env=dict(os.environ, GOWORK="off", GOTOOLCHAIN="go1.27.0"),
        check=True,
        timeout=240,
    )
    return binary


def toolhive(binary, catalog, texts):
    payload = {
        "tools": [
            {"name": name, "description": description}
            for name, (description, _) in catalog.items()
        ],
        "queries": texts,
    }
    return json.loads(
        subprocess.check_output(
            [binary], input=json.dumps(payload).encode(), timeout=40
        )
    )


def queries(groups):
    items, excluded = [], {}
    for label, rows in groups.items():
        skipped = Counter()
        for row in rows:
            for step, (target, outcome, text) in enumerate(first_steps(row), 1):
                if outcome in {"unassigned", "failed"} or not text.strip():
                    skipped[outcome] += 1
                else:
                    items.append((label, row["trial"], row["task"], step, target, text))
        excluded[label] = skipped
    return items, excluded


def controls(catalog):
    # Trial zero is a retrieval control. Score only the initial target when a
    # raw question includes a follow-up. Do not add these to any model score.
    for i, (_, prompt, targets, _) in enumerate(VOCABULARY, 1):
        yield "raw_prompt", 0, i, 1, targets.split()[0], prompt
    for i, name in enumerate(sorted(catalog), 1):
        yield "exact_name", 0, i, 1, name, name


def summarize(items, excluded, rankings, catalog):
    if set(rankings) != set(ENGINES) or any(
        len(v) != len(items) for v in rankings.values()
    ):
        raise ValueError("incomplete replay")
    seen, groups = {}, {}
    for label, skipped in excluded.items():
        groups[label] = {
            "excluded": skipped,
            "hits": Counter(),
            "ranks": [],
            "only_gatefinch": 0,
            "only_other": 0,
            "none_hit": 0,
            "all_hit": 0,
        }
    for i, (label, trial, task, step, target, query) in enumerate(items):
        group = groups[label]
        ranks = []
        for engine in ENGINES:
            names = rankings[engine][i]
            if (
                not isinstance(names, list)
                or len(names) > 5
                or len(set(names)) != len(names)
                or not set(names) <= catalog.keys()
                or target not in catalog
            ):
                raise ValueError("invalid search results")
            if seen.setdefault((engine, query), names) != names:
                raise ValueError("identical text returned a different ordered list")
            ranks.append(names.index(target) + 1 if target in names else 0)
            group["hits"][engine] += target in names
        group["ranks"].append([trial, task, step, *ranks])
        # Compare only the three retrievers without extra metadata.
        a, b, c, _ = ranks
        group["only_gatefinch"] += bool(a and not (b or c))
        group["only_other"] += bool(not a and (b or c))
        group["none_hit"] += not (a or b or c)
        group["all_hit"] += bool(a and b and c)
    return {
        "groups": groups,
        "rank_columns": ["trial", "task", "step", *ENGINES],
        "distinct_queries": len(seen) // len(ENGINES),
        "queries": len(items),
    }


async def run(args):
    from codex_local_search_replay import history, registry
    from codex_replay import names

    original = read(EXPERIMENTS / "codex-local-search-rc14.jsonl")
    inputs, _ = paired(original)
    groups = {mode: [r for r in original if r["mode"] == mode] for mode in MODES}
    groups.update(history(EXPERIMENTS, inputs))
    if args.matrix:
        matrix = read(args.matrix)
        result = local_report(matrix)
        if result.get("step_resources") != RESOURCES or any(
            inputs[k] != result["inputs"][k]
            for k in ("gateway", "sidecar", "catalog", "client")
        ):
            raise ValueError("mismatched matrix")
        groups["step"] = [r for r in matrix if r["task"] and r["mode"] == "sidecar"]
    items, excluded = queries(groups)
    if version("fastmcp") != FAST_VERSION:
        raise ValueError("expected pinned FastMCP")
    rankings = defaultdict(list)
    with (
        tempfile.TemporaryDirectory() as tmp,
        snapshot(args.gateway, args.sidecar) as pin,
    ):
        if any(pin.manifest[k] != inputs[k] for k in ("gateway", "sidecar", "client")):
            raise ValueError("different executable")
        binary = build(args.source, Path(tmp))
        async with registry(pin, inputs, False) as (catalog, call, fast):
            items.extend(controls(catalog))
            excluded.update(raw_prompt={}, exact_name={})
            texts = [item[-1] for item in items]
            rankings["toolhive"] = toolhive(binary, catalog, texts)
            for text in texts:
                a = call("search_capabilities", query=text)
                b = await fast.call_tool("search_tools", {"query": text})
                if "error_type" in a or b.is_error:
                    raise ValueError("failed text query")
                rankings["gatefinch"].append(names(a))
                rankings["fastmcp"].append(names(b.structured_content))
        async with registry(pin, inputs, True, resources=RESOURCES) as (other, call, _):
            if other != catalog:
                raise ValueError("unexpected catalog drift")
            for text in texts:
                reply = call("search_capabilities", query=text)
                if "error_type" in reply:
                    raise ValueError("failed query with aliases")
                rankings["gatefinch_aliases"].append(names(reply))
    return {
        "toolhive": TOOLHIVE,
        "module_zip_sha256": SOURCE,
        "fastmcp": FAST_VERSION,
        "catalog": inputs["catalog"],
        "tools": len(catalog),
        "model_calls": 0,
        **summarize(items, excluded, rankings, catalog),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("gateway", "sidecar", "source", "matrix"):
        parser.add_argument("--" + name, type=Path, required=name != "matrix")
    print(json.dumps(asyncio.run(run(parser.parse_args())), sort_keys=True, indent=2))
