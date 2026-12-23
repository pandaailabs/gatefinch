"""Paired Sidecar study. Change only client instructions, leave tool order and scoring alone."""

import argparse
import contextlib
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import codex_local as client
import codex_local_transport as transport
import vocabulary_cases as suite
from codex_local_report import contribution
from codex_report import score
from codex_snapshot import DEFAULT_GATEWAY, sha, snapshot

GUIDE = Path(__file__).resolve().parents[1] / "examples/codex/step.md"
ORDER = (*range(16, 21), *range(1, 16))
ARMS = ("inline", "step")
MODEL = "Qwen3.5-4B-Q4_K_M"


def guides():
    text = client.GUIDE + "\n" + GUIDE.read_text()
    for _, prompt, names, key in suite.VOCABULARY:
        if any(part in text for part in [prompt, key, *names.split()]):
            raise ValueError("unexpected test text in guide")
    return {"inline": client.instructions(True), "step": text}


def observe(guide, seen):
    original = transport.messages_for

    def measure(req):
        messages = original(req)
        if not seen:
            system = messages[0]
            text = guide.strip()
            if system["role"] != "system" or system["content"].count(text) != 1:
                raise ValueError("exact guide not delivered once")
            masked = dict(system, content=system["content"].replace(text, "<guide>", 1))
            # Hash the actual model input, including all tools, without changing it.
            normalized = [[masked, *messages[1:]], transport.flatten(req["tools"])[0]]
            seen.append(sha(json.dumps(normalized, ensure_ascii=False).encode()))
        return messages

    return patch.object(transport, "messages_for", measure)


def run(root, stack, args, out):
    instructions = guides()
    location = root / "lookup.md"
    (root / "empty").mkdir()
    location.write_text(instructions["inline"])
    pin = stack.enter_context(snapshot(args.gateway, args.sidecar, location))
    tools = client.setup(
        root,
        stack,
        pin.sidecar,
        action_aliases=suite.aliases(client.ALIASES),
        gateway_binary=pin.gateway,
    )
    direct = tools["direct"][1]
    suite.verify_aliases(direct, client.ALIASES)
    catalog = {t["name"]: (t["description"], t["inputSchema"]) for t in direct}
    if len(catalog) != 200:
        raise ValueError("unexpected catalog")
    inputs = pin.inputs(catalog)
    inputs["vocabulary"] = suite.fingerprint(client.ALIASES)
    expected = [t["name"] for t in tools["sidecar"][1]]
    for i, task in enumerate(ORDER):
        prompt = suite.VOCABULARY[task - 1][1]
        same = set()
        for order, arm in enumerate(ARMS if i % 2 == 0 else ARMS[::-1], 1):
            text = instructions[arm]
            location.write_text(text)
            seen = []
            with client.endpoint(args.port, 1, expected) as server, observe(text, seen):
                invoked = client.invoke(
                    "sidecar", root, pin.sidecar, sorted(catalog), prompt, server
                )
                row = client.result(server, *invoked)
            row.update(
                mode="sidecar",
                trial=1,
                suite="vocabulary",
                task=task,
                model=MODEL,
                arm=arm,
                order=order,
                inputs=dict(inputs, instructions=sha(text.encode())),
                masked_input_sha256=seen[0] if seen else None,
            )
            print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
            stats = score(row)[1]
            print(
                task,
                arm,
                row["state"],
                stats["success"],
                stats["first_top5"],
                stats["steps"],
                len(row["trace"]),
                flush=True,
            )
            if not seen or row["state"] == "provider_error":
                raise ValueError(
                    "missing or invalid input, original observation retained"
                )
            same.add((seen[0], contribution(row)))
        if len(same) != 1:
            raise ValueError("inputs differ beyond instructions")
    pin.verify()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", required=True, type=int)
    p.add_argument("--sidecar", required=True, type=Path)
    p.add_argument("--gateway", type=Path, default=DEFAULT_GATEWAY)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.ExitStack() as stack,
        args.output.open("x") as out,
    ):
        run(Path(tmp), stack, args, out)
