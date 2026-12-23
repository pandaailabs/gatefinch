"""Collect numeric response counts from one Codex process on private loopback."""

import contextlib
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


def number(attribute):
    value = attribute.value
    if value.HasField("int_value"):
        return value.int_value
    if value.HasField("string_value") and value.string_value.isdecimal():
        return int(value.string_value)
    return None


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import (
            ExportLogsServiceRequest,
        )

        size = int(self.headers.get("Content-Length", "0"))
        if self.path != self.server.path or not 0 < size <= 8 * 1024 * 1024:
            self.send_error(400)
            return
        batch = ExportLogsServiceRequest.FromString(self.rfile.read(size))
        for resource in batch.resource_logs:
            for scope in resource.scope_logs:
                for log in scope.log_records:
                    fields = {
                        a.key: number(a)
                        for a in log.attributes
                        if a.key in {"input_token_count", "output_token_count"}
                    }
                    counts = [
                        fields.get(k)
                        for k in ("input_token_count", "output_token_count")
                    ]
                    if all(type(v) is int and v >= 0 for v in counts):
                        self.server.samples.append((log.time_unix_nano, counts))
        self.send_response(200)
        self.send_header("Content-Type", "application/x-protobuf")
        self.send_header("Content-Length", "0")
        self.end_headers()


class Meter(HTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Receiver)
        self.samples = []
        self.path = "/" + secrets.token_hex(12) + "/v1/logs"

    def handle_error(self, request, client_address):
        # Do not print event payloads, headers or connection metadata.
        self.samples.append((0, [-1, -1]))

    def exporter(self):
        url = f"http://127.0.0.1:{self.server_port}{self.path}"
        return (
            "otel.exporter={otlp-http={endpoint="
            + json.dumps(url)
            + ',protocol="binary"}}'
        )

    def counts(self):
        return [pair for _, pair in sorted(self.samples, key=lambda sample: sample[0])]


@contextlib.contextmanager
def measure():
    with Meter() as server:
        worker = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def rounds(samples, usage):
    """Require CLI reconciliation. Only a leading 2/0 warm-up may be excluded."""
    if not usage or not samples:
        return None
    if any(
        len(pair) != 2 or any(type(v) is not int or v < 0 for v in pair)
        for pair in samples
    ):
        return None
    totals = [usage["input_tokens"], usage["output_tokens"]]
    if [sum(x) for x in zip(*samples, strict=True)] == totals:
        return samples
    if (
        samples[0] == [2, 0]
        and len(samples) > 1
        and [sum(x) for x in zip(*samples[1:], strict=True)] == totals
    ):
        return samples[1:]
    return None
