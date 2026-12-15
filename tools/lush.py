"""Leafy road edges (config TREE_LUSH): where the photo shows wood next to the road, a low curtain of edge clumps
(proc_borde_*), trees from 2.5 m of the asphalt and some understorey; and the clearance of every crown over the
road. No mapcfg here: tools/selftest_lush.py checks it with invented roads.

Distances are from the edge of the asphalt (centreline distance - half width), in local metres.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

STEP = 4.0                      # m between samples along the road
BAND = 12.0                     # m from the asphalt where the cover decides
COVER = 0.5                     # mean cover in the band above which a side is leafy
MIN_RUN = 20.0                  # m: shorter leafy runs are left as they are
ROW1 = (1.0, 2.5, 0.5, 2.0)     # first curtain row: from, to (m from the asphalt), height min, max (m)
ROW2 = (3.0, 6.0, 2.0, 4.0)
EDGE_TREES = (2.5, 9.0, 8.0)    # trees at the edge: from, to (m), one per this many m of leafy side
UNDER = (6.0, 25.0, 90.0)       # understorey: from, to (m), one clump per this many m² of leafy band
CLEAR = 0.5                     # m: no leaves this close to the asphalt below `over`
CURTAIN_TURN = 30.0       # degrees between a clump of the curtain and the road
FACING, FACING_JITTER, FACING_NEAR = 45.0, 15.0, 150.0   # planes of the trees within FACING_NEAR m of a road
EDGE_MIX = 0.3            # share of the clumps of the neighbouring kind (less uniform)
EDGE_PARTNER = dict(atlantico="ribera", ribera="atlantico", mediterraneo="pinar", pinar="mediterraneo")
SIGN_SIGHT = 60.0               # m before a sign kept free of the curtain
JUNCTION = 15.0                 # m around a junction (beyond the asphalt) kept free
PORTAL = 25.0                   # m around a tunnel mouth kept free
# the edge clump of a wood, by the species of the wood (catalogue names of tools/biomes.py)
EDGE_OF = {"pinar": ("pino", "pinonero", "resinero", "silvestre", "pino_negro", "carrasco", "abeto", "alerce",
                     "cipres"),
           "mediterraneo": ("encina", "alcornoque", "leccio", "olivo", "quejigo", "sabina", "enebro", "macchia",
                            "matorral", "jara", "brezo", "mata_seca", "palmito", "boj"),
           "ribera": ("chopo", "chopo_lombardo", "aliso", "sauce", "taray"),
           "atlantico": ("roble", "melojo", "castano", "haya", "frondosa", "abedul", "avellano", "fresno",
                         "eucalipto")}


def settings(cfg_value) -> dict | None:
    """TREE_LUSH of the config -> dict(edge, over, density), or None (off: the edges as before)."""
    if cfg_value is None:
        return None
    v = dict(cfg_value or {})
    over = v.get("over", 5.0)
    return dict(edge=max(0.0, float(v.get("edge", 1.0))), over=None if over is None else float(over),
                density=max(0.0, float(v.get("density", 1.0))))


def edge_kind(species: str) -> str:
    for k, sps in EDGE_OF.items():
        if species in sps:
            return k
    return "atlantico"


def _runs_min(m, n_min):
    """Bool runs of m shorter than n_min samples set to False."""
    out = m.copy()
    i = 0
    while i < len(m):
        if m[i]:
            j = i
            while j < len(m) and m[j]:
                j += 1
            if j - i < n_min:
                out[i:j] = False
            i = j
        else:
            i += 1
    return out


def resample(pts, hw, step=STEP):
    """Points every `step` m of a polyline, with unit tangents and the half width there."""
    pts = np.asarray(pts, float)
    seg = np.hypot(*np.diff(pts, axis=0).T)
    s = np.concatenate([[0], np.cumsum(seg)])
    if s[-1] < step:
        return np.zeros((0, 2)), np.zeros((0, 2)), np.zeros(0), np.zeros(0)
    t = np.arange(step / 2, s[-1], step)
    x = np.interp(t, s, pts[:, 0]); y = np.interp(t, s, pts[:, 1])
    k = np.clip(np.searchsorted(s, t) - 1, 0, len(seg) - 1)
    d = np.diff(pts, axis=0)[k] / np.maximum(seg[k], 1e-9)[:, None]
    return np.column_stack([x, y]), d, np.interp(t, s, np.asarray(hw, float)), t


def stretches(strokes, cover_fn, free=None, step=STEP):
    """Leafy sides of the roads. strokes: list of (pts (n, 2), half widths (n,), usable (n,) bool: on the ground,
    not a bridge nor a tunnel). cover_fn(x, y) -> 0..1 (mean cover of ~15 m around). free(x, y) -> bool, optional:
    where nothing of the curtain goes. Returns dict of arrays per sample of a leafy side: x, y (on the asphalt edge),
    nx, ny (normal outwards), tx, ty (tangent), hw."""
    rows = []
    for pts, hw, ok in strokes:
        P, T, H, t = resample(pts, hw, step)
        if not len(P):
            continue
        s_all = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(np.asarray(pts, float), axis=0).T))])
        okp = np.interp(t, s_all, np.asarray(ok, float)) > 0.99
        N = np.column_stack([-T[:, 1], T[:, 0]])                   # left of the direction of the polyline
        for sgn in (1.0, -1.0):
            n_ = N * sgn
            e = P + n_ * H[:, None]
            c = np.mean([cover_fn(e[:, 0] + n_[:, 0] * o, e[:, 1] + n_[:, 1] * o) for o in (3.0, 6.0, 9.0)], 0)
            m = (c > COVER) & okp
            m = _runs_min(m, int(np.ceil(MIN_RUN / step)))
            if m.any():
                rows.append(np.column_stack([e[m], n_[m], T[m], H[m]]))
    A = np.vstack(rows) if rows else np.zeros((0, 7))
    out = dict(x=A[:, 0], y=A[:, 1], nx=A[:, 2], ny=A[:, 3], tx=A[:, 4], ty=A[:, 5], hw=A[:, 6])
    out["step"] = step
    return out


def _along(S, rng, every, d0, d1):
    """Points beside the leafy samples: about one per `every` m of side, at d0..d1 m from the asphalt edge."""
    n = len(S["x"])
    if n == 0 or every <= 0:
        return np.zeros((0, 2)), np.zeros(0), np.zeros(0)
    k = rng.random(n) < S["step"] / every
    reps = np.floor(S["step"] / every).astype(int) if every < S["step"] else 0
    idx = np.flatnonzero(k)
    if reps:
        idx = np.concatenate([idx] + [np.arange(n)] * reps)
    a = (rng.random(len(idx)) - 0.5) * S["step"]                  # along the road
    o = d0 + (d1 - d0) * rng.random(len(idx))
    x = S["x"][idx] + S["tx"][idx] * a + S["nx"][idx] * o
    y = S["y"][idx] + S["ty"][idx] * a + S["ny"][idx] * o
    yaw = np.arctan2(-S["ty"][idx], S["tx"][idx])                 # plane A along the road (tree_mesh: KN5 Z = -north)
    return np.column_stack([x, y]), yaw, o


def curtain(S, rng, edge=1.0, clump_w=2.2):
    """Two rows of edge clumps along the leafy sides: (xy, height, yaw, row). clump_w: width / height of a clump; the
    clumps of a row overlap a little."""
    out = []
    for r, (d0, d1, h0, h1) in enumerate((ROW1, ROW2)):
        every = clump_w * (h0 + h1) / 2 * 0.8 / max(edge, 1e-6)
        xy, yaw, _ = _along(S, rng, every, d0, d1)
        h = h0 + (h1 - h0) * rng.random(len(xy))
        # at CURTAIN_TURN to the road, to one side or the other: a plane along the road is seen edge-on from the car
        side = np.where(rng.random(len(xy)) < 0.5, -1.0, 1.0)
        yaw = yaw + side * np.radians(CURTAIN_TURN) + np.radians(10) * (2 * rng.random(len(xy)) - 1)
        out.append((xy, h, yaw, np.full(len(xy), r)))
    return tuple(np.concatenate([o[k] for o in out]) for k in range(4))


def facing(n, rng):
    """Yaw of trees near a road (n: unit direction from the road, in plan): both planes at FACING +- FACING_JITTER
    degrees to the road, so that neither is seen edge-on (a thin vertical line) by someone driving along it."""
    t = np.column_stack([-n[:, 1], n[:, 0]])
    along = np.arctan2(-t[:, 1], t[:, 0])                  # yaw of a plane A along the road: (cos yaw, -sin yaw) = t
    return along + np.radians(FACING) + np.radians(FACING_JITTER) * (2 * rng.random(len(n)) - 1)


def edge_trees(S, rng, edge=1.0):
    """Trunks of the trees of a leafy side: (xy,) from EDGE_TREES[0] m of the asphalt."""
    d0, d1, every = EDGE_TREES
    return _along(S, rng, every / max(edge, 1e-6), d0, d1)[0]


def understorey(S, rng, edge=1.0):
    """Clumps inside the leafy sides, UNDER[0]..UNDER[1] m from the asphalt: (xy, height)."""
    d0, d1, area = UNDER
    every = area / (d1 - d0) / max(edge, 1e-6)
    xy, _, o = _along(S, rng, every, d0, d1)
    return xy, 0.8 + 1.7 * rng.random(len(xy))


class Road:
    """Nearest asphalt of each point: distance beyond the edge and the direction (unit, in plan) from the road."""

    def __init__(self, pts, hw):
        self.p = np.asarray(pts, float); self.hw = np.asarray(hw, float)
        self.kd = cKDTree(self.p)

    def near(self, x, y, k=4):
        q = np.column_stack([x, y])
        d, i = self.kd.query(q, k=k)
        clear = d - self.hw[i]
        j = np.argmin(clear, 1)
        r = np.arange(len(q))
        ii = i[r, j]
        v = q - self.p[ii]
        n = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
        return clear[r, j], n


def reach(prof, scale, yaw, n, over):
    """Most a crown reaches towards the road (m beyond its trunk) below the height `over` (None = all of it).
    prof: (zA, wA, zB, wB) half widths of plane A and B at heights z (model metres); scale: tree height / model height
    (the width scale included); yaw: tree_mesh angle; n: unit direction from the road to the tree (local)."""
    zA, wA, zB, wB = prof
    dA = np.array([np.cos(yaw), -np.sin(yaw)])
    dB = np.array([np.sin(yaw), np.cos(yaw)])
    out = 0.0
    for z, w, d in ((zA, wA, dA), (zB, wB, dB)):
        lim = np.ones(len(z), bool) if over is None else np.asarray(z) * scale[0] < over
        if lim.any():
            out = max(out, float(np.max(np.asarray(w)[lim])) * scale[1] * abs(float(d @ n)))
    return out


def fit_clearance(clear, n, h, yaw, prof, model_h, wscale, over, gap=CLEAR, turn=True):
    """Height and yaw of each tree so that no leaf below `over` m comes closer than `gap` to the asphalt: first the
    yaw (if turn: bool, or one per tree), then lower down to 0.6 of the height; (h, yaw, ok). prof: one profile per tree (see reach)."""
    h = np.array(h, float); yaw = np.array(yaw, float); ok = np.ones(len(h), bool)
    for t in range(len(h)):
        room = clear[t] - gap
        if room > 40:
            continue
        sc = lambda hh: (hh / model_h[t], hh / model_h[t] * wscale[t])          # noqa: E731
        if reach(prof[t], sc(h[t]), yaw[t], n[t], over) <= room:
            continue
        if (turn[t] if np.ndim(turn) else turn):
            cand = yaw[t] + np.radians(np.arange(0, 180, 22.5))
            r_ = [reach(prof[t], sc(h[t]), a, n[t], over) for a in cand]
            yaw[t] = cand[int(np.argmin(r_))]
            if min(r_) <= room:
                continue
        for f in (0.9, 0.8, 0.7, 0.6):
            if reach(prof[t], sc(h[t] * f), yaw[t], n[t], over) <= room:
                h[t] *= f
                break
        else:
            ok[t] = False
    return h, yaw, ok


def sign_free(signs, x, y, sight=SIGN_SIGHT):
    """True where a point is in the view of a sign: within `sight` m of it, on the side it faces (signs: (p (k, 2),
    face (k, 2)) in local metres)."""
    p, f = signs
    out = np.zeros(len(x), bool)
    if not len(p) or not len(x):
        return out
    kd = cKDTree(np.column_stack([x, y]))
    for j, hits in enumerate(kd.query_ball_point(p, sight)):
        if hits:
            h = np.asarray(hits)
            v = np.column_stack([x[h], y[h]]) - p[j]
            out[h[(v @ f[j]) > -5.0]] = True
    return out
