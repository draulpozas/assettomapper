"""Corridor mode: a linear map that covers one specific road instead of an area.

The window is still a rectangle (the one that encloses the stretch), but the detail is spread by distance to the
roads of network.json:
    up to DETAIL m   orthophoto and textures at 2048 px/km, normal terrain (2.5-10 m), trees, villages, vineyards
    up to MID m      orthophoto and textures at 1024 px/km, terrain at 20 m
    further away     cheap background: orthophoto and texture at FAR_PX px/km, terrain at 40 m, nothing on top
    beyond CUT m     nothing of the above: no photo, no normal terrain. The ring of HORIZON (horizon.py) starts there, not
                     at the edge of the window. Only with HORIZON, as without it one would see the edge and the void
Optionally, an invisible wall at WALL m from the roads that keeps cars inside the corridor.

Map config (maps/<id>/config.py):
    CORRIDOR = dict(detail=500.0, mid=1500.0, far_px=256, wall=None, cut=None)    # None (or absent) = normal area map
cut: None = at MID; a number = m from the roads; False = keep the whole window. Never closer than what is built away from
the roads (trees, buildings, wall).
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



def cut_distance(cfg, horizon, buildings=0.0, trees_far=0.0):
    """m from the roads where the normal terrain ends, or None (whole window). cfg: CORRIDOR; horizon: HORIZON.
    A copy for the app is in gui/shape.py."""
    if not cfg or not horizon or cfg.get("cut") is False:
        return None
    detail, mid = float(cfg.get("detail", 500.0)), float(cfg.get("mid", 1500.0))
    # 700: the band of trees of trees.py (FAR + 150) and some room; 100: a house is measured at its nearest corner
    return max(float(cfg.get("cut") or mid), detail, 700.0, buildings + 100.0, trees_far + 50.0, float(cfg.get("wall") or 0.0) + 50.0)


CUT = cut_distance(CFG, getattr(M.C, "HORIZON", None), float(getattr(M.C, "BUILDINGS_MAX_DIST", 0) or 0),
                   float((getattr(M.C, "TREES_FAR", None) or {}).get("dist", 0.0)))

_TREE = None
_BLOCK = {}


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
    """Distance (m) from a 1 km block to the nearest road centreline (0 = a road goes through it)."""
    if (bx, by) not in _BLOCK:
        p = road_tree().data
        _BLOCK[bx, by] = float(np.hypot(np.maximum(np.maximum(bx * 1000 - p[:, 0], p[:, 0] - bx * 1000 - 1000), 0),
                                        np.maximum(np.maximum(by * 1000 - p[:, 1], p[:, 1] - by * 1000 - 1000), 0)).min())
    return _BLOCK[bx, by]


def kept(bx, by):
    """Does the normal terrain (photo, textures, meshes) reach this 1 km block? Always, unless the corridor is cut."""
    return CUT is None or block_dist(int(bx), int(by)) < CUT


def on_ground(x, y, margin=0.0):
    """Local points inside the kept blocks, and margin m away from the ones that are not (all True without a cut)."""
    x = np.asarray(x, float); y = np.asarray(y, float)
    out = np.ones(x.shape, bool)
    if CUT is None or not x.size:
        return out
    for dx, dy in {(0.0, 0.0), (margin, 0.0), (-margin, 0.0), (0.0, margin), (0.0, -margin)}:
        c = np.stack([np.floor((x + dx) / 1000), np.floor((y + dy) / 1000)], -1).astype(int).reshape(-1, 2)
        u, i = np.unique(c, axis=0, return_inverse=True)
        out &= np.array([kept(*q) for q in u])[i.ravel()].reshape(x.shape)
    return out


def outline(ext, inset):
    """Segments [(a, b)] of a closed line inset m inside the edge of the terrain: ext = (x0, y0, x1, y1), or the kept blocks of it."""
    x0, y0, x1, y1 = ext
    if CUT is None:
        c = [(x0 + inset, y0 + inset), (x1 - inset, y0 + inset), (x1 - inset, y1 - inset), (x0 + inset, y1 - inset)]
        return [(c[i], c[(i + 1) % 4]) for i in range(4)]
    bx0, by0, bx1, by1 = int(np.floor(x0 / 1000)), int(np.floor(y0 / 1000)), int(np.ceil(x1 / 1000)), int(np.ceil(y1 / 1000))
    has = lambda x, y: bx0 <= x < bx1 and by0 <= y < by1 and kept(x, y)
    out = []
    for by in range(by0, by1):
        for bx in range(bx0, bx1):
            if not has(bx, by):
                continue
            for nx, ny in ((1, 0), (0, 1), (-1, 0), (0, -1)):       # each side without a neighbour
                if has(bx + nx, by + ny):
                    continue
                ends = []
                for s in (-1, 1):                                   # along the side: (tx, ty) = s * (-ny, nx)
                    tx, ty = -ny * s, nx * s
                    # outer corner: stop before the other side; inner corner: go on to the wall of the diagonal block
                    e = -inset if not has(bx + tx, by + ty) else inset if has(bx + tx + nx, by + ty + ny) else 0.0
                    px = bx * 1000 + 500 + nx * (500 - inset) + tx * (500 + e)
                    py = by * 1000 + 500 + ny * (500 - inset) + ty * (500 + e)
                    ends.append((float(np.clip(px, x0 + inset, x1 - inset)), float(np.clip(py, y0 + inset, y1 - inset))))
                out.append(tuple(ends))
    return out


def trim(P, U, T):
    """(P, U, T) of a mesh in local coordinates without the triangles beyond the cut; None if nothing is left."""
    if CUT is None:
        return P, U, T
    T = np.asarray(T)
    cen = np.asarray(P)[T].mean(1)
    ok = on_ground(cen[:, 0], cen[:, 1])
    if ok.all():
        return P, U, T
    if not ok.any():
        return None
    use, t = np.unique(T[ok], return_inverse=True)
    return np.asarray(P)[use], np.asarray(U)[use], t.reshape(-1, 3)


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
            + (f", wall at {WALL:.0f} m" if WALL else ", no wall")
            + (f", cut at {CUT:.0f} m (the horizon ring from there)" if CUT else ""))
