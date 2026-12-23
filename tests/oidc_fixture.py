"""Ephemeral local TLS provider issuing signed, synthetic ID tokens."""

import base64
import contextlib
import datetime as dt
import hashlib
import http.client
import json
import os
import secrets
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from http_demo import ROOT


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def encoded(value):
    return b64(json.dumps(value, separators=(",", ":")).encode())


def challenge(value):
    return b64(hashlib.sha256(value.encode()).digest())


def tls_context(root, names=("localhost",)):
    now = dt.datetime.now(dt.UTC)

    def certificate(name, issuer, key, signer, is_ca):
        return (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
            .serial_number(x509.random_serial_number())
            .public_key(key.public_key())
            .not_valid_before(now - dt.timedelta(minutes=10))
            .not_valid_after(now + dt.timedelta(hours=1))
            .add_extension(
                x509.BasicConstraints(ca=is_ca, path_length=None), critical=True
            )
            .add_extension(
                x509.SubjectAlternativeName([x509.DNSName(n) for n in names]),
                critical=False,
            )
            .add_extension(
                x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
                critical=False,
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
                critical=False,
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()),
                critical=False,
            )
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=not is_ca,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=is_ca,
                    crl_sign=is_ca,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .sign(signer, hashes.SHA256())
        )

    ca = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = serialization.Encoding.PEM
    (root / "ca.pem").write_bytes(
        certificate("fixture", "fixture", ca, ca, True).public_bytes(pem)
    )
    (root / "server.pem").write_bytes(
        certificate("localhost", "fixture", leaf, ca, False).public_bytes(pem)
    )
    (root / "key.pem").write_bytes(
        leaf.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(root / "server.pem", root / "key.pem")
    return ctx


class IdentityHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, status=200):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        issuer = self.server.issuer
        if self.path == "/realms/demo/.well-known/openid-configuration":
            self.reply(
                {
                    "issuer": issuer,
                    "authorization_endpoint": issuer + "/authorize",
                    "token_endpoint": issuer + "/token",
                    "jwks_uri": issuer + "/keys",
                }
            )
        elif urlsplit(self.path).path == "/realms/demo/authorize" and hasattr(
            self.server, "account"
        ):
            params = parse_qs(urlsplit(self.path).query)
            if params.get("redirect_uri") != [self.server.callback]:
                return self.reply({}, 400)
            response = {"state": params["state"][0], "iss": issuer}
            if getattr(self.server, "reject", None):
                response.update(
                    error=self.server.reject, error_description="internal-test-marker"
                )
            else:
                code = secrets.token_urlsafe(30)
                claims = {"sub": self.server.account}
                claims.update(getattr(self.server, "extra_claims", {}))
                if getattr(self.server, "wrong_realm", False):
                    claims["iss"] = issuer + "-other"
                self.server.codes[code] = dict(
                    params, claims=claims, wrong_signature=False
                )
                response["code"] = code
            query = urlencode(response)
            self.send_response(303)
            self.send_header("Location", self.server.callback + "?" + query)
            self.end_headers()
        elif self.path == "/realms/demo/keys":
            public = self.server.key.public_key().public_numbers()
            self.reply(
                {
                    "keys": [
                        {
                            "kty": "RSA",
                            "alg": "RS256",
                            "kid": "fixture",
                            "use": "sig",
                            "n": b64(public.n.to_bytes(256, "big")),
                            "e": b64(public.e.to_bytes(3, "big")),
                        }
                    ]
                }
            )
        else:
            self.reply({}, 404)

    def do_POST(self):
        args = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        entry = self.server.codes.pop(args["code"][0], None)
        if (
            self.path != "/realms/demo/token"
            or not entry
            or args["client_secret"] != [self.server.secret]
            or args["client_id"] != ["fixture"]
            or args["grant_type"] != ["authorization_code"]
            or args["redirect_uri"] != entry["redirect_uri"]
            or challenge(args["code_verifier"][0]) != entry["code_challenge"][0]
        ):
            return self.reply({"error": "invalid_grant"}, 400)
        now = int(time.time())
        claims = {
            "iat": now,
            "exp": now + 120,
            "aud": "fixture",
            "nonce": entry["nonce"][0],
            "iss": self.server.issuer,
            "sub": "member",
        }
        claims.update(entry.get("claims", {}))
        jwt = encoded({"alg": "RS256", "kid": "fixture"}) + "." + encoded(claims)
        signer = (
            self.server.key
            if not entry.get("wrong_signature")
            else rsa.generate_private_key(public_exponent=65537, key_size=2048)
        )
        signature = signer.sign(jwt.encode(), padding.PKCS1v15(), hashes.SHA256())
        self.server.signed_count = getattr(self.server, "signed_count", 0) + 1
        self.server.last_id = jwt + "." + b64(signature)
        self.reply(
            {
                "id_token": self.server.last_id,
                "token_type": "Bearer",
                "access_token": secrets.token_urlsafe(32),
            }
        )


