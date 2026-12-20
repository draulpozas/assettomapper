"""Round rocks on the banks of rivers, streams and lakes (WATER["rocks"]: how many; 1 = normal, 0 = none).

Where: along the banks that water.Water.banks() gives, a little outside the water (on the ground) and a little inside it (on
the bed, sticking out of the water), in groups of 1 to 5 around a larger one. They are worn pebbles, cobbles and a few boulders:
lumpy ellipsoids, flattened, partly buried, tilted with the ground, always the same for the same map. Some stretches of
bank are bare and some are stony (value noise on the map, not along the line, so the two banks of a river agree).
Colour: the same as the rest of the rock of the map (the tint of the rock photo, rocks.py), so they match its cliffs and loose
rocks; the material and the texture are those of rocks.py. No mapcfg here: the selftest uses it without a map.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import ConvexHull, cKDTree

PER_M = 0.40                    # groups per m of bank, times DENSITY of its kind
DENSITY = dict(stream=2.5, river=1.5, lake=1.0)       # the narrower the water, the more it is seen: a stream is full of them
INSIDE = 0.5                    # share of the rocks that stand in the water
OUT_SCALE, OUT_MAX = 0.9, 4.0   # m from the bank: how far they go out on the land (exponential), and the most
SIZE = (0.3, 1.8)               # m across: smallest and largest
TAIL = 0.65                     # the larger, the more big ones
GROUP = (1, 6)                  # rocks in a group: from, up to (not included)
CELL = 30.0                     # m: the size of a stony or bare stretch of bank
BURIED = (0.28, 0.45)           # share of the height under the ground
MAX_TAN = 0.7                   # steepest ground where a rock stays
MAX_TAN_WET = 1.3               # ...in the water: the banks of a river are steep
WET_RAISE = 0.12                # its base is at least this far (times its size) under the surface: hidden by the water
WET_DEEP = 0.6                  # a rock in a lake or wide river is left out where the bed is deeper than this (times its size)
WET_BURY = (0.12, 0.28)         # share of its height under the bed in the water: they stand out more
MAX_ROCKS = 30000
ROAD_CLEAR = 2.0                # m between the asphalt and a rock, besides its size
COLL_SIZE, COLL_REACH = 0.5, 15.0      # collision: larger than, and nearer to the asphalt than
SHAPES = 10
BIG = 1.0                       # m: from here with more triangles
LEAN = 0.15                     # rad: how far a rock leans on its own (standard deviation)


# ------------------------------------------------------------------------------ shapes
def _sphere(sub):
    """Icosphere (points on the unit sphere, triangles seen from outside)."""
    g = (1 + 5 ** 0.5) / 2
    P = np.array([(-1, g, 0), (1, g, 0), (-1, -g, 0), (1, -g, 0), (0, -1, g), (0, 1, g), (0, -1, -g), (0, 1, -g),
                  (g, 0, -1), (g, 0, 1), (-g, 0, -1), (-g, 0, 1)], float)
    T = np.array([(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6),
                  (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10),
                  (8, 6, 7), (9, 8, 1)])
    P /= np.linalg.norm(P, axis=1)[:, None]
    for _ in range(sub):
        mid, new, T2 = {}, list(P), []

        def m(a, b):
            k = (min(a, b), max(a, b))
            if k not in mid:
                v = new[a] + new[b]
                new.append(v / np.linalg.norm(v))
                mid[k] = len(new) - 1
            return mid[k]
        for a, b, c in T:
            ab, bc, ca = m(a, b), m(b, c), m(c, a)
            T2 += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        P, T = np.array(new), np.array(T2)
    return P, T


def _normals(P, T):
    """Smooth normal of each vertex (the faces weighted by their area)."""
    f = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    n = np.zeros_like(P)
    for i in range(3):
        np.add.at(n, T[:, i], f)
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


def shapes(seed=11):
    """[(small, large)], each one (P, N, uv, T, hull): P z up, from 0 (the bottom) up, 1 m across (its longest side along x);
    hull = (points, triangles) of its convex volume, for the collision."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(SHAPES):
        pair = []
        for sub in (1, 2):
            u, T = _sphere(sub)
            r = np.ones(len(u))
            for _ in range(3):                           # lumps: low waves over the sphere
                k = rng.normal(size=3) * rng.uniform(1.2, 2.4)
                r += rng.uniform(0.04, 0.10) * np.cos(u @ k + rng.uniform(0, 6.3))
            wide, high = rng.uniform(0.62, 0.95), rng.uniform(0.38, 0.7)
            P = u * r[:, None] * [0.5, 0.5 * wide, 0.5 * high]
            P[:, 2] = np.where(P[:, 2] < 0, P[:, 2] * 0.55, P[:, 2])          # flatter underneath, where it sits
            P[:, :2] *= 1 / np.ptp(P[:, :2], axis=0).max()
            P[:, 2] -= P[:, 2].min()
            N = _normals(P, T)
            uv = np.column_stack([P[:, 0] + 0.7 * P[:, 2], P[:, 1] - 0.7 * P[:, 2]])
            H = ConvexHull(P)
            keep = np.unique(H.simplices)
            map_ = np.full(len(P), -1); map_[keep] = np.arange(len(keep))
            hull_t = map_[H.simplices]
            c = P[keep].mean(0)
            flip = (np.cross(P[keep][hull_t[:, 1]] - P[keep][hull_t[:, 0]], P[keep][hull_t[:, 2]] - P[keep][hull_t[:, 0]])
                    * (P[keep][hull_t].mean(1) - c)).sum(1) < 0
            hull_t[flip] = hull_t[flip][:, [0, 2, 1]]
            pair.append((P, N, uv, T, (P[keep], hull_t)))
        out.append(tuple(pair))
    return out


