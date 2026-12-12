# Changelog

All notable changes to AssettoMapper are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).
Before 1.0, a minor version (0.x.0) may rename config options or outputs; the old names keep working for one version,
with a note in the build log, and `tools/migrate_config.py` rewrites a config to the new names.

## [Unreleased]

### Added
- `AssettoMapper.exe` in the root starts the GUI and opens it in the browser.
- GUI: open the map's folder and delete a map, at the top of Advanced config.

### Changed
- A `LOOP` stretch takes, among the roads of that name, the one nearest to its two points (before: the last one).
- GUI: the AI loop (`LOOP`) is made by marking points on the roads, or there and back on a corridor map.
- GUI: a **General** tab with the basic settings under plain names (names, country, season, buildings, distant
  mountains, AI, traffic…); the other options are in **Advanced config**, the former Config tab.
- GUI layout: the panels that were above the map and the config form are tabs of a narrower right panel; the left side
  shows either the map, with warnings and messages under it, or the build picture with the log under it. The log of a
  command is cleared when another map is opened.
- GUI: a step bar says what is done and what comes next, and runs the downloads (they are no longer buttons under the
  map); the list of maps shows and opens the open map, unsaved changes are named in the header and leaving them asks;
  the drawing tools show only for a new map; the command output can be hidden; relief and real shape are switched on the
  map, with a legend.
- GUI: saving a route with points outside the window offers to enlarge it; a change of window moves `data/` to
  `_old/data_<date>`.
- GUI: a new window keeps the downloads that still fit (photo blocks, building footprints and, when it is smaller, map
  data and elevation); the photo step is done only when every block is there.
- GUI: while a command runs no other one can be started and the map cannot be changed; steps that cannot be run are
  disabled; the tab title shows what runs and how it ended; the build picture zooms and follows every command; ☆ sets
  the default start. Nothing of a map can be saved while it is being built.
- `ROUTE` has `main_roads` (**follow the main road** in the Route tab): the path no longer leaves the road for a parallel
  street. On in corridor maps made with the GUI; existing maps do not change.
- Wide rivers have no trees in the middle: only within `WATER["tree_margin"]` (4 m) of a bank. Rivers up to 8 m wide
  are as before.
- GUI: the Build step is no longer green when the network, the widths or the config changed after the last build; after
  a new network **full** is ticked.
- New maps (`new_map.py`) start with `SEASON = "summer"`. Maps without `SEASON` stay as before (`"autumn"`).
- `fetch_ortho.py` says which block failed and why, and that it waits before trying again.
- `road_widths.py` keeps the previous `widths.json` as `widths.json.bak` when it changes.
- `network.py` stores in `network.json` a fingerprint of the road options it used, so the GUI reports it as out of date
  only when those options change.
- `rebuild.ps1` writes the planned steps in its log (`Steps: …`).
- GUI: saving one entry of `LAYOUTS`, `LINKS` or another dict or list rewrites only that entry.
- `SEASON = "summer"`: the vine rows are green (they were always autumn red). Maps in autumn do not change.
- `fetch_osm.py` also asks for orchards and farmland with `trees` or `crop` mapped as relations (new downloads only).
- Direction signs: a road of the network that goes on in reality (past the edge of the map or a road left out) is a
  branch towards the towns it leads to, even outside the network. They are found in `osm.json` (window + 3 km; no new
  download). The log lists what each end leads to.
- Direction signs: a junction of three or more roads gets signs when two of its branches have a destination (it needed
  three). Its advance signs draw the other roads too, without names. Two arms to the same junction side by side (a road
  that overlaps itself, or a split carriageway) count once.

### Added
- GUI: road widths on the map, corrected by hand into `WIDTH_OVERRIDES`; the junctions with direction signs and their
  destinations, and `DIRECTION_TOWNS` chosen from the candidates; shaded relief of the DEM; the review tools as buttons
  with their pictures; a table of what each rebuild step redoes; and a picture of the map that fills in while it builds,
  with «Continue from» after a failure.
