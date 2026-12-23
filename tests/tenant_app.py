"""Isolated browser callbacks for the tenant test. No tenant is selected by default."""

import getpass
import json
import os
import queue
import secrets
import ssl
import subprocess
import sys
import threading
import uuid
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

from oidc_fixture import ROOT, Team, challenge, provider
from team_routes import TeamRoutes
from team_sidecar import Proxy, shim


def registration(settings):
    common = {"provider", "client_id", "port", "member", "guest"}
    name = settings["provider"]
    if name == "google":
        field = "hosted_domain"
        issuer = "https://accounts.google.com"
    elif name == "entra":
        field = "tenant_id"
        tenant = uuid.UUID(settings[field])
        if not tenant.int or str(tenant) != settings[field]:
            raise ValueError("invalid tenant")
        issuer = f"https://login.microsoftonline.com/{tenant}/v2.0"
    else:
        raise ValueError("expected google or entra")
    if set(settings) != common | {field}:
        raise ValueError("unexpected settings")
    if any(
        type(settings[k]) is not str or not settings[k].strip()
        for k in set(settings) - {"port"}
    ):
        raise ValueError("expected nonempty registration fields")
    port = settings["port"]
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("expected fixed non-privileged port")
    if settings["member"] == settings["guest"]:
        raise ValueError("expected two isolated test subjects")
    return issuer, {"provider": name, field: settings[field]}


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # Do not expose a callback URL or include request fields in tracebacks.
        self.failed.set()


class Observe(Proxy):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/oidc/callback":
            fields = parse_qs(url.query)
            self.server.callbacks.append(
                "provider_error"
                if "error" in fields
                else "code"
                if "code" in fields
                else "other"
            )
        super().do_GET()


class Callback(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        url = urlsplit(self.path)
        fields = parse_qs(url.query, keep_blank_values=True)
        if (
            url.path != "/callback"
            or not self.server.state
            or fields.get("state") != [self.server.state]
            or fields.get("iss") != [self.server.origin]
            or set(fields) not in ({"state", "iss", "code"}, {"state", "iss", "error"})
            or any(len(v) != 1 or not v[0] for v in fields.values())
        ):
            self.send_error(400)
            return
        self.server.state = None
        self.server.results.put(fields)
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Return to the local Gatefinch test.")


def server(stack, cls, port=0):
    obj = stack.enter_context(QuietServer(("127.0.0.1", port), cls))
    obj.failed = threading.Event()
    return obj


def start(stack, obj):
    threading.Thread(target=obj.serve_forever, daemon=True).start()
    stack.callback(obj.shutdown)


class App:
    def __init__(self, root, stack, live, attempt, *, simulation=None):
        if simulation is not None and (live is not None or attempt.interactive):
            raise ValueError("a simulation cannot use a tenant or interactive evidence")
        self.root = root
        self.live = live
        self.simulation = simulation
        if live:
            if live.is_relative_to(ROOT) or not sys.stdin.isatty():
                raise ValueError("interactive terminal required")
            settings = json.loads((live / "settings.json").read_text())
            issuer, oidc = registration(settings)
            self.provider = attempt.provider = settings["provider"]
            self.subjects = {k: settings[k] for k in ("member", "guest")}
            self.proxy = server(stack, Observe, settings["port"])
            self.idp = SimpleNamespace(issuer=issuer)
        else:
            self.provider = "loopback"
            self.subjects = {"member": "member", "guest": "guest"}
            self.proxy = server(stack, Observe)
            if simulation is None:
                self.idp = stack.enter_context(provider(root))
            else:
                self.idp = simulation.start(stack, root)
                self.provider = simulation.name
            shim(root)

        attempt.stage = "localhost_tls"
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        certs = live or root
        self.ca = certs / "ca.pem"
        tls.load_cert_chain(certs / "server.pem", certs / "key.pem")
        self.proxy.socket = tls.wrap_socket(self.proxy.socket, server_side=True)
        self.origin = f"https://localhost:{self.proxy.server_port}"
        self.idp.callback = self.origin + "/oidc/callback"
        if live:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                self.idp.secret = getpass.getpass(
                    "Isolated test application secret (hidden): "
                )
            if not self.idp.secret:
                raise ValueError("empty client secret")

        attempt.stage = "gateway_startup"
        self.routes = TeamRoutes(stack, root, self.idp.issuer, self.subjects["member"])

        def configure(cfg):
            self.routes.configure(cfg)
            if live:
                cfg["team"].update(oidc=oidc, client_id=settings["client_id"])
                # The localhost CA is for the test reverse proxy only.
                del cfg["team"]["ca_file"]
            elif simulation is not None:
                cfg["team"]["oidc"] = simulation.oidc

        self.team = self.proxy.team = Team(
            root, self.idp, self.origin, configure=configure
        )
        stack.callback(self.team.stop)
        self.routes.observe(self.team)
        self.proxy.calls = self.proxy.revocations = 0
        self.proxy.grants, self.proxy.sessions, self.proxy.callbacks = [], [], []
        self.receiver = server(stack, Callback)
        self.receiver.origin = self.origin
        self.receiver.results = queue.Queue()
        self.receiver.state = None
        self.team.redirect = f"http://127.0.0.1:{self.receiver.server_port}/callback"
        start(stack, self.receiver)
        start(stack, self.proxy)

    def environment(self):
        env = dict(os.environ)
        if not self.live:
            env["PATH"] = str(self.root) + os.pathsep + env["PATH"]
        return env

    def choose(self, role, route):
        if self.live:
            input(
                f"{route}: select the isolated {role} account. Press Enter to launch the browser. "
            )
        elif self.simulation is not None:
            self.simulation.choose(self.idp, role)
        else:
            self.idp.account = role
            self.idp.wrong_realm = role == "wrong_realm"
            self.idp.reject = "access_denied" if role == "foreign" else None

    def direct(self, role):
        self.choose(role, "direct")
        verifier = secrets.token_urlsafe(48)
        state = self.receiver.state = secrets.token_urlsafe(32)
        form = {
            "client_id": self.team.client_id,
            "redirect_uri": self.team.redirect,
            "resource": self.team.resource,
        }
        query = urlencode(
            dict(
                form,
                response_type="code",
                state=state,
                code_challenge=challenge(verifier),
                code_challenge_method="S256",
            )
        )
        url = self.origin + "/authorize?" + query
        cmd = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.run(
            [cmd, url],
            env=self.environment(),
            capture_output=True,
            timeout=30,
            check=True,
        )
        result = self.receiver.results.get(timeout=180 if self.live else 6)
        if role not in self.subjects:
            assert result.get("error") == ["access_denied"]
            return None
        grant = self.team.request(
            "POST",
            "/token",
            dict(
                form,
                grant_type="authorization_code",
                code=result["code"][0],
                code_verifier=verifier,
            ),
        )
        assert grant["subject"] == self.subjects[role]
        return grant
