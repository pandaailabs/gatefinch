"""Real stdio and MCP Streamable HTTP round trip, no third-party services."""
import json
import pathlib
import queue
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, msg=None):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Mcp-Session-Id", "test-session")
        self.end_headers()
        if msg:
            self.wfile.write(json.dumps(msg).encode())

    def do_GET(self):
        self.reply(405)

    def do_DELETE(self):
        self.reply(204)

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        method = msg["method"]
        if method == "initialize":
            result = {"protocolVersion":"2025-06-18","capabilities":{"tools":{}},
                      "serverInfo":{"name":"fake","version":"1"}}
        elif self.headers.get("Mcp-Session-Id") != "test-session":
            return self.reply(404)
        elif "id" not in msg:
            return self.reply(202)
        elif method == "tools/list":
            page2 = msg.get("params", {}).get("cursor") == "next"
            result = {"tools":[{"name":"get" if page2 else "private",
                                "inputSchema":{"type":"object"}}]}
            if not page2:
                result["nextCursor"] = "next"
        elif method == "tools/call":
            self.server.calls.append((self.path, msg["params"]["name"]))
            if self.path == "/expired":
                return self.reply(404)
            result = {"content":[], "structuredContent":{"path":self.path}}
        else:
            return self.reply(400)
        self.reply(200, {"jsonrpc":"2.0","id":msg["id"],"result":result})


def run():
    http = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    http.calls = []
    threading.Thread(target=http.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "config.yaml"
        empty = "version: 1\nsources: {}\nroles: {}\n"
        path.write_text(empty)
        sample = (ROOT / "examples/remote.yaml").read_text().replace(":8800", f":{http.server_port}")
        proc = subprocess.Popen([ROOT / "target/debug/gatefinch", path], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        replies = queue.Queue()
        def read():
            for line in proc.stdout:
                msg = json.loads(line)
                if "id" in msg:
                    replies.put(msg)
        threading.Thread(target=read, daemon=True).start()
        def request(method, params=None, notify=False):
            msg = {"jsonrpc":"2.0","method":method}
            if not notify:
                msg["id"] = time.monotonic_ns() // 1000
            if params is not None:
                msg["params"] = params
            proc.stdin.write(json.dumps(msg) + "\n")
            proc.stdin.flush()
            if not notify:
                reply = replies.get(timeout=5)
                assert reply["id"] == msg["id"]
                return reply["result"]
        def call(name="issues.get"):
            return request("tools/call", {"name":name,"arguments":{}})["structuredContent"]
        def install(text, names):
            candidate = path.with_suffix(".new")
            candidate.write_text(text)
            candidate.replace(path)
            time.sleep(0.65)
            for _ in range(50):
                tools = request("tools/list")["tools"]
                if [t["name"] for t in tools] == names:
                    return
                time.sleep(0.1)
            raise AssertionError("unexpected catalog")
        try:
            request("initialize", {"protocolVersion":"2025-06-18","capabilities":{},
                                  "clientInfo":{"name":"local-test","version":"1"}})
            request("notifications/initialized", notify=True)
            install(sample,["issues.get"])
            assert call("issues.private")["error_type"] == "denied"
            assert call()["path"] == "/mcp"
            install(sample.replace("    backend:", "    enabled: false\n    backend:"),[])
            assert call()["error_type"] == "denied"
            install(sample.replace("/mcp","/second"),["issues.get"])
            assert call()["path"] == "/second"
            install(sample.replace("allow: [issues.get]","allow: [issues.get]\n    deny: [issues.get]"),[])
            assert call()["error_type"] == "denied"
            install(sample.replace("/mcp","/expired"),["issues.get"])
            assert call()["outcome_unknown"]
            install(empty,[])
            assert call()["error_type"] == "denied"
            assert http.calls == [("/mcp","get"),("/second","get"),("/expired","get")]
            print("Remote discovery, session ID, pagination, replacement, deny, no replay and removal passed")
        finally:
            proc.stdin.close()
            proc.wait(timeout=5)
            http.shutdown()
            http.server_close()


if __name__ == "__main__":
    run()
