"""Measured carriageway widths (maps/<id>/widths.json, from tools/road_widths.py) per centreline point.

Without widths.json (or with ROAD_WIDTHS = False in the config) each road gets the half-width of its class (network.json).
"""
from __future__ import annotations

import json

import numpy as np

import mapcfg as M

TAPER = 40.0          # m of transition between two stretches of different width
_W = None


def _load():
    global _W
    if _W is None:
        f = M.DIR / "widths.json"
        on = getattr(M.C, "ROAD_WIDTHS", True)
        _W = json.loads(f.read_text(encoding="utf-8"))["widths"] if (on and f.exists()) else {}
    return _W


def halfwidths(ref, xy_local, default_hw):
    """Half-width (m) per centreline point (local coordinates, in order) of road ref: that of the nearest point of
    widths.json, with a transition of TAPER m at the changes; default_hw if the road has no measurements."""
    xy = np.asarray(xy_local, float)
    pts = _load().get(ref)
    out = np.full(len(xy), float(default_hw))
    # corrections from the config: they apply to the road that passes through their two points (the name is only a
    # hint: on routes the strokes are merged and take the name of one of their roads)
    over = list(getattr(M.C, "WIDTH_OVERRIDES", []))
    if (not pts and not over) or len(xy) == 0:
        return out
    from scipy.ndimage import uniform_filter1d
    from scipy.spatial import cKDTree
    if pts:
        P = np.array(pts, float)
        P[:, :2] -= [M.WIN["x0"], M.WIN["y0"]]
        d, j = cKDTree(P[:, :2]).query(xy)
        out = np.where(d < 600, P[j, 2] / 2, float(default_hw))
        # WIDTH_CLAMP = (min, max) relative to the class width: where the orthophoto mistakes dirt verges or tracks
        # for asphalt (vineyards in summer) the measurement runs wide; manual corrections are not clamped
        clamp = getattr(M.C, "WIDTH_CLAMP", None)
        if clamp:
            out = np.clip(out, clamp[0] * float(default_hw), clamp[1] * float(default_hw))
    # manual corrections from the config (WIDTH_OVERRIDES): fixed width between two UTM points of the road;
    # width=None goes back to the class width
    for o in over:
        ab = []
        for u in (o["frm"], o["to"]):
            dd = np.linalg.norm(xy - (np.array(u, float) - [M.WIN["x0"], M.WIN["y0"]]), axis=1)
            ab.append((int(np.argmin(dd)), float(dd.min())))
        if max(d_ for _, d_ in ab) > 100:
            continue                                   # another road with the same name: not this one
        a, b = sorted(i for i, _ in ab)
        out[a:b + 1] = float(default_hw) if o.get("width") is None else o["width"] / 2
    if len(xy) > 2:
        step = float(np.median(np.linalg.norm(np.diff(xy, axis=0), axis=1))) or 2.0
        out = uniform_filter1d(out, max(1, int(TAPER / step)), mode="nearest")
    return out


def summary():
    w = _load()
    if not w:
        return "widths by class (no widths.json)"
    return "measured widths: " + ", ".join(f"{r} {min(p[2] for p in v):.1f}-{max(p[2] for p in v):.1f} m"
                                         for r, v in w.items())
