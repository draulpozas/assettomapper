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

import numpy as np

import riverside
import seasons

# ------------------------------------------------------------------------------------------- species
# species -> model (folder of assets/sprites), tint (r, g, b) in autumn and in summer, saturation, mean height m of
# the open form, colour on out/trees_map.png, and optionally the variants of the model it uses. The proc_* sprites
# come with natural colours, so their tints are near neutral: only the deciduous ones turn in autumn. Several species
# share a model and look different by their tint and height (quejigo = proc_melojo, leccio = proc_encina…).
def _sp(model, h, color, autumn=(1.0, 1.0, 1.0), summer=None, sat=1.0, variants=None):
    e = dict(model=model, autumn=autumn, summer=summer, sat=sat, h=h, color=color)
    if variants:
        e["variants"] = list(variants)
    return e


_GREEN = (1.0, 1.0, 1.0)                 # summer of the deciduous ones
SPECIES = {
    # pines and other conifers. "pino" is the pine of the maps and zones made before the biomes chose one of the four
    "pino":          _sp("pine_tree_01", 14.0, "#1f4d2b", (0.95, 1.00, 0.92)),
    "pinonero":      _sp("proc_pino_pinonero", 10.0, "#6a8a20"),
    "resinero":      _sp("proc_pino_resinero", 16.0, "#2f5a30"),
    "silvestre":     _sp("proc_pino_silvestre", 21.0, "#3a6a50"),
    "pino_negro":    _sp("proc_pino_negro", 12.0, "#173a28"),
    "carrasco":      _sp("proc_pino_resinero", 9.0, "#8a9a40", (1.15, 1.12, 0.85), sat=0.95),
    "abeto":         _sp("fir_sapling_medium", 18.0, "#2a5a40", (0.85, 0.95, 0.88), sat=0.95),
    "alerce":        _sp("proc_alerce", 19.0, "#8a9a30", (1.30, 1.08, 0.60), _GREEN),
    "cipres":        _sp("proc_cipres", 11.0, "#103020"),
    "enebro":        _sp("searsia_burchellii", 3.5, "#7a8a5a", (1.75, 1.85, 1.55), sat=1.0),
    "sabina":        _sp("searsia_burchellii", 5.0, "#5a6a40", (1.55, 1.65, 1.35), sat=1.0),
    # evergreen broadleaves
    "encina":        _sp("proc_encina", 8.0, "#40552e"),
    "alcornoque":    _sp("proc_alcornoque", 9.5, "#4a5a30"),
    "leccio":        _sp("proc_encina", 9.0, "#2f4a28", (0.92, 0.96, 0.92)),
    "olivo":         _sp("proc_olivo", 5.0, "#a8b890"),
    "eucalipto":     _sp("proc_eucalipto", 24.0, "#70a090"),
    # deciduous
    "roble":         _sp("proc_melojo", 13.0, "#4a7a20", (1.15, 0.98, 0.70), (0.95, 1.00, 0.90)),
    "quejigo":       _sp("proc_melojo", 10.0, "#b5762c", (1.20, 0.97, 0.68), _GREEN),
    "melojo":        _sp("proc_melojo", 11.0, "#9a5a2a", (1.30, 0.95, 0.62), _GREEN),
    "castano":       _sp("proc_castano", 14.0, "#d08a1e", (1.35, 1.05, 0.55), _GREEN),
    "haya":          _sp("proc_haya", 18.0, "#d9a12b", (1.45, 1.00, 0.55), _GREEN),
    "frondosa":      _sp("proc_haya", 12.0, "#5aa040", (1.25, 1.02, 0.68), _GREEN),
    "abedul":        _sp("proc_abedul", 12.0, "#c0d060", (1.40, 1.15, 0.55), _GREEN),
    "avellano":      _sp("proc_avellano", 5.0, "#90b030", (1.25, 1.08, 0.65), _GREEN),
    "chopo":         _sp("proc_chopo", 20.0, "#e6cf3a", (1.45, 1.20, 0.55), _GREEN),
    "chopo_lombardo": _sp("proc_chopo_lombardo", 20.0, "#f0e040", (1.45, 1.20, 0.55), _GREEN),
    "fresno":        _sp("proc_fresno", 14.0, "#c8b040", (1.25, 1.12, 0.65), _GREEN),
    "aliso":         _sp("proc_aliso", 13.0, "#307040", (1.05, 1.02, 0.85), _GREEN),
    "sauce":         _sp("proc_sauce", 9.0, "#a0c070", (1.25, 1.10, 0.65), _GREEN),
    # palms: only near houses and the coast (trees.py), or by hand with TREE_ZONES / TREE_ROWS
    "palmera":       _sp("proc_palmera", 13.0, "#d0c060"),
    "palmera_canaria": _sp("proc_palmera_canaria", 10.0, "#b0a030"),
    # crops (tools/crops.py): fruit trees kept low; an olive grove uses "olivo"
    "almendro":      _sp("proc_fresno", 4.5, "#e0b070", (1.60, 1.08, 0.50), (1.02, 1.04, 0.82)),
    "frutal":        _sp("proc_haya", 4.0, "#e07a3a", (1.65, 0.92, 0.48), (0.95, 1.05, 0.80)),
    "citrico":       _sp("proc_encina", 3.5, "#2f9a3a", (1.02, 1.14, 0.55), sat=1.15),
    "aguacate":      _sp("proc_encina", 6.0, "#1f6a30", (0.88, 0.96, 0.55), sat=1.05),
    # shrubs (second atlas of trees.py, no solid trunk)
    "boj":           _sp("proc_mata", 1.8, "#6a7a4a", (0.90, 1.05, 0.90)),
    "macchia":       _sp("proc_mata", 3.0, "#7a8a4a", (0.95, 0.98, 0.90)),
    "matorral":      _sp("proc_mata", 2.2, "#8a7a40"),
    "brezo":         _sp("proc_brezo", 1.5, "#7a5a6a", variants=(0, 1)),
    "jara":          _sp("proc_brezo", 1.7, "#a0a080", (1.00, 1.08, 0.90), variants=(2, 3)),
    "mata_seca":     _sp("proc_mata_seca", 0.9, "#c0a060"),
    "taray":         _sp("proc_taray", 4.0, "#b0a0a0"),
    "palmito":       _sp("proc_palmito", 1.1, "#80a060"),
    # clumps of the edge of a wood (TREE_LUSH, tools/lush.py): placed along the leafy road sides, never by the biomes
    # (borde_ribera also stands for bramble and reeds at the water's edge, tools/riverside.py)
    "borde_atlantico": _sp("proc_borde_atlantico", 3.5, "#5a8a30", (1.20, 1.04, 0.72), _GREEN),
    "borde_mediterraneo": _sp("proc_borde_mediterraneo", 3.5, "#5a6a30"),
    "borde_ribera":  _sp("proc_borde_ribera", 3.5, "#80a050", (1.25, 1.10, 0.68), _GREEN),
    "borde_pinar":   _sp("proc_borde_pinar", 3.5, "#4a6a38"),
}
# tallest tree of a species, m (tools/tree_sizes.py, TREE_SIZES); the others reach 2.1 times their mean height, the
# shrubs (trees.py) 1.4 times
HMAX = {"pino": 30.0, "silvestre": 35.0, "resinero": 25.0, "pinonero": 16.0, "pino_negro": 22.0, "carrasco": 20.0,
        "cipres": 25.0, "encina": 14.0, "leccio": 16.0, "alcornoque": 15.0, "olivo": 8.0, "eucalipto": 45.0,
        "roble": 22.0, "quejigo": 18.0, "melojo": 20.0, "castano": 25.0, "haya": 32.0, "frondosa": 22.0,
        "chopo": 32.0, "chopo_lombardo": 32.0, "fresno": 22.0, "palmera": 20.0, "palmera_canaria": 18.0}
