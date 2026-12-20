"""Measured carriageway widths (maps/<id>/widths.json, from tools/road_widths.py) per centreline point.

Without widths.json (or with ROAD_WIDTHS = False in the config) each road gets the half-width of its class (network.json).
"""
from __future__ import annotations

import json

import numpy as np

TAPER = 40.0          # m of transition between two stretches of different width
_W = None


def _load():
    global _W
    if _W is None:
        import mapcfg as M
        f = M.DIR / "widths.json"
        on = getattr(M.C, "ROAD_WIDTHS", True)
        _W = json.loads(f.read_text(encoding="utf-8"))["widths"] if (on and f.exists()) else {}
    return _W


def halfwidths(ref, xy_local, default_hw):
    """Half-width (m) per centreline point (local coordinates, in order) of road ref: that of the nearest point of
    widths.json, with a transition of TAPER m at the changes; default_hw if the road has no measurements."""
    import mapcfg as M
    xy = np.asarray(xy_local, float)
    out = raw(ref, xy, default_hw)
    if len(xy) > 2 and (_load().get(ref) or getattr(M.C, "WIDTH_OVERRIDES", [])):
        from scipy.ndimage import uniform_filter1d
        step = float(np.median(np.linalg.norm(np.diff(xy, axis=0), axis=1))) or 2.0
        out = uniform_filter1d(out, max(1, int(TAPER / step)), mode="nearest")
    return out


def raw(ref, xy_local, default_hw):
    """halfwidths() before the transitions."""
    import mapcfg as M
    return resolve(xy_local, default_hw, _load().get(ref), getattr(M.C, "WIDTH_OVERRIDES", []), (M.WIN["x0"], M.WIN["y0"]),
                   getattr(M.C, "WIDTH_CLAMP", None))[0]


def resolve(xy, default_hw, pts, overrides, origin, clamp=None):
    """Half-width per point before the transitions, and where it comes from: 0 = class width, 1 = measured, 2 + i =
    correction i of overrides. origin = SW corner of the window. No mapcfg: the GUI uses it too."""
    from scipy.spatial import cKDTree
    xy = np.asarray(xy, float)
    out = np.full(len(xy), float(default_hw))
    src = np.zeros(len(xy), int)
    if len(xy) == 0:
        return out, src
    if pts:
        P = np.array(pts, float)
        P[:, :2] -= origin
        d, j = cKDTree(P[:, :2]).query(xy)
        out = np.where(d < 600, P[j, 2] / 2, float(default_hw))
        src = np.where(d < 600, 1, 0)
        # WIDTH_CLAMP = (min, max) relative to the class width: where the orthophoto mistakes dirt verges or tracks
        # for asphalt (vineyards in summer) the measurement runs wide; manual corrections are not clamped
        if clamp:
            out = np.clip(out, clamp[0] * float(default_hw), clamp[1] * float(default_hw))
    # manual corrections from the config (WIDTH_OVERRIDES): fixed width between two UTM points of the road;
    # width=None goes back to the class width. They apply to the road that passes through their two points (the name is
    # only a hint: on routes the strokes are merged and take the name of one of their roads)
    for n, o in enumerate(overrides or []):
        ab = []
        for u in (o["frm"], o["to"]):
            dd = np.linalg.norm(xy - (np.array(u, float) - origin), axis=1)
            ab.append((int(np.argmin(dd)), float(dd.min())))
        if max(d_ for _, d_ in ab) > 100:
            continue                                   # another road with the same name: not this one
        a, b = sorted(i for i, _ in ab)
        out[a:b + 1] = float(default_hw) if o.get("width") is None else o["width"] / 2
        src[a:b + 1] = 2 + n
    return out, src


def summary():
    w = _load()
    if not w:
        return "widths by class (no widths.json)"
    return "measured widths: " + ", ".join(f"{r} {min(p[2] for p in v):.1f}-{max(p[2] for p in v):.1f} m"
                                         for r, v in w.items())
