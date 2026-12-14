"""Centreline of a road from its OSM points: a curve whose curvature changes as little as possible (network.smooth_strokes).

OSM draws a bend as a polygon with a vertex every 5-80 m. Joining the vertices with straight lines and blurring the
corners leaves the curvature piled up at the vertices. Here the unknowns are the points of the road every STEP m, and
the result is the curve that minimises
    integral of (dk/ds)^2 ds          k = curvature
and stays within a tolerance of
  - each OSM vertex: 0.6 m on straights and wide bends, less in hairpins (TOL, TOL_TIGHT). A lone sharp vertex is the corner
    of a street and is cut by up to 4 m, as a blur would do: a curve through it would swell out of the street;
  - between two vertices, the arc that the turn at both of them tells, which is the straight line if there is no bend. Also
    if they are far apart (LONG_GAP): whoever drew the road puts no points where it is straight, even inside a bend.
A circle costs nothing, so a bend comes out as an arc with a transition at each end; noise smaller than the tolerance does
not bend a straight; and a hairpin keeps its radius.

In x and y, dk/ds is the third difference plus k^2 times the first one (exactly, for points on a circle), with the k of the
previous round: each round is a system of 7 diagonals. The limits are met by raising the weight of the points that go over
them (and lowering the others), so each point ends either at its limit or almost without pull.
"""
from __future__ import annotations

import numpy as np
from scipy.linalg import cho_solve_banded, cholesky_banded
from scipy.ndimage import gaussian_filter1d

STEP = 2.0            # m between the points of the result
TOL = 0.6             # m from the OSM vertices on straights and wide bends...
TOL_TIGHT = 0.15      # ...and towards radius 0, linear with the radius from WIDE_R
WIDE_R = 100.0        # m
LONG_GAP = (100.0, 150.0)   # m between two vertices: full arc up to the first, straight line from the second. Measured on
                      # orthophotos: the road makes 0.7-1.3 of the arc up to 100 m, and 0.2 over 150 m
SAG = 0.5             # limit between two vertices: what the height of the arc adds to it, as a share of that height
CORNER = (20.0, 45.0) # degrees: from here to here, a lone vertex becomes a street corner (it is cut, not rounded outwards)
REVERSAL = np.radians(110)   # turn of a lone vertex that is not a bend
SHARP = np.radians(30)        # turn between two points of the result (radius of 4 m) that is compared with the blurred line
CORNER_SIGMA = 7.0    # m: the cut of a corner is that of a Gaussian of this width
FLAT = 0.6            # limit along the line between two vertices, over that of the vertices
CHORD = 8.0           # m between the checks along the line between two vertices
REACH = 30.0          # m: a point pulls at least as much as it takes to bend this length of road
END_REACH = 10.0      # m next to an end at a junction where the direction of the OSM line is kept...
END_TOL = 0.12        # ...within this
K_MAX = 1 / 12        # 1/m: tighter arcs do cost something. Free ones could close a loop between two limits
ROUNDS, INNER = 4, 25


def _len(p):
    return np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]


def _turns(p):
    """Turn (signed, radians) at each vertex, 0 at the ends."""
    v = np.diff(p, axis=0)
    c = v[:-1, 0] * v[1:, 1] - v[:-1, 1] * v[1:, 0]
    return np.r_[0.0, np.arctan2(c, (v[:-1] * v[1:]).sum(1)), 0.0]


