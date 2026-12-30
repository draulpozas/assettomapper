"""Checks the mouths of the culverts (culverts.py) on an invented road and terrain, without building a track (under a minute).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_culverts.py
A road on an embankment 4 m high (and, at its end, almost level with the ground) in a temporary workspace, crossed by streams.
It checks:
  1. which ends of the ribbons have a mouth: two pipes at a stream, also a skewed one, two boxes of several cells at a river, and
     boxes of stone at a bridge that is a culvert; none under a real bridge, beside a road, or where the road is too low;
  2. nothing stands closer than ROAD_CLEAR m to the asphalt nor higher than it, and the terrain is not touched;
  3. the opening is free: no ground in front of it, the dark behind it, the ground closed behind the headwall;
  4. the water goes on from the ribbon into the opening, and no ribbon is left behind it;
  5. no trees or rocks in front of a mouth, and WATER = dict(culverts=False) turns them off.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

TOOLS = Path(__file__).resolve().parent
MAP = "testbed_culverts"
X0, Y0 = 500000.0, 4400000.0
bad = 0
STREAMS = {                                            # name: (kind, points downstream, OSM tags)
    "straight": ("stream", [(300, 100), (700, 100)], {}),
    "skewed": ("stream", [(350, 120), (680, 450)], {}),
    "river": ("river", [(300, 520), (700, 520)], dict(width="7")),
    "stone": ("stream", [(300, 600), (700, 600)], {}),
    "beside": ("stream", [(400, 640), (491, 680), (400, 720)], {}),
    "bridge": ("stream", [(300, 770), (700, 770)], {}),
    "low": ("stream", [(300, 940), (700, 940)], {}),
}
CONFIG = """
STRUCTURES = [dict(start=(500500, 4400597), end=(500500, 4400603), kind="culvert", style="stone"),
              dict(start=(500500, 4400758), end=(500500, 4400782), kind="bridge")]
