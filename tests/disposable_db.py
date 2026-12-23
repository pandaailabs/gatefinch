"""Start isolated Redis and MySQL 8 processes, test both connectors, discard data."""

import argparse
import contextlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from http_demo import ROOT, Client, start
from sidecar import Sidecar, eventually, stop


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def launch(stack, root, name, args, ready):
    log = root / (name + ".log")
    with log.open("wb") as stream:
        proc = subprocess.Popen(args, cwd=root, stdout=stream, stderr=stream)
    stack.callback(stop, proc)
    for _ in range(300):
        if proc.poll() is not None:
            raise RuntimeError(f"temporary {name} failed to start")
        if ready in log.read_bytes():
            return
        time.sleep(0.1)
    raise TimeoutError(name)


def initialize(stack, root, mysql, redis):
    password = secrets.token_hex(24)
    db_port = free_port()
    db = [
        mysql,
        "--no-defaults",
        f"--basedir={mysql.parent.parent}",
        f"--datadir={root}/data",
        "--bind-address=127.0.0.1",
        f"--port={db_port}",
        f"--socket={root}/db.sock",
        f"--pid-file={root}/db.pid",
        "--mysqlx=OFF",
        "--skip-log-bin",
        "--skip-name-resolve",
        f"--secure-file-priv={root}",
        "--innodb-buffer-pool-size=32M",
    ]
    # Bootstrap privately with networking disabled. The TCP account is restricted to one table.
    subprocess.run(
        [*db, "--initialize-insecure", "--skip-networking"],
        cwd=root,
        check=True,
        timeout=90,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    init = root / "init.sql"
    init.write_text(
        f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{secrets.token_hex(32)}';\n"
        "CREATE DATABASE trial;\n"
        "CREATE TABLE trial.items (id BIGINT PRIMARY KEY, title VARCHAR(200) NOT NULL);\n"
        f"CREATE USER 'tester'@'127.0.0.1' IDENTIFIED BY '{password}';\n"
        "GRANT SELECT,INSERT,UPDATE,DELETE ON trial.items TO 'tester'@'127.0.0.1';\n"
    )
    launch(stack, root, "mysql", [*db, f"--init-file={init}"], b"ready for connections")
    init.unlink()
    port = free_port()
    cache = secrets.token_hex(24)
    cfg = root / "redis.conf"
    cfg.write_text(
        f'bind 127.0.0.1\nport {port}\nrequirepass {cache}\nsave ""\nappendonly no\n'
    )
    launch(stack, root, "redis", [redis, cfg], b"Ready to accept connections")
    return {
        "GATEFINCH_MYSQL_URL": f"mysql://tester:{password}@127.0.0.1:{db_port}/trial",
        "GATEFINCH_REDIS_URL": f"redis://:{cache}@127.0.0.1:{port}/0",
    }


READS = ["db.schema", "db.query", "cache.get", "cache.ttl"]
WRITES = ["db.insert", "db.update", "db.delete", "cache.set", "cache.delete"]


def config():
    return {
        "version": 1,
        "sources": {
            "db": {
                "backend": {
                    "kind": "mysql",
                    "environment": "test",
                    "write": True,
                    "url_env": "GATEFINCH_MYSQL_URL",
                    "tables": {
                        "items": {"primary_key": "id", "columns": ["id", "title"]}
                    },
                }
            },
            "cache": {
                "backend": {
                    "kind": "redis",
                    "environment": "development",
                    "write": True,
                    "url_env": "GATEFINCH_REDIS_URL",
                    "prefix": "demo:",
                }
            },
        },
        "roles": {
            "staff": {
                "members": [{"issuer": "demo", "subject": "developer"}],
                "allow": READS + WRITES,
            },
            "reader": {
                "members": [{"issuer": "demo", "subject": "guest"}],
                "allow": READS,
            },
        },
    }


def exercise(stack, root, env):
    path = root / "route.json"
    settings = config()

    def apply():
        candidate = root / "candidate.json"
        candidate.write_text(json.dumps(settings))
        candidate.replace(path)

    apply()
    profile = root / "demo"
    gateway = start(path, profile, **env)
    stack.callback(stop, gateway)
    developer = Client(profile, "developer").initialize()
    guest = Client(profile, "guest").initialize()
    assert sorted(developer.tools()) == sorted(READS + WRITES)
    assert sorted(guest.tools()) == sorted(READS)
    side = Sidecar(stack, profile)
    (profile / "account").write_text("developer")
    assert side.call("open_login")["subject"] == "developer"
    assert side.call("doctor")["visible_tools"] == 9
    row = {"id": 123, "title": "initial"}
    key = "demo:gatefinch"
    assert developer.call("db.insert", table="items", values=row)["affected_rows"] == 1
    assert (
        side.run("db.update", table="items", key=123, values={"title": "changed"})[
            "affected_rows"
        ]
        == 1
    )
    assert side.run("cache.set", key=key, value="initial", ttl_seconds=300)["stored"]
    assert developer.call("cache.get", key=key)["value"] == "initial"

    def unchanged(call):
        assert call("db.query", table="items", key=123)["rows"] == [
            {"id": "123", "title": "changed"}
        ]
        assert call("cache.get", key=key)["value"] == "initial"

    def denied(call):
        for name, args in [
            ("db.update", {"table": "items", "key": 123, "values": {"title": "bad"}}),
            ("db.insert", {"table": "items", "values": {"id": 456, "title": "bad"}}),
            ("db.delete", {"table": "items", "key": 123}),
            ("cache.set", {"key": key, "value": "bad", "ttl_seconds": 300}),
            ("cache.delete", {"key": key}),
        ]:
            result = call(name, **args)
            assert (
                result["error_type"] == "denied" and result["stage"] == "authorization"
            )
        unchanged(call)
        assert not call("db.query", table="items", key=456)["rows"]

    denied(guest.call)
    for source in settings["sources"].values():
        source["backend"].update(environment="production", write=False)
    apply()
    eventually(lambda: sorted(developer.tools()) == sorted(READS))
    eventually(lambda: side.call("doctor")["visible_tools"] == 4)
    denied(developer.call)
    denied(side.run)
    # Both explicit production and omitted environment must reject each attempted write switch.
    for source in settings["sources"]:
        for implicit in (False, True):
            selected = settings["sources"][source]["backend"]
            if implicit:
                del selected["environment"]
            selected["write"] = True
            check = root / "check.json"
            check.write_text(json.dumps(settings))
            rejected = subprocess.run(
                [ROOT / "target/debug/gatefinch", check, "--check"],
                capture_output=True,
                check=False,
                env=os.environ | env,
                timeout=6,
            )
            assert (
                rejected.returncode
                and b"production data sources are read-only" in rejected.stderr
            )
            selected.update(environment="production", write=False)
    settings = config()
    apply()
    eventually(lambda: sorted(developer.tools()) == sorted(READS + WRITES))
    eventually(lambda: side.call("doctor")["visible_tools"] == 9)
    assert side.run("db.delete", table="items", key=123)["affected_rows"] == 1
    assert developer.call("cache.delete", key=key)["deleted"] == 1
    print(
        "HTTP and Sidecar write access, guest denial, production read-only and restoration passed"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mysqld", type=Path)
    parser.add_argument("--redis", default=shutil.which("redis-server"))
    args = parser.parse_args()
    if not args.redis:
        parser.error("redis-server is required")
    with (
        tempfile.TemporaryDirectory(prefix="gfdb-", dir="/tmp") as temp,
        contextlib.ExitStack() as stack,
    ):
        root = Path(temp)
        env = initialize(stack, root, args.mysqld.resolve(), Path(args.redis).resolve())
        subprocess.run(
            [sys.executable, ROOT / "tests/live.py"],
            check=True,
            timeout=45,
            env=os.environ | env | {"GATEFINCH_DISPOSABLE": "1"},
        )
        exercise(stack, root, env)


if __name__ == "__main__":
    main()
