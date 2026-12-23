"""Fresh bilingual cases for a three-way run with the unchanged 200 tools."""

THREE_WAY = [
    ("exact", "通过 hosts.links 查 NODE-172 的关联。", "hosts.links", "NODE-172"),
    ("exact", "Run traces.labels for SPAN-610.", "traces.labels", "SPAN-610"),
    ("exact", "用 tests.notes 查 QA-218 的备注。", "tests.notes", "QA-218"),
    ("exact", "Use projects.events to inspect PR-176.", "projects.events", "PR-176"),
    (
        "natural",
        "发布 DEP-461 这段时间有没有出现过报错？我要看具体的错误记录。",
        "deployments.errors",
        "DEP-461",
    ),
    ("natural", "Who looks after the cluster K8-263?", "clusters.owner", "K8-263"),
    (
        "natural",
        "我在排查服务 SVC-359 的性能，帮我拉一下它最近采集到的运行指标。",
        "services.metrics",
        "SVC-359",
    ),
    (
        "natural",
        "Which other resources are linked to support ticket HELP-662?",
        "tickets.links",
        "HELP-662",
    ),
    (
        "natural",
        "想了解构建 CI-418 之前发生过哪些变化，麻烦查一下完整的历史记录。",
        "builds.history",
        "CI-418",
    ),
    (
        "natural",
        "What comments were left on repository SRC-163?",
        "repositories.notes",
        "SRC-163",
    ),
    ("same_name", "事故 INC-881 现在处理到什么状态了？", "incidents.status", "INC-881"),
    (
        "same_name",
        "Check the current state of pipeline PIPE-755.",
        "pipelines.status",
        "PIPE-755",
    ),
    ("same_name", "查下软件包 LIB-326 现在由谁负责维护。", "packages.owner", "LIB-326"),
    ("same_name", "Who is responsible for task TD-802?", "tasks.owner", "TD-802"),
    ("same_name", "看下容器 CT-668 的详细信息。", "containers.get", "CT-668"),
    (
        "multi",
        "Find the linked incident in alert AL-392 details, then get its labels.",
        "alerts.get incidents.labels",
        "AL-392",
    ),
    (
        "multi",
        "先去查工单 OPS-695 的详细信息，拿到里面的构建编号后，再看这次构建的活动事件。",
        "issues.get builds.events",
        "OPS-695",
    ),
    (
        "multi",
        "Read release VER-240 details. Which metrics were measured on the linked deployment?",
        "releases.get deployments.metrics",
        "VER-240",
    ),
    (
        "multi",
        "从变更 CH-539 的详情里找到对应的仓库，再看那个仓库最近出现的错误。",
        "changes.get repositories.errors",
        "CH-539",
    ),
    (
        "multi",
        "Get scheduled job JOB-325 details, then report the labels of its associated host.",
        "jobs.get hosts.labels",
        "JOB-325",
    ),
]
