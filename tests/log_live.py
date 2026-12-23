"""Launch disposable loopback log servers from local binaries, seed synthetic events."""

import argparse
import contextlib
import datetime
import json
import os
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from http_demo import Client, start
from sidecar import Sidecar, eventually, stop


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def request(url, body=None, method=None):
    req = urllib.request.Request(
        url,
        None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        req, timeout=20
    ) as r:
        return r.read()


def launch(stack, root, binary, provider):
    http = port()
    base = f"http://127.0.0.1:{http}"
    env = os.environ.copy()
    if provider == "loki":
        cfg = root / "loki.yaml"
        cfg.write_text(
            json.dumps(
                {
                    "auth_enabled": False,
                    "analytics": {"reporting_enabled": False},
                    "ingester": {
                        "wal": {"enabled": False},
                        "lifecycler": {"min_ready_duration": "1s"},
                    },
                    "server": {
                        "http_listen_address": "127.0.0.1",
                        "http_listen_port": http,
                        "grpc_listen_address": "127.0.0.1",
                        "grpc_listen_port": port(),
                    },
                    "common": {
                        "path_prefix": str(root),
                        "instance_addr": "127.0.0.1",
                        "replication_factor": 1,
                        "ring": {"kvstore": {"store": "inmemory"}},
                        "storage": {
                            "filesystem": {
                                "chunks_directory": str(root / "chunks"),
                                "rules_directory": str(root / "rules"),
                            }
                        },
                    },
                    "schema_config": {
                        "configs": [
                            {
                                "from": "2024-01-01",
                                "store": "tsdb",
                                "object_store": "filesystem",
                                "schema": "v13",
                                "index": {"prefix": "index_", "period": "24h"},
                            }
                        ]
                    },
                }
            )
        )
        args = [binary, f"-config.file={cfg}"]
        probe = base + "/ready"
    else:
        args = [
            binary,
            "-Ediscovery.type=single-node",
            "-Enetwork.host=127.0.0.1",
            f"-Ehttp.port={http}",
            f"-Etransport.port={port()}",
            "-Ecluster.routing.allocation.disk.watermark.low=1gb",
            "-Ecluster.routing.allocation.disk.watermark.high=750mb",
            "-Ecluster.routing.allocation.disk.watermark.flood_stage=500mb",
            f"-Epath.data={root}/data",
            f"-Epath.logs={root}/logs",
        ]
        if provider == "elasticsearch":
            env["ES_JAVA_OPTS"] = "-Xms384m -Xmx384m"
            args += [
                "-Expack.security.enabled=false",
                "-Expack.ml.enabled=false",
                "-Eingest.geoip.downloader.enabled=false",
            ]
        else:
            env["OPENSEARCH_JAVA_OPTS"] = "-Xms384m -Xmx384m"
            if (binary.parent.parent / "plugins" / "opensearch-security").exists():
                args += ["-Eplugins.security.disabled=true"]
        probe = base + "/"
    output = stack.enter_context((root / "server.log").open("w"))
    proc = subprocess.Popen(
        args, cwd=root, stdout=output, stderr=subprocess.STDOUT, env=env
    )

    def cleanup():
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    stack.callback(cleanup)

    def ready():
        if proc.poll() is not None:
            raise RuntimeError((root / "server.log").read_text()[-1400:])
        try:
            request(probe)
            return True
        except OSError:
            return False

    eventually(ready, 90)
    return base


def seed(base, provider):
    ms = int(time.time() * 1000) - 5000
    rows = [
        {"level": level, "trace_id": "test-trace", "message": msg}
        for level, msg in [
            ("INFO", "checkout ready"),
            ("ERROR", "checkout fault"),
            ("WARN", "password=synthetic"),
        ]
    ]
    if provider == "loki":
        request(
            base + "/loki/api/v1/push",
            {
                "streams": [
                    {
                        "stream": {"service_name": "checkout"},
                        "values": [
                            [str((ms + i) * 1000000), json.dumps(row)]
                            for i, row in enumerate(rows)
                        ],
                    }
                ]
            },
        )
    else:
        fields = {"@timestamp": {"type": "date"}, "message": {"type": "text"}}
        for name in ["service.name", "trace.id", "log.level"]:
            fields[name] = {"type": "keyword"}
        request(
            base + "/test-logs",
            {"settings": {"number_of_replicas": 0}, "mappings": {"properties": fields}},
            "PUT",
        )
        for i, row in enumerate(rows):
            when = datetime.datetime.fromtimestamp(
                (ms + i) / 1000, datetime.UTC
            ).isoformat(timespec="milliseconds")
            request(
                base + "/test-logs/_doc?refresh=true",
                {
                    "@timestamp": when,
                    "service": {"name": "checkout"},
                    "log": {"level": row["level"]},
                    "trace": {"id": row["trace_id"]},
                    "message": row["message"],
                },
            )


def config(backend):
    return {
        "version": 1,
        "sources": {"logs": {"backend": backend}},
        "roles": {
            "dev": {
                "members": [{"issuer": "demo", "subject": "developer"}],
                "allow": ["logs.query", "logs.services"],
            },
            "guest": {"members": [{"issuer": "demo", "subject": "guest"}], "allow": []},
        },
    }


def run(binary, provider):
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        root = Path(tmp)
        base = launch(stack, root, binary.resolve(), provider)
        try:
            seed(base, provider)
        except urllib.error.HTTPError as error:
            print(error.read()[:400])
            print((root / "server.log").read_text()[-1200:])
            raise
        options = {
            "kind": "log_search",
            "provider": provider,
            "url": base,
            "services": ["checkout"],
        }
        if provider != "loki":
            options["index"] = "test-*"
        path = root / "config.yaml"
        directory = root / "demo"
        path.write_text(json.dumps(config(options)))
        gateway = start(path, directory)
        stack.callback(stop, gateway)
        dev = Client(directory, "developer").initialize()
        assert dev.call("logs.services") == {"services": ["checkout"]}
        result = dev.call("logs.query", service="checkout", limit=2)
        assert result.get("count") == 2 and result["truncated"], result
        assert result["events"][0]["message"] == "[redacted]"
        side = Sidecar(stack, directory)
        (directory / "account").write_text("developer")
        side.call("open_login")
        result = side.run(
            "logs.query",
            service="checkout",
            level="ERROR",
            trace_id="test-trace",
            phrase="fault",
        )
        assert (
            result.get("count") == 1
            and result["events"][0]["message"] == "checkout fault"
        ), result
        print(
            provider,
            "live synthetic log query passed over direct HTTP and stdio Sidecar",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=["loki", "elasticsearch", "opensearch"])
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    run(args.binary, args.provider)
