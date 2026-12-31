# The app (local web GUI)

The normal way to use AssettoMapper: a small web app to create a map, choose its roads and options, build it and install it,
without editing `config.py` by hand. This page describes every part of it; for a first map, follow
[new-map.md](new-map.md#in-the-app). It is a Python server on your PC (standard library plus the packages of the mapper) and
a Leaflet map in the browser. The browser loads the map tiles and the Leaflet library from the internet, and the download
steps ask the data services for the area of the map; nothing else leaves the PC.

Double-click **`AssettoMapper.exe`** in the root of the repository: a console window shows the address and the browser
opens; closing that window stops it. It only runs `tools\gui.ps1`, which you can also run yourself:

```powershell
powershell -ExecutionPolicy Bypass -File tools\gui.ps1
```

The `.exe` is built from `tools\launcher\AssettoMapper.cs` with `tools\launcher\build.ps1`. It is not signed, so Windows
may ask before running a downloaded copy (**More info** → **Run anyway**).

It opens `http://127.0.0.1:8765/` (`-Port` and `-NoBrowser` change that). It uses the same workspace as every other
script ([install.md](install.md#optional-maps-in-another-folder)). `config.py` stays the only source of truth: the GUI
reads it and writes it back, so you can mix GUI edits and hand edits.

## The window

- **Header**: the list of maps always shows the open one (choosing another opens it), **New map** closes it to draw a new
  one, and **Save** saves the form and the route. Unsaved changes are named next to it (`● not saved: route, config`), and
  leaving the map asks whether to save or discard them.
- **Step bar**: what a map needs, in order: Window or Points, Map data (`fetch_osm.py`), Elevation (`fetch_dem.py`), Roads
  (area maps), Network (`network.py`), Photo (`fetch_ortho.py`), Start, Build. Green = done, orange = next (with a line that
  says what to do), yellow ↻ = done but out of date, grey = it needs an earlier step. Only the next step can be run; a
  finished step is clickable when it just opens something (the window, a tab), never to run a command again. While a
  command runs, the steps, the other command buttons, the list of maps and **New map** are disabled (**Stop** to
  abandon it), and the tab title says what runs (`⏳ photo`) and then how it ended (`✓ photo done`, `✗ … failed`).
  While a map is being built, also from a terminal, nothing of it can be saved: `rebuild.ps1` reads `config.py` again at
  each step.
- **Left**: one view at a time, chosen with the buttons above it. **Map** is where you create and edit; under the map are
  warnings, the last message and, after a command, its output (**Hide** / **Show**). **Build** is the build picture with
  the log under it; **Generate…** switches to it. The other buttons are pictures and reports (`network`,
  `trees_preview`…).
- **On the map**: the box at the top right switches the shaded relief and the real shape, with the legend of its colours.
- **Right**: the tabs **General** (the basic settings, see below), **Route** (maps with `ROUTE`), **Roads**, **Spawns & Layouts**, **Vegetation**, **Fences and walls**, **Widths and bumps**, **Signs**,
  **Previews**, **Rebuild** and **Advanced config** (the rest of the options of `config.py` as a form; a dot on the tab =
  unsaved changes).
  Opening a tab with map tools brings the map back. A map tool that is still active is named under the map, with
  **Stop tool**.

## New map

The drawing buttons are there while no map is open (press **New map** to close the open one).

1. On the map, press **Rectangle** and drag, or press **A → B** and click the points of a road (at least two).
   - Rectangle: the window snaps to whole km in the UTM zone of the place (EPSG:25830 for all of Spain, as
     `new_map.py` does). The orange polygon is the real window; the text under the map, next to the id, gives its size.
   - A → B: corridor map (`CORRIDOR`); the window is the box around the points plus the margin, and the points are
     written as `ROUTE = dict(points=[(x, y), …])` (UTM, to the metre). `network.py` follows OSM roads through them,
     so click on the road; a point is snapped to the nearest road node. Add more points where the road makes a big
     bend or where there are two possible ways.
2. Check **Country** under the map. It shows the one detected at the centre of the window (**Unknown country** outside
   all of them), and the text next to it says which sources it brings. If the window crosses a border, it names those
   of each country, and each one is used on its side (`"auto"`, see [data-sources.md](data-sources.md#a-map-that-crosses-a-border)) whatever the country of the list.
   Near a border the country can be wrong: choose another, and the signs, `COUNTRY`, projection and window are worked out again. A new drawing detects it again. See
   [adapt the template to the region](new-map.md#adapt-the-template-to-the-region).
3. Type an id (lower case, digits, `_`) and a name, and press **Create map**. It runs `new_map.py` and, for a
   rectangle, writes the exact window you drew.

### Switching an option on

Options that are `None` when off (`CORRIDOR`, `HORIZON`, `TREES_FAR`, `TREE_VARIATION`, `TREE_SHADOW`, `VINEYARDS` in
Manual…) are a selector Off / On. Switching to On fills every field with the value the mapper really uses (see
[config-reference.md](config-reference.md)), and Save writes the **complete** `dict(...)`, so the config is valid without
typing anything; change what you want. Fields with no default (`VINEYARDS` `max_z`, `south_of`; `CORRIDOR` `wall`) stay empty
and are not written. Switching off and on again without saving keeps what you typed. An option that is already on (for
example `SLOPES = dict()`) is left as it is: an empty field means the default and is not written.

## Route points of an open map (A → B)

With a corridor map open (or any map that has `ROUTE`), the tab **Route** edits the points of `ROUTE`: numbered
markers joined by a dashed line.

- **Add point**: click on the map to add at the end, or click on the line to insert between two points.
- Drag a marker to move it. Click a marker to select it, then **Delete point** (without a selection: the last one);
  **Delete all** empties the route (`ROUTE = None`).
- **Save route** rewrites `ROUTE = dict(points=[...])` and keeps its other keys (`prefer`, `pad_end`, `pad_start`,
  `split_refs`, `main_roads`, `exact`). If `ROUTE` is code or has comments inside, it is read-only here, like any other option.
- A red marker is outside `WINDOW`: the road beyond it would be cut. A dashed red box on the map shows how the window
  would grow, and saving offers **Enlarge and save** (window and route in one step) or **Save without enlarging**.
  **Fit window to the route** also makes it smaller. When the window changes, the downloads of the old one do not fit (the
  orthophoto blocks are numbered from its corner), so `data/` is moved to `_old/data_<date>` (nothing is deleted) and what still fits
  is taken back: the photo blocks and building footprints of the area both windows cover and, when the new window is
  inside the old one, also the map data and the elevation. For that, the south-west corner of the new window moves
  outwards to whole km from the old one. Then follow the step bar again for what is missing.
- **View route (network.py)** runs `network.py` and draws the resulting strokes (blue, with ref and km) over the map.
  Save the route first. `network.py` keeps no cache: it rebuilds `network.json` and `out/network.png` from `osm.json` each
  time and overwrites hand edits of `network.json`. Steps after it (widths, terrain, build) are not redone: use
  `rebuild.ps1 -Full`. When `network.json` is older than `config.py` the status line says so.

**follow the main road** (`ROUTE["main_roads"]`, on in maps made with the GUI): by default a town or service street that runs
beside the road can win over it, because streets are preferred so the route goes through towns. Tick it, **Save route** and
run **View route** again.

**keep the exact line at junctions** (`ROUTE["exact"]`): the route stays on its OpenStreetMap line where other roads join it, and they
come to it ([what it does](config-reference.md#the-exact-line-of-a-route)). It is ticked in new corridor maps and in a route drawn in a map that had
none. A route that is already saved keeps its value: tick the box, **Save route**, and build from **network** to change it.

## Spawns & Layouts (LAYOUTS)

The tab **Spawns & Layouts** lists the starts of the open map (★ = `DEFAULT_LAYOUT`; green dot = start, red = finish on the
map). The build stops without at least one.

- **Automatic**: in a corridor map, when `network.py` finishes from **View route** and `LAYOUTS` is empty, the GUI adds
  `a_to_b`: a timed stretch from the first to the last point of `ROUTE`.
- **Add start**: choose the start (a route point, or press **Pick** and click on the map: the button turns bold and the line says «click the START on the map»; also works in a map without `ROUTE`) and the finish («none» = free start; a route
  point or a click = timed stretch), type a name and press **Add start**. Needs `network.json` (run **View route** or
  `network.py`): the start is moved to the nearest road point, `road` is the ref of that road (`ruta` if none),
  `toward` is ~60 m ahead (towards the finish or the end of the route) and `finish` is the nearest road point. The first start
  also becomes `DEFAULT_LAYOUT`. The message says if a point was more than 100 m from the road.
- **☆** makes a start the default one (`DEFAULT_LAYOUT`), also when `LAYOUTS` is code.
- **×** deletes a start (and moves `DEFAULT_LAYOUT` to another one).
- **Update starts in AC** puts the starts, the AI loop and the traffic as they are now in the track that is already built
  and installs it, without building the map again (`rebuild.ps1 <id> -From layouts`, about 2 minutes). Adding, moving,
  reversing, renaming or deleting a start and choosing the default one need nothing else. It ignores the options under
  the map (**from**, **full**, **don't install**) and leaves them as they are. It turns orange when only the starts changed
  after the last build. If something else changed too, the confirmation says that it is not included.
- If `LAYOUTS` is code or has comments inside it is read-only here. The log warns before `--check` and `-DryRun` when
  `LAYOUTS` is empty. Fine details (`desc`, `finish_toward`, `via`) are edited in the `LAYOUTS` field of the form.

## Choosing the roads

The tab **Roads** works on any open map. It needs `data/osm/osm.json` (if it is missing the tab says so and offers
**Download OSM**).

- **Show candidates** draws the paved OSM roads of the window, as `candidates_map.py` does but on the map: orange dashed =
  numbered road not in the config (tooltip: ref, km, class), green = street without a ref (village streets, half or more inside
  `landuse=residential`, are left out), blue = in the config, grey = already in `network.json`, red dotted = excluded segment (an OSM
  *way*).
- **Click a candidate** for a popup:
  - numbered road: **Add** (`INCLUDE[ref] = name`; the name box lets you join two refs into one road) or **Remove**; on a road in the
    config, **Exclude this segment** (`WAY_EXCLUDE`) and, on an excluded one, **Include segment … again**;
  - street without a ref: **Add these segments** (`WAY_INCLUDE[name]`, the ids of the whole connected stretch) or **Remove**.
    A link by points (below) survives a new OSM download; segment ids may change;
  - in a map with `ROUTE`: **Add as ROUTE waypoint** puts the clicked point in the route (between the two points it is closest to,
    or at an end). The route then takes the shortest path through the points, so nothing is written for the road itself:
    press **Save route** and **View route**. In a corridor map «Add … to INCLUDE» adds the whole road in addition to the route.
- **Delete in area** and **Restore in area** (under *show candidates*, which they turn on) do the same as **Exclude this
  segment** and **Include segment … again** for many segments at once. Drag a rectangle on the map:
  - every segment that **touches** it is selected **whole**, also the part outside, and painted light blue. **Delete in area**
    takes the segments of the config (`INCLUDE` or `WAY_INCLUDE`) that are not excluded; **Restore in area** takes the
    excluded ones;
  - nothing is written yet: a click on a segment keeps it out of the selection or adds it, another rectangle adds more, and
    the bar under the map shows how many segments and km are selected;
  - **Delete** / **Restore** in that bar writes them in one change. **Cancel**, **Escape** or unticking *show candidates*
    leaves the config as it was.

  Both buttons only change `WAY_EXCLUDE`, also for the streets of `WAY_INCLUDE`, so **Restore in area** brings everything
  back, and there is no «add in area». `LINKS` and `ROUTE` are not modified, but `network.py` does not take them through an
  excluded segment: the bar says so and names the links (and the route) that have a point within 30 m of a selected segment.
  Check the result with **View route**. A road that only comes from `ROUTE` is changed in the **Route** tab.
- If `INCLUDE`, `WAY_INCLUDE`, `WAY_EXCLUDE` or `LINKS` is code or has comments inside (the real configs often do), the popup
  says «edit it by hand» and writes nothing (for `WAY_EXCLUDE`, the two area buttons are greyed out). Maps created by the GUI start from plain `{}`, so there it writes.
- Every change rewrites only that assignment (`config.py.bak` keeps the previous file) and reloads the map: unsaved form or route
  changes are lost (it asks). `network.json` is not redone: press **View route** / **network.py**.

### Links (`LINKS`)

**New link**, click the points along the road in order (at least two), a name, and **Save link** (tick *ends at a road end* for
`pad=True`). `network.py` finds the OSM path through the points. Existing links are purple dashed lines with their name in the
list; **×** deletes one. To change one, delete it and draw it again (or edit `LINKS` in the form).

### Direction of a start

Each start (`LAYOUTS`) has a green arrow on the map: it points the way the car faces (`toward`). **⇄** next to a start reverses
it: a free start looks the other way along the road; a timed stretch swaps start and finish. A start with `via` or
`finish_toward` has to be reversed by hand.

## Real shape of the map

With **real shape** on (the box at the top right of the map), the map draws what the build generates instead of the bare window rectangle:

- corridor map: the 1 km blocks of the window and of the 1 km ring around it, by the quality that `CORRIDOR` gives them:
  green = full detail (`detail` m from the roads, 2048 px/km, trees and houses), yellow = medium (`mid`, 1024 px/km, 20 m
  terrain), grey = background (`far_px`), no colour = left to the distant mountains (with `HORIZON`, beyond `cut`); the corridor wall (`wall`) in red; the `HORIZON` ring, faint and dashed. The window
  rectangle stays as a thin dashed line (it is still the limit of the roads);
- area map: the window and the 1 km of terrain around it.

It uses `network.json` and, until there is one (or while the route has unsaved changes), a straight line between the `ROUTE`
points, labelled *approximate*. It follows `CORRIDOR` and `HORIZON` as you edit them in the form (before saving) and the route as you
edit it. All-sea blocks (`SEA_PX`) and the 250 m terrain tiles are not drawn. The rule is a copy of `corridor.block_px`, and
`tools\gui\selftest_roads.py` checks that both give the same block by block.

## Vegetation

The tab **Vegetation** says where the species of the trees come from ([biomes](config-reference.md#biomes)):

- **Biome**: the `TREE_BIOME` of the config, or, if there is none, the one proposed for the place. The tab gives the proposal and
  why (the area the centre falls in; with the DEM downloaded, also the median altitude: above 1600 m it proposes
  `generic_mountains`). **Use proposed biome** puts it in the `TREE_BIOME` selector of **Advanced config** (Save writes it). The species of
  the biome and the options it suggests (`SEASON = "summer"`, `CANOPY = "dry"` for the Mediterranean ones) are listed, never
  changed by themselves.
- **Season** (`SEASON`, in **Advanced config**): `autumn` gives each deciduous species its own palette of leaf colours, `summer` keeps the
  plain tints, `spring` has light new greens, blossom on almond and fruit trees and some flowering bushes, `winter` leaves the deciduous trees bare and adds snow above the altitude of **Snow** (`SNOW`, from the biome unless you set it; none in the warm biomes). Changing either affects the trees, the terrain textures and the vineyards: run **Trees**, **Terrain textures** and **Vineyards** again, not
  only the last step.
- **Custom vegetation**: when `config.py` has its own `tree_weights()` (every map made before the biomes), that function decides
  and the tab says so; biome and zones are ignored, and the GUI does not touch the function.
- **Zones** (`TREE_ZONES`): green dashed polygons. **New zone**, click the corners on the map (at least 3; drag a corner to move
  it, right-click it to delete it), fill species, weight, altitude band (empty = no limit), aspect (1 = more on north-facing
  slopes, -1 = on the sunny side, 0 = any) and border, and **Save zone**. Click a zone to edit or delete it. Changing the biome
  keeps the zones. If `TREE_ZONES` is code or has comments it is read-only here. Each change rewrites only `TREE_ZONES` and reloads
  the map (unsaved form changes are lost; it asks).
- **Preview species** runs `trees.py --preview` (save first): tree placement and species only, coarse (8 m instead of 2 m, so
  fewer trees next to the roads), without fence scrub, tree lines or roundabout bushes, and nothing written in `build/`. The result
  opens in the **trees_preview** tab: trees coloured by species, zones dashed in red. It needs OSM, the DEM, `network.json` and
  the orthophoto: while one is missing the tab says which and shows the button that makes it (Download OSM / DEM, network.py,
  Download ortho), and «Preview species» only writes that in the log. A few seconds on a small map; 15–60 s on the large ones (Albacete 14 s, Elba 31 s, Entrepinos 60 s), against
  minutes for the full step.

- **Crops** (`CROPS`, `CROP_ZONES`): the tab says if the crops of OSM are on (the `CROPS` selector in **Advanced config**: Auto, No, Manual).
  **New crop parcel** draws one by hand like a zone: corners on the map, the crop, and optionally spacing and angle (empty =
  measured in the photo). `cereal`, `maiz`, `girasol` and `lavanda` are fields, without spacing or angle
  ([field crops](config-reference.md#field-crops)). `none` leaves an OSM parcel alone. Click a parcel (brown, dotted) to edit or delete it. **Preview
  species** shows the orchards tree by tree. See [crops](config-reference.md#crops).

## Fences and walls

Tab **Fences and walls** ([what they are](config-reference.md#fences-and-walls)). **Show the fences and walls on the
map** places them as the build will, without building (a few seconds; up to a minute on a large map; needs
`network.json`): red = OpenStreetMap, orange = invented next to houses, purple = added by hand. Hover over a segment to
see its style. The build leaves out more than the plan shows: what falls on bridges, tunnels, viewpoints, water or sign
posts, and where the ground is far above or below the road.

- **Add a segment**: choose the style, **Pick start, end and side**, click the start and the end on the same road and then
  the side, at the distance you want it (1–10 m from the asphalt), and **Add**. It writes an entry of `FENCES`, without
  gaps.
- **Remove**: click a red or orange segment and **Remove this segment**. It writes a point to `BARRIERS_REMOVE`; the list
  **Removed** brings it back (↺). An entry that no longer removes anything says so.
- **Added by hand** lists the entries of `FENCES`; × deletes one.

The tab only writes `config.py`: the next build uses it. A `FENCES` or `BARRIERS_REMOVE` computed by code or with
comments inside is drawn but read-only. `BARRIERS` (on or off, and its distances) is in **General**. On a map downloaded
before this option, **Download OSM** gets the fences of OpenStreetMap.

## Road widths and bumpiness

Tab **Widths and bumps**. **Show the roads by** colours every road of `network.json` by one of two things:

- **width**: the one the build will use: measured (`widths.json`), the width of the road class (dashed) or a correction of
  yours (black outline);
- **bumpiness**: a level from 0 (perfectly smooth) to 6 (barely drivable), which comes from the class and the width of the
  road or is set by you (black outline). See [the levels](config-reference.md#bumpiness-levels).

Both are corrected in the same way:

- Click a stretch: the popup says its value and where it comes from. Type a width and **Correct this stretch**, or choose a
  level and **Set bumpiness**.
- A stretch of your own: **Pick two points** on one road. Several at once: **Select in area** and drag a rectangle, which
  takes the part of every road inside it; click a selected stretch to leave it out, or another one to add it. Then type the
  width (empty = the width of the class) and **Set width**, or choose the level and **Set bumpiness**.
- Bumpiness **default** takes the correction away. Corrections are listed in the tab; × deletes one.

Bumpiness is written to `SURFACE_OVERRIDES` and takes effect from the build step (`-From build`). Width corrections are written to `WIDTH_OVERRIDES` in `config.py`, never to `widths.json`, so measuring again keeps them. They
take effect from the terrain step (`-From terrain`). When `WIDTH_OVERRIDES` is code or has comments inside it is read-only
here. **Measure widths** runs `road_widths.py`, which rewrites `widths.json` (it asks first; the previous file is kept as
`widths.json.bak`).

## Direction signs

Tab **Signs**. **Show the junctions with signs** runs `direction_signs.py` over
`network.json` (no build; up to a minute on a large map) and draws each junction with its destinations: zoom in to read
them. The table lists the candidate towns (kind, population, where they are, how many branches lead to them). Ticking
towns previews the signs; **Save DIRECTION_TOWNS** writes the choice, **Back to the saved ones** discards it.

## Previews and checks

The review tools of the mapper as buttons: `--check`, the reference map, the junction measurement, the 3D views of
junctions and structures, and the sign views (Blender). A button says what is missing when it cannot run. The pictures
and reports each one left in `out/` are listed with their date and open in a tab.

**Shaded relief** (the box at the top right of the map) draws the downloaded DEM under the roads. It is made once
(`out/relief.png`) and again only when the DEM is newer.

## Rebuild and the build picture

Tab **Rebuild** asks `rebuild.ps1 -DryRun` which steps the current options would run (the «from»
selector, **full**, **don't install**) and says what each step redoes. A chain runs every step after the one it starts
at. **Generate…** shows the same list, and what it overwrites, before it starts. If the map cannot be built yet (no
start, or **AI lines + TV cameras** on without an **AI loop**), it says so and starts nothing; the tab shows the same message.

**full** runs the whole chain, from the downloads to the reference map, and keeps what is already downloaded (see
`-Full` in [pipeline.md](pipeline.md#running-a-long-chain)). It comes ticked until the map is built for the first time.
It needs internet when data are missing, and a download that fails stops the chain (**Continue from …**). A step chosen
in **from** goes before **full**; opening another map sets both again. Without **full**, **Generate…** warns when the
chain would not download the horizon or the cadastre that the config needs.

The **Build** view fills the real shape of the map while the build runs: orthophoto blocks, terrain blocks,
roads, trees, vine rows, buildings and signs, from the log and the files of `build/`. It also follows a rebuild started
from a terminal, and recovers after a reload of the page. If a step fails or the run stops, the step shows in red and
**Continue from …** starts again there (it keeps «don't install» of the run that stopped). If it stopped at `network`
and the photo was still to be downloaded, the button says **Continue with the full chain…** instead: `from network`
would skip those downloads, and **full** keeps what is already on disk.

**Build** in the step bar stops being green when `network.json`, `widths.json` or `config.py` are newer than the last build,
and a note under the map names them. For `config.py` it compares the options with those of the build, so a change that you
undo does not count (a map built with 0.2.0 or older goes by the file date until its next build or the first change you save
here). If only the starts, the AI loop or the traffic changed, the note says so and **from** is set to `layouts`,
which updates them without a build; it goes back on its own when it no longer applies. After a new network **full** comes
ticked too: without it the build keeps the terrain and widths of the old roads.

The picture follows any command while it is open. The mouse wheel zooms it, dragging moves it and a double click shows
the whole map again.

## Steps in the road, checked after Network

When **Network** ends well, the app checks the heights of the road with the elevation model (`build_track.py --profiles`):
the same grade lines and junctions as the build, with no mesh, no images and no downloads. It takes a few seconds (about 13 s
for 135 km of road). A line under the map says how it went:

- **Checking slopes and junctions…**: you can go on editing. Any other command cancels the check, and a new **Network** starts
  it again.
- **No steps found.**
- **This network will not build: 0.72 m step on ruta, where it joins main_link**: the build would stop on it. Every such place
  is marked on the map (see below); **Show on map** goes to the worst one. See the case `kink … step or bump` of
  [troubleshooting.md](troubleshooting.md#build-build_trackpy).
- **Not checked**: there is no elevation yet (**Elevation** in the step bar), the map is being built, or another command
  cancelled the check. **Network** checks again. If the check itself fails, the line shows its last message.

It reads `config.py` from disk and `widths.json` as it is. Before the widths are measured it uses those of the road class, so
the result can change a little: the build checks again after measuring them (its step **profiles**) and stops there, before
the long steps. The check writes nothing in the map.

## Errors on the map

When a build, **Network** or `build_track.py --check` fails, or the check above finds a step, the map shows a red diamond on each error whose line names a point,
and a notice under the map and in the **Build** tab with **Show on map**. Click a marker to read the line, what it means and the
warnings of the same road within 150 m. **Near here** names another road of those warnings: a hint of where to look, not the
cause. Errors closer than 20 m share a marker with their number. An error without a point is only in the notice («no position in
the log»).

- **warnings (N)**, on the map, shows in amber the other things worth a look (overlaps without a bridge, small bumps, places where
  the route leaves its OpenStreetMap line…). Most are not a problem.
- In the output, the underlined lines name a point: click one to go there.
- The errors of the build are read from the last `rebuild_*.log` that failed or got through the step **build**, so they are also
  there after a build from a terminal, a reload or a restart. A good build removes them. A chain without that step (**from
  layouts**) keeps them.
- Those of **Network** and of the checks are kept until the app is closed, or until the same command runs again. Those of the
  check after Network are also dropped when `network.json` or `widths.json` change.
- A marker is faint («from the last build») when the network was made again or the road options changed after that run.

## Open, edit, save

At the top of **Advanced config**, **Open folder** shows the map's folder in the file explorer and **Delete map…** sends
it to the Recycle Bin after asking. The track installed in Assetto Corsa is not uninstalled.

**Open** loads `config.py` into two forms. **General** has the basic settings under plain names: track name, short name,
place, country, description language, season, house style, where the buildings come from, distant mountains
(`HORIZON`), AI lines + TV cameras (`AI_LINE`: one option, because the cameras need the AI line), the AI loop (below), traffic and the **Cover photo**. The photo is uploaded at once (it is not part of
**Save**) and used as the cover in Content Manager and on the loading screen for every start without its own `covers/<start>.jpg`;
it applies the next time you press **Update starts in AC**. It must be JPEG, PNG or WebP, up to 25 MB, landscape (4:3 to 21:9) and
at least 1280 × 720 px; it is cropped to 16:9 around the centre. Some need the build to start at an earlier step, and their
description says which. **House style** is **Automatic (by region)** in new maps; under it, **Here:** says which styles that
gives in this map (from the buildings if they are downloaded, else from the window). The other choices are one style for the whole
map, and **Plain**. **Advanced config** has the other options, grouped as in [config-reference.md](config-reference.md).

**AI loop** (under General) writes `LOOP`, the closed circuit the AI drives. **Mark points** and click on the roads in
the order to drive them: the GUI joins them by the shortest way a car can take, without turning back in the middle of a
road (only on the turning pad of a map end) and draws it with its length. On a map with `CORRIDOR`, **There and back**
does it alone between the two ends. **Save loop** writes `LOOP` and `AI_LINE = True`; **Remove loop** empties both.
Starts away from the loop are named: the AI cannot race from them. A `LOOP` written with code or comments is only drawn.
Changed options turn yellow. **Save** writes only those. What the writer does:

- It rewrites the value of each changed assignment in place (with `tokenize`, like `migrate_config.py`). Comments,
  functions such as `tree_weights()` and every other line stay byte for byte. The previous file is kept as `config.py.bak`.
- In a dict or a list (`LAYOUTS`, `LINKS`, `WIDTH_OVERRIDES`…) only the entry that changed is rewritten, added or
  removed. When that is not possible the whole value is written again.
- It only edits **plain values**: numbers, text, lists, tuples, dicts, `dict(…)`, `set()`, `None`. A value that is code
  or has a comment inside it is shown as read-only ("edit it in config.py").
- Options that are not in the file yet are shown with their default and a dot after the name; they are appended at
  the end of the file under `# ---- added by the GUI` only if you change them.
- Before writing it checks that the new text loads and that nothing else changed; if not, nothing is written.
- Options that take a nested value (`INCLUDE`, `LAYOUTS`, `MARKINGS`…) are edited as Python text.
- The window and CRS are not typed in. In an area map, click the **Window** step, draw the new rectangle and press **Use
  as window of the open map**; `data/` is moved to `_old/`, as above.

`VINEYARDS` has three states: **Auto** (`"auto"`: only if OSM has vineyard parcels by the chosen roads), **No**
(`None`) and **Manual** (`max_z`, `south_of`). The preview `out/vines_map.png` appears under it once `vineyards.py` has run.
`CROPS` and `FIELD_CROPS` (cereal, maize, sunflower and lavender fields as GrassFX grass) have the same three states (Manual: `unknown`).

## Run

The step bar and the buttons under the map run the scripts of [new-map.md](new-map.md) for the open map, at BelowNormal
priority, and show their output. One command at a time; **Stop** kills it.

| Step or button | Runs |
|---|---|
| Map data / Elevation | `fetch_osm.py`, `fetch_dem.py` |
| Network | `network.py` (then the **network** view shows `out/network.png`), and by itself the [check of steps in the road](#steps-in-the-road-checked-after-network) |
| Photo | `fetch_ortho.py`: the orthophoto of `ORTHO` (IGN PNOA by default, or the provider the config names) in 1 km blocks. If a road goes next to a place without photo or without relief, a warning says so and marks it on the map. A corridor map needs the network first (the block resolution depends on the roads) |
| build_track.py --check | profiles and junction report only, no mesh |
| rebuild -DryRun | `rebuild.ps1 <id> -DryRun [-From …]`: what a rebuild would do |
| Update starts in AC (Spawns & Layouts tab) | `rebuild.ps1 <id> -From layouts`: only the starts, the AI line and the traffic, installed in AC. Asks first; ~2 min |
| Generate… | `rebuild.ps1 <id> [-From …] [-Full] [-NoInstall]`: the real build, installed in AC unless «don't install». Asks first; 10–30 min |

Commands read `config.py` from disk: save before running.

## Limits

- Candidates and links are written only into plain `INCLUDE` / `WAY_INCLUDE` / `WAY_EXCLUDE` / `LINKS` values; `SEGMENT`, `CUT` and
  `TRANSITIONS` are still edited as text in the form.
- `tree_weights()` and the other functions are code and are not edited. A map with `tree_weights()` keeps it; to move it to a
  biome, delete the function (and `TREE_SPECIES`, unless you want to keep its tints) by hand and choose `TREE_BIOME`.
- The server only answers `127.0.0.1`, and every request needs a token that only the page it serves knows.

`tools\gui\selftest.py [<maps folder>]` checks the writer on copies of configs (no-op save identical, rewriting every
option with its own value changes nothing, one change touches one line, one entry of a dict or list touches that
entry only). `tools\gui\selftest_roads.py [<maps folders>]` checks
candidates, the road and link edits (one line each), reversing a start, and the shape against `corridor.block_px`.
`tools\gui\selftest_veg.py [<maps folder>]` checks the biomes, the proposals for the known maps, the chestnut grove of Rozas as a
zone against its `tree_weights()`, the zone editor and `new_map.py` with a biome. `tools\gui\selftest_starts.py` checks how the
app knows that only the starts changed, and which files of deleted starts are removed.
