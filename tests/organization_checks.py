"""Run with the same cryptography dependency as organization_loopback.py."""

import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from organization_loopback import Organization, require_isolation
from tenant_app import App
from tenant_evidence import Attempt


class SimulationBoundary(unittest.TestCase):
    def test_connected_hosts_and_proxies_stop_before_resolution(self):
        cases = [
            (["lo", "eth0"], {}),
            (["lo"], {"HTTPS_PROXY": "test"}),
            (["lo"], {"all_proxy": "test"}),
        ]
        for names, env in cases:
            with (
                self.subTest(names=names, env=env),
                patch("sys.platform", "linux"),
                patch.dict(os.environ, env, clear=True),
                patch("socket.if_nameindex", return_value=list(enumerate(names))),
                patch("socket.getaddrinfo") as resolve,
            ):
                with self.assertRaises(ValueError):
                    require_isolation("issuer.invalid")
                resolve.assert_not_called()

    def test_require_loopback_for_every_answer_and_endpoint(self):
        local = (0, 0, 0, "", ("127.0.0.1", 443))
        other = (0, 0, 0, "", ("192.0.2.1", 443))
        for bad in ([], [other], [local, other]):
            for replies in ([bad], [[local], bad]):
                with (
                    self.subTest(replies=replies),
                    patch("sys.platform", "linux"),
                    patch.dict(os.environ, {}, clear=True),
                    patch("socket.if_nameindex", return_value=[(1, "lo")]),
                    patch("socket.getaddrinfo", side_effect=replies),
                    self.assertRaises(ValueError),
                ):
                    require_isolation("issuer.invalid")

    def test_live_and_simulated_modes_are_exclusive(self):
        for interactive, path in [(True, None), (True, Path(".")), (False, Path("."))]:
            with (
                self.subTest(interactive=interactive, path=path),
                self.assertRaisesRegex(ValueError, "simulation"),
            ):
                App(
                    None,
                    None,
                    path,
                    Attempt(interactive),
                    simulation=Organization("google"),
                )

    def test_denials_keep_the_authorized_subject(self):
        for name, key, missing in [
            ("google", "hd", "personal"),
            ("entra", "tid", "missing_tenant"),
        ]:
            fixture = Organization(name)
            idp = SimpleNamespace()
            fixture.choose(idp, "member")
            allowed = idp.extra_claims[key]
            fixture.choose(idp, "foreign")
            self.assertEqual(idp.account, "member")
            self.assertIsNone(idp.reject)
            self.assertNotEqual(idp.extra_claims[key], allowed)
            fixture.choose(idp, missing)
            self.assertEqual(idp.account, "member")
            self.assertIsNone(idp.reject)
            self.assertNotIn(key, idp.extra_claims)
            fixture.choose(idp, "provider_denied")
            self.assertEqual(idp.reject, "access_denied")
            fixture.choose(idp, "guest")
            self.assertIsNone(idp.reject)
            self.assertEqual(idp.account, "guest")
            self.assertEqual(idp.extra_claims[key], allowed)

    def test_report_requires_two_observations_of_each_signed_denial(self):
        fixture = Organization("google")
        idp = SimpleNamespace(
            signed_count=12,
            codes={},
            counts={"discovery": 1, "authorize": 14, "exchange": 12, "jwks": 12},
        )
        attempt = Attempt(False)
        for role in (
            "foreign",
            "personal",
            "wrong_issuer",
            "wrong_audience",
            "provider_denied",
        ):
            outcome = "provider_error" if role == "provider_denied" else "code"
            for path in ("direct", "sidecar"):
                attempt.rejection(role, path, outcome)
        result = attempt.report() | fixture.verify(idp, attempt)
        self.assertEqual(result["measurement"], "loopback_simulation")
        self.assertEqual(result["provider"], "loopback")
        self.assertEqual(result["simulated_provider"], "google")
        self.assertNotIn("operator_confirmed_selection", result)
        attempt.rejections["foreign"].pop("direct")
        with self.assertRaises(AssertionError):
            fixture.verify(idp, attempt)
        attempt.rejection("foreign", "direct", "provider_error")
        with self.assertRaises(AssertionError):
            fixture.verify(idp, attempt)


if __name__ == "__main__":
    unittest.main()
