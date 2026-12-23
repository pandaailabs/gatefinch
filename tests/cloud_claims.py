"""Check Google and Entra claim handling locally. Never contacts a cloud identity service."""

import json
import os
import secrets
import subprocess
import tempfile
from pathlib import Path

from oidc_fixture import ROOT, challenge, provider
from tenant_app import registration


def run(name, oidc, issuer, cases):
    settings = {
        "provider": name,
        "port": 18443,
        "client_id": "fixture",
        "member": "member",
        "guest": "guest",
        **oidc,
    }
    actual_issuer, registered = registration(settings)
    assert actual_issuer == issuer and registered == {"provider": name, **oidc}
    for invalid in (
        {"provider": "unknown"},
        {"client_secret": "not-a-credential"},
        {"port": False},
        {"guest": settings["member"]},
        {"client_id": ""},
        {"issuer": "https://wrong.invalid"},
    ):
        try:
            registration(settings | invalid)
        except ValueError:
            continue
        raise AssertionError("unexpected registration accepted")
    with tempfile.TemporaryDirectory() as tmp, provider(Path(tmp)) as server:
        verifier = secrets.token_urlsafe(48)
        nonce = secrets.token_urlsafe(32)
        origin = "https://gateway.example.org"
        team = {
            "public_origin": origin,
            "oidc": registered,
            "client_id": "fixture",
            "client_secret_env": "GF_FIXTURE_SECRET",
            "clients": {"desktop": "http://127.0.0.1/callback"},
        }
        expected = []
        for claims, valid in cases:
            code = secrets.token_urlsafe(30)
            server.codes[code] = {
                "redirect_uri": [origin + "/oidc/callback"],
                "nonce": [nonce],
                "code_challenge": [challenge(verifier)],
                "claims": {"iss": issuer, **claims},
            }
            expected.append((code, valid))
        env = dict(
            os.environ,
            GF_FIXTURE_SECRET=server.secret,
            GF_FIXTURE_NONCE=nonce,
            GF_FIXTURE_VERIFIER=verifier,
            GF_FIXTURE_PORT=str(server.server_port),
            GF_FIXTURE_CA=str(Path(tmp) / "ca.pem"),
            GF_FIXTURE_TEAM=json.dumps(team),
            GF_FIXTURE_CASES=json.dumps(expected),
        )
        subprocess.run(
            [
                "cargo",
                "test",
                "--offline",
                "--locked",
                "-q",
                "-p",
                "gatefinch",
                "--bin",
                "gatefinch",
                "team::provider::claims_test::signed_organization_claims",
                "--",
                "--exact",
                "--ignored",
            ],
            cwd=ROOT,
            env=env,
            check=True,
            timeout=180,
        )
        assert not server.codes
        print(name, len(cases), "local signed-token cases passed", flush=True)


if __name__ == "__main__":
    run(
        "google",
        {"hosted_domain": "example.org"},
        "https://accounts.google.com",
        [
            ({"hd": "example.org"}, True),
            ({"hd": "EXAMPLE.ORG"}, True),
            ({"email": "member@example.org", "email_verified": True}, False),
            ({"hd": "other.example.org"}, False),
            ({"hd": "example.org", "iss": "https://wrong.invalid"}, False),
            ({"hd": "example.org", "aud": "other-client"}, False),
        ],
    )
    tenant = "11111111-2222-4333-8444-555555555555"
    other = "99999999-2222-4333-8444-555555555555"
    base = "https://login.microsoftonline.com/"
    run(
        "entra",
        {"tenant_id": tenant},
        base + tenant + "/v2.0",
        [
            ({"tid": tenant}, True),
            ({}, False),
            ({"tid": other}, False),
            ({"tid": tenant, "iss": base + other + "/v2.0"}, False),
            ({"tid": other, "iss": base + other + "/v2.0"}, False),
            ({"tid": tenant, "aud": "other-client"}, False),
        ],
    )
