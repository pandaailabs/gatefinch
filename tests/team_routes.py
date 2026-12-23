"""Shared business checks for isolated OIDC tests. All backends use loopback."""

import json
import threading
import time
from collections import Counter
from pathlib import Path

from sidecar import eventually, launch, stop


def remote(port, *names, **limits):
    return dict(
        backend={
            "kind": "mcp",
            "tools": list(names),
            "url": f"http://127.0.0.1:{port}/mcp",
        },
        **limits,
    )


class TeamRoutes:
    def __init__(self, stack, root, issuer, subject):
        self.root = Path(root)
        self.events = self.root / "events"
        self.stack = stack
        self.issuer = issuer
        self.subject = subject
        _, issues = launch(stack, "issues", self.events)
        self.builds, builds = launch(stack, "builds", self.events)
        self.sources = {
            "issues": remote(issues, "get"),
            "builds": remote(builds, "get"),
        }
        self.expected = Counter()
        self.denials = []
        self.slow = []
        self.audit = {}

    def configure(self, cfg):
        cfg["sources"] = self.sources.copy()
        cfg["roles"]["staff"].update(
            allow=["issues.get", "builds.get"],
            members=[{"issuer": self.issuer, "subject": self.subject}],
        )
        cfg["team"]["access_seconds"] = 12

    def observe(self, team):
        self.team = team
        self.trace = []

        def collect():
            for line in team.proc.stderr:
                self.trace.append(line)
                if line.startswith("{"):
                    item = json.loads(line)
                    if "event" in item:
                        self.audit[item["event"]["request_id"]] = item

        # Start this reader after startup. Join before Team.stop reads any remainder.
        reader = threading.Thread(target=collect, daemon=True)
        reader.start()

        def finish():
            if team.proc.poll() is None:
                team.proc.terminate()
                team.proc.wait(timeout=5)
            reader.join(timeout=2)
            assert not reader.is_alive()
            for private in (
                team.idp.secret,
                "OPS-42",
                "B-17",
                "unit-tests",
                "access_token",
                "refresh_token",
            ):
                assert not any(private in line for line in self.trace)

        self.stack.callback(finish)

    def apply(self):
        temp = self.root / "next.json"
        temp.write_text(json.dumps(self.team.config_data))
        temp.replace(self.team.config)

    def workflow(self, call):
        issue = call("issues.get", id="OPS-42")
        assert issue["build"] == "B-17"
        build = call("builds.get", id=issue["build"])
        assert build["step"] == "unit-tests"
        self.expected.update(("issues.get", "builds.get"))

    def deny(self, call, subject, tool="issues.get"):
        result = call(tool, id="B-17" if tool == "builds.get" else "OPS-42")
        assert result["error_type"] == "denied" and not result["auto_retry"]
        self.denials.append((result["request_id"], subject, tool))

    def revoke(self, dev, side):
        staff = self.team.config_data["roles"]["staff"]
        saved = staff["allow"]
        staff["allow"] = []
        start = time.monotonic()
        self.apply()
        eventually(lambda: dev.tools() == [], 5)
        # Guess both names before refreshing the Sidecar directory.
        self.deny(dev.call, self.subject)
        self.deny(side.run, self.subject, "builds.get")
        eventually(
            lambda: not side.call("search_capabilities", query="builds")["matches"], 60
        )
        elapsed = time.monotonic() - start
        assert elapsed <= 60
        self.reload_seconds = round(elapsed, 3)
        staff["allow"] = saved
        self.apply()
        eventually(lambda: side.call("doctor").get("visible_tools") == 2, 10)
        print(
            "Both sessions denied after reload. Directory sync in",
            round(elapsed, 3),
            "s",
            flush=True,
        )

    def faults(self, dev, side):
        _, extra = launch(self.stack, "extra", self.events, True)
        cfg = self.team.config_data
        cfg["sources"]["extra"] = remote(
            extra, "get", "slow_write", concurrency=1, timeout_ms=350
        )
        cfg["roles"]["staff"]["allow"] += ["extra.get", "extra.slow_write"]
        self.apply()
        eventually(lambda: "extra.slow_write" in dev.tools(), 5)
        eventually(lambda: side.call("doctor").get("visible_tools") == 4, 5)
        for call in (dev.call, side.run):
            result = call("extra.slow_write")
            assert result["error_type"] == "upstream_timeout"
            assert result["outcome_unknown"] and not result["auto_retry"]
            self.slow.append(result["request_id"])
            # A fresh read must get the sole permit before the delayed write replies.
            assert call("extra.get", id="test")["id"] == "extra"
            self.expected.update(("extra.slow_write", "extra.get"))
        stop(self.builds)
        for call in (dev.call, side.run):
            failed = call("builds.get", id="B-17")
            assert failed["error_type"] in {"transport", "unavailable", "denied"}
            assert not failed["auto_retry"]
            assert call("issues.get", id="OPS-42")["build"] == "B-17"
            self.expected.update(["issues.get"])
        # Replace the stopped backend without changing either client.
        _, port = launch(self.stack, "builds", self.events)
        cfg["sources"]["builds"] = remote(port, "get")
        cfg["sources"].pop("extra")
        cfg["roles"]["staff"]["allow"] = ["issues.get", "builds.get"]
        self.apply()
        eventually(lambda: sorted(dev.tools()) == ["builds.get", "issues.get"], 6)
        eventually(lambda: side.call("doctor").get("visible_tools") == 2, 6)
        for call in (dev.call, side.run):
            self.workflow(call)
        print(
            "Two one-shot timed-out writes, single permit reuse, outage isolation and replacement passed",
            flush=True,
        )

    def verify(self):
        upstream = Counter(
            ".".join(json.loads(line)) for line in self.events.read_text().splitlines()
        )
        assert upstream == self.expected, (upstream, self.expected)
        eventually(
            lambda: (
                all(key in self.audit for key, _, _ in self.denials)
                and all(k in self.audit for k in self.slow)
            )
        )
        for key, subject, tool in self.denials:
            item = self.audit[key]
            assert item["principal"] == subject and item["issuer"] == self.issuer
            assert item["tool"] == tool
            assert (
                item["event"]["stage"] == "authorization"
                and item["event"]["attempts"] == 0
            )
        for key in self.slow:
            item = self.audit[key]
            assert (
                item["tool"] == "extra.slow_write" and item["principal"] == self.subject
            )
            assert (
                item["event"]["failure"] == "upstream_timeout"
                and item["event"]["attempts"] == 1
            )
        assert not any(item["dropped"] for item in self.audit.values())
        assert len(self.denials) == 4 and len(self.slow) == 2
        print(
            "Verified",
            sum(upstream.values()),
            "upstream calls, 4 audited denials with zero dispatch and 2 timeouts",
            flush=True,
        )
