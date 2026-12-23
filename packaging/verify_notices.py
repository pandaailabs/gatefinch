"""Compare candidate notices to the original locked Cargo archives, fully offline."""

import argparse
import io
import json
import tarfile
import tomllib
from pathlib import Path, PurePosixPath

from license_sources import ORIGINS, verify_origin
from package import (
    DIST,
    PREFIXES,
    ROOT,
    TARGETS,
    declared_file,
    metadata,
    notice_files,
    sha,
)


def original_files(data, checksum, directory, declared):
    if not checksum or sha(data) != checksum:
        raise ValueError(f"Cargo.lock checksum mismatch for {directory}")
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            path = PurePosixPath(member.name)
            if not path.is_relative_to(directory) or ".." in path.parts:
                raise ValueError(f"unexpected archive path in {directory}")
            name = path.relative_to(directory).as_posix()
            if member.isdir() or (
                name != declared and not path.name.upper().startswith(PREFIXES)
            ):
                continue
            if not member.isfile() or name in files:
                raise ValueError(f"invalid notice entry in {directory}")
            files[name] = tar.extractfile(member).read()
    return files


def verify_package(package, locks, *, origins=None):
    root = Path(package["manifest_path"]).parent
    key = (package["name"], package["version"], package["source"])
    directory = f"{key[0]}-{key[1]}"
    cache = root.parents[2] / "cache" / root.parent.name / f"{directory}.crate"
    archive = cache.read_bytes()
    sources = original_files(
        archive, locks.get(key), directory, declared_file(package, root)
    )
    paths = notice_files(package)
    origin_key = (*key[:2], package["license"])
    if origin_key in ORIGINS:
        origin = verify_origin(origin_key, archive)
        label = "local copy: " + origin["copy"]
        if label not in paths:
            raise ValueError(f"unexpected upstream license paths for {directory}")
        sources[label] = (ROOT / origin["copy"]).read_bytes()
        if sha(sources[label]) != origin["file_sha256"]:
            raise ValueError(f"license changed during verification for {directory}")
        if origins is not None:
            origins[directory] = origin
    if sources != {name: path.read_bytes() for name, path in paths.items()}:
        raise ValueError(f"unpacked notices differ from archive for {directory}")
    return sources


def check_bundle(path, expected):
    with tarfile.open(path, "r:gz") as tar:
        entries = [item for item in tar if item.name == "THIRD-PARTY.txt"]
        if (
            len(entries) != 1
            or not entries[0].isfile()
            or tar.extractfile(entries[0]).read() != expected
        ):
            raise ValueError(f"notice mismatch in {path.name}")


def verify(dist):
    lock = (ROOT / "Cargo.lock").read_bytes()
    locks = {
        (p["name"], p["version"], p["source"]): p["checksum"]
        for p in tomllib.loads(lock.decode())["package"]
        if "checksum" in p
    }
    origins = {}
    packages, additions, fallbacks, platforms = {}, {}, {}, {}
    for platform, target in TARGETS.items():
        meta = metadata(target)
        text = ["Cargo dependency inventory (includes build and test dependencies)."]
        count = files = nested = 0
        for p in sorted(meta["packages"], key=lambda p: (p["name"], p["version"])):
            if p["id"] in meta["workspace_members"]:
                if p["name"] == "gatefinch-sidecar":
                    version = p["version"]
                continue
            if p["id"] not in packages:
                packages[p["id"]] = verify_package(p, locks, origins=origins)
            count += 1
            text.append(f"--- {p['name']} {p['version']} ({p['license']}) ---")
            for name, data in sorted(packages[p["id"]].items()):
                key = f"{p['name']}-{p['version']}/{name}"
                if name.startswith("local copy: "):
                    fallbacks[key] = sha(data)
                    text.extend([f"[{name}]", data.decode("utf-8")])
                    continue
                files += 1
                nested += "/" in name
                if "/" in name or not name.upper().startswith(
                    ("LICENSE", "LICENCE", "COPYING", "NOTICE")
                ):
                    additions[key] = sha(data)
                with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8") as source:
                    text.extend([f"[{name}]", source.read()])
        expected = "\n".join(text).encode()
        binaries = ["gatefinch-sidecar"]
        if platform == "linux-amd64":
            binaries.append("gatefinch")
        for binary in binaries:
            check_bundle(dist / f"{binary}-{version}-{platform}.tar.gz", expected)
        platforms[platform] = {
            "dependencies": count,
            "archive_files": files,
            "nested": nested,
            "bundles": len(binaries),
            "notices_sha256": sha(expected),
        }
    return {
        "lock_sha256": sha(lock),
        "checked_archives": len(packages),
        "platforms": platforms,
        "additional_files": additions,
        "local_copies": fallbacks,
        "origins": origins,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=DIST)
    print(json.dumps(verify(parser.parse_args().dist), indent=2, sort_keys=True))