"""


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def road_z(y):
    return 604.0 - 3.7 * np.clip((y - 830) / 50, 0, 1)


def ground(x, y):
    """The plain, that falls 1 % to the east, with the embankment of the road (1:1.5), open under the bridge."""
    g = 600.0 - 0.01 * (x - 500)
    fill = road_z(y) - 0.2 - np.maximum(np.abs(x - 500) - 5, 0) / 1.5
    return np.where(np.abs(y - 770) < 10, g, np.maximum(g, fill))


def stage(ws):
    d = ws / "maps" / MAP
    (d / "data" / "osm").mkdir(parents=True)
    (d / "data" / "dem").mkdir()
    cfg = (TOOLS.parent / "maps" / "testbed" / "river.py").read_text(encoding="utf-8")
    (d / "config.py").write_text(cfg + CONFIG, encoding="utf-8")
    os.environ["ASSETTOMAPPER_WORKSPACE"] = str(ws)
    sys.argv = [sys.argv[0], "--map", MAP]
    X, Y = np.meshgrid(np.arange(-247.5, 1250, 5.0), np.arange(-247.5, 1250, 5.0))
    np.save(d / "data" / "dem" / "mdt05.npy", ground(X, Y).astype(np.float32))
    (d / "data" / "dem" / "mdt05_meta.json").write_text(json.dumps(dict(crs="EPSG:25830", x0=X0 - 247.5, y0=Y0 - 247.5, res=5.0,
                                                                       shape=list(X.shape), sea=False)))
    pts = [[500.0, float(y)] for y in np.arange(10, 991, 2.0)]
    (d / "network.json").write_text(json.dumps(dict(
        window=dict(x0=X0, y0=Y0, w=1000.0, h=1000.0), nodes=[], sections=dict(secondary=dict(hw=3.0, edge_line=2.85, center="dashed")),
        strokes=[dict(id=0, ref="R-1", cls="secondary", ends=["mapend", "mapend"], pts=pts)])))
    import mapcfg as M
    T = M.to_lonlat()
    els = []
    for i, (name, (kind, p, tags)) in enumerate(STREAMS.items()):
        lon, lat = T.transform(*(np.array(p, float) + [X0, Y0]).T)
        els.append(dict(type="way", id=i + 1, tags=dict(waterway=kind, name=name, **tags),
                        geometry=[dict(lon=a, lat=b) for a, b in zip(lon, lat)]))
    M.OSM.write_text(json.dumps(dict(elements=els)), encoding="utf-8")
    (M.OSM.parent / "dams.json").write_text(json.dumps(dict(elements=els)), encoding="utf-8")       # the same ones again, as downloaded
    (M.OSM.parent / "water_areas.json").write_text('{"elements": []}', encoding="utf-8")


def heights(P, T, q):
    """Height of a mesh at the points q (plan), -inf outside it."""
    out = np.full(len(q), -np.inf)
    for a, b, c in P[T]:
        m = np.column_stack([b[:2] - a[:2], c[:2] - a[:2]])
        if abs(np.linalg.det(m)) < 1e-9:
            continue
        u, v = np.linalg.solve(m, (q - a[:2]).T)
        k = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6)
        out[k] = np.maximum(out[k], a[2] + u[k] * (b[2] - a[2]) + v[k] * (c[2] - a[2]))
    return out


def run():
    import build_track as bt
    import culverts
    import structures as SX
    import water
    lines = []
    bt.log = lambda *a: None
    sample, _ = bt.load_dem()
    strokes = [bt.Stroke(d) for d in bt.NET["strokes"]]
    SX.detect(strokes)
    for st in strokes:
        st.z = road_z(st.xy[:, 1])
    SX.classify(strokes, sample, bt.log)
    bt.surface.prepare(strokes, {})
    wat = water.Water(sample, strokes)
    tiles = bt.build_terrain(sample, (0, 0, 1000, 1000), strokes, shore=wat.shore())
    wat.carve(tiles)
    tz = bt.terrain_sampler(tiles)
    before = [t[5].copy() for t in tiles]
    drawn = {id(rv): wat.runs(rv) for rv in wat.rivers}
    mouths = culverts.place(strokes, wat, tz, lines.append)

    print("1. where there is a mouth")
    by = {n: [m for m in mouths if m.name == n] for n in STREAMS}
    west_east = lambda ms: len(ms) == 2 and sorted(np.sign(m.P[0] - 500) for m in ms) == [-1, 1]
    for n in ("straight", "skewed"):
        check(west_east(by[n]) and all(m.pipe and not m.stone for m in by[n]), f"{n} stream: a pipe on each side")
    check(west_east(by["river"]) and all(not m.pipe and m.cells == 3 and m.w == 7 for m in by["river"]), "river: a box of 3 cells on each side")
    check(west_east(by["stone"]) and all(not m.pipe and m.stone for m in by["stone"]), "bridge that is a culvert: a box of stone on each side")
    for n, why in (("beside", "a stream beside the road"), ("bridge", "under a bridge"), ("low", "where the road is too low")):
        check(not by[n], f"none {why}")
    check("2 left out" in lines[0], f"log: {lines[0]}")
    check(all(m.out[0] * np.sign(m.P[0] - 500) > 0.5 for m in mouths), "they look away from the road")

    print("2. clear of the road")
    clear, over = np.inf, -np.inf
    for m in mouths:
        e = m.earth(tz, wat)
        P = np.vstack([p for _, _, p, _, _ in m.parts()] + ([e[0][np.unique(e[1])]] if e else []))
        shown = P[:, 2] > tz(P[:, 0], P[:, 1]) + 0.02
        clear = min(clear, float(culverts._to_asphalt(wat, P[shown, :2]).min()))
        over = max(over, m.top - float(road_z(m.P[1])))
    check(clear > culverts.ROAD_CLEAR - 0.05, f"nearest visible point {clear:.1f} m from the asphalt")
    check(over < 0, f"the highest headwall is {-over:.1f} m under the road")
    check(all(np.array_equal(a, t[5]) for a, t in zip(before, tiles)), "the terrain is the same")

    print("3. the opening")
    blocked = behind = 0
    shallow = np.inf
    for m in mouths:
        P, T = m.earth(tz, wat)
        A, B = np.meshgrid(np.linspace(-culverts.RECESS + 0.05, 3.0, 12), np.linspace(-0.45, 0.45, 7) * m.w)
        q = m.P + A.reshape(-1, 1) * m.out + B.reshape(-1, 1) * m.lf
        a = A.ravel()
        blocked += int((tz(*q.T) > m.zb + 0.35 * m.h).sum())
        blocked += int((heights(P, T, q[a > 0.05]) > m.zb).sum())
        shallow = min(shallow, m.h)
        A, B = np.meshgrid(np.linspace(-m.back, -0.2, 12), np.linspace(-0.95, 0.95, 9) * m.half)
        q = m.P + A.reshape(-1, 1) * m.out + B.reshape(-1, 1) * m.lf
        behind += int((np.maximum(heights(P, T, q), tz(*q.T)) < m.top - 0.1).sum())
    check(blocked == 0, f"{blocked} points with ground in front of an opening")
    check(shallow >= culverts.MIN_H, f"the lowest opening is {shallow:.2f} m over the bed")
    check(behind == 0, f"{behind} holes behind the headwalls")
    dark = [p for m in mouths for mat, role, p, _, _ in m.parts() if mat == "culvert_dark" and role == "vis"]
    check(len(dark) == len(mouths), "the dark is only visual")

    print("4. the water")
    parts = culverts.water_meshes(mouths)
    ribbon = np.vstack([p for n, p, _, _ in wat.meshes(tz)])
    joined = left = short = 0
    for m, (_, p, _, t) in zip(mouths, parts):
        n = len(p) // 2
        joined += all(np.linalg.norm(ribbon - p[k], axis=1).min() < 1e-6 for k in (0, n))
        mid = (p[n - 1] + p[-1])[:2] / 2
        short += (mid - m.P) @ m.out > -culverts.RECESS
        r = ribbon[:, :2] - m.P
        left += int((((r @ m.out) < 0) & ((r @ m.out) > -12) & (np.abs(r @ m.lf) < 6)).sum())
    check(joined == len(mouths), f"{joined} of {len(mouths)} start at the last row of the ribbon")
    check(short == 0, "all reach the dark")
    check(left == 0, f"{left} points of a ribbon behind a mouth")
    check(all(abs(len(drawn[id(rv)]) - len(wat.runs(rv))) == 0 for rv in wat.rivers), "every ribbon still has all its stretches")

    print("5. trees, and off")
    f = culverts.drop(mouths)
    q = np.array([m.P + 2.0 * m.out for m in mouths]); far = np.array([m.P + 15.0 * m.out for m in mouths])
    check(f(*q.T).all() and not f(*far.T).any(), "nothing grows in front of a mouth")
    water._W["culverts"] = False
    check(culverts.place(strokes, wat, tz, lines.append) == [], "culverts=False: none")


def main():
    sys.path.insert(0, str(TOOLS))
    tmp = tempfile.mkdtemp(prefix="am_culverts_")
    try:
        stage(Path(tmp))
        run()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("culverts: ALL OK" if not bad else f"culverts: {bad} FAILED")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
