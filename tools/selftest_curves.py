"""Checks the centreline of the roads (curves.py, network.smooth_strokes) on invented roads drawn like OSM, without a map
of its own (it loads the config of testbed). Takes about 20 seconds.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_curves.py
  1. arcs with transitions, S bends and hairpins, with a point every 30-80 m (closer in tight bends) and noise: the
     curvature is even, the radius is the real one, and the line is closer to the road than the old one (a Gaussian of 6 m);
  2. straights with noise stay straight, and street corners are cut as before and do not swell;
  3. short roads, repeated points, a long gap in a bend and a point that turns back on itself;
  4. strokes: ends fixed, with their direction; no corner where a road is cut at a junction; a closed loop of two strokes;
     a roundabout as before; MIN_RADIUS widens corners and leaves hairpins alone;
  5. a road of 70 km takes seconds (TIME_LIMIT).
"""
from __future__ import annotations

import sys
import time

import numpy as np
from scipy.ndimage import gaussian_filter1d

if "--map" not in sys.argv:
    sys.argv += ["--map", "testbed"]
import curves
import network

TIME_LIMIT = 15.0            # s: it takes about 2 s
DS = 0.5                     # m between the points of the invented roads
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def road(*pieces):
    """(length, curvature at the start, at the end), ...: points every DS."""
    k = np.concatenate([np.linspace(a, b, int(n / DS)) for n, a, b in pieces])
    h = np.cumsum(k) * DS
    return np.cumsum(np.column_stack([np.cos(h), np.sin(h)]), axis=0) * DS


def drawn(rng, x, lo, hi, noise):
    """The road x as OSM would have it: a vertex every lo-hi m, off by noise (sigma, m)."""
    i = [0]
    while i[-1] < len(x) - 1:
        i.append(min(len(x) - 1, i[-1] + int(rng.uniform(lo, hi) / DS)))
    return x[i] + rng.normal(size=(len(i), 2)) * noise


