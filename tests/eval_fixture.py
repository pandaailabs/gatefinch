"""Isolated, deterministic 20-service MCP corpus. Neither credentials nor real work items."""

import hashlib
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fresh_cases import FRESH
from http_demo import Client, start
from sidecar import Sidecar, stop
from three_way_cases import THREE_WAY
from vocabulary_cases import VOCABULARY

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
# Prompts, expected tool sequence and expected arguments are fixed before inference.
TASKS = [
    ("exact", "Run issues.get on OPS-42.", "issues.get", "OPS-42"),
    ("exact", "调用 builds.status 查询 B-17。", "builds.status", "B-17"),
    ("exact", "Look up APP-5 with services.history.", "services.history", "APP-5"),
    ("exact", "使用 releases.notes 查询 V-13。", "releases.notes", "V-13"),
    ("natural", "Who maintains repository SRC-8?", "repositories.owner", "SRC-8"),
    ("natural", "查一下集群 CL-13 的指标。", "clusters.metrics", "CL-13"),
    ("natural", "Find recent errors for host H-9.", "hosts.errors", "H-9"),
    ("natural", "查流水线 P-42 的历史记录。", "pipelines.history", "P-42"),
    (
        "natural",
        "Which labels were assigned to package PKG-7?",
        "packages.labels",
        "PKG-7",
    ),
    ("natural", "查一下容器 C-2 的事件。", "containers.events", "C-2"),
    ("same_name", "Get details for alert AL-11.", "alerts.get", "AL-11"),
    ("same_name", "请查事故 INC-8 的详情。", "incidents.get", "INC-8"),
    ("same_name", "Identify the owner of project PR-10.", "projects.owner", "PR-10"),
    ("same_name", "客服单 T-13 的负责人是谁？", "tickets.owner", "T-13"),
    (
        "same_name",
        "What is the current status of deployment D-8?",
        "deployments.status",
        "D-8",
    ),
    (
        "multi",
        "先查工单 OPS-9 的详情，再用返回的构建编号查构建错误。",
        "issues.get builds.errors",
        "OPS-9",
    ),
    (
        "multi",
        "Get release V-7 details, then get the status of its linked deployment.",
        "releases.get deployments.status",
        "V-7",
    ),
    (
        "multi",
        "从告警 AL-4 详情中找到关联事故，再查询该事故的负责人。",
        "alerts.get incidents.owner",
        "AL-4",
    ),
    (
        "multi",
        "Get details for job J-7, then look up events for its linked host.",
        "jobs.get hosts.events",
        "J-7",
    ),
    (
        "multi",
        "先读变更 CH-17 的详情，再查关联仓库的标签。",
        "changes.get repositories.labels",
        "CH-17",
    ),
]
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
    resources=None,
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
    if resources and (action_aliases is None or resources.keys() - sources.keys()):
        raise ValueError("expected known sources and an action vocabulary")
    if action_aliases is not None:
        for source, spec in sources.items():
            extra = [resources[source]] if resources and source in resources else []
            spec["aliases"] = {
                op: terms + extra for op, terms in action_aliases.items()
            }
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


# Fixed after the baseline experiment. No changes to the catalog, model or aliases.
HOLDOUT = [
    ("exact", "用 tasks.links 查看 TD-89 的关联。", "tasks.links", "TD-89"),
    ("exact", "Please use tests.metrics for QA-224.", "tests.metrics", "QA-224"),
    ("exact", "对 TRACE-24 执行 traces.events。", "traces.events", "TRACE-24"),
    ("exact", "Read tags using jobs.labels on JOB-56.", "jobs.labels", "JOB-56"),
    (
        "natural",
        "Which errors did pipeline FLOW-11 record?",
        "pipelines.errors",
        "FLOW-11",
    ),
    ("natural", "帮我查一下变更 MOD-5 的备注。", "changes.notes", "MOD-5"),
    ("natural", "Show the history of ticket HELP-38.", "tickets.history", "HELP-38"),
    ("natural", "想看一下发布 ROLL-9 的指标。", "deployments.metrics", "ROLL-9"),
    (
        "natural",
        "Which events were logged for incident INC-72?",
        "incidents.events",
        "INC-72",
    ),
    ("natural", "软件包 LIB-64 和哪些对象有关联？", "packages.links", "LIB-64"),
    ("same_name", "Who owns build CI-33?", "builds.owner", "CI-33"),
    ("same_name", "查一下流水线 PIPE-21 的负责人。", "pipelines.owner", "PIPE-21"),
    (
        "same_name",
        "Find the current status of cluster EDGE-36.",
        "clusters.status",
        "EDGE-36",
    ),
    ("same_name", "待办 TODO-62 现在是什么状态？", "tasks.status", "TODO-62"),
    ("same_name", "Look up details of trace TR-60.", "traces.get", "TR-60"),
    (
        "multi",
        "Read issue OPS-31 details, then report the owner of the related build.",
        "issues.get builds.owner",
        "OPS-31",
    ),
    (
        "multi",
        "查版本 VER-52 的详情，再查询关联发布的错误。",
        "releases.get deployments.errors",
        "VER-52",
    ),
    (
        "multi",
        "Read alert WARN-29 details, then get the notes for its linked incident.",
        "alerts.get incidents.notes",
        "WARN-29",
    ),
    (
        "multi",
        "查看任务调度 JOB-84 的详情，再获取关联主机的指标。",
        "jobs.get hosts.metrics",
        "JOB-84",
    ),
    (
        "multi",
        "Use the details of change MOD-76 to find the history of the associated repository.",
        "changes.get repositories.history",
        "MOD-76",
    ),
]

