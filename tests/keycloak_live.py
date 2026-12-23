"""Real local Keycloak and ephemeral Chrome browser with synthetic accounts."""

import argparse
import base64
import contextlib
import hashlib
import http.client
import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from oidc_fixture import Team, challenge, tls_context
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright
from sidecar import Sidecar, eventually
from team import Direct
from team_routes import TeamRoutes
from team_sidecar import Proxy


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def keycloak(home, root, stack, origin):
    # The distribution copy, embedded DB, realm and all credentials are disposable.
    kc = root / "kc"
    shutil.copytree(home, kc, ignore=shutil.ignore_patterns("data", "log", "logs"))
    realm = kc / "data/import"
    realm.mkdir(parents=True)
    host = f"https://localhost:{port()}"
    idp = SimpleNamespace(
        issuer=host + "/realms/gf",
        secret=secrets.token_urlsafe(32),
        password=secrets.token_urlsafe(32),
        subjects={u: str(uuid.uuid4()) for u in ["member", "guest"]},
    )

    def tenant(name):
        return {
            "realm": name,
            "enabled": True,
            "clients": [
                {
                    "clientId": "fixture",
                    "protocol": "openid-connect",
                    "secret": idp.secret,
                    "publicClient": False,
                    "standardFlowEnabled": True,
                    "redirectUris": [origin + "/oidc/callback"],
                }
            ],
            "users": [
                {
                    "id": subject if name == "gf" else str(uuid.uuid4()),
                    "username": user,
                    "email": user + "@example.org",
                    "firstName": "Example",
                    "lastName": "User",
                    "emailVerified": True,
                    "enabled": True,
                    "credentials": [
                        {"type": "password", "value": idp.password, "temporary": False}
                    ],
                }
                for user, subject in idp.subjects.items()
            ],
        }

    for name in ["gf", "other"]:
        (realm / (name + "-realm.json")).write_text(json.dumps(tenant(name)))
    log = stack.enter_context((root / "realm.log").open("w"))
    proc = subprocess.Popen(
        [
            kc / "bin/kc.sh",
            "start-dev",
            "--import-realm",
            "--hostname=" + host,
            "--http-host=127.0.0.1",
            "--http-enabled=false",
            "--https-port=" + str(urlsplit(host).port),
            "--https-certificate-file=" + str(root / "server.pem"),
            "--https-certificate-key-file=" + str(root / "key.pem"),
            "--cache=local",
        ],
        cwd=kc,
        stdout=log,
        stderr=subprocess.STDOUT,
        env={
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "LANG", "JAVA_HOME", "TMPDIR", "HOME")
        },
    )

    def cleanup():
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    stack.callback(cleanup)
    ctx = ssl.create_default_context(cafile=str(root / "ca.pem"))

    def ready():
        if proc.poll() is not None:
            text = (root / "realm.log").read_text()
            issues = [
                l
                for l in text.splitlines()
                if "ERROR" in l and not any(v in l for v in [idp.secret, idp.password])
            ]
            raise RuntimeError(
                "Keycloak failed to start. " + str([l[:130] for l in issues[-3:]])
            )
        conn = http.client.HTTPSConnection(
            "localhost", urlsplit(host).port, timeout=3, context=ctx
        )
        try:
            conn.request("GET", "/realms/gf/.well-known/openid-configuration")
            return conn.getresponse().status == 200
        except OSError:
            return False
        finally:
            conn.close()

    eventually(ready, 150)
    print("Disposable Keycloak realm ready", flush=True)
    return idp


def visit(browser, idp, login, user, direct=False, wrong=False):
    context = browser.new_context()
    page = context.new_page()
    page.set_default_timeout(15000)
    captured = idp.replies
    captured.clear()
    failures = []
    page.on(
        "requestfailed", lambda r: failures.append((urlsplit(r.url).path, r.failure))
    )
    status = 0

    def route(r):
        url = urlsplit(r.request.url)
        if url.hostname not in ["127.0.0.1", "localhost"]:
            return r.abort()
        return r.continue_()

    page.route("**/*", route)
    step = "redirect"
    try:
        page.goto(login)
        step = "form"
        page.locator('input[name="username"]').fill(user)
        page.locator('input[name="password"]').fill(idp.password)
        step = "callback"
        with page.expect_navigation(wait_until="domcontentloaded") as navigation:
            page.locator("#kc-login").click()
        status = navigation.value.status
        assert status == 200 and urlsplit(page.url).path == "/callback"
        if wrong and not direct:
            assert "Sign-in denied" in page.locator("body").inner_text()
        return captured
    except (AssertionError, BrowserError) as e:
        raise AssertionError(
            f"{step} failed at {urlsplit(page.url).path} ({type(e).__name__}, {status}, {failures[-2:]})"
        ) from None
    finally:
        context.close()


def direct_login(team, browser, user, wrong=False):
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    form = {
        "client_id": team.client_id,
        "redirect_uri": team.redirect,
        "resource": team.resource,
    }
    params = dict(
        form,
        response_type="code",
        state=state,
        code_challenge=challenge(verifier),
        code_challenge_method="S256",
    )
    team.proxy.use_other = wrong
    replies = visit(
        browser,
        team.idp,
        team.origin + "/authorize?" + urlencode(params),
        user,
        True,
        wrong,
    )
    team.proxy.use_other = False
    (reply,) = replies
    if wrong:
        assert reply == {
            "error": ["access_denied"],
            "state": [state],
            "iss": [team.origin],
        }
        return None
    assert reply["state"] == [state] and reply["iss"] == [team.origin]
    return team.request(
        "POST",
        "/token",
        dict(
            form,
            grant_type="authorization_code",
            code=reply["code"][0],
            code_verifier=verifier,
        ),
    )


