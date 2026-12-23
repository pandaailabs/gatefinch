"""Check a disposable demo stack via the documented Compose MCP client command."""

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from codex_demo import CodexClient
from sidecar import DEMO, ROOT, Sidecar, discover_pair, eventually


def exercise(cmd, client):
    def switch(subject):
        subprocess.run(
            [*cmd, "sh", "-c", 'echo "$1" > /tmp/demo/account', "demo", subject],
            check=True,
        )
        if subject == "guest":
            assert client.call("open_login")["subject"] == subject

    switch("developer")
    eventually(lambda: client.call("doctor").get("visible_tools") == 2, 20)
    assert client.call("status")["subject"] == "developer"
    first, second = discover_pair(client)["results"]
    issue = client.run(first["matches"][0]["name"], id="OPS-42")
    result = client.run(second["matches"][0]["name"], id=issue["build"])
    assert result["id"] == "B-17" and result["step"] == "unit-tests"
    switch("guest")
    assert client.call("doctor")["visible_tools"] == 1
    discover_pair(client, guest=True)
    assert client.run("builds.get", id="B-17")["error_type"] == "denied"
    assert client.run("issues.get", id="OPS-42")["build"] == "B-17"
    print(
        type(client).__name__,
        "Compose workflow, account change and guest denial passed",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--codex", action="store_true")
    parser.add_argument(
        "--image", help="Use a local Linux amd64 release image instead of building"
    )
    args = parser.parse_args()
    profile = json.loads((DEMO / "compose-client.json").read_text())["mcpServers"][
        "gatefinch-demo"
    ]
    docker = shutil.which(profile["command"])
    assert docker
    project = "gatefinch-smoke-" + uuid.uuid4().hex[:12]
    base = [docker, "compose", "-p", project, "-f", str(ROOT / "compose.yaml")]
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as override:
        check(args, base, profile, docker, override)


def check(args, base, profile, docker, override):
    flags = ["--build"]
    if args.image:
        services = {
            name: {"platform": "linux/amd64"}
            for name in ["gateway", "issues", "builds"]
        }
        services["gateway"]["image"] = args.image
        json.dump({"services": services}, override)
        override.flush()
        base += ["-f", override.name]
        flags = ["--no-build", "--pull", "never"]
    full = base + profile["args"][3:]
    cmd = full[: full.index("gatefinch-sidecar")]
    try:
        subprocess.run(
            [*base, "up", "-d", *flags, "--wait", "--wait-timeout", "100"], check=True
        )
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            side = Sidecar(stack, None, binary=docker, args=full[1:])
            exercise(cmd, side)
            if args.codex:
                env = ["HOME=" + tmp]
                if os.environ.get("DOCKER_HOST", "").startswith("unix://"):
                    env.append("DOCKER_HOST=" + os.environ["DOCKER_HOST"])
                # Only pass through plugin binaries, never the user's Docker credentials.
                plugins = (
                    Path(os.environ.get("DOCKER_CONFIG", Path.home() / ".docker"))
                    / "cli-plugins"
                )
                if plugins.is_dir():
                    home = Path(tmp) / ".docker"
                    home.mkdir()
                    (home / "cli-plugins").symlink_to(
                        plugins.resolve(), target_is_directory=True
                    )
                client = CodexClient(
                    stack, Path(tmp), {"command": "/usr/bin/env", "args": env + full}
                )
                exercise(cmd, client)
    finally:
        subprocess.run([*base, "down", "--timeout", "5"], check=True)


if __name__ == "__main__":
    main()