def _limits(p):
    """Points that the curve has to pass near: (length along p, point, tolerance)."""
    s = _len(p); d = np.diff(s); a = _turns(p)
    reach = (np.r_[d[0], d] + np.r_[d, d[-1]]) / 2           # length of road that takes the turn of each vertex
    k = a / reach
    # radius around each vertex: net turn in 50 m or in the two neighbouring stretches, so that noise cancels out
    A = np.r_[0.0, np.cumsum(a)]
    win = np.maximum(25.0, reach)
    i0 = np.searchsorted(s, s - win, "left"); i1 = np.searchsorted(s, s + win, "right")
    kw = np.abs(A[i1] - A[i0]) / (2 * win)
    t = TOL_TIGHT + (TOL - TOL_TIGHT) * np.clip(1 / np.maximum(kw, 1e-9) / WIDE_R, 0, 1)
    # a lone sharp vertex is a corner, not a point of an arc
    nb = np.maximum(np.r_[0, k[:-1]] * np.sign(a), np.r_[k[1:], 0] * np.sign(a))
    lone = 1 - np.clip(nb / np.maximum(np.abs(k), 1e-9), 0, 1)
    sharp = np.clip((np.degrees(np.abs(a)) - CORNER[0]) / (CORNER[1] - CORNER[0]), 0, 1)
    cut = lone * sharp * 2 * np.sin(np.abs(a) / 2) * CORNER_SIGMA / np.sqrt(2 * np.pi)
    t0, t = t, np.maximum(t, cut)
    # between two vertices: the arc of the smaller of their curvatures, or the straight line if they turn to opposite sides
    # or are far apart
    same = np.sign(a[:-1]) == np.sign(a[1:])
    sag = d ** 2 / 8 * np.where(same, np.minimum(np.abs(k[:-1]), np.abs(k[1:])), 0)
    sag = sag * np.clip((LONG_GAP[1] - d) / (LONG_GAP[1] - LONG_GAP[0]), 0, 1)
    side = np.sign(a[:-1])[:, None] * np.column_stack([np.diff(p[:, 1]), -np.diff(p[:, 0])]) / np.maximum(d, 1e-9)[:, None]
    n = np.maximum(np.round(d / CHORD).astype(int) - 1, 0)
    j = np.repeat(np.arange(len(d)), n)
    u = (np.arange(len(j)) - np.repeat(np.cumsum(n) - n, n) + 1) / (n[j] + 1)
    street = 1 - 0.6 * np.maximum((lone * sharp)[:-1], (lone * sharp)[1:])        # straight up to the corner
    flat = FLAT * np.minimum(t0[:-1], t0[1:]) * street
    S = np.r_[s, s[j] + u * d[j]]
    bow = 4 * u * (1 - u) * sag[j]
    Q = np.vstack([p, p[j] + u[:, None] * (p[j + 1] - p[j]) + bow[:, None] * side[j]])
    near = cut[j] * np.exp(-u * d[j] / CORNER_SIGMA) + cut[j + 1] * np.exp(-(1 - u) * d[j] / CORNER_SIGMA)
    T = np.r_[t, np.maximum(flat[j], near) + SAG * bow]
    vertex = np.r_[np.ones(len(p), bool), np.zeros(len(j), bool)]
    o = np.argsort(S, kind="stable")
    return S[o], Q[o], T[o], vertex[o]


def _cubic(u, n):
    """First of the 4 points around each position u (in steps) and their weights (cubic through them)."""
    i = np.clip(np.floor(u).astype(int) - 1, 0, n - 4); f = u - i
    return i, np.stack([-(f - 1) * (f - 2) * (f - 3) / 6, f * (f - 2) * (f - 3) / 2, -f * (f - 1) * (f - 3) / 2,
                        f * (f - 1) * (f - 2) / 6])


def _resample(x, n):
    s = _len(x); u = np.linspace(0, s[-1], n)
    return np.column_stack([np.interp(u, s, x[:, 0]), np.interp(u, s, x[:, 1])]), s


def curvature(x):
    """Signed curvature at each point of a line."""
    a = _turns(x); d = np.linalg.norm(np.diff(x, axis=0), axis=1)
    k = a / np.maximum((np.r_[d[0], d] + np.r_[d, d[-1]]) / 2, 1e-9)
    k[0], k[-1] = (k[1], k[-2]) if len(k) > 2 else (0, 0)
    return k


def _blur(q, n):
    """n points at the same distance along the line q, with its corners blurred."""
    return gaussian_filter1d(_resample(q, n)[0], 3, axis=0, mode="nearest")


