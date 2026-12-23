"""Black-box checks for real HTTP, stdio, session isolation and hot reload."""

import contextlib
import json
import queue
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from http_demo import ROOT, Client, start

DEMO = ROOT / "examples/demo"
FIXTURE = ROOT / "target/debug/examples/gatefinch-demo"


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=4)


def launch(stack, service, events=None, probes=False):
    cmd = [FIXTURE, service]
    if events:
        cmd.extend(["--events", events])
    if probes:
        cmd.append("--probes")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)
    stack.callback(stop, proc)
    return proc, int(proc.stdout.readline())


class Sidecar:
    def __init__(
        self, stack, directory, binary=None, *, args=None, env=None, timeout=12
    ):
        binary = binary or ROOT / "target/debug/gatefinch-sidecar"
        self.timeout = timeout
        self.proc = subprocess.Popen(
            [binary, *(args or ["--demo", directory])],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        stack.callback(stop, self.proc)
        self.lock = threading.Lock()
        self.pending = {}
        self.index = 0
        threading.Thread(target=self.read, daemon=True).start()
        init = self.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "e2e", "version": "1"},
            },
        )
        assert init["protocolVersion"] == "2025-06-18"
        self.request("notifications/initialized", None, notify=True)
        assert {t["name"] for t in self.request("tools/list")["tools"]} == {
            "status",
            "doctor",
            "open_login",
            "search_capabilities",
            "run",
        }

    def read(self):
        for line in self.proc.stdout:
            reply = json.loads(line)
            if "id" in reply:
                self.pending.pop(reply["id"]).put(reply)

    def request(self, method, params=None, notify=False):
        with self.lock:
            self.index += 1
            msg = {"jsonrpc": "2.0", "method": method}
            if not notify:
                msg["id"] = self.index
                result = self.pending[self.index] = queue.Queue()
            if params is not None:
                msg["params"] = params
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()
        if not notify:
            reply = result.get(timeout=self.timeout)
            assert "result" in reply, reply.get("error", {}).get("code")
            return reply["result"]

    def call(self, tool, **args):
        return self.request("tools/call", {"name": tool, "arguments": args})[
            "structuredContent"
        ]

    def run(self, name, **args):
        return self.call("run", name=name, arguments=args)


def eventually(check, seconds=6):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.1)
    raise AssertionError("expected change did not become visible")


def discover_pair(client, *, guest=False):
    pair = client.call(
        "search_capabilities",
        queries=[
            {"resource": "工单", "action": "详情", "source": "issues"},
            {"resource": "build", "action": "failed", "source": "builds"},
        ],
    )
    first, second = pair["results"]
    assert first["matches"][0]["name"] == "issues.get"
    if guest:
        assert not second["matches"] and "builds.get" not in json.dumps(pair)
    else:
        assert second["matches"][0]["name"] == "builds.get"
        assert all(r["matches"][0]["required"] == ["id"] for r in [first, second])
    return pair


def workflow(client):
    issue_name = client.call("search_capabilities", query="工单详情")["matches"][0][
        "name"
    ]
    assert issue_name == "issues.get"
    schema = client.call("search_capabilities", name=issue_name)
    assert schema["inputSchema"]["required"] == ["id"]
    issue = client.run(issue_name, id="OPS-42")
    build_name = client.call("search_capabilities", query="failed build")["matches"][0][
        "name"
    ]
    assert build_name == "builds.get"
    result = client.request(
        "tools/call",
        {
            "name": "run",
            "arguments": {"name": build_name, "arguments": {"id": issue["build"]}},
        },
    )
    assert result["_meta"]["gatefinch/requestId"]
    assert result["structuredContent"]["step"] == "unit-tests"
    return result["structuredContent"]


