"""End-to-end smoke test of the bridge protocol WITHOUT NX.

Starts nx_bridge/bridge.py against the NXOpen stub (tests/stubs), then
exercises it through the MCP server's BridgeClient: envelope handling,
confirm gating, allow-list, error shape, exec_python, undo stack, stop.

Run: .venv/bin/python tests/test_pipeline.py
"""

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = "4699"

os.environ["NX_BRIDGE_PORT"] = PORT
os.environ["NX_BRIDGE_HOST"] = "127.0.0.1"
sys.path.insert(0, str(ROOT / "mcp_server"))
from server import BridgeClient  # noqa: E402


def wait_for_port(client, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            return client.request("ping")
        except RuntimeError:
            time.sleep(0.2)
    raise TimeoutError("bridge did not come up")


def expect(cond, label):
    status = "PASS" if cond else "FAIL"
    print(f"  {status}  {label}")
    return cond


def main():
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT / "tests" / "stubs"),
        NX_BRIDGE_PORT=PORT,
        NX_BRIDGE_ALLOWED_DIRS=str(ROOT / "tests"),
        NX_BRIDGE_LOG=str(ROOT / "tests" / ".bridge-test.log"),
    )
    proc = subprocess.Popen([sys.executable, str(ROOT / "nx_bridge" / "bridge.py")],
                            env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT)
    client = BridgeClient("127.0.0.1", int(PORT))
    ok = True
    try:
        r = wait_for_port(client)
        print("bridge up:", r["result"])
        ok &= expect(r["ok"] and r["result"]["pong"], "ping")
        ok &= expect(r["result"]["protocol"] == 1, "protocol version")

        r = client.request("get_open_parts")
        ok &= expect(r["ok"] and r["result"]["parts"] == [], "get_open_parts empty")

        r = client.request("nonsense")
        ok &= expect(not r["ok"] and r["error"]["type"] == "ValueError",
                     "unknown command -> structured error")

        r = client.request("exec_python", {"code": "result = 6*7"})
        ok &= expect(not r["ok"] and r["error"]["type"] == "PermissionError",
                     "exec_python without confirm refused")

        r = client.request("exec_python", {"code": "print('hi'); result = 6*7",
                                           "confirm": True})
        ok &= expect(r["ok"] and r["result"]["result"] == 42
                     and r["result"]["output"].strip() == "hi"
                     and isinstance(r.get("undo_mark"), int),
                     "exec_python returns result, output, undo_mark")

        r = client.request("undo")
        ok &= expect(r["ok"] and r["result"]["remaining_marks"] == 0, "undo pops mark")

        r = client.request("run_journal", {"path": "C:/definitely/outside.py"})
        ok &= expect(not r["ok"] and r["error"]["type"] == "PermissionError"
                     and r["error"].get("rolled_back") is True,
                     "allow-list refusal is rolled back")

        r = client.request("exec_python", {"code": "raise ValueError('boom')",
                                           "confirm": True})
        ok &= expect(not r["ok"] and "boom" in r["error"]["message"]
                     and r["error"]["rolled_back"] is True,
                     "failing write rolls back")

        # client reconnect: kill the connection, next request must still work
        client.close()
        r = client.request("ping")
        ok &= expect(r["ok"], "client reconnects after drop")

        r = client.request("stop")
        ok &= expect(r["ok"] and r["result"]["stopping"], "stop acknowledged")
        proc.wait(timeout=10)
        ok &= expect(proc.returncode == 0, "bridge exits cleanly on stop")
    finally:
        if proc.poll() is None:
            proc.kill()
        out = proc.stdout.read().decode(errors="replace")
        if out:
            print("--- bridge output ---")
            print(out)
    print("RESULT:", "ALL PASS" if ok else "FAILURES")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
