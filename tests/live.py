"""Run only against disposable databases created for examples/dev.yaml."""
import json
import os
import pathlib
import queue
import secrets
import subprocess
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATE = (ROOT / "examples/dev.yaml").read_text()


def run(binary, template=TEMPLATE):
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "config.yaml"
        path.write_text(template)
        proc = subprocess.Popen([binary, path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        messages = queue.Queue()
        def read():
            for line in proc.stdout:
                messages.put(json.loads(line))
        threading.Thread(target=read, daemon=True).start()
        def request(method, params=None, notification=False):
            msg = {"jsonrpc": "2.0", "method": method}
            if not notification:
                msg["id"] = secrets.token_hex(4)
            if params is not None:
                msg["params"] = params
            proc.stdin.write(json.dumps(msg) + "\n")
            proc.stdin.flush()
            if not notification:
                while True:
                    reply = messages.get(timeout=12)
                    if reply.get("id") == msg["id"]:
                        assert "result" in reply, reply.get("error", {}).get("code")
                        return reply["result"]
        def call(name, **args):
            result = request("tools/call", {"name": name, "arguments": args})
            return result["structuredContent"]
        def listing():
            return {t["name"] for t in request("tools/list")["tools"]}
        def replace(text, notify=True):
            candidate = path.with_suffix(".new")
            candidate.write_text(text)
            candidate.replace(path)
            if notify:
                msg = messages.get(timeout=4)
                assert msg["method"] == "notifications/tools/list_changed"
        try:
            info = request("initialize", {"protocolVersion":"2025-06-18","capabilities":{},
                                         "clientInfo":{"name":"integration","version":"1"}})
            assert info["capabilities"]["tools"]["listChanged"]
            request("notifications/initialized", notification=True)
            assert len(listing()) == 9
            key = "demo:" + secrets.token_hex(8)
            assert call("cache.set", key="other:key", value="x", ttl_seconds=30)["error_type"] == "invalid_arguments"
            assert call("cache.set", key=key, value="private-marker", ttl_seconds=30)["stored"]
            assert call("cache.get", key=key)["value"] == "private-marker"
            assert 0 < call("cache.ttl", key=key)["ttl_seconds"] <= 30
            assert call("cache.delete", key=key)["deleted"] == 1
            assert call("cache.get", key=key)["error_type"] == "not_found"
            print("Redis prefix, set, get, TTL, delete passed")
            row = secrets.randbelow(2**30) + 1
            text = "O'Reilly 中文 ? private-marker"
            assert call("db.schema")["tables"]["items"]["primary_key"] == "id"
            assert call("db.query", sql="SELECT 1")["error_type"] == "invalid_arguments"
            assert call("db.insert", table="items", values={"id":row, "title":text})["affected_rows"] == 1
            assert call("db.insert", table="items", values={"id":row, "title":text})["error_type"] == "conflict"
            assert call("db.query", table="items", key=row)["rows"] == [{"id":str(row),"title":text}]
            assert call("db.update", table="items", key=row, values={"title":"ok"})["affected_rows"] == 1
            assert call("db.update", table="items", key=row, values={"id":0})["error_type"] == "invalid_arguments"
            assert call("db.delete", table="items")["error_type"] == "invalid_arguments"
            assert call("db.delete", table="items", key=str(row))["error_type"] == "invalid_arguments"
            assert call("db.delete", table="items", key=row)["affected_rows"] == 1
            assert not call("db.query", table="items", key=row)["rows"]
            print("MySQL schema, parameterized CRUD, primary key and duplicate handling passed")
            replace(template.split("  writer:")[0])
            assert listing() == {"cache.get","cache.ttl","db.schema","db.query"}
            assert call("db.delete", table="items", key=row)["error_type"] == "denied"
            assert call("cache.set",key=key,value="x",ttl_seconds=5)["error_type"] == "denied"
            replace("version: [broken", notify=False)
            time.sleep(1.1)
            assert len(listing()) == 4
            replace(template)
            assert len(listing()) == 9
            replace(template.replace("write: true","write: false"))
            assert len(listing()) == 4
            assert call("cache.set",key=key,value="x",ttl_seconds=5)["error_type"] == "denied"
            replace("version: 1\nsources: {}\nroles: {}\n")
            assert not listing()
            print("Same-session revocation, rejected YAML, recovery, write switch and removal passed")
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=3)
            log = proc.stderr.read()
            assert "private-marker" not in log
        assert "reload rejected" in log and proc.returncode == 0


if __name__ == "__main__":
    if os.environ.get("GATEFINCH_DISPOSABLE") != "1":
        raise SystemExit("Use disposable test instances and set GATEFINCH_DISPOSABLE=1")
    run(ROOT / "target/debug/gatefinch")
