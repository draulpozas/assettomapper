"""Layouts (starts in the towns), the loop's AI line, CSP traffic and street lighting in towns.

The loop (LOOP) and the starts (LAYOUTS) are in maps/<id>/config.py, in UTM (independent of the numbering of the
network's nodes, which changes when it is regenerated). The AI line runs in the right lane; each layout's starting
grids are placed on it, on the straightest stretch near the town.
"""
from __future__ import annotations

import struct

import numpy as np
from scipy.ndimage import gaussian_filter1d

STEP = 4.0                 # m between points of the AI line: AC hangs (AISpline::calculateNormals) with
                           # more than ~32k points; 70 km at 2 m were 35k. At 4 m: ~18k
MAX_AI_POINTS = 30000
LANE = 0.5                 # the car runs hw * LANE to the right of the centreline (centre of the right lane)
import mapcfg as _M
import ramps
_WIN = _M.WIN


def _loc(utm):
    return np.array([utm[0] - _WIN["x0"], utm[1] - _WIN["y0"]])


# AI loop (road, entry junction, exit junction) in UTM and starts per town: maps/<id>/config.py
LOOP = _M.C.LOOP
LAYOUTS = _M.C.LAYOUTS
DEFAULT_LAYOUT = _M.C.DEFAULT_LAYOUT      # layout at the root of the track
TURN_PAD = float(getattr(_M.C, "TURN_PAD", 6.0))   # m by which the turning pad at a map end sticks out of the carriageway
VMAX = {"primary": 90 / 3.6, "secondary": 80 / 3.6, "tertiary": 70 / 3.6}
A_LAT, A_DEC, A_ACC = 4.0, 3.5, 1.8


def _surface_z(st, idx, lat):
    """Real height of the carriageway at row idx and lateral position lat: plane of the main road (zover) in the
    joins, section with superelevation elsewhere."""
    z = st.lat_z(idx, lat)
    if st.zover is not None:
        base = np.array([-1, -0.5, 0, 0.5, 1]) * st.hwv[idx]
        row = st.zover[idx]
        if not np.isnan(row).all():
            own = st.z[idx] + _section(st, idx, base)
            row = np.where(np.isnan(row), own, row)
            z = float(np.interp(np.clip(lat, -st.hwv[idx], st.hwv[idx]), base, row))
    return z


def _section(st, idx, o):
    import surface
    return surface.section(st.e[idx], o)


def _uturn(sg, nx):
    """If the loop comes back along the same road from a map end (LOOP = [(road, A, B), (road, B, A)] in a linear
    map), U-turn to the left on the turning pad (build_track's mapend_meshes): curve to the right edge of a circle
    centred on the pad, semicircle ahead and curve into the return lane.
    Returns the intermediate points (without P0 or P2) or None if it is not a U-turn."""
    st = sg["st"]
    if nx["st"] is not st:
        return None
    n = len(st.xy); b = sg["b"]
    end_k = 0 if b == 0 else 1 if b == n - 1 else None
    if end_k is None or st.ends[end_k] != "mapend":
        return None
    end_i = 0 if end_k == 0 else n - 1
    t = st.t[end_i] * (1 if end_i == n - 1 else -1)           # outwards
    left = np.array([-t[1], t[0]]); right = -left
    R = st.hwv[end_i] + TURN_PAD
    c = st.xy[end_i] - t * (R * 0.4)                          # centre of the pad
    r = max(R - 2.4, st.hwv[end_i] * LANE + 1.0)                      # the car (≈ 1.9 m wide) does not touch the edge
    E, F = c + right * r, c + left * r

    def bez(P0, T0, P3, T3):
        Lb = np.linalg.norm(P3 - P0)
        u = np.linspace(0, 1, max(3, int(Lb / 1.0)))[:, None]
        C1, C2 = P0 + T0 * Lb / 3, P3 - T3 * Lb / 3
        return (1 - u) ** 3 * P0 + 3 * (1 - u) ** 2 * u * C1 + 3 * (1 - u) * u ** 2 * C2 + u ** 3 * P3

    P0, P2 = sg["xy"][-1], nx["xy"][0]
    a0 = np.arctan2(right[1], right[0])
    ang = a0 + np.linspace(0, np.pi, max(8, int(np.pi * r / 1.0)))  # to the left: right -> ahead -> left
    arc = c + r * np.column_stack([np.cos(ang), np.sin(ang)])
    return np.vstack([bez(P0, sg["t"][-1], E, t)[1:-1], arc, bez(F, -t, P2, nx["t"][0])[1:-1]])


def loop_road(strokes, ref, p_in, p_out):
    """The road of a LOOP stretch: of those with that name, the one passing nearest to both its points (several roads can
    share a name)."""
    cand = [st for st in strokes if st.ref == ref]
    if not cand:
        raise KeyError(f"LOOP names the road {ref}, which is not in the network")
    return min(cand, key=lambda st: float(st.tree.query(_loc(p_in))[0] + st.tree.query(_loc(p_out))[0]))


