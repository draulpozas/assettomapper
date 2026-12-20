"""Leafy road edges (config TREE_LUSH): where the photo shows wood next to the road, a low curtain of edge clumps
(proc_borde_*), trees from 2.5 m of the asphalt and some understorey; and the clearance of every crown over the
road. No mapcfg here: tools/selftest_lush.py checks it with invented roads.

Distances are from the edge of the asphalt (centreline distance - half width), in local metres.
"""
from __future__ import annotations

import warnings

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
    """TREE_LUSH of the config -> dict(edge, over, density, roof), or None (off: the edges as before)."""
    if cfg_value is None:
        return None
    v = dict(cfg_value or {})
    over = v.get("over", 5.0)
    return dict(edge=max(0.0, float(v.get("edge", 1.0))), over=None if over is None else float(over),
                density=max(0.0, float(v.get("density", 1.0))), roof=max(0.0, float(v.get("roof", 1.0))))


def edge_kind(species: str) -> str:
    if species.startswith("borde_"):                   # bramble and reeds of a river (tools/riverside.py)
        return species[6:]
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


# ------------------------------------------------------------------------------ branch tunnel: crowns over the road
# Where the trees close over the carriageway, cards of crown hang over it from the edge: a vertical one across the
# road (the crown seen ahead, with the crown cut out of a tree sprite, no trunk) and an almost flat one (the top view
# of the crown: seen when driving under it and from the air). Nothing of them lower than `over` + ROOF_MARGIN above the
# asphalt. With measured heights (tools/canopy.py), only where the data, moved onto the road, gives `over` or more over
# a half of the carriageway and the photo does not see that half clear; without them, only where the photo sees
# the crowns over the asphalt on both halves, for longer.
ROOF_STEP = 5.5                 # m: mean distance between the branches of a covered side (random spacing)
ROOF_PHOTO = 0.3                # with data: least photo canopy over the half carriageway (the photo does not see it clear)
ROOF_PHOTO_ONLY = 0.5           # without data: least photo canopy over each half of the carriageway
ROOF_RUN = (20.0, 40.0)         # m: shortest covered run, with data and from the photo only
ROOF_MARGIN = 0.5               # m: the lowest leaf over the asphalt this much above `over`
ROOF_HEIGHT = (2.5, 8.0)        # m: height of a vertical card (from its bottom)
ROOF_OUT = (1.0, 3.5)           # m beyond the edge where a branch starts (over the trunks of the edge)
ROOF_OVERLAP = (0.5, 1.5)       # m past the centreline when both sides are covered
ROOF_TURN = 20.0                # degrees: most a vertical card turns away from across the road
ROOF_TILT = (6.0, 18.0)         # degrees: the flat card rises towards the middle of the road
ROOF_TREES = 13.0               # m: one more edge tree per this many m of covered side
ROAD_RUN, ROAD_GAIN = 300.0, 1.5    # data onto the road: stretch length (m), least mean height it must remove (m)


def _nanmean(a, axis=None):
    a = np.asarray(a, float)
    ok = np.isfinite(a)
    n = ok.sum(axis)
    s = np.where(ok, a, 0.0).sum(axis)
    return np.where(n > 0, s / np.maximum(n, 1), np.nan)