# a sprite of the list that is not installed (an older sprite pack) falls back to the model used before it
FALLBACK = {"proc_pino_pinonero": "pine_tree_01", "proc_pino_resinero": "pine_tree_01",
            "proc_pino_silvestre": "pine_tree_01", "proc_pino_negro": "pine_tree_01", "proc_cipres": "proc_chopo_lombardo",
            "proc_alcornoque": "proc_encina", "proc_eucalipto": "proc_chopo_lombardo", "proc_abedul": "proc_fresno",
            "proc_avellano": "proc_fresno", "proc_aliso": "proc_fresno", "proc_sauce": "proc_fresno",
            "proc_brezo": "proc_mata", "proc_mata_seca": "proc_mata", "proc_taray": "proc_mata",
            "proc_palmito": "proc_mata", "proc_chopo": "proc_chopo_lombardo", "proc_palmera": "pine_tree_01",
            "proc_palmera_canaria": "pine_tree_01", "proc_borde_atlantico": "proc_mata",
            "proc_borde_mediterraneo": "proc_mata", "proc_borde_ribera": "proc_mata", "proc_borde_pinar": "proc_mata"}
# palms among the trees that stand near houses and near the sea, per biome (trees.py); "inland": also away from the
# sea, near houses and below INLAND_Z
PALMS = {"spain_southeast": dict(coast=0.35, inland=0.12), "spain_mediterranean": dict(coast=0.20),
         "sardinia_corsica": dict(coast=0.10), "italy_tuscan": dict(coast=0.10)}
