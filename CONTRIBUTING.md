# Contributing

Issues and pull requests are welcome: bugs, data sources for more regions, sign styles of more countries, fixes to
the docs. For a large change, open an issue first to agree on the approach.

By contributing, you agree that your contribution is licensed under the GPL-3.0-or-later, like the rest of the code
(see [LICENSE](LICENSE)). Assets and data files need a licence that allows redistribution, recorded in
[docs/licensing.md](docs/licensing.md); never add coats of arms, fonts or photos without a free licence.

## Rules

They apply to people and to AI agents. [AGENTS.md](AGENTS.md) explains the folders, the setup and how to work on a map. Read
[docs/pipeline.md](docs/pipeline.md) and [docs/ac-csp-notes.md](docs/ac-csp-notes.md) before changing how the track is built.

- Code, comments, logs and docs are in English. Sign texts follow the country of the sign.
- `tools/mapcfg.py` resolves the active map and every path: `M.OSM`, `M.PNOA`, `M.DEM_NPY`, `M.BUILD`, `M.OUT`,
  `M.COVERS`, `M.TRACK_BUILD`, `M.AC_TRACKS`… It loads the config as `M.C`. **No module writes paths by hand or
  holds data of a particular map.** Anything new that is specific to a map goes into its `config.py`. If it is
  optional, read it with a default: `getattr(M.C, "NAME", default)`, and add it to
  [docs/config-reference.md](docs/config-reference.md) and to `tools/gui/schema.py`.
- Positions in configs are UTM coordinates, never OSM node ids.
- Coordinates: local = m from the window's SW corner (x east, y north). KN5: X = x − W/2, Y = height,
  **Z = H/2 − y** (Z points south).
- Renaming an option or an output keeps the old name working for one version, with a note in the log
  (`mapcfg.RENAMED`), and teaches `tools/migrate_config.py` the new name.
- When a document in the list of `tools/build_llms_txt.py` changes (`docs/`, `README.md`, `AGENTS.md`, `countries/README.md`), regenerate
  `docs/llms-full.txt`: `.venv\Scripts\python.exe tools\build_llms_txt.py`. `--check` fails if it is out of date, or if an
  option read by the code is missing from the config reference.

## How to test a change

1. **Fast checks, no build.** These are what the CI runs:
   ```powershell
   .venv\Scripts\python.exe tools\synth_map.py --map testbed
   .venv\Scripts\python.exe tools\network.py --map testbed
   .venv\Scripts\python.exe tools\build_track.py --check --map testbed
   .venv\Scripts\python.exe tools\selftest_countries.py
   .venv\Scripts\python.exe tools\build_llms_txt.py --check
   ```
   Then the checks of what you changed, in the list below.
