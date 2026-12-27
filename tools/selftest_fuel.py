"""Checks the petrol stations (fuel.py) on invented roads, without building a track (a few seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_fuel.py
  1. an outline with its canopy (building=roof) and a shop: everything in its place, no house on the canopy, the shop stays;
  2. only a point, on a slope: a typical station parallel to the road, with room to pass under the canopy everywhere;
  3. a point on a building, a turned canopy, a road with a bridge next to it, stations mapped twice, far from any road or removed;
     a corner of two roads;
  4. a low wall only above a drop;
  5. nothing solid on asphalt or in a house, never: random nets; and every mesh faces out;
  6. the files of the refuelling script, only when it is on.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from matplotlib.path import Path as MPath
from scipy.spatial import cKDTree

sys.argv = [sys.argv[0], "--map", "testbed"]          # any map: only its window is read

import fuel as F                                      # noqa: E402
import mapcfg as M                                    # noqa: E402
import viewpoints as V                                # noqa: E402

bad = 0
V.ON = False                                          # only the petrol stations


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def road(pts, grade=0.0, hw=3.5):
    pts = np.asarray(pts, float)
    s0 = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    s = np.arange(0, s0[-1], 2.0)
    xy = np.column_stack([np.interp(s, s0, pts[:, 0]), np.interp(s, s0, pts[:, 1])])
    t = np.gradient(xy, axis=0)
    t /= np.linalg.norm(t, axis=1)[:, None]
    n, z = len(s), 100 + grade * s
    return SimpleNamespace(ref="X-1", xy=xy, s=s, t=t, left=np.column_stack([-t[:, 1], t[:, 0]]), z=z, hw=hw, hwv=np.full(n, hw),
                           tree=cKDTree(xy), keep=np.ones(n, bool), free=np.zeros(n, int), no_verge=np.zeros(n, bool),
                           no_rail=np.zeros(n, bool), edge_z=lambda i, side: z[i] - 0.05)


def station(xy, ring=None, **tags):
    return dict(xy=np.asarray(xy, float), ring=None if ring is None else np.asarray(ring, float), tags=tags)


def run(strokes, found, roofs=(), houses=(), ground=100.0):
    st = F.Stations(strokes, ([*found], [np.asarray(r, float) for r in roofs]), [np.asarray(h, float) for h in houses])
    vp = V.Pads(strokes, st.outlines())
    st.bind(vp)
    g = np.arange(0, 401, 5.0)
    X, Y = np.meshgrid(g, g)
    pads, walls = vp.meshes([(0.0, 0.0, 5.0, X, Y, np.broadcast_to(ground, X.shape) + 0.0)])
    return st, vp, pads, walls, st.meshes()


def box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def solids(out):
    return [P[:4, :2] for P, _ in out["walls"]]


def faces_out(parts):
    """Every face of these boxes looks away from the middle of its box."""
    for P, T in parts:
        a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
        n = np.cross(b - a, c - a)
        if ((n * ((a + b + c) / 3 - (P.min(0) + P.max(0)) / 2)).sum(1) < -1e-6).any():
            return False
    return True


X1 = road([(20, 100), (380, 100)])
print("outline, canopy and shop")
AREA, ROOF, SHOP = box(150, 108, 212, 144), box(172, 117, 194, 129), box(175, 134, 191, 142)
st, vp, pads, walls, out = run([X1], [station((181, 126), AREA)], [ROOF], [ROOF, SHOP])
b = st.list[0]["boxes"][0]
check(len(pads) == 1 and np.allclose(b[0], (183, 123)) and np.allclose(sorted(b[2:]), (12, 22)) and abs(b[1][0]) > 0.999,
      "canopy at the place and with the size of the building=roof")
check(st.covers(ROOF) and not st.covers(SHOP), "no house on the canopy; the shop stays")
check(len(out["pumps"]) >= 4 and len(out["lamps"]) >= 4 and len(solids(out)) == 2 * len(out["islands"]) + len(out["pumps"]) + 1,
      f"{len(out['pumps'])} pumps, {len(out['lamps'])} lamps; collision on each pillar, pump and the sign")
P, _, T, _ = pads[0]
near = P[np.abs(P[:, 1] - 103.55) < 0.05]
check(len(near) > 20 and np.ptp(near[:, 0]) > 55, f"open to the road along {np.ptp(near[:, 0]):.0f} m")
check(np.allclose(P[:, 2], 99.85, atol=1e-6), "flat, 10 cm under the edge of the road, which the verge joins")
check(not walls, "no low wall on level ground")

print("a point on a slope of 8 %")
S1 = road([(20, 100), (380, 100)], 0.08)
st, vp, pads, walls, out = run([S1], [station((200, 85))])
b = st.list[0]["boxes"][0]
check(abs(b[1][0]) > 0.999 and np.linalg.norm(b[0] - (200, 85)) < 6, "typical canopy parallel to the road, by the point")
g = F._grid(*b)
low = min(P[:, 2].min() for m, P, U, T in out["parts"] if m == "fuel_sign" and len(P) == 16)    # the edge of the canopy
check((low - vp.z_at(st.list[0]["pad"], g)).min() >= F.CLEAR - 0.01, "4.7 m of room under all of it")
feet = np.array(out["pumps"])
check(np.abs(feet[:, 2] - vp.z_at(st.list[0]["pad"], feet[:, :2])).max() < 1e-6 and np.ptp(feet[:, 2]) > 0.2, "each pump at the height of its ground")
isl = out["islands"][0][0]
check(np.abs(isl[:, 2] - vp.z_at(st.list[0]["pad"], isl[:, :2])).max() < 0.31, "the islands follow the slope")

print("other cases")
HOUSE = box(190, 107, 212, 120)
st, *_, out = run([X1], [station((201, 113))], houses=[HOUSE])
hit = any(MPath(HOUSE + HOUSE[:1]).contains_points(F._grid(*s["boxes"][0])).any() for s in st.list)
check(len(st.list) == 1 and not hit and not st.covers(HOUSE), "a point on the shop: the canopy goes next to it")
c, s_ = np.cos(np.radians(35)), np.sin(np.radians(35))
turned = np.array([(-10, -5), (10, -5), (10, 5), (-10, 5)]) @ np.array([[c, s_], [-s_, c]]) + (200, 122)
st, *_ = run([X1], [station((200, 122))], [turned])
check(abs(st.list[0]["boxes"][0][1] @ (c, s_)) > 0.999, "a canopy turned 35 degrees keeps its place")
c, s_ = np.cos(np.radians(8)), np.sin(np.radians(8))
turned = np.array([(-10, -5), (10, -5), (10, 5), (-10, 5)]) @ np.array([[c, s_], [-s_, c]]) + (200, 122)
st, *_ = run([X1], [station((200, 122))], [turned])
check(abs(st.list[0]["boxes"][0][1][0]) > 0.9999, "one turned 8 degrees goes parallel to the road")
B1 = road([(20, 100), (380, 100)])
B1.no_verge[95:] = True; B1.free[95:] = 1                # a bridge from x = 210
st, vp, pads, walls, out = run([B1], [station((181, 126), AREA)], [ROOF])
check(len(st.list) == 1 and st.list[0]["pad"]["rows"].max() < 95, "next to a bridge: joined to the road only before it")
st, *_ = run([X1], [station((181, 126), AREA), station((185, 122)), station((183, 80)), station((300, 300)), station((-50, 90))])
check(len(st.list) == 2 and st.why == {"mapped twice": 1, "not next to a road": 1, "outside the map": 1},
      f"the one across the road stays: {st.summary()}")
st, vp, pads, walls, out = run([X1], [], [ROOF])
check(not st.list and not pads and not out["parts"], "a building=roof alone is nothing")

print("low walls")
X, Y = np.meshgrid(np.arange(0, 401, 5.0), np.arange(0, 401, 5.0))
st, vp, pads, walls, out = run([X1], [station((181, 126), AREA)], [ROOF], ground=np.where(Y > 146, 92.0, 100.0))
check(len(walls) >= 1 and all(w[2][:, 1].min() > 140 for w in walls), "only on the side above a drop of 8 m")

print("corner of two roads")
A, B = road([(160, 104), (160, 164)]), road([(20, 100), (380, 100)])
st, vp, pads, walls, out = run([A, B], [station((187, 132), box(167, 104.5, 207, 160))])
s = st.list[0]
sign = [P for m, P, U, T in out["parts"] if m == "fuel_sign" and np.ptp(P[:, 2]) > 5]
check(s["st"] is A and s["pad"]["st"] is B and len(sign) == 1 and abs(sign[0][:, 1].mean() - 100) < 9,
      "nearest to one road, with its ground on the other: the sign is by the road of its ground")
A, B = road([(150, 20), (150, 380)]), road([(152, 160), (290, 80)])
st, vp, pads, walls, out = run([B, A], [station((165, 118))])
check(len(st.list) == 1 and st.list[0]["pad"]["st"] is st.list[0]["st"], "only a point: its ground is on the road that it was made for")

print("random nets")
rng = np.random.default_rng(11)
n = on_road = in_house = pumps = 0
out_ok = True
for case in range(60):
    sts = []
    for k in range(rng.integers(1, 4)):
        a = rng.uniform(0, 2 * np.pi) + np.cumsum(np.repeat(rng.normal(0, 0.012, 10), 20))
        p = np.cumsum(2 * np.column_stack([np.cos(a), np.sin(a)]), axis=0)
        sts.append(road(p - p[100] + 200 + rng.uniform(-40, 40, 2) * (k > 0), rng.uniform(-0.08, 0.08), rng.uniform(2.5, 5)))
    houses = [F._rect(200 + rng.uniform(-60, 60, 2), np.array([1.0, 0.0]), *rng.uniform(6, 16, 2)) for _ in range(6)]
    xy = 200 + rng.uniform(-30, 30, 2)
    ring = F._rect(xy, np.array([np.cos(case), np.sin(case)]), *rng.uniform(25, 60, 2)) if case % 2 else None
    roof = [F._rect(xy + rng.uniform(-6, 6, 2), np.array([np.cos(case), np.sin(case)]), 18, 10)] if case % 3 else []
    st, vp, pads, walls, out = run(sts, [station(xy, ring)], roof, houses)
    n += len(st.list); pumps += len(out["pumps"])
    for q in solids(out):
        g = np.vstack([q[0] + i * (q[1] - q[0]) + j * (q[3] - q[0]) for i in np.linspace(0, 1, 5) for j in np.linspace(0, 1, 5)])
        for o in sts:                                    # with the mesh of the road, not with the distances that fuel.py uses
            l, r = o.xy + o.hwv[:, None] * o.left, o.xy - o.hwv[:, None] * o.left
            for i in np.flatnonzero(np.linalg.norm(o.xy - g[0], axis=1) < 12):
                if i + 1 < len(l):
                    on_road += MPath([l[i], l[i + 1], r[i + 1], r[i], l[i]]).contains_points(g).any()
        in_house += any(MPath(np.vstack([h, h[:1]])).contains_points(g).any() for h in houses if not st.covers(h))
    out_ok &= faces_out(out["walls"]) and faces_out([(P, T) for P, _, T in out["islands"] + out["lamps"]])
    out_ok &= faces_out([(P, T) for _, P, _, T in out["parts"]])
check(n > 30 and pumps > 60, f"{n} stations, {pumps} pumps in 60 nets")
check(on_road == 0 and in_house == 0, f"solid things on asphalt: {on_road}; in a house: {in_house}")
check(out_ok, "every face looks out")

print("refuelling")
plain = "[SURFACE_0]\nKEY=ROAD\nWAV_PITCH=0\n\n[SURFACE_1]\nKEY=GRASS\nWAV_PITCH=0\n"
tmp = Path(tempfile.mkdtemp())
M.BUILD = tmp
(tmp / F.POINTS).write_text(json.dumps([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]), encoding="utf-8")
F._F = {}
check(F.surfaces(plain) == plain and F.write_script(tmp) == "" and not (tmp / F.SCRIPT).exists(), "off: nothing changes")
F._F = dict(refuel=True)
text, sec = F.surfaces(plain), F.write_script(tmp)
check(text.count("extended-0") == 1 and "ALLOW_TRACK_SCRIPTS=1" in text and F.SCRIPT in sec, "on: extended physics, permission and script")
lua = (tmp / F.SCRIPT).read_text(encoding="utf-8")
check(lua.count("vec3(") == 2 and "%%" not in lua and "%.0f" in lua, "the script has the pumps of the track")

print("ALL OK" if not bad else f"{bad} FAILED")
sys.exit(bool(bad))
