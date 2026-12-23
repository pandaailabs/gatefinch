"""Feed the Quickstart readiness client synthetic protocol exchanges."""

import http.client
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from http_demo import Client

CHECK = Path(__file__).resolve().parents[1] / "examples/demo/quickstart.py"
TOOLS = ["doctor", "status", "open_login", "search_capabilities", "run"]


def replies(subject, names):
    results = [
        {"protocolVersion": "2025-06-18"},
        {"tools": [{"name": name} for name in TOOLS]},
        {
            "structuredContent": {
                "session": {"subject": subject},
                "visible_tools": len(names),
            }
        },
        {
            "structuredContent": {
                "matches": [{"name": name} for name in names],
                "total": len(names),
            }
        },
    ]
    return [
        {"jsonrpc": "2.0", "id": i, "result": result}
        for i, result in enumerate(results, 1)
    ]


def exchange(frames):
    return subprocess.run(
        [sys.executable, "-I", "-B", CHECK, "check"],
        input="".join(json.dumps(frame) + "\n" for frame in frames),
        capture_output=True,
        text=True,
        check=False,
        timeout=4,
    )


class Readiness(unittest.TestCase):
    def test_fresh_fixture_requires_discovery_on_its_own_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            events = root / "events"
            previous = None
            for _ in range(2):
                cmd = [
                    sys.executable,
                    "-B",
                    CHECK.with_name("upstream.py"),
                    "builds",
                    "--events",
                    events,
                ]
                with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) as proc:
                    try:
                        port = int(proc.stdout.readline())
                        (root / "endpoint").write_text(f"http://127.0.0.1:{port}/mcp")
                        current = Client(root).initialize()
                        if previous is not None:
                            previous.url = current.url
                            previous.send("tools/list", expected=404)
                        self.assert_status(port, 503)
                        self.assertEqual(current.tools(), ["get"])
                        self.assert_status(port, 204)
                        if previous is not None:
                            current.close_session()
                            self.assert_status(port, 503)
                        self.assertFalse(events.exists())
                        previous = current
                    finally:
                        proc.terminate()

    def assert_status(self, port, expected):
        probe = subprocess.run(
            ["bash", "--noprofile", "--norc", CHECK.with_name("ready.sh")],
            env={"GATEFINCH_DEMO_PORT": str(port), "PATH": os.environ["PATH"]},
            check=False,
            capture_output=True,
            timeout=3,
        )
        self.assertEqual(probe.returncode, 0 if expected == 204 else 1)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            conn.request("GET", "/ready")
            with conn.getresponse() as response:
                self.assertEqual(response.status, expected)
                self.assertEqual(response.read(), b"")
        finally:
            conn.close()

    def test_no_business_queries(self):
        frames = replies("developer", ["issues.get", "builds.get"])
        frames.insert(
            1, {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}
        )
        result = exchange(frames)
        self.assertEqual(result.returncode, 0, result.stderr)
        requests = [json.loads(s) for s in result.stdout.splitlines()]
        self.assertEqual(
            [r["method"] for r in requests[:3]],
            ["initialize", "notifications/initialized", "tools/list"],
        )
        self.assertEqual(
            [r["params"]["name"] for r in requests[3:]],
            ["doctor", "search_capabilities"],
        )
        self.assertEqual(exchange(replies("guest", ["issues.get"])).returncode, 0)

    def test_reject_wrong_role_and_directory(self):
        for subject in ("guest", "unknown"):
            result = exchange(replies(subject, ["issues.get", "builds.get"]))
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Ready:", result.stderr)

    def test_reject_protocol_failures(self):
        for bad in (
            {"id": 6},
            {"jsonrpc": "1.0"},
            {"error": {"message": "private-detail"}},
            {"result": {"isError": True}},
            {"result": {"extra": "x" * 65536}},
        ):
            frames = replies("guest", ["issues.get"])
            frames[-1].update(bad)
            result = exchange(frames)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("private-detail", result.stderr)
            self.assertLess(len(result.stderr), 180)


class DemoConfig(unittest.TestCase):
    def render(self, fmt, project="gatefinch-demo-587"):
        return subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                CHECK,
                fmt,
                "/opt/docker cli",
                "unix:///tmp/demo socket",
                project,
                '/tmp/β "示例" $HOME/compose.yaml',
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=4,
        )

    def test_single_argument_has_the_same_transport_as_the_config_file(self):
        spec = json.loads(self.render("json").stdout)["mcpServers"]
        self.assertEqual(
            tomllib.loads(self.render("--codex").stdout)["mcp_servers"], spec
        )
        cli = self.render("--codex-cli").stdout.strip()
        self.assertEqual(len(cli.splitlines()), 1)
        expected = {k: dict(v, required=True) for k, v in spec.items()}
        self.assertEqual(tomllib.loads(cli)["mcp_servers"], expected)

    def test_project_key_must_be_generated(self):
        for project in ("other", "gatefinch-demo-1.x", "gatefinch-demo-1\n[extra]"):
            result = self.render("--codex-cli", project)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
