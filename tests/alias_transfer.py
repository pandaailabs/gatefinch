"""Exercise live alias changes on new keyword queries. No model inference."""

import argparse
import contextlib
import copy
import json
import tempfile
from pathlib import Path

from alias_reload import change
from codex_alias_replay import ADDITIONS
from codex_snapshot import digest
from eval_fixture import DOMAINS, record, setup
from replay_search import ALIASES

# One new action phrase per source. Include words that overlap other operations.
CASES = [
    ("issues", "最近报错", "errors"),
    ("builds", "本次故障原因", "errors"),
    ("releases", "报错信息", "errors"),
    ("deployments", "最新故障", "errors"),
    ("services", "当前维护人", "owner"),
    ("alerts", "值班维护人", "owner"),
    ("incidents", "一线维护人员", "owner"),
    ("traces", "主要维护者", "owner"),
    ("jobs", "执行记录", "history"),
    ("projects", "维护人变更历史", "history"),
    ("repositories", "故障标签", "labels"),
    ("tests", "本次运行状态", "status"),
    ("pipelines", "故障发生时间线", "history"),
    ("packages", "报错统计指标", "metrics"),
    ("clusters", "故障备注", "notes"),
    ("hosts", "维护人员备注", "notes"),
    ("containers", "近期事件", "events"),
    ("tickets", "附加标记", "labels"),
    ("tasks", "当前负责人", "owner"),
    ("changes", "相关链接", "links"),
]


def lookup(source, action):
    return {"resource": DOMAINS[source], "action": action}


def names(reply):
    if reply.get("error_type"):
        raise ValueError(reply["error_type"])
    return [row["name"] for row in reply["matches"]]


def measure(call):
    results = []
    for source, action, op in CASES:
        reply = call("search_capabilities", **lookup(source, action))
        hits = names(reply)
        target = f"{source}.{op}"
        results.append(
            {
                "target": target,
                "top5": hits,
                "partial": reply.get("partial", False),
                "rank": hits.index(target) + 1 if target in hits else 0,
            }
        )
    return results


def scores(rows):
    return {
        "first": sum(r["rank"] == 1 for r in rows),
        "top5": sum(bool(r["rank"]) for r in rows),
        "unique": sum(r["rank"] == 1 and len(r["top5"]) == 1 for r in rows),
        "empty": sum(not r["top5"] for r in rows),
    }


def exercise(root, stack, gateway, sidecar):
    if {s for s, _, _ in CASES} != set(DOMAINS) or len(CASES) != len(DOMAINS):
        raise ValueError("expected a distinct query for each source")
    routes = setup(root, stack, sidecar, action_aliases=ALIASES, gateway_binary=gateway)
    call = routes["sidecar"][0]
    direct = routes["direct"][0]
    cfg = root / "work.json"
    original = json.loads(cfg.read_text())
    expanded = copy.deepcopy(original)
    for source in expanded["sources"].values():
        for op, aliases in ADDITIONS.items():
            source["aliases"][op].extend(aliases)
    pair = [lookup(s, a) for s, a, _ in (CASES[0], CASES[4])]

    def paired():
        groups = call("search_capabilities", queries=pair)["results"]
        return [names(group) for group in groups]

    before = measure(call)
    elapsed = {
        "expand": change(
            cfg,
            expanded,
            gateway,
            lambda: paired() == [["issues.errors"], ["services.owner"]],
        )
    }
    after = measure(call)
    expected = ["issues.errors", "services.owner"]
    for tool in expected:
        key = "DEMO-751"
        assert call("search_capabilities", name=tool)["name"] == tool
        assert (
            call("run", name=tool, arguments={"id": key})
            == direct(tool, id=key)
            == record(tool, key)
        )
    denied = copy.deepcopy(expanded)
    for tool in expected:
        denied["roles"]["staff"]["allow"].remove(tool)
    elapsed["revoke"] = change(
        cfg,
        denied,
        gateway,
        lambda: all(not set(names) & set(expected) for names in paired()),
    )
    for tool in expected:
        assert call("search_capabilities", name=tool)["total"] == 0
        assert direct(tool, id="DEMO-752")["error_type"] == "denied"
        assert (
            call("run", name=tool, arguments={"id": "DEMO-752"})["error_type"]
            == "denied"
        )
    assert (
        call("search_capabilities", name="services.status")["name"] == "services.status"
    )
    elapsed["restore"] = change(
        cfg, original, gateway, lambda: call("doctor")["visible_tools"] == 200
    )
    assert measure(call) == before
    return {
        "mode": "scripted_keyword_probes_no_model",
        "queries": len(CASES),
        "aliases_added": ADDITIONS,
        "before": scores(before),
        "after": scores(after),
        "changes": [
            {"action": action, "before": left, "after": right}
            for (_, action, _), left, right in zip(CASES, before, after, strict=True)
            if left != right
        ],
        "seconds": elapsed,
        "revoked_on_both_routes": expected,
        "original_results_restored": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", type=Path, required=True)
    parser.add_argument("--sidecar", type=Path, required=True)
    args = parser.parse_args()
    paths = dict(vars(args), fixture=Path(__file__))
    hashes = {k: digest(v) for k, v in paths.items()}
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        data = exercise(Path(tmp), stack, args.gateway, args.sidecar)
    assert hashes == {k: digest(v) for k, v in paths.items()}
    print(json.dumps({"sha256": hashes, **data}, ensure_ascii=False, indent=2))
