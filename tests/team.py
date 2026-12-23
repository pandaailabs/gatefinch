"""Exercise the actual HTTP gateway, including OAuth with a local TLS test provider."""

import json
import secrets
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from http_demo import ROOT, Client
from oidc_fixture import Team, challenge, provider


class Direct(Client):
    def __init__(self, team, bearer=None):
        self.url = urlsplit(f"http://127.0.0.1:{team.port}/mcp")
        self.headers = {
            "Host": urlsplit(team.origin).netloc,
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if bearer:
            self.headers["Authorization"] = "Bearer " + bearer
        self.counter = 0


def run():
    with tempfile.TemporaryDirectory() as tmp, provider(Path(tmp)) as idp:
        team = Team(Path(tmp), idp)
        try:
            probe = subprocess.run(
                [
                    ROOT / "target/debug/gatefinch",
                    team.config,
                    "--demo-http",
                    "0",
                    Path(tmp) / "denied",
                ],
                check=False,
                capture_output=True,
                env=team.env,
                timeout=5,
            )
            assert probe.returncode and not (Path(tmp) / "denied").exists()
            assert (
                team.request("GET", "/.well-known/oauth-protected-resource/mcp")[
                    "resource"
                ]
                == team.resource
            )
            assert (
                team.request("GET", "/.well-known/oauth-authorization-server")["issuer"]
                == team.origin
            )
            team.request(
                "GET",
                "/.well-known/oauth-authorization-server",
                headers={"Host": "wrong.invalid"},
                expected=403,
            )
            assert (
                "resource_metadata"
                in team.request("GET", "/mcp", expected=401)["WWW-Authenticate"]
            )
            Direct(team).send("initialize", expected=401)
            Direct(team, secrets.token_hex(32)).send("initialize", expected=401)
            request = {
                "response_type": "code",
                "client_id": team.client_id,
                "redirect_uri": team.redirect,
                "state": "request",
                "resource": team.resource,
                "code_challenge": challenge(secrets.token_urlsafe(48)),
                "code_challenge_method": "S256",
            }
            for change in [
                {"resource": team.origin + "/other"},
                {"client_id": "unregistered"},
                {"code_challenge_method": "plain"},
                {"redirect_uri": "https://other.invalid/callback"},
                {"redirect_uri": "http://127.0.0.1:4567/other"},
            ]:
                team.request("GET", "/authorize", request | change, expected=400)
            for claims in [
                {"iss": idp.issuer + "-other"},
                {"aud": "wrong"},
                {"nonce": "wrong"},
                {"iat": int(time.time()) - 60, "exp": int(time.time()) - 1},
                {"azp": "other"},
                {"sub": ""},
            ]:
                team.authorize(claims, denied=True)
            team.authorize(denied=True, wrong_signature=True)
            team.authorize(denied=True, foreign=True)
            print(
                "Discovery, mode separation, browser binding, signature, issuer, audience, nonce and expiry passed"
            )
            bad = team.authorize()
            team.request(
                "POST",
                "/token",
                bad | {"code_verifier": secrets.token_urlsafe(48)},
                expected=400,
            )
            team.request("POST", "/token", bad, expected=400)
            code = team.authorize()
            team.request(
                "POST",
                "/token",
                code | {"resource": team.origin + "/other"},
                expected=400,
            )
            result = team.request("POST", "/token", code)
            team.request("POST", "/token", code, expected=400)
            Direct(team, idp.last_id).send("initialize", expected=401)
            dev = Direct(team, result["access_token"]).initialize()
            assert dev.tools() == ["logs.tail"]
            assert dev.call("logs.tail", contains="WARN")["lines"]
            guest_tokens = team.request(
                "POST", "/token", team.authorize({"sub": "guest"})
            )
            guest = Direct(team, guest_tokens["access_token"]).initialize()
            assert not guest.tools()
            guest.send(
                "tools/list",
                expected=404,
                extra={"Mcp-Session-Id": dev.headers["Mcp-Session-Id"]},
            )
            assert guest.call("logs.tail")["error_type"] == "denied"
            guest.close_session()
            guest.send("tools/list", expected=404)
            assert dev.tools() == ["logs.tail"]
            data = team.config_data.copy()
            data["roles"] = {}
            team.config.write_text(json.dumps(data))
            for _ in range(30):
                if not dev.tools():
                    break
                time.sleep(0.05)
            assert dev.call("logs.tail")["error_type"] == "denied"
            print(
                "One-time PKCE code, resource binding, direct ID token rejection, session isolation and revocation passed"
            )
            time.sleep(result["expires_in"] + 0.1)
            dev.send("tools/list", expected=401)
            refresh = {
                "grant_type": "refresh_token",
                "client_id": team.client_id,
                "resource": team.resource,
                "refresh_token": result["refresh_token"],
            }
            team.request(
                "POST", "/token", refresh | {"client_id": "wrong"}, expected=400
            )
            renewed = team.request("POST", "/token", refresh)
            assert result["refresh_token"] != renewed["refresh_token"]
            dev.headers["Authorization"] = "Bearer " + renewed["access_token"]
            assert not dev.tools()
            team.request("POST", "/token", refresh, expected=400)
            dev.send("tools/list", expected=401)
            team.request(
                "POST",
                "/token",
                refresh | {"refresh_token": renewed["refresh_token"]},
                expected=400,
            )
            fresh = team.request("POST", "/token", team.authorize())
            team.request(
                "POST",
                "/revoke",
                {"client_id": team.client_id, "token": fresh["refresh_token"]},
            )
            Direct(team, fresh["access_token"]).send("initialize", expected=401)
            print(
                "Access expiry, refresh rotation, reuse rejection and explicit session revocation passed"
            )
        finally:
            team.stop()


if __name__ == "__main__":
    run()
