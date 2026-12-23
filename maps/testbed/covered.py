"""Variant of the test bench for the junctions inside galleries and tunnels (tools/covered.py): invented 2 x 1 km map. It is the
config of a map of its own: tools/selftest_covered.py copies it to a temporary workspace as maps/testbed_covered/config.py. The
scene is covered_scene() of tools/synth_map.py (SCENE = "covered").
"""

TRACK_ID = "testbed_covered"
TRACK_NAME = "Testbed covered junctions (AssettoMapper)"
TRACK_NAME_SHORT = "Testbed covered"
COUNTRY = "Spain"
CITY = "Villaprueba"
TAGS = ["freeroam", "test"]
TRAFFIC = True
AI_LINE = False
LOOP_DESC = ""
EXTRA_DESC = ""
DATA_CREDITS = "Invented map (tools/synth_map.py)"

CRS = "EPSG:25830"
WINDOW = dict(x0=500000.0, y0=4400000.0, w=2000.0, h=1000.0)
SCENE = "covered"

INCLUDE = {r: r for r in ("GA-1", "GY-1", "GT-1", "TU-1", "TY-1", "TT-1", "TH-1", "TF-1", "PA-1")}
MARKINGS = {}
EDGE_RANGES = {}
CENTER_RANGES = {}
WATER = None
VIEWPOINTS = None
LOOP = []
LAYOUTS = {
    "galeria": dict(name="Gallery", utm=(500150, 4400250), road="GA-1", toward=(500300, 4400250),
                    desc="Along the gallery, with a Y and a T inside."),
    "tunel": dict(name="Tunnel", utm=(500150, 4400700), road="TU-1", toward=(500300, 4400700),
                  desc="Through the tunnel, with a Y and a T inside."),
}
DEFAULT_LAYOUT = "galeria"

STANDS = []
VINEYARDS = None
BUILDINGS_SOURCE = "osm"
REGION_PANELS = {}
REGION_SIGNS = []

# cameras of tools/kn5_preview.py: both junctions of the gallery and of the tunnel, from each road
# z, lz: heights above sea level; h would be measured from the roof
PREVIEW_VIEWS = {
    "gallery_y":      dict(pos=(500500, 4400251.5), z=601.9, look=(500440, 4400248), lz=601.5, fov=75),
    "gallery_y_side": dict(pos=(500385, 4400219), z=600.0, look=(500440, 4400247), lz=601.5, fov=75),
    "gallery_t":      dict(pos=(500585, 4400248.5), z=601.9, look=(500625, 4400248), lz=601.5, fov=75),
    "gallery_t_side": dict(pos=(500621.5, 4400215), z=600.7, look=(500620, 4400250), lz=601.5, fov=75),
    "gallery_air":    dict(pos=(500480, 4400150), h=45, look=(500520, 4400245), lh=0, fov=70),
    "tunnel_y":       dict(pos=(500500, 4400701.5), z=603.6, look=(500440, 4400698), lz=603.0, fov=75),
    "tunnel_y_side":  dict(pos=(500385, 4400668), z=603.1, look=(500440, 4400697), lz=603.0, fov=75),
    "tunnel_t":       dict(pos=(500565, 4400698.5), z=603.6, look=(500605, 4400702), lz=603.0, fov=75),
    "hillside":       dict(pos=(500950, 4400440), h=25, look=(501080, 4400480), lh=3, fov=70),
    "spur":           dict(pos=(501160, 4400878), h=5, look=(501205, 4400880), lh=3, fov=75),
    "spur_in":        dict(pos=(501220, 4400881), z=601.8, look=(501270, 4400880), lz=601.8, fov=75),
    "pass":           dict(pos=(501440, 4400600), h=40, look=(501505, 4400710), lh=0, fov=70),
    "tunnel_t_side":  dict(pos=(500601.5, 4400735), z=603.3, look=(500600, 4400700), lz=603.0, fov=75),
}
