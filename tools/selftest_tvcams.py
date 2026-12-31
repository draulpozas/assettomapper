"""Checks the TV cameras (tv_cameras.py) on invented roads, without building a track (a few seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_tvcams.py
  1. a plain with a straight and bends: the cameras follow the car from the start of the line to its end without gaps, off the asphalt and
     over the ground, farther apart on the straight than in the bends, and mostly on the outside of these;
  2. a wood on one side: no camera inside a tree, and all of them see their stretch;
  3. a wall on one side and a house: no camera behind the wall nor on the house;
  4. a tunnel: cameras inside it, over the walkway, and none on the hill looks at the road below;
  5. cameras.ini: sections in order, IN_POINT and OUT_POINT chained from 0 to 1, unit and perpendicular FORWARD and UP, FOV in its limits;
  6. the length that the game measures: that of the line near the origin of the KN5, and more for each metre far from it.
"""
from __future__ import annotations

import configparser
import sys

import numpy as np

sys.argv = [sys.argv[0], "--map", "testbed"]          # any map: nothing of it is read

import tv_cameras as tv                               # noqa: E402

bad = 0
HW, STEP = 3.5, 4.0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def road(parts):
    """Line in the right lane of a road made of parts (length m, radius m; 0 = straight, > 0 = to the left)."""
    k = np.concatenate([np.full(int(L / STEP), 1 / R if R else 0.0) for L, R in parts])
    h = np.cumsum(k * STEP)
    t = np.column_stack([np.cos(h), np.sin(h)])
    centre = np.cumsum(t * STEP, axis=0) + 500
    left = np.column_stack([-t[:, 1], t[:, 0]])
    n = len(k)
    return dict(xy=centre - left * HW / 2, centre=centre, z=np.full(n, 100.0), t=t, k=k, hw=np.full(n, HW), step=STEP), left


def box(x0, y0, x1, y1, z):
    a, b, c, d = (x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)
    return np.array([[a, b, c], [a, c, d]], float)


def strip(a, b, z):
    """Triangles between two lines of points at the height z."""
    a, b = (np.column_stack([q, np.full(len(q), z)]) for q in (a, b))
    return np.concatenate([np.stack([a[:-1], b[:-1], b[1:]], 1), np.stack([a[:-1], b[1:], a[1:]], 1)])


def ground(line, left, height=lambda x, y: np.full(x.shape, 99.9)):
    solid = tv.Solid(line["xy"])
    lo, hi = line["xy"].min(0) - 150, line["xy"].max(0) + 150
    x, y = np.meshgrid(np.arange(lo[0], hi[0], 10.0), np.arange(lo[1], hi[1], 10.0), indexing="ij")
    P = np.stack([x, y, height(x, y)], -1)
    a, b, c, d = (P[i:i - 1 or None, j:j - 1 or None].reshape(-1, 3) for i, j in ((0, 0), (1, 0), (1, 1), (0, 1)))
    solid.add(np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)]))
    solid.add(strip(line["centre"] - left * HW, line["centre"] + left * HW, 100.0), taken=True)
    return solid


def side(line, left, c):
    """(m from the centreline, positive on the left; index of the line beside the camera)"""
    d = np.linalg.norm(line["centre"] - c["pos"][:2], axis=1)
    i = int(d.argmin())
    return float((c["pos"][:2] - line["centre"][i]) @ left[i]), i


def chained(cams, n):
    return cams and cams[0]["a"] == 0 and cams[-1]["b"] == n and all(p["b"] == q["a"] and p["b"] > p["a"] for p, q in zip(cams, cams[1:]))


print("1. straight and bends")
line, left = road([(1200, 0), (150, 60), (60, 0), (150, -60), (60, 0), (150, 60), (60, 0), (150, -60), (200, 0)])
n = len(line["xy"])
solid = ground(line, left)
cams = tv.place(line, solid)
check(chained(cams, n), f"{len(cams)} cameras, one after another along the whole line")
check(min(c["seen"] for c in cams) == 1.0, "each one sees its whole stretch")
off = [abs(side(line, left, c)[0]) for c in cams]
check(min(off) > HW + 1.5, f"off the asphalt ({min(off) - HW:.1f} m at least)")
check(min(c["pos"][2] for c in cams) >= 100 + tv.OVER_ROAD, "over the road and the ground")
size = np.array([(c["b"] - c["a"]) * STEP for c in cams])
start = np.array([c["a"] * STEP for c in cams])
check(size[start < 900].mean() > 1.3 * size[(start > 1200) & (start < 1900)].mean(),
      f"{size[start < 900].mean():.0f} m on the straight, {size[(start > 1200) & (start < 1900)].mean():.0f} m in the bends")
bends = [(o, line["k"][i]) for o, i in (side(line, left, c) for c in cams) if line["k"][i]]
check(bends and np.mean([o * k < 0 for o, k in bends]) > 0.5, f"{sum(o * k < 0 for o, k in bends)} of {len(bends)} beside a bend, on its outside")

print("2. a wood on the left")
s = np.random.default_rng(3)
i = s.integers(0, n, 3000)
q = line["centre"][i] + left[i] * s.uniform(HW + 5.5, 60, 3000)[:, None]
q = q[np.array([np.linalg.norm(line["centre"] - p, axis=1).min() > HW + 5 for p in q])]
solid.add_trees(q[:, 0], q[:, 1], np.full(len(q), 99.9), np.full(len(q), 12.0))
cams = tv.place(line, solid)
check(chained(cams, n) and np.mean([c["seen"] for c in cams]) > 0.97, f"{len(cams)} cameras, {np.mean([c['seen'] for c in cams]):.0%} of the line seen")
check(all(solid.tree[solid.grid.index(c["pos"][:2])] < c["pos"][2] for c in cams), "none inside a tree")

