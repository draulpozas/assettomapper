"""{{NAME}}: everything specific to this map (template created by tools/new_map.py).

The modules in tools/ read it through tools/mapcfg.py (active map: --map <id> or maps/active.txt).
Coordinates: UTM (CRS below), never node ids (they change when the network is regenerated).
Small, complete example: maps/testbed/config.py.
"""

# ------------------------------------------------------------------------------ identity
TRACK_ID = "{{ID}}"                     # folder in AC's content/tracks
TRACK_NAME = "{{NAME}}"
TRACK_NAME_SHORT = "{{NAME}}"
COUNTRY = "{{COUNTRY}}"
CITY = "{{NAME}}"
TAGS = {{TAGS}}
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
# an invisible wall at that distance. With HORIZON, the terrain ends at 'cut' m (absent = 'mid') and the horizon ring starts
# there. See tools/corridor.py.
CORRIDOR = {{CORRIDOR}}
# stretch of a road between two points (the ends become map ends with a turning pad):
# stroke name -> [(x, y) UTM start, (x, y) UTM end]
SEGMENT = {}
# hand-set widths over those measured by tools/road_widths.py (widths.json): fixed width (m) between two UTM points of a
# road; width=None = the class's. E.g. dict(road="M-501", frm=(x, y), to=(x, y), width=7.0)
WIDTH_OVERRIDES = []
# bumpiness of a stretch, from 0 (perfectly smooth) to 6 (barely drivable), over the default of its class and width.
# E.g. dict(road="M-501", frm=(x, y), to=(x, y), level=4)
SURFACE_OVERRIDES = []
# stretches with asphalt of another age, on both lanes or on one, along the roads of bumpiness 1 to 4: 0 = none, 2 = twice as many
RESURFACED = 1.0
TURN_PAD = 6.0         # m the turning pad at the ends sticks out of the carriageway (the AI turns round on it)

# ------------------------------------------------------------------------------ road network (network.py)
# OSM ref -> stroke name (one ref can be joined to another: "LR-124": "A-124"). Choose with candidates_map.py.
# A->B rule (network.py): where the route passes from one road to another at an OSM junction, a stub of the one
# continuing or a merged curve depending on the turn; force per place with TRANSITIONS = [dict(at=(x, y) UTM, mode="stub"|"merge"|"none")]
TRANSITION_AUTO = True
# whole large roundabouts (radius >= ROUNDABOUT_MIN_R) in the network: not merged with nearby junctions
KEEP_ROUNDABOUTS = True
# their entries and exits apart, as in OSM, with an island between them
ROUNDABOUT_ISLANDS = True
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
# biome (tools/biomes.py): tree species, their tints for SEASON and where each grows (altitude, shady or sunny side,
# leaf type of the OSM forests). new_map.py proposes one from the place; list them with tools\biomes.py:
# spain_interior, spain_gredos, spain_guadarrama, spain_rioja, spain_mediterranean, italy_tuscan, generic_mountains, generic
TREE_BIOME = "{{BIOME}}"
# "summer" keeps the colours of the orthophoto, with green vines and leaves; "autumn" grades them
SEASON = "summer"
# special zones on top of the biome (a chestnut grove, a beech wood…): extra weight for one species inside a polygon,
# dict(name=, species=, weight=1.0, poly=[(x, y) UTM, …], z=(min m, max m) or None, aspect=0 (1 = shady side,
# -1 = sunny side), edge=150 m of soft border)
TREE_ZONES = []
# TREE_SPECIES = {name: (model, (r, g, b) tint, saturation, mean height m)} replaces or adds species of the biome.
# A function tree_weights(z, shade, smoothstep) here rules instead of biome and zones (see docs/config-reference.md).


