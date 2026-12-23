"""Isolated, deterministic 20-service MCP corpus. Neither credentials nor real work items."""

import hashlib
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from http_demo import Client, start
from sidecar import Sidecar, stop

DOMAINS = dict(
    zip(
        [
            "issues",
            "builds",
            "releases",
            "deployments",
            "services",
            "alerts",
            "incidents",
            "traces",
            "jobs",
            "projects",
            "repositories",
            "tests",
            "pipelines",
            "packages",
            "clusters",
            "hosts",
            "containers",
            "tickets",
            "tasks",
            "changes",
        ],
        [
            "工单",
            "构建",
            "版本",
            "发布",
            "服务",
            "告警",
            "事故",
            "链路",
            "任务调度",
            "项目",
            "仓库",
            "测试",
            "流水线",
            "软件包",
            "集群",
            "主机",
            "容器",
            "客服单",
            "待办",
            "变更",
        ],
        strict=True,
    )
)
OPS = dict(
    zip(
        [
            "get",
            "status",
            "owner",
            "history",
            "errors",
            "metrics",
            "events",
            "labels",
            "notes",
            "links",
        ],
        [
            "详情",
            "状态",
            "负责人",
            "历史",
            "错误",
            "指标",
            "事件",
            "标签",
            "备注",
            "关联",
        ],
        strict=True,
    )
)
LINKS = {
    "issues": "builds",
    "releases": "deployments",
    "alerts": "incidents",
    "jobs": "hosts",
    "changes": "repositories",
}


def record(name, key):
    source, op = name.split(".")
    code = hashlib.sha256(f"{name}:{key}".encode()).hexdigest()[:8].upper()
    row = {"id": key, "value": code}
    if op == "get" and source in LINKS:
        row["related"] = {"source": LINKS[source], "id": f"REF-{code[:5]}"}
    return row


def catalog(source):
    return [
        {
            "name": op,
            "description": f"Read {source} {op} by id. {DOMAINS[source]}{zh}。"
            + (" Includes related resource IDs." if op == "get" else ""),
            "inputSchema": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
                "additionalProperties": False,
            },
        }
        for op, zh in OPS.items()
    ]


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_error(405)

    def do_DELETE(self):
        self.server.sessions.discard(self.headers.get("Mcp-Session-Id"))
        self.send_response(204)
        self.end_headers()

    def do_POST(self):
        source = self.path[1:]
        if source not in DOMAINS:
            return self.send_error(404)
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        method = req["method"]
        sid = self.headers.get("Mcp-Session-Id")
        if method == "initialize":
            sid = secrets.token_hex(20)
            self.server.sessions.add(sid)
            result = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": source, "version": "1"},
            }
        elif sid not in self.server.sessions:
            return self.send_error(404)
        elif "id" not in req:
            self.send_response(202)
            self.end_headers()
            return
        elif method == "tools/list":
            result = {"tools": catalog(source)}
        elif method == "tools/call":
            params = req["params"]
            args = params.get("arguments", {})
            op = params["name"]
            ok = op in OPS and set(args) == {"id"} and isinstance(args["id"], str)
            row = (
                record(source + "." + op, args["id"])
                if ok
                else {"error_type": "invalid_arguments"}
            )
            result = {
                "isError": not ok,
                "structuredContent": row,
                "content": [{"type": "text", "text": json.dumps(row)}],
            }
        else:
            return self.send_error(400)
        data = json.dumps(
            {"jsonrpc": "2.0", "id": req["id"], "result": result}
        ).encode()
        self.send_response(200)
        self.send_header("Mcp-Session-Id", sid)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def directory(client):
    tools = []
    cursor = None
    while True:
        page = client.send("tools/list", {"cursor": cursor} if cursor else {})
        tools.extend(page["tools"])
        cursor = page.get("nextCursor")
        if not cursor:
            return tools


def setup(
    root,
    stack,
    sidecar=None,
    *,
    action_aliases=None,
    gateway_binary=None,
):
    server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Fixture))
    server.sessions = set()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    stack.callback(server.shutdown)
    config = root / "work.json"
    sources = {
        name: {
            "backend": {
                "kind": "mcp",
                "url": f"http://127.0.0.1:{server.server_port}/{name}",
                "tools": list(OPS),
            }
        }
        for name in DOMAINS
    }
    if action_aliases is not None:
        for spec in sources.values():
            spec["aliases"] = action_aliases
    allowed = [s + "." + op for s in DOMAINS for op in OPS]
    config.write_text(
        json.dumps(
            {
                "version": 1,
                "sources": sources,
                "roles": {
                    "staff": {
                        "members": [{"issuer": "demo", "subject": "developer"}],
                        "allow": allowed,
                    }
                },
            }
        )
    )
    profile = root / "profile"
    gateway = start(config, profile, binary=gateway_binary)
    stack.callback(stop, gateway)
    threading.Thread(target=lambda: gateway.stderr.read(), daemon=True).start()
    direct = Client(profile, "developer").initialize()
    tools = []
    for _ in range(60):
        try:
            tools = directory(direct)
        except RuntimeError as error:
            # Discovery can advance the catalog version between pages at startup.
            if str(error) != "restart directory listing":
                raise
            time.sleep(0.2)
            continue
        if len(tools) == 200:
            break
        time.sleep(0.2)
    assert len(tools) == 200 and sorted(t["name"] for t in tools) == sorted(allowed)
    (profile / "account").write_text("developer")
    side = Sidecar(stack, profile, binary=sidecar)
    assert side.call("open_login")["subject"] == "developer"
    assert side.call("doctor")["visible_tools"] == 200
    return {
        "direct": (direct.call, tools),
        "sidecar": (side.call, side.request("tools/list")["tools"]),
    }
