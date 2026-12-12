"""Real shape of a map for the GUI: what the build will actually generate, without building.

Pure functions (no `mapcfg`): they take the roads as local points and the CORRIDOR / HORIZON dicts. The quality rule is
a copy of `corridor.block_px` / `block_dist` (1 km blocks, centre distance minus 707 m); `selftest.py` compares both
on a copy of testbed, so they cannot drift apart silently. Not shown: all-sea blocks (`SEA_PX`) and the 250 m
terrain tiles (the block level is what the orthophoto and textures follow).

Levels (corridor): 'detail' (2048 px/km, inside the window, d < detail), 'mid' (1024, d < mid), 'far' (far_px).
Area map: the window (2048 px) and the 1 km ring around it (512 px) are the whole terrain.
"""
from __future__ import annotations

import numpy as np

HALF_DIAG = 707.0


def _num(v, default):
    """A number from a config value or from the form text ('None', '' and unreadable text -> default)."""
    try:
        return default if v is None or str(v).strip() in ("", "None") else float(str(v).replace(",", "."))
    except ValueError:
        return default


def corridor_cfg(c) -> dict | None:
    """CORRIDOR value -> dict with the defaults of corridor.py, or None (area map)."""
    if not c or not isinstance(c, dict):
        return None
    wall = _num(c.get("wall"), None)
    return dict(detail=_num(c.get("detail"), 500.0), mid=_num(c.get("mid"), 1500.0),
                far_px=int(_num(c.get("far_px"), 256)), wall=wall if wall else None)


def block_px(d_centre: float, inside: bool, cfg: dict | None) -> int:
    """Same as corridor.block_px for a block whose centre is d_centre m from the roads (all-sea blocks aside)."""
    d = d_centre - HALF_DIAG
    if cfg is None:
        return 2048 if (inside and d < 250) else 1024 if inside else 512
    if inside and d < cfg["detail"]:
        return 2048
    if d < cfg["mid"]:
        return 1024
    return cfg["far_px"]


def sample_route(points, step=50.0) -> np.ndarray:
    """Straight stretches between ROUTE points, sampled every `step` m (preview before network.py exists)."""
    pts = [np.asarray(p, float) for p in points]
    out = []
    for a, b in zip(pts[:-1], pts[1:]):
        n = max(2, int(np.linalg.norm(b - a) / step) + 1)
        out.append(a + (b - a) * np.linspace(0, 1, n)[:, None])
    return np.vstack(out) if out else (np.array(pts) if pts else np.zeros((0, 2)))


def blocks(road_xy: np.ndarray, W: float, H: float, cfg: dict | None) -> list[tuple[int, int, int, str]]:
    """[(bx, by, px, level)] for every 1 km block of the window and its 1 km ring (the ones fetch_ortho downloads)."""
    from scipy.spatial import cKDTree
    nbx, nby = int(-(-W // 1000)), int(-(-H // 1000))
    tree = cKDTree(road_xy)
    bxs = [(bx, by) for by in range(-1, nby + 1) for bx in range(-1, nbx + 1)]
    d, _ = tree.query(np.array([(bx * 1000 + 500, by * 1000 + 500) for bx, by in bxs], float))
    out = []
    for (bx, by), dc in zip(bxs, d):
        inside = 0 <= bx < nbx and 0 <= by < nby
        px = block_px(float(dc), inside, cfg)
        dd = float(dc) - HALF_DIAG
        lvl = "detail" if (inside and dd < cfg["detail"]) else "mid" if dd < cfg["mid"] else "far"
        out.append((bx, by, px, lvl))
    return out


def runs(blks, levels) -> list[tuple[str, int, int, int]]:
    """Horizontal runs of blocks of the same level: [(level, by, bx0, bx1 inclusive)]; fewer polygons for Leaflet."""
    sel = sorted((by, bx, lvl) for bx, by, _, lvl in blks if lvl in levels)
    out = []
    for by, bx, lvl in sel:
        if out and out[-1][0] == lvl and out[-1][1] == by and out[-1][3] == bx - 1:
            out[-1] = (lvl, by, out[-1][2], bx)
        else:
            out.append((lvl, by, bx, bx))
    return out


def wall_lines(road_xy: np.ndarray, W: float, H: float, wall: float, step: float | None = None) -> list[np.ndarray]:
    """Contour of the corridor wall (WALL m from the roads), as corridor.wall_polylines, on a coarser grid for speed."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from scipy.spatial import cKDTree
    step = step or max(20.0, float(np.sqrt(W * H / 250000.0)))
    gx = np.arange(25, W - 25, step)
    gy = np.arange(25, H - 25, step)
    X, Y = np.meshgrid(gx, gy)
    D = cKDTree(road_xy).query(np.column_stack([X.ravel(), Y.ravel()]))[0].reshape(X.shape)
    D[0, :] = D[-1, :] = D[:, 0] = D[:, -1] = wall * 4
    fig = plt.figure()
    cs = plt.contour(X, Y, D, levels=[wall])
    lines = [np.asarray(p) for p in cs.allsegs[0] if len(p) > 2]
    plt.close(fig)
    return lines


def compute(road_xy: np.ndarray, W: float, H: float, corridor, horizon) -> dict:
    """Everything the map needs, in local metres: block runs per level, wall lines, rectangles and a summary."""
    cfg = corridor_cfg(corridor)
    out = dict(corridor=cfg is not None, window=[0, 0, W, H], ring=[-1000, -1000, W + 1000, H + 1000])
    if horizon:
        k = (1 + int(_num(horizon.get("km"), 15))) * 1000
        out["horizon"] = [-k, -k, W + k, H + k]
    if cfg is None or len(road_xy) == 0:
        out.update(runs=[], wall=[], counts={})
        return out
    blks = blocks(road_xy, W, H, cfg)
    cnt = {}
    for _, _, _, lvl in blks:
        cnt[lvl] = cnt.get(lvl, 0) + 1
    out["runs"] = runs(blks, ("detail", "mid", "far"))
    out["counts"] = cnt
    out["wall"] = wall_lines(road_xy, W, H, cfg["wall"]) if cfg["wall"] else []
    out["cfg"] = cfg
    return out
