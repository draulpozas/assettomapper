# Troubleshooting by symptom

Each entry gives the symptom or the exact log message, its usual cause, and what to change. Most fixes are one line
in `maps/<id>/config.py` followed by re-running the steps in
[new-map.md → What to re-run](new-map.md#what-to-re-run-after-a-change).

**After every build**, whatever happened, check the lines in
[pipeline.md → Build log lines](pipeline.md#build-log-lines-to-read-every-time).

## The app

| Message / symptom | Cause | What to do |
|---|---|---|
| `Python environment not found` | the `.venv` was not created | [install.md](install.md), step 2 |
| `AssettoMapper.exe has to stay in the AssettoMapper folder` | the `.exe` was moved or copied elsewhere | put it back in the root of the repository; use a shortcut on the desktop |
| My maps are not in the list | another workspace: the maps are looked for in `maps\` of the folder in `"workspace"` (`settings.json`), or of the repository | see [install.md](install.md#optional-maps-in-another-folder) |
| An option is grey: "edit it in config.py" | its value is code or has a comment inside | edit it by hand, or leave it as a plain value |
| Nothing can be saved | the map is being built | wait for the build to end, or press **Stop** |
| The build stops: `There are branches with changes to this map …` | the maps are in a git repository and another branch has newer changes to this map | merge them, or run `tools\rebuild.ps1 <id> -Force` from a terminal |

## Setup and running scripts

| Message / symptom | Cause | What to do |
|---|---|---|
| `no active map: use --map <id> or write the id in maps/active.txt` | no map selected | add `--map <id>`, or run `new_map.py … --activate` |
| `…config.py does not exist (create the map with tools/new_map.py)` | wrong id, or the map is in another workspace | check `maps/`; with a workspace (`ASSETTOMAPPER_WORKSPACE` or `"workspace"` in `settings.json`), the maps are in `<workspace>\maps\` |
| `missing …network.json: run tools/network.py --map <id>` | a step that needs the network ran before `network.py` | run `network.py` |
| pip: `No matching distribution found for contourpy==…` (or another library) when `.venv` is created | `.venv` has another version of Python (`.venv\Scripts\python.exe -V` says which one). The Python 3.13 of the PC may be installed inside the environment of another project, whose version it copies | run `AssettoMapper-Setup.exe` again (after 0.4.0 it checks the version and repairs it). By hand: install Python 3.13 (64-bit) in its usual folder, delete `.venv` and repeat [install.md](install.md), step 2 |
| The setup says that Python 3.13 is inside the environment of another project | the only Python 3.13 of the PC was installed in the `.venv` of that project | nothing, while that folder stays where it is. To stop depending on it, uninstall that Python 3.13 (that project will need one again), install it in its usual folder and run the setup again |
| `ModuleNotFoundError: No module named 'numpy'` (or another module) | run with the system Python | always use `.venv\Scripts\python.exe` |
| `KeyError: 'files'` in `fetch_assets.py`, or `StopIteration` in `terrain_tex.py` at `*_Color.jpg` | the shared assets are not installed, or `assets\sprites` was unzipped by hand and has the zip's own `.pack.json` (fixed in 0.3.1) | `.venv\Scripts\python.exe tools\fetch_assets.py`; `rebuild.ps1` now says it before the build starts |
| A `.ps1` script "cannot be loaded because running scripts is disabled" | PowerShell execution policy | run it as `powershell -ExecutionPolicy Bypass -File <script>` |
| `note: config option TALUD is now SLOPES …`, `note: BUILDING_STYLE "castilian" …` | option names from an older version | `tools\migrate_config.py --map <id>` |
| The PC stops responding during a build | the build uses every core at normal priority | run long steps with `tools\rebuild.ps1` (it runs them at BelowNormal priority), or lower the priority of `python.exe` in Task Manager |

## Downloads

| Message / symptom | Cause | What to do |
|---|---|---|
| `round 2/4, <server>: HTTP 504` / `502` / `429` / timeout / `empty answer` / `not JSON: …`, from `fetch_osm.py`; `not JSON: …` shows the start of the reply, e.g. «banned» (that server is then skipped) | the public Overpass servers are busy | it passes to the next server at once, and waits 5, 10, 15, 30, 60 s only when every server has failed; wait. If it ends with `could not download osm.json from Overpass`, run it again later or set other servers in `OVERPASS_URLS` |
| `retry: HTTP Error 502: Bad Gateway`, repeated, from `horizon.py`; it may end with `could not download https://www.ign.es/…` | the IGN orthophoto WMS fails for a while with the big pieces of the ring (the script already retries them in 4 parts) | run `horizon.py` again: the pieces already downloaded are kept, and the second run usually works. With `rebuild.ps1`, go on with `-From horizon` |
| A coastal map has no sea, and trees grow on the water | the elevation model was downloaded with AssettoMapper 0.1.0 (IGN) | download it again and rebuild: [the sea](data-sources.md#the-sea) |
| `boundaries.json NOT downloaded: …` (the script ends with an error) | the Overpass servers kept failing (502/504 can last minutes) for the boundaries, the last of the three downloads; or they answered with no boundary at all (without their area database) | `osm.json` and `buildings.json` are saved: run `fetch_osm.py` again until it ends without that message. If the window really has no boundary (open sea), write `{"elements": [], "national": true}` into `data/osm/boundaries.json` yourself: there will be no region signs, and the sign style uses `SIGN_STYLE_DEFAULT` |
| `sign style: no country boundary found, using the generic signs` | `SIGN_STYLE = "auto"` and `boundaries.json` has no region nor national boundary, or was downloaded before the window-centre query existed | set `SIGN_STYLE` to the country of the map; for an old download, delete `data/osm/boundaries.json` and run `fetch_osm.py` again |
| `region signs: some roads are in no region with a code and data/osm/boundaries.json is from before the national boundaries` | the map was downloaded with an older version, and its roads reach a country without regions in OSM (Portugal, Slovenia, San Marino...): no entry sign there, nor its own signs | delete `maps/<id>/data/osm/boundaries.json` and run `fetch_osm.py` again (in the app, the step **Map data**). The Vatican in an old download is not detected: the same, by hand |
| `fetch_osm.py` does nothing new after changing the window | a file that already exists is not downloaded again | delete `data/osm/*.json` and run it again |
| `WAY_INCLUDE` roads disappear after downloading OSM again | OSM way ids can change between downloads | find the new ids, or use `LINKS` / `ROUTE` with UTM points instead of ids |
| `CERTIFICATE_VERIFY_FAILED … self-signed certificate in certificate chain` in one download (e.g. the DEM from `servicios.idee.es`) but not in others | that server uses a root certificate (HARICA) that this Windows does not have yet. Since 0.3.1 the mapper also trusts the roots of `certifi`, which include it | update to 0.3.1 and `pip install -r requirements.txt`. Before that: open the URL in Edge or Chrome once, or run Windows Update |
| `CERTIFICATE_VERIFY_FAILED` in every download | an antivirus ("HTTPS scanning") or a company proxy re-signs the connections with its own root | turn off the HTTPS scanning for `python.exe`, or ask IT for the root as a `.pem` and set `$env:SSL_CERT_FILE = "C:\path\root.pem"` before starting the app or the script |
| `could not download the DEM` | service down | try again later |
| `DEM_SOURCE: unknown source …`, `ORTHO: unknown source …`, `CATASTRO_SOURCE: unknown source …` | a typo in the name, or a source that was added to a `country.json` that is not in this copy | the message lists the names there are; [data-sources.md](data-sources.md) |
| `HORIZON: the elevation source of this map (…) has no ring DEM` | only an elevation source with `horizon` has it: `"ign"`, in Spain, and `"rgealti"`, in France | `HORIZON = None`, or add `horizon` to the source ([countries/README.md](../countries/README.md#elevation)) |
| `WARNING: no photo on N km of <road> (UTM x, y)` | the photo is blank (white or black) at less than 100 m from that road: its source does not cover it, usually because it is across a border | if it says `set ORTHO = "auto"`, do that in **Advanced config** and generate the map «from ortho» ([how](data-sources.md#a-map-that-crosses-a-border)). If not, no source of `countries/` has it: another WMS in `ORTHO`, or a window without that stretch. The build goes on |
| `WARNING: no relief on N km of <road> (UTM x, y)` | the same with the elevation model: the road goes over cells without data, at exactly 0 m or taken for sea | the same with `DEM_SOURCE`, «from dem» |
| `WARNING: the border could not be downloaded` | Overpass did not answer, and `"auto"` needs `boundaries.json` | the map goes on with a rough border. Generate it again later «from osm» |
| `HORIZON: N % of the ring is in the area of …, that has no ring DEM` | `"auto"`, and a country without a coarse model (Italy, Switzerland) in too much of the ring | a smaller `km` in `HORIZON`, or `HORIZON = None` |
| `N blocks not downloaded: run fetch_ortho.py again` | some orthophoto blocks failed | run `fetch_ortho.py` again: it only downloads what is missing |
| Black, grey or wrong-coloured blocks in the orthophoto | the WMS returned an empty or error image for that block, or it does not serve the map's CRS (`crs` in the source) | delete those `data/pnoa/blk_*.jpg` and run again; check `ORTHO` with one block in a browser |
| `the cadastre does not respond (…)`; the Spanish Catastro returns HTTP 403 | the Catastro blocks clients for hours after many requests | wait (the per-cell cache resumes the download). Keep the area small with `CATASTRO_AREAS`, or stay with OSM buildings |
| `CATASTRO_SOURCE: no boundary '…' in data/osm/boundaries.json` | the boundary name in a `(source, "name")` pair is wrong | use the exact OSM name, as listed by `tools\border_map.py` |
| The Catastro returns no buildings in Álava, Bizkaia, Gipuzkoa or Navarra | these foral territories have their own cadastres | `CATASTRO_SOURCE = "araba"` or `"navarra"`; Bizkaia/Gipuzkoa have no built-in source |

## Road network (`network.py`)

| Message / symptom | Cause | What to do |
|---|---|---|
| A road you wanted is not in `out/network.png` | not in `INCLUDE`, or OSM has it without a `ref` | add its ref to `INCLUDE`, or its ways to `WAY_INCLUDE` |
| A red square (map end) where the road should join another | the link is a village street that is not included, or a gap in OSM | add the street's ways to `WAY_INCLUDE` (or a `LINKS` entry). Gaps under ~120 m are closed automatically (`join in town`) |
| The road goes straight through houses at a village | a dead-end street was joined to the real road | add `PRUNE_WAY_SPURS = True`; check the village links on the orthophoto |
| `SEGMENT: X does not pass near (x, y)` | a SEGMENT point is more than a few metres from that road | take the point from the road in `out/network.png`, or from OSM |
| `ROUTE: no path between (…) and (…)` | no drivable OSM path in that direction (one-way roads, a gap) | add a waypoint on the right road, or check the one-way tags in OSM |
| The route goes the wrong way round a junction or detours through a motorway interchange | a waypoint on an interchange snaps to the opposite carriageway | move the waypoint away from the interchange |
| `WARNING: X passes again where it already went` | the route overlaps itself (a loop that closes on itself) | `ROUTE = dict(…, pad_end=False, split_refs=True)` |
| The road is tens of metres away from the real one, or junctions are missing, in a map made before 0.2.1 | the same road came from `ROUTE` and from `INCLUDE`, `WAY_INCLUDE` or `LINKS`, and was loaded twice | run `network.py` again: the log says `route: N segments already in INCLUDE, counted once`. Then check the starts and whatever you placed by coordinates |
| The route bends or shifts by metres at junctions and is not where the real road is | each junction goes to the middle of the roads that meet there | `ROUTE = dict(…, exact=True)`, or **keep the exact line at junctions** in the Route tab. Then build from `network` and check the starts |
| `exact route: … except N places over 1 m from it` | small roundabouts, accesses of large ones, corners tighter than `MIN_RADIUS` and curves of `TRANSITIONS` still move the route | nothing, if the reason in the list is one of these ([details](config-reference.md#the-exact-line-of-a-route)). For a large roundabout crossed through its centre, `KEEP_ROUNDABOUTS = True` |
| `roundabout: X keeps a single access …: only one of its two ramps is in the network` | with `ROUNDABOUT_ISLANDS`, the road or the route uses one of the two one-way ramps of OSM and the other one is not in the network | nothing: that access is like without `ROUNDABOUT_ISLANDS`. The other ramp may be left out by `WAY_EXCLUDE` or `SEGMENT`, or the route may go only one way |
| `roundabout: no island at the access of X …`, `… keeps a single access …: no room for its ramps`, `…: its ramps would have a step of N m` | the road does not end at the ring there, its ramps do not reach it one on each side, or the road bends too sharply where they start | nothing: that access is like without `ROUNDABOUT_ISLANDS` |
| `route: detour of N m left out` | with `exact`, a waypoint beside the route made it go and come back | nothing, or put the waypoint on the road |
| `transition A -> B (UTM …): …stub…` where a stub is not wanted (or the opposite) | the automatic A→B rule chose a stub or a merge | `TRANSITIONS = [dict(at=(x, y), mode="merge"\|"stub"\|"none")]` |
| A road changes name after merging two refs, and its markings or AI loop break | a merged stroke takes the name of its longest ref | use the new name in `MARKINGS`, `LOOP`, `LAYOUTS`; use `CENTER_RANGES`/`EDGE_RANGES` for the old part's lines |

## Crops (`trees.py`)

| Message / symptom | Cause | What to do |
|---|---|---|
| An orchard has the wrong trees | OSM says `landuse=orchard` without the tree, and the mapper chose the commonest named orchard of the map, or the biome's | `CROPS = dict(unknown="almendro")` for all of them, or a `CROP_ZONES` parcel for one |
| An orchard of the photo has no trees | it is not in OSM, or the photo shows nothing there (young or grubbed-up trees) | draw it in `CROP_ZONES` |
| `CROPS` / `CROP_ZONES` stops with an unknown crop or key | typo | the names are in [crops](config-reference.md#crops) |
| An orchard mapped as a relation is missing in an old download | `fetch_osm.py` did not ask for those relations, or (before 0.2.1) got them without their outline | delete `data/osm/osm.json` and run it again |
| Vines turned green after updating the mapper | the map has `SEASON = "summer"`: the vines now follow it | nothing; `"autumn"` keeps the red ones |

## Build (`build_track.py`)

| Message / symptom | Cause | What to do |
|---|---|---|
| `kink of X m in the carriageway (> 0.25 m): step or bump`, with the list `kink X m on REF at S m (UTM …)  <-- ERROR  joins OTHER`; **This network will not build** in the app; `FAILED in profiles` | a step or bump in the final road surface, usually at a junction or a structure. Common causes: a link that joins a road at another height than it can climb to (a short link between two levels of a hillside), or a bridge that OpenStreetMap does not tag, so two levels are joined | in the app, press **Show on map** in the notice and click the red marker: it shows the warnings around it and names the other road there, if any (not necessarily the cause). Usual fixes: leave the link out or join it elsewhere (`INCLUDE`, `WAY_EXCLUDE`, `LINKS`), add the missing bridge (`STRUCTURES`), a wrong grade separation (`GRADE_SEP_REMOVE`), a road width that is too large at a junction (`WIDTH_OVERRIDES`), or a false structure (`STRUCTURES` with `kind="none"`). After a change of the roads, run **Network** again (`rebuild.ps1 <id> -From network`): `-From profiles` checks the network as it is |
| no power lines; `WARNING: no power lines: no data/osm/power.json` | the lines were not downloaded (Overpass failed, or the map is older), or OpenStreetMap has none there | `fetch_osm.py --extras`, then `rebuild.ps1 <id> -From trees`. `power lines: none to draw` means OSM has no line near a road inside the map |
| no fences from OpenStreetMap; `no data/osm/barriers.json: only the fill and the FENCES` | the lines were not downloaded (Overpass failed, or the map is older) | `fetch_osm.py --extras`, then `rebuild.ps1 <id> -From trees` |
| a wall or a fence where there is none, or one that is in the way | the fill is invented, and OpenStreetMap can be old | `BARRIERS_REMOVE` (one piece or a stretch of road), or `BARRIERS = dict(fill=False)` |
| `spans below the clearance N` in the `power lines:` line | the terrain rises too much between two supports, even with them raised 30 % | usually harmless (the cables pass close to a hill); check the place in the game |
| `grade separation: A over B (…)` where the roads really meet at the same level | two roads overlap in plan away from their junction (wide roads, a Y fork) | `GRADE_SEP_REMOVE = [(x, y)]` |
| `overlap at grade without a structure in OSM: A / B (UTM …)` | two roads overlap without a junction and without a bridge in OSM | usually harmless; if a road should pass over, add the bridge with `STRUCTURES` |
| `grade line X: does not reach both of its ends …`, `long join: X into Y …` | the road is too steep between two fixed points, so the profile was relaxed | check that place in the game; usually acceptable |
| `WARNING: grade line of N km: the fast solver failed …` | the solver of the grade line did not converge and the slow one was used (up to half an hour for a road of 60 km) | if it does not add `did not converge either`, the result is right; please report it with the map's `config.py` |
| `   REF junction N: … <-- check` in the junction report | a step above 5 mm or a kink above 6 cm at that junction | `tools\junction_views.py --check`, then look at `out/junctions_3d/<n>.png` |
| `validation: road points with terrain above: N` with N > a few | terrain covers the road (deep cuts, hairpins) | report it with the UTM points; check `out/junctions_check.txt` |
| `vertex data: FAILING …` / `invalid vertices: the KN5 is not written` | NaN or broken geometry, usually from a degenerate road piece (very short stroke, overlapping roads) | find the road in the message; remove or fix it in the network (`WAY_EXCLUDE`, `SEGMENT`) |
| `meshes outside the track's terrain …: the KN5 is not written` (e.g. `WALL_perimeter`) | something was placed outside the window: a wrong UTM point in the config, or a `WINDOW` whose `x0`, `y0`, `w` or `h` is not in whole km (`new_map.py` makes them whole; a hand-edited or old window may not) | make the four values multiples of 1000 (m) and download again if the window changed; otherwise check the coordinates of `STRUCTURES`, `WALLS`, `VIEWPOINTS`, `FENCES`, `GATES` |
| `LAYOUTS in the config is empty: …` (the build does not start; `Cannot build: …` in `rebuild.ps1` and the app) | no start point defined | add at least one entry to `LAYOUTS` and set `DEFAULT_LAYOUT` ([new-map.md](new-map.md#5-start-points)) |
| `AI line with points without carriageway below: AC would close on loading it` (and `AI point i without asphalt: …`) | the AI loop crosses a gap or a tight junction corner | change `LOOP` (other entry or exit points), or set `AI_LINE = False` |
| `AI line with N points: AC does not load more than ~32k` | the AI loop is too long | shorten `LOOP` (< ~120 km) |
| `locked files (Content Manager or AC open?), close them and repeat the installation` | CM or AC has the track open | close them and press **Update starts in AC** in the Spawns & Layouts tab, or run `rebuild.ps1 <id> -From layouts`: it installs the whole built track again |
| `… has no built track …: build the map first` (updating the starts) | `-From layouts` only works on a map that is already built | press **Generate…**, or run `rebuild.ps1 <id>` |
| `the roads are not the ones of the built track …: build the map again` (updating the starts) | `network.json` was made again after the last build | build with **full** (`rebuild.ps1 <id> -Full`) |
| `DEFAULT_LAYOUT = … is not one of the starts of LAYOUTS` | the default start was deleted or renamed by hand | choose the default start (**☆** in the Spawns & Layouts tab) |
| `AI_LINE is on but LOOP is empty` (the build does not start, nor does updating the starts; `Cannot build: …` in `rebuild.ps1` and the app). `AI_LINE` is on when the config does not set it | AI opponents need a loop | mark it under **AI loop** in the General tab, or turn them off (untick **AI opponents** there, or set `AI_LINE = False`) |
| `FAILED in build (code -1073741510 …)` in `rebuild.ps1` | the process was closed (the window was closed, Ctrl+C, log-off) | resume with `rebuild.ps1 <id> -From build` |
| `_ArrayMemoryError: Unable to allocate …` in `terrain_tex.py` | not enough free memory: the step uses about 1 GB per process. It starts only those that fit (`N processes (… GB of memory free)` in the log), but another program may take the memory later | close other programs and resume with `rebuild.ps1 <id> -From terrain` |
| `MemoryError`, or the build is killed on a very large window (> ~500 km²) | the building mask works on a grid of the whole window (the vineyard detection no longer does) | use a smaller window or corridor mode |
| `region signs: no panel in the catalogue (countries/<ISO>/entry.json or countries/<ISO>/regions/<code>.json) for …` | a border crossing whose country or region has no panel | add that file (see [regions-and-signs.md](regions-and-signs.md)) or ignore it |
| `region signs: no sign for lack of a coat of arms (put it in maps/<id>/signs/ or countries/<ISO>/regions/): …` | the panel's image is missing | put the image in one of those folders (only with a licence that allows it) |
| `region signs: signs/regions/… is still read, for now: move it to …` | a panel or image of your own in the former folder | move it where the line says; the old folder will stop being read |
| `region signs: signs/regions/… is no longer used (… wins): to keep yours, put it in maps/<id>/signs/` | you changed a file that AssettoMapper shipped there, or its name is now in `countries/` | to keep your version, put it in `maps/<id>/signs/`; otherwise delete it |
| `countries/<ISO>/country.json: signs.…: …` (in the app, a notice under the map; in a build, `Cannot build: …`) | a mistake in the signs of a country: the line names the field and what it must be | correct it ([countries/README.md](../countries/README.md)); no map can be built until then |
| `SIGN_STYLE = … : not a country with signs (known: …)`, or the same with `SIGN_STYLE_DEFAULT` | that code has no `countries/<ISO>/country.json` | use one of the listed ones |
| `…json: not valid JSON (…)` or `…json: not valid: it must be a JSON object {...}` | a panel file of `countries/`, `maps/<id>/signs/` or `signs/regions/` is broken | fix the file named, or delete it if it is one of your own |
| `WARNING: atlas of 4096 x H: too many species/variants/tones` (trees) | too many species × variants for one atlas | fewer species, or `TREE_VARIATION = dict(tints=2, max_variants=3)` |
| `HORIZON in the config but no orthophoto of the ring: run tools/horizon.py` | `HORIZON` set, but `horizon.py` has not been run | run `tools\horizon.py`, then `terrain_tex.py` |
| `N orthophoto blocks of the corridor are missing` | the roads, `CORRIDOR` or `HORIZON` changed, and the photo was only downloaded around the old ones | `rebuild.ps1 <id> -From horizon` |

## In the game

| Symptom | Cause | What to do |
|---|---|---|
| The track does not appear in Content Manager, or its folder in `content\tracks\<TRACK_ID>\` has only the KN5 files and `extension\` | the track was installed without layouts: `LAYOUTS` was empty in an older version, which installed no `models.ini`, `data\` or `ui\`; or the install was cut short; or `ac_root` points to another AC folder | check the folder as described in [pipeline.md](pipeline.md#after---install-check-the-installed-folder); define a layout and build again; check `ac_root` in `settings.json` |
| AC closes while loading the track | many possible causes | read `Documents\Assetto Corsa\logs\log.txt` and `custom_shaders_patch.log`; after a crash, `crash_*.report` is a zip with both. See [ac-csp-notes.md](ac-csp-notes.md) |
| `CANNOT HAVE 0 CARS` | CM launched a layout without spawns (no default layout at the root) | choose the default start (**☆** in the Spawns & Layouts tab, `DEFAULT_LAYOUT`) and press **Update starts in AC**, or run `rebuild.ps1 <id> -From layouts` |
| Crash in `AISpline::calculateNormals` | an AI line point without asphalt 0.6 m to its sides | should not happen (the build checks it); press **Update starts in AC** in the Spawns & Layouts tab (`rebuild.ps1 <id> -From layouts`) with the current code, or set `AI_LINE = False` first |
| The loading screen shows an old screenshot | CSP uses the player's own screenshots of that track when the track has no backgrounds | add a cover photo (General tab, or `maps/<id>/covers/cover.jpg`, or `covers/<layout>.jpg` per start) and press Update starts in AC |
| The road is too wide or too narrow on a stretch | the width measured on the orthophoto is wrong (shoulders, tracks or shadows) | `WIDTH_OVERRIDES` for that stretch, or `WIDTH_CLAMP = (0.75, 1.15)` for the whole map |
| The road is too bumpy, or too smooth, on a stretch | its bumpiness level comes from its class and width, not from the real road | set the level in the **Widths and bumps** tab (`SURFACE_OVERRIDES`) and rebuild from `build` |
| Lines on a road that has none (or the opposite) | edge lines are always drawn; the centre line only where the road is ≥ `CENTER_MIN_WIDTH` (6 m) wide or OSM has `lane_markings=yes` | set `MARKINGS[road] = (edges, centre)` from the orthophoto |
| Hills almost bare of trees, though the photo shows olive groves, cork oaks or scrub | a summer photo where the trees look brown, not green: the default tree test needs green | `CANOPY = "dry"` in the config, re-run `trees.py` and look at `out/trees_map.png` |
| Trees on the road or in a lake | the road or water was added after `trees.py` ran | re-run `trees.py` (and `terrain_tex.py`) after network changes, then build |
| Trees look too bright, the wrong colour, or semi-transparent in the distance | the species tint, or `TREE_ALPHA = "soft"` | adjust the tint in `TREE_SPECIES` (with a biome, an entry there replaces the biome's species of that name); leave `TREE_ALPHA` unset |
| A bridge or tunnel where there is none, or a missing one | OSM tags | `STRUCTURES` (`kind="none"`, force `kind=`, or add with `start=`/`end=`) |
| A wall where the hillside is gentle, or a missing wall | the DEM sees (or misses) a near-vertical cut | `WALLS = dict(remove=[(x, y)])` or `add=[dict(start=, end=, side=)]` |
| A sign or warning at the wrong place, or a sign missing | automatic placement from the road geometry | see [regions-and-signs.md](regions-and-signs.md); `tools\sign_views.py` shows each sign close up |
| Rain changes nothing: no drops, no puddles, no wet asphalt | the free version of CSP has no rain; it comes with the preview builds (Patreon). The CSP log confirms it: `Rain FX disabled: not available yet` | install a preview build of CSP. Building the map again does not help |
| With a CSP that has rain: no puddles, the grass shines when wet, or it rains inside a tunnel | the map was built before 0.5.0 | press **Update starts in AC** (`rebuild.ps1 <id> -From layouts`); for the tunnels, build the map again |
| The car falls through a wall or guardrail | a surface named `WALL` in `surfaces.ini` (only in a hand-edited track) | do not define `KEY=WALL` in surfaces.ini (see [ac-csp-notes.md](ac-csp-notes.md)) |
| A step in a wide river, or a strip of ground across it under a bridge | the map was built before 0.2.1: each outline of OSM was a flat sheet, and the bridges kept the water away | build the map again |
| `jump of X m in the water at UTM … <-- check` in the build log | a river touches a lake whose level is more than 3 m from the elevation model of the river there, and OSM has no dam between them | look at that point: usually a dam or weir that is missing in OSM, and then the jump is right |
| A wide river is only a narrow ribbon, or a reservoir is missing, and they go out of the map | the map was built before 0.4.0, which left out any outline with a point outside the terrain. Now it is cut there (the log says `N outlines cut at the edge of the terrain`) | build the map again from **build** (`rebuild.ps1 <id> -From build`) |
| `outlines rejected: … (leaves the terrain)` | nothing useful of that outline is inside the terrain (less than `min_lake` m², or only sea); or it is a relation in OSM (the big ones and those with islands), which is still left out whole if it goes out of the map | nothing to change in the config |
| A wide river or a lake ends in a straight line about 30 m before the end of the terrain | it is cut there, because the elevation model ends and there are no real heights beyond | nothing: it is about 1 km outside the window |
| A big lake or reservoir, or a stretch of a wide river, is missing: grass over the photo of the water | the map was built before 0.2.1, which did not read the ones that OSM stores as a relation (the big ones and those with islands); or the log says `WARNING: the lakes, reservoirs and wide rivers that OSM stores as a relation are left out` (no connection) | build the map again from **build** (`rebuild.ps1 <id> -From build`), with internet the first time: it downloads `data/osm/water_areas.json` |
| `outlines rejected: … (its outline does not close in OSM)` | pieces of that relation are missing or do not meet in OSM | fix it in OSM, delete `data/osm/water_areas.json` and build again |
| A reservoir does not reach its outline of the OSM map | OSM draws it full; the water is at the height of the elevation model, which is usually that of the photo, and the rest of the outline is dry ground | nothing: it is what the photo shows |
| Big objects disappear depending on where you look from | a mesh larger than ~800 m radius (bounding-sphere culling) | the build refuses such meshes; this only appears in hand-edited tracks |
| Steps or holes between asphalt and grass at junctions | junction geometry | `tools\junction_views.py --check` lists them by junction; report the junction number and UTM point |

## A bridge over a river looks like a mound of earth over the water

The log says `culvert` for a bridge that crosses a river (clearance about 0 m). The DEM has no channel under the bridge
(it is filled up to the deck), so the clearance measured on it is small and the bridge was taken for a culvert. Since this
version a bridge that crosses OSM water (a lake or wide-river outline, or a `waterway=river` / `canal` line) is built as a
bridge whatever the DEM says (`over water (DEM has no channel)` in its log line). If it still comes out as a culvert, the
river is not in `data/osm/osm.json` as one of those (a stream is left to the culvert rule): force it with
`STRUCTURES = [dict(at=(x, y), kind="bridge")]` (UTM of the log line). Rebuild the map to see the change.