def loop_path(strokes, nodes):
    """Loop points every STEP m in the right lane: dict with xy, z, t, hw, cls, s.
    At each junction the change from one road to another is a Bézier curve through the inside of the junction (not a
    chord leaving the asphalt) and the height of each point is that of the real surface of the carriageway it is on."""
    segs = []
    road = [loop_road(strokes, *lp) for lp in LOOP]
    for li, (ref, p_in, p_out) in enumerate(LOOP):
        st = road[li]
        a = int(st.tree.query(_loc(p_in))[1]); b = int(st.tree.query(_loc(p_out))[1])
        idx = np.arange(a, b + 1) if b >= a else np.arange(a, b - 1, -1)
        trim = 6                                            # 12 m: the join is a curve through the junction
        d = 1 if b >= a else -1
        # an access with its entry and exit apart (ramps.py) joins the ring away from the junction
        ta, tb = ramps.ring_trim(st, idx, road[li - 1], d, trim, 0), ramps.ring_trim(st, idx, road[(li + 1) % len(road)], d, trim, 1)
        if ta + tb >= len(idx):                             # short arc (or a short piece of a ring): at least one point of it
            ta = min(ta, (len(idx) - 1) // 2 if (ta, tb) == (trim, trim) else len(idx) - 1); tb = len(idx) - 1 - ta
        (first, last), stay = ramps.loop_part(st, idx, d)
        cut = slice(0 if first is not None else ta, len(idx) - (0 if last is not None else tb))
        idx = idx[cut][stay[cut]]
        t = st.t[idx] * d
        right = np.column_stack([t[:, 1], -t[:, 0]])
        xy = st.xy[idx] + right * (st.hwv[idx] * LANE)[:, None]
        hw_ = st.hwv[idx]
        for part, at in ((first, 0), (last, 1)):
            if part is not None:
                part = (part[0], part[1], 2 * part[2])               # the lane alone: like the right half of a road
                xy, t, hw_ = (np.concatenate([p_, v] if at == 0 else [v, p_]) for p_, v in zip(part, (xy, t, hw_)))
        segs.append(dict(xy=xy, t=t, hw=hw_, cls=[st.cls] * len(xy), st=st, b=b))
    # joins: quadratic Bézier between the end of one stretch and the start of the next
    parts = []
    for i, sg in enumerate(segs):
        nx = segs[(i + 1) % len(segs)]
        parts.append((sg["xy"], sg["hw"], sg["cls"]))
        P0, P2 = sg["xy"][-1], nx["xy"][0]
        U = _uturn(sg, nx)
        if U is not None:                                   # U-turn on the pad at the end of the stretch
            parts.append((U, np.full(len(U), sg["hw"][-1]), [sg["cls"][-1]] * len(U)))
            continue
        Lj = np.linalg.norm(P2 - P0)
        C = 0.5 * ((P0 + sg["t"][-1] * Lj * 0.5) + (P2 - nx["t"][0] * Lj * 0.5))
        u = np.linspace(0, 1, max(3, int(Lj / 1.0)))[1:-1, None]
        B = (1 - u) ** 2 * P0 + 2 * (1 - u) * u * C + u ** 2 * P2
        parts.append((B, np.full(len(B), sg["hw"][-1]), [sg["cls"][-1]] * len(B)))
    xy = np.vstack([q[0] for q in parts])
    hw = np.concatenate([q[1] for q in parts]); cls = sum((q[2] for q in parts), [])
    # uniform (closed) resampling and light smoothing (~6 m)
    xy_c = np.vstack([xy, xy[:1]])
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(xy_c, axis=0), axis=1))]
    su = np.arange(0, s[-1], STEP)
    X = np.interp(su, s, xy_c[:, 0]); Y = np.interp(su, s, xy_c[:, 1])
    src = np.minimum(np.searchsorted(s, su), len(hw) - 1)
    sig = max(1.0, 6.0 / STEP)
    X = gaussian_filter1d(X, sig, mode="wrap"); Y = gaussian_filter1d(Y, sig, mode="wrap")
    P = np.column_stack([X, Y])
    # height: that of the loop carriageway the point is on (that of the nearest centreline relative to its width; at
    # Y forks the two carriageways may overlap at different heights)
    loop_st = [sg["st"] for sg in segs]
    Z = np.full(len(P), np.nan); best = np.full(len(P), np.inf)
    for st in loop_st:
        dd, jj = st.tree.query(P)
        lat = ((P - st.xy[jj]) * st.left[jj]).sum(1)
        on = (dd < st.hwv[jj] + 6) & (np.abs(lat) <= st.hwv[jj] + 0.3) & st.keep[jj]   # without the stretch trimmed at the junction
        for k_ in np.flatnonzero(on):
            score = abs(lat[k_]) / st.hwv[jj[k_]]
            if score < best[k_]:
                best[k_] = score
                Z[k_] = _surface_z(st, int(jj[k_]), float(lat[k_]))
    for ln in ramps.all_lanes({id(st): st for st in loop_st}.values()):       # on the ramps of the split accesses
        dd, jj = ln.tree.query(P)
        on = np.isnan(Z) & (dd < ln.hwv[jj] + 0.3)
        if on.any():
            Z[on] = ln.zfun(P[on])
    miss = np.isnan(Z)
    if miss.any():
        good = np.flatnonzero(~miss)
        Z[miss] = np.interp(np.flatnonzero(miss), good, Z[good])
    Z = gaussian_filter1d(Z, 1.0, mode="wrap")
    t = np.gradient(P, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True)
    head = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
    k = gaussian_filter1d(np.gradient(head) / STEP, sig, mode="wrap")
    return dict(xy=P, z=Z, t=t, k=k, hw=hw[src], cls=[cls[i] for i in src], s=su, off_road=int(miss.sum()))


