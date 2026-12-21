"""Checks the stone guardrails (stone_rails.py) on invented roads, without building a track (a few seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_stone_rails.py
  1. where they stand: width, bumpiness level, drop of the terrain and minimum length, each on both sides of its limit, and
     only on the side of the drop;
  2. short gaps are joined, no scraps of stone or metal are left, and never stone where there is no guardrail;
  3. metal and stone together cover the whole guardrail, without a hole between them;
  4. the blocks: off the asphalt, closed (every face looks outwards), of the right height, the same in each build;
  5. the collision goes along the whole stretch; no edge posts in the stone;
  6. STONE_GUARDRAILS = None, its options and a wrong one; the texture is seamless.
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

import numpy as np

sys.argv = [sys.argv[0], "--map", "testbed"]          # any map: nothing of it is read

import mapcfg as M                                    # noqa: E402
import road_props as rp                               # noqa: E402
import stone_rails as sr                              # noqa: E402

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def road(length=1000.0, width=5.5, level=3.0, radius=None):
    """Level road at a height of 100 m, along x or on a circle turning left. width, level: number or f(s)."""
    s = np.arange(0.0, length + 1, 2.0)
    val = lambda v: np.asarray(v(s) if callable(v) else np.full(len(s), v), float)
    if radius:
        a = s / radius
        xy, t = radius * np.column_stack([np.sin(a), 1 - np.cos(a)]), np.column_stack([np.cos(a), np.sin(a)])
    else:
        xy, t = np.column_stack([s, np.zeros(len(s))]), np.tile([1.0, 0.0], (len(s), 1))
    hw = val(width) / 2
    return SimpleNamespace(xy=xy, s=s, t=t, left=np.column_stack([-t[:, 1], t[:, 0]]), hwv=hw, hw_raw=hw, surf_lv=val(level),
                           k=np.full(len(s), 1 / radius if radius else 0.0), keep=np.ones(len(s), bool),
                           edge_z=lambda idx, side: np.full(np.shape(idx), 100.0))


def hill(drop, steep=1.0):
    """Terrain that falls to the right (y < 0) of the road with that slope, down to `drop` m (number or f(x)) below it."""
    return lambda x, y: 100.0 - np.clip((-y - 3.0) * steep, 0, drop(x) if callable(drop) else drop)


def run(st, ground, rail=None, **cfg):
    M.C.STONE_GUARDRAILS = cfg
    sides = rp.guardrail_sides(st, ground, ground)
    if rail is not None:
        sides = {k: v & rail for k, v in sides.items()}
    return sides, sr.choose(st, sides, ground, sr.options())


L = lambda x, y: (np.asarray(x) - 500.0, 500.0 - np.asarray(y))
km = lambda m: float(m.sum() * 2)

print("1. where they stand")
sides, stone = run(road(), hill(40))
check(km(sides[-1]) > 990 and (stone[-1] == sides[-1]).all(), "narrow, worn, 40 m of drop: all of stone")
check(not stone[1].any(), "nothing on the side of the hill")
for name, st, g, want in (("6.4 m wide", road(width=6.4), 40, True), ("6.5 m wide", road(width=6.5), 40, False),
                          ("level 2", road(level=2), 40, True), ("level 1", road(level=1), 40, False),
                          ("32 m of drop", road(), 32, True), ("28 m of drop", road(), 28, False),
                          ("stretch of 240 m", road(240), 40, True), ("stretch of 180 m", road(180), 40, False)):
    sides, stone = run(st, hill(g))
    check(sides[-1].any() and stone[-1].any() == want, f"{name}: {'stone' if want else 'metal'}")
_, stone = run(road(), hill(40, steep=0.55))
check(stone[-1].all(), "a slope of 55 %: 30 m are reached within the 60 m")
_, stone = run(road(), hill(40, steep=0.45))
check(not stone[-1].any(), "a slope of 45 %: they are not")

print("2. joins and scraps")
_, stone = run(road(width=lambda s: np.where((s > 400) & (s < 440), 7.0, 5.5)), hill(40))
check(stone[-1].all(), "40 m too wide in the middle: joined")
sides, stone = run(road(width=lambda s: np.where((s > 400) & (s < 500), 7.0, 5.5)), hill(40))
check(len(rp._runs(stone[-1], 2)) == 2 and 80 < km(sides[-1] & ~stone[-1]) < 110, "100 m too wide: metal there")
sides, stone = run(road(width=lambda s: np.where(s > 970, 7.0, 5.5)), hill(40))
check((stone[-1] == sides[-1]).all(), "a scrap of 30 m of metal at the end of the guardrail: stone")
s = road().s
cut = ~((s > 480) & (s < 520))
sides, stone = run(road(), hill(40), rail=cut)
check(not (stone[-1] & ~sides[-1]).any() and stone[-1][cut].all(), "a junction cuts the guardrail: no stone in the gap")

print("3. no hole between metal and stone")
st = road(width=lambda s: np.where(s > 500, 7.0, 5.5))
sides, stone = run(st, hill(40))
met = sr.metal(sides, stone)
check(((met[-1] | stone[-1]) == sides[-1]).all() and (met[-1] & stone[-1]).sum() == 1, "they share one row")
check(not any((m & ~sides[k]).any() for k, m in met.items()), "no metal outside the guardrail")

print("4. blocks")
for name, st in (("straight", road(600)), ("inside of a bend of 20 m", road(60, radius=20.0)),
                 ("outside of a bend of 20 m", road(60, radius=20.0))):
    side = 1 if "inside" in name else -1
    m = {side: np.ones(len(st.s), bool)}
    bl, wl = sr.meshes(st, m, L)
    P = np.vstack([p for p, _, _ in bl])
    x, y = P[:, 0] + 500.0, 500.0 - P[:, 2]
    lat = np.min(np.hypot(x[:, None] - st.xy[:, 0], y[:, None] - st.xy[:, 1]), axis=1)
    check(lat.min() > 2.75 + 0.4, f"{name}: {lat.min() - 2.75:.2f} m from the asphalt")
    top = np.array([p[:, 1].max() - 99.95 for p, _, _ in bl])
    check(top.min() > 0.41 and top.max() < 0.69, f"{name}: height {top.min():.2f} to {top.max():.2f} m")
    ln = np.array([np.linalg.norm(np.ptp(p[:, [0, 2]], axis=0)) for p, _, _ in bl])
    check(ln.max() < 2.2, f"{name}: {len(bl)} blocks, up to {ln.max():.1f} m")
    out = []
    for p, _, t in bl:
        n = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
        out.append(((p[t].mean(1) - p.mean(0)) * n).sum(1).min())
    check(min(out) > 0, f"{name}: every face looks outwards")
    W = np.vstack([p for p, _, _ in wl])
    check(abs(np.ptp(W[:, 1]) - 1.4) < 1e-6 and len(wl) == int(np.ceil((len(st.s) - 1) / 150)), f"{name}: collision, {len(wl)} pieces")
st = road(600)
m = {-1: np.ones(len(st.s), bool)}
a, b = sr.meshes(st, m, L)[0], sr.meshes(st, m, L)[0]
check(all((p[0] == q[0]).all() and (p[1] == q[1]).all() for p, q in zip(a, b)), "the same blocks in each build")
x = np.sort([(p[:, 0].min(), p[:, 0].max()) for p, _, _ in a], axis=0)
gap = x[1:, 0] - x[:-1, 1]
check(gap.min() > 0.1 and gap.max() < 1.02 and (gap > 0.58).sum() > 20, f"joints and openings: {gap.min():.2f} to {gap.max():.2f} m")
check(x[0, 0] < -499.9 and x[-1, 1] > 99.4, "from one end of the stretch to the other")

print("5. edge posts")
posts = lambda skip: rp.delineators(st, L, skip=skip)
check(len(posts({1: m[-1] & False, -1: m[-1]})) * 2 == len(posts(None)), "none on the side of the stone")

print("6. options and texture")
M.C.STONE_GUARDRAILS = None
sides = rp.guardrail_sides(road(), hill(40), hill(40))
check(sr.options() is None and not sr.choose(road(), sides, hill(40), sr.options())[-1].any(), "None: metal everywhere")
check(not run(road(), hill(40), drop=50)[1][-1].any() and run(road(width=7.0), hill(40), width=7.5)[1][-1].all(), "drop and width")
check(run(road(180), hill(40), min_len=100)[1][-1].all() and not run(road(), hill(40, 0.6), reach=40)[1][-1].any(), "min_len and reach")
try:
    run(road(), hill(40), depth=3)
    check(False, "a wrong option is an error")
except ValueError as e:
    check("depth" in str(e), "a wrong option is an error")
T = sr.texture(512).astype(float)
step = np.abs(np.diff(T, axis=0)).mean()
check(np.abs(T[0] - T[-1]).mean() < 1.3 * step and np.abs(T[:, 0] - T[:, -1]).mean() < 1.3 * step, "the texture has no seam")

print("ALL OK" if not bad else f"{bad} FAILED")
sys.exit(bool(bad))
