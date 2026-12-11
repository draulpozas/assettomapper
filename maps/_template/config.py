"""{{NAME}}: everything specific to this map (template created by tools/new_map.py).

The modules in tools/ read it through tools/mapcfg.py (active map: --map <id> or maps/active.txt).
Coordinates: UTM (CRS below), never node ids (they change when the network is regenerated).
Small, complete example: maps/testbed/config.py.
"""

# ------------------------------------------------------------------------------ identity
TRACK_ID = "{{ID}}"                     # folder in AC's content/tracks
TRACK_NAME = "{{NAME}}"
TRACK_NAME_SHORT = "{{NAME}}"
COUNTRY = "Spain"
CITY = "{{NAME}}"
TAGS = ["freeroam", "mountain", "open world", "spain", "traffic"]
# data credits in the track description and the reference map. None = built from the sources used
# ("© OpenStreetMap contributors" + DEM_SOURCE + ORTHO + cadastre); a text replaces them (keep the OSM credit)
DATA_CREDITS = None
TRAFFIC = False         # CSP traffic.json (CSP AI traffic) in each start
AI_LINE = False         # AC AI line (fast_lane.ai): only to race against the AI; without it, practice,
                        # time attack and multiplayer work and the build is faster and free of AI line failures
# language of the sentences the build adds to the description in ui_track.json ("en" or "es"): use the one of
# the texts you write in this config (the desc of each start, LOOP_DESC, EXTRA_DESC)
UI_LANG = "en"
# ui_track.json text: "<start desc> N km loop (LOOP_DESC) with AI line and traffic; also EXTRA_DESC..."
LOOP_DESC = ""
EXTRA_DESC = "the local roads"

# ------------------------------------------------------------------------------ window
CRS = "{{CRS}}"            # UTM ETRS89. Spain: always EPSG:25830, the only zone the IGN elevation service serves
WINDOW = dict(x0={{X0}}, y0={{Y0}}, w={{W}}, h={{H}})   # SW corner and size (m); all four in WHOLE km (the build needs it)

# ------------------------------------------------------------------------------ corridor mode (linear map)
# None = area map. Map of one particular road: detail up to 'detail' m from the roads, medium quality up to
# 'mid' m, cheap background beyond (orthophoto at 'far_px' px/km, terrain at 40 m, no trees or houses) and, if 'wall',
# an invisible wall at that distance. See tools/corridor.py.
CORRIDOR = {{CORRIDOR}}
# stretch of a road between two points (the ends become map ends with a turning pad):
# stroke name -> [(x, y) UTM start, (x, y) UTM end]
SEGMENT = {}
# hand-set widths over those measured by tools/road_widths.py (widths.json): fixed width (m) between two UTM points of a
# road; width=None = the class's. E.g. dict(road="M-501", frm=(x, y), to=(x, y), width=7.0)
WIDTH_OVERRIDES = []
TURN_PAD = 6.0         # m the turning pad at the ends sticks out of the carriageway (the AI turns round on it)

# ------------------------------------------------------------------------------ road network (network.py)
# OSM ref -> stroke name (one ref can be joined to another: "LR-124": "A-124"). Choose with candidates_map.py.
# A->B rule (network.py): where the route passes from one road to another at an OSM junction, a stub of the one
# continuing or a merged curve depending on the turn; force per place with TRANSITIONS = [dict(at=(x, y) UTM, mode="stub"|"merge"|"none")]
TRANSITION_AUTO = True
# whole large roundabouts (radius >= ROUNDABOUT_MIN_R) in the network: not merged with nearby junctions
KEEP_ROUNDABOUTS = True
INCLUDE = {}
# roads without a code by OSM id (name -> way ids) and town streets linking a road with the main one
WAY_INCLUDE = {}
# way ids left out (e.g. one direction of a dual stretch, to keep a single carriageway)
WAY_EXCLUDE = set()
# roads cut before the edge: ref -> maximum local x
X_CUT = {}
# box in local m a road is trimmed to: ref -> dict(x0=, x1=, y0=, y1=) (optional keys)
CUT = {}

# network clean-up (network.py): OSM triangle junctions -> one node (m), dead-end branches of the
# WAY_INCLUDE roads, and remains after a CUT trim
TRIANGLE_MAX = 100.0
PRUNE_WAY_SPURS = True
PRUNE_CUT_STUBS = True

# ------------------------------------------------------------------------------ road markings (markings.py)
# (edge lines, centre line) per road, looking at the orthophoto; roads not listed: (True, True)
MARKINGS = {}
EDGE_RANGES = {}       # ref -> [(s from, s to)] with edge lines only on those stretches
CENTER_RANGES = {}     # ref -> [((x, y), (x, y))] UTM: centre line only between those points

