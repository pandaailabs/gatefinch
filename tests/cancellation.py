"""Cancel an accepted synthetic write while the upstream withholds its reply."""

import argparse
import contextlib
import http.client
import io
import json
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path

from http_demo import Client, start
from sidecar import Sidecar, eventually, launch, stop
from team_routes import remote
from remote import Upstream


class HeldWrite(Upstream):
    """Count the wire requests. Ignore cancellation until the test releases the write."""

    def reply(self, code, msg=None):
        # The Gateway closes the POST once cancellation is accepted.
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            super().reply(code, msg)

    def do_POST(self):
        buf = self.rfile.read(int(self.headers["Content-Length"]))
        msg = json.loads(buf)
        sid = self.headers.get("Mcp-Session-Id")
        params = msg.get("params", {})
        if msg["method"] != "initialize" and sid != "test-session":
            return self.reply(404)
        if msg["method"] == "tools/list":
            tools = [
                {"name": key, "inputSchema": {"type": "object"}}
                for key in ("get", "slow_write")
            ]
            return self.reply(
                200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": tools}}
            )
        if msg["method"] == "notifications/cancelled":
            self.server.cancels.append((sid, params))
            # Withhold both responses. The transport must also free its POST worker.
            self.server.release.wait(6)
            self.server.control_released.set()
            return self.reply(202)
        if msg["method"] == "tools/call":
            self.server.calls.append((sid, msg["id"], params["name"]))
            if params["name"] == "slow_write":
                self.server.written.set()
                if not self.server.release.wait(10):
                    self.server.expired.set()
                result = {"content": [], "structuredContent": {"stored": True}}
                self.reply(200, {"jsonrpc": "2.0", "id": msg["id"], "result": result})
                self.server.finished.set()
                return
            result = {"content": [], "structuredContent": {"id": "extra"}}
            return self.reply(
                200, {"jsonrpc": "2.0", "id": msg["id"], "result": result}
            )
        saved = self.rfile
        try:
            self.rfile = io.BytesIO(buf)
            super().do_POST()
        finally:
            self.rfile = saved


def http_write(client, request_id):
    # rmcp ends a cancelled Streamable HTTP request without a normal tool reply.
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": "extra.slow_write", "arguments": {}},
        }
    )
    conn = http.client.HTTPConnection(client.url.hostname, client.url.port, timeout=6)
    try:
        conn.request("POST", client.url.path, body, client.headers)
        with conn.getresponse() as response:
            assert response.status == 200 and "text/event-stream" in response.getheader(
                "Content-Type", ""
            )
            for line in response:
                if line.startswith(b"data:") and line[5:].strip():
                    assert json.loads(line[5:]).get("id") != request_id
    finally:
        conn.close()


def exercise(root, stack, via, binary):
    server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), HeldWrite))
    server.written, server.release, server.finished, server.expired = [
        threading.Event() for _ in range(4)
    ]
    server.control_released = threading.Event()
    server.calls, server.cancels = [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    stack.callback(server.shutdown)
    _, port = launch(stack, "issues")
    config, profile = root / "config.json", root / "demo"
    config.write_text(
        json.dumps(
            {
                "version": 1,
                "sources": {
                    "extra": remote(
                        server.server_port,
                        "get",
                        "slow_write",
                        concurrency=1,
                        timeout_ms=8000,
                    ),
                    "issues": remote(port, "get"),
                },
                "roles": {
                    "dev": {
                        "members": [{"issuer": "demo", "subject": "developer"}],
                        "allow": ["extra.slow_write", "extra.get", "issues.get"],
                    }
                },
            }
        )
    )
    proc = start(config, profile)
    stack.callback(stop, proc)
    audit = []

    def drain():
        audit.extend(proc.stderr)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()

    def events():
        return [json.loads(line) for line in audit[:] if line.startswith("{")]

    def write_events():
        return [r["event"] for r in events() if r.get("tool") == "extra.slow_write"]

    peer = Client(profile, "developer").initialize()
    eventually(lambda: len(peer.tools()) == 3)
    if via == "direct":
        client = Client(profile, "developer").initialize()
        number = "held-test"

        def notify(data):
            client.send("notifications/cancelled", data, expected=202)

        run = client.call

        def write():
            http_write(client, number)
    else:
        (profile / "account").write_text("developer")
        client = Sidecar(stack, profile, binary=binary)
        assert client.call("doctor")["visible_tools"] == 3
        number = client.index + 1

        def notify(data):
            client.request("notifications/cancelled", data, notify=True)

        run = client.run

        def write():
            result = run("extra.slow_write")
            assert result["error_type"] == "cancelled"
            assert result["outcome_unknown"] and not result["auto_retry"]
            assert result["next_action"] == "verify_outcome_before_retry"

    cancel = {"requestId": number, "reason": "private-reason-marker"}
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(write)
        try:
            assert server.written.wait(3)
            assert len(server.calls) == 1
            sid, upstream_id, _ = server.calls[0]
            peer.send("notifications/cancelled", cancel, expected=202)
            notify({"requestId": "different-id"})
            assert peer.call("extra.get", id="busy")["error_type"] == "rate_limited"
            assert peer.call("issues.get", id="OPS-42")["build"] == "B-17"
            assert not server.cancels and not job.done()
            started = time.monotonic()
            notify(cancel)
            job.result(timeout=3)
            eventually(lambda: len(server.cancels) == 1 and len(write_events()) == 1, 3)
            stop_session, params = server.cancels[0]
            assert stop_session == sid and params.get("requestId") == upstream_id, (
                via,
                stop_session == sid,
                list(params),
                params.get("requestId") == upstream_id,
            )
            assert not params.get("reason") and set(params) <= {
                "reason",
                "requestId",
            }, list(params)
            assert run("extra.get", id="after")["id"] == "extra"
            elapsed = round(1000 * (time.monotonic() - started), 1)
            assert not server.expired.is_set() and not server.finished.is_set()
            assert not server.control_released.is_set()
            assert server.calls[1][0] == sid and server.calls[1][1] != upstream_id
        finally:
            server.release.set()
    assert server.finished.wait(2)
    notify(cancel)
    assert run("extra.get", id="late")["id"] == "extra"
    eventually(lambda: len(events()) == 5)
    stop(proc)
    reader.join(timeout=2)
    assert not reader.is_alive()
    assert all(
        key not in "".join(audit)
        for key in ["private-reason-marker", "OPS-42", "B-17", "stored"]
    )
    assert len(server.cancels) == 1 and [c[2] for c in server.calls] == [
        "slow_write",
        "get",
        "get",
    ]
    (event,) = write_events()
    assert (
        event["request_id"]
        and event["failure"] == "cancelled"
        and event["stage"] == "transport"
        and event["attempts"] == 1
    )
    return {
        "path": via,
        "writes": 1,
        "matching_cancellations": len(server.cancels),
        "audit_attempts": event["attempts"],
        "same_source_read_before_ack": True,
        "other_source_ok": True,
        "read_before_cancel_ack": True,
        "cancel_to_read_ms": elapsed,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sidecar", type=Path)
    args = p.parse_args()
    rows = []
    for via in ("direct", "sidecar"):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            rows.append(exercise(Path(tmp), stack, via, args.sidecar))
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
