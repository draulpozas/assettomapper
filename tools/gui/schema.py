"""Options of config.py shown in the form: group, type, default and help (after docs/config-reference.md).

Kinds:
  bool, int, num, str          plain values
  choice                       one of `choices` (None = the empty entry); `labels`: value -> text shown for it
  strlist                      list of text
  literal                      any plain Python value, edited as text (tuples, nested dicts…)
  dict                         dict(...) with known `fields`; `nullable`: None turns the layer off;
                               `auto`: the string "auto" is also a valid value (VINEYARDS)
Options that are not here are listed under "Other" as literals. Code (tree_weights) is never shown as editable.
"""
from __future__ import annotations

import biomes
import building_regions
import countries
import crops
import field_crops
import seasons
from configio import ConfigError, fmt, safe_eval

GROUPS = ["Identity and credits", "Window", "Road network", "Corridor mode and background", "Data sources",
          "Carriageway: widths and markings", "Structures, slopes and water", "Signs", "Vegetation and look",
          "Game: starts, AI, traffic", "Tools", "Other"]


def O(name, group, kind, default=None, help="", **kw):
    return dict(name=name, group=group, kind=kind, default=default, help=help, **kw)


def F(key, type_, default=None, choices=None):
    return dict(key=key, type=type_, default=default, choices=choices)


_G = GROUPS
# the countries with signs of their own, read when the app starts
_SIGN_COUNTRIES = countries.own_signs()


def _names(kind):
    return ", ".join(repr(n) for n in countries.sources(kind))


