"""Vegetation biomes: reusable tree species and weights, so that a map does not need its own tree_weights().

A map's trees come from three layers (trees.py):
  1. the biome (config TREE_BIOME): species with their tints for SEASON, and a weight per species from the altitude,
     the slope's aspect (shade) and the leaf type of the OSM forest patches;
  2. special zones on top (config TREE_ZONES): a polygon where one species gets extra weight, within an altitude
     band and with a preferred aspect;
  3. a config that defines tree_weights() keeps it: the function rules, and biome and zones are ignored.
TREE_SPECIES in the config replaces or adds species of the biome by name (to change a tint or a model).

No mapcfg here: the GUI and new_map.py use this module without an active map.

  .venv\\Scripts\\python.exe tools\\biomes.py [<lat> <lon> [<median altitude m>]]   lists the biomes / proposes one
"""
from __future__ import annotations

import inspect

# ------------------------------------------------------------------------------------------- species
# species -> model (folder of assets/sprites), tint (r, g, b) in autumn and in summer, saturation, mean height m,
# colour on out/trees_map.png. Evergreens have the same tint in both seasons. Several species share a model and
# look different by their tint and height (quejigo = proc_melojo, leccio / alcornoque = proc_encina…).
SPECIES = {
    "pino":       dict(model="pine_tree_01",        autumn=(0.95, 1.00, 0.92), summer=None, sat=1.00, h=14.0, color="#1f4d2b"),
    "abeto":      dict(model="fir_sapling_medium",  autumn=(0.85, 0.95, 0.88), summer=None, sat=0.95, h=18.0, color="#2a5a40"),
    "alerce":     dict(model="proc_alerce",         autumn=(1.05, 1.05, 0.85), summer=(0.90, 1.00, 0.85), sat=1.00, h=17.0, color="#8a9a30"),
    "encina":     dict(model="proc_encina",         autumn=(0.95, 0.98, 0.90), summer=None, sat=0.95, h=7.0, color="#40552e"),
    "alcornoque": dict(model="proc_encina",         autumn=(0.85, 0.90, 0.80), summer=None, sat=0.90, h=8.0, color="#4a5a30"),
    "leccio":     dict(model="proc_encina",         autumn=(0.80, 0.90, 0.78), summer=None, sat=0.90, h=9.0, color="#2f4a28"),
    "quejigo":    dict(model="proc_melojo",         autumn=(1.20, 0.95, 0.65), summer=(0.95, 1.00, 0.85), sat=1.00, h=10.0, color="#b5762c"),
    "melojo":     dict(model="proc_melojo",         autumn=(1.15, 0.95, 0.70), summer=(0.95, 1.02, 0.85), sat=1.00, h=11.0, color="#9a5a2a"),
    "castano":    dict(model="proc_castano",        autumn=(1.25, 1.00, 0.60), summer=(0.95, 1.05, 0.85), sat=1.05, h=15.0, color="#d08a1e"),
    "haya":       dict(model="proc_haya",           autumn=(1.25, 1.02, 0.60), summer=(0.95, 1.05, 0.85), sat=1.05, h=15.0, color="#d9a12b"),
    "frondosa":   dict(model="proc_haya",           autumn=(1.15, 1.00, 0.70), summer=(0.95, 1.05, 0.80), sat=1.00, h=12.0, color="#5aa040"),
    "chopo":      dict(model="proc_chopo_lombardo", autumn=(1.20, 1.15, 0.65), summer=(0.95, 1.05, 0.85), sat=1.00, h=16.0, color="#e6cf3a"),
    "fresno":     dict(model="proc_fresno",         autumn=(1.15, 1.10, 0.70), summer=(0.95, 1.05, 0.85), sat=1.00, h=13.0, color="#c8b040"),
    "olivo":      dict(model="proc_olivo",          autumn=(1.00, 1.00, 1.00), summer=None, sat=1.00, h=5.0, color="#a8b890"),
    # crops (tools/crops.py): fruit trees kept low; an olive grove uses "olivo"
    "almendro":   dict(model="proc_fresno",         autumn=(1.60, 1.08, 0.50), summer=(1.02, 1.04, 0.82), sat=1.00, h=4.5, color="#e0b070"),
    "frutal":     dict(model="proc_haya",           autumn=(1.65, 0.92, 0.48), summer=(0.95, 1.05, 0.80), sat=1.00, h=4.0, color="#e07a3a"),
    "citrico":    dict(model="proc_encina",         autumn=(1.02, 1.14, 0.55), summer=None, sat=1.15, h=3.5, color="#2f9a3a"),
    "aguacate":   dict(model="proc_encina",         autumn=(0.88, 0.96, 0.55), summer=None, sat=1.05, h=6.0, color="#1f6a30"),
    "enebro":     dict(model="searsia_burchellii",  autumn=(1.25, 1.20, 1.05), summer=None, sat=0.90, h=3.5, color="#7a8a5a"),
    "boj":        dict(model="searsia_burchellii",  autumn=(0.95, 1.05, 0.90), summer=None, sat=0.90, h=1.8, color="#6a7a4a"),
    "macchia":    dict(model="proc_mata",           autumn=(0.90, 0.95, 0.80), summer=None, sat=0.90, h=3.0, color="#7a8a4a"),
    "matorral":   dict(model="proc_mata",           autumn=(1.05, 1.00, 0.85), summer=None, sat=0.95, h=2.2, color="#8a7a40"),
}
SEASONS = ("autumn", "summer")


