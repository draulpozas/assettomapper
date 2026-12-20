"""Checks the water (water.py) on invented data, without building a track. Takes about a minute and a half.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_water.py [--keep <folder>] [--only scene|relations|cuts|houses]
It copies maps/testbed/river.py to a temporary workspace as the map testbed_river, invents its data (synth_map.py), makes
its network and its terrain, and checks:
  1. the wide river in two outlines: same height on both sides of the joint, never up downstream, no ground above the
     sheet, continuous under the bridge, nothing at less than ROAD_GAP m from the embankment and the abutments, below the deck;
  2. the lake: flat, at the median of the DEM;
  3. variants of the same data: no centreline, centreline drawn upstream, a reservoir at the end, a dam in the middle, an
     arm that leaves and comes back, and a deck too low;
  4. the sheet of a wide river is the same as with the grid of its whole box, and a long diagonal one (a box of 20 x 20
     km, nearly all dry) takes seconds;
  5. water that OSM stores as a relation: islands, outlines in pieces, two outlines, a ring that does not close, a way that
     is also a member, a reservoir that is not full, and no connection to download them;
  6. outlines that leave the terrain: a river that comes in and goes out, a reservoir that is cut, one cut in two pieces,
     and others outside or in the sea;
  7. the footprint mask of the houses (villages.py) is the same as an image of the whole window.
--only runs one part (scene: 1 to 4): several can run at the same time.
--keep <folder> leaves the workspace there, to build the map and look at it:
    $env:ASSETTOMAPPER_WORKSPACE = "<folder>"; then terrain_tex.py, trees.py, build_track.py --map testbed_river
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
MAP = "testbed_river"
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def whole_box_sheet(fl):
    """Flow.sheet() as it was, with the grids and the distances of the whole box of the river: the reference."""
    import numpy as np
    from scipy.spatial import Delaunay

    import water

    def inside(P):
        out = np.zeros(len(P), bool)
        b = np.flatnonzero(np.all((P > fl.lo) & (P < fl.hi), axis=1))
        if len(b):
            q = P[b]
            hit = np.zeros(len(b), bool)
            for p in fl.polys:
                hit |= p["path"].contains_points(q)
            if fl.shared is not None:
                hit |= (fl.shared.query(q, distance_upper_bound=0.6)[0] < 0.6) & (fl.rtree.query(q)[0] > 0.6)
            out[b] = hit
        return out

    gap = lambda P: fl.w.gap(P, fl.low)
    G = water._grid(fl.lo, fl.hi, 10.0)
    F = water._grid(fl.lo, fl.hi, 2.5)
    F = F[inside(F)]
    g, cen, rad = gap(F)
    near = np.abs(g) < 10
    if fl.w.dam_tree is not None:
        near |= fl.w.dam_tree.query(F)[0] < 12
    F, g, cen, rad = F[near], g[near], cen[near], rad[near]
    b = np.abs(g) < 3
    v = F[b] - cen[b]
    B = cen[b] + v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9) * (rad[b] + 0.15)[:, None]
    inner = np.vstack([B[inside(B)], F[g > 1.2], G[inside(G)]])
    inner = inner[fl.rtree.query(inner)[0] > 1.5]
    eg = gap(fl.edge)[0]
    P = np.vstack([fl.edge[(np.arange(len(eg)) % 3 == 0) | (np.abs(eg) < 6)], inner])
    P = P[gap(P)[0] >= 0]
    P = P[np.sort(np.unique(np.round(P / 0.7), axis=0, return_index=True)[1])]
    tri = Delaunay(P).simplices
    cen = P[tri].mean(1)
    tri = tri[(inside(cen) | (fl.rtree.query(cen)[0] < 0.8)) & (gap(cen)[0] > 0)]
    used, inv = np.unique(tri.ravel(), return_inverse=True)
    return np.column_stack([P[used], fl.height(P[used])]), inv.reshape(-1, 3)


def same_sheet(fl):
    import numpy as np
    pos, tris = fl.sheet()
    p0, t0 = whole_box_sheet(fl)
    return np.array_equal(pos, p0) and np.array_equal(tris, t0), len(pos), len(tris)


def footprints():
    """villages._shape_mask against an image of the whole window: the same answer everywhere, also out of it."""
    import numpy as np
    from PIL import Image, ImageDraw

    import villages

    rng = np.random.default_rng(1)
    for res, ww, wh in ((1.0, 3000.0, 2000.0), (1.0, 20000.0, 700.5), (0.5, 1200.0, 900.0)):
        W, H = int(ww / res), int(wh / res)
        shapes = []
        for i in range(4000):
            cx, cy = rng.uniform(-40, ww + 40), rng.uniform(-40, wh + 40)
            if i % 10 == 9:
                r = rng.uniform(1.5, 8)
                shapes.append(("ellipse", [((cx - r) / res, (wh - cy - r) / res), ((cx + r) / res, (wh - cy + r) / res)]))
                continue
            a = np.sort(rng.uniform(0, 2 * np.pi, rng.integers(3, 9)))
            r = rng.uniform(1, 400 if i % 500 == 0 else 25, len(a))      # some bigger than a tile
            shapes.append(("polygon", [((cx + d * np.cos(q)) / res, (wh - cy - d * np.sin(q)) / res) for q, d in zip(a, r)]))
        im = Image.new("1", (W, H), 0); dr = ImageDraw.Draw(im)
        for kind, pts in shapes:
            getattr(dr, kind)(pts, fill=1)
        old = np.asarray(im, bool)
        f = villages._shape_mask(shapes, W, H, res, wh)
        # the middle of every pixel, and points anywhere around the window
        X, Y = np.meshgrid((np.arange(W) + 0.5) * res, wh - (np.arange(H) + 0.5) * res)
        x, y = rng.uniform(-300, ww + 300, 200000), rng.uniform(-300, wh + 300, 200000)
        c, r = (x / res).astype(int), ((wh - y) / res).astype(int)
        ok = (c >= 0) & (c < W) & (r >= 0) & (r < H)
        out = np.zeros(len(x), bool); out[ok] = old[r[ok], c[ok]]
        check(np.array_equal(f(X, Y), old) and np.array_equal(f(x, y), out),
              f"footprints {W} x {H} px: as the image of the whole window ({old.mean():.0%} built)")
    check(not villages._shape_mask([], 500, 500, 1.0, 500.0)(np.arange(5.0), np.arange(5.0)).any(), "no buildings: no mask")


def relations(osm, strokes, way, build, sample):
    """Lakes and rivers of data/osm/water_areas.json, west of the map, away from the roads."""
    import json

    import numpy as np

    import build_track as bt
    import mapcfg as M
    import providers.osm as F
    import water

    def ring(cx, cy, rx, ry, n=48):
        a = np.linspace(0, 2 * np.pi, n + 1)
        p = np.column_stack([cx + rx * np.cos(a), cy + ry * np.sin(a)])
        p[-1] = p[0]
        return p

    def rel(i, tags, *members):
        """members: (role, points, way id)."""
        return dict(type="relation", id=i, tags=dict(tags, type="multipolygon", natural="water"),
                    members=[dict(type="way", ref=ref, role=role, geometry=way({}, p)["geometry"]) for role, p, ref in members])

    def with_areas(areas, els, smp):
        F.WATER_AREAS.write_text(json.dumps({"elements": areas}), encoding="utf-8")
        return build(els, smp)

    def area_of(w, prefix):
        t = np.concatenate([p[t][:, :, :2] for nm, p, _, t in w.meshes() if nm.startswith(prefix)])
        a, b = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
        return np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum() / 2, t.mean(1)

    def carved(w, smp, x0, y0, n=3, res=5.0):
        tiles = []
        for tx in x0 + 250 * np.arange(n):
            for ty in y0 + 250 * np.arange(n):
                X, Y = np.meshgrid(np.arange(tx, tx + 251, res), np.arange(ty, ty + 251, res))
                tiles.append((tx, ty, res, X, Y, np.array(smp(X, Y), float)))
        w.carve(tiles)
        return bt.terrain_sampler(tiles)

    def basin(cx, cy, rx, ry, level, isl=None):
        """Flat water in an ellipse, with the ground 1:5 around it (and an island of radius isl)."""
        def smp(x, y):
            x, y = np.asarray(x, float), np.asarray(y, float)
            z = level + 0.2 * np.maximum(0, (np.hypot((x - cx) / rx, (y - cy) / ry) - 1) * min(rx, ry))
            return z if isl is None else z + 0.2 * np.maximum(0, isl[2] - np.hypot(x - isl[0], y - isl[1]))
        return smp

    cx, cy = -500.0, 400.0
    lake, island = ring(cx, cy, 200, 120), ring(cx + 60, cy, 30, 30, 24)
    pieces = [lake[:15], lake[14:31][::-1], lake[30:]]               # three ways, one of them backwards
    L = dict(water="reservoir", name="Embalse de Prueba")
    smp = basin(cx, cy, 200, 120, 610.0, (cx + 60, cy, 30))
    one = rel(1, L, ("outer", pieces[0], 11), ("inner", island, 14), ("outer", pieces[2], 13), ("outer", pieces[1], 12))
    v = with_areas([one], osm, smp)
    lk = next(k for k in v.lakes if k["name"] == L["name"])
    size, cen = area_of(v, f"WATER_lake_{next(i for i, k in enumerate(v.lakes) if k is lk)}_")
    want = water._area(lake) - water._area(island)
    named = lambda v: [k for k in v.lakes if k["name"] == L["name"]]
    check(len(named(v)) == 1 and abs(lk["level"] - 610.0) < 0.01 and len(lk["holes"]) == 1, "outline in three ways: one lake, at its level")
    check(0.98 < size / want < 1.05 and np.hypot(*(cen - [cx + 60, cy]).T).min() > 27, f"its sheet: {size / want:.1%} of the lake, none on the island")
    tz = carved(v, smp, -750.0, 250.0)
    q = water._grid(lake.min(0), lake.max(0), 3.0)
    ri = np.hypot(*(q - [cx + 60, cy]).T)
    isl, wet = ri < 22, lk["path"].contains_points(q) & (lk["rtree"].query(q)[0] > 8)
    check(np.abs(tz(*q[isl].T) - smp(*q[isl].T)).max() < 0.3 and (tz(*q[isl].T) > 610).all() and (tz(*q[wet].T) < 610).all(),
          "the island keeps its ground, and the water has none over it")
    check(not v.drop(*q[ri < 25].T).any() and v.drop(*q[wet].T).all(), "trees on the island, none in the water")
    check(abs(float(v.ground(np.array([cx + 60]), np.array([cy]))[0]) - 616.0) < 0.1, "a pier on the island stands on its ground")

    whole = way(dict(L, natural="water"), lake)
    v = with_areas([rel(1, L, ("outer", lake, whole["id"]), ("inner", island, 14))], osm + [whole], smp)
    n = named(v)
    check(len(n) == 1 and len(n[0]["holes"]) == 1, "a way that is also the outline of a relation: one lake, with its island")

    v = with_areas([rel(1, L, ("outer", pieces[0], 11), ("outer", pieces[1], 12)),
                    dict(one, id=2, tags=dict(one["tags"], type="waterway"))], osm, smp)
    check(not named(v) and sum("does not close" in s for s in v.skipped) == 1,
          "an outline that does not close is left out, with its line in the log; a route is not a lake")

    pond = ring(cx + 350, cy, 60, 60)
    both = lambda x, y: np.minimum(basin(cx, cy, 200, 120, 610.0)(x, y), basin(cx + 350, cy, 60, 60, 610.5)(x, y))
    v = with_areas([rel(1, L, ("outer", lake, 11), ("outer", pond, 12))], osm, both)
    n = [k["level"] for k in named(v)]
    check(len(n) == 2 and n[0] == n[1], "two outlines in a relation: two sheets at one level")

    # a reservoir that is not full: the DEM has the water at 610 m up to x = cx + 80 and then rises to the east shore; a river
    # comes down to it through that dry part
    def low(x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        z = np.where(x < cx + 80, 610.0, 610.0 + 0.04 * (x - cx - 80)) + 0.5 * (np.hypot(x - cx - 20, y - cy - 10) < 6)
        return np.maximum(z, basin(cx, cy, 200, 120, 610.0)(x, y))
    river = way(dict(waterway="river", name="Río"), [(cx + 500, cy), (cx + 250, cy), (cx - 100, cy)])
    v = with_areas([rel(1, L, ("outer", lake, 11))], osm + [river], low)
    lk = next(k for k in v.lakes if k["name"] == L["name"])
    q = water._grid(lake.min(0), lake.max(0), 3.0)
    q = q[water.MPath(lake).contains_points(q) & (np.abs(q[:, 1] - cy) > 15)]
    wet, dry = q[(q[:, 0] < cx + 70)], q[q[:, 0] > cx + 100]
    tz = carved(v, low, -750.0, 250.0)
    check(abs(lk["level"] - 610.0) < 0.01 and (tz(*wet[lk["rtree"].query(wet)[0] > 8].T) < 610).all()
          and np.abs(tz(*dry.T) - low(*dry.T)).max() < 0.05,
          "reservoir that is not full: water where the DEM has it (also over a lone bump), and the rest keeps its ground")
    check(not v.drop(*dry[lk["rtree"].query(dry)[0] > 3].T).any(), "with its trees")
    rv = next(i for i, r in enumerate(v.rivers) if r["name"] == "Río")
    rib = np.vstack([p for nm, p, *_ in v.meshes(tz) if nm.startswith(f"WATER_river_{rv}_")])
    end = rib[np.abs(rib[:, 0] - cx - 94) < 4][:, 2] - 610.0         # the shore is 7.5 m from the foot of the slope
    check(len(end) and 0 < end.min() and end.max() < 0.3 and abs(rib[:, 0].min() - cx - 85) < 5,
          f"its river goes on over the dry part to the water, and gets there {end.min():.2f} to {end.max():.2f} m over it")

    # wide river with an island, falling 1 m in 100 m to the south
    fall = lambda x, y: 600.0 + 0.01 * np.asarray(y, float) + 0 * np.asarray(x) + 0.5 * np.maximum(0, np.abs(np.asarray(x) - cx) - 30)
    bank = np.array([(cx - 30, 900), (cx + 30, 900), (cx + 30, -300), (cx - 30, -300), (cx - 30, 900)], float)
    isle = ring(cx + 5, 300, 10, 60, 32)
    line = way(dict(waterway="river"), [(cx, 1000), (cx, -400)])
    v = with_areas([rel(1, dict(water="river"), ("outer", bank[:3], 21), ("outer", bank[2:], 22), ("inner", isle, 23))], osm + [line], fall)
    f = next(f for f in v.flows if f.inside(np.array([[cx, 600.0]]))[0])
    size, cen = area_of(v, f"WATER_wide_{v.flows.index(f)}_")
    want = water._area(bank) - water._area(isle)
    tz = carved(v, fall, -750.0, 0.0)
    y = np.arange(250.0, 351.0, 10)
    on = np.column_stack([np.full(len(y), cx + 5), y])
    check(0.97 < size / want < 1.1 and np.hypot(*((cen - [cx + 5, 300]) / [10, 60]).T).min() > 0.8, f"wide river: {size / want:.1%} of its area, none on the island")
    check(np.abs(tz(*on.T) - fall(*on.T)).max() < 0.15 and not v.drop(*on.T).any(), "and the island keeps its ground and its trees")
    ys = np.arange(850.0, -250.0, -1.0)
    h = f.height(np.column_stack([np.full(len(ys), cx - 20), ys]))
    check(f.source == "its centreline" and np.diff(h).max() <= 1e-9 and np.abs(h - 600 - 0.01 * ys).max() < 0.3,
          "its height goes down past the island, with no step")

    M.OSM.write_text(json.dumps({"elements": [dict(line, tags=dict(waterway="river", width="60"))]}), encoding="utf-8")
    inn, out = water.mid_river(*on.T), water.mid_river(np.full(5, cx - 10), np.linspace(250, 350, 5))
    check(not inn.any() and out.all(), "trees.py: the middle of a wide river is clear, its island is not")

    # no connection: everything else is built
    def offline(tries=8):
        raise SystemExit("no connection")
    keep, invented = F.water_areas, M.data_invented
    F.WATER_AREAS.unlink()
    n = len(build(osm).lakes)                          # invented data: nothing is asked for
    F.water_areas, M.data_invented = offline, lambda: False
    try:
        check(n == len(build(osm).lakes) == 1, "without a connection: a warning, and the rest of the water")
    finally:
        F.water_areas, M.data_invented = keep, invented
        F.WATER_AREAS.write_text('{"elements": []}', encoding="utf-8")
    build(osm)


def cuts(osm, way, build):
    """Outlines that leave the terrain, at its west and north edges, away from the roads."""
    import json

    import numpy as np

    import build_track as bt
    import mapcfg as M
    import water

    x0, y0, x1, y1 = box = np.array(water._terrain_ext())
    dem = box + [-30, -30, 30, 30]
    new = lambda w: [p for p in w.lakes if p["box"] is not None]

    def closed(*p):
        return np.array([*p, p[0]], float)

    def only_inside(h):
        """The DEM h, with absurd heights outside the terrain: they cannot reach the water."""
        def smp(x, y):
            x, y = np.asarray(x, float), np.asarray(y, float)
            out = (x < dem[0]) | (x > dem[2]) | (y < dem[1]) | (y > dem[3])
            return np.where(out, 900.0, h(x, y))
        return smp

    def carved(w, smp, x, y, nx, ny):
        tiles = []
        for tx in x + 250 * np.arange(nx):
            for ty in y + 250 * np.arange(ny):
                X, Y = np.meshgrid(np.arange(tx, tx + 251, 5.0), np.arange(ty, ty + 251, 5.0))
                tiles.append((tx, ty, 5.0, X, Y, np.array(smp(X, Y), float)))
        w.carve(tiles)
        return bt.terrain_sampler(tiles), tiles

    def look(v, smp, prefix, inside, shore, area, window, what):
        """The sheets, the ground under them, and the end of both at the cut."""
        T = np.concatenate([p[t] for nm, p, _, t in v.meshes() if nm.startswith(prefix)])
        P = T.reshape(-1, 3)
        over = np.maximum(box[:2] - P[:, :2], P[:, :2] - box[2:]).max(1)
        a, b = T[:, 1, :2] - T[:, 0, :2], T[:, 2, :2] - T[:, 0, :2]
        size = np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum() / 2
        check(0.97 < size / area < 1.12 and over.max() <= water.CUT_OVER + 1e-6, f"{what}: its sheet is {size / area:.1%} of the part "
              f"inside the terrain, and ends {over.max():.1f} m past the cut, {30 - over.max():.0f} m before the end of the terrain")
        tz, tiles = carved(v, smp, *window)
        q = np.concatenate([P, T.mean(1)])
        ov = np.maximum(box[:2] - q[:, :2], q[:, :2] - box[2:]).max(1)
        wet = inside(q[:, :2]) & (shore.query(q[:, :2])[0] > 8) & (ov < -6)          # a cell from the shore and from the cut
        g = q[:, 2] - tz(q[:, 0], q[:, 1])
        check(wet.sum() > 20 and g[wet].min() > 0.2, f"no ground over it (at least {g[wet].min():.2f} m of water away from the shore)")
        end = ov > water.CUT_OVER - 0.01
        check(end.any() and g[end].max() < 0, f"its end is under the ground ({-g[end].max():.2f} m or more): no hole at the cut")
        q = water._grid(box[:2], box[2:], 5.0)
        q = q[(np.minimum(q - box[:2], box[2:] - q).min(1) < 6)]
        q = q[inside(q)]
        q = q[shore.query(q)[0] > 12]
        deep = np.concatenate([(H - smp(X, Y))[water._inside(np.column_stack([X.ravel(), Y.ravel()]), box).reshape(X.shape)]
                               for _, _, _, X, Y, H in tiles]).min()
        depth = smp(*q.T) - tz(*q.T)
        check(len(q) and depth.max() > 1.3 and deep > -2.2, f"the bed does not rise towards the cut ({depth.max():.2f} m deep next to it)")
        diff = max(np.abs(H - smp(X, Y))[~water._inside(np.column_stack([X.ravel(), Y.ravel()]), box).reshape(X.shape)].max(initial=0)
                   for _, _, _, X, Y, H in tiles)
        check(diff == 0, "and the ground past it is as it was")
        return T

    # ---- a river 60 m wide that comes in from the north and goes out to the west, falling 4 m per km
    a, b = np.array([-600.0, 2300.0]), np.array([-1300.0, 200.0])
    L = np.linalg.norm(b - a); t = (b - a) / L; side = np.array([-t[1], t[0]]) * 30
    run = lambda x, y: (np.asarray(x, float) - a[0]) * t[0] + (np.asarray(y, float) - a[1]) * t[1]
    off = lambda x, y: np.abs((np.asarray(x, float) - a[0]) * t[1] - (np.asarray(y, float) - a[1]) * t[0])
    valley = only_inside(lambda x, y: 610 - 0.004 * run(x, y) + 0.2 * np.maximum(0, off(x, y) - 30))
    along = np.linspace(a, b, 60)
    out = way(dict(natural="water", water="river", name="Río Largo"), np.vstack([along + side, (along - side)[::-1], along[:1] + side]))
    line = way(dict(waterway="river", name="Río Largo"), along)
    base = build(osm, valley)
    for els, what in (([out, line], "river that comes in and goes out"), ([out], "the same without a centreline")):
        v = build(osm + els, valley)
        f = next(f for f in v.flows if f.name == "Río Largo")
        check(len(f.polys) == 1 and v.ncut == 1 and not any("Largo" in s for s in v.skipped) and "1 outlines cut" in v.summary(),
              f"{what}: cut, not left out")
        q = np.linspace(a, b, 2000); q = q[water._inside(q, box)]
        h = f.height(q)
        err = np.abs(h - (610 - 0.004 * run(*q.T)))
        check(np.diff(h).max() <= 1e-9 and err.max() < (0.1 if len(els) == 2 else 0.5), f"its height: {err.max():.2f} m from the DEM, never up")
        look(v, valley, f"WATER_wide_{v.flows.index(f)}_", f.inside, f.rtree, water._area(f.polys[0]["g"]), (-1000.0, 1000.0, 3, 4), what)
        c = q[len(q) // 2]
        past = a + t * np.linspace(0, L, 500)[:, None]
        past = past[~water._inside(past, box) & water._inside(past, dem)]
        check(v.drop(*c[:, None]).all() and v.drop(*past.T).all(), "no trees in it, nor in the water of the photo past the cut")
    mouth = way(dict(waterway="stream"), [along[30] + side * 5, along[30]])
    v = build(osm + [dict(out, tags=dict(out["tags"], water="stream")), line, mouth], valley)
    f = next(f for f in v.flows if f.name == "Río Largo")
    h = f.height(q)
    check(np.abs(h - (610 - 0.004 * run(*q.T))).max() < 0.1, "tagged as a stream, with a river along it and the mouth of a stream: same height")
    same = [(x[0], x[1].shape) for x in base.meshes() if x[0].startswith(("WATER_lake", "WATER_wide"))]
    check(all(any(n == m for m in [(x[0], x[1].shape) for x in v.meshes()]) for n in same), "the other water does not change")

    # ---- a reservoir with its west half outside
    cx, cy, rx, ry = x0 + 50, 400.0, 250.0, 150.0
    u = np.linspace(0, 2 * np.pi, 80)
    lake = np.column_stack([cx + rx * np.cos(u), cy + ry * np.sin(u)]); lake[-1] = lake[0]
    flat = only_inside(lambda x, y: 610.0 + 0.2 * np.maximum(0, (np.hypot((x - cx) / rx, (y - cy) / ry) - 1) * ry))
    E = dict(natural="water", water="reservoir", name="Embalse")
    v = build(osm + [way(E, lake)], flat)
    n = new(v)
    check(len(n) == 1 and n[0]["level"] == 610.0, "reservoir cut at the edge: at its level")
    look(v, flat, f"WATER_lake_{next(i for i, k in enumerate(v.lakes) if k is n[0])}_", n[0]["path"].contains_points, n[0]["rtree"], water._area(n[0]["g"]), (-1000.0, 0.0, 2, 3), "reservoir")

    # ---- two arms of a reservoir that join outside the terrain; the DEM has one 0.4 m higher
    e = x0 + 270
    arms = closed((e, 0), (e, 80), (x0 - 60, 80), (x0 - 60, 160), (e, 160), (e, 300), (x0 - 150, 300), (x0 - 150, 0))
    two = only_inside(lambda x, y: np.where(y < 120, 610.4, 610.0) + 0.2 * np.maximum(0, x - e))
    v = build(osm + [way(E, arms)], two)
    n = new(v)
    check(len(n) == 2 and n[0]["level"] == n[1]["level"] == 610.0 and v.ncut == 1, "reservoir cut in two pieces: one level")
    check(abs(sum(water._area(p["g"]) for p in n) - 270 * (80 + 140)) < 1, "and its pieces are what is left inside")
    tip = closed((x0 + 20, 0), (x0 + 20, 40), (x0 - 60, 40), (x0 - 60, 160), (e, 160), (e, 300), (x0 - 150, 300), (x0 - 150, 0))
    check(len(new(build(osm + [way(E, tip)], two))) == 1, "a piece smaller than min_lake is left out")

    # ---- nothing useful inside, and the sea
    v = build(osm + [way(E, lake - [rx + 60, 0])], flat)
    check(not new(v) and not v.ncut and "Embalse (leaves the terrain)" in v.skipped,
              "outside the terrain: left out, with its line in the log")
    meta = M.DEM_META.read_text(encoding="utf-8")
    M.DEM_META.write_text(json.dumps(dict(json.loads(meta), sea=True)), encoding="utf-8")
    try:
        v = build(osm + [way(E, lake)], only_inside(lambda x, y: 0 * x - 3.0))
        check(not new(v), "a piece over the sea: left to the sheet of the sea")
        check(len(new(build(osm + [way(E, lake)], flat))) == 1, "and the one on land stays, also in a map with sea")
    finally:
        M.DEM_META.write_text(meta, encoding="utf-8")

    # ---- the cut itself, against points: random stars over the corners and sides of a box
    rng = np.random.default_rng(3)
    wrong = total = 0
    B = (0.0, 0.0, 100.0, 80.0)
    Q = np.column_stack([rng.uniform(-30, 130, 4000), rng.uniform(-30, 110, 4000)])
    for _ in range(300):
        u = np.sort(rng.uniform(0, 2 * np.pi, rng.integers(5, 40)))
        p = np.column_stack([np.cos(u), np.sin(u)]) * rng.uniform(5, 120, len(u))[:, None] + rng.uniform(-10, 110, 2)
        p = np.vstack([p, p[:1]])
        got = np.sum([water.MPath(c).contains_points(Q) for c in water._clip(p, B)] or [np.zeros(len(Q), bool)], axis=0)
        wrong += int((got != (water.MPath(p).contains_points(Q) & water._inside(Q, B))).sum()); total += len(Q)
    check(wrong == 0, f"300 random outlines cut by a box: {wrong} of {total} points wrong")


def stage(ws: Path):
    d = ws / "maps" / MAP
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy(TOOLS.parent / "maps" / "testbed" / "river.py", d / "config.py")
    os.environ["ASSETTOMAPPER_WORKSPACE"] = str(ws)
    for s in ("synth_map.py", "network.py"):
        r = subprocess.run([sys.executable, str(TOOLS / s), "--map", MAP], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if r.returncode:
            raise SystemExit(f"{s} failed:\n{r.stdout}{r.stderr}")


def run(part=None):
    import json

    import numpy as np

    import build_track as bt
    import mapcfg as M
    import structures as SX
    import synth_map as sm
    import water

    quiet = lambda *a: None
    bt.log = quiet
    sample, ext = bt.load_dem()
    strokes = [bt.Stroke(d) for d in bt.NET["strokes"]]
    SX.detect(strokes)
    strokes = bt.solve_profiles(strokes, sample, bt.NET["nodes"])
    SX.classify(strokes, sample, quiet)
    fillets = bt.resolve_junctions(strokes)
    bt.surface.prepare(strokes, {n["id"]: (n["x"], n["y"]) for n in bt.NET["nodes"]})
    osm = json.loads(M.OSM.read_text(encoding="utf-8"))["elements"]
    lonlat = M.to_lonlat()

    def way(tags, pts):
        lon, lat = lonlat.transform(np.asarray(pts)[:, 0] + water.X0, np.asarray(pts)[:, 1] + water.Y0)
        return dict(type="way", id=900000 + len(osm) + int(abs(np.sum(pts))), tags=tags,
                    geometry=[{"lat": float(a), "lon": float(o)} for o, a in zip(lon, lat)])

    def build(els, smp=sample):
        M.OSM.write_text(json.dumps({"elements": els}), encoding="utf-8")
        return water.Water(smp, strokes)

    def sheet_of(w):
        """Triangles (n, 3, 3) of the wide rivers."""
        return np.concatenate([p[t] for nm, p, _, t in w.meshes() if nm.startswith("WATER_wide")])

    ch = lambda y: np.column_stack([sm.river_x(y), y])
    ys = np.arange(895.0, 105.0, -1.0)                              # downstream
    falls = lambda fl: np.diff(fl.height(ch(ys))).max() < 1e-9      # along the river, as it is seen

    parts = dict(scene=None, relations=lambda: relations(osm, strokes, way, build, sample), cuts=lambda: cuts(osm, way, build),
                 houses=footprints)
    if part not in (None, "scene"):
        return parts[part]()

    # ------------------------------------------------------------------ 1. the river of the scene
    w = build(osm)
    print("river:", w.summary()); print("\n".join(w.report()))
    check(len(w.flows) == 1 and len(w.flows[0].polys) == 2, "the two outlines are one river")
    fl = w.flows[0]
    yj = sm.RIVER["y"][1]
    x = sm.river_x(yj) + np.linspace(-19, 19, 39)
    dz = np.abs(fl.height(np.column_stack([x, np.full(39, yj + 0.5)])) - fl.height(np.column_stack([x, np.full(39, yj - 0.5)])))
    check(dz.max() < 0.05 and not w.jumps, f"joint: {dz.max():.3f} m between its two sides, {len(w.jumps)} jumps")
    check(falls(fl) and np.diff(fl.z).max() <= 0, "the water never goes up downstream")
    err = np.abs(fl.height(ch(ys)) - sm.river_z(ys))
    err = err[np.abs(ys - sm.FILL_Y) > 45]                          # the embankment is in the DEM
    check(err.max() < 0.5, f"height of the water: at most {err.max():.2f} m from the invented one, falls {np.ptp(fl.z):.1f} m")

    tiles = bt.build_terrain(sample, ext, strokes, fillets, shore=w.shore())
    before = [(t[0], t[1], t[5].copy()) for t in tiles]
    w.carve(tiles)
    tz = bt.terrain_sampler(tiles)
    T = sheet_of(w)
    road = strokes[0]
    nf = road.free != 1
    q = np.concatenate([T.reshape(-1, 3)[:, :2], T.mean(1)[:, :2], ((T + np.roll(T, 1, 1)) / 2).reshape(-1, 3)[:, :2]])
    d = np.linalg.norm(q[:, None] - road.xy[nf][None], axis=2) - road.hwv[nf]
    check(d.min() >= water.ROAD_GAP, f"sheet at {d.min():.2f} m or more from the embankments and approaches")
    da = np.linalg.norm(q[:, None] - w.abut[None], axis=2).min()
    check(da >= water.ROAD_GAP - 0.05, f"and at {da:.2f} m from the abutments")
    G = water._grid(fl.lo, fl.hi, 1.0)
    G = G[fl.inside(G)]
    G = G[(fl.rtree.query(G)[0] > 6) & (w.gap(G)[0] > 6)]           # one cell of the terrain from the edges
    hi = tz(G[:, 0], G[:, 1]) - fl.height(G)
    check(hi.max() < 0, f"ground inside the river: highest {hi.max():.2f} m relative to the sheet ({len(G)} points)")
    yb = np.arange(sm.BRIDGE[0] - 30, sm.BRIDGE[0] + 30.5, 0.5)
    P = np.vstack([ch(yb) + [dx, 0] for dx in (-12, 0, 12)])
    cov = np.zeros(len(P), bool)
    for a, b, c in T[:, :, :2]:
        m = np.array([b - a, c - a]).T
        uv = np.linalg.solve(m, (P - a).T) if abs(np.linalg.det(m)) > 1e-9 else np.full((2, len(P)), -1)
        cov |= (uv >= -1e-6).all(0) & (uv.sum(0) <= 1 + 1e-6)
    check(cov.all() and (tz(P[:, 0], P[:, 1]) < fl.height(P)).all(), f"under the bridge: water on {cov.mean():.0%} of 24 x 60 m")
    deck = w.deck[fl.inside(w.deck[:, :2])]
    clear = deck[:, 2] - fl.height(deck[:, :2])
    check(len(deck) and clear.min() > 1.0, f"the deck is {clear.min():.1f} m or more above the water")
    i = int(np.argmin(np.abs(road.xy[:, 0] - sm.river_x(sm.BRIDGE[0])) + 1e3 * nf))
    foot = float(w.ground(*road.xy[i][:, None])[0]) - 1.5
    check(foot < float(tz(*road.xy[i][:, None])[0]), "the piers reach below the bed")
    names = [nm for nm, *_ in w.meshes()]
    rib = np.vstack([p for nm, p, *_ in w.meshes() if nm.startswith("WATER_river")])
    check(not (fl.inside(rib[:, :2]) & (fl.rtree.query(rib[:, :2])[0] > 8)).any(), "no ribbon under the sheet")
    check(len(names) == len(set(names)), "no repeated mesh names")

    # ------------------------------------------------------------------ 2. the lake
    lk = next(v for v in w.lakes if v["name"].startswith("Laguna"))
    inn = water._grid(lk["lo"], lk["hi"], 5.0); inn = inn[lk["path"].contains_points(inn)]
    L = np.vstack([p for nm, p, *_ in w.meshes() if nm.startswith("WATER_lake")])
    check(len(w.lakes) == 1 and lk["level"] == float(np.median(sample(*inn.T))) and (L[:, 2] == lk["level"]).all(),
          f"lake: flat, at the median of the DEM ({lk['level']:.2f} m)")
    far = [np.abs(t[5] - h).max() for t, (tx, ty, h) in zip(tiles, before)
           if np.all(np.abs(np.array([tx + 125, ty + 125]) - np.r_[[500, 600]]) > [400, 700])]
    check(not far or max(far) == 0, "the terrain away from the water does not change")

    # ------------------------------------------------------------------ 3. variants
    no_line = [e for e in osm if e["tags"].get("waterway") != "river"]
    v = build(no_line)
    e = np.abs(v.flows[0].height(ch(ys)) - sm.river_z(ys))
    check(len(v.flows) == 1 and falls(v.flows[0]) and np.percentile(e, 90) < 0.6 and not v.jumps,
          f"no centreline: profile along the outline, 90 % within {np.percentile(e, 90):.2f} m")
    v = build([{**e, "geometry": e["geometry"][::-1]} if e["tags"].get("waterway") == "river" else e for e in osm])
    check(falls(v.flows[0]) and np.abs(v.flows[0].height(ch(ys)) - fl.height(ch(ys))).max() < 0.1,
          "centreline drawn upstream: same profile")

    y0 = sm.RIVER["y"][0]
    x0 = float(sm.river_x(y0))
    pond = np.array([(x0 - 60, y0), (x0 + 60, y0), (x0 + 60, y0 - 60), (x0 - 60, y0 - 60), (x0 - 60, y0)])
    lev = float(sm.river_z(y0)) + 0.8                               # the reservoir 0.8 m above the end of the river
    def flooded(px, py):
        p = np.column_stack([np.ravel(px), np.ravel(py)])
        z = np.where((np.abs(p[:, 0] - x0) < 62) & (np.abs(p[:, 1] - y0 + 30) < 30), lev, np.ravel(sample(px, py)))
        return z.reshape(np.shape(px))
    v = build(osm + [way(dict(natural="water", water="reservoir", name="Embalse"), pond)], flooded)
    f = v.flows[0]
    check(not v.jumps and falls(f) and abs(float(f.height(ch(np.array([y0 + 1.0])))[0]) - lev) < 0.1,
          "river into a reservoir: it ends at its level")

    step = lambda px, py: sample(px, py) + np.where(np.asarray(py) > yj, 8.0, 0.0)
    xj = float(sm.river_x(yj))
    v = build(osm + [way(dict(waterway="dam"), [(xj - 40, yj), (xj + 40, yj)])], step)
    up, dn = (float(next(f for f in v.flows if f.inside(ch(np.array([y])))[0]).height(ch(np.array([y])))[0]) for y in (yj + 6, yj - 6))
    check(len(v.flows) == 2 and 7.0 < up - dn < 9.0 and all(j[1] for j in v.jumps) and len(v.jumps) == 1,
          f"dam between the outlines: its jump stays ({up - dn:.1f} m)")
    n = [p for _, r_, p, _, _ in v.dam_parts() if r_ == "wall"][0]
    check(abs(n[:, 2].max() - up - 3.0) < 0.2, "and its crest is 3 m above the upper side")
    ym = 600.0                                                      # a dam in the middle of an outline
    v = build(osm + [way(dict(waterway="dam"), [(float(sm.river_x(ym)) - 40, ym), (float(sm.river_x(ym)) + 40, ym)])],
              lambda px, py: sample(px, py) + np.where(np.asarray(py) > ym, 8.0, 0.0))
    z = v.flows[0].height(ch(np.array([ym + 5, ym - 5])))
    check(7.0 < z[0] - z[1] < 9.0 and falls(v.flows[0]), f"dam inside an outline: {z[0] - z[1]:.1f} m in 10 m")

    ya, yb_ = 640.0, 560.0                                          # an arm of the same outline, with its own centreline
    node = lambda y: next(p for e_ in osm if e_["tags"].get("waterway") == "river" for p in e_["geometry"]
                          if abs(to_local(p)[1] - y) < 8)
    utm = M.to_utm()
    to_local = lambda p: np.array(utm.transform(p["lon"], p["lat"])) - [water.X0, water.Y0]
    a, b = node(ya), node(yb_)
    arm = way(dict(waterway="river"), [(sm.river_x(y) + 12, y) for y in (625.0, 600.0, 575.0)])
    arm["geometry"] = [a] + arm["geometry"] + [b]
    v = build(osm + [arm])
    f = v.flows[0]
    side = np.diff(f.height(ch(ys) + [12, 0]))
    check(side.max() < 0.1 and side.min() > -0.3, f"arm: steps of {side.min():.2f} to {side.max():.2f} m per metre along it")

    free = road.free.copy()                                         # a bridge as long as the river is wide
    road.free = np.where(np.abs(road.xy[:, 0] - sm.river_x(sm.BRIDGE[0])) < 22, free, 0)
    v = build(osm)
    T = sheet_of(v)
    q = np.concatenate([T.reshape(-1, 3)[:, :2], T.mean(1)[:, :2]])
    da = np.linalg.norm(q[:, None] - v.abut[None], axis=2).min()
    mid = np.abs(q - ch(np.array([sm.BRIDGE[0]]))).max(1).min()
    road.free = free
    check(water.ROAD_GAP - 0.05 <= da < water.ROAD_GAP + 1 and mid < 3,
          f"abutments in the water: the sheet ends {da:.2f} m from them and goes on in the middle")

    zb = strokes[0].zb.copy()
    strokes[0].zb = zb - clear.min() - 0.2                          # its underside, just in the water
    v = build(osm)
    T = sheet_of(v)
    c = T.reshape(-1, 3)[:, :2]
    low = np.linalg.norm(c[:, None] - v.deck[None, :, :2], axis=2).min()
    strokes[0].zb = zb
    check(low >= water.ROAD_GAP, f"deck too low: the water stays {low:.1f} m from its axis, as before")

    # ------------------------------------------------------------------ 3b. a DEM without the channel under the bridge
    # (filled up to the deck): the bridge over the river must stay a bridge, not become a culvert (embankment)
    def kinds(smp, shapes=None):
        keep_ = SX._WATER
        if shapes is not None:
            SX._WATER = shapes
        try:
            SX.classify(strokes, smp, quiet)
            return [(s_.kind, s_.water, s_.thick) for s_ in road.structs]
        finally:
            SX._WATER = keep_
    zdeck = float(road.z.max()) + 1.0
    filled = lambda x, y: np.full(np.shape(x), zdeck)
    got = kinds(filled)
    check(got and all(k == "bridge" and w_ and t <= SX.WATER_DECK_MAX for k, w_, t in got),
          f"DEM filled under the bridge over the river: still a bridge {got[:1]}")
    got = kinds(filled, ([], []))
    check(got and all(k == "culvert" and not w_ for k, w_, _ in got),
          "same without any OSM water there: a culvert, as before")
    kinds(sample)                                                    # the real DEM again
    check(all(s_.kind == "bridge" for s_ in road.structs), "with the DEM of the scene: a bridge")

    # ------------------------------------------------------------------ 4. only the grid near the water
    v = build(osm)
    ok, n, m = same_sheet(v.flows[0])
    check(ok, f"sheet of the river: the same {n} vertices and {m} triangles as with the grid of its whole box")
    v = build(osm + [way(dict(waterway="dam"), [(float(sm.river_x(ym)) - 40, ym), (float(sm.river_x(ym)) + 40, ym)])])
    ok, n, m = same_sheet(v.flows[0])
    check(ok, f"and with a dam in it ({n} vertices)")

    def band(a, b, width):
        """Outline of a winding river from a to b."""
        a, b = np.array(a, float), np.array(b, float)
        u = np.linspace(0, 1, int(np.linalg.norm(b - a) / 20))[:, None]
        across = np.array([a[1] - b[1], b[0] - a[0]]) / np.linalg.norm(b - a)
        c = a + u * (b - a) + across * 150 * np.sin(u * 40)
        side = across * width / 2
        ring = np.vstack([c + side, (c - side)[::-1]])
        return np.vstack([ring, ring[:1]])

    slope = lambda px, py: 600.0 - 0.004 * (np.asarray(px) + np.asarray(py))       # a flat one would be a lake
    outline = band((-200.0, -100.0), (1300.0, 1400.0), 60.0)       # crosses the roads of the map
    water_tags = dict(natural="water", water="river")
    ext = water._terrain_ext
    water._terrain_ext = lambda *a: (-1e5, -1e5, 1e5, 1e5)         # longer than the DEM of the test map
    try:
        v = build([way(water_tags, outline)], slope)
        ok, n, m = same_sheet(v.flows[0])
        check(ok, f"winding river across the roads: the same {n} vertices and {m} triangles")
        t0 = time.time()
        v = build([way(water_tags, band((0.0, 0.0), (20000.0, 20000.0), 50.0))], slope)
        fl = v.flows[0]
        pos, tris = fl.sheet()
        meshes = v.meshes()
        dt = time.time() - t0
        area = water._area(fl.polys[0]["g"])
        t = pos[tris][:, :, :2]
        d1, d2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
        covered = np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]).sum() / 2
        check(dt < 90 and 0.97 < covered / area < 1.08 and meshes,            # 1 m past each bank
              f"20 x 20 km diagonal river: {dt:.0f} s, {len(tris)} triangles over {covered / area:.0%} of its {area / 1e6:.1f} km²")
    finally:
        water._terrain_ext = ext
    build(osm)

    # ------------------------------------------------------------------ 5 to 7. relations, outlines that are cut, houses
    if part is None:
        for k in ("relations", "cuts", "houses"):
            parts[k]()


def main():
    sys.path.insert(0, str(TOOLS))
    keep = Path(sys.argv[sys.argv.index("--keep") + 1]).resolve() if "--keep" in sys.argv else None
    part = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    if part not in (None, "scene", "relations", "cuts", "houses"):
        raise SystemExit("--only scene|relations|cuts|houses")
    tmp = None if keep else tempfile.mkdtemp(prefix="am_water_")
    ws = keep or Path(tmp)
    try:
        stage(ws)
        sys.argv = [sys.argv[0], "--map", MAP]
        run(part)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    print("water: ALL OK" if not bad else f"water: {bad} FAILED")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