print("3. a wall and a house beside a straight")
line, left = road([(800, 0)])
n = len(line["xy"])
solid = ground(line, left)
wall = line["centre"] + left * (HW + 1.5)
solid.add(strip(wall, wall + left * 0.4, 120.0))                          # 20 m high on the left
c0 = line["centre"][60]
solid.add(box(c0[0] - 60, c0[1] - HW - 14, c0[0] + 60, c0[1] - HW - 2, 104.0), taken=True)
cams = tv.place(line, solid)
check(chained(cams, n) and min(c["seen"] for c in cams) == 1.0, f"{len(cams)} cameras that see everything")
check(all(side(line, left, c)[0] < 0 for c in cams), "none behind the wall")
check(not any(solid.taken[solid.grid.index(c["pos"][:2])] for c in cams), "none on the house")

print("4. a tunnel of 300 m")
line, left = road([(900, 0)])
n = len(line["xy"])
mid = line["centre"][:, 0].mean()
solid = ground(line, left, lambda x, y: np.where(np.abs(x - mid) < 150, 125.0, 99.9))
cams = tv.place(line, solid)
tube = [c for c in cams if c["tube"]]
check(chained(cams, n), f"{len(cams)} cameras, {len(tube)} in the tunnel")
check(tube and all(c["pos"][2] == 100 + tv.TUBE_H and HW < abs(side(line, left, c)[0]) < HW + 0.9 for c in tube), "those are over the walkway")
inside = np.abs(line["centre"][:, 0] - mid) < 140
check(all(c["tube"] for c in cams if inside[c["a"]:c["b"]].mean() > 0.6), "the car in the tunnel is followed from inside")
check(np.mean([c["seen"] for c in cams]) > 0.95, f"{np.mean([c['seen'] for c in cams]):.0%} of the line seen")

print("5. cameras.ini")
text = tv.ini(cams, line, lambda x, y: (x - 1000, 1000 - y))
ini = configparser.ConfigParser()
ini.read_string(text)
check(text.isascii() and ini["HEADER"]["CAMERA_COUNT"] == str(len(cams)) and ini.sections()[1:] == [f"CAMERA_{i}" for i in range(len(cams))],
      "header and sections")
sec = [ini[x] for x in ini.sections()[1:]]
ins, outs = [float(x["IN_POINT"]) for x in sec], [float(x["OUT_POINT"]) for x in sec]
check(ins[0] == 0 and outs[-1] == 1 and ins[1:] == outs[:-1] and all(a < b for a, b in zip(ins, outs)), "IN_POINT and OUT_POINT from 0 to 1, chained")
vec = lambda x, k: np.array([float(v) for v in x[k].split(",")])                # noqa: E731
F, U, X = (np.array([vec(x, k) for x in sec]) for k in ("FORWARD", "UP", "POSITION"))
check(np.allclose(np.linalg.norm(F, axis=1), 1, atol=1e-4) and np.allclose(np.linalg.norm(U, axis=1), 1, atol=1e-4)
      and np.allclose((F * U).sum(1), 0, atol=1e-4) and (U[:, 1] > 0).all(), "FORWARD and UP")
car = np.array([line["xy"][(c["a"] + c["b"]) // 2] for c in cams])
to = np.column_stack([car[:, 0] - 1000, np.full(len(cams), 101.0), 1000 - car[:, 1]]) - X
check(((to / np.linalg.norm(to, axis=1)[:, None] * F).sum(1) > 0.99).all(), "they look at their stretch, with the axes of the KN5")
check(all(tv.FOV[0] <= float(x["MIN_FOV"]) <= float(x["MAX_FOV"]) <= tv.FOV[1] for x in sec), "field of view")

print("6. length of the AI line in the game")
a = np.arange(0, 2 * np.pi, STEP / 300)
ring = np.column_stack([300 * np.cos(a), np.full(len(a), 100.0), 300 * np.sin(a)])
plain = 2 * np.pi * 300
near, far = (tv.game_length(ring + [d, 0, d]).sum() / plain for d in (0, 14000))
check(abs(near - 1) < 0.002, f"near the origin, that of the line (x {near:.4f})")
check(1.01 < far < 1.5, f"14 km from it on both axes, a metre counts for more (x {far:.4f})")
# a road that goes out to 15 km and comes back: the points of the file are not those of the plain length
x = np.r_[np.arange(0, 15000, STEP), np.arange(15000, 0, -STEP)]
y = np.where(np.arange(len(x)) < len(x) // 2, 0.0, 10.0) + x * 0.7
out = dict(xy=np.column_stack([x, y]), z=np.full(len(x), 100.0))
q = len(x) // 4
two = [dict(pos=np.array([x[q], y[q] + 9, 104.0]), a=0, b=q), dict(pos=np.array([x[q], y[q] + 9, 104.0]), a=q, b=len(x))]
ini = configparser.ConfigParser()
ini.read_string(tv.ini(two, out, lambda x, y: (x, -y)))
at = float(ini["CAMERA_0"]["OUT_POINT"])
check(at < 0.2499, f"a quarter of a road that starts at the origin is at {at:.4f} of the line, not at 0.25")

print("ALL OK" if not bad else f"{bad} FAILED")
sys.exit(bool(bad))
