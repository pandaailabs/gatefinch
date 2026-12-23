"""Check cache expiry and paging on a real Sidecar if list-change events cannot arrive."""

import argparse
import contextlib
import http.client
import json
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from catalog_fixture import directory
from http_demo import Client, start
from sidecar import Sidecar, eventually, launch, stop
from team_routes import remote


class PostOnly(BaseHTTPRequestHandler):
    """Local fault injector. Keep the real Gateway in charge of every POST."""

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.no_stream.set()
        self.send_response(405)
        self.send_header("Allow", "POST, DELETE")
        self.end_headers()

    def do_POST(self):
        if self.path != "/mcp":
            return self.send_error(404)
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if body:
            msg = json.loads(body)
            if msg["method"] == "tools/list":
                cursor = (msg.get("params") or {}).get("cursor")
                self.server.pages.append(bool(cursor))
                if cursor and self.server.hold.is_set():
                    self.server.waiting.set()
                    if not self.server.release.wait(5):
                        return self.send_error(504)
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=8)
        try:
            headers = {
                k: v
                for k, v in self.headers.items()
                if k.lower() not in ("connection", "host")
            }
            conn.request(self.command, self.path, body, headers)
            reply = conn.getresponse()
            self.send_response(reply.status)
            for name in ("Content-Type", "Mcp-Session-Id"):
                if reply.getheader(name):
                    self.send_header(name, reply.getheader(name))
            self.end_headers()
            while data := reply.read1(32768):
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            conn.close()

    do_DELETE = do_POST


def burst(side, expected):
    gate = threading.Barrier(40, timeout=8)

    def search(_):
        gate.wait()
        return side.call("search_capabilities", source="extra")

    with ThreadPoolExecutor(40) as pool:
        start = time.monotonic()
        results = list(pool.map(search, range(40)))
    assert all(r["total"] == expected for r in results)
    return round((time.monotonic() - start) * 1000, 2)


def exercise(root, stack, binary):
    events = root / "events"
    _, port = launch(stack, "extra", events, True)
    names = ["get", *[f"item{i:03}" for i in range(60)]]
    tools = ["extra." + name for name in names]
    config = root / "config.json"

    def replace(allowed):
        data = {
            "version": 1,
            "sources": {"extra": remote(port, *names)},
            "roles": {
                "staff": {
                    "members": [{"issuer": "demo", "subject": "developer"}],
                    "allow": allowed,
                }
            },
        }
        tmp = config.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(config)

    replace(tools)
    profile = root / "demo"
    gateway = start(config, profile)
    stack.callback(stop, gateway)
    direct = Client(profile, "developer").initialize()
    eventually(lambda: len(directory(direct)) == len(names))
    proxy = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), PostOnly))
    endpoint = profile / "endpoint"
    proxy.port = urlsplit(endpoint.read_text()).port
    proxy.pages = []
    proxy.no_stream = threading.Event()
    proxy.hold = threading.Event()
    proxy.waiting = threading.Event()
    proxy.release = threading.Event()
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    stack.callback(proxy.shutdown)
    endpoint.write_text(f"http://127.0.0.1:{proxy.server_port}/mcp")
    (profile / "account").write_text("developer")
    cached, active = [Sidecar(stack, profile, binary=binary) for _ in range(2)]
    cold = burst(cached, 61)
    assert proxy.no_stream.wait(3)
    first = cached.call("status")
    assert proxy.pages == [False, True] and first["directory_pages"] == 2
    assert active.call("doctor")["visible_tools"] == 61
    assert proxy.pages == [False, True] * 2
    assert active.run("extra.get", id="demo")["id"] == "extra"
    started = time.monotonic()
    replace(tools[1:])
    eventually(lambda: "extra.get" not in direct.tools())
    for side in (cached, active):
        # Confirm that notifications were actually lost for both clients.
        assert side.call("search_capabilities", name="extra.get")["name"] == "extra.get"
    assert direct.call("extra.get", id="demo")["error_type"] == "denied"
    assert active.run("extra.get", id="demo")["error_type"] == "denied"
    assert active.call("search_capabilities", name="extra.get")["matches"] == []
    assert proxy.pages == [False, True] * 3
    after_denial = round(time.monotonic() - started, 3)
    assert events.read_text().splitlines() == [json.dumps(["extra", "get"])]
    print(
        "Revocation verified. Waiting for natural expiry without notifications.",
        flush=True,
    )

    # Avoid polling the cached client. Its first post-expiry lookup is a 40-way burst.
    time.sleep(max(0, started + 60 - time.monotonic()))
    before = len(proxy.pages)
    expired = burst(cached, 60)
    assert proxy.pages[before:] == [False, True]
    final = cached.call("status")
    assert final["directory_pages"] == 4
    assert final["directory_revision"] != first["directory_revision"]
    assert cached.call("search_capabilities", name="extra.get")["matches"] == []

    # Hold page two until page one's cursor becomes invalid. No partial cache may escape.
    proxy.hold.set()
    with ThreadPoolExecutor(1) as executor:
        refresh = executor.submit(active.call, "doctor")
        try:
            assert proxy.waiting.wait(3)
            replace(tools[-1:])
            eventually(lambda: direct.tools() == tools[-1:])
        finally:
            proxy.release.set()
        assert refresh.result()["error_type"] == "catalog_unavailable"
    assert active.call("search_capabilities", source="extra")["total"] == 1
    assert active.call("search_capabilities", name=tools[1])["matches"] == []
    assert proxy.pages[before + 2 :] == [False, True, False]
    # Empty should remain observable, but must never be used for a subsequent hit.
    replace([])
    eventually(lambda: direct.tools() == [])
    assert active.call("doctor")["visible_tools"] == 0
    assert active.call("search_capabilities", source="extra")["total"] == 0
    replace(tools[:1])
    eventually(lambda: direct.tools() == tools[:1])
    assert active.call("search_capabilities", name="extra.get")["name"] == "extra.get"
    assert proxy.pages[-3:] == [False] * 3
    assert events.read_text().splitlines() == [json.dumps(["extra", "get"])]
    return {
        "fixture": "local_gateway_no_get_stream",
        "initial_tools": 61,
        "after_revocation": 60,
        "searches_per_burst": 40,
        "cold": {
            "list_requests": 2,
            "json_bytes": first["directory_json_bytes"],
            "ms": cold,
        },
        "expired": {
            "list_requests": 2,
            "json_bytes": final["directory_json_bytes"] - first["directory_json_bytes"],
            "ms": expired,
        },
        "reload_and_denial_refresh_seconds": after_denial,
        "unauthorized_dispatches": 0,
        "mixed_revision_result": "catalog_unavailable",
        "recovered_tools": 1,
        "empty_result_reused": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sidecar", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        result = exercise(Path(tmp), stack, args.sidecar)
    data = json.dumps(result, indent=2)
    print(data)
    if args.output:
        with args.output.open("x") as out:
            print(data, file=out)