PALM_KINDS = {"palmera": 0.6, "palmera_canaria": 0.4}
SEASONS = seasons.SEASONS


# ------------------------------------------------------------------------------------- weight functions
# weights(z, shade, smoothstep, forest) -> species -> weight (arrays). z = altitude m, shade = 0 sunny side .. 1
# north-facing slope, forest = OSM forest patches by leaf type ('broadleaved', 'needleleaved', 'mixed', 'any', 0..1).
# The Spanish, Italian and alpine ones are the tree_weights() of the maps they come from, as they were.

def _leaf(forest):
    """(broadleaved, needleleaved) from the OSM forest patches, the mixed ones half of each."""
    return (forest["broadleaved"] + 0.5 * forest["mixed"], forest["needleleaved"] + 0.5 * forest["mixed"])


def _pines(z, smoothstep, low=750.0, high=1200.0):
    """Shares (0..1, adding 1) of stone pine below `low`, Scots pine above `high` and maritime pine in between."""
    a = smoothstep((low + 60 - z) / 120)
    c = smoothstep((z - high + 75) / 150)
    return a, np.clip(1 - a - c, 0, 1), c


def _spain_interior(z, shade, smoothstep, forest):          # maps/_template, albacete, test_cruces
    lowz = smoothstep((600 - z) / 60)
    stone, maritime, scots = _pines(z, smoothstep, 800, 1150)
    pine = (1 - lowz) * 0.5
    return {
        "chopo":     lowz * 0.9,
        "encina":    1.0 - shade * 0.6,
        "quejigo":   0.6 + shade * 0.4,
        "pinonero":  pine * stone,
        "resinero":  pine * maritime,
        "silvestre": pine * scots,
    }


def _spain_gredos(z, shade, smoothstep, forest):            # rozas_cadalso / entrepinos (the chestnut grove is a zone)
    lowz = smoothstep((700 - z) / 80)
    high = smoothstep((z - 1150) / 150)
    broad, needle = _leaf(forest)
    stone, maritime, scots = _pines(z, smoothstep, 750, 1300)
    pine = (0.5 + 1.2 * needle) * (1 - 0.3 * lowz)
    return {
        "castano":   broad * smoothstep((z - 650) / 100) * (1 - 0.6 * high) * (0.6 + 0.8 * shade) * 3.0
                     + 0.05 * (1 - lowz) * shade,
        "melojo":    (1 - lowz) * (0.15 + 0.5 * shade + 0.4 * high) + 0.8 * broad,
        "pinonero":  pine * stone,
        "resinero":  pine * maritime,
        "silvestre": pine * scots,
        "encina":    (1 - high) * (1 - 0.7 * shade) * 0.9 * (1 - 0.6 * broad),
        "enebro":    lowz * 0.35 * (1 - shade),
        "fresno":    lowz * 0.25,
    }


def _spain_guadarrama(z, shade, smoothstep, forest):        # sierra_norte
    low = smoothstep((1050 - z) / 80)
    high = smoothstep((z - 1350) / 120)
    valley = smoothstep((1180 - z) / 60) * (1 - low)
    broad, needle = _leaf(forest)
    stone, maritime, scots = _pines(z, smoothstep, 800, 1150)
    pine = high * 1.5 + 1.6 * needle + 0.1
    return {
        "melojo":    (1 - high) * (0.3 + 0.5 * shade) * (1 - 0.6 * low) + 1.2 * broad,
        "pinonero":  pine * stone,
        "resinero":  pine * maritime,
        "silvestre": pine * scots,
        "encina":    low * (1 - 0.6 * shade) * (1 - 0.6 * broad),
        "enebro":    low * 0.4 * (1 - shade),
        "fresno":    valley * 0.6 + low * 0.15,
        "chopo":     valley * 0.12,
    }


