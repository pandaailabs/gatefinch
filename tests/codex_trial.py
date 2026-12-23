"""Run disposable Codex CLI model turns against one synthetic MCP catalog.

Optional test only. No local personal configuration, project instructions, shell,
apps, browser, or external MCP servers are needed. Codex uses its existing login.
"""

import argparse
import concurrent.futures
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from eval_fixture import SUITES, setup
from replay_search import ALIASES

HERE = Path(__file__).resolve().parent
MODES = ("direct", "sidecar", "fastmcp")
SYSTEM = """Use only the bench MCP server. This is a synthetic read-only lookup.
When a search tool is provided, search for each step before calling its business tool.
If signed out, sign in with the configured demo profile.
Each business tool takes {"id":"..."}. Only for a requested follow-up, use related.id.
Reply with just the final value. Do not use any files or other servers.
"""


def config(mode, profile, sidecar, tools):
    names = {
        "direct": tools,
        "sidecar": ["status", "doctor", "open_login", "search_capabilities", "run"],
        "fastmcp": ["search_tools", "call_tool"],
    }[mode]
    env = {
        k: os.environ[k]
        for k in ("HOME", "LANG", "PATH", "CODEX_HOME", "TMPDIR", "USER")
        if k in os.environ
    }
    if mode == "direct":
        url = (profile / "endpoint").read_text().strip()
        if not url.startswith("http://127.0.0.1:"):
            raise ValueError("expected demo endpoint")
        env["BENCH_DEMO"] = (profile / "developer.token").read_text().strip()
        server = f'url={json.dumps(url)},bearer_token_env_var="BENCH_DEMO"'
    else:
        if mode == "sidecar":
            command, args = sidecar, ["--demo", str(profile)]
        else:
            command, args = (
                sys.executable,
                [str(HERE / "codex_fastmcp.py"), str(profile)],
            )
        server = f"command={json.dumps(str(command))},args={json.dumps(args)}"
    # Only these known read-only synthetic tools exist in the disposable profile.
    policies = ",".join(json.dumps(n) + '={approval_mode="approve"}' for n in names)
    server += ",required=true,tools={" + policies + "}"
    return env, "mcp_servers.bench={" + server + "}"


def invoke(mode, root, sidecar, names, model, prompt, *, metering=None, cwd=None):
    env, options = config(
        "sidecar" if mode == "none" else mode, root / "profile", sidecar, names
    )
    flags = [] if mode == "none" else ["-c", options]
    if metering is not None:
        flags += ["-c", metering.exporter(), "-c", "otel.log_user_prompt=false"]
    cmd = [
        "codex",
        "exec",
        "--ignore-user-config",
        "--ephemeral",
        "--skip-git-repo-check",
        "-s",
        "read-only",
        "--disable",
        "apps",
        "--disable",
        "plugins",
        "--disable",
        "shell_tool",
        "--disable",
        "multi_agent",
        "-c",
        'web_search="disabled"',
        "-c",
        'model_reasoning_effort="low"',
        *flags,
        "--json",
        "--color",
        "never",
        "-m",
        model,
        SYSTEM + prompt,
    ]
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as work:
        try:
            proc = subprocess.run(
                cmd,
                check=False,
                cwd=cwd or work,
                env=env,
                capture_output=True,
                timeout=120,
            )
            data = proc.stdout
            outcome = "client_error" if proc.returncode else "incomplete"
        except subprocess.TimeoutExpired as e:
            outcome, data = "timeout", e.stdout or b""
    elapsed = round(time.monotonic() - start, 3)
    events, usage, answer = [], None, ""
    unexpected = False
    for line in data.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event["type"] == "turn.completed":
            usage = event["usage"]
            if outcome == "incomplete":
                outcome = "completed"
        if event["type"] != "item.completed":
            continue
        item = event["item"]
        if item["type"] == "agent_message":
            answer = item["text"]
        elif item["type"] == "mcp_tool_call" and item["server"] == "bench":
            events.append(item)
        elif item["type"] != "reasoning":
            unexpected = True
    return outcome, events, answer, elapsed, usage, unexpected


