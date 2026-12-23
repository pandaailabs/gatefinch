"""Readiness and client configuration for the isolated Compose demonstration."""

import json
import re
import signal
import sys
import time

VERSION = "2025-06-18"
TOOLS = {"status", "doctor", "open_login", "search_capabilities", "run"}


def config(fmt, docker, endpoint, project, path):
    args = [
        "--host",
        endpoint,
        "compose",
        "-p",
        project,
        "-f",
        path,
        "--env-file",
        "/dev/null",
        "exec",
        "-T",
        "gateway",
        "gatefinch-sidecar",
        "--demo",
        "/tmp/demo",
    ]
    if fmt in {"--codex", "--codex-cli"}:
        # The shell supplies a generated project name, never an external TOML key.
        if not re.fullmatch(r"gatefinch-demo-[0-9]+", project):
            raise ValueError("invalid demo project name")
        # Quote the values once. The command-line form is a single argv element.
        command = json.dumps(docker, ensure_ascii=False)
        argv = json.dumps(args, ensure_ascii=False)
        key = f"mcp_servers.{project}"
        if fmt == "--codex-cli":
            return f"{key}={{command={command},args={argv},required=true}}"
        return f"[{key}]\ncommand = {command}\nargs = {argv}"
    return json.dumps(
        {"mcpServers": {project: {"command": docker, "args": args}}}, ensure_ascii=False
    )


def request(method, params, number=None):
    msg = {"jsonrpc": "2.0", "method": method, "params": params}
    if number is not None:
        msg["id"] = number
    print(json.dumps(msg), flush=True)
    if number is None:
        return
    while True:
        line = sys.stdin.buffer.readline(65537)
        if not line or len(line) > 65536:
            raise SystemExit("The Sidecar closed or returned an oversized reply.")
        reply = json.loads(line)
        if reply.get("jsonrpc") != "2.0":
            raise SystemExit("Invalid JSON-RPC response from Sidecar.")
        if "id" not in reply and reply.get("method", "").startswith("notifications/"):
            continue
        if (
            reply.get("id") != number
            or "error" in reply
            or "result" not in reply
            or reply["result"].get("isError")
        ):
            raise SystemExit(f"Sidecar protocol failure during {method}.")
        return reply["result"]


def check():
    init = request(
        "initialize",
        {
            "protocolVersion": VERSION,
            "capabilities": {},
            "clientInfo": {"name": "gatefinch-demo-check", "version": "1"},
        },
        1,
    )
    if init["protocolVersion"] != VERSION:
        raise SystemExit("Unexpected MCP protocol version.")
    request("notifications/initialized", {})
    tools = request("tools/list", {}, 2)["tools"]
    if len(tools) != 5 or {t["name"] for t in tools} != TOOLS:
        raise SystemExit("Expected the five Sidecar tools.")
    expected = {"developer": ["issues.get", "builds.get"], "guest": ["issues.get"]}
    subject = None
    missing = set()
    for attempt in range(12):
        n = 3 + 2 * attempt
        result = request("tools/call", {"name": "doctor", "arguments": {}}, n)[
            "structuredContent"
        ]
        current = result.get("session", {}).get("subject")
        if current not in expected or (subject is not None and current != subject):
            raise SystemExit(
                "Cannot load the selected demo account. Select developer or guest."
            )
        subject = current
        data = request(
            "tools/call", {"name": "search_capabilities", "arguments": {}}, n + 1
        )["structuredContent"]
        names = {m["name"] for m in data["matches"]}
        missing = set(expected[subject]) - names
        if names - set(expected[subject]):
            raise SystemExit(
                "Unexpected tools in demo directory. Check the demo permissions."
            )
        if not missing and result["visible_tools"] == len(names) == data["total"]:
            print(
                f"Ready: {subject}, five Sidecar tools, {len(names)} authorized business tools.",
                file=sys.stderr,
            )
            return
        time.sleep(1)
    raise SystemExit(
        "Directory not ready. Check these demo tools: " + ", ".join(sorted(missing))
    )


if __name__ == "__main__":
    if sys.argv[1] == "check":
        signal.alarm(30)
        try:
            check()
        except (KeyError, ValueError, TypeError, AttributeError, BrokenPipeError):
            raise SystemExit(
                "Invalid Sidecar response. Check the selected demo version."
            ) from None
    else:
        print(config(*sys.argv[1:]))
