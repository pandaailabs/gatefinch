"""Offline checks for log permissions, backend dispatch and output measurements."""

import json
import unittest
from pathlib import Path

from log_stack import verify_audit


def read(name):
    path = Path(__file__).resolve().parents[1] / "docs" / "experiments"
    return json.loads((path / (name + "-rc14.json")).read_bytes())


class LogStack(unittest.TestCase):
    def test_denied_call_requires_the_exact_unforwarded_audit(self):
        row = {
            "subject": "guest",
            "tool": "journal.query",
            "request": "demo",
            "result": "denied",
            "stage": "authorization",
        }
        record = {
            "issuer": "demo",
            "principal": "guest",
            "tool": row["tool"],
            "dropped": 0,
            "event": {
                "request_id": row["request"],
                "attempts": 0,
                "failure": "denied",
                "stage": "authorization",
            },
        }
        valid = json.dumps(record)
        verify_audit([row], [valid])
        for lines in [
            [],
            [valid, valid],
            [valid, "test-trace"],
            [json.dumps(record | {"principal": "developer"})],
            [json.dumps(record | {"dropped": 1})],
            [json.dumps(record | {"event": record["event"] | {"attempts": 1}})],
        ]:
            with self.assertRaises(AssertionError):
                verify_audit([row], lines)

    def test_repeat_on_linux_candidates(self):
        results = read("log-stack")
        release = read("routes-linux")["inputs"]
        self.assertEqual(
            results["inputs"]["manifest_sha256"], release["manifest_sha256"]
        )
        self.assertEqual(len(results["runs"]), 2)
        a, b = results["runs"]
        for row in (a, b):
            self.assertEqual(row["measurement"], "disposable_log_servers")
            self.assertLessEqual(row["revocation_sync_seconds"], 60)
            self.assertGreaterEqual(row["revocation_sync_seconds"], 0)
            self.assertEqual(
                row["versions"],
                {"elasticsearch": "8.17.4", "opensearch": "2.19.9", "loki": "3.7.11"},
            )
            for name, checksum in release["binary_sha256"].items():
                self.assertEqual(row["inputs_sha256"]["target/debug/" + name], checksum)
            row.pop("revocation_sync_seconds")
            row["metrics"].pop("latency_ms")
        self.assertEqual(a, b)
        self.assertEqual(a["audits_verified"], 52)
        counts = a["metrics"]
        self.assertEqual(counts["requests"], a["audits_verified"])
        self.assertEqual(counts["timeouts"], 0)
        self.assertEqual(counts["by_subject"]["guest"], {"denied": 8})
        self.assertEqual(counts["by_stage"]["authorization"], {"denied": 12})
        self.assertEqual(
            counts["by_path"],
            {
                path: {"ok": 16, "denied": 6, "unavailable": 1, "invalid_arguments": 3}
                for path in ("direct", "sidecar")
            },
        )
        self.assertEqual(
            set(a["meter"]), {"journal", "index", "archive", "replacement"}
        )
        for name, meter in a["meter"].items():
            ok = 2 if name == "replacement" else 8
            refused = 2 if name == "journal" else 0
            self.assertEqual(
                meter,
                {"ok": ok, "requests": ok + refused, "connection_refused": refused},
            )
        self.assertEqual(set(a["wide_results"]), {"journal", "index", "archive"})
        for result in a["wide_results"].values():
            self.assertEqual(result["direct"], result["sidecar"])
            self.assertTrue(0 < result["direct"]["bytes"] <= 16384)
            self.assertTrue(0 < result["direct"]["rows"] < 12)


if __name__ == "__main__":
    unittest.main()
