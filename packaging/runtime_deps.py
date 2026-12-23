"""Inspect native dependencies of the audited release files without running them."""

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from audit import DIST, IMAGE, ROOT, VERSION, candidates, require
from package import sha

LIB = "usr/lib/x86_64-linux-gnu"
INFO = "var/lib/dpkg/info/"
SONAME = re.compile(r"[A-Za-z0-9_+.-]+\.so(?:[.][0-9]+)*")


def parse_elf(text):
    """Read the LLVM objdump -p format. Require parseable version references."""
    require("file format elf64-x86-64" in text, "unexpected ELF platform")
    fields = re.findall(
        r"^\s*(NEEDED|SONAME|RPATH|RUNPATH)\s+(\S+)", text, re.MULTILINE
    )
    deps = {}
    soname = None
    for key, name in fields:
        require(key in ("SONAME", "NEEDED"), "custom library search path")
        require(SONAME.fullmatch(name), "unexpected library name")
        if key == "SONAME":
            require(not soname, "duplicate SONAME")
            soname = name
        else:
            require(name not in deps, "duplicate NEEDED")
            deps[name] = []
    exports = set()
    current = None
    section = None
    for line in text.splitlines():
        if line.strip() == "Version definitions:":
            section = "exports"
        elif line.strip() == "Version References:":
            section = "imports"
        elif section == "exports":
            parts = line.split()
            if len(parts) == 4 and parts[0].isdecimal() and parts[1].startswith("0x"):
                exports.add(parts[-1])
        elif section == "imports" and line.strip():
            if line.strip().startswith("required from "):
                current = line.strip().removeprefix("required from ").removesuffix(":")
                require(current in deps, "version references unknown library")
            else:
                fields = line.split()
                require(
                    current and len(fields) == 4 and fields[0].startswith("0x"),
                    "invalid version reference",
                )
                deps[current].append(fields[-1])
    require(soname or deps, "missing native dependencies")
    require(all(deps.values()), "missing version references")
    return soname, deps, exports


def parse_mac(text):
    require("file format mach-o arm64" in text, "unexpected Mach-O platform")
    paths = []
    loader = None
    for block in text.split("Load command ")[1:]:
        cmd = re.search(r"^\s*cmd (LC_\w+)", block, re.MULTILINE)
        require(cmd, "missing load command")
        kind = cmd[1]
        if kind == "LC_RPATH":
            raise ValueError("unexpected macOS library search path")
        if "DYLIB" not in kind and kind != "LC_LOAD_DYLINKER":
            continue
        m = re.search(r"^\s*name (.+) \(offset \d+\)", block, re.MULTILINE)
        require(m, "missing load path")
        path = m[1]
        require(
            path.startswith(("/usr/lib/", "/System/Library/Frameworks/"))
            and ".." not in PurePosixPath(path).parts,
            "non-system macOS dependency",
        )
        if kind == "LC_LOAD_DYLINKER":
            require(
                loader is None and path == "/usr/lib/dyld", "unexpected dynamic loader"
            )
            loader = path
        else:
            paths.append(path)
    minimum = re.search(r"^\s*minos ([0-9.]+)", text, re.MULTILINE)
    require(paths and minimum and loader, "incomplete Mach-O metadata")
    return {
        "deployment_target": minimum[1],
        "loader": loader,
        "system_libraries": sorted(paths),
    }


def apply_layer(fs, files):
    """Keep relevant regular files in memory. Whiteouts affect only older layers."""
    entries = {}
    for item in fs:
        path = PurePosixPath(item.name)
        name = str(path)
        if name == ".":
            continue
        require(
            not path.is_absolute() and ".." not in path.parts, "invalid layer entry"
        )
        if path.name.startswith(".wh."):
            opaque = path.name == ".wh..wh..opq"
            target = path.parent if opaque else path.with_name(path.name[4:])
            for prior in list(files):
                if (not opaque and prior == str(target)) or target in PurePosixPath(
                    prior
                ).parents:
                    del files[prior]
            continue
        if item.isdir():
            files.pop(name, None)
            continue
        require(
            name not in (LIB, "usr", "usr/lib", "usr/lib64", "var/lib/dpkg/info"),
            "unexpected library or metadata directory replacement",
        )
        if (
            str(path.parent) == LIB
            and SONAME.fullmatch(path.name)
            or name.startswith(INFO)
            and name.endswith(".list")
            or name.startswith("usr/share/doc/")
            and name.endswith("/copyright")
            or name in ("lib", "lib64", "usr/lib64/ld-linux-x86-64.so.2")
        ):
            require(name not in entries, "duplicate layer file")
            if item.issym():
                entries[name] = item.linkname
            else:
                require(item.isfile(), "unexpected native file type")
                entries[name] = fs.extractfile(item).read()
    files.update(entries)


