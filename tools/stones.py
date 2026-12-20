"""Loose rocks and outcrops on the rocky ground (ROCKS["stones"]: how many; 1 = normal, 0 = none).

Where: the "stone" layer of rocks.py (rocky ground, the foot of the walls and, a few, the scrub around the rock), never on
fields, roads, houses or water, up to REACH m from a road. They go in groups of 3 to 12 around a large one; partly
buried, tilted with the ground, those of a group turned more or less alike, always the same for the same map.
Their shapes are blocks with flat faces cut by planes, as the joints of the rock do, one set per kind of rock, so nothing is
downloaded; the large ones are several blocks together. Flat faces take fewer triangles than round shapes.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import ConvexHull, HalfspaceIntersection, cKDTree

import rocks

REACH = 300.0
NEAR_FULL = 80.0                 # m from the road with all the groups; then fewer and fewer
FAR_SHARE = 0.15                 # ...down to this share of them
PER_HA = 60.0                    # groups per ha of rocky ground next to the road
MAX_ROCKS = 40000                # per map, with stones = 1
# m: smallest, smallest of the large one of each group, and largest; the exponents: the larger, the more large ones
SEEN = 120.0                     # m from the road where the ones that are not large (LARGE m) end: nobody sees them
LARGE = 0.8
SIZE, BIG_FROM = (0.4, 6.0), 1.5
TAIL_BIG, TAIL = 0.5, 0.75
SMALL, EDGE_SMALL, EDGE_BIG = 0.5, 1.5, 3.0     # m: rocks under SMALL can be EDGE_SMALL m from the asphalt, the others EDGE_BIG
COLL_SIZE, COLL_REACH = 0.5, 15.0               # collision: larger than, and nearer to the asphalt than
BURIED = (0.57, 0.66)            # share of the height under the ground: the blocks go on below it (DEEP), so no side ends in the air
MAX_TAN = 0.8                    # steepest ground where a rock stays
WALL_CLEAR = 12.0                # m from the edge, on the side of a wall or of a rock face
SHAPES = 9
BIG = 1.2                        # m: from here several blocks together
# cuts of the corners, size of the block (long, wide, high), how far its faces are from square, and depth of the cuts
FORM = dict(limestone=(9, (1.0, 0.8, 0.7), 0.30, 0.72), schist=(7, (1.0, 0.55, 0.6), 0.24, 0.74),
            granite=(16, (1.0, 0.85, 0.75), 0.25, 0.72))
DEEP = 0.55                      # how much longer the blocks are at the bottom
LEAN = 0.22                      # rad: how far the blocks lean (standard deviation)


def _outwards(P, T, centre=0.0):
    """Triangles of a convex shape, all seen from outside."""
    T = T.copy()
    n = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    flip = (n * (P[T].mean(1) - centre)).sum(1) < 0
    T[flip] = T[flip][:, [0, 2, 1]]
    return T


def _block(rng, kind, cuts=None):
    """Convex block cut by planes, up to 1 m from its centre: (points, triangles, plane of each triangle)."""
    k, box, skew, deep = FORM[kind]
    n = np.vstack([np.eye(3), -np.eye(3), rng.normal(size=(k if cuts is None else cuts, 3))])
    n[:6] += skew * rng.normal(size=(6, 3))
    n[6:, 2] = np.abs(n[6:, 2])                          # the corners of the top, not those of the bottom
    n[[0, 1, 3, 4], 2] = np.abs(n[[0, 1, 3, 4], 2]) + 0.12      # narrower at the top: no overhangs
    n /= np.linalg.norm(n, axis=1)[:, None]
    half = np.array(box) * rng.uniform(0.85, 1.1, 3) / 2
    d = (np.abs(n) * half).sum(1)                        # distance at which each plane touches the box
    d[:6] = np.r_[half, half] * rng.uniform(0.9, 1.1, 6)
    d[5] += DEEP
    d[6:] *= deep * rng.uniform(0.85, 1.1, len(d) - 6)
    P = HalfspaceIntersection(np.column_stack([n, -d]), np.zeros(3)).intersections
    P = P[np.unique(P.round(4), axis=0, return_index=True)[1]]
    a, b = LEAN * rng.normal(size=2)
    lean = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]]) @ np.array(
        [[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    P, n = P @ lean.T, n @ lean.T
    T = _outwards(P, ConvexHull(P).simplices)
    return P, T, np.argmax(_normals(P, T) @ n.T, axis=1), n


def _normals(P, T):
    n = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


def _faces(P, T, side, n):
    """A block with its own vertices in each flat face and uv (m, seen from that side): (P, N, uv, T)."""
    key, inv = np.unique(np.column_stack([np.repeat(side, 3), T.ravel()]), axis=0, return_inverse=True)
    N, ax = n[key[:, 0]], np.abs(n[key[:, 0]]).argmax(1)
    q = P[key[:, 1]]
    uv = np.where((ax == 0)[:, None], q[:, [1, 2]], np.where((ax == 1)[:, None], q[:, [0, 2]], q[:, [0, 1]]))
    return q, N, uv, inv.reshape(-1, 3)


def shapes(kind=None, seed=7):
    """[(large, small)], each one (drawn, volumes): drawn = (P, N, uv, T), volumes = [(P, T)], closed and convex; z up,
    1 m across."""
    kind = kind or rocks.KIND
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(SHAPES):
        blocks = [(_block(rng, kind), np.zeros(3), 1.0)]
        for _ in range(rng.integers(1, 4)):              # lower blocks against its sides
            a, s = rng.uniform(0, 2 * np.pi), rng.uniform(0.45, 0.75)
            at = np.array([0.42 * np.cos(a), 0.42 * np.sin(a) * FORM[kind][1][1], -0.5 * (1 - s) * FORM[kind][1][2]])
            blocks.append((_block(rng, kind), at, s))
        both = []
        for group in (blocks, [(_block(rng, kind, 5 if kind != "granite" else 8), np.zeros(3), 1.0)]):
            every = np.vstack([b[0] * s + at for b, at, s in group])
            size, mid = np.ptp(every[:, :2], axis=0).max(), (every.max(0) + every.min(0)) / 2
            parts, vol, off = [], [], 0
            for (P, T, side, n), at, s in group:
                P = (P * s + at - mid) / size
                q, N, uv, tq = _faces(P, T, side, n)
                parts.append((q, N, uv, tq + off)); vol.append((P, T)); off += len(q)
            both.append((tuple(np.vstack([p[i] for p in parts]) for i in range(4)), vol))
        out.append(tuple(both))
    return out


def place(mask, strokes, tz, drop=None, sight=None, amount=1.0, seed=15):
    """dict of arrays, one value per rock: x, y, z (of the ground, or lower where it is uneven), size, yaw, shape, bury, normal (of the ground), rel (m from
    the asphalt to its centre). tz: height of the terrain mesh; drop(x, y): True where there can be none; sight(x, y):
    True in front of a sign (there, only small ones)."""
    rng = np.random.default_rng(seed)
    xy = np.vstack([st.xy[st.keep] for st in strokes])
    hw = np.concatenate([st.hwv[st.keep] for st in strokes])
    left = np.vstack([st.left[st.keep] for st in strokes])
    side = {s: np.concatenate([(np.isfinite(st.wall[s]) if hasattr(st, "wall") else np.zeros(len(st.xy), bool))[st.keep]
                               for st in strokes]) for s in (1, -1)}
    tree = cKDTree(xy)

    i, j = np.nonzero(mask.stone > 12)
    cx, cy = (j + 0.5) * rocks.RES, (i + 0.5) * rocks.RES
    d = np.full(len(cx), np.inf)
    for a in range(0, len(cx), 2_000_000):
        s_ = np.s_[a:a + 2_000_000]
        d[s_] = tree.query(np.column_stack([cx[s_], cy[s_]]), distance_upper_bound=REACH)[0]
    k = np.isfinite(d)
    cx, cy, d, p = cx[k], cy[k], d[k], (mask.stone[i[k], j[k]] / 255.0) ** 0.5      # more in the scrub around
    p = p * np.clip((NEAR_FULL / np.maximum(d, NEAR_FULL)) ** 1.3, FAR_SHARE, 1) * PER_HA * amount * rocks.RES ** 2 / 1e4
    # 7.5 rocks per group, 4 of them large; with too many, fewer of those far from the road
    per, most = np.where(d < SEEN, 7.5, 4.0), MAX_ROCKS * amount
    far = d > NEAR_FULL
    if (p * per).sum() > most:
        p[far] *= np.clip((most - (p * per)[~far].sum()) / (p * per)[far].sum(), 0.2, 1) if far.any() else 1
        p *= min(1.0, most / (p * per).sum())
    g = np.flatnonzero(rng.random(len(p)) < p)
    gi = np.repeat(np.arange(len(g)), rng.integers(3, 13, len(g)))
    n = len(gi)
    if not n:
        z0 = np.zeros(0)
        return dict(x=z0, y=z0, z=z0, size=z0, yaw=z0, shape=z0.astype(int), bury=z0, normal=np.zeros((0, 3)), rel=z0)
    first = np.r_[True, gi[1:] != gi[:-1]]
    # the large one of each group, rarely the largest; the others are at most 0.6 of it
    big = np.clip(BIG_FROM * (1 - rng.random(len(g))) ** -TAIL_BIG, BIG_FROM, SIZE[1])[gi]
    size = np.where(first, big, np.clip(SIZE[0] * (1 - rng.random(n)) ** -TAIL, SIZE[0], 0.6 * big))
    ang = rng.uniform(0, 2 * np.pi, n)
    r = np.where(first, 0, big * 0.5 + size * 0.5 + rng.exponential(1.0, n) * (0.8 + big))
    x = cx[g][gi] + r * np.cos(ang) + rng.uniform(-1.2, 1.2, len(g))[gi]
    y = cy[g][gi] + r * np.sin(ang) + rng.uniform(-1.2, 1.2, len(g))[gi]
    # the joints of a place go the same way
    yaw = rng.uniform(0, 2 * np.pi, len(g))[gi] + rng.normal(0, 0.3, n)
    shape, bury = rng.integers(0, SHAPES, n), rng.uniform(*BURIED, n)

    half = 0.6 * size                                    # its farthest corner, whatever its turn
    d, j = tree.query(np.column_stack([x, y]))
    rel = d - hw[j]
    lat = ((np.column_stack([x, y]) - xy[j]) * left[j]).sum(1)
    wall = np.where(lat >= 0, side[1][j], side[-1][j])
    ok = rel - half > np.where(size < SMALL, EDGE_SMALL, EDGE_BIG)
    ok &= (size >= LARGE) | (d < SEEN)
    ok &= ~(wall & (rel - half < WALL_CLEAR)) & (mask.stone_at(x, y) > 0)
    e = np.maximum(0.5 * size, 0.4)
    z = tz(x, y)
    gx, gy = (tz(x + e, y) - tz(x - e, y)) / (2 * e), (tz(x, y + e) - tz(x, y - e)) / (2 * e)
    with np.errstate(invalid="ignore"):
        ok &= np.isfinite(z + gx + gy) & (np.hypot(gx, gy) < MAX_TAN)
    # uneven ground: sunk until its lowest corner touches, if that does not bury it
    gap = np.zeros(n)
    for a in np.arange(0, 2 * np.pi, np.pi / 4):
        dx, dy = 0.45 * size * np.cos(a), 0.45 * size * np.sin(a)
        gap = np.fmax(gap, z + gx * dx + gy * dy - tz(x + dx, y + dy))
    ok &= gap < 0.2 * size
    z = z - gap
    if drop is not None:                                 # its whole outline, not only its centre
        for a, f in [(0.0, 0.0)] + [(a, 1.0) for a in np.arange(0, 2 * np.pi, np.pi / 2)]:
            ok &= ~np.asarray(drop(x + f * half * np.cos(a), y + f * half * np.sin(a)), bool)
    if sight is not None:
        ok &= ~((size > SMALL) & np.asarray(sight(x, y), bool))
    nrm = np.column_stack([-gx, -gy, np.ones(n)])
    nrm /= np.linalg.norm(nrm, axis=1)[:, None]
    q = dict(x=x, y=y, z=z, size=size, yaw=yaw, shape=shape, bury=bury, normal=nrm, rel=rel)
    return {k_: v[ok] for k_, v in q.items()}


def _frames(q):
    """Rotation of each rock (its columns: where its x, y and z axes go): turned by yaw and tilted with the ground."""
    n = q["normal"]
    a = np.column_stack([np.cos(q["yaw"]), np.sin(q["yaw"]), np.zeros(len(n))])
    a -= (a * n).sum(1)[:, None] * n
    a /= np.linalg.norm(a, axis=1)[:, None]
    return np.stack([a, np.cross(n, a), n], axis=2)


def _put(P, base, q, k, R):
    """A shape (with its height from base[0] to base[1]) on the ground, buried, of the rock k."""
    v = (P - [0, 0, base[0] + q["bury"][k] * (base[1] - base[0])]) * q["size"][k]
    return v @ R[k].T + [q["x"][k], q["y"][k], q["z"][k]]


def meshes(q, tint_of, kind=None, tile=250.0, most=60000):
    """(drawn, collision) in local coordinates, z up. Drawn: {(tile, is it large, tint): [(P, N, uv, T)]}, pieces of fewer
    than `most` vertices. Collision: [(P, T)], closed convex volumes: one per block. tint_of(x, y): index of the colour."""
    sh, R = shapes(kind), _frames(q)
    base = [[(v[0][0][:, 2].min(), v[0][0][:, 2].max()) for v in s] for s in sh]
    tint = tint_of(q["x"], q["y"]) if len(q["x"]) else []
    groups, coll = {}, []
    for k in range(len(q["x"])):
        i, size = q["shape"][k], q["size"][k]
        v = 0 if size >= BIG else 1
        (P, N, uv, T), vol = sh[i][v]
        key = ((int(q["x"][k] // tile), int(q["y"][k] // tile)), bool(size >= LARGE), int(tint[k]))
        shift = np.array([k * 0.37 % 1, k * 0.61 % 1])   # another part of the texture for each one
        groups.setdefault(key, []).append((_put(P, base[i][v], q, k, R), N @ R[k].T, uv * size / rocks.GRAIN_M * 2 + shift, T))
        if size > COLL_SIZE and q["rel"][k] < COLL_REACH:
            coll += [(_put(Pv, base[i][v], q, k, R), Tv) for Pv, Tv in vol]

    def joined(lst):
        off = np.cumsum([0] + [len(a[0]) for a in lst[:-1]])
        return (*(np.vstack([a[i] for a in lst]) for i in range(3)), np.vstack([a[3] + o for a, o in zip(lst, off)]))
    out = {}
    for key, lst in sorted(groups.items()):
        cur, cnt = [], 0
        for a in lst:
            if cur and cnt + len(a[0]) > most:
                out.setdefault(key, []).append(joined(cur)); cur, cnt = [], 0
            cur.append(a); cnt += len(a[0])
        out.setdefault(key, []).append(joined(cur))
    return out, coll


def drop_trees(q):
    """Function (x, y) -> True on a rock: no tree stands there. None without large ones."""
    big = q["size"] > LARGE
    if not big.any():
        return None
    tree, rad = cKDTree(np.column_stack([q["x"][big], q["y"][big]])), q["size"][big] * 0.5

    def f(x, y):
        d, j = tree.query(np.column_stack([np.ravel(x), np.ravel(y)]), distance_upper_bound=SIZE[1])
        return (np.isfinite(d) & (d < rad[np.minimum(j, len(rad) - 1)])).reshape(np.shape(x))
    return f
