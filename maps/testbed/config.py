"""Test bench: invented 2 x 3 km map with something of everything the mapper makes. The data are not downloaded:
tools/synth_map.py generates them (DEM, painted orthophoto, OSM roads, water, forests, buildings, border). The south
2 km are a plain with a village, an industrial estate, stands of each tree species, crops and two roundabouts (a small one
and a large one with split accesses); the north km is a sierra: a pass with hairpins, a gorge with a river, a tunnel, three
bridges (one a viaduct over the gorge road), a dam and its reservoir, a stream under the road, two car parks with views, a
hamlet across a border (Spain / France), a T-junction on a craggy hillside (the Q-1 off the traverse of the P-1), and a
speed camera on the plain. Chain: synth_map, network, terrain_tex, trees,
vineyards, build_track --install.

Invented UTM coordinates: x = 500000 + local, y = 4400000 + local.
"""

# ------------------------------------------------------------------------------ identity
TRACK_ID = "testbed"
TRACK_NAME = "Testbed (AssettoMapper)"
TRACK_NAME_SHORT = "Testbed"
COUNTRY = "Spain"
CITY = "Villaprueba"
TAGS = ["freeroam", "test"]
TRAFFIC = True
AI_LINE = True
LOOP_DESC = ""
EXTRA_DESC = ""
DATA_CREDITS = "Invented map (tools/synth_map.py)"

# ------------------------------------------------------------------------------ window
CRS = "EPSG:25830"
WINDOW = dict(x0=500000.0, y0=4400000.0, w=2000.0, h=3000.0)
CORRIDOR = None
SEGMENT = {}
# the G-1 narrows to 5 m in the gorge (the photo shows it too): P-17 sign before it
WIDTH_OVERRIDES = [dict(road="G-1", frm=(501697, 4402060), to=(501695, 4402870), width=5.0)]
# every bumpiness level in a row along the west arm of the U (the P-1 from the north) and the T-1, from the start "baches"
SURFACE_OVERRIDES = [
    dict(road="P-1", frm=(500300, 4401700), to=(500300, 4401410), level=0),
    dict(road="P-1", frm=(500300, 4401410), to=(500300, 4401080), level=1),
    dict(road="T-1", frm=(500300, 4400920), to=(500437, 4400310), level=2),
    dict(road="T-1", frm=(500437, 4400310), to=(500886, 4400300), level=3),
    dict(road="T-1", frm=(500886, 4400300), to=(501336, 4400300), level=4),
    dict(road="T-1", frm=(501336, 4400300), to=(501700, 4400622), level=5),
    dict(road="T-1", frm=(501700, 4400622), to=(501700, 4400920), level=6),
]
# the three kinds of resurfaced stretch, on the T-1 after the small roundabout: both lanes at once, both apart, and one lane
AGE_OVERRIDES = [
    dict(road="T-1", frm=(500300, 4400800), to=(500300, 4400600), age="fresh", lane="left"),
    dict(road="T-1", frm=(500300, 4400800), to=(500300, 4400600), age="fresh", lane="right"),
    dict(road="T-1", frm=(500520, 4400300), to=(500720, 4400300), age="fresh", lane="right"),
    dict(road="T-1", frm=(500560, 4400300), to=(500780, 4400300), age="fresh", lane="left"),
    dict(road="T-1", frm=(500980, 4400300), to=(501200, 4400300), age="fresh", lane="right"),
]
TURN_PAD = 6.0

# ------------------------------------------------------------------------------ road network
INCLUDE = {
    "T-1": "T-1",
    "T-2": "T-2",
    "T-3": "T-3",
    "RO-1": "RO-1",
    "RO-2": "RO-2",
    "P-1": "P-1",
    "G-1": "G-1",
    "D 45": "D 45",
    "Q-1": "Q-1",
}
WAY_INCLUDE = {}
WAY_EXCLUDE = set()
X_CUT = {}
CUT = {}
TRIANGLE_MAX = 100.0
PRUNE_WAY_SPURS = True
PRUNE_CUT_STUBS = True
TRANSITION_AUTO = True
KEEP_ROUNDABOUTS = True
ROUNDABOUT_ISLANDS = True

MARKINGS = {"T-3": (False, True)}
EDGE_RANGES = {}
CENTER_RANGES = {}

# the sierra is not steep enough for the defaults: some stone guardrails on the hairpins of the P-1
STONE_GUARDRAILS = dict(drop=20, reach=100)
WATER = {}
VIEWPOINTS = dict(add=[[(500270, 4401440), (500294, 4401440), (500294, 4401490), (500270, 4401490)]])   # on bare rock