# ------------------------------------------------------------------------------------- weight functions
# weights(z, shade, smoothstep, forest) -> species -> weight (arrays). z = altitude m, shade = 0 sunny side .. 1
# north-facing slope, forest = OSM forest patches by leaf type ('broadleaved', 'needleleaved', 'mixed', 'any', 0..1).
# The Spanish, Italian and alpine ones are the tree_weights() of the maps they come from, as they were.

def _spain_interior(z, shade, smoothstep, forest):          # maps/_template, albacete, test_cruces
    lowz = smoothstep((600 - z) / 60)
    return {
        "chopo":   lowz * 0.9,
        "encina":  1.0 - shade * 0.6,
        "quejigo": 0.6 + shade * 0.4,
        "pino":    (1 - lowz) * 0.5,
    }


def _spain_gredos(z, shade, smoothstep, forest):            # rozas_cadalso / entrepinos (the chestnut grove is a zone)
    lowz = smoothstep((700 - z) / 80)
    high = smoothstep((z - 1150) / 150)
    broad = forest["broadleaved"] + 0.5 * forest["mixed"]
    needle = forest["needleleaved"] + 0.5 * forest["mixed"]
    return {
        "castano": broad * smoothstep((z - 650) / 100) * (1 - 0.6 * high) * (0.6 + 0.8 * shade) * 3.0
                   + 0.05 * (1 - lowz) * shade,
        "melojo":  (1 - lowz) * (0.15 + 0.5 * shade + 0.4 * high) + 0.8 * broad,
        "pino":    (0.5 + 1.2 * needle) * (1 - 0.3 * lowz),
        "encina":  (1 - high) * (1 - 0.7 * shade) * 0.9 * (1 - 0.6 * broad),
        "enebro":  lowz * 0.35 * (1 - shade),
        "fresno":  lowz * 0.25,
    }


def _spain_guadarrama(z, shade, smoothstep, forest):        # sierra_norte
    low = smoothstep((1050 - z) / 80)
    high = smoothstep((z - 1350) / 120)
    valley = smoothstep((1180 - z) / 60) * (1 - low)
    broad = forest["broadleaved"] + 0.5 * forest["mixed"]
    needle = forest["needleleaved"] + 0.5 * forest["mixed"]
    return {
        "melojo": (1 - high) * (0.3 + 0.5 * shade) * (1 - 0.6 * low) + 1.2 * broad,
        "pino":   high * 1.5 + 1.6 * needle + 0.1,
        "encina": low * (1 - 0.6 * shade) * (1 - 0.6 * broad),
        "enebro": low * 0.4 * (1 - shade),
        "fresno": valley * 0.6 + low * 0.15,
        "chopo":  valley * 0.12,
    }


def _spain_rioja(z, shade, smoothstep, forest):             # rioja_alavesa
    lowz = smoothstep((660 - z) / 60)
    high = smoothstep((z - 950) / 120)
    return {
        "chopo":   lowz * 0.9,
        "encina":  (1 - high) * (1 - shade * 0.7) * 1.0 + lowz * 0.3,
        "quejigo": (1 - lowz) * 0.8 + shade * 0.4,
        "pino":    (1 - lowz) * 0.55,
        "haya":    (1 - lowz) * (high * 0.9 + shade * 0.8),
        "boj":     (1 - lowz) * (1 - high) * 0.35,
    }


def _spain_mediterranean(z, shade, smoothstep, forest):       # cap_de_creus
    low = smoothstep((200 - z) / 60)
    return {
        "pino":       0.8 + shade * 0.4,
        "alcornoque": 0.5 + shade * 0.5,
        "olivo":      low * 0.6 * (1 - shade),
        "matorral":   1.2 - shade * 0.5,
    }


