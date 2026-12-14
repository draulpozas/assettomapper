"""Variant of the test bench for ROUNDABOUT_ISLANDS (tools/ramps.py): invented 1 x 1 km hillside with two large roundabouts whose
accesses have their entry and exit apart. It is the config of a map of its own: tools/selftest_islands.py copies it to a temporary
workspace as maps/testbed_islands/config.py. The scene is islands_scene() of tools/synth_map.py (SCENE = "islands").
"""

TRACK_ID = "testbed_islands"
TRACK_NAME = "Testbed islands (AssettoMapper)"
TRACK_NAME_SHORT = "Testbed islands"
COUNTRY = "Spain"
CITY = "Villaprueba"
TAGS = ["freeroam", "test"]
TRAFFIC = True
AI_LINE = True
LOOP_DESC = ""
EXTRA_DESC = ""
DATA_CREDITS = "Invented map (tools/synth_map.py)"

CRS = "EPSG:25830"
WINDOW = dict(x0=500000.0, y0=4400000.0, w=1000.0, h=1000.0)
SCENE = "islands"

INCLUDE = {r: r for r in ("W-1", "N-1", "S-1", "M-1", "C-1", "C-2", "RA", "RB")}
TRIANGLE_MAX = 100.0
KEEP_ROUNDABOUTS = True
ROUNDABOUT_ISLANDS = True

MARKINGS = {}
EDGE_RANGES = {}
CENTER_RANGES = {}
WATER = None
VIEWPOINTS = None

# the AI goes back and forth along the M-1 and turns round at both roundabouts (each ring is two strokes with the same ends: the
# points of a whole half are a little way into it, so that only that half passes by both)
LOOP = [("M-1", (500396, 4400500), (500700, 4400500)),
        ("RB", (500700, 4400500), (500714, 4400481)), ("RB", (500722, 4400481), (500722, 4400519)),
        ("RB", (500713, 4400519), (500700, 4400500)),
        ("M-1", (500700, 4400500), (500396, 4400500)),
        ("RA", (500396, 4400500), (500388, 4400518)), ("RA", (500382, 4400522), (500357, 4400478)),
        ("RA", (500352, 4400482), (500396, 4400500))]
LAYOUTS = {
    "ancho": dict(name="Wide access", utm=(500260, 4400500), road="W-1", toward=(500300, 4400500),
                  desc="Towards the access with a wide island."),
    "isleta": dict(name="At the island", utm=(500310, 4400500), road="W-1", toward=(500330, 4400500),
                   finish=(500680, 4400500), finish_toward=(500690, 4400500), desc="Grid and finish in two split accesses."),
}
DEFAULT_LAYOUT = "ancho"

STANDS = [("encina", (500320, 4400500), 130), ("encina", (500745, 4400500), 110)]      # forest right over the accesses
TREE_SPECIES = {"encina": ("proc_encina", (0.95, 0.98, 0.90), 0.95, 7.0)}


def tree_weights(z, shade, smoothstep):
    return {"encina": 1.0}


VINEYARDS = None
BUILDINGS_SOURCE = "osm"
REGION_PANELS = {}
REGION_SIGNS = []

# cameras of tools/kn5_preview.py: the wide and the narrow access from the road and from the ring, and both roundabouts
PREVIEW_VIEWS = {
    "wide_road":   dict(pos=(500268, 4400498.6), h=1.3, look=(500330, 4400494), lh=0.5, fov=65),
    "wide_entry":  dict(pos=(500308, 4400490), h=1.3, look=(500350, 4400487), lh=0.5, fov=65),
    "wide_ring":   dict(pos=(500352, 4400517), h=1.3, look=(500315, 4400512), lh=0.5, fov=65),
    "narrow_road": dict(pos=(500368.5, 4400572), h=1.3, look=(500367, 4400530), lh=0.5, fov=65),
    "normal_road": dict(pos=(500452, 4400500), h=1.3, look=(500400, 4400506), lh=0.5, fov=65),
    "wide_air":    dict(pos=(500290, 4400455), h=28, look=(500325, 4400500), lh=0, fov=65),
    "ring_a":      dict(pos=(500300, 4400420), h=70, look=(500365, 4400505), lh=0, fov=60),
    "ring_b":      dict(pos=(500790, 4400430), h=60, look=(500725, 4400500), lh=0, fov=60),
}
