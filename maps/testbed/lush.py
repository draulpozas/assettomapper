"""Variant of the test bench for the leafy road edges (TREE_LUSH, TREE_SIZES; tools/lush.py): the roads of testbed with
no village, a closed wood on both sides of the west leg of T-1, a wood on one side only (east) of its east leg and a
wooded pasture of lone crowns along its south leg. It is the config of testbed followed by the overrides at the end;
to build it, copy it to a workspace as maps/testbed_lush/config.py (ASSETTOMAPPER_WORKSPACE) and run the chain with
--map testbed_lush. The lone crowns are drawn by tools/synth_map.py (DEHESA).
"""

# ------------------------------------------------------------------------------ identity
TRACK_ID = "testbed"
TRACK_NAME = "Testbed (AssettoMapper)"
TRACK_NAME_SHORT = "Testbed"
COUNTRY = "Spain"
CITY = "Villaprueba"
TAGS = ["freeroam", "test"]
TRAFFIC = False
AI_LINE = False
LOOP_DESC = ""
EXTRA_DESC = ""
DATA_CREDITS = "Invented map (tools/synth_map.py)"

# ------------------------------------------------------------------------------ window
CRS = "EPSG:25830"
WINDOW = dict(x0=500000.0, y0=4400000.0, w=2000.0, h=2000.0)
CORRIDOR = None
SEGMENT = {}
WIDTH_OVERRIDES = []
TURN_PAD = 6.0

# ------------------------------------------------------------------------------ road network
INCLUDE = {"T-1": "T-1", "T-2": "T-2", "T-3": "T-3"}
WAY_INCLUDE = {}
WAY_EXCLUDE = set()
X_CUT = {}
CUT = {}
TRIANGLE_MAX = 100.0
PRUNE_WAY_SPURS = True
PRUNE_CUT_STUBS = True

MARKINGS = {"T-3": (False, True)}
EDGE_RANGES = {}
CENTER_RANGES = {}

WATER = None
VIEWPOINTS = None

# ------------------------------------------------------------------------------ starts
LOOP = []
LAYOUTS = {
    "pueblo": dict(name="Villaprueba", utm=(500780, 4401000), road="T-2", toward=(500830, 4401000),
                   desc="Test map: village, industrial estate and stands of each tree species by a U-shaped road."),
    "loma": dict(name="La Loma", utm=(501000, 4401250), road="T-3", toward=(501000, 4401300),
                 desc="Climb to the hill: view of the stands from above."),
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
    (dict(landuse="vineyard", crop="grape"),        [(120, 1150), (288, 1150), (288, 1320), (120, 1320)], (2.7,), 70),
]
CROPS = "auto"
CROP_ZONES = [dict(name="Almendral a mano", crop="almendro",      # not in OSM nor in the photo
                   poly=[(500120, 4401400), (500288, 4401400), (500288, 4401520), (500120, 4401520)])]
VINEYARDS = "auto"
BUILDINGS_SOURCE = "osm"
BUILDING_STYLE = "castilian"           # house style (tools/building_styles.py)
TREE_VARIATION = dict()                 # per-tree variation (tones, views, overhead canopy, width, mirroring)
TREE_SHADOW = dict(strength=0.35, size=0.8)   # tree shadows baked into the terrain texture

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
}

REGION_PANELS = {}
REGION_SIGNS = []
PASSES = {}
CANDIDATES = dict(proposed={}, skip=set())


# ------------------------------------------------------------------------------ overrides of the leafy-edge scene
TRACK_ID = "testbed_lush"
TRACK_NAME = "Testbed leafy edges (AssettoMapper)"
TRACK_NAME_SHORT = "Testbed lush"
SCENE = "lush"
STANDS = [
    ("melojo", (500300, 4401400), 380),       # closed wood across the west leg
    ("pino",   (501930, 4401150), 300),       # wood east of the east leg only
    ("pino",   (501930, 4401400), 300),
    ("pino",   (501930, 4401650), 300),
    ("encina", (501000, 4400380), 5),         # the species of the wooded pasture (no canopy of its own)
]
FIELDS = []                                # no crops nor vineyard: only the woods
CROPS = None
CROP_ZONES = []
VINEYARDS = None
DEHESA = [((500450, 4400150, 501550, 4400620), 28.0)]
TREE_COLORS = {"melojo": "#9a5a2a", "pino": "#1f4d2b", "encina": "#40552e"}
TREE_SPECIES = {k: v for k, v in TREE_SPECIES.items() if k in ("melojo", "pino", "encina", "matorral")}
TREE_SPECIES["pino"] = ("proc_pino_resinero", (1.0, 1.0, 1.0), 1.0, 16.0)
# driver's eye in the right lane of each stretch, and one view from above each
PREVIEW_VIEWS = {
    "closed": dict(pos=(500301.75, 4401150), h=1.1, look=(500301.75, 4401450), lh=1.5, fov=70),
    "one_side": dict(pos=(501701.75, 4401200), h=1.1, look=(501701.75, 4401500), lh=1.5, fov=70),
    "pasture": dict(pos=(500650, 4400298.25), h=1.1, look=(500950, 4400298.25), lh=1.5, fov=70),
    "closed_air": dict(pos=(500360, 4401250), h=30.0, look=(500300, 4401400), lh=0.0, fov=60),
}
# invented photo and trees: no measured heights (the IGN data of this place is of another landscape)
TREE_HEIGHTS = None