class Team:
    client_id = "gatefinch-sidecar"
    redirect = "http://127.0.0.1:39794/callback"

    def __init__(
        self, root, idp, origin="https://gateway.example.org", *, configure=None
    ):
        self.root = root
        self.idp = idp
        self.origin = origin
        self.resource = origin + "/mcp"
        self.config = root / "team.json"
        self.config_data = {
            "version": 1,
            "team": {
                "public_origin": origin,
                "oidc": {"provider": "keycloak", "issuer": idp.issuer},
                "client_id": "fixture",
                "client_secret_env": "FIXTURE_SECRET",
                "ca_file": str(root / "ca.pem"),
                "access_seconds": 5,
                "clients": {self.client_id: "http://127.0.0.1/callback"},
            },
            "sources": {
                "logs": {"backend": {"kind": "logs", "path_env": "GATEFINCH_LOG_PATH"}}
            },
            "roles": {
                "staff": {
                    "members": [{"issuer": idp.issuer, "subject": "member"}],
                    "allow": ["logs.tail"],
                }
            },
        }
        if configure:
            configure(self.config_data)
        self.config.write_text(json.dumps(self.config_data))
        self.env = dict(
            os.environ,
            FIXTURE_SECRET=idp.secret,
            GATEFINCH_LOG_PATH=str(ROOT / "examples/sample.txt"),
        )
        self.proc = subprocess.Popen(
            [ROOT / "target/debug/gatefinch", self.config, "--team-http", "0"],
            env=self.env,
            stderr=subprocess.PIPE,
            text=True,
        )
        first = self.proc.stderr.readline().strip()
        if not first.startswith("team HTTP listening on "):
            self.stop()
            raise AssertionError(first[:160])
        self.port = int(first.rsplit(":", 1)[1])

    def stop(self):
        self.proc.terminate()
        self.proc.wait(timeout=5)
        audit = self.proc.stderr.read()
        assert self.idp.secret not in audit
        assert "slow dependency" not in audit

    def request(self, method, path, params=None, headers=None, expected=200):
        req = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        metadata = {"Host": urlsplit(self.origin).netloc}
        metadata.update(headers or {})
        body = None
        if params is not None:
            if method == "POST":
                metadata["Content-Type"] = "application/x-www-form-urlencoded"
                body = urlencode(params)
            else:
                path += "?" + urlencode(params)
        try:
            req.request(method, path, body, metadata)
            with req.getresponse() as res:
                assert res.status == expected, (
                    path.split("?")[0],
                    res.status,
                    expected,
                )
                raw = res.read()
                if res.status == 303 or not raw:
                    return res.headers
                if "application/json" in res.headers.get("Content-Type", ""):
                    return json.loads(raw)
                return None
        finally:
            req.close()

    def authorize(
        self, claims=None, denied=False, wrong_signature=False, foreign=False
    ):
        verifier = secrets.token_urlsafe(48)
        state = secrets.token_urlsafe(24)
        request = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect,
            "state": state,
            "resource": self.resource,
            "code_challenge": challenge(verifier),
            "code_challenge_method": "S256",
        }
        start = self.request("GET", "/authorize", request, expected=303)
        cookie = start["Set-Cookie"].split(";")[0]
        assert "Secure" in start["Set-Cookie"] and "HttpOnly" in start["Set-Cookie"]
        target = urlsplit(start["Location"])
        assert target.path == "/realms/demo/authorize"
        values = parse_qs(target.query)
        assert values["redirect_uri"] == [self.origin + "/oidc/callback"]
        assert values["code_challenge_method"] == ["S256"]
        code = secrets.token_urlsafe(32)
        self.idp.codes[code] = dict(
            values, claims=claims or {}, wrong_signature=wrong_signature
        )
        params = {"state": values["state"][0], "code": code}
        self.request("GET", "/oidc/callback", params, expected=400)
        if foreign:
            params["iss"] = self.idp.issuer + "-other"
        # Invalid state, wrong browser and ambiguous responses cannot consume the valid transaction.
        self.request(
            "GET", "/oidc/callback", params, {"Cookie": cookie + "bad"}, expected=400
        )
        for change in [{"state": "A" * 43}, {"error": "access_denied"}, {"code": ""}]:
            self.request(
                "GET",
                "/oidc/callback",
                params | change,
                {"Cookie": cookie},
                expected=400,
            )
        reply = self.request(
            "GET", "/oidc/callback", params, {"Cookie": cookie}, expected=303
        )
        self.request("GET", "/oidc/callback", params, {"Cookie": cookie}, expected=400)
        target = urlsplit(reply["Location"])
        assert target._replace(query="").geturl() == self.redirect
        assert "Max-Age=0" in reply["Set-Cookie"]
        result = parse_qs(target.query)
        if denied:
            assert result == {
                "state": [state],
                "iss": [self.origin],
                "error": ["access_denied"],
            }
            if foreign:
                assert code in self.idp.codes
            return None
        assert result["state"] == [state] and result["iss"] == [self.origin]
        return {
            "grant_type": "authorization_code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect,
            "resource": self.resource,
            "code_verifier": verifier,
            "code": result["code"][0],
        }


@contextlib.contextmanager
def provider(root, *, port=0, handler=IdentityHandler, names=("localhost",)):
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as idp:
        idp.socket = tls_context(root, names).wrap_socket(idp.socket, server_side=True)
        idp.issuer = f"https://localhost:{idp.server_port}/realms/demo"
        idp.secret = secrets.token_urlsafe(32)
        idp.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        idp.codes = {}
        threading.Thread(target=idp.serve_forever, daemon=True).start()
        try:
            yield idp
        finally:
            idp.shutdown()