# ------------------------------------------------------------------------------ starts
# the AI goes round the plain and the sierra: the U of the T-1 to the large roundabout, up the gorge, over the pass and down the
# hairpins to the small roundabout (anticlockwise in the rings; each ring is two strokes, so each is given in two halves)
LOOP = [("T-1", (500300, 4400981), (501700, 4400975)),
        ("RO-2", (501700, 4400975), (501718, 4401018)), ("RO-2", (501718, 4401018), (501700, 4401025)),
        ("G-1", (501700, 4401025), (501695, 4402516)),
        ("P-1", (501695, 4402516), (500300, 4401019)),
        ("RO-1", (500300, 4401019), (500280, 4401000)), ("RO-1", (500280, 4401000), (500300, 4400981))]
LAYOUTS = {
    "pueblo": dict(name="Villaprueba", utm=(500780, 4401000), road="T-2", toward=(500830, 4401000),
                   desc="Test map: village, industrial estate and stands of each tree species by a U-shaped road."),
    "loma": dict(name="La Loma", utm=(501000, 4401250), road="T-3", toward=(501000, 4401300),
                 desc="Climb to the hill: view of the stands from above."),
    "baches": dict(name="Bumpiness 0-6", utm=(500300, 4401690), road="P-1", toward=(500300, 4401600),
                   desc="The seven bumpiness levels in a row: 0 and 1 to the small roundabout, then 2 to 6 along the U."),
    "puerto": dict(name="Puerto de Prueba", utm=(500300, 4401760), road="P-1", toward=(500300, 4401800),
                   desc="Up the hairpins to the pass and the border, past the viewpoint, and down to the gorge."),
    "hoz": dict(name="La Hoz", utm=(501700, 4401800), road="G-1", toward=(501700, 4401850),
                desc="Over the river, up the gorge (narrowing, tunnel) to the dam, under the viaduct of the D 45."),
    "glorieta": dict(name="Glorietas", utm=(501560, 4401000), road="T-2", toward=(501600, 4401000),
                     desc="Into the large roundabout with split accesses; the small one is at the other end of the T-2."),
}
DEFAULT_LAYOUT = "pueblo"

# ------------------------------------------------------------------------------ vegetation
# test stands: (species, UTM centre, radius m). synth_map.py paints dark canopy in them and tree_weights gives each
# point the species of the nearest stand, to see each species separately next to the road.
STANDS = [
    ("pino",     (500450, 4401550), 170),
    ("abeto",    (501000, 4401400), 150),     # on the hill
    ("alerce",   (501450, 4401550), 150),
    ("encina",   (500500, 4400550), 170),
    ("melojo",   (501000, 4400560), 150),
    ("castano",  (501500, 4400470), 150),
    ("haya",     (500140, 4401000), 120),
    ("chopo",    (501860, 4401050), 110),
    ("fresno",   (501000, 4400140), 120),
    ("olivo",    (501850, 4401580), 110),
    ("enebro",   (500150, 4400330), 100),
    ("matorral", (501300, 4401250), 70),
    ("pino",     (500250, 4402330), 170),     # the second hairpin of the pass (the crag east of it stays bare)
    ("abeto",    (501000, 4402880), 170),     # north side of the sierra
    ("haya",     (501300, 4402640), 130),
    ("fresno",   (501880, 4401890), 60),      # by the river in the plain
]
# before (models and tints of the first maps), to compare with build/ref/antes.kn5
TREE_SPECIES_ANTES = {
    "pino":     ("pine_tree_01",   (0.95, 1.00, 0.92), 1.00, 14.0),
    "abeto":    ("pine_tree_01",   (0.78, 0.90, 0.82), 0.90, 20.0),
    "alerce":   ("pine_tree_01",   (1.05, 1.08, 0.78), 0.95, 17.0),
    "encina":   ("searsia_lucida", (0.78, 0.86, 0.70), 0.85, 7.0),
    "melojo":   ("tree_small_02",  (1.30, 0.88, 0.50), 1.05, 11.0),
    "castano":  ("island_tree_01", (1.50, 1.02, 0.40), 1.20, 15.0),
    "haya":     ("tree_small_02",  (1.45, 1.05, 0.45), 1.20, 15.0),
    "chopo":    ("island_tree_02", (1.45, 1.30, 0.45), 1.10, 18.0),
    "fresno":   ("island_tree_02", (1.35, 1.25, 0.55), 1.10, 13.0),
    "olivo":    ("tree_small_02",  (0.86, 0.94, 0.82), 0.55, 5.0),
    "enebro":   ("searsia_lucida", (0.70, 0.82, 0.68), 0.80, 3.5),
    "matorral": ("shrub_02",       (1.05, 1.00, 0.70), 0.90, 2.2),
}
# new models: Poly Haven (fir_tree_01, fir_sapling_medium, searsia_burchellii) and procedural (proc_*); the
# deciduous ones with a touch of autumn, as before, but softer (the proc_* already have a natural colour)
TREE_SPECIES = {
    "pino":     ("pine_tree_01",        (0.95, 1.00, 0.92), 1.00, 14.0),
    "abeto":    ("fir_sapling_medium",  (0.85, 0.95, 0.88), 0.95, 18.0),
    "alerce":   ("proc_alerce",         (1.05, 1.05, 0.85), 1.00, 17.0),
    "encina":   ("proc_encina",         (0.95, 0.98, 0.90), 0.95, 7.0),
    "melojo":   ("proc_melojo",         (1.15, 0.95, 0.70), 1.00, 11.0),
    "castano":  ("proc_castano",        (1.25, 1.00, 0.60), 1.05, 15.0),
    "haya":     ("proc_haya",           (1.25, 1.02, 0.60), 1.05, 15.0),
    "chopo":    ("proc_chopo_lombardo", (1.20, 1.15, 0.65), 1.00, 18.0),
    "fresno":   ("proc_fresno",         (1.15, 1.10, 0.70), 1.00, 13.0),
    "olivo":    ("proc_olivo",          (1.00, 1.00, 1.00), 1.00, 5.0),
    "enebro":   ("searsia_burchellii",  (1.25, 1.20, 1.05), 0.90, 3.5),
    "matorral": ("proc_mata",           (1.05, 1.00, 0.85), 0.95, 2.2),
}
TREE_COLORS = {"pino": "#1f4d2b", "abeto": "#2a5a40", "alerce": "#8a9a30", "encina": "#40552e", "melojo": "#9a5a2a",
               "castano": "#d08a1e", "haya": "#d9a12b", "chopo": "#f0e040", "fresno": "#e6cf3a", "olivo": "#a8b890",
               "enebro": "#7a8a5a", "matorral": "#8a7a40"}


