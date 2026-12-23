"""Local Codex transport test. Fixed loopback replies, no model request or real login."""

import argparse
import contextlib
import json
import re
import secrets
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import vocabulary_cases as vocabulary
from codex_paired import PROBE
from codex_snapshot import DEFAULT_GATEWAY, snapshot
from codex_trial import ALIASES, SYSTEM, config, setup

# This fixed, read-only client action only lists local synthetic tool names.
# Nothing in a request or in MCP output is evaluated as code.
INSPECT = """
const names=ALL_TOOLS.filter(t=>t.name.startsWith("mcp__bench__"))
  .map(t=>t.name.slice("mcp__bench__".length)).sort();
text("GF_NAMES="+names.join("|")+"=END");
""".strip()


def inline_inventory(tools, expected):
    """Validate received names and minimum function shapes before counting them."""
    groups = [t for t in tools if t.get("name") == "mcp__bench"]
    if len(groups) != 1 or groups[0].get("type") != "namespace":
        raise ValueError("expected one inline namespace")
    group = groups[0]
    actual = []
    for entry in group["tools"]:
        if (
            entry.get("type") != "function"
            or entry.get("defer_loading")
            or not entry.get("description")
            or entry.get("parameters", {}).get("type") != "object"
        ):
            raise ValueError("missing inline function definition")
        actual.append(entry["name"])
    if group.get("defer_loading") or sorted(actual) != sorted(expected):
        raise ValueError("unexpected inline inventory")
    return actual


def without_resources(envelope):
    """Account for the client's three MCP resource helpers separately."""
    tools, developer = envelope
    names = {"list_mcp_resources", "list_mcp_resource_templates", "read_mcp_resource"}
    helpers = [t for t in tools if t.get("name") in names]
    if (
        len(helpers) != len(names)
        or {t["name"] for t in helpers} != names
        or any(t.get("type") != "function" for t in helpers)
    ):
        raise ValueError("unexpected MCP resource helper set")
    return ([t for t in tools if t not in helpers], developer), helpers


def initial(request, *, inline=None):
    # Check both formats. Never save instructions, session identifiers or prompts.
    tools = list(request.get("tools", []))
    markers = 0
    developer = [request.get("instructions", "")]
    for item in request["input"]:
        if item["type"] == "additional_tools":
            tools.extend(item["tools"])
        elif item["type"] == "message":
            for content in item["content"]:
                text = content.get("text", "")
                if item.get("role") == "developer":
                    developer.append(
                        [
                            line
                            for line in text.splitlines()
                            if line.strip() and line.strip() != "- mcp__bench"
                        ]
                    )
                markers += sum(
                    line.strip() == "- mcp__bench" for line in text.splitlines()
                )
                if (
                    "mcp__bench__" in text
                    or "search_capabilities" in text
                    or "Read issues get by id" in text
                ):
                    raise ValueError("unexpected inline catalog in first request")
        else:
            raise ValueError("unrecognized initial input type")
    if inline:
        inline_inventory(tools, inline)
        tools = [t for t in tools if t.get("name") != "mcp__bench"]
    if not tools or "mcp__bench" in json.dumps(tools):
        raise ValueError("unexpected initial tool registration")
    return markers, (tools, developer)


def discovered(request):
    items = [
        i
        for i in request["input"]
        if i.get("type") == "custom_tool_call_output"
        and i.get("call_id") == "call_catalog"
    ]
    if len(items) != 1:
        raise ValueError("missing client inventory result")
    text = "".join(part.get("text", "") for part in items[0]["output"])
    match = re.search(r"GF_NAMES=([a-z0-9_|]*)=END", text)
    if not match:
        raise ValueError("missing or truncated tool names")
    return match[1].split("|") if match[1] else []


