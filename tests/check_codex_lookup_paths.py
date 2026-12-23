"""Visibility can explain a missing step but cannot confer first-search credit."""

import json
import unittest

from check_codex_inline import make_rows
from codex_local_report import local_report
from codex_lookup_paths import (
    EXPERIMENTS,
    ORDER,
    checked_pilot,
    compare_builds,
    guide,
    paths,
    projected_failure,
    usage,
)
from codex_pair_schema import EXAMPLES, SEEDS, summarize, variants
from codex_search_pilot import shape
from codex_snapshot import sha


class LookupPaths(unittest.TestCase):
    def setUp(self):
        self.rows = make_rows(True)
        self.jobs = {
            r["task"]: r
            for r in self.rows
            if r["trial"] == 1 and r["mode"] == "sidecar"
        }

    def test_first_credit_and_visibility_with_vocabulary(self):
        row = self.jobs[17]
        pair, a, b = row["trace"]
        first, second = (
            {"tool": "search_capabilities", "status": "completed", **q}
            for q in pair["pair"]
        )
        row["trace"] = [first, second, a, b]
        stat = paths([row])
        self.assertEqual(stat["first_top5"], 1)
        self.assertEqual(stat["unassigned"], 1)
        self.assertEqual(
            stat["visibility"]["early_followup_without_assigned_search"], 1
        )
        self.assertEqual(stat["visibility"]["visible_before_attempt"], 2)
        row["trace"] = [first, a, second, b]
        self.assertEqual(paths([row])["first_top5"], 2)

    def test_after_attempt_or_failed_result_is_not_visible(self):
        row = self.jobs[19]
        pair, a, b = row["trace"]
        for trace in ([a, b, pair], [dict(pair, error="denied"), a, b]):
            row["trace"] = trace
            stat = paths([row])
            self.assertEqual(stat["first_top5"], 0)
            self.assertEqual(stat["visibility"]["not_visible_before_attempt"], 2)

    def test_pilot_cannot_drop_rows_or_use_another_guide(self):
        stats = local_report(self.rows)
        pilot = [self.jobs[k] for k in ORDER]
        with self.assertRaises(ValueError):
            checked_pilot(pilot, stats)
        for row in pilot:
            row["inputs"] = dict(row["inputs"], instructions=sha(guide().encode()))
        self.assertEqual(checked_pilot(pilot, stats), pilot)
        with self.assertRaises(ValueError):
            checked_pilot(pilot[1:], stats)
        pilot[-1]["trial"] = 2
        with self.assertRaises(ValueError):
            checked_pilot(pilot, stats)

    def test_variant_changes_only_sidecar_and_exposure(self):
        pilot = [self.jobs[k] for k in ORDER]
        for i, row in enumerate(pilot):
            row.update(order=1 + i % 2, outside_sha256=sha(str(i).encode()))
        digest = "1" * 64
        variant = [
            dict(
                row, inputs=dict(row["inputs"], sidecar=digest), order=3 - row["order"]
            )
            for row in pilot
        ]
        self.assertEqual(
            compare_builds(pilot, variant, digest)["results"]["first_top5"], 25
        )
        with self.assertRaises(ValueError):
            compare_builds(pilot, variant, "2" * 64)
        for name, value in [("outside_sha256", "0" * 64), ("order", 2)]:
            changed = variant.copy()
            changed[1] = dict(changed[1], **{name: value})
            with self.assertRaises(ValueError):
                compare_builds(pilot, changed, digest)
        variant[1]["initial"] = dict(variant[1]["initial"], without_bench=101)
        with self.assertRaises(ValueError):
            compare_builds(pilot, variant, digest)

    def test_array_and_text_arguments_have_distinct_shapes_without_values(self):
        params = [{"resource": "private-marker"}, {"unknown-field": "private-marker"}]
        for value, kind in ((params, "list"), (json.dumps(params), "str")):
            stat = shape({"status": "failed", "arguments": {"queries": value}})
            self.assertEqual(stat["arguments"]["queries"], kind)
            self.assertEqual(stat["length"], 2)
            self.assertEqual(stat["items"], [{"resource": "str"}, {"unknown": "str"}])
            self.assertNotIn("private-marker", json.dumps(stat))

    def test_argument_probes_require_distinct_complete_matrix(self):
        rows = [
            {"seed": s, "case": i, "variant": name, "outcome": "empty"}
            for s in SEEDS
            for i in range(len(EXAMPLES))
            for name in ("observed", "flat", "branches")
        ]
        self.assertEqual(summarize(rows)["branches"]["empty"], 9)
        for broken in [
            rows[1:],
            rows + [rows[0]],
            rows[:-1] + [dict(rows[-1], outcome="unknown")],
        ]:
            with self.assertRaises(ValueError):
                summarize(broken)

    def test_signature_isolation_checks_all_fields(self):
        properties = {
            "resource": {"type": "string"},
            "action": {"type": "string"},
            "query": {"type": "string"},
        }

        def tool(nested):
            items = {
                "properties": properties,
                "anyOf": [
                    {"required": [name], "properties": nested}
                    for name in ("query", "resource", "action")
                ],
            }
            return {
                "function": {
                    "parameters": {"properties": {"queries": {"items": items}}}
                }
            }

        old, new = tool({}), tool(properties)
        found = variants(old, new)
        self.assertEqual(found["observed"], old)
        self.assertEqual(found["branches"], new)
        self.assertNotEqual(found["flat"], old)
        with self.assertRaises(ValueError):
            variants(old, dict(new, strict=True))
        with self.assertRaises(ValueError):
            variants(new, new)

    def test_recorded_client_signatures_and_argument_probes(self):
        tools = json.loads(
            (EXPERIMENTS / "codex-pair-signatures-rc14.json").read_text()
        )
        observed = variants(tools["control"], tools["branches"])["observed"]
        queries = observed["function"]["parameters"]["properties"]["queries"]
        self.assertEqual(queries["minItems"], 2)
        self.assertNotIn("maxItems", queries)
        outcomes = summarize(
            [
                json.loads(line)
                for line in (EXPERIMENTS / "codex-pair-probe-rc14.jsonl")
                .read_text()
                .splitlines()
            ]
        )
        self.assertEqual(
            outcomes,
            {
                "observed": {"empty": 9},
                "flat": {"exact": 3, "other": 6},
                "branches": {"exact": 9},
            },
        )

    def test_repeated_invalid_searches_are_tracked_per_task(self):
        missed = dict(
            self.jobs[1]["trace"][0], status="failed", error="invalid_arguments"
        )
        failed = dict(self.jobs[1], trace=[missed] * 9)
        costs = usage([failed, self.jobs[17]])
        self.assertEqual(costs["invalid_searches_by_task"], {1: 9})
        self.assertEqual(costs["failed_calls"], 9)
        self.assertEqual(costs["tasks_with_successful_pair"], [17])

    def test_replaying_partial_failure_requires_known_nonempty_search(self):
        event = {
            "tool": "search_capabilities",
            "status": "failed",
            "error": "invalid_arguments",
            "top5": [],
            "search": {"query": "ticket"},
        }
        self.assertTrue(projected_failure(event))
        for fields in (
            {"tool": "run"},
            {"error": "denied"},
            {"pair": []},
            {"search": {}},
            {"search": {"limit": 3}},
            {"top5": ["tickets.read"]},
        ):
            self.assertFalse(projected_failure({**event, **fields}))
