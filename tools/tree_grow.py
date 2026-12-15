"""Growth of a procedural tree from masses of foliage (used by tools/proc_trees.py).

A crown is not one volume: it is 6-30 masses with gaps between them, each one carried by a limb.
  1. the trunk (or several stems), up to the fraction `lead` of the height;
  2. the masses, spread inside the envelope of the crown (crown base hb, radius R, profile env), each one made of
     smaller clumps;
  3. one limb per mass, from the node of the tree that gives the best branching angle;
  4. the twigs, by space colonisation (Runions et al. 2007) inside the masses;
  5. radii by the pipe model, a tube mesh that follows each branch, and the leaf cards at the twigs.

Palms (grow_palm) and the clumps of shrubs of the edge of a wood (grow_clump) have their own functions.

Every length of a form is in metres or, if it says so, a fraction of the height H. See FORM for the parameters.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

# defaults of a form; a species overrides them in "common" and in each form (proc_trees.SPECIES)
FORM = dict(
    H=10.0, dh=1.0,        # height and its variation (m)
    hb=0.3, R=0.4,         # crown base and crown radius (fractions of H)
    env="dome",            # profile of the crown: dome, umbrella, oval, cone, spire, spindle, flat (flat-topped), column
    masses=10, mass_r=0.4, # number of masses and radius of each one (fraction of the crown radius)
    flat=0.75,             # height / width of a mass
    clumps=7, clump_r=0.45, # clumps in each mass and radius of each one (fraction of the mass)
    fill=1.0,              # attraction points (density of twigs)
    shell=0.5,             # how far out the masses are (fraction of the envelope): near 1, a dome that is hollow underneath
    low=0.0,               # share of the masses that hang down to the ground (edge)
    stems=1, spread=0.1,   # stems from the foot and how far apart they go (fraction of H)
    lead=0.6,              # the trunk goes on as one axis up to this fraction of H
    taper=0.0,             # a pointed crown narrows to its tip over this fraction of H (0: the envelope alone)
    lean=0.04, gnarl=0.1,  # lean of the trunk and how much trunk and limbs twist
    angle=40.0,            # elevation of the limbs (degrees; negative = hanging)
    r0=0.25, tip=0.006,    # radius of the trunk at 1.3 m and of the twigs (m)
    s=0.3,                 # step (m)
    up=0.15,               # upward tropism of the twigs
    stubs=0,               # dead branches under the crown
    cards=14000, size=0.4, # number of leaf cards and their side (m)
    leafy=3,               # leaves on the twigs up to this many steps from a tip
    sprig=False,           # the cards follow the twig instead of facing outwards (needles, hanging leaves)
    rise=0.45,             # and then, how much they point up (negative: they hang)
    cells=(0, 1, 2, 3),    # which of the 2 x 2 twigs of the leaf texture
    tone=(1.0, 1.0, 1.0),  # tint of the leaves of this tree
    bark_size=1.0,         # metres of trunk covered by the bark image
)


POINTED = ("cone", "spire", "spindle")        # crowns that end in a tip: smaller masses and leaf cards there


def envelope(kind, t):
    """Radius of the crown (0..1) at the fraction t of its height."""
    t = np.clip(t, 0, 1)
    if kind == "dome":                         # widest low down, rounded top
        return np.sqrt(np.clip(1 - np.where(t < 0.3, (0.3 - t) / 0.55, (t - 0.3) / 0.72) ** 2, 0, 1))
    if kind == "umbrella":                     # old stone pine: widest at its lower edge, a full round dome above
        return np.sqrt(np.clip(1 - (np.maximum(t - 0.12, 0) / 0.88) ** 2, 0, 1)) * np.minimum(1, 0.88 + t)
    if kind == "cone":                         # young conifer
        return np.clip((1 - t ** 1.5) ** 0.75 * np.minimum(1, 0.75 + 2 * t), 0.16, 1)
    if kind == "spire":                        # adult conifer: a sharp tip
        return np.clip((1 - t ** 1.25) ** 0.9 * np.minimum(1, 0.8 + 2 * t), 0.06, 1)
    if kind == "spindle":                      # cypress, Lombardy poplar: widest at a third, sharp tip
        return np.clip(np.sin(np.pi * (0.06 + 0.92 * t) ** 0.75) ** 0.8, 0.10, 1)
    if kind == "flat":                         # old pine: wide right up to a flat, broken top
        return np.clip(np.where(t < 0.55, 0.5 + 0.9 * t, 1 - (t - 0.55) * 0.9), 0.1, 1)
    if kind == "column":
        return np.clip(np.sin(np.pi * np.clip(t * 0.9 + 0.08, 0, 1)) ** 0.5, 0, 1)
    return np.sqrt(np.clip(1 - ((t - 0.45) / 0.58) ** 2, 0, 1))             # oval


class Tree:
    """Skeleton under construction: nodes, parent of each one, and what it is."""
    TRUNK, LIMB, TWIG, STUB = range(4)

    def __init__(self):
        self.P, self.par, self.kind = [], [], []

    def add(self, p, parent, kind):
        self.P.append(np.asarray(p, float)); self.par.append(int(parent)); self.kind.append(kind)
        return len(self.P) - 1

    def path(self, pts, parent, kind):
        for p in pts:
            parent = self.add(p, parent, kind)
        return parent


def _wander(n, rng, amount):
    """Smooth random walk across n steps, zero at the start."""
    w = np.cumsum(rng.normal(0, 1, (n, 2)), 0)
    k = max(1, n // 5)
    w = np.stack([np.convolve(np.pad(w[:, c], (k, k), mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), mode="valid")
                  for c in (0, 1)], 1)
    return (w - w[0]) * amount


def _stems(T, f, rng):
    """Trunk or stems. Returns the nodes of the main one and the tips of the others."""
    H, s = f["H"], f["s"]
    root = T.add((0, 0, 0), -1, T.TRUNK)
    main, tips = [root], []
    a0 = rng.uniform(0, 2 * np.pi)
    for k in range(f["stems"]):
        top = f["lead"] * H * (1 if k == 0 else rng.uniform(0.75, 0.95))
        n = max(3, int(top / s))
        z = np.linspace(0, top, n + 1)[1:]
        a = a0 + 2 * np.pi * k / f["stems"] + rng.normal(0, 0.3)
        out = np.array([np.cos(a), np.sin(a)]) * f["spread"] * H if f["stems"] > 1 else np.zeros(2)
        lean = rng.normal(0, f["lean"], 2)
        xy = lean * z[:, None] + out * (z[:, None] / top) ** 0.7 + _wander(n, rng, f["gnarl"] * s * 0.6)
        parent = root
        for q, zz in zip(xy, z):
            parent = T.add((q[0], q[1], zz), parent, T.TRUNK)
            if k == 0:
                main.append(parent)
        if k:
            tips.append(T.P[parent])
    return main, tips


def _masses(f, axis, tips, rng):
    """Centres (k, 3) and radii (k,) of the masses, spread inside the envelope (best of many candidates) around the axis of
    the trunk, or around the foot if there are several stems. The tips of the other stems have one each: none is bare."""
    H, hb = f["H"], f["hb"] * f["H"]
    R = f["R"] * H
    C, S = [], []
    if tips:
        axis = axis * [0.3, 0.3, 1]
    for q in tips:
        own = R * f["mass_r"] * rng.uniform(0.7, 0.95)
        C.append(q + [0, 0, 0.3 * own * f["flat"]]); S.append(own)
    n = max(int(f["masses"]) - len(tips), 4)
    nlow = int(round(f["low"] * n))
    pointed = f["env"] in POINTED
    for k in range(n):
        best, score = None, -1.0
        size = R * f["mass_r"] * rng.uniform(0.75, 1.25)
        for _ in range(60):
            if k < nlow:                       # hanging to the ground
                z = size * f["flat"] * rng.uniform(0.45, 1.9)
                t = 0.15
            elif k == nlow:                    # one at the very top
                t = 1.0
                z = H - size * f["flat"]
            else:
                t = rng.uniform(0, 1) ** 0.9
                z = hb + t * (H - hb)
                if f["env"] == "umbrella":     # the dome is followed up to its top, which would be flat with the limit below
                    z = hb + size * f["flat"] * 0.6 + t * (H - hb - 1.6 * size * f["flat"])
                z = min(max(z, hb + size * f["flat"] * 0.6), H - size * f["flat"])
            rad = R * float(envelope(f["env"], t))
            if f["taper"] > 0:                 # and then, a straight cone up to the tip
                rad *= min(1.0, max((1 - t) / f["taper"], 0.08))
            own = min(size, max(rad * 0.75, (0.15 if pointed else 0.35) * size))
            a = rng.uniform(0, 2 * np.pi)
            r = max(rad - own, 0) * (rng.uniform(0, 0.5) if k == nlow else np.sqrt(rng.uniform(0.03 if k < nlow else f["shell"] ** 2, 1)))
            c = np.array([r * np.cos(a), r * np.sin(a), z])
            c[:2] += [np.interp(z, axis[:, 2], axis[:, i]) for i in (0, 1)]
            d = min([np.linalg.norm((c - q) / [1, 1, f["flat"]]) / (own + q_s) for q, q_s in zip(C, S)], default=9.0)
            if d > score:
                best, score = (c, own), d
        C.append(best[0]); S.append(best[1])
    return np.array(C), np.array(S)


def _limbs(T, f, C, S, rng):
    """A limb from the tree to each mass, the nearest first: the later ones can start from the earlier ones."""
    s = f["s"]
    tan = np.tan(np.radians(f["angle"]))
    zmin = f["hb"] * f["H"] * 0.75 if not f["low"] else 0.12 * f["H"]
    P0 = np.array(T.P)
    order = np.argsort(np.linalg.norm(C - P0[np.argmax(P0[:, 2])] * [1, 1, 0.8], axis=1))
    for k in order:
        c = C[k]
        P, kind = np.array(T.P), np.array(T.kind)
        ok = (P[:, 2] >= min(zmin, P[:, 2].max() * 0.9)) | (kind == T.LIMB)
        ok[0] = False
        idx = np.flatnonzero(ok)
        v = c - P[idx]
        hor = np.hypot(v[:, 0], v[:, 1])
        cost = np.linalg.norm(v, axis=1) + 1.1 * np.abs(v[:, 2] - tan * hor) + np.where(kind[idx] == T.LIMB, 0.25 * S[k], 0)
        # no elbows: a limb that comes out of another one goes on more or less in its direction
        back = P[idx] - P[np.array(T.par)[np.array(T.par)[idx]]]
        turn = 1 - (back * v).sum(1) / (np.linalg.norm(back, axis=1) * np.linalg.norm(v, axis=1) + 1e-9)
        cost = cost + np.where(kind[idx] == T.LIMB, 1.2 * turn * np.linalg.norm(v, axis=1), 0)
        i = int(idx[np.argmin(cost)])
        p, L = P[i], float(np.linalg.norm(c - P[i]))
        n = max(2, int(L / s))
        u = np.linspace(0, 1, n + 1)[1:, None]
        d = c - p
        # leaves the trunk with its own elevation and then turns to the mass
        h_ = np.array([d[0], d[1], 0.0]); h_ /= np.linalg.norm(h_) + 1e-9
        out = h_ * np.cos(np.radians(f["angle"])) + [0, 0, np.sin(np.radians(f["angle"]))]
        bow = 0.7 if f["env"] != "umbrella" or kind[i] == T.TRUNK else 0.15      # under the dome, not over it
        mid = p + 0.5 * L * (bow * out + (1 - bow) * d / (L + 1e-9))
        pts = (1 - u) ** 2 * p + 2 * u * (1 - u) * mid + u ** 2 * c
        w = _wander(n + 1, rng, f["gnarl"] * s * 0.9)[1:]
        side = np.cross(h_, [0, 0, 1.0])
        pts = pts + w[:, :1] * side + w[:, 1:] * [0, 0, 0.7]
        T.path(pts, i, T.LIMB)


def _attraction(f, C, S, rng):
    """Points the twigs grow to: clumps on the outside and top of each mass, hollow inside."""
    out = []
    for c, r in zip(C, S):
        for _ in range(int(f["clumps"])):
            d = rng.normal(0, 1, 3)
            d[2] = abs(d[2]) * 1.1 - 0.35
            d /= np.linalg.norm(d)
            q = c + d * r * rng.uniform(0.45, 0.8) * [1, 1, f["flat"]]
            rc = r * f["clump_r"] * rng.uniform(0.75, 1.25)
            n = max(6, int(f["fill"] * 26 * (rc / (2.2 * f["s"])) ** 2))
            e = rng.normal(0, 1, (n, 3)); e /= np.linalg.norm(e, axis=1, keepdims=True)
            out.append(q + e * rc * rng.uniform(0.35, 1, (n, 1)) ** 0.5 * [1, 1, 0.8])
    A = np.vstack(out)
    return A[(A[:, 2] > 0.12) & (A[:, 2] < f["H"] * 1.01)]


def _twigs(T, f, A, rng):
    """Space colonisation from the limbs towards the points A."""
    s = f["s"] * 0.7
    di, dk = 11 * s, 1.3 * s
    kind0 = np.array(T.kind)
    grown = list(np.flatnonzero((kind0 == T.LIMB) | ((kind0 == T.TRUNK) & (np.array(T.P)[:, 2] > 0.85 * f["lead"] * f["H"]))))
    for _ in range(120):
        if not len(A):
            break
        ids = np.array(grown)
        Pa = np.array([T.P[i] for i in ids])
        d, j = cKDTree(Pa).query(A, distance_upper_bound=di)
        ok = np.isfinite(d)
        if not ok.any():
            break
        v = A[ok] - Pa[j[ok]]
        v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
        acc = np.zeros_like(Pa); np.add.at(acc, j[ok], v)
        g = np.unique(j[ok])
        dv = acc[g] / (np.linalg.norm(acc[g], axis=1, keepdims=True) + 1e-9)
        dv = dv + [0, 0, f["up"]] + rng.normal(0, 0.16 + 0.15 * f["gnarl"], (len(g), 3))
        Q = Pa[g] + s * dv / np.linalg.norm(dv, axis=1, keepdims=True)
        free = (cKDTree(Pa).query(Q)[0] > 0.4 * s) & (Q[:, 2] > 0.08)
        if not free.any():
            break
        for q, i in zip(Q[free], ids[g[free]]):
            grown.append(T.add(q, i, T.TWIG))
        A = A[cKDTree(Q[free]).query(A)[0] > dk]


def _stubs(T, f, main, rng):
    """Dead branches on the bare trunk under the crown (pines)."""
    P = np.array(T.P)
    H, hb = f["H"], f["hb"] * f["H"]
    for _ in range(int(f["stubs"])):
        z = rng.uniform(0.35, 0.97) * hb
        i = main[int(np.argmin(np.abs(P[main, 2] - z)))]
        a = rng.uniform(0, 2 * np.pi)
        L = rng.uniform(0.015, 0.05) * H * (0.4 + z / hb)
        n = max(2, int(L / f["s"]))
        u = np.linspace(0, 1, n + 1)[1:]
        d = np.array([np.cos(a), np.sin(a), rng.uniform(-0.35, 0.2)])
        pts = P[i] + (u * L)[:, None] * d + rng.normal(0, 0.12 * f["s"], (n, 3))
        T.path(pts, i, T.STUB)


def skeleton(f, rng):
    """(positions (n, 3), parent (n,), kind (n,), nodes of the main trunk)."""
    T = Tree()
    main, tips = _stems(T, f, rng)
    C, S = _masses(f, np.array(T.P)[main], tips, rng)
    _limbs(T, f, C, S, rng)
    _twigs(T, f, _attraction(f, C, S, rng), rng)
    _stubs(T, f, main, rng)
    return np.array(T.P), np.array(T.par), np.array(T.kind), np.array(main)


def radii(f, P, par, kind, main):
    """(radius of each node, steps from it to the nearest tip, its main child or -1). Pipe model: r^n of a node = the
    sum of those of its children, with the n that gives the radius r0 at the foot for twigs of radius `tip`."""
    m = len(P)
    tips = np.ones(m); depth = np.zeros(m, int); big = np.full(m, -1)
    best = np.zeros(m); has = np.zeros(m, bool)
    w = np.zeros(m)
    for i in range(m - 1, -1, -1):             # the children always come after their parent
        w[i] = w[i] if has[i] else 1.0
        j = par[i]
        if j >= 0:
            depth[j] = min(depth[j], depth[i] + 1) if has[j] else depth[i] + 1
            has[j] = True
            w[j] += w[i]
            if w[i] > best[j]:
                best[j] = w[i]; big[j] = i
    n = np.log(max(w[0], 2)) / np.log(f["r0"] / f["tip"])
    r = f["tip"] * w ** (1 / n)
    z = P[:, 2]
    trunk = kind == Tree.TRUNK
    H = f["H"]
    r[trunk] *= 1.06 - 0.35 * np.clip(z[trunk] / H, 0, 1)                           # taper also on the bare trunk
    r[trunk] *= 1 + 0.55 * np.exp(-z[trunk] / (1.6 * f["r0"]))                      # root flare
    other = trunk & ~np.isin(np.arange(m), main)                                    # the other stems are not mere poles
    r[other] = np.maximum(r[other], 0.55 * f["r0"] * (1.1 - 0.9 * np.clip(z[other] / (f["lead"] * H), 0, 1)))
    stub = kind == Tree.STUB
    r[stub] = np.maximum(r[stub], 0.012 + 0.006 * np.minimum(depth[stub], 4))
    return r, depth, big


def tubes(P, par, r, big, sides=8, texture=1.0):
    """Bark: a continuous tube along each branch (a node shares its ring with its main child).
    texture = metres of bark covered by the image. Returns (v, faces, uv, radius of the branch at each vertex)."""
    m = len(P)
    # direction of each node: between the one it comes from and its main child
    d = np.zeros((m, 3)); d[0] = (0, 0, 1.0)
    d[1:] = P[1:] - P[par[1:]]
    L = np.linalg.norm(d, axis=1); d /= np.maximum(L, 1e-9)[:, None]
    b = big >= 0
    t = d.copy(); t[b] += d[big[b]]
    t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
    U = np.zeros((m, 3)); length = np.zeros(m); rep = np.zeros(m)
    V, UV, F, W, ring = [], [], [], [], np.zeros(m, int)
    a = np.linspace(0, 2 * np.pi, sides + 1)                          # the seam has its own vertices
    ca, sa = np.cos(a)[:, None], np.sin(a)[:, None]
    nv = 0

    def put(p, t_, u, rad, ln, rp):
        nonlocal nv
        w = np.cross(t_, u)
        V.append(p + rad * (ca * u + sa * w))
        UV.append(np.column_stack([a / (2 * np.pi) * rp, np.full(sides + 1, ln / texture)]))
        W.append(np.full(sides + 1, rad))
        nv += sides + 1
        return nv - sides - 1

    def across(t_, ref):
        u = ref - t_ * np.dot(ref, t_)
        n_ = np.linalg.norm(u)
        if n_ < 1e-3:
            u = np.cross(t_, [0.3, 1.0, 0.2]); n_ = np.linalg.norm(u)
        return u / n_

    i0 = np.arange(sides)
    for i in range(m):
        j = par[i]
        if j < 0:
            U[i] = across(t[i], np.array([1.0, 0, 0]))
            rep[i] = max(1, round(2 * np.pi * r[i] / texture * 1.3))
            ring[i] = put(P[i], t[i], U[i], r[i], 0.0, rep[i])
            continue
        U[i] = across(t[i], U[j])
        length[i] = length[j] + L[i]
        if big[j] == i:
            start, rep[i] = ring[j], rep[j]
        else:                                                     # a branch starts inside its parent
            rep[i] = max(1, round(2 * np.pi * r[i] / texture * 1.3))
            start = put(P[j], d[i], across(d[i], U[j]), min(r[i] * 1.25, r[j]), length[j], rep[i])
        ring[i] = put(P[i], t[i], U[i], r[i], length[i], rep[i])
        e = ring[i]
        F.append(np.concatenate([np.column_stack([start + i0, start + i0 + 1, e + i0 + 1]),
                                 np.column_stack([start + i0, e + i0 + 1, e + i0])]))
    V = np.vstack(V)
    V[:, 2] = np.maximum(V[:, 2], 0)                                  # a leaning foot does not go under the ground
    return V, np.vstack(F), np.vstack(UV), np.concatenate(W)


def cards(f, P, par, kind, depth, rng):
    """Leaf cards on the twigs. sprig: the card starts at the node and follows the twig (needles); otherwise it is
    centred on it and faces outwards and up. The texture has 2 x 2 different ones. Returns (v, faces, uv, shade): shade
    (RGB of the n vertices) changes the brightness and the hue from one part of the crown to another."""
    cand = np.flatnonzero((kind == Tree.TWIG) & (depth <= f["leafy"]))
    n = int(f["cards"])
    i = cand[np.concatenate([np.arange(len(cand))] * (n // len(cand)) + [rng.permutation(len(cand))[:n % len(cand)]])]
    n = len(i)
    size = f["size"] * rng.uniform(0.75, 1.2, n)
    if f["env"] in POINTED:
        top, low = (f["taper"], 0.25) if f["taper"] > 0 else (0.25, 0.5)
        size = size * (low + (1 - low) * np.clip((P[i, 2].max() - P[i, 2]) / (top * f["H"]), 0, 1))
    unit = lambda v: v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9)
    tw = unit(P[i] - P[par[i]])
    cen = np.array([np.median(P[cand, 0]), np.median(P[cand, 1]), np.percentile(P[cand, 2], 35)])
    out = unit(P[i] - cen)
    if f["sprig"]:
        ax = unit(tw * 0.7 + out * [0.5, 0.5, 0.2] + [0, 0, f["rise"]] + rng.normal(0, 0.4, (n, 3)))
        side = unit(np.cross(ax, rng.normal(0, 1, (n, 3))))
        c = P[i] + rng.normal(0, 0.25 * f["s"], (n, 3)) + ax * (size * 0.25)[:, None]
    else:
        nrm = unit(out * 0.55 + [0, 0, 0.45] + rng.normal(0, 0.55, (n, 3)))
        ax = unit(np.cross(nrm, rng.normal(0, 1, (n, 3))))
        side = np.cross(nrm, ax)
        c = P[i] + rng.normal(0, 0.45 * f["s"], (n, 3))
    h = (size / 2)[:, None]
    c[:, 2] = np.maximum(c[:, 2], 0.35 * size)
    V = np.stack([c - side * h - ax * h, c + side * h - ax * h, c + side * h + ax * h, c - side * h + ax * h], 1)
    k = np.asarray(f["cells"])[rng.integers(0, len(f["cells"]), n)]
    o = np.column_stack([k % 2, k // 2]) * 0.5
    UV = o[:, None] + np.array([[0, 0], [0.5, 0], [0.5, 0.5], [0, 0.5]])[None]
    F = (np.array([[0, 1, 2], [0, 2, 3]])[None] + (np.arange(n) * 4)[:, None, None]).reshape(-1, 3)
    # patches of ~1/6 of the crown, and a little of each card
    w = rng.normal(0, 1, (4, 3)); w *= (9.0 / f["R"] / f["H"]) / np.linalg.norm(w, axis=1, keepdims=True)
    shade = 1 + 0.10 * np.sin(c @ w.T + rng.uniform(0, 6, 4)).sum(1) / 2 + rng.normal(0, 0.07, n)
    warm = 0.05 * np.sin(c @ w[::-1].T * 0.8 + rng.uniform(0, 6, 4)).sum(1) / 2                  # yellower, bluer
    rgb = np.clip(shade, 0.65, 1.4)[:, None] * np.array(f["tone"]) * np.column_stack([1 + warm, np.ones(n), 1 - 1.5 * warm])
    return V.reshape(-1, 3), F, UV.reshape(-1, 2), np.repeat(rgb, 4, 0)


def _result(H, bark, leaves, P, r, q, n):
    trunk = dict(z=P[q, 2], r=r[q], x=P[q, 0], y=P[q, 1])
    return dict(H=H, branches=bark[:3], radius=bark[3], leaves=leaves, nodes=n,
                trunk={k: [round(float(a), 3) for a in v] for k, v in trunk.items()})


def grow(form, rng):
    """A tree of this form: dict(H, branches (v, f, uv), radius (of each vertex of them), leaves (v, f, uv, shade), trunk =
    dict(z, r, x, y) for the sprite's JSON, nodes). form["kind"]: "palm" or "clump" for those; a tree otherwise."""
    if form.get("kind") == "palm":
        return grow_palm(form, rng)
    if form.get("kind") == "clump":
        return grow_clump(form, rng)
    f = dict(FORM, **form)
    f["H"] = float(f["H"] + rng.uniform(-f["dh"], f["dh"]))
    P, par, kind, main = skeleton(f, rng)
    r, depth, big = radii(f, P, par, kind, main)
    return _result(f["H"], tubes(P, par, r, big, texture=f["bark_size"]), cards(f, P, par, kind, depth, rng), P, r,
                   main[:: max(1, len(main) // 14)], len(P))


# defaults of a palm; a frond is a strip folded along its middle, with the image of a whole leaf
PALM = dict(
    H=14.0, dh=1.5,          # total height (m)
    stems=1, spread=0.0,     # trunks from the foot and how far apart (m)
    r0=0.2, crown=1.3,       # radius of the trunk (m), and how much thicker under the leaves
    lean=0.03,
    fronds=45, dry=8,        # green leaves and dry ones, hanging against the trunk
    L=3.6, W=0.9,            # length and width of a leaf (m)
    up=80.0, down=-35.0,     # elevation of the youngest and of the oldest green leaf (degrees)
    bend=70.0, fold=18.0,    # how much a leaf arches, and its V section (degrees)
    tone=(1.0, 1.0, 1.0), bark_size=1.0,
)


def grow_palm(form, rng):
    """Palm: trunks without branches and a crown of arched leaves. Same result as grow()."""
    f = dict(PALM, **form)
    H = float(f["H"] + rng.uniform(-f["dh"], f["dh"]))
    P, par, R = [np.zeros(3)], [-1], [f["r0"]]
    V, F, UV, SH = [], [], [], []
    nseg, nv, main = 9, 0, [0]
    for k in range(f["stems"]):
        n, dry = int(f["fronds"] * rng.uniform(0.9, 1.1)), int(f["dry"])
        a = np.arange(n + dry) * 2.39996 + rng.normal(0, 0.15, n + dry)               # golden angle
        q = np.linspace(0, 1, n) ** 0.85
        el = np.concatenate([f["up"] + (f["down"] - f["up"]) * q, rng.uniform(-80, -55, dry)]) + rng.normal(0, 5, n + dry)
        L = f["L"] * rng.uniform(0.85, 1.1, n + dry) * np.concatenate([0.75 + 0.25 * np.minimum(1, 3 * q), np.full(dry, 0.8)])
        s = np.linspace(0, 1, nseg + 1)
        e = np.radians(np.maximum(el[:, None] - f["bend"] * s ** 1.4 * rng.uniform(0.7, 1.2, (n + dry, 1)), -86))
        step = L[:, None] / nseg
        x = np.concatenate([np.zeros((n + dry, 1)), np.cumsum(np.cos(e[:, 1:]) * step, 1)], 1)
        z = np.concatenate([np.zeros((n + dry, 1)), np.cumsum(np.sin(e[:, 1:]) * step, 1)], 1)
        top = (H if k == 0 else H * rng.uniform(0.6, 0.95)) - z.max()                 # height of the trunk
        top = max(top, 0.08)
        # trunk
        b = 2 * np.pi * k / f["stems"] + rng.normal(0, 0.4)
        off = np.array([np.cos(b), np.sin(b)]) * f["spread"] * (f["stems"] > 1)
        m = max(3, int(top / 0.3))
        zz = np.linspace(0, top, m + 1)[1:]
        xy = off * (zz[:, None] / top) ** 0.6 + rng.normal(0, f["lean"], 2) * top * (zz[:, None] / top) ** 1.7
        parent = 0
        for u, w_ in zip(xy, zz):
            P.append(np.array([u[0], u[1], w_])); par.append(parent); parent = len(P) - 1
            t = w_ / top
            R.append(f["r0"] * (1 - 0.12 * t + (f["crown"] - 0.88) * np.clip((w_ - top + 4 * f["r0"]) / (4 * f["r0"]), 0, 1)
                                + 0.35 * np.exp(-w_ / f["r0"])))
            if k == 0:
                main.append(parent)
        # leaves
        c = P[parent] - [0, 0, 0.25 * f["r0"]]
        ca, sa = np.cos(a)[:, None], np.sin(a)[:, None]
        mid = np.stack([x * ca, x * sa, z], -1) + c + np.stack([ca * 0 + ca, sa, 0 * ca], -1) * f["r0"] * 0.6
        nrm = np.stack([-np.sin(e) * ca, -np.sin(e) * sa, np.cos(e)], -1)             # up from the leaf
        side = np.broadcast_to(np.stack([-sa, ca, 0 * ca], -1), nrm.shape)
        tw = rng.normal(0, 0.25, (n + dry, 1, 1))
        side, nrm = side * np.cos(tw) + nrm * np.sin(tw), nrm * np.cos(tw) - side * np.sin(tw)
        fo = np.radians(np.where(np.arange(n + dry) < n, f["fold"], 50.0))[:, None, None]
        hw = f["W"] / 2 * np.where(np.arange(n + dry) < n, 1, 0.7)[:, None, None]
        g = np.stack([mid + sg * side * hw * np.cos(fo) + (nrm * hw * np.sin(fo) if sg else 0) for sg in (-1, 0, 1)], 2)
        g[..., 2] = np.maximum(g[..., 2], 0.02)
        cell = np.where(np.arange(n + dry) < n, rng.integers(0, 3, n + dry), 3)
        u = np.stack(np.broadcast_arrays((cell % 2)[:, None, None] * 0.5 + np.array([0, 0.25, 0.5]),
                                         (cell // 2)[:, None, None] * 0.5 + 0.5 * s[None, :, None]), -1)
        i = np.arange((n + dry) * (nseg + 1) * 3).reshape(n + dry, nseg + 1, 3) + nv
        A, B, C, D = i[:, :-1, :-1].ravel(), i[:, :-1, 1:].ravel(), i[:, 1:, 1:].ravel(), i[:, 1:, :-1].ravel()
        F += [np.column_stack([A, B, C]), np.column_stack([A, C, D])]
        V.append(g.reshape(-1, 3)); UV.append(u.reshape(-1, 2))
        nv += i.size
        sh = (np.concatenate([1.12 - 0.30 * q, np.ones(dry)]) * rng.normal(1, 0.07, n + dry))[:, None] * np.array(f["tone"])
        SH.append(np.repeat(sh, (nseg + 1) * 3, 0))
    P, par, R = np.array(P), np.array(par), np.array(R)
    big = np.full(len(P), -1)
    big[par[:0:-1]] = np.arange(len(P) - 1, 0, -1)
    bark = tubes(P, par, R, big, sides=14, texture=f["bark_size"])
    return _result(H, bark, (np.vstack(V), np.vstack(F), np.vstack(UV), np.vstack(SH)), P, R,
                   np.array(main)[:: max(1, len(main) // 14)], len(P))


def grow_clump(form, rng):
    """Edge of a wood: shrubs and low branches together, W m along x and D m along y. form["plants"]: forms of grow() with
    their share ("w") and, if their leaves stay in winter, "evergreen"; their H is a fraction of the height of the clump.
    Same result as grow(), and stays = True for the vertices of the leaves that do not fall."""
    H = float(form["H"] + rng.uniform(-form["dh"], form["dh"]))
    W, D, n = form["W"], form["D"], int(form["n_plants"])
    kinds = form["plants"]
    w = np.array([p["w"] for p in kinds], float)
    count = np.floor(w / w.sum() * n + rng.uniform(0, 1, len(w))).astype(int)         # each kind about its share
    which = rng.permutation(np.repeat(np.arange(len(kinds)), np.maximum(count, 1)))
    n = len(which)
    tall = max(range(n), key=lambda i: kinds[which[i]]["H"])
    xs = np.linspace(-0.5, 0.5, n) * W * 0.86 + rng.normal(0, 0.035 * W, n)
    B, L, stays, nb, nl = [], [], [], 0, 0
    for i, x in enumerate(xs):
        p = dict({k: v for k, v in form.items() if k not in ("kind", "plants", "W", "D", "n_plants")}, **kinds[which[i]])
        end = 1 - 0.45 * (2 * abs(x) / W) ** 2                                        # lower towards both ends
        h = H * (1.0 if i == tall else p["H"] * rng.uniform(0.7, 1.0) * end)
        p.update(H=h, dh=0.0, tone=np.array(form.get("tone", (1, 1, 1))) * rng.uniform(0.9, 1.12) * [rng.uniform(0.95, 1.08), 1, 1])
        t = grow(p, rng)
        o = np.array([x, rng.uniform(-0.5, 0.5) * max(D - 0.8 * h * p.get("R", 0.4), 0.2), 0])
        v, f, uv = t["branches"]; B.append((v + o, f + nb, uv, t["radius"])); nb += len(v)
        v, f, uv, sh = t["leaves"]; L.append((v + o, f + nl, uv, sh)); nl += len(v)
        stays.append(np.full(len(v), bool(p.get("evergreen"))))
    bark, leaves = (tuple(np.concatenate(q) for q in zip(*g)) for g in (B, L))
    x = leaves[0][:, 0]
    for part in (bark, leaves):                                       # in the middle of its image
        part[0][:, 0] -= (x.min() + x.max()) / 2
    P = np.array([[0, 0, 0], [0, 0, 0.1 * H], [0, 0, 0.2 * H]])
    return dict(_result(H, bark, leaves, P, np.full(3, 0.05), [0, 1, 2], len(bark[0])), stays=np.concatenate(stays))
