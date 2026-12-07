"""Corridor mode: a linear map that covers one specific road instead of an area.

The window is still a rectangle (the one that encloses the stretch), but the detail is spread by distance to the
roads of network.json:
    up to DETAIL m   orthophoto and textures at 2048 px/km, normal terrain (2.5-10 m), trees, villages, vineyards
    up to MID m      orthophoto and textures at 1024 px/km, terrain at 20 m
    further away     cheap background: orthophoto and texture at FAR_PX px/km, terrain at 40 m, nothing on top
Optionally, an invisible wall at WALL m from the roads that keeps cars inside the corridor.

Map config (maps/<id>/config.py):
    CORRIDOR = dict(detail=500.0, mid=1500.0, far_px=256, wall=None)    # None (or absent) = normal area map
The roads of the stretch are cut between two points with SEGMENT (network.py) and the A→B timing is defined in
LAYOUTS with finish= (layouts.py).
"""
from __future__ import annotations

import numpy as np

import mapcfg as M

CFG = getattr(M.C, "CORRIDOR", None) or None
ON = CFG is not None
DETAIL = float((CFG or {}).get("detail", 500.0))
MID = float((CFG or {}).get("mid", 1500.0))
FAR_PX = int((CFG or {}).get("far_px", 256))
WALL = (CFG or {}).get("wall")
WALL = float(WALL) if WALL else None

_TREE = None


def road_tree():
    """KD-tree of the centreline points of all roads (local coordinates)."""
    global _TREE
    if _TREE is None:
        from scipy.spatial import cKDTree
        net = M.network()
        _TREE = cKDTree(np.vstack([np.array(s["pts"]) for s in net["strokes"]]))
    return _TREE


def dist(x, y):
    """Distance (m) from each local point to the nearest road centreline."""
    x = np.asarray(x, float); y = np.asarray(y, float)
    d, _ = road_tree().query(np.column_stack([x.ravel(), y.ravel()]))
    return d.reshape(x.shape)


def block_dist(bx, by):
    """Approximate minimum distance from a 1 km block to the roads (centre − half diagonal)."""
    return float(dist(bx * 1000 + 500, by * 1000 + 500)) - 707.0


_SEA = None
SEA_PX = int(getattr(M.C, "SEA_PX", 256))     # px/km of the blocks that are all sea (orthophoto and texture)


def sea_frac(bx, by):
    """Sea fraction of a 1 km block (data/dem/sea.npy from fetch_dem; 0 if the map has no sea)."""
    global _SEA
    if _SEA is None:
        import json
        f = M.DEM / "sea.npy"
        if not f.exists():
            _SEA = False
        else:
            meta = json.loads(M.DEM_META.read_text(encoding="utf-8"))
            _SEA = (np.load(f), meta)
    if _SEA is False:
        return 0.0
    sea, meta = _SEA
    r = meta["res"]
    c0 = int(round((M.WIN["x0"] + bx * 1000 - meta["x0"]) / r)); r0 = int(round((M.WIN["y0"] + by * 1000 - meta["y0"]) / r))
    n = int(round(1000 / r))
    blk = sea[max(r0, 0):max(r0 + n, 0), max(c0, 0):max(c0 + n, 0)]
    return float(blk.mean()) if blk.size else 1.0


def block_px(bx, by, inside):
    """Resolution (px per km) of the orthophoto and colour texture of a 1 km block. All-sea blocks: SEA_PX."""
    if sea_frac(bx, by) >= 0.995:
        return SEA_PX
    d = block_dist(bx, by)
    if not ON:
        return 2048 if (inside and d < 250) else 1024 if inside else 512
    if inside and d < DETAIL:
        return 2048
    if d < MID:
        return 1024
    return FAR_PX


def wall_polylines(ext, step=20.0):
    """Contour (local polylines) of the line at WALL m from the roads inside ext = (x0, y0, x1, y1)."""
    if WALL is None:
        return []
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x0, y0, x1, y1 = ext
    gx = np.arange(x0 + 25, x1 - 25, step); gy = np.arange(y0 + 25, y1 - 25, step)
    X, Y = np.meshgrid(gx, gy)
    D = dist(X, Y)
    # the edge of the grid counts as far: the contour closes instead of leaving through the edge of the window
    D[0, :] = D[-1, :] = D[:, 0] = D[:, -1] = WALL * 4
    fig = plt.figure()
    cs = plt.contour(X, Y, D, levels=[WALL])
    lines = [np.asarray(p) for p in cs.allsegs[0] if len(p) > 2]
    plt.close(fig)
    return lines


def summary():
    if not ON:
        return "area map (no corridor mode)"
    return (f"corridor mode: detail up to {DETAIL:.0f} m, medium up to {MID:.0f} m, background at {FAR_PX} px/km"
            + (f", wall at {WALL:.0f} m" if WALL else ", no wall"))
