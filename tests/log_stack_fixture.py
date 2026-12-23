"""Real loopback log stores and a request counter for the three-source test."""

import contextlib
import http.client
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from http_demo import ROOT
from log_live import launch, request, seed

PROVIDERS = {"journal": "loki", "index": "elasticsearch", "archive": "opensearch"}
LONG_MESSAGE = '字段"\\' * 160


class Meter(BaseHTTPRequestHandler):
    """Pass queries to one fixed loopback backend. Count even unexpected requests."""

    def log_message(self, *_):
        pass

    def forward(self):
        self.server.received += 1
        path = urlsplit(self.path)
        size = int(self.headers.get("Content-Length", "0"))
        if (
            (self.command, path.path) != self.server.allowed
            or path.netloc
            or not 0 <= size <= 16384
            or self.headers.get("Authorization")
        ):
            return self.send_error(400)
        with contextlib.closing(
            http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=4)
        ) as conn:
            try:
                body = self.rfile.read(size) if size else None
                conn.request(
                    self.command, self.path, body, {"Content-Type": "application/json"}
                )
                with conn.getresponse() as response:
                    data = response.read(1024 * 1024 + 1)
                    status = response.status
            except ConnectionRefusedError:
                self.server.refused += 1
                return self.send_error(502)
        if status == 200:
            self.server.responses += 1
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_GET = forward


def marker(base, provider, label):
    # A distinct trace and message prove which data source returned the result.
    ms = int(time.time() * 1000) - 1000
    msg = "checkout signal " + label
    if provider == "loki":
        row = {"level": "ERROR", "trace_id": label, "message": msg}
        stream = {
            "stream": {"service_name": "checkout"},
            "values": [[str(ms * 1000000), json.dumps(row)]],
        }
        request(base + "/loki/api/v1/push", {"streams": [stream]})
    else:
        request(
            base + "/test-logs/_doc?refresh=true",
            {
                "@timestamp": ms,
                "service": {"name": "checkout"},
                "log": {"level": "ERROR"},
                "trace": {"id": label},
                "message": msg,
            },
        )


def long_messages(base, provider):
    """Older than all three short examples so the two newest records stay fixed."""
    ms = int(time.time() * 1000) - 60_000
    row = {"level": "INFO", "trace_id": "wide", "message": LONG_MESSAGE}
    if provider == "loki":
        stream = {
            "stream": {"service_name": "checkout"},
            "values": [
                [str((ms + i) * 1_000_000), json.dumps(row, ensure_ascii=False)]
                for i in range(12)
            ],
        }
        request(base + "/loki/api/v1/push", {"streams": [stream]})
        return
    lines = []
    for i in range(12):
        lines.extend(
            [
                {"index": {}},
                {
                    "@timestamp": ms + i,
                    "service": {"name": "checkout"},
                    "log": {"level": "INFO"},
                    "trace": {"id": "wide"},
                    "message": LONG_MESSAGE,
                },
            ]
        )
    ndjson = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
    with contextlib.closing(
        http.client.HTTPConnection("127.0.0.1", urlsplit(base).port, timeout=15)
    ) as conn:
        conn.request(
            "POST",
            "/test-logs/_bulk?refresh=true",
            ndjson.encode(),
            {"Content-Type": "application/x-ndjson"},
        )
        with conn.getresponse() as response:
            assert response.status == 200 and json.load(response)["errors"] is False


class Store:
    def __init__(self, stack, root, binary, source, label):
        import yaml

        provider = PROVIDERS[source]
        directory = root / label
        directory.mkdir()
        self.service = stack.enter_context(contextlib.ExitStack())
        self.base = launch(self.service, directory, binary.resolve(), provider)
        self.label = label
        if provider == "loki":
            info = json.loads(request(self.base + "/loki/api/v1/status/buildinfo"))
            self.version = info["version"]
            route = ("GET", "/loki/api/v1/query_range")
            example = "logs.yaml"
        else:
            info = json.loads(request(self.base))
            self.version = info["version"]["number"]
            route = ("POST", "/test-logs/_search")
            example = "indexed-logs.yaml"
        # Append to Loki in time order. Indexed engines need explicit mappings
        # before the first bulk upload, otherwise they infer text fields.
        if provider == "loki":
            long_messages(self.base, provider)
            seed(self.base, provider)
        else:
            seed(self.base, provider)
            long_messages(self.base, provider)
        marker(self.base, provider, label)
        meter = self.meter = stack.enter_context(
            ThreadingHTTPServer(("127.0.0.1", 0), Meter)
        )
        meter.allowed, meter.port = route, urlsplit(self.base).port
        meter.received = meter.responses = meter.refused = 0
        threading.Thread(target=meter.serve_forever, daemon=True).start()
        stack.callback(meter.shutdown)
        path = ROOT / "examples" / example
        self.config = yaml.safe_load(path.read_text())["sources"]["logs"]
        backend = self.config["backend"]
        backend.pop("authorization_env")
        backend.pop("tenant", None)
        backend.update(
            url=f"http://127.0.0.1:{meter.server_port}",
            provider=provider,
            services=["checkout"],
        )
        if provider != "loki":
            backend["index"] = "test-logs"
        if provider == "opensearch":
            for action, aliases in self.config["aliases"].items():
                self.config["aliases"][action] = [
                    a.replace("Elasticsearch", "OpenSearch") for a in aliases
                ]

    def counts(self):
        m = self.meter
        assert m.received == m.responses + m.refused
        return {
            "requests": m.received,
            "ok": m.responses,
            "connection_refused": m.refused,
        }
