"""Do not compare mismatched front ends or promote a later search to the first."""

import copy
import unittest

from check_codex_inline import make_rows
from codex_local_search import FAST_VERSION, GUIDE, MODES
from codex_local_search_report import first_steps, paired, report
from codex_snapshot import sha


def synthetic():
    samples = []
    for row in make_rows(True):
        n = row["task"]
        if not n or row["mode"] != "sidecar" or row["trial"] != 1:
            continue
        row.update(fastmcp=FAST_VERSION, outside_sha256=sha(str(n).encode()))
        row["inputs"]["instructions"] = sha(GUIDE.encode())
        for event in row["trace"]:
            if event["tool"] == "search_capabilities":
                for item in event.get("pair", [event]):
                    item["search"] = {"query": "example"}
        fast = copy.deepcopy(row)
        fast.update(mode="fastmcp")
        fast["initial"].update(definitions=2, open_input=None)
        if "pair" in fast["trace"][0]:
            pair, a, b = fast["trace"]
            first, second = ({**pair, **item} for item in pair["pair"])
            for event in (first, second):
                del event["pair"]
            fast["trace"] = [first, a, second, b]
        for event in fast["trace"]:
            event["tool"] = (
                "search_tools"
                if event["tool"] == "search_capabilities"
                else "call_tool"
            )
        for index, mode in enumerate(MODES if n % 2 else MODES[::-1], 1):
            sample = row if mode == "sidecar" else fast
            sample["order"] = index
            samples.append(sample)
    return samples


class SearchComparator(unittest.TestCase):
    def test_schedule_and_outcomes(self):
        rows = synthetic()
        data = report(rows)
        self.assertEqual(data["both_succeeded"], 20)
        for m in MODES:
            self.assertEqual(data[m]["first"], {"hit": 25})
            self.assertEqual(data[m]["after_read"], {"succeeded": 20})

    def test_later_hits_and_finished_sessions_are_not_automatic_success(self):
        rows = synthetic()
        r = rows[0]
        first = r["trace"][0]
        first["search"] = {"resource": "invoice", "action": "summary"}
        r["trace"].insert(0, dict(first, top5=[]))
        r["values"] = []
        self.assertEqual(first_steps(r)[0][1:], ("empty", "invoice summary"))
        data = report(rows)
        self.assertEqual(data["sidecar"]["first_top5"], 24)
        self.assertEqual(data["sidecar"]["after_read"]["read_final_but_failed"], 1)
        self.assertEqual(data["both_succeeded"], 19)

    def test_reject_inconsistent_result(self):
        rows = synthetic()
        rows[0]["trace"][-1]["returned_id"] = "wrong"
        with self.assertRaisesRegex(ValueError, "fixture"):
            report(rows)

    def test_reject_mismatches(self):
        rows = synthetic()
        for key, value in [
            ("fastmcp", "different"),
            ("outside_sha256", "a" * 64),
            ("order", 2),
            ("trial", 2),
            ("state", "provider_error"),
            ("state", "round_limit"),
        ]:
            with self.assertRaises(ValueError):
                paired([dict(rows[0], **{key: value}), *rows[1:]])
        with self.assertRaises(ValueError):
            paired(rows[:-1])
        rows[1]["initial"]["definitions"] = 5
        with self.assertRaises(ValueError):
            paired(rows)
