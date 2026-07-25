"""NX-side bridge for the NX MCP server.

This file is an NX journal — it must run INSIDE an NX session:

  headless:  start_bridge.cmd   (wraps run_journal.exe)
  GUI:       Tools > Journal > Play bridge.py
             NOTE: the NX UI is blocked while the bridge is serving;
             send the "stop" command to get it back.

It listens on a TCP port and speaks the newline-delimited JSON protocol
documented in docs/PROTOCOL.md. All NXOpen calls happen on the journal
thread (NXOpen is not thread-safe), so the listener is single-threaded
and serves one client at a time — the MCP server is that client.

Configuration (environment variables, read at start):

  NX_BRIDGE_PORT          listen port                     (default 4657)
  NX_BRIDGE_BIND          bind address                    (default 127.0.0.1)
  NX_BRIDGE_ALLOWED_DIRS  ";"-separated dirs for parts/journals
                                                (default %USERPROFILE%\\nxwork)
  NX_BRIDGE_LOG           command log file  (default %USERPROFILE%\\mpc-nx\\bridge.log)

Kept as a single file on purpose: NX journals are executed as one script,
and a single file keeps install/registration trivial.
"""

import contextlib
import datetime
import io
import json
import os
import socket
import sys
import traceback

import NXOpen
import NXOpen.Features
import NXOpen.Assemblies

PROTOCOL_VERSION = 1

HOME = os.path.expanduser("~")
PORT = int(os.environ.get("NX_BRIDGE_PORT", "4657"))
BIND = os.environ.get("NX_BRIDGE_BIND", "127.0.0.1")
ALLOWED_DIRS = [
    os.path.normcase(os.path.realpath(d.strip()))
    for d in os.environ.get("NX_BRIDGE_ALLOWED_DIRS",
                            os.path.join(HOME, "nxwork")).split(";")
    if d.strip()
]
LOG_PATH = os.environ.get("NX_BRIDGE_LOG",
                          os.path.join(HOME, "mpc-nx", "bridge.log"))

theSession = NXOpen.Session.GetSession()

# ---------------------------------------------------------------------------
# dispatcher infrastructure
# ---------------------------------------------------------------------------

_handlers = {}       # cmd name -> (fn, is_write, needs_confirm)
_object_cache = {}   # tag -> NXOpen object, filled as objects are enumerated
_undo_marks = []     # [(mark_id, cmd)] for successful write commands


def command(name, write=False, confirm=False):
    def deco(fn):
        _handlers[name] = (fn, write, confirm)
        return fn
    return deco


def log_line(record):
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")
    except Exception:
        pass  # logging must never take the bridge down


def check_allowed(path):
    """Return the real path, or raise if outside the allow-listed dirs."""
    real = os.path.normcase(os.path.realpath(path))
    for d in ALLOWED_DIRS:
        if real == d or real.startswith(d + os.sep):
            return real
    raise PermissionError("path %r is outside the allowed directories %s"
                          % (path, ALLOWED_DIRS))


def cache_obj(obj):
    try:
        _object_cache[int(obj.Tag)] = obj
    except Exception:
        pass
    return obj


def resolve_tag(tag):
    tag = int(tag)
    if tag in _object_cache:
        return _object_cache[tag]
    try:
        return NXOpen.TaggedObjectManager.GetTaggedObject(tag)
    except Exception:
        raise KeyError("tag %d is not known to this session; enumerate "
                       "objects first (get_bodies, get_feature_tree, ...)" % tag)


def resolve_part(args, key="part"):
    """Part by leaf name or full path; default: the work part."""
    name = (args or {}).get(key)
    parts = [cache_obj(p) for p in theSession.Parts]
    if not name:
        work = theSession.Parts.Work
        if work is None:
            raise ValueError("no work part is set; open a part or pass %r" % key)
        return work
    wanted = str(name).lower()
    stem = os.path.splitext(os.path.basename(wanted))[0]
    for p in parts:
        if p.Leaf.lower() in (wanted, stem) \
                or os.path.normcase(p.FullPath) == os.path.normcase(str(name)):
            return p
    raise ValueError("part %r is not open (open parts: %s)"
                     % (name, [p.Leaf for p in parts]))