# ------------------------------------------------------------------------------ AI line on the real asphalt
# AC (AISpline::calculateNormals, on loading) casts a ray at each point of the line and at its two edges
# (sideLeft/sideRight) and reads the surface it hits: if a ray hits nothing, it reads a null pointer and the game
# closes. So each point and each edge has to fall on a 1ROAD physical mesh.
SIDE_STEP = 0.25
SIDE_MARGIN = 0.3
# What AC really does (disassembly of acs.exe): for each point i, a vertical ray from 2 m above
# (checking whether it hits) and two more rays at ±0.6 m perpendicular to (p_i − p_i−1), whose result it reads WITHOUT
# checking: if either falls on something that is not carriageway (terrain, verge) or on nothing, it closes.
RAY_OFF = 0.6
RAY_MARGIN = 0.3
# A vertical ray exactly on the edge between two triangles can miss both. On a straight road the mesh rows are perpendicular
# to the line, so the point and its two side rays can be on the same row: no ray may be nearer than this to an edge
# (more than the rounding of the KN5 and of fast_lane.ai, floats: up to 1 mm at 15 km from the origin).
SEAM_GAP = 0.002


def _rays_ok(cover, P, Z, i):
    d = P[i] - P[i - 1]
    nd = np.linalg.norm(d)
    if nd < 1e-6:
        return False
    perp = np.array([-d[1], d[0]]) / nd
    return all(not np.isnan(cover.height(P[i] + e * perp, Z[i]))
               for e in (0.0, RAY_OFF, -RAY_OFF, RAY_OFF + RAY_MARGIN, -(RAY_OFF + RAY_MARGIN)))


def _rays_off_seams(cover, P, Z, i):
    """The three rays AC casts for point i fall inside a triangle, not on an edge."""
    d = P[i] - P[i - 1]
    perp = np.array([-d[1], d[0]]) / max(np.linalg.norm(d), 1e-6)
    return all(cover.off_seam(P[i] + e * perp, Z[i]) for e in (0.0, RAY_OFF, -RAY_OFF))


def _leave_seams(cover, P, Z):
    """Moves (in P and Z) the points with a ray on an edge of the mesh, by a few centimetres and first along the line, so that
    it keeps its shape. Returns (points moved, indices that are still on an edge)."""
    n = len(P)
    # (along, to the side), the nearest first
    steps = sorted(((a, b) for a in np.arange(-0.45, 0.451, 0.03) for b in (0.0, -0.03, 0.03, -0.08, 0.08)),
                   key=lambda o: abs(o[0]) + 3 * abs(o[1]))
    moved = set()
    left = [i for i in range(n) if not _rays_off_seams(cover, P, Z, i)]
    for _ in range(3):                                      # moving a point turns the side rays of the next one
        for i in left:
            if _rays_off_seams(cover, P, Z, i):
                continue
            j = (i + 1) % n
            P0, Z0 = P[i].copy(), Z[i]
            d = P0 - P[i - 1]; d /= max(np.linalg.norm(d), 1e-6)
            next_ok = _rays_off_seams(cover, P, Z, j)
            for a, b in steps:
                q = P0 + a * d + b * np.array([-d[1], d[0]])
                h = cover.height(q, Z0)
                if np.isnan(h):
                    continue
                P[i], Z[i] = q, h
                if (_rays_off_seams(cover, P, Z, i) and _rays_ok(cover, P, Z, i) and _rays_ok(cover, P, Z, j)
                        and (not next_ok or _rays_off_seams(cover, P, Z, j))):
                    moved.add(i)
                    break
                P[i], Z[i] = P0, Z0
        left = [i for i in range(n) if not _rays_off_seams(cover, P, Z, i)]
        if not left:
            break
    return len(moved), left


def road_triangles(nodes, near, radius=25.0):
    """Triangles (m, 3, 3) in local coordinates (x, y, height) of the 1ROAD meshes within `radius` m of the
    points `near` (centroids)."""
    from scipy.spatial import cKDTree
    kd = cKDTree(near); out = []
    ox, oy = _WIN["w"] / 2, _WIN["h"] / 2
    for nd in nodes:
        P = nd.vertices["pos"].astype(np.float64)
        T = nd.indices.reshape(-1, 3).astype(np.int64)
        loc = np.column_stack([P[:, 0] + ox, oy - P[:, 2], P[:, 1]])
        tri = loc[T]
        d, _ = kd.query(tri[:, :, :2].mean(1), distance_upper_bound=radius)
        m = np.isfinite(d)
        if m.any():
            out.append(tri[m])
    return np.concatenate(out)


