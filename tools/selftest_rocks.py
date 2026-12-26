"""Checks the rock mask (rocks.py) on an invented 1 x 1 km map, without building a track. Takes a few seconds.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_rocks.py
The invented ground has, from west to east: a flat light field; an uneven slope of 17 degrees with light rock among scrub;
and a step of 60 m at 60 degrees, then one of 42, each half light and half with trees. It checks what is rock, what is
wall, that nothing is rock next to the road, on a field of OSM or on a track, and the shapes of OSM; rock or
masonry next to the road; the sheet of rock; the walls below the road; and that viewpoints, houses and bridges are kept clear.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

TOOLS = Path(__file__).resolve().parent
X0, Y0 = 500000.0, 4700000.0
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def invent(d):
    """Files of the map: DEM (5 m, row 0 = south), photo, OSM and network."""
    from pyproj import Transformer
    for s in ("data/dem", "data/osm", "data/pnoa"):
        (d / s).mkdir(parents=True)
    src = (TOOLS.parent / "maps" / "testbed" / "config.py").read_text(encoding="utf-8")
    (d / "config.py").write_text(src + f"\nCRS = 'EPSG:25830'\nWINDOW = dict(x0={X0}, y0={Y0}, w=1000.0, h=1000.0)\n"
                                 "ROAD_WIDTHS = False\nWIDTH_OVERRIDES = []\nSYNTH_ROADS = None\n", encoding="utf-8")
    c = np.arange(-197.5, 1200, 5.0)
    X, Y = np.meshgrid(c, c)
    rng = np.random.default_rng(1)
    bumps = 2.5 * np.sin(X / 6.0) * np.sin(Y / 7.0) + rng.normal(0, 0.3, X.shape)
    h = 100 + np.where((X > 300) & (X < 600), bumps, 0)
    h += np.tan(np.radians(17)) * np.clip(X - 300, 0, 300)
    h += np.tan(np.radians(60)) * np.clip(X - 700, 0, 35) + np.tan(np.radians(42)) * np.clip(X - 850, 0, 60)
    np.save(d / "data/dem/mdt05.npy", h.astype(np.float32))
    (d / "data/dem/mdt05_meta.json").write_text(json.dumps(dict(x0=X0 + c[0], y0=Y0 + c[0], res=5.0, shape=list(h.shape))))
    # photo, 1 m per pixel (row 0 = north)
    px = np.arange(1000) + 0.5
    PX, PY = np.meshgrid(px, 1000 - px)
    img = np.empty((1000, 1000, 3))
    img[...] = (0.74, 0.68, 0.60)
    scrub = ((PX // 10 + PY // 10) % 2 == 0) & (PX > 300) & (PX < 600)
    img[scrub | ((PX > 680) & (PY < 500))] = (0.22, 0.30, 0.16)
    Image.fromarray((img * 255).astype(np.uint8)).save(d / "data/pnoa/blk_0_0.jpg", quality=95)
    tr = Transformer.from_crs("EPSG:25830", "EPSG:4326", always_xy=True)

    def way(i, tags, pts):
        lon, lat = tr.transform([X0 + p[0] for p in pts], [Y0 + p[1] for p in pts])
        return dict(type="way", id=i, tags=tags, geometry=[dict(lon=a, lat=b) for a, b in zip(lon, lat)])

    def box(x0, y0, x1, y1):
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    els = [way(1, dict(landuse="vineyard"), box(400, 100, 500, 200)), way(2, dict(natural="bare_rock"), box(50, 700, 150, 800)),
           way(3, dict(natural="cliff"), [(50, 300), (250, 300)]), way(4, dict(highway="track"), [(300, 600), (600, 600)])]
    (d / "data/osm/osm.json").write_text(json.dumps(dict(elements=els)))
    road = [(x, 400.0) for x in range(0, 1001, 2)]
    (d / "network.json").write_text(json.dumps(dict(
        window=dict(x0=X0, y0=Y0, w=1000.0, h=1000.0), sections=dict(tertiary=dict(hw=3.0)), nodes=[],
        strokes=[dict(id=0, ref="R-1", cls="tertiary", length=1000.0, ends=["mapend", "mapend"], pts=road)])))


def walls_and_structures(rocks, data):
    """Walls next to the road, the sheet of rock and what the build puts on the ground."""
    from types import SimpleNamespace as NS
    from matplotlib.path import Path as MPath
    from scipy.spatial import cKDTree
    import slopes
    rocks._MASK = rocks.Mask(data)
    # road north-south at x = 690, 7 m from the step of 60 degrees (x = 700); another far from any rock, with a step of its own
    def stroke(x):
        n = 201
        xy = np.column_stack([np.full(n, x), 450.0 + 2 * np.arange(n)])
        st = NS(xy=xy, s=2.0 * np.arange(n), t=np.tile([0.0, 1.0], (n, 1)), left=np.tile([-1.0, 0.0], (n, 1)), hwv=np.full(n, 3.0),
                z=np.full(n, 100.0), keep=np.ones(n, bool), free=np.zeros(n, int), no_rail=np.zeros(n, bool), tree=cKDTree(xy),
                verge_skip={1: np.zeros(n, bool), -1: np.zeros(n, bool)}, verge_w={1: np.full(n, 2.0), -1: np.full(n, 2.0)})
        st.edge_z = lambda rows, side: np.full(len(rows), 100.0)
        return st
    ground = lambda x, y: 100 + 1.7 * np.clip(np.asarray(x) - 694, 0, 40) + 1.7 * np.clip(246 - np.asarray(x), 0, 10)
    a, b = stroke(690.0), stroke(250.0)
    slopes.detect_walls([a, b], ground, lambda *_: None)
    check(np.isfinite(a.wall[-1]).mean() > 0.9 and a.wall_rock[-1].mean() > 0.85, "steep rock next to the road: no masonry")
    check(np.isfinite(b.wall[1]).mean() > 0.9 and not b.wall_rock[1].any(), "steep ground that is not rock: masonry, as before")
    slopes._WL["add"] = [dict(start=(X0 + 690, Y0 + 450), end=(X0 + 690, Y0 + 850), side="up")]
    c = stroke(690.0)
    slopes.detect_walls([c], ground, lambda *_: None)
    del slopes._WL["add"]
    check(np.isfinite(c.wall[-1]).mean() > 0.9 and not c.wall_rock[-1].any(), "a wall asked for in the config stays masonry")
    tz = lambda x, y: np.where(np.asarray(x) < 697.0, 99.8, ground(x, y))
    sheets = slopes.rock_faces([a, b], tz)
    P = np.vstack([p for p, _, _ in sheets])
    check(len(sheets) > 0 and P[:, 0].min() >= 690 + 3 + slopes.W_UP - 1e-6, f"the rock keeps off the asphalt: {P[:, 0].min() - 693:.1f} m")
    last = np.vstack([p.reshape(-1, len(p) and np.unique(p[:, 1].round(3)).size, 3)[-1] for p, _, _ in sheets])
    check((last[:, 2] < tz(last[:, 0], last[:, 1]) + 1e-6).all(), "its top sinks in the hillside")
    up = [np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]]) for p, t, _ in sheets]
    up = np.vstack(up)
    check((up[:, 0] < 1e-9).mean() > 0.97, "it faces the road")
    supporting_walls(stroke)
    # flat area, houses and bridge on ground that the mask takes for rock
    pad = dict(path=MPath([(705, 700), (720, 700), (720, 720), (705, 720), (705, 700)]))
    d = stroke(690.0); d.free[50:60] = 1
    keep = rocks.KeepOut([d], [pad], houses=lambda x, y: (np.asarray(x) > 725) & (np.asarray(y) > 800))
    mask = rocks._MASK
    q = np.array([(712.0, 710.0), (723.0, 710.0), (728.0, 820.0), (697.0, 560.0), (712.0, 760.0)])
    check(mask.face_at(q[[0, 2, 4], 0], q[[0, 2, 4], 1]).min() > 0.5 and keep(q[:, 0], q[:, 1]).tolist() == [True, True, True, True, False],
          "kept clear: viewpoint and 5 m around it, house, bridge; not the rest of the wall")
    f = slopes.Faces([a], natural=ground, rock=mask, keep_out=keep)
    gx, gy = np.meshgrid(np.arange(700.0, 735.1, 2.5), np.arange(600.0, 900.1, 2.5))
    n, m = gx.shape[1], gx.shape[0]
    pos = np.column_stack([gx.ravel(), 1.7 * gx.ravel(), -gy.ravel()])
    i = (np.arange(m - 1)[:, None] * n + np.arange(n - 1)).ravel()
    tris = np.vstack([np.column_stack([i, i + 1, i + n]), np.column_stack([i + 1, i + n + 1, i + n])])
    def area(p, t):
        return np.linalg.norm(np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]]), axis=1).sum() / 2
    p2, u2, rest = f.split(pos, pos[:, [0, 2]] / 1000, tris, lambda x, z: (x, -z), block=(0, 0), works=False)
    # the same wall with triangles that reach the ditch (x < 694): none may be left over as a cut slope in front of the rock
    from types import SimpleNamespace as NS
    every = NS(face_at=lambda x, y: np.ones(np.shape(x)), rock_at=lambda x, y: np.ones(np.shape(x)))
    g, pos3 = slopes.Faces([a], natural=lambda x, y: np.full(np.shape(x), -1e3), rock=every), pos - [8.0, 0, 0]
    g.split(pos3, pos3[:, [0, 2]], tris, lambda x, z: (x, -z), block=(0, 0))
    check(g.natural_parts and not g.parts, "no piece of the wall becomes a cut slope next to the road")
    taken, whole = sum(area(p, t) for p, t, _ in f.natural_parts), area(pos, tris)
    qt = np.vstack([p[t].mean(1) for p, t, _ in f.natural_parts])
    check(abs(taken + area(p2, rest) - whole) < 1e-3 * whole and taken > 0.5 * whole and np.allclose(u2, p2[:, [0, 2]] / 1000),
          f"the wall leaves the terrain: {100 * taken / whole:.0f} % of its area, none lost")
    check(not keep(qt[:, 0], -qt[:, 2]).any(), "no natural wall where the build has put something")
    # tunnel: the portals are kept clear, the mountain over the bored part keeps its rock
    e = stroke(690.0); e.free[20:120] = 2                 # rows 20-119: y 490-688, mouths at both ends
    kt = rocks.KeepOut([e])
    near = lambda x, y: kt(np.array([x]), np.array([y]))[0]
    check(near(694.0, 491.0) and near(694.0, 687.0) and not near(697.0, 491.0) and not near(694.0, 500.0) and not near(694.0, 590.0),
          "tunnel: walls kept off its portals (2 m around), not off the mountain over it")
    loose_rocks(a, keep, mask)
    g, nrm = rocks.texture(n=512)
    check(abs(float(g.mean()) - 1) < 0.01 and nrm.shape == (512, 512, 3) and np.abs(g[0] - g[-1]).mean() < 2 * np.abs(np.diff(g[:40], axis=0)).mean() + 0.02,
          "rock texture: mean 1 and no seam")


def supporting_walls(stroke):
    """Masonry below the road: its narrow coping, the verge up to it, and the guardrail, the posts and the signs in front or on it."""
    import build_track as bt
    import road_props
    import signs
    import slopes
    falls = lambda x, y: 100 - 1.7 * np.clip(246 - np.asarray(x), 0, 20)             # west of the road at x = 250 (edge: 247)
    st = stroke(250.0)
    st.edge_xy = lambda side, w=0.0: st.xy + (side * (st.hwv + w))[:, None] * st.left
    st.lat_z = lambda rows, _o: np.full(len(rows), 100.0)
    slopes.detect_walls([st], falls, lambda *_: None)
    m = np.isfinite(st.wall[1])
    check(m.mean() > 0.9 and not st.wall_up[1].any() and not st.wall_rock[1].any() and not np.isfinite(st.wall[-1]).any(),
          "ground that falls next to the road: a supporting wall of masonry on that side only")
    P = np.vstack([p for _, _, p, _, _ in slopes.wall_parts([st], falls)])
    off = 247 - P[P[:, 2] > 100, 0]                                                   # the coping, m from the edge
    check(abs(np.ptp(off) - slopes.W_COPING) < 1e-6 and np.ptp(off) <= 0.6, f"its coping is {np.ptp(off):.2f} m wide")
    rail = road_props.GR_OFFSET - 0.05 + 0.4                                          # back of its collision block
    check(off.min() > rail and off.min() > 0.8, f"it starts {off.min():.2f} m from the asphalt, behind the guardrail ({rail:.2f}) and the edge posts")
    check((st.verge_w[1][m] > off.min()).all() and (st.verge_w[1][m] < off.max()).all(), "the verge ends under the coping")
    # verge on ground that falls right from the edge (the step of the terrain takes a cell of its grid)
    rows = np.flatnonzero(m)[:60]
    X = 247 - np.array([0.0, 0.5, st.verge_w[1][rows[0]]])
    p = np.array([[(*bt.L(x, st.xy[i, 1]), 0.0) for x in X] for i in rows])
    p = np.stack([p[..., 0], np.tile([100.0, 99.96, 99.9], (len(rows), 1)), p[..., 1]], -1).reshape(-1, 3)
    steep = lambda x, y: 100 - 1.5 * np.clip(247 - np.asarray(x), 0, 9)
    cut = bt.drape_verge(bt.narrow_verge(p, steep), steep)
    held = bt.hold_verge(cut, p, slopes.wall_verge([st]))
    check(np.abs(cut - p).max() > 0.3 and np.allclose(held, p), "that verge reaches the coping: neither narrowed nor laid on the terrain behind the wall")
    far = p + [50.0, 0, 0]
    check(np.allclose(bt.hold_verge(cut + [50.0, 0, 0], far, slopes.wall_verge([st])), cut + [50.0, 0, 0]), "the verges without a wall do not change")
    o = signs._clear_of_wall(st, int(rows[30]), 1, st.hwv[0] + 1.5, 0.9) - st.hwv[0]
    check(rail < o < slopes.W_DOWN and o - 0.45 >= signs.PLATE_CLEAR, f"a sign goes behind the guardrail, on the wall: {o:.2f} m")


def loose_rocks(road, keep, mask):
    """Rugged hillsides and loose rocks next to the same road (x = 690)."""
    import relief
    import stones
    from scipy.spatial import cKDTree
    from types import SimpleNamespace as NS
    h = np.add.outer(np.arange(201) * 0.0, np.interp(np.arange(201) * 5.0, [0, 700, 740, 1000], [100, 100, 168, 168]))
    m = dict(x0=X0, y0=Y0, res=5.0, shape=[201, 201])
    smooth = relief.sampler(relief.gaussian_filter(h, relief.SMOOTH), m)
    all_rock = NS(rock_at=lambda x, y: np.ones(np.shape(x)), face_at=lambda x, y: np.ones(np.shape(x)))
    nat = relief.Rugged(smooth, road.xy, road.hwv, all_rock, None, h, m)
    x, y = (a.ravel() for a in np.meshgrid(np.arange(600.0, 800, 2.5), np.arange(500.0, 800, 2.5)))
    diff, rel = np.abs(nat(x, y) - smooth(x, y)), np.abs(x - 690) - 3
    check(diff[rel <= relief.NEAR - 0.2].max() == 0, "relief: exactly the same ground up to 12 m from the asphalt")
    check(0.4 < diff[rel > relief.FAR].mean() and diff.max() < 6, f"relief: rugged from 30 m on ({diff[rel > relief.FAR].mean():.1f} m on average)")
    nat.mask = NS(rock_at=lambda x, y: np.zeros(np.shape(x)), face_at=lambda x, y: np.zeros(np.shape(x)))
    flat = (x < 660) & (rel > 30)
    check(np.abs(nat(x, y) - smooth(x, y))[flat].max() < 1e-6, "relief: flat ground that is not rock does not change")
    tiles = [(tx, ty, 10.0) for tx in range(0, 1000, 250) for ty in range(0, 1000, 250)] + [(0, 0, 20.0)] * 400
    nat.mask = all_rock
    fine = nat.fine(tiles)
    grown = sum(51 ** 2 - 26 ** 2 for t in fine) / sum((int(250 / r) + 1) ** 2 for _, _, r in tiles)
    check(0 < grown <= relief.FINE_MAX, f"relief: the mesh grows {100 * grown:.0f} %, 15 % at most")
    # rocks everywhere, on ground that rises to the east
    full = NS(stone=np.full((400, 400), 255, np.uint8), stone_at=lambda x, y: np.ones(np.shape(x)))
    road.wall = {1: np.full(len(road.xy), np.nan), -1: np.full(len(road.xy), np.nan)}
    tz = lambda x, y: 100 + 0.3 * np.clip(np.asarray(x, float) - 700, 0, None)
    q = stones.place(full, [road], tz, drop=keep, amount=3.0)
    n, s, half = len(q["x"]), q["size"], 0.5 * q["size"]
    check(n > 500 and 0.6 < np.median(s) < 1.1 and (s > 2).mean() > 0.08 and s.max() <= 6.0,
          f"{n} rocks, median {np.median(s):.2f} m, {100 * (s > 2).mean():.0f} % over 2 m")
    check((q["rel"] - half)[s < 0.5].min() >= 1.5 and (q["rel"] - half)[s >= 0.5].min() >= 3.0, "rocks: 1.5 and 3 m clear of the asphalt")
    check(not keep(q["x"], q["y"]).any(), "rocks: none on viewpoints, houses or bridges")
    again = stones.place(full, [road], tz, drop=keep, amount=3.0)
    check(all(np.array_equal(q[k], again[k]) for k in q), "rocks: the same ones every time")
    drawn, solid = stones.meshes(q, lambda x, y: np.zeros(len(x), int))
    good, nt = True, 0
    for P, T in solid:
        e = np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
        vol = (P[T[:, 0]] * np.cross(P[T[:, 1]], P[T[:, 2]])).sum() / 6
        good &= vol > 0 and set(map(tuple, e)) == set(map(tuple, e[:, ::-1])) and len(np.unique(e, axis=0)) == len(e)
        nt += len(T)
    check(good and len(solid) >= int(((s > 0.5) & (q["rel"] < 15)).sum()) > 0, f"rocks: {len(solid)} closed collision volumes ({nt / len(solid):.0f} triangles)")
    ok, tri, under = True, [], 0
    one = {k: v[:400] for k, v in q.items()}
    sh, R = stones.shapes(), stones._frames(one)
    for k in range(len(one["x"])):
        S = sh[one["shape"][k]][0 if one["size"][k] >= stones.BIG else 1][0]
        P = stones._put(S[0], (S[0][:, 2].min(), S[0][:, 2].max()), one, k, R)
        over = P[:, 2] - tz(P[:, 0], P[:, 1])
        ok &= over.max() > 0.2 * one["size"][k] * 0.5 and over.min() < -0.05 * one["size"][k]
        tri.append(len(S[3]))
        down = S[1][S[3][:, 0], 2] < -0.2                  # faces that look at the ground must go under it
        face = S[3][down]
        if len(face):
            nrm = np.unique(S[1][face[:, 0]].round(5), axis=0, return_inverse=True)[1].ravel()
            low = np.full(nrm.max() + 1, 9.0); np.minimum.at(low, nrm, over[face].min(1))
            under += (low > 0).any()
    check(ok and max(tri) <= 400, f"rocks: none floats nor is buried whole; {max(tri)} triangles at most")
    check(under <= 0.01 * len(one["x"]), f"rocks: no hollow under them ({under} of {len(one['x'])})")
    face = [np.mean((np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]) * N[T].mean(1)).sum(1) > 0) for lst in drawn.values()
            for P, N, _, T in lst]
    check(min(face) > 0.98, "rocks: seen from outside")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        invent(Path(tmp) / "maps" / "rocktest")
        os.environ["ASSETTOMAPPER_WORKSPACE"] = tmp
        sys.argv = [sys.argv[0], "--map", "rocktest"]
        sys.path.insert(0, str(TOOLS))
        import rocks
        data, plan = rocks.build()
        rock, face = data["rock"] / 255.0, data["face"] / 255.0

        def at(a, x0, y0, x1, y1):
            k = data["res"]
            return a[int(y0 / k):int(y1 / k), int(x0 / k):int(x1 / k)]
        check(rock.shape == (400, 400) and plan.size == (200, 200), "size of the mask and of the plan")
        check(at(rock, 20, 420, 250, 680).max() < 0.05, "flat light field: no rock")
        mix = at(rock, 330, 700, 570, 950)
        check(0.25 < (mix > 0.5).mean() < 0.6, f"light rock among scrub: {100 * (mix > 0.5).mean():.0f} % (half is drawn)")
        check(at(face, 330, 700, 570, 950).mean() < 0.15, "a slope of 17 degrees is not a wall")
        check(at(face, 712, 600, 722, 950).min() > 0.9 and at(face, 712, 50, 722, 350).min() > 0.9,
              "60 degrees is a wall, with trees or without")
        light, trees = at(face, 865, 600, 895, 950).mean(), at(face, 865, 50, 895, 350).mean()
        check(light > 0.5 and trees < 0.4 * light, f"42 degrees: wall {light:.2f} if bare, {trees:.2f} under trees")
        check(at(rock, 410, 110, 490, 190).max() < 0.01, "field of OSM: no rock")
        check(at(rock, 310, 599, 590, 602).max() < 0.05, "track: no rock")
        check(at(rock, 60, 710, 140, 790).min() > 0.9, "natural=bare_rock: rock, also on flat ground")
        check(at(face, 60, 298, 240, 303).min() > 0.7, "natural=cliff: wall along the line")
        check(at(rock, 0, 397, 1000, 403).max() == 0, "nothing on the asphalt")
        check(at(face, 712, 406, 722, 412).min() > 0.9, "the wall starts next to the road")
        walls_and_structures(rocks, data)
    print("all ok" if not bad else f"{bad} FAILED")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