def _spain_rioja(z, shade, smoothstep, forest):             # rioja_alavesa
    lowz = smoothstep((660 - z) / 60)
    high = smoothstep((z - 950) / 120)
    pine = (1 - lowz) * 0.55
    scots = smoothstep((z - 750) / 150)
    return {
        "chopo":     lowz * 0.9,
        "encina":    (1 - high) * (1 - shade * 0.7) * 1.0 + lowz * 0.3,
        "quejigo":   (1 - lowz) * 0.8 + shade * 0.4,
        "carrasco":  pine * (1 - scots),
        "silvestre": pine * scots,
        "haya":      (1 - lowz) * (high * 0.9 + shade * 0.8),
        "boj":       (1 - lowz) * (1 - high) * 0.35,
    }


def _pyrenees(z, shade, smoothstep, forest):
    low = smoothstep((1050 - z) / 120)
    high = smoothstep((z - 1700) / 120)
    mid = (1 - low) * (1 - high)
    broad, needle = _leaf(forest)
    return {
        "haya":       (1 - high) * smoothstep((z - 700) / 200) * (0.3 + 1.2 * shade + 1.0 * broad),
        "abeto":      mid * smoothstep((z - 1200) / 200) * (0.1 + 1.0 * shade + 0.6 * needle),
        "silvestre":  (1 - high) * (0.6 + 0.6 * (1 - shade) + 1.2 * needle),
        "abedul":     mid * 0.15 + 0.1 * high * np.clip(1 - needle, 0, 1),
        "quejigo":    low * (0.9 + 0.8 * broad),
        "boj":        low * 0.5 + mid * 0.15 * (1 - shade),
        "pino_negro": high * 2.0,
    }


def _spain_atlantic(z, shade, smoothstep, forest):
    low = smoothstep((450 - z) / 120)
    high = smoothstep((z - 850) / 150)
    broad, needle = _leaf(forest)
    return {
        "roble":     (1 - 0.7 * high) * (0.8 + 1.0 * broad) * (1 - 0.6 * needle),
        "castano":   (1 - high) * smoothstep((z - 100) / 150) * (0.5 + 0.6 * broad) * (1 - 0.5 * needle),
        "avellano":  (1 - high) * (0.2 + 0.5 * shade),
        "eucalipto": low * (0.4 + 1.6 * needle + 0.3 * forest["mixed"]),
        "resinero":  (1 - high) * (0.15 + 1.2 * needle),
        "haya":      high * (1.0 + 0.8 * shade + 1.0 * broad),
    }


def _spain_iberico(z, shade, smoothstep, forest):
    high = smoothstep((z - 1150) / 150)
    broad, needle = _leaf(forest)
    return {
        "silvestre": high * (1.0 + 1.0 * needle) + 0.1,
        "resinero":  (1 - high) * (0.7 + 1.4 * needle),
        "sabina":    (1 - shade) * 0.5 * smoothstep((z - 850) / 150) * (1 - 0.6 * forest["any"]),
        "quejigo":   (0.2 + 0.7 * shade + 1.0 * broad) * (1 - 0.6 * high),
    }


def _spain_dehesa(z, shade, smoothstep, forest):
    return {
        "encina":     1.4 - 0.5 * shade,
        "alcornoque": 0.3 + 0.8 * shade + 0.3 * smoothstep((z - 450) / 150),
        "jara":       0.45 * (1 - 0.5 * shade),
    }


def _spain_southeast(z, shade, smoothstep, forest):
    broad, needle = _leaf(forest)
    return {
        "carrasco":  0.35 + 0.5 * shade + 2.0 * needle,
        "mata_seca": 1.0 * (1 - 0.5 * shade) * (1 - 0.7 * forest["any"]),
        "matorral":  0.5,
        "palmito":   0.25 * smoothstep((600 - z) / 200) * (1 - 0.7 * forest["any"]),
    }


