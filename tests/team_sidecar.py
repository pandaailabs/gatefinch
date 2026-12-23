"""Isolated HTTPS forwarding, synthetic provider and a headless browser stand-in."""

import contextlib
import http.client
import json
import os
import ssl
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from oidc_fixture import Team, provider
from sidecar import Sidecar, eventually


class Proxy(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        peer = http.client.HTTPConnection(
            "127.0.0.1", self.server.team.port, timeout=15
        )
        try:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self.path == "/token":
                self.server.grants.append(parse_qs(body.decode())["grant_type"][0])
            if self.path == "/revoke":
                self.server.revocations += 1
            if self.path == "/mcp" and self.command == "POST":
                msg = json.loads(body)
                if msg["method"] == "tools/call":
                    self.server.calls += 1
                    self.server.sessions.append(self.headers["mcp-session-id"])
                    if getattr(self.server, "reject", False):
                        self.server.reject = False
                        self.send_response(401)
                        self.send_header(
                            "WWW-Authenticate", 'Bearer error="invalid_token"'
                        )
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
            peer.request(self.command, self.path, body, dict(self.headers))
            reply = peer.getresponse()
            if (
                self.path == "/token"
                and reply.status == 200
                and getattr(self.server, "lose_grant", False)
            ):
                # The Gateway has already consumed the old grant. Lose only the reply.
                assert reply.read()
                self.server.lose_grant = False
                self.server.lost += 1
                self.close_connection = True
                return
            if (
                self.path == "/mcp"
                and self.command == "POST"
                and msg["method"] == "tools/call"
                and getattr(self.server, "reject_completed", False)
            ):
                # Consume the response first, after the synthetic upstream committed.
                assert reply.status == 200 and b"stored" in reply.read()
                self.server.reject_completed = False
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Bearer error="invalid_token"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(reply.status)
            for key, value in reply.getheaders():
                if key.lower() not in (
                    "connection",
                    "transfer-encoding",
                    "server",
                    "date",
                ):
                    self.send_header(key, value)
            self.end_headers()
            while chunk := reply.read1(32768):
                self.wfile.write(chunk)
        except (OSError, http.client.HTTPException):
            pass
        finally:
            peer.close()

    do_POST = do_GET
    do_DELETE = do_GET


def shim(root):
    path = root / ("open" if sys.platform == "darwin" else "xdg-open")
    path.write_text(f"""#!{sys.executable}
import sys, ssl, urllib.request, http.cookiejar
from urllib.parse import urlsplit
from pathlib import Path
ctx=ssl.create_default_context(cafile=str(Path(__file__).parent/"ca.pem"))
class Browser(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        assert urlsplit(newurl).hostname in ("localhost","127.0.0.1")
        return super().redirect_request(req,fp,code,msg,headers,newurl)
opener=urllib.request.build_opener(Browser,urllib.request.ProxyHandler({{}}),
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),urllib.request.HTTPSHandler(context=ctx))
with opener.open(sys.argv[1],timeout=5) as response:
    assert response.status==200 and response.url.startswith("http://127.0.0.1:")
""")
    path.chmod(0o700)


def main():
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        root = Path(tmp)
        idp = stack.enter_context(provider(root))
        proxy = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Proxy))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(root / "server.pem", root / "key.pem")
        proxy.socket = ctx.wrap_socket(proxy.socket, server_side=True)
        origin = f"https://localhost:{proxy.server_port}"
        team = proxy.team = Team(root, idp, origin)
        stack.callback(team.stop)
        proxy.calls = proxy.revocations = 0
        proxy.grants = []
        proxy.sessions = []
        idp.account = "member"
        idp.callback = origin + "/oidc/callback"
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        stack.callback(proxy.shutdown)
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
        assert not side.call("status")["logged_in"]
        assert side.call("doctor")["error_type"] == "login_required"
        assert (
            side.call("open_login", subject="member")["error_type"]
            == "invalid_arguments"
        )
        for code, expected in [
            ("access_denied", "login_denied"),
            ("server_error", "login_unavailable"),
            ("other_private_value", "login_denied"),
        ]:
            idp.reject = code
            result = side.call("open_login")
            assert result["error_type"] == expected and not result["auto_retry"]
            assert "internal-test-marker" not in json.dumps(result)
            assert "other_private_value" not in json.dumps(result)
            assert not side.call("status")["logged_in"]
            assert proxy.grants == [] and proxy.calls == 0
        idp.reject = None
        print(
            "Bound denials and provider errors returned without grant or upstream call"
        )
        result = side.call("open_login")
        assert result.get("subject") == "member", result.get("error_type")
        assert side.call("doctor")["visible_tools"] == 1
        assert side.run("logs.tail", contains="WARN")["lines"]
        time.sleep(5.1)
        with ThreadPoolExecutor(40) as pool:
            hits = list(
                pool.map(
                    lambda _: side.call("search_capabilities", query="logs"), range(40)
                )
            )
        assert all(r.get("matches") for r in hits)
        assert side.run("logs.tail", contains="WARN")["lines"]
        assert proxy.sessions[0] == proxy.sessions[1] and proxy.sessions[0]
        assert proxy.grants == ["authorization_code", "refresh_token"], proxy.grants
        assert proxy.calls == 2
        print(
            "HTTPS Sidecar PKCE login, 40 concurrent searches, one rotation, same session and two calls passed"
        )
        proxy.reject = True
        denied = side.run("logs.tail")
        assert denied["auto_retry"] is False and proxy.calls == 3
        check = side.call("doctor")
        assert check.get("visible_tools") == 1, check.get("error_type")
        assert proxy.grants.count("refresh_token") == 2 and proxy.calls == 3
        print(
            "Forced HTTP 401 did not replay the call. The next doctor refreshed once."
        )
        roles = team.config_data["roles"]["staff"]

        def allow(names):
            roles["allow"] = names
            temp = team.config.with_suffix(".new")
            temp.write_text(json.dumps(team.config_data))
            temp.replace(team.config)

        allow([])
        eventually(lambda: side.call("doctor").get("visible_tools") == 0)
        assert side.run("logs.tail")["error_type"] == "denied"
        allow(["logs.tail"])
        eventually(lambda: side.call("doctor").get("visible_tools") == 1)
        idp.account = "guest"
        assert side.call("open_login")["subject"] == "guest"
        assert proxy.revocations == 1
        assert not side.call("search_capabilities", query="logs")["matches"]
        assert side.run("logs.tail")["error_type"] == "denied"
        assert proxy.sessions[-1] != proxy.sessions[0]
        assert side.call("status")["subject"] == "guest"
        side.proc.terminate()
        side.proc.wait(timeout=5)
        stderr = side.proc.stderr.read()
        assert idp.last_id not in stderr and idp.secret not in stderr
        print(
            "Sidecar live revocation, account switch, grant revocation and guest denial passed"
        )


if __name__ == "__main__":
    main()