- `direction_signs.py --json` and `--towns`.
- Local web GUI (`tools\gui.ps1`, code in `tools/gui/`): draw the window as a rectangle in whole km (or an A→B stretch for
  a corridor map), create a map, edit the options of its `config.py` in a form and save them (only the changed plain
  values are rewritten, comments and code stay as they are), and run the downloads, `network.py`,
  `build_track.py --check` and `rebuild.ps1` with the log on screen. See [docs/gui.md](docs/gui.md).
- GUI corridor maps are created with `ROUTE = dict(points=[(x, y), …])` (the A→B points in UTM), so `network.py` finds the
  road. `network.py` stops with a clear message when the config selects no roads (instead of a traceback in
  `cluster_nodes`), and the GUI warns in the log before running a step on such a config.
- GUI: the A→B points of `ROUTE` of an open map can be added, inserted, dragged and deleted on the map and saved (other keys of `ROUTE` are kept); points outside `WINDOW` are flagged; «View route» runs `network.py` and draws the result.
- GUI: switching an option from Off to On (`CORRIDOR`, `HORIZON`, `TREES_FAR`, `TREE_SHADOW`…) fills its fields with the real defaults, and Save writes the whole dict.
- GUI: starts (`LAYOUTS`) are added with selectors and buttons from the route points or clicks on the map (free or timed A→B, snapped to the roads of `network.json`) and deleted with ×; a corridor map gets the first→last point layout automatically after `network.py`; the log warns when `LAYOUTS` is empty (the build stops without it).
- `fetch_osm.py`: each Overpass retry says the server, the reason (HTTP code, empty answer, or the start of a non-JSON
  reply such as «banned») and the wait; a server that answers banned / 403 is not used again in that download; when the
  retries run out the message says nothing was lost and to run it again later.
- GUI: choosing the roads on the map. Candidates from `osm.json` (numbered roads and streets without a ref) are drawn like
  `candidates_map.py` does; a click adds or removes them (`INCLUDE`, `WAY_INCLUDE`, `WAY_EXCLUDE`; refused when the option is code or
  has comments) or, in a route map, adds the point as a `ROUTE` waypoint. Links (`LINKS`) are drawn by clicking points. Each start
  shows its direction as an arrow, and ⇄ reverses it. «Real shape of the map» draws the 1 km blocks by quality (`CORRIDOR` detail,
  medium, background, the wall and the `HORIZON` ring) from `network.json` (or the `ROUTE` points before it exists) instead of the
  window rectangle. `tools/gui/selftest_roads.py` checks it, including the block quality against `corridor.block_px`.
