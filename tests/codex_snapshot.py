"""Pin the two executable inputs before scheduling a paired Codex experiment."""

import contextlib
import hashlib
import json
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "examples/codex/readonly.md"
DEFAULT_GATEWAY = ROOT / "target/debug/gatefinch"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class Snapshot:
    gateway: Path
    sidecar: Path
    guide: bytes
    manifest: dict

    def verify(self):
        for key in ("gateway", "sidecar"):
            if digest(getattr(self, key)) != self.manifest[key]:
                raise ValueError(f"{key} changed during the experiment")

    def workspace(self, folder):
        folder.mkdir()
        if self.guide:
            (folder / "AGENTS.md").write_bytes(self.guide)

    def inputs(self, catalog):
        return self.manifest | {
            "catalog": sha(json.dumps(catalog, sort_keys=True).encode())
        }


@contextlib.contextmanager
def snapshot(gateway, sidecar, guide=None):
    with tempfile.TemporaryDirectory(prefix="gatefinch-study-") as tmp:
        root = Path(tmp)
        files = {}
        manifest = {}
        for key, source in (("gateway", gateway), ("sidecar", sidecar)):
            data = source.read_bytes()
            dest = root / key
            dest.write_bytes(data)
            dest.chmod(0o500)
            files[key] = dest
            manifest[key] = sha(data)
        text = guide.read_bytes() if guide else b""
        if guide and not text.strip():
            raise ValueError("empty project instructions")
        manifest["instructions"] = sha(text) if text else None
        manifest["client"] = subprocess.check_output(
            ["codex", "--version"], text=True, timeout=10
        ).strip()
        pinned = Snapshot(**files, guide=text, manifest=manifest)
        pinned.verify()
        yield pinned
        pinned.verify()


def check_inputs(rows):
    """Older records may have no manifest. Never pool them with pinned runs."""
    vocabulary = any(row.get("suite") == "vocabulary" for row in rows)
    if not vocabulary and not any("inputs" in row for row in rows):
        return None
    inputs = rows[0].get("inputs")
    if not isinstance(inputs, dict) or any(row.get("inputs") != inputs for row in rows):
        raise ValueError("inconsistent experiment inputs")
    fields = {"gateway", "sidecar", "instructions", "client", "catalog"}
    if vocabulary:
        from replay_search import ALIASES
        from vocabulary_cases import resources_for

        fields.add("vocabulary")
        resources_for(inputs, ALIASES)
    if set(inputs) != fields:
        raise ValueError("incomplete experiment inputs")
    if not isinstance(inputs["client"], str) or not inputs["client"].strip():
        raise ValueError("missing client version")
    for key in ("gateway", "sidecar", "catalog", "instructions"):
        value = inputs[key]
        if key == "instructions" and value is None:
            continue
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError(f"invalid {key} digest")
    return inputs