class RoadCover:
    """Query of the physical carriageway in plan: height of the 1ROAD mesh under a point (nan if there is none)."""

    def __init__(self, tri, blocked=None):
        """blocked: function (points (n, 2)) -> which of them are not road whatever is under them (ramps.on_island)."""
        from scipy.spatial import cKDTree
        self.blocked = blocked
        self.tri = tri
        self.c = tri[:, :, :2].mean(1)
        self.kd = cKDTree(self.c)
        self.r = float(np.linalg.norm(tri[:, :, :2] - self.c[:, None, :], axis=2).max()) + 1e-3

    def height(self, p, zref):
        idx = self.kd.query_ball_point(p, self.r)
        if not idx or (self.blocked is not None and self.blocked(p)[0]):
            return np.nan
        T = self.tri[idx]
        a, b, c = T[:, 0], T[:, 1], T[:, 2]
        v0 = c[:, :2] - a[:, :2]; v1 = b[:, :2] - a[:, :2]; v2 = p[None, :] - a[:, :2]
        den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        ok = np.abs(den) > 1e-12
        den = np.where(ok, den, 1.0)
        u = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
        w = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
        ins = ok & (u >= -1e-6) & (w >= -1e-6) & (u + w <= 1 + 1e-6)
        if not ins.any():
            return np.nan
        z = (a[:, 2] + u * (c[:, 2] - a[:, 2]) + w * (b[:, 2] - a[:, 2]))[ins]
        return float(z[np.argmin(np.abs(z - zref))])

    def off_seam(self, p, zref):
        """Whether p is inside a triangle, SEAM_GAP or more from its edges (of the carriageway at the height zref: not a
        road above or below)."""
        T = self.tri[self.kd.query_ball_point(p, self.r)]
        T = T[(T[:, :, 2].min(1) < zref + 1.0) & (T[:, :, 2].max(1) > zref - 1.0)]
        if not len(T):
            return False
        A = T[:, :, :2]; E = np.roll(A, -1, axis=1) - A
        area = E[:, 0, 0] * E[:, 1, 1] - E[:, 0, 1] * E[:, 1, 0]
        side = E[:, :, 0] * (p[1] - A[:, :, 1]) - E[:, :, 1] * (p[0] - A[:, :, 0])
        gap = side * np.sign(area)[:, None] / np.maximum(np.linalg.norm(E, axis=2), 1e-9)
        return bool((gap.min(1) >= SEAM_GAP).any())

    def nearest_inside(self, p, zref):
        """Centroid of the nearest carriageway triangle (with a height similar to zref)."""
        d, idx = self.kd.query(p, k=32)
        for j in idx:
            if abs(self.tri[j, :, 2].mean() - zref) < 2.0 and not (self.blocked is not None and self.blocked(self.c[j])[0]):
                return self.c[j].copy()
        return self.c[idx[0]].copy()


def fit_to_road(lp, cover):
    """Fits the line onto the physical carriageway: moves the points that fall outside (inner corners of the
    junctions) to the nearest asphalt, takes the exact height of the mesh and trims each edge (sideLeft/sideRight) to
    where there is still asphalt below. Returns (points moved, edges trimmed, failures). lp["seams"]: points moved off the
    edges of the mesh, and indices of those that stay on one."""
    P = lp["xy"].copy(); Z = lp["z"].copy(); n = len(P)
    moved = 0; touched = set()
    for i in range(n):
        h = cover.height(P[i], Z[i])
        if np.isnan(h):
            P[i] = cover.nearest_inside(P[i], Z[i]); moved += 1; touched.add(i)
            h = cover.height(P[i], Z[i])
        Z[i] = h
    # AC's side rays: at ±RAY_OFF perpendicular to (p_i − p_i−1); they must hit asphalt
    for _ in range(4):
        fixed = 0
        for i in range(n):
            if _rays_ok(cover, P, Z, i):
                continue
            d = P[i] - P[i - 1]; perp = np.array([-d[1], d[0]]) / np.linalg.norm(d)
            for off in sorted(np.arange(-3.0, 3.01, 0.1), key=abs):
                q = P[i] + off * perp
                h = cover.height(q, Z[i])
                if np.isnan(h):
                    continue
                P0, Z0 = P[i].copy(), Z[i]
                P[i], Z[i] = q, h
                if _rays_ok(cover, P, Z, i):
                    fixed += 1; moved += 1; touched.add(i)
                    break
                P[i], Z[i] = P0, Z0
        if not fixed:
            break
    # the ones still failing (inner corner of a tight turn into a narrow road: the lateral shift changes the
    # direction of the step and the rays stay outside): search in a 3 m disc, accepting the point only
    # if the rays of this one and the next fall on asphalt
    disc = sorted(((dx, dy) for dx in np.arange(-3.0, 3.01, 0.2) for dy in np.arange(-3.0, 3.01, 0.2)
                   if dx * dx + dy * dy <= 9.0), key=lambda o: o[0] ** 2 + o[1] ** 2)
    for i in range(n):
        if _rays_ok(cover, P, Z, i) and _rays_ok(cover, P, Z, (i + 1) % n):
            continue
        P0, Z0 = P[i].copy(), Z[i]
        for dx, dy in disc:
            q = P0 + (dx, dy)
            h = cover.height(q, Z0)
            if np.isnan(h):
                continue
            P[i], Z[i] = q, h
            if _rays_ok(cover, P, Z, i) and _rays_ok(cover, P, Z, (i + 1) % n):
                moved += 1; touched.add(i)
                break
            P[i], Z[i] = P0, Z0
    # smoothing of the kinks left by the shifts (only near the moved points, so as not to tighten
    # normal curves), accepting each change only if the rays still fall on asphalt
    zone = sorted({(i + k) % n for i in touched for k in range(-4, 5)})
    def kink(i):
        a = P[i] - P[i - 1]; b = P[(i + 1) % n] - P[i]
        return abs(np.degrees(np.arctan2(a[0] * b[1] - a[1] * b[0], a @ b)))
    for _ in range(40):
        changed = 0
        for i in zone:
            if kink(i) < 6.0:
                continue
            q = 0.5 * P[i] + 0.25 * (P[i - 1] + P[(i + 1) % n])
            h = cover.height(q, Z[i])
            if np.isnan(h):
                continue
            P0, Z0 = P[i].copy(), Z[i]
            P[i], Z[i] = q, h
            if _rays_ok(cover, P, Z, i) and _rays_ok(cover, P, Z, (i + 1) % n):
                changed += 1
            else:
                P[i], Z[i] = P0, Z0
        if not changed:
            break
    seams = _leave_seams(cover, P, Z)                       # the last move: nothing after it may put a ray on an edge
    t = np.roll(P, -1, 0) - np.roll(P, 1, 0); t /= np.linalg.norm(t, axis=1, keepdims=True)
    head = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
    sig = max(1.0, 6.0 / STEP)
    k = gaussian_filter1d((np.roll(head, -1) - np.roll(head, 1)) / (2 * STEP), sig, mode="wrap")
    left = np.column_stack([-t[:, 1], t[:, 0]])
    side_l = lp["hw"] * (1 + LANE); side_r = lp["hw"] * (1 - LANE)
    trimmed = 0
    for sides, sgn in ((side_l, 1.0), (side_r, -1.0)):
        for i in range(n):
            d = float(sides[i])
            # the edge has to stay SIDE_MARGIN inside the asphalt (AC computes its lateral direction in its own way)
            while d > 0 and any(np.isnan(cover.height(P[i] + sgn * e * left[i], Z[i])) for e in (d, d + SIDE_MARGIN)):
                d -= SIDE_STEP
            if d < sides[i]:
                trimmed += 1
            sides[i] = max(d, 0.0)
    bad_idx = [i for i in range(n) if np.isnan(Z[i]) or not _rays_ok(cover, P, Z, i)]
    bad = len(bad_idx)
    lp.update(xy=P, z=Z, t=t, k=k, side_l=side_l, side_r=side_r, bad=bad_idx, seams=seams)
    return moved, trimmed, bad