def align(lines, height, block, steps, run=ROAD_RUN, gain=ROAD_GAIN):
    """Offset of the measured heights at each sample of the roads, so that the gap of the road in the data falls on
    the road. lines: [(P (n, 2), t (n,) m along, half width (n,))] per road; height(x, y): measured height (NaN = no
    data); block(x, y) -> (n, 2): the offset of the block (photo matching). Per stretch of `run` m, the offset across
    the road (steps: m from the block's) that leaves the least mean height on the carriageway, if it removes `gain` m
    more than the block's; else that of the nearest stretch of the road that found one (a true tunnel of crowns has
    no gap to find), or the block's. Along the road the gap says nothing. Smoothed over ~100 m. Returns ([dxy (n, 2)], stretches, moved, offsets of the moved ones (k, 2))."""
    from scipy.ndimage import uniform_filter1d
    out, nst, moved, ds = [], 0, 0, []
    for P, t, hw in lines:
        d = np.asarray(block(P[:, 0], P[:, 1]), float).reshape(-1, 2) if len(P) else np.zeros((0, 2))
        if not len(P):
            out.append(d)
            continue
        k = np.floor(t / run).astype(int)
        got = {}
        for j in np.unique(k):
            m = k == j
            if m.sum() < 3:
                continue
            # only across the road: along it the gap says nothing (and the ends of a wood would pull it)
            tv = P[m][-1] - P[m][0]
            nv = np.array([-tv[1], tv[0]]) / max(np.hypot(*tv), 1e-9)
            b0 = d[m].mean(0)
            Q = np.vstack([P[m] + np.outer(hw[m] * f, nv) for f in (-0.8, -0.4, 0.0, 0.4, 0.8)])  # across the road

            def mean_h(dx, dy):
                return float(_nanmean(height(Q[:, 0] + dx, Q[:, 1] + dy)))
            base = mean_h(*b0)
            vs = np.array([mean_h(*(b0 + nv * o)) for o in steps])
            best = (np.inf, 0.0, 0.0)
            if np.isfinite(vs).any():                   # of the offsets as good as the best, the middle one (the
                lo = np.nanmin(vs)                      # middle of the gap, when it is wider than the road)
                o = float(np.median(np.asarray(steps)[np.isfinite(vs) & (vs <= lo + 0.05)]))
                best = (lo, *(b0 + nv * o))
            nst += 1
            if np.isfinite(base) and best[0] < base - gain:
                d[m] = best[1:]; moved += 1; ds.append(best[1:]); got[j] = best[1:]
        if got:                                     # the others: the offset of the nearest stretch that found one
            js = np.array(sorted(got))
            for j in np.unique(k):
                if j not in got:
                    d[k == j] = got[int(js[np.argmin(np.abs(js - j))])]
        if len(d) > 3:
            d = uniform_filter1d(d, size=min(25, len(d)), axis=0, mode="nearest")
        out.append(d)
    return out, nst, moved, np.array(ds).reshape(-1, 2)


def roof_sides(strokes, cover_fn, photo_fn, over, height=None, shifts=None, free=None, step=STEP):
    """Covered sides of the roads. strokes as stretches(); cover_fn as there (wood beside the road); photo_fn(x, y):
    photo canopy 0..1 at the point (no averaging); height(x, y): measured height or NaN (None: no data); shifts: per
    stroke the offsets of align() at the samples of resample(); free(x, y) -> bool: nothing there. Returns the dict
    of stretches() for the covered samples, plus top (m of the data over that half of the road, NaN from the photo),
    both (the other half covered too) and src (1 = data, 2 = photo); and the metres of centreline the data covers
    (`over` or more on it), all the usable centreline counted."""
    rows, data_m = [], 0.0
    for si, (pts, hw, ok) in enumerate(strokes):
        P, T, H, t = resample(pts, hw, step)
        if not len(P):
            continue
        s_all = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(np.asarray(pts, float), axis=0).T))])
        okp = np.interp(t, s_all, np.asarray(ok, float)) > 0.99
        if free is not None:
            okp &= ~np.asarray(free(P[:, 0], P[:, 1]), bool)
        N = np.column_stack([-T[:, 1], T[:, 0]])
        d = shifts[si] if shifts is not None else np.zeros((len(P), 2))
        cov, top, src = [], [], []
        photo = []
        for sgn in (1.0, -1.0):
            n_ = N * sgn
            e = P + n_ * H[:, None]
            leafy = np.mean([cover_fn(e[:, 0] + n_[:, 0] * o, e[:, 1] + n_[:, 1] * o) for o in (3.0, 6.0, 9.0)], 0) > COVER
            q = [P + n_ * (H * f)[:, None] for f in (0.2, 0.5, 0.8)]
            ph = np.mean([photo_fn(p_[:, 0], p_[:, 1]) for p_ in q], 0)
            photo.append((ph, leafy))
            if height is not None:
                hh = np.array([height(p_[:, 0] + d[:, 0], p_[:, 1] + d[:, 1]) for p_ in q])
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    hm = np.nanmedian(hh, 0)                    # two of the three points: a stray crown is no roof
                hx = np.nanmax(np.where(np.isfinite(hh), hh, -1.0), 0)
            else:
                hm = hx = np.full(len(P), np.nan)
            cov.append(np.isfinite(hm) & (hm >= over) & (ph >= ROOF_PHOTO) & leafy & okp)
            top.append(np.where(np.isfinite(hm), hx, np.nan))
        if height is not None:
            hc = height(P[:, 0] + d[:, 0], P[:, 1] + d[:, 1])
            data_m += float((np.isfinite(hc) & (hc >= over) & okp).sum()) * step
            nodata = ~np.isfinite(_nanmean([height(P[:, 0] + d[:, 0] + N[:, 0] * o, P[:, 1] + d[:, 1] + N[:, 1] * o)
                                            for o in (-2.0, 0.0, 2.0)], 0))
        else:
            nodata = np.ones(len(P), bool)
        # from the photo only, where there is no data: both halves under crowns and wood on both sides
        ph_both = nodata & okp & (photo[0][0] >= ROOF_PHOTO_ONLY) & (photo[1][0] >= ROOF_PHOTO_ONLY) \
            & photo[0][1] & photo[1][1]
        ph_both = _runs_min(ph_both, int(np.ceil(ROOF_RUN[1] / step)))
        for i in range(2):
            c = _runs_min(cov[i], int(np.ceil(ROOF_RUN[0] / step)))
            cov[i] = c
            src.append(np.where(c, 1, np.where(ph_both, 2, 0)))
            cov[i] = c | ph_both
        for i, sgn in enumerate((1.0, -1.0)):
            m = cov[i]
            if not m.any():
                continue
            n_ = N[m] * sgn
            e = P[m] + n_ * H[m][:, None]
            rows.append(np.column_stack([e, n_, T[m], H[m], top[i][m], cov[1 - i][m], src[i][m]]))
    A = np.vstack(rows) if rows else np.zeros((0, 10))
    out = dict(x=A[:, 0], y=A[:, 1], nx=A[:, 2], ny=A[:, 3], tx=A[:, 4], ty=A[:, 5], hw=A[:, 6], top=A[:, 7],
               both=A[:, 8] > 0.5, src=A[:, 9].astype(int), step=step)
    return out, data_m


