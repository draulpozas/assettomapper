"""Fences and walls for the GUI, without building: barriers.py --json, run in another process (it works on one map, like
every script of tools/), and the entries the page writes (FENCES, BARRIERS_REMOVE).

No mapcfg here (one server, many maps).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from pyproj import Transformer

import configio
import widthmap
import widths_view
from configio import ConfigError

TOOLS = Path(__file__).resolve().parents[1]
STYLES = ("wood_wire", "block_mesh", "stone_low", "plaster_wall", "concrete_wall", "chain_link", "railing", "hedge")   # barriers.py
OFFSET = (1.0, 10.0)        # m from the asphalt of a segment added by hand
SNAP = 100.0                # m: a clicked point further than this from every road is refused
INPUTS = ("config.py", "network.json", "widths.json", "data/osm/osm.json", "data/osm/buildings.json",
          "data/catastro/buildings.json", "data/osm/barriers.json", "data/osm/power.json")
_CACHE: dict = {}


def _editable(ns: dict, stmts: dict, name: str) -> bool:
    return not (name in ns and (name not in stmts or not stmts[name].plain))


def info(d: Path, mid: str) -> dict:
    """The segments (lat/lon), the FENCES and BARRIERS_REMOVE of the config and the notes of barriers.py."""
    if not (d / "network.json").exists():
        raise ConfigError("no network.json yet: run network.py")
    key = (mid, str(d), tuple((d / f).stat().st_mtime if (d / f).exists() else 0 for f in INPUTS))
    if key not in _CACHE:
        r = subprocess.run([sys.executable, str(TOOLS / "barriers.py"), "--map", mid, "--json"],
                           cwd=TOOLS.parent, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                           creationflags=0x4000 | 0x08000000 if os.name == "nt" else 0)      # BelowNormal, no window
        if r.returncode:
            raise ConfigError("barriers.py failed: " + (r.stderr or r.stdout).strip()[-600:])
        if len(_CACHE) > 20:
            _CACHE.clear()
        _CACHE[key] = json.loads(r.stdout.strip().splitlines()[-1])
    src, ns = configio.load(d / "config.py")
    stmts = configio.scan(src)
    return dict(_CACHE[key], editable=dict(fences=_editable(ns, stmts, "FENCES"), remove=_editable(ns, stmts, "BARRIERS_REMOVE")),
                has_osm_barriers=(d / "data/osm/barriers.json").exists(), styles=list(STYLES))


def _entries(cfg: Path, name: str) -> tuple[dict, list]:
    src, ns = configio.load(cfg)
    stmts = configio.scan(src)
    if not _editable(ns, stmts, name):
        raise ConfigError(f"{name} is code or has comments inside: edit it by hand in config.py")
    return ns, [dict(e) for e in (ns.get(name) or [])]


def _road(d: Path, ns: dict, ends: list, side) -> tuple:
    """(stroke both ends are on, window origin, rows of the ends, row beside `side`, m of `side` from its asphalt)."""
    origin = np.array([ns["WINDOW"]["x0"], ns["WINDOW"]["y0"]], float)
    fwd = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
    local = lambda p: np.array(fwd.transform(float(p[1]), float(p[0]))) - origin      # noqa: E731
    pts = [local(p) for p in ends]
    best = None
    for s in widths_view._network(d, ns):
        near = [np.linalg.norm(s["xy"] - p, axis=1) for p in pts]
        idx = [int(np.argmin(n)) for n in near]
        far = max(float(n[i]) for n, i in zip(near, idx))
        if best is None or far < best[0]:
            best = (far, s, idx)
    if best is None or best[0] > SNAP:
        raise ConfigError(f"the start and the end must be on the same road (within {SNAP:g} m)")
    _, s, (a, b) = best
    if a == b:
        raise ConfigError("the start and the end are the same place of the road")
    f = d / "widths.json"
    measured = json.loads(f.read_text(encoding="utf-8"))["widths"] if f.exists() and ns.get("ROAD_WIDTHS", True) else {}
    hw, _ = widthmap.resolve(s["xy"], s["hw"], measured.get(s["ref"]), list(ns.get("WIDTH_OVERRIDES") or []), origin,
                             ns.get("WIDTH_CLAMP"))
    p = local(side)
    k = int(np.argmin(np.linalg.norm(s["xy"] - p, axis=1)))
    return s, origin, a, b, k, float(np.linalg.norm(s["xy"][k] - p) - hw[k])


def edit(d: Path, body: dict, save) -> dict:
    """'add' a segment of FENCES from three clicks (frm, to, side: lat/lon) and a style; 'del' a FENCES entry; 'remove'
    the automatic segment at a point (at: lat/lon); 'restore' a BARRIERS_REMOVE entry. save = the config writer."""
    cfg = d / "config.py"
    op = body.get("op")
    if op in ("add", "del"):
        ns, entries = _entries(cfg, "FENCES")
        if op == "del":
            i = int(body["i"])
            if not 0 <= i < len(entries):
                raise ConfigError("no such entry of FENCES")
            del entries[i]
            return dict(saved=save(cfg, {"FENCES": entries}))
        style = body.get("style")
        if style not in STYLES:
            raise ConfigError(f"unknown style {style!r}")
        s, origin, a, b, k, dist = _road(d, ns, [body["frm"], body["to"]], body["side"])
        t = s["xy"][min(k + 1, len(s["xy"]) - 1)] - s["xy"][max(k - 1, 0)]
        fwd = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
        p = np.array(fwd.transform(float(body["side"][1]), float(body["side"][0]))) - origin
        side = 1 if np.dot(p - s["xy"][k], [-t[1], t[0]]) > 0 else -1
        off = round(float(np.clip(dist, *OFFSET)), 1)
        utm = lambda i: tuple(round(float(v), 1) for v in s["xy"][i] + origin)          # noqa: E731
        a, b = sorted((a, b))
        # nearest: the road is found by the two points, and the segment is drawn by the styles of barriers.py
        entries.append(dict(road=s["ref"], frm=utm(a), to=utm(b), style=style, sides=(side,), offset=(off, off),
                            gaps=False, brush=False, nearest=True))
        return dict(saved=save(cfg, {"FENCES": entries}), road=s["ref"], offset=off)
    if op in ("remove", "restore"):
        ns, entries = _entries(cfg, "BARRIERS_REMOVE")
        if op == "restore":
            i = int(body["i"])
            if not 0 <= i < len(entries):
                raise ConfigError("no such entry of BARRIERS_REMOVE")
            del entries[i]
        else:
            fwd = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
            x, y = fwd.transform(float(body["at"][1]), float(body["at"][0]))
            entries.append(dict(at=(round(float(x), 1), round(float(y), 1))))
        return dict(saved=save(cfg, {"BARRIERS_REMOVE": entries}))
    raise ConfigError("unknown op")