def speeds(lp):
    R = 1 / np.maximum(np.abs(lp["k"]), 1e-4)
    v = np.minimum(np.array([VMAX[c] for c in lp["cls"]]), np.sqrt(A_LAT * R))
    n = len(v)
    for _ in range(2):                                      # braking backwards and acceleration forwards (closed)
        for i in range(2 * n, -1, -1):
            j, jn = i % n, (i + 1) % n
            v[j] = min(v[j], np.sqrt(v[jn] ** 2 + 2 * A_DEC * STEP))
        for i in range(2 * n):
            j, jp = i % n, (i - 1) % n
            v[j] = min(v[j], np.sqrt(v[jp] ** 2 + 2 * A_ACC * STEP))
    return v, R


def write_ai(path, lp, L):
    """fast_lane.ai version 7: header, points (pos, cumulative length, id) and 18 data floats per point."""
    n = len(lp["xy"])
    if n > MAX_AI_POINTS:
        raise SystemExit(f"AI line with {n} points: AC does not load more than ~32k (raise STEP)")
    X, Zk = L(lp["xy"][:, 0], lp["xy"][:, 1])
    pos = np.column_stack([X, lp["z"], Zk]).astype(np.float32)
    seg = np.linalg.norm(np.roll(pos, -1, 0) - pos, axis=1)
    length = np.r_[0, np.cumsum(seg)[:-1]]
    v, R = speeds(lp)
    dv = np.roll(v, -1) - v
    gas = np.clip(dv / 0.05, 0, 1); brake = np.clip(-dv / 0.07, 0, 1)
    fwd = np.roll(pos, -1, 0) - pos; fwd /= np.linalg.norm(fwd, axis=1, keepdims=True)
    grade = np.gradient(lp["z"]) / STEP
    if "side_l" not in lp:
        raise SystemExit("AI line not fitted to the carriageway (fit_to_road): AC would close on loading it")
    side_l, side_r = lp["side_l"], lp["side_r"]
    with open(path, "wb") as f:
        f.write(struct.pack("<iiii", 7, n, 0, 0))
        for i in range(n):
            f.write(struct.pack("<ffffi", *pos[i], length[i], i))
        f.write(struct.pack("<i", n))
        for i in range(n):
            f.write(struct.pack("<18f", v[i], gas[i], brake[i], 0.0, R[i], side_l[i], side_r[i], 0.0, 1.0,
                                0.0, 1.0, 0.0, length[i], *fwd[i], 0.0, grade[i]))
    return float(length[-1] + seg[-1])


def grid_index(lp, layout, nodes, n_cars=12, gap=13.0):
    """Index of the lead car: the straightest stretch of ~(n_cars*gap) m in the 600 m after the anchor."""
    d = LAYOUTS[layout]
    anchor = _loc(d["utm"])
    i0 = int(np.argmin(np.linalg.norm(lp["xy"] - anchor, axis=1))) + int(d["after"] / STEP)
    n = len(lp["xy"])
    span = int(n_cars * gap / STEP) + 10
    best, bk = i0 + span, 1e9
    for front in range(i0 + span, i0 + span + int(600 / STEP), 5):
        win = np.arange(front - span, front + 15) % n
        kk = np.abs(lp["k"][win]).max()
        if kk < bk:
            best, bk = front, kk
    return best % n


