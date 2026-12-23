"""Offline guards for the optional Sidecar initialization experiment."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from check_codex_discovery import first
from check_codex_three import fixture
from codex_intro_envelope import MARKER, SHORT, normalized
from codex_intro_proxy import NOTE, amend
from codex_intro_report import (
    NOTE_HASH,
    PROXY,
    VARIANTS,
    compare,
    lookups,
    verify_replay,
)
from codex_snapshot import digest


def inputs():
    metadata = dict.fromkeys(("sidecar", "gateway", "catalog"), "a" * 64)
    metadata.update(client="test", instructions=None)
    proxy = digest(PROXY)
    return [
        dict(
            fixture(1, "sidecar", i, suite="fresh"),
            inputs=metadata.copy(),
            variant=v,
            proxy=proxy,
            note=NOTE_HASH if v == "note" else None,
        )
        for v in VARIANTS
        for i in range(21)
    ]


class Intro(unittest.TestCase):
    def test_note_is_only_added_to_initialize(self):
        frame = {
            "result": {"protocolVersion": "2025-06-18", "serverInfo": {"name": "s"}}
        }
        old = copy.deepcopy(frame)
        self.assertTrue(amend(frame, False))
        self.assertEqual(frame, old)
        self.assertTrue(amend(frame, True))
        self.assertEqual(frame["result"].pop("instructions"), NOTE)
        self.assertEqual(frame, old)
        frame["result"]["instructions"] = "existing"
        with self.assertRaises(ValueError):
            amend(frame, True)
        for msg in (
            {"result": {"tools": []}},
            {"result": None},
            {"error": {"code": -1}},
            {"method": "notifications/tools/list_changed"},
        ):
            prior = copy.deepcopy(msg)
            self.assertFalse(amend(msg, True))
            self.assertEqual(msg, prior)

    def test_normalize_only_the_expected_marker(self):
        described = MARKER + ": " + SHORT
        self.assertEqual(
            normalized(first(MARKER), ""), normalized(first(described), SHORT)
        )
        for line in ("", MARKER, described + "...", described + "\n" + MARKER):
            with self.assertRaises(ValueError):
                normalized(first(line), SHORT)
        with self.assertRaises(ValueError):
            normalized(first(described + "\nRead issues get by id"), SHORT)

    def test_bad_matrix_rejected(self):
        data = inputs()
        for sample in [data[:-1], data + data[:1]]:
            with self.assertRaises(ValueError):
                compare(sample)
        for attr, value in [
            ("task", True),
            ("note", None),
            ("proxy", "e" * 64),
            ("variant", "other"),
            ("mode", "direct"),
            ("model", "changed"),
            ("suite", "validation"),
        ]:
            with self.subTest(attr=attr), self.assertRaises(ValueError):
                compare(data[:-1] + [dict(data[-1], **{attr: value})])
        data[-1]["inputs"]["gateway"] = "c" * 64
        with self.assertRaises(ValueError):
            compare(data)
        data = inputs()
        data[0]["clean"] = False
        with self.assertRaises(ValueError):
            compare(data)

    def test_failures_and_missing_usage_not_dropped(self):
        data = inputs()
        result = compare(data)
        self.assertEqual(result["paired_first_input_deltas"], {"0": 20})
        self.assertEqual(result["note"]["overall"]["input_tokens"], 20 * 120)
        self.assertEqual(result["note"]["overall"]["first_top5"], 25)
        self.assertEqual(result["note"]["discovery"]["paired_searches"], 5)
        data[-1].update(state="timeout", samples=[], usage=None, seconds=120)
        result = compare(data)
        self.assertEqual(result["pairs"]["unreconciled"], 1)
        self.assertEqual(result["pairs"]["both_success"], 19)
        self.assertEqual(result["note"]["overall"]["timeouts"], 1)
        self.assertEqual(result["note"]["overall"]["failed_tasks"], [[1, 20]])
        self.assertIsNone(result["change_pct"]["input_tokens"])
        self.assertIsNone(result["note"]["overall"]["model_rounds"])

    def test_name_and_keyword_probes_are_separate(self):
        schema = {
            "tool": "search_capabilities",
            "status": "completed",
            "search": {"name": "items.get"},
            "top5": ["items.get"],
        }
        row = {
            "trace": [
                schema,
                schema,
                dict(schema, top5=[]),
                dict(schema, status="failed", top5=[]),
                {"tool": "doctor"},
            ]
        }
        stats = lookups([row, row])
        self.assertEqual(stats["exact_names"], 4)
        self.assertEqual(stats["repeat_exact_names"], 2)
        self.assertEqual(stats["session_checks"], 2)
        self.assertEqual(stats["other_single_searches"], 2)
        self.assertEqual(stats["rejected_searches"], 2)
        self.assertEqual(stats["empty_groups"], 2)

    def test_replay_uses_original_build_and_exact_catalog(self):
        data = inputs()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("codex_intro_report.replay") as replay,
        ):
            a, b, s = [Path(tmp) / name for name in ("original", "other", "sidecar")]
            for f in (a, b, s):
                f.write_bytes(f.name.encode())
            for row in data:
                row["inputs"].update(gateway=digest(a), sidecar=digest(s))
            replay.return_value = {"catalog_sha256": "a" * 64, "tools": 200}
            self.assertEqual(len(verify_replay(data, [a, b], s)["gateways"]), 2)
            for programs, side in (([a], b), ([b], s), ([a, a], s)):
                with self.assertRaises(ValueError):
                    verify_replay(data, programs, side)
            replay.side_effect = [
                replay.return_value,
                dict(replay.return_value, tools=199),
            ]
            with self.assertRaises(ValueError):
                verify_replay(data, [a, b], s)
            replay.side_effect = None
            replay.return_value = {"catalog_sha256": "e" * 64, "tools": 200}
            with self.assertRaises(ValueError):
                verify_replay(data, [a], s)


if __name__ == "__main__":
    unittest.main()
