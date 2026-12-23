"""Offline rejection fixtures for candidate third-party files."""

import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

with patch.object(
    sys, "path", [str(Path(__file__).resolve().parents[1] / "packaging"), *sys.path]
):
    from license_sources import ORIGINS, verified_copy, verify_origin
    from package import notice_files, sha
    from verify_notices import check_bundle, original_files, verify_package


def bundle(entries):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.SYMTYPE
                info.linkname = "../LICENSE"
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return raw.getvalue()


class NoticeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        registry = Path(tmp.name)
        self.root = registry / "src/index/sample-1"
        (self.root / "vendor").mkdir(parents=True)
        self.cache = registry / "cache/index/sample-1.crate"
        self.cache.parent.mkdir(parents=True)
        self.package = {
            "name": "sample",
            "version": "1",
            "source": "registry",
            "manifest_path": str(self.root / "Cargo.toml"),
            "license": "MIT",
        }
        self.files = {
            "LICENSE": b"main",
            "vendor/License-MIT": b"nested",
            "THIRD_PARTY": b"third",
            "COPYRIGHT": b"copyright",
            "UNLICENSE": b"public",
        }
        for path, data in self.files.items():
            (self.root / path).write_bytes(data)
        raw = bundle([("sample-1/" + path, data) for path, data in self.files.items()])
        self.cache.write_bytes(raw)
        self.lock = {("sample", "1", "registry"): sha(raw)}

    def test_complete_and_missing_nested_file(self):
        self.assertEqual(verify_package(self.package, self.lock), self.files)
        nested = self.root / "vendor/License-MIT"
        nested.write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "differ"):
            verify_package(self.package, self.lock)
        nested.unlink()
        with self.assertRaisesRegex(ValueError, "differ"):
            verify_package(self.package, self.lock)

    def test_lock_mismatch(self):
        self.cache.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            verify_package(self.package, self.lock)

    def test_archive_link_traversal_and_duplicate(self):
        for entries in [
            [("sample-1/LICENSE", None)],
            [("sample-1/../LICENSE", b"text")],
            [("sample-1/LICENSE", b"1"), ("sample-1/LICENSE", b"2")],
        ]:
            raw = bundle(entries)
            with self.assertRaises(ValueError):
                original_files(raw, sha(raw), "sample-1", None)
        (self.root / "NOTICE").symlink_to("LICENSE")
        with self.assertRaisesRegex(ValueError, "symlink"):
            notice_files(self.package)

    def test_manifest_path(self):
        (self.root / "terms.md").write_text("terms")
        self.assertIn(
            "terms.md", notice_files(dict(self.package, license_file="terms.md"))
        )
        for name in ("../LICENSE", "missing", "/LICENSE"):
            with self.assertRaisesRegex(ValueError, "license_file"):
                notice_files(dict(self.package, license_file=name))

    def test_nested_notice_cannot_replace_primary(self):
        for path in ("LICENSE", "UNLICENSE"):
            (self.root / path).unlink()
        with self.assertRaisesRegex(ValueError, "primary"):
            notice_files(self.package)
        known = dict(self.package, name="rmcp", version="1.8.0", license="Apache-2.0")
        self.assertIn(
            "local copy: packaging/licenses/rmcp-1.8.0.txt", notice_files(known)
        )
        with self.assertRaisesRegex(ValueError, "primary"):
            notice_files(dict(known, version="1.8.1"))

    def test_pinned_license_and_crate_origin(self):
        key = ("rmcp", "1.8.0", "Apache-2.0")
        ref = ORIGINS[key]
        manifest = f'name = "rmcp"\nversion = "1.8.0"\nlicense = "Apache-2.0"\nrepository = "{ref.repository}"'
        vcs = {"git": {"sha1": ref.revision}, "path_in_vcs": ref.directory}

        def pack(info=vcs, metadata=manifest, extra=()):
            return bundle(
                [
                    ("rmcp-1.8.0/.cargo_vcs_info.json", json.dumps(info).encode()),
                    ("rmcp-1.8.0/Cargo.toml", ("[package]\n" + metadata).encode()),
                    *extra,
                ]
            )

        result = verify_origin(key, pack())
        self.assertEqual(result["file_sha256"], sha(verified_copy(key).read_bytes()))
        self.assertEqual(result["manual_review"], "pending")
        for bad in [
            pack(dict(vcs, git={"sha1": "1" * 40})),
            pack(dict(vcs, git={"sha1": ref.revision, "dirty": True})),
            pack(dict(vcs, path_in_vcs="test")),
            pack(metadata=manifest.replace("rust-sdk", "wrong")),
            pack(extra=[("rmcp-1.8.0/Cargo.toml", b"repeat")]),
        ]:
            with self.assertRaises(ValueError):
                verify_origin(key, bad)

    def test_reject_replaced_license_and_symlink(self):
        for key in ORIGINS:
            path = verified_copy(key)
            copy = self.root / "packaging" / "licenses" / path.name
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(path.read_bytes())
            self.assertEqual(verified_copy(key, self.root), copy)
            copy.write_bytes(b"generic license")
            with self.assertRaisesRegex(ValueError, "unexpected upstream license"):
                verified_copy(key, self.root)
            copy.unlink()
            copy.symlink_to(path)
            with self.assertRaisesRegex(ValueError, "linked license"):
                verified_copy(key, self.root)

    def test_missing_changed_and_duplicate_candidate_notice(self):
        entry = ("THIRD-PARTY.txt", b"main and nested")
        for entries in ([], [("THIRD-PARTY.txt", b"main")], [entry, entry]):
            self.cache.write_bytes(bundle(entries))
            with self.assertRaisesRegex(ValueError, "notice mismatch"):
                check_bundle(self.cache, entry[1])