def _spain_mediterranean(z, shade, smoothstep, forest):       # cap_de_creus
    low = smoothstep((200 - z) / 60)
    pine = 0.8 + shade * 0.4
    return {
        "carrasco":   pine * 0.75,
        "pinonero":   pine * 0.25 * smoothstep((500 - z) / 150),
        "alcornoque": 0.5 + shade * 0.5,
        "olivo":      low * 0.6 * (1 - shade),
        "matorral":   1.2 - shade * 0.5,
        "palmito":    low * 0.2,
    }


def _sardinia_corsica(z, shade, smoothstep, forest):
    low = smoothstep((250 - z) / 80)
    high = smoothstep((z - 700) / 150)
    broad, needle = _leaf(forest)
    return {
        "alcornoque": (1 - high) * (0.8 + 0.4 * broad),
        "leccio":     0.5 + 0.6 * shade + 0.4 * broad,
        "macchia":    1.1 * (1 - 0.5 * needle),
        "pinonero":   low * (0.15 + 1.5 * needle),
        "resinero":   high * (0.2 + 1.8 * needle),
        "castano":    smoothstep((z - 500) / 150) * shade * (0.4 + 1.2 * broad),
        "palmito":    low * 0.1,
    }


def _italy_tuscan(z, shade, smoothstep, forest):            # elba
    low = smoothstep((180 - z) / 60)
    mid = smoothstep((z - 350) / 80) * (1 - smoothstep((z - 850) / 80))
    high = smoothstep((z - 750) / 100)
    broad, needle = _leaf(forest)
    pine = (0.15 + 0.5 * low) * (1 - high) + 2.0 * needle
    stone = smoothstep((300 - z) / 120)
    return {
        "macchia":  1.2 * (1 - 0.5 * needle) + 1.5 * high,
        "leccio":   (0.7 + 0.6 * broad) * (1 - high) * (0.6 + 0.6 * shade),
        "pinonero": pine * stone,
        "resinero": pine * (1 - stone),
        "castano":  mid * shade * (0.4 + 1.5 * broad) * 1.6,
        "olivo":    low * (1 - shade) * 0.5 * (1 - forest["any"]),
    }


def _generic_mountains(z, shade, smoothstep, forest):       # gran_san_bernardo, plus the OSM leaf type
    low = smoothstep((1500 - z) / 150)
    broad, needle = _leaf(forest)
    return {
        "frondosa": low * (0.8 + 1.0 * broad),
        "abeto":    0.6 + shade * 0.6 + 1.0 * needle,
        "alerce":   (1 - low) * 0.9 + (1 - shade) * 0.3,
    }


def _generic(z, shade, smoothstep, forest):                 # broadleaves low, pines in between, firs high
    low = smoothstep((800 - z) / 100)
    high = smoothstep((z - 1400) / 150)
    mid = smoothstep((z - 600) / 100) * (1 - smoothstep((z - 1600) / 150))
    broad, needle = _leaf(forest)
    return {
        "frondosa":  low * (0.6 + 0.5 * shade) + 1.5 * broad * (1 - high),
        "silvestre": 0.2 + mid * 0.6 * (1 - 0.5 * shade) + 1.5 * needle * (1 - high),
        "abeto":     high * (0.6 + 0.6 * shade) + 1.5 * needle * high,
        "matorral":  0.25 * (1 - shade) * (1 - 0.7 * forest["any"]),
    }


# --------------------------------------------------------------------------------------------- biomes
# species: order of TREE_SPECIES (also species only for fences / roundabouts, such as matorral); over: changes to the
# catalogue entry in this biome; areas: polygons [(lon, lat)] where it is proposed, roughly following ranges and
# coasts; suggest: options the GUI suggests with it (never forced); orchard: tree crop of the OSM orchards that do not
# say which (crops.py). The order of BIOMES is the order of the proposal: the most specific first.
def _box(lat0, lat1, lon0, lon1):
    return [(lon0, lat0), (lon1, lat0), (lon1, lat1), (lon0, lat1)]


_COSTA = [[(3.5, 42.5), (2.9, 42.45), (2.7, 42.0), (1.5, 41.5), (0.3, 40.9), (-0.7, 39.8), (-0.9, 38.6), (0.5, 38.5),
           (1.0, 40.3), (2.5, 41.1), (3.6, 41.9)],                       # Catalonia and Valencia coast
          _box(36.3, 36.9, -5.3, -2.2),                                  # Granada and Málaga coast
          _box(38.6, 40.1, 1.1, 4.4)]                                    # Balearic Islands