def spawn_dummies(lp, front, L, kn5, n_cars=12, gap=13.0):
    n = len(lp["xy"])
    out = []
    def pose(i):
        i %= n
        X, Z = L(*lp["xy"][i])
        return np.array([X, lp["z"][i] + 0.3, Z]), np.array([lp["t"][i, 0], 0.0, -lp["t"][i, 1]])
    for q in range(n_cars):
        p, f = pose(front - int((q * gap) / STEP))
        out.append(kn5.dummy(f"AC_PIT_{q}", p, f)); out.append(kn5.dummy(f"AC_START_{q}", p, f))
    p, f = pose(front + 2)
    out.append(kn5.dummy("AC_HOTLAP_START_0", p, f))
    i = (front + 6) % n
    for side, nm in ((1, "L"), (-1, "R")):
        left = np.array([-lp["t"][i, 1], lp["t"][i, 0]])
        off = lp["hw"][i] * (LANE + 1.0) + 0.5 if side > 0 else lp["hw"][i] * (1 - LANE) + 0.5
        q = lp["xy"][i] + side * off * left
        X, Z = L(*q)
        out.append(kn5.dummy(f"AC_TIME_0_{nm}", np.array([X, lp["z"][i], Z]), np.array([lp["t"][i, 0], 0, -lp["t"][i, 1]])))
    return out


# ------------------------------------------------------------------------------ lighting
def streetlights(strokes, residential, every=32.0):
    """Street lights along the through-town stretches (stretches inside landuse=residential): (foot xy, z, direction to the centreline)."""
    from matplotlib.path import Path as MPath
    out = []
    for poly in residential:
        path = MPath(poly)
        for st in strokes:
            inside = path.contains_points(st.xy) & st.keep & ~ramps.rows(st)
            if inside.sum() < 10:
                continue
            side = 1
            last = -1e9
            for i in np.flatnonzero(inside):
                if st.s[i] - last < every:
                    continue
                last = st.s[i]
                side = -side
                foot = st.xy[i] + side * (st.hwv[i] + 1.3) * st.left[i]
                out.append((foot, float(st.edge_z(i, side)), -side * st.left[i], st.t[i]))
    return out


def lamp_meshes(lamps, L):
    """7 m lamp post with a 1.4 m arm and luminaire. Returns (metal [(pos, uv, tris)], heads [(pos, uv, tris)])."""
    metal, heads = [], []
    def box(c0, c1, w, h):
        """Prism of section w x h between c0 and c1 (KN5 X, Y, Z)."""
        d = c1 - c0; d /= np.linalg.norm(d)
        up = np.array([0, 1.0, 0]) if abs(d[1]) < 0.9 else np.array([1.0, 0, 0])
        a = np.cross(d, up); a /= np.linalg.norm(a); b = np.cross(a, d)
        pts = []
        for c in (c0, c1):
            for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                pts.append(c + a * sa * w / 2 + b * sb * h / 2)
        P = np.array(pts)
        tris = []
        for q in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (3, 2, 1, 0), (4, 5, 6, 7)):
            tris += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]]
        tris = np.array(tris)
        cen = P.mean(0)
        A, B, C = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
        nn = np.cross(B - A, C - A); mid = (A + B + C) / 3 - cen
        flip = (nn * mid).sum(1) < 0
        tris[flip] = tris[flip][:, [0, 2, 1]]
        # faces with their own vertices (flat normals)
        Pv = P[tris].reshape(-1, 3)
        return Pv, np.zeros((len(Pv), 2)) + 0.5, np.arange(len(Pv)).reshape(-1, 3)
    for foot, z, to_road, t in lamps:
        X, Z = L(*foot)
        base = np.array([X, z - 0.5, Z]); top = np.array([X, z + 7.0, Z])
        r = np.array([to_road[0], 0, -to_road[1]])
        arm_end = top + r * 1.4 + np.array([0, 0.15, 0])
        metal.append(box(base, top, 0.14, 0.14))
        metal.append(box(top - np.array([0, 0.1, 0]), arm_end, 0.08, 0.08))
        heads.append(box(arm_end - r * 0.05 + np.array([0, -0.1, 0]), arm_end + r * 0.55 + np.array([0, -0.12, 0]), 0.32, 0.16))
    return metal, heads


EXT_LIGHTS = """
[INCLUDE]
INCLUDE = common/conditions.ini

[LIGHT_SERIES_0]
ACTIVE = 1
DESCRIPTION = street lights in towns (one light per luminaire)
MATERIALS = svz_lamp_glass
OFFSET = 0, -0.15, 0
DIRECTION = 0, -1, 0
SPOT = 150
SPOT_SHARPNESS = 0.3
RANGE = 32
RANGE_GRADIENT_OFFSET = 0.3
FADE_AT = 900
FADE_SMOOTH = 100
CLUSTER_THRESHOLD = 4
DIFFUSE_CONCENTRATION = 0.85
COLOR = 255, 170, 85, 0.06
COLOR_OFF = 0
CONDITION = NIGHT_SMOOTH

[MATERIAL_ADJUSTMENT_0]
ACTIVE = 1
DESCRIPTION = glow of the luminaires
MATERIALS = svz_lamp_glass
KEY_0 = ksEmissive
VALUE_0 = 255, 180, 100, 0.6
VALUE_0_OFF = 0, 0, 0
CONDITION = NIGHT_SMOOTH

[MATERIAL_ADJUSTMENT_1]
ACTIVE = 1
DESCRIPTION = cat's eyes: faint glow at night (reflective)
MATERIALS = svz_studs
KEY_0 = ksEmissive
VALUE_0 = 255, 250, 235, 0.08
VALUE_0_OFF = 0, 0, 0
CONDITION = NIGHT_SMOOTH
"""


