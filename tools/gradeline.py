"""Grade line of a road: bounded least squares in the heights, with banded solves (build_track.design_profile).

Unknowns: the heights z of the nodes, every ds metres. It minimises
    sum (w_i (z_i - t_i))^2 + sum (w_anchor (z_c - a))^2 + sum (smooth (g_i+1 - g_i))^2,   g_i = (z_i+1 - z_i) / ds
with |g_i| <= gmax_i. Written in the grades g (solve_dense) the fit to the terrain is a full matrix and the time grows
with the cube of the length: 30 minutes for a road of 67 km. In the heights every term ties at most 3 nodes in a row, so
each solve is a matrix of 5 diagonals, and milliseconds.

Active set: the edges at the limit have a known grade, so each run of them moves as one piece and is a single unknown (the
limits hold exactly, and there is no penalty to choose). Two ways of finding the set, with the same solve:
  1. all the edges at once (primal-dual): a few rounds, but it can go round in circles;
  2. from there, step by step without leaving the limits (primal): each step lowers the cost, so it always ends.
The optimality conditions of the result are checked; if they do not hold, solve_dense does the work, with a line in the log.
"""
from __future__ import annotations

import numpy as np
from scipy.linalg import LinAlgError, solveh_banded
from scipy.optimize import lsq_linear

ROUNDS = 60          # rounds of 1 before going to 2
TOL_GRADE = 1e-9     # over the limit (m/m)
TOL_FORCE = 1e-7     # of the conditions on the forces, relative to the terms that they add up


def _d2(z):
    return z[2:] - 2 * z[1:-1] + z[:-2]


class Problem:
    """t: terrain at the nodes; w: its weight; anchors: (node, height); g: grade limit of each edge."""

    def __init__(self, t, w, anchors, g, ds, smooth, w_anchor):
        self.t, self.w, self.g, self.ds = np.asarray(t, float), np.asarray(w, float), np.asarray(g, float), ds
        self.anchors, self.smooth, self.w_anchor = list(anchors), smooth, w_anchor
        self.n = n = len(self.t)
        self.z0 = float(np.mean(self.t))                  # heights from the mean: fewer digits lost
        self.k2 = (smooth / ds) ** 2
        self.W = self.w ** 2
        self.f = self.W * (self.t - self.z0)
        for c, z in self.anchors:
            self.W[c] += w_anchor ** 2
            self.f[c] += w_anchor ** 2 * (z - self.z0)
        d = np.zeros(n); e = np.zeros(n - 1)              # the 5 diagonals (symmetric: main, 1st and 2nd)
        d[:-2] += 1; d[1:-1] += 4; d[2:] += 1
        e[:-1] -= 2; e[1:] -= 2
        self.H = [d * self.k2 + self.W, e * self.k2, np.full(n - 2, self.k2)]

    def gradient(self, z):
        """Half the gradient of the cost at z (from z0), and the size of the terms that it adds up."""
        c = self.k2 * _d2(z)
        r = self.W * z - self.f
        size = float(np.abs(r).max() + 4 * np.abs(c).max())
        r[:-2] += c; r[1:-1] -= 2 * c; r[2:] += c
        return r, size

    def solve(self, act):
        """Best heights with the edges act != 0 fixed at act * g, and the force that each of them takes."""
        n = self.n
        fixed = act != 0
        if not fixed.any():
            ab = np.zeros((3, n))
            ab[0, 2:], ab[1, 1:], ab[2] = self.H[2], self.H[1], self.H[0]
            return solveh_banded(ab, self.f, check_finite=False), np.zeros(n - 1)
        p = np.r_[0, np.cumsum(~fixed)]                   # piece of each node
        first = np.r_[True, ~fixed]
        rise = np.r_[0.0, np.cumsum(np.where(fixed, act * self.g * self.ds, 0.0))]
        off = rise - rise[first][p]                       # height of each node over the first one of its piece
        m = int(p[-1]) + 1
        ab = np.zeros((3, m))
        ab[2] = np.bincount(p, self.H[0], m)
        for k in (1, 2):
            q = p[k:] - p[:-k]
            for j in range(k + 1):
                s = q == j
                ab[2 - j] += np.bincount(p[k:][s], self.H[k][s], m) * (2 if j == 0 else 1)
        rhs = -np.bincount(p, self.gradient(off)[0], m)
        if m == 1:
            y = rhs / ab[2]
        else:
            u = min(2, m - 1)
            y = solveh_banded(ab[2 - u:], rhs, check_finite=False)
        z = y[p] + off
        r, _ = self.gradient(z)
        c = np.cumsum(r)                                  # balance of each piece: the forces are zero at its ends
        before = np.r_[0.0, c[:-1]][first][p]
        return z, np.where(fixed, (c - before)[:-1], 0.0)

    def grades(self, z):
        return np.diff(z) / self.ds

    def faults(self, z, lam, act):
        """How far z is from being the best profile: (grade over the limit, force of the wrong sign or unbalanced
        gradient, relative). Both 0 at the solution, which is the only one (the cost is strictly convex)."""
        r, size = self.gradient(z)
        r[:-1] -= lam; r[1:] += lam
        over = float(np.max(np.abs(self.grades(z)) - self.g, initial=0.0))
        # rounding adds up along a piece: its forces are compared with the sizes of everything added
        wrong = max(float(np.abs(r).max()), float(np.max(-lam * act, initial=0.0)))
        return over, wrong / max(size, 1e-30)

    def cost(self, z):
        """Cost of absolute heights z."""
        return float(np.sum((self.w * (z - self.t)) ** 2) + self.k2 * np.sum(_d2(z) ** 2)
                     + sum((self.w_anchor * (z[c] - a)) ** 2 for c, a in self.anchors))


