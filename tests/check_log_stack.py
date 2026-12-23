"""Offline checks for log permissions, backend dispatch and output measurements."""

import json
import unittest

from log_stack import verify_audit


class LogStack(unittest.TestCase):
    def test_denied_call_requires_the_exact_unforwarded_audit(self):
        row = {
            "subject": "guest",
            "tool": "journal.query",
            "request": "demo",
            "result": "denied",
            "stage": "authorization",
        }
        record = {
            "issuer": "demo",
            "principal": "guest",
            "tool": row["tool"],
            "dropped": 0,
            "event": {
                "request_id": row["request"],
                "attempts": 0,
                "failure": "denied",
                "stage": "authorization",
            },
        }
        valid = json.dumps(record)
        verify_audit([row], [valid])
        for lines in [
            [],
            [valid, valid],
            [valid, "test-trace"],
            [json.dumps(record | {"principal": "developer"})],
            [json.dumps(record | {"dropped": 1})],
            [json.dumps(record | {"event": record["event"] | {"attempts": 1}})],
        ]:
            with self.assertRaises(AssertionError):
                verify_audit([row], lines)


if __name__ == "__main__":
    unittest.main()
