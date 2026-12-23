"""Linux private Secret Service or an opt-in, disposable macOS loopback item."""

import base64
import contextlib
import hashlib
import os
import secrets
import shutil
import ssl
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path

from oidc_fixture import Team, provider
from sidecar import Sidecar, stop
from team_sidecar import Proxy, shim


def mac_item(resource):
    # Match only the exact random-port profile on the bound test listener.
    digest = hashlib.sha256(resource.encode()).digest()
    key = base64.urlsafe_b64encode(digest).decode().rstrip("=")

    def command(op):
        return subprocess.run(
            [
                "/usr/bin/security",
                op + "-generic-password",
                "-s",
                "Gatefinch Sidecar",
                "-a",
                key,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        ).returncode

    lock = Path.home() / ".gatefinch-sidecar" / (key + ".lock")
    if lock.exists() or lock.is_symlink() or command("find") != 44:
        raise RuntimeError("loopback test profile is in use or Keychain is unavailable")

    def cleanup():
        status = command("find")
        if status == 0:
            if command("delete") != 0 or command("find") != 44:
                raise RuntimeError("failed to remove test item")
        elif status != 44:
            raise RuntimeError("cannot verify test item removal")

        if lock.exists():
            assert not lock.is_symlink() and lock.stat().st_size == 0
            lock.unlink()

    return cleanup


def run(root, stack, mac_binary=None):
    idp = stack.enter_context(provider(root))
    proxy = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Proxy))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(root / "server.pem", root / "key.pem")
    proxy.socket = ctx.wrap_socket(proxy.socket, server_side=True)
    origin = f"https://localhost:{proxy.server_port}"
    team = proxy.team = Team(root, idp, origin)
    stack.callback(team.stop)
    proxy.calls = proxy.revocations = 0
    proxy.sessions = []
    proxy.grants = []
    idp.account = "member"
    idp.callback = origin + "/oidc/callback"
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    stack.callback(proxy.shutdown)
    shim(root)

    if mac_binary:
        stack.callback(mac_item(team.resource))
        stack.callback(mac_item(team.resource + "\0editor"))

    def start(*extra):
        return Sidecar(
            stack,
            None,
            binary=mac_binary,
            args=["--gateway", team.resource, "--ca-file", root / "ca.pem", *extra],
            env=dict(
                os.environ,
                HOME=str(Path.home()) if mac_binary else str(root),
                PATH=str(root) + os.pathsep + os.environ["PATH"],
            ),
            timeout=40,
        )

    first = start()
    assert first.call("doctor").get("error_type") == "login_required"
    login = first.call("open_login")
    assert login.get("subject") == "member", login.get("error_type")
    assert first.run("logs.tail", contains="WARN")["lines"]
    second = start()
    before = (list(proxy.grants), proxy.calls, proxy.revocations)
    for probe in (
        lambda: second.call("doctor"),
        lambda: second.call("open_login"),
        lambda: second.call("search_capabilities", query="logs"),
        lambda: second.run("logs.tail", contains="WARN"),
    ):
        denied = probe()
        assert denied.get("error_type") == "profile_in_use"
        assert not denied["auto_retry"]
        assert not denied.get("outcome_unknown")
    assert before == (proxy.grants, proxy.calls, proxy.revocations)
    assert first.run("logs.tail", contains="WARN")["lines"]
    # Kill the owner without graceful shutdown. The waiting client may now restore.
    first.proc.kill()
    first.proc.wait(timeout=6)
    print(
        "Four conflicting profile operations blocked locally. Active owner unaffected."
    )
    assert not second.call("status")["logged_in"]
    restored = second.call("doctor")
    assert restored.get("visible_tools") == 1, restored.get("error_type")
    assert proxy.grants == ["authorization_code", "refresh_token"]
    assert second.run("logs.tail", contains="WARN")["lines"]
    idp.account = "guest"
    assert second.call("open_login").get("subject") == "guest"
    assert proxy.revocations == 1
    editor = start("--profile", "editor")
    assert editor.call("doctor").get("error_type") == "login_required"
    idp.account = "member"
    assert editor.call("open_login").get("subject") == "member"
    assert editor.run("logs.tail", contains="WARN")["lines"]
    assert second.run("logs.tail").get("error_type") == "denied"
    stop(editor.proc)
    restored_editor = start("--profile", "editor")
    assert restored_editor.call("doctor")["visible_tools"] == 1
    assert restored_editor.call("status")["subject"] == "member"
    assert second.call("doctor")["visible_tools"] == 0
    stop(restored_editor.proc)
    if not mac_binary:
        locks = list((root / ".gatefinch-sidecar").glob("*.lock"))
        assert len(locks) == 2 and all(f.stat().st_size == 0 for f in locks)
    print("Independent named profile restored alongside guest, two empty lock files.")
    stop(second.proc)
    third = start()
    assert third.call("doctor").get("visible_tools") == 0
    assert third.call("status")["subject"] == "guest"
    assert third.run("logs.tail")["error_type"] == "denied"
    # A completed server rotation with a lost response must never be retried,
    # including by another request waiting on the refresh or after process restart.
    proxy.reject = True
    failed = third.run("logs.tail")
    assert not failed["auto_retry"]
    grants, business = len(proxy.grants), proxy.calls
    proxy.lost = 0
    proxy.lose_grant = True
    with ThreadPoolExecutor(16) as pool:
        results = list(
            pool.map(
                lambda _: third.call("search_capabilities", query="logs"), range(16)
            )
        )
    assert proxy.lost == 1 and proxy.grants[grants:] == ["refresh_token"]
    assert all(
        not r["auto_retry"]
        and r["error_type"] in ("login_required", "gateway_unavailable")
        for r in results
    )
    assert any(r["error_type"] == "gateway_unavailable" for r in results)
    assert not third.call("status")["logged_in"]
    stop(third.proc)
    fourth = start()
    assert fourth.call("doctor")["error_type"] == "login_required"
    assert len(proxy.grants) == grants + 1 and proxy.calls == business
    idp.account = "member"
    assert fourth.call("open_login")["subject"] == "member"
    assert fourth.run("logs.tail", contains="WARN")["lines"]
    print(
        "Lost refresh response, 16 callers, restart without replay and explicit recovery passed"
    )
    print(
        "System credential store persisted two separate logins, rotated grants and restored only the current identity."
    )


