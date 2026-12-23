"""Offline checks for identifying the client, tools and binaries in paired trials."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from check_codex_paired import matrix
from codex_paired_report import report
from codex_snapshot import check_inputs, sha, snapshot


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.gateway = self.tmp / "gateway"
        self.side = self.tmp / "side"
        self.guide = self.tmp / "notes.md"
        for path in self.gateway, self.side, self.guide:
            path.write_text(path.name)
        client = patch("codex_snapshot.subprocess.check_output", return_value="client")
        client.start()
        self.addCleanup(client.stop)

    def test_replacing_inputs_does_not_change_any_trial(self):
        with snapshot(self.gateway, self.side, self.guide) as builds:
            before = builds.inputs({"a": 1, "b": 2})
            self.gateway.unlink()
            self.gateway.write_text("new build")
            self.side.write_text("new build")
            self.guide.write_text("new instructions")
            for i in range(3):
                cwd = self.tmp / str(i)
                builds.workspace(cwd)
                self.assertEqual(builds.gateway.read_bytes(), b"gateway")
                self.assertEqual(builds.sidecar.read_bytes(), b"side")
                self.assertEqual((cwd / "AGENTS.md").read_bytes(), b"notes.md")
                self.assertEqual(builds.inputs({"b": 2, "a": 1}), before)
                self.assertEqual(before["instructions"], sha(b"notes.md"))
                builds.verify()
        self.assertFalse(builds.gateway.exists())

    def test_changed_copy_fails_and_does_not_touch_source(self):
        with (
            self.assertRaisesRegex(ValueError, "sidecar changed"),
            snapshot(self.gateway, self.side) as builds,
        ):
            cwd = self.tmp / "empty"
            builds.workspace(cwd)
            self.assertEqual(list(cwd.iterdir()), [])
            builds.sidecar.chmod(0o600)
            builds.sidecar.write_text("replacement")
        self.assertEqual(self.side.read_bytes(), b"side")
        self.assertFalse(builds.sidecar.exists())

    def test_distinguish_instructions_and_prevent_mixed_calibration(self):
        with snapshot(self.gateway, self.side, self.guide) as builds:
            metadata = builds.inputs({"issues.get": ["read", {"type": "object"}]})
        rows = [dict(r, inputs=metadata) for r in matrix()]
        self.assertEqual(report(rows)["inputs"], metadata)
        for key in metadata:
            with self.subTest(key=key):
                modified = dict(metadata, **{key: sha(b"another")})
                with self.assertRaises(ValueError):
                    report([*rows[:-1], dict(rows[-1], inputs=modified)])
        with self.assertRaises(ValueError):
            report([*rows[:-1], matrix()[-1]])
        for invalid in (None, {}, dict(metadata, instructions="bad")):
            with self.assertRaises(ValueError):
                check_inputs([{"inputs": invalid}])
        self.assertIsNone(check_inputs(matrix()))


if __name__ == "__main__":
    unittest.main()
