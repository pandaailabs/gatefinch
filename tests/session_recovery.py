"""Exercise expiry and identity changes without OAuth support in the stdio client."""

import argparse
import contextlib
import json
import os
import ssl
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path

from oidc_fixture import Team, provider
from sidecar import Sidecar, eventually, launch
from team_routes import remote
from team_sidecar import Proxy, shim


class PausedBrowser(Proxy):
    def do_GET(self):
        if self.path.startswith("/authorize?") and self.server.pause:
            self.server.waiting.set()
            if not self.server.resume.wait(timeout=8):
                return self.send_error(408)
        super().do_GET()


def run(root, stack, binary):
    events = root / "events"
    _, port = launch(stack, "extra", events, True)

    def writes():
        return (
            sum(
                json.loads(line) == ["extra", "slow_write"]
                for line in events.read_text().splitlines()
            )
            if events.exists()
            else 0
        )

    def configure(cfg):
        cfg["team"]["access_seconds"] = 60
        cfg["sources"] = {"extra": remote(port, "get", "slow_write", timeout_ms=4000)}
        cfg["roles"]["staff"]["allow"] = ["extra.get", "extra.slow_write"]

    idp = stack.enter_context(provider(root))
    proxy = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), PausedBrowser))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(root / "server.pem", root / "key.pem")
    proxy.socket = ctx.wrap_socket(proxy.socket, server_side=True)
    origin = f"https://localhost:{proxy.server_port}"
    team = proxy.team = Team(root, idp, origin, configure=configure)
    stack.callback(team.stop)
    proxy.calls = proxy.revocations = 0
    proxy.grants = []
    proxy.sessions = []
    proxy.pause = False
    proxy.waiting = threading.Event()
    proxy.resume = threading.Event()
    idp.account = "member"
    idp.callback = origin + "/oidc/callback"
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    stack.callback(proxy.shutdown)
    shim(root)
    client = Sidecar(
        stack,
        None,
        binary=binary,
        args=[
            "--gateway",
            team.resource,
            "--ca-file",
            root / "ca.pem",
            "--session-only",
        ],
        env=dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"]),
    )
    assert client.call("open_login")["subject"] == "member"
    eventually(lambda: client.call("doctor").get("visible_tools") == 2)
    proxy.reject_completed = True
    result = client.run("extra.slow_write")
    assert not proxy.reject_completed and writes() == 1
    assert result["outcome_unknown"] and not result["auto_retry"]
    assert result["next_action"] == "verify_outcome_before_retry"
    assert proxy.calls == 1 and proxy.grants == ["authorization_code"]
    with ThreadPoolExecutor(40) as pool:
        searches = list(
            pool.map(
                lambda _: client.call("search_capabilities", name="extra.get"),
                range(40),
            )
        )
    assert all(r.get("name") == "extra.get" for r in searches)
    assert client.run("extra.get", id="test")["id"] == "extra"
    assert proxy.grants == ["authorization_code", "refresh_token"]
    assert proxy.calls == 2 and len(set(proxy.sessions)) == 1 and writes() == 1
    print(
        "Completed write followed by 401: one write, one rotation for 40 callers, same session"
    )
    with ThreadPoolExecutor(2) as pool:
        old = pool.submit(client.run, "extra.slow_write")
        eventually(lambda: writes() == 2)
        idp.account = "guest"
        proxy.pause = True
        started = time.monotonic()
        switch = pool.submit(client.call, "open_login")
        try:
            assert proxy.waiting.wait(timeout=4)
            result = old.result(timeout=2)
            elapsed = time.monotonic() - started
            assert not client.call("status")["logged_in"]
            before = proxy.calls
            for task in (
                lambda: client.run("extra.slow_write"),
                lambda: client.call("open_login"),
                lambda: client.call("search_capabilities", query="extra"),
            ):
                blocked = task()
                assert (
                    blocked["error_type"] == "login_in_progress"
                    and not blocked["auto_retry"]
                    and not blocked["outcome_unknown"]
                )
            assert proxy.calls == before
        finally:
            proxy.resume.set()
        assert switch.result(timeout=5)["subject"] == "guest"
        print(
            "Old request ended in",
            round(elapsed, 3),
            "s from switch, 3 actions blocked during browser login",
        )
    assert result["error_type"] == "identity_changed" and result["outcome_unknown"]
    assert not result["auto_retry"] and "stored" not in result
    assert client.call("search_capabilities", name="extra.get")["matches"] == []
    assert client.run("extra.slow_write")["error_type"] == "denied"
    assert writes() == 2 and proxy.revocations == 1
    print(
        "Late prior-account result suppressed, previous grant revoked, guest write denied"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sidecar", type=Path)
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        run(Path(tmp), stack, parser.parse_args().sidecar)
