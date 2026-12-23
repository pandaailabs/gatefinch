"""Check both clients with a local fixture, or manually with an isolated test registration."""

import argparse
import contextlib
import tempfile
import time
from pathlib import Path

from sidecar import Sidecar, eventually
from team import Direct
from tenant_app import App
from tenant_evidence import Attempt, execute


def exercise(app, side, attempt):
    attempt.stage = "unauthenticated"
    team, routes, proxy = app.team, app.routes, app.proxy
    Direct(team).send("initialize", expected=401)
    assert side.call("doctor")["error_type"] == "login_required"
    assert proxy.calls == 0 and not proxy.grants

    def login(role):
        app.choose(role, "sidecar")
        response = side.call("open_login")
        if role in app.subjects:
            assert response.get("subject") == app.subjects[role]
        else:
            assert response.get("error_type") == "login_denied"
            assert side.call("doctor")["error_type"] == "login_required"

    attempt.stage = "member_direct"
    grant = app.direct("member")
    dev = Direct(team, grant["access_token"]).initialize()
    eventually(lambda: len(dev.tools()) == 2)
    routes.workflow(dev.call)
    attempt.stage = "member_sidecar"
    login("member")
    routes.workflow(side.run)
    previous = proxy.grants.count("refresh_token")
    attempt.stage = "wait_for_expiry"
    started = time.monotonic()
    time.sleep(team.config_data["team"]["access_seconds"] + 0.25)
    waited = time.monotonic() - started
    attempt.stage = "refresh_direct"
    started = time.monotonic()
    dev.send("tools/list", expected=401)
    refreshed = team.request(
        "POST",
        "/token",
        {
            "grant_type": "refresh_token",
            "resource": team.resource,
            "client_id": team.client_id,
            "refresh_token": grant["refresh_token"],
        },
    )
    assert refreshed["refresh_token"] != grant["refresh_token"]
    dev.headers["Authorization"] = "Bearer " + refreshed["access_token"]
    routes.workflow(dev.call)
    direct_seconds = time.monotonic() - started
    attempt.stage = "refresh_sidecar"
    started = time.monotonic()
    routes.workflow(side.run)
    side_seconds = time.monotonic() - started
    assert len(set(proxy.sessions)) == 1 and len(proxy.sessions) == 4
    assert proxy.grants.count("refresh_token") == previous + 1

    attempt.stage = "revocation"
    routes.revoke(dev, side)
    attempt.stage = "faults"
    routes.faults(dev, side)
    assert len(set(proxy.sessions)) == 1
    attempt.stage = "guest_direct"
    visitor = app.direct("guest")
    guest = Direct(team, visitor["access_token"]).initialize()
    assert not guest.tools()
    routes.deny(guest.call, app.subjects["guest"])
    attempt.stage = "guest_sidecar"
    login("guest")
    assert side.call("doctor")["visible_tools"] == 0
    assert proxy.revocations == 1
    routes.deny(side.run, app.subjects["guest"])
    assert proxy.sessions[0] != proxy.sessions[-1]

    # The local issuer exercises both paths. Cloud tenants must be observed
    # independently and never inherit an outcome from the synthetic issuer.
    rejected = {
        "google": ("foreign", "personal"),
        "entra": ("foreign",),
        "loopback": ("foreign", "wrong_realm"),
    }
    roles = rejected[app.provider]
    if app.simulation is not None:
        roles += app.simulation.additional_rejections
    for role in roles:
        for route in ("direct", "sidecar"):
            attempt.stage = f"reject_{role}_{route}"
            last = len(proxy.callbacks)
            issued = list(proxy.grants)
            calls = proxy.calls
            if not app.live:
                signed = app.idp.signed_count
            if route == "direct":
                assert app.direct(role) is None
            else:
                login(role)
            assert calls == proxy.calls and proxy.grants == issued
            assert len(proxy.callbacks) == last + 1
            outcome = proxy.callbacks[last]
            if not app.live:
                # A denial before exchange and rejection of a signed claim
                # exercise different paths. Neither may produce a client grant.
                exchange = (
                    role != "provider_denied"
                    if app.simulation is not None
                    else role == "wrong_realm"
                )
                assert outcome == ("code" if exchange else "provider_error")
                assert app.idp.signed_count == signed + int(exchange)
            attempt.rejection(role, route, outcome)
    attempt.stage = "audit"
    assert not app.receiver.failed.is_set() and not proxy.failed.is_set()
    routes.verify()
    return {
        "unauthenticated_rejections": 2,
        "member_refresh_same_session": ["direct", "sidecar"],
        "revocation_sync_seconds": routes.reload_seconds,
        "audited_denials": len(routes.denials),
        "unauthorized_dispatches": 0,
        "one_shot_timeouts": len(routes.slow),
        "verified_dispatches": sum(routes.expected.values()),
        "expiry_wait_seconds": round(waited, 3),
        "refresh_and_query_seconds": {
            "direct": round(direct_seconds, 3),
            "sidecar": round(side_seconds, 3),
        },
    }


def run(attempt: Attempt, live=None, binary=None, *, simulation=None):
    if not __debug__:
        raise RuntimeError("requires assertions")
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        app = App(Path(tmp), stack, live, attempt, simulation=simulation)
        attempt.stage = "sidecar_startup"
        side = Sidecar(
            stack,
            None,
            binary=binary,
            args=[
                "--gateway",
                app.team.resource,
                "--session-only",
                "--ca-file",
                str(app.ca),
            ],
            env=app.environment(),
            timeout=195 if live else 12,
        )
        metrics = exercise(app, side, attempt)
        if simulation is not None:
            attempt.stage = "verify_simulation"
            metrics.update(simulation.verify(app.idp, attempt))
        attempt.stage = "cleanup"
        return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--isolated-tenant",
        type=Path,
        help="interactive only, trusted directory outside the source tree",
    )
    parser.add_argument("--sidecar", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    def operation(attempt):
        live = (
            args.isolated_tenant.resolve(strict=True) if args.isolated_tenant else None
        )
        return run(attempt, live, args.sidecar)

    execute(operation, bool(args.isolated_tenant), args.output)