def _primal_dual(P):
    act = np.zeros(P.n - 1, np.int8)
    seen = set()
    for i in range(ROUNDS):
        z, lam = P.solve(act)
        gr = P.grades(z)
        new = np.where(act != 0, np.where(lam * act > 0, act, 0),
                       np.where(gr > P.g + TOL_GRADE / 10, 1, np.where(gr < -P.g - TOL_GRADE / 10, -1, 0))).astype(np.int8)
        if np.array_equal(new, act):
            return z, lam, act, True, i + 1
        key = new.tobytes()
        if key in seen:
            return z, lam, act, False, i + 1
        seen.add(key)
        act = new
    return z, lam, act, False, ROUNDS


def _primal(P, z, limit):
    """From the heights z, inside the limits all the way."""
    g = np.clip(P.grades(z), -P.g, P.g)
    act = np.where(g >= P.g, 1, np.where(g <= -P.g, -1, 0)).astype(np.int8)
    for i in range(limit):
        z, lam = P.solve(act)
        new = P.grades(z)
        new[act != 0] = (act * P.g)[act != 0]
        step = new - g
        free = act == 0
        room = np.where(step > 0, P.g - g, -P.g - g)
        hit = free & (np.abs(new) > P.g + TOL_GRADE / 10)
        if hit.any():
            a = np.full(P.n - 1, np.inf)
            a[hit] = np.clip(room[hit] / step[hit], 0, 1)
            amin = a.min()
            g = np.clip(g + amin * step, -P.g, P.g)
            j = np.flatnonzero(a <= amin)
            act[j] = np.sign(step[j]).astype(np.int8)
            g[j] = act[j] * P.g[j]
            continue
        g = np.clip(new, -P.g, P.g)
        bad = lam * act
        j = int(np.argmin(bad))
        if bad[j] >= 0:
            return z, lam, act, True, i + 1
        act[j] = 0
    return z, lam, act, False, limit


def solve_dense(P):
    """The same problem in the grades, with a full matrix: slow, only if the banded solver fails."""
    n, m, ds, smooth = P.n, P.n - 1, P.ds, P.smooth
    fit = np.zeros((n, m + 1)); fit[:, 0] = 1.0
    fit[1:, 1:] = np.tril(np.ones((m, m))) * ds
    dif = np.zeros((m - 1, m + 1)); i = np.arange(m - 1)
    dif[i, i + 1], dif[i, i + 2] = -smooth, smooth
    rows, rhs = [fit * P.w[:, None], dif], [P.t * P.w, np.zeros(m - 1)]
    for c, z in P.anchors:
        rows.append(fit[c:c + 1] * P.w_anchor); rhs.append([z * P.w_anchor])
    sol = lsq_linear(np.vstack(rows), np.concatenate(rhs),
                     bounds=(np.r_[-np.inf, -P.g], np.r_[np.inf, P.g]), method="bvls")
    return fit @ sol.x, sol


def solve(t, w, anchors, g, ds, smooth, w_anchor, log=print, info=None):
    """Heights of the nodes. info: dict that receives how it was solved."""
    P = Problem(t, w, anchors, g, ds, smooth, w_anchor)
    info = {} if info is None else info
    try:
        z, lam, act, ok, it = _primal_dual(P)
        info.update(method="primal-dual", rounds=it)
        if not ok:
            z, lam, act, ok, it = _primal(P, z, 200 + 5 * P.n)
            info.update(method="primal", steps=it)
        over, wrong = P.faults(z, lam, act)
        info.update(active=int((act != 0).sum()), over=over, wrong=wrong)
        if ok and np.isfinite(z).all() and over <= TOL_GRADE and wrong <= TOL_FORCE:
            return z + P.z0
        why = f"{'' if ok else 'not converged, '}grade over the limit {over:.1e}, forces {wrong:.1e}"
    except LinAlgError as e:
        why = str(e)
    z, sol = solve_dense(P)
    info.update(method="dense")
    log(f"  WARNING: grade line of {(P.n - 1) * ds / 1000:.2f} km: the fast solver failed ({why}); solved with the slow one"
        + ("" if sol.status > 0 else f", which did not converge either: {sol.message}"))
    return z
