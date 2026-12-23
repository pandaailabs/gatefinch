"""Install a checksum-verified local candidate or switch back to its predecessor."""

import argparse
import fcntl
import hashlib
import os
import platform
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path


def host():
    target = {("Darwin", "arm64"): "macos-arm64", ("Linux", "x86_64"): "linux-amd64"}
    return target.get((platform.system(), platform.machine()))


def point(directory, name, relative):
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        link = Path(tmp) / "pointer"
        link.symlink_to(relative)
        os.replace(link, directory / name)


def install(prefix, binary, archive, expected, rollback):
    prefix.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (prefix / ".install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = prefix / binary
        previous = prefix / (binary + ".previous")
        for link in (current, previous):
            if link.exists() and not link.is_symlink():
                raise ValueError("unmanaged path")
            if link.is_symlink() and not link.resolve().is_relative_to(
                (prefix / "versions").resolve()
            ):
                raise ValueError("unmanaged link")
        old = os.readlink(current) if current.is_symlink() else None
        if rollback:
            if not previous.exists():
                raise ValueError("no previous version")
            target = os.readlink(previous)
        else:
            raw = archive.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if digest != expected:
                raise ValueError("SHA-256 mismatch")
            import io

            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
                names = {
                    "VERSION",
                    "INSTALL.md",
                    "LICENSE",
                    "THIRD-PARTY.txt",
                    f"bin/{binary}",
                }
                if len(tar.getmembers()) != len(names) or set(tar.getnames()) != names:
                    raise ValueError("unexpected package layout")
                if any(
                    not item.isfile() or item.size > 128 * 1024 * 1024 for item in tar
                ):
                    raise ValueError("invalid archive entry")
                version = tar.extractfile("VERSION").read().decode().strip()
                if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[a-z0-9.]+)?", version):
                    raise ValueError("invalid version")
                if not host() or archive.name != f"{binary}-{version}-{host()}.tar.gz":
                    raise ValueError("wrong platform or file name")
                dest = prefix / "versions" / f"{binary}-{version}-{digest[:16]}"
                dest.parent.mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(dir=prefix) as tmp:
                    folder = Path(tmp) / "candidate"
                    (folder / "bin").mkdir(parents=True)
                    for name in names:
                        (folder / name).write_bytes(tar.extractfile(name).read())
                    (folder / "bin" / binary).chmod(0o755)
                    if not dest.exists():
                        folder.rename(dest)
                    elif any(
                        (dest / n).read_bytes() != (folder / n).read_bytes()
                        for n in names
                    ):
                        raise ValueError("installed files changed")
                target = str((dest / "bin" / binary).relative_to(prefix))
        executable = prefix / target
        version = (executable.parent.parent / "VERSION").read_text().strip()
        result = subprocess.check_output(
            [executable, "--version"], timeout=10, text=True
        )
        if result.strip() != f"{binary} {version}":
            raise ValueError("version probe failed")
        if old and old != target:
            point(prefix, previous.name, old)
        point(prefix, current.name, target)
        print(result.strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--prefix", type=Path, default=Path.home() / ".local/gatefinch")
    parser.add_argument(
        "--binary",
        choices=["gatefinch", "gatefinch-sidecar"],
        default="gatefinch-sidecar",
    )
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("archive", nargs="?", type=Path)
    parser.add_argument("--sha256")
    opt = parser.parse_args()
    if (
        opt.rollback
        and (opt.archive or opt.sha256)
        or not opt.rollback
        and not (opt.archive and opt.sha256)
    ):
        parser.error("supply archive and --sha256, or --rollback")
    try:
        install(opt.prefix.resolve(), opt.binary, opt.archive, opt.sha256, opt.rollback)
    except (ValueError, OSError, tarfile.TarError, subprocess.SubprocessError) as e:
        parser.exit(1, f"installation failed: {e}\n")
