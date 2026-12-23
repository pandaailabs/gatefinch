"""Gateway log search contract with a loopback HTTP fixture. No external services."""

import contextlib
import json
import secrets
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from http_demo import Client, start
from log_live import config
from sidecar import eventually, stop


def main():
    calls = []
    auth = secrets.token_urlsafe()

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            calls.append(
                (
                    url.path,
                    params,
                    self.headers.get("X-Scope-OrgID"),
                    self.headers.get("Authorization") == auth,
                )
            )
            query = params["query"][0]
            code = 200
            body = json.dumps(
                {"status": "success", "data": {"resultType": "streams", "result": []}}
            ).encode()
            for status in (302, 401, 403, 404, 429, 500, 504):
                if str(status) in query:
                    code = status
                    body = b"private upstream details"
            self.send_response(code)
            if code == 302:
                self.send_header("Location", "/forbidden")
            self.send_header(
                "Content-Length", str(2000000 if "huge" in query else len(body))
            )
            self.end_headers()
            self.wfile.write(body)

    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Fixture))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stack.callback(server.shutdown)
        root = Path(tmp)
        directory = root / "demo"
        path = root / "config.yaml"
        options = {
            "kind": "log_search",
            "provider": "loki",
            "url": f"http://127.0.0.1:{server.server_port}",
            "services": ["checkout"],
            "tenant": "test",
            "authorization_env": "DEMO_LOG_AUTH",
        }
        cfg = config(options)

        def write():
            new = path.with_suffix(".new")
            new.write_text(json.dumps(cfg))
            new.replace(path)

        write()
        gateway = start(path, directory, DEMO_LOG_AUTH=auth)
        stack.callback(stop, gateway)
        # Drain while the gateway runs. SIGTERM can otherwise interrupt the
        # async writer mid-record, or the subprocess can fill its stderr pipe.
        lines = []
        reader = threading.Thread(
            target=lines.extend, args=(gateway.stderr,), daemon=True
        )
        reader.start()
        dev = Client(directory, "developer").initialize()
        guest = Client(directory, "guest").initialize()
        assert not guest.tools()
        assert set(dev.tools()) == {"logs.services", "logs.query"}
        denied = guest.call("logs.query", service="checkout")
        assert denied["error_type"] == "denied"
        assert guest.call("unregistered.synthetic")["error_type"] == "denied"
        assert guest.call("logs.services")["error_type"] == "denied"
        for args in [
            {"service": "billing"},
            {"service": ".*"},
            {"query": "raw"},
            {"index": "*"},
            {"tenant": "other"},
            {"level": 'x"'},
            {"trace_id": "bad trace"},
            {"since_minutes": 1441},
            {"since_minutes": 0},
            {"limit": 51},
            {"limit": 0},
            {"phrase": "\n"},
            {"end_ms": -1},
            {"end_ms": 1},
        ]:
            assert (
                dev.call("logs.query", **({"service": "checkout"} | args))["error_type"]
                == "invalid_arguments"
            )
        assert calls == []
        for _ in range(2):
            assert (
                dev.call(
                    "logs.query",
                    service="checkout",
                    phrase='a" | logfmt',
                    end_ms=1700000000000,
                )["count"]
                == 0
            )
        assert len(calls) == 2
        route, params, tenant, ok = calls[0]
        assert route == "/loki/api/v1/query_range" and tenant == "test" and ok
        assert params["query"] == [
            '{service_name="checkout"} |= ' + json.dumps('a" | logfmt')
        ]
        assert params["limit"] == ["11"] and params["direction"] == ["backward"]
        assert params["start"] == [str((1700000000000 - 900000) * 1000000)]
        for phrase, expected in [
            ("302", "unavailable"),
            ("401", "denied"),
            ("403", "denied"),
            ("404", "not_found"),
            ("429", "rate_limited"),
            ("500", "unavailable"),
            ("504", "upstream_timeout"),
            ("huge", "output_limit"),
        ]:
            before = len(calls)
            reply = dev.call("logs.query", service="checkout", phrase=phrase)
            assert reply["error_type"] == expected and not reply["auto_retry"]
            assert (
                len(calls) == before + 1
                and "private" not in str(reply)
                and auth not in str(reply)
            )
        before = len(calls)
        options["services"] = ["billing"]
        write()
        eventually(lambda: dev.call("logs.services") == {"services": ["billing"]})
        assert (
            dev.call("logs.query", service="checkout")["error_type"]
            == "invalid_arguments"
        )
        cfg["roles"]["dev"]["allow"] = []
        write()
        eventually(lambda: not dev.tools())
        revoked = dev.call("logs.query", service="billing")
        assert revoked["error_type"] == "denied"
        assert len(calls) == before

        def final_record():
            return any(
                json.loads(line).get("event", {}).get("request_id")
                == revoked["request_id"]
                for line in reversed(lines[:])
                if line.startswith("{") and line.endswith("\n")
            )

        eventually(final_record)
        stop(gateway)
        reader.join(timeout=4)
        assert not reader.is_alive()
        audit = "".join(lines)
        records = [
            json.loads(line) for line in audit.splitlines() if line.startswith("{")
        ]
        event = next(
            x for x in records if x["event"]["request_id"] == denied["request_id"]
        )
        assert (event["tool"], event["issuer"], event["principal"]) == (
            "logs.query",
            "demo",
            "guest",
        )
        assert event["event"]["attempts"] == 0 and event["event"]["failure"] == "denied"
        assert "unregistered.synthetic" not in audit
        assert (
            auth not in audit
            and "logfmt" not in audit
            and "private upstream details" not in audit
        )
        print(
            "Log HTTP fixture passed. Rejected calls sent zero requests, reload and error mapping passed."
        )


if __name__ == "__main__":
    main()
