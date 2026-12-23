"""Exercise Quickstart in two disposable directories. No model or human timing."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
import tomllib
from contextlib import ExitStack
from pathlib import Path

from codex_demo import CodexClient
from sidecar import ROOT, Sidecar, discover_pair


def stage(dest, archive):
    if archive:
        with tarfile.open(archive) as src:
            src.extractall(dest, filter="data")
        (root,) = dest.iterdir()
        return root
    dest.mkdir()
    for name in (
        "Cargo.toml",
        "Cargo.lock",
        ".dockerignore",
        "Dockerfile",
        "compose.yaml",
    ):
        shutil.copyfile(ROOT / name, dest / name)
    for name in ("crates", "examples/demo"):
        shutil.copytree(
            ROOT / name,
            dest / name,
            ignore=shutil.ignore_patterns("__pycache__", ".env*"),
        )
    return dest


def script(root, *args, offline=False, env=None):
    launcher = root / "examples/demo/quickstart.sh"
    if (root / "trial/image.tar").is_file():
        launcher = root / "demo.sh"
        if args == ("up", "--bundle"):
            args = ("up",)
    result = subprocess.run(
        ["sh", launcher, *args],
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=1800 if args == ("up",) else 180,
    )
    if offline:
        assert result.returncode != 0 and "builds service is offline" in result.stderr
    elif result.returncode:
        raise RuntimeError((args, result.stderr[-500:]))
    return result.stdout


def trial_cli(root):
    # Inspect the interactive launch arguments without opening a terminal or
    # using a personal login. The real app-server receives the same -c value.
    with tempfile.TemporaryDirectory() as tmp:
        cmd = Path(tmp) / "codex"
        cmd.write_text(
            "#!/bin/sh\nset -eu\n"
            'test "$#" = 4 && test "$1" = -s && test "$2" = read-only '
            '&& test "$3" = -c || exit 2\n'
            'printf "%s\\n" "$4"\n'
        )
        cmd.chmod(0o700)
        env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"])
        return script(root, "codex", env=env).strip()


def codex_client(stack, name, spec, **options):
    home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
    # Keep Docker credentials and the real Codex home outside the client.
    plugins = (
        Path(os.environ.get("DOCKER_CONFIG", Path.home() / ".docker")) / "cli-plugins"
    )
    if plugins.is_dir():
        (home / ".docker").mkdir()
        (home / ".docker/cli-plugins").symlink_to(
            plugins.resolve(), target_is_directory=True
        )
    return CodexClient(stack, home, spec, name=name, **options)


def verify_stack(base):
    raw = subprocess.check_output([*base, "ps", "-q"], text=True)
    ids = raw.splitlines()
    assert len(ids) == 3
    services = {}
    for container in json.loads(subprocess.check_output([base[0], "inspect", *ids])):
        service = container["Config"]["Labels"]["com.docker.compose.service"]
        assert container["HostConfig"]["ReadonlyRootfs"]
        assert not container["HostConfig"]["PortBindings"]
        assert container["State"]["Health"]["Status"] == "healthy"
        assert container["Config"]["User"] == "65532:65532"
        services[service] = container
    assert set(services) == {"gateway", "builds", "issues"}
    assert len({item["Image"] for item in services.values()}) == 1
    assert not any(
        m["Type"] == "bind" for item in services.values() for m in item["Mounts"]
    )
    for fixture in ("builds", "issues"):
        assert services[fixture]["Config"]["Entrypoint"] == ["gatefinch-demo"]
        network = services[fixture]["HostConfig"]["NetworkMode"]
        assert network == "container:" + services["gateway"]["Id"]


def launch(root, up, clients, cleanup, use_codex, temporary=False):
    cleanup.callback(script, root, "down")
    start = time.monotonic()

    def elapsed():
        return round(time.monotonic() - start, 3)

    cli = trial_cli(root) if temporary and up == ("up", "--bundle") else None
    if cli is not None:
        assert cli
        servers = tomllib.loads(cli)["mcp_servers"]
        (settings,) = servers.values()
        assert settings.pop("required") is True
    else:
        servers = json.loads(script(root, *up))["mcpServers"]
    timing = {"ready_seconds": elapsed()}
    (name,) = servers.keys()
    spec = servers[name]
    args = spec["args"]
    assert args[0] == "--host" and args[1].startswith("unix://")
    assert args[2:7] == ["compose", "-p", name, "-f", str(root / "compose.yaml")]
    assert args[7:] == [
        "--env-file",
        "/dev/null",
        "exec",
        "-T",
        "gateway",
        "gatefinch-sidecar",
        "--demo",
        "/tmp/demo",
    ]
    assert Path(spec["command"]).resolve() == Path(shutil.which("docker")).resolve()
    if use_codex:
        fmt = "--codex-cli" if temporary else "--codex"
        text = cli or script(root, "config", fmt).strip()
        if temporary:
            assert tomllib.loads(text)["mcp_servers"] == {
                name: dict(spec, required=True)
            }
            client = codex_client(clients, name, spec, override=text)
            timing["configuration"] = "trial_launcher" if cli else "temporary_cli"
        else:
            assert tomllib.loads(text)["mcp_servers"] == servers
            client = codex_client(clients, name, spec, toml=text)
        timing["client"] = client.version
    else:
        client = Sidecar(clients, None, binary=spec["command"], args=args)
        timing["client"] = "stdio"
    first, second = discover_pair(client)["results"]
    issue = client.run(first["matches"][0]["name"], id="OPS-42")
    assert issue["id"] == "OPS-42" and issue["build"] == "B-17"
    timing["issue_seconds"] = elapsed()
    result = client.run(second["matches"][0]["name"], id=issue["build"])
    assert result == {
        "id": "B-17",
        "step": "unit-tests",
        "status": "failed",
        "summary": "test_cart_total expected 42, got 41",
    }
    timing["both_seconds"] = elapsed()
    assert json.loads(script(root, "config"))["mcpServers"] == servers
    base = [spec["command"], *args[:9]]
    verify_stack(base)
    return client, base, timing


def switch(root, client, role):
    script(root, role)
    assert client.call("status")["subject"] != role
    assert client.call("open_login")["subject"] == role
    discover_pair(client, guest=role == "guest")
    assert client.run("issues.get", id="OPS-42")["build"] == "B-17"
    if role == "guest":
        assert client.run("builds.get", id="B-17")["error_type"] == "denied"


def run(args):
    up = ("up", "--image") if args.image else ("up",)
    if args.trial_sha256:
        with args.archive.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != args.trial_sha256:
                raise ValueError("unexpected trial checksum")
        up = ("up", "--bundle")
    with tempfile.TemporaryDirectory(dir=args.temp_root) as tmp, ExitStack() as cleanup:
        root = Path(tmp).resolve()
        a, b = [stage(root / name, args.archive) for name in ("demo A", "演示 β")]
        for copy in (a, b):
            if (copy / "trial/image.tar").is_file() != bool(args.trial_sha256):
                raise ValueError(
                    "trial archive and --trial-sha256 must be used together"
                )
            if args.trial_sha256:
                assert (copy / "demo.sh").is_file()
                assert not (copy / "Dockerfile").exists()
        with ExitStack() as clients:
            first_stack = clients.enter_context(ExitStack())
            first, base, ta = launch(a, up, first_stack, cleanup, False)
            second, other, tb = launch(
                b, up, clients, cleanup, args.codex or args.codex_cli, args.codex_cli
            )
            assert base[5] != other[5]
            switch(a, first, "guest")
            assert second.run("builds.get", id="B-17")["step"] == "unit-tests"
            assert first.call("status")["subject"] == "guest"
            first_stack.close()
            script(a, *up)
            with ExitStack() as check:
                spec = next(
                    iter(json.loads(script(a, "config"))["mcpServers"].values())
                )
                new = Sidecar(check, None, binary=spec["command"], args=spec["args"])
                discover_pair(new, guest=True)
                switch(a, new, "developer")
            script(a, "down")
            assert second.run("builds.get", id="B-17")["step"] == "unit-tests"
            switch(b, second, "guest")
            switch(b, second, "developer")
            subprocess.run(
                [*other, "stop", "--timeout", "1", "builds"], check=True, timeout=30
            )
            script(b, "check", offline=True)
            assert second.run("issues.get", id="OPS-42")["build"] == "B-17"
            restart = time.monotonic()
            script(b, *up)
            issue = second.run("issues.get", id="OPS-42")
            assert issue["build"] == "B-17"
            assert second.run("builds.get", id=issue["build"])["step"] == "unit-tests"
            tb["restart_and_query_seconds"] = round(time.monotonic() - restart, 3)
            script(b, "check")
    return {
        "measurement": "automation",
        "image": args.image or bool(args.trial_sha256),
        **({"trial_sha256": args.trial_sha256} if args.trial_sha256 else {}),
        "archive": bool(args.archive),
        "runs": [ta, tb],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--image", action="store_true", help="use the preloaded candidate"
    )
    codex = parser.add_mutually_exclusive_group()
    codex.add_argument("--codex", action="store_true")
    codex.add_argument(
        "--codex-cli", action="store_true", help="Use a temporary -c override"
    )
    parser.add_argument("--archive", type=Path, help="trusted local source bundle")
    parser.add_argument(
        "--trial-sha256",
        help="Treat --archive as a prebuilt trial. Exercise both launchers.",
    )
    parser.add_argument(
        "--temp-root", type=Path, help="Docker-visible temporary directory"
    )
    args = parser.parse_args()
    if args.trial_sha256:
        if not args.archive or args.image or args.codex:
            parser.error("--trial-sha256 requires --archive and uses temporary Codex")
        args.codex_cli = True
    print(json.dumps(run(args), indent=2))