def resolve_feature(part, ident):
    """Feature by journal identifier or displayed name (e.g. 'SKETCH(1)')."""
    wanted = str(ident).lower()
    for f in part.Features:
        cache_obj(f)
        names = [f.JournalIdentifier]
        try:
            names.append(f.GetFeatureName())
        except Exception:
            pass
        if any(n.lower() == wanted for n in names):
            return f
    raise ValueError("feature %r not found in %s" % (ident, part.Leaf))


def part_info(p):
    info = {"tag": int(p.Tag), "leaf": p.Leaf, "full_path": p.FullPath}
    try:
        info["modified"] = bool(p.IsModified)
    except Exception:
        pass
    try:
        work = theSession.Parts.Work
        info["is_work_part"] = work is not None and work.Tag == p.Tag
    except Exception:
        pass
    return info


def feature_ref(f):
    cache_obj(f)
    return {"tag": int(f.Tag), "journal_id": f.JournalIdentifier}


BOOLEAN_TYPES = {
    "none": NXOpen.Features.Feature.BooleanType.Create,
    "unite": NXOpen.Features.Feature.BooleanType.Unite,
    "subtract": NXOpen.Features.Feature.BooleanType.Subtract,
    "intersect": NXOpen.Features.Feature.BooleanType.Intersect,
}

# ---------------------------------------------------------------------------
# read commands
# ---------------------------------------------------------------------------

@command("ping")
def cmd_ping(args):
    try:
        release = theSession.FullReleaseNumber
    except Exception:
        release = "?"
    try:
        batch = bool(theSession.IsBatch)
    except Exception:
        batch = None
    return {"pong": True, "protocol": PROTOCOL_VERSION, "nx_release": release,
            "batch_mode": batch, "python": sys.version.split()[0],
            "open_part_count": len(list(theSession.Parts)),
            "allowed_dirs": ALLOWED_DIRS}


@command("get_open_parts")
def cmd_get_open_parts(args):
    return {"parts": [part_info(cache_obj(p)) for p in theSession.Parts]}


@command("get_feature_tree")
def cmd_get_feature_tree(args):
    part = resolve_part(args)
    feats = []
    for f in part.Features:
        item = feature_ref(f)
        try:
            item["name"] = f.GetFeatureName()
        except Exception:
            item["name"] = f.Name
        for attr, key in (("FeatureType", "type"), ("Timestamp", "timestamp"),
                          ("Suppressed", "suppressed")):
            try:
                item[key] = getattr(f, attr)
            except Exception:
                pass
        try:
            item["parents"] = [p.JournalIdentifier for p in f.GetParents()]
        except Exception:
            item["parents"] = []
        feats.append(item)
    feats.sort(key=lambda x: x.get("timestamp", 0))
    return {"part": part.Leaf, "features": feats}


def _attribute_value(a):
    t = str(getattr(a, "Type", ""))
    field = {"Boolean": "BooleanValue", "Integer": "IntegerValue",
             "Real": "RealValue", "Time": "TimeValue"}.get(
        t.split(".")[-1], "StringValue")
    try:
        return getattr(a, field)
    except Exception:
        return None


@command("get_attributes")
def cmd_get_attributes(args):
    part = resolve_part(args)
    obj = resolve_tag(args["tag"]) if (args or {}).get("tag") else part
    attrs = [{"title": a.Title, "type": str(getattr(a, "Type", "?")).split(".")[-1],
              "value": _attribute_value(a)}
             for a in obj.GetUserAttributes()]
    return {"part": part.Leaf, "tag": int(obj.Tag), "attributes": attrs}


def _formula(exp):
    try:
        return exp.GetFormula()
    except Exception:
        return exp.RightHandSide


@command("get_parameters")
def cmd_get_parameters(args):
    part = resolve_part(args)
    flt = ((args or {}).get("filter") or "").lower()
    out = []
    for exp in part.Expressions:
        cache_obj(exp)
        if flt and flt not in exp.Name.lower():
            continue
        item = {"tag": int(exp.Tag), "name": exp.Name, "type": exp.Type,
                "formula": _formula(exp)}
        try:
            item["value"] = exp.Value if exp.Type == "Number" else exp.StringValue
        except Exception:
            item["value"] = None
        try:
            item["units"] = exp.Units.Name if exp.Units else None
        except Exception:
            item["units"] = None
        out.append(item)
    return {"part": part.Leaf, "expressions": out}


