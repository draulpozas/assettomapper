"""Accesses of the large roundabouts with the entry and the exit apart, and an island between them (ROUNDABOUT_ISLANDS).

network.join_ramps makes one road of the two ramps that OSM draws at each access. With the option on, network.py also keeps
the two ramps ("accesses" in network.json). The road stays as it was, down to the ring; build_track.py widens it on both sides
up to the ramps with asphalt fills, and an island with a kerb goes on top, in the middle. So everything that works along the
road (grade line, names, starts) does not change.

Config: ROUNDABOUT_ISLANDS = True (needs KEEP_ROUNDABOUTS), ROUNDABOUT_LANE = 4.5 (m, width of each ramp).
"""
from __future__ import annotations

import json

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

import mapcfg as M

ON = bool(getattr(M.C, "ROUNDABOUT_ISLANDS", False)) and bool(getattr(M.C, "KEEP_ROUNDABOUTS", False))
LANE = float(getattr(M.C, "ROUNDABOUT_LANE", 4.5) or 4.5)
STEP = 2.0                 # m between the points of a ramp
CORNER = 7.0               # m of the curve between the outer edge of a ramp and the ring
IN = 0.3                   # m the fills go under the carriageways they touch
GAP_LANE, GAP_RING = 0.35, 0.8     # m from the island to the edge of each ramp and to that of the ring
ISLAND_MIN = 1.5           # m: a narrower island is only painted
KERB_H, KERB_W, KERB_RUN, KERB_BURY = 0.18, 0.45, 0.15, 0.05      # like the kerb of the central island (roundabouts.kerb_mesh)
LIFT = 0.012               # m of the paint over the fills and the carriageway
LINE = 0.15                # m: width of the edge lines


def _s(p):
    return np.r_[0.0, np.cumsum(np.hypot(*np.diff(np.asarray(p, float), axis=0).T))]


def _normals(p):
    t = np.gradient(np.asarray(p, float), axis=0)
    t /= np.hypot(*t.T)[:, None] + 1e-12
    return t, np.column_stack([-t[:, 1], t[:, 0]])


def _foot(line, q):
    """Nearest point of the polyline to each q: (distance along it, signed distance, + to its left). Beyond its ends the
    first and last sides go on."""
    a, b = line[:-1], line[1:]
    ab = b - a; L2 = (ab * ab).sum(1)
    u = ((q[:, None] - a[None]) * ab[None]).sum(2) / np.maximum(L2, 1e-12)
    lo = np.zeros(len(a)); hi = np.ones(len(a)); lo[0], hi[-1] = -np.inf, np.inf
    u = np.clip(u, lo, hi)
    d = q[:, None] - (a[None] + u[..., None] * ab[None])
    j = np.argmin((d * d).sum(2), axis=1); k = np.arange(len(q))
    L = np.sqrt(L2)
    cr = ab[j, 0] * d[k, j, 1] - ab[j, 1] * d[k, j, 0]
    return _s(line)[j] + u[k, j] * L[j], cr / np.maximum(L[j], 1e-12)


