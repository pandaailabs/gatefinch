"""Drive a temporary Codex app-server MCP client without a model turn."""

import contextlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from sidecar import DEMO, discover_pair, eventually, stop


class CodexClient:
    def __init__(
        self, stack, home, server, *, name="gatefinch", toml=None, override=None
    ):
        self.server_name = name
        codex = shutil.which("codex")
        if not codex:
            raise SystemExit("Install Codex CLI to run this optional client check")
        self.version = subprocess.check_output([codex, "--version"], text=True).strip()
        print(self.version, file=sys.stderr)
        flags = []
        if override is not None:
            if toml is not None or (home / "config.toml").exists():
                raise ValueError("expected a clean temporary profile")
            flags = ["-c", override]
        elif toml is None:
            command = json.dumps(server["command"])
            args = json.dumps(server["args"])
            toml = f"[mcp_servers.{name}]\ncommand = {command}\nargs = {args}\nrequired = true\n"
        if toml is not None:
            (home / "config.toml").write_text(toml)
        env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
        env.update(HOME=str(home), CODEX_HOME=str(home))
        self.proc = subprocess.Popen(
            [codex, *flags, "app-server", "--stdio"],
            cwd=home,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        stack.callback(stop, self.proc)
        self.queue = queue.Queue()
        self.next_id = 0
        threading.Thread(target=self.read, daemon=True).start()
        self.rpc(
            "initialize",
            {
                "clientInfo": {"name": "gatefinch_demo", "version": "1"},
                "capabilities": {"experimentalApi": True},
            },
        )
        self.rpc("initialized", {}, notify=True)
        # MCP registrations are scoped to a thread. No turn/start is sent.
        self.thread = self.rpc(
            "thread/start",
            {
                "cwd": str(home),
                "ephemeral": True,
                "approvalPolicy": "never",
                "sandbox": "read-only",
            },
        )["thread"]["id"]
        inventory = self.rpc(
            "mcpServerStatus/list",
            {"threadId": self.thread, "serverName": self.server_name},
        )
        if override is not None:
            assert not (home / "config.toml").exists()
        tools = inventory["data"][0]["tools"]
        assert set(tools) == {
            "status",
            "doctor",
            "open_login",
            "search_capabilities",
            "run",
        }

    def read(self):
        for line in self.proc.stdout:
            msg = json.loads(line)
            if "id" in msg:
                self.queue.put(msg)
        self.queue.put(None)

    def rpc(self, method, params, notify=False):
        self.next_id += 1
        msg = {"method": method, "params": params}
        if not notify:
            msg["id"] = self.next_id
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        if not notify:
            reply = self.queue.get(timeout=25)
            assert reply and reply.get("id") == self.next_id, method
            if "error" in reply:
                raise RuntimeError(
                    (method, reply["error"]["code"], reply["error"]["message"][:120])
                )
            return reply["result"]

    def request(self, method, params):
        assert method == "tools/call"
        return self.rpc(
            "mcpServer/tool/call",
            {
                "threadId": self.thread,
                "server": self.server_name,
                "tool": params["name"],
                "arguments": params["arguments"],
            },
        )

    def call(self, tool, **args):
        return self.request("tools/call", {"name": tool, "arguments": args})[
            "structuredContent"
        ]

    def run(self, name, **args):
        return self.call("run", name=name, arguments=args)


def run():
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        demo = subprocess.Popen(
            [sys.executable, DEMO / "start.py"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        stack.callback(stop, demo)
        config = json.loads(demo.stdout.readline())["mcpServers"]["gatefinch-demo"]
        client = CodexClient(stack, Path(tmp), config)
        assert not client.call("status")["logged_in"]
        eventually(
            lambda: (
                client.call("search_capabilities", resource="工单", action="详情").get(
                    "total"
                )
                == 1
            )
        )
        assert client.call("status")["subject"] == "developer"
        eventually(lambda: client.call("doctor")["visible_tools"] == 2)
        first, second = discover_pair(client)["results"]
        issue = client.run(first["matches"][0]["name"], id="OPS-42")
        result = client.run(second["matches"][0]["name"], id=issue["build"])
        assert result["id"] == "B-17" and result["step"] == "unit-tests"
        (Path(config["args"][1]) / "account").write_text("guest")
        assert client.call("open_login")["subject"] == "guest"
        discover_pair(client, guest=True)
        assert client.run("builds.get", id="B-17")["error_type"] == "denied"
        print("Codex MCP client passed OPS-42 -> B-17 and guest rejection")


if __name__ == "__main__":
    run()
