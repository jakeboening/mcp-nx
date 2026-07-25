"""NX MCP server — relays MCP tool calls to the NX-side bridge.

Runs where the coding agent runs (e.g. the Mac), speaks MCP over stdio,
and forwards each tool call as one JSON line to the bridge listening
inside NX (see nx_bridge/bridge.py and docs/PROTOCOL.md).

Configuration (environment variables):

  NX_BRIDGE_HOST  bridge host (default 127.0.0.1 — an SSH tunnel endpoint)
  NX_BRIDGE_PORT  bridge port (default 4657)
  NX_MCP_LOG      command log  (default ~/.nx-mcp/commands.log)

Run: python server.py   (the MCP client starts it; see README)
"""

import json
import os
import socket
import time
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

HOST = os.environ.get("NX_BRIDGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("NX_BRIDGE_PORT", "4657"))
LOG_PATH = Path(os.environ.get("NX_MCP_LOG",
                               Path.home() / ".nx-mcp" / "commands.log"))

mcp = FastMCP("nx")


class BridgeClient:
    """One persistent connection to the bridge; reconnects on demand."""

    def __init__(self, host: str, port: int):
        self.host, self.port = host, port
        self._sock: socket.socket | None = None
        self._buf = b""
        self._next_id = 0

    def _connect(self) -> None:
        self.close()
        self._sock = socket.create_connection((self.host, self.port), timeout=10)
        self._sock.settimeout(600.0)

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None
                self._buf = b""

    def _read_line(self) -> bytes:
        while b"\n" not in self._buf:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise ConnectionError("bridge closed the connection")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line

    def request(self, cmd: str, args: dict | None = None) -> dict:
        """Send one command; return the bridge's response envelope."""
        self._next_id += 1
        req = {"id": self._next_id, "cmd": cmd, "args": args or {}}
        payload = (json.dumps(req) + "\n").encode()

        attempts = 2  # a stale connection gets one transparent reconnect
        for attempt in range(1, attempts + 1):
            try:
                if self._sock is None:
                    self._connect()
                self._sock.sendall(payload)
                resp = json.loads(self._read_line())
                break
            except (OSError, ConnectionError) as e:
                self.close()
                if attempt == attempts:
                    raise RuntimeError(
                        f"cannot reach NX bridge at {self.host}:{self.port} "
                        f"({e}). Is the bridge journal running in NX, and is "
                        f"the SSH tunnel up?") from e
        self._log(req, resp)
        return resp

    @staticmethod
    def _log(req: dict, resp: dict) -> None:
        try:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(json.dumps({
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "cmd": req["cmd"], "args": req["args"],
                    "ok": resp.get("ok")}) + "\n")
        except OSError:
            pass


bridge = BridgeClient(HOST, PORT)


def call(cmd: str, **args: Any) -> dict:
    """Relay one command; unwrap the envelope into a tool-friendly dict."""
    resp = bridge.request(cmd, {k: v for k, v in args.items() if v is not None})
    if not resp.get("ok"):
        err = resp.get("error") or {}
        detail = {k: v for k, v in err.items() if k != "type"}
        raise RuntimeError(f"NX error {err.get('type', '?')}: "
                           f"{err.get('message', '')} {detail or ''}".strip())
    result = resp.get("result", {})
    if "undo_mark" in resp and isinstance(result, dict):
        result["undo_mark"] = resp["undo_mark"]
    return result


# --- read tools -------------------------------------------------------------

@mcp.tool()
def nx_ping() -> dict:
    """Check the connection to the live NX session (release, open part count)."""
    return call("ping")


@mcp.tool()
def nx_get_open_parts() -> dict:
    """List the parts currently open in the NX session."""
    return call("get_open_parts")


@mcp.tool()
def nx_get_feature_tree(part: str | None = None) -> dict:
    """Get the feature tree of a part (default: the work part).

    Features are returned in timestamp order with journal_id, type,
    suppression state and parent features.
    """
    return call("get_feature_tree", part=part)


@mcp.tool()
def nx_get_attributes(part: str | None = None, tag: int | None = None) -> dict:
    """Get user attributes of a part, or of one object (pass its tag)."""
    return call("get_attributes", part=part, tag=tag)


@mcp.tool()
def nx_get_parameters(part: str | None = None, filter: str | None = None) -> dict:
    """List expressions/parameters of a part, optionally filtered by name substring."""
    return call("get_parameters", part=part, filter=filter)


@mcp.tool()
def nx_get_bodies(part: str | None = None) -> dict:
    """List the bodies of a part with their tags (needed for nx_measure)."""
    return call("get_bodies", part=part)


@mcp.tool()
def nx_measure(kind: str = "mass", part: str | None = None,
               tags: list[int] | None = None) -> dict:
    """Measure geometry. kind="mass": mass properties (kg/m) of the given
    bodies, default all solids. kind="distance": minimum distance between
    exactly two objects given by tag."""
    return call("measure", kind=kind, part=part, tags=tags)


@mcp.tool()
def nx_get_bom(part: str | None = None, depth: int | None = None) -> dict:
    """Get the assembly component tree (BOM). bom=null means piece part."""
    return call("get_bom", part=part, depth=depth)


# --- write tools ------------------------------------------------------------

@mcp.tool()
def nx_open_part(path: str) -> dict:
    """Open a part file (must be inside the bridge's allowed directories)."""
    return call("open_part", path=path)


@mcp.tool()
def nx_new_part(path: str, units: str = "mm") -> dict:
    """Create a new part file (units: "mm" or "in") and make it the display part."""
    return call("new_part", path=path, units=units)


@mcp.tool()
def nx_set_parameter(name: str, value: str, part: str | None = None) -> dict:
    """Set an expression's formula (e.g. value="25" or "width*2") and update
    the model. Rolls back automatically if the update fails."""
    return call("set_parameter", name=name, value=value, part=part)


@mcp.tool()
def nx_create_block(lengths: list[float], origin: list[float] | None = None,
                    boolean: str = "none", part: str | None = None) -> dict:
    """Create a block feature. lengths=[x,y,z] in part units, origin default
    [0,0,0], boolean: none|unite|subtract|intersect."""
    return call("create_block", lengths=lengths, origin=origin,
                boolean=boolean, part=part)


@mcp.tool()
def nx_create_extrude(feature: str, end: float, start: float = 0.0,
                      boolean: str = "none", part: str | None = None) -> dict:
    """Extrude the curves of an existing feature (pass its journal_id, e.g. a
    sketch like "SKETCH(1)") from start to end along its normal."""
    return call("create_extrude", feature=feature, end=end, start=start,
                boolean=boolean, part=part)


@mcp.tool()
def nx_run_journal(path: str) -> dict:
    """Run a journal .py file (from the allowed directories) inside NX and
    return its printed output."""
    return call("run_journal", path=path)


@mcp.tool()
def nx_exec_python(code: str, confirm: bool = False) -> dict:
    """Escape hatch: run arbitrary NXOpen Python inside NX (requires
    confirm=True). Set a variable `result` in the code to return data.
    `NXOpen`, `theSession` and `resolve_tag(tag)` are predefined."""
    return call("exec_python", code=code, confirm=confirm)


@mcp.tool()
def nx_save_part(part: str | None = None, confirm: bool = False) -> dict:
    """Save a part. Without confirm=True this is a dry run that reports what
    would be saved."""
    return call("save_part", part=part, confirm=confirm)


@mcp.tool()
def nx_close_part(part: str, confirm: bool = False) -> dict:
    """Close a part, discarding unsaved changes (requires confirm=True)."""
    return call("close_part", part=part, confirm=confirm)


@mcp.tool()
def nx_undo() -> dict:
    """Undo the most recent bridge write command (pops the undo-mark stack)."""
    return call("undo")


@mcp.tool()
def nx_stop_bridge(confirm: bool = False) -> dict:
    """Stop the NX-side bridge (requires confirm=True). In GUI mode this
    returns control of the NX user interface to the user."""
    if not confirm:
        raise RuntimeError("stopping the bridge disconnects all tools; "
                           "pass confirm=True")
    return call("stop")


if __name__ == "__main__":
    mcp.run()
