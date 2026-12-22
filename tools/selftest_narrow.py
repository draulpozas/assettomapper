"""Checks the P-17 narrowing warning (narrow_signs.py) on invented roads, without building a track or downloading anything
(a few seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_narrow.py
  1. a road that narrows by 1 m in the direction of travel: one sign 500 m before it, only in that direction;
  2. a narrowing of 20 cm (under the minimum) gets none; one of 40 cm does; two steps that add up to more than 30 cm within
     the window count as one;
  3. no sign inside a town (the sign or the narrowing), where the road has less than 500 m behind the narrowing, or on a junction;
  4. NARROWING_SIGNS = None / advance / min_drop; roads without widths (no hwv) are ignored;
  5. the piece is in the sign atlas.
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

import numpy as np
from scipy.spatial import cKDTree

sys.argv = [sys.argv[0], "--map", "testbed"]          # any map: nothing of it is read

import mapcfg as M                                    # noqa: E402
import narrow_signs as ns                             # noqa: E402
import sign_art as art                                # noqa: E402

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def road(L, steps, w0=7.0, taper=40.0):
    """Road along x with the total width w0 and steps = [(s, new total width)] with a linear transition of taper m."""
    s = np.r_[np.arange(0.0, L, 2.0), L]
    w = np.full(len(s), w0)
    for a, wn in steps:
        w = np.where(s >= a, np.where(s >= a + taper, wn, w + (wn - w) * (s - a) / taper), w)
    xy = np.column_stack([s, np.zeros(len(s))])
    return SimpleNamespace(xy=xy, s=s, hwv=w / 2, cls="secondary", ref="X-1", tree=cKDTree(xy), keep=np.ones(len(s), bool))


def run(rd, town=None, cfg=None):
    town_of = {id(rd): np.full(len(rd.xy), "", object)}
    for a, b in (town or []):
        town_of[id(rd)][(rd.s >= a) & (rd.s <= b)] = "Villa"
    M.C.NARROWING_SIGNS = cfg if cfg is not None else {}
    log = []
    out = ns.signs([rd], town_of, log=log.append)
    return sorted((x["key"], x["dir"], round(float(rd.s[x["i"]]))) for x in out)


print("1. a narrowing of 1 m")
r = road(3000.0, [(2000.0, 6.0)])
got = run(r)
check(got == [("narrow", 1, 1520)], f"one sign 500 m before it (halfway down its transition), in the direction it narrows {got}")
got = run(road(3000.0, [(1000.0, 8.0)], w0=7.0))
check(got == [("narrow", -1, 1520)], f"the other way: a widening is a narrowing for the opposite direction {got}")

print("2. minimum")
check(run(road(3000.0, [(2000.0, 6.8)])) == [], "20 cm: none")
check(len(run(road(3000.0, [(2000.0, 6.6)]))) == 1, "40 cm: one")
check(len(run(road(3000.0, [(2000.0, 6.8), (2060.0, 6.5)]))) == 1, "two steps (20 + 30 cm) close together: one sign")
check(len(run(road(5000.0, [(2000.0, 6.0), (3500.0, 5.0)]))) == 2, "two narrowings 1.5 km apart: two signs")

print("3. where there is none")
check(run(road(3000.0, [(2000.0, 6.0)]), town=[(1400.0, 1600.0)]) == [], "sign in a town")
check(run(road(3000.0, [(2000.0, 6.0)]), town=[(1950.0, 2100.0)]) == [], "narrowing in a town")
check(run(road(3000.0, [(300.0, 6.0)])) == [], "less than 500 m of road before it")
rj = road(3000.0, [(2000.0, 6.0)])
rj.keep[(rj.s > 1480) & (rj.s < 1560)] = False
check(run(rj) == [], "on a junction")

print("4. config")
M.C.NARROWING_SIGNS = None
check(ns.options() is None, "NARROWING_SIGNS = None: off")
check(run(road(3000.0, [(2000.0, 6.0)]), cfg=dict(advance=300)) == [("narrow", 1, 1720)], "advance=300")
check(run(road(3000.0, [(2000.0, 6.8)]), cfg=dict(min_drop=0.1)) == [("narrow", 1, 1520)], "min_drop=0.1")
nw = road(3000.0, [(2000.0, 6.0)])
del nw.hwv
check(run(nw) == [], "a road without widths is ignored")

print("5. atlas")
A = art.draw_atlas({"narrow:es"})
check("narrow:es" in A.cells and A.size["narrow:es"][0] > 0, "the P-17 is in the atlas")
print("all checks passed" if not bad else f"{bad} FAILED")
sys.exit(1 if bad else 0)