# ------------------------------------------------------------------------------------------------ network.py
def attach(splits, strokes, ring_nodes, nodes, origin):
    """Entries for network.json of the accesses whose road ends at the ring: [dict(stroke, end, tip, entry, exit)], the
    ramps from the tip to the ring. splits: what _join_pair recorded."""
    import curves
    out = []
    for sp in splits:
        best = None
        for i, st in enumerate(strokes):
            for k, n in enumerate(st["ends"]):
                if st.get("ring") or not isinstance(n, int) or ring_nodes.get(n) != sp["rid"]:
                    continue
                d = float(np.hypot(*(np.asarray(nodes[n]) - sp["m"])))
                if d < 1.0 and (best is None or (st["ref"] == sp["ref"], -d) > best[0]):
                    best = ((st["ref"] == sp["ref"], -d), i, k)
        where = f"{sp['ref']} at UTM {sp['m'][0] + origin[0]:.0f} {sp['m'][1] + origin[1]:.0f}"
        if best is None:
            print(f"  roundabout: no island at the access of {where}: its road does not end there")
            continue
        _, i, k = best
        axis = np.asarray(strokes[i]["pts"], float)
        axis = axis[::-1] if k == 0 else axis
        s_tip = float(_foot(axis, np.asarray(sp["entry"], float)[:1])[0][0])
        s = _s(axis)
        before = axis[(s > s_tip - 60) & (s < s_tip - 10)]          # the ramps leave the road without a corner
        side, ok = [], True
        ramps = {}
        for kind in ("entry", "exit"):
            raw = np.asarray(sp[kind], float)
            full = np.vstack([before, raw])
            xy, _ = curves.smooth(full, straight=(len(before) > 0, False), step=STEP)
            a = float(_foot(xy, raw[:1])[0][0]); sx = _s(xy)
            si = np.linspace(max(a, 0.0), sx[-1], max(6, int((sx[-1] - a) / STEP) + 1))
            p = np.column_stack([np.interp(si, sx, xy[:, c]) for c in (0, 1)])
            ramps[kind] = p
            side.append(float(np.median(_foot(axis, p[len(p) // 2:])[1])))
        if side[0] * side[1] >= 0 or abs(side[0] - side[1]) < 1.0:
            print(f"  roundabout: no island at the access of {where}: its two ramps run along the same side")
            continue
        out.append(dict(stroke=i, end=k, tip=np.round(sp["entry"][0], 3).tolist(),
                        **{kd: np.round(p, 3).tolist() for kd, p in ramps.items()}))
    print(f"  roundabouts: {len(out)} of {len(splits)} accesses with the entry and the exit apart")
    return out


# ------------------------------------------------------------------------------------------------ geometry of an access
def lanes(axis, hw, acc):
    """The two lanes of an access. axis, hw: the road as a polyline towards the ring and its half-width. Returns
    {"entry": lane, "exit": lane}, each from the tip to the ring: dict(xy=centre, half=, side=+1 left of the axis / -1,
    outer=, inner=edges, t=, s=). At the tip a lane is half of the road; from there it widens or narrows to LANE m."""
    out = {}
    s_ax = _s(axis)
    for kind in ("entry", "exit"):
        p = np.asarray(acc[kind], float)
        sa, la = _foot(axis, p)
        side = 1.0 if np.median(la[len(la) // 2:]) > 0 else -1.0
        d = np.maximum(la * side, 0.0)                              # distance from the axis, outwards
        w = np.interp(sa, s_ax, hw)
        s = _s(p)
        half = np.minimum(LANE / 2, w + 0.1 * s) if LANE / 2 > w[0] else np.full(len(p), LANE / 2)
        outer = np.maximum(half, w - d); inner = np.maximum(-half, -d)
        outer, inner = (gaussian_filter1d(v, 1.5, mode="nearest") for v in (outer, inner))
        t, left = _normals(p)
        n = left * side
        c = p + ((outer + inner) / 2)[:, None] * n
        out[kind] = dict(xy=c, half=(outer - inner) / 2, side=side, outer=p + outer[:, None] * n,
                         inner=p + inner[:, None] * n, t=t, s=_s(c), off=d + outer - w)
    return out


_NET = None


def _net():
    global _NET
    if _NET is None:
        _NET = json.loads(M.NETWORK.read_text(encoding="utf-8")) if M.NETWORK.exists() else {}
    return _NET


def accesses():
    """{(stroke id, end): access} of network.json; empty with the option off."""
    return {(a["stroke"], a["end"]): a for a in _net().get("accesses", [])} if ON else {}


def extra_asphalt():
    """Asphalt of the accesses beside the roads, for what must stay off it (trees, houses, terrain texture):
    [(points (n, 2), half-width (n,))], to add to those of the strokes of network.json."""
    import widthmap
    out = []
    st = {s["id"]: s for s in _net().get("strokes", [])}
    for (i, k), acc in accesses().items():
        pts = np.asarray(st[i]["pts"], float)
        hw = widthmap.halfwidths(st[i]["ref"], pts, _net()["sections"][st[i]["cls"]]["hw"])
        ln = lanes(pts[::-1] if k == 0 else pts, hw[::-1] if k == 0 else hw, acc)
        for v in ln.values():
            out.append((v["xy"], v["half"]))
        a, b = ln["entry"], ln["exit"]                              # the island between them
        u = np.linspace(0, 1, 60)
        A, B = (np.column_stack([np.interp(u * v["s"][-1], v["s"], v["xy"][:, c]) for c in (0, 1)]) for v in (a, b))
        n = max(2, int(np.hypot(*(A - B).T).max() / 2) + 1)
        mid = np.vstack([A + f * (B - A) for f in np.linspace(0, 1, n)])
        out.append((mid, np.full(len(mid), 1.5)))
    return out


def drop(margin):
    """Function (x, y) -> which points are on that asphalt or less than margin m from it."""
    ex = extra_asphalt()
    tree = cKDTree(np.vstack([p for p, _ in ex])); hw = np.concatenate([h for _, h in ex])

    def f(x, y):
        d, i = tree.query(np.column_stack([np.ravel(x), np.ravel(y)]))
        return (d < hw[i] + margin).reshape(np.shape(x))
    return f


# ------------------------------------------------------------------------------------------------ build_track.py
class Lane:
    """A ramp with the attributes of build_track.Stroke that the terrain, the marks and the signs use. The road it
    belongs to is st; travel: +1 if the points go in the direction of the traffic (entry), -1 if against it (exit)."""

    def __init__(self, st, kind, g):
        self.st, self.kind, self.ref, self.cls = st, kind, st.ref, st.cls
        self.id = st.id
        self.side = g["side"]; self.travel = 1 if kind == "entry" else -1
        self.xy, self.hwv = g["xy"], g["half"]
        self.outer, self.inner, self.off = g["outer"], g["inner"], g["off"]
        self.t, self.left = _normals(self.xy)
        self.s = _s(self.xy)
        self.hw = float(self.hwv.max())
        n = len(self.xy)
        self.keep = np.ones(n, bool); self.free = np.zeros(n, int); self.zb = np.zeros(n); self.e = np.zeros(n)
        self.ends = []; self.ring = False; self.route = False
        self.z = None; self.zover = None
        self.tree = cKDTree(self.xy)
        self.k = np.gradient(np.unwrap(np.arctan2(self.t[:, 1], self.t[:, 0]))) / np.maximum(np.gradient(self.s), 1e-6)

    def set_z(self, zfun):
        offs = np.array([-1, -0.5, 0, 0.5, 1])[None, :] * self.hwv[:, None]
        q = self.xy[:, None] + offs[..., None] * self.left[:, None]
        self.zover = zfun(q.reshape(-1, 2)).reshape(-1, 5)
        self.z = self.zover[:, 2].copy()

    def edge_z(self, i, side):
        return self.zover[i, 4 if side > 0 else 0]


def _cross(P, Q):
    """First crossing of the polyline P with the polyline Q: (position in P, position in Q), in points, or None."""
    a, r = P[:-1], np.diff(P, axis=0); c, s = Q[:-1], np.diff(Q, axis=0)
    den = r[:, None, 0] * s[None, :, 1] - r[:, None, 1] * s[None, :, 0]
    ca = c[None] - a[:, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        u = (ca[..., 0] * s[None, :, 1] - ca[..., 1] * s[None, :, 0]) / den
        v = (ca[..., 0] * r[:, None, 1] - ca[..., 1] * r[:, None, 0]) / den
    i, j = np.nonzero((u >= 0) & (u <= 1) & (v >= 0) & (v <= 1))
    if not len(i):
        return None
    k = np.argmin(i + u[i, j])
    return float(i[k] + u[i[k], j[k]]), float(j[k] + v[i[k], j[k]])


def _at(P, u):
    u = np.clip(np.atleast_1d(u), 0, len(P) - 1)
    return np.column_stack([np.interp(u, np.arange(len(P)), P[:, c]) for c in (0, 1)])


def ring_line(halves, off=0.0):
    """Closed line around a roundabout (its two halves), off m outside the outer edge of the ring, every metre, and its
    centre."""
    a = halves[0].xy; pts, hw = a, halves[0].hwv
    for h in halves[1:]:
        b, w = (h.xy, h.hwv) if np.hypot(*(h.xy[0] - pts[-1])) < np.hypot(*(h.xy[-1] - pts[-1])) else (h.xy[::-1], h.hwv[::-1])
        pts = np.vstack([pts, b[1:]]); hw = np.r_[hw, w[1:]]
    if np.hypot(*(pts[0] - pts[-1])) > 0.01:
        pts = np.vstack([pts, pts[:1]]); hw = np.r_[hw, hw[:1]]
    s = _s(pts); si = np.linspace(0, s[-1], max(12, int(s[-1])))
    p = np.column_stack([np.interp(si, s, pts[:, c]) for c in (0, 1)]); w = np.interp(si, s, hw)
    c = p[:-1].mean(0)
    t = np.roll(p[:-1], -1, 0) - np.roll(p[:-1], 1, 0); t /= np.hypot(*t.T)[:, None]
    n = np.column_stack([t[:, 1], -t[:, 0]])
    n *= np.sign((n * (p[:-1] - c)).sum(1).mean())
    n = np.vstack([n, n[:1]])
    return p + (w + off)[:, None] * n, c


def _arc(R, a, b):
    """Points of the closed line R from position a to b, the shorter way round."""
    n = len(R) - 1
    d = (b - a + n / 2) % n - n / 2
    k = np.linspace(a, a + d, max(2, int(abs(d)) + 1)) % n
    return _at(R, k)


def _height(st, q):
    """Like build_track._surface_z, but between two rows the height goes from one to the other, like in the mesh: with that of
    the nearest row, a fill of 60 m on a 5 % grade is a staircase with 10 cm steps."""
    n = len(st.xy)
    _, j = st.tree.query(q)
    best = None
    for i0 in (np.clip(j - 1, 0, n - 2), np.clip(j, 0, n - 2)):
        ab = st.xy[i0 + 1] - st.xy[i0]
        u = ((q - st.xy[i0]) * ab).sum(1) / (ab * ab).sum(1)
        uc = np.clip(u, 0, 1)
        d = np.hypot(*(q - st.xy[i0] - uc[:, None] * ab).T)
        if best is None:
            best = [i0, u, uc, d]
        else:
            m = d < best[3]
            best = [np.where(m, a, b) for a, b in zip((i0, u, uc, d), best)]
    i0, u, f, _ = best
    ab = st.xy[i0 + 1] - st.xy[i0]; L = np.hypot(*ab.T)
    lat = (ab[:, 0] * (q - st.xy[i0])[:, 1] - ab[:, 1] * (q - st.xy[i0])[:, 0]) / L
    hw = st.hwv[i0] * (1 - f) + st.hwv[i0 + 1] * f
    c = np.clip((np.clip(lat, -hw, hw) / hw + 1) * 2, 0, 4); c0 = np.minimum(c.astype(int), 3); fc = c - c0
    z = 0.0
    for i, w in ((i0, 1 - f), (i0 + 1, f)):
        cols = st.columns_z
        z = z + w * (cols[i, c0] * (1 - fc) + cols[i, c0 + 1] * fc)
    past = np.where((i0 == 0) & (u < 0), -u * L, 0) + np.where((i0 == n - 2) & (u > 1), (u - 1) * L, 0)
    return z, np.hypot(np.maximum(np.abs(lat) - hw, 0), past)


def split(st, k, halves, acc, fill, crown):
    """Both sides of the access k (0 / 1, end of the road st) of a roundabout, from its edges to its ramps: the fills, in
    the format of build_track._fill. Fills st.splits[k]. None if the shape does not allow it (it gets a normal join)."""
    sl = slice(None, None, -1) if k == 0 else slice(None)
    axis = st.xy[sl]
    g = lanes(axis, st.hwv[sl], acc)
    for o in (st, *halves):                                         # heights of the 5 columns of the carriageway
        own = o.z[:, None] - crown * np.abs(np.array([-1, -0.5, 0, 0.5, 1]))[None] * o.hwv[:, None]
        o.columns_z = own if o.zover is None else np.where(np.isnan(o.zover), own, o.zover)
    R0, c = ring_line(halves); Rin, _ = ring_line(halves, -IN)
    fills, ls, corner = [], {}, {}
    half = lambda q: np.argmin(np.vstack([_height(h, q)[1] for h in halves]), axis=0)

    def zfun(q):
        # like build_track._blend_z: that of the road and that of the ring at their edges, by distance
        za, da = _height(st, q)
        zr = np.vstack([_height(h, q)[0] for h in halves]); dr = np.vstack([_height(h, q)[1] for h in halves])
        b = half(q); i = np.arange(len(q))
        zb, db = zr[b, i], dr[b, i]
        w = (db + 1e-3) / (da + db + 2e-3)
        return w * za + (1 - w) * zb

    edge = {sd: st.edge_xy(sd * (-1 if k == 0 else 1))[sl] for sd in (1, -1)}
    for kind, v in g.items():
        sd = int(v["side"]); O = v["outer"]
        inside = np.flatnonzero(v["off"] <= 0.03)
        i0 = int(inside[-1]) if len(inside) else 0
        if i0 >= len(O) - 3:
            return None
        # a ramp that meets the ring at a small angle ends with its outer edge still outside: the edge goes straight on
        O = np.vstack([O[i0:], O[-1] + np.arange(1, 9)[:, None] * v["t"][-1]])
        x = _cross(O, R0)
        if x is None:
            return None
        # corner with the ring: from CORNER m before the edge of the ring to as far along it
        so = _s(O); sx = float(np.interp(x[0], np.arange(len(O)), so))
        X = _at(O, x[0])[0]
        tr = _normals(R0[:-1])[0][int(x[1]) % (len(R0) - 1)]
        away = 1.0 if float(tr @ (X - axis[-1])) > 0 else -1.0       # away from the axis along the ring
        to = _at(O, min(x[0] + 1, len(O) - 1))[0] - _at(O, max(x[0] - 1, 0))[0]
        sin = abs(tr[0] * to[1] - tr[1] * to[0]) / (np.hypot(*to) + 1e-9)
        ext = min(CORNER / max(sin, 0.3), 18.0)
        a0 = max(sx - ext, 0.35 * sx)
        A = np.column_stack([np.interp(a0, so, O[:, j]) for j in (0, 1)])[0]
        n = len(R0) - 1
        B = _at(R0, (x[1] + away * ext) % n)[0]
        u = np.linspace(0, 1, 14)[:, None]
        curve = (1 - u) ** 2 * A + 2 * u * (1 - u) * X + u ** 2 * B
        # back along the ring and along the edge of the road, IN m under both
        E = edge[sd]; left = _normals(axis)[1]
        Ein = E - IN * sd * left
        e0 = float(_foot(Ein, O[:1])[0][0]); se = _s(Ein)
        y = _cross(Ein[max(0, len(Ein) - 60):], Rin)
        if y is None:
            return None
        ye = y[0] + max(0, len(Ein) - 60)
        rows = np.flatnonzero((se > e0 + 0.5) & (np.arange(len(Ein)) < ye - 0.05))
        back = np.vstack([_arc(Rin, (x[1] + away * ext) % n, y[1]), Ein[rows][::-1], _at(Ein, np.interp(e0, se, np.arange(len(Ein))))])
        poly = np.vstack([O[so < a0 - 0.05], curve, back])
        f = fill(poly, zfun, (poly.min(0) + poly.max(0)) / 2)
        if f is None:
            return None
        f["reach"] = float(np.hypot(*(poly - f["center"]).T).max())
        fills.append(_no_slivers(f))
        ls[kind] = Lane(st, kind, v)
        corner[kind] = i0 + np.searchsorted(so, a0) - 1
    for ln in ls.values():
        ln.zfun = zfun
        ln.set_z(zfun)
        ln.halves = halves
        d = np.vstack([_height(h, ln.xy)[1] for h in halves]).min(0)
        ln.keep = d > 0.5                                          # its rows on the ring belong to the ring
        ln.last = int(np.flatnonzero(d > 0.2)[-1]) if (d > 0.2).any() else 0
        ln.corner = int(corner[ln.kind])                           # last point before the curve of its outer edge
        ln.ride = np.arange(len(ln.xy)) <= np.flatnonzero(ln.keep).max(initial=0) + 2        # and a little way onto it
        sa = np.clip(_foot(axis, ln.xy)[0], 0, st.s[-1])
        ln.at = np.maximum.accumulate(sa)                          # position along the axis of each of its points
        ln.road_s = st.s[-1] - sa if k == 0 else sa
        ln.joins = dict.fromkeys(range(len(ln.xy)), (0.0, halves[0].ref))
    st.splits[k] = dict(lanes=ls, zfun=zfun, halves=halves, axis=axis, s_tip=float(_foot(axis, np.array([acc["tip"]], float))[0][0]),
                        center=c)
    st.splits[k]["island"] = islands(st.splits[k])
    return fills


def all_lanes(strokes):
    return [ln for st in strokes for sp in getattr(st, "splits", {}).values() for ln in sp["lanes"].values()]


def rows(st):
    """Rows of the road between the tip of its islands and the ring, with other asphalt on both sides."""
    out = np.zeros(len(st.xy), bool)
    for sp in getattr(st, "splits", {}).values():
        out |= sp["rows"]
    return out


def _no_slivers(f, least=0.01):
    """Takes out of the mesh of a fill the triangles narrower than 1 cm, between points of its outline that are almost in
    line: with the heights of both sides they stood upright."""
    p, z, t = f["mesh"]; t = np.asarray(t)
    e = [p[t[:, (i + 1) % 3]] - p[t[:, i]] for i in range(3)]
    area2 = np.abs(e[0][:, 0] * e[1][:, 1] - e[0][:, 1] * e[1][:, 0])
    f["mesh"] = (p, z, t[area2 / np.max([np.hypot(*v.T) for v in e], axis=0) > least])
    return f


# ------------------------------------------------------------------------------------------------ island
def _outlines(mask, gx, gy, h, soft=2.0):
    """Outlines (closed, anticlockwise, a point every 0.4 m) of the regions of a grid mask, the largest first, without the
    staircase of the grid."""
    import contourpy
    from scipy.ndimage import distance_transform_edt, gaussian_filter
    f = gaussian_filter(distance_transform_edt(mask) - distance_transform_edt(~mask), soft)
    out = []
    for ln in contourpy.contour_generator(gx, gy, f).lines(0.0):
        ln = np.asarray(ln, float)
        area = 0.5 * float(np.sum(ln[:-1, 0] * ln[1:, 1] - ln[1:, 0] * ln[:-1, 1])) if len(ln) > 3 else 0.0
        if abs(area) < 1.0 or np.hypot(*(ln[0] - ln[-1])) > h:
            continue
        s = _s(ln); si = np.linspace(0, s[-1], max(8, int(s[-1] / 0.4)) + 1)[:-1]
        q = np.column_stack([np.interp(si, s, ln[:, c]) for c in (0, 1)])
        out.append((abs(area), q if area > 0 else q[::-1]))
    return [q for _, q in sorted(out, key=lambda x: -x[0])]


def islands(sp):
    """Between the two ramps of an access: dict(raised=outline of the island with a kerb or None, painted=outlines of what is
    only painted: its tip, or all of it if it is narrower than ISLAND_MIN)."""
    from matplotlib.path import Path as MPath
    from scipy.ndimage import distance_transform_edt, label
    a, b = sp["lanes"]["entry"], sp["lanes"]["exit"]
    gap = np.vstack([a.inner, b.inner[::-1]])
    R0, _ = ring_line(sp["halves"])
    h = 0.1
    lo, hi = gap.min(0) - 1, gap.max(0) + 1
    gx, gy = np.arange(lo[0], hi[0], h), np.arange(lo[1], hi[1], h)
    X, Y = np.meshgrid(gx, gy); G = np.column_stack([X.ravel(), Y.ravel()])
    ok = MPath(gap).contains_points(G) & ~MPath(R0).contains_points(G)
    dense = lambda p: np.vstack([_at(p, np.arange(0, len(p) - 1 + 1e-9, 0.1))])
    dl = np.where(ok, cKDTree(np.vstack([dense(a.inner), dense(b.inner)])).query(G)[0], 0.0).reshape(X.shape)
    dr = cKDTree(dense(R0)).query(G)[0].reshape(X.shape)
    ok = (dl > GAP_LANE) & (dr > GAP_RING)
    flat = (dl > LINE) & (dr > GAP_RING / 2)                       # the paint can go up to the lines beside it

    def opened(m, r):
        core = distance_transform_edt(m) * h > r
        return distance_transform_edt(~core) * h <= r if core.any() else core

    r = ISLAND_MIN / 2
    big = opened(ok, r)
    raised = None
    if big.any():
        lab, n = label(big)
        big = lab == 1 + int(np.argmax(np.bincount(lab.ravel())[1:]))
        if big.sum() * h * h > 4.0:
            raised = next(iter(_outlines(big, gx, gy, h)), None)
    rest = flat if raised is None else flat & (distance_transform_edt(~big) * h > 0.5)
    rest = opened(rest, 0.2)
    return dict(raised=raised, painted=[q for q in _outlines(rest, gx, gy, h, 1.0)] if rest.any() else [])


def island_meshes(strokes, fill, L):
    """[(kerb mesh, paving mesh)] of the raised islands, each (pos, uv, tris). The kerb rises KERB_H in KERB_RUN m, from under
    the asphalt, like that of the central island, so a car can climb it; the paving is flush with it, 1.2 cm under its top
    at most."""
    from meshutil import orient_up, strip_tris
    out = []
    for sp in (sp for st in strokes for sp in st.splits.values()):
        P = sp["island"]["raised"]
        if P is None:
            continue
        _, left = _normals(np.vstack([P[-1], P, P[0]])); n = left[1:-1]                 # inwards: P is anticlockwise
        loop = lambda v: np.vstack([v, v[:1]])
        drop = KERB_BURY * KERB_RUN / KERB_H
        cols = [(P - drop * n, -KERB_BURY), (P + KERB_RUN * n, KERB_H), (P + KERB_W * n, KERB_H)]
        u = _s(loop(P)); u = u / u[-1] * 2 * max(1, round(u[-1] / 2))                  # whole red and white pieces
        V = np.zeros((len(P) + 1, 3, 3)); U = np.zeros((len(P) + 1, 3, 2))
        for k, (q, dz) in enumerate(cols):
            q = loop(q)
            V[:, k, 0], V[:, k, 2] = L(q[:, 0], q[:, 1])
            V[:, k, 1] = sp["zfun"](q) + dz
            U[:, k, 0] = u; U[:, k, 1] = (0.0, 0.45, 1.0)[k]
        pos = V.reshape(-1, 3)
        top = fill(P + (KERB_W - 0.02) * n, lambda q: sp["zfun"](q) + KERB_H, P.mean(0))
        paving = None
        if top is not None:
            q, z, t = _no_slivers(top)["mesh"]
            X, Z = L(q[:, 0], q[:, 1]); pv = np.column_stack([X, z, Z])
            paving = (pv, q / 1.6, orient_up(pv, np.asarray(t)))
        out.append(((pos, U.reshape(-1, 2), orient_up(pos, strip_tris(len(P) + 1, 3))), paving))
    return out


def paving_texture(rng, px=256):
    """Reddish pavers, 1.6 x 1.6 m: rows of 20 x 10 cm bricks with a light joint (made here, no photo)."""
    from scipy.ndimage import gaussian_filter
    u = (np.arange(px) + 0.5) / px * 1.6
    row = np.floor(u / 0.1).astype(int)
    img = np.zeros((px, px, 3))
    tone = rng.uniform(0.86, 1.10, (16, 8)); hue = rng.uniform(-0.03, 0.03, (16, 8))
    for i in range(px):
        x = (u + 0.1 * (row[i] % 2)) % 1.6
        b = np.floor(x / 0.2).astype(int) % 8
        joint = np.minimum(np.minimum(x % 0.2, 0.2 - x % 0.2), min(u[i] % 0.1, 0.1 - u[i] % 0.1)) < 0.004
        c = np.array([0.50, 0.27, 0.21])[None] * tone[row[i], b][:, None]
        c[:, 0] += hue[row[i], b]
        img[i] = np.where(joint[:, None], (0.50, 0.46, 0.42), c)
    noise = gaussian_filter(rng.standard_normal((px, px)), 1.2, mode="wrap")
    return (np.clip(img * (1 + 0.06 * noise / noise.std())[..., None], 0, 1) * 255).astype(np.uint8)


# ------------------------------------------------------------------------------------------------ paint and signs
def hatch_texture(px=128):
    """White diagonal bands 0.4 m wide every 1.2 m (alpha), 1.2 x 1.2 m."""
    y, x = np.mgrid[0:px, 0:px]
    on = ((x + y) % px) < px / 3
    img = np.full((px, px, 4), 215, np.uint8); img[..., 3] = np.where(on, 255, 0)
    return img


def _ribbon(line, off, width, zfun, L):
    """Painted line along a polyline, off m to its left: (Q (n, 2, 3), UV) with the solid line of markings.center_atlas."""
    line = np.asarray(line, float); s = _s(line); si = np.linspace(0, s[-1], max(2, int(s[-1] / 0.5) + 1))
    p = np.column_stack([np.interp(si, s, line[:, c]) for c in (0, 1)])
    _, left = _normals(p)
    Q = np.zeros((len(p), 2, 3)); UV = np.zeros((len(p), 2, 2))
    for k, sg in enumerate((-1, 1)):
        q = p + (off + sg * width / 2)[:, None] * left if np.ndim(off) else p + (off + sg * width / 2) * left
        Q[:, k, 0], Q[:, k, 2] = L(q[:, 0], q[:, 1]); Q[:, k, 1] = zfun(q) + LIFT
        UV[:, k, 0] = (8 * 64 + 2 + (0.5 + sg * 0.16) * 60) / 1024                   # the inside of the line, all paint
    UV[..., 1] = (si / 25.0)[:, None]
    return Q, UV


def paint(st, edge_line, L):
    """Lines of the accesses of a road: [(Q, UV)] for the texture of the centre lines. Solid lines at the outer edge of both
    ramps (if the road has edge lines: edge_line = m from the axis, else None) and on both sides of the island."""
    out = []
    for sp in st.splits.values():
        for ln in sp["lanes"].values():
            z = sp["zfun"]; sd = ln.side
            if edge_line is not None:
                o = ln.outer[: ln.corner + 1]
                if len(o) > 2:
                    out.append(_ribbon(o, -sd * (ln.st.hw - edge_line), LINE, z, L))
            # beside the island: from where the two ramps part until the ring
            other = sp["lanes"]["exit" if ln.kind == "entry" else "entry"]
            far = cKDTree(other.inner).query(ln.inner)[0] > 2 * LINE
            on = np.flatnonzero(far & ln.keep)
            if len(on) > 2:
                out.append(_ribbon(ln.inner[on[0]: on[-1] + 1], sd * LINE / 2, LINE, z, L))
    return out


def hatch(strokes, fill, L):
    """What is only painted of the islands: [(pos, uv, tris)] for hatch_texture."""
    from meshutil import orient_up
    out = []
    for sp in (sp for st in strokes for sp in st.splits.values()):
        ax = sp["axis"][-1] - sp["axis"][np.searchsorted(_s(sp["axis"]), sp["s_tip"])]
        ax = ax / np.hypot(*ax); nr = np.array([-ax[1], ax[0]])
        for P in sp["island"]["painted"]:
            f = fill(P, sp["zfun"], P.mean(0))
            if f is None:
                continue
            q, z, t = f["mesh"]
            X, Z = L(q[:, 0], q[:, 1]); pos = np.column_stack([X, z + 2 * LIFT, Z])
            out.append((pos, np.column_stack([q @ ax, q @ nr]) / 1.2, orient_up(pos, np.asarray(t))))
    return out


def lane_grid(ln, L, across=4.0):
    """Grid of the last metres of a ramp, like those of build_track.road_grid, for markings.rect_world: (s, offs, P, fade)."""
    s = np.arange(0, ln.s[ln.last], 0.5); offs = np.linspace(-across / 2, across / 2, 9)
    at = lambda v: np.column_stack([np.interp(s, ln.s, v[:, c]) for c in (0, 1)])
    p, left = at(ln.xy), at(ln.left)
    q = p[:, None] + offs[None, :, None] * left[:, None]
    P = np.zeros((len(s), len(offs), 3))
    P[..., 0], P[..., 2] = L(q[..., 0], q[..., 1])
    P[..., 1] = ln.zfun(q.reshape(-1, 2)).reshape(q.shape[:2]) + LIFT
    return s, offs, P, np.zeros(len(s))


def give_way(st, rect_world, cell, L):
    """The give way painted at the end of each entry."""
    out = []
    for sp in st.splits.values():
        ln = sp["lanes"]["entry"]
        g = lane_grid(ln, L, min(4.0, 2 * float(ln.hwv[ln.last]) - 0.5))
        r = rect_world(g, g[0][-1] - 7.8, 7.5, g[1][0], g[1][-1] - g[1][0], cell, 1) if g[0][-1] > 8 else None
        if r is not None:
            out.append(r)
    return out


def signs(st, k, advance):
    """Signs of a split access, like those of signs.place: roundabout ahead on the road (P-4), and give way (R-1) and
    roundabout (R-402) on the right of the entry."""
    sp = st.splits[k]; ln = sp["lanes"]["entry"]; dr = 1 if k == 1 else -1
    out = [dict(kind="tri", key="yield", st=ln, i=max(ln.last - 2, 0), dir=1),
           dict(kind="round", key="round_ahead", st=ln, i=max(ln.last - 6, 0), dir=1)]
    i = (0 if k == 0 else len(st.xy) - 1) - dr * int(advance / 2)
    if 0 <= i < len(st.xy) and st.keep[i]:
        out.append(dict(kind="tri", key="roundabout", st=st, i=int(i), dir=dr))
    return out


# ------------------------------------------------------------------------------------------------ AI, traffic and starts
def beside(st, i, d):
    """Where the traffic goes in row i of the road in direction d (+1 / -1 along its points), if its entry and its exit are
    apart there: dict(xy, t (direction of travel), z, half, lane); None anywhere else."""
    for k, sp in getattr(st, "splits", {}).items():
        if not sp["rows"][i]:
            continue
        ln = sp["lanes"]["entry" if d == (1 if k == 1 else -1) else "exit"]
        sa = st.s[i] if k == 1 else st.s[-1] - st.s[i]
        u = float(np.interp(sa, ln.at + 1e-6 * np.arange(len(ln.at)), np.arange(len(ln.at))))
        xy = _at(ln.xy, u)
        return dict(xy=xy[0], t=_at(ln.t, u)[0] * ln.travel, z=float(ln.zfun(xy)[0]), half=float(np.interp(u, np.arange(len(ln.hwv)), ln.hwv)),
                    lane=ln, u=u)
    return None


def outer_edge(st, i, side, margin):
    """Point margin m outside the asphalt on that side (+1 left of the road) of row i, and its height; None if the entry and
    the exit are not apart there."""
    for k, sp in getattr(st, "splits", {}).items():
        if sp["rows"][i]:
            d = side if k == 1 else -side                           # the sides of the lanes are those of who goes to the ring
            ln = next(v for v in sp["lanes"].values() if v.side == d)
            b = beside(st, i, (1 if k == 1 else -1) * (1 if ln.kind == "entry" else -1))
            n = _at(ln.left, b["u"])[0] * ln.side
            q = b["xy"] + (b["half"] + margin) * n
            return q, b["z"]
    return None


def loop_part(st, idx, d):
    """Stretch of the AI loop (rows idx of the road, in order, direction d) along its lane where the entry and the exit are
    apart: (first, last) = points (xy, t, half) that replace the rows of that part at the start / at the end of the stretch,
    or None, and the mask of the rows that stay."""
    keep = np.ones(len(idx), bool); parts = [None, None]
    for k, sp in getattr(st, "splits", {}).items():
        on = sp["rows"][idx]
        if not on.any():
            continue
        entry = d == (1 if k == 1 else -1)
        ln = sp["lanes"]["entry" if entry else "exit"]
        r = np.arange(0, max(ln.last - 1, 1))                       # up to a few metres from the ring
        r = r if entry else r[::-1]
        parts[1 if entry else 0] = (ln.xy[r], ln.t[r] * ln.travel, ln.hwv[r])
        keep &= ~on
    return parts, keep


def ring_trim(st, idx, other, d, trim, end):
    """Rows of a ring that the AI loop leaves out at one end of its stretch idx (direction d): up to where the ramp it comes
    from (end = 0) or goes to (end = 1), on the road other, meets the ring, and 8 m more; trim if that road is not split."""
    best = None
    for sp in getattr(other, "splits", {}).values():
        if st in sp["halves"]:
            ln = sp["lanes"]["entry" if end == 0 else "exit"]
            at = np.hypot(*(st.xy[idx] - ln.xy[-1]).T)
            j = int(np.argmin(at))
            if best is None or at[j] < best[0]:
                best = (at[j], j)
    if best is None or best[0] > 6.0:
        return trim
    return (best[1] if end == 0 else len(idx) - 1 - best[1]) + 4


def reach(strokes, node):
    """Radius of the traffic intersection that covers the ends of both ramps of a split access at that junction, or 0."""
    out = 0.0
    for st in strokes:
        for k, sp in getattr(st, "splits", {}).items():
            if st.ends[k] == node:
                out = max(out, *(float(np.hypot(*(ln.xy[-1] - sp["axis"][-1]))) + 6.0 for ln in sp["lanes"].values()))
    return out


def on_island(strokes):
    """Function that tells which points (n, 2) are on an island with a kerb, or under its foot (AC must not read it as the
    road of the AI line). None if there is none."""
    from matplotlib.path import Path as MPath
    ps = [MPath(np.vstack([P, P[:1]])) for st in strokes for sp in getattr(st, "splits", {}).values()
          for P in [sp["island"]["raised"]] if P is not None]
    if not ps:
        return None
    lo = np.array([p.vertices.min(0) for p in ps]) - 1.0; hi = np.array([p.vertices.max(0) for p in ps]) + 1.0

    def on(q):
        q = np.atleast_2d(q)
        out = np.zeros(len(q), bool)
        near = ((q[:, None] >= lo) & (q[:, None] <= hi)).all(2)         # (points, islands): the outline only of the ones close by
        for i in np.flatnonzero(near.any(0)):
            k = near[:, i]
            out[k] |= ps[i].contains_points(q[k], radius=0.05) | ps[i].contains_points(q[k], radius=-0.05)
        return out
    return on
