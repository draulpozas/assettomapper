"""Checks the speed camera warning signs (speed_cameras.py) on an invented road, without building a track
or downloading anything (a few seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_speedcams.py
  1. a fixed camera: a sign of its limit 1 km before it in each direction, and none where the road has no km before it,
     inside a town or in a country without these signs;
  2. the R-301 number: the limit of OSM rounded to 10; without it 90 on a primary road and 70 on another;
  3. a section: one sign in the direction from `from` to `to`, with the length of the section (none if the road has
     no km before `from`), and the texts of the S-810 panel;
  4. cameras that are not on a road of the map, two cameras for the two directions at one spot (one sign each way);
  5. the pieces are in the sign atlas.
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

import numpy as np
from scipy.spatial import cKDTree

sys.argv = [sys.argv[0], "--map", "testbed"]          # any map: nothing of it is read

import sign_art as art                                # noqa: E402
import sign_text                                      # noqa: E402
import signs as sg                                    # noqa: E402
import speed_cameras as sc                            # noqa: E402

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def road(L, cls="primary", y=0.0):
    s = np.r_[np.arange(0.0, L, 2.0), L]
    xy = np.column_stack([s, np.full(len(s), y)])
    return SimpleNamespace(xy=xy, s=s, cls=cls, ref="X-1", tree=cKDTree(xy), keep=np.ones(len(s), bool))


def run(rds, fixed, sections, town=None, country="es"):
    town_of = {id(r): np.full(len(r.xy), "", object) for r in rds}
    for (a, b) in (town or []):
        m = (rds[0].s >= a) & (rds[0].s <= b)
        town_of[id(rds[0])][m] = "Villa"
    sc.load = lambda path=None: (fixed, sections)
    log = []
    out = sc.signs(rds, town_of, lambda xy: np.array([country], object), log=log.append)
    return out, log[0] if log else ""


def where(out):
    return sorted((x["key"], x["dir"], round(float(x["st"].s[x["i"]]))) for x in out)


A = road(5000.0)
print("1. fixed camera")
out, log = run([A], [(3000.0, 2.0, 70)], [])
check(where(out) == [("radar:70", -1, 4000), ("radar:70", 1, 2000)], f"1 km before it in each direction {where(out)}")
out, _ = run([A], [(600.0, 2.0, 70)], [])
check(where(out) == [("radar:70", -1, 1600)], "near the start of the road: only the direction with 1 km of road")
out, log = run([A], [(3000.0, 2.0, 70)], [], town=[(1900, 2100)])
check(where(out) == [("radar:70", -1, 4000)] and "in a town" in log, "the sign that falls in a town is left out")
out, _ = run([A], [(3000.0, 2.0, 70)], [], country="it")
check(not out, "in a country without these signs: none")
print("2. number of the R-301")
for v, cls, want in ((None, "primary", 90), (None, "secondary", 70), (84, "primary", 80), (5, "primary", 20), (200, "primary", 120)):
    check(sc._limit(v, cls) == want, f"maxspeed {v} on a {cls} road -> {want}")
print("3. section")
sec = dict(frm=(1500.0, 0.0), to=(4500.0, 0.0), maxspeed=70)
out, _ = run([A], [], [sec])
check(where(out) == [("radar_tramo", 1, 500)] and out[0]["sub"] == ["dist:3 km"], f"{where(out)} {out[0]['sub'] if out else ''}")
back = dict(frm=(4500.0, 0.0), to=(1500.0, 0.0), maxspeed=70)
out, _ = run([A], [], [sec, back])
check(sorted((x["dir"], round(float(x["st"].s[x["i"]]))) for x in out) == [(1, 500)],
      "the reverse section starts beyond the end of the road: no sign (short)")
for m, want in ((800, "800 m"), (2200, "2,0 km"), (2300, "2,5 km"), (16000, "16 km"), (16400, "16 km"), (3400, "3 km")):
    check(sign_text.section_text(m, "es") == want, f"{m} m -> {want!r}")
print("4. off the road and repeated")
out, log = run([A], [(3000.0, 200.0, 70)], [])
check(not out and "not on a road" in log, "a camera 200 m from the road is not on it")
out, _ = run([A], [(3000.0, 2.0, 70), (3010.0, -2.0, 70)], [])
check(len(out) == 2, f"two cameras at one spot: one sign per direction ({len(out)})")
print("5. atlas")
sg.style_at = lambda xy: ["es"] * len(xy)
placed = sg.of_country(run([A], [(3000.0, 2.0, 70)], [sec])[0])
keys = [k for x in placed for k in (x["key"], *x["sub"])]
Aa = art.draw_atlas(set(keys))
check(set(Aa.size) == {"radar:es:70", "radar_tramo:es", "dist:es:3 km"}, f"with the country in their keys, they are drawn {sorted(Aa.size)}")
print("FAILED" if bad else "all ok")
sys.exit(1 if bad else 0)
