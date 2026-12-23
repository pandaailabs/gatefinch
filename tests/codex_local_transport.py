"""Local-only Codex Responses to llama-server chat adapter for the read-only fixture."""

import hashlib
import json

from codex_discovery import Endpoint, LocalResponses, inline_inventory
from compare import post, tokens

BENCH = "mcp__bench"
MODEL = "local-gatefinch"


def flatten(tools):
    out = []
    names = {}
    # llama-server b8960 accepts flat functions. Keep the client-supplied
    # function descriptions, strictness and schema. Omit namespace prose.
    for group in tools:
        namespace = group["type"] == "namespace"
        for fn in group["tools"] if namespace else [group]:
            if fn["type"] != "function" or fn.get("defer_loading"):
                raise ValueError("expected an inline function")
            key = (group["name"] + "__" if namespace else "") + fn["name"]
            if key in names:
                raise ValueError("ambiguous function name")
            names[key] = (group["name"] if namespace else "", fn["name"])
            spec = {
                k: fn[k] for k in ("description", "parameters", "strict") if k in fn
            }
            out.append({"type": "function", "function": dict(spec, name=key)})
    return out, names


def text_content(parts):
    if isinstance(parts, str):
        return parts
    if not all(p["type"] in {"output_text", "input_text"} for p in parts):
        raise ValueError("unexpected content")
    return "\n".join(p["text"] for p in parts)


def messages_for(req):
    system = [req["instructions"]] if req.get("instructions") else []
    messages = []
    for i in req["input"]:
        if i["type"] == "message":
            text = text_content(i["content"])
            if i["role"] == "developer" and not messages:
                system.append(text)
            elif i["role"] in {"assistant", "user"}:
                messages.append({"role": i["role"], "content": text})
            else:
                raise ValueError("unexpected message role")
        elif i["type"] == "function_call":
            if i.get("namespace") != BENCH:
                raise ValueError("wrong namespace")
            func = {"name": BENCH + "__" + i["name"], "arguments": i["arguments"]}
            messages.append(
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"id": i["call_id"], "type": "function", "function": func}
                    ],
                }
            )
        elif i["type"] == "function_call_output":
            messages.append(
                {
                    "role": "tool",
                    "content": text_content(i["output"]),
                    "tool_call_id": i["call_id"],
                }
            )
        else:
            raise ValueError("unexpected turn")
    return [{"role": "system", "content": "\n\n".join(system)}, *messages]


def infer(state, req):
    if req["model"] != MODEL:
        raise ValueError("unexpected model")
    if state.count >= 9:
        state.failure = "round_limit"
        raise ValueError("round limit")
    if state.count == 0:
        if state.expected:
            inline_inventory(req["tools"], state.expected)
        elif any(t["name"] == BENCH for t in req["tools"]):
            raise ValueError("unexpected MCP namespace")
        state.tools, state.names = flatten(req["tools"])
    elif "tools" in req and req["tools"] and flatten(req["tools"])[0] != state.tools:
        raise ValueError("unexpected tool change")
    messages = messages_for(req)
    if state.count == 0:
        if state.expected and len(state.expected) == 5:
            (run,) = [
                e["function"]
                for e in state.tools
                if e["function"]["name"] == "mcp__bench__run"
            ]
            params = run["parameters"]
            state.open_input = params["properties"]["arguments"].get(
                "additionalProperties"
            )
            if params.get("additionalProperties") is not False:
                raise ValueError("open envelope")
        without = [
            t for t in state.tools if state.names[t["function"]["name"]][0] != BENCH
        ]
        if getattr(state, "compare_inputs", False):
            # Keep the real first input private. Include all other client tools.
            body = json.dumps([messages, without], ensure_ascii=False).encode()
            state.comparison_hash = hashlib.sha256(body).hexdigest()
        state.baseline = tokens(state.port, messages, without)
        state.template = tokens(state.port, messages, state.tools)
    output = post(
        state.port,
        "/v1/chat/completions",
        {
            "model": MODEL,
            "messages": messages,
            "tools": state.tools,
            "temperature": 0.15,
            "seed": 7123 + state.trial,
            "max_tokens": 192,
            "parallel_tool_calls": False,
            "stream": False,
        },
    )
    choice = output["choices"][0]
    msg = choice["message"]
    count = output["usage"]
    n, m = count["prompt_tokens"], count["completion_tokens"]
    cached = count.get("prompt_tokens_details", {}).get("cached_tokens", 0)
    state.samples.append([n, m])
    state.cached += cached
    if state.count == 0 and state.template != n:
        raise ValueError("template mismatch")
    usage = {
        "input_tokens": n,
        "output_tokens": m,
        "total_tokens": n + m,
        "input_tokens_details": {"cached_tokens": cached},
    }
    if msg.get("tool_calls"):
        if len(msg["tool_calls"]) != 1 or msg.get("content"):
            state.failure = "mixed_output"
            raise ValueError("unexpected mixed output")
        [call] = msg["tool_calls"]
        fn = call["function"]
        namespace, name = state.names.get(fn["name"], ("", ""))
        if namespace != BENCH:
            state.failure = "other_tool"
            raise ValueError("non-bench model choice")
        item = {
            "type": "function_call",
            "name": name,
            "namespace": namespace,
            "call_id": "call_" + str(state.count),
            "id": "fn_" + str(state.count),
            "arguments": fn["arguments"],
        }
    else:
        item = {
            "type": "message",
            "role": "assistant",
            "id": "msg_final",
            "content": [{"type": "output_text", "text": msg.get("content") or ""}],
        }
    return item, usage


class Handler(LocalResponses):
    def do_POST(self):
        state = self.server
        size = int(self.headers.get("Content-Length", "0"))
        if (
            self.path != state.route + "/responses"
            or self.headers.get("Authorization")
            or not 0 < size < 2**20
        ):
            return self.send_error(400)
        try:
            item, usage = infer(state, json.loads(self.rfile.read(size)))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, IndexError):
            # Never emit prompts, synthetic credentials, request bodies or headers.
            state.failure = state.failure or "provider_error"
            state.failed = True
            return self.send_error(400)
        state.count += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        response = {"id": f"resp_{state.count}", "object": "response"}
        self.emit("created", response=dict(response, status="in_progress"))
        self.emit("output_item.added", output_index=0, item=item)
        self.emit("output_item.done", output_index=0, item=item)
        self.emit(
            "completed",
            response=dict(response, status="completed", output=[item], usage=usage),
        )


def endpoint(port, trial, expected):
    state = Endpoint(None)
    state.RequestHandlerClass = Handler
    state.port, state.trial, state.expected = port, trial, expected
    state.baseline = state.template = None
    state.open_input = None
    state.samples = []
    state.cached = 0
    state.failure = None
    return state
