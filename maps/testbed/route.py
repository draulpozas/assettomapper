"""Variant of the test bench for ROUTE['exact'] (tools/network.py): invented 3 x 3 km map with a route that passes through one
junction of each kind and closes a loop on itself. It is the config of a map of its own: tools/selftest_route.py copies it to a
temporary workspace as maps/testbed_route/config.py. The scene is route_scene() of tools/synth_map.py (SCENE = "route").
"""

TRACK_ID = "testbed_route"
TRACK_NAME = "Testbed route (AssettoMapper)"
TRACK_NAME_SHORT = "Testbed route"
COUNTRY = "Spain"
CITY = "Villaprueba"
TAGS = ["freeroam", "test"]
TRAFFIC = False
AI_LINE = False
DATA_CREDITS = "Invented map (tools/synth_map.py)"

CRS = "EPSG:25830"
WINDOW = dict(x0=500000.0, y0=4400000.0, w=3000.0, h=3000.0)
SCENE = "route"

ROUTE = dict(points=[(500200, 4400600), (501700, 4400600), (502740, 4401200), (501700, 4401495), (500900, 4401500),
                     (500260, 4401800), (500590, 4401800), (500580, 4401500)],
             prefer=["E-1", "E-2", "E-3"], pad_start=True, pad_end=False, split_refs=True, main_roads=True, exact=True)
# the route is here too, as it happens in maps made with the app
INCLUDE = {r: r for r in ("E-1", "E-3", "T-1", "Y-1", "TR-1", "X-1", "P-1", "R-1", "G-1", "A-12", "A-18", "A-30",
                          "S-10", "S-16", "S-20", "S-25", "S-30", "S-60")}
TRIANGLE_MAX = 100.0
PRUNE_WAY_SPURS = True
PRUNE_CUT_STUBS = True
TRANSITION_AUTO = True
KEEP_ROUNDABOUTS = True

MARKINGS = {}
EDGE_RANGES = {}
CENTER_RANGES = {}
LOOP = []
WATER = None
VIEWPOINTS = None

LAYOUTS = {
    "ruta": dict(name="Ruta", utm=(500250, 4400600), road="E-1", toward=(500300, 4400600),
                 desc="Test map of the exact route: one junction of each kind."),
}
DEFAULT_LAYOUT = "ruta"

TREE_SPECIES = {"encina": ("proc_encina", (0.95, 0.98, 0.90), 0.95, 7.0)}


def tree_weights(z, shade, smoothstep):
    return {"encina": 1.0}


VINEYARDS = None
BUILDINGS_SOURCE = "osm"
REGION_PANELS = {}
REGION_SIGNS = []
