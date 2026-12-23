"""Check a complete local candidate set without executing the packaged code."""

import argparse
import io
import json
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
from pathlib import Path

from package import DIST, ROOT, TARGETS, read_licenses, sha, validate
from verify_notices import verify as verify_notices

SOURCES = [
    "Cargo.toml",
    "Cargo.lock",
    "LICENSE",
    "README.md",
    "README.zh-CN.md",
    ".github",
    ".gitignore",
    ".gitattributes",
    ".dockerignore",
    "compose.yaml",
    "Dockerfile",
    "deny.toml",
    "crates",
    "examples",
    "docs",
    "packaging",
    "tests",
]
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text())["workspace"]["package"][
    "version"
]
IMAGE = f"gatefinch-{VERSION}-linux-amd64-image.tar"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def inventory(status, copyrights, links, image_id):
    packages = []
    for stanza in status.strip().split("\n\n"):
        fields = dict(
            line.split(": ", 1)
            for line in stanza.splitlines()
            if not line.startswith(" ") and ": " in line
        )
        if fields.get("Status") != "install ok installed":
            continue
        name = fields["Package"]
        doc = links.get(name, name)
        require(doc in copyrights, f"missing copyright file for {name}")
        packages.append(
            {
                "package": name,
                "version": fields["Version"],
                "architecture": fields["Architecture"],
                "copyright": f"/usr/share/doc/{doc}/copyright",
                "sha256": copyrights[doc],
            }
        )
    require(bool(packages), "empty package inventory")
    reports = ROOT / "target/audit"
    reports.mkdir(exist_ok=True)
    (reports / "debian.json").write_text(
        json.dumps({"image": image_id, "packages": packages}, indent=2) + "\n"
    )
    print(f"{len(packages)} installed Debian packages matched to copyright files")


def compare_image(files):
    with tarfile.open(DIST / IMAGE) as image:
        (manifest,) = json.load(image.extractfile("manifest.json"))
        require(manifest["RepoTags"] == [f"gatefinch:{VERSION}"], "image tag mismatch")
        cfg = image.extractfile(manifest["Config"]).read()
        meta = json.loads(cfg)
        require(
            (meta["os"], meta["architecture"]) == ("linux", "amd64"), "image platform"
        )
        require(meta["config"]["User"] == "65532:65532", "image user")
        require(meta["config"]["Entrypoint"] == ["gatefinch"], "image entrypoint")
        layers = manifest["Layers"]
        hashes = meta["rootfs"]["diff_ids"]
        require(len(layers) == len(hashes), "layer count mismatch")
        seen = set()
        status = ""
        copyrights, links = {}, {}
        for layer, digest in zip(layers, hashes):
            data = image.extractfile(layer).read()
            if data.startswith(b"\x1f\x8b"):
                import gzip

                data = gzip.decompress(data)
            require("sha256:" + sha(data) == digest, "unexpected layer digest")
            with tarfile.open(fileobj=io.BytesIO(data)) as fs:
                for info in fs:
                    name = info.name.removeprefix("./")
                    if name == "var/lib/dpkg/status":
                        status = fs.extractfile(info).read().decode()
                    if name.startswith("usr/share/doc/"):
                        parts = name.split("/")
                        if len(parts) == 4 and info.issym():
                            links[parts[3]] = info.linkname
                        if (
                            len(parts) == 5
                            and parts[4] == "copyright"
                            and info.isfile()
                            and info.size
                        ):
                            copyrights[parts[3]] = sha(fs.extractfile(info).read())
                    if name in files:
                        require(
                            info.isfile() and name not in seen, "unexpected image file"
                        )
                        require(
                            fs.extractfile(info).read() == files[name],
                            f"image mismatch: {name}",
                        )
                        seen.add(name)
                    if Path(name).name.startswith(".wh."):
                        require(
                            not any(
                                x.startswith(str(Path(name).parent) + "/") for x in seen
                            ),
                            "whiteout over staged content",
                        )
        require(seen == set(files), "image missing files")
        inventory(status, copyrights, links, sha(cfg))
        print(
            f"image sha256:{sha(cfg)}, {len(layers)} layers, {len(seen)} matching files"
        )


