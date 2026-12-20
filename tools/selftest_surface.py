"""Checks the bumpiness levels of the roads (surface.py, SURFACE_OVERRIDES) on invented roads, with no build.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_surface.py
  1. the level by default of each class and width;
  2. an override acts on one road only, level=None gives the default back, and a wrong level is refused;
  3. without overrides nothing changes; with one, only its stretch and its transitions do;
  4. no step where the level changes: the surface of a road with every level in a row is as smooth there as elsewhere;
  5. each level is rougher than the one before, level 0 is flat and has no pothole, and the number of potholes is right;
  6. the edge of the verge (rows every 2 m) follows the edge of the carriageway (every 1 m);
  7. the mesh of a very bad road has rows on its potholes, and that of the other levels is the usual one;
  8. lines worn on level 5 and none on level 6, no cat's eyes from level 4 on, and the pieces of carriageway meet exactly.
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

os.environ["ASSETTOMAPPER_MAP"] = "testbed"          # only for the imports: nothing of the map is read or written

import numpy as np

import mapcfg as M
import surface as S

bad = 0
O = np.array([M.WIN["x0"], M.WIN["y0"]], float)


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def road(i, length, y=0.0, cls="secondary", w=7.0, x0=0.0):
    s = np.arange(0, length + 1, 2.0)
    return SimpleNamespace(id=i, cls=cls, xy=np.column_stack([x0 + s, np.full(len(s), y)]), s=s, hw=w / 2, hw_raw=np.full(len(s), w / 2),
                           zover=None, ends=[0, 1])


def prepared(strokes, over):
    M.C.SURFACE_OVERRIDES = over
    S.prepare(strokes, {0: (-1e5, 0.0), 1: (1e5, 0.0)})          # nodes far away: no fading
    return strokes


def z(st, s=None, offs=None):
    s = np.arange(0, st.s[-1], 1.0) if s is None else s
    offs = S.columns(st.hw) if offs is None else offs
    return S.displacement(st, s, offs, np.ones(len(s)))


def ov(a, b, level, y=0.0):
    return dict(road="X", frm=(O[0] + a, O[1] + y), to=(O[0] + b, O[1] + y), level=level)


def main():
    print("1. defaults by class and width")
    want = {"primary": (2, 1, 1, 0), "secondary": (3, 2, 2, 1), "tertiary": (3, 3, 2, 2)}
    got = {c: tuple(int(v) for v in S.default_levels(c, np.array([5.0, 5.5, 6.5, 8.0]) / 2)) for c in want}
    check(got == want, f"{got}")
    check(all(int(S.default_levels("secondary", w / 2)) == v for w, v in ((5.4, 3), (6.4, 2), (7.9, 2), (12, 1))), "inside the bands")

    print("2. overrides")
    xys = [np.column_stack([np.arange(0, 1000, 2.0), np.zeros(500)]), np.column_stack([np.full(500, 300.0), np.arange(0, 1000, 2.0)])]
    hws = [np.full(500, 3.5)] * 2
    run = lambda o: S.resolve_levels(xys, ["secondary"] * 2, hws, o, O)      # noqa: E731
    res, sp = run([ov(280, 340, 5)])
    check((res[0][0] == 5).sum() == 31 and (res[1][0] == 2).all(), "a short one across a junction acts on its road only")
    res, sp = run([ov(100, 500, 5), ov(200, 300, None), ov(100, 500, 4, y=2000)])
    check(res[0][0][125] == 2 and res[0][0][75] == 5 and sp[2] is None, "level=None goes back to the default; far from every road: ignored")
    for v in (7, -1, "rough", True):
        try:
            run([ov(0, 100, v)])
            check(False, f"level={v!r} accepted")
        except ValueError:
            check(True, f"level={v!r} refused")

    print("3. only the stretch of an override changes")
    a, = prepared([road(1, 3000)], [])
    b, = prepared([road(1, 3000)], [ov(1000, 1500, 6)])
    d = np.abs(z(a) - z(b)).max(1)
    check(d[:980].max() == 0 and d[1520:].max() == 0 and d[1050:1450].max() > 0.02, f"same outside (max {max(d[:980].max(), d[1520:].max()):.1e} m)")

    print("4. no steps between levels")
    n = len(S.LEVELS)
    order = [0, 6, 1, 5, 2, 4, 3]
    st, = prepared([road(2, 400.0 * n)], [ov(400 * i, 400 * (i + 1), v) for i, v in enumerate(order)])
    check(set(np.round(st.surf_lv[100::200]).astype(int)) == set(range(n)), "every level is there")
    st.surf_holes = np.zeros((0, 4))
    s = np.arange(0, st.s[-1], 0.5)
    step = np.abs(np.diff(z(st, s), axis=0)).max(1)
    near = np.min(np.abs(s[:-1, None] - 400.0 * np.arange(1, n)), axis=1) < 20
    check(step[near].max() <= step[~near].max(), f"largest change in 0.5 m: {step[near].max() * 1000:.1f} mm at the changes, {step[~near].max() * 1000:.1f} mm elsewhere")

    print("5. each level")
    rms, holes = [], []
    for v in range(n):
        q, = prepared([road(10, 10000)], [ov(0, 10000, v)])
        holes.append(len(q.surf_holes) / 10)
        rms.append(float(np.diff(z(q, q.s, np.array([q.hw / 2 + S.WHEEL]))[:, 0], 2).std()))
    check(rms[0] == 0 and holes[0] == 0, "level 0: flat, no potholes")
    check(all(p < q for p, q in zip(rms, rms[1:])), "rougher and rougher: " + " ".join(f"{v * 1000:.1f}" for v in rms))
    exp = [p["holes"] for p in S.LEVELS]
    check(all(abs(h - e) <= 4 * np.sqrt(max(e, 0.1) / 10) for h, e in zip(holes, exp)), f"potholes per km {holes}, expected {exp}")

    print("6. verge and carriageway")
    st, = prepared([road(3, 2000)], [ov(0, 2000, 6)])
    e = np.array([st.hw])
    fine, rows = z(st, np.arange(0, 2000, 1.0), e)[:, 0], z(st, st.s, e)[:, 0]
    gap = np.abs(fine - np.interp(np.arange(0, 2000, 1.0), st.s, rows)).max()
    check(gap < 1e-6, f"largest gap at level 6, with potholes: {gap * 1000:.3f} mm")
    print("7. rows of the mesh")
    q, = prepared([road(4, 600)], [ov(0, 600, 4)])
    check(np.array_equal(S.mesh_rows(q, q.s), np.arange(0, len(q.s) - 1 + 1e-9, 0.5)), "level 4: every 1 m")
    uu = S.mesh_rows(st, st.s)
    rows = np.interp(uu, np.arange(len(st.s)), st.s)
    far = np.abs(st.surf_holes[:, None, 0] - rows[None]).min(1)
    check(np.isin(np.arange(len(st.s)), uu).all() and np.diff(rows).min() > 0.1 and far.max() < 0.121,
          f"level 6: {len(st.surf_holes)} potholes, the centre at most {far.max():.2f} m from a row; rows at least {np.diff(rows).min():.2f} m apart")
    print("8. lines and cat's eyes")
    st, = prepared([road(5, 400.0 * n)], [ov(400 * i, 400 * (i + 1), i) for i in range(n)])
    mids = 200 + 400.0 * np.arange(n)
    check(list(S.paint(st, mids)) == [0] * 5 + [1, 2], "painted up to level 4, worn on 5, none on 6")
    check(list(S.has_studs(st, mids)) == [True] * 4 + [False] * 3, "cat's eyes up to level 3")
    cells = sum((m[:-1] & m[1:]).astype(int) for m in (S.paint_rows(st, k) for k in (S.PAINTED, S.WORN, S.BARE)))
    check((cells == 1).all(), "each stretch between two rows is in one piece only")
    print("FAILED" if bad else "all ok")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
