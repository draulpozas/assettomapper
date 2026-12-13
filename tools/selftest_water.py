"""Checks the water (water.py) on invented data, without building a track. Takes about a minute.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_water.py [--keep <folder>]
It copies maps/testbed/river.py to a temporary workspace as the map testbed_river, invents its data (synth_map.py), makes
its network and its terrain, and checks:
  1. the wide river in two outlines: same height on both sides of the joint, never up downstream, no ground above the
     sheet, continuous under the bridge, nothing at less than ROAD_GAP m from the embankment and the abutments, below the deck;
  2. the lake: flat, at the median of the DEM;
  3. variants of the same data: no centreline, centreline drawn upstream, a reservoir at the end, a dam in the middle, an
     arm that leaves and comes back, and a deck too low;
  4. the sheet of a wide river is the same as with the grid of its whole box, and a long diagonal one (a box of 20 x 20
     km, nearly all dry) takes seconds;
  5. the footprint mask of the houses (villages.py) is the same as an image of the whole window.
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


def run():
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

    # ------------------------------------------------------------------ 5. houses
    footprints()


def main():
    sys.path.insert(0, str(TOOLS))
    keep = Path(sys.argv[sys.argv.index("--keep") + 1]).resolve() if "--keep" in sys.argv else None
    tmp = None if keep else tempfile.mkdtemp(prefix="am_water_")
    ws = keep or Path(tmp)
    try:
        stage(ws)
        sys.argv = [sys.argv[0], "--map", MAP]
        run()
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    print("water: ALL OK" if not bad else f"water: {bad} FAILED")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