def candidates():
    files = {
        name: (ROOT / "packaging" / name).read_bytes()
        for name in ("install.py", "README.md")
    }
    for name, data in files.items():
        require((DIST / name).read_bytes() == data, f"stale {name}")
    staged = {
        "opt/gatefinch/demo.yaml": (ROOT / "examples/demo/gateway.yaml").read_bytes(),
        "usr/local/bin/gatefinch-demo": (
            ROOT / "target" / TARGETS["linux-amd64"] / "release/examples/gatefinch-demo"
        ).read_bytes(),
    }
    expected = {*files, IMAGE}
    for platform, target in TARGETS.items():
        version, notices = read_licenses(target)
        require(version == VERSION and notices.strip(), "invalid dependency inventory")
        print(
            platform,
            sum(
                line.startswith(b"--- ") and line.endswith(b" ---")
                for line in notices.splitlines()
            ),
            "dependency notices",
        )
        binaries = ["gatefinch-sidecar"]
        if platform == "linux-amd64":
            binaries.append("gatefinch")
        for binary in binaries:
            filename = f"{binary}-{VERSION}-{platform}.tar.gz"
            expected.add(filename)
            with tarfile.open(DIST / filename) as archive:
                names = {
                    "VERSION",
                    "LICENSE",
                    "THIRD-PARTY.txt",
                    "INSTALL.md",
                    f"bin/{binary}",
                }
                require(
                    len(archive.getmembers()) == len(names)
                    and set(archive.getnames()) == names,
                    "unexpected archive contents",
                )
                require(all(m.isfile() for m in archive), "non-regular file")
                items = {k: archive.extractfile(k).read() for k in names}
                require(items["VERSION"].decode().strip() == VERSION, "wrong version")
                require(
                    items["LICENSE"] == (ROOT / "LICENSE").read_bytes(),
                    "license mismatch",
                )
                require(items["INSTALL.md"] == files["README.md"], "stale instructions")
                require(
                    items["THIRD-PARTY.txt"] == notices, "dependency notice mismatch"
                )
                data = items[f"bin/{binary}"]
                validate(data, platform, VERSION)
                require(
                    data
                    == (ROOT / "target" / target / "release" / binary).read_bytes(),
                    "different executable",
                )
                if platform == "linux-amd64":
                    staged[f"usr/local/bin/{binary}"] = data
                    for key in ("LICENSE", "THIRD-PARTY.txt"):
                        require(
                            staged.setdefault(f"opt/gatefinch/{key}", items[key])
                            == items[key],
                            "inconsistent Linux notices",
                        )
    require(
        {p.name for p in DIST.iterdir()} == expected | {"SHA256SUMS"},
        "unexpected candidates",
    )
    require(
        all(p.is_file() and not p.is_symlink() for p in DIST.iterdir()),
        "unexpected link",
    )
    sums = "".join(f"{sha((DIST / n).read_bytes())}  {n}\n" for n in sorted(expected))
    require(sums == (DIST / "SHA256SUMS").read_text(), "checksum mismatch")
    compare_image(staged)
    print(f"{len(expected)} checksums and 3 executable archives verified")


