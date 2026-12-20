"""Loose rocks and outcrops on the rocky ground (ROCKS["stones"]: how many; 1 = normal, 0 = none).

Where: the "stone" layer of rocks.py (rocky ground, the foot of the walls and, a few, the scrub around the rock), never on
fields, roads, houses or water, up to REACH m from a road. They go in groups of 3 to 12 around a large one, with many more
small ones than large; buried by a third, tilted with the ground and turned at random, always the same for the same map.
Their shapes are a sphere cut by planes, one set per kind of rock, so nothing is downloaded.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import ConvexHull, cKDTree

import rocks

REACH = 300.0
NEAR_FULL = 50.0                 # m from the road with all the groups; then fewer and fewer
PER_HA = 14.0                    # groups per ha of rocky ground next to the road
MAX_ROCKS = 16000                # per map, with stones = 1
SIZE = (0.3, 4.0)                # m: smallest and largest
SMALL, EDGE_SMALL, EDGE_BIG = 0.5, 1.5, 3.0     # m: rocks under SMALL can be EDGE_SMALL m from the asphalt, the others EDGE_BIG
COLL_SIZE, COLL_REACH = 0.5, 15.0               # collision: larger than, and nearer to the asphalt than
BURIED = (0.30, 0.40)            # share of the height under the ground
MAX_TAN = 0.8                    # steepest ground where a rock stays
WALL_CLEAR = 12.0                # m from the edge, on the side of a wall or of a rock face
SHAPES = 7
BIG = 1.2                        # m: from here the detailed shape
# planes of the cut, flattening, and share of planes that follow the beds of the rock (blocks and slabs)
FORM = dict(limestone=(13, 0.75, 0.3), schist=(10, 0.45, 0.85), granite=(18, 0.85, 0.0))


def _sphere(k):
    """Icosphere of 20 * 4^k triangles: (points, triangles seen from outside)."""
    g = (1 + 5 ** 0.5) / 2
    P = [(-1, g, 0), (1, g, 0), (-1, -g, 0), (1, -g, 0), (0, -1, g), (0, 1, g), (0, -1, -g), (0, 1, -g), (g, 0, -1), (g, 0, 1),
         (-g, 0, -1), (-g, 0, 1)]
    P = np.array(P, float) / np.hypot(1, g)
    T = ConvexHull(P).simplices
    for _ in range(k):
        n = len(P)
        e = np.sort(np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
        u, inv = np.unique(e, axis=0, return_inverse=True)
        mid = P[u].mean(1)
        P = np.vstack([P, mid / np.linalg.norm(mid, axis=1)[:, None]])
        a, b, c = np.split(inv.ravel() + n, 3)
        T = np.vstack([np.column_stack(t) for t in ((T[:, 0], a, c), (T[:, 1], b, a), (T[:, 2], c, b), (a, b, c))])
    return P, _outwards(P, T)


def _outwards(P, T, centre=0.0):
    """Triangles of a convex shape, all seen from outside."""
    T = T.copy()
    n = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    flip = (n * (P[T].mean(1) - centre)).sum(1) < 0
    T[flip] = T[flip][:, [0, 2, 1]]
    return T


def _with_uv(P, N, T):
    """Splits a shape by the side each triangle faces and gives it uv (m, seen from that side): (P, N, uv, T)."""
    ax = np.abs(np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])).argmax(1)
    p, q, uv, t, k = [], [], [], [], 0
    for a in range(3):
        m = T[ax == a]
        if not len(m):
            continue
        used, inv = np.unique(m.ravel(), return_inverse=True)
        p.append(P[used]); q.append(N[used]); uv.append(np.delete(P[used], a, 1)); t.append(inv.reshape(-1, 3) + k)
        k += len(used)
    return np.vstack(p), np.vstack(q), np.vstack(uv), np.vstack(t)


def shapes(kind=None, seed=7):
    """[(detailed, simple, volume)]: (P, N, uv, T) of the first two and (P, T) of the closed convex volume; z up, 1 m
    across."""
    planes, flat, beds = FORM[kind or rocks.KIND]
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(SHAPES):
        n = rng.normal(size=(planes, 3))
        k = int(beds * planes)                           # horizontal and vertical faces
        n[:k] = np.eye(3)[rng.integers(0, 3, k)] * rng.choice([-1, 1], (k, 1)) + 0.12 * rng.normal(size=(k, 3))
        n /= np.linalg.norm(n, axis=1)[:, None]
        d = rng.uniform(0.62, 0.88, planes)
        s = np.array([1.0, rng.uniform(0.6, 0.95), flat * rng.uniform(0.8, 1.15)])
        got = []
        for level in (2, 1):
            S, T = _sphere(level)
            c = S @ n.T
            r = np.where(c > 1e-3, d / np.maximum(c, 1e-3), 9.0)
            j, r = r.argmin(1), r.min(1)
            N = np.where((r < 1)[:, None], n[j], S) / s  # flat faces, slightly rounded edges
            P = S * np.minimum(r, 1.0)[:, None] * s
            if not got:
                size = np.ptp(P[:, :2], axis=0).max()
            P = P / size
            got.append(_with_uv(P, N / np.linalg.norm(N, axis=1)[:, None], T))
        far = np.unique(np.argmax(P @ _sphere(1)[0].T, axis=0))           # simple volume: a few of its points
        used, inv = np.unique(ConvexHull(P[far]).simplices.ravel(), return_inverse=True)
        hp = P[far][used]
        out.append((*got, (hp, _outwards(hp, inv.reshape(-1, 3), hp.mean(0)))))
    return out


def place(mask, strokes, tz, drop=None, sight=None, amount=1.0, seed=15):
    """dict of arrays, one value per rock: x, y, z (of the ground), size, yaw, shape, bury, normal (of the ground), rel (m from
    the asphalt to its centre). tz: height of the terrain mesh; drop(x, y): True where there can be none; sight(x, y):
    True in front of a sign (there, only small ones)."""
    rng = np.random.default_rng(seed)
    xy = np.vstack([st.xy[st.keep] for st in strokes])
    hw = np.concatenate([st.hwv[st.keep] for st in strokes])
    left = np.vstack([st.left[st.keep] for st in strokes])
    side = {s: np.concatenate([(np.isfinite(st.wall[s]) if hasattr(st, "wall") else np.zeros(len(st.xy), bool))[st.keep]
                               for st in strokes]) for s in (1, -1)}
    tree = cKDTree(xy)

    i, j = np.nonzero(mask.stone > 25)
    cx, cy = (j + 0.5) * rocks.RES, (i + 0.5) * rocks.RES
    d = np.full(len(cx), np.inf)
    for a in range(0, len(cx), 2_000_000):
        s_ = np.s_[a:a + 2_000_000]
        d[s_] = tree.query(np.column_stack([cx[s_], cy[s_]]), distance_upper_bound=REACH)[0]
    k = np.isfinite(d)
    cx, cy, d, p = cx[k], cy[k], d[k], mask.stone[i[k], j[k]] / 255.0
    p = p * np.clip((NEAR_FULL / np.maximum(d, NEAR_FULL)) ** 1.3, 0.08, 1) * PER_HA * amount * rocks.RES ** 2 / 1e4
    most = MAX_ROCKS * amount / 7.5                      # 7.5 rocks per group
    if p.sum() > most:
        p *= most / p.sum()
    g = np.flatnonzero(rng.random(len(p)) < p)
    gi = np.repeat(np.arange(len(g)), rng.integers(3, 13, len(g)))
    n = len(gi)
    if not n:
        z0 = np.zeros(0)
        return dict(x=z0, y=z0, z=z0, size=z0, yaw=z0, shape=z0.astype(int), bury=z0, normal=np.zeros((0, 3)), rel=z0)
    first = np.r_[True, gi[1:] != gi[:-1]]
    # the large one of each group, from 0.8 to 4 m, rarely the largest; the others are fractions of it
    big = np.clip(0.8 * (1 - rng.random(len(g))) ** -0.55, 0.8, SIZE[1])[gi]
    size = np.where(first, big, np.clip(SIZE[0] * (1 - rng.random(n)) ** -0.6, SIZE[0], 0.6 * big))
    ang = rng.uniform(0, 2 * np.pi, n)
    r = np.where(first, 0, big * 0.5 + size * 0.5 + rng.exponential(1.0, n) * (0.8 + big))
    x = cx[g][gi] + r * np.cos(ang) + rng.uniform(-1.2, 1.2, len(g))[gi]
    y = cy[g][gi] + r * np.sin(ang) + rng.uniform(-1.2, 1.2, len(g))[gi]
    yaw, shape, bury = rng.uniform(0, 2 * np.pi, n), rng.integers(0, SHAPES, n), rng.uniform(*BURIED, n)

    half = 0.6 * size                                    # its farthest corner, whatever its turn
    d, j = tree.query(np.column_stack([x, y]))
    rel = d - hw[j]
    lat = ((np.column_stack([x, y]) - xy[j]) * left[j]).sum(1)
    wall = np.where(lat >= 0, side[1][j], side[-1][j])
    ok = rel - half > np.where(size < SMALL, EDGE_SMALL, EDGE_BIG)
    ok &= ~(wall & (rel - half < WALL_CLEAR)) & (mask.stone_at(x, y) > 0)
    e = np.maximum(0.5 * size, 0.4)
    z = tz(x, y)
    gx, gy = (tz(x + e, y) - tz(x - e, y)) / (2 * e), (tz(x, y + e) - tz(x, y - e)) / (2 * e)
    with np.errstate(invalid="ignore"):
        ok &= np.isfinite(z + gx + gy) & (np.hypot(gx, gy) < MAX_TAN)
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
    than `most` vertices. Collision: [(P, T)], one closed volume per rock. tint_of(x, y): index of the colour."""
    sh, R = shapes(kind), _frames(q)
    base = [(s[0][0][:, 2].min(), s[0][0][:, 2].max()) for s in sh]
    tint = tint_of(q["x"], q["y"]) if len(q["x"]) else []
    groups, coll = {}, []
    for k in range(len(q["x"])):
        i, size = q["shape"][k], q["size"][k]
        P, N, uv, T = sh[i][0 if size >= BIG else 1]
        key = ((int(q["x"][k] // tile), int(q["y"][k] // tile)), bool(size >= 0.8), int(tint[k]))
        shift = np.array([k * 0.37 % 1, k * 0.61 % 1])   # another part of the texture for each one
        groups.setdefault(key, []).append((_put(P, base[i], q, k, R), N @ R[k].T, uv * size / rocks.GRAIN_M * 2 + shift, T))
        if size > COLL_SIZE and q["rel"][k] < COLL_REACH:
            coll.append((_put(sh[i][2][0], base[i], q, k, R), sh[i][2][1]))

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
    big = q["size"] > 0.8
    if not big.any():
        return None
    tree, rad = cKDTree(np.column_stack([q["x"][big], q["y"][big]])), q["size"][big] * 0.5

    def f(x, y):
        d, j = tree.query(np.column_stack([np.ravel(x), np.ravel(y)]), distance_upper_bound=SIZE[1])
        return (np.isfinite(d) & (d < rad[np.minimum(j, len(rad) - 1)])).reshape(np.shape(x))
    return f
