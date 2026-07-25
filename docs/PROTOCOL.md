# NX bridge wire protocol

One TCP connection, newline-delimited JSON (UTF-8). One request line in, one
response line out, strictly in order. The MCP server is the only intended
client; it holds a single connection and reconnects if it drops.

Protocol version: **1** (reported by `ping`).

## Envelope

Request:

```json
{"id": 42, "cmd": "get_parameters", "args": {"part": "bracket"}}
```

Response (success):

```json
{"id": 42, "ok": true, "result": {...}, "undo_mark": 7}
```

Response (failure):

```json
{"id": 42, "ok": false,
 "error": {"type": "ValueError", "message": "...", "rolled_back": true},
 "traceback": "..."}
```

- `id` is echoed back verbatim; the client generates it.
- `undo_mark` appears only on successful **write** commands (see below).
- On a failed write command the bridge rolls the model back to the undo mark
  it created before the command ran; `error.rolled_back` says whether that
  rollback succeeded.

## Conventions (all commands follow these)

- **Part selection** — every part-scoped command takes an optional `part`
  argument: leaf name (`"bracket"`) or full path. Omitted → the current work
  part.
- **Object references** — the bridge returns NX objects as
  `{"tag": <int>, ...}` dicts and accepts them back as plain integer tags
  (`tag` / `tags` arguments). Tags are stable within one NX session only.
- **Write commands** — automatically get an undo mark before running (its id
  is returned in the envelope, and `undo` pops back through them). Failed
  writes are rolled back automatically.
- **Confirmation** — commands marked *confirm* refuse to run unless
  `args.confirm == true`. Calling `save_part` without `confirm` returns a dry
  run description instead of saving.
- **Allow-list** — every argument that names a file path is rejected unless
  the resolved path is inside `NX_BRIDGE_ALLOWED_DIRS`.
- Lengths are in the part's base length unit unless a field name says
  otherwise; mass properties are always kg/m (SI).

## Commands

Read:

| cmd | args | result (shape) |
|---|---|---|
| `ping` | – | `{pong, protocol, nx_release, batch_mode, open_part_count, allowed_dirs}` |
| `get_open_parts` | – | `{parts: [{tag, leaf, full_path, modified, is_work_part}]}` |
| `get_feature_tree` | `part?` | `{part, features: [{tag, journal_id, name, type, timestamp, suppressed, parents: [journal_id]}]}` |
| `get_attributes` | `part?`, `tag?` (default: the part itself) | `{part, tag, attributes: [{title, type, value}]}` |
| `get_parameters` | `part?`, `filter?` (substring) | `{part, expressions: [{tag, name, formula, type, value, units}]}` |
| `get_bodies` | `part?` | `{part, bodies: [{tag, name, is_solid, is_sheet}]}` |
| `measure` | `part?`, `kind: "mass"\|"distance"`, `tags?` (mass: default all solids; distance: exactly 2) | mass → `{kind, results: [{tag, surface_area_m2, volume_m3, mass_kg, center_of_mass_m}]}`; distance → `{kind, value, units}` |
| `get_bom` | `part?`, `depth?` | `{part, bom: {tag, name, part, suppressed, children: [...]}}` (`bom: null` for piece parts) |
| `undo` | – | `{undone_to, remaining_marks}` |
| `stop` | – | `{stopping: true}` (bridge exits after replying) |

Write (undo mark automatic; *confirm* where marked):

| cmd | args | result |
|---|---|---|
| `open_part` | `path` (allow-listed) | `{part: {tag, leaf, full_path, ...}}` |
| `new_part` | `path` (allow-listed), `units: "mm"\|"in"` | `{part: {...}}` |
| `set_parameter` | `part?`, `name`, `value` | `{part, name, old_formula, new_formula, update_errors}` |
| `create_block` | `part?`, `origin: [x,y,z]?`, `lengths: [lx,ly,lz]`, `boolean?` | `{part, feature: {tag, journal_id}, bodies: [tag]}` |
| `create_extrude` | `part?`, `feature` (journal_id of curve/sketch feature), `start?`, `end`, `boolean?` | `{part, feature: {tag, journal_id}}` |
| `run_journal` | `path` (allow-listed) | `{path, output}` |
| `exec_python` | `code`, *confirm* | `{output, result}` (`result` = the `result` variable if the code sets one) |
| `save_part` | `part?`, *confirm* | without confirm: `{dry_run: true, would_save}`; with: `{saved}` |
| `close_part` | `part?`, *confirm* | `{closed}` |

`boolean` is one of `"none"` (default), `"unite"`, `"subtract"`, `"intersect"`.

## Versioning rule

Additive changes only (new commands, new optional args, new result fields) —
bump `protocol` only when an existing field changes meaning. Client and bridge
compare versions in `ping`.
