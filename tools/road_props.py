"""Roadside elements: guardrails (W-beam) at drops and edge marker posts.

Functions that take the strokes already resolved by build_track (xy, z, left, t, s, k, hw, keep) and return meshes.
"""
from __future__ import annotations

import numpy as np

STEP = 2.0
GR_OFFSET = 0.6        # m from the edge of the carriageway to the guardrail
# (m from the edge, drop that calls for a guardrail) on the real mesh: sustained ~1:3 slope
GR_PROBES = ((6.0, 1.8), (12.0, 3.0), (20.0, 4.5), (30.0, 6.5), (40.0, 8.5))
GR_NATURAL = 2.0       # or natural drop (DEM) at 6 m from the edge: steep hillside
POST_EVERY = 4.0


def _runs(mask, min_len):
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    out = []
    for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
        if len(r) * STEP >= min_len:
            out.append(r)
    return out


GR_CLEAR = 2.0         # m clear between the guardrail and the edge of another carriageway (or junction fill)


class RoadSpace:
    """Plan footprint of all carriageways (centrelines every 2 m with their half-width) and of the junction fills,
    so that guardrails are not laid over the asphalt of another road (junctions, Y forks, hairpins of the same
    road)."""

    def __init__(self, strokes, fillets=()):
        from scipy.spatial import cKDTree
        from matplotlib.path import Path
        # only kept rows: what was trimmed inside the main carriageway is already asphalt of that road
        # (nor the roads in a tunnel: over one, the guardrail goes on)
        keep = [st.keep & (st.free != 2) if hasattr(st, "free") else st.keep for st in strokes]
        self.p = np.vstack([st.xy[k] for st, k in zip(strokes, keep)])
        self.hw = np.concatenate([st.hwv[k] for st, k in zip(strokes, keep)])
        self.sid = np.concatenate([np.full(int(k.sum()), j) for j, (st, k) in enumerate(zip(strokes, keep))])
        self.s = np.concatenate([st.s[k] for st, k in zip(strokes, keep)])
        self.kd = cKDTree(self.p)
        self.ids = {id(st): k for k, st in enumerate(strokes)}
        self.fillets = [Path(f["poly"]) for f in fillets]
        self.rmax = float(self.hw.max()) + GR_CLEAR

    def blocked(self, st, q, rows):
        """True where point q (n, 2) is closer than GR_CLEAR to the asphalt of another road or of another stretch
        (more than 40 m away along it) of the same one."""
        me = self.ids[id(st)]
        out = np.zeros(len(q), bool)
        for i, nb in enumerate(self.kd.query_ball_point(q, self.rmax)):
            if not nb:
                continue
            nb = np.array(nb)
            d = np.linalg.norm(self.p[nb] - q[i], axis=1)
            near = d < self.hw[nb] + GR_CLEAR
            other = self.sid[nb] != me
            far_own = (~other) & (np.abs(self.s[nb] - st.s[rows[i]]) > 40.0)
            out[i] = bool((near & (other | far_own)).any())
        for pth in self.fillets:
            out |= pth.contains_points(q, radius=GR_CLEAR) | pth.contains_points(q, radius=-GR_CLEAR)
        return out


def guardrail_sides(st, sample, natural=None, space=None):
    """Masks per side (+1 left, -1 right) where the terrain (real mesh) drops sharply next to the carriageway:
    embankment slope of more than ~25-30 % that you could not climb back up. With `space`, cut where the guardrail
    would stand on (or graze) another carriageway."""
    out = {}
    allr = np.arange(len(st.xy))
    for side in (1, -1):
        edge_z = st.edge_z(allr, side)                 # with superelevation: each edge at its own height
        m = np.zeros(len(st.xy), bool)
        for off, lim in GR_PROBES:
            p = st.xy + (side * (st.hwv + off))[:, None] * st.left
            drop = edge_z - sample(p[:, 0], p[:, 1])
            m |= np.nan_to_num(drop) > lim
        if natural is not None:
            p = st.xy + (side * (st.hwv + 6.0))[:, None] * st.left
            m |= (edge_z - natural(p[:, 0], p[:, 1])) > GR_NATURAL
        m &= st.keep & ~getattr(st, "no_rail", np.zeros(len(st.xy), bool))
        # close short gaps and extend 10 m at each end
        m = np.convolve(m.astype(int), np.ones(9, int), "same") > 0
        m = np.convolve(m.astype(int), np.ones(11, int), "same") > 0
        m &= st.keep & ~getattr(st, "no_rail", np.zeros(len(st.xy), bool))
        if space is not None and m.any():
            idx = np.flatnonzero(m)
            q = st.xy[idx] + (side * (st.hwv[idx] + GR_OFFSET))[:, None] * st.left[idx]
            m[idx[space.blocked(st, q, idx)]] = False
        out[side] = m
    return out