class LocalProxy(Proxy):
    def send_header(self, key, value):
        if key.lower() == "location" and getattr(self.server, "use_other", False):
            value = value.replace("/realms/gf/", "/realms/other/")
        super().send_header(key, value)


class Capture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/callback":
            self.server.replies.append(parse_qs(url.query))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"done")


def run(home, chrome, sidecar=None):
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        root = Path(tmp)
        tls = tls_context(root)
        proxy = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), LocalProxy))
        proxy.socket = tls.wrap_socket(proxy.socket, server_side=True)
        origin = f"https://localhost:{proxy.server_port}"
        idp = keycloak(home, root, stack, origin)
        routes = TeamRoutes(stack, root, idp.issuer, idp.subjects["member"])
        team = proxy.team = Team(root, idp, origin, configure=routes.configure)
        stack.callback(team.stop)
        routes.observe(team)
        team.proxy = proxy
        receiver = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Capture))
        receiver.replies = idp.replies = []
        team.redirect = f"http://127.0.0.1:{receiver.server_port}/callback"
        threading.Thread(target=receiver.serve_forever, daemon=True).start()
        stack.callback(receiver.shutdown)
        proxy.calls = proxy.revocations = 0
        proxy.grants = []
        proxy.sessions = []
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        stack.callback(proxy.shutdown)
        pw = stack.enter_context(sync_playwright())
        cert = x509.load_pem_x509_certificate((root / "server.pem").read_bytes())
        spki = cert.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        pin = base64.b64encode(hashlib.sha256(spki).digest()).decode()
        browser = pw.chromium.launch(
            executable_path=chrome,
            headless=True,
            args=[
                "--ignore-certificate-errors-spki-list=" + pin,
                "--no-proxy-server",
                "--disable-background-networking",
            ],
        )
        stack.callback(browser.close)
        print("Testing Chromium", browser.version, flush=True)
        Direct(team).send("initialize", expected=401)
        access = direct_login(team, browser, "member")
        assert access["subject"] == idp.subjects["member"]
        dev = Direct(team, access["access_token"]).initialize()
        eventually(lambda: len(dev.tools()) == 2)
        routes.workflow(dev.call)
        direct_login(team, browser, "member", wrong=True)
        guest = Direct(
            team, direct_login(team, browser, "guest")["access_token"]
        ).initialize()
        assert guest.tools() == []
        routes.deny(guest.call, idp.subjects["guest"])
        print("Direct login, wrong realm rejection and guest denial passed", flush=True)
        shim = root / ("open" if sys.platform == "darwin" else "xdg-open")
        shim.write_text(f"""#!{sys.executable}
from pathlib import Path
import sys
Path(__file__).with_name("login").write_text(sys.argv[1])
""")
        shim.chmod(0o700)
        side = Sidecar(
            stack,
            None,
            binary=sidecar,
            args=[
                "--gateway",
                team.resource,
                "--ca-file",
                root / "ca.pem",
                "--session-only",
            ],
            env=dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"]),
            timeout=45,
        )

        def login(user, wrong=False):
            with ThreadPoolExecutor(1) as pool:
                future = pool.submit(side.call, "open_login")
                path = root / "login"
                eventually(lambda: path.exists() and path.stat().st_size, 8)
                proxy.use_other = wrong
                try:
                    visit(browser, idp, path.read_text(), user, wrong=wrong)
                finally:
                    proxy.use_other = False
                    path.unlink()
                if wrong:
                    assert future.result(timeout=3)["error_type"] == "login_denied"
                else:
                    assert future.result()["subject"] == idp.subjects[user]

        assert side.call("doctor")["error_type"] == "login_required"
        login("member")
        routes.workflow(side.run)
        time.sleep(12.2)
        routes.workflow(side.run)
        assert len(set(proxy.sessions)) == 1
        assert proxy.grants.count("refresh_token") == 1
        access = team.request(
            "POST",
            "/token",
            {
                "grant_type": "refresh_token",
                "client_id": team.client_id,
                "resource": team.resource,
                "refresh_token": access["refresh_token"],
            },
        )
        dev.headers["Authorization"] = "Bearer " + access["access_token"]
        routes.workflow(dev.call)
        routes.revoke(dev, side)
        routes.faults(dev, side)
        assert len(set(proxy.sessions)) == 1
        login("guest")
        assert side.call("doctor")["visible_tools"] == 0 and proxy.revocations == 1
        routes.deny(side.run, idp.subjects["guest"])
        grants = list(proxy.grants)
        started = time.monotonic()
        login("member", wrong=True)
        elapsed = time.monotonic() - started
        assert grants == proxy.grants and elapsed < 15
        assert side.call("doctor")["error_type"] == "login_required"
        routes.verify()
        print(
            "Rejected login returned login_denied in",
            round(elapsed, 3),
            "s with no grant and no additional upstream requests.",
            flush=True,
        )
        login("member")
        assert side.call("doctor")["visible_tools"] == 2
        print("Explicit new login after denial succeeded.", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("distribution", type=Path)
    p.add_argument("chrome")
    p.add_argument("--sidecar", type=Path, help="Optional native release executable")
    args = p.parse_args()
    run(args.distribution, args.chrome, args.sidecar)
