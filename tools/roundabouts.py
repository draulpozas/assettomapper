"""OSM roundabouts (junction=roundabout) that a road of the map goes through, so that they can be seen coming.

The small ones (radius < ROUNDABOUT_MIN_R) are left as a junction or a straight passage (network.py merges their
nodes). On the big ones the road follows the ring and this adds: red and white kerb around the island, which a car can
climb (and shrubs inside, trees.py), roundabout warning (P-4) before arriving, give way (R-1) and roundabout (R-402) at
the entry, and the give-way marking painted in the lane. In both directions of the road.

Config (optional): ROUNDABOUT_MARKS = True, ROUNDABOUT_MIN_R = 18.0 (m, radius of the ring centreline).
"""
from __future__ import annotations

import json

import numpy as np

import mapcfg as M

ON = getattr(M.C, "ROUNDABOUT_MARKS", True)
MIN_R = float(getattr(M.C, "ROUNDABOUT_MIN_R", 18.0))
_RINGS = None


def rings():
    """OSM roundabouts in local coordinates: [dict(c=(x, y), r=median radius of the centreline, ta/tr=shape of the ring
    in polar coordinates around c (sorted angles and radius))]. The ways of a roundabout are grouped because they share
    nodes (before, by proximity of 80 m: it joined two neighbouring roundabouts into a false one of radius 10-70 m)."""
    global _RINGS
    if _RINGS is not None:
        return _RINGS
    _RINGS = []
    if not ON or not M.OSM.exists():
        return _RINGS
    T = M.to_utm()
    d = json.loads(M.OSM.read_text(encoding="utf-8"))
    ways = []
    for e in d["elements"]:
        t = e.get("tags", {})
        if e["type"] != "way" or t.get("junction") not in ("roundabout", "circular") or "geometry" not in e:
            continue
        g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [M.WIN["x0"], M.WIN["y0"]]
        nodes = set(e.get("nodes", [])) or {tuple(np.round(g[0], 1)), tuple(np.round(g[-1], 1))}
        ways.append((g, nodes))
    # union of ways that share some node (or end)
    par = list(range(len(ways)))
    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i
    for i in range(len(ways)):
        for j in range(i + 1, len(ways)):
            if ways[i][1] & ways[j][1]:
                par[find(i)] = find(j)
    groups = {}
    for i, (g, _) in enumerate(ways):
        groups.setdefault(find(i), []).append(g)
    for gr in groups.values():
        # points every 1 m along the ways: the centre does not drift to where OSM puts more vertices
        S = []
        for g in gr:
            seg = np.linalg.norm(np.diff(g, axis=0), axis=1); sl = np.r_[0, np.cumsum(seg)]
            if sl[-1] <= 0:
                continue
            ss = np.arange(0, sl[-1], 1.0)
            S.append(np.column_stack([np.interp(ss, sl, g[:, 0]), np.interp(ss, sl, g[:, 1])]))
        if not S:
            continue
        G = np.vstack(S)
        c = G.mean(0)
        dd = np.hypot(*(G - c).T)
        r = float(np.median(dd))
        # a real ring (not a loose piece or two roundabouts together): points around the centre and similar radius
        ang = np.arctan2(*(G - c)[:, ::-1].T)
        sa = np.sort(ang)
        gap = np.max(np.diff(np.r_[sa, sa[0] + 2 * np.pi]))
        if r >= MIN_R and gap < np.radians(150) and dd.max() - dd.min() < 0.6 * r:
            o = np.argsort(ang)
            _RINGS.append(dict(c=c, r=r, ta=ang[o], tr=dd[o]))
    return _RINGS


def r_osm(rb, ang):
    """Radius of the OSM ring centreline at angles ang (around rb["c"])."""
    return np.interp(ang, rb["ta"], rb["tr"], period=2 * np.pi)


def _polar(rb, P):
    P = np.asarray(P, float)
    return np.arctan2(P[:, 1] - rb["c"][1], P[:, 0] - rb["c"][0]), np.hypot(*(P - rb["c"]).T)


