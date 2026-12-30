# Config reference

Each map has one `maps/<id>/config.py`, a plain Python file read by `tools/mapcfg.py`. A new map starts as a copy of
`maps/_template/config.py`, which already has every required option and sensible values for the optional ones.
`maps/testbed/config.py` is a small, complete example. The GUI ([gui.md](gui.md)) shows these same options, under the same names, in
**Advanced config**; the basic ones are in **General** under plain names.

Rules for all options:

- **Positions are UTM coordinates in the map's CRS**, `(x, y)` in metres. Never use network node ids: they change
  every time `network.py` runs. A few options use *local* metres from the SW corner of the window; they are marked.
- **Roads are named by their stroke name**: the value given in `INCLUDE` (usually the OSM ref, such as `"M-604"`).
- An optional option that is missing takes the default in the tables. `None` turns off a layer that is on by default.
- Options renamed in a new version still work for one version, with a note in the log.
  `tools\migrate_config.py --map <id>` rewrites them (see [install.md](install.md#updating)).

## Required

These have no default. The template sets all of them.

| Option | Example | What |
|---|---|---|
| `TRACK_ID` | `"my_valley"` | folder of the track in `content/tracks/`; lower case, no spaces |
| `TRACK_NAME` | `"My valley"` | name in Content Manager |
| `TRACK_NAME_SHORT` | `"My valley"` | short name (CM, HUD) |
| `COUNTRY`, `CITY` | `"Spain"`, `"Rascafría"` | `ui_track.json` fields |
| `TAGS` | `["freeroam", "mountain"]` | CM tags |
| `CRS` | `"EPSG:25830"` | projected CRS of the map (UTM; `new_map.py` picks it from the longitude, or takes the one its country fixes in [`country.json`](../countries/README.md#new-maps): EPSG:25830 for all of Spain, the only zone of the IGN elevation service) |
| `WINDOW` | `dict(x0=430000, y0=4515000, w=10000, h=8000)` | SW corner and size in m (CRS units). All four **in whole km** (multiples of 1000): `new_map.py` makes them so; keep it when editing by hand, or the build stops with `meshes outside the track's terrain` |
| `INCLUDE` | `{"M-604": "M-604"}` | OSM `ref` → stroke name. Two refs with the same name are joined into one road |
| `MARKINGS` | `{"M-611": (False, True)}` | `(edge lines, centre line)` per road; roads not listed: `(True, True)` |
| `LAYOUTS` | see [Game](#game-starts-ai-traffic) | start points |
| `DEFAULT_LAYOUT` | `"village"` | the layout at the root of the track (CM needs one) |
| `LOOP_DESC`, `EXTRA_DESC` | `""`, `"the local roads"` | pieces of the description text in `ui_track.json` |

## Identity and credits

| Option | Default | What |
|---|---|---|
| `DATA_CREDITS` | `None` = from the sources | data credits appended to the track description and written at the foot of the reference map. `None`: "© OpenStreetMap contributors (ODbL)" plus the credits of `DEM_SOURCE`, `ORTHO` and the cadastre (`credit=` in your own `ORTHO` / `CATASTRO_SOURCE` entries). A text replaces it whole: always include "© OpenStreetMap contributors" (see [licensing.md](licensing.md)) |
| `UI_LANG` | `"en"` | language of the sentences the build adds to the description in `ui_track.json` (km of road, AI loop, traffic, A→B stretch, asset credits): `"en"` or `"es"`. Use the language of your own texts (`desc` of the starts, `LOOP_DESC`, `EXTRA_DESC`) |

## Road network (`network.py`)

| Option | Default | What |
|---|---|---|
| `WAY_INCLUDE` | `{}` | name → list of OSM way ids. Roads without a ref, and village streets that link a road to the main one. An entry can be `(id, (x, y), (x, y))` to keep only the stretch of that segment between two UTM points |
| `WAY_EXCLUDE` | `()` | OSM way ids left out (e.g. one carriageway of a dual road) |
| `X_CUT` | `{}` | ref → maximum local x: cut a road before the window edge |
| `CUT` | `{}` | ref → `dict(x0=, x1=, y0=, y1=)` in local m (any of the keys): box the road is trimmed to |
| `SEGMENT` | `{}` | stroke → `[(x, y) start, (x, y) waypoints…, (x, y) end]`: keep only that stretch. Cut ends become map ends with a turning pad; an end on a junction or at the real end of the road is not cut |
| `ROUTE` | `None` | `dict(points=[(x, y)…], prefer=[refs], pad_end=True, pad_start=False, split_refs=False, main_roads=False, exact=False)`: find the path through OSM between the points, respecting one-way roads, preferring `prefer` refs and through-town streets. `main_roads=True`: main roads are not penalised, so the path does not leave them for a parallel street (and takes a bypass instead of the town centre); maps made with the GUI have it. `exact=True`: the junctions do not move the route, see [The exact line of a route](#the-exact-line-of-a-route). `split_refs=True`: one stroke per ref (needed when the route closes on itself) The stretches take the name of their OSM `ref` (or of the `prefer` ref being followed); one without a `ref` is called `ruta`: run `network.py` to see the names, they are the `road` of `LAYOUTS` and `LOOP`. A stretch that is also in `INCLUDE` or `WAY_INCLUDE` counts once and keeps the name given there; `SEGMENT` never removes a stretch of the route. Put the points on the road, not beside it: a point off the route causes the warning `passes again where it already went`. Example: [new-map.md](new-map.md#example-a-corridor-map-with-route-and-a-timed-layout) |
| `LINKS` | `{}` | name → `[(x, y)…]` or `dict(points=[…], pad=True)`: links without a code in area maps; the shortest OSM path through the points is added with that name. `pad=True`: the last point is a road end with a turning pad |
| `TRANSITION_AUTO` | `False` (template: `True`) | where the route passes from road A to road B at an OSM junction, draw a 40 m **stub** of the road that carries on (with a turning pad and barrier) or merge A and B into one **curve**, by the turn angle. Log: `transition A -> B (UTM …)` |
| `TRANSITIONS` | `[]` | `[dict(at=(x, y), mode="stub"\|"merge"\|"none", len=m, radius=m)]`: force the transition within 40 m of a point |
| `TRANSITION_STUB` | `40.0` | m of the stub |
| `KEEP_ROUNDABOUTS` | `False` (template: `True`) | keep large OSM roundabouts (`ROUNDABOUT_MIN_R` or more) as whole rings on their OSM line, with one access per road: the entry and the exit that OSM draws around a splitter island become a single road. `network.py` lists them with their radius and accesses |
| `ROUNDABOUT_MIN_R` | `18.0` | m: rings at least this big get an island with a mountable kerb with collision, shrubs, signs and give-way markings (`roundabouts.py`); smaller ones become a plain junction |
| `ROUNDABOUT_ISLANDS` | `False` (template: `True`) | with `KEEP_ROUNDABOUTS`, the entry and the exit of each access go apart, along the two ramps that OSM draws, with an island between them: a kerb that a car can climb and reddish paving, or only paint where it would be under 1.5 m wide. An access without its two ramps in the network stays as a single road. It changes `network.json`: build from `network` ([how it is built](ac-csp-notes.md#junction-surfaces)) |
| `ROUNDABOUT_LANE` | `4.5` | m: width of those entries and exits. Where they leave the road each one is half of it, and the width changes little by little |
| `ROUNDABOUT_MARKS` | `True` | the island, signs and markings of the big roundabouts |
| `TRIANGLE_MAX` | `0.0` (template: `100.0`) | m: OSM triangle junctions up to this size become one node |
| `PRUNE_WAY_SPURS` | `False` (template: `True`) | drop dead-end branches of the `WAY_INCLUDE` roads |
| `PRUNE_CUT_STUBS` | `False` (template: `True`) | drop the leftovers after a `CUT` trim |
| `MIN_RADIUS` | `0.0` | m: smooth elbows tighter than this (street corners, not hairpins); 0 = no |
| `TURN_PAD` | `6.0` | m the turning pad at a road end sticks out of the carriageway |
| `GRADE_SEP_REMOVE` | `[]` | `[(x, y)]`: cancel an automatic grade separation (one road raised over another) near those points |
| `SYNTH_ROADS`, `SYNTH_TERRAIN` | `None` | invented roads and smoothed terrain for test maps (`tools/synth_roads.py`) |
| `CHM_SYNTH` | `None` | invented measured tree heights for test maps made by `tools/synth_map.py`: `dict(shift=(dx, dy), tunnels=[(x0, y0, x1, y1)], clearings=[...])` in UTM. Writes `data/canopy/chm.*` from the invented woods, moved by `shift` (as the real data is off the photo); `tunnels` are 16 m crowns over the road (also painted on the photo), `clearings` are painted on the photo only |

### The exact line of a route

Without `exact`, a junction goes to the middle of the roads that meet there, and the route bends to pass through it: by metres in most
places, by tens of metres in some. With `ROUTE = dict(…, exact=True)` the route stays on its OpenStreetMap line and the other roads come to
it. It is off by default, so a map that is already made does not change. Corridor maps and new routes made in the app have it on
(**keep the exact line at junctions** in the Route tab).

- **What exact means**: the route is less than 1 m from the line of OSM once that line is smoothed like any other road, without
  junctions. It is not compared with the straight lines between the OSM points: the smoothing leaves them on purpose in corners and
  long bends (0.5–3 % of the route is over 1 m from them, up to a few metres in lone street corners). The log counts those places separately.
- **Other roads** end on the route at the point where OSM has them. Roads that join it less than 15 m
  apart share one junction, but each keeps its own end. A triangle leaves one branch on the route. A junction of other roads less than 22 m from
  the route is taken to it: the two junctions would not fit. A junction whose roads already touch the route does not move.
- **Heights**: the grade line of the route is solved first and the other roads adapt to it, whatever their class.
- **Where the route still moves**, always with a line in the log (`exact route: … except N places over 1 m from it`): a small
  roundabout is crossed through its centre; the entry and the exit of a large one (`KEEP_ROUNDABOUTS`) become a single access (with `ROUNDABOUT_ISLANDS` the asphalt does follow both); a corner
  tighter than `MIN_RADIUS` opens; and `TRANSITIONS` with `mode="merge"` draws the curve that you ask for. `TRANSITION_AUTO`
  does not merge two roads of the route.
- **`split_refs`**: if the name changes at a junction or a turn, the cut goes to the next straight, about 50 m after it. The signs treat both
  parts as one road and show the name that the road has after the junction.
- A waypoint beside the route that makes it go and come back (less than 300 m), or round a small loop (less than 150 m), is ignored: `route:
  detour of N m left out`.

## Corridor mode and background

| Option | Default | What |
|---|---|---|
| `CORRIDOR` | `None` (area map) | `dict(detail=500, mid=1500, far_px=256, wall=None, cut=None)`: full detail up to `detail` m from the roads, medium up to `mid` m, cheap background beyond (photo at `far_px` px/km, 40 m terrain, no trees or houses); `wall` = m of an invisible wall. With `HORIZON` on, the terrain ends at `cut` m from the roads (`None` = at `mid`; `False` = keep the whole window): the photo beyond is not downloaded and the horizon ring starts there, with no water, power lines or ground to drive on. The cut is never closer than 700 m, `detail`, `wall`, `BUILDINGS_MAX_DIST` or the `dist` of `TREES_FAR` |
| `HORIZON` | `None` | `dict(km=15, res=50.0, px=128)`: a ring of low-resolution relief and photo around the terrain, for views from passes. It needs an elevation source with `horizon`: of the built-in ones, `"ign"` and `"rgealti"` (and `"auto"` with them). It also fills the window beyond the `cut` of `CORRIDOR`. Run `tools\horizon.py` after `network.py` |
| `TREES_FAR` | `None` | `dict(dist=2000, dens=1/1000)`: sparse trees on far canopy up to `dist` m (otherwise trees stop ~650 m from the roads) |

## Data sources

See [data-sources.md](data-sources.md).

| Option | Default | What |
|---|---|---|
| `DEM_SOURCE` | `"ign"` | `"auto"` = the source of each country on its side of the border ([how](data-sources.md#a-map-that-crosses-a-border)); `"ign"` (Spain, 5 m), `"tinitaly"` (Italy, 10 m), `"swiss+tinitaly"`, `"rgealti"` (France, 5 m), any other elevation source of `countries/`, or a `dict` with the fields of your own ([adding a source](data-sources.md#adding-a-source)). It also decides whether there is relief for `HORIZON` and heights for `TREE_HEIGHTS` |
| `ORTHO` | `None` = `"pnoa"` | `"auto"` = the photo of each country on its side of the border ([how](data-sources.md#a-map-that-crosses-a-border)); name of an orthophoto source of `countries/` (`"pnoa"`, `"toscana"`, `"swissimage"`… [list](data-sources.md#orthophoto-ortho)); `dict(url=, layer=, version=, crs=, credit=)` for any WMS (`credit`: its attribution in the data credits); a list of them (`dict(source=name)` for one with a name) with `where=` / `match=True` to mix sources by zone |
| `DESHADOW` | `False` | remove the relief shading baked into the orthophoto (dark north slopes) |
| `OVERPASS_URLS` | `None` = built-in list | Overpass servers to use |
| `BUILDINGS_SOURCE` | `"osm"` | `"catastro"` = building footprints from a cadastre (`fetch_buildings.py`) |
| `CATASTRO_SOURCE` | `"dgc"` | `"dgc"`, `"araba"`, `"navarra"`, any other buildings source of `countries/`, `dict(name=, url=, layer=, credit=)`, or a list; `(source, "OSM boundary name")` limits a source to that area |
| `CATASTRO_AREAS` | `None` | `[(x0, y0, x1, y1)]` UTM boxes: cadastre only there, OSM elsewhere |
| `CATASTRO_NEAR_ROADS` | `False` | with `CATASTRO_AREAS`, also the cells near the roads |
| `BUILDINGS_MAX_DIST` | `200.0` | m from the roads within which cadastre buildings are downloaded and used; in corridor mode it also extends the houses beyond `detail` |
| `SEA_DEPTH` | `dict(coast=1.0, slope=0.04, max=40.0)` | generated sea floor (IGN and TINITALY): depth at the coast (m), descent per m from the coast, maximum depth |
| `SEA_MARGIN` | `6000.0` | m of sea drawn beyond the window |
| `SEA_PX` | `256` | px/km of orthophoto blocks that are all sea |

## Carriageway: widths and markings

| Option | Default | What |
|---|---|---|
| `ROAD_WIDTHS` | `True` | use `widths.json` (measured by `road_widths.py`); `False` = width of the road class |
| `WIDTH_OVERRIDES` | `[]` | `[dict(road=, frm=(x, y), to=(x, y), width=m or None)]`: fixed width on a stretch (kept when re-measuring) |
| `SURFACE_OVERRIDES` | `[]` | `[dict(road=, frm=(x, y), to=(x, y), level=0 to 6, or None for the default)]`: bumpiness of a stretch between two UTM points of one road. The levels, and the default of each road, are [below](#bumpiness-levels) |
| `ROAD_AGE` | `None` | age of the asphalt, from `0` (new: dark, fine) to `1` (old: light grey, exposed coarse aggregate). `None`: each road gets a random age that does not change along it, and is the same on every rebuild (it comes from the map id and the road's name, so it changes only if the road is renamed or merged with another: fix it then with `AGE_OVERRIDES`). Where the bumpiness level is 4 or more the random age is at least 0.4: bad asphalt is not new, but old asphalt can be in good condition. A number gives every road that age. The texture is one of three: new, middle and old |
| `AGE_OVERRIDES` | `[]` | `[dict(road=, frm=(x, y), to=(x, y), age=0 to 1)]`: age of the asphalt of a stretch between two UTM points of one road, as `SURFACE_OVERRIDES` does for the bumpiness; it beats `ROAD_AGE` and the level rule. The change of texture is sharp, like a resurfaced stretch. `age="fresh"` is asphalt just laid, darker than new. With `lane="left"` or `lane="right"` (as seen going from `frm` to `to`) it changes one lane only; with two, one per lane, each lane starts and ends where you want. The whole width is visual only; a lane follows the rules of the [resurfaced stretches](#resurfaced-stretches): newer asphalt than that of the road has no potholes, cracks or patches. `RESURFACED` puts nothing where this option sets the age |
| `RESURFACED` | `1.0` | stretches with asphalt of another age along the roads of level 1 to 4 ([below](#resurfaced-stretches)): `0` = none, `1` = the usual ones, `2` = twice as many |
| `ROAD_ROUGHNESS` | `1.0` | how rough the asphalt grain is: the relief of its normal map (the same for every age) and the contrast of its stones, and the tiny bumps and vibration the car feels on `ROAD` (`SIN_HEIGHT` and `VIBRATION_GAIN` of `surfaces.ini`, which scale with it). `0` = glass; above `1.5` it is coarse |
| `WIDTH_CLAMP` | `None` | `(min, max)`: limit the measurement to that factor of the class width, e.g. `(0.75, 1.15)` where light shoulders or tracks read as asphalt |
| `EDGE_RANGES` | `{}` | ref → `[(s_from, s_to)]` (m along the road): edge lines only on those stretches |
| `CENTER_MIN_WIDTH` | `6.0` | m: roads not listed in `MARKINGS` / `CENTER_RANGES` get a centre line where the carriageway is at least this wide; narrower stretches only where OSM has `lane_markings=yes`. Edge lines are always drawn unless `MARKINGS` says otherwise |
| `SIDE_FOLLOW` | `True` | terrain beside the road keeps the natural slope: only the height difference between the road and the natural ground at the end of the verge fades out (14–50 m). `False` = old behaviour, a blend with the horizontal plane of the road level (flat ledge on hillsides) |
| `CENTER_RANGES` | `{}` | ref → `[((x, y), (x, y))]`: centre line only between those points |

### Bumpiness levels

| Level | Road | Undulation (RMS) | Ruts | Sunken edge | Potholes per km |
|---|---|---|---|---|---|
| 0 | perfectly smooth | 0 | 0 | 0 | 0 |
| 1 | good | 4 mm | 4 mm | 0 | 0.4 |
| 2 | normal | 7 mm | 7 mm | 12 mm | 2.5 |
| 3 | worn | 10 mm | 5 mm | 25 mm | 7 |
| 4 | bad | 15 mm | 9 mm | 35 mm | 14 |
| 5 | very bad | 24 mm | 16 mm | 50 mm | 40 |
| 6 | barely drivable | 34 mm | 24 mm | 80 mm | 130 |

From level 4 on there is also a chop of short waves (3–6 m). Cracks, patches and crack sealing follow the level. On levels
5 and 6 the potholes are larger and deeper (up to 6.5 and 9.5 cm), with broken rims and gravel, and the asphalt is washed out
and peeling, also over the road markings. The edge and centre lines are worn on level 5 and missing on level 6, whatever
`MARKINGS` says; STOP and give-way markings stay. There are no cat's eyes from level 4 on.

A road without an override gets its level from its class and the width of its carriageway (also a width of `WIDTH_OVERRIDES`):

| Class | < 5.5 m | 5.5–6.5 m | 6.5–8 m | ≥ 8 m |
|---|---|---|---|---|
| primary (also motorway and trunk) | 2 | 1 | 1 | 0 |
| secondary | 3 | 2 | 2 | 1 |
| tertiary (also unclassified) | 3 | 3 | 2 | 2 |

The level changes over 30 m, and the irregularities fade out from 75 to 45 m before a junction or a map end, whatever the level.

### Resurfaced stretches

Roads of bumpiness level 1 to 4 have stretches with asphalt of another age (`RESURFACED`), of three kinds: both lanes start and end
together; both are resurfaced, but each one starts and ends 10 to 80 m from the other; or one lane only. Levels 0, 5 and 6 have none.

| Level | Length with another asphalt | Of it, one lane only |
|---|---|---|
| 1 | 5 % | 20 % |
| 2 | 12 % | 35 % |
| 3 | 20 % | 50 % |
| 4 | 12 % | 60 % |

- They are 150 to 800 m long on both lanes and 40 to 300 m on one. Where the road is narrower than 5.5 m, always the whole width.
- There are none less than 75 m from a junction or a map end, on bridges, in tunnels, or where `AGE_OVERRIDES` sets the age. A
  road with many junctions has fewer, because the long ones do not fit.
- They are the same on every build.
- Asphalt newer than that of the road has no potholes, cracks or patches (on one lane, only that lane loses them); older asphalt
  keeps them. The undulation, the ruts and the sunken edge are those of the level of the road in both, so there is no step between lanes.
- To choose one by hand, use `AGE_OVERRIDES` with `lane=`:

```python
AGE_OVERRIDES = [
    dict(road="M-501", frm=(x1, y1), to=(x2, y2), age="fresh", lane="right"),     # one lane...
    dict(road="M-501", frm=(x3, y3), to=(x4, y4), age="fresh", lane="left"),      # ...and the other, a bit further on
]
```

## Structures, slopes and water (on by default)

| Option | Default | What |
|---|---|---|
| `STRUCTURES` | `[]` | bridges and tunnels come from OSM tags. Entries: `dict(at=(x, y), kind="none")` removes one; `dict(at=, kind="viaduct", style="stone")` forces type/style; `dict(start=, end=, kind="tunnel")` adds one. `None` = no structures. Kinds: `culvert`, `bridge`, `viaduct`, `tunnel`, `open`, `gallery`, `cbridge`. A bridge that crosses OSM water (a lake or wide-river outline of 400 m² or more, or a `waterway=river` / `canal` line) is never turned into a `culvert` for having little clearance on the DEM (many DEMs have no channel under a bridge); the log line says `over water (DEM has no channel)`. To undo it for one bridge: `dict(at=(x, y), kind="culvert")` |
| `BRIDGE_STYLE` | `"concrete"` | `"concrete"` or `"stone"` |
| `SLOPES` | `{}` (on) | cut and fill faces with their own texture: `dict(slope=1.1, rock=1.6, reach=40, moved=1.0, earth="Ground109", rock_tex="Rock058")` or `None`. Old name: `TALUD` |
| `WALLS` | `{}` (on) | retaining and supporting walls where the DEM is near-vertical by the road: `dict(auto=True, rise=3.0, min_len=20, style="stone", add=[dict(start=, end=, side="up"\|"down")], remove=[(x, y)])` or `None` |
| `ROCKS` | `{}` (on) | bare rock, found in the relief, the photo and OSM (`natural=bare_rock`, `scree`, `cliff`); plan in `out/rock.png`. `dict(ground=True, faces=True, relief=True, stones=1.0, kind="limestone")` or `None`. `ground`: large rock texture, in the colour of the photo, on rocky ground. `faces`: steep natural rock with its own texture seen from the side; next to the road it takes the place of an automatic wall of `WALLS` (those of `add` stay masonry). `relief`: from 12 m of the asphalt on, steep hillsides get the heights of the DEM without smoothing and the rock gets bumps, with a 5 m mesh near the road (at most 15 % more terrain vertices); the road does not change. `stones`: how many loose rocks (`1` = normal, `2` = twice as many, `0` = none), from 0.4 to 6 m, in groups around a large one, up to 300 m from a road (all of them in the first 80 m, then fewer; the small ones end at 120 m); those over 0.5 m less than 15 m from the asphalt have collision. `kind`: shape of the cracks and of the loose rocks, `"limestone"`, `"schist"` or `"granite"`. Nothing is put on viewpoints, car parks, houses, bridges and tunnels. After a change, rebuild from `terrain` |
| `WATER` | `{}` (on) | lakes, wide rivers (drawn as an area), rivers, streams and dams from OSM: `dict(lakes=True, rivers=True, stream_reach=400, min_lake=1500, tree_margin=4, rocks=1.0)` or `None`. `tree_margin`: trees stay in a river or stream only this close to a bank (m), so the middle of a wide river is clear (`trees.py`). `lakes` and `min_lake` (m²) also apply to wide rivers. `rocks`: how many round rocks (`tools/bank_rocks.py`) lie on the banks of rivers, streams, wide rivers and lakes (`1` = normal, `2` = twice as many, `0` = none): pebbles, cobbles and a few boulders from 0.3 to 1.8 m, lumpy and flattened, half of them just inside the water (raised so that they stick out) and half on the land up to 4 m from the bank, in groups, more of them the narrower the water (streams 2.5 times, rivers 1.5 times, lakes 1), with stony and bare stretches. Their colour is that of the rock of the map (`ROCKS`: the tint of the photo, the same material as the cliffs and the loose rocks), grey if `ROCKS = None`; those over 0.5 m less than 15 m from the asphalt have collision. Nothing is put near roads, bridges, houses, vineyards and viewpoints. After a change, rebuild from `terrain` |
| `POWER_LINES` | `dict(wood=0.4)` (on) | overhead power lines from OSM (`data/osm/power.json`): lattice towers by voltage, concrete, wood and steel poles, cables. `wood`: share (0-1) of the pole lines without `material` in OSM that are wooden; the rest are concrete (lines of 45 kV or more are always concrete). `None` = none |
| `STONE_GUARDRAILS` | `dict()` (on) | rows of old granite blocks instead of the metal guardrail, on narrow, worn roads above a large drop (mountain passes): `dict(width=6.5, level=2, drop=30, reach=60, min_len=200)` or `None` (metal everywhere). They only stand where there would be a guardrail, on each side by itself, where the carriageway is narrower than `width` m, its [bumpiness level](#bumpiness-levels) is `level` or more, and the natural terrain gets more than `drop` m below the edge of the road within `reach` m of it (30 m in 60 m: a hillside of 50 % on average), on stretches of `min_len` m or longer (gaps of up to 60 m are joined). The age of the asphalt does not count. To change one stretch, use `WIDTH_OVERRIDES` or `SURFACE_OVERRIDES`. No edge posts next to them |
| `BARRIERS` | `dict()` (on) | fences, low walls and walls beside the roads: `dict(osm=True, fill=True, house_dist=40.0, offset=3.0, reach=50.0)`. `osm`: the `barrier` lines of OpenStreetMap (`data/osm/barriers.json`) up to `reach` m from the road. `fill`: invented ones next to the houses whose front is 10 to `house_dist` m from the road, about `offset` m (±1) from the asphalt, with a gap in front of each house. `None` = neither; `FENCES` are still drawn. See [Fences and walls](#fences-and-walls) |
| `VIEWPOINTS` | `{}` (on) | drivable lay-bys on OSM car parks by the road (between two arms of a hairpin at different heights, in two levels with a wall): `dict(max_dist=25, min_area=30, max_area=2500, max_area_open=5000, add=[[(x, y)…]], remove=[(x, y)])` or `None`. Car parks of `min_area` to `max_area` m² everywhere; up to `max_area_open` m² outside built-up areas (not in `landuse=residential`, not near a place node, fewer than 8 buildings within 100 m) or with a `tourism=viewpoint` within 150 m |

## Signs

See [regions-and-signs.md](regions-and-signs.md).

| Option | Default | What |
|---|---|---|
| `SIGN_STYLE` | `"auto"` | signs of each point from the country of the OSM boundary that contains it: the region, or the national one where the country has no regions with a code (`data/osm/boundaries.json`); or one fixed country for the whole map: `"es"`, `"it"`, `"ch"`, `"fr"` or any other of [`countries/`](../countries/README.md). A country without signs of its own has the generic European ones |
| `SIGN_STYLE_DEFAULT` | `None` | with `SIGN_STYLE = "auto"`, the country whose signs are used at the points whose country is not known (at sea, or no boundary found). Not set: those points take the signs of the first point with a known country, or the generic European ones when there is none |
| `SIGN_VMAX` | `None` | country → maximum legal speed (km/h) on open road, for the curve warnings. Without it, 90 in every country: `{"ch": 80}`. It also counts for the countries that inherit the signs of that one |
| `SIGN_ATLAS_MAXH` | `None` = 8192 | px: maximum height of the sign atlas |
| `DIRECTION_TOWNS` | `None` | towns shown on direction signs besides the next town (choose with `direction_signs.py --candidates`) |
| `PASSES` | `{}` | road → pass name (or `(name, (x, y))`), for the reference map; a pass listed here always gets a pass sign |
| `PASS_SIGNS` | `dict()` (on) | `dict(climb=100, add=[dict(at=, name=, ele=)], remove=[(x, y)])` or `None` |
| `NARROWING_SIGNS` | `dict()` (on) | P-17 warning (narrowing of the carriageway) before each place where the road gets narrower: `dict(advance=500, min_drop=0.3)` or `None`. `advance`: m before the narrowing, along the road, in the direction in which it narrows (on the driver's right); `min_drop`: m of total width lost within 50 m for a sign. The width is the one of the map (measured on the orthophoto, class width or `WIDTH_OVERRIDES`); the narrowing is the same on both sides, so it is always the P-17 and never the P-17a / b. Not inside a town, not on a junction, and only where the road has `advance` m behind the narrowing. In every country |
| `SPEED_CAMERAS` | `dict()` (on) | warning signs before the speed cameras of OSM (`data/osm/speed_cameras.json`, downloaded by the build if missing): `dict(advance=1000, fixed=True, sections=True)` or `None`. `advance`: m before the camera, along the road, in each direction; `fixed`: S-991d with an R-301 of the OSM `maxspeed` (without it 90 on a primary road, 70 elsewhere) for each `highway=speed_camera`; `sections`: S-991a with an S-810 panel giving the length of the section, for each `enforcement=average_speed` relation, only in the direction from its `from` to its `to`. Only in the countries with `speed_camera_signs` in their `country.json` (Spain), outside towns, and only where the road has `advance` m behind the camera. The cameras themselves are not modelled |
| `REGION_AUTO` | on unless `REGION_SIGNS` is set | automatic region signs at every country / region / province border crossing |
| `REGION_MIN_RUN` | `400.0` | m the road must stay inside the new region for a sign |
| `REGION_SIGNS_REMOVE` | `None` | `[(x, y)]`: remove automatic region signs within 150 m |
| `REGION_PANELS` | `{}` | the map's own panels (district, wine route…): key → panel dict, in the format of the catalogue: `dict(style="eu", title="ITALIA")` ([styles](../countries/README.md#region-sign-panels)) |
| `REGION_SIGNS` | `[]` | placed by hand: `[dict(road=, at=(x, y), toward=(x, y), panel=key, after=m)]`; turns `REGION_AUTO` off |

## Vegetation and look

| Option | Default | What |
|---|---|---|
| `TREE_BIOME` | `None` = proposed for the place (template: the one `new_map.py` proposed) | vegetation biome of [`tools/biomes.py`](#biomes): which species grow, their tints for `SEASON`, and their weight by altitude, slope aspect and OSM leaf type. Ignored when the config has its own `tree_weights()` |
| `TREE_ZONES` | `[]` | special zones on top of the biome: `[dict(name=, species=, weight=1.0, poly=[(x, y) UTM…], z=(min m, max m) or None, aspect=0, edge=150, ramp=100)]`. Inside the polygon (soft border of `edge` m) the species gets `weight` × altitude band (ramps of `ramp` m at `min` and `max`; either can be `None`) × aspect factor (`aspect` > 0: `1 + aspect·shade`, more on north-facing slopes; < 0: more on the sunny side). A species not in the biome is taken from the catalogue. Changing the biome keeps the zones. Ignored with `tree_weights()` |
| `TREE_SPECIES` | `None` (required with `tree_weights()`) | species → `(sprite model, (r, g, b) tint, saturation, mean height m[, dict])`. Models are the folders in `assets/sprites/` (Poly Haven ones and `proc_*`). The optional dict changes `TREE_VARIATION` for that species. With a biome it replaces or adds species by name; with `tree_weights()` it is the whole table |
| `tree_weights(z, shade, smoothstep)` | none | your own function returning species → weight at altitude `z` (m) and `shade` (0 sunny side … 1 north-facing). It can take `forest=` (OSM forest patches by leaf type) and `xy=` (UTM) keyword arguments. If it exists it rules: `TREE_BIOME` and `TREE_ZONES` are ignored (the maps made before biomes keep theirs) |
| `TREE_VARIATION` | `None` (template: `dict()`) | per-tree variation: `dict(tints=3, bright=0.12, hue=0.05, wh=0.15, mirror=True, top=True, paired=True, max_variants=4)`. With the default `max_variants`, the procedural trees take 5 (two open ones and one of each other form) |
| `TREE_SIZES` | `dict()` (on) | tree sizes of the scattered trees: `dict(young=0.25, adult=0.45, large=0.23, huge=0.07, spacing=0.6)`. Each tree gets a class: young 0.3–0.7 of the species' mean height (young form), adult 0.8–1.15 and large 1.2–1.6 (open or forest form, by the canopy around), huge 1.6–2.1 (old form), never above the species' maximum (`HMAX` in [`tools/biomes.py`](#biomes); 2.1 × the mean if not listed, 1.4 × for shrubs). The shares change by stands: mature patches, young ones, and planted pine and poplar stands of one age; lone trees (dehesa) are more often large. A lone patch of canopy in the photo (20–300 m²) becomes one tree as wide as the patch. Then, from the tallest down, no trunk within `spacing` × the crown radius of a taller tree (young ones fit under it): a big tree replaces several. The mean height in `TREE_SPECIES` stays the mean. Orchards, tree lines and hedges keep their heights. `None`: the old heights (mean × 0.7–1.25) |
| `TREE_RIVERS` | `dict(reach=1.0)` (on) | riverside species next to fresh water (`tools/riverside.py`), also with `tree_weights()` and with `WATER = None`. The amount of trees does not change (it comes from the photo): only their species. Each tree becomes a riverside one with a probability that is highest at the shore and fades to 0 at the edge of a band: river 30 m (1), stream 12 m (0.9), intermittent stream or lagoon 6 m (0.4), lake 15 m (0.8), reservoir 8 m (0.2); nothing beside canals, irrigation ponds (also reservoirs, and water without a type, under 1 ha), sewage works, pools and salt water, nor 4 m or more above the water, nor within 150 m of the sea. The distance is to the shore: that of the outline in OSM or, without one, the line plus half the width of the river. Species, at the edge (about 6 m) and behind: inland Spain `sauce`, `aliso`, `borde_ribera` (bramble) / `chopo`, `fresno`; Mediterranean `taray`, `borde_ribera` (reeds), `matorral` / `chopo`, `fresno`, `frondosa`; Atlantic `aliso`, `sauce` / `fresno`, `avellano`, `roble`; mountains `sauce`, `aliso` / `abedul`, `abeto`; generic `sauce` / `chopo`, `frondosa`. They are more often large. The biomes keep only 3 % of the weight of their poplars away from the water (a `tree_weights()` of the map keeps its own). `reach` stretches the bands. `None`: the species of the biome everywhere, with its poplars in all the low ground |
| `TREE_HEIGHTS` | `dict()` | measured tree heights ([`tools/canopy.py`](#biomes)): the height of the vegetation of the IGN (normalised surface model `mdsn_v025`, 2.5 m, LiDAR; Spain only, with `DEM_SOURCE = "ign"` or `"auto"`, or a source of your own with `vegetation`). `trees.py` downloads it once into `data/canopy/` (or `tools\canopy.py`). Each scattered tree takes the highest point measured within half its crown, up to the cap of its species, and its size class and form follow; the data is first moved onto the photo, block by block (up to 7.5 m). Where the data sees no tree (under 2 m) or has none, and outside Spain, the tree keeps the height of `TREE_SIZES` (a line in the log says so). Only with `TREE_SIZES` on. `None`: off |
| `TREE_LUSH` | `dict()` (on: `dict(edge=1.0, over=5.0, density=1.0, roof=1.0)`) | leafy road edges ([`tools/lush.py`](#biomes)). Where the photo shows wood next to the road (mean cover over 50 % in the first 12 m from the asphalt, per side, in runs of 20 m or more; not on bridges nor in tunnels): two rows of edge clumps (`proc_borde_*`, chosen by the wood: pine, Mediterranean, riverside or Atlantic) along the road, the first at 1–2.5 m from the asphalt and 0.5–2 m tall, the second at 3–6 m and 2–4 m tall; trees from 2.5 m (trunk); and clumps up to 25 m inside. Nothing of it within 15 m of a junction, 25 m of a tunnel mouth, nor in the 60 m in front of a sign. Every tree within 40 m of the asphalt keeps its leaves at least 0.5 m from it below `over` m (turned, lowered or removed; checked with the crown profile of its sprite); above, crowns may cover the road (`over=None`: never). `roof` (1.0; 0 = none; `over=None` also turns it off): branches that close over the road from `over` + 0.5 m up, made of a vertical crop of a crown and a nearly flat crown seen from above, on each side where the wood covers the road. With measured heights (`TREE_HEIGHTS`), where the heights over the asphalt are `over` or more and the photo shows some canopy there, in runs of 20 m or more; the heights are first moved across the road per 300 m stretch onto the gap of the road. Without them, only where the photo covers both halves of the road (0.5 or more) along 40 m or more. The log gives the metres of each kind (`roof:` lines). `edge` scales the clumps and edge trees (0 = none), `density` all the scattered trees. Inside the wood, more than 60 m from the road, half the trees (not seen). The bushes near the road are drawn up to 300 m away and cast no shadow. `None`: the edges and crowns as before |
| `TREE_SHADOW` | `None` (template: `dict(strength=0.35, size=0.8)`) | tree shadows baked into the terrain texture |
| `TREE_COLLISION` | `10.0` (m) | solid trunks: each tree of 4 m or more whose trunk is at most this far from the edge of the asphalt gets an invisible six-sided prism, 2.5 m tall, of the radius of the trunk drawn in its sprite. Bushes (`matorral`, `macchia`, `boj`, `enebro`, `sabina`, `brezo`, `jara`, `palmito`…) have none, and neither has a tree whose prism would be less than 1 m from the asphalt. The two planes of a colliding tree are moved sideways so that the drawn trunk stands on the tree's point: less than half a metre with most sprites, up to about 3 m with the two whose trunk starts far from the middle of the crown (`tree_small_02`, `island_tree_02`). `None` or `0`: no collision |
| `CANOPY` | `"green"` | how `trees.py` finds tree canopy in the orthophoto. `"green"`: green and dark pixels. `"dry"`: also dark blobs of any hue except blue and grey, at least ~3 m across, for summer Mediterranean photos where olives, cork oaks, pines and maquis look dark olive-brown (green < red) and `"green"` finds almost nothing. `"dry"` never finds less than `"green"`; it takes ~1 s more per photo block. Check `out/trees_map.png` after `trees.py` |
| `TREE_ALPHA` | `"sharp"` | `"soft"` = the old averaged alpha of the tree atlas |
| `TREE_COLORS` | `None` (with a biome: the catalogue's) | species → colour on `out/trees_map.png` |
| `TREE_ROWS` | `[]` | tree lines: `[dict(road=, frm=(x, y), to=(x, y), species=, every=9.0, offset=3.0, side_point=(x, y))]` |
| `SEASON` | `"autumn"` (template: `"summer"`) | `"spring"`, `"summer"`, `"autumn"` or `"winter"` (another value is an error). Autumn paints each deciduous species with its own palette of leaf colours (beech: ochre, orange, copper, reddish, yellowish green and about a fifth still green; oaks browns and ochres; poplars and birches yellows; fruit trees reds and oranges) and grades the orthophoto. The tone of each tree comes half from a soft ~60 m patch and half from chance; `terrain_tex.py` paints the crowns of the photo with the same palettes and patches. `"summer"` keeps the photo and the plain tints. `"winter"` uses the leafless render of each deciduous model (`<model>_<n>_<angle>_bare.png`; oaks keep some dry leaf), evergreens a bit duller, the crowns of the deciduous species in the photo grey-brown (told apart from the evergreens by the weights of the biome), dull grass, darker soil, bare vines and leafless edge clumps. Snow: see `SNOW`. Changing it needs `trees.py`, `terrain_tex.py` and `vineyards.py` again, not only the last step. `"spring"` uses a palette of light, yellowish new greens for each deciduous species (oaks and beeches with some bronze), almond trees in white-pink blossom and fruit trees white (each tree with its own mix of flowers and young leaf, from almost all white to almost all green), in the trees and in the crowns of the photo; evergreens a bit lighter; about a quarter of the bushes that flower (`matorral` and `retama` yellow, `jara` white, `brezo` purple) by patches of ~70 m; fresher grass, lighter damp soil, vines with short light-green shoots and green cereal. Palettes are in `tools/seasons.py` |
| `SNOW` | `"auto"` | snow of the winter season (visual only: no physics, roads and roofs stay clear; ignored with any other `SEASON`). `"auto"`: the altitudes of the biome of the map, from a table in `tools/snow.py` (line / full in m: `generic_mountains` 1000/1400, `pyrenees` 1100/1500, `spain_gredos` and `spain_guadarrama` 1250/1600, `spain_atlantic` 1200/1600, `spain_iberico` 1300/1650, `generic` 1300/1700, `spain_rioja`, `spain_interior` and `sardinia_corsica` 1400/1800; the warm biomes have none). `dict(line=m, full=m)`: those altitudes (a missing key comes from the biome, which must have one). `None`: no snow. Below `line` there is none; between the two the ground has white patches with the grass showing through (more of them the higher it is) and above `full` it is white; the line is lower on shady slopes and wanders ±100 m from place to place, steep slopes keep little and hollows gather more. Evergreen crowns carry snow where the ground is white; deciduous trees are bare. `terrain_tex.py` and `trees.py` read it, so changing it needs both again |
| `ROAD_LEAVES` | `"auto"` | fallen leaves on the asphalt in autumn (visual only: a separate small atlas, alpha-tested, no shadows, no physics, drawn up to 120 m). `"auto"`: on only with `SEASON = "autumn"`. `None`: off. `dict(density=1.0, reach=12.0)`: `density` scales the number of patches, `reach` is how far from the edge of the asphalt (m) a tree still drops leaves. They come from the trees of `build/trees/instances.npz` whose autumn tone is red, orange, yellow or brown (green tones drop none), so Trees must have been built in autumn; more of them the taller the tree and the nearer the edge. Placed mostly along the edge on the side of the tree, then along the centre line and a few on the far edge, not where the wheels pass. |
| `VINEYARDS` | `None` (template: `"auto"`) | Vine rows detected in the photo. `"auto"`: only if OSM has `landuse=vineyard` plots within reach of the roads (otherwise the step is skipped), with `max_z` taken from the height of those plots (95th percentile + 30 m). `dict(max_z=m, south_of=[(x, y)…] or None)`: always on, below `max_z` (left out: measured as in `"auto"`, or unlimited if there are no plots) and south of a ridge line. `None` / `False`: off. Rows are only detected in the strip next to the roads |
| `CROPS` | `None` (template: `"auto"`) | [orchards](#crops) of OSM near the roads, tree by tree. `"auto"`: all of them; `dict(unknown="olivo")`: the same, saying what the orchards without a tree name are (a tree crop, or `"none"` = leave them alone); `None` / `False`: off |
| `FIELD_CROPS` | `None` (template: `"auto"`) | [field crops](#field-crops) of OSM near the roads, as GrassFX grass. `"auto"`: the farmland parcels, with the crop they name or, if they name none, the commonest named one of the map (cereal if there is none). `dict(unknown="cereal")`: the same, saying what a farmland without a crop is (`cereal`, `maiz`, `girasol`, `lavanda`, or `"none"` to leave it alone). `None` / `False`: only the ones of `CROP_ZONES`. |
| `CROP_ZONES` | `[]` | parcels drawn by hand: `[dict(name=, crop=, poly=[(x, y) UTM…], spacing=(m, m), angle=degrees)]`. `crop`: a tree crop ([orchards](#crops)) or a [field crop](#field-crops) (`cereal`, `maiz`, `girasol`, `lavanda`; no `spacing` nor `angle`). They win over OSM and count with any `CROPS` and `FIELD_CROPS`, also `None`. `crop="none"`: leave the OSM parcel there alone. `spacing` and `angle` (rows, from east towards north) are measured in the photo if left out, or typical ones if it shows nothing |
| `BUILDING_STYLE` | `None` (template: `"auto"`) | `"auto"` (each house the style of the region where it is), the name of one of the [building styles](#building-styles), or `dict(base=…, …)` to change finishes and colours; `None` = the 5 basic textures. Lighthouses (OSM `man_made=lighthouse`) get an invented tower in every style: `height` tag or 15 m, white or the `lighthouse:colour` / `colour` tag (two colours = bands), and the buildings touching it have 1 storey unless tagged. Minor lights (`seamark:type=light_minor` or `lighthouse=minor` / `light_minor`) without `height` are a single 5 m body with a lantern and no keeper's house. Data downloaded before 0.1.2: delete `data/osm/buildings.json` and run `fetch_osm.py` again |
| `FENCES` | `[]` | fences and walls placed by hand along a stretch: `dict(road, frm, to, style="wood_wire", sides=(1, -1) or side_point=, offset=(min, max), gaps=True, brush=True)`. `style`: one of the [eight](#fences-and-walls); the styles other than `wood_wire` and `block_mesh` also take `height=m`. `brush` (scrub along it) is for `wood_wire` |
| `BARRIERS_REMOVE` | `[]` | where nothing automatic is drawn: `dict(at=(x, y))` removes the whole piece that passes within 3 m of that point; `dict(frm=, to=, side_point=)` removes all on that side of that stretch of road |
| `GATES` | `[]` | housing estate gates: `dict(road, at, toward, name, items=[…])` (see `tools/roadside.py`) |
| `GATE_NAME`, `GATE_NOTICE` | `""`, `("", "", "")` | text of the estate sign and its notice lines |

### Fences and walls

| `style` | What | Height | Stops a car |
|---|---|---|---|
| `wood_wire` | crooked wooden posts with wire | 1.35 m | no |
| `block_mesh` | block wall with chain-link mesh on top | 2.1 m | yes (the wall) |
| `stone_low` | low stone wall, uneven top | 1.05 m | yes |
| `plaster_wall` | rendered wall with a coping | 1.9 m | yes |
| `concrete_wall` | grey concrete | 1.7 m | yes |
| `chain_link` | chain-link mesh on steel posts | 1.8 m | no |
| `railing` | low wall with iron bars | 1.6 m | yes (the wall) |
| `hedge` | clipped hedge | 1.5 m | no |

- What is placed by hand comes first, then OpenStreetMap, then the fill. `height` of an OSM line wins over the style's.
- Nothing is drawn on the asphalt, inside a house, or across a way, a `barrier=gate` or a support of a power line. An OSM line
  right beside the asphalt is moved back; one that crosses the road is cut.
- The fill is left out where a street runs between the road and the house, where the ground is more than 1.5 m above or
  below the road, and beside retaining walls. The build also keeps clear of bridges, tunnels, viewpoints, water, sign posts
  and guardrails closer than 1 m, and removes the trees closer than 0.7 m.
- The stone and the render are those of the houses beside them.
- To see them in plan without building: the tab **Fences and walls** of [the app](gui.md#fences-and-walls), where they
  can also be added and removed, or `.venv\Scripts\python.exe tools\barriers.py --map <id>` writes
  `out/barriers.png` (`--crop X Y SIZE` for a window of `SIZE` m round that UTM point).

### Crops

Orchards, from OSM parcels (`CROPS`) or drawn by hand (`CROP_ZONES`). The catalogue is in `tools/crops.py`. The vineyard has its
own option, `VINEYARDS`; there are no other crops in rows.

| `crop` | Height | Usual spacing | OSM tags (`landuse=orchard`, or `farmland` with the crop) |
|---|---|---|---|
| `olivo` | 4.5 m | 7 × 7 m | `trees=olive_trees`, `crop=olive`… |
| `almendro` | 4.5 m | 6 × 6 m | `trees=almond_trees`… |
| `frutal` | 4.0 m | 5 × 4 m | apple, pear, cherry, peach, plum, walnut… |
| `citrico` | 3.5 m | 6 × 4 m | `trees=orange_trees`, `orange`, `lemon_trees`… |
| `aguacate` | 6.0 m | 6 × 5 m | `trees=avocado_trees`… |

- Up to 300 m from the roads each crown of the photo gets its tree; the measured grid only fills the faint ones. Further away
  the trees keep the normal density, with the right species. Where the photo shows no orchard (bare or ploughed land, vines,
  greenhouses, a few trees on the border) nothing changes.
- The scattered trees and the vine rows that fell in an orchard are removed.
- An orchard without a tree name is the commonest named one of the window; if none is named, olive in the Spanish and Italian
  biomes and `frutal` in `generic` and `generic_mountains`. `unknown=` rules over both.
- The leaves of almond and fruit trees follow `SEASON`.

### Field crops

Cereal, maize, sunflower and lavender as GrassFX grass (the CSP grass that grows around the camera), over the farmland parcels of OSM
(`FIELD_CROPS`) and the ones drawn by hand (`CROP_ZONES`; in the app, **Vegetation** → **New crop parcel**). The catalogue is in `tools/field_crops.py`. The terrain of those parcels gets a material of its own
(`svz_terrain_<block>_<crop>`) with the same textures, so the ground looks the same, and `ext_config.ini` gives that material its plants.
A change of `FIELD_CROPS` needs a new build of the terrain, not only of the layouts.

| Crop | OSM tags (`landuse=farmland`) |
|---|---|
| `cereal` | `crop=wheat`, `barley`, `oat`, `rye`, `triticale`, `cereal`… |
| `maiz` | `crop=maize`, `corn` |
| `girasol` | `crop=sunflower` |
| `lavanda` | `crop=lavender`, `lavandin`; OSM seldom has it: draw it by hand |

- GrassFX draws grass only around the camera (about 128 m with the usual quality settings; each player's CSP settings decide), so
  only the part of a parcel within 140 m of the roads (and farther than 8 m from their axis) is used. Its border follows the triangles
  of the terrain.
- Plants of the crop only appear from the third generation pass of GrassFX: next to the car there is also some normal grass between them.
- It switches on `FORCE_GRASSFX_GBUFFER_PASS`, which makes the grass cost more. A track has five kinds in all (the base and A–D), so no more crops fit.
- A farmland parcel with trees, with several crops or with another crop (vegetables, rape…) is left alone.
- A parcel without a crop gets the commonest named one of the map (never lavender), or cereal if none is named; `unknown=` says another, and
  `unknown="none"` leaves it alone. Nothing is drawn on it where OSM also has vines, an orchard, wood, scrub, meadow, houses or
  water, where the photo has vines (`VINEYARDS`), or inside a `CROP_ZONES` parcel.
- Maps downloaded before 0.4.0 lack the farmland that OSM stores as a relation without a crop: download OSM again to get it.
- The plants follow `SEASON`: golden cereal, green maize and sunflower with `"summer"`; dry maize and sunflower in `"autumn"` and `"winter"`; green cereal in `"spring"`. Lavender is in flower only in summer and autumn (dull grey-green in winter, fresh green in spring).
- A parcel drawn by hand wins over OSM. In one of a field crop there are no orchard trees and no vines: the rows of lavender look like
  vines in the photo.

### Building styles

`BUILDING_STYLE` is the look of the houses, churches and other buildings of the villages.

| Name | Look |
|---|---|
| `spain_castile` | golden sandstone and light renders, wooden shutters, clay tiles |
| `spain_rioja` | yellow sandstone, ochre renders, 3-storey houses |
| `spain_mountains_central` | grey granite, white render, dark tiles (Sierra de Madrid, Gredos) |
| `spain_mediterranean` | white lime render, blue or green shutters, many flat roofs (coast and Balearics) |
| `italy_tuscan` | coloured renders, green louvred shutters |
| `alpine` | stone plinth, wooden upper floor, stone slabs and slate |
| `spain_galicia` | granite and white render, granite surrounds, tiles and some slate |
| `spain_cantabrian` | white and soft colours, some stone ground floors, dark, green or red woodwork, reddish tiles |
| `pyrenees` | dark stone, 2 or 3 storeys, steep roofs of slate or stone slabs |
| `spain_aragon` | ochre render and brick, low-pitch tiles, brick church towers |
| `spain_catalonia` | masia: stone and ochre render, green or brown louvred shutters |
| `spain_manchego` | whitewash, some houses with an indigo or ochre painted plinth |
| `spain_andalusia` | whitewash, window grilles, some ochre plinths, a few flat roofs |
| `sardinia_corsica` | coloured renders and granite, low-pitch tiles |
| `city_mediterranean` | blocks of 4 to 8 storeys, balconies and awnings, shops at street level, flat roofs |
| `generic` | light render and tiles, nothing regional |

With `"auto"` each house takes the style of the region where its centre is. The regions are rough areas of their own (not the
[vegetation biomes](#biomes), although some names are the same), and the altitude does not count. They cover Spain, Sardinia and
Corsica, Tuscany and the Alps; a circle of 10 km round Madrid, of 8 km round Barcelona, Valencia, Seville, Zaragoza and Málaga and of
5 km round Bilbao is `city_mediterranean`; anywhere else is `generic`. Within 2 km of the border between two regions (1 km round a
city) the two styles are mixed, more of its own the farther a house is from the border; the same house always gets the same style.
The build log says how many buildings took each one. `tools/building_regions.py` has the polygons.

A dict cannot have `base="auto"`. Besides `walls`, `roofs` and `kinds`, a dict (or a style) takes `plinth` (m, height of the base
finish of `kinds`), `parapet` (m, flat roofs), `roof_max` and `roof_rise` (how tall a roof can get over the eaves: m, and m per
root of the footprint's m²), `storeys=True` (upper storeys without doors or painted plinth, and blank wall over the last one, as in
the styles from `spain_galicia` down) and `big_yes` (type of a large `building=yes`, instead of an industrial building).

The names of 0.2 (`castilian`, `rioja`, `sierra`, `whitewashed`, `tuscan`) work for one version, with a note in the log;
`tools\migrate_config.py` rewrites them. Neither way does the app report the built map as out of date.

### Biomes

Where each tree grows comes from three layers. A map has one **biome** (`TREE_BIOME`); **zones** (`TREE_ZONES`) add weight to a
species in a polygon; and a config with its own **`tree_weights()`** keeps it, ignoring both (every map made before the biomes
does). The species catalogue, the weights and the areas where each biome is proposed are in `tools/biomes.py`
(`.venv\Scripts\python.exe tools\biomes.py` lists them; `tools\biomes.py <lat> <lon> [<median altitude>]` proposes one).
Each species has an autumn and a summer tint (`SEASON`); evergreens keep one. In autumn the deciduous species also have a palette (`tools/seasons.py`); in `TREE_SPECIES` a species of the catalogue (or one whose name is an alias such as `castagno`, or whose model is a catalogue one) takes the palette, and `dict(palette=False)` as the fifth element keeps its hand-written tint. The weights of each biome are the
`tree_weights()` of the map it comes from.

| `TREE_BIOME` | From | Species | Proposed in |
|---|---|---|---|
| `spain_interior` | the old template (Albacete) | holm oak, Portuguese oak; stone, maritime and Scots pine by altitude; poplar below 600 m | the rest of mainland Spain |
| `spain_gredos` | Rozas / Entrepinos (the chestnut grove is a zone) | chestnut and Pyrenean oak in OSM broadleaf patches and on north-facing slopes, the three pines by altitude, holm oak, juniper, ash | Gredos, Sierra Oeste, Tiétar valley |
| `spain_guadarrama` | Sierra Norte | Pyrenean oak, pines (Scots high), holm oak and juniper low, ash and poplar in the valley | Guadarrama, Sierra Norte |
| `spain_rioja` | Rioja Alavesa | holm oak, Portuguese oak, beech (high and shady), poplar (Ebro), Aleppo and Scots pine, box | Rioja, Álava, Ebro valley |
| `pyrenees` | new | beech, silver fir, Scots pine, birch; Portuguese oak and box low, mountain pine above 1700 m | the Pyrenees |
| `spain_atlantic` | new | oak, chestnut, hazel, eucalyptus and maritime pine low; beech high | Galicia, Asturias, Cantabria, the Basque coast, northern Portugal |
| `sardinia_corsica` | new | cork oak, holm oak, maquis, stone pine on the coast, maritime pine and chestnut high, a little dwarf palm | Sardinia and Corsica |
| `spain_southeast` | new | scattered Aleppo pine, dry scrub, dwarf palm | Murcia, Almería, southern Alicante |
| `spain_iberico` | new | Scots and maritime pine, juniper (`sabina`), Portuguese oak | the Iberian System |
| `spain_dehesa` | new | big scattered holm and cork oaks, rockrose | Extremadura, Sierra Morena |
| `spain_mediterranean` | Cap de Creus | Aleppo and stone pine, cork oak, olive (below 200 m, sunny side), scrub, dwarf palm | the Mediterranean coast from Valencia to the French border, the Granada and Málaga coast, the Balearic Islands |
| `italy_tuscan` | Elba | maquis, holm oak, pine, chestnut (350–850 m, shady), olive on the coast | Tuscany, Elba, Lazio and Liguria coasts (east of 9.75° E) |
| `generic_mountains` | Gran San Bernardo | spruce (shady, OSM conifer), larch above 1500 m, broadleaves in the valleys | the Alps, and any map whose median altitude is above 1600 m |
| `generic` | new | broadleaves low, Scots pine in between, fir above 1400 m, scrub; OSM leaf type weighs a lot | anywhere else |

The proposal takes the first biome whose area (a polygon following ranges and coasts, roughly) holds the centre of the window,
most specific first; outside all of them it is `generic`. Once the DEM is downloaded, a median altitude above 1600 m turns
`generic` or `spain_interior` into `generic_mountains`. `new_map.py` writes the proposal into the new config (`--biome <id>`
chooses another); without `TREE_BIOME`, `trees.py` uses the proposal for the centre, so a map with neither that nor
`tree_weights()` may change with a new version. A map has one biome. The biomes only choose species: tree density still comes
from the canopy seen in the photo. With some biomes the GUI suggests `SEASON = "summer"` and `CANOPY = "dry"`, but never changes
them by itself.

**Palms.** In the biomes with them, some of the trees that stand within 40 m of a building become date or Canary palms: near
the sea (full share within 2 km, none from 8 km, below 200 m of altitude) 35 % in `spain_southeast`, 20 % in
`spain_mediterranean` and 10 % in `sardinia_corsica` and `italy_tuscan`; in `spain_southeast` also 12 % inland below 300 m.
The sea is the one of the elevation data: a coast outside the map does not count. None with `tree_weights()`. To plant them by
hand, use `palmera` or `palmera_canaria` as the species of a `TREE_ZONES` entry (a palm grove) or of `TREE_ROWS` (a
promenade).

**Forms.** The procedural trees come in several forms: `open`, `forest` (tall clean trunk), `young` and, for some, `old`.
`trees.py` picks one per tree from the canopy around it (forest where it is dense), with the height of that form. Species
that are bushes are drawn from a second atlas and have no solid trunk.

**Older sprite packs.** A species whose sprite is not installed uses the one used before it (with a warning): update the pack
with `tools/fetch_assets.py`.

## Game: starts, AI, traffic

| Option | Default | What |
|---|---|---|
| `LAYOUTS` | *required* | id → `dict(name, utm=(x, y) village centre, road=through road, toward=(x, y) direction, desc)`. With `finish=(x, y)` (and optional `finish_toward`, `via=[(x, y)…]`) the layout is a timed run from A to B At least one is required: `build_track.py` stops if `LAYOUTS` is empty |
| `AI_LINE` | `True` (template: `False`) | build the AC AI line (`fast_lane.ai`). Only needed to race the AI; it is the slowest and most fragile part of the build |
| `LOOP` | `None` | AI loop: `[(road, (x, y) entry, (x, y) exit), …]` closed. `road` is its name; of several with that name, the one nearest to both points is taken. Linear map: `[(road, A, B), (road, B, A)]`. Keep it under ~30 000 points (≈120 km) |
| `TRAFFIC` | `True` (template: `False`) | CSP traffic (`traffic.json`) in every layout |

## Tools and test maps

| Option | Default | What |
|---|---|---|
| `CANDIDATES` | `None` | for `candidates_map.py`: `dict(proposed={ref: (label, colour)}, skip={refs}, unnumbered=True)` |
| `PREVIEW_VIEWS` | `None` | cameras for `kn5_preview.py`: name → `dict(pos=(x, y), h=m, look=(x, y), lh=m, fov=deg)`; default one per layout |
| `SCENE` | `"village"` | test maps only (`synth_map.py`): `"river"` invents the scene of `maps/testbed/river.py` (wide river, bridge, embankment and lake) instead of the one of `testbed`; `"covered"`, that of `maps/testbed/covered.py` (junctions inside a gallery and a tunnel); any other value than `"village"` leaves out the village (`maps/testbed/lush.py`, the leafy road edges) |
| `STANDS` | `[]` | test map only (`synth_map.py`): `[(species, (x, y), radius m)]` |
| `DEHESA` | `[]` | test map only (`synth_map.py`): `[((x0, y0, x1, y1) UTM, spacing m)]`, lone crowns of 3–7 m of radius painted in the photo (the wooded pasture of `maps/testbed/lush.py`) |
| `FIELDS` | `[]` | test map only (`synth_map.py`): invented parcels `[(OSM tags, [(x, y) local m…], spacing m, angle degrees)]`, written to `osm.json` and painted in the photo |
