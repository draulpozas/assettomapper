"""Checks that no ray of AC for the AI line falls on an edge between two triangles of the road (layouts.fit_to_road), on an
invented ring road, without a map or a build (a few seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_ai_seams.py
  1. on a straight with a row of the mesh every metre and the AI points every 4 m, the point and its two side rays are on the same
     row before the fit;
  2. after it none is on an edge, all have asphalt under them, and the line has moved less than half a metre and hardly turned;
  3. a line that is already off the edges does not change;
  4. a point that cannot leave them is reported.
"""
from __future__ import annotations

import sys

import numpy as np

sys.argv = [sys.argv[0], "--map", "testbed"]          # any map: nothing of it is read

import layouts as lay                                 # noqa: E402
from meshutil import strip_tris                       # noqa: E402

bad = 0
HW, SIDE = 3.5, 80.0
COLS = np.array([-HW, -2.8, -2.45, -2.1, -1.4, -1.05, -0.7, -0.15, 0.0, 0.15, 0.7, 1.05, 1.4, 2.1, 2.45, 2.8, HW])


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def straight(a, t, length):
    """Triangles of a straight road from a in the direction t: a row of vertices every metre."""
    rows = np.arange(0, length + 0.5, 1.0); left = np.array([-t[1], t[0]])
    xy = a + rows[:, None, None] * t + COLS[None, :, None] * left
    P = np.concatenate([xy, np.zeros((len(rows), len(COLS), 1))], axis=2).reshape(-1, 3)
    return P[strip_tris(len(rows), len(COLS))]


def ring():
    """Square ring of four straights: its triangles, the points of the AI line on the rows, and the straight of each point."""
    corners = np.array([(0, 0), (SIDE, 0), (SIDE, SIDE), (0, SIDE)], float)
    tri, pts, part = [], [], []
    for k, a in enumerate(corners):
        t = (corners[(k + 1) % 4] - a) / SIDE; right = np.array([t[1], -t[0]])
        tri.append(straight(a - 6 * t, t, SIDE + 12))
        s = np.arange(4.0, SIDE - 3.9, 4.0)
        pts.append(a + s[:, None] * t + right * HW / 2); part += [k] * len(s)
    P = np.vstack(pts); n = len(P)
    return np.concatenate(tri), dict(xy=P, z=np.zeros(n), hw=np.full(n, HW), cls=["tertiary"] * n), np.array(part)


def on_seam(cover, P):
    """(n, 3): whether the point and its two side rays are on an edge."""
    d = P - np.roll(P, 1, 0); perp = np.column_stack([-d[:, 1], d[:, 0]]) / np.linalg.norm(d, axis=1)[:, None]
    return np.array([[not cover.off_seam(P[i] + e * perp[i], 0.0) for e in (0.0, 0.6, -0.6)] for i in range(len(P))])


def heading(P):
    d = np.diff(P, axis=0)
    return np.degrees(np.arctan2(d[:, 1], d[:, 0]))


print("1. straights with the points on the rows")
tri, lp, part = ring()
cover = lay.RoadCover(tri)
P0 = lp["xy"].copy()
n_all = int(on_seam(cover, P0).all(1).sum())
check(n_all > 0.8 * len(P0), f"the three rays on the same row in {n_all} of {len(P0)} points")

print("2. after the fit")
_moved, _trimmed, fail = lay.fit_to_road(lp, cover)
check(not on_seam(cover, lp["xy"]).any() and lp["seams"][1] == [], f"no ray on an edge ({lp['seams'][0]} points moved)")
check(fail == 0, "all with asphalt under them")
far = np.linalg.norm(lp["xy"] - P0, axis=1).max()
check(far < 0.5, f"moved {far * 100:.0f} cm at most")
turn = (np.abs((heading(lp["xy"]) - heading(P0) + 180) % 360 - 180))[part[1:] == part[:-1]].max()
check(turn < 3.0, f"turned {turn:.1f} degrees at most on the straights")

print("3. a line already off the edges")
P, Z = lp["xy"].copy(), lp["z"].copy()
moved, still = lay._leave_seams(cover, P, Z)
check(moved == 0 and not still and np.array_equal(P, lp["xy"]), "it does not move")

print("4. a point that cannot leave them")
gap, lay.SEAM_GAP = lay.SEAM_GAP, 10.0                 # no triangle is that large
moved, still = lay._leave_seams(cover, P, Z)
lay.SEAM_GAP = gap
check(moved == 0 and len(still) == len(P) and np.array_equal(P, lp["xy"]), f"{len(still)} of {len(P)} reported, none moved")

print("\nALL OK" if not bad else f"\n{bad} FAILED")
sys.exit(bool(bad))