# ------------------------------------------------------------------------------ AI and starts (layouts.py)
# AI line loop: [(road, entry junction UTM, exit junction UTM), ...] closed.
# Linear map: out and back along the stretch, [(road, A, B), (road, B, A)] with A and B the SEGMENT points (the AI
# makes the U-turn on the pads at the ends)
LOOP = []
# starts: id -> dict(name, utm=town centre, road=road of the through-town stretch, toward=point they face, desc)
# with finish=(x, y) UTM the start is a timed stretch from A to B (gates AC_AB_START / AC_AB_FINISH; utm = start)
LAYOUTS = {}
DEFAULT_LAYOUT = ""    # id of the start that goes at the root of the track

# ------------------------------------------------------------------------------ vegetation
# species -> (Poly Haven model in assets/sprites, RGB tint, saturation, mean height m).
# Models (assets/sprites): Poly Haven searsia_lucida, searsia_burchellii, island_tree_01, island_tree_02, tree_small_02,
# pine_tree_01, fir_tree_01, fir_sapling_medium, shrub_02; procedural (tools/proc_trees.py) proc_encina, proc_melojo,
# proc_castano, proc_haya, proc_chopo, proc_chopo_lombardo, proc_fresno, proc_olivo, proc_alerce, proc_mata.
# An optional 5th element (dict) changes TREE_VARIATION for that species.
TREE_SPECIES = {
    "encina":  ("searsia_lucida", (0.78, 0.86, 0.70), 0.85, 7.0),
    "quejigo": ("island_tree_01", (1.25, 0.95, 0.55), 1.10, 10.0),
    "pino":    ("pine_tree_01",   (0.95, 1.00, 0.92), 1.00, 13.0),
    "chopo":   ("island_tree_02", (1.40, 1.25, 0.50), 1.10, 16.0),
}


def tree_weights(z, shade, smoothstep):
    """Weight of each species by altitude z (m) and shade (0 sunny side .. 1 north-facing slope). Adjust to the area."""
    lowz = smoothstep((600 - z) / 60)
    return {
        "chopo":   lowz * 0.9,
        "encina":  1.0 - shade * 0.6,
        "quejigo": 0.6 + shade * 0.4,
        "pino":    (1 - lowz) * 0.5,
    }


# per-tree variation (trees.py): tones, the model's two views, canopy seen from above, width and mirroring.
# None = a single tone per sprite (the look of the first maps).
TREE_VARIATION = dict()
# tree shadows baked into the terrain texture (trees.py, after terrain_tex.py); None = no shadow
TREE_SHADOW = dict(strength=0.35, size=0.8)
# house style (building_styles.py): castilian, rioja, sierra, tuscan (Tuscany), whitewashed (Spanish coast),
# alpine, or dict(base=..., ...)
# to change finishes, colours or types; None = the 5 textures of the first maps
BUILDING_STYLE = "castilian"

# vineyard (vineyards.py): "auto" = only if OSM has vineyard plots near the roads (max_z from their height);
# None = no vineyard; dict(max_z=maximum height or omitted, south_of=[(x, y) UTM...] or None) = always
VINEYARDS = "auto"                    # vine rows only where OSM has vineyard plots near the roads; None = off

# ------------------------------------------------------------------------------ region signs (region_signs.py)
# With REGION_SIGNS empty they are placed automatically at each country / community / province boundary crossing
# (common catalogue region_signs.CATALOG; OSM boundaries in data/osm/boundaries.json). By hand: own panels (district...)
# in REGION_PANELS, with images in maps/<id>/signs/, and their placement in REGION_SIGNS.
REGION_PANELS = {}
REGION_SIGNS = []      # dict(road, at=(x, y) UTM of the boundary, toward=(x, y) UTM, panel, after=m past the boundary)

# ------------------------------------------------------------------------------ direction signs (direction_signs.py)
# Important places shown on the signs besides the next town, on the branch that is the shortest way
# to them (capital, ports, main towns). Chosen with the user after network.py
# (`python tools/direction_signs.py --candidates`); empty if all the towns are similar.
DIRECTION_TOWNS = []
# Pass signs (pass_signs.py): automatic at the OSM passes that are the summit of a road; adjustments:
# PASS_SIGNS = dict(climb=100, add=[dict(at=(x, y), name="Puerto de X", ele=1234)], remove=[(x, y)]) or None.

# ------------------------------------------------------------------------------ maps for the user
PASSES = {}            # road -> name of the pass (reference map)
CANDIDATES = dict(proposed={}, skip=set())   # candidates_map.py: ref -> (label, colour); refs to ignore