def tree_weights(z, shade, smoothstep, xy):
    """Each point gets the species of the nearest stand (no mixing), to compare species one by one."""
    import numpy as np
    x, y = (np.asarray(v, float) for v in xy)
    d = np.stack([np.hypot(x - cx, y - cy) / r for _, (cx, cy), r in STANDS], 1)
    near = np.argmin(d, 1)
    return {sp: (near == k).astype(float) + 1e-6 for k, (sp, _, _) in enumerate(STANDS)}


# crops next to the U-shaped road: synth_map.py writes each parcel in osm.json with these tags and paints its trees
# (spacing between rows, in the row) or its rows (spacing) in the photo. (tags, local corners, spacing, degrees)
FIELDS = [
    (dict(landuse="orchard", trees="olive_trees"),  [(1712, 310), (1880, 310), (1880, 470), (1712, 470)], (7, 7), 8),
    (dict(landuse="orchard", trees="almond_trees"), [(1712, 480), (1880, 480), (1880, 620), (1712, 620)], (6, 6), 0),
    (dict(landuse="orchard", trees="apple_trees"),  [(1712, 630), (1880, 630), (1880, 760), (1712, 760)], (5, 4), 20),
    (dict(landuse="orchard", trees="orange_trees"), [(1120, 130), (1290, 130), (1290, 288), (1120, 288)], (6, 4), 0),
    (dict(landuse="orchard", trees="avocado"),      [(1300, 130), (1470, 130), (1470, 288), (1300, 288)], (6, 5), 0),
    (dict(landuse="orchard"),                       [(700, 150), (870, 150), (870, 288), (700, 288)], (8, 8), 30),
    (dict(landuse="farmland", crop="wheat"),        [(570, 937), (670, 937), (670, 987), (570, 987)], (7, 7), 0),
    (dict(landuse="farmland", crop="maize"),        [(450, 937), (550, 937), (550, 987), (450, 987)], (7, 7), 0),
    (dict(landuse="farmland", crop="sunflower"),    [(330, 937), (430, 937), (430, 987), (330, 987)], (7, 7), 0),
    (dict(landuse="vineyard", crop="grape"),        [(120, 1150), (288, 1150), (288, 1320), (120, 1320)], (2.7,), 70),
]
CROPS = "auto"
# two rows of deciduous trees beside the straight stretch of the west arm of the U (P-1): to look at the leaves that fall on the road in autumn
TREE_ROWS = [dict(road="P-1", frm=(500300, 4401150), to=(500300, 4401400), species="castano", every=9.0, offset=3.0,
                  side_point=(500290, 4401200)),
             dict(road="P-1", frm=(500300, 4401150), to=(500300, 4401400), species="haya", every=11.0, offset=3.0,
                  side_point=(500310, 4401200))]