def scan_folder(tool, folder, report):
    # Some Gitleaks archive errors still produce a zero exit status.
    result = subprocess.run(
        [
            tool,
            "dir",
            "--redact",
            "--no-banner",
            "--max-archive-depth",
            "3",
            "--report-format",
            "json",
            "--report-path",
            report,
            folder,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    require(json.loads(report.read_text()) == [], "unexpected scanner findings")
    return [
        line for line in (result.stdout + result.stderr).splitlines() if " ERR " in line
    ]


def rescan_alternatives(errors, tool, reports):
    # Debian alternatives for man pages end in .gz, but the entries are links
    # or plain-text control records. Never follow links out of the image.
    prefix = f" ERR could read compressed file path={DIST / IMAGE}!"
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(DIST / IMAGE) as image:
        layers = {}
        for idx, line in enumerate(errors):
            require(prefix in line, "unresolved archive scan error")
            layer, name = line.split(prefix, 1)[1].split("!")
            require(
                layer.endswith("/layer.tar")
                and name.endswith(".gz")
                and name.startswith(
                    ("etc/alternatives/", "var/lib/dpkg/alternatives/")
                ),
                "unexpected unreadable image entry",
            )
            if layer not in layers:
                with tarfile.open(
                    fileobj=io.BytesIO(image.extractfile(layer).read())
                ) as archive:
                    layers[layer] = {}
                    for member in archive:
                        if not member.name.startswith(
                            ("etc/alternatives/", "var/lib/dpkg/alternatives/")
                        ):
                            continue
                        if member.issym() and not member.size:
                            data = member.linkname.encode()
                        elif member.isfile() and 0 < member.size <= 65536:
                            data = archive.extractfile(member).read()
                        else:
                            continue
                        require(
                            member.name not in layers[layer], "duplicate alternative"
                        )
                        layers[layer][member.name] = data
            data = layers[layer][name].decode("utf-8")
            require(data.strip() and "\0" not in data, "unexpected alternative content")
            (Path(tmp) / f"{idx}.txt").write_text(data)
        require(
            not scan_folder(tool, Path(tmp), reports / "alternatives.json"),
            "incomplete alternatives scan",
        )
        print(f"Rescanned {len(errors)} Debian alternative targets and text records")


def scan(tool, bundle=None):
    reports = ROOT / "target/audit"
    reports.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        source = Path(d)
        for name in SOURCES:
            item = ROOT / name
            if item.is_dir():
                shutil.copytree(
                    item,
                    source / name,
                    symlinks=True,
                    ignore=shutil.ignore_patterns(
                        "__pycache__", "*.pyc", ".ruff_cache", ".DS_Store", "experiments"
                    ),
                )
            else:
                shutil.copyfile(item, source / name, follow_symlinks=False)
        for p in source.rglob("*"):
            require(not p.is_symlink(), "symlink in sources")
            require(
                not p.name.startswith(".env")
                and p.suffix not in {".token", ".key", ".pem"},
                "private file in sources",
            )
            if p.is_file():
                require(
                    str(Path.home()).encode() not in p.read_bytes(), "local home path"
                )
        for label, folder in [("source", source), ("packages", DIST)]:
            errors = scan_folder(tool, folder, reports / f"{label}.json")
            if errors:
                require(label == "packages", "source scan errors")
                rescan_alternatives(errors, tool, reports)

        if bundle is not None:
            # Separate review directories keep old evidence valid across doc-only changes.
            review = bundle
            review.mkdir(parents=True, exist_ok=True)
            prefix = f"gatefinch-{VERSION}"
            archive = review / f"{prefix}-src.tar.gz"
            with tarfile.open(archive, "w:gz") as out:
                out.add(source, arcname=prefix)
            checksum = sha(archive.read_bytes())
            archive.with_suffix(".gz.sha256").write_text(
                f"{checksum}  {archive.name}\n"
            )
            print(f"Local source review bundle: {archive.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--gitleaks", default="gitleaks")
    parser.add_argument(
        "--bundle",
        nargs="?",
        type=Path,
        const=ROOT / "target/review",
        metavar="DIR",
        help="Archive the scanned source for local trials (default: target/review)",
    )
    args = parser.parse_args()
    candidates()
    notices = verify_notices(DIST)
    print(
        notices["checked_archives"],
        "locked Cargo archives checked against candidate notices",
    )
    scan(args.gitleaks, args.bundle)