def off(q, line):
    """Distance from the points q to a line."""
    a, ab = line[:-1], np.diff(line, axis=0)
    out = []
    for p in q:
        t = np.clip(((p - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
        out.append(np.linalg.norm(a + t[:, None] * ab - p, axis=1).min())
    return np.array(out)


def old(p):
    return gaussian_filter1d(curves._resample(p, int(curves._len(p)[-1] / 2) + 1)[0], 3, axis=0, mode="nearest")


def uneven(y, k0, part):
    """Curvature of a bend (the points y[part]) over the real one: 5th and 95th percentiles."""
    return np.percentile(curves.curvature(y)[part] / k0, [5, 95])


def bends():
    print("1. bends")
    for R, lo, hi, trans in ((735, 30, 80, 80), (300, 30, 60, 60), (150, 25, 40, 50)):
        for noise in (0.0, 0.2, 0.5):
            x = road((300, 0, 0), (trans, 0, 1 / R), (450, 1 / R, 1 / R), (trans, 1 / R, 0), (300, 0, 0))
            lows, highs, new, was, signs = [], [], [], [], 0
            for seed in range(6):
                p = drawn(np.random.default_rng(seed), x, lo, hi, noise)
                y, _ = curves.smooth(p)
                s = np.linspace(0, curves._len(x)[-1], len(y))
                a, b = uneven(y, 1 / R, (s > 300 + trans + 40) & (s < 710 + trans))
                lows.append(a); highs.append(b); new.append(off(y, x).mean()); was.append(off(old(p), x).mean())
                d = curves._len(p)
            check(min(lows) > (0.6 if noise < 0.5 else 0.25) and max(highs) < (1.5 if noise < 0.5 else 2.0),
                  f"R {R} m, noise {noise} m: curvature {min(lows):.2f}-{max(highs):.2f} of the real one; "
                  f"{np.mean(new):.2f} m from the road (before {np.mean(was):.2f})")
            check(np.mean(new) < np.mean(was) + 0.03, "   not further from the road than before")
    for R in (60, 25, 12, 8):
        L = np.pi * R
        x = road((150, 0, 0), (R / 2, 0, 1 / R), (L / 2, 1 / R, 1 / R), (R / 2, 1 / R, 0), (150, 0, 0))
        x2 = road((150, 0, 0), (R / 2, 0, 1 / R), (L / 2, 1 / R, 1 / R), (R, 1 / R, -1 / R), (L / 2, -1 / R, -1 / R),
                  (R / 2, -1 / R, 0), (150, 0, 0))
        for name, z in (("hairpin", x), ("S bend", x2)):
            res = []
            for seed in range(6):
                y, _ = curves.smooth(drawn(np.random.default_rng(seed), z, 0.35 * R + 2, 0.55 * R + 3, 0.1))
                res.append((1 / np.abs(curves.curvature(y)).max() / R, off(y, z).max()))
            r, d = np.array(res).T
            check(0.72 < r.min() and r.max() < 1.25 and d.max() < 1.2,
                  f"{name} of R {R} m: tightest radius {r.min():.2f}-{r.max():.2f} of the real one, at most {d.max():.2f} m off")


def straights():
    print("2. straights and corners")
    for noise in (0.2, 0.5):
        R, n = [], 0
        for seed in range(8):
            y, _ = curves.smooth(drawn(np.random.default_rng(seed), road((2000, 0, 0)), 30, 80, noise))
            R.append(1 / np.abs(curves.curvature(y)).max())
        check(min(R) > (2000 if noise < 0.3 else 600), f"straight with noise {noise} m: no bend under R {min(R):.0f} m")
    for deg in (40, 60, 90, 120):
        a = np.radians(deg)
        p = np.array([[0, 0], [60, 0], [120, 0], [120 + 60 * np.cos(a), 60 * np.sin(a)],
                      [120 + 120 * np.cos(a), 120 * np.sin(a)]])
        y, _ = curves.smooth(p); z = old(p)
        out = max(-y[:, 1].min(), 0)                              # outside of the street, below its first leg
        cut, cut0 = off(p[2:3], y)[0], off(p[2:3], z)[0]
        r, r0 = (1 / np.abs(curves.curvature(v)).max() for v in (y, z))
        check(out < 0.4 and cut < cut0 + 1.0 and r > 0.95 * r0,
              f"corner of {deg} degrees: cut {cut:.1f} m (before {cut0:.1f}), R {r:.1f} m (before {r0:.1f}), {out:.2f} m outwards")


def odd():
    print("3. short and odd roads")
    ok = True
    for p in ([[0, 0], [5, 0]], [[0, 0], [3, 1], [6, 0]], [[0, 0], [8, 0], [8, 0], [16, 3]], [[0, 0], [10, 5], [30, 5], [31, 5.2]],
              [[0, 0], [0, 0], [40, 0], [80, 10]]):
        p = np.array(p, float)
        for st in ((False, False), (True, True)):
            y, _ = curves.smooth(p, straight=st)
            ok &= np.isfinite(y).all() and np.abs(y[0] - p[0]).max() < 0.01 and np.abs(y[-1] - p[-1]).max() < 0.01 and off(y, p).max() < 2
    check(ok, "roads of 5 to 80 m, with repeated points: finite, with their ends")
    # a bend drawn with no points for 160 m (A-1601, map ruesta_tudela): the road is straight there
    p = np.array([[44674, 62331], [44693, 62368], [44719, 62412], [44766, 62491], [44865, 62618], [44916, 62663], [44979, 62706],
                  [45019, 62725], [45103, 62752]], float) - [44674, 62331]
    y, _ = curves.smooth(p)
    u = (p[4] - p[3]) / np.linalg.norm(p[4] - p[3]); t, h = (y - p[3]) @ u, (y - p[3]) @ [u[1], -u[0]]
    d = np.abs(h[(t > 0) & (t < 160)]).max()
    check(d < 0.8, f"a gap of 160 m in a bend: {d:.2f} m from the straight line")
    p = np.array([[0, 0], [60, 0], [120, 0], [80, 25], [60, 80], [60, 140]], float)
    y, _ = curves.smooth(p)
    z = old(p)
    d = off(y, z)[np.linalg.norm(y - p[2], axis=1) < 35].max()            # further on there is a bend, which is now an arc
    check(d < 1.0 and curves._len(y)[-1] < curves._len(p)[-1], f"a point that turns back: no loops, {d:.2f} m from the old line at most")


def smoothed(strokes):
    st = [dict(pts=np.array(p, float), ends=list(e), ref="T", cls="tertiary", **kw) for p, e, kw in strokes]
    network.smooth_strokes(st)
    return [s["pts"] for s in st]


def angle(u, v):
    return float(np.degrees(np.arccos(np.clip(u @ v / np.linalg.norm(u) / np.linalg.norm(v), -1, 1))))


def strokes():
    print("4. strokes")
    rng = np.random.default_rng(3)
    x = road((200, 0, 0), (60, 0, 1 / 200), (400, 1 / 200, 1 / 200), (60, 1 / 200, 0), (200, 0, 0))
    p = drawn(rng, x, 30, 60, 0.2); m = len(p) // 2
    side = np.array([p[m], p[m] + [35, -25], p[m] + [90, -70], p[m] + [180, -60]])
    whole, = smoothed([(p, ("mapend", "mapend"), {})])
    a, b, c = smoothed([(p[:m + 1], ("mapend", 0), {}), (p[m:][::-1], ("mapend", 0), {}), (side, (0, "mapend"), {})])
    check(max(np.abs(a[-1] - p[m]).max(), np.abs(b[-1] - p[m]).max(), np.abs(c[0] - p[m]).max()) < 0.01, "the ends stay at the junction")
    t = angle(a[-1] - a[-2], b[-2] - b[-1])
    check(t < 1.2, f"a bend cut at a junction: {t:.2f} degrees between the two pieces")      # 0.6 degrees are the arc itself
    check(off(np.vstack([a, b]), whole).max() < 0.7, "   and the same line as in one piece")
    t = angle(c[3] - c[0], side[1] - side[0])
    check(t < 2.5, f"the road that ends there keeps its direction ({t:.1f} degrees)")
    th = np.linspace(0, 2 * np.pi, 33); ring = np.column_stack([150 * np.cos(th), 150 * np.sin(th)]); ring[-1] = ring[0]
    a, b = smoothed([(ring[:17], (0, 1), {}), (ring[16:], (1, 0), {})])
    k = np.concatenate([curves.curvature(a)[2:-2], curves.curvature(b)[2:-2]]) * 150
    check(0.85 < k.min() and k.max() < 1.15, f"closed loop of two strokes: curvature {k.min():.2f}-{k.max():.2f} of the circle")
    t = max(angle(a[-1] - a[-2], b[1] - b[0]), angle(b[-1] - b[-2], a[1] - a[0]))
    check(t < 1.5, f"   {t:.2f} degrees at its two joints")
    th = np.linspace(0, np.pi, 40); arc = np.column_stack([25 * np.cos(th), 25 * np.sin(th)])
    r, = smoothed([(arc, (0, 1), dict(ring=True))])
    check(np.abs(np.hypot(*r.T) - 25).max() < 0.9, "arc of a roundabout: on its circle")
    was, network.MIN_RADIUS = network.MIN_RADIUS, 12.0
    u = road((100, 0, 0), (np.pi * 9, 1 / 9, 1 / 9), (100, 0, 0))
    y, z = smoothed([(drawn(rng, u, 5, 7, 0), ("mapend",) * 2, {}),
                     (np.array([[0, 0], [60, 0], [120, 0], [120, 60], [120, 120]]), ("mapend",) * 2, {})])
    network.MIN_RADIUS = was
    r = 1 / np.abs(curves.curvature(z)).max()
    check(off(y, u).max() < 0.8, "MIN_RADIUS 12 m: a hairpin of 9 m stays")
    check(r > 10, f"   and a street corner gets wider (R {r:.1f} m)")


def long_road():
    print("5. long road")
    k = np.random.default_rng(0)
    pieces = []
    for _ in range(230):
        R = k.choice([-1, 1]) * k.choice([30, 80, 200, 500]); L = min(abs(R) * 1.0, 200)
        pieces += [(k.uniform(50, 250), 0, 0), (abs(R) / 4, 0, 1 / R), (L, 1 / R, 1 / R), (abs(R) / 4, 1 / R, 0)]
    x = road(*pieces)[:int(70000 / DS)]
    p = drawn(k, x, 10, 30, 0.2)
    t = time.time(); y, _ = curves.smooth(p); t = time.time() - t
    check(t < TIME_LIMIT and len(y) > 30000, f"{curves._len(y)[-1] / 1000:.0f} km in {t:.1f} s")
    e = off(p[::10], y)
    check(e.max() < 1.0, f"   at most {e.max():.2f} m from its vertices")


if __name__ == "__main__":
    for f in (bends, straights, odd, strokes, long_road):
        f()
    print("all right" if not bad else f"{bad} FAILED")
    sys.exit(bool(bad))
