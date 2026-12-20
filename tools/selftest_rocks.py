"""Checks the rock mask (rocks.py) on an invented 1 x 1 km map, without building a track. Takes a few seconds.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_rocks.py
The invented ground has, from west to east: a flat light field; an uneven slope of 17 degrees with light rock among scrub;
and a step of 60 m at 60 degrees, then one of 42, each half light and half with trees. It checks what is rock, what is
wall, that nothing is rock next to the road, on a field of OSM or on a track, and the shapes of OSM.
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
    print("all ok" if not bad else f"{bad} FAILED")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