_SIGN_LABELS = {c: f"{name} ({c})" for c, name in _SIGN_COUNTRIES.items()}
SCHEMA = [
    # identity
    O("TRACK_ID", _G[0], "str", "", "Folder of the track in AC's content/tracks. Fixed when the map is created", locked=True),
    O("TRACK_NAME", _G[0], "str", "", "Name in Content Manager"),
    O("TRACK_NAME_SHORT", _G[0], "str", "", "Short name (CM, HUD)"),
    O("COUNTRY", _G[0], "str", "", "ui_track.json country"),
    O("CITY", _G[0], "str", "", "ui_track.json city: the real town or area"),
    O("TAGS", _G[0], "strlist", [], "CM tags, comma separated"),
    O("DATA_CREDITS", _G[0], "literal", None, "None = built from the sources. A text replaces it whole (keep the OpenStreetMap credit)"),
    O("UI_LANG", _G[0], "choice", "en", "Language of the sentences the build adds to the description", choices=["en", "es"]),
    O("LOOP_DESC", _G[0], "str", "", "Description of the AI loop"),
    O("EXTRA_DESC", _G[0], "str", "", "Description of the other roads"),
    # window
    O("CRS", _G[1], "str", "", "Projected CRS of the map (UTM). Set by the map", locked=True),
    O("WINDOW", _G[1], "dict", {}, "SW corner and size in m, whole km. Set by the map: draw a new rectangle",
      fields=[F("x0", "num"), F("y0", "num"), F("w", "num"), F("h", "num")], locked=True),
    # road network
    O("INCLUDE", _G[2], "literal", {}, "OSM ref -> stroke name"),
    O("WAY_INCLUDE", _G[2], "literal", {}, "name -> list of segment ids (OSM way ids): roads without a ref, village streets"),
    O("WAY_EXCLUDE", _G[2], "literal", (), "segment ids (OSM way ids) left out"),
    O("X_CUT", _G[2], "literal", {}, "ref -> maximum local x"),
    O("CUT", _G[2], "literal", {}, "ref -> dict(x0=, x1=, y0=, y1=) in local m"),
    O("SEGMENT", _G[2], "literal", {}, "stroke -> stretch of a road to keep: [(x, y) start, waypoints…, (x, y) end]"),
    O("ROUTE", _G[2], "literal", None, "dict(points=[(x, y)…], prefer=[refs], pad_end=True, exact=True, …): path through OSM (exact: the junctions do not move it)"),
    O("LINKS", _G[2], "literal", {}, "name -> points: links without a code"),
    O("TRANSITION_AUTO", _G[2], "bool", False, "Stub or merged curve where the route passes from road A to road B"),
    O("TRANSITIONS", _G[2], "literal", [], "[dict(at=(x, y), mode='stub'|'merge'|'none')]"),
    O("TRANSITION_STUB", _G[2], "num", 40.0, "m of the stub"),
    O("KEEP_ROUNDABOUTS", _G[2], "bool", False, "Keep large OSM roundabouts as whole rings"),
    O("ROUNDABOUT_MIN_R", _G[2], "num", 18.0, "m: rings at least this big get a kerbed island, shrubs and signs"),
    O("ROUNDABOUT_ISLANDS", _G[2], "bool", False, "Entry and exit of the large roundabouts apart, with an island between them (needs KEEP_ROUNDABOUTS)"),
    O("ROUNDABOUT_LANE", _G[2], "num", 4.5, "m: width of those entries and exits"),
    O("ROUNDABOUT_MARKS", _G[2], "bool", True, "Island, signs and markings of big roundabouts"),
    O("TRIANGLE_MAX", _G[2], "num", 0.0, "m: OSM triangle junctions up to this size become one node"),
    O("PRUNE_WAY_SPURS", _G[2], "bool", False, "Drop dead-end branches of the WAY_INCLUDE roads"),
    O("PRUNE_CUT_STUBS", _G[2], "bool", False, "Drop the leftovers after a CUT trim"),
    O("MIN_RADIUS", _G[2], "num", 0.0, "m: smooth elbows tighter than this; 0 = no"),
    O("TURN_PAD", _G[2], "num", 6.0, "m the turning pad at a road end sticks out"),
    O("GRADE_SEP_REMOVE", _G[2], "literal", [], "[(x, y)]: cancel an automatic grade separation"),
    # corridor and background
    O("CORRIDOR", _G[3], "dict", None, "Single-road map: full detail near the roads, cheap background beyond. Off = area map",
      nullable=True, fields=[F("detail", "num", 500.0), F("mid", "num", 1500.0), F("far_px", "int", 256), F("wall", "lit", None), F("cut", "lit", None)]),
    O("HORIZON", _G[3], "dict", None, "Ring of low-resolution relief and photo around the terrain (run tools/horizon.py)",
      nullable=True, fields=[F("km", "num", 15.0), F("res", "num", 50.0), F("px", "int", 128)]),
    O("TREES_FAR", _G[3], "dict", None, "Sparse trees on far canopy",
      nullable=True, fields=[F("dist", "num", 2000.0), F("dens", "num", 0.001)]),
    # data sources
    O("DEM_SOURCE", _G[4], "choice", "ign", "Elevation source; auto = the one of each country, on its side of the border. It also gives the relief of HORIZON and the heights of TREE_HEIGHTS (only ign has them)", choices=["auto", *countries.sources("elevation")]),
    O("ORTHO", _G[4], "literal", None, "None = 'pnoa'. 'auto' = the photo of each country, on its side of the border. Or one of " + _names("orthophoto") + ", or dict(url=, layer=, version=, credit=) for any WMS"),
    O("DESHADOW", _G[4], "bool", False, "Remove the relief shading baked into the orthophoto"),
    O("OVERPASS_URLS", _G[4], "literal", None, "Overpass servers to use"),
    O("BUILDINGS_SOURCE", _G[4], "choice", "osm", "Building footprints", choices=["osm", "catastro"]),
    O("CATASTRO_SOURCE", _G[4], "literal", "dgc", _names("buildings") + ", dict(...) or a list"),
    O("CATASTRO_AREAS", _G[4], "literal", None, "[(x0, y0, x1, y1)] UTM boxes: cadastre only there"),
    O("CATASTRO_NEAR_ROADS", _G[4], "bool", False, "With CATASTRO_AREAS, also the cells near the roads"),
    O("BUILDINGS_MAX_DIST", _G[4], "num", 200.0, "m from the roads within which cadastre buildings are used"),
    O("SEA_DEPTH", _G[4], "dict", {}, "Generated sea floor", fields=[F("coast", "num", 1.0), F("slope", "num", 0.04), F("max", "num", 40.0)]),
    O("SEA_MARGIN", _G[4], "num", 6000.0, "m of sea drawn beyond the window"),
    O("SEA_PX", _G[4], "int", 256, "px/km of photo blocks that are all sea"),
    # carriageway
    O("ROAD_WIDTHS", _G[5], "bool", True, "Use widths.json measured on the orthophoto"),
    O("WIDTH_OVERRIDES", _G[5], "literal", [], "[dict(road=, frm=(x, y), to=(x, y), width=m or None)]"),
    O("SURFACE_OVERRIDES", _G[5], "literal", [], "[dict(road=, frm=(x, y), to=(x, y), level=0 (smooth) to 6 (barely drivable))]: bumpiness of a stretch; tab Widths and bumps"),
    O("ROAD_AGE", _G[5], "num", None, "Age of the asphalt of every road, 0 (new: dark, fine) to 1 (old: light, coarse). None = random for each road, always the same one", nullable=True),
    O("AGE_OVERRIDES", _G[5], "literal", [], "[dict(road=, frm=(x, y), to=(x, y), age=0 (new) to 1 (old))]: age of the asphalt of a stretch"),
    O("ROAD_ROUGHNESS", _G[5], "num", 1.0, "Roughness of the asphalt grain, visual (relief, contrast) and felt (light vibration of the car); 0 = glass"),
    O("TRAFFIC_CALMING", _G[5], "dict", {}, "Speed humps, raised tables and cushions (humps) and transverse rumble strips (strips) of "
      "OpenStreetMap, with their paint and the hump sign (signs). They are felt when driving: height 0.5 = half as high. Off = none",
      nullable=True, fields=[F("humps", "bool", True), F("strips", "bool", True), F("signs", "bool", True), F("height", "num", 1.0)]),
    O("EDGE_RUMBLE", _G[5], "dict", {}, "Edge line with ribs that shakes the car and sounds, outside towns. roads: auto = the primary roads "
      "with a paved shoulder of min_shoulder m or more, or road names separated by commas. Off = none", nullable=True,
      fields=[F("roads", "str", "auto"), F("min_shoulder", "num", 0.6)]),
    O("WIDTH_CLAMP", _G[5], "literal", None, "(min, max) factor of the class width, e.g. (0.75, 1.15)"),
    O("MARKINGS", _G[5], "literal", {}, "road -> (edge lines, centre line); roads not listed: (True, True)"),
    O("EDGE_RANGES", _G[5], "literal", {}, "ref -> [(s_from, s_to)]: edge lines only there"),
    O("CENTER_MIN_WIDTH", _G[5], "num", 6.0, "m: from this carriageway width on, centre line always; narrower roads only with OSM lane_markings=yes"),
    O("SIDE_FOLLOW", _G[5], "bool", True, "terrain next to the road keeps the natural slope (drop-offs, steep flanks) instead of a flat ledge"),
    O("CENTER_RANGES", _G[5], "literal", {}, "ref -> [((x, y), (x, y))]: centre line only there"),
    # structures
    O("STRUCTURES", _G[6], "literal", [], "Bridges and tunnels come from OSM; entries add, remove or force one. None = no structures"),
    O("POWER_LINES", _G[6], "dict", {}, "Overhead power lines from OpenStreetMap. wood: share of the pole lines without a material that are wooden (0-1). Off = none",
      nullable=True, fields=[F("wood", "num", 0.4)]),
    O("BARRIERS", _G[6], "dict", {}, "Fences and walls beside the roads: those of OpenStreetMap and invented ones next to houses "
      "10 to house_dist m from the road, about offset m from the asphalt. reach: how far an OSM line is still drawn. Off = only FENCES",
      nullable=True, fields=[F("osm", "bool", True), F("fill", "bool", True), F("house_dist", "num", 40.0), F("offset", "num", 3.0),
                             F("reach", "num", 50.0)]),
    O("STONE_GUARDRAILS", _G[6], "dict", {}, "Old granite blocks instead of the metal guardrail on narrow, worn roads above a steep, large drop "
      "(mountain passes). width: narrower than this (m); level: bumpiness level from which it counts as worn; drop: m the ground "
      "falls within reach m of the road; min_len: shortest stretch (m). Off = metal everywhere", nullable=True,
      fields=[F("width", "num", 6.5), F("level", "num", 2.0), F("drop", "num", 30.0), F("reach", "num", 60.0),
              F("min_len", "num", 200.0)]),
    O("BRIDGE_STYLE", _G[6], "choice", "concrete", "Bridge style", choices=["concrete", "stone"]),
    O("SLOPES", _G[6], "dict", {}, "Cut and fill faces. Off = none", nullable=True,
      fields=[F("slope", "num", 1.1), F("rock", "num", 1.6), F("reach", "num", 40.0), F("moved", "num", 1.0),
              F("earth", "str", "Ground109"), F("rock_tex", "str", "Rock058")]),
    O("WALLS", _G[6], "dict", {}, "Retaining walls where the DEM is near-vertical. Off = none", nullable=True,
      fields=[F("auto", "bool", True), F("rise", "num", 3.0), F("min_len", "num", 20.0),
              F("style", "choice", "stone", ["stone", "concrete"])]),
    O("ROCKS", _G[6], "dict", {}, "Bare rock found in the relief, the photo and OpenStreetMap. ground: large rock texture on rocky ground; "
      "faces: natural walls, also instead of masonry next to the road; relief: rugged hillsides away from the road; "
      "stones: how many loose rocks (0 = none); kind: limestone, schist or granite. Off = none. Build again from 'terrain'",
      nullable=True, fields=[F("ground", "bool", True), F("faces", "bool", True), F("relief", "bool", True),
                             F("stones", "num", 1.0),
                             F("kind", "choice", "limestone", ["limestone", "schist", "granite"])]),
    O("WATER", _G[6], "dict", {}, "Lakes, rivers, streams, dams from OSM. rocks: how many round rocks on the banks (0 = none). Off = none",
      nullable=True, fields=[F("lakes", "bool", True), F("rivers", "bool", True), F("stream_reach", "num", 400.0),
                             F("min_lake", "num", 1500.0), F("rocks", "num", 1.0)]),
    O("VIEWPOINTS", _G[6], "dict", {}, "Drivable lay-bys on OSM car parks. Off = none", nullable=True,
      fields=[F("max_dist", "num", 25.0), F("min_area", "num", 30.0), F("max_area", "num", 2500.0), F("max_area_open", "num", 5000.0)]),
    # signs
    O("SIGN_STYLE", _G[7], "choice", "auto", "'auto': from the country of the OSM boundaries",
      choices=["auto", *_SIGN_COUNTRIES], labels=_SIGN_LABELS),
    O("SIGN_STYLE_DEFAULT", _G[7], "choice", None, "With 'auto': signs of the points in an unknown country (empty = those of the first known one)",
      choices=[None, *_SIGN_COUNTRIES], labels=_SIGN_LABELS),
    O("SIGN_VMAX", _G[7], "literal", None, "country -> maximum legal speed (km/h) on the open road (90 if it is not here)"),
    O("SIGN_ATLAS_MAXH", _G[7], "literal", None, "px: maximum height of the sign atlas (None = 8192)"),
    O("DIRECTION_TOWNS", _G[7], "literal", None, "Towns on direction signs besides the next one"),
    O("PASSES", _G[7], "literal", {}, "road -> pass name"),
    O("PASS_SIGNS", _G[7], "dict", {}, "Pass signs. Off = none", nullable=True, fields=[F("climb", "num", 100.0)]),
    O("SPEED_CAMERAS", _G[7], "dict", {}, "Warning signs (S-991 with the limit, or with the length of an average-speed section) before the "
      "speed cameras of OpenStreetMap, advance m before each, outside towns, only in Spain. Off = none", nullable=True,
      fields=[F("advance", "num", 1000.0), F("fixed", "bool", True), F("sections", "bool", True)]),
    O("NARROWING_SIGNS", _G[7], "dict", {}, "P-17 warning signs (narrowing of the carriageway) advance m before each place where the road gets "
      "narrower by min_drop m or more, outside towns. Off = none", nullable=True,
      fields=[F("advance", "num", 500.0), F("min_drop", "num", 0.3)]),
    O("REGION_MIN_RUN", _G[7], "num", 400.0, "m the road must stay inside the new region for a sign"),
    O("REGION_SIGNS_REMOVE", _G[7], "literal", None, "[(x, y)]: remove automatic region signs within 150 m"),
    O("REGION_PANELS", _G[7], "literal", {}, "The map's own panels"),
    O("REGION_SIGNS", _G[7], "literal", [], "Region signs placed by hand (turns the automatic ones off)"),
    # vegetation
    O("TREE_BIOME", _G[8], "choice", None, "Vegetation biome (tools/biomes.py): species, tints for SEASON and where each grows. "
      "Empty = the one proposed for the place. Ignored if config.py has its own tree_weights()",
      choices=[None, *biomes.BIOMES]),
    O("TREE_ZONES", _G[8], "literal", [], "Special zones on top of the biome: [dict(name=, species=, weight=, poly=[(x, y) UTM…], "
      "z=(min, max), aspect=1 shady / -1 sunny, edge=150)]. Drawn and edited in the Vegetation bar"),
    O("TREE_SPECIES", _G[8], "literal", None, "species -> (sprite model, (r, g, b) tint, saturation, mean height m[, dict]): "
      "replaces or adds species of the biome; required with tree_weights() (code: edit it in config.py)"),
    O("TREE_VARIATION", _G[8], "dict", None, "Per-tree variation. Off = one tone per sprite", nullable=True,
      fields=[F("tints", "int", 3), F("bright", "num", 0.12), F("hue", "num", 0.05), F("wh", "num", 0.15),
              F("mirror", "bool", True), F("top", "bool", True), F("paired", "bool", True), F("max_variants", "int", 4)]),
    O("TREE_SIZES", _G[8], "dict", dict(young=0.25, adult=0.45, large=0.23, huge=0.07, spacing=0.6),
      "Tree sizes: shares of young, adult, large and huge trees (varying by stands), and no trunk within 'spacing' x the "
      "crown radius of a taller tree. Off = the old random heights", nullable=True,
      fields=[F("young", "num", 0.25), F("adult", "num", 0.45), F("large", "num", 0.23), F("huge", "num", 0.07),
              F("spacing", "num", 0.6)]),
    O("TREE_LUSH", _G[8], "dict", dict(edge=1.0, over=5.0, density=1.0, roof=1.0),
      "Leafy road edges where the photo shows wood: 'edge' = amount of clumps and edge trees (0 = none), 'over' = height "
      "(m) above which crowns may cover the road, 'density' = trees in general, 'roof' = branches closing over the road above 'over' where the wood covers it "
      "(0 = none). Off = the edges as before",
      nullable=True, fields=[F("edge", "num", 1.0), F("over", "num", 5.0), F("density", "num", 1.0),
                             F("roof", "num", 1.0)]),
    O("TREE_RIVERS", _G[8], "dict", dict(reach=1.0),
      "Riverside species (willow, alder, poplar, ash, tamarisk…) next to rivers, streams and lakes: 'reach' stretches the "
      "bands (1 = 30 m beside a river, 12 m beside a stream). Off = the species of the biome everywhere", nullable=True,
      fields=[F("reach", "num", 1.0)]),
    O("TREE_HEIGHTS", _G[8], "dict", dict(),
      "Measured tree heights (those of the IGN, Spain only; downloaded once into data/canopy). Elsewhere, or off, the heights "
      "of the tree sizes", nullable=True, fields=[]),
    O("TREE_SHADOW", _G[8], "dict", None, "Tree shadows baked into the terrain texture. Off = none", nullable=True,
      fields=[F("strength", "num", 0.35), F("size", "num", 0.8)]),
    O("TREE_COLLISION", _G[8], "num", 10.0, "m from the edge of the asphalt: trees of 4 m or more this close have a solid "
      "trunk; 0 = none"),
    O("CANOPY", _G[8], "choice", "green", "'dry' for summer Mediterranean photos", choices=["green", "dry"]),
    O("TREE_ALPHA", _G[8], "choice", "sharp", "'soft' = the old averaged alpha", choices=["sharp", "soft"]),
    O("TREE_COLORS", _G[8], "literal", None, "species -> colour on trees_map.png"),
    O("TREE_ROWS", _G[8], "literal", [], "Tree lines"),
    O("SEASON", _G[8], "choice", "autumn", "'autumn' paints each deciduous species with its palette (reds, ochres, yellows, some still green) "
      "and grades the photo; 'summer' keeps it; 'spring': light yellowish greens, almond and fruit trees in blossom, some bushes in flower, fresh grass, shoots on the vines; 'winter': deciduous trees without leaves, dull grass, darker soil, and snow above the altitude of SNOW. A change needs Trees, Terrain textures and Vineyards again, not only the last step",
      choices=list(seasons.SEASONS)),
    O("SNOW", _G[8], "dict", None, "Snow of the winter season (visual only; needs SEASON = winter, then Trees and Terrain textures again): "
      "white patches on the ground and on the evergreen crowns between 'line' (m: the first patches) and 'full' (m: all white), lower on shady "
      "slopes, less on steep ones. Auto: the altitudes of the biome (none in the warm ones). Off: no snow",
      nullable=True, auto=True, fields=[F("line", "num", None), F("full", "num", None)]),
    O("ROAD_LEAVES", _G[8], "dict", None, "Fallen leaves on the road in autumn (visual only; needs SEASON = autumn and Trees built in that season): "
      "patches of red, orange, yellow and brown leaves along the edges and the centre line, under the deciduous trees within 'reach' m of the asphalt. "
      "Auto: on with autumn. Off: none. Manual: density (1 = default), reach (m)",
      nullable=True, auto=True, fields=[F("density", "num", None), F("reach", "num", None)]),
    O("ROAD_LEAVES", _G[8], "dict", None, "Fallen leaves on the road in autumn (visual only; needs SEASON = autumn and Trees built in that season): "
      "patches of red, orange, yellow and brown leaves along the edges and the centre line, under the deciduous trees within 'reach' m of the asphalt. "
      "Auto: on with autumn. Off: none. Manual: density (1 = default), reach (m)",
      nullable=True, auto=True, fields=[F("density", "num", None), F("reach", "num", None)]),
    O("VINEYARDS", _G[8], "dict", None, "Vine rows detected in the photo. Auto: only where OSM has vineyard parcels by the roads "
      "(needs a mapper with vineyards.py 'auto'). Off: none. Manual: max_z / south_of", nullable=True, auto=True,
      fields=[F("max_z", "num", None), F("south_of", "lit", None)], preview="vines_map.png"),
    O("CROPS", _G[8], "dict", None, "Orchards of OSM (olive, almond, fruit, citrus, avocado): one tree on each crown of the photo. Auto: "
      "all those near the roads. No: none (only CROP_ZONES). Manual: unknown = what an orchard without a tree name is (empty: the "
      "commonest named one of the map, or the biome's)",
      nullable=True, auto=True, fields=[F("unknown", "choice", None, [*crops.TREES, crops.NONE])]),
    O("FIELD_CROPS", _G[8], "dict", None, "Cereal, maize, sunflower or lavender on the farmland of OSM, as GrassFX grass near the roads. Auto: all "
      "of it, with the crop each parcel names. No: none. Manual: unknown = what a farmland parcel without a crop is (empty: the "
      "commonest named one of the map, or cereal; none: left alone)",
      nullable=True, auto=True, fields=[F("unknown", "choice", None, [*field_crops.CATALOG, field_crops.NONE])]),
    O("CROP_ZONES", _G[8], "literal", [], "Parcels drawn by hand: [dict(name=, crop=, poly=[(x, y) UTM…], spacing=(m, m), angle=degrees)]. "
      "They win over OSM; crop='none' leaves a parcel alone. Drawn and edited in the Vegetation bar"),
    O("BUILDING_STYLE", _G[8], "choice", None, "House style: 'auto' = each house that of its region; empty = plain. A dict with "
      "finishes is custom: edit it in config.py", choices=[building_regions.AUTO, *building_regions.NAMES, None]),
    O("FENCES", _G[8], "literal", [], "Fences and walls placed by hand along a stretch: [dict(road=, frm=, to=, style=, sides=, offset=)]"),
    O("BARRIERS_REMOVE", _G[8], "literal", [], "Where no automatic fence or wall is drawn: [dict(at=(x, y)) or dict(frm=, to=, side_point=)]"),
    O("GATES", _G[8], "literal", [], "Housing estate gates"),
    O("GATE_NAME", _G[8], "str", "", "Text of the estate sign"),
    O("GATE_NOTICE", _G[8], "literal", ("", "", ""), "Notice lines of the estate sign"),
    # game
    O("LAYOUTS", _G[9], "literal", {}, "id -> dict(name, utm, road, toward, desc[, finish=…]): start points"),
    O("DEFAULT_LAYOUT", _G[9], "str", "", "Layout at the root of the track"),
    O("AI_LINE", _G[9], "bool", True, "Build the AC AI line (slowest, most fragile part)"),
    O("LOOP", _G[9], "literal", None, "AI loop: [(road, (x, y) entry, (x, y) exit), …]"),
    O("TRAFFIC", _G[9], "bool", True, "CSP traffic in every layout"),
    # tools
    O("CANDIDATES", _G[10], "literal", None, "For candidates_map.py"),
    O("PREVIEW_VIEWS", _G[10], "literal", None, "Cameras for kn5_preview.py"),
]
BY_NAME = {o["name"]: o for o in SCHEMA}
_OTHER = dict(group="Other", kind="literal", default=None, help="Not in the form: edited as plain text", fields=None)


