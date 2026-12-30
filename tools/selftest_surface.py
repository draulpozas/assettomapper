"""Checks the bumpiness levels of the roads (surface.py, SURFACE_OVERRIDES) on invented roads, with no build.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_surface.py
  1. the level by default of each class and width;
  2. an override acts on one road only, level=None gives the default back, and a wrong level is refused;
  3. without overrides nothing changes; with one, only its stretch and its transitions do;
  4. no step where the level changes: the surface of a road with every level in a row is as smooth there as elsewhere;
  5. each level is rougher than the one before, level 0 is flat and has no pothole, and the number of potholes is right;
  6. the edge of the verge (rows every 2 m) follows the edge of the carriageway (every 1 m);
  7. the mesh of a very bad road has rows on its potholes, and that of the other levels is the usual one;
  8. lines worn on level 5 and none on level 6, no cat's eyes from level 4 on, and the pieces of carriageway meet exactly;
  9. resurfaced stretches (RESURFACED): only on levels 1 to 4, in the share, the kinds and the lengths of each level, the same on every
     run, away from junctions, bridges and AGE_OVERRIDES, whole on narrow roads, and the pieces cover each lane exactly once;
  10. one lane by hand (AGE_OVERRIDES with lane=), on the right side whichever way the road goes;
  11. the renewed lane has no potholes, cracks or patches, and those of the rest of the road stay where they were.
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
                           hwv=np.full(len(s), w / 2), keep=np.ones(len(s), bool), free=np.zeros(len(s), int), ref=f"R{i}", zover=None, ends=[0, 1])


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


def kind(st, x):
    """(kind, length, (m apart at the start, at the end)) of a stretch of st.resurfaced."""
    left, right, _b = x
    if left is None or right is None:
        a, b = left or right
        return "lane", st.s[b] - st.s[a], None
    ends = [st.s[left[k]] - st.s[right[k]] for k in (0, 1)]
    return "apart" if any(ends) else "whole", st.s[max(left[1], right[1])] - st.s[min(left[0], right[0])], ends


def once(st):
    cover = np.zeros((len(st.s) - 1, 2), int)
    for rows, side, _b in S.age_pieces(st):
        for col, sd in ((0, 1), (1, -1)):
            if side in (0, sd):
                cover[:, col] += rows[:-1] & rows[1:]
    return (cover == 1).all()


def box(p):
    """(s from, s to, o from, o to) of a decal."""
    return tuple(np.round([p[:, 0].min(), p[:, 0].max(), (-p[:, 2]).min(), (-p[:, 2]).max()], 6).tolist())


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
    print("9. resurfaced stretches")
    M.C.ROAD_AGE, M.C.AGE_OVERRIDES, M.C.RESURFACED = None, [], 1.0
    for v in range(n):
        q = prepared([road(20 + i, 10000, y=500.0 * i) for i in range(60)], [ov(0, 10000, v, y=500.0 * i) for i in range(60)])
        S.set_ages(q)
        first = [st.resurfaced for st in q]
        S.set_ages(q)
        kinds = [kind(st, x) for st in q for x in st.resurfaced]
        tot = sum(m for _k, m, _e in kinds)
        one = sum(m for k, m, _e in kinds if k == "lane")
        apart, both = sum(k == "apart" for k, *_ in kinds), sum(k != "lane" for k, *_ in kinds)
        ok = first == [st.resurfaced for st in q] and abs(tot / 600000 - S.RESURF_SHARE[v]) <= 0.2 * S.RESURF_SHARE[v]
        if tot:
            ok &= abs(one / tot - S.RESURF_LANE[v]) < 0.1 and abs(apart / both - S.RESURF_STAGGER) < 0.15
            ok &= all((40 if k == "lane" else 150) <= m <= (300 if k == "lane" else 800) for k, m, _e in kinds)
            ok &= all(10 <= abs(e) <= 80 for k, _m, ee in kinds if k == "apart" for e in ee)
        check(ok, f"level {v}: {tot / 6000:.1f} % of the length, expected {S.RESURF_SHARE[v]:.0%}"
              + (f"; one lane {one / tot:.0%} of it, expected {S.RESURF_LANE[v]:.0%}; {apart} of {both} apart" if tot else ""))
    q, = prepared([road(90, 10000)], [ov(0, 10000, 3)])
    q.surf_fade = np.where(np.abs(q.s - 5000) < 75, 0.5, 1.0)
    q.free[3500:3600] = 1
    M.C.RESURFACED, M.C.AGE_OVERRIDES = 50.0, [dict(road="X", frm=(O[0] + 1000, O[1]), to=(O[0] + 2000, O[1]), age=0.9)]
    S.set_ages([q])
    other = (q.lane_bin != q.age_bin[:, None]).any(1)
    share = other.mean()
    check(0.5 < share < 0.9 and not other[q.surf_fade < 1].any() and not other[500:1001].any() and not other[3500:3600].any(),
          f"RESURFACED = 50: {share:.0%} of the road, none at a junction, on a bridge nor on an override")
    check(once(q), "each lane between two rows is in one piece only")
    q, = prepared([road(91, 10000, w=5.4)], [ov(0, 10000, 4)])
    S.set_ages([q])
    check(q.resurfaced and all(kind(q, x)[0] == "whole" for x in q.resurfaced), f"5.4 m wide: {len(q.resurfaced)}, all of the whole width")
    M.C.RESURFACED, M.C.AGE_OVERRIDES = 0, []
    S.set_ages([q])
    check(not q.resurfaced and (q.lane_bin == q.age_bin[:, None]).all() and len(q.surf_holes) == len(q.surf_holes_all), "RESURFACED = 0: none")

    print("10. one lane by hand")
    M.C.ROAD_AGE = 0.5
    hand = lambda a, b, lane, age: dict(road="X", frm=(O[0] + a, O[1]), to=(O[0] + b, O[1]), age=age, lane=lane)      # noqa: E731
    M.C.AGE_OVERRIDES = [hand(500, 900, "right", 0), hand(1500, 1100, "right", 0.9), hand(1700, 2000, "left", "fresh"), hand(1740, 2060, "right", "fresh")]
    q, = prepared([road(92, 3000)], [ov(0, 3000, 4)])
    S.set_ages([q])
    lb = q.lane_bin
    check((lb[250:451] == (1, 0)).all() and (lb[550:751] == (2, 1)).all(), "the right lane is that of who goes from frm to to")
    check((lb[850:870] == (3, 1)).all() and (lb[870:1001] == (3, 3)).all() and (lb[1001:1031] == (1, 3)).all(), "two of them: both lanes, apart")
    check(q.renewed[250:451, 1].all() and not q.renewed[550:751].any() and once(q), "older asphalt is not renewed; one piece per place")
    for o in (hand(0, 100, "middle", 0), hand(0, 100, "left", 2), hand(0, 100, "left", "wet")):
        M.C.AGE_OVERRIDES = [o]
        try:
            S.set_ages([q])
            check(False, f"accepted: {o}")
        except ValueError as e:
            check(True, f"refused: {e}")

    print("11. potholes, cracks and patches")
    import decals
    M.C.AGE_OVERRIDES = [hand(600, 1400, "left", "fresh"), hand(2000, 2600, "left", "fresh"), hand(2040, 2540, "right", "fresh"),
                         hand(3200, 3600, "left", 1.0)]
    draw = SimpleNamespace(cells={k: [(0, 0, 1, 1)] * 4 for k in ("patch", "gator", "edge", "tar", "hole")})
    soft = SimpleNamespace(cells={k: [(0, 0, 1, 1)] * 4 for k in ("wear", "scab", "crater")})
    for v in (4, 6):
        res = []
        for over in ([], M.C.AGE_OVERRIDES):
            M.C.AGE_OVERRIDES = over
            q, = prepared([road(93, 4000)], [ov(0, 4000, v)])
            S.set_ages([q])
            s, offs = np.arange(0, 4000.5, 0.5), S.columns(q.hw)
            P = np.dstack([np.repeat(s[:, None], len(offs), 1), np.zeros((len(s), len(offs))), -np.repeat(offs[None], len(s), 0)])
            a, b, _ = decals.place(q, [(s, offs, P, np.ones(len(s)))], draw, np.random.default_rng(3), soft)
            res.append((q, {box(d[0]) for d in a + b}, z(q, s, offs)))
        (q0, d0, z0), (q1, d1, z1) = res
        touches = lambda d, a, b, lo, hi: d[1] > a and d[0] < b and d[3] > lo + 1e-9 and d[2] < hi - 1e-9        # noqa: E731
        new = [(600, 1402, 0, 9), (2000, 2602, 0, 9), (2040, 2542, -9, 0)]
        check(not any(touches(d, *r) for d in d1 for r in new) and any(touches(d, *r) for d in d0 for r in new),
              f"level {v}: none on the renewed asphalt ({len(d0)} before, {len(d1)} after)")
        far = lambda d: not any(touches(d, a - 6, b + 6, lo - 0.01, hi + 0.01) for a, b, lo, hi in new)                        # noqa: E731
        check({d for d in d0 if far(d)} == {d for d in d1 if far(d)}, f"level {v}: those of the rest are the same, also on older asphalt")
        lost = q1.surf_holes_all[S.lost_holes(q1)]
        check(len(q0.surf_holes) == len(q1.surf_holes) + len(lost) and (lost[:, 1][(lost[:, 0] > 590) & (lost[:, 0] < 1412)] > 0).all(),
              f"level {v}: {len(lost)} potholes less, none of the lane left as it was")
        base = res[1][0]
        base.surf_holes = np.zeros((0, 4))
        flat = z(base, s, offs)
        m = (s >= 600) & (s <= 1400)
        check(np.array_equal(z1[m][:, offs > 0], flat[m][:, offs > 0]) and np.array_equal(z0[s < 580], z1[s < 580])
              and not np.array_equal(z1[m][:, offs < 0], flat[m][:, offs < 0]), f"level {v}: waves and ruts as they were, without the potholes")
    print("FAILED" if bad else "all ok")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