# per-tree variation (trees.py): tones, the model's two views, canopy seen from above, width and mirroring.
# None = a single tone per sprite (the look of the first maps).
TREE_VARIATION = dict()
# tree sizes (trees.py): young, adult, large and huge trees in these shares, by stands, up to the species' maximum height;
# one tree per lone canopy patch of the photo, and no trunk under the crown of a taller one. None = the old heights
TREE_SIZES = dict()
# leafy road edges (trees.py): where the photo shows wood beside the road, a low curtain of clumps, trees from 2.5 m of
# the asphalt and some understorey; no leaf within 0.5 m of the asphalt below `over` m. `roof`: branches that close over
# the road above `over` m where the wood covers it (measured heights, or the photo alone); 0 = no roof. None = the edges as before
TREE_LUSH = dict(edge=1.0, over=5.0, density=1.0, roof=1.0)
# riverside species (willow, alder, poplar, ash…) next to rivers, streams and lakes; reach stretches the bands (1 = 30 m
# beside a river, 12 m beside a stream). None = the species of the biome everywhere
TREE_RIVERS = dict(reach=1.0)
# measured tree heights (IGN, Spain only; tools/canopy.py); None: the heights of TREE_SIZES
TREE_HEIGHTS = dict()
# tree shadows baked into the terrain texture (trees.py, after terrain_tex.py); None = no shadow
TREE_SHADOW = dict(strength=0.35, size=0.8)
# solid trunks: trees of 4 m or more within this distance (m) of the edge of the asphalt; bushes never; None = no
# collision
TREE_COLLISION = 10.0
# house style (building_styles.py): "auto" = each house that of the region where it is, or one for the whole map:
# spain_castile, spain_galicia, pyrenees... (docs/config-reference.md), or dict(base=..., ...) to change finishes,
# colours or types; None = the 5 textures of the first maps
BUILDING_STYLE = "auto"

# vineyard (vineyards.py): "auto" = only if OSM has vineyard plots near the roads (max_z from their height);
# None = no vineyard; dict(max_z=maximum height or omitted, south_of=[(x, y) UTM...] or None) = always
VINEYARDS = "auto"                    # vine rows only where OSM has vineyard plots near the roads; None = off
# orchards that OSM has near the roads (tools/crops.py): olive, almond, fruit, citrus, avocado, with a tree on each crown of
# the photo. None = off; dict(unknown="olivo") = "auto" saying what the orchards without a tree name in OSM are
CROPS = "auto"
# parcels drawn by hand, also with CROPS = None; they win over OSM (crop="none" leaves a parcel alone):
# dict(name=, crop="almendro", poly=[(x, y) UTM, …], spacing=(6, 6), angle=degrees)
CROP_ZONES = []
# the farmland of OSM as GrassFX grass near the roads: cereal, maize or sunflower (tools/field_crops.py). A parcel that does not
# say its crop gets the commonest one of the map, or cereal. None = off; dict(unknown="maiz") = saying it ("none" = left alone)
FIELD_CROPS = "auto"

# ------------------------------------------------------------------------------ power lines (powerlines.py)
# Overhead lines from OpenStreetMap: towers, poles and cables. wood = share of the pole lines without a material in
# OSM that are wooden (the rest, concrete). None = no power lines.
POWER_LINES = dict(wood=0.4)

# ------------------------------------------------------------------------------ bare rock (rocks.py)
# Found in the relief, the photo and OpenStreetMap (plan: out/rock.png). ground: large rock texture on rocky ground; faces:
# natural walls above and below the road, also instead of the masonry walls of WALLS where the ground is rock; relief: rugged
# hillsides from 12 m of the asphalt on; stones: how many loose rocks (1 = normal, 0 = none); kind: shape of the rock, "limestone", "schist" or "granite". None = no rock. After a change, rebuild from "terrain".
ROCKS = dict(ground=True, faces=True, relief=True, stones=1.0, kind="limestone")

# ------------------------------------------------------------------------------ fences and walls (barriers.py)
# Those of OpenStreetMap (osm) and invented ones next to the houses 10 to house_dist m from the road (fill), about
# offset m from the asphalt. reach: how far from the road an OSM line is still drawn. None = neither (FENCES still are).
BARRIERS = dict(osm=True, fill=True, house_dist=40.0, offset=3.0, reach=50.0)
# nothing automatic here: dict(at=(x, y)) = the piece there; dict(frm=, to=, side_point=) = that side of that stretch
BARRIERS_REMOVE = []

# ------------------------------------------------------------------------------ region signs (region_signs.py)
# With REGION_SIGNS empty they are placed automatically at each country / community / province boundary crossing
# (common catalogue countries/<ISO>/; OSM boundaries in data/osm/boundaries.json). By hand: own panels (district...)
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