def compact(item):
    name = item["tool"]
    args = item.get("arguments") or {}
    result = (item.get("result") or {}).get("structured_content") or {}
    event = {"tool": name, "status": item["status"]}
    if not isinstance(result, dict):
        result = {}
    if "error_type" in result:
        event["error"] = result["error_type"]
    if name in {"search_tools", "search_capabilities"}:
        if name == "search_capabilities" and isinstance(args.get("queries"), list):
            # Keep one MCP event. Store the two summary lists separately in request order.
            replies = result.get("results", [])
            if (
                len(args["queries"]) == 2
                and len(replies) == 2
                and all(isinstance(e, dict) for e in args["queries"] + replies)
            ):
                event["pair"] = [
                    {
                        "search": {
                            k: str(q[k])[:128]
                            for k in ("query", "resource", "action", "source")
                            if k in q
                        },
                        "top5": [
                            c["name"]
                            for c in summary.get("matches", [])
                            if isinstance(c, dict) and "name" in c
                        ][:5],
                    }
                    for q, summary in zip(args["queries"], replies, strict=True)
                ]
                return event
            event.setdefault("error", "invalid_search_pair")
        choices = result.get("matches", result.get("result", []))
        hits = [c["name"] for c in choices if isinstance(c, dict) and "name" in c]
        if result.get("name"):
            hits = [result["name"]]
        event["top5"] = hits[:5]
        event["search"] = {
            k: str(args[k])[:128]
            for k in ("name", "resource", "action", "query", "source")
            if k in args
        }
    elif name not in {"status", "open_login", "doctor"}:
        if name in {"run", "call_tool"}:
            name = args.get("name", "")
            args = args.get("arguments") or {}
        event.update(
            name=name,
            key=args.get("id") if isinstance(args, dict) else None,
            value=result.get("value"),
            returned_id=result.get("id"),
            related=(result.get("related") or {}).get("id"),
        )
    return event


def task(
    mode, root, args, names, index, *, suite="validation", metering=None, cwd=None
):
    prompt = SUITES[suite][index - 1][1]
    state, events, answer, elapsed, usage, extra = invoke(
        mode, root, args.sidecar, names, args.model, prompt, metering=metering, cwd=cwd
    )

    # Retain only synthetic record values and a format indicator, not prose.
    values = re.findall(r"(?<![0-9A-Za-z])[A-F0-9]{8}(?![0-9A-Za-z])", answer)
    return {
        "task": index,
        "mode": mode,
        "model": args.model,
        "suite": suite,
        "state": state,
        "seconds": elapsed,
        "usage": usage,
        "other_tool": extra,
        "values": values,
        "value_only": values == [answer.strip()],
        "trace": [compact(e) for e in events],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--sidecar", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    args.sidecar = args.sidecar.resolve(strict=True)
    print(
        subprocess.check_output(["codex", "--version"], text=True).strip(), flush=True
    )
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        root = Path(tmp)
        routes = setup(root, stack, args.sidecar, action_aliases=ALIASES)
        names = sorted(t["name"] for t in routes["direct"][1])
        inventory = subprocess.run(
            [
                sys.executable,
                HERE / "codex_fastmcp.py",
                root / "profile",
                "--inventory",
            ],
            capture_output=True,
            text=True,
            timeout=25,
            check=True,
        )
        if len(names) != 200 or inventory.stdout.splitlines() != names:
            raise RuntimeError("FastMCP did not see the same 200 tools")
        print("Verified 200 tools before search transforms", flush=True)
        with (
            args.output.open("x") as out,
            concurrent.futures.ThreadPoolExecutor(args.workers) as pool,
        ):
            futures = []
            for i in range(1, len(SUITES["validation"]) + 1):
                shift = (i - 1) % len(MODES)
                for m in MODES[shift:] + MODES[:shift]:
                    futures.append(pool.submit(task, m, root, args, names, i))
            errors = 0
            try:
                for f in concurrent.futures.as_completed(futures):
                    row = f.result()
                    print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
                    print(
                        row["task"],
                        row["mode"],
                        row["state"],
                        len(row["trace"]),
                        row["seconds"],
                        flush=True,
                    )
                    errors += int(row["state"] == "client_error")
                    if errors >= 3:
                        raise RuntimeError(
                            "three Codex client errors, inspect before retrying"
                        )
            finally:
                for f in futures:
                    f.cancel()


if __name__ == "__main__":
    main()
