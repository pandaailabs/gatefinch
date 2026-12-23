"""Predeclared bilingual lookup tasks using the same 20 domains and five links."""

import hashlib
import json

# Same domain-independent additions as the pre-existing alias transfer study.
ADDITIONS = {"errors": ["故障", "报错"], "owner": ["维护人"]}
# Keep the two resource synonyms tested by the rc.14 replay separate from
# the ambiguous ticket alias and from the original action-only experiment.
RESOURCES = {"releases": "version", "packages": "pkg"}

VOCABULARY = [
    ("exact", "Check tasks.notes for TODO-3201.", "tasks.notes", "TODO-3201"),
    ("exact", "请用 traces.links 看 TRACE-3182。", "traces.links", "TRACE-3182"),
    ("exact", "Look up CI-3701 via builds.metrics.", "builds.metrics", "CI-3701"),
    ("exact", "用 services.labels 查 APP-3693。", "services.labels", "APP-3693"),
    (
        "natural",
        "What events did the team record on project PR-3035?",
        "projects.events",
        "PR-3035",
    ),
    (
        "natural",
        "最近容器 CNT-3388 跑起来不太正常，帮我看下它的报错。",
        "containers.errors",
        "CNT-3388",
    ),
    (
        "natural",
        "Find the labels attached to customer ticket HELP-3416.",
        "tickets.labels",
        "HELP-3416",
    ),
    (
        "natural",
        "流水线 PIPE-3492 平时由谁负责？想找一下维护人。",
        "pipelines.owner",
        "PIPE-3492",
    ),
    ("natural", "Show the history of test QA-3297.", "tests.history", "QA-3297"),
    (
        "natural",
        "能查一下软件包 PKG-3063 上留下的备注吗？",
        "packages.notes",
        "PKG-3063",
    ),
    (
        "same_name",
        "What is the current state of deployment DEP-3602?",
        "deployments.status",
        "DEP-3602",
    ),
    (
        "same_name",
        "我想知道仓库 SRC-3858 现在的状态。",
        "repositories.status",
        "SRC-3858",
    ),
    (
        "same_name",
        "Which person owns incident INC-3854?",
        "incidents.owner",
        "INC-3854",
    ),
    ("same_name", "集群 CL-3271 目前的维护人是谁？", "clusters.owner", "CL-3271"),
    ("same_name", "Fetch details about host VM-3772.", "hosts.get", "VM-3772"),
    (
        "multi",
        "先读版本 VER-3626 的详情，找到关联的发布，再查这次发布的故障记录。",
        "releases.get deployments.errors",
        "VER-3626",
    ),
    (
        "multi",
        "Read the details of job JOB-3501. Who maintains the host referenced there?",
        "jobs.get hosts.owner",
        "JOB-3501",
    ),
    (
        "multi",
        "从变更 CH-3740 的详情中找到仓库编号，然后列出这个仓库的事件。",
        "changes.get repositories.events",
        "CH-3740",
    ),
    (
        "multi",
        "Find the related incident in the details for alert AL-3253. What labels does that incident have?",
        "alerts.get incidents.labels",
        "AL-3253",
    ),
    (
        "multi",
        "查一下工单 OPS-3845 的详情，用里面的构建编号查构建历史。",
        "issues.get builds.history",
        "OPS-3845",
    ),
]


def aliases(base):
    return base | {op: base[op] + values for op, values in ADDITIONS.items()}


def fingerprint(base, resources=None):
    data = {"aliases": aliases(base), "cases": VOCABULARY}
    if resources:
        data["resources"] = resources
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def resources_for(inputs, base):
    digest = inputs.get("vocabulary")
    if digest == fingerprint(base):
        return None
    if digest == fingerprint(base, RESOURCES):
        return RESOURCES
    raise ValueError("different tasks or aliases")


def verify_aliases(tools, base, resources=None):
    expected = aliases(base)
    resources = resources or {}
    seen = set()
    for tool in tools:
        source, op = tool["name"].split(".", 1)
        seen.add(source)
        extra = [resources[source]] if source in resources else []
        observed = tool.get("_meta", {}).get("gatefinch/aliases")
        if op not in expected or observed != expected[op] + extra:
            raise ValueError("unexpected aliases in authorized catalog")
    if resources.keys() - seen:
        raise ValueError("missing resource source")
