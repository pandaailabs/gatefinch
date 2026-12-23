"""Separate local user requests from authenticated upstream service traffic."""

import contextlib
import io
import json
import os
import secrets
import ssl
import tempfile
import threading
import time
from collections import Counter
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from catalog_fixture import Fixture, record
from oidc_fixture import Team, provider
from request_metrics import summarize
from sidecar import Sidecar, eventually
from team import Direct
from team_sidecar import Proxy, shim


class Service(Fixture):
    def do_POST(self):
        headers = self.headers.get_all("Authorization") or []
        if len(headers) != 1 or not secrets.compare_digest(
            headers[0], "Bearer " + self.server.credential
        ):
            self.server.rejected += 1
            return self.send_error(401)
        body = self.rfile.read(int(self.headers["Content-Length"]))
        request = json.loads(body)
        method = request["method"]
        self.server.methods[method] += 1
        if method == "tools/call":
            self.server.tools[request["params"]["name"]] += 1
        stream = self.rfile
        try:
            self.rfile = io.BytesIO(body)
            super().do_POST()
        finally:
            self.rfile = stream


def serve(stack, server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    stack.callback(server.shutdown)


def exercise(root, stack):
    upstream = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Service))
    upstream.credential = secrets.token_urlsafe(32)
    upstream.methods = Counter()
    upstream.tools = Counter()
    upstream.sessions = set()
    upstream.rejected = 0
    serve(stack, upstream)
    idp = stack.enter_context(provider(root))
    proxy = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Proxy))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(root / "server.pem", root / "key.pem")
    proxy.socket = ctx.wrap_socket(proxy.socket, server_side=True)
    origin = f"https://localhost:{proxy.server_port}"
    idp.callback = origin + "/oidc/callback"

    def configure(cfg):
        cfg["team"]["access_seconds"] = 120
        cfg["sources"] = {
            "tickets": {
                "backend": {
                    "kind": "mcp",
                    "url": f"http://127.0.0.1:{upstream.server_port}/issues",
                    "tools": ["get", "history"],
                    "bearer_env": "FIXTURE_SERVICE",
                }
            }
        }
        cfg["roles"]["staff"]["allow"] = ["tickets.get", "tickets.history"]
        cfg["roles"]["reader"] = {
            "members": [{"issuer": idp.issuer, "subject": "guest"}],
            "allow": ["tickets.get"],
        }

    # Only the Gateway process gets this synthetic upstream credential.
    with patch.dict(os.environ, {"FIXTURE_SERVICE": upstream.credential}):
        team = proxy.team = Team(root, idp, origin, configure=configure)
    stack.callback(team.stop)
    proxy.calls = proxy.revocations = 0
    proxy.sessions = []
    proxy.grants = []
    serve(stack, proxy)
    shim(root)
    side = Sidecar(
        stack,
        None,
        args=[
            "--gateway",
            team.resource,
            "--ca-file",
            root / "ca.pem",
            "--session-only",
        ],
        env=dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"]),
    )
    audit = {}
    leaked = []

    def drain():
        for line in team.proc.stderr:
            if any(v in line for v in (upstream.credential, idp.secret, "OPS-970")):
                leaked.append(True)
            if line.startswith("{"):
                item = json.loads(line)
                if "event" in item:
                    audit[item["event"]["request_id"]] = item

    threading.Thread(target=drain, daemon=True).start()
    Direct(team).send("initialize", expected=401)
    assert side.call("doctor")["error_type"] == "login_required"
    eventually(lambda: upstream.methods["tools/list"] > 0)
    assert not upstream.tools
    rows = []
    directories = Counter()
    logins = Counter()
    for subject in ("member", "guest"):
        idp.account = subject
        credential = team.request("POST", "/token", team.authorize({"sub": subject}))
        direct = Direct(team, credential["access_token"]).initialize()
        logins["direct"] += 1
        visible = (
            ["tickets.get", "tickets.history"]
            if subject == "member"
            else ["tickets.get"]
        )
        assert sorted(direct.tools()) == visible
        directories["direct"] += 1
        assert side.call("open_login")["subject"] == subject
        logins["sidecar"] += 1
        check = side.call("doctor")
        assert check["visible_tools"] == len(visible)
        pages = check["session"]["directory_pages"]
        assert pages == 1
        directories["sidecar"] += pages
        pair = side.call(
            "search_capabilities",
            queries=[{"query": "tickets.get"}, {"query": "tickets.history"}],
        )
        assert pair["results"][0]["matches"][0]["name"] == "tickets.get"
        # Free-text queries can suggest other visible tools. Check each name against
        # the user directory, including partial matches in the second result.
        history = [t["name"] for t in pair["results"][1]["matches"]]
        assert ("tickets.history" in history) == (subject == "member")
        assert all(
            t["name"] in visible
            for matches in pair["results"]
            for t in matches["matches"]
        )
        assert subject == "member" or "tickets.history" not in json.dumps(pair)
        assert side.call("status")["directory_pages"] == pages
        for route, client in (("direct", direct), ("sidecar", side)):
            for operation in ("get", "history"):
                tool = "tickets." + operation
                params = {"name": tool, "arguments": {"id": "OPS-970"}}
                start = time.perf_counter()
                if route == "direct":
                    response = client.send("tools/call", params)
                else:
                    response = client.request(
                        "tools/call", {"name": "run", "arguments": params}
                    )
                elapsed = (time.perf_counter() - start) * 1000
                assert upstream.credential not in json.dumps(response)
                request = response["_meta"]["gatefinch/requestId"]
                result = response["structuredContent"]
                if tool in visible:
                    assert (
                        result["value"]
                        == record("issues." + operation, "OPS-970")["value"]
                    )
                    outcome = "ok"
                else:
                    assert (
                        result["error_type"] == "denied"
                        and result["request_id"] == request
                    )
                    outcome = "denied"
                rows.append(
                    {
                        "subject": subject,
                        "path": route,
                        "tool": tool,
                        "elapsed": elapsed,
                        "request": request,
                        "result": outcome,
                        "stage": "tool" if outcome == "ok" else "authorization",
                    }
                )
    eventually(lambda: len(audit) == len(rows))
    assert not leaked and len({r["request"] for r in rows}) == 8
    for r in rows:
        a = audit[r["request"]]
        assert a["issuer"] == idp.issuer and a["principal"] == r["subject"]
        assert a["tool"] == r["tool"] and a["event"]["attempts"] == int(
            r["result"] == "ok"
        )
        assert a["event"]["stage"] == r["stage"] and not a["dropped"]
    assert upstream.rejected == 0 and upstream.tools == {"get": 4, "history": 2}
    assert proxy.calls == 4 and proxy.grants == ["authorization_code"] * 2
    return {
        "user_logins": logins,
        "unauthenticated_rejections": {"direct": 1, "sidecar": 1},
        "user_directory_pages": directories,
        "cached_paired_lookups": 2,
        "user_business": summarize(rows),
        "upstream_service": {
            "directory_pages": upstream.methods["tools/list"],
            "business_calls": upstream.tools,
            "unexpected_credentials": upstream.rejected,
        },
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        print(json.dumps(exercise(Path(tmp), stack), indent=2))
