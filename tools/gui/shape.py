"""Real shape of a map for the GUI: what the build will actually generate, without building.

Pure functions (no `mapcfg`): they take the roads as local points and the CORRIDOR / HORIZON dicts. The quality rule is
a copy of `corridor.block_px` / `block_dist` (1 km blocks, distance of the block to the nearest road); `selftest.py` compares both
on a copy of testbed, so they cannot drift apart silently. Not shown: all-sea blocks (`SEA_PX`) and the 250 m
terrain tiles (the block level is what the orthophoto and textures follow).

Levels (corridor): 'detail' (2048 px/km, inside the window, d < detail), 'mid' (1024, d < mid), 'far' (far_px). With HORIZON
the blocks from `cut_distance` on are not made (the ring starts there): `blocks` leaves them out.
Area map: the window (2048 px) and the 1 km ring around it (512 px) are the whole terrain.
"""
from __future__ import annotations

import numpy as np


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
                far_px=int(_num(c.get("far_px"), 256)), wall=wall if wall else None,
                cut=False if str(c.get("cut")).strip() == "False" else _num(c.get("cut"), None))


def cut_distance(cfg: dict | None, horizon, buildings=0.0, trees_far=0.0) -> float | None:
    """Copy of corridor.cut_distance (cfg: of corridor_cfg): m from the roads where the normal terrain ends, or None."""
    if not cfg or not horizon or cfg["cut"] is False:
        return None
    return max(cfg["cut"] or cfg["mid"], cfg["detail"], 700.0, buildings + 100.0, trees_far + 50.0, (cfg["wall"] or 0.0) + 50.0)


def config_cut(ns: dict, corridor="", horizon="") -> float | None:
    """cut_distance of a config (its names); corridor and horizon: the values of the form, if they are being edited."""
    far = ns.get("TREES_FAR")
    return cut_distance(corridor_cfg(ns.get("CORRIDOR") if corridor == "" else corridor), ns.get("HORIZON") if horizon == "" else horizon,
                        _num(ns.get("BUILDINGS_MAX_DIST"), 0.0), _num(far.get("dist"), 0.0) if isinstance(far, dict) else 0.0)


def block_px(d: float, inside: bool, cfg: dict | None) -> int:
    """Same as corridor.block_px for a block d m from the roads (all-sea blocks aside)."""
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


def blocks(road_xy: np.ndarray, W: float, H: float, cfg: dict | None, cut: float | None = None) -> list[tuple[int, int, int, str]]:
    """[(bx, by, px, level)] for every 1 km block of the window and its 1 km ring (the ones fetch_ortho downloads)."""
    nbx, nby = int(-(-W // 1000)), int(-(-H // 1000))
    px_, py_ = np.asarray(road_xy, float).T
    # distance to each column and to each row of blocks: the blocks combine them
    dx = [np.maximum(np.maximum(bx * 1000 - px_, px_ - bx * 1000 - 1000), 0) for bx in range(-1, nbx + 1)]
    out = []
    for by in range(-1, nby + 1):
        dy = np.maximum(np.maximum(by * 1000 - py_, py_ - by * 1000 - 1000), 0)
        for bx in range(-1, nbx + 1):
            d = float(np.hypot(dx[bx + 1], dy).min())
            if cut is not None and d >= cut:
                continue
            inside = 0 <= bx < nbx and 0 <= by < nby
            lvl = "detail" if (inside and d < cfg["detail"]) else "mid" if d < cfg["mid"] else "far"
            out.append((bx, by, block_px(d, inside, cfg), lvl))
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


def compute(road_xy: np.ndarray, W: float, H: float, corridor, horizon, cut: float | None = None) -> dict:
    """Everything the map needs, in local metres: block runs per level, wall lines, rectangles and a summary."""
    cfg = corridor_cfg(corridor)
    out = dict(corridor=cfg is not None, window=[0, 0, W, H], ring=[-1000, -1000, W + 1000, H + 1000])
    if horizon:
        k = (1 + int(_num(horizon.get("km"), 15))) * 1000
        out["horizon"] = [-k, -k, W + k, H + k]
    if cfg is None or len(road_xy) == 0:
        out.update(runs=[], wall=[], counts={})
        return out
    blks = blocks(road_xy, W, H, cfg, cut)
    cnt = {"cut": (int(-(-W // 1000)) + 2) * (int(-(-H // 1000)) + 2) - len(blks)}      # cut: blocks left to the horizon ring
    for _, _, _, lvl in blks:
        cnt[lvl] = cnt.get(lvl, 0) + 1
    out["runs"] = runs(blks, ("detail", "mid", "far"))
    out["counts"] = cnt
    out["wall"] = wall_lines(road_xy, W, H, cfg["wall"]) if cfg["wall"] else []
    out["cfg"] = cfg
    return out
