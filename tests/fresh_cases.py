"""New 20-case paired Codex sample. No changes to permissions, aliases, or links."""

FRESH = [
    ("exact", "Use tickets.metrics on HELP-1536.", "tickets.metrics", "HELP-1536"),
    ("exact", "请用 clusters.notes 查 CL-1059。", "clusters.notes", "CL-1059"),
    ("exact", "Check TRACE-1435 with traces.history.", "traces.history", "TRACE-1435"),
    ("exact", "对项目 PR-1236 调用 projects.errors。", "projects.errors", "PR-1236"),
    (
        "natural",
        "Which resources are linked to package PKG-1104?",
        "packages.links",
        "PKG-1104",
    ),
    (
        "natural",
        "请帮我看看仓库 SRC-1288 上次出问题时留下的故障报错。",
        "repositories.errors",
        "SRC-1288",
    ),
    (
        "natural",
        "What events were recorded for the container CNT-1476?",
        "containers.events",
        "CNT-1476",
    ),
    ("natural", "主机 VM-1113 的日常维护人是谁？", "hosts.owner", "VM-1113"),
    (
        "natural",
        "Check the notes left by the team on pipeline PIPE-1812.",
        "pipelines.notes",
        "PIPE-1812",
    ),
    (
        "natural",
        "我在看事故 INC-1784，想知道它被打上了哪些标签。",
        "incidents.labels",
        "INC-1784",
    ),
    (
        "same_name",
        "Show me the current state of service APP-1181.",
        "services.status",
        "APP-1181",
    ),
    ("same_name", "想看看构建 CI-1832 现在处于什么状态。", "builds.status", "CI-1832"),
    (
        "same_name",
        "Get the details for deployment DEP-1903.",
        "deployments.get",
        "DEP-1903",
    ),
    ("same_name", "查询一下测试 QA-1386 的详细信息。", "tests.get", "QA-1386"),
    (
        "same_name",
        "Who is the current owner of task TODO-1503?",
        "tasks.owner",
        "TODO-1503",
    ),
    (
        "multi",
        "请查任务调度 JOB-1297 的详情，再找它关联的主机，看看这台主机的历史记录。",
        "jobs.get hosts.history",
        "JOB-1297",
    ),
    (
        "multi",
        "Find the deployment in the details of release VER-1284 and show its labels.",
        "releases.get deployments.labels",
        "VER-1284",
    ),
    (
        "multi",
        "从告警 AL-1077 的详情提取关联事故编号，再查这次事故的错误记录。",
        "alerts.get incidents.errors",
        "AL-1077",
    ),
    (
        "multi",
        "Use the details of change CH-1598 to find its repository, then fetch that repository's metrics.",
        "changes.get repositories.metrics",
        "CH-1598",
    ),
    (
        "multi",
        "查工单 OPS-1383 详情，用里面的构建号查构建上的备注。",
        "issues.get builds.notes",
        "OPS-1383",
    ),
]
