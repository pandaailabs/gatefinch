"""Check first installation and rollback on the actual target platform."""

import argparse
import hashlib
import io
import json
import platform
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


def test_bundle(root, dist, binary, target, previous):
    (original,) = dist.glob(f"{binary}-[0-9]*-{target}.tar.gz")
    expected = hashlib.sha256(original.read_bytes()).hexdigest()
    assert (
        f"{expected}  {original.name}" in (dist / "SHA256SUMS").read_text().splitlines()
    )
    cmd = [sys.executable, dist / "install.py", "--prefix", root, "--binary", binary]

    def invoke(*args, ok=True):
        proc = subprocess.run(
            [*cmd, *args], check=False, capture_output=True, timeout=30
        )
        assert (proc.returncode == 0) == ok, proc.stderr[:200]

    link = root / binary
    invoke("--rollback", ok=False)
    invoke(original, "--sha256", "0" * 64, ok=False)
    assert not link.exists()
    if previous:
        (prior,) = previous.glob(f"{binary}-[0-9]*-{target}.tar.gz")
        prior_sha = hashlib.sha256(prior.read_bytes()).hexdigest()
        assert (
            f"{prior_sha}  {prior.name}"
            in (previous / "SHA256SUMS").read_text().splitlines()
        )
        assert prior.name != original.name
    else:
        prior = root / original.name
        with tarfile.open(original) as src, tarfile.open(prior, "w:gz") as out:
            for info in src:
                data = src.extractfile(info).read()
                if info.name == "INSTALL.md":
                    data += b"\nSynthetic upgrade fixture.\n"
                info.size = len(data)
                out.addfile(info, io.BytesIO(data))
        prior_sha = hashlib.sha256(prior.read_bytes()).hexdigest()

    def verify(bundle):
        with tarfile.open(bundle) as archive:
            version = archive.extractfile("VERSION").read().decode().strip()
            assert archive.extractfile(f"bin/{binary}").read() == link.read_bytes()
        assert (
            subprocess.check_output([link, "--version"], timeout=10, text=True).strip()
            == f"{binary} {version}"
        )
        handshake(root, binary, link)
        return version

    invoke(prior, "--sha256", prior_sha)
    first = link.resolve()
    before = verify(prior)
    invoke(original, "--sha256", expected)
    second = link.resolve()
    assert second != first
    after = verify(original)
    assert not previous or before != after
    invoke(original, "--sha256", "0" * 64, ok=False)
    assert link.resolve() == second
    invoke("--rollback")
    assert link.resolve() == first and verify(prior) == before
    invoke(original, "--sha256", expected)
    assert link.resolve() == second and verify(original) == after
    print(
        binary,
        target,
        before,
        "->",
        after,
        "->",
        before,
        "->",
        after,
        "checksum rejection, upgrade, rollback and four MCP handshakes passed",
        flush=True,
    )


def handshake(root, binary, link):
    args = (
        ["--demo", str(root / "absent")]
        if binary == "gatefinch-sidecar"
        else [str(root / "local.json")]
    )
    (root / "local.json").write_text(
        json.dumps({"version": 1, "sources": {}, "roles": {}})
    )
    messages = [
        {
            "method": "initialize",
            "id": 1,
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "install", "version": "1"},
            },
        },
        {"method": "notifications/initialized"},
        {"method": "tools/list", "id": 2, "params": {}},
    ]
    with subprocess.Popen(
        [link, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as proc:
        for msg in messages:
            print(json.dumps({"jsonrpc": "2.0", **msg}), file=proc.stdin, flush=True)
            if "id" in msg:
                reply = json.loads(proc.stdout.readline())
                assert reply["id"] == msg["id"] and "result" in reply
        tools = reply["result"]["tools"]
        assert len(tools) == (5 if binary == "gatefinch-sidecar" else 0)
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dist", type=Path)
    parser.add_argument(
        "--previous", type=Path, help="Trusted prior release directory with SHA256SUMS"
    )
    args = parser.parse_args()
    dist = args.dist.resolve()
    target = {("Darwin", "arm64"): "macos-arm64", ("Linux", "x86_64"): "linux-amd64"}[
        (platform.system(), platform.machine())
    ]
    with tempfile.TemporaryDirectory() as temp:
        test_bundle(Path(temp), dist, "gatefinch-sidecar", target, args.previous)
        if target == "linux-amd64":
            test_bundle(Path(temp), dist, "gatefinch", target, args.previous)
