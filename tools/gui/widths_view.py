"""Road widths and bumpiness for the GUI: what the build will use along each road of network.json, and the corrections of
the config (WIDTH_OVERRIDES, SURFACE_OVERRIDES). widths.json is only read: corrections go in config.py, so measuring again
keeps them.

No mapcfg here (one server, many maps): the rules are widthmap.resolve and surface.resolve_levels, those of the build.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pyproj import Transformer

import configio
import surface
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


def _stretches(xy, value, src, ll):
    """Stretches of constant (value, src): [(first row, value, dict(km=, pts=[lat/lon]))]."""
    key = np.column_stack([value, src])
    cuts = [0, *(np.flatnonzero(np.any(key[1:] != key[:-1], axis=1)) + 1).tolist(), len(key)]
    out = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        i = np.arange(a, min(b + 1, len(key)))                  # one more point: no gaps between stretches
        i = np.unique(np.r_[i[::5], i[-1]])
        km = float(np.linalg.norm(np.diff(xy[a:b], axis=0), axis=1).sum()) / 1000
        out.append((a, float(key[a, 0]), dict(km=round(km, 2), pts=ll(xy[i]))))
    return out


def _editable(name: str, ns: dict, stmts: dict) -> bool:
    return not (name in ns and (name not in stmts or not stmts[name].plain))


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
    out, hws = [], []
    for s in strokes:
        hw, src = widthmap.resolve(s["xy"], s["hw"], measured.get(s["ref"]) if on else None, over, origin,
                                   ns.get("WIDTH_CLAMP"))
        hws.append(hw)
        segs = []
        for a, w, g in _stretches(s["xy"], np.round(hw * 2, 1), src, ll):
            n = int(src[a]) - 2
            if n >= 0:
                applies[n] = True
            segs.append(dict(g, w=w, src="class" if src[a] == 0 else "measured" if src[a] == 1 else "manual", n=n if n >= 0 else None))
        out.append(dict(ref=s["ref"], default=round(2 * s["hw"], 2), segments=segs))
    surf = list(ns.get("SURFACE_OVERRIDES") or [])
    try:
        levels, spans = surface.resolve_levels([s["xy"] for s in strokes], [s["cls"] for s in strokes], hws, surf, origin)
    except ValueError as e:
        raise ConfigError(str(e)) from None
    for s, o, hw, (lv, src) in zip(strokes, out, hws, levels):
        o["levels"] = [dict(g, lv=v, src="manual" if src[a] else "default", n=int(src[a]) - 1 if src[a] else None,
                            default=int(surface.default_levels(s["cls"], hw[a])))
                       for a, v, g in _stretches(s["xy"], lv, src, ll)]
    bumps = []
    for n, o in enumerate(surf):
        p = ll(np.array([o["frm"], o["to"]], float) - origin)
        bumps.append(dict(i=n, road=o.get("road", ""), level=o.get("level"), frm=p[0], to=p[1], applies=spans[n] is not None))
    corrections = []
    for n, o in enumerate(over):
        p = ll(np.array([o["frm"], o["to"]], float) - origin)
        corrections.append(dict(i=n, road=o.get("road", ""), width=o.get("width"), frm=p[0], to=p[1], applies=applies[n]))
    return dict(strokes=out, corrections=corrections, editable=_editable("WIDTH_OVERRIDES", ns, stmts),
                bumps=bumps, bumps_editable=_editable("SURFACE_OVERRIDES", ns, stmts), level_names=list(surface.LEVEL_NAMES), on=bool(on), measured=f.exists(),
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


def _level(raw):
    if raw in (None, ""):
        return None
    try:
        v = surface.check_level(float(str(raw).replace(",", ".")))
    except ValueError:
        raise ConfigError(f"bumpiness: a level from 0 to {surface.MAX_LEVEL} (empty = the default of the road)") from None
    return int(v) if v == int(v) else v


def _pieces(d: Path, ns: dict, body: dict, strokes: list[dict], origin) -> list[tuple[int, int, int]]:
    """Stretches of the request, body itself or its list "pieces", as (road of network.json, first row, last row).
    Each one: frm, to (lat/lon) and, if the page knows it, k = its road."""
    fwd = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
    out = []
    for pc in body.get("pieces") or [body]:
        pts = [np.array(fwd.transform(float(p[1]), float(p[0]))) - origin for p in (pc["frm"], pc["to"])]
        best = None
        k = pc.get("k")
        for i in ([int(k)] if k is not None and 0 <= int(k) < len(strokes) else range(len(strokes))):      # the road both points are on
            near = [np.linalg.norm(strokes[i]["xy"] - p, axis=1) for p in pts]
            idx = sorted(int(np.argmin(n)) for n in near)
            far = max(float(n.min()) for n in near)
            if best is None or far < best[0]:
                best = (far, i, idx)
        if best is None or best[0] > SNAP:
            raise ConfigError(f"the two points must be on the same road of network.json (within {SNAP:g} m)")
        _, i, (a, b) = best
        if a == b:
            raise ConfigError("the two points are the same place of the road")
        out.append((i, a, b))
    return out


def edit(d: Path, body: dict, save) -> dict:
    """Corrections of the config. WIDTH_OVERRIDES: 'add' one per stretch (two points in lat/lon, or several "pieces"), change
    the width of one ('set') or delete it ('del'). SURFACE_OVERRIDES: 'level' gives the stretches a level (empty = back to
    the default) and 'level_del' deletes one. save = the config writer."""
    cfg = d / "config.py"
    src, ns = configio.load(cfg)
    op = body.get("op")
    if op not in ("add", "set", "del", "level", "level_del"):
        raise ConfigError("unknown op")
    name = "SURFACE_OVERRIDES" if op.startswith("level") else "WIDTH_OVERRIDES"
    if not _editable(name, ns, configio.scan(src)):
        raise ConfigError(f"{name} is code or has comments inside: edit it by hand in config.py")
    over = [dict(o) for o in (ns.get(name) or [])]
    if op in ("set", "del", "level_del"):
        i = int(body["i"])
        if not 0 <= i < len(over):
            raise ConfigError("no such correction")
        if op == "set":
            over[i]["width"] = _width(body.get("width"))
        else:
            del over[i]
        return dict(saved=save(cfg, {name: over}))
    value = _width(body.get("width")) if op == "add" else _level(body.get("level"))
    strokes = _network(d, ns)
    origin = np.array([ns["WINDOW"]["x0"], ns["WINDOW"]["y0"]], float)
    pieces = _pieces(d, ns, body, strokes, origin)

    def entry(k, a, b, **kw):
        utm = lambda i: tuple(int(round(float(v))) for v in strokes[k]["xy"][i] + origin)      # noqa: E731
        return dict(road=strokes[k]["ref"], frm=utm(a), to=utm(b), **kw)
    if op == "add":
        over += [entry(k, a, b, width=value) for k, a, b in pieces]
    else:
        over = _relevel(strokes, over, pieces, value, origin, entry)
    roads = sorted({strokes[k]["ref"] or "?" for k, _, _ in pieces})
    return dict(saved=save(cfg, {name: over}), road=", ".join(roads))


def _relevel(strokes, over, pieces, value, origin, entry):
    """SURFACE_OVERRIDES with value on the pieces. The corrections of the roads touched are written again without overlaps, so
    that the list does not grow with each change and the default (value None) leaves no trace; the others stay as they are."""
    spans = surface.override_spans([s["xy"] for s in strokes], over, origin)
    touched = {k for k, _, _ in pieces}
    level = {k: [None] * len(strokes[k]["xy"]) for k in touched}
    for o, sp in zip(over, spans):
        if sp and sp[0] in touched:
            k, a, b = sp
            level[k][a:b + 1] = [o.get("level")] * (b + 1 - a)
    for k, a, b in pieces:
        level[k][a:b + 1] = [value] * (b + 1 - a)
    out = [o for o, sp in zip(over, spans) if not (sp and sp[0] in touched)]
    for k in sorted(touched):
        lv, a = level[k], 0
        for b in range(1, len(lv) + 1):
            if b == len(lv) or lv[b] != lv[a]:
                if lv[a] is not None and b - 1 > a:
                    out.append(entry(k, a, b - 1, level=lv[a]))
                a = b
    return out
