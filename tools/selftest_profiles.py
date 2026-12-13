"""Checks the grade line solver (gradeline.py) on invented roads, without a map. Takes about 15 seconds.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_profiles.py
  1. random roads of 30 m to 3 km, with limits that bind, structures, landings, and anchors (also ones that the limits
     do not allow): the same heights as the dense solver that build_track.py had, kept here as the reference;
  2. roads of three nodes, flat ones and ones made of a single structure;
  3. if the fast solver does not converge, the slow one gives the same heights and says so in the log;
  4. a road of 70 km takes seconds (TIME_LIMIT).
"""
from __future__ import annotations

import sys
import time

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import lsq_linear

import gradeline

DS, SMOOTH, W_ANCHOR = 10.0, 120.0, 60.0      # the defaults of build_track.design_profile
TIME_LIMIT = 10.0                             # s: it takes about 0.1 s; the dense solver, half an hour
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def dense(t, w, anchors, g):
    """The solver of 0.2.0: unknowns = first height and grades. Its default tolerance (1e-10 of the cost) stops it up to
    some cm short when the road is tens of metres away from the terrain, so here it is tighter."""
    n = len(t); m = n - 1
    fit = np.zeros((n, m + 1)); fit[:, 0] = 1.0
    fit[1:, 1:] = np.tril(np.ones((m, m))) * DS
    dif = np.zeros((m - 1, m + 1)); i = np.arange(m - 1)
    dif[i, i + 1], dif[i, i + 2] = -SMOOTH, SMOOTH
    rows, rhs = [fit * w[:, None], dif], [t * w, np.zeros(m - 1)]
    for c, z in anchors:
        rows.append(fit[c:c + 1] * W_ANCHOR); rhs.append([z * W_ANCHOR])
    sol = lsq_linear(np.vstack(rows), np.concatenate(rhs),
                     bounds=(np.r_[-np.inf, -g], np.r_[np.inf, g]), method="bvls", tol=1e-16)
    return fit @ sol.x


def road(rng, n):
    """Invented terrain, weights, anchors and limits of a road of n nodes."""
    t = gaussian_filter1d(rng.normal(size=n + 200), rng.choice([8, 20, 60]))[100:100 + n]
    t = t / max(t.std(), 1e-9) * rng.choice([3, 20, 80]) + rng.uniform(0, 2500)
    t += gaussian_filter1d(rng.normal(size=n), 1.5) * rng.choice([0, 0.5, 3])
    w = np.ones(n)
    if rng.random() < 0.6:                                    # bridges and tunnels
        for _ in range(rng.integers(1, max(2, n // 60) + 1)):
            a = int(rng.integers(0, n)); b = min(n - 1, a + int(rng.integers(1, max(2, min(n, 150)))))
            w[a:b + 1] = 0.02; t[a:b + 1] = np.linspace(t[a], t[b], b - a + 1)
    g = np.full(n - 1, rng.choice([0.04, 0.08, 0.11, 0.12]))
    if rng.random() < 0.6:                                    # landings
        d = np.arange(n - 1) * DS + DS / 2
        for q in (d, d[::-1]):
            g = np.minimum(g, 0.03 + (g.max() - 0.03) * np.clip((q - 15) / 30, 0, 1))
    anchors = []
    if rng.random() < 0.8:
        far = rng.choice([0.1, 1, 10, 40])                    # 10 and 40 m: not within reach of the limits
        for c in [0, n - 1, *rng.integers(0, n, rng.integers(0, 6))]:
            anchors.append((int(c), float(t[c] + rng.normal() * far)))
    return t, w, anchors, g


def solve(t, w, anchors, g, log=None):
    info = {}
    lines = []
    z = gradeline.solve(t, w, anchors, g, DS, SMOOTH, W_ANCHOR, log or lines.append, info)
    return z, info, lines


def main():
    rng = np.random.default_rng(5)
    print("1. random roads against the dense solver")
    worst = over = 0.0; used = {}; binding = 0
    for _ in range(300):
        c = road(rng, int(np.exp(rng.uniform(np.log(3), np.log(300)))))
        z, info, _ = solve(*c)
        used[info["method"]] = used.get(info["method"], 0) + 1
        binding += info.get("active", 0) > 0
        worst = max(worst, float(np.abs(z - dense(*c)).max()))
        over = max(over, float((np.abs(np.diff(z)) / DS - c[3]).max()))
    check(worst < 1e-4, f"300 roads ({binding} with grades at the limit): heights within {worst * 1000:.5f} mm")
    check(over < 1e-9, f"grade over the limit: {max(over, 0):.1e}")
    check("dense" not in used, f"solved by {used}")

    print("2. short, flat and structure-only roads")
    worst = 0.0
    for n in (3, 4, 5, 12):
        one = np.ones(n)
        for t, w, anchors in ((one * 500, one, []), (one * 500, one, [(0, 500.0), (n - 1, 540.0)]),
                              (np.linspace(500, 900, n), one, []), (np.linspace(500, 503, n), one * 0.02, []),
                              (np.linspace(500, 900, n), one * 0.02, [(0, 500.0), (0, 501.0)])):
            g = np.full(n - 1, 0.08)
            worst = max(worst, float(np.abs(solve(t, w, anchors, g)[0] - dense(t, w, anchors, g)).max()))
    check(worst < 1e-4, f"heights within {worst * 1000:.5f} mm")

    print("3. the fast solver does not converge")
    c = road(np.random.default_rng(3), 120)
    z = solve(*c)[0]
    keep = gradeline._primal_dual, gradeline._primal
    gradeline._primal_dual = lambda P: (*keep[0](P)[:3], False, 0)
    z1, info1, _ = solve(*c)
    gradeline._primal = lambda P, z_, limit: (z_ + 1.0, np.zeros(P.n - 1), np.zeros(P.n - 1), True, 0)   # a wrong result
    z2, info2, lines = solve(*c)
    gradeline._primal_dual, gradeline._primal = keep
    check(info1["method"] == "primal" and np.abs(z1 - z).max() < 1e-6, "step by step: same heights")
    check(info2["method"] == "dense" and np.abs(z2 - z).max() < 1e-3 and any("WARNING" in s for s in lines),
          "a wrong result is noticed: solved with the slow one, with a warning")

    print("4. a road of 70 km")
    slowest = 0.0; notes = []
    for _ in range(5):
        c = road(rng, 7001)
        t0 = time.perf_counter()
        info = solve(*c, log=notes.append)[1] if not notes else {}
        slowest = max(slowest, time.perf_counter() - t0)
    check(not notes and slowest < TIME_LIMIT, f"slowest of 5: {slowest:.2f} s (limit {TIME_LIMIT:.0f} s) {info} {notes}")

    print("all ok" if not bad else f"{bad} FAILED")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