def run():
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        base = Path(tmp)
        events = base / "events.jsonl"

        def count(kind, tool):
            if not events.exists():
                return 0
            return [json.loads(row) for row in events.read_text().splitlines()].count(
                [kind, tool]
            )

        _, issues_port = launch(stack, "issues", events, True)
        builds, builds_port = launch(stack, "builds", events)
        config = base / "gateway.yaml"
        text = (
            (DEMO / "gateway.yaml")
            .read_text()
            .replace("18801", str(issues_port))
            .replace("18802", str(builds_port))
        )

        def write(data):
            candidate = base / "next.yaml"
            candidate.write_text(data)
            candidate.replace(config)

        write(text)
        directory = base / "credentials"
        gateway = start(config, directory)
        stack.callback(stop, gateway)
        dev = Client(directory, "developer").initialize()
        guest = Client(directory, "guest").initialize()
        eventually(lambda: set(dev.tools()) == {"issues.get", "builds.get"})
        assert guest.tools() == ["issues.get"]
        issue = dev.call("issues.get", id="OPS-42")
        assert dev.call("builds.get", id=issue["build"])["step"] == "unit-tests"
        assert guest.call("builds.get", id="B-17")["error_type"] == "denied"
        client = Sidecar(stack, directory)
        assert not client.call("status")["logged_in"]
        assert client.call("doctor")["error_type"] == "login_required"
        assert (
            client.call("open_login", subject="developer")["error_type"]
            == "invalid_arguments"
        )
        account = directory / "account"
        assert (
            client.call("search_capabilities", query="工单")["error_type"]
            == "login_required"
        )
        account.write_text("unknown")
        assert client.call("doctor")["error_type"] == "demo_profile_unavailable"
        assert not client.call("status")["logged_in"]
        account.write_text("guest")
        cold = Sidecar(stack, directory)
        assert cold.call("doctor")["session"]["subject"] == "guest"
        account.write_text("developer")
        assert cold.call("search_capabilities", source="builds")["total"] == 0
        assert cold.run("builds.get", id="B-17")["error_type"] == "denied"
        assert not client.call("status")["logged_in"]
        assert client.run("issues.get", id="OPS-42")["error_type"] == "login_required"
        assert count("issues", "get") == 1
        started = time.perf_counter()
        with ThreadPoolExecutor(40) as pool:
            replies = list(
                pool.map(
                    lambda _: client.call("search_capabilities", query="工单详情"),
                    range(40),
                )
            )
        assert all(r["matches"][0]["name"] == "issues.get" for r in replies)
        elapsed = (time.perf_counter() - started) * 1000
        status = client.call("status")
        assert status["subject"] == "developer"
        assert status["directory_pages"] == 1, status
        print(
            "40 searches, 1 tools/list page,",
            status["directory_json_bytes"],
            "serialized JSON bytes,",
            round(elapsed, 1),
            "ms total",
        )
        found = client.call("search_capabilities", resource="工单", action="详情")
        assert [m["name"] for m in found["matches"]] == ["issues.get"]
        assert found["matches"][0]["required"] == ["id"]
        assert "inputSchema" not in found["matches"][0]
        search = {"resource": "build", "action": "failed", "source": "builds"}
        assert client.call("search_capabilities", **search)["total"] == 1
        assert client.call("status")["directory_pages"] == 1
        before_pair = (count("issues", "get"), count("builds", "get"))
        declared = client.request("tools/list")["tools"]
        schema = next(t["inputSchema"] for t in declared if t["name"] == "run")
        assert schema["additionalProperties"] is False
        assert schema["properties"]["arguments"]["additionalProperties"] is True
        for malformed in (
            {"id": "OPS-42", "arguments": {}},
            {"arguments": '{"id":"OPS-42"}'},
            {"arguments": ["OPS-42"]},
        ):
            rejected = client.call("run", name="issues.get", **malformed)
            assert rejected["error_type"] == "invalid_arguments"
            assert not rejected["auto_retry"] and not rejected["outcome_unknown"]
            assert "OPS-42" not in json.dumps(rejected)
        discover_pair(client)
        assert (count("issues", "get"), count("builds", "get")) == before_pair
        assert client.call("status")["directory_pages"] == 1
        assert (
            client.call(
                "search_capabilities",
                queries=[{"query": "工单"}, {"name": "builds.get"}],
            )["error_type"]
            == "invalid_arguments"
        )
        assert workflow(client)["id"] == "B-17"
        previous = client.run("issues.get")
        assert previous["next_action"] == "inspect_input_schema"
        assert client.call("search_capabilities", name="issues.get")["inputSchema"][
            "required"
        ] == ["id"]
        assert client.call("status")["directory_pages"] == 1
        corrected = client.request(
            "tools/call",
            {
                "name": "run",
                "arguments": {"name": "issues.get", "arguments": {"id": "OPS-42"}},
            },
        )
        pair = (previous["request_id"], corrected["_meta"]["gatefinch/requestId"])
        assert pair[0] and pair[1] and pair[0] != pair[1]
        assert corrected["structuredContent"]["build"] == "B-17"
        assert count("issues", "get") == 4
        assert (
            client.run("issues.get", id="limited")["next_action"] == "wait_before_retry"
        )
        opaque = client.run("issues.get", id="unknown-error")
        assert opaque[
            "error_type"
        ] == "tool_error" and "private-marker" not in json.dumps(opaque)
        assert client.run("issues.get", id="unknown")["error_type"] == "not_found"
        account.write_text("guest")
        assert client.call("open_login")["subject"] == "guest"
        assert client.call("search_capabilities", name="builds.get")["matches"] == []
        assert client.call("search_capabilities", **search)["matches"] == []
        discover_pair(client, guest=True)
        assert client.run("builds.get", id="B-17")["error_type"] == "denied"
        assert count("builds", "get") == 2
        account.write_text("unknown")
        assert client.call("open_login")["error_type"] == "demo_profile_unavailable"
        assert not client.call("status")["logged_in"]
        account.write_text("developer")
        client.call("open_login")
        assert client.call("doctor")["visible_tools"] == 2
        write(text.replace("[issues.get, builds.get]", "[issues.get]"))
        eventually(
            lambda: (
                client.call("search_capabilities", query="构建结果").get("total") == 0
            )
        )
        assert client.call("search_capabilities", **search)["matches"] == []
        discover_pair(client, guest=True)
        assert dev.call("builds.get", id="B-17")["error_type"] == "denied"
        assert client.run("builds.get", id="B-17")["error_type"] == "denied"
        assert count("builds", "get") == 2
        print(
            "Direct and Sidecar workflow, argument correction, switching, revocation and zero unauthorized upstream calls passed"
        )
        _, extra_port = launch(stack, "extra", events, True)
        names = ["get", "slow_write"] + [f"item{i:03}" for i in range(60)]
        extra = {
            "backend": {
                "kind": "mcp",
                "url": f"http://127.0.0.1:{extra_port}/mcp",
                "tools": names,
            },
            "timeout_ms": 200,
        }
        expanded = text.replace(
            "roles:", "  extra: " + json.dumps(extra) + "\nroles:"
        ).replace(
            "[issues.get, builds.get]",
            json.dumps(["issues.get", "builds.get"] + ["extra." + n for n in names]),
        )
        write(expanded)
        eventually(
            lambda: (
                client.call("search_capabilities", source="extra").get("total") == 62
            )
        )
        assert (
            client.call("search_capabilities", name="extra.item059")["inputSchema"][
                "type"
            ]
            == "object"
        )
        before = client.call("status")["directory_pages"]
        assert client.call("doctor")["visible_tools"] == 64
        assert client.call("status")["directory_pages"] == before + 2
        for invoke in [
            lambda: dev.call("extra.slow_write"),
            lambda: client.run("extra.slow_write"),
        ]:
            result = invoke()
            assert result["outcome_unknown"] and not result["auto_retry"]
            assert client.run("issues.get", id="OPS-42")["build"] == "B-17"
        time.sleep(1.4)
        assert count("extra", "slow_write") == 2
        stop(builds)
        assert client.run("builds.get", id="B-17")["error_type"] in (
            "transport",
            "denied",
            "unavailable",
        )
        assert client.run("issues.get", id="OPS-42")["build"] == "B-17"
        print(
            "Third source, paginated discovery, delayed writes (one dispatch per path) and upstream isolation passed"
        )


if __name__ == "__main__":
    run()