# ------------------------------------------------------------------------------ traffic (CSP Traffic Planner)
ROLE = {"primary": 4, "secondary": 3, "tertiary": 2}       # Highway 90 / Main 80 / Secondary 60 (default rules)


def traffic_json(strokes, nodes, L):
    """CSP Traffic Planner data (editor format: the layout's data/traffic.json).
    Two lanes per road (one per direction, on the right), polygonal intersections at each junction and at each map
    end (to turn round). CSP resamples the lanes every 3 m and rests them on the asphalt by raycast."""
    def p3(xy, z):
        X, Z = L(xy[0], xy[1])
        return [round(float(X), 2), round(float(z) + 0.3, 2), round(float(Z), 2)]

    lanes, inters = [], []
    lid = 0
    for st in strokes:
        n = len(st.xy)
        idx = np.unique(np.r_[np.arange(0, n, 5), n - 1])
        for d, name in ((1, "ida"), (-1, "vuelta")):
            ii = idx if d == 1 else idx[::-1]
            t = st.t[ii] * d
            right = np.column_stack([t[:, 1], -t[:, 0]])
            pts = st.xy[ii] + right * (st.hwv[ii] * LANE)[:, None]
            zs = st.z[ii].copy()
            for j, i in enumerate(ii):
                b = ramps.beside(st, i, d)
                if b:                                                # on its own ramp, around the island
                    pts[j], zs[j] = b["xy"], b["z"]
            lid += 1
            lanes.append({"name": f"{st.ref} {name}", "id": lid, "loop": False, "role": ROLE[st.cls],
                          "priorityOffset": 0, "points": [p3(p, z) for p, z in zip(pts, zs)],
                          "params": {"allowUTurns": True, "allowLaneChanges": False}})
    # intersections: nodes that are the end of some stroke, and map ends
    centres = []
    for st in strokes:
        for kk, nd in enumerate(st.ends):
            end_i = 0 if kk == 0 else len(st.xy) - 1
            if isinstance(nd, int):
                c = np.array(nodes[nd], float); key = ("n", nd)
            else:
                c = st.xy[end_i]; key = ("m", st.id, kk)
            if any(k_ == key for k_, _, _, _ in centres):
                continue
            # radius: covering the end of the arriving lanes and the width of the road passing through
            centres.append((key, c, float(st.z[end_i]), float(st.hwv[end_i])))
    iid = 0
    for key, c, z, hw in centres:
        R = max(16.0, ramps.reach(strokes, key[1])) if key[0] == "n" else max(10.0, hw + TURN_PAD)
        ang = np.linspace(0, 2 * np.pi, 13)[:-1]
        ring = c + R * np.column_stack([np.cos(ang), np.sin(ang)])
        iid += 1
        inters.append({"name": f"I{iid}", "id": iid, "points": [p3(q, z) for q in ring]})
    rules = {"laneRoles": [{"name": "Parking", "priority": -8, "speedLimit": 40},
                           {"name": "Secondary", "priority": -4, "speedLimit": 60},
                           {"name": "Main", "priority": 0, "speedLimit": 80},
                           {"name": "Highway", "priority": 4, "speedLimit": 90}]}
    return {"lanes": lanes, "intersections": inters, "areas": [], "rules": rules}


