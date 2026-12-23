"""Exercise local trial import guards using a fake engine and disposable files."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Trial(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        root = self.home / "demo copy"
        (root / "examples/demo").mkdir(parents=True)
        (root / "trial").mkdir()
        self.root = root
        self.image = root / "trial/image.tar"
        self.image.write_bytes(b"synthetic")
        (root / "trial/image.id").write_text("sha256:" + "a" * 64 + "\n")
        shutil.copy(ROOT / "packaging/trial.sh", root / "demo.sh")
        shutil.copy(ROOT / "examples/demo/quickstart.sh", root / "examples/demo")
        self.log = self.home / "calls"
        docker = self.home / "docker"
        docker.write_text(
            """#!/bin/sh
set -eu
echo "$*" >>"$LOG"
case "$*" in
    "compose version"|info*|ps*) ;;
    "compose "*"config --images gateway") echo gatefinch:trial ;;
    "image ls"*) [ "$SCENARIO" != failure ] || exit 3
        if [ "$SCENARIO" != cold ]; then echo present; fi ;;
    "image inspect"*) if [ "$SCENARIO" = conflict ]; then echo different
        else cat trial/image.id; fi ;;
    "load -i trial/image.tar") ;;
    "compose "*"up -d "*) exit 7 ;;
    *) exit 4 ;;
esac
"""
        )
        docker.chmod(0o700)
        self.manifest()

    def manifest(self):
        self.checksums = self.root / "SHA256SUMS"
        self.checksums.write_text(
            "".join(
                f"{hashlib.sha256(path.read_bytes()).hexdigest()}  trial/{path.name}\n"
                for path in (self.image, self.image.with_suffix(".id"))
            )
        )

    def test_partial_duplicate_or_external_checksums_are_rejected(self):
        image, identity = self.checksums.read_text().splitlines(keepends=True)
        for text in (
            image,
            identity,
            image * 2 + identity,
            image + identity + image.replace("trial/", "../"),
        ):
            self.checksums.write_text(text)
            outcome, log = self.launch("cold", "up")
            self.assertIn("Invalid trial checksums", outcome.stderr)
            self.assertEqual(log, "")

    def launch(self, scenario, *args, endpoint="unix:///tmp/test.sock"):
        self.log.write_text("")
        result = subprocess.run(
            ["sh", self.root / "demo.sh", *args],
            check=False,
            cwd=self.home,
            capture_output=True,
            text=True,
            env={
                "PATH": str(self.home) + os.pathsep + "/bin:/usr/bin",
                "HOME": str(self.home),
                "DOCKER_HOST": endpoint,
                "LOG": str(self.log),
                "SCENARIO": scenario,
                "LC_ALL": "C",
            },
            timeout=5,
        )
        self.assertNotEqual(result.returncode, 0)
        return result, self.log.read_text()

    def test_only_import_when_missing(self):
        for scenario in ["cold", "warm"]:
            outcome, log = self.launch(scenario, "up")
            self.assertEqual(outcome.returncode, 7, outcome.stderr)
            self.assertIn("Check the gateway, issues and builds service logs", outcome.stderr)
            self.assertNotIn("Check the gateway, issues and builds service logs", outcome.stdout)
            self.assertEqual(log.count("load -i"), int(scenario == "cold"))
            self.assertIn("--no-build", log)

    def test_do_not_replace_current_tag_or_ignore_engine_failure(self):
        for scenario in ["conflict", "failure"]:
            outcome, log = self.launch(scenario, "up")
            self.assertIn("image ls", log)
            self.assertNotIn("load -i", log)
            self.assertNotIn("up -d", log)
            if scenario == "conflict":
                self.assertIn("Another image", outcome.stderr)

    def test_remote_engines_damaged_files_and_unknown_flags(self):
        _, log = self.launch("cold", "up", endpoint="tcp://example.invalid:1234")
        self.assertNotIn("load -i", log)
        self.assertNotIn("up -d", log)
        _, log = self.launch("cold", "up", "--build")
        self.assertEqual(log, "")
        self.image.write_bytes(b"damaged")
        _, log = self.launch("cold", "up")
        self.assertEqual(log, "")
        self.image.unlink()
        _, log = self.launch("cold", "up")
        self.assertEqual(log, "")


if __name__ == "__main__":
    unittest.main()
