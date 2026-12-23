"""Exercise the compiled Google and Entra paths in a loopback-only Linux namespace."""

import argparse
import os
import socket
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from oidc_fixture import IdentityHandler, provider
from tenant_app import registration
from tenant_evidence import execute
from tenant_login import run

TENANT = "11111111-2222-4333-8444-555555555555"
OTHER = "99999999-2222-4333-8444-555555555555"


def require_isolation(host):
    if sys.platform != "linux" or {n for _, n in socket.if_nameindex()} != {"lo"}:
        raise ValueError("requires a loopback-only network namespace")
    if any(
        os.environ.get(k)
        for k in os.environ
        if k.lower() in {"all_proxy", "https_proxy", "http_proxy"}
    ):
        raise ValueError("proxies must be disabled")
    for name in (host, "localhost"):
        addresses = socket.getaddrinfo(name, 443, type=socket.SOCK_STREAM)
        if {addr[4][0] for addr in addresses} != {"127.0.0.1"}:
            raise ValueError("expected only IPv4 loopback")


class OrganizationHandler(IdentityHandler):
    """Only discovery uses the fixed issuer host. All other endpoints use localhost."""

    def do_GET(self):
        host = self.headers.get("Host", "").split(":")[0]
        origin = urlsplit(self.server.issuer)
        if (
            host == origin.hostname
            and self.path == origin.path + "/.well-known/openid-configuration"
        ):
            self.server.counts["discovery"] += 1
            local = "https://localhost/realms/demo"
            return self.reply(
                {
                    "issuer": self.server.issuer,
                    "authorization_endpoint": local + "/authorize",
                    "token_endpoint": local + "/token",
                    "jwks_uri": local + "/keys",
                }
            )
        if host != "localhost":
            return self.reply({}, 404)
        url = urlsplit(self.path)
        if url.path == "/realms/demo/authorize":
            values = parse_qs(url.query)
            if (
                values.get("client_id") != ["fixture"]
                or values.get("response_type") != ["code"]
                or values.get("code_challenge_method") != ["S256"]
                or any(
                    len(values.get(k, [])) != 1
                    for k in ("nonce", "state", "code_challenge")
                )
            ):
                return self.reply({}, 400)
            self.server.counts["authorize"] += 1
        elif url.path == "/realms/demo/keys":
            self.server.counts["jwks"] += 1
        else:
            return self.reply({}, 404)
        super().do_GET()

    def do_POST(self):
        if self.headers.get("Host", "").split(":")[0] != "localhost":
            return self.reply({}, 404)
        self.server.counts["exchange"] += 1
        super().do_POST()


class Organization:
    def __init__(self, name):
        self.name = name
        group = {"hd": "example.org"} if name == "google" else {"tid": TENANT}
        field = (
            {"hosted_domain": "example.org"}
            if name == "google"
            else {"tenant_id": TENANT}
        )
        self.issuer, self.oidc = registration(
            dict(
                provider=name,
                client_id="fixture",
                member="member",
                guest="guest",
                port=18443,
                **field,
            )
        )
        self.additional_rejections = (
            "wrong_issuer",
            "wrong_audience",
            "provider_denied",
        )
        self.claims = {
            "member": group,
            "guest": group,
            "wrong_issuer": dict(group, iss="https://wrong.invalid"),
            "wrong_audience": dict(group, aud="other-client"),
            "provider_denied": {},
        }
        if name == "google":
            self.claims["foreign"] = {"hd": "other.example.org"}
            self.claims["personal"] = {
                "email": "member@example.org",
                "email_verified": True,
            }
        else:
            self.claims["foreign"] = {"tid": OTHER}
            self.claims["missing_tenant"] = {}
            self.additional_rejections += ("missing_tenant",)

    def start(self, stack, root):
        host = urlsplit(self.issuer).hostname
        require_isolation(host)
        idp = stack.enter_context(
            provider(
                root, port=443, handler=OrganizationHandler, names=("localhost", host)
            )
        )
        idp.issuer = self.issuer
        idp.counts = Counter()
        return idp

    def choose(self, idp, role):
        # Keep the authorized subject for negative cases so that a missing
        # organization check cannot be hidden by a later permission denial.
        idp.account = "guest" if role == "guest" else "member"
        idp.extra_claims = self.claims[role]
        idp.reject = "access_denied" if role == "provider_denied" else None

    def verify(self, idp, attempt):
        assert not attempt.interactive and attempt.provider == "loopback"
        assert set(attempt.rejections) == self.claims.keys() - {"member", "guest"}
        for role, outcomes in attempt.rejections.items():
            result = "provider_error" if role == "provider_denied" else "code"
            assert outcomes == {"direct": result, "sidecar": result}
        assert not idp.codes and idp.signed_count == 12
        assert idp.counts == {
            "discovery": 1,
            "authorize": 14,
            "exchange": 12,
            "jwks": 12,
        }
        return {
            "simulated_provider": self.name,
            "network": "loopback_only",
            "provider_requests": dict(idp.counts),
            "signed_responses": idp.signed_count,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("google", "entra"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    execute(
        lambda attempt: run(attempt, simulation=Organization(args.provider)),
        False,
        args.output,
    )
