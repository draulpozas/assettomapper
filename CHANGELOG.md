# Changelog

All notable changes to AssettoMapper are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).
Before 1.0, a minor version (0.x.0) may rename config options or outputs; the old names keep working for one version,
with a note in the build log, and `tools/migrate_config.py` rewrites a config to the new names.

## [Unreleased]

### Fixed
- **Junctions inside galleries and tunnels.** Where a road joined another one inside a gallery, an avalanche shed or a tunnel, the walls,
  pillars, parapets, walkways and vaults of each one went on across the carriageway of the other. Now each one stops where the other
  begins, and the corners have their own walkway, wall (or parapet and pillars) and roof. A tunnel that starts inside another one no longer
  has its first 30 m built as a gallery, nor a portal and a hole in the ground inside the mountain. The other structures do not
  change, except that next to a junction their roof and underside follow the finished road (up to 0.3 m). Existing maps get it when they are built again: with `-From build` for galleries, and with
  `-From terrain` if tunnels join underground.
- **Roads are as steep as they really are.** The grade line had a maximum by class: 8 % on primary roads, 11 % on secondary ones and
  12 % on tertiary ones. A mountain pass steeper than that could not follow the ground: on the Swiss side of the Great St Bernard the road
  ended up to 35 m under it or 33 m over it, and the terrain was dug and filled to match, with cliffs and thin fins of rock that do not exist.
  Now there is no maximum (except on roundabouts and in the last 45 m before another road). The log gives the steepest 50 m of
  each road. Existing maps with roads steeper than those limits change when they are built again, with `-From build`.
- **No step where a road joins another one next to a grade separation.** When the main road was raised to pass over another one, the roads
  that join it kept its former height, and the join made up the difference at once (a kink that stops the build). They are now solved
  again. And a road that leaves a steep one at a narrow angle can go down with it. Existing maps get it with `-From build`.
- **Tunnels without a hill above are galleries.** A tunnel of OpenStreetMap halfway up a hillside, with less than 4 m of ground over the
  road, was built as a bored one: a vault under a ridge of earth that does not exist, with sheets of terrain across the inside and
  loose portals. Now it is a gallery, open on the valley side, or a covered bridge over a gap. `STRUCTURES` with
  `dict(at=(x, y), kind="tunnel")` keeps the tunnel. Existing maps get it with `-From build`.
- **Tunnel portals without holes or pieces of terrain.** The ground now reaches the headwall on both sides of the road (there were
  holes down to the sky), no piece of hill hangs in the mouth, and the edges of the terrain tiles no longer cross the inside of a shallow
  tunnel. Existing maps get it with `-From build`.
- **No slot in the hillside where a road passes over a tunnel.** The road in the tunnel, even hundreds of metres below, was taken for a
  lower road right next to the edge, and the hillside was cut to the level of the upper one. Existing maps get it with
  `-From build`.
- **No asphalt in the air where a road passes over a tunnel.** There the ground kept its natural slope instead of the platform of
  the road, and on a hillside up to half of the carriageway had nothing under it (3 m of air at its edge on the hairpins of the Great St
  Bernard). Its verges, guardrails, signs and rock faces also go on there. And where the ground stuck out through the asphalt by a few
  centimetres on a steep road, it was lowered by up to 1 m: now, only by what sticks out. Existing maps get it with `-From build`.
- **The terrain step no longer runs out of memory** (`_ArrayMemoryError` in `terrain_tex.py`, above all in winter with snow). It always
  started 10 processes, of up to 1.4 GB each. Now each one needs about a third less (1.0 GB at most), and there are only as many as fit in the free
  memory of the PC; the log says how many. The textures do not change.
- **Kilometre posts on both sides of the road.** There was one per kilometre, only for one of the two directions: the other driver saw its
  grey back. Now each direction has its own, on its right. Existing maps get it when their signs are built again.
- **Kilometre posts have the code of the road on each side of a border.** A `ROUTE` that follows `C-38` in Spain and `D 115` in France is
  one road for the build, named after the first one, and its posts in France said `C-38`. Past the border they now have the code that
  OpenStreetMap gives the road there. Inside one country nothing changes. Existing maps get it when their signs are built again.
- **Enclaves belong to their own region and province.** The holes in the boundaries of OpenStreetMap were not read, so Treviño (Burgos)
  could count as Álava and Petilla de Aragón (Navarre) as Zaragoza: no region sign on entering or leaving them, or the wrong one. The
  holes are already in the downloaded `boundaries.json`.
- **No false spikes along the edge of swissALTI3D** (`DEM_SOURCE = "swiss+tinitaly"`). The cells that touched its last data mixed them
  with the "no data" value. On the Great St Bernard, 201 cells of 5 m along the border change, by 32 m in the median and up to 73.5 m; the
  rest of the 200 m strip where the two models are blended changes by 0.1 m or less, except 28 cells next to those (1.3 m at most), and the
  ground under the roads by 0.02 m at most. An existing map gets it when its elevation is downloaded again.
- **Portugal, Slovenia, San Marino and the Vatican are recognised** (and Andorra, Monaco, Liechtenstein and Gibraltar).
  OpenStreetMap has no regions with a code there, so the country of their points was that of the neighbour and there was
  no entry sign on crossing, in either direction. `fetch_osm.py` now also downloads the national boundary where it is
  needed, so there are country signs both ways (into San Marino, the Vatican and the countries without a panel there is
  only a line in the log). A map wholly inside San Marino could not be downloaded at all. Existing maps do not change; if
  one reaches such a country, the build log says how to download its boundaries again.

### Changed
- **`AGENTS.md` is only for making maps.** What an agent, or a person, needs to change the code (rules, which check for which change, and what
  each module does) is now in `CONTRIBUTING.md`.
- **Spanish kilometre posts and curve panels as the official ones.** The kilometres are now plates on a small post, 70 cm above the
  road, framed in the colour of the network of the road (S-572); every 10 km there is a post 1.80 m high on the ground, with the coat of arms of
  the State on the N- roads (S-574) and without it on the others (S-575). The curve panels are bright blue, 1.60 x 0.40 m, with four chevrons
  at 45° from end to end; a curve without room for them gets those of 0.80 m (two chevrons) or 0.40 m (one). They are at least
  6 m apart, with 60 cm between those of the two directions, each turned to its own driver. Regional roads of
  the second level (`secondary`) are brown instead of green, also on the direction signs (S-440 of the 2025 regulation). Existing maps
  get them when they are built again. Where a road crosses a border, each post has the colour of its class on its own side. The signs of the other countries do not change.
- **The signs of a country are data down to their drawing** (`countries/README.md`): all of them, also those whose plate is as large as its text
  (towns, passes, arrows and advance signs) and the region signs, are `designs` in `countries/`, with their size, height, figures and colours, and
  no longer code. The generic European ones are in `countries/_europe/signs.json`, once, and each country only has what is different; it can
  also have its own letters (`font`), or not have a sign (`null`). The signs look the same, but for
  the edge of some figures, up to 2 cm in the width of the arrows and 10 to 15 cm less in that of the advance signs with road codes. `out/signs.json` and `sign_views.py --kinds` write the country in every sign (`yield:es`).
