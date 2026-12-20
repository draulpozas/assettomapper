"""Checks the riverside trees (riverside.py, water.shore, trees.species_for) on invented data, without building a track. Takes
under a minute.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_riverside.py [--trees]
In a temporary copy of the map of selftest_water.py it invents water on an invented valley and checks the distance to the
shore, the kind, the height over the water, the species, that the rest of the trees do not change, and TREE_RIVERS = None.
--trees also runs trees.py on that map (atlas, sizes and instances), about a minute more.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

TOOLS = Path(__file__).resolve().parent
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def rules():
    import biomes
    import riverside as R
    check(set(R.SPECIES) == set(biomes.BIOMES), "every biome has its riverside species")
    for k, (band, top) in R.BANDS.items():
        f = R.strength(k, np.linspace(0, band, 50))
        check(f[0] == top and f[-1] < 1e-9 and (np.diff(f) <= 1e-12).all(), f"{k}: from {top} at the shore to 0 at {band:.0f} m")
    check(R.strength("river", 40.0, 2.0) > 0 and R.settings(None) is None and R.settings(dict(reach=0)) is None
          and R.settings({}) == dict(reach=1.0), "reach and None")
    for t, a, want in ((dict(waterway="river"), None, "river"), (dict(waterway="stream", intermittent="yes"), None, "dry_stream"),
                       (dict(waterway="stream", tunnel="culvert"), None, None), (dict(waterway="canal"), None, None),
                       (dict(water="reservoir"), 5e5, "reservoir"), (dict(water="reservoir"), 2e3, None),
                       (dict(water="lake"), 2e3, "lake"), ({}, 2e4, "lake"), ({}, 2e3, None), (dict(name="Balsa Alta"), 2e4, None),
                       (dict(water="lagoon", salt="yes"), 2e4, None), *((dict(water=w), 2e4, None) for w in
                                                                    ("pond", "basin", "wastewater", "pool", "canal"))):
        check(R.kind_of(t, a) == want, f"{t}{'' if a is None else f', {a:.0f} m²'}: {want}")


def scene():
    import mapcfg as M
    import riverside as R
    import trees as T
    import water
    inv = M.to_lonlat()

    def way(i, tags, pts):
        ll = [inv.transform(M.WIN["x0"] + x, M.WIN["y0"] + y) for x, y in pts]
        return dict(type="way", id=i, tags=tags, geometry=[dict(lon=a, lat=b) for a, b in ll])

    def box(x0, y0, x1, y1):
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    ew = lambda y, x0=0, x1=2000: [(x0, y), (x1, y)]
    el = [way(1, dict(waterway="river"), ew(300)),                                       # 7 m wide
          way(2, dict(waterway="river"), ew(700)),                                       # in an outline of 100 m
          way(3, dict(natural="water", water="river"), box(0, 650, 2000, 750)),
          way(4, dict(waterway="stream"), ew(1000)), way(5, dict(waterway="stream", intermittent="yes"), ew(1100)),
          way(6, dict(waterway="canal"), ew(1200)), way(7, dict(natural="water", water="pond"), box(200, 1250, 500, 1350)),
          way(8, dict(natural="water", water="reservoir"), box(200, 1450, 1200, 1650)),
          way(9, dict(waterway="river"), ew(1550, 0, 1199)),                              # through the reservoir
          way(10, dict(waterway="river"), ew(1850))]                                     # between steep sides
    M.OSM.write_text(json.dumps(dict(elements=el)), encoding="utf-8")
    water._areas = lambda: ([], [])

    def sample(x, y):                                  # flat, and a gully with sides of 45 degrees at y = 1850
        return 500.0 + np.clip(np.abs(np.asarray(y, float) - 1850) - 3.5, 0, 60) * (np.abs(np.asarray(y) - 1850) < 100) + 0 * np.asarray(x)

    at = lambda y, x=1500.0: [a[0] for a in water.shore(np.array([x]), np.array([float(y)]), sample)]
    d, k, z, f = at(313.5)
    check(abs(d - 10) < 0.3 and k == "river" and z == 500, f"line: 13.5 m from the axis of a river of 7 m is {d:.1f} m")
    d, k, z, f = at(760)
    check(abs(d - 10) < 0.3 and k == "river", f"outline: {d:.1f} m to its shore, not to the centreline")
    check(at(700)[0] == 0 and at(700)[3] == 1, "in the water of an outline: 0 m")
    check(at(1005)[1] == "stream" and at(1103)[1] == "dry_stream", "streams, also intermittent ones")
    check(at(1200)[1] == "" and at(1300, 350)[1] == "", "nothing by a canal nor an irrigation pond")
    d, k, z, f = at(1653, 700)
    check(k == "reservoir" and abs(f - 0.2) < 0.05, f"reservoir: strength {f:.2f}, the river inside does not count")
    check(at(1550, 700)[1] == "reservoir", "nor in the middle of it")

    rng = np.random.default_rng(1)
    n = 200000
    x, y = rng.uniform(0, 2000, n), rng.uniform(0, 2000, n)
    z = sample(x, y)
    T.WEIGHTS = lambda z_, shade, s_: dict(encina=1.0 + 0 * z_, quejigo=1.0 + 0 * z_)
    T._PLACE = "spain_interior"

    def run(rivers):
        T.RIVERS = rivers; T.RIVERSIDE.clear()
        return T.species_for(x, y, z, np.random.default_rng(5), sample)
    off, on = run(None), run(R.settings({}))
    ch = off != on
    d, k, lv, f = water.shore(x, y, sample)
    check(not T._M.DEM_META.exists() or len(T.RIVERSIDE[-1]) == ch.sum(), f"{ch.sum()} trees changed, the others are the same")
    check(not ch[f == 0].any() and (z - lv)[ch].max() < R.ABOVE, f"none out of the bands, at most {(z - lv)[ch].max():.1f} m over the water")
    gully = (np.abs(y - 1850) < 30) & (z - 500 > R.ABOVE)
    check(gully.sum() > 500 and not ch[gully].any(), "none high on the sides of a gully")
    for kind in R.BANDS:
        m = (k == kind) & (z - lv < R.ABOVE)
        if m.any():
            e = f[m].mean()
            check(abs(ch[m].mean() - e) < 4 * np.sqrt(e * (1 - e) / m.sum()) + 1e-3, f"{kind}: {ch[m].mean():.3f} of the trees, {e:.3f} expected")
    bank, back = set(on[ch & (d < 4)]), set(on[ch & (d > 8)])
    check(bank == set(R.SPECIES["spain_interior"][0]) and back == set(R.SPECIES["spain_interior"][1]), f"shore {sorted(bank)}, behind {sorted(back)}")
    wide = run(R.settings(dict(reach=2.0))) != off
    dry = d > 0                                        # in the water nothing changes with it
    check(1.6 < wide[dry].sum() / ch[dry].sum() < 2.4, f"reach 2: {wide[dry].sum() / ch[dry].sum():.2f} times the trees on the banks")
    T.sea_distance = lambda a, b: np.asarray(a, float)          # the sea at x = 0
    meta = M.DEM_META.read_text(encoding="utf-8")
    M.DEM_META.write_text(json.dumps(dict(json.loads(meta), sea=True)), encoding="utf-8")
    c = run(R.settings({})) != off
    M.DEM_META.write_text(meta, encoding="utf-8")
    check(c.any() and not c[x < R.COAST].any(), f"none within {R.COAST:.0f} m of the sea")


def main():
    sys.path.insert(0, str(TOOLS))
    import selftest_water as SW
    full = "--trees" in sys.argv
    tmp = Path(tempfile.mkdtemp(prefix="am_riverside_"))
    try:
        SW.stage(tmp)
        sys.argv = [sys.argv[0], "--map", SW.MAP]
        with open(tmp / "maps" / SW.MAP / "config.py", "a", encoding="utf-8") as f:
            f.write("\nTREE_HEIGHTS = None\n")              # nothing to download
        if full:
            env = dict(os.environ, ASSETTOMAPPER_WORKSPACE=str(tmp), PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, str(TOOLS / "trees.py"), "--map", SW.MAP], env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace")
            print("\n".join("        " + q for q in (r.stdout + r.stderr[-1500:]).splitlines()))
            check(r.returncode == 0, "trees.py")
            if r.returncode == 0:
                i = np.load(tmp / "maps" / SW.MAP / "build/trees/instances.npz", allow_pickle=True)
                got = set(i["species"][np.unique(i["sp"])].tolist())
                check({"sauce", "aliso", "chopo"} <= got, f"planted: {sorted(got)}")
        rules()
        scene()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("riverside: ALL OK" if not bad else f"riverside: {bad} FAILED")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
