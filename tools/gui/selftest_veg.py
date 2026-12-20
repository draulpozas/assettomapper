"""Checks the vegetation code of phase 3 (biomes, zones, the GUI zone editor, new_map.py with a biome). Copies only.

Usage:  .venv\\Scripts\\python.exe tools\\gui\\selftest_veg.py [<maps folder>]
Default maps folder: the workspace's (for the biome proposals and the chestnut grove of rozas_cadalso, read only).
  1. every biome gives non-negative weights for its species only, in both seasons;
  2. the proposal for the centre of each known map is the biome it comes from;
  3. biome spain_gredos + the chestnut grove as a TREE_ZONES entry = the tree_weights() of rozas_cadalso (numerically);
  4. edit_zones_cfg adds, edits and deletes a zone changing only TREE_ZONES, and refuses a TREE_ZONES with comments;
  5. the crop catalogue, the OSM tags it understands, the forms of CROPS and the GUI editor of CROP_ZONES;
  6. new_map.py writes the proposed TREE_BIOME, and the new config gives species and weights without tree_weights();
  7. the fallbacks for missing sprites and the palm rules.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path[:0] = [str(HERE), str(TOOLS)]
import biomes  # noqa: E402
import configio  # noqa: E402
import crops  # noqa: E402

# places of the plan of the biomes (lat, lon), checked without any map
PLACES = [("Arriondas", 43.39, -5.19, "spain_atlantic"), ("Pontevedra", 42.43, -8.65, "spain_atlantic"),
          ("Bielsa", 42.63, 0.22, "pyrenees"), ("Somport", 42.79, -0.53, "pyrenees"), ("Ripoll", 42.20, 2.19, "pyrenees"),
          ("Cadaques", 42.29, 3.28, "spain_mediterranean"), ("Elba", 42.77, 10.27, "italy_tuscan"),
          ("Cagliari", 39.22, 9.11, "sardinia_corsica"), ("Caceres", 39.47, -6.37, "spain_dehesa"),
          ("Almeria", 36.84, -2.46, "spain_southeast"), ("Laguardia", 42.55, -2.58, "spain_rioja"),
          ("Turin", 45.07, 7.69, "generic"), ("Gran San Bernardo", 45.87, 7.17, "generic_mountains")]
bad = 0
EXPECT = {"rozas_cadalso": "spain_gredos", "entrepinos_guisando": "spain_gredos", "sierra_norte": "spain_guadarrama",
          "rioja_alavesa": "spain_rioja", "cap_de_creus": "spain_mediterranean", "elba": "italy_tuscan",
          "gran_san_bernardo": "generic_mountains", "albacete": "spain_interior", "albacete3": "spain_interior"}


def fail(msg):
    global bad
    bad += 1
    print("   FAIL", msg)


def smoothstep(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def rand_inputs(n=4000, seed=1):
    r = np.random.default_rng(seed)
    z = r.uniform(-20, 2800, n)
    shade = r.uniform(0, 1, n)
    f = {k: r.uniform(0, 1, n) * (r.random(n) < 0.4) for k in ("broadleaved", "needleleaved", "mixed")}
    f["any"] = np.clip(f["broadleaved"] + f["needleleaved"] + f["mixed"], 0, 1)
    return z, shade, f


def check_biomes():
    z, shade, f = rand_inputs()
    for k, b in biomes.BIOMES.items():
        w = b["weights"](z, shade, smoothstep, f)
        extra = set(w) - set(b["species"])
        if extra:
            fail(f"{k}: weights for species not listed: {extra}")
        for sp, v in w.items():
            if np.any(np.asarray(v) < 0) or not np.all(np.isfinite(v)):
                fail(f"{k}: {sp} has negative or non-finite weights")
        for season in biomes.SEASONS:
            t = biomes.tree_species(dict(TREE_BIOME=k, SEASON=season))
            if list(t)[:len(b["species"])] != b["species"]:
                fail(f"{k}: species order of the table")
    if biomes.species_entry("castano", "summer")[1] == biomes.species_entry("castano", "autumn")[1]:
        fail("castano: same tint in summer and autumn")
    # a misspelt season is an error, not autumn
    for bad in ("otono", "Autumn", "spring "):
        try:
            biomes.tree_species(dict(TREE_BIOME="spain_interior", SEASON=bad))
            fail(f"SEASON = {bad!r} was accepted")
        except SystemExit:
            pass
    # autumn palettes: weights add up to 1, the ends of each palette are not the main tones, aliases and palette=False
    import seasons
    for key in seasons.PALETTES:
        w = [x[2] for x in seasons.tones(key)]
        if abs(sum(w) - 1) > 1e-9 or not 0.05 < w[-1] < 0.4:
            fail(f"palette {key}: weights {w}")
    if seasons.palette_key("castagno") != "castano" or seasons.palette_key("x", "proc_haya") != "haya":
        fail("palette aliases")
    if seasons.palette_key("pino", "pine_tree_01") is not None or seasons.palette_for("haya", ("proc_haya", (1,) * 3, 1, 9, dict(palette=False)), "autumn"):
        fail("evergreens have no palette; palette=False keeps the hand-written tint")
    if seasons.palette_for("haya", ("proc_haya", (1,) * 3, 1, 9), "summer") or seasons.palette_for("haya", ("proc_haya", (1,) * 3, 1, 9), "winter"):
        fail("summer and winter have no palette")
    if biomes.species_entry("haya", "winter")[1] != biomes.species_entry("haya", "summer")[1]:
        fail("winter uses the summer tints (the leafless render and duller evergreens)")
    xs, ys = np.random.default_rng(3).uniform(0, 2000, (2, 4000))
    ix = seasons.tone_index("haya", seasons.tone_u(xs, ys, np.random.default_rng(4).random(4000)))
    if len(set(ix.tolist())) < 5:
        fail("beech: fewer than 5 tones on a 2 km square")
    t = biomes.tree_species(dict(TREE_BIOME="spain_interior", TREE_SPECIES={"pino": ("pine_tree_01", (1, 1, 1), 1.0, 20.0)},
                                 TREE_ZONES=[dict(species="haya", poly=[(0, 0), (1, 0), (0, 1)])]))
    if t["pino"][3] != 20.0 or "haya" not in t:
        fail("TREE_SPECIES override or zone species not in the table")
    for key in seasons.SPRING:
        w = [x[2] for x in seasons.tones("spring:" + key)]
        if abs(sum(w) - 1) > 1e-9:
            fail(f"spring palette {key}: weights must add up to 1")
    if set(seasons.PALETTES) - set(seasons.SPRING):
        fail("spring: every autumn palette needs a spring one")
    if seasons.palette_for("haya", ("proc_haya", (1,) * 3, 1, 9), "spring") != "spring:haya" or seasons.palette_for("pino", ("pine_tree_01", (1,) * 3, 1, 9), "spring"):
        fail("spring palette of a deciduous species, none for an evergreen")
    import decals
    if [decals.leaf_class(c) for c in ((0.6, 0.1, 0.1), (0.7, 0.35, 0.1), (0.8, 0.7, 0.2), (0.4, 0.28, 0.15), (0.3, 0.5, 0.2))] != ["red", "orange", "yellow", "brown", None]:
        fail("fallen leaves: class of each crown colour (green drops none)")
    import snow
    if snow.settings(dict(TREE_BIOME="pyrenees"), 42.5, 0.5) != (1100.0, 1500.0) or snow.settings(dict(TREE_BIOME="spain_dehesa"), 39, -6) is not None:
        fail("snow: the biome table (pyrenees has a line, dehesa has none)")
    if snow.settings(dict(TREE_BIOME="pyrenees", SNOW=None), 42.5, 0.5) is not None or snow.settings(dict(TREE_BIOME="pyrenees", SNOW=dict(line=900)), 42.5, 0.5) != (900.0, 1500.0):
        fail("snow: SNOW = None is off and a missing key comes from the biome")
    for bad in (dict(TREE_BIOME="spain_dehesa", SNOW=dict(line=900)), dict(SNOW=dict(line=900, full=800)), dict(SNOW=dict(altura=1)), dict(SNOW="si")):
        try:
            snow.settings(dict(TREE_BIOME="pyrenees", **bad) if "TREE_BIOME" not in bad else bad, 42.5, 0.5)
        except SystemExit:
            continue
        fail(f"snow: {bad} must be an error")
    xs, ys = np.meshgrid(np.arange(0, 600, 3.0), np.arange(0, 600, 3.0))
    share = [float(snow.amount(xs, ys, snow.cover(xs, ys, np.full_like(xs, z), 0 * xs, 1000, 1400)).mean()) for z in (900, 1100, 1250, 1500)]
    if share[0] != 0 or share[-1] < 0.99 or not (0.05 < share[1] < share[2] < 0.95):
        fail(f"snow: cover by altitude should rise from none to all white, got {share}")
    print(f"  1. {len(biomes.BIOMES)} biomes, {len(biomes.SPECIES)} species")


def check_proposals(maps: Path):
    from pyproj import Transformer
    n = 0
    for mid, want in EXPECT.items():
        c = maps / mid / "config.py"
        if not c.exists():
            continue
        ns = configio.load(c)[1]
        w = ns["WINDOW"]
        lon, lat = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True).transform(w["x0"] + w["w"] / 2, w["y0"] + w["h"] / 2)
        got = biomes.propose(lat, lon)[0]
        n += 1
        if got != want:
            fail(f"{mid}: proposed {got}, expected {want}")
    for name, lat, lon, want in PLACES:
        got = biomes.propose(lat, lon)[0]
        if got != want:
            fail(f"{name}: proposed {got}, expected {want}")
    if biomes.propose(48.85, 2.35)[0] != "generic" or biomes.propose(48.85, 2.35, 2000)[0] != "generic_mountains":
        fail("generic / high mountain rule")
    print(f"  2. proposals checked on {len(PLACES)} places and {n} maps")


def check_chestnut(maps: Path):
    c = maps / "rozas_cadalso" / "config.py"
    if not c.exists():
        print("  3. skipped: no rozas_cadalso")
        return
    ns = configio.load(c)[1]
    zone = dict(name="Castañar", species="castano", weight=2.0, poly=list(ns["CHESTNUT_ZONE"]), z=(700, 1350), aspect=1.0, edge=150)
    cfg = dict(TREE_BIOME="spain_gredos", TREE_ZONES=[zone])
    z, shade, f = rand_inputs(20000, 2)
    xs = np.array([p[0] for p in zone["poly"]]); ys = np.array([p[1] for p in zone["poly"]])
    r = np.random.default_rng(3)
    xy = (r.uniform(xs.min() - 600, xs.max() + 600, len(z)), r.uniform(ys.min() - 600, ys.max() + 600, len(z)))
    z = r.uniform(500, 1600, len(z))
    a = ns["tree_weights"](z, shade, smoothstep, f, xy)
    b = biomes.weight_function(cfg)(z, shade, smoothstep, forest=f, xy=xy)
    pine = "pinonero", "resinero", "silvestre"            # the biome splits the pine by altitude
    total = sum(b[k] for k in pine)
    b = {("pino" if k == pine[0] else k): (total if k == pine[0] else v) for k, v in b.items() if k not in pine[1:]}
    if list(a) != list(b):
        fail(f"chestnut: species order {list(a)} != {list(b)}")
    worst = max(float(np.max(np.abs(np.asarray(a[k]) - np.asarray(b[k])))) for k in a)
    if worst > 1e-9:
        fail(f"chestnut: weights differ by {worst}")
    print(f"  3. chestnut grove as a zone = rozas_cadalso tree_weights() (max difference {worst:.1e})")


def check_zone_editor():
    import server
    tb = TOOLS.parent / "maps" / "testbed" / "config.py"
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "config.py"
        f.write_bytes(tb.read_bytes())
        src0 = f.read_text(encoding="utf-8")
        ns = configio.load(f)[1]
        w = ns["WINDOW"]
        from pyproj import Transformer
        inv = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
        ll = [list(reversed(inv.transform(w["x0"] + dx, w["y0"] + dy))) for dx, dy in ((200, 200), (900, 250), (600, 900))]
        server.edit_zones_cfg(f, dict(op="set", i=None, points=ll, name="beech", species="haya", weight=2, zmin="900", zmax="", aspect=1))
        ns1 = configio.load(f)[1]
        zn = ns1["TREE_ZONES"][0]
        if zn["species"] != "haya" or zn["z"] != (900.0, None) or zn["aspect"] != 1.0 or "edge" in zn:
            fail(f"zone written as {zn}")
        if max(abs(a - (w["x0"] + dx)) + abs(b - (w["y0"] + dy)) for (a, b), (dx, dy) in zip(zn["poly"], ((200, 200), (900, 250), (600, 900)))) > 2:
            fail(f"zone polygon {zn['poly']}")
        diff = set(k for k in set(ns) | set(ns1) if not callable(ns.get(k)) and repr(ns.get(k)) != repr(ns1.get(k)) and not k.startswith("__"))
        if diff != {"TREE_ZONES"}:
            fail(f"zone add changed {diff}")
        server.edit_zones_cfg(f, dict(op="set", i=0, points=ll, name="beech 2", species="castano", weight=1.5, aspect=-1, edge=80))
        zn = configio.load(f)[1]["TREE_ZONES"][0]
        if zn["species"] != "castano" or zn["edge"] != 80.0 or "z" in zn:
            fail(f"zone edit gave {zn}")
        server.edit_zones_cfg(f, dict(op="del", i=0))
        if configio.load(f)[1]["TREE_ZONES"] != []:
            fail("zone delete")
        if not f.read_text(encoding="utf-8").startswith(src0.rstrip("\r\n")[:2000]):
            fail("the start of the file changed")
        try:
            server.edit_zones_cfg(f, dict(op="set", i=None, points=ll, species="unknown_tree"))
            fail("unknown species accepted")
        except configio.ConfigError:
            pass
        f.write_text(src0 + "\nTREE_ZONES = [  # hand-written\n]\n", encoding="utf-8")
        try:
            server.edit_zones_cfg(f, dict(op="set", i=None, points=ll, species="haya"))
            fail("TREE_ZONES with a comment was rewritten")
        except configio.ConfigError:
            pass
        v = server.veg_info(configio.load(f)[1], configio.scan(f.read_text(encoding="utf-8")), Path(td))
        if not v["custom"] or v["zones_editable"]:
            fail(f"veg_info of the testbed copy: custom={v['custom']} editable={v['zones_editable']}")
    print("  4. zone editor: add / edit / delete touch only TREE_ZONES; comments and unknown species refused")


def check_crops():
    import server
    for c in crops.TREES:
        biomes.species_entry(c, "summer")
    for k, b in biomes.BIOMES.items():
        if b.get("orchard") not in crops.TREES:
            fail(f"{k}: orchard = {b.get('orchard')}")
    for tags, want in [(dict(landuse="orchard", trees="olive_trees"), "olivo"), (dict(landuse="orchard", crop="olives"), "olivo"),
                       (dict(landuse="orchard", trees="orange_trees"), "citrico"), (dict(landuse="farmland", crop="cítrics"), "citrico"),
                       (dict(landuse="orchard", trees="almond_trees"), "almendro"), (dict(landuse="orchard", species="Prunus dulcis"), "almendro"),
                       (dict(landuse="orchard", trees="cherry_trees"), "frutal"), (dict(landuse="orchard", trees="avocado"), "aguacate"),
                       (dict(landuse="orchard"), "unknown"), (dict(landuse="orchard", crop="vegetable"), None),
                       (dict(landuse="farmland"), None), (dict(landuse="farmland", crop="pearl_millet"), None),
                       (dict(landuse="farmland", crop="tomates;bananas;uvas;olivas"), None), (dict(landuse="farmland", crop="grape"), None),
                       (dict(landuse="vineyard", crop="grape"), None), (dict(landuse="farmland", crop="lavender"), None),
                       (dict(landuse="farmland", crop="olive;grape"), None), (dict(landuse="orchard", crop="raspberries"), None),
                       (dict(landuse="orchard", trees="orange"), "citrico")]:
        if crops.classify(tags) != want:
            fail(f"classify({tags}) = {crops.classify(tags)}, expected {want}")
    here = (40.3, -4.5)
    if crops.active({}) or crops.active(dict(CROPS=None)) or not crops.active(dict(CROPS="auto")):
        fail("crops.active")
    if crops.unknown_crop(dict(CROPS="auto"), here) != "olivo" or crops.unknown_crop(dict(CROPS="auto"), here, dict(citrico=20, olivo=2)) != "citrico" \
            or crops.unknown_crop(dict(CROPS=dict(unknown="almendro")), here, dict(citrico=20)) != "almendro" \
            or crops.unknown_crop(dict(CROPS="auto"), (48.85, 2.35), {}) != "frutal" \
            or crops.unknown_crop(dict(CROPS="auto"), (48.85, 2.35), dict(citrico=3, olivo=1)) != "citrico":
        fail("crops.unknown_crop")
    for bad_cfg in (dict(CROPS="yes"), dict(CROPS=dict(tree=True)), dict(CROPS=dict(unknown="mango")), dict(CROP_ZONES=[dict(crop="mango", poly=[(0, 0)] * 3)])):
        try:
            crops.settings(bad_cfg)
            fail(f"{bad_cfg} accepted")
        except SystemExit:
            pass
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "config.py"
        f.write_text('CRS = "EPSG:25830"\nWINDOW = dict(x0=500000.0, y0=4400000.0, w=2000.0, h=2000.0)\nSEASON = "summer"  # kept\n', encoding="utf-8")
        from pyproj import Transformer
        inv = Transformer.from_crs("EPSG:25830", "EPSG:4326", always_xy=True)
        ll = [list(reversed(inv.transform(500000 + a, 4400000 + b))) for a, b in ((200, 200), (300, 200), (300, 320))]
        server.edit_crop_zones_cfg(f, dict(op="set", i=None, points=ll, name="", crop="almendro", spacing=["6", "5,5"], angle="10"))
        server.edit_crop_zones_cfg(f, dict(op="set", i=None, points=ll, name="lav", crop="citrico", spacing=["6", ""], angle=""))
        z = configio.load(f)[1]["CROP_ZONES"]
        want = [dict(name="almendro", crop="almendro", poly=[(500200, 4400200), (500300, 4400200), (500300, 4400320)], spacing=(6.0, 5.5), angle=10.0),
                dict(name="lav", crop="citrico", poly=[(500200, 4400200), (500300, 4400200), (500300, 4400320)], spacing=(6.0, 6.0))]
        if z != want:
            fail(f"CROP_ZONES written as {z}")
        crops.settings(dict(CROP_ZONES=z))
        server.edit_crop_zones_cfg(f, dict(op="set", i=None, points=ll, name="", crop="lavanda", spacing=["1", "1"], angle="5"))
        if configio.load(f)[1]["CROP_ZONES"][2] != dict(name="lavanda", crop="lavanda", poly=want[0]["poly"]):
            fail("a field crop drawn by hand")
        server.edit_crop_zones_cfg(f, dict(op="del", i=2))
        server.edit_crop_zones_cfg(f, dict(op="del", i=0))
        src = f.read_text(encoding="utf-8")
        if configio.load(f)[1]["CROP_ZONES"] != want[1:] or 'SEASON = "summer"  # kept' not in src:
            fail("crop parcel delete")
        for body in (dict(op="set", points=ll, crop="mango"), dict(op="set", points=ll[:2], crop="olivo"), dict(op="set", points=ll, crop="olivo", spacing=["x"])):
            try:
                server.edit_crop_zones_cfg(f, body)
                fail(f"accepted {body}")
            except configio.ConfigError:
                pass
        v = server.veg_info(configio.load(f)[1], configio.scan(src), Path(td))
        if len(v["crop_zones"]) != 1 or v["crops_on"] or not v["crop_zones_editable"]:
            fail("veg_info of the crop parcels")
    print(f"  5. {len(crops.TREES)} tree crops; OSM tags, CROPS and the CROP_ZONES editor")


def check_fallbacks():
    models = {e["model"] for e in biomes.SPECIES.values()}
    old = {"pine_tree_01", "proc_encina", "proc_melojo", "proc_haya", "proc_fresno", "proc_mata", "proc_chopo_lombardo"}
    if set(biomes.FALLBACK) - models:
        fail(f"fallbacks for models no species uses: {set(biomes.FALLBACK) - models}")
    if set(biomes.FALLBACK.values()) - old:
        fail(f"fallbacks to sprites the old pack may not have: {set(biomes.FALLBACK.values()) - old}")
    for k, rule in biomes.PALMS.items():
        if k not in biomes.BIOMES or not set(rule) <= {"coast", "inland"}:
            fail(f"PALMS[{k!r}]")
    print(f"  7. {len(biomes.FALLBACK)} fallbacks for missing sprites, palms in {len(biomes.PALMS)} biomes")


def check_new_map():
    with tempfile.TemporaryDirectory() as td:
        env = dict(os.environ, ASSETTOMAPPER_WORKSPACE=td, PYTHONIOENCODING="utf-8")
        (Path(td) / "maps").mkdir()
        r = subprocess.run([sys.executable, str(TOOLS / "new_map.py"), "veg_probe", "--center", "40.30", "-4.50", "--size", "4", "3"],
                           cwd=TOOLS.parent, env=env, capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            fail("new_map.py: " + r.stdout + r.stderr)
            return
        ns = configio.load(Path(td) / "maps" / "veg_probe" / "config.py")[1]
        if ns.get("TREE_BIOME") != "spain_gredos" or "tree_weights" in ns or ns.get("TREE_ZONES") != []:
            fail(f"new config: TREE_BIOME={ns.get('TREE_BIOME')}, tree_weights={'tree_weights' in ns}")
        sp = biomes.tree_species(ns)
        z, shade, f = rand_inputs(100)
        w = biomes.weight_function(ns)(z, shade, smoothstep, forest=f, xy=(np.zeros(100), np.zeros(100)))
        if not set(w) <= set(sp):
            fail("new config: weights for species without a table entry")
        r = subprocess.run([sys.executable, str(TOOLS / "new_map.py"), "veg_probe2", "--center", "48.85", "2.35", "--size", "2", "2",
                            "--biome", "italy_tuscan"], cwd=TOOLS.parent, env=env, capture_output=True, text=True, encoding="utf-8")
        if r.returncode or configio.load(Path(td) / "maps" / "veg_probe2" / "config.py")[1].get("TREE_BIOME") != "italy_tuscan":
            fail("new_map.py --biome")
    print("  6. new_map.py writes the proposed biome (and --biome); the new config needs no tree_weights()")


def main():
    if len(sys.argv) > 1:
        maps = Path(sys.argv[1])
    else:
        from workspace import MAPS
        maps = MAPS
    check_biomes()
    check_proposals(maps)
    check_chestnut(maps)
    check_zone_editor()
    check_crops()
    check_new_map()
    check_fallbacks()
    print("OK" if not bad else f"{bad} problem(s)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