def image_files(image, inventory):
    files = {}
    with tarfile.open(fileobj=io.BytesIO(image)) as archive:
        (entry,) = json.load(archive.extractfile("manifest.json"))
        cfg = archive.extractfile(entry["Config"]).read()
        require(sha(cfg) == inventory["image"], "image inventory mismatch")
        for layer in entry["Layers"]:
            with tarfile.open(fileobj=archive.extractfile(layer), mode="r:*") as fs:
                apply_layer(fs, files)
    require(
        files.get("lib") == "usr/lib" and files.get("lib64") == "usr/lib64",
        "unexpected Debian library directories",
    )
    require(
        files.get("usr/lib64/ld-linux-x86-64.so.2")
        == "/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2",
        "unexpected Debian loader",
    )
    return files


def ownership(files):
    result = {}
    for name, data in files.items():
        if not name.startswith(INFO) or not name.endswith(".list"):
            continue
        require(isinstance(data, bytes), "expected Debian file manifest")
        owner = name.removeprefix(INFO).removesuffix(".list").removesuffix(":amd64")
        for line in data.decode().splitlines():
            location = line.removeprefix("/")
            if location.startswith("lib/"):
                location = "usr/" + location
            if location.startswith(LIB + "/"):
                result.setdefault(location, set()).add(owner)
    return result


def libraries(files, inventory, imports, inspect):
    owners = ownership(files)
    packages = {entry["package"]: entry for entry in inventory["packages"]}
    queue = list(imports.items())
    resolved = {}
    exports = {}
    while queue:
        parent, needs = queue.pop()
        for name, versions in needs.items():
            if name not in resolved:
                path = f"{LIB}/{name}"
                data = files.get(path)
                require(isinstance(data, bytes), f"missing regular library {name}")
                providers = owners.get(path, set())
                require(len(providers) == 1, f"unresolved ownership of {name}")
                package = packages.get(next(iter(providers)))
                require(
                    package and package["architecture"] == "amd64",
                    f"missing installed provider of {name}",
                )
                notice = files.get(package["copyright"].removeprefix("/"))
                require(
                    isinstance(notice, bytes) and sha(notice) == package["sha256"],
                    f"unverified copyright for {name}",
                )
                declared, deps, definitions = parse_elf(inspect(data))
                require(declared == name, f"SONAME mismatch for {name}")
                exports[name] = definitions
                resolved[name] = {
                    "path": "/" + path,
                    "sha256": sha(data),
                    "provider": package,
                    "needs": deps,
                }
                queue.append((name, deps))
            require(
                set(versions) <= exports[name],
                f"missing version for {parent} in {name}",
            )
    return dict(sorted(resolved.items()))


def measure(objdump):
    with contextlib.redirect_stdout(sys.stderr):
        candidates()
    inventory = json.loads((ROOT / "target/audit/debian.json").read_bytes())
    checksums = set((DIST / "SHA256SUMS").read_text().splitlines())

    def checked_bytes(filename):
        data = (DIST / filename).read_bytes()
        require(f"{sha(data)}  {filename}" in checksums, "changed candidate")
        return data

    files = image_files(checked_bytes(IMAGE), inventory)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "object"

        def inspect(data):
            path.write_bytes(data)
            return subprocess.check_output(
                [objdump, "-p", path],
                text=True,
                timeout=30,
                env=os.environ | {"LC_ALL": "C"},
            )

        def binary(platform, name):
            data = checked_bytes(f"{name}-{VERSION}-{platform}.tar.gz")
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
                return archive.extractfile(f"bin/{name}").read()

        apps = {}
        for name in ("gatefinch", "gatefinch-sidecar"):
            data = binary("linux-amd64", name)
            soname, needs, _ = parse_elf(inspect(data))
            require(
                not soname and "ld-linux-x86-64.so.2" in needs,
                "unexpected Linux executable",
            )
            apps[name] = {"sha256": sha(data), "needs": needs}
        mac = binary("macos-arm64", "gatefinch-sidecar")
        linux = libraries(
            files, inventory, {n: a["needs"] for n, a in apps.items()}, inspect
        )
        return {
            "version": VERSION,
            "method": "static_load_commands_and_elf_version_names",
            "linux_amd64": {
                "image_id": inventory["image"],
                "binaries": apps,
                "libraries": linux,
            },
            "macos_arm64": {
                "gatefinch-sidecar": {"sha256": sha(mac), **parse_mac(inspect(mac))}
            },
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--objdump", default="objdump", help="LLVM objdump with Mach-O and ELF support"
    )
    args = parser.parse_args()
    print(json.dumps(measure(args.objdump), indent=2, sort_keys=True))