- **A country without signs of its own has the generic European ones** (Portugal, Austria, Germany, Slovenia and any without a folder), and
  no longer those of its neighbour or the Spanish ones. Their road codes are black on white on every road: the colours of the Spanish
  networks are now only in Spain. `SIGN_STYLE_DEFAULT` is now only for the points whose country is not known; to
  put the signs of one country in the whole map, use `SIGN_STYLE`. Existing maps get it when their signs are built again.
- **The addresses that the data of a map is downloaded from are in `countries/<ISO>/country.json`** (`sources`), not in the code:
  elevation, orthophoto, cadastre, the relief of `HORIZON` and the heights of `TREE_HEIGHTS`. A new service of a known type needs no
  code (`countries/README.md`), and `DEM_SOURCE` can be a dict with the fields of your own. The type `wms` for elevation is new,
  and so are `crs="EPSG:326{zone}"` and a rule for the sea of services that give 0 or less along the shore. Existing maps ask for the
  same data as before.
- **`ORTHO` can be a name** (`"pnoa"`, `"agea2012"`, `"agea2012_east"`, `"toscana"`, `"sardegna"`, `"swissimage"`), and a new map gets the
  name instead of the address. A config with the address works the same. `None` is still PNOA.
- **`HORIZON` and `TREE_HEIGHTS` depend on the elevation source of the map.** The built-in ones do the same as before in their
  country, but a map in a Spanish UTM zone with another `DEM_SOURCE` no longer downloads the vegetation heights of the IGN: its
  trees take the heights of `TREE_SIZES`. If you had added an elevation source or a cadastre to `tools/providers/`, move it to a
  `country.json` or to the config of the map.
- **A new map takes the source of its province**, with real outlines instead of boxes. Logroño, Calahorra, Haro, Miranda de Ebro,
  Treviño, Ejea and Castro Urdiales get the Spanish Catastro; Oyón the one of Álava; Bera, Cortes and Petilla de Aragón the one of
  Navarre; Tolosa, Hondarribia, Otxandio and Orduña the note that they have none. Bologna, Ravenna, La Spezia, Perugia, Orvieto and
  Viterbo get the national orthophoto of Italy, and Giannutri that of Tuscany. Existing maps do not change.
- **The country of a new map is detected with rough outlines instead of boxes**: Perpignan, Toulouse, Andorra and Lisbon no
  longer come out as Spain, Chamonix, Annecy and Como as Switzerland, nor Nice, Ajaccio and Ljubljana as Italy. A place in a
  country without sources yet (Portugal, Germany, Austria, Slovenia) or outside every country gets the UTM zone of its
  longitude and a note to choose the sources. Existing maps do not change, and redrawing the window of one keeps the CRS of
  its `COUNTRY`. What a new map takes from its country is in `new_map` of `countries/<ISO>/country.json`
  (`countries/README.md`). The sign style lists of the app show the names of the countries.
- **The region sign panels are in `countries/<ISO>/`** (`entry.json` and `regions/`) instead of `signs/regions/`; the signs
  are the same. Panels and images of your own left in `signs/regions/` are still read for now, and the build log says where
  to move them; a shipped file that you changed there is no longer used (keep it in `maps/<id>/signs/`).
- **The signs of a country are data**, in `countries/<ISO>/country.json`: colours, sizes, texts, road codes and
  whether it has kilometre posts and speed camera warnings. A new country, or one that uses the signs of another with some
  change, needs no code (`countries/README.md`). The signs of Spain, Italy and Switzerland look the same. A mistake in one of these files
  stops a build before it starts, with the file and the field; the app opens and shows it.
- **The colours of the signs have names** (`signs.colors` of `country.json`), and any field takes them: a colour is written once, and changing it
  changes it in all the signs. Those that several countries share are in `countries/_europe/signs.json`, which every country inherits. No sign
  changes, and a colour written as `"#C8141E"` still works.
- **A pass sign on a border is of the country it stands in**: with the summit on the border, each of the two signs has the look and the
  language of its side. Until now both were of the country of the summit.
- **The style of a region sign is a design of its country** (`panel_eu` in `_europe`, `panel_ch` in Switzerland, `panel_green`, `panel_green_big`,
  `panel_red` and `panel_brown` in Spain), and a new one needs no code. The `REGION_PANELS` of the maps work the same (`big_bottom=True` is
  `style="green_big"`); `size` can be left out; a picture that is not as wide as its place is no longer stretched, and `shield_bg=False`, which was
  never documented, does nothing now. An unknown style stops with the list of those there are.
- `country.json` can give the exit sign of a town another frame (`townend_frame`, `townend_line`) and write the names of the
  direction signs in capitals (`direction.upper`). Without them, the signs are the same as before.
- **Curve warnings in Switzerland**: the legal speed on the open road is now taken as 90 km/h in every country (it was 80 there), so
  a map gets some more of them. `SIGN_VMAX = {"ch": 80}` brings back the old ones.
- `SIGN_STYLE` and `SIGN_STYLE_DEFAULT` take any country with signs (also `"sm"` and `"va"`, with those of Italy), and an unknown
  one stops with a message. In `out/signs.json` the length panel is `len:1,5 km` instead of `len:1,5`.
- **Corridor maps with `HORIZON` only have terrain around the road.** From `cut` m of the roads on (new key of `CORRIDOR`; by default
  `mid`) the photo is not downloaded and no terrain is built: the horizon ring starts there instead of at the edge of the window.
  Beyond the cut there is no water, power lines or ground to drive on. `cut=False` keeps the whole window. Without `HORIZON`
  nothing changes. `rebuild.ps1` runs `horizon` after `network` now, and `-From network` also gets the photo that a changed route
  needs. An existing map needs `rebuild.ps1 <id> -From horizon`.
- **Lighter KN5 files on wide maps**: the atlases of trees, bushes, signs and decals were copied into the KN5 of every 9 km strip;
  now their meshes go together to one more file.
- **Fewer draw calls**: houses are grouped by 500 m instead of 250 m, and the ribbons of rivers and streams by 500 m.
- The resolution of the photo goes by the real distance from each block to the road (it was counted up to 200 m short), so a
  few blocks go down to the resolution of their distance.
- **Faster builds**: the distances of `trees.py` are computed in up to 6 threads (as many as cores), and the buildings are read once per step.
- The checks of the app (`selftest_starts.py`, `selftest_roads.py`) work with the larger `testbed`; its `INCLUDE` is plain data, so the
  app can edit it.