def roof_cards(R, rng, over, density=1.0, anchor=None):
    """The branches over the road along the covered sides R (roof_sides): per branch a vertical card across the road
    and a flat one. Returns dict: quad (k, 4, 3) local x, y and height over the asphalt (corners: bottom outer, bottom
    inner, top inner, top outer for the vertical card; outer-left, inner-left, inner-right, outer-right for the flat
    one), kind (0 vertical, 1 flat), branch (index of the branch of each card), probe (k, 3, 2): points of the asphalt
    under the card whose highest gives the height of the road there, and foot (branch, 2): the edge point.
    anchor(e, nv, t) -> (ok, out, cap, tree): per branch whether a real tree of the edge holds it, how far out from the
    edge that tree stands, the top of its crown over the asphalt and its index. Without a tree no branch; with one, the
    cards start at it and never rise above it."""
    n = len(R["x"])
    every = ROOF_STEP / max(density, 1e-6)
    if n == 0 or density <= 0:
        z = np.zeros(0)
        return dict(quad=np.zeros((0, 4, 3)), kind=z.astype(int), branch=z.astype(int), probe=np.zeros((0, 3, 2)),
                    foot=np.zeros((0, 2)), height=z, span=z, tree=z.astype(int))
    p = R["step"] / every
    idx = np.flatnonzero(rng.random(n) < p)
    extra = np.flatnonzero(rng.random(n) < max(0.0, p - 1.0))
    idx = np.concatenate([idx, extra])
    k = len(idx)
    a = (rng.random(k) - 0.5) * R["step"]
    t = np.column_stack([R["tx"][idx], R["ty"][idx]]); nv = np.column_stack([R["nx"][idx], R["ny"][idx]])
    e = np.column_stack([R["x"][idx], R["y"][idx]]) + t * a[:, None]
    hw = R["hw"][idx]
    out_ = rng.uniform(*ROOF_OUT, k)
    inn = np.where(R["both"][idx], hw + rng.uniform(*ROOF_OVERLAP, k), hw * rng.uniform(0.45, 0.8, k))
    bottom = over + ROOF_MARGIN + rng.uniform(0.0, 1.5, k)
    top = R["top"][idx]
    want = np.where(np.isfinite(top), top - bottom, rng.uniform(3.0, 6.0, k))
    hgt = np.clip(want, *ROOF_HEIGHT) * rng.uniform(0.85, 1.1, k)
    tree = np.full(k, -1)
    if anchor is not None and k:
        ok, d, cap, tree = (np.asarray(a_) for a_ in anchor(e, nv, t))
        bottom = np.minimum(bottom, np.maximum(over + ROOF_MARGIN, cap - ROOF_HEIGHT[0]))
        hgt = np.minimum(hgt, cap - bottom)
        ok = ok & (hgt >= ROOF_HEIGHT[0] - 1e-6)
        out_ = np.where(ok, np.maximum(d, CLEAR), out_)
        sel = np.flatnonzero(ok)
        idx, a, t, nv, e, hw, out_, inn, bottom, hgt, tree, cap = (v_[sel] for v_ in
                                                               (idx, a, t, nv, e, hw, out_, inn, bottom, hgt, tree, cap))
        k = len(idx)
    else:
        cap = np.full(k, np.inf)
    # vertical card: across the road from out_ m outside the edge to inn m inside it, turned a little about its middle
    o_pt = e + nv * out_[:, None]
    i_pt = e - nv * inn[:, None]
    mid = 0.5 * (o_pt + i_pt)
    ang = np.radians(ROOF_TURN) * (2 * rng.random(k) - 1)
    c, s = np.cos(ang)[:, None], np.sin(ang)[:, None]

    def rot(v):
        return np.column_stack([v[:, 0] * c[:, 0] - v[:, 1] * s[:, 0], v[:, 0] * s[:, 0] + v[:, 1] * c[:, 0]])
    o2, i2 = mid + rot(o_pt - mid), mid + rot(i_pt - mid)
    V = np.stack([np.column_stack([o2, bottom]), np.column_stack([i2, bottom]),
                  np.column_stack([i2, bottom + hgt]), np.column_stack([o2, bottom + hgt])], 1)
    # flat card: the same span across, a little shorter along the road, rising towards the middle of the road
    span = out_ + inn
    half_along = 0.5 * span * rng.uniform(0.6, 0.9, k)
    tilt = np.tan(np.radians(rng.uniform(*ROOF_TILT, k)))
    zc = bottom + rng.uniform(0.25, 0.45, k) * hgt
    zo, zi = zc - 0.5 * span * tilt, zc + 0.5 * span * tilt
    # its lowest leaf over the asphalt (and CLEAR beyond its edge) is where it crosses that line: the outer end,
    # outside it, may be lower
    z_in = zo + (np.maximum(out_ - CLEAR, 0.0) / span) * (zi - zo)
    lift = np.maximum(0.0, over + ROOF_MARGIN - z_in)
    zo, zi = zo + lift, zi + lift
    drop_ = np.maximum(0.0, np.maximum(zo, zi) - cap)          # never above the crown of its tree
    zo, zi = zo - drop_, zi - drop_
    ta = t * half_along[:, None]
    F = np.stack([np.column_stack([o_pt - ta, zo]), np.column_stack([i_pt - ta, zi]),
                  np.column_stack([i_pt + ta, zi]), np.column_stack([o_pt + ta, zo])], 1)
    quad = np.concatenate([V, F])
    kind = np.concatenate([np.zeros(k, int), np.ones(k, int)])
    branch = np.concatenate([np.arange(k), np.arange(k)])
    pr = np.stack([e, e - nv * np.minimum(inn, hw)[:, None] * 0.5, e - nv * np.minimum(inn, 2 * hw)[:, None]], 1)
    probe = np.concatenate([pr, pr])
    if anchor is not None:                                   # the flat card would go under `over`: only the vertical
        low = (zo + (np.maximum(out_ - CLEAR, 0.0) / span) * (zi - zo)) < over + ROOF_MARGIN - 1e-6
        keep = np.concatenate([np.ones(k, bool), ~low])
        quad, kind, branch, probe = quad[keep], kind[keep], branch[keep], probe[keep]
    return dict(quad=quad, kind=kind, branch=branch, probe=probe, foot=e, height=hgt, span=span, tree=tree)


def roof_trees(R, rng, edge=1.0):
    """More trees at the edge of the covered sides, under the roof: (xy,)."""
    return _along(R, rng, ROOF_TREES / max(edge, 1e-6), EDGE_TREES[0], 6.0)[0]
