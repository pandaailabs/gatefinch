"""Synthetic MCP service used for local demos. No credentials or real data."""

import argparse
import json
import os
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def tool(name, description, required=True):
    schema = {"type": "object", "properties": {}, "additionalProperties": False}
    if required:
        schema.update(properties={"id": {"type": "string"}}, required=["id"])
    return {"name": name, "description": description, "inputSchema": schema}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=None, sid=None):
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        if sid:
            self.send_header("Mcp-Session-Id", sid)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_DELETE(self):
        self.server.sessions.discard(self.headers.get("Mcp-Session-Id"))
        self.reply(204)

    def do_GET(self):
        if self.path == "/ready":
            ready = self.server.discovered_session in self.server.sessions
            return self.reply(204 if ready else 503)
        self.reply(405)

    def do_POST(self):
        if self.path != "/mcp":
            return self.reply(404)
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 65536:
                return self.reply(413)
            request = json.loads(self.rfile.read(length))
            method = request["method"]
            params = request.get("params") or {}
        except (ValueError, TypeError, KeyError):
            return self.reply(400)
        sid = self.headers.get("Mcp-Session-Id")
        kind = self.server.kind
        if method == "initialize":
            sid = secrets.token_hex(20)
            self.server.sessions.add(sid)
            result = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": kind, "version": "0.0.1"},
            }
        elif sid not in self.server.sessions:
            return self.reply(404)
        elif "id" not in request:
            return self.reply(202)
        elif method == "tools/list":
            descriptions = {
                "issues": "Get issue details and the related build ID.",
                "builds": "Get build result and failed step.",
                "extra": "Lookup an extra demo record.",
            }
            tools = [tool("get", descriptions[kind])]
            if self.server.probes:
                tools += [tool("slow_write", "Synthetic delayed response.", False)]
                tools += [
                    tool(f"item{i:03}", f"Synthetic item {i}", False) for i in range(60)
                ]
            result = {"tools": tools}
            self.server.discovered_session = sid
        elif method == "tools/call":
            name = params["name"]
            args = params.get("arguments") or {}
            if self.server.events:
                with self.server.events.open("a") as file:
                    file.write(json.dumps([kind, name]) + "\n")
            failed = False
            if name == "slow_write" and self.server.probes:
                # The event above is the synthetic write. Delay its acknowledgement.
                time.sleep(1.2)
                body = {"stored": True}
            elif (
                self.server.probes
                and name == "get"
                and args.get("id") in ["limited", "unknown-error"]
            ):
                body, failed = (
                    {
                        "error_type": "rate_limited"
                        if args["id"] == "limited"
                        else "unrecognized",
                        "message": "private-marker",
                    },
                    True,
                )
            elif self.server.probes and name == "get" and args.get("id") == "forbidden":
                body, failed = {"error": {"code": "permission_denied"}}, True
            elif self.server.probes and name == "get" and args.get("id") == "text-only":
                result = {
                    "isError": True,
                    "content": [
                        {"type": "text", "text": "rate_limited private-marker"}
                    ],
                }
                return self.reply(
                    200, {"jsonrpc": "2.0", "id": request["id"], "result": result}, sid
                )
            elif name != "get" or not isinstance(args, dict) or set(args) != {"id"}:
                body, failed = {"error_type": "invalid_arguments"}, True
            elif kind == "issues" and args["id"] == "OPS-42":
                body = {
                    "id": "OPS-42",
                    "build": "B-17",
                    "title": "Investigate a failed build",
                }
            elif kind == "builds" and args["id"] == "B-17":
                body = {
                    "id": "B-17",
                    "status": "failed",
                    "step": "unit-tests",
                    "summary": "test_cart_total expected 42, got 41",
                }
            elif kind == "extra":
                body = {"id": "extra"}
            else:
                body, failed = {"error_type": "not_found"}, True
            result = {
                "isError": failed,
                "structuredContent": body,
                "content": [{"type": "text", "text": json.dumps(body)}],
            }
        else:
            return self.reply(400)
        self.reply(200, {"jsonrpc": "2.0", "id": request["id"], "result": result}, sid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["issues", "builds", "extra"])
    parser.add_argument(
        "--port", type=int, default=os.getenv("GATEFINCH_DEMO_PORT", "0")
    )
    parser.add_argument("--probes", action="store_true")
    parser.add_argument("--events", type=Path)
    options = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", options.port), Handler) as server:
        server.kind = options.kind
        server.discovered_session = None
        server.sessions = set()
        server.events = options.events
        server.probes = options.probes
        print(server.server_port, flush=True)
        server.serve_forever()