- `VINEYARDS = "auto"` (the template's default): vine rows only where OSM has `landuse=vineyard` plots near the
  roads, otherwise `vineyards.py` skips itself. `max_z` comes from the height of those plots. `dict(...)` forces the
  vineyard (`max_z` can now be left out), `None` / `False` turns it off. `rebuild.ps1` runs the step for any
  value except `None` / `False`.
- Vegetation biomes (`tools/biomes.py`): `TREE_BIOME` chooses the tree species, their tints for `SEASON` (autumn / summer) and
  their weights by altitude, slope aspect and OSM leaf type, taken from the maps that had them (`spain_interior`,
  `spain_gredos`, `spain_guadarrama`, `spain_rioja`, `spain_mediterranean`, `italy_tuscan`, `generic_mountains`) plus `generic`.
  `TREE_ZONES` adds weight to a species inside a polygon (altitude band, preferred aspect, soft border); `TREE_SPECIES`
  replaces or adds species of the biome. A config with its own `tree_weights()` keeps it and nothing changes (checked: the
  same species, tree by tree, on every existing map). The template now has `TREE_BIOME` and `TREE_ZONES = []` instead of a
  copy of `tree_weights()`; `new_map.py` writes the biome proposed for the place (`--biome` chooses another).
  See [config-reference.md](docs/config-reference.md#biomes).
- Orchards (`tools/crops.py`): `CROPS = "auto"` (the template's default; maps without the option do not change) plants the
  olive, almond, fruit, citrus and avocado orchards of OSM with a tree on each crown seen in the photo. `CROP_ZONES` draws
  parcels by hand. Orchards without a tree name take the commonest named crop of the map, or the biome's. No scattered trees
  or vine rows inside them. See [config-reference.md](docs/config-reference.md#crops).
- GUI: `CROPS` in the form, and crop parcels drawn and edited on the map; «Preview species» shows the crops.
- `trees.py --preview`: tree placement and species only, coarse and without writing in `build/`, to
  `out/trees_preview.png` (3 s on a small map, 60 s on the largest).
- GUI: «Download ortho» button (`fetch_ortho.py`, any `ORTHO` provider). «Preview species» says which data the map still lacks (OSM,
  DEM, `network.json`, orthophoto) with the button to get it, and `trees.py` stops with a clear message instead of a traceback.
- GUI: «Vegetation» bar with the biome of the map and the proposed one, «custom vegetation» when `tree_weights()` rules, zones
  drawn and edited on the map (`TREE_ZONES`) and «Preview species». `tools/gui/selftest_veg.py` checks it.

### Fixed
- `trees.py`: the OSM forest patches by leaf type (`forest=` of the species weights) are tested only in each patch's bounding
  box instead of the whole window: the same masks, 466 s → 3 s on Entrepinos, 65 s → 1 s on Elba and Sierra Norte.
- `vineyards.py` built its mask with grids of the whole window (more than 16 GB on a 42 x 27 km window); it now only
  paints the strip next to the roads. The output is identical.

## [0.1.2] - 2026-12-10

### Added
- Lighthouses: OSM `man_made=lighthouse` becomes an invented tapering tower with a balcony and a glazed lantern
  (`height` tag or 15 m; white, or the colour tags), and the buildings touching it are 1 storey. **Existing maps:**
  delete `data/osm/buildings.json`, run `fetch_osm.py` again and rebuild.
- Minor lights (`seamark:type=light_minor` or `lighthouse=minor` / `light_minor`) without `height` are a small 5 m
  tower with a lantern, without a keeper's house.
- `VIEWPOINTS = dict(max_area_open=5000)`: size limit of the car parks outside built-up areas or near a viewpoint.
- `CANOPY = "dry"`: tree detection for summer Mediterranean orthophotos, where olives, cork oaks, pines and maquis
  look dark olive-brown and the default test (green and dark) finds almost none of them. It looks for dark blobs of any
  hue except blue and grey, at least ~3 m across. Off by default: maps without it build the same trees.

### Changed
- Car parks of 2500 to 5000 m² outside built-up areas or near a viewpoint are now lay-bys, so rebuilding an existing
  map can add flat areas (`max_area_open=0` keeps the old behaviour).
- The building style `"mediterranean"` is now `"tuscan"`, which is what it is (ochre render, green shutters). It
  looks the same. The old name and `"mediterraneo"` still work for one version, with a note in the log, and
  `tools/migrate_config.py` rewrites them.
- The release assets are still those of 0.1.0.

## [0.1.1] - 2026-12-10

### Fixed
- The sea was never detected with the IGN elevation model (`DEM_SOURCE = "ign"`): coastal maps had no water, and
  trees grew on the sea. `fetch_dem.py` now takes as sea the 0.0 area with a low shore that reaches the edge of the
  grid (the IGN also gives 0.0 outside Spain, where it stays land) and gives it a generated floor (`SEA_DEPTH`).
  **Coastal maps made with 0.1.0:** run `fetch_dem.py` again and rebuild with `tools\rebuild.ps1 <id> -From terrain`
  ([the sea](docs/data-sources.md#the-sea)).
- Docs: the time of the test map chain (about 2 minutes), and that installing it replaces
  `content\tracks\testbed`; pip's red notice in Windows PowerShell 5.1; the repeated HTTP 502 of the IGN WMS in
  `horizon.py`; `BUILDING_STYLE = "mediterranean"` is Tuscan, not the Spanish coast.
- `rebuild.ps1` skipped `vineyards.py` (with `VINEYARDS`) when started with `-From osm`, `dem`, `horizon`, `ortho`,
  `buildings` or `vines`, so a new map built with `-From osm` had no vineyards.
- `rebuild.ps1` stopped with an error with the repository downloaded as a zip, or with maps in a folder without git.
  Git is now optional: without it, the log says what is left out (versions, `BUILDS.txt`, `mapper.lock`).

### Changed
- New building style `"whitewashed"` (white render, blue or green shutters, many flat roofs) for the Spanish coast.
  The other styles do not change.
- The release assets are still those of 0.1.0.

## [0.1.0] - 2026-12-08

First public version.

### Added
- One folder per map (`maps/<id>/config.py`), a template (`maps/_template/`) and an invented 2 × 2 km test map
  (`maps/testbed/`) that builds in about two minutes without downloads.
- Maps of an area (`new_map.py --center --size`) or of a single road with a corridor (`--route`), with an optional
  horizon ring.
- Data providers in `tools/providers/`: OpenStreetMap through Overpass (configurable servers); elevation from IGN
  MDT05/MDT25 (Spain), TINITALY (Italy) and swissALTI3D (Switzerland); orthophoto from PNOA or any WMS, mixed by zone;
  buildings from OSM, the Spanish cadastre (DGC, Álava, Navarra) or a generic INSPIRE WFS.
- Road network from OSM: strokes, junctions, links, cuts, roundabouts, road-to-road transitions, and invented roads on
  real terrain (`SYNTH_ROADS`).
- Track build: road profiles fitted to the terrain, junctions with fillets and verges, kink validation, road surface
  with superelevation, cracks and patches, markings, guardrails and edge posts, bridges, tunnels, cut slopes and
  retaining walls, lakes, rivers and lay-bys. One KN5 per sector and `install()` into Assetto Corsa.
- Trees from sprites (CC0 pack), vineyards detected in the orthophoto, villages with house styles, fences and gates.
- Road signs in the Spanish, Italian and Swiss styles: direction, pass and region signs (catalogue of regions in
  `signs/regions/`, coats of arms added as files), border crossings. Letters in Liberation Sans Bold.
- Layouts with start points, an AI line fitted to the asphalt, CSP traffic and street lights.
- Data credits built from the sources of each map (`DATA_CREDITS`), in the Content Manager description and on the
  reference map; `UI_LANG` for the generated sentences (`en`, `es`).
- Review tools that need no game: network and reference maps, junction, structure and sign views, Blender previews.
- `tools/rebuild.ps1`: one-command rebuild with a log, resumable; `BUILDS.txt` registry of the mapper version of each
  build; maps in a workspace of their own (`settings.json` `"workspace"`) with `mapper.lock`.
- `tools/fetch_assets.py`: CC0 textures (ambientCG), the tree sprite pack and optional source models, checked by
  SHA-256.
- Documentation in `docs/`, `AGENTS.md` for AI coding agents, `llms.txt` and the generated `docs/llms-full.txt`.
- Continuous integration: compile, test map network and profiles, documentation up to date.
- `rebuild.ps1 -From osm`: the whole chain of a new map, from the downloads to the reference map.
- `new_map.py` uses EPSG:25830 in Spain (the only zone of the IGN elevation service) and puts the window on whole km;
  `build_track.py` stops if `LAYOUTS` is empty; `fetch_osm.py` ends with an error if the boundaries are not downloaded;
  `reference_map.py` says to run `build_track.py` first when there are no profiles.

### Release assets
- `assettomapper-sprites.zip`: tree sprites, required (installed by `tools/fetch_assets.py`).
- `assettomapper-procedural.zip`: procedural tree models, optional (only to re-render sprites).

[Unreleased]: https://github.com/draulpozas/assettomapper/compare/v0.1.2...HEAD
[0.1.2]: https://github.com/draulpozas/assettomapper/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/draulpozas/assettomapper/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/draulpozas/assettomapper/releases/tag/v0.1.0