# Frozen before the next paired run. No changes to permissions, aliases or links.
TRANSFER = [
    ("exact", "Read DB-64 using clusters.events.", "clusters.events", "DB-64"),
    ("exact", "请使用 hosts.notes 查询 WEB-41。", "hosts.notes", "WEB-41"),
    ("exact", "Call projects.labels on PROJ-88.", "projects.labels", "PROJ-88"),
    ("exact", "请通过 packages.status 查一下 LIB-21。", "packages.status", "LIB-21"),
    ("natural", "Who is responsible for container CT-82?", "containers.owner", "CT-82"),
    ("natural", "任务调度 JOB-27 最近报了哪些错误？", "jobs.errors", "JOB-27"),
    ("natural", "What tags does release VER-25 have?", "releases.labels", "VER-25"),
    ("natural", "软件包 LIB-44 目前的指标如何？", "packages.metrics", "LIB-44"),
    (
        "natural",
        "Look up the activity recorded on issue OPS-79.",
        "issues.events",
        "OPS-79",
    ),
    ("natural", "我想看流水线 PIPE-38 的关联对象。", "pipelines.links", "PIPE-38"),
    ("same_name", "Tell me the status of test QA-24.", "tests.status", "QA-24"),
    ("same_name", "请查询事故 INC-96 的状态。", "incidents.status", "INC-96"),
    ("same_name", "Show details of repository SRC-83.", "repositories.get", "SRC-83"),
    ("same_name", "查看待办 TODO-35 的详情。", "tasks.get", "TODO-35"),
    ("same_name", "Who is the owner of ticket HELP-57?", "tickets.owner", "HELP-57"),
    (
        "multi",
        "从工单 OPS-51 详情里找到构建编号，查它的历史。",
        "issues.get builds.history",
        "OPS-51",
    ),
    (
        "multi",
        "Read release VER-40 details, then fetch the linked deployment's notes.",
        "releases.get deployments.notes",
        "VER-40",
    ),
    (
        "multi",
        "先读告警 AL-62 的详情，然后看关联事故的事件。",
        "alerts.get incidents.events",
        "AL-62",
    ),
    (
        "multi",
        "Use job JOB-49 details to look up errors on the linked host.",
        "jobs.get hosts.errors",
        "JOB-49",
    ),
    (
        "multi",
        "查变更 MOD-29 的详情，再查关联仓库的负责人。",
        "changes.get repositories.owner",
        "MOD-29",
    ),
]

# Frozen after the transfer diagnosis. Each source is the starting point once.
VALIDATION = [
    ("exact", "Use deployments.links to check DEP-67.", "deployments.links", "DEP-67"),
    ("exact", "请用 traces.notes 读取 TR-92。", "traces.notes", "TR-92"),
    ("exact", "Fetch CC-46 via containers.history.", "containers.history", "CC-46"),
    ("exact", "用 tickets.events 看下 HELP-59。", "tickets.events", "HELP-59"),
    ("natural", "Who maintains the service APP-84?", "services.owner", "APP-84"),
    ("natural", "想看测试 QA-52 的历史记录。", "tests.history", "QA-52"),
    ("natural", "Which tags were set on build B-28?", "builds.labels", "B-28"),
    ("natural", "查一下主机 WEB-73 的运行指标。", "hosts.metrics", "WEB-73"),
    ("natural", "Show recent failures for cluster CL-61.", "clusters.errors", "CL-61"),
    ("natural", "事故 INC-71 上有哪些备注？", "incidents.notes", "INC-71"),
    ("same_name", "Check the status of project PR-37.", "projects.status", "PR-37"),
    ("same_name", "查一下仓库 SRC-36 的状态。", "repositories.status", "SRC-36"),
    ("same_name", "Get details for package LIB-93.", "packages.get", "LIB-93"),
    ("same_name", "帮我看看流水线 FLOW-57 的详情。", "pipelines.get", "FLOW-57"),
    ("same_name", "Who is the owner of task TD-76?", "tasks.owner", "TD-76"),
    (
        "multi",
        "读变更 MOD-85 详情，然后看关联仓库的活动记录。",
        "changes.get repositories.events",
        "MOD-85",
    ),
    (
        "multi",
        "Look up issue OPS-62 details, then get metrics for its linked build.",
        "issues.get builds.metrics",
        "OPS-62",
    ),
    (
        "multi",
        "先看任务调度 JOB-67 的详情，再查关联主机的负责人。",
        "jobs.get hosts.owner",
        "JOB-67",
    ),
    (
        "multi",
        "Find the incident in alert WARN-23 details and check its status.",
        "alerts.get incidents.status",
        "WARN-23",
    ),
    (
        "multi",
        "先从版本 VER-78 的详情找到关联发布，再查看这次发布的历史。",
        "releases.get deployments.history",
        "VER-78",
    ),
]