# ------------------------------------------------------------------------------ where
def _noise(x, y, seed, cell=CELL):
    """Value noise 0..1 at points (smooth, the same for every call with the same seed)."""
    def h(i, j):
        k = (i * 73856093 ^ j * 19349663 ^ seed * 83492791) & 0xFFFFFF
        return ((k * 2654435761) & 0xFFFFFF) / float(0xFFFFFF)
    gx, gy = np.asarray(x, float) / cell, np.asarray(y, float) / cell
    i0, j0 = np.floor(gx).astype(np.int64), np.floor(gy).astype(np.int64)
    fx, fy = gx - i0, gy - j0
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    return ((h(i0, j0) * (1 - fx) + h(i0 + 1, j0) * fx) * (1 - fy) + (h(i0, j0 + 1) * (1 - fx) + h(i0 + 1, j0 + 1) * fx) * fy)


def place(banks, tz, drop=None, road=None, amount=1.0, seed=23):
    """dict of arrays, one value per rock: x, y, z (of the ground), size, yaw, shape, bury, normal, rel (m from the asphalt, inf
    without a road), wet (in the water). banks: water.Water.banks(); tz(x, y): height of the terrain mesh (the bed under the
    water); drop(x, y): True where there can be none; road: (cKDTree of the road, half width of each point)."""
    rng = np.random.default_rng(seed)
    cols = ("x", "y", "z", "size", "yaw", "shape", "bury", "rel", "wet")
    empty = dict(x=np.zeros(0), y=np.zeros(0), z=np.zeros(0), size=np.zeros(0), yaw=np.zeros(0), shape=np.zeros(0, int),
                 bury=np.zeros(0), rel=np.zeros(0), wet=np.zeros(0, bool), normal=np.zeros((0, 3)))
    if amount <= 0 or not banks:
        return empty
    parts = []
    for b in banks:
        P, N = np.asarray(b["P"], float), np.asarray(b["N"], float)
        if not len(P):
            continue
        lvl = np.full(len(P), np.nan) if b["level"] is None else np.asarray(b["level"], float)
        # one point per m of bank at most: the rings of the lakes have more
        ds = np.r_[np.linalg.norm(np.diff(P, axis=0), axis=1), 1.0]
        ds = np.clip(ds, 0.2, 4.0)
        patch = _noise(P[:, 0], P[:, 1], seed) ** 1.6 * 2.2 + 0.05                  # stony stretches, bare ones
        n = rng.poisson(PER_M * amount * ds * patch * DENSITY.get(b["kind"], 1.0))
        i = np.repeat(np.arange(len(P)), n)
        if not len(i):
            continue
        parts.append((P[i], N[i], lvl[i], np.full(len(i), b["room"])))
    if not parts:
        return empty
    P, N, lvl, room = (np.vstack([p[k] for p in parts]) if k < 2 else np.concatenate([p[k] for p in parts]) for k in range(4))
    g = len(P)
    gi = np.repeat(np.arange(g), rng.integers(*GROUP, g))
    n = len(gi)
    first = np.r_[True, gi[1:] != gi[:-1]]
    big = np.clip(SIZE[0] * 1.3 * (1 - rng.random(g)) ** -TAIL, SIZE[0], SIZE[1])[gi]
    size = np.where(first, big, np.clip(SIZE[0] * (1 - rng.random(n)) ** -TAIL, SIZE[0], np.maximum(0.7 * big, SIZE[0])))
    wet = rng.random(g)[gi] < INSIDE
    out = np.where(wet, -rng.uniform(0.05, 1.0, n) * room[gi], np.minimum(rng.exponential(OUT_SCALE, n), OUT_MAX) + 0.05)
    out = np.where(wet, np.maximum(out, -room[gi] + 0.5 * size), out)                   # inside it stays in its half of the water
    t = np.column_stack([-N[gi][:, 1], N[gi][:, 0]])
    spread = rng.normal(0, 1.0 + big, n)
    spread[first] = 0
    x = P[gi][:, 0] + N[gi][:, 0] * out + t[:, 0] * spread * 0.5
    y = P[gi][:, 1] + N[gi][:, 1] * out + t[:, 1] * spread * 0.5
    level = lvl[gi]
    yaw = rng.uniform(0, 2 * np.pi, n)
    shape = rng.integers(0, SHAPES, n)
    bury = np.where(wet, rng.uniform(*WET_BURY, n), rng.uniform(*BURIED, n))
    ok = np.ones(n, bool)
    z = np.asarray(tz(x, y), float)
    e = np.maximum(0.5 * size, 0.4)
    gx, gy = (np.asarray(tz(x + e, y)) - np.asarray(tz(x - e, y))) / (2 * e), (np.asarray(tz(x, y + e)) - np.asarray(tz(x, y - e))) / (2 * e)
    with np.errstate(invalid="ignore"):
        ok &= np.isfinite(z + gx + gy) & (np.hypot(gx, gy) < np.where(wet, MAX_TAN_WET, MAX_TAN))
        # in a lake or a wide river it is raised until it shows (the part under the water is not seen); where the bed is
        # too deep it is left out. On the land of a lake it has to be over the water
        sea = np.isfinite(level) & wet
        ok &= ~(sea & ((level - z) > WET_DEEP * size))
        z = np.where(sea, np.maximum(z, level - WET_RAISE * size), z)
        ok &= ~(np.isfinite(level) & ~wet & (z < level - 0.05))
    rel = np.full(n, np.inf)
    if road is not None:
        tree, hw = road
        d, j = tree.query(np.column_stack([x, y]), distance_upper_bound=60.0)
        near = np.isfinite(d)
        rel[near] = d[near] - hw[j[near]]
        ok &= ~(near & (rel - 0.6 * size < ROAD_CLEAR))
    if drop is not None:
        for a, f in [(0.0, 0.0)] + [(a, 1.0) for a in np.arange(0, 2 * np.pi, np.pi / 2)]:
            ok &= ~np.asarray(drop(x + f * 0.5 * size * np.cos(a), y + f * 0.5 * size * np.sin(a)), bool)
    f_ = np.where(wet, 0.35, 1.0)                        # in the water the bed is steep: they stay almost level
    nrm = np.column_stack([-gx * f_, -gy * f_, np.ones(n)])
    nrm /= np.linalg.norm(nrm, axis=1)[:, None]
    q = dict(x=x, y=y, z=z, size=size, yaw=yaw, shape=shape, bury=bury, normal=nrm, rel=rel, wet=wet)
    q = {k_: v[ok] for k_, v in q.items()}
    if len(q["x"]) > MAX_ROCKS * amount:                  # the limit: a random part of them, the large ones first
        keep = np.argsort(-q["size"] + rng.random(len(q["size"])) * 0.4)[:int(MAX_ROCKS * amount)]
        q = {k_: v[np.sort(keep)] for k_, v in q.items()}
    return q


