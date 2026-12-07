"""Banco de pruebas: mapa inventado de 2 x 2 km para probar deprisa la vegetación, los edificios y las demás capas
visuales. Los datos no se descargan: los genera tools/synth_map.py (MDT llano con una loma, ortofoto pintada, OSM de
vías, bosques y edificios). Cadena: synth_map, network, terrain_tex, trees, build_track --install.

Coordenadas UTM inventadas: x = 500000 + local, y = 4400000 + local.
"""

# ------------------------------------------------------------------------------ identidad
TRACK_ID = "banco_pruebas"
TRACK_NAME = "Banco de pruebas (AssettoMapper)"
TRACK_NAME_SHORT = "Banco de pruebas"
COUNTRY = "Spain"
CITY = "Villaprueba"
TAGS = ["freeroam", "test"]
TRAFFIC = False
AI_LINE = False
LOOP_DESC = ""
EXTRA_DESC = ""
DATA_CREDITS = "Mapa inventado (tools/synth_map.py)"

# ------------------------------------------------------------------------------ ventana
CRS = "EPSG:25830"
WINDOW = dict(x0=500000.0, y0=4400000.0, w=2000.0, h=2000.0)
CORRIDOR = None
SEGMENT = {}
WIDTH_OVERRIDES = []
TURN_PAD = 6.0

# ------------------------------------------------------------------------------ red vial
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

# ------------------------------------------------------------------------------ salidas
LOOP = []
LAYOUTS = {
    "pueblo": dict(name="Villaprueba", utm=(500780, 4401000), road="T-2", toward=(500830, 4401000),
                   desc="Mapa de pruebas: pueblo, polígono y rodales de cada especie junto a una carretera en U."),
    "loma": dict(name="La Loma", utm=(501000, 4401250), road="T-3", toward=(501000, 4401300),
                 desc="Subida a la loma: vista desde arriba de los rodales."),
}
DEFAULT_LAYOUT = "pueblo"

# ------------------------------------------------------------------------------ vegetación
# rodales de prueba: (especie, centro UTM, radio m). synth_map.py pinta copa oscura en ellos y tree_weights da a cada
# punto la especie del rodal más cercano, para ver cada especie por separado junto a la carretera.
STANDS = [
    ("pino",     (500450, 4401550), 170),
    ("abeto",    (501000, 4401400), 150),     # en la loma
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
# antes (modelos y tintes de los primeros mapas), para comparar con build/ref/antes.kn5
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
# modelos nuevos: Poly Haven (fir_tree_01, fir_sapling_medium, searsia_burchellii) y procedurales (proc_*); los
# caducifolios con un toque de otoño, como antes, pero más suave (los proc_* ya tienen color natural)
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


def tree_weights(z, umbria, smoothstep, xy):
    """Cada punto, la especie del rodal más cercano (sin mezcla), para comparar especies una a una."""
    import numpy as np
    x, y = (np.asarray(v, float) for v in xy)
    d = np.stack([np.hypot(x - cx, y - cy) / r for _, (cx, cy), r in STANDS], 1)
    near = np.argmin(d, 1)
    return {sp: (near == k).astype(float) + 1e-6 for k, (sp, _, _) in enumerate(STANDS)}


VINEYARDS = None
BUILDINGS_SOURCE = "osm"
BUILDING_STYLE = "castellano"           # estilo de las casas (tools/building_styles.py)
TREE_VARIATION = dict()                 # variación por ejemplar (tonos, vistas, copa cenital, ancho, espejo)
TREE_SHADOW = dict(strength=0.35, size=0.8)   # sombra de los árboles horneada en la textura del terreno

# cámaras de tools/kn5_preview.py (vistas previas en Blender): pos/look UTM, h/lh m sobre el terreno, fov grados
PREVIEW_VIEWS = {
    "calle":     dict(pos=(500770, 4400998), h=1.3, look=(500900, 4401000), lh=2.5, fov=65),
    "pueblo":    dict(pos=(500860, 4400880), h=55, look=(501010, 4401010), lh=0, fov=60),
    "poligono":  dict(pos=(501380, 4401004), h=1.3, look=(501520, 4400910), lh=3, fov=65),
    "rodales":   dict(pos=(500720, 4400302), h=1.3, look=(500950, 4400440), lh=5, fov=65),
    "chopos":    dict(pos=(501700, 4400850), h=1.3, look=(501760, 4401050), lh=5, fov=65),
    "loma":      dict(pos=(501000, 4401170), h=8, look=(500500, 4401560), lh=0, fov=60),
    "aerea":     dict(pos=(500150, 4399850), h=380, look=(501000, 4401000), lh=0, fov=55),
    "casas_n":   dict(pos=(500950, 4401120), h=18, look=(500950, 4400990), lh=0, fov=60),
    "casas_s":   dict(pos=(501050, 4400880), h=18, look=(501050, 4401010), lh=0, fov=60),
    "casas_o":   dict(pos=(500700, 4401060), h=14, look=(500820, 4401000), lh=0, fov=60),
    "casas_e":   dict(pos=(501300, 4400940), h=14, look=(501180, 4401000), lh=0, fov=60),
}

REGION_PANELS = {}
REGION_SIGNS = []
PASSES = {}
CANDIDATES = dict(proposed={}, skip=set())