# New after rc.6. One primary task for each source, same catalog and operator aliases.
NATIVE = [
    ("exact", "查询集群 CL-517，用 clusters.links。", "clusters.links", "CL-517"),
    ("exact", "Use packages.owner on PKG-312.", "packages.owner", "PKG-312"),
    ("exact", "用 services.labels 取 APP-244 的标签。", "services.labels", "APP-244"),
    ("exact", "Read FLOW-313 with pipelines.errors.", "pipelines.errors", "FLOW-313"),
    ("natural", "What comments are on ticket HELP-305?", "tickets.notes", "HELP-305"),
    ("natural", "查一下构建 B-520 最近的失败情况。", "builds.errors", "B-520"),
    (
        "natural",
        "Which tags are attached to project PR-207?",
        "projects.labels",
        "PR-207",
    ),
    ("natural", "看下发布 ROLL-203 的历史记录。", "deployments.history", "ROLL-203"),
    (
        "natural",
        "Who is responsible for repository SRC-909?",
        "repositories.owner",
        "SRC-909",
    ),
    ("natural", "主机 WEB-501 的指标怎么样？", "hosts.metrics", "WEB-501"),
    ("same_name", "Get the status of container CT-608.", "containers.status", "CT-608"),
    ("same_name", "请查链路 TR-129 的详情。", "traces.get", "TR-129"),
    ("same_name", "Read the details of incident INC-708.", "incidents.get", "INC-708"),
    ("same_name", "看下待办 TD-622 的状态。", "tasks.status", "TD-622"),
    ("same_name", "Who owns test QA-404?", "tests.owner", "QA-404"),
    (
        "multi",
        "从告警 WARN-721 的详情中找出关联事故，读一下那起事故的历史。",
        "alerts.get incidents.history",
        "WARN-721",
    ),
    (
        "multi",
        "Read change MOD-823 details and get the status of its linked repository.",
        "changes.get repositories.status",
        "MOD-823",
    ),
    (
        "multi",
        "先查版本 VER-419 的详情，再看关联发布的负责人是谁。",
        "releases.get deployments.owner",
        "VER-419",
    ),
    (
        "multi",
        "Get job JOB-284 details and fetch the notes on its associated host.",
        "jobs.get hosts.notes",
        "JOB-284",
    ),
    (
        "multi",
        "查一下工单 OPS-567 详情，再列出对应构建的标签。",
        "issues.get builds.labels",
        "OPS-567",
    ),
]

# Additional two-step tasks for the Sidecar version comparison.
LINKED = [
    (
        "multi",
        "Read issue OPS-891 details, then show the metrics for its linked build.",
        "issues.get builds.metrics",
        "OPS-891",
    ),
    (
        "multi",
        "查版本 VER-882 的详情，接着查关联发布的事件。",
        "releases.get deployments.events",
        "VER-882",
    ),
    (
        "multi",
        "Get alert AL-873 details and the notes for its associated incident.",
        "alerts.get incidents.notes",
        "AL-873",
    ),
    (
        "multi",
        "先查任务调度 JOB-864 的详情，再查询关联主机的状态。",
        "jobs.get hosts.status",
        "JOB-864",
    ),
    (
        "multi",
        "Read change CH-855 details and check the history of its associated repository.",
        "changes.get repositories.history",
        "CH-855",
    ),
]

SUITES = {
    "vocabulary": VOCABULARY,
    "fresh": FRESH,
    "three_way": THREE_WAY,
    "linked": LINKED,
    "baseline": TASKS,
    "holdout": HOLDOUT,
    "transfer": TRANSFER,
    "validation": VALIDATION,
    "native": NATIVE,
}