def _italy_tuscan(z, shade, smoothstep, forest):            # elba
    low = smoothstep((180 - z) / 60)
    mid = smoothstep((z - 350) / 80) * (1 - smoothstep((z - 850) / 80))
    high = smoothstep((z - 750) / 100)
    broad = forest["broadleaved"] + 0.5 * forest["mixed"]
    needle = forest["needleleaved"] + 0.5 * forest["mixed"]
    return {
        "macchia": 1.2 * (1 - 0.5 * needle) + 1.5 * high,
        "leccio":  (0.7 + 0.6 * broad) * (1 - high) * (0.6 + 0.6 * shade),
        "pino":    (0.15 + 0.5 * low) * (1 - high) + 2.0 * needle,
        "castano": mid * shade * (0.4 + 1.5 * broad) * 1.6,
        "olivo":   low * (1 - shade) * 0.5 * (1 - forest["any"]),
    }


def _generic_mountains(z, shade, smoothstep, forest):       # gran_san_bernardo, plus the OSM leaf type
    low = smoothstep((1500 - z) / 150)
    broad = forest["broadleaved"] + 0.5 * forest["mixed"]
    needle = forest["needleleaved"] + 0.5 * forest["mixed"]
    return {
        "frondosa": low * (0.8 + 1.0 * broad),
        "abeto":    0.6 + shade * 0.6 + 1.0 * needle,
        "alerce":   (1 - low) * 0.9 + (1 - shade) * 0.3,
    }


def _generic(z, shade, smoothstep, forest):                 # new: broadleaves low, pines in between, firs high
    low = smoothstep((800 - z) / 100)
    high = smoothstep((z - 1400) / 150)
    mid = smoothstep((z - 600) / 100) * (1 - smoothstep((z - 1600) / 150))
    broad = forest["broadleaved"] + 0.5 * forest["mixed"]
    needle = forest["needleleaved"] + 0.5 * forest["mixed"]
    return {
        "frondosa": low * (0.6 + 0.5 * shade) + 1.5 * broad * (1 - high),
        "pino":     0.2 + mid * 0.6 * (1 - 0.5 * shade) + 1.5 * needle * (1 - high),
        "abeto":    high * (0.6 + 0.6 * shade) + 1.5 * needle * high,
        "matorral": 0.25 * (1 - shade) * (1 - 0.7 * forest["any"]),
    }


# --------------------------------------------------------------------------------------------- biomes
# species: order of TREE_SPECIES (also species only for fences / roundabouts, such as matorral); over: changes to the
# catalogue entry in this biome; boxes: (lat_min, lat_max, lon_min, lon_max) where it is proposed; suggest: options
# the GUI suggests with it (never forced); orchard: tree crop of the OSM orchards that do not say which (crops.py).
_COSTA = [(41.0, 42.5, 1.6, 3.4), (40.5, 41.2, 0.5, 1.6),          # Catalan coast (Costa Brava, Maresme, Tarragona)
          (38.0, 40.5, -0.6, 0.4),                                  # Valencia and Alicante coast
          (36.7, 38.0, -2.2, -0.6), (36.3, 36.9, -5.3, -2.2),       # Murcia / Almería and Granada / Málaga coast
          (38.6, 40.1, 1.1, 4.4)]                                   # Balearic Islands