def option(name: str) -> dict:
    return BY_NAME.get(name) or dict(_OTHER, name=name)


# ------------------------------------------------------------------------------------------ value <-> JSON
def _field_enc(f, v):
    t = f["type"]
    if t == "lit":
        return fmt(v, width=10**6)
    if t == "bool" and isinstance(v, bool):
        return v
    if t in ("num", "int") and isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    if t in ("str", "choice") and isinstance(v, str):
        return v
    raise ConfigError(f"unexpected value {v!r} for {f['key']}")


def encode(o: dict, v):
    """(JSON value, editable, reason) of a config value for the form."""
    k = o["kind"]
    try:
        if k == "bool" and isinstance(v, bool):
            return v, True, ""
        if k in ("int", "num") and isinstance(v, (int, float)) and not isinstance(v, bool):
            return v, True, ""
        if k == "str" and isinstance(v, str):
            return v, True, ""
        if k == "choice" and v in o["choices"]:
            return v, True, ""
        if k == "strlist" and isinstance(v, (list, tuple)) and all(isinstance(e, str) for e in v):
            return list(v), True, ""
        if k == "literal":
            return fmt(v, width=70), True, ""
        if k == "dict":
            if v is None and o.get("nullable"):
                return None, True, ""
            if v == "auto" and o.get("auto"):
                return "auto", True, ""
            if isinstance(v, dict):
                known = {f["key"]: _field_enc(f, v[f["key"]]) for f in o["fields"]
                         if f["key"] in v and (v[f["key"]] is not None or f["type"] == "lit")}
                return known, True, ""
    except ConfigError as e:
        return None, False, str(e)
    return None, False, "custom value: edit it in config.py"


