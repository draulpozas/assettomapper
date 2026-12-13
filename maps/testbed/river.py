"""Variant of the test bench for the water (tools/water.py): invented 1 x 1 km map with a river 40 m wide, drawn as two
polygons that touch, crossed by a bridge (R-1) and by a road on an embankment (R-2), and a lake. It is the config of a
map of its own, so the roads and starts of testbed stay as they are: tools/selftest_water.py copies it to a temporary
workspace as maps/testbed_river/config.py. The scene is in tools/synth_map.py (SCENE = "river").
"""

TRACK_ID = "testbed_river"
TRACK_NAME = "Testbed river (AssettoMapper)"
TRACK_NAME_SHORT = "Testbed river"
COUNTRY = "Spain"
CITY = "Villaprueba"
TAGS = ["freeroam", "test"]
TRAFFIC = False
AI_LINE = False
DATA_CREDITS = "Invented map (tools/synth_map.py)"

CRS = "EPSG:25830"
WINDOW = dict(x0=500000.0, y0=4400000.0, w=1000.0, h=1000.0)
SCENE = "river"

INCLUDE = {"R-1": "R-1", "R-2": "R-2", "R-3": "R-3"}
MARKINGS = {}
EDGE_RANGES = {}
CENTER_RANGES = {}
LOOP = []
WATER = {}
VIEWPOINTS = None

LAYOUTS = {
    "puente": dict(name="Puente", utm=(500250, 4400700), road="R-1", toward=(500300, 4400700),
                   desc="Test map of the water: wide river with a slope, a bridge, an embankment and a lake."),
}
DEFAULT_LAYOUT = "puente"

TREE_SPECIES = {"encina": ("proc_encina", (0.95, 0.98, 0.90), 0.95, 7.0)}


def tree_weights(z, shade, smoothstep):
    return {"encina": 1.0}


VINEYARDS = None
BUILDINGS_SOURCE = "osm"
REGION_PANELS = {}
REGION_SIGNS = []

# cameras of tools/kn5_preview.py: the joint of the two polygons, the bridge and the embankment
PREVIEW_VIEWS = {
    "union":      dict(pos=(500560, 4400430), h=14, look=(500500, 4400510), lh=0, fov=65),
    "puente":     dict(pos=(500500, 4400610), h=5, look=(500500, 4400700), lh=2, fov=65),
    "puente_n":   dict(pos=(500575, 4400765), h=12, look=(500495, 4400700), lh=0, fov=65),
    "terraplen":  dict(pos=(500590, 4400240), h=16, look=(500500, 4400300), lh=0, fov=65),
    "lago":       dict(pos=(500290, 4400400), h=16, look=(500200, 4400500), lh=0, fov=65),
    "aerea":      dict(pos=(500800, 4400050), h=260, look=(500480, 4400520), lh=0, fov=60),
}