BIOMES = {
    "spain_gredos": dict(
        orchard="olivo", name="Spain: Gredos / Sierra Oeste", source="rozas_cadalso, entrepinos_guisando (the chestnut grove is a zone)",
        species=["castano", "melojo", "pinonero", "resinero", "silvestre", "encina", "enebro", "fresno", "matorral"],
        weights=_spain_gredos, areas=[_box(40.0, 40.7, -6.0, -4.1)]),
    "spain_guadarrama": dict(
        orchard="olivo", name="Spain: Guadarrama / Sierra Norte", source="sierra_norte",
        species=["melojo", "pinonero", "resinero", "silvestre", "encina", "enebro", "fresno", "chopo"],
        weights=_spain_guadarrama, areas=[_box(40.6, 41.2, -4.1, -3.3)]),
    "spain_rioja": dict(
        orchard="olivo", name="Spain: Rioja / Ebro valley", source="rioja_alavesa",
        species=["encina", "quejigo", "haya", "chopo", "carrasco", "silvestre", "boj"], over=dict(silvestre=dict(h=16.0)),
        weights=_spain_rioja, areas=[_box(42.0, 42.9, -3.2, -1.6)]),
    "pyrenees": dict(
        orchard="frutal", name="Pyrenees", source="new",
        species=["haya", "abeto", "silvestre", "abedul", "quejigo", "boj", "pino_negro"],
        weights=_pyrenees, areas=[[(-1.6, 43.25), (0.0, 43.1), (1.5, 43.0), (2.6, 42.75), (2.8, 42.2), (2.3, 41.95),
                                   (1.2, 42.0), (0.0, 42.2), (-1.2, 42.5)]], suggest=dict(SEASON="summer")),
    "spain_atlantic": dict(
        orchard="frutal", name="Spain and Portugal: Atlantic north", source="new",
        species=["roble", "castano", "avellano", "eucalipto", "resinero", "haya"],
        weights=_spain_atlantic, areas=[[(-9.8, 44.1), (-1.5, 44.1), (-1.3, 43.25), (-2.0, 42.95), (-4.0, 43.0),
                                         (-6.6, 42.95), (-7.0, 42.2), (-7.9, 41.6), (-8.2, 40.8), (-9.4, 40.8),
                                         (-9.8, 43.0)]], suggest=dict(SEASON="summer")),
    "sardinia_corsica": dict(
        orchard="olivo", name="Sardinia and Corsica", source="new",
        species=["alcornoque", "leccio", "macchia", "pinonero", "resinero", "castano", "palmito"],
        weights=_sardinia_corsica, areas=[_box(38.7, 43.1, 8.0, 9.72)], suggest=dict(SEASON="summer", CANOPY="dry")),
    "spain_southeast": dict(
        orchard="citrico", name="Spain: dry south-east (Murcia, Almería)", source="new",
        species=["carrasco", "mata_seca", "matorral", "palmito"], over=dict(carrasco=dict(h=8.0), matorral=dict(h=1.2)),
        weights=_spain_southeast, areas=[[(-2.9, 37.3), (-1.9, 38.3), (-0.5, 38.5), (-0.4, 37.5), (-1.9, 36.5),
                                          (-3.1, 36.5)]], suggest=dict(SEASON="summer", CANOPY="dry")),
    "spain_iberico": dict(
        orchard="frutal", name="Spain: Iberian System", source="new",
        species=["silvestre", "resinero", "sabina", "quejigo"],
        weights=_spain_iberico, areas=[[(-3.2, 42.1), (-2.4, 42.1), (-1.6, 41.7), (-0.6, 40.8), (-0.4, 40.2),
                                        (-1.2, 39.8), (-2.4, 40.3), (-3.0, 41.2)]]),
    "spain_dehesa": dict(
        orchard="olivo", name="Spain: dehesa (Extremadura, Sierra Morena)", source="new",
        species=["encina", "alcornoque", "jara"], over=dict(encina=dict(h=10.0), alcornoque=dict(h=11.0)),
        weights=_spain_dehesa, areas=[[(-7.9, 39.9), (-5.2, 39.9), (-4.6, 39.3), (-3.4, 38.5), (-3.6, 38.1),
                                       (-6.0, 37.6), (-8.2, 37.3), (-8.4, 38.6)]], suggest=dict(SEASON="summer", CANOPY="dry")),
    "spain_mediterranean": dict(
        orchard="olivo", name="Spain: Mediterranean coast", source="cap_de_creus",
        species=["carrasco", "pinonero", "alcornoque", "olivo", "matorral", "palmito"],
        over=dict(carrasco=dict(h=10.0), alcornoque=dict(h=8.0), matorral=dict(h=1.5)),
        weights=_spain_mediterranean, areas=_COSTA, suggest=dict(SEASON="summer", CANOPY="dry")),
    "italy_tuscan": dict(
        orchard="olivo", name="Italy: Tyrrhenian coast (Tuscany, Elba)", source="elba",
        species=["macchia", "leccio", "pinonero", "resinero", "castano", "olivo"],
        weights=_italy_tuscan, areas=[_box(41.5, 44.2, 9.75, 12.5)], suggest=dict(SEASON="summer", CANOPY="dry")),
    "generic_mountains": dict(
        orchard="frutal", name="Mountains (Alps and any high mountain)", source="gran_san_bernardo",
        species=["abeto", "alerce", "frondosa"], over=dict(abeto=dict(h=20.0)),
        weights=_generic_mountains, areas=[[(5.5, 44.0), (7.6, 43.9), (7.6, 45.0), (8.5, 45.9), (11.0, 45.7),
                                            (13.5, 46.1), (16.0, 46.8), (16.0, 47.8), (10.0, 47.6), (6.5, 46.6),
                                            (5.5, 45.5)]], suggest=dict(SEASON="summer")),
    "spain_interior": dict(
        orchard="olivo", name="Spain: interior (Meseta)", source="maps/_template (albacete, test_cruces)",
        species=["encina", "quejigo", "pinonero", "resinero", "silvestre", "chopo"],
        over=dict(pinonero=dict(h=9.0), resinero=dict(h=13.0), silvestre=dict(h=16.0)),
        weights=_spain_interior, areas=[_box(35.8, 44.0, -9.6, 4.5)]),
    "generic": dict(
        orchard="frutal", name="Generic (anywhere else)", source="new",
        species=["frondosa", "silvestre", "abeto", "matorral"],
        weights=_generic, areas=[]),
}
DEFAULT = "generic"
MOUNTAIN_Z = 1600.0          # m: median altitude of the window above which generic_mountains is proposed


