# NX MCP Bridge

Gives an MCP-capable coding agent (VS Code, Claude Code, …) live two-way
access to a running Siemens NX session: inspect and modify CAD models, run
journals, query part data — through the NX Open API.

```
┌────────────── Mac ──────────────┐        ┌───────── Windows NX machine ────────────┐
│ VS Code / agent                 │        │  NX 2506                                 │
│   │  MCP (stdio)                │  SSH   │    │ NXOpen (in-process)                 │
│   ▼                             │ tunnel │    ▼                                     │
│ mcp_server/server.py ── TCP ────┼────────┼─► nx_bridge/bridge.py (journal)          │
│                     127.0.0.1:4657       │    listens on 127.0.0.1:4657             │
└─────────────────────────────────┘        └──────────────────────────────────────────┘
```

NXOpen only sees the live session from code running *inside* the NX process,
so the system has two halves talking a tiny JSON protocol
([docs/PROTOCOL.md](docs/PROTOCOL.md)):

- **`nx_bridge/bridge.py`** — an NX journal (single file by design; journals
  are executed as one script). Runs inside NX, serves the protocol.
- **`mcp_server/server.py`** — a FastMCP stdio server that relays each MCP
  tool call as one protocol command.

## Setup — Windows side (NX machine)

One-time, in PowerShell (adjust the raw URL once the repo is published):

```powershell
irm https://raw.githubusercontent.com/<you>/mpc-nx/main/install/install.ps1 | iex
```

The installer finds NX, repairs the stale `UGII_BASE_DIR`, clones/updates the
repo to `%USERPROFILE%\nx_mcp\repo`, creates the allow-listed work dir
`%USERPROFILE%\nxwork`, and sets the `NX_BRIDGE_*` env vars.

Then verify (needs an NX license, i.e. VPN to the license servers):

```powershell
powershell -ExecutionPolicy Bypass -File $HOME\nx_mcp\repo\install\selftest.ps1
```

Start the bridge:

- **Headless** (no NX window, good for automation):
  `%USERPROFILE%\nx_mcp\repo\nx_bridge\start_bridge.cmd` — holds a batch NX
  session open until the bridge gets a `stop` command.
- **Inside the NX GUI** (operates on what the user has open): NX menu
  **Tools > Journal > Play**, pick `nx_bridge\bridge.py`. The NX UI is
  blocked while the bridge serves (NXOpen is single-threaded); the
  `nx_stop_bridge` tool returns control.

## Setup — Mac side (agent machine)

```bash
cd ~/src/mpc-nx
python3 -m venv .venv && .venv/bin/pip install -r mcp_server/requirements.txt
scripts/nx-tunnel.sh          # forward 4657 over the persistent SSH connection
```

VS Code reads [.vscode/mcp.json](.vscode/mcp.json) (already in the repo) and
starts the MCP server on demand. For other clients, the server command is
`.venv/bin/python mcp_server/server.py` (stdio), env `NX_BRIDGE_HOST`/`_PORT`.

If SSH TCP forwarding is unavailable, run the bridge with
`NX_BRIDGE_BIND=0.0.0.0` on Windows and point `NX_BRIDGE_HOST` at the NX
machine's LAN address (trusted LAN only — the port is unauthenticated).

## Tools

Read: `nx_ping`, `nx_get_open_parts`, `nx_get_feature_tree`,
`nx_get_attributes`, `nx_get_parameters`, `nx_get_bodies`, `nx_measure`
(mass/distance), `nx_get_bom`.

Write: `nx_open_part`, `nx_new_part`, `nx_set_parameter`, `nx_create_block`,
`nx_create_extrude`, `nx_run_journal`, `nx_exec_python`, `nx_save_part`,
`nx_close_part`, `nx_undo`, `nx_stop_bridge`.

Argument and result shapes: [docs/PROTOCOL.md](docs/PROTOCOL.md).

### Guardrails

- Every write command gets an **undo mark**; failures **roll back
  automatically**; `nx_undo` pops back through successful writes.
- `nx_save_part` is a **dry run** unless `confirm=True`; `nx_exec_python`,
  `nx_close_part`, `nx_stop_bridge` refuse without `confirm=True`.
- File paths (parts, journals) must be inside **`NX_BRIDGE_ALLOWED_DIRS`**.
- Every command is logged on both sides:
  `%USERPROFILE%\nx_mcp\bridge.log` (Windows) and `~/.nx-mcp/commands.log` (Mac).

## Example interaction

> **User:** "What features are in the open part, and how heavy is it?"

1. Agent calls `nx_get_feature_tree` → `{"part": "bracket", "features":
   [{"journal_id": "SKETCH(1)", ...}, {"journal_id": "EXTRUDE(2)", ...}]}`
2. Agent calls `nx_measure` with `kind="mass"` → `{"results":
   [{"mass_kg": 0.42, "volume_m3": 5.4e-05, ...}]}`

> **User:** "Make the base plate 5 mm thicker."

1. `nx_get_parameters` with `filter="thick"` → finds `plate_thickness = 12`
2. `nx_set_parameter` `name="plate_thickness", value="17"` → model updates,
   undo mark returned (a failed update would roll back automatically).
3. `nx_save_part` → dry run report; agent asks the user, then repeats with
   `confirm=True`.

## Development

- `tests/test_pipeline.py` runs the real bridge + real MCP client code
  against a stubbed NXOpen (`tests/stubs/`) — verifies protocol, guardrails,
  reconnect, undo stack without an NX license: `.venv/bin/python
  tests/test_pipeline.py`
- `docs/nxopen-reference/` holds API signatures introspected from the NX 2506
  installation (member lists, docstrings, UF mass-props layout) — the source
  of truth this bridge was written against.
- `scripts/nx-ssh.sh` / `nx-push.sh` / `nx-tunnel.sh` — persistent-SSH helpers
  for the Windows machine (scp/sftp are broken on its sshd; push uses base64).

## Known constraints

- **License**: NX (even `run_journal.exe`) needs to reach the license
  servers in `SPLM_LICENSE_SERVER` → the corporate VPN must be up on the
  Windows machine. Otherwise it fails with
  `failed to initialize UFUN 949804`.
- **Teamcenter**: not connected yet. `run_journal -pim` exists for TC-managed
  sessions later; native-file mode is what's implemented today.
- A few NXOpen calls could not be exercised without a license (UF
  `AskMassProps3d` wrapper arity, extrude section building, `NewDisplay` in
  batch mode, `Component.Prototype` fallback) — they follow the introspected
  signatures and carry runtime fallbacks, but the first live run
  (`install/selftest.ps1`, then the read tools) should confirm them.
