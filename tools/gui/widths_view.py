"""Road widths for the GUI: what the build will use along each road of network.json, and the corrections of the
config (WIDTH_OVERRIDES). widths.json is only read: corrections go in config.py, so measuring again keeps them.

No mapcfg here (one server, many maps): the rule is widthmap.resolve, the same one the build uses.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pyproj import Transformer

import configio
import widthmap
from configio import ConfigError

W_RANGE = (2.0, 20.0)       # m: widths accepted in a correction
SNAP = 100.0                # m: a clicked point further than this from every road is refused (widthmap ignores it)


def _network(d: Path, ns: dict) -> list[dict]:
    """Strokes of network.json with xy local to the window of the config, ref, class and default half-width."""
    f = d / "network.json"
    if not f.exists():
        raise ConfigError("no network.json yet: run network.py")
    data = json.loads(f.read_text(encoding="utf-8"))
    off = (data["window"]["x0"] - ns["WINDOW"]["x0"], data["window"]["y0"] - ns["WINDOW"]["y0"])
    return [dict(ref=s["ref"], cls=s["cls"], hw=data["sections"][s["cls"]]["hw"], xy=np.asarray(s["pts"], float) + off)
            for s in data["strokes"]]


def _latlon(ns: dict):
    inv = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
    ox, oy = ns["WINDOW"]["x0"], ns["WINDOW"]["y0"]

    def ll(xy):
        a = np.atleast_2d(np.asarray(xy, float))
        lon, lat = inv.transform(a[:, 0] + ox, a[:, 1] + oy)
        return [[round(float(q), 6), round(float(p), 6)] for q, p in zip(lat, lon)]
    return ll


def info(d: Path, ns: dict, stmts: dict) -> dict:
    """Stretches of constant width per road (width in m, where it comes from) and the corrections of the config."""
    strokes = _network(d, ns)
    ll = _latlon(ns)
    origin = np.array([ns["WINDOW"]["x0"], ns["WINDOW"]["y0"]], float)
    on = ns.get("ROAD_WIDTHS", True)
    f = d / "widths.json"
    measured = json.loads(f.read_text(encoding="utf-8"))["widths"] if f.exists() else {}
    over = list(ns.get("WIDTH_OVERRIDES") or [])
    applies = [False] * len(over)
    out = []
    for s in strokes:
        hw, src = widthmap.resolve(s["xy"], s["hw"], measured.get(s["ref"]) if on else None, over, origin,
                                   ns.get("WIDTH_CLAMP"))
        key = np.column_stack([np.round(hw * 2, 1), src])
        cuts = [0, *(np.flatnonzero(np.any(key[1:] != key[:-1], axis=1)) + 1).tolist(), len(hw)]
        segs = []
        for a, b in zip(cuts[:-1], cuts[1:]):
            i = np.arange(a, min(b + 1, len(hw)))                  # one more point: no gaps between stretches
            i = np.unique(np.r_[i[::5], i[-1]])
            n = int(src[a]) - 2
            if n >= 0:
                applies[n] = True
            seg = s["xy"][a:b]
            segs.append(dict(w=float(key[a, 0]), src="class" if src[a] == 0 else "measured" if src[a] == 1 else "manual",
                             n=n if n >= 0 else None, km=round(float(np.linalg.norm(np.diff(seg, axis=0), axis=1).sum()) / 1000, 2),
                             pts=ll(s["xy"][i])))
        out.append(dict(ref=s["ref"], default=round(2 * s["hw"], 2), segments=segs))
    corrections = []
    for n, o in enumerate(over):
        p = ll(np.array([o["frm"], o["to"]], float) - origin)
        corrections.append(dict(i=n, road=o.get("road", ""), width=o.get("width"), frm=p[0], to=p[1], applies=applies[n]))
    editable = not ("WIDTH_OVERRIDES" in ns and ("WIDTH_OVERRIDES" not in stmts or not stmts["WIDTH_OVERRIDES"].plain))
    return dict(strokes=out, corrections=corrections, editable=editable, on=bool(on), measured=f.exists(),
                clamp=ns.get("WIDTH_CLAMP"), png=(d / "out" / "widths.png").exists(),
                stale=f.exists() and f.stat().st_mtime < (d / "network.json").stat().st_mtime)


def _width(raw):
    if raw in (None, ""):
        return None
    try:
        w = float(str(raw).replace(",", "."))
    except ValueError:
        raise ConfigError("width: not a number (empty = the width of the road class)") from None
    if not W_RANGE[0] <= w <= W_RANGE[1]:
        raise ConfigError(f"width: between {W_RANGE[0]:g} and {W_RANGE[1]:g} m")
    return w


def edit(d: Path, body: dict, save) -> dict:
    """WIDTH_OVERRIDES: 'add' a correction between two clicked points (lat/lon), change the width of one ('set') or
    delete it ('del'). save = the config writer."""
    cfg = d / "config.py"
    src, ns = configio.load(cfg)
    stmts = configio.scan(src)
    if "WIDTH_OVERRIDES" in ns and ("WIDTH_OVERRIDES" not in stmts or not stmts["WIDTH_OVERRIDES"].plain):
        raise ConfigError("WIDTH_OVERRIDES is code or has comments inside: edit it by hand in config.py")
    over = [dict(o) for o in (ns.get("WIDTH_OVERRIDES") or [])]
    op = body.get("op")
    if op in ("set", "del"):
        i = int(body["i"])
        if not 0 <= i < len(over):
            raise ConfigError("no such correction")
        if op == "del":
            del over[i]
        else:
            over[i]["width"] = _width(body.get("width"))
        return dict(saved=save(cfg, {"WIDTH_OVERRIDES": over}))
    if op != "add":
        raise ConfigError("unknown op")
    width = _width(body.get("width"))
    fwd = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
    origin = np.array([ns["WINDOW"]["x0"], ns["WINDOW"]["y0"]], float)
    pts = [np.array(fwd.transform(float(p[1]), float(p[0]))) - origin for p in (body["frm"], body["to"])]
    best = None
    for s in _network(d, ns):                      # the road both points are on
        near = [np.linalg.norm(s["xy"] - p, axis=1) for p in pts]
        idx = [int(np.argmin(n)) for n in near]
        far = max(float(n[i]) for n, i in zip(near, idx))
        if best is None or far < best[0]:
            best = (far, s, idx)
    if best is None or best[0] > SNAP:
        raise ConfigError(f"the two points must be on the same road of network.json (within {SNAP:g} m)")
    _, s, idx = best
    if idx[0] == idx[1]:
        raise ConfigError("the two points are the same place of the road")
    a, b = sorted(idx)
    utm = lambda i: tuple(int(round(float(v))) for v in s["xy"][i] + origin)      # noqa: E731
    over.append(dict(road=s["ref"], frm=utm(a), to=utm(b), width=width))
    return dict(saved=save(cfg, {"WIDTH_OVERRIDES": over}), road=s["ref"])