def guardrail_meshes(st, sides, L):
    """Guardrail (0.31 m strip between 0.45 and 0.76 m), posts every 4 m and an invisible collision wall."""
    beams, posts, walls = [], [], []
    for side, mask in sides.items():
        pieces = []
        for rr in _runs(mask, 20.0):
            pieces += [rr[a:a + 151] for a in range(0, len(rr) - 1, 150)]
        for r in pieces:
            if len(r) < 2:
                continue
            o = side * (st.hwv[r] + GR_OFFSET)
            p = st.xy[r] + o[:, None] * st.left[r]
            zb = st.edge_z(r, side) - 0.05
            X, Z = L(p[:, 0], p[:, 1])
            s = st.s[r] - st.s[r[0]]
            # strip: 2 rows (bottom/top), double-sided with their own vertices
            for face in (0, 1):
                v = np.zeros((len(r), 2, 3)); uv = np.zeros((len(r), 2, 2))
                for j, hgt in enumerate((0.45, 0.76)):
                    v[:, j] = np.column_stack([X, zb + hgt, Z])
                    uv[:, j] = np.column_stack([s / 4.0, np.full(len(r), 1.0 - j)])
                n = len(r)
                a = np.arange(n - 1)
                t = np.column_stack([a * 2, a * 2 + 2, a * 2 + 1]), np.column_stack([a * 2 + 1, a * 2 + 2, a * 2 + 3])
                tri = np.vstack(t)
                if face == 1:
                    tri = tri[:, [0, 2, 1]]
                beams.append((v.reshape(-1, 3), uv.reshape(-1, 2), tri))
            # posts: 0.1 x 0.15 m prism, 0.8 m high, every 4 m
            for q in np.arange(0, s[-1], POST_EVERY):
                i = int(np.argmin(np.abs(s - q)))
                c = np.array([X[i], zb[i], Z[i]])
                tdir = np.array([st.t[r[i], 0], 0, -st.t[r[i], 1]])
                ndir = np.array([st.left[r[i], 0], 0, -st.left[r[i], 1]]) * side
                pts = []
                for dz in (-0.5, 0.8):
                    for a_, b_ in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                        pts.append(c + tdir * 0.05 * a_ + ndir * (0.075 * b_ + 0.12) + [0, dz, 0])
                pts = np.array(pts)
                quads = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
                tri = []
                for qa in quads:
                    tri += [[qa[0], qa[2], qa[1]], [qa[0], qa[3], qa[2]]]
                posts.append((pts, np.column_stack([np.arange(8) % 2, np.arange(8) // 4]).astype(float), np.array(tri)))
            # collision: solid block 0.4 m thick (road face, back, top and ends).
            # A zero-thickness wall with two coincident faces lets the car through depending on how it hits it.
            walls.append(_wall_block(st, r, side, zb, L))
    return beams, posts, walls


def _orient(P, tris, want):
    """Turns each triangle so that its normal (cross(b-a, c-a)) points towards `want` (per triangle or shared)."""
    tris = np.array(tris)
    a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    n = np.cross(b - a, c - a)
    flip = (n * np.broadcast_to(want, n.shape)).sum(1) < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return tris


def _wall_block(st, r, side, zb, L, front=GR_OFFSET - 0.05, depth=0.4, lo=-0.4, hi=1.0):
    """Collision prism along the guardrail: (pos, uv, tris) with its own vertices per face."""
    n = len(r)
    lk = np.column_stack([st.left[r, 0], np.zeros(n), -st.left[r, 1]])          # 'left' in KN5 X/Y/Z
    def line(off, h):
        q = st.xy[r] + (side * (st.hwv[r] + off))[:, None] * st.left[r]
        X, Z = L(q[:, 0], q[:, 1])
        return np.column_stack([X, zb + h, Z])
    fb, ft = line(front, lo), line(front, hi)
    bb, bt = line(front + depth, lo), line(front + depth, hi)
    out_dir = lk * side                                                      # out of the carriageway
    P, T = [], []
    def strip(A, B, want):
        base = sum(len(x) for x in P)
        a = np.arange(n - 1)
        t = np.vstack([np.column_stack([a, a + 1, n + a]), np.column_stack([a + 1, n + a + 1, n + a])]) + base
        Q = np.vstack([A, B])
        P.append(Q)
        w = np.vstack([want[:-1], want[:-1]])
        T.append(_orient(np.vstack(P), t, w))
    strip(fb, ft, -out_dir)                         # road face
    strip(bb, bt, out_dir)                          # back
    strip(ft, bt, np.tile([0.0, 1.0, 0.0], (n, 1)))  # top
    for i, sgn in ((0, -1), (n - 1, 1)):            # ends
        base = sum(len(x) for x in P)
        Q = np.array([fb[i], ft[i], bt[i], bb[i]])
        P.append(Q)
        tdir = np.array([st.t[r[i], 0], 0.0, -st.t[r[i], 1]]) * sgn
        T.append(_orient(np.vstack(P), np.array([[0, 1, 2], [0, 2, 3]]) + base, tdir))
    Pv = np.vstack(P)
    return Pv, np.zeros((len(Pv), 2)), np.vstack(T)


def delineators(st, L, every=50.0, space=None, skip=None):
    """Edge marker posts: 1.05 m white post with a black band, 0.8 m from the edge, both sides.
    Closer together in bends (every 25 m if R < 200 m, 12 m if R < 60 m). skip: masks per side of the rows without them
    (stone guardrails, which take their place)."""
    radius = 1 / np.maximum(np.abs(st.k), 1e-4)
    out = []
    s_next = {1: 0.0, -1: 0.0}
    for i in range(len(st.xy)):
        if not st.keep[i] or (getattr(st, "no_rail", None) is not None and st.no_rail[i]):
            continue
        gap = 12.0 if radius[i] < 60 else 25.0 if radius[i] < 200 else every
        for side in (1, -1):
            if st.s[i] < s_next[side] or (skip is not None and skip[side][i]):
                continue
            s_next[side] = st.s[i] + gap
            p = st.xy[i] + side * (st.hwv[i] + 0.8) * st.left[i]
            if space is not None and space.blocked(st, p[None, :], [i])[0]:
                continue                       # at the mouth of a junction or over another carriageway
            X, Z = L(p[0], p[1])
            zb = float(st.edge_z(i, side)) - 0.1
            tdir = np.array([st.t[i, 0], 0, -st.t[i, 1]])
            w = 0.06
            for face in (0, 1):
                quad = np.array([[X, zb, Z] - tdir * w, [X, zb, Z] + tdir * w,
                                 [X, zb + 1.15, Z] + tdir * w, [X, zb + 1.15, Z] - tdir * w])
                uv = np.array([[0, 1], [1, 1], [1, 0], [0, 0]], float)
                tri = np.array([[0, 1, 2], [0, 2, 3]]) if face == 0 else np.array([[0, 2, 1], [0, 3, 2]])
                out.append((quad, uv, tri))
    return out


def merge(parts, max_verts=60000, tile=500.0):
    """Groups pieces (pos, uv, tris) by zones of `tile` m (centroid in KN5 X/Z) and into meshes of < max_verts
    vertices. Never mixes distant pieces: AC discards meshes by their bounding sphere."""
    buckets = {}
    for p, u, t in parts:
        c = p.mean(0)
        buckets.setdefault((int(np.floor(c[0] / tile)), int(np.floor(c[2] / tile))), []).append((p, u, t))
    out = []
    for key in sorted(buckets):
        cur, cnt = [], 0
        for p, u, t in buckets[key]:
            if cnt + len(p) > max_verts and cur:
                out.append(cur); cur, cnt = [], 0
            cur.append((p, u, t + cnt)); cnt += len(p)
        if cur:
            out.append(cur)
    return [(np.vstack([c[0] for c in g]), np.vstack([c[1] for c in g]), np.vstack([c[2] for c in g])) for g in out]


def tex_guardrail():
    h, w = 128, 512
    y = np.linspace(0, 1, h)[:, None]
    # W profile: two waves -> vertical shading
    shade = 0.62 + 0.25 * np.cos(y * 2 * np.pi * 2) * np.ones((1, w))
    rng = np.random.default_rng(3)
    noise = rng.normal(0, 0.02, (h, w))
    g = np.clip(shade + noise, 0, 1)
    img = np.dstack([g * 0.95, g * 0.97, g])
    img[:, ::128] *= 0.6          # joints every metre of texture
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def tex_delineator():
    h, w = 256, 32
    img = np.ones((h, w, 3)) * 0.92
    img[30:75] = 0.08                                     # black band
    img[38:66, 8:24] = (0.95, 0.6, 0.1)                   # amber reflector
    img[230:] *= 0.7                                      # dirty base
    return (img * 255).astype(np.uint8)