@command("get_bodies")
def cmd_get_bodies(args):
    part = resolve_part(args)
    bodies = []
    for b in part.Bodies:
        cache_obj(b)
        bodies.append({"tag": int(b.Tag), "name": b.Name,
                       "is_solid": bool(b.IsSolidBody),
                       "is_sheet": bool(b.IsSheetBody)})
    return {"part": part.Leaf, "bodies": bodies}


def _uf_mass_props(body_tag):
    """UF_MODL_ask_mass_props_3d for one solid body, SI units (kg, m).

    The exact Python wrapper arity is verified live on first use — the
    docstring could not be introspected outside a session.
    """
    import NXOpen.UF
    uf = NXOpen.UF.UFSession.GetUFSession()
    acc = [0.99] + [0.0] * 10
    last_err = None
    for call in (
        lambda: uf.Modl.AskMassProps3d([body_tag], 1, 1, 4, 0.0, 1, acc),
        lambda: uf.Modl.AskMassProps3d([body_tag], 1, 4, 0.0, 1, acc),
    ):
        try:
            res = call()
            break
        except TypeError as e:
            last_err = e
    else:
        raise TypeError("AskMassProps3d arity mismatch: %s" % last_err)
    mp = res[0] if isinstance(res, tuple) else res
    return {"tag": int(body_tag),
            "surface_area_m2": mp[0], "volume_m3": mp[1], "mass_kg": mp[2],
            "center_of_mass_m": list(mp[3:6]),
            "moments_of_inertia_centroidal": list(mp[12:15]),
            "density_kg_m3": mp[46]}


@command("measure")
def cmd_measure(args):
    part = resolve_part(args)
    kind = (args or {}).get("kind", "mass")
    objs = [resolve_tag(t) for t in ((args or {}).get("tags") or [])]

    if kind == "mass":
        if not objs:
            objs = [cache_obj(b) for b in part.Bodies if b.IsSolidBody]
        if not objs:
            raise ValueError("no solid bodies to measure in %s" % part.Leaf)
        return {"kind": "mass",
                "results": [_uf_mass_props(int(o.Tag)) for o in objs]}

    if kind == "distance":
        if len(objs) != 2:
            raise ValueError("distance measure needs exactly 2 tags")
        unit = part.UnitCollection.GetBase("Length")
        m = part.MeasureManager.NewDistance(unit, objs[0], objs[1])
        value = m.Value
        with contextlib.suppress(Exception):
            m.Dispose()
        return {"kind": "distance", "value": value, "units": unit.Name}

    raise ValueError("unknown measure kind %r (use mass|distance)" % kind)


def _bom_node(comp, depth):
    cache_obj(comp)
    node = {"tag": int(comp.Tag), "name": comp.DisplayName}
    try:
        proto = comp.Prototype
        node["part"] = getattr(getattr(proto, "OwningPart", proto), "Leaf", None)
    except Exception:
        node["part"] = None
    with contextlib.suppress(Exception):
        node["suppressed"] = bool(comp.IsSuppressed)
    if depth > 0:
        try:
            node["children"] = [_bom_node(c, depth - 1)
                                for c in comp.GetChildren()]
        except Exception:
            node["children"] = []
    return node


@command("get_bom")
def cmd_get_bom(args):
    part = resolve_part(args)
    depth = int((args or {}).get("depth", 99))
    root = part.ComponentAssembly.RootComponent
    if root is None:
        return {"part": part.Leaf, "bom": None}
    return {"part": part.Leaf, "bom": _bom_node(root, depth)}


@command("undo")
def cmd_undo(args):
    if not _undo_marks:
        raise ValueError("no bridge undo marks on the stack")
    mark, name = _undo_marks.pop()
    theSession.UndoToMark(mark, name)
    return {"undone_to": name, "remaining_marks": len(_undo_marks)}


@command("stop")
def cmd_stop(args):
    return {"stopping": True}


# ---------------------------------------------------------------------------
# write commands (dispatcher adds undo mark + rollback-on-error)
# ---------------------------------------------------------------------------

@command("open_part", write=True)
def cmd_open_part(args):
    path = check_allowed(args["path"])
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    try:
        base, _load_status = theSession.Parts.OpenBaseDisplay(path)
    except Exception:
        base, _load_status = theSession.Parts.Open(path)
    return {"part": part_info(cache_obj(base))}