- `testbed`: the road of the hamlet across the border is the `D 45` (it was the `H-1`), and the pass has a French name, to see the French signs.
- **`testbed` has something of everything the mapper makes** (`tools/synth_map.py`, `maps/testbed/config.py`). It grows from
  2 × 2 to 2 × 3 km, with a sierra on the new northern kilometre, and the south stays as it was. New: a pass at 715 m with two
  hairpins, a pass sign and a viewpoint from a car park; cut slopes, retaining walls and rock; a river in a gorge, with a bridge on
  the plain, a narrowing to 5 m (P-17 sign) and a 160 m tunnel; a dam with its reservoir and a car park; a viaduct over the gorge; a hamlet across a Spain / France border (region signs); a T-junction on a craggy hillside (the `Q-1`, a dead end off
  the P-1, for the verges and junctions on rough ground); a speed camera; a dirt track; a small roundabout
  and a large one with split accesses; pine, fir, beech and ash stands. The AI line and the traffic are on, on an 8 km loop
  through the plain, the gorge and the pass. New layouts: `puerto`, `hoz`, `glorieta`, and new `PREVIEW_VIEWS`. The snow line
  (`SNOW`) moves to 650–780 m. The variants `river.py`, `islands.py`, `route.py` and `lush.py` are unchanged.
- Driving off the road no longer brakes so much: `DAMPING` of the `GRASS` surface goes from 0.1 to 0.03. Rebuild (the `build` step
  is enough) to get it.