def _cut_corners(p, pinned, sharp):
    """The 12 m on each side of the vertices sharp become the blurred line: no curve passes near them. They are not bends but
    junctions moved by the network step, where the line may even turn back on itself."""
    s = _len(p)
    sharp = [v for v in sharp if v not in pinned and 14 < s[v] < s[-1] - 14]
    if not sharp:
        return p, pinned
    n = max(8, int(s[-1] / STEP) + 1)
    b, u = _blur(p, n), np.linspace(0, s[-1], n)
    near = lambda v: np.min([np.abs(v - s[i]) for i in sharp], axis=0) < 12.0
    out = near(s); out[[0, -1]] = False; out[list(pinned)] = False
    S = np.r_[s[~out], u[near(u)]]; o = np.argsort(S, kind="stable")
    new = np.cumsum(~out) - 1                 # old index -> index among the kept ones
    where = np.empty(len(S), int); where[o] = np.arange(len(S))
    return np.vstack([p[~out], b[near(u)]])[o], [int(where[new[i]]) for i in pinned]


def smooth(p, pinned=(), straight=(False, False), step=STEP, blurred=()):
    """p: OSM vertices. pinned: vertices that the curve passes exactly through, besides both ends. straight: keep the
    direction of the line at the (first, last) point. Returns the points every step m, and the position (in steps) of each
    pinned vertex along them. blurred: only for the second try (_cut_corners), if the first one leaves a corner tighter than
    blurring the line would."""
    raw, raw_pinned = np.asarray(p, float), list(pinned)
    p, pinned = _cut_corners(raw, raw_pinned, blurred or np.flatnonzero(np.abs(_turns(raw)) > REVERSAL))
    keep = np.r_[True, np.linalg.norm(np.diff(p, axis=0), axis=1) > 0.05]
    keep[list(pinned)] = True; keep[-1] = True
    back = np.cumsum(keep) - 1
    pin = np.zeros(len(p), bool); pin[[0, -1]] = True; pin[list(pinned)] = True
    p0 = p[0].copy(); q, pin = p[keep] - p0, pin[keep]
    L = _len(q)[-1]
    n = max(3, int(L / step) + 1)
    if n < 8 or len(q) < 3:
        x, _ = _resample(q, n)
        return x + p0, (_len(q)[back] / max(L, 1e-9) * (n - 1))[pinned]
    S, Q, T, vertex = _limits(q)
    hard = np.zeros(len(S), bool); hard[np.flatnonzero(vertex)[pin]] = True
    for k, at in enumerate((0.0, L)):
        if straight[k]:
            near = np.abs(S - at) <= END_REACH
            T[near] = np.minimum(T[near], END_TOL)
            e = np.abs(at - min(END_REACH, L / 3) * np.arange(1, 4) / 3)
            S = np.r_[S, e]; Q = np.vstack([Q, np.column_stack([np.interp(e, _len(q), q[:, j]) for j in (0, 1)])])
            T = np.r_[T, [END_TOL] * 3]; vertex = np.r_[vertex, [False] * 3]; hard = np.r_[hard, [False] * 3]
    o = np.argsort(S, kind="stable"); S, Q, T, vertex, hard = S[o], Q[o], T[o], vertex[o], hard[o]
    x, u = _solve(_blur(q, n), S / L * (n - 1), Q, T, hard, K_MAX)
    if np.abs(_turns(x)).max() > 1.2:                          # it goes back on itself: without the free arcs
        x, u = _solve(_blur(q, n), S / L * (n - 1), Q, T, hard, 0.0)
    turn, was = np.abs(_turns(x)), np.abs(_turns(_blur(q, n)))
    at = np.interp(np.arange(n), u, S)                         # position along q of each point of x
    tight = [v for v in np.flatnonzero(turn > SHARP) if turn[v] > 1.1 * was[np.abs(np.linspace(0, L, n) - at[v]) < 12].max()]
    if tight and not blurred:
        corner = {int(v) for v in np.abs(_len(raw)[:, None] - at[tight][None]).argmin(0)}
        return smooth(raw, raw_pinned, straight, step, blurred=corner | {v for v in range(len(raw)) if abs(_turns(raw)[v]) > REVERSAL})
    return x + p0, u[vertex][back][pinned]