if __name__ == "__main__":
    import sys

    if (
        sys.platform == "darwin"
        and sys.argv[1:2] == ["--macos-test-item"]
        and len(sys.argv) == 3
    ):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            run(Path(tmp), stack, Path(sys.argv[2]).resolve(strict=True))
        print("Verified removal of the temporary Keychain item.")
    elif len(sys.argv) == 1:
        if not sys.platform.startswith("linux") or not shutil.which("secret-tool"):
            raise SystemExit("Use Linux with gnome-keyring, D-Bus and secret-tool")
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                k: v
                for k, v in os.environ.items()
                if k in ["LANG", "PATH", "QEMU_LD_PREFIX", "SSL_CERT_FILE"]
            }
            env.update(
                HOME=tmp,
                XDG_RUNTIME_DIR=tmp,
                XDG_DATA_HOME=tmp + "/data",
                XDG_CONFIG_HOME=tmp + "/config",
            )
            subprocess.run(
                ["dbus-run-session", "--", sys.executable, __file__, "--isolated", tmp],
                env=env,
                check=True,
            )
    elif (
        sys.argv[1] == "--isolated"
        and os.environ["XDG_RUNTIME_DIR"] == sys.argv[2] == os.environ["HOME"]
    ):
        proc = subprocess.Popen(
            [
                "gnome-keyring-daemon",
                "--foreground",
                "--unlock",
                "--components=secrets",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        proc.stdin.write(secrets.token_bytes(24).hex().encode())
        proc.stdin.close()
        with contextlib.ExitStack() as stack:
            stack.callback(stop, proc)
            import time

            time.sleep(1)
            assert proc.poll() is None
            run(Path(sys.argv[2]), stack)

    else:
        raise SystemExit(
            "Use Linux without arguments, or --macos-test-item /path/to/sidecar on macOS"
        )
