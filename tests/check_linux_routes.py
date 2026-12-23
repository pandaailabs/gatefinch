"""Reconcile the archived rc.14 Linux release run with package and macOS evidence."""

import json
import re
import unittest
from pathlib import Path


def read(name):
    path = Path(__file__).resolve().parents[1] / "docs" / "experiments"
    return json.loads((path / f"{name}-rc14.json").read_bytes())


def outcomes(checks):
    """Drop measured durations only. Keep operation counts, payload sizes and flags."""
    if isinstance(checks, dict):
        timings = {
            "latency_ms",
            "cancel_to_read_ms",
            "ms",
            "reload_and_denial_refresh_seconds",
        }
        return {k: outcomes(v) for k, v in checks.items() if k not in timings}
    if isinstance(checks, list):
        return [outcomes(v) for v in checks]
    if isinstance(checks, str):
        return re.sub(r"\b\d+(?:\.\d+)? (?=m?s\b)", "<duration> ", checks)
    return checks


class LinuxRoutes(unittest.TestCase):
    def test_release_programs_and_libraries(self):
        run = read("routes-linux")
        self.assertEqual(run["mode"], "linux_amd64_release_qemu_user_loopback")
        self.assertEqual(run["model_turns"], 0)
        inputs = run["inputs"]
        runtime = read("runtime-deps-origins")["linux_amd64"]
        packages = read("packaging-origins")
        for reference in (runtime, packages):
            self.assertEqual(inputs["image_id"], reference["image_id"])
        for key, group in (
            ("binary_sha256", "binaries"),
            ("libraries_sha256", "libraries"),
        ):
            self.assertEqual(
                inputs[key], {k: v["sha256"] for k, v in runtime[group].items()}
            )
        archives = {}
        for program, digest in inputs["binary_sha256"].items():
            filename = f"{program}-{run['version']}-linux-amd64.tar.gz"
            package = packages["archives"][filename]
            self.assertEqual(digest, package["binary_sha256"])
            archives[filename] = package["new_sha256"]
        self.assertEqual(inputs["archives_sha256"], archives)

    def test_shared_checks_agree_across_platforms(self):
        run = read("routes-linux")
        checks = run["checks"]
        mac = read("routes")["checks"]
        self.assertEqual(len(mac), 9)
        self.assertEqual(
            set(checks), set(mac) | {"team", "team_sidecar", "tenant_login"}
        )
        self.assertEqual(
            set(run["inputs"]["scripts_sha256"]), set(checks) | {"cloud_claims"}
        )
        for name, expected in mac.items():
            with self.subTest(name=name):
                self.assertEqual(outcomes(checks[name]), outcomes(expected))
        directory = checks["catalog_recovery"]
        self.assertLess(directory["reload_and_denial_refresh_seconds"], 60)
        self.assertEqual(directory["unauthorized_dispatches"], 0)
        self.assertEqual(checks["request_metrics"]["upstream"]["extra.slow_write"], 2)
        for route in checks["cancellation"]:
            for field in ("writes", "matching_cancellations", "audit_attempts"):
                self.assertEqual(route[field], 1)

    def test_organization_login_scope(self):
        run = read("routes-linux")
        checks = run["checks"]
        self.assertIn("refresh rotation", checks["team"][-1])
        self.assertIn("did not replay", checks["team_sidecar"][2])
        login = checks["tenant_login"]
        self.assertEqual(login["measurement"], "loopback_simulation")
        self.assertEqual(login["status"], "completed")
        self.assertEqual(login["member_refresh_same_session"], ["direct", "sidecar"])
        self.assertLess(login["revocation_sync_seconds"], 60)
        self.assertEqual(login["audited_denials"], 4)
        self.assertEqual(login["unauthorized_dispatches"], 0)
        self.assertEqual(login["one_shot_timeouts"], 2)
        self.assertEqual(login["verified_dispatches"], 18)
        source = run["separate_source_test"]
        self.assertEqual(source["linux_guest"]["cases_run"], 0)
        self.assertNotEqual(source["linux_guest"]["exit_code"], 0)
        self.assertEqual(source["real_tenants_tested"], 0)


if __name__ == "__main__":
    unittest.main()
