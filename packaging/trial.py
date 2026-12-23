"""Make a reproducible local trial archive from the audited release candidates."""

import argparse
import gzip
import hashlib
import io
import json
import tarfile
from pathlib import Path

from audit import DIST, IMAGE, ROOT, VERSION, candidates, require
from package import sha

PREFIX = f"gatefinch-trial-{VERSION}"
FILES = {
    "README.md": "packaging/trial.md",
    "demo.sh": "packaging/trial.sh",
    "LICENSE": "LICENSE",
    "compose.yaml": "compose.yaml",
    **{
        f"examples/demo/{name}": f"examples/demo/{name}"
        for name in (
            "quickstart.py",
            "quickstart.sh",
            "candidate.yaml",
            "upstream.py",
            "ready.sh",
        )
    },
}


def contents():
    candidates()
    files = {}
    for dest, source in FILES.items():
        path = ROOT / source
        require(path.is_file() and not path.is_symlink(), "invalid demo file")
        files[dest] = path.read_bytes()
    image = (DIST / IMAGE).read_bytes()
    expected = f"{sha(image)}  {IMAGE}"
    require(expected in (DIST / "SHA256SUMS").read_text().splitlines(), "image changed")
    with tarfile.open(fileobj=io.BytesIO(image)) as archive:
        (manifest,) = json.load(archive.extractfile("manifest.json"))
        require(manifest["RepoTags"] == [f"gatefinch:{VERSION}"], "wrong trial tag")
        config = archive.extractfile(manifest["Config"]).read()
    files["trial/image.tar"] = image
    files["trial/image.id"] = f"sha256:{sha(config)}\n".encode()
    with tarfile.open(DIST / f"gatefinch-{VERSION}-linux-amd64.tar.gz") as package:
        files["THIRD-PARTY.txt"] = package.extractfile("THIRD-PARTY.txt").read()
    files["SHA256SUMS"] = "".join(
        f"{sha(data)}  {name}\n" for name, data in sorted(files.items())
    ).encode()
    return files


def build(directory):
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / f"{PREFIX}.tar.gz"
    checksum = dest.with_suffix(".gz.sha256")
    require(not checksum.exists() and not dest.exists(), "use a new trial directory")
    files = contents()
    with (
        dest.open("xb") as out,
        gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as archive,
    ):
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(f"{PREFIX}/{name}")
            info.mode = 0o644
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    with tarfile.open(dest) as archive:
        require(
            archive.getnames() == [f"{PREFIX}/{name}" for name in sorted(files)],
            "unexpected trial inventory",
        )
        for entry in archive:
            name = entry.name.removeprefix(f"{PREFIX}/")
            require(entry.isfile(), "invalid archive member")
            require(archive.extractfile(entry).read() == files[name], "trial mismatch")
    with dest.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    with checksum.open("x") as out:
        print(f"{digest}  {dest.name}", file=out)
    print(f"{len(files)} trial files verified, sha256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new local output directory")
    build(parser.parse_args().directory)
