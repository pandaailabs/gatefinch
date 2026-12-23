"""Pinned upstream files for crates which omit the primary repository license."""

import hashlib
import io
import json
import tarfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Origin:
    repository: str
    revision: str
    directory: str
    filename: str
    git_blob: str
    sha256: str


ORIGINS = {
    ("rmcp", "1.8.0", "Apache-2.0"): Origin(
        "https://github.com/modelcontextprotocol/rust-sdk",
        "25220361d5540715294c501c289d79de4bec2bfc",
        "crates/rmcp",
        "LICENSE",
        "4a93985763241755401a10678395303de4e720ba",
        "0382b0057770ca05e9c350a50aa3b1c1fea84da0bc81d723bf00b9aa841be58a",
    ),
    ("keyed_priority_queue", "0.4.2", "MIT"): Origin(
        "https://github.com/AngelicosPhosphoros/keyed_priority_queue",
        "2656a970a1ff174010bb8ebfb676f922d2d59599",
        "keyed_priority_queue",
        "LICENSE.md",
        "895e8a8117b6d9c48e05eda1255b663ebae81e54",
        "824f627ec8266fa82057490c3d0982c9b327dca9de1c3c77ebb0128a13621a13",
    ),
}


def verified_copy(key, root=ROOT):
    name, version, _ = key
    origin = ORIGINS[key]
    path = root / "packaging" / "licenses" / f"{name}-{version}.txt"
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or linked license for {name}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != origin.sha256:
        raise ValueError(f"unexpected upstream license for {name}")
    # Git's object name is useful for matching repository tree entries.
    header = f"blob {len(data)}\0".encode()
    if (
        hashlib.sha1(header + data, usedforsecurity=False).hexdigest()
        != origin.git_blob
    ):
        raise ValueError(f"unexpected upstream blob for {name}")
    return path


def verify_origin(key, archive, root=ROOT):
    """Read the original .crate after the caller has checked its Cargo.lock digest."""
    name, version, license_id = key
    origin = ORIGINS[key]
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:

        def read_single(file):
            entries = [m for m in tar if m.name == f"{name}-{version}/{file}"]
            if len(entries) != 1 or not entries[0].isfile():
                raise ValueError(f"missing or ambiguous {file} for {name}")
            return tar.extractfile(entries[0]).read()

        info = json.loads(read_single(".cargo_vcs_info.json"))
        package = tomllib.loads(read_single("Cargo.toml").decode())["package"]
    git = info["git"]
    if (
        (package["name"], package["version"], package["license"]) != key
        or package["repository"].rstrip("/") != origin.repository
        or git["sha1"] != origin.revision
        or git.get("dirty", False) is not False
        or info["path_in_vcs"] != origin.directory
    ):
        raise ValueError(f"unexpected upstream metadata for {name}")
    path = verified_copy(key, root)
    return {
        "license_identifier": license_id,
        "source": f"{origin.repository}/blob/{origin.revision}/{origin.filename}",
        "crate_subdirectory": origin.directory,
        "crate_sha256": hashlib.sha256(archive).hexdigest(),
        "git_blob": origin.git_blob,
        "copy": path.relative_to(root).as_posix(),
        "file_sha256": origin.sha256,
        "manual_review": "pending",
    }
