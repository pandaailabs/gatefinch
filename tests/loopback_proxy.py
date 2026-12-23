"""Run isolated local fixtures behind a counting proxy that never forwards traffic."""

import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from http_demo import Client, start
from log_live import config
from sidecar import stop


class Trap(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reject(self):
        with self.server.lock:
            self.server.attempts += 1
        self.send_response(502)
        self.end_headers()

    do_DELETE = do_POST = do_GET = do_CONNECT = reject


def external_control(env):
    # The local trap rejects CONNECT before making any connection to the target.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        backend = {
            "kind": "log_search",
            "provider": "loki",
            "url": "https://logs.invalid",
            "services": ["checkout"],
        }
        path = root / "config.json"
        path.write_text(json.dumps(config(backend)))
        gateway = start(path, root / "profile", **env)
        try:
            dev = Client(root / "profile", "developer").initialize()
            return "error_type" in dev.call("logs.query", service="checkout")
        finally:
            stop(gateway)


def probe(script):
    with ThreadingHTTPServer(("127.0.0.1", 0), Trap) as server:
        server.lock = threading.Lock()
        server.attempts = 0
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
        for key in ("http_proxy", "https_proxy", "all_proxy"):
            env[key] = env[key.upper()] = f"http://127.0.0.1:{server.server_port}"
        env["NO_PROXY"] = env["no_proxy"] = ""
        try:
            if script == "external_control":
                passed = external_control(env)
            else:
                result = subprocess.run(
                    [sys.executable, "-B", Path(__file__).with_name(script)],
                    capture_output=True,
                    timeout=90,
                    check=False,
                    env=env,
                )
                passed = result.returncode == 0
        finally:
            server.shutdown()
        return {"passed": passed, "proxy_requests": server.attempts}


if __name__ == "__main__":
    checks = {
        script: probe(script)
        for script in ("external_control", "remote.py", "log_search.py", "team.py")
    }
    print(json.dumps(checks, indent=2))
    if any(
        not v["passed"] or v["proxy_requests"] != int(k == "external_control")
        for k, v in checks.items()
    ):
        raise SystemExit(1)
