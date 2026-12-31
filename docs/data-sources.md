# Data sources

A map needs four kinds of data, all for the map's window in its UTM CRS:

| Data | Script | Config option | Built-in sources |
|---|---|---|---|
| Roads, land use, places, boundaries, buildings | `fetch_osm.py` | `OVERPASS_URLS` | OpenStreetMap through the Overpass API (worldwide) |
| Elevation (DEM) | `fetch_dem.py` | `DEM_SOURCE` | `"ign"` Spain, `"tinitaly"` Italy, `"swiss+tinitaly"` Switzerland + Italy, `"rgealti"` France; `"auto"`: each country's own |
| Orthophoto | `fetch_ortho.py` | `ORTHO` | `"pnoa"` Spain (default), `"agea2012"` and others in Italy, `"swissimage"` Switzerland, `"bdortho"` France; any WMS by URL; `"auto"`: each country's own |
| Buildings (optional) | `fetch_buildings.py` | `BUILDINGS_SOURCE`, `CATASTRO_SOURCE` | OSM (default); Spanish Catastro `"dgc"`, Álava `"araba"`, Navarra `"navarra"`; any INSPIRE buildings WFS |

The services are data: `sources` in `countries/<ISO>/country.json` ([fields](../countries/README.md#sources)). The code that
talks to each type of service is in `tools/providers/` (`osm.py`, `dem.py`, `ortho.py`, `buildings.py`).
Each provider writes the same files under `maps/<id>/data/`, so the rest of the pipeline does not depend on the
source. The licence and attribution of each source are in [licensing.md](licensing.md).

## A map that crosses a border

The services of a country stop at its border, or a little beyond: a map of the Coll d'Ares with only the Spanish photo is
white on the French side. With `"auto"`, each country gives its own part:

```python
DEM_SOURCE = "auto"
ORTHO = "auto"
```

A new map gets them by itself when its window (or the 2 km around it) touches countries with different sources; the note under the map in the
app, or the `place:` line of `new_map.py`, says which ones. Each option is separate: a window over two photos of Italy only gets
`ORTHO = "auto"`. It works for any countries, two or more, and in any projection:

- **Whose each place is**: the source that a new map of that country would take there. The border is the one of OpenStreetMap
  (`boundaries.json`). If it cannot be downloaded, a rough outline is used, which may be kilometres off, and the log says so: generate the map again later «from osm». A country without sources takes [those of the whole world](#places-without-sources-of-their-own). Where the window
  touches two photos of the same country, the one with more area is used, and the other where that one ends.
- **Relief**: the step between the two models is spread over some 200 m. The log gives it: it was 0.3–0.4 m between Spain, France
  and Switzerland, and 4–6 m (over 20 m on steep ground) with TINITALY.
- **Photo**: blended over some 60 m. If the photos have a different tone, the others are brought to that of the country with more road, but only if that works
  at the border and away from it: with snow, or in doubt, they are left alone and the log says why.
- **Where a source has nothing on its own side**, that of the neighbour comes in if it has it. If nobody has a photo, the ground takes the colour
  of its surroundings, and there is a [warning](troubleshooting.md#downloads).
- `HORIZON` uses the coarse model of each country that has one. If more than 10 % of the ring is in one that does not, and the
  neighbour does not reach it, it stops and says so.
- `TREE_HEIGHTS` only applies on the side of the country with measured heights, and a cadastre is only asked for its country: the
  other side gets the buildings of OSM.

To change an existing map, set both options and build it from the elevation: in the app, **Advanced config**, **Save**, and **Generate…** with «from dem»
chosen under the map; or `rebuild.ps1 <id> -From dem`. The photo is asked for again when `ORTHO` changes to or from `"auto"`; in the other cases, delete `data/pnoa` first. `data/pnoa/sources.json` says what the blocks on
disk were made with.

## OpenStreetMap (Overpass)

`fetch_osm.py` makes these queries:

- fences, hedges and walls (`barrier=wall`, `fence`, `hedge`, `retaining_wall`), the `barrier=gate` nodes on them and
  the footways and paths, for the window + 200 m, written to `barriers.json` (`BARRIERS`);
- overhead power lines (`power=line`, `minor_line`) for the window + 1 km and the `tower`, `pole` and `portal` nodes on
  them, written to `power.json` (`fetch_osm.py --extras` downloads only this and `barriers.json`; `rebuild.ps1` does it
  for a map that does not have the files). Underground and submarine cables (`power=cable`) are not drawn;
- speed cameras (`highway=speed_camera`) and the `type=enforcement` relations (average-speed sections) with their member
  nodes, for the window + 200 m, written to `speed_cameras.json` (`SPEED_CAMERAS`; `--extras` downloads it, and the build
  does too if it is missing);
- roads, rivers, land use, places, peaks and passes for the window + 3 km;
- the ids of the administrative boundaries (admin levels 4, 6 and 7) that have a member within 500 m of the window
  (in practice, a border crossing the window) or that contain the centre of the window, and of the national ones (level
  2) with a member within 1 km of it;
- those boundaries with full geometry, and the national ones of the countries that need it (below), all written to
  `boundaries.json`;
- buildings for the window + 300 m.

A window entirely inside one region gets only the boundaries that contain it: there are no region signs (no border
to sign), but the automatic sign style still knows the country.

The country of a point comes from the code of its level 4 region. An enclave (Treviño inside Álava, Petilla de Aragón
inside Zaragoza, Llívia inside Occitanie) counts as the region and province it belongs to. The national boundary of a country is only downloaded
where that is not enough (they are up to 6 MB each):

- a country within 1 km of the window with no region with a code among those downloaded: Portugal, Slovenia, San
  Marino, Andorra, Monaco, and also the Vatican, inside Lazio;
- a country where a road (up to 500 m outside the window) or the centre of the window is in no region with a code: the
  script asks which country that point is in, once for each such country. A point at sea may have none.

The script saves the queries (`*.overpassql`) next to the JSON files, so they can be repeated by hand. For the
boundaries, `boundaries.overpassql` has all of them. The public servers are often saturated: HTTP
429/502/504, or an empty answer (`Expecting value: line 1 column 1 (char 0)`). The script retries with growing
pauses and alternates servers. To use other servers:

```python
OVERPASS_URLS = ["https://overpass.openstreetmap.fr/api/interpreter", "https://overpass-api.de/api/interpreter"]
```

Way ids in `WAY_INCLUDE` can change when OSM is downloaded again. Prefer `LINKS` / `ROUTE` with UTM points where
possible.

## Elevation (`DEM_SOURCE`)

| Value | Source | Resolution | Notes |
|---|---|---|---|
| `"ign"` (default) | IGN MDT05, WCS of `servicios.idee.es` | 5 m, bare earth | Spain; the service only has **EPSG:25830** (zone 30), also for Catalonia, the Balearic Islands and Galicia (checked on 2026-12-09); a map in another CRS is resampled. See [the CRS in Spain](new-map.md#the-crs-in-spain). The sea comes as 0.0: see [the sea](#the-sea) |
| `"tinitaly"` | TINITALY 1.1 (INGV), WCS | 10 m → resampled to 5 m | Italy; served in EPSG:32632 and reprojected to the map's CRS; the sea has no data and becomes a sea floor (`SEA_DEPTH`) |
| `"swiss+tinitaly"` | swissALTI3D (swisstopo, STAC) + TINITALY | 2 m / 10 m | blended over 200 m at the border; writes `data/dem/swiss_mask.npy` for `ORTHO` by zone |
| `"auto"` | the ones above, each in its country | | [a map that crosses a border](#a-map-that-crosses-a-border) |
| `"rgealti"` | RGE ALTI, IGN France, WMS of the Géoplateforme | 5 m, bare earth | France, only in the UTM zone of the place: see [France](#france) |

| `"mapterhorn"`, `"gem15"`, `"gedtm30"` | national models by Mapterhorn; GEM-15; GEDTM30 | 5 m or better; 15 m; 30 m | the whole world: see [places without sources of their own](#places-without-sources-of-their-own) |

The output is always `data/dem/mdt05.npy` (a 5 m grid, window + 1 km) and `mdt05_meta.json`. The horizon ring
(`HORIZON`, `tools/horizon.py`) uses the coarse model of the elevation source (`horizon` in its fields). Of the built-in ones,
`"ign"` (MDT25) and `"rgealti"` (asked for at 25 m) have it.

### The sea

With `"ign"`, `"tinitaly"` and `"rgealti"` (and any source with a rule in `sea`), `fetch_dem.py` turns the sea into a generated floor (`SEA_DEPTH`) and writes
`data/dem/sea.npy`; the build adds the water surface, and no trees are planted on it.

**Vegetation heights** (`TREE_HEIGHTS`): those of `vegetation` in the elevation source, today only `"ign"`: the normalised surface model of the vegetation of the IGN (`mdsn_v025` of the WCS `wcs-mds.idee.es/mds`, 2.5 m, whole metres, from the PNOA LiDAR) in tiles of 2.5 km, into `data/canopy/chm.npy` (`tools/canopy.py`). 0 is ground without vegetation; «no data» is kept apart. Its grid is EPSG:3042, the same numbers as 25830; maps in 25829 or 25831 are sampled through a transformation.

IGN MDT05 has no "no data" value: it gives exactly 0.0 at sea **and** outside Spain. They are told apart by the shore:
at a coast the land next to the 0.0 pixels is a few metres high, at a land border it is as high as the terrain. So
the sea is the 0.0 area that has a low shore (20 m or less) and reaches the edge of the downloaded grid; a 0 m patch
inland stays land, and so does the land of Portugal or France where the border is high. Where a border runs through
low ground (the lower Miño or Guadiana, Gibraltar), check the sea in `out/reference_map.png`.

A coastal map made with AssettoMapper 0.1.0 and the IGN model has no sea. To add it, download the elevation model
again (no need to delete anything) and rebuild from the textures:

```powershell
.venv\Scripts\python.exe tools\fetch_dem.py --map <id>
```

```powershell
powershell -ExecutionPolicy Bypass -File tools\rebuild.ps1 <id> -From terrain
```

That runs `terrain_tex.py`, `trees.py`, `vineyards.py` (with `VINEYARDS`) and the build.

### France

`"rgealti"` and `"bdortho"` come from the same service of IGN France, which has two limits:

- **It only answers in the UTM zone of the place**, and a little beyond its edges. Far from it, the photo comes white and the relief without data,
  with no error. A map in another projection (EPSG:25830 in Catalonia, what a map of Spain gets there) is asked for in the zone of the
  place and brought to that of the map.
- **Outside France**, a few km into Spain, there may be relief but the photo is white.

The sea is what is at 0 or below, or has no data, next to low ground, and reaches the edge of the map. In the **Camargue** the large
lagoons count as sea, and so would land below 0 that reaches the edge of the map. In six windows of 1 km² there, the fields and the salt pans
stayed land, and the sea took some strips of low sand next to the lagoons. Check the sea in `out/reference_map.png`.

There is no French cadastre nor `TREE_HEIGHTS`: the buildings come from OSM, and the trees have the heights of `TREE_SIZES`.

### Places without sources of their own

A new map in a country that has no sources in `countries/` (all but Spain, Italy, Switzerland and France), or in no known country, gets those of the
whole world (`countries/_world/sources.json`). Only the part of each file that the map needs is downloaded, a few MB. The elevation is
the first of these that has something there:

| Name | Source | Resolution | Where |
|---|---|---|---|
| `"mapterhorn"` | [Mapterhorn](https://mapterhorn.com), tiles made from the national models | 5 m or better (1 m in Austria, for example); the map gets it at 5 m | where there is such a model; its index says it. What Mapterhorn fills with Copernicus GLO-30 inside its tiles is left out |
| `"gem15"` | [GEM-15](https://github.com/google-research/google-research/tree/master/gem_15) v1.1, Google, bare earth, experimental | 15 m | nearly all the rest. It has holes on very steep walls and in some countries (China) |
| `"gedtm30"` | [GEDTM30](https://zenodo.org/records/18887460) v1.2, OpenGeoHub, bare earth | 30 m | everywhere |

- **Holes** are filled with the next one of the table, moved to the height of the first at the edge, so that they leave no step. `fetch_dem.py` prints how much
  comes from each one (`relief from: …`) and writes it in `mdt05_meta.json` (`used`), with the version of the model.
- **What to expect.** With `"mapterhorn"`, the same as in the countries with sources. On nine mountain roads, the height was off by less than 4.4 m on 95 %
  of the road with `"gem15"`, and by less than 8.1 m with `"gedtm30"`: there the cuts, banks and walls next to the road are larger than the real ones, and
  short dips and crests are lost. The app says it under the window, before anything is downloaded, and `new_map.py` in its `place:` line.
- **The grade line of the roads is smoothed more** on a coarse model (3 times as much on `"gem15"`, 5 on `"gedtm30"`: `smooth` of the source), because its
  noise would be felt as bumps. `data/dem/coarse.npy` says where.
- **The photo** is `"sentinel2"`, 10 m a pixel. It only gives the ground its colour. No road can be measured on it, so `road_widths.py` takes the width that
  OpenStreetMap gives (`width`), and that of the road class where it gives none. Vineyard rows and the crowns of orchards are not found either.
- **Traffic and signs are always for driving on the right**, also where people drive on the left.
- The licence of each national model of Mapterhorn is different. The credits of the map name the ones used, and the app warns when one
  is not a usual open licence: read it before you share the map ([licensing.md](licensing.md)).

A source of the country is still better if it has 5 m or less and the reserve does not: add it ([adding a source](#adding-a-source)).

### Other models

A 5 m bare-earth model gives good road cuts. With a coarser or surface model (Copernicus GLO-30, which includes trees
and buildings), road profiles are noisier.

## Orthophoto (`ORTHO`)

The orthophoto is downloaded in 1 km blocks (`data/pnoa/blk_<bx>_<by>.jpg`). Blocks inside the window are 2048 px
(about 0.5 m/px); the ring outside it is 512 px. In corridor mode the resolution drops with the distance to the
roads, and with `HORIZON` the blocks beyond the `cut` are not downloaded.

```python
# default: IGN PNOA (Spain), the same as "pnoa"
ORTHO = None

# a source of countries/, by its name (table below)
ORTHO = "toscana"

# the photo of each country on its side of the border (see "A map that crosses a border")
ORTHO = "auto"

# any WMS that serves the map's CRS as JPEG (here: Regione Toscana, AGEA 2022)
ORTHO = dict(url="https://www502.regione.toscana.it/ows_ofc/com.rt.wms.RTmap/wms?map=owsofc",
             layer="rt_ofc.5k22.32bit", version="1.3.0", credit="Orthophoto © Regione Toscana (CC BY 4.0)")

# two sources by zone, by hand: the first inside its zone, the second elsewhere, blended over ~30 m
ORTHO = [dict(source="swissimage", where="Valais/Wallis"), dict(source="agea2012", match=True)]
```

| Name | Source | Where |
|---|---|---|
| `"pnoa"` | PNOA, IGN | Spain |
| `"agea2012"` | AGEA 2012, Geoportale Nazionale | northern Italy west of 12° E (white further south) |
| `"agea2012_east"` | the same photo, with the layers of both halves of the country | Italy east of 12° E, Umbria and Lazio. Not east of 18° E: the service does not serve that zone |
| `"toscana"` | OFC 2022, Regione Toscana, 20 cm | Tuscany |
| `"sardegna"` | 2022, Regione Sardegna | Sardinia |
| `"swissimage"` | SWISSIMAGE, swisstopo | Switzerland |
| `"bdortho"` | BD ORTHO, IGN France | France, in the UTM zone of the place ([France](#france)) |
| `"sentinel2"` | Sentinel-2 cloudless 2017, EOX, 10 m | the whole world ([only for the colour](#places-without-sources-of-their-own)). The 2017 one, because later years do not allow commercial use |

- An entry of the list is `dict(source=name, …)`, or a `dict(url=, layer=, …)` of your own.
- `crs` in a dict of your own: what the WMS serves, if that of the map is not in it. `"EPSG:326{zone}"` for one that only has WGS 84; a code, or a
  list of them, for the others: the photo is then reprojected ([fields](../countries/README.md#the-address)).
- `where`: the name of a boundary in `data/osm/boundaries.json`, or `"swiss"` (the swissALTI3D coverage).
- `match=True`: that source's colours are matched to the other source's, measured on blocks along the border.
- `DESHADOW = True` removes the relief shading baked into the photo, which helps on dark north slopes. Cast
  shadows stay.

Summer photos are graded to autumn by `terrain_tex.py` (`SEASON = "autumn"`, the default). `SEASON = "summer"` keeps
them as they are.

## Buildings

By default the buildings come from OSM (`BUILDINGS_SOURCE = "osm"`). OSM coverage of villages varies a lot. In
Spain, the cadastres give every building with its number of floors:

```python
BUILDINGS_SOURCE = "catastro"
CATASTRO_SOURCE = "dgc"                 # Spanish Catastro (not in Álava, Bizkaia, Gipuzkoa, Navarra)
CATASTRO_SOURCE = "araba"               # Álava (geo.araba.eus)
CATASTRO_SOURCE = "navarra"             # Navarra (inspire.navarra.es)
CATASTRO_SOURCE = dict(name="x", url="https://…/wfs", layer="BU:Building")   # any INSPIRE bu-core2d WFS in the map's CRS
CATASTRO_SOURCE = ["araba", ("dgc", "La Rioja")]   # several; a (source, "OSM boundary") pair only where that boundary is
CATASTRO_AREAS = [(x0, y0, x1, y1)]     # only these UTM boxes (e.g. one village); OSM elsewhere
```

Then run `fetch_buildings.py`. It takes about 30 minutes for a medium map and can resume. The Spanish Catastro
blocks a client for hours (HTTP 403) after many requests. The cache per 1 km cell lets you resume later.

## Other countries

1. **OSM** works as it is.
2. **Elevation**: a new map gets [that of the whole world](#places-without-sources-of-their-own). Where it is `"gem15"` or `"gedtm30"`, look for a national
   DEM (lidar, 1–5 m) served by WCS.
3. **Orthophoto**: a new map gets the satellite one, blurred next to the road. Most national mapping agencies have a WMS (Portugal DGT, for example). If it serves JPEG, `ORTHO = dict(url=, layer=)` is enough, with `crs=` if it does not have the map's CRS. Check the
   licence first.
4. **Signs**: `es`, `it`, `ch` and `fr` have theirs ([regions-and-signs.md](regions-and-signs.md)).
   Elsewhere, the roads have generic European signs. Pick another country's with `SIGN_STYLE` (whole map), or write what is
   different in the `country.json` of the country ([countries/README.md](../countries/README.md)).
5. To have the new maps of a country start with its sources, write them in `sources` and `new_map` of that file
   ([sources](../countries/README.md#sources), [new maps](../countries/README.md#new-maps)).

## Adding a source

A service of a type that the code knows needs no code, only its fields, which are in
[countries/README.md](../countries/README.md#sources). There are two places for them:

- **the config of a map**, as a dict, for that map only;
- **`sources` of `countries/<ISO>/country.json`**, with a name that any map can use.

```python
# elevation: a WCS or a WMS that gives GeoTIFF
DEM_SOURCE = dict(type="wcs", url="https://example.org/wcs", layer="dtm", crs="EPSG:32632", res=2, tile=2000, sea="nodata",
                  label="My national DEM, 2 m", credit="Relief © My agency (licence)")
# orthophoto: a WMS that gives JPEG
ORTHO = dict(url="https://example.org/wms", layer="photo", credit="Orthophoto © My agency (licence)")
# buildings: an INSPIRE bu-core2d WFS
CATASTRO_SOURCE = dict(name="mine", url="https://example.org/wfs", layer="BU:Building", credit="Buildings © My agency (licence)")
```

In a config `label` and `credit` can be left out, but give the credit: it goes into the data credits of the map. In the app these three
options are in **Advanced config**; a `DEM_SOURCE` that is a dict can only be edited in `config.py`.

Try it with a map of 1 × 1 km: run `fetch_dem.py` and `fetch_ortho.py`, and look at `out/reference_map.png` or at the files in
`data/`.

### Another type of service

- **Elevation**: a function in `tools/providers/dem.py` that returns the grid of a box (float32, at `RES` m, row 0 = north, NaN where
  there is nothing), called from `_own()`; `swisstopo()` is one. Its name goes into `type` of `SOURCES["elevation"]` in
  `tools/countries.py`.
- **Orthophoto** (a tile server, local files): a branch in `block(x0, y0, n)` of `tools/providers/ortho.py`. It must return the JPEG
  bytes of the 1 km block whose SW corner is (x0, y0), at n × n px, in the map CRS.
- **Buildings**: a parser in `PARSERS` of `tools/providers/buildings.py`, that returns building parts as `{id, building, floors, use,
  rings[, height, year]}`, and its name in `type` of `SOURCES["buildings"]`.