def spawn_on_road(strokes, layout, L, kn5, n_cars=12, gap=13.0):
    """Grid in the town's through-road: lead car at the point of the road nearest to the centre of the
    town, the rest behind following the road, in the right lane of the direction towards 'toward'.
    Returns (dummies, (x, y) of the lead car, direction (x, y))."""
    d = LAYOUTS[layout]
    # the road with that name nearest to the start point; if there is none with that name (in routes the strokes are
    # merged and take the name of one of their roads), the nearest one
    cand = [s_ for s_ in strokes if s_.ref == d["road"]] or strokes
    st = min(cand, key=lambda s_: s_.tree.query(_loc(d["utm"]))[0])
    i0 = int(st.tree.query(_loc(d["utm"]))[1])
    it = int(st.tree.query(_loc(d["toward"]))[1])
    dr = 1 if it > i0 else -1
    n = len(st.xy)
    rows = int(gap / 2.0)                                   # road samples every 2 m
    # the grid must fit behind without leaving the stroke
    i0 = int(np.clip(i0, rows * n_cars + 2 if dr == 1 else 2, n - 3 if dr == 1 else n - rows * n_cars - 3))
    out = []

    def pose(i, lift=0.3):
        i = int(np.clip(i, 0, n - 1))
        b = ramps.beside(st, i, dr)
        if b:                                               # on the ramp of its direction, not on the island
            X, Z = L(*b["xy"])
            return np.array([X, b["z"] + lift, Z]), np.array([b["t"][0], 0.0, -b["t"][1]])
        o = -dr * st.hwv[i] * LANE                          # right lane of the direction of travel
        q = st.xy[i] + o * st.left[i]
        X, Z = L(*q)
        t = st.t[i] * dr
        return np.array([X, _surface_z(st, i, o) + lift, Z]), np.array([t[0], 0.0, -t[1]])

    for q in range(n_cars):
        p, f = pose(i0 - dr * q * rows)
        out.append(kn5.dummy(f"AC_PIT_{q}", p, f)); out.append(kn5.dummy(f"AC_START_{q}", p, f))
    p, f = pose(i0 + dr * 2)
    out.append(kn5.dummy("AC_HOTLAP_START_0", p, f))
    def gate(name, g, i, dr_):
        i = int(np.clip(i, 0, len(g.xy) - 1))
        for side, nm in ((1, "L"), (-1, "R")):
            q, zq = ramps.outer_edge(g, i, side, 0.5) or (g.xy[i] + side * (g.hwv[i] + 0.5) * g.left[i], float(g.z[i]))
            X, Z = L(*q)
            out.append(kn5.dummy(f"{name}_{nm}", np.array([X, zq + 1.0, Z]),
                                 np.array([g.t[i, 0] * dr_, 0, -g.t[i, 1] * dr_])))
    if d.get("finish") is None:
        gate("AC_TIME_0", st, i0 + dr * 4, dr)
    else:
        # timed stretch from A to B: start a little ahead of the first car, finish at 'finish' (may be
        # another road); the AC_TIME_0.. gates would be intermediate splits (not placed)
        gate("AC_AB_START", st, i0 + dr * 4, dr)
        fst, i_f, dr_f = _finish_on(strokes, d)
        gate("AC_AB_FINISH", fst, i_f, dr_f)
    return out, st.xy[i0], st.t[i0] * dr


def _finish_on(strokes, d):
    """(stroke, index, direction) of the finish of an A→B start: the road nearest to 'finish'; direction of travel
    towards 'finish_toward' if given, otherwise the one moving away from the start."""
    q = _loc(d["finish"])
    fst = min(strokes, key=lambda s_: s_.tree.query(q)[0])
    i_f = int(fst.tree.query(q)[1])
    ref = _loc(d["finish_toward"]) if d.get("finish_toward") is not None else None
    t = fst.t[i_f]
    if ref is not None:
        dr = 1 if np.dot(ref - fst.xy[i_f], t) >= 0 else -1
    else:
        dr = 1 if np.dot(fst.xy[i_f] - _loc(d["utm"]), t) >= 0 else -1
    return fst, i_f, dr


def stage_length(lp, layout):
    """Length (m) of the timed stretch of an A→B start (LAYOUTS[...]['finish']) measured on the AI line
    (in the outbound lane), or None if the start is not A→B."""
    d = LAYOUTS[layout]
    if d.get("finish") is None:
        return None
    P, T_ = lp["xy"], lp["t"]
    a_, b_ = _loc(d["utm"]), _loc(d["finish"])
    out = T_ @ ((b_ - a_) / np.linalg.norm(b_ - a_))           # points that advance towards the finish
    def near(q, mask):
        dd = np.linalg.norm(P - q, axis=1) + np.where(mask, 0.0, 1e9)
        return int(np.argmin(dd))
    ia = near(a_, out > -0.2); ib = near(b_, np.ones(len(P), bool))
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    total = s[-1] + np.linalg.norm(P[0] - P[-1])
    return float((s[ib] - s[ia]) % total)


def stage_length_roads(strokes, layout):
    """Length (m) of the A→B stretch of a start measured along the network (shortest path between the start and 'finish'
    along the road centrelines, through the 'via' points if any), for maps without an AI line. None if the
    start is not A→B."""
    import heapq
    d = LAYOUTS[layout]
    if d.get("finish") is None:
        return None
    base, offs = {}, 0
    for st in strokes:
        base[st.id] = offs; offs += len(st.xy)
    adj = [[] for _ in range(offs)]
    for st in strokes:
        b = base[st.id]; seg = np.diff(st.s)
        for i, w in enumerate(seg):
            adj[b + i].append((b + i + 1, w)); adj[b + i + 1].append((b + i, w))
        for i_end in (0, len(st.xy) - 1):                 # ends: joined to the road passing within 30 m
            for o in strokes:
                if o is st:
                    continue
                dd, j = o.tree.query(st.xy[i_end])
                if dd < 30:
                    adj[b + i_end].append((base[o.id] + int(j), float(dd)))
                    adj[base[o.id] + int(j)].append((b + i_end, float(dd)))

    def node(q):
        best = min(strokes, key=lambda s_: s_.tree.query(q)[0])
        return base[best.id] + int(best.tree.query(q)[1])
    def leg(a, z):
        dist = {a: 0.0}; h = [(0.0, a)]
        while h:
            dd, v = heapq.heappop(h)
            if v == z:
                return float(dd)
            if dd > dist[v]:
                continue
            for u, w in adj[v]:
                if dd + w < dist.get(u, 1e18):
                    dist[u] = dd + w; heapq.heappush(h, (dd + w, u))
        return None
    # 'via' (UTM) in the start: waypoints of the stretch (routes that do not take the shortest path, loops)
    pts = [node(_loc(q)) for q in [d["utm"], *d.get("via", []), d["finish"]]]
    legs = [leg(a, z) for a, z in zip(pts, pts[1:])]
    return None if None in legs else float(sum(legs))
