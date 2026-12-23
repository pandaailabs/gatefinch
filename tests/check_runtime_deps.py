"""Offline fixtures for static inspection of Linux images and macOS Sidecar builds."""

import io
import sys
import tarfile
import unittest
from pathlib import Path
from unittest.mock import patch

with patch.object(
    sys, "path", [str(Path(__file__).resolve().parents[1] / "packaging"), *sys.path]
):
    from runtime_deps import (
        INFO,
        LIB,
        apply_layer,
        libraries,
        parse_elf,
        parse_mac,
        sha,
    )

ELF = "object: file format elf64-x86-64\n"
MAC = """object: file format mach-o arm64
Load command 0
      cmd LC_BUILD_VERSION
    minos 11.0
Load command 1
      cmd LC_LOAD_DYLINKER
     name /usr/lib/dyld (offset 12)
Load command 2
      cmd LC_LOAD_DYLIB
     name /usr/lib/libSystem.B.dylib (offset 24)
"""


def library(name, version, child=None, needed=None):
    depends = f"  NEEDED {child}\n" if child else ""
    return (
        ELF
        + depends
        + f"""  SONAME {name}
Version definitions:
 1 0x00 0x00000001 {version}
"""
        + (
            f"""Version References:
  required from {child}:
    0x00000002 0x00 08 {needed}
"""
            if child
            else ""
        )
    )


def layer(items, files):
    binary = io.BytesIO()
    with tarfile.open(fileobj=binary, mode="w") as out:
        for name, data in items:
            item = tarfile.TarInfo(name)
            item.size = len(data)
            out.addfile(item, io.BytesIO(data))
    binary.seek(0)
    with tarfile.open(fileobj=binary) as source:
        apply_layer(source, files)


class Dependencies(unittest.TestCase):
    def setUp(self):
        self.notice = "usr/share/doc/demo/copyright"
        self.pkg = INFO + "demo:amd64.list"
        self.files = {
            self.notice: b"terms",
            self.pkg: f"/lib/x86_64-linux-gnu/liba.so.1\n/{LIB}/libb.so.2\n".encode(),
            f"{LIB}/liba.so.1": library(
                "liba.so.1", "A_1", "libb.so.2", "B_2"
            ).encode(),
            f"{LIB}/libb.so.2": library("libb.so.2", "B_2").encode(),
        }
        self.inventory = {
            "packages": [
                {
                    "package": "demo",
                    "architecture": "amd64",
                    "copyright": "/" + self.notice,
                    "sha256": sha(b"terms"),
                }
            ]
        }

    def check(self):
        return libraries(
            self.files, self.inventory, {"app": {"liba.so.1": ["A_1"]}}, bytes.decode
        )

    def test_transitive_versions_and_debian_paths(self):
        report = self.check()
        self.assertEqual(set(report), {"liba.so.1", "libb.so.2"})
        self.assertEqual(report["libb.so.2"]["provider"]["package"], "demo")
        self.assertEqual(report["liba.so.1"]["needs"], {"libb.so.2": ["B_2"]})
        self.files[f"{LIB}/libb.so.2"] = library("libb.so.2", "B_3").encode()
        with self.assertRaisesRegex(ValueError, "missing version"):
            self.check()

    def test_missing_or_replaced_dependency(self):
        name = f"{LIB}/libb.so.2"
        for data in (None, "other.so.1", library("renamed.so.2", "B_2").encode()):
            self.files[name] = data
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.check()

    def test_ownership_and_notice_required(self):
        for overrides in (
            {self.pkg: b""},
            {self.notice: b"other"},
            {INFO + "second.list": self.files[self.pkg]},
        ):
            with patch.dict(self.files, overrides), self.assertRaises(ValueError):
                self.check()
        self.inventory["packages"].clear()
        with self.assertRaises(ValueError):
            self.check()

    def test_whiteouts_remove_only_previous_files(self):
        layer([(f"{LIB}/.wh.libb.so.2", b"")], self.files)
        with self.assertRaises(ValueError):
            self.check()
        layer([(f"{LIB}/libb.so.2", b"new"), (f"{LIB}/.wh..wh..opq", b"")], self.files)
        self.assertEqual(self.files[f"{LIB}/libb.so.2"], b"new")
        self.assertNotIn(f"{LIB}/liba.so.1", self.files)
        layer([("usr/.wh.lib", b"")], self.files)
        self.assertNotIn(f"{LIB}/libb.so.2", self.files)

    def test_reject_unrecognized_elf_or_custom_lookup(self):
        src = library("liba.so.1", "A_1", "libb.so.2", "B_2")
        for text in (
            src.replace("x86-64", "aarch64"),
            src.replace("NEEDED", "RUNPATH"),
            src.split("Version References:")[0],
            src.replace("libb.so.2", "/local/libb.so.2"),
            src.replace("required from libb", "required from libz"),
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_elf(text)

    def test_mac_requires_system_install_names(self):
        self.assertEqual(parse_mac(MAC)["deployment_target"], "11.0")
        for text in (
            MAC.replace("/usr/lib/libSystem", "@rpath/libSystem"),
            MAC.replace("LC_LOAD_DYLIB", "LC_RPATH"),
            MAC.replace("minos", "unknown"),
            MAC.replace("/usr/lib/dyld", "/usr/lib/other"),
            MAC.replace("/usr/lib/libSystem", "/usr/lib/../other/libSystem"),
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_mac(text)


if __name__ == "__main__":
    unittest.main()