def _num(raw, default, name):
    if isinstance(raw, str):
        try:
            raw = float(raw.replace(",", "."))
        except ValueError:
            raise ConfigError(f"{name}: not a number") from None
        return float(raw) if isinstance(default, float) or not raw.is_integer() else int(raw)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ConfigError(f"{name}: not a number")
    return raw


def _field_dec(f, raw, name):
    t = f["type"]
    if t == "lit":
        return safe_eval(raw)
    if t == "bool":
        return bool(raw)
    if t == "int":
        return int(_num(raw, 0, name))
    if t == "num":
        return _num(raw, f["default"] if f["default"] is not None else 0.0, name)
    return str(raw)


def decode(o: dict, raw, current):
    """Config value from what the form sends. `current` = the value now in the config (to keep unknown keys)."""
    k, n = o["kind"], o["name"]
    if k == "bool":
        return bool(raw)
    if k == "int":
        return int(_num(raw, 0, n))
    if k == "num":
        return _num(raw, o["default"], n)
    if k == "str":
        return str(raw)
    if k == "choice":
        v = None if raw in ("", None) else raw
        if v not in o["choices"]:
            raise ConfigError(f"{n}: {v!r} is not one of {o['choices']}")
        return v
    if k == "strlist":
        return [str(e) for e in raw]
    if k == "literal":
        return safe_eval(raw)
    if k == "dict":
        if raw is None:
            if not o.get("nullable"):
                raise ConfigError(f"{n} cannot be off")
            return None
        if raw == "auto":
            if not o.get("auto"):
                raise ConfigError(f"{n} has no auto mode")
            return "auto"
        known = {f["key"]: f for f in o["fields"]}
        out = {key: v for key, v in (current.items() if isinstance(current, dict) else []) if key not in known or key in raw}
        out_before = set(out)
        for key, f in known.items():
            val = raw.get(key)
            if val is None or val == "":
                out.pop(key, None)
            else:
                out[key] = _field_dec(f, val, f"{n}.{key}")
                if key not in out_before and f["type"] == "num" and isinstance(f["default"], float) and isinstance(out[key], int) \
                        and not isinstance(out[key], bool):
                    out[key] = float(out[key])      # a field switched on from its default (the browser sends 50 for 50.0)
        return out
    raise ConfigError(f"{n}: unknown kind {k}")