def in_area(poly, lat: float, lon: float) -> bool:
    """Point inside a polygon [(lon, lat)] (ray casting)."""
    inside = False
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        if (y0 > lat) != (y1 > lat) and lon < x0 + (lat - y0) / (y1 - y0) * (x1 - x0):
            inside = not inside
    return inside


def propose(lat: float, lon: float, median_z: float | None = None) -> tuple[str, str]:
    """(biome id, reason) for a map centred at lat, lon: the first biome whose area holds the centre (in the order of
    BIOMES, most specific first); outside all of them 'generic'. With the altitude (DEM downloaded), a median above
    MOUNTAIN_Z turns 'generic' or 'spain_interior' into 'generic_mountains'."""
    bid, why = DEFAULT, "outside every biome's area"
    for k, b in BIOMES.items():
        if any(in_area(p, lat, lon) for p in b["areas"]):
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
    seasons.check(season)
    e = dict(SPECIES[sp], **(over or {}))
    tint = e["summer"] if season in ("summer", "winter", "spring") and e["summer"] else e["autumn"]
    out = (e["model"], tuple(tint), e["sat"], e["h"])
    return out + (dict(variants=e["variants"]),) if e.get("variants") else out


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
    season = seasons.check(_get(cfg, "SEASON", "autumn"))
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
    rivers = riverside.settings(_get(cfg, "TREE_RIVERS", {}))
    for zn in zs:
        if not zn.get("species") or not zn.get("poly") or len(zn["poly"]) < 3:
            raise SystemExit(f"TREE_ZONES: each zone needs species= and poly= (at least 3 UTM points): {zn!r}")

    def biome_weights(z, shade, smoothstep, forest, xy):
        w = dict(b["weights"](z, shade, smoothstep, forest))
        if rivers and "chopo" in w:                    # the poplars go to the rivers (trees.py)
            w["chopo"] = w["chopo"] * riverside.DRY_POPLAR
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
        assert all(sp in SPECIES for sp in riverside.names(k)), k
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