BIOMES = {
    "spain_gredos": dict(
        orchard="olivo", name="Spain: Gredos / Sierra Oeste", source="rozas_cadalso, entrepinos_guisando (the chestnut grove is a zone)",
        species=["castano", "melojo", "pino", "encina", "enebro", "fresno", "matorral"],
        weights=_spain_gredos, boxes=[(40.0, 40.7, -6.0, -4.1)]),
    "spain_guadarrama": dict(
        orchard="olivo", name="Spain: Guadarrama / Sierra Norte", source="sierra_norte",
        species=["melojo", "pino", "encina", "enebro", "fresno", "chopo"], over=dict(pino=dict(h=16.0), chopo=dict(h=18.0)),
        weights=_spain_guadarrama, boxes=[(40.6, 41.2, -4.1, -3.3)]),
    "spain_rioja": dict(
        orchard="olivo", name="Spain: Rioja / Ebro valley", source="rioja_alavesa",
        species=["encina", "quejigo", "haya", "chopo", "pino", "boj"], over=dict(pino=dict(h=13.0)),
        weights=_spain_rioja, boxes=[(42.0, 42.9, -3.2, -1.6)]),
    "spain_mediterranean": dict(
        orchard="olivo", name="Spain: Mediterranean coast", source="cap_de_creus",
        species=["pino", "alcornoque", "olivo", "matorral"], over=dict(pino=dict(h=11.0), matorral=dict(h=1.5)),
        weights=_spain_mediterranean, boxes=_COSTA, suggest=dict(SEASON="summer", CANOPY="dry")),
    "italy_tuscan": dict(
        orchard="olivo", name="Italy: Tyrrhenian coast (Tuscany, Elba)", source="elba",
        species=["macchia", "leccio", "pino", "castano", "olivo"], over=dict(pino=dict(h=15.0), castano=dict(h=14.0)),
        weights=_italy_tuscan, boxes=[(41.5, 44.2, 9.5, 12.5)], suggest=dict(SEASON="summer", CANOPY="dry")),
    "generic_mountains": dict(
        orchard="frutal", name="Mountains (Alps and any high mountain)", source="gran_san_bernardo",
        species=["abeto", "alerce", "frondosa"], over=dict(abeto=dict(h=20.0)),
        weights=_generic_mountains, boxes=[(43.8, 47.8, 5.5, 16.5)], suggest=dict(SEASON="summer")),
    "spain_interior": dict(
        orchard="olivo", name="Spain: interior (Meseta)", source="maps/_template (albacete, test_cruces)",
        species=["encina", "quejigo", "pino", "chopo"], over=dict(pino=dict(h=13.0)),
        weights=_spain_interior, boxes=[(35.8, 44.0, -9.6, 4.5)]),
    "generic": dict(
        orchard="frutal", name="Generic (anywhere else)", source="new",
        species=["frondosa", "pino", "abeto", "matorral"],
        weights=_generic, boxes=[]),
}
DEFAULT = "generic"
MOUNTAIN_Z = 1600.0          # m: median altitude of the window above which generic_mountains is proposed


def propose(lat: float, lon: float, median_z: float | None = None) -> tuple[str, str]:
    """(biome id, reason) for a map centred at lat, lon: the first biome whose box holds the centre (in the order of
    BIOMES, most specific first); outside all of them 'generic'. With the altitude (DEM downloaded), a median above
    MOUNTAIN_Z turns 'generic' or 'spain_interior' into 'generic_mountains'."""
    bid, why = DEFAULT, "outside every biome's area"
    for k, b in BIOMES.items():
        if any(a <= lat <= b_ and c <= lon <= d for a, b_, c, d in b["boxes"]):
            bid, why = k, f"the centre is in the area of {k}"
            break
    if median_z is not None and median_z > MOUNTAIN_Z and bid in ("generic", "spain_interior"):
        bid, why = "generic_mountains", f"median altitude {median_z:.0f} m > {MOUNTAIN_Z:.0f} m"
    return bid, why


# ------------------------------------------------------------------------------------------ resolution
def _get(cfg, name, default=None):
    return cfg.get(name, default) if isinstance(cfg, dict) else getattr(cfg, name, default)


def is_custom(cfg) -> bool:
    """The config defines its own tree_weights(): it rules (biome and zones are ignored)."""
    return callable(_get(cfg, "tree_weights"))


def biome_id(cfg, center_latlon=None) -> str:
    """TREE_BIOME of the config; without it, the proposal for the window's centre (if given) or 'generic'."""
    b = _get(cfg, "TREE_BIOME")
    if b is None:
        return propose(*center_latlon)[0] if center_latlon else DEFAULT
    if b not in BIOMES:
        raise SystemExit(f"TREE_BIOME = {b!r}: unknown biome; use one of {', '.join(BIOMES)}")
    return b


def species_entry(sp: str, season: str = "autumn", over: dict | None = None) -> tuple:
    """TREE_SPECIES tuple (model, tint, saturation, height) of a catalogue species for this season."""
    if sp not in SPECIES:
        raise SystemExit(f"tree species {sp!r} is not in tools/biomes.py SPECIES; add it to TREE_SPECIES in the config")
    e = dict(SPECIES[sp], **(over or {}))
    tint = e["summer"] if season == "summer" and e["summer"] else e["autumn"]
    return (e["model"], tuple(tint), e["sat"], e["h"])


def zones(cfg) -> list[dict]:
    return list(_get(cfg, "TREE_ZONES", None) or [])