FIELD_CROPS = "auto"
CROP_ZONES = [dict(name="Almendral a mano", crop="almendro",      # not in OSM nor in the photo
                   poly=[(500120, 4401400), (500288, 4401400), (500288, 4401520), (500120, 4401520)]),
              dict(name="Lavanda a mano", crop="lavanda",         # across the road from the sunflower
                   poly=[(500330, 4401013), (500430, 4401013), (500430, 4401063), (500330, 4401063)])]
VINEYARDS = "auto"
BUILDINGS_SOURCE = "osm"
BUILDING_STYLE = "spain_castile"           # house style (tools/building_styles.py)
TREE_VARIATION = dict()                 # per-tree variation (tones, views, overhead canopy, width, mirroring)
TREE_SHADOW = dict(strength=0.35, size=0.8)   # tree shadows baked into the terrain texture
# the testbed is low (590-840 m): the snow line is set to its own altitudes, half way up the pass
SNOW = dict(line=650, full=780)

# cameras of tools/kn5_preview.py (Blender previews): pos/look UTM, h/lh m above the terrain, fov degrees
PREVIEW_VIEWS = {
    "calle":     dict(pos=(500770, 4400998), h=1.3, look=(500900, 4401000), lh=2.5, fov=65),
    "pueblo":    dict(pos=(500860, 4400880), h=55, look=(501010, 4401010), lh=0, fov=60),
    "poligono":  dict(pos=(501380, 4401004), h=1.3, look=(501520, 4400910), lh=3, fov=65),
    "rodales":   dict(pos=(500720, 4400302), h=1.3, look=(500950, 4400440), lh=5, fov=65),
    "chopos":    dict(pos=(501700, 4400850), h=1.3, look=(501760, 4401050), lh=5, fov=65),
    "loma":      dict(pos=(501000, 4401170), h=8, look=(500500, 4401560), lh=0, fov=60),
    "aerea":     dict(pos=(500150, 4399850), h=380, look=(501000, 4401000), lh=0, fov=55),
    "frutales":  dict(pos=(501703, 4400330), h=2.2, look=(501770, 4400480), lh=1, fov=70),
    "cultivos_e": dict(pos=(501560, 4400480), h=55, look=(501790, 4400530), lh=0, fov=65),
    "citricos":  dict(pos=(501300, 4400330), h=25, look=(501300, 4400210), lh=0, fov=70),
    "casas_n":   dict(pos=(500950, 4401120), h=18, look=(500950, 4400990), lh=0, fov=60),
    "casas_s":   dict(pos=(501050, 4400880), h=18, look=(501050, 4401010), lh=0, fov=60),
    "casas_o":   dict(pos=(500700, 4401060), h=14, look=(500820, 4401000), lh=0, fov=60),
    "casas_e":   dict(pos=(501300, 4400940), h=14, look=(501180, 4401000), lh=0, fov=60),
    "glorieta":  dict(pos=(501600, 4400930), h=30, look=(501700, 4401000), lh=0, fov=60),
    "glorieta_p": dict(pos=(500230, 4400930), h=25, look=(500300, 4401000), lh=0, fov=60),
    "curvas":    dict(pos=(500900, 4401850), h=120, look=(500420, 4402150), lh=0, fov=60),
    "puerto":    dict(pos=(500700, 4402480), h=1.3, look=(500800, 4402550), lh=2, fov=65),
    "mirador":   dict(pos=(500112, 4402210), h=1.6, look=(500700, 4401700), lh=0, fov=65),
    "hoz":       dict(pos=(501697, 4402100), h=1.3, look=(501695, 4402270), lh=3, fov=65),
    "tunel":     dict(pos=(501695, 4402230), h=1.3, look=(501695, 4402290), lh=2, fov=65),
    "hoz_aerea": dict(pos=(501900, 4402150), h=160, look=(501650, 4402500), lh=0, fov=60),
    "viaducto":  dict(pos=(501695, 4402700), h=1.3, look=(501670, 4402800), lh=30, fov=70),
    "presa":     dict(pos=(501715, 4402840), h=1.6, look=(501655, 4402905), lh=10, fov=70),
    "puente":    dict(pos=(501700, 4401880), h=1.3, look=(501700, 4401960), lh=1, fov=65),
    "cantera":   dict(pos=(500400, 4402060), h=6, look=(500450, 4402130), lh=0, fov=60),
    "cantera_p": dict(pos=(500445, 4402100), h=1.3, look=(500520, 4402080), lh=0, fov=60),
    "aldea":     dict(pos=(501800, 4402800), h=1.3, look=(501920, 4402800), lh=2, fov=65),
}

REGION_PANELS = {}
REGION_SIGNS = []
PASSES = {}
CANDIDATES = dict(proposed={}, skip=set())
# invented photo and trees: no measured heights (the IGN data of this place is of another landscape)
TREE_HEIGHTS = None