def _solve(x, u, Q, T, hard, k_max):
    """From the first line x: the curve with the points Q at the positions u, within T of them (hard: exactly there).
    Returns it and the new positions of Q."""
    n = len(x); S = _len(x)[-1] * u / (n - 1); L = _len(x)[-1]
    gap = np.diff(np.r_[S[0], (S[1:] + S[:-1]) / 2, S[-1]])
    h = L / (n - 1)
    w_min = h ** 5 * np.maximum(gap, 0.5) / REACH ** 6        # force of a limit without pull, in units of the third difference
    w = np.maximum(w_min, 1e-5)
    w[hard] = 1e3
    for r in range(ROUNDS):
        i, c = _cubic(u, n)
        pen = None
        for it in range(INNER):
            k = gaussian_filter1d(curvature(x), 2, mode="nearest")
            if it % 5 == 0:
                km = (k[1:-2] + k[2:-1]) / 2
                g = 2 - 2 * np.cos(np.minimum(np.abs(km), k_max) * h)
                row = np.stack([-np.ones(n - 3), 3 - g, g - 3, np.ones(n - 3)])
                pen = np.zeros((4, n))                         # lower diagonals
                for a in range(4):
                    for b in range(a + 1):
                        pen[a - b, b:b + n - 3] += row[a] * row[b]
            ab = pen.copy()
            for a in range(4):
                for b in range(a + 1):
                    np.add.at(ab[a - b], i + b, w * c[a] * c[b])
            f = cholesky_banded(ab, lower=True, check_finite=False)
            # correction over the current curve, twice: the system is badly conditioned and the first one is not exact
            y = x
            for _ in range(2):
                e = row[0] * y[:-3].T + row[1] * y[1:-2].T + row[2] * y[2:-1].T + row[3] * y[3:].T
                rhs = np.zeros((n, 2))
                at = sum(c[a][:, None] * y[i + a] for a in range(4))
                for a in range(4):
                    rhs[a:a + n - 3] -= (row[a] * e).T
                    np.add.at(rhs, i + a, (w * c[a])[:, None] * (Q - at))
                y = y + cho_solve_banded((f, True), rhs, check_finite=False)
            x = y
            at = sum(c[a][:, None] * x[i + a] for a in range(4))
            over = np.linalg.norm(Q - at, axis=1) / T
            new = np.clip(w * np.clip(over, 0.1, 10), w_min, 1e3)
            new[hard] = 1e3
            if it > 4 and over[~hard].max(initial=0) < 1.02 and np.abs(np.log(new / w)).max() < 0.05:
                break
            w = new
        # each limit goes to the nearest point of the curve, and the points of the curve get the same spacing
        for _ in range(3):
            i, c = _cubic(u, n)
            at = sum(c[a][:, None] * x[i + a] for a in range(4))
            j = np.clip(np.round(u).astype(int), 1, n - 2)
            t = (x[j + 1] - x[j - 1]) / 2
            u = np.clip(u + np.clip(((Q - at) * t).sum(1) / np.maximum((t * t).sum(1), 1e-9), -3, 3), 0, n - 1)
        u[0], u[-1] = 0, n - 1
        u = np.maximum.accumulate(u)
        x, s = _resample_cubic(x)
        u = np.interp(u, np.arange(n), s) / s[-1] * (n - 1)
        h = s[-1] / (n - 1)
    return x, u


def _resample_cubic(x):
    """The same number of points at the same distance from each other, on the cubic through the points."""
    n = len(x); s = _len(x)
    v = np.interp(np.linspace(0, s[-1], n), s, np.arange(n))
    i, c = _cubic(v, n)
    y = sum(c[a][:, None] * x[i + a] for a in range(4))
    y[0], y[-1] = x[0], x[-1]
    return y, s


def stretch(x, a, b, step=STEP):
    """Points every step m of the line x between the positions a and b (in points of x)."""
    n = len(x)
    if n < 4:
        s = _len(x); v = np.interp(np.linspace(*np.interp([a, b], np.arange(n), s), max(3, int(s[-1] / step) + 1)), s, np.arange(n))
        return np.column_stack([np.interp(v, np.arange(n), x[:, 0]), np.interp(v, np.arange(n), x[:, 1])])
    sa, sb = np.interp([a, b], np.arange(n), _len(x))
    v = np.linspace(a, b, max(3, int((sb - sa) / step) + 1))        # the points of x are at the same distance from each other
    i, c = _cubic(v, n)
    return sum(c[k][:, None] * x[i + k] for k in range(4))