2. **The test map** (about two minutes; installs into AC, replacing `content\tracks\testbed`):
   `powershell -ExecutionPolicy Bypass -File maps\testbed\chain.ps1`. Drive it, and read the validation lines
   of the log ([docs/pipeline.md](docs/pipeline.md#build-log-lines-to-read-every-time)).
   To test a new element, draw an example of it in `maps/testbed/testbed.osm` ([docs/testbed.md](docs/testbed.md)).
3. **Before and after.** For a change that should not alter the result (a refactor, a rename), compare the outputs
   of the test map built with and without it: `network.json`, the log of `build_track.py --check` (profiles and
   junction report) and the previews. With Blender, `tools\kn5_preview.py --map testbed --tag before`, then
   `--tag after`, gives pictures to compare pixel by pixel. For a change that should alter the result, say in the
   pull request what changes and show it.
4. **Roads, junctions, terrain and signs**: make a small test map of your own, with invented roads on real terrain
   (`SYNTH_ROADS`, see [docs/config-reference.md](docs/config-reference.md)), and use the review tools on the build
   (`junction_views.py --check`, `struct_views.py`, `sign_views.py`).
5. **A real map**, if the change needs one: a small window (a few km) is enough, and says in the pull request which
   place and data sources you used.

## Which check for which change

- For changes to `tools/gui/` or the config writer, run `tools\gui\selftest.py`, `selftest_roads.py`, `selftest_veg.py`
  and `selftest_starts.py` (they work on copies), and try the page with real clicks. A new config option also needs a line
  in `tools/gui/schema.py`.
- For changes to `scene_osm.py`, `providers/osm_file.py` or `maps/testbed/testbed.osm`, or for a new Overpass query, run
  `tools\selftest_scene.py` (a copy of testbed with new roads, no build, about 30 seconds).
- For changes to `gradeline.py` or `design_profile`, run `tools\selftest_profiles.py` (invented roads, no map).
- For changes to `curves.py` or `network.smooth_strokes`, run `tools\selftest_curves.py` (invented roads, no map).
- For changes to `surface.py` (bumpiness levels) run `tools\selftest_surface.py` (invented roads, no build) and
  `tools\gui\selftest_surface.py` (the tab of the app, on a copy of testbed).
- For changes to the junctions of the route (`ROUTE["exact"]` in `network.py`) or to `signs.roads`, run `tools\selftest_route.py`
  (an invented map, no build, about 1.5 minutes).
- For changes to `ramps.py` or to the accesses of the large roundabouts, run `tools\selftest_islands.py` (an invented map, no build, about
  1 minute).
- For changes to `covered.py`, or to the galleries and tunnels of `structures.py`, run `tools\selftest_covered.py` (an invented map, no build,
  about a minute).
- For changes to `corridor.py`, or to `join_rivers` and `write_sectors` of `build_track.py`, run `tools\selftest_corridor.py` (an invented
  road, no build, a few seconds).
- For changes to `sources_union.py`, `coverage.py`, `providers/ortho_union.py` or `dem.union`, run `tools\selftest_union.py` (invented countries and
  services, no downloads, about 2 minutes; with a number, only that part).
- For changes to `building_regions.py` (names and regions of the building styles), run `tools\selftest_regions.py` (no map,
  a few seconds).
- For changes to `dirt.py`, run `tools\selftest_dirt.py` (invented terrain, no build, a few seconds).
- For changes to `viewpoints.py`, run `tools\selftest_viewpoints.py` (invented hairpins, no build, a few seconds).
- For changes to `field_crops.py`, run `tools\selftest_fields.py` (an invented field, no build, a few seconds).
- For changes to `cover.py` or the cover photo of the General tab, run `tools\selftest_cover.py` (invented images, a few seconds) and
  `tools\gui\selftest_cover.py` (the server, on a copy of testbed's config).
- For changes to `water.py`, run `tools\selftest_water.py` (an invented map, no build).
- For changes to `rocks.py`, `relief.py`, `stones.py` or the natural walls of `slopes.py`, run `tools\selftest_rocks.py` (an invented map, a few seconds), and look at the plan of a real map with
  `rocks.py --map <id> --out <folder>`, which does not write to the map.
- For changes to `riverside.py` or `water.shore`, run `tools\selftest_riverside.py` (an invented valley, under a minute; `--trees` also
  runs `trees.py`).
- For changes to `trunks.py` or the collision prisms of `tree_mesh.py`, run `tools\selftest_collision.py` (invented
  sprites and trees, no build); with `--map <id>` it checks the KN5 of a built map.
- For changes to `tree_grow.py` or `proc_trees.py`, run `tools\selftest_trees.py` (grows every form; also checks the
  rendered sprites if they are there). `proc_trees.py <species> --quick` draws small previews in seconds.
- For changes to `direction_signs.py`, `sign_junction.py` or the design `advance`, run `tools\selftest_signs.py` (invented roads,
  no build).
- For changes to `speed_cameras.py`, run `tools\selftest_speedcams.py` (an invented road, a few seconds).
- For changes to `sources` of `countries/`, `providers/`, `horizon.py` or `canopy.py`, run `tools\selftest_sources.py` (invented services, no
  downloads, a few seconds).
- For changes to `countries.py`, `countries/`, `sign_text.py`, `region_signs.py`, `signs.style_at`, `sign_art.py`, `sign_design.py`, `sign_shapes.py`, `sign_junction.py` or anything that depends on the country, run
  `tools\selftest_countries.py` (an invented map, no build, about a minute). For a change that must not alter any sign, save them
  before with `--snapshot <folder>` and check them after with `--compare <folder>` (piece by piece, exact).
- For changes to `stone_rails.py`, run `tools\selftest_stone_rails.py` (invented roads, a few seconds).
- For changes to `narrow_signs.py`, run `tools\selftest_narrow.py` (invented roads, a few seconds).

Also useful:

- **Check without a build whenever possible:**
  - `network.py`, which takes seconds and draws `out/network.png`;
  - `build_track.py --check`, which runs only the profiles and the junction report;
  - `tools\rebuild.ps1 <id> -DryRun`;
  - `direction_signs.py`, `region_signs.py` and `pass_signs.py`, run as scripts;
  - the review tools on an existing build: `junction_views.py --check`, `struct_views.py`, `sign_views.py`.
- **Compare before and after with data that already exists**, whenever possible: the `build/` folder of the map
  (`profiles.npz`, textures, the built KN5), the build logs and the data in `data/`. Do not build a map, or a part of it,
  again to get a "before" that is already there. Read that data, never write to it, and check that it comes from the same
  config and the version you want to compare with. Build only what is missing, and say why.
- The GUI server listens on port 8765. To try changes to `tools/gui/`, start your own on another port
  (`tools\gui.ps1 -Port 8770 -NoBrowser`) on copies of the maps, and do not stop the user's.

## Modules

| Module | What it does |
|---|---|
| `mapcfg.py` | Active map, paths, `C` = the map's config, transformers to the map's CRS, renamed options. |
| `new_map.py`, `migrate_config.py` | Create a map (area: `--center`/`--size`; corridor: `--route`). Rewrite old option names in a config. |
| `fetch_osm.py`, `fetch_dem.py`, `fetch_ortho.py`, `fetch_buildings.py` | Download the data of the window through `providers/` (osm, dem, ortho, buildings; `request.py` writes the addresses), from the sources of `countries/<ISO>/country.json`. The old names `fetch_mdt05.py`, `fetch_pnoa.py` and `fetch_catastro.py` are thin wrappers kept for one version. |
| `fetch_assets.py` | Shared assets from `assets.json` (CC0 textures, sprite pack, optional models), checked by SHA-256 and resumable. `--quick` only says what a build needs and is missing; `rebuild.ps1` runs it first. |
| `netsetup.py` | Adds the roots of `certifi` to Windows' for every `urllib` download (imported by `mapcfg`, `fetch_assets`, `canopy`); verification stays on. |
| `sources_union.py`, `providers/ortho_union.py`, `coverage.py` | `DEM_SOURCE`/`ORTHO = "auto"`: which source serves each place (the country, by the OSM boundaries); the photos joined, their holes and colour (the relief is `providers/dem.py` `union`). Warning of the roads next to a place without photo or relief. |
| `horizon.py`, `corridor.py` | Horizon ring (`HORIZON`). Corridor mode (`CORRIDOR`): resolution by distance to the roads, corridor wall, and the cut: with `HORIZON`, the terrain ends at `cut` m and the ring starts there. |
| `network.py` | OSM → strokes and junctions (`INCLUDE`, `WAY_INCLUDE`, `SEGMENT`, `ROUTE`, `LINKS`, cuts, clean-ups). Also the A→B transitions (stub or merged curve), the roundabout rings and the route that junctions do not move (`ROUTE["exact"]`). |
| `curves.py` | Centreline of each road from its OSM points: the curve with the least change of curvature within a tolerance of them (`network.smooth_strokes`). |
| `synth_roads.py`, `synth_map.py` | Invented roads on real terrain (`SYNTH_ROADS`, test maps). Data of the test maps: from an `.osm` (`testbed`) or invented in code (the other scenes). |
| `scene_osm.py`, `providers/osm_file.py` | Test map drawn in an `.osm` ([docs/testbed.md](docs/testbed.md)): relief and photo from its tags; and the answers to the Overpass queries. |
| `road_widths.py`, `widthmap.py` | Asphalt width measured on the orthophoto → `widths.json`; half-width per centreline point (`Stroke.hwv`). |
| `build_track.py` | Profiles, junctions (`zover`, fillets, verges), kink validation, terrain, meshes, validation, KN5 per sector, layouts, `install()`. `--check` stops after the profiles and the junction report; `--profiles` only looks for steps in the road (rebuild step, and the app after Network). |
| `gradeline.py` | The bounded least squares of each grade line (`build_track.design_profile`), with banded solves. |
| `structures.py`, `slopes.py`, `water.py`, `viewpoints.py` | Bridges and tunnels from OSM tags; cut faces and retaining walls; lakes, rivers and dams; lay-bys. All on by default, off with `= None`. |
| `covered.py` | Junctions inside galleries and tunnels: cuts the walls, walkways and roofs of each road where they enter the other one, and makes those of the corners. Used by `structures.meshes`. |
| `rocks.py` | Where the ground is bare rock (`build/rock.npz`, plan `out/rock.png`): slope of the raw DEM for the walls, the photo for rocky ground, OSM rock areas and cliffs (`ROCKS`). Also the procedural rock texture and where no natural wall may go (`KeepOut`). Used by `terrain_tex.py` (ground) and `slopes.py` (walls). |
| `relief.py`, `stones.py` | Reads the DEM for every script (smoothed) and makes the rugged hillsides away from the roads; loose rocks and outcrops with their collision (`ROCKS["relief"]`, `ROCKS["stones"]`). |
| `surface.py`, `decals.py`, `markings.py`, `road_props.py`, `roundabouts.py` | Road surface and superelevation; cracks and patches; line markings; guardrails and edge posts; big roundabouts. |
| `stone_rails.py` | Granite blocks instead of the metal guardrail (`STONE_GUARDRAILS`) on narrow, worn roads above a large drop: where, meshes, collision and texture. |
| `ramps.py` | Large roundabouts with the entry and the exit of each access apart and an island between them (`ROUNDABOUT_ISLANDS`): ramps, fills, kerb, paint, signs and the way of the AI and the traffic. |
| `signs.py`, `sign_art.py`, `direction_signs.py`, `pass_signs.py`, `region_signs.py`, `border_map.py` | Sign placement and clearance; the sign atlas (its keys, and what is written on each sign); direction signs; pass signs; region signs; border crossings and the region or country of any point or grid (`border_map.Areas`). |
| `sign_design.py`, `sign_shapes.py`, `sign_junction.py`, `sign_sheet.py` | Draws all the signs, which are data (`designs` and `shapes` of `countries/`, also the region signs), without knowing which sign or country it is: plates of a fixed size, and those that stretch to their text; their geometry and measures; where the arms and labels of an advance sign go; one picture with all the signs of a country, without a map. A new sign or country goes in `countries/`, not in code. |
| `countries.py` | The only module that knows where the folders of `countries/` are: `country.json` (fields `SIGNS`, `SOURCES` and `NEW_MAP`, checks, inheritance; `signs(country)`, `source(kind, value)`, `new_maps()`), codes, panels and images of the region signs; what is left in the former `signs/regions/`. |
| `locale_defaults.py` | What a new map takes from its place (`new_map` of `country.json`): the country detected or chosen, its sources and notes, and the CRS. Used by `new_map.py` and the app. |
| `speed_cameras.py` | Warning signs 1 km before the speed cameras and average-speed sections of OSM (`SPEED_CAMERAS`), outside towns, in the countries with their designs (Spain). |
| `narrow_signs.py` | P-17 warning (`NARROWING_SIGNS`) before each place where the width of the road drops by 30 cm or more, in the direction of travel. |
| `layouts.py`, `relayout.py` | AI line (fitted to the asphalt), starts, traffic.json, street lights. `relayout.py` (`rebuild.ps1 -From layouts`) regenerates only the layouts of a built map, from `build/profiles.npz`. |
| `osm_areas.py` | Rings of the areas of OSM: closed ways, and relations with their members joined (lakes, orchards). |
| `powerlines.py` | Overhead power lines of OSM (`POWER_LINES`): style of each support, placement, lattice towers, poles, cables, collision, and where no tree may stand. |
| `trees.py`, `biomes.py`, `tree_mesh.py`, `proc_trees.py`, `tree_grow.py`, `blender_sprites.py`, `blender_proc_trees.py`, `render_sprites.ps1` | Tree placement and atlas (`--preview`: species map only); vegetation biomes, zones and the species catalogue; tree meshes; procedural tree models (catalogue, textures and sprites; `tree_grow.py` grows the crowns by masses, in several forms, and the palms and the clumps of shrubs of the edge of a wood); sprite renders in Blender. |
| `riverside.py` | Riverside species by biome and their bands beside rivers, streams and lakes (`TREE_RIVERS`); `water.shore` gives the distance, kind and height of the water, and `trees.py` does the mixing. |
| `trunks.py` | The trunk of each tree sprite (from its JSON, or measured on the image) and the bushes without one, for the collision prisms of `tree_mesh.py`. |
| `villages.py`, `building_styles.py`, `building_regions.py`, `roadside.py`, `vineyards.py` | Houses and churches on OSM or cadastre footprints, with styles by region; fences and estate gates; vineyards detected in the photo. |
| `barriers.py`, `houses.py` | Fences and walls (`BARRIERS`, `FENCES`, `BARRIERS_REMOVE`): OSM lines, the fill next to houses, plan picture and what the build trims; the meshes are in `roadside.py`. Drawn houses and first facade along each road. |
| `dirt.py` | Bare earth as its own physics surface (`1DIRT_*`, `KEY=DIRT`): cuts the terrain meshes by the soil that `terrain_tex.py` found in the photo (`blk_<bx>_<by>_s.png`); crops stay grass. |
| `crops.py` | Crop catalogue and OSM tags (`CROPS`, `CROP_ZONES`); finds the crowns and the grid of each orchard in the photo. `trees.py` plants them. |
| `cover.py` | Cover photo of the map (`covers/cover.jpg`, uploaded in General): validates it (format, size, aspect), crops to 16:9; `find`/`fit` give each layout its cover. |
| `terrain_tex.py`, `dds.py`, `kn5.py`, `meshutil.py` | Terrain textures, DDS, KN5 reader/writer, mesh utilities. |
| `reference_map.py`, `candidates_map.py` | Maps for the user: reference map after a build, candidate roads before choosing. |
| `junction_views.py`, `struct_views.py`, `sign_views.py`, `kn5_preview.py`, `blender_preview.py` | Review the built KN5 without AC: junction checks, structures, signs, Blender previews. |
| `rebuild.ps1`, `build_registry.py` | One-command rebuild with a log, resumable. The registry of builds in `BUILDS.txt`. |
| `gui.ps1`, `gui/`, `launcher/` | Local web GUI: `server.py` (HTTP, jobs), `configio.py` (rewrites only the changed plain assignments), `schema.py` (options of the form), `candidates.py`, `loop.py`, `shape.py`, `progress.py` and the `*_view.py` files (what is drawn on the map), `static/` (the page). `gui/selftest*.py` check it on copies of configs. `launcher/` is the source of `AssettoMapper.exe` and `AssettoMapper-Setup.exe`. |
| `netinputs.py` | Fingerprints of the config: the road options (in `network.json`), and the starts' options and the rest (in `build/inputs.json`), to know what is out of date. |
| `build_llms_txt.py` | Generates `docs/llms-full.txt` and checks that the config reference covers every option. |

## Pull requests

- One topic per pull request, with a short description of what changes and how you tested it.
- The CI must pass.
- Update `CHANGELOG.md` under `[Unreleased]`.
