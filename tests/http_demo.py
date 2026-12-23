"""Exercise Gateway ingress over loopback with independent MCP clients."""

import http.client
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
VERSION = "2025-06-18"


class Client:
    def __init__(self, directory, account=None):
        self.url = urlsplit((directory / "endpoint").read_text())
        self.headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if account:
            self.headers["Authorization"] = (
                "Bearer " + (directory / f"{account}.token").read_text()
            )
        self.counter = 0

    def send(self, method, params=None, expected=200, extra=None):
        self.counter += 1
        message = {"jsonrpc": "2.0", "method": method}
        if not method.startswith("notifications/"):
            message["id"] = self.counter
        if params is not None:
            message["params"] = params
        conn = http.client.HTTPConnection(self.url.hostname, self.url.port, timeout=4)
        try:
            conn.request(
                "POST", self.url.path, json.dumps(message), self.headers | (extra or {})
            )
            with conn.getresponse() as response:
                assert response.status == expected, (method, response.status, expected)
                if expected != 200:
                    return
                if method == "initialize":
                    session = response.getheader("mcp-session-id")
                    assert session
                    self.headers["Mcp-Session-Id"] = session
                if "text/event-stream" in response.getheader("Content-Type", ""):
                    for line in response:
                        if not line.startswith(b"data:") or not line[5:].strip():
                            continue
                        result = json.loads(line[5:])
                        if result.get("id") == self.counter:
                            if "error" in result:
                                raise RuntimeError(
                                    result["error"].get("message", "MCP request failed")
                                )
                            return result["result"]
                    raise AssertionError("MCP reply missing")
                return json.load(response)["result"]
        finally:
            conn.close()

    def close_session(self, expected=204):
        conn = http.client.HTTPConnection(self.url.hostname, self.url.port, timeout=4)
        try:
            conn.request("DELETE", self.url.path, headers=self.headers)
            with conn.getresponse() as response:
                assert response.status == expected, (response.status, expected)
                if expected == 204:
                    assert response.read() == b""
        finally:
            conn.close()

    def initialize(self):
        info = self.send(
            "initialize",
            {
                "protocolVersion": VERSION,
                "capabilities": {},
                "clientInfo": {"name": "demo", "version": "1"},
            },
        )
        self.headers["MCP-Protocol-Version"] = info["protocolVersion"]
        self.send("notifications/initialized", expected=202)
        return self

    def tools(self):
        return [t["name"] for t in self.send("tools/list")["tools"]]

    def call(self, name, **args):
        return self.send("tools/call", {"name": name, "arguments": args})[
            "structuredContent"
        ]


def start(config, directory, *, binary=None, **env):
    proc = subprocess.Popen(
        [
            binary or ROOT / "target/debug/gatefinch",
            config,
            "--demo-http",
            "0",
            directory,
        ],
        stderr=subprocess.PIPE,
        env=os.environ | env,
        text=True,
    )
    for _ in range(100):
        if proc.poll() is not None:
            raise AssertionError("HTTP demo startup failed")
        if (directory / "endpoint").exists() and (
            directory / "endpoint"
        ).stat().st_size:
            return proc
        time.sleep(0.05)
    proc.terminate()
    proc.wait(timeout=4)
    raise AssertionError("no demo endpoint")


def run():
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp) / "demo"
        config = Path(tmp) / "config.yaml"
        sample = (ROOT / "examples/demo-http.yaml").read_text()
        config.write_text(sample)
        proc = start(
            config, directory, GATEFINCH_LOG_PATH=str(ROOT / "examples/sample.txt")
        )
        try:
            assert directory.stat().st_mode & 0o077 == 0
            Client(directory).send("initialize", expected=401)
            Client(directory).close_session(expected=401)
            Client(directory, "developer").close_session(expected=400)
            dev = Client(directory, "developer").initialize()
            guest = Client(directory, "guest").initialize()
            dev.send(
                "tools/list",
                expected=403,
                extra={"Origin": "https://untrusted.example"},
            )
            guest.send(
                "tools/list",
                expected=404,
                extra={"Mcp-Session-Id": dev.headers["Mcp-Session-Id"]},
            )
            assert dev.tools() == ["logs.tail"] and not guest.tools()
            assert dev.call("logs.tail", contains="WARN")["lines"] == [
                "12:02 WARN build B-17 slow dependency"
            ]
            assert guest.call("logs.tail")["error_type"] == "denied"
            guest.close_session()
            guest.send("tools/list", expected=404)
            assert dev.tools() == ["logs.tail"]
            candidate = config.with_suffix(".new")
            candidate.write_text(sample.replace("allow: [logs.tail]", "allow: []"))
            candidate.replace(config)
            for _ in range(30):
                if not dev.tools():
                    break
                time.sleep(0.05)
            assert dev.call("logs.tail")["error_type"] == "denied"
            print(
                "HTTP demo authentication, identity isolation, hidden tools and live revocation passed"
            )
        finally:
            proc.terminate()
            proc.wait(timeout=5)
            log = proc.stderr.read()
            assert all(f.read_text() not in log for f in directory.glob("*.token"))


if __name__ == "__main__":
    run()