def tree_species(cfg, bid: str | None = None) -> dict:
    """Species table for trees.py: the config's TREE_SPECIES if tree_weights() rules; otherwise the biome's species
    for SEASON, then TREE_SPECIES of the config (replaces or adds by name), then the species of the zones."""
    own = _get(cfg, "TREE_SPECIES", None)
    if is_custom(cfg):
        if not own:
            raise SystemExit("the config defines tree_weights() but no TREE_SPECIES")
        return dict(own)
    b = BIOMES[bid or biome_id(cfg)]
    season = _get(cfg, "SEASON", "autumn")
    out = {sp: species_entry(sp, season, b.get("over", {}).get(sp)) for sp in b["species"]}
    out.update(own or {})
    for zn in zones(cfg):
        if zn["species"] not in out:
            out[zn["species"]] = species_entry(zn["species"], season)
    return out


def tree_colors(cfg, species: dict) -> dict | None:
    """Colours of out/trees_map.png: TREE_COLORS of the config, else the catalogue's (biome maps only)."""
    c = _get(cfg, "TREE_COLORS", None)
    if c or is_custom(cfg):
        return c
    return {sp: SPECIES[sp]["color"] if sp in SPECIES else "#888888" for sp in species}


def in_polygon_soft(poly, x, y, edge: float):
    """0..1 inside the polygon (UTM), with a soft border of ~edge m (mean of 9 samples), as _in_chestnut_zone did."""
    import numpy as np
    from matplotlib.path import Path
    p = Path(poly)
    x, y = np.asarray(x, float), np.asarray(y, float)
    if not edge:
        return p.contains_points(np.column_stack([x, y])).astype(float)
    acc = np.zeros(len(x))
    for dx in (-edge, 0, edge):
        for dy in (-edge, 0, edge):
            acc += p.contains_points(np.column_stack([x + dx, y + dy]))
    return acc / 9.0


def zone_weight(zn: dict, z, shade, smoothstep, xy):
    """Extra weight of a zone at these points: weight × inside (soft border edge m) × altitude band z=(lo, hi) with
    ramps of `ramp` m × aspect factor (aspect > 0: more on north-facing slopes, 1 + aspect·shade; < 0: more on the
    sunny side, 1 − aspect·(1 − shade))."""
    w = in_polygon_soft(zn["poly"], xy[0], xy[1], float(zn.get("edge", 150.0)))
    band = zn.get("z")
    if band:
        r = float(zn.get("ramp", 100.0))
        lo, hi = band
        if lo is not None:
            w = w * smoothstep((z - lo) / r)
        if hi is not None:
            w = w * (1 - smoothstep((z - hi) / r))
    a = float(zn.get("aspect", 0.0))
    if a > 0:
        w = w * (1 + a * shade)
    elif a < 0:
        w = w * (1 - a * (1 - shade))
    return float(zn.get("weight", 1.0)) * w


def weight_function(cfg, bid: str | None = None):
    """The weight function trees.py calls with (z, shade, smoothstep, **kw): tree_weights() of the config if it has
    one; otherwise biome + zones, taking forest= and xy= (UTM)."""
    if is_custom(cfg):
        return cfg["tree_weights"] if isinstance(cfg, dict) else cfg.tree_weights
    b = BIOMES[bid or biome_id(cfg)]
    zs = zones(cfg)
    for zn in zs:
        if not zn.get("species") or not zn.get("poly") or len(zn["poly"]) < 3:
            raise SystemExit(f"TREE_ZONES: each zone needs species= and poly= (at least 3 UTM points): {zn!r}")

    def biome_weights(z, shade, smoothstep, forest, xy):
        w = dict(b["weights"](z, shade, smoothstep, forest))
        for zn in zs:
            extra = zone_weight(zn, z, shade, smoothstep, xy)
            w[zn["species"]] = w[zn["species"]] + extra if zn["species"] in w else extra
        return w
    return biome_weights


def describe(bid: str) -> str:
    b = BIOMES[bid]
    return f"{bid}: {b['name']} — {', '.join(b['species'])} (from {b['source']})"


def _check():
    """Every species of every biome is in the catalogue and has weights or is listed as extra."""
    for k, b in BIOMES.items():
        for sp in b["species"]:
            assert sp in SPECIES, (k, sp)
        assert inspect.signature(b["weights"]).parameters.keys() == {"z", "shade", "smoothstep", "forest"}, k


_check()

if __name__ == "__main__":
    import sys
    a = sys.argv[1:]
    if len(a) >= 2:
        bid, why = propose(float(a[0]), float(a[1]), float(a[2]) if len(a) > 2 else None)
        print(f"{bid} ({why})")
    else:
        for k in BIOMES:
            print(describe(k))