def on_ring(rb, xy, band=6.0):
    """Points of a road on the ring: closer than band m to the OSM centreline at their angle (the network can move a
    few metres away from OSM at the entries). Before, ±4 m from a circle: on an oval ring the passage was split."""
    ang, d = _polar(rb, xy)
    return np.abs(d - r_osm(rb, ang)) < band


def passes(xy, keep=None, only=None):
    """Stretches of a road (xy points in order) that go along the ring of some roundabout (or only of 'only'):
    [(roundabout, a, b)] with a, b entry and exit indices in the direction of the road."""
    out = []
    xy = np.asarray(xy, float)
    for rb in ([only] if only is not None else rings()):
        on = on_ring(rb, xy)
        if keep is not None:
            on &= keep
        idx = np.flatnonzero(on)
        if len(idx) < 10:                          # less than ~20 m on the ring: it does not go through it
            continue
        for run in np.split(idx, np.flatnonzero(np.diff(idx) > 3) + 1):
            if len(run) >= 10:
                out.append((rb, int(run[0]), int(run[-1])))
    return out


def island(rb, samples, fallback, n=None, caps=()):
    """Outline of the island in polar coordinates: (ang (n,), radius (n,)). samples = [(points (m, 2), setback m)] of
    the inner edge of the ring carriageway; in each sector, the innermost; where no road passes, the OSM ring minus
    fallback m. caps = the same, but they only trim (asphalt of other roads that enters the island: the end of a road
    that ends on the ring of a roundabout of which the network only uses one side). Smoothed without bulging towards
    the carriageway."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    n = n or max(72, int(2 * np.pi * rb["r"] / 1.0))
    ang = np.linspace(-np.pi, np.pi, n, endpoint=False)
    r = np.full(n, np.inf)
    for P, inset in samples:
        if len(P) == 0:
            continue
        a_, d_ = _polar(rb, P)
        k = np.floor((a_ + np.pi) / (2 * np.pi) * n).astype(int) % n
        np.minimum.at(r, k, d_ - inset)
    miss = ~np.isfinite(r)
    if miss.all():
        r = r_osm(rb, ang) - fallback
    elif miss.any():
        # short gaps between samples: interpolated; stretches without a road (more than 20 m): OSM shape
        idx = np.flatnonzero(~miss)
        ri = np.interp(np.arange(n), idx, r[idx], period=n)
        runs = np.split(np.flatnonzero(miss), np.flatnonzero(np.diff(np.flatnonzero(miss)) > 1) + 1)
        for run in runs:
            if len(run) * 2 * np.pi * rb["r"] / n > 20:
                ri[run] = r_osm(rb, ang[run]) - fallback
        r = ri
    for P, inset in caps:
        if len(P) == 0:
            continue
        a_, d_ = _polar(rb, P)
        k = np.floor((a_ + np.pi) / (2 * np.pi) * n).astype(int) % n
        np.minimum.at(r, k, d_ - inset)
    r = minimum_filter1d(r, 3, mode="wrap")
    r = uniform_filter1d(r, 5, mode="wrap")
    return ang, r


def _ring_edges(rb, st_list):
    """Inner edge (towards the island) of the rows of the roads that go along the ring: [(points, half-width)]."""
    out = []
    for st in st_list:
        rows = np.flatnonzero(on_ring(rb, st.xy) & st.keep)
        if len(rows) < 3:
            continue
        rad = st.xy[rows] - rb["c"]; rad /= np.linalg.norm(rad, axis=1, keepdims=True) + 1e-9
        rows = rows[np.abs((st.t[rows] * rad).sum(1)) < 0.5]          # tangent to the ring, not the entries
        if len(rows) < 3:
            continue
        EL, ER = st.edge_xy(1)[rows], st.edge_xy(-1)[rows]
        dl, dr_ = np.hypot(*(EL - rb["c"]).T), np.hypot(*(ER - rb["c"]).T)
        out.append((np.where((dl < dr_)[:, None], EL, ER), float(np.median(st.hwv[rows]))))
    return out


def island_points(rng, strokes_pts):
    """Shrubs inside the islands of the roundabouts some road goes through: points (n, 2) local, more than 2.5 m from
    the inner edge of the carriageway (with the real shape of the ring, not a circle)."""
    pts = []
    for rb in rings():
        P = [np.asarray(p, float) for p in strokes_pts if passes(p, only=rb)]
        if not P:
            continue
        near = [p[on_ring(rb, p)] for p in P]
        ang, ri = island(rb, [(q, 3.0 + 2.5) for q in near], 5.5)
        if np.median(ri) < 3:
            continue
        n = int(np.pi * np.median(ri) ** 2 / 18.0)
        aa = rng.random(n) * 2 * np.pi - np.pi; uu = np.sqrt(rng.random(n))
        rr = uu * np.interp(aa, ang, ri, period=2 * np.pi)
        pts.append(rb["c"] + np.column_stack([rr * np.cos(aa), rr * np.sin(aa)]))
    return np.vstack(pts) if pts else np.zeros((0, 2))


def kerb_mesh(st_list, tz, L, height=0.18, width=0.45, slope_run=0.15, bury=0.05):
    """Island kerb of each roundabout with a passage: [(pos, uv, tris)], one mesh per roundabout (all in one exceeded
    the 800 m mesh radius with two roundabouts 1.9 km apart). The car collides with it (1KERB_*) and can climb it: both
    sides are slopes that rise height m in slope_run m, with a flat top. width is measured at ground level. The outer
    edge is 0.3 m inside (island) the real inner edge of the ring carriageway, so the slope goes towards the island.
    The feet are bury m under the ground, following the same slope, so no wheel gets under the kerb.
    Where the route does not go along the ring, it follows the OSM ring minus the half-width. Before it was a circle
    (median OSM centre and radius): on an oval ring, or where the network moves away from OSM, it crossed the lane on
    one side and left grass on the other."""
    from meshutil import strip_tris
    P_all, U_all, T_all = [], [], []
    for rb in rings():
        zr = None
        for st in st_list:
            if passes(st.xy, st.keep, only=rb):
                zr = st
                break
        if zr is None:
            continue
        edges = _ring_edges(rb, st_list)
        hw = float(np.median([h for _, h in edges])) if edges else float(np.median(zr.hwv))
        caps = []
        for st in st_list:                                   # asphalt of any road inside the OSM ring
            Q = np.vstack([st.xy[st.keep]] + [st.edge_xy(sd)[st.keep] for sd in (1, -1)])
            a_, d_ = _polar(rb, Q)
            caps.append((Q[d_ < r_osm(rb, a_)], 0.3))
        ang, ro = island(rb, [(E, 0.3) for E, _ in edges], hw + 0.3, caps=caps)
        if np.min(ro) < 2.0:
            continue
        ang = np.r_[ang, ang[0] + 2 * np.pi]; ro = np.r_[ro, ro[0]]
        n = len(ang) - 1
        radial = np.column_stack([np.cos(ang), np.sin(ang)])
        at = lambda rr: rb["c"] + rr[:, None] * radial
        outer = at(ro)
        # beside the carriageway, never buried under it: at least the height of the edge of the nearest road of the ring.
        # Away from it (a part of the ring the network does not use) the kerb follows the ground: held at road height
        # there, it stood up to 0.5 m over the terrain, too high to climb.
        zs = [(st, st.tree.query(outer)) for st in st_list if passes(st.xy, st.keep, only=rb)]
        best = np.argmin(np.vstack([d_ for _, (d_, _) in zs]), axis=0)
        near = [(zs[b][0], float(zs[b][1][0][k]), int(zs[b][1][1][k])) for k, b in enumerate(best)]
        zedge = np.array([st.z[i] - 0.02 * st.hwv[i] for st, _, i in near])
        beside = np.clip(np.array([st.hwv[i] + 2.5 - d for st, d, i in near]) / 1.5, 0.0, 1.0)     # 1 .. 0 away
        ground = lambda q: np.nan_to_num(tz(q[:, 0], q[:, 1]), nan=-1e9)
        go = ground(outer)
        go = np.where(go > -1e8, go, zedge - 0.05)
        base = go + beside * np.maximum(zedge - 0.05 - go, 0.0)
        top = base + height

        def foot(edge, side):
            """Foot of a slope (side = +1 outer, -1 inner) under the ground at its own place: (xy, z)."""
            r, z = edge, base
            for _ in range(2):                                # the ground under the foot depends on where it ends
                g = ground(at(r))
                z = np.where(g > -1e8, np.minimum(g, base), base) - bury
                # same slope down to the foot; on a deep drop it gets steeper rather than reach far out
                r = edge + side * np.clip((base - z) * slope_run / height, 0.0, 0.1)
            return at(r), z

        (q0, z0), (q3, z3) = foot(ro, 1), foot(ro - width, -1)
        cols = [(q0, z0), (at(ro - slope_run), top), (at(ro - width + slope_run), top), (q3, z3)]
        face = float(np.hypot(slope_run, height))
        v_ = np.r_[0.0, np.cumsum([face, width - 2 * slope_run, face])]
        V = np.zeros((n + 1, 4, 3)); U = np.zeros((n + 1, 4, 2))
        s_ = np.r_[0, np.cumsum(np.hypot(*np.diff(outer, axis=0).T))]
        for k, (q, z) in enumerate(cols):
            X, Z = L(q[:, 0], q[:, 1])
            V[:, k, 0], V[:, k, 1], V[:, k, 2] = X, z, Z
            U[:, k, 0] = s_ / 1.0                      # red and white 1 m stripes
            U[:, k, 1] = v_[k] / v_[-1]
        P_all.append(V.reshape(-1, 3)); U_all.append(U.reshape(-1, 2))
        T_all.append(strip_tris(n + 1, 4))                     # front faces only: up and towards both sides
    return list(zip(P_all, U_all, T_all))


def kerb_texture():
    """64 x 16: half red, half white (u repeats every 2 m of kerb)."""
    img = np.zeros((16, 64, 3), np.uint8)
    img[:, :32] = (190, 30, 35); img[:, 32:] = (235, 235, 230)
    return img


def signs(strokes, advance):
    """Roundabout signs: dict(kind, key, st, i, dir) like signs.place (P-4 before, R-1 and R-402 at the entry)."""
    out = []
    for st in strokes:
        for rb, a, b in passes(st.xy, st.keep):
            for dr, ent in ((1, a), (-1, b)):
                adv = int(advance / 2)
                for key, kind, back in (("roundabout", "tri", adv), ("yield", "tri", 4), ("round_ahead", "round", 9)):
                    i = ent - dr * back
                    if 0 <= i < len(st.xy) and st.keep[i]:
                        out.append(dict(kind=kind, key=key, st=st, i=int(i), dir=dr))
    return out


def near_ring(st, i, margin=40):
    """Is sample i of the road closer than margin samples to a roundabout passage?"""
    return any(a - margin <= i <= b + margin for _, a, b in passes(st.xy, st.keep))


def marks(st, grids, cells, rect_world):
    """Give-way marking painted in the entry lane of the roundabout, in both directions."""
    out = []
    if st.ring:                                    # the ring has priority: never a give-way on it
        return out
    for rb, a, b in passes(st.xy, st.keep):
        if a == 0 or b == len(st.xy) - 1:          # the road ends on the ring: its give-way is set by junction_marks
            continue
        for dr, ent in ((1, a), (-1, b)):
            s_ent = st.s[ent]
            S0 = s_ent - 7.8 if dr == 1 else s_ent + 0.3
            O0, Lo = (-st.hw, st.hw) if dr == 1 else (0.0, st.hw)
            for g in grids:
                if g[0][0] <= S0 and S0 + 7.5 <= g[0][-1]:
                    r = rect_world(g, S0, 7.5, O0, Lo, cells["yield"], dr)
                    if r is not None:
                        out.append(r)
                    break
    return out
