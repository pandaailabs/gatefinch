"""Check the first request using a real Codex client and a local fixed-response server."""

import argparse
import contextlib
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import codex_discovery
from codex_intro_proxy import NOTE
from codex_snapshot import DEFAULT_GATEWAY, snapshot
from codex_trial import ALIASES, HERE, setup

SHORT = (
    "Find tools via search_capabilities({resource,action}) or {name} for schema. "
    "Review matches. Refine partial or missing results. "
    "Use run({name,arguments}) once per approved step."
)
MARKER = "- mcp__bench"
INITIAL = codex_discovery.initial


def normalized(request, expected):
    # Compare the controls in memory. Do not retain the request or other instructions.
    found = 0
    for item in request["input"]:
        if item.get("type") != "message" or item.get("role") != "developer":
            continue
        for part in item["content"]:
            if "text" not in part:
                continue
            lines = part["text"].splitlines()
            for i, line in enumerate(lines):
                if line.strip().startswith(MARKER):
                    if line.strip() != MARKER + (": " + expected if expected else ""):
                        raise ValueError("unexpected namespace description")
                    found += 1
                    lines[i] = MARKER
            part["text"] = "\n".join(lines)
    if found != 1:
        raise ValueError("missing or duplicate namespace")
    return INITIAL(request)


def verify(gateway, sidecar, model):
    with (
        snapshot(gateway, sidecar) as pinned,
        tempfile.TemporaryDirectory() as tmp,
        contextlib.ExitStack() as stack,
    ):
        root = Path(tmp)
        pinned.workspace(root / "empty")
        clients = setup(
            root,
            stack,
            pinned.sidecar,
            action_aliases=ALIASES,
            gateway_binary=pinned.gateway,
        )
        catalog = {
            t["name"]: (t.get("description"), t["inputSchema"])
            for t in clients["direct"][1]
        }
        names = sorted(t["name"] for t in clients["sidecar"][1])
        if len(names) != 5 or len(catalog) != 200:
            raise ValueError("unexpected catalog")
        proxy = (HERE / "codex_intro_proxy.py").read_bytes()
        report = {
            "mode": "loopback_fixed_replies",
            "model_turns": 0,
            "model_label": model,
            "inputs": pinned.inputs(catalog),
            "cases": {},
        }
        for label, source, observed in (
            ("baseline", "", ""),
            ("note", NOTE, NOTE[:247] + "..."),
            ("short", SHORT, SHORT),
        ):
            # Only the local short-note simulation uses a different literal.
            cli = pinned.sidecar.with_name("baseline" if not source else "note")
            if cli.exists():
                cli.chmod(0o700)
            body = proxy
            if label == "short":
                old = b'result["instructions"] = NOTE'
                if proxy.count(old) != 1:
                    raise ValueError("different test proxy")
                body = proxy.replace(
                    old, b'result["instructions"] = ' + repr(SHORT).encode()
                )
            cli.write_bytes(body)
            cli.chmod(0o500)

            def collect(request, *, inline=None, expected=observed):
                if inline is not None:
                    raise ValueError("expected deferred names")
                return normalized(request, expected)

            with patch.object(codex_discovery, "initial", collect):
                markers, env, tools = codex_discovery.probe(
                    root, "sidecar", cli, sorted(catalog), model
                )
            (root / "finished-sidecar").rename(root / label)
            if label == "baseline":
                control = env
            if markers != 1 or sorted(tools) != names or env != control:
                raise ValueError("changed initial definitions, context or tool names")
            report["cases"][label] = {
                "sent_chars": len(source),
                "observed_chars": len(observed),
                "observed_text": observed,
                "unchanged_outside_description": True,
                "deferred_names": len(names),
            }
        return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    p.add_argument("--sidecar", type=Path, required=True)
    p.add_argument("--model-label", default="gpt-6.3-astra")
    args = p.parse_args()
    print(json.dumps(verify(args.gateway, args.sidecar, args.model_label), indent=2))