def _frames(q):
    """Rotation of each rock (its columns: where its x, y and z axes go): turned by yaw, tilted with the ground a little less."""
    n = q["normal"].copy()
    n[:, :2] *= 0.8
    n /= np.linalg.norm(n, axis=1)[:, None]
    a = np.column_stack([np.cos(q["yaw"]), np.sin(q["yaw"]), np.zeros(len(n))])
    a -= (a * n).sum(1)[:, None] * n
    a /= np.linalg.norm(a, axis=1)[:, None]
    return np.stack([a, np.cross(n, a), n], axis=2)


def _put(P, h, q, k, R):
    """A shape (of height h) on the ground, buried, as the rock k."""
    v = (P - [0, 0, q["bury"][k] * h]) * q["size"][k]
    return v @ R[k].T + [q["x"][k], q["y"][k], q["z"][k]]


def meshes(q, tint_of, tile=250.0, most=60000):
    """(drawn, collision) in local coordinates, z up. Drawn: {(tile, tint): [(P, N, uv, T)]}, pieces of fewer than `most`
    vertices. Collision: [(P, T)], closed convex volumes. tint_of(x, y): index of the colour."""
    sh, R = shapes(), _frames(q)
    tint = tint_of(q["x"], q["y"]) if len(q["x"]) else []
    groups, coll = {}, []
    for k in range(len(q["x"])):
        P, N, uv, T, hull = sh[q["shape"][k]][0 if q["size"][k] < BIG else 1]
        key = ((int(q["x"][k] // tile), int(q["y"][k] // tile)), int(tint[k]))
        shift = np.array([k * 0.37 % 1, k * 0.61 % 1])
        h = P[:, 2].max()
        groups.setdefault(key, []).append((_put(P, h, q, k, R), N @ R[k].T, uv * q["size"][k] * 0.1 + shift, T))
        if q["size"][k] > COLL_SIZE and q["rel"][k] < COLL_REACH:
            coll.append((_put(hull[0], h, q, k, R), hull[1]))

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
    """Function (x, y) -> True on a large rock: no tree stands there. None without large ones."""
    big = q["size"] > 0.8
    if not big.any():
        return None
    tree, rad = cKDTree(np.column_stack([q["x"][big], q["y"][big]])), q["size"][big] * 0.5

    def f(x, y):
        d, j = tree.query(np.column_stack([np.ravel(x), np.ravel(y)]), distance_upper_bound=SIZE[1])
        return (np.isfinite(d) & (d < rad[np.minimum(j, len(rad) - 1)])).reshape(np.shape(x))
    return f
