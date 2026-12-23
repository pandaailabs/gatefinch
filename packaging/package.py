"""Stage local release candidates. No registry, uploads or platform signing."""

import argparse
import gzip
import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path

from license_sources import ORIGINS, verified_copy

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "target/candidates"
TARGETS = {
    "macos-arm64": "aarch64-apple-darwin",
    "linux-amd64": "x86_64-unknown-linux-gnu",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


PRIMARY = ("LICENSE", "LICENCE", "COPYING", "UNLICENSE")
PREFIXES = PRIMARY + ("NOTICE", "COPYRIGHT", "THIRD_PARTY", "THIRD-PARTY", "AUTHORS")


def declared_file(package, root):
    if not package.get("license_file"):
        return None
    path = root / package["license_file"]
    if ".." in path.parts or not path.is_relative_to(root):
        raise ValueError(f"invalid license_file for {package['name']}")
    return path.relative_to(root).as_posix()


def notice_files(package):
    root = Path(package["manifest_path"]).parent
    declared = declared_file(package, root)
    files = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"unexpected symlink in {root.name}")
        name = path.relative_to(root).as_posix()
        if path.is_file() and (
            name == declared or path.name.upper().startswith(PREFIXES)
        ):
            files[name] = path
    if declared and declared not in files:
        raise ValueError(f"missing license_file for {root.name}")
    if not declared and not any(
        "/" not in n and n.upper().startswith(PRIMARY) for n in files
    ):
        key = (package["name"], package["version"], package["license"])
        if key not in ORIGINS:
            raise ValueError(f"missing primary license for {root.name}")
        path = verified_copy(key)
        files[f"local copy: {path.relative_to(ROOT).as_posix()}"] = path
    return files


def metadata(target):
    # Include all target workspace dependencies, even build and test dependencies.
    return json.loads(
        subprocess.check_output(
            [
                "cargo",
                "metadata",
                "--locked",
                "--offline",
                "--format-version=1",
                "--filter-platform",
                target,
            ],
            cwd=ROOT,
        )
    )


def read_licenses(target):
    meta = metadata(target)
    notices = ["Cargo dependency inventory (includes build and test dependencies)."]
    for package in sorted(meta["packages"], key=lambda p: (p["name"], p["version"])):
        name = package["name"]
        if package["id"] in meta["workspace_members"]:
            if name == "gatefinch-sidecar":
                version = package["version"]
            continue
        notices.append(f"--- {name} {package['version']} ({package['license']}) ---")
        for source, path in sorted(notice_files(package).items()):
            text = (
                path.read_bytes().decode("utf-8")
                if source.startswith("local copy: ")
                else path.read_text(encoding="utf-8")
            )
            if not text.strip():
                raise ValueError(f"empty notice for {name}/{source}")
            notices.extend((f"[{source}]", text))
    return version, "\n".join(notices).encode()


def archive(name, files):
    with (
        (DIST / name).open("wb") as out,
        gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as tar,
    ):
        for item, data in sorted(files.items()):
            info = tarfile.TarInfo(item)
            info.mode = 0o755 if item.startswith("bin/") else 0o644
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def validate(binary, platform, version):
    if platform == "linux-amd64":
        assert binary[:6] == b"\x7fELF\x02\x01" and binary[18:20] == b"\x3e\x00", (
            "expected Linux x86-64"
        )
    else:
        assert binary[:8] == bytes.fromhex("cffaedfe0c000001"), "expected Mach-O arm64"
    if version.encode() not in binary:
        raise ValueError("missing package version")
    if any(path.encode() in binary for path in [str(ROOT), str(Path.home())]):
        raise ValueError("local path in binary")


def package(platform):
    target = TARGETS[platform]
    version, licenses = read_licenses(target)
    files = {
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "THIRD-PARTY.txt": licenses,
        "VERSION": (version + "\n").encode(),
        "INSTALL.md": (ROOT / "packaging/README.md").read_bytes(),
    }
    for binary in (
        ["gatefinch-sidecar", "gatefinch"]
        if platform == "linux-amd64"
        else ["gatefinch-sidecar"]
    ):
        path = ROOT / "target" / target / "release" / binary
        data = path.read_bytes()
        validate(data, platform, version)
        files[f"bin/{binary}"] = data
        if binary == "gatefinch":
            stage = ROOT / "target/image-context"
            stage.mkdir(exist_ok=True)
            for name in ("gatefinch", "gatefinch-sidecar"):
                (stage / name).write_bytes(files[f"bin/{name}"])
                (stage / name).chmod(0o755)
            demo = (path.parent / "examples/gatefinch-demo").read_bytes()
            validate(demo, platform, version)
            (stage / "gatefinch-demo").write_bytes(demo)
            (stage / "gatefinch-demo").chmod(0o755)
            for name in ("LICENSE", "THIRD-PARTY.txt"):
                (stage / name).write_bytes(files[name])
            (stage / "demo.yaml").write_bytes(
                (ROOT / "examples/demo/gateway.yaml").read_bytes()
            )
        dest = f"{binary}-{version}-{platform}.tar.gz"
        archive(
            dest,
            {
                k: v
                for k, v in files.items()
                if not k.startswith("bin/") or k == f"bin/{binary}"
            },
        )
        print(dest)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("platform", choices=[*TARGETS, "all"], default="all", nargs="?")
    args = parser.parse_args()
    subprocess.run(
        ["cargo", "deny", "--locked", "--offline", "check", "licenses"],
        cwd=ROOT,
        check=True,
    )
    DIST.mkdir(parents=True, exist_ok=True)
    for platform in TARGETS if args.platform == "all" else [args.platform]:
        package(platform)
    for name in ["install.py", "README.md"]:
        (DIST / name).write_bytes((ROOT / "packaging" / name).read_bytes())
    with (DIST / "SHA256SUMS").open("w") as out:
        for item in sorted(DIST.iterdir()):
            if item.name != "SHA256SUMS" and item.is_file():
                print(sha(item.read_bytes()), "  ", item.name, sep="", file=out)


if __name__ == "__main__":
    main()