### Added
- **`tools/sign_sheet.py`** draws all the signs of a country in one picture, in seconds and without building a map.
- **Maps that cross a border have the photo and the relief of each country on its side** (`DEM_SOURCE = "auto"`, `ORTHO = "auto"`), for any
  countries with sources in `countries/`. Until now a map had those of one country, and the other side could come out white. A new
  map whose window touches several sources gets it by itself, in the app and in `new_map.py`. The border is the one of OpenStreetMap; the
  relief is joined over some 200 m, the photos are blended and, if it works, brought to the same tone; where a source has nothing, its
  neighbour comes in ([how](docs/data-sources.md#a-map-that-crosses-a-border)). `tools/selftest_union.py` checks it. Existing maps do
  not change; to use it in one, set both options and generate it «from dem».
- **A warning when there is no photo or no relief next to a road** (`tools/coverage.py`), after downloading either, with the road, the length and
  the place; the app marks it on the map. It says so if `"auto"` would fix it. Snow, salt pans and the sea do not count, and the build
  goes on.
- **A source is asked for in a projection that it has, and brought to that of the map**: `crs` of a source can be a list of codes. The
  French photo works in a map in EPSG:25830, and the Spanish relief in one in EPSG:25831 (it was an HTTP 404). The requests of the
  existing maps are the same.
- **France**: a new map there takes the elevation (RGE ALTI, 5 m, also for `HORIZON`) and the orthophoto (BD ORTHO) of IGN France, and its
  roads have French town, pass, direction and curve signs, road codes and kilometre posts. All of it is in `countries/FR/country.json`. In
  existing maps that reach into France, the French side changes from the signs of the other country to the French ones when they are built again; `SIGN_STYLE = "es"`
  keeps the Spanish ones in the whole map.
- **The country of a new map can be chosen** when the one detected is wrong: the **Country** list under the map in the app, or
  `new_map.py --country <ISO>`. It brings its sources, signs, `COUNTRY` and projection.
- `tools/selftest_countries.py` checks the region signs, the country of each point and the signs of each country on an invented map
  (also in the CI). `--snapshot <folder>` saves every sign and panel of the catalogue, and `--compare <folder>` tells which ones a change
  has altered.
- **Stone guardrails** (`tools/stone_rails.py`, `STONE_GUARDRAILS`, on by default): rows of old granite blocks, loose and out of
  line, instead of the metal guardrail on the narrow, worn roads of mountain passes. They stand where the road is narrower than
  6.5 m, its bumpiness level is 2 or more and the ground gets more than 30 m below it within 60 m, on stretches of 200 m or longer:
  `dict(width=6.5, level=2, drop=30, reach=60, min_len=200)`, or `None` for metal everywhere. The collision has no openings, and
  there are no edge posts next to them. The build log says how many km are of stone; `tools\selftest_stone_rails.py`. Build the
  map again from **build** to get them.
- **Spring, winter with snow and autumn leaves on the road** (`tools/seasons.py`, `tools/snow.py`; `SEASON` now takes `"spring"`,
  `"summer"`, `"autumn"` or `"winter"`, and any other value is an error). Autumn paints each deciduous species with its own palette
  (also in the crowns of the orthophoto). Spring has light yellowish greens, almond and fruit trees in blossom (a mix of white or pink
  and leaf), flowering bushes, fresh grass, shoots on the vines and green cereal. Winter leaves the deciduous trees bare, with dull
  grass and darker soil, and adds snow: `SNOW = "auto"` takes the altitudes of the biome (none in the warm ones), `dict(line=, full=)`
  sets them, `None` turns it off; patches on the ground and on the evergreen crowns that grow with the altitude, lower on shady slopes.
  Lavender is in flower only in summer and autumn. Changing the season needs **Trees**, **Terrain textures** and **Vineyards** again.
- **Fallen leaves on the road in autumn** (`ROAD_LEAVES`, in the **Vegetation** group of the app): red, orange, yellow and brown
  patches under the deciduous trees within `reach` m of the asphalt, along the edges and the centre line and not where the wheels pass.
  Visual only (own small atlas, alpha-tested, no shadows, no physics, drawn up to 120 m). `"auto"` is on with autumn; `None` turns it
  off; `dict(density=1.0, reach=12.0)`.
- **Earth as its own surface for the physics** (`tools/dirt.py`, `KEY=DIRT` in `surfaces.ini`): the terrain triangles that the
  orthophoto shows as bare soil (ploughed fields, stubble, tracks, bare slopes) become meshes `1DIRT_terrain_*`, with a little
  more grip than grass and no drag of its own. The colour that counts as soil is harder than the one of the grain of the terrain,
  and OSM vetoes meadows, pasture, forest, scrub, towns and parks (on real orthophotos the soft colour made a third to a half of the
  terrain earth). Crops (`FIELD_CROPS`) stay grass. No option: it follows the photo. The build log says how much of the terrain is earth.
- **No grass or crops on earth, rock, vineyards or water** (`dirt.Dirt`, `dirt.NoGrass`): GrassFX decides where grass grows by the
  colour of the surface (green-ish, with yellow and brown let through), not by the mask of the terrain, so a brown field got grass
  and the field crops grew in vineyards and lakes. Those triangles (earth, rock of the photo, a corner or the centre in a vineyard,
  or 5 of 7 points in the water of OSM) are cut from the terrain mesh and get a material that is not in `GRASS_MATERIALS`; the
  grass reaches the bank and may overlap the water a little (a triangle at the bank keeps it unless most of it is water). Rebuild from `terrain` (rock) or `build` (the rest); the build log says how much terrain it is.
- Earth kicks up dust: the `DIRT` surface has `_EXT_SURFACE_TYPE=SAND`, so CSP's SurfacesFX treats it as sand: the tyres kick up dust (checked in AC).
- The grain of the terrain texture has no grass grain over water, stone or earth (a little of them in a pixel is enough).
- **Round rocks on the banks of rivers, streams and lakes** (`tools/bank_rocks.py`, `WATER["rocks"]`, in **Structures, slopes and
  water** in the app): pebbles, cobbles and a few boulders (0.3 to 1.8 m), lumpy and flattened, half just inside the water (raised so
  that they stick out) and half on the land up to 4 m from the bank, in groups, with stony and bare stretches. The narrower the
  water, the more of them (streams 2.5 times, rivers 1.5, lakes 1). They have the colour of the rest of the rock of the map; the
  large ones near the road have collision. `rocks = 0` turns them off, `2` doubles them; on in all maps, so rebuild from `terrain`
  to get them.
- **The place of the window fills in the options that depend on it**: when you draw the window in the app (or run `new_map.py`),
  the place of its centre sets `COUNTRY` and the tags, `DEM_SOURCE`, `ORTHO` (Tuscany, Sardinia and the rest of Italy have
  their own), `SIGN_STYLE_DEFAULT` and, in Álava and Navarre, `CATASTRO_SOURCE`. The log prints a `place:` line for each and the
  app shows the first one under the window; they are written in the **Advanced config** tab, so check them. Places outside
  Spain, Italy and Switzerland get no source: set `DEM_SOURCE` and `ORTHO` yourself. `BUILDINGS_SOURCE` stays `"osm"`.
- **Field crops**: `FIELD_CROPS = "auto"` turns the farmland of OSM near the roads into cereal, maize or sunflower that CSP
  (GrassFX) draws around the car. A parcel that does not say its crop gets the commonest one of the map, or cereal. Any
  of them, and lavender, can also be drawn by hand (**Vegetation** → **New crop parcel**, `CROP_ZONES`). On in new maps; maps without the option do not change. The distance at which the plants appear is
  the player's GrassFX setting.
- **Richer, rougher asphalt**: a procedural aggregate (stones, pits, wheel tracks) gives the road texture its colour and a
  normal map (stored uncompressed: DXT1 draws squares on fine noise). `ROAD_ROUGHNESS` sets the relief; `ROAD` in `surfaces.ini`
  now has a tiny bump and vibration that scale with it.
- **Age of the asphalt**: each road gets a random age (new, middle or old texture) that stays the same on every rebuild;
  `ROAD_AGE` fixes it, `AGE_OVERRIDES` sets stretches, and bad roads (level 4 or more) are never very new.
- **Bumpiness levels**, from 0 (perfectly smooth) to 6 (barely drivable): undulation, ruts, sunken edges, potholes, cracks and
  patches. Levels 5 and 6 have broken potholes and washed-out, peeling asphalt, with worn lines (5) or none (6); from level 4 on
  there are no cat's eyes. `SURFACE_OVERRIDES` sets the level of a stretch. In the app, the **Widths** tab is now **Widths and
  bumps**: it shows and corrects both, for one stretch or for everything inside a rectangle.
- **P-17 narrowing warning**: a sign 500 m before each place where the road gets 30 cm or more narrower (widths measured on the
  orthophoto, or `WIDTH_OVERRIDES`), on the right and in the direction in which it narrows, outside towns.
  `NARROWING_SIGNS = dict(advance=500, min_drop=0.3)` or `None`; `tools\selftest_narrow.py`.
- **Wide rivers and reservoirs that go out of the map**: they are cut at the edge of the terrain instead of being left out (a
  river was only a narrow ribbon, and a reservoir was missing). The log says how many are cut. Outlines that fit inside stay
  the same, and the ones that OSM stores as a relation are still left out if they go out of the map. Build the map again from
  **build** to get them.
- **Riverside trees** (`TREE_RIVERS`, on by default): next to rivers, streams and lakes the trees are willows, alders, poplars and
  ashes (tamarisks and reeds by the Mediterranean, birches in the mountains), up to 30 m from the shore and less than 4 m above
  the water. The biomes no longer put poplars in all the low ground. Maps with their own `tree_weights()` also get the riverside
  species and keep their poplars. `None` turns it off; `tools\selftest_riverside.py`. Build the map again from **trees** to get it.
- **`AssettoMapper-Setup.exe` updates an installation**: run it, from the new release, in your AssettoMapper folder. It reads
  `VERSION` (`unknown` if there is none), tells you if GitHub has a newer release and asks whether to update, saying that the
  tracks already installed in Assetto Corsa are not changed. It then downloads the code, libraries and sprites, and writes
  `VERSION`. It never touches `maps\<id>`, `settings.json`, the assets or a git clone's code. `--silent --update` does it
  without a window.
- The setup program is in English and Spanish (the language of Windows, or `--lang en|es`; a box in the window changes it).

### Changed
- Town entry and exit signs have larger letters (about twice the height) and the signs grow with them, for legibility. In Spain the
  name is written in capitals. Pass signs are unchanged. Rebuild the signs step of a map to get them.
- The default bumpiness of a road depends on its class and its width, no longer only on its class: many roads are a bit smoother
  after a rebuild, and main roads of 8 m or more are perfectly smooth. The potholes are in other places.

### Fixed
- **Verges no longer float over the terrain** (`build_track.narrow_verge`, `densify_verge`, `verge_skirt`). Their outer edge was
  laid on the terrain only at its vertices, every ~2 m. On rough hillsides it hung over the dips between them (up to 1.8 m on
  Hermida and 3 m on Gran San Bernardo; more than 10 cm on 5–10 % of the verge of mountain maps). It also sat 4 cm over the terrain
  on purpose (so as not to flicker with it), which showed as a gap with a shadow under it on bare earth, which has no grass to hide
  it. Now the outer edge gets more vertices where the terrain strays more than 2 cm from it. The verge is narrowed (down to 0.5 m)
  where the terrain under it is too rough for a plane strip. A short skirt goes from the outer edge 10 cm into the terrain (visual
  only, meshes `VERGE_SKIRT_*`). The build log says how many rows were added and narrowed. Rebuild (the `build` step is enough) to get it.
- **No gap at acute junctions where one road is higher than the other** (`build_track.wedge_verges`). Where two edges close in
  at different heights (a Y-junction on a slope), the verge between them was trimmed away. Where the difference was over 0.5 m
  there was no verge at all, and the higher edge stood up to 0.9 m above the terrain: a road that seemed to float (seen at a
  junction of Mijares, next to the start). Where it was less, the sunk verge of the higher road crossed the lower asphalt and
  stood up to 20 cm above it. Now a strip goes from the higher edge straight to the edge of the lower road (or of the corner
  fill) and 0.4 m on under it (meshes `1GRASS_verge_wedge_*`), for differences up to 1.5 m. The build log says how many rows it
  made. Rebuild (the `build` step is enough).
- **Corner fills no longer show through the asphalt** (`build_track.sink_fills`). Their height was that of the theoretical
  surface, 1.2 cm under it, but the carriageway then gets its irregularities (a few cm), and where it dipped the fill showed
  through as grey shards over the edge line. Also, the height of the road under a fill was taken from its nearest row (every 2 m),
  up to 9 cm off on a steep road; it is now interpolated between the two rows. Each vertex of a fill that lies on a carriageway
  goes 2.2 cm under its finished surface. Rebuild (the `build` step is enough).
- **Lay-bys and car parks no longer float** (`viewpoints.py`). Their asphalt was made of whole 1.5 m cells inside the
  outline, so its edge was a staircase, and it stood 15 cm over the levelled terrain with nothing under that edge: on bare
  earth it looked like a slab floating next to the road (seen next to a junction of Mijares). Now it is triangulated to the
  outline and to the edge of the carriageway. The edges without a low wall get a strip of earth down to the terrain, like a
  verge (`1GRASS_verge_pad_*`, with its skirt). The verge of the road in front of it is 0.5 m wide. Rebuild (the `build`
  step is enough).
- **Lay-bys inside a hairpin no longer break at a step** (`viewpoints.py`). Their ground follows the nearest arm of the road, so
  between two arms at different heights it jumped (6.3 m at a car park of Gran San Bernardo), with a jagged edge that floated
  over the drop. From 0.6 m on, the ground is now cut cleanly in two levels, with a stone wall from the lower one to 0.6 m
  over the upper one, also round the outer corner. The terrain beside it stays at the lower level. Where the step
  starts, both levels join in a short slope. The build log gives the place of each one. Rebuild (the `build` step is enough).
- **No wall of a lay-by stands on a road** (`viewpoints.py`). The low wall round a lay-by only looked at part of its own road: on a
  map with a tight bend it went 2.2 m into the asphalt. Every stretch at less than 0.5 m from any carriageway, ramp, corner fill or
  turning pad is now left out (the road of a tunnel more than 10 m below does not count). New check:
  `tools/selftest_viewpoints.py`. Rebuild (the `build` step is enough).
- Natural rock walls over tunnels: the hillside over a bored tunnel lost its rock and showed the photo stretched down the
  face over the portal. The rock mask erased a strip of the width of the road along the whole tunnel (`rocks.road_edges` now
  leaves out the tunnels with a hill above, as `terrain_tex` already did), and `rocks.KeepOut` kept the walls 8 m away from
  the tunnel over its whole length (now only from its mouths, 4 m deep and 2 m around). Rebuild from `terrain` to get it.
- The AI line no longer fails (`IndexError` in `loop_path`) when a `LOOP` stretch on a roundabout ring is shorter than the
  24 m trimmed at its two joins: at least one point of it is kept, as was already done next to split accesses.
- Terrain textures: a crown could get black holes when the species picked there had weight 0; it now never picks one. Maps in autumn need **Terrain textures** again to lose them.
- Orthophoto: the IGN WMS fails for some blocks at one exact size (256 px, "Failed to draw layer pnoa30n") and always works at the
  neighbouring ones. `providers/ortho.py` now asks again for n + 1, n - 1 and 2 n px and scales the answer to n.

## [0.3.3] - 2026-12-19

Road markings and terrain beside mountain roads, bridges over rivers, faster downloads, and the version in the map description. Configs work as before.

### Added
- The track description (`ui_track.json`) now ends with the AssettoMapper version that built the map (git tag, or the
  `VERSION` file when there is no git).
- `CENTER_MIN_WIDTH` (default 6 m): the centre line is drawn where the carriageway is at least this wide, and on narrower
  stretches only where OSM has `lane_markings=yes`. Edge lines are always drawn unless `MARKINGS` says otherwise.
- `SIDE_FOLLOW` (default `True`): the terrain beside the road keeps the natural slope instead of a flat ledge on hillsides.
  `False` brings back the old behaviour.

### Changed
- Road width measuring and lane markings reviewed.
- Overpass: the default servers are now `overpass.openstreetmap.fr` and `overpass-api.de`; the wait between rounds is 5, 10,
  15, 30, 60 s (6 rounds). Photo downloads retry failed blocks after 10 s, in 5 more rounds.
- Small fixes to the generation page of the app.

### Fixed
- A bridge over OSM water (lake or wide-river outline, `waterway=river` / `canal`) is never turned into a culvert because
  the DEM has no channel under it.
- Cat's eyes are on the edge line again.

## [0.3.2] - 2026-12-16

One file to install it: the setup program now downloads the code too. Configs and the sprite pack are the same as in 0.3.0.

### Added
- **`AssettoMapper-Setup.exe` works on its own**: download it from the release and run it. Away from the code, it downloads
  the latest release into the folder you choose (by default `%USERPROFILE%\AssettoMapper`) and then installs the rest. A
  folder that already has the code is used as it is, not updated. `--dir` chooses the folder with `--silent`
  ([how](docs/install.md#quick-way-the-setup-program)).

### Fixed
- The trees step no longer stops with an `IndexError` when the scrub beside a fence is removed for being too close to the
  asphalt.

## [0.3.1] - 2026-12-15

Roads covered by the trees in closed woods, a setup program, and fixes to the installation. Configs work as before, and the
sprite pack is the same as in 0.3.0.

### Added
- **`AssettoMapper-Setup.exe`**: installs Python 3.13 (from python.org, only if it is signed by the Python Software Foundation),
  the `.venv`, `settings.json` with the Assetto Corsa folder found in Steam, and the shared assets, with a window. It can be run
  again to repair what is missing ([how](docs/install.md#quick-way-the-setup-program)).
- **Branch tunnels** (`TREE_LUSH["roof"]`, on by default): in closed woods the crowns close over the road from 5 m up, where the
  measured heights (`TREE_HEIGHTS`) cover the asphalt, or, without them, where the photo covers both halves of the road for 40 m or
  more. `roof=0` turns it off. To get it in a map that is already made, build it again from **trees**.

### Fixed
- Downloads also trust the root certificates of `certifi`: some servers (the IGN's, `servicios.idee.es`) failed with a certificate
  error on Windows installations that lack their root.
- `fetch_assets.py`: a sprite pack unzipped by hand no longer stops it with `KeyError`; a download that was already complete is
  accepted; a failed download is one clear line and the other groups still run. `--quick` lists what a build needs and is missing.
- `rebuild.ps1` says `Cannot build: shared assets not installed` before the chain starts (also with `-DryRun`), instead of failing
  later in the terrain step.

## [0.3.0] - 2026-12-15

New vegetation (remade models, tree sizes, leafy road edges, measured heights in Spain, solid trunks), overhead power lines,
fences and walls, building styles by region, and islands at the large roundabouts. Configs work as before; the renamed
building styles keep working for one version.

**To get the changes in a map that is already made**, update the sprite pack (`tools/fetch_assets.py`) and build it again
from **trees**: the new vegetation, the power lines and the fences come in, and the first time it downloads what they need. A
config with its own `tree_weights()` keeps its species and tints: only the models it names that were redone change.
`ROUTE["exact"]` and `ROUNDABOUT_ISLANDS` are off in the maps that are already made, and need a build from **network**.

### Added
- Fences, low walls and walls beside the roads, in eight styles: those of OpenStreetMap, and invented ones next to the houses
  set back from the road, with a gap in front of each house. On by default (`BARRIERS`; `None` turns them off); they are
  added to the maps already made when they are built again. `BARRIERS_REMOVE` takes away what is not wanted and `FENCES`
  takes the new styles ([details](docs/config-reference.md#fences-and-walls)). The app has a tab to see them without
  building, add a segment and remove or restore one ([how](docs/gui.md#fences-and-walls)).
- Overhead power lines from OpenStreetMap: lattice towers by voltage, concrete, wooden and steel poles and their cables, with
  collision at their feet. No trees at the supports, nor under the lines of 110 kV or more between towers. On by default
  (`POWER_LINES = dict(wood=0.4)`; `None` turns them off). Maps that are already made get the data with a new step, `extras`,
  the next time their trees are placed or they are built.
- Building styles by region. `BUILDING_STYLE = "auto"` gives each house the style of the region where it is, mixed near the borders;
  it is the default of new maps, and **Automatic (by region)** in **House style** of the app, which says what it gives in the map.
  Ten new styles: `spain_galicia`, `spain_cantabrian`, `pyrenees`, `spain_aragon`, `spain_catalonia`, `spain_manchego`,
  `spain_andalusia`, `sardinia_corsica`, `city_mediterranean` and `generic` ([details](docs/config-reference.md#building-styles)).
  The maps that are already made do not change. `tools\selftest_regions.py` checks the regions.
- `ROUTE["exact"]`: the route keeps its OpenStreetMap line at the junctions, and the other roads come to it. Before, each junction
  went to the middle of its roads and could move the route by tens of metres. It is on in new corridor maps and new routes of the
  app (**keep the exact line at junctions** in the Route tab), and off in the maps that are already made: they do not change unless you
  turn it on and build from **network**. The log lists the places that are still more than 1 m away, and why
  ([details](docs/config-reference.md#the-exact-line-of-a-route)).
- The app marks on the map where a build went wrong: a red marker on each error of the log that names a point (a step in the
  carriageway, AI line points without asphalt, a route that cannot be joined), with the line, what it means, the warnings of the
  same road around it and **Show on map**. Network and `build_track.py --check` are marked too, and the other warnings can be shown
  with a box. Lines of the output that name a point can be clicked.
- `tools\selftest_route.py` checks it on an invented map (`maps/testbed/route.py`) without building it.
- Steps in the road are found early. After **Network** the app checks the slopes and junctions with the elevation model, without
  blocking, and says **This network will not build** with the size of the step, the road it joins and markers on the map.
  `rebuild.ps1` has a new step, `profiles` (after `widths`), that stops the chain there instead of at the end
  (`build_track.py --profiles`). The report of `kink` lines lists every place over the limit, not one per road, and says which
  road each one joins.
- `ROUNDABOUT_ISLANDS`: at the large roundabouts (`KEEP_ROUNDABOUTS`), the entry and the exit of each road go apart along their
  OpenStreetMap ramps, with an island between them: a kerb that a car can climb and paving, or paint where it is narrow. The signs, the
  give way, the AI line, the traffic and the starts use the ramp of their direction. `ROUNDABOUT_LANE` is the width of the ramps (4.5 m).
  It is on in new maps and off in the maps that are already made: they do not change unless you turn it on and build from **network**.
  `tools\selftest_islands.py` checks it on an invented map (`maps/testbed/islands.py`).
- **Measured tree heights** (`TREE_HEIGHTS`, on by default, Spain only): each tree takes the height the IGN LiDAR measured in its crown (`tools/canopy.py`, downloaded once per map); elsewhere the heights of `TREE_SIZES`.
- **Tree sizes** (`TREE_SIZES`, on by default): young, adult, large and huge trees by stands, up to a maximum height per
  species, one tree per lone canopy patch of the photo, and no trunk under the crown of a taller tree. `None` gives the
  old heights.
- **Leafy road edges** (`TREE_LUSH`, on by default): where the photo shows a wood along the road, a curtain of edge
  clumps, edge trees and understorey clumps, with no leaf over the asphalt below 5 m and nothing at junctions, tunnel
  mouths or in front of the signs. `None` turns it off.
- Biomes `pyrenees`, `spain_atlantic`, `spain_iberico`, `spain_dehesa`, `spain_southeast` and `sardinia_corsica`.
- Palms near houses and the coast in the southern biomes; `palmera` also works in `TREE_ZONES` and `TREE_ROWS`.
- Tree trunks are solid near the road (`TREE_COLLISION`, 10 m from the asphalt by default): the car hits trees of 4 m or
  more, and still goes through bushes. To get it in a map that is already made, build it again from **trees**.
- A logo: in the README, in the header and the browser tab of the app, and as the icon of `AssettoMapper.exe`.

### Changed
- Overpass downloads: a server that fails passes straight to the next one in `OVERPASS_URLS`. The wait (5, 10, 15, 30, 60 s; 6 rounds) comes
  only when every server has failed, before starting again with the first one.
- Photo downloads (`fetch_ortho.py`): the blocks that failed are tried again after 10 s instead of 60 s, in 5 more rounds instead of 3.
- The posts of `block_mesh` fences (`FENCES`) stop at the top of the mesh instead of 3 m above the ground.
- The building styles that belong to one country have it in their name: `castilian` is `spain_castile`, `rioja` is `spain_rioja`,
  `sierra` is `spain_mountains_central`, `whitewashed` is `spain_mediterranean` and `tuscan` is `italy_tuscan`. The old names work
  for one version, and `tools\migrate_config.py` rewrites them. They look the same, and neither way is the map out of date.
- **Vegetation remade**: new procedural models with branches and leaf masses in several forms (open, forest, young, old) instead
  of a ball on a stick, new pines, cork oak, willow, alder, birch, eucalyptus, cypress, hazel, palms and shrubs. The biomes use
  the new species and near-neutral tints.
- Biomes are proposed by areas that follow ranges and coasts, not rectangles. A map without `TREE_BIOME` and without
  `tree_weights()` may get another biome.
- Tree atlas: cells at the real proportion (up to 512 px wide), bushes in a second atlas.
- The sprite pack is smaller for what it holds (PNGs recompressed, nothing visible lost).

## [0.2.1] - 2026-12-14

Smoother bends, better water and roundabouts, and much faster builds of big maps. Configs work as before.

**To get the changes in a map that is already made**, build it again from **network** (`rebuild.ps1 <id> -From network`): its
roads may move slightly, and more in maps where `ROUTE` repeats roads of `INCLUDE`, or with `KEEP_ROUNDABOUTS`. Then check what
you placed by coordinates (starts, lay-bys, junctions, widths). To keep the roads where they are, build from **build**: the water, the
signs and the kerbs change, and the bends do not.

### Added
- **Delete in area** and **Restore in area** in the Roads tab of the app: drag a rectangle to exclude every segment of the
  config that touches it, or to bring excluded segments back. A click on a segment keeps or adds it before applying, and only
  `WAY_EXCLUDE` is written.
- Change the starts without building the map again: **Update starts in AC** in the Spawns & Layouts tab of the app, or
  `rebuild.ps1 <id> -From layouts` (about 2 minutes). It adds, moves, reverses, renames and deletes starts, and updates the
  default one, the AI loop and the traffic; the world files are not touched. The app says when only the starts changed
  after the last build and chooses that step, and still asks for a build when anything else changed. It works with maps that
  are already built.
- `tools\selftest_water.py` checks the water on an invented map (`maps/testbed/river.py`) without building it, and `tools\selftest_profiles.py` the
  grade lines on invented roads. `tools\selftest_curves.py` checks the centreline of the roads in the same way.

### Changed
- Long and medium bends are one continuous curve. Before, the road went straight from one OpenStreetMap point to the next,
  with a small corner at each point. Straights stay straight, also inside a bend if OSM has no points for 150 m. The ends of
  the roads stay on their junctions, a road that is cut at a junction goes on without a corner, and hairpins keep their
  radius (the old line cut their inside).
  **The roads of every map move slightly the next time its network is made** (95 % of the OSM points stay within 0.6 m of the
  road; lone street corners are cut by up to 5 m). A `network.json` that is already made stays valid and changes nothing until
  you run **Network** again. After that, build the map from there (`rebuild.ps1 <id> -From network`): the textures, the trees
  and the villages follow the roads too. The app says that `network.json` changed after the last build. Check the points that
  you placed by coordinates on a road (starts, lay-bys).
- `MIN_RADIUS` no longer touches hairpins, only elbows. Before, it pulled in any hairpin tighter than the value: in one map
  two of them lost 30 m of road and ended with a radius of 3 m.
- The red and white kerb of the large roundabouts has collision: a car climbs it with a bump and can cross the island.
  Before, the car went through it. Its sides are now slopes, and its meshes are `1KERB_roundabout_*` with a `KERB` surface
  in `surfaces.ini`. On a part of the ring with no carriageway beside it, the kerb now follows the ground: before, it could
  float above it. It applies when a map is built again.
- **full** (`rebuild.ps1 -Full`) runs the whole chain, from the downloads: before, it started at `network` and skipped
  them. What is already downloaded is kept, the elevation too if it is of the same window. It needs internet when
  something is missing (new cadastre cells, `boundaries.json` in an old map), and a download that fails stops the chain.
  Maps with invented data (`testbed`) download nothing, as before. If such a chain stops at `network`, continuing runs it again
  (**Continue with the full chain…** in the app, `-Full` in the log), so the downloads are not skipped.
- In the app, **full** comes ticked until the map is built for the first time, and **Generate…** warns when the chain
  would not download the horizon or the cadastre that the config needs. Opening another map sets **from** and **full**
  again.
- A change of `config.py` that you undo no longer makes the app ask for a new build (maps built from this version on).
- The app and the docs call a piece of road from OpenStreetMap a «segment» instead of a «way» (**Exclude this segment**,
  **Add these segments to WAY_INCLUDE**…). The options and their ids do not change: `WAY_INCLUDE` and `WAY_EXCLUDE` still take
  OSM way ids.

### Fixed
- The **terrain** step no longer runs out of memory on huge maps (`Unable to allocate … MiB` in `terrain_tex.py`). Its 10
  processes share one copy of the elevation instead of loading one each, and reserve less memory. The textures do not change.
- A map with the AI line on and no AI loop is stopped at the start, with what to do: before, it was built whole and failed
  at the end with a Python error. `rebuild.ps1` says `Cannot build: …` before any download, **Generate…** in the app shows
  it, and `build_track.py` checks it too (not with `--check`). A chain with no start in `LAYOUTS` stops there as well,
  instead of failing when it gets to the build.
- The app keeps the centre and zoom of the map when an edit reloads it (adding or removing a road, links, starts,
  vegetation zones and crop parcels). The map is framed only when you open another map, create one or change its window.
- A road that comes both from `ROUTE` and from `INCLUDE`, `WAY_INCLUDE` or `LINKS` is loaded once. Before, every vertex of the
  repeated stretch became a false junction, and merging them moved the road (up to 245 m in one map) and lost its bridges.
  `network.py` says how many segments were repeated (`route: 2319 segments already in INCLUDE, counted once`). The
  stretch keeps its `INCLUDE` name, and `SEGMENT` does not remove or cut what the route uses.
  **The roads of maps with repeated stretches move when their network is made again**: anything placed by coordinates
  (starts, junctions, widths) may end up a few metres off. The other maps do not change.
- With `KEEP_ROUNDABOUTS`, a large roundabout whose accesses are close together keeps its whole ring. Before, its junctions
  were merged and the ring was lost or pulled out of place, sometimes with a step in the road that stopped the build.
  Each road now has a single access: the entry and exit ramps that OSM draws around a splitter island become one road.
  `network.py` lists the roundabouts it keeps, with their radius and accesses. **Maps with `KEEP_ROUNDABOUTS` may change
  around their large roundabouts when their network is made again**; small roundabouts and maps without the option do not.
- `relayout.py` deletes the files of the starts that are no longer in the config (they stayed in Content Manager), keeps the
  water of lakes and rivers in `ext_config.ini`, removes `traffic.json` when `TRAFFIC` is turned off, and says what is wrong,
  before touching any file, when the map is not built, its roads changed, or there are no starts.
- Wide rivers go down downstream, with no steps. OSM draws them as several areas, and each one was a flat sheet at its mean
  height, with a jump (7 m in one map) and bare ground at the joints. Those with a fall of more than 10 m were left out; now
  they are drawn too. The jump of a dam stays, and a river that reaches a lake ends at its level. The build log lists each
  river with its fall, and the jumps left.
- The water goes on under the bridges: rivers and lakes had a strip of ground across them, 7 m wider than the road on each side.
  The piers now reach the bed.
  **Both change when a map is built again**: maps with river areas (`natural=water` with `water=river`, `stream` or
  `canal`), and maps with a bridge over a river, stream or lake. Lakes and rivers without a bridge over them do not change,
  except that the narrow ribbon of a river is no longer drawn under the water of a lake.
- Big lakes and reservoirs, the ones with islands, and stretches of wide rivers have water. OSM stores them as a relation,
  which was not read: only the ribbon of the river was there, over the photo of the water. Islands keep their ground and
  their trees. A reservoir has its water where the elevation model has it (the same as in the photo), and the part of its
  outline that is dry that day stays as ground. The rivers that reach it end at its level.
  **It applies when a map is built again, from build on** (`rebuild.ps1 <id> -From build`). That build downloads
  `data/osm/water_areas.json` once; without a connection it says so in the log and goes on without those lakes. Nothing else
  needs to be downloaded again, and maps without such water do not change. The app does not say that a map needs it.
- Orchards that OSM stores as a relation are planted in maps downloaded from this version on: before, they came without their
  outline. A map already downloaded needs `data/osm/osm.json` deleted and downloaded again.
- A long wide river that crosses the map at a slant no longer holds up the build for an hour or takes several GB of memory:
  the water is worked out only near its outlines, not over the whole box around them. The result is the same.
- The grade line of a long road takes less than a second: one of 67 km took half an hour, and 3 of about 30 km, 25 minutes
  (`tools/gradeline.py`). The heights are the same.
- Sinking the terrain under the lakes and rivers no longer takes most of 20 minutes in a very big window (62,000 terrain
  tiles, 223 lakes and 141 rivers in one map): the box of each one is worked out once, not for every tile. The result is
  the same.
- The build no longer runs out of memory in a very big window (a corridor map tens of km across) when it removes the trees
  inside houses: the mask of the houses now grows with what is built, not with the window. The result is the same.
- Excluding a segment from the app when `WAY_EXCLUDE` is an empty `set()` keeps it a set.
- Large roundabouts with many accesses no longer get a step (up to 18 cm in a test) where the two halves of the ring meet.
- The advance signs of roundabouts no longer draw their arrows and names on top of each other. A roundabout could take the
  place of another one kilometres away, and where the roads go through it as a plain junction all its arms pointed the same
  way.
- The arrows of an advance sign no longer merge with each other or with the stem. Arms closer than 38° (28° on a
  roundabout sign), or than 28° to the stem, are opened that far, keeping their order and each on its side.
- On every advance sign, names that would cover each other, an arrow, the ring or the stem move to another side of their
  arrow, which grows if needed. Signs with their arms apart and nothing overlapping do not change. **Maps with direction
  signs change when they are built again.** `tools\selftest_signs.py` checks it on invented roads.

## [0.2.0] - 2026-12-12

The mapper is now used through a local web app. Scripts and configs work as before.

### Added
- **The app** (`AssettoMapper.exe`, or `tools\gui.ps1`; code in `tools/gui/`), described in [docs/gui.md](docs/gui.md):
  - create a map by drawing a rectangle or clicking a road from A to B; a step bar says what comes next and runs the
    downloads;
  - choose roads, links, route points, starts and the AI loop on the map;
  - the basic options under plain names (**General**) and all the others (**Advanced config**). Saving rewrites only the
    plain values that changed: comments and code in `config.py` stay as they are;
  - vegetation zones, crop parcels, road widths and the towns of the direction signs, drawn on the map; species preview,
    shaded relief and the review tools with their pictures;
  - build with the options of `rebuild.ps1`, a picture of the map that fills in meanwhile, and **Continue from …** after a
    failure;
  - a change of window keeps the downloads that still fit, and moves the rest to `_old/`;
  - open the folder of a map, or send the map to the Recycle Bin.
- Vegetation biomes (`tools/biomes.py`): `TREE_BIOME` chooses the species, their tints for `SEASON` and their weights by
  altitude, slope aspect and OSM leaf type (`spain_interior`, `spain_gredos`, `spain_guadarrama`, `spain_rioja`,
  `spain_mediterranean`, `italy_tuscan`, `generic_mountains`, `generic`). `TREE_ZONES` adds weight to a species inside a polygon.
  `new_map.py` writes the biome proposed for the place (`--biome` chooses another). A config with its own `tree_weights()`
  keeps it. See [config-reference.md](docs/config-reference.md#biomes).
- Orchards (`tools/crops.py`): `CROPS = "auto"` plants the olive, almond, fruit, citrus and avocado orchards of OSM with a
  tree on each crown seen in the photo. `CROP_ZONES` draws parcels by hand. On in new maps; maps without the option do not
  change. See [config-reference.md](docs/config-reference.md#crops).
- `VINEYARDS = "auto"` (new maps): vine rows only where OSM has vineyard plots near the roads, with `max_z` taken from their
  height. `dict(...)` forces the vineyard (`max_z` can now be left out); `None` / `False` turns it off.
- `ROUTE["main_roads"]`: the path does not leave the main road for a parallel street. Off by default; on in corridor maps
  made in the app.
- `trees.py --preview`: placement and species only, in seconds, to `out/trees_preview.png`.
- `direction_signs.py --json` and `--towns`.

### Changed

**These change existing maps when they are rebuilt:**
- Direction signs: a road that goes on in reality past the end of the network is a branch towards the towns it leads to.
  A junction of three or more roads gets signs when two of its branches have a destination (before: three).
- Wide rivers have no trees in the middle: only within `WATER["tree_margin"]` (4 m) of a bank. Rivers up to 8 m wide are
  as before.
- `SEASON = "summer"`: the vine rows are green (they were always autumn red).
- A `LOOP` stretch takes, among the roads of that name, the one nearest to its two points (before: the last one).

**Other changes:**
- New maps (`new_map.py`) start with `SEASON = "summer"`. Maps without `SEASON` stay in autumn.
- `network.py` stores in `network.json` a fingerprint of the road options it used, and stops with a clear message when the
  config selects no roads.
- `road_widths.py` keeps the previous `widths.json` as `widths.json.bak` when it changes.
- `rebuild.ps1` writes the planned steps in its log (`Steps: …`), and with `CROPS` also redoes the vineyard from `trees`.
- `fetch_osm.py` says the server, the reason and the wait of each retry, drops a server that answers banned / 403, and also
  asks for orchards and farmland mapped as relations (new downloads only). `fetch_ortho.py` says which block failed and why.
- `trees.py` names the data a map still lacks instead of ending in a traceback.
- The release assets are still those of 0.1.0.

### Fixed
- `trees.py`: the forest patches of OSM are tested only in their bounding box: the same trees, in seconds instead of
  minutes on large maps.
- `vineyards.py` needed more than 16 GB of memory on very large windows; it now only works on the strip next to the roads.
  The output is identical.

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

[Unreleased]: https://github.com/draulpozas/assettomapper/compare/v0.3.3...HEAD
[0.3.3]: https://github.com/draulpozas/assettomapper/compare/v0.3.2...v0.3.3
[0.3.2]: https://github.com/draulpozas/assettomapper/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/draulpozas/assettomapper/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/draulpozas/assettomapper/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/draulpozas/assettomapper/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/draulpozas/assettomapper/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/draulpozas/assettomapper/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/draulpozas/assettomapper/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/draulpozas/assettomapper/releases/tag/v0.1.0
