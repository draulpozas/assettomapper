"""Growth of a procedural tree from masses of foliage (used by tools/proc_trees.py).

A crown is not one volume: it is 6-30 masses with gaps between them, each one carried by a limb.
  1. the trunk (or several stems), up to the fraction `lead` of the height;
  2. the masses, spread inside the envelope of the crown (crown base hb, radius R, profile env), each one made of
     smaller clumps;
  3. one limb per mass, from the node of the tree that gives the best branching angle;
  4. the twigs, by space colonisation (Runions et al. 2007) inside the masses;
  5. radii by the pipe model, a tube mesh that follows each branch, and the leaf cards at the twigs.

Every length of a form is in metres or, if it says so, a fraction of the height H. See FORM for the parameters.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

# defaults of a form; a species overrides them in "common" and in each form (proc_trees.SPECIES)
FORM = dict(
    H=10.0, dh=1.0,        # height and its variation (m)
    hb=0.3, R=0.4,         # crown base and crown radius (fractions of H)
    env="dome",            # profile of the crown: dome, oval, cone, flat (flat-topped), column
    masses=10, mass_r=0.4, # number of masses and radius of each one (fraction of the crown radius)
    flat=0.75,             # height / width of a mass
    clumps=7, clump_r=0.45, # clumps in each mass and radius of each one (fraction of the mass)
    fill=1.0,              # attraction points (density of twigs)
    low=0.0,               # share of the masses that hang down to the ground (edge)
    stems=1, spread=0.1,   # stems from the foot and how far apart they go (fraction of H)
    lead=0.6,              # the trunk goes on as one axis up to this fraction of H
    lean=0.04, gnarl=0.1,  # lean of the trunk and how much trunk and limbs twist
    angle=40.0,            # elevation of the limbs (degrees; negative = hanging)
    r0=0.25, tip=0.006,    # radius of the trunk at 1.3 m and of the twigs (m)
    s=0.3,                 # step (m)
    up=0.15,               # upward tropism of the twigs
    stubs=0,               # dead branches under the crown
    cards=14000, size=0.4, # number of leaf cards and their side (m)
)


def envelope(kind, t):
    """Radius of the crown (0..1) at the fraction t of its height."""
    t = np.clip(t, 0, 1)
    if kind == "dome":                         # widest low down, rounded top
        return np.sqrt(np.clip(1 - np.where(t < 0.3, (0.3 - t) / 0.55, (t - 0.3) / 0.72) ** 2, 0, 1))
    if kind == "cone":                         # young conifer
        return np.clip((1 - t) ** 0.7 * np.minimum(1, 0.7 + 2 * t), 0.12, 1)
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
    """Trunk or stems. Returns the nodes of the main one."""
    H, s = f["H"], f["s"]
    root = T.add((0, 0, 0), -1, T.TRUNK)
    main = [root]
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
    return main


def _masses(f, axis, rng):
    """Centres (k, 3) and radii (k,) of the masses, spread inside the envelope (best of many candidates)."""
    H, hb = f["H"], f["hb"] * f["H"]
    R = f["R"] * H
    C, S = [], []
    n = int(f["masses"])
    nlow = int(round(f["low"] * n))
    for k in range(n):
        best, score = None, -1.0
        size = R * f["mass_r"] * rng.uniform(0.75, 1.25)
        for _ in range(60):
            if k < nlow:                       # hanging to the ground
                z = size * f["flat"] * rng.uniform(0.5, 1.0)
                t = 0.15
            elif k == nlow:                    # one at the very top
                t = 1.0
                z = H - size * f["flat"]
            else:
                t = rng.uniform(0, 1) ** 0.9
                z = hb + t * (H - hb)
                z = min(max(z, hb + size * f["flat"] * 0.6), H - size * f["flat"])
            rad = R * float(envelope(f["env"], t))
            own = min(size, max(rad * 0.75, 0.35 * size))
            a = rng.uniform(0, 2 * np.pi)
            r = max(rad - own, 0) * (np.sqrt(rng.uniform(0.25, 1)) if k != nlow else rng.uniform(0, 0.5))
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
        i = int(idx[np.argmin(cost)])
        p, L = P[i], float(np.linalg.norm(c - P[i]))
        n = max(2, int(L / s))
        u = np.linspace(0, 1, n + 1)[1:, None]
        d = c - p
        # leaves the trunk with its own elevation and then turns to the mass
        h_ = np.array([d[0], d[1], 0.0]); h_ /= np.linalg.norm(h_) + 1e-9
        out = h_ * np.cos(np.radians(f["angle"])) + [0, 0, np.sin(np.radians(f["angle"]))]
        mid = p + 0.5 * L * (0.7 * out + 0.3 * d / (L + 1e-9))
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
    di, dk = 14 * s, 1.3 * s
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
    main = _stems(T, f, rng)
    C, S = _masses(f, np.array(T.P)[main], rng)
    _limbs(T, f, C, S, rng)
    _twigs(T, f, _attraction(f, C, S, rng), rng)
    _stubs(T, f, main, rng)
    return np.array(T.P), np.array(T.par), np.array(T.kind), np.array(main)


def radii(f, P, par, kind):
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
    stub = kind == Tree.STUB
    r[stub] = np.maximum(r[stub], 0.012 + 0.006 * np.minimum(depth[stub], 4))
    return r, depth, big


def tubes(P, par, r, big, sides=8, texture=1.0):
    """Bark: a continuous tube along each branch (a node shares its ring with its main child). Returns (v, faces, uv);
    texture = metres of bark covered by the image."""
    m = len(P)
    # direction of each node: between the one it comes from and its main child
    d = np.zeros((m, 3)); d[0] = (0, 0, 1.0)
    d[1:] = P[1:] - P[par[1:]]
    L = np.linalg.norm(d, axis=1); d /= np.maximum(L, 1e-9)[:, None]
    b = big >= 0
    t = d.copy(); t[b] += d[big[b]]
    t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
    U = np.zeros((m, 3)); length = np.zeros(m); rep = np.zeros(m)
    V, UV, F, ring = [], [], [], np.zeros(m, int)
    a = np.linspace(0, 2 * np.pi, sides + 1)                          # the seam has its own vertices
    ca, sa = np.cos(a)[:, None], np.sin(a)[:, None]
    nv = 0

    def put(p, t_, u, rad, ln, rp):
        nonlocal nv
        w = np.cross(t_, u)
        V.append(p + rad * (ca * u + sa * w))
        UV.append(np.column_stack([a / (2 * np.pi) * rp, np.full(sides + 1, ln / texture)]))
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
    return np.vstack(V), np.vstack(F), np.vstack(UV)


def cards(f, P, par, kind, depth, rng, sprig=False):
    """Leaf cards on the twigs. sprig: the card starts at the node and follows the twig (needles); otherwise it is
    centred on it and faces outwards and up. The texture has 2 x 2 different ones. Returns (v, faces, uv, shade): shade
    (n vertices) changes the brightness from one part of the crown to another."""
    cand = np.flatnonzero((kind == Tree.TWIG) & (depth <= f.get("leafy", 3)))
    n = int(f["cards"])
    i = cand[np.concatenate([np.arange(len(cand))] * (n // len(cand)) + [rng.permutation(len(cand))[:n % len(cand)]])]
    n = len(i)
    size = f["size"] * rng.uniform(0.75, 1.2, n)
    unit = lambda v: v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9)
    tw = unit(P[i] - P[par[i]])
    cen = np.array([np.median(P[cand, 0]), np.median(P[cand, 1]), np.percentile(P[cand, 2], 35)])
    out = unit(P[i] - cen)
    if sprig:
        ax = unit(tw * 0.7 + out * [0.5, 0.5, 0.2] + [0, 0, 0.45] + rng.normal(0, 0.4, (n, 3)))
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
    k = rng.integers(0, 4, n)
    o = np.column_stack([k % 2, k // 2]) * 0.5
    UV = o[:, None] + np.array([[0, 0], [0.5, 0], [0.5, 0.5], [0, 0.5]])[None]
    F = (np.array([[0, 1, 2], [0, 2, 3]])[None] + (np.arange(n) * 4)[:, None, None]).reshape(-1, 3)
    # patches of ~1/6 of the crown, and a little of each card
    w = rng.normal(0, 1, (4, 3)); w *= (9.0 / f["R"] / f["H"]) / np.linalg.norm(w, axis=1, keepdims=True)
    shade = 1 + 0.10 * np.sin(c @ w.T + rng.uniform(0, 6, 4)).sum(1) / 2 + rng.normal(0, 0.07, n)
    return V.reshape(-1, 3), F, UV.reshape(-1, 2), np.repeat(np.clip(shade, 0.65, 1.4), 4)


def grow(form, rng, sprig=False):
    """A tree of this form: dict(H, branches (v, f, uv), leaves (v, f, uv, shade), trunk = dict(z, r, x, y) for the sprite's
    JSON, nodes)."""
    f = dict(FORM, **form)
    f["H"] = float(f["H"] + rng.uniform(-f["dh"], f["dh"]))
    P, par, kind, main = skeleton(f, rng)
    r, depth, big = radii(f, P, par, kind)
    q = main[:: max(1, len(main) // 14)]
    trunk = dict(z=P[q, 2], r=r[q], x=P[q, 0], y=P[q, 1])
    return dict(H=f["H"], branches=tubes(P, par, r, big, texture=f.get("bark_size", 1.0)),
                leaves=cards(f, P, par, kind, depth, rng, sprig),
                trunk={k: [round(float(a), 3) for a in v] for k, v in trunk.items()}, nodes=len(P))