@command("new_part", write=True)
def cmd_new_part(args):
    path = check_allowed(args["path"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    units = (NXOpen.BasePart.Units.Inches
             if (args or {}).get("units", "mm") in ("in", "inch", "inches")
             else NXOpen.BasePart.Units.Millimeters)
    part = theSession.Parts.NewDisplay(path, units)
    return {"part": part_info(cache_obj(part))}


@command("set_parameter", write=True)
def cmd_set_parameter(args, undo_mark=None):
    part = resolve_part(args)
    name, value = args["name"], args["value"]
    exp = None
    for e in part.Expressions:
        if e.Name.lower() == str(name).lower():
            exp = e
            break
    if exp is None:
        raise ValueError("expression %r not found in %s" % (name, part.Leaf))
    old = _formula(exp)
    exp.SetFormula(str(value))
    n_errors = theSession.UpdateManager.DoUpdate(undo_mark)
    if n_errors:
        raise RuntimeError("model update failed with %d error(s) after "
                           "setting %s = %s" % (n_errors, name, value))
    return {"part": part.Leaf, "name": exp.Name, "old_formula": old,
            "new_formula": _formula(exp), "update_errors": n_errors}


@command("create_block", write=True)
def cmd_create_block(args):
    part = resolve_part(args)
    ox, oy, oz = (args or {}).get("origin", [0.0, 0.0, 0.0])
    lx, ly, lz = args["lengths"]
    builder = part.Features.CreateBlockFeatureBuilder(None)
    try:
        builder.SetOriginAndLengths(
            NXOpen.Point3d(float(ox), float(oy), float(oz)),
            str(lx), str(ly), str(lz))
        builder.BooleanOption.Type = BOOLEAN_TYPES[(args or {}).get("boolean", "none")]
        feat = builder.CommitFeature()
    finally:
        builder.Destroy()
    result = {"part": part.Leaf, "feature": feature_ref(feat)}
    with contextlib.suppress(Exception):
        result["bodies"] = [int(cache_obj(b).Tag) for b in feat.GetBodies()]
    return result


@command("create_extrude", write=True)
def cmd_create_extrude(args):
    part = resolve_part(args)
    seed_feature = resolve_feature(part, args["feature"])
    builder = part.Features.CreateExtrudeBuilder(None)
    try:
        section = part.Sections.CreateSection(0.0095, 0.01, 0.5)
        builder.Section = section
        rule = part.ScRuleFactory.CreateRuleCurveFeature([seed_feature])
        section.AddToSection([rule], None, None, None,
                             NXOpen.Point3d(0.0, 0.0, 0.0),
                             NXOpen.Section.Mode.Create)
        builder.Limits.StartExtend.Value.SetFormula(str((args or {}).get("start", 0)))
        builder.Limits.EndExtend.Value.SetFormula(str(args["end"]))
        builder.BooleanOperation.Type = BOOLEAN_TYPES[(args or {}).get("boolean", "none")]
        feat = builder.CommitFeature()
    finally:
        builder.Destroy()
    return {"part": part.Leaf, "feature": feature_ref(feat)}


@command("run_journal", write=True)
def cmd_run_journal(args):
    path = check_allowed(args["path"])
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    with open(path, "r", encoding="utf-8-sig") as f:
        src = f.read()
    buf = io.StringIO()
    ns = {"__name__": "__main__", "__file__": path}
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        exec(compile(src, path, "exec"), ns)
    return {"path": path, "output": buf.getvalue()}


@command("exec_python", write=True, confirm=True)
def cmd_exec_python(args):
    """Escape hatch: run arbitrary NXOpen Python. Set `result` to return data."""
    buf = io.StringIO()
    ns = {"NXOpen": NXOpen, "theSession": theSession,
          "resolve_tag": resolve_tag, "result": None}
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        exec(args["code"], ns)
    res = ns.get("result")
    try:
        json.dumps(res)
    except (TypeError, ValueError):
        res = repr(res)
    return {"output": buf.getvalue(), "result": res}


@command("save_part", write=True)
def cmd_save_part(args):
    part = resolve_part(args)
    if not (args or {}).get("confirm"):
        return {"dry_run": True, "would_save": part_info(part)}
    check_allowed(part.FullPath)
    status = part.Save(NXOpen.BasePart.SaveComponents.TrueValue,
                       NXOpen.BasePart.CloseAfterSave.FalseValue)
    with contextlib.suppress(Exception):
        status.Dispose()
    return {"saved": part.FullPath}


@command("close_part", write=True, confirm=True)
def cmd_close_part(args):
    part = resolve_part(args)
    leaf = part.Leaf
    part.Close(NXOpen.BasePart.CloseWholeTree.TrueValue,
               NXOpen.BasePart.CloseModified.CloseModified, None)
    _object_cache.clear()  # tags from the closed part are now dangling
    return {"closed": leaf}


# ---------------------------------------------------------------------------
# dispatcher and server loop
# ---------------------------------------------------------------------------

def dispatch(cmd, args):
    """Run one command with the uniform write guardrails. Returns (response
    fields to merge into the envelope)."""
    fn, is_write, needs_confirm = _handlers[cmd]
    if needs_confirm and not (args or {}).get("confirm"):
        raise PermissionError("%s is destructive; pass confirm=true" % cmd)

    mark = None
    if is_write:
        with contextlib.suppress(Exception):
            mark = theSession.SetUndoMark(
                NXOpen.Session.MarkVisibility.Visible, "nx_bridge %s" % cmd)
    try:
        kwargs = {"undo_mark": mark} if fn.__code__.co_argcount > 1 else {}
        result = fn(args, **kwargs)
    except Exception:
        if mark is not None:
            rolled_back = True
            try:
                theSession.UndoToMark(mark, None)
            except Exception:
                rolled_back = False
            raise BridgeError(traceback.format_exc(), rolled_back)
        raise
    out = {"result": result}
    if mark is not None:
        _undo_marks.append((mark, cmd))
        out["undo_mark"] = int(mark)
    return out


class BridgeError(Exception):
    def __init__(self, tb, rolled_back):
        super().__init__(tb)
        self.rolled_back = rolled_back


def handle_line(line):
    """One request line -> (response dict, stop flag)."""
    started = datetime.datetime.now()
    req_id, cmd, args, ok = None, "?", {}, False
    try:
        req = json.loads(line)
        req_id, cmd = req.get("id"), req.get("cmd")
        args = req.get("args") or {}
        if cmd not in _handlers:
            raise ValueError("unknown command %r (known: %s)"
                             % (cmd, sorted(_handlers)))
        resp = {"id": req_id, "ok": True}
        resp.update(dispatch(cmd, args))
        ok = True
    except BridgeError as e:
        cause = e.args[0].strip().splitlines()[-1]
        etype, _, msg = cause.partition(": ")
        resp = {"id": req_id, "ok": False,
                "error": {"type": etype, "message": msg,
                          "rolled_back": e.rolled_back},
                "traceback": e.args[0]}
    except Exception as e:
        resp = {"id": req_id, "ok": False,
                "error": {"type": type(e).__name__, "message": str(e)},
                "traceback": traceback.format_exc()}
    log_line({"ts": started.isoformat(), "cmd": cmd, "args": args, "ok": ok,
              "ms": round((datetime.datetime.now() - started)
                          .total_seconds() * 1000, 1)})
    return resp, (cmd == "stop" and ok)


def serve():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((BIND, PORT))
    srv.listen(1)
    srv.settimeout(1.0)
    banner = {"event": "bridge_listening", "bind": BIND, "port": PORT,
              "allowed_dirs": ALLOWED_DIRS}
    log_line(dict(banner, ts=datetime.datetime.now().isoformat()))
    print("nx_bridge: listening on %s:%d" % (BIND, PORT))

    stop = False
    while not stop:
        try:
            conn, _addr = srv.accept()
        except socket.timeout:
            continue
        with conn:
            conn.settimeout(600.0)
            buf = b""
            while not stop:
                try:
                    chunk = conn.recv(65536)
                except (socket.timeout, ConnectionError):
                    break
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line.strip():
                        continue
                    resp, stop = handle_line(line.decode("utf-8"))
                    try:
                        conn.sendall((json.dumps(resp, default=str) + "\n")
                                     .encode("utf-8"))
                    except ConnectionError:
                        break
                    if stop:
                        break
    srv.close()
    log_line({"ts": datetime.datetime.now().isoformat(),
              "event": "bridge_stopped"})
    print("nx_bridge: stopped")


if __name__ == "__main__":
    serve()