class LocalResponses(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        state = self.server
        size = int(self.headers.get("Content-Length", "0"))
        if (
            self.path != state.route + "/responses"
            or self.headers.get("Authorization")
            or not 0 < size <= 1024 * 1024
            or state.count >= 2
        ):
            return self.send_error(400)
        request = json.loads(self.rfile.read(size))
        if state.count == 0:
            state.markers, state.initial = initial(request, inline=state.inline)
        if state.count == 0 and state.inline is None:
            item = {
                "type": "custom_tool_call",
                "namespace": "functions",
                "name": "exec",
                "id": "fn_catalog",
                "call_id": "call_catalog",
                "input": INSPECT,
            }
        else:
            state.names = discovered(request) if state.inline is None else []
            item = {
                "type": "message",
                "role": "assistant",
                "id": "msg_ok",
                "content": [{"type": "output_text", "text": "OK"}],
            }
        state.count += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        response = {"id": f"resp_{state.count}", "object": "response"}
        self.emit("created", response=dict(response, status="in_progress"))
        self.emit("output_item.added", output_index=0, item=item)
        self.emit("output_item.done", output_index=0, item=item)
        self.emit(
            "completed", response=dict(response, status="completed", output=[item])
        )

    def emit(self, event, **payload):
        kind = "response." + event
        data = json.dumps(dict(type=kind, **payload))
        self.wfile.write(f"event: {kind}\ndata: {data}\n\n".encode())


class Endpoint(HTTPServer):
    def __init__(self, inline):
        super().__init__(("127.0.0.1", 0), LocalResponses)
        self.inline = inline
        self.count = 0
        self.route = "/" + secrets.token_hex(16) + "/v1"
        self.failed = False

    def handle_error(self, request, client_address):
        self.failed = True


def probe(root, mode, sidecar, names, model, *, inline=None):
    # The local config path occurs in Codex's generated developer messages.
    # Use a fresh directory at the exact same path for every route.
    home = root / "client"
    home.mkdir()
    env, options = config(
        "sidecar" if mode == "none" else mode, root / "profile", sidecar, names
    )
    env.update(CODEX_HOME=str(home), HOME=str(home))
    with Endpoint(inline) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}{server.route}"
            provider = (
                'model_providers.loopback={name="Local",base_url='
                + json.dumps(url)
                + ',wire_api="responses",requires_openai_auth=false,request_max_retries=0,stream_max_retries=0}'
            )
            flags = [] if mode == "none" else ["-c", options]
            proc = subprocess.run(
                [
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
                    "-c",
                    'model_provider="loopback"',
                    "-c",
                    provider,
                    *flags,
                    "--json",
                    "--color",
                    "never",
                    "-m",
                    model,
                    SYSTEM + PROBE,
                ],
                env=env,
                cwd=root / "empty",
                capture_output=True,
                timeout=45,
                check=False,
            )
        finally:
            server.shutdown()
            thread.join()
            home.rename(root / ("finished-" + mode))
        expected = 2 if inline is None else 1
        if proc.returncode or server.count != expected or server.failed:
            raise RuntimeError(f"unexpected local Codex protocol in {mode}")
        return server.markers, server.initial, server.names


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sidecar", type=Path, required=True)
    parser.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    parser.add_argument("--fastmcp", action="store_true")
    parser.add_argument("--vocabulary", action="store_true")
    parser.add_argument(
        "--inline-label",
        help="Use a local model label expected to inline the full MCP namespace",
    )
    args = parser.parse_args()
    model = args.inline_label or "gpt-6.3-astra"
    with snapshot(args.gateway, args.sidecar) as pinned:
        data = inspect_routes(pinned, args, model)
    print(json.dumps(data, indent=2))


def inspect_routes(pinned, args, model):
    binary = pinned.sidecar
    data = {
        "source": "loopback_simulation",
        "model_turns": 0,
        "codex": pinned.manifest["client"],
        "sidecar": subprocess.check_output([binary, "--version"], text=True).strip(),
        "model_label": model,
        "routes": {},
    }
    with contextlib.ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        (root / "empty").mkdir()
        aliases = vocabulary.aliases(ALIASES) if args.vocabulary else ALIASES
        routes = setup(
            root, stack, binary, action_aliases=aliases, gateway_binary=pinned.gateway
        )
        definitions = {
            t["name"]: (t.get("description"), t["inputSchema"])
            for t in routes["direct"][1]
        }
        data["inputs"] = pinned.inputs(definitions)
        if args.vocabulary:
            vocabulary.verify_aliases(routes["direct"][1], ALIASES)
            data["suite"] = "vocabulary"
            data["inputs"]["vocabulary"] = vocabulary.fingerprint(ALIASES)
        names = sorted(definitions)
        expected = {
            "none": [],
            "direct": names,
            "sidecar": [t["name"] for t in routes["sidecar"][1]],
        }
        if len(names) != 200 or len(expected["sidecar"]) != 5:
            raise RuntimeError("unexpected synthetic catalog")
        if args.fastmcp:
            from importlib.metadata import version

            data["fastmcp"] = version("fastmcp")
            expected["fastmcp"] = ["call_tool", "search_tools"]
        shared_helpers = None
        for mode, catalog in expected.items():
            normalized = sorted(k.replace(".", "_") for k in catalog)
            inline = normalized if args.inline_label else None
            markers, envelope, visible = probe(
                root, mode, binary, names, model, inline=inline
            )
            if mode == "none":
                control = envelope
            elif inline is not None:
                envelope, helpers = without_resources(envelope)
                if shared_helpers is not None and helpers != shared_helpers:
                    raise RuntimeError("inconsistent MCP resource helpers")
                shared_helpers = helpers
            if (
                markers != int(mode != "none" and inline is None)
                or envelope != control
                or (inline is None and sorted(visible) != normalized)
            ):
                raise RuntimeError(
                    f"changed tool exposure or incomplete catalog in {mode}"
                )
            if inline is None:
                data["routes"][mode] = {
                    "initial_namespace_markers": markers,
                    "initial_tools_equal_control": True,
                    "developer_text_equal_without_marker": True,
                    "verified_deferred_names": len(visible),
                }
            else:
                data["routes"][mode] = {
                    "initial_namespace_markers": markers,
                    "verified_inline_definitions": len(inline),
                    "resource_helpers": len(shared_helpers or []),
                    "other_tools_and_developer_text_equal_control": True,
                }
    return data


if __name__ == "__main__":
    main()
