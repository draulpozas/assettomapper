# Countries

One folder per country, named with its ISO 3166-1 code in capitals (`ES`, `IT`). Adding a folder needs no change in
the code. In the options of a map the country is the same code in lower case (`"es"`).

```
countries/ES/
  country.json        name of the country, what its signs look like, where its data comes from and what a new map there
                      starts with
  entry.json          panel shown on entering the country
  regions/            panels of its regions and provinces (ES-CL.json, ES-AV.json) and their images
  ATTRIBUTION.txt     source and licence of every image of this folder
countries/_europe/
  signs.json          what the signs of several countries share: a preset, not a country
```

Every file is optional. Only `tools/countries.py` reads these folders.

## Adding a country, from start to finish

1. **Look for its signs** in the regulations of the country, and note the source of each one: curve panel, town entry and exit, mountain
   pass, direction signs, road codes and their colours, kilometre posts. The warning, stop and give-way signs are common to all the
   countries and cannot be changed here.
2. **Make the folder**, `countries/<ISO>/`, with a `country.json` that has `name` and [`signs`](#fields-of-signs), copied from the country
   that looks most like it. `entry.json`, the [panel on entering the country](#region-sign-panels), can be there already.
3. **Look at the signs**: `sign_art.py` ([below](#checking-it)) draws those of all the countries. What the fields cannot say is left as the
   nearest thing they can.
4. **Add its [sources](#sources)**, if there are free services, and try them first from the config of a map of 1 × 1 km: one inland, one on the
   coast and one in each UTM zone of the country.
5. **Add [`new_map`](#new-maps)**: the area (drawn with the same points as the neighbours along the borders), the names of the sources,
   `SIGN_STYLE_DEFAULT` with the country itself, and a note.
6. **Region panels**, only with images whose licence allows it. Without them, the regions have no signs.
7. **Check it**: `selftest_countries.py` and `selftest_sources.py`. Both have lists of the countries and sources that there are, which need the
   new ones, and a list of places with what a new map there takes (`PLACES`, `BORDERS`): add some towns of the country.
8. **To share it with everyone** (a pull request): its line in [licensing.md](../docs/licensing.md) for each source, the tables of
   [data-sources.md](../docs/data-sources.md) and [regions-and-signs.md](../docs/regions-and-signs.md), and the changelog.

[`FR`](FR/country.json) was made this way, with data only.

## `country.json`: a country

A text file in [JSON](https://www.json.org/), with straight quotes and no comments. Only `name` is needed, and a country
without `signs` is fine: on its roads the map puts the signs of `SIGN_STYLE_DEFAULT` or, without that option, those of
the country next to it.

```json
{
  "name": "San Marino",
  "signs": {"inherit": "IT"}
}
```

| Field | Type | Default | What it is |
|---|---|---|---|
| `name` | text | **required** | name of the country, in English |
| `signs` | object | no signs of its own | what its signs look like: [the fields below](#fields-of-signs) |
| `sources` | object | none | the services its elevation, orthophoto and buildings are downloaded from: [sources](#sources) |
| `new_map` | object | no new maps of its own | where the country is and what a new map there starts with: [new maps](#new-maps) |

The easiest way to write one is to copy the `country.json` of the country that looks most like it
([`ES`](ES/country.json), [`IT`](IT/country.json), [`CH`](CH/country.json), [`FR`](FR/country.json)) and change what is different.

Types used below:

- **colour**: `"#RRGGBB"`, for example `"#C8141E"`, or the name of one of [`colors`](#colours-with-a-name), for example `"red"`;
- **number**: from 0 to 1000, without quotes, with a point for the decimals (`0.03`);
- **yes/no**: `true` or `false`, without quotes.

**Required** means that the file must have it, unless it inherits it from another country.

### Fields of `signs`

| Field | Type | Default | What it does |
|---|---|---|---|
| `inherit` | folder of a country, `"IT"`, or of a preset | `"_europe"` | takes the signs of that country, or what the preset has; see [inheritance](#inheritance) |
| `colors` | `{name: colour}` | those inherited | [colours with a name](#colours-with-a-name) |
| `decimal` | text | `","` | decimal separator: `1,5 km` |
| `thousands` | text | `""` | thousands separator of the altitudes: `"."` writes `1.773 m` |
| `speed_camera_signs` | yes/no | `false` | warnings before the speed cameras of OpenStreetMap. They are the Spanish signs |
| `km_post` | object | `null`: no posts | kilometre posts, below |
| `chevron` | object | **required** | curve panels, below |
| `town` | object | **required** | town entry and exit signs, below |
| `pass` | object | **required** | mountain pass signs, below |
| `direction` | object | **required** | direction signs, below |
| `road_codes` | object | **required** | road codes (`N-403`, `SP25`) and their colours, below |

**`km_post`**: the road code and the number of the kilometre, in one of two shapes, and another one every so many km.

| Field | Type | Default | What it does |
|---|---|---|---|
| `kind` | `"post"` or `"plate"` | `"post"` | `post`: a white post on the ground with a coloured head that carries the road code, and the number in black. `plate`: a plate on a small post, 70 cm above the road, with a coloured frame that carries the code, and "km" and the number in black on white (Spanish S-572) |
| `head` | object or `"road"` | **required** | `{"bg": colour, "fg": colour}`: background and letters of the head or the frame, the same on every road. `"road"`: those of the code of each road in `road_codes.colors` |
| `every` | list of objects | `null`: none | another shape every so many km, below. At a kilometre that fits several, the first one |

Fields of each one of `every`:

| Field | Type | Default | What it does |
|---|---|---|---|
| `km` | whole number | **required** | at the kilometres that are a multiple of it |
| `kind` | `"tall"` | **required** | a tall post on the ground, all of the colour of `head` and with a slanted top (Spanish S-574 and S-575) |
| `height` | number, m | `1.8` | height of its highest side; the width goes with it (37 cm for 1.8 m) |
| `owner` | object | `null`: none | `{"prefix": ["N-"], "image": "file.png", "text": ["Red de", "Carreteras"]}`: a coat of arms and some lines of text on the roads whose code starts with one of the prefixes. The image goes in the folder of the country, and in its `ATTRIBUTION.txt` |

**`chevron`**: the panels on the outside of tight curves.

| Field | Type | Default | What it does |
|---|---|---|---|
| `kind` | `"tb"`, `"row"` or `"module"` | **required** | `tb`: a panel twice as wide as high, with three chevrons. `row`: chevrons at 45° from end to end, as wide as the gaps between them, as many as times the panel is wider than high (Spain). `module`: a square with a single one from side to side |
| `bg`, `fg` | colour | **required** | background and chevrons |
| `size` | `[width, height]` in m | **required** | real size. The drawing is stretched to it: keep 2:1 for `tb`, a square for `module` and a whole number of times the height for `row` |
| `narrow` | list of `[width, height]` in m | none | smaller panels, from the widest to the narrowest, for the curves without room for the normal one. All the panels of a curve are the same size: the one of which most fit |
| `outline` | colour | `null`: none | thin line around a `tb` or `row` panel |

**`town`**: the sign with the name of the town, and the same one with a bar across it on leaving.

| Field | Type | Default | What it does |
|---|---|---|---|
| `bg`, `fg` | colour | **required** | background and letters |
| `frame` | colour | **required** | line around the sign, 2.5 cm from the edge |
| `frame_width` | number, m | `0.022` | thickness of that line |
| `end_frame` | colour | that of `frame` | the line on the exit sign, if it is another one |
| `end_frame_width` | number, m | that of `frame_width` | and its thickness |
| `radius` | number, m | `0.03` | rounding of the corners; `0.0` = square |
| `upper` | yes/no | `false` | writes the name in capitals |
| `bar` | colour | **required** | bar of the exit sign |
| `end` | `"down"` or `"up"` | **required** | the bar goes from the top left corner `down` to the right, or from the bottom left one `up` |

**`pass`**: the sign at the top of a mountain pass, with its name and altitude.

| Field | Type | Default | What it does |
|---|---|---|---|
| `bg`, `fg` | colour | **required** | background; letters, border and pictogram |
| `icon` | yes/no | `true` | a small mountain before the altitude |
| `radius` | number, m | `0.04` | rounding of the corners |
| `wrap` | number | `0`: never | a name with more letters than this goes in two lines |
| `ele_size` | number | `0.85` | size of the altitude compared with the name; `1.0` = the same |
| `ele_text` | text with one `{}` | `"{} m"` | the altitude, with `{}` in the place of the number: `"{} m s.l.m."` |
| `names` | list of texts | `["name"]` | OpenStreetMap tags with the name, in the order they are written. Those that exist and are different go joined with " / ": `["name:es", "name"]` writes `Puerto del Viento / Haizea mendatea`. There is no way to say "the second only if there is no first" |

**`direction`**: the arrows at a junction and the advance sign before it. One background for all of them.

| Field | Type | Default | What it does |
|---|---|---|---|
| `bg`, `fg` | colour | **required** | background; letters, arrows and border |
| `border` | `"edge"` or `"line"` | **required** | `edge`: the border reaches the edge of the plate. `line`: a thin line a little inside it |
| `upper` | yes/no | `false` | writes the names of the towns in capitals |

**`road_codes`**: the coloured box with the code of a road on the direction signs.

| Field | Type | Default | What it does |
|---|---|---|---|
| `colors` | list of rules | **required** | background and letters of the box: the first rule that fits the road wins |
| `outline` | colour | `null`: none | line around the box, the same on every road |
| `pattern` | [regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax) | one to four capitals, and a number: `M-501`, `SP25`, `N 205`, `AV-P-703` | how a code starts. A road whose reference does not fit it has a name, not a code, and gets no box. In JSON a backslash is written twice: `"\\d"` |

Fields of each rule of `colors`:

| Field | Type | Default | What it does |
|---|---|---|---|
| `bg`, `fg` | colour | **required** | background and letters |
| `prefix` | list of texts | any code | the code starts exactly with one of these texts: `["A-", "AP-"]` |
| `class` | `"primary"`, `"secondary"` or `"tertiary"` | any class | class of the road on the map |

A rule with `prefix` and `class` needs both. The last rule, and only that one, has neither: it is for the rest of the
roads.

```json
"colors": [
  {"prefix": ["A-", "AP-"], "bg": "#143C96", "fg": "#F5F5F0"},
  {"class": "primary", "bg": "#F08214", "fg": "#161616"},
  {"bg": "#FAC800", "fg": "#161616"}
]
```

### Colours with a name

```json
"signs": {
  "colors": {"road_blue": "#005496"},
  "direction": {"bg": "road_blue", "fg": "white", "border": "line"}
}
```

`colors` gives names to colours, and any field that takes a colour takes one of those names: lower case, digits and `_`. A colour is
written once, and changing it there changes it in all the signs. A name can also stand for another name (`{"frame": "black"}`).

`white`, `black`, `red` and `blue` come from [`_europe/signs.json`](_europe/signs.json), which every country inherits without asking. A country can
change one of them for its own signs only, by giving it another value in its `colors`. A colour that two countries use goes in `_europe`, not in
both: `selftest_countries.py` fails if a colour is in two files, if one is written without a name, or if a field says what the country would have
without it.

### Inheritance

With `inherit`, the country starts from the signs of another one, and its file only has what is different:

```json
"signs": {"inherit": "IT", "town": {"bar": "#0000FF"}, "km_post": null}
```

- An object (`town`, `pass`…) is mixed field by field: here only the colour of the bar changes, and the rest of the town sign
  is the Italian one.
- Anything else, also the whole list `road_codes.colors`, is replaced.
- `null` takes off something optional: no kilometre posts here. It is accepted where the default above is `null`.
- A country can inherit from one that inherits. The defaults are applied at the end, to what nobody says.
- A colour of `colors` that changes, changes in all the inherited signs that have it: `"colors": {"road_blue": "#1A67BB"}`.
- Without `inherit`, a country starts from the preset `_europe`. A preset is a folder with a name like `_europe` and a `signs.json` with the
  same fields as `signs`, any of them; it can inherit from another. For now `_europe` only has colours, so a country has to give the **required**
  fields itself or inherit them from another country.
- The option `SIGN_VMAX = {"it": 80}` of a map also counts for the countries that inherit from Italy.

### Checking it

```
.venv\Scripts\python.exe tools\selftest_countries.py       every country.json is well written
.venv\Scripts\python.exe tools\sign_art.py --map testbed   draws the signs of all the countries in maps\testbed\out\signs_atlas.png
```

Any mistake (an unknown or misspelt field, another type, something missing) is named with its file and field:
`countries/FR/country.json: signs.town.radius: must be a number from 0 to 1000`. No map can be built or created until it is
corrected. The app opens without that country and shows the message under the map.

What cannot be said with these fields (another drawing, another background for each kind of destination) needs a new variant in
`tools/sign_art.py`, with a name that any country can use. The shapes (`kind`) are going to be data of `countries/` as well,
so that a new one needs no code; the names used here will stay.

The signs of a country are used where OpenStreetMap has a region (`admin_level=4`) of it with an `ISO3166-2` code. Where there
is none (Portugal, Slovenia, San Marino, the Vatican...), its national boundary (`admin_level=2`, `ISO3166-1`) says the country.
In a country without signs, or where neither is known, choose with `SIGN_STYLE` or `SIGN_STYLE_DEFAULT` (its code in lower case:
`"fr"`). At a pass on a border, the sign on each side is of the country it stands in.

## Sources

`sources` lists the services that the data of a map is downloaded from, by kind: `elevation`, `orthophoto` and `buildings`. Each
source has a name, and a map uses it by that name whatever its country: `DEM_SOURCE = "ign"`, `ORTHO = "pnoa"`,
`CATASTRO_SOURCE = "dgc"` in its `config.py`. So an address that changes is corrected here once, for all the maps. A name can
only be once per kind in all of `countries/`.

A new service of one of the types below needs no code. Before adding one, check that its licence allows it, that it answers
with a small box in the CRS of a map, and add its line to [licensing.md](../docs/licensing.md).

### The address

`url` is one of these two:

- **the address of the service**, as its documentation gives it (`https://servicios.idee.es/wcs-inspire/mdt`). The standard request of
  its type is added to it;
- **a whole request**, for a service that needs another one, with the box in `{x0}`, `{y0}`, `{x1}`, `{y1}` (metres, in the CRS
  of the source). It can also have `{w}` and `{h}` (pixels). `layer` is then not used, except in `buildings`, where `{layer}` is
  replaced by it.

In `url`, `layer` and `label`, `{epsg}` is the number of the CRS of the request (`25830`: that of the map, wherever the service has it)
and `{zone}` its UTM zone (`30`; not in `buildings`).

`crs` says what the service serves, for `elevation` and `orthophoto`. Without it, the CRS of the map is asked for, whatever it is. It can be:

- one code: `"EPSG:25832"`;
- a list of the ones it has: `["EPSG:25830", "EPSG:25829", "EPSG:25831"]`;
- `"EPSG:326{zone}"`, for a service that has all the UTM zones, but only in WGS 84 (or `"EPSG:258{zone}"`, in ETRS89).

A map is in one CRS, ETRS89 (`EPSG:258xx`), also where it crosses into the zone, or the country, of another one. The service is
asked in the CRS of the map if it has it (the coordinates of ETRS89 and WGS 84 are the same); if not, in that of the zone of the place, or in
the first of the list, and the answer is brought to the grid of the map. A service may give an error or an empty answer far
from the zone that each place belongs to: try it there too, and write only the ones that work.

### Elevation

Bare ground, not a surface model with trees and houses. Any resolution is resampled to 5 m.

| Field | Type | Default | What it does |
|---|---|---|---|
| `type` | `"wcs"`, `"wms"` or `"swisstopo"` | **required** | WCS 2.0.1 that gives GeoTIFF; WMS that gives GeoTIFF with the heights (`image/geotiff`), not a picture; or the STAC catalogue of swissALTI3D |
| `url` | text | **required** | [the address](#the-address) |
| `layer` | text | **required** with the address of a WCS or WMS | coverage or layer |
| `crs` | text or list | that of the map | [CRS that the service has](#the-address) |
| `res` | number | `5` | metres per pixel: that of the service |
| `tile` | number | `5000` | metres per side of each request; the services have a maximum of pixels |
| `sea` | `"nodata"`, `"zero"` or `"zero or less"` | no sea | how the sea is told apart (below). It becomes a generated sea floor with water |
| `fallback` | text | the nearest pixel | name of the elevation source that fills what this one does not cover, blended over 200 m. Not together with `sea` |
| `label` | text | **required** | name and resolution of the model, for `mdt05_meta.json` |
| `credit` | text | **required** | attribution, for the description of the map |
| `horizon` | object | no `HORIZON` | the coarse model of the ring of distant mountains, from the same service (below) |
| `vegetation` | object | no measured heights | the model of the heights of the vegetation, for `TREE_HEIGHTS` (below) |

The rules of `sea`:

- `"nodata"`: every pixel without data is sea. Only for a service whose data ends at the coast;
- `"zero"`: the pixels at exactly 0, where the land next to them is low and they reach the edge of the map. For a service
  that gives 0 at sea and also outside its country;
- `"zero or less"`: the same, with the pixels at 0 or below and those without data. For a service with a flat strip of sea
  along the shore and nothing further out.

`horizon` has `res` (metres per pixel to ask for, **required**), `label` (**required**), `layer` (by default, that of the source)
and `tile` (by default, that of the source). It needs the address of the service in `url`, or a whole request with `{w}` and `{h}`.

`vegetation` has `url` (a whole request that gives GeoTIFF, with nothing but the box in it), `crs`, `res`, `nodata` (the value of the
pixels without data, or above it: the ones up to `nodata` + 0.5 are left out) and `label`, all **required**, and `tile` (`5000`). The
heights are metres above the ground.

A WCS with the three models, one in the CRS of the service with a fallback, and a WMS:

```json
"elevation": {
  "ign": {
    "type": "wcs",
    "url": "https://servicios.idee.es/wcs-inspire/mdt",
    "layer": "Elevacion{epsg}_5",
    "sea": "zero",
    "label": "IGN MDT05 (WCS Elevacion{epsg}_5), bare ground",
    "credit": "Relief MDT05 © Instituto Geográfico Nacional (CC BY 4.0)",
    "horizon": {"layer": "Elevacion{epsg}_25", "res": 25, "tile": 10000, "label": "IGN MDT25"},
    "vegetation": {
      "url": "https://wcs-mds.idee.es/mds?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage&COVERAGEID=mdsn_v025&SUBSET=y({y0},{y1})&SUBSET=x({x0},{x1})&FORMAT=image/tiff",
      "crs": "EPSG:25830", "res": 2.5, "tile": 2500, "nodata": -1, "label": "IGN mdsn_v025 (wcs-mds.idee.es)"
    }
  },
  "alps": {
    "type": "swisstopo",
    "url": "https://data.geo.admin.ch/api/stac/v0.9/collections/ch.swisstopo.swissalti3d/items",
    "fallback": "tinitaly",
    "label": "swissALTI3D and TINITALY",
    "credit": "Relief swissALTI3D © swisstopo (OGD) and TINITALY/01 © INGV (CC BY 4.0)"
  },
  "example_wms": {
    "type": "wms",
    "url": "https://example.org/wms",
    "layer": "DTM",
    "crs": "EPSG:326{zone}",
    "sea": "zero or less",
    "label": "Example DTM, 5 m",
    "credit": "Relief © Example (licence)"
  }
}
```

### Orthophoto

A WMS that gives JPEG.

| Field | Type | Default | What it does |
|---|---|---|---|
| `url` | text | **required** | [the address](#the-address) |
| `layer` | text | **required** with the address of a service | layer, or several separated by commas |
| `version` | text | `"1.3.0"` | version of the WMS; `"1.1.1"` for an old one |
| `crs` | text or list | that of the map | [CRS that the service has](#the-address) |
| `credit` | text | **required** | attribution |

```json
"orthophoto": {
  "agea2012_east": {
    "url": "http://wms.pcn.minambiente.it/ogc?map=/ms_ogc/WMS_v1.3/raster/ortofoto_colore_12.map",
    "layer": "OI.ORTOIMMAGINI.2012.32,OI.ORTOIMMAGINI.2012.33",
    "crs": "EPSG:326{zone}",
    "credit": "Ortofoto AGEA 2012 © Geoportale Nazionale (MASE)"
  }
}
```

### Buildings

Cadastres with the outline of each building, in the CRS of the map (`BUILDINGS_SOURCE = "catastro"`).

| Field | Type | Default | What it does |
|---|---|---|---|
| `type` | `"inspire"`, `"dgc"` or `"araba"` | **required** | how the answer is written: INSPIRE buildings (`bu-core2d`, WFS 2.0), which most countries have; or the ones of the Spanish Catastro and of Álava, that only they use |
| `url` | text | **required** | [the address](#the-address) |
| `layer` | text | `"BU:Building"` | type of feature |
| `pause` | number | `0.5` | seconds between requests |
| `label` | text | **required** | name, for the log |
| `credit` | text | **required** | attribution |

```json
"buildings": {
  "navarra": {
    "type": "inspire",
    "url": "https://inspire.navarra.es/services/BU/wfs",
    "label": "Navarre cadastre",
    "credit": "Buildings: Navarre cadastre (CC BY 4.0)"
  }
}
```

### In one map only

The same fields work in the `config.py` of a map, as a dict instead of a name: a way to try a source before adding it here, or to
use one that is only for that map ([data-sources.md](../docs/data-sources.md#adding-a-source)).

```python
DEM_SOURCE = dict(type="wms", url="https://example.org/wms", layer="DTM", crs="EPSG:326{zone}", sea="zero or less")
```

## New maps

`new_map` says where the country is and what a map created there starts with. It is only read when a map is created (in the
app or with `tools/new_map.py`); the values are written into its `config.py`, so later changes here do not touch existing maps.

```json
"new_map": {
  "area": [[[1.45, 42.6], [1.73, 42.5], [1.45, 42.44]]],
  "options": {"SIGN_STYLE_DEFAULT": "es"},
  "notes": ["Andorra: Spanish signs, choose DEM_SOURCE and ORTHO"]
}
```

| Field | Type | Default | What it does |
|---|---|---|---|
| `area` | list of polygons, each a list of `[longitude, latitude]` | **required** | a map is of this country if the centre of its window is inside one of them |
| `priority` | number | `0` | where the areas of two countries overlap, the higher one wins. Spain has `1`, for its enclave of Llívia inside France |
| `crs` | text, `"EPSG:25830"` | the ETRS89 UTM zone of the longitude | projection of its new maps, when its elevation service serves only one |
| `options` | object | none | names written into `config.py`: `DEM_SOURCE`, `ORTHO` and `CATASTRO_SOURCE` (a [source](#sources), of this country or of another) and `SIGN_STYLE_DEFAULT` (a country) |
| `notes` | list of texts | a line saying that the sources have to be chosen | what was chosen and why. `new_map.py` prints them, the app shows the first one |
| `zones` | list of objects with `name`, `area`, `options` and `notes` | none | parts of the country with other sources. The first zone that holds the place adds its `options` to those of the country (and wins over them), and its `notes`, if any, replace them. An enclave with the sources of the country goes first, with only `name` and `area` |

The areas of the countries are rough outlines, on land usually within 1 km of the border and in places 2 km or more off
(mountains), and loose at sea: enough to propose, not a border. Neighbours have the same points on the border they share, so that there is no gap or overlap
between them: move a point in both files. Near a border the user can choose the country (`new_map.py --country`, or the
**Country** list of the app). A country with a folder and no sources has only its `area`.

If the window of the map, or the 2 km around it, touches places with other sources (another country, or another zone of the same one), its `DEM_SOURCE` or
`ORTHO` is `"auto"` instead of a name: each place then takes the source that `options` and `zones` say here, inside the border of
OpenStreetMap ([how](../docs/data-sources.md#a-map-that-crosses-a-border)). A new country gets this with its `sources` and `new_map`, and nothing else.

The areas of the zones are the same kind of outline, of the provinces. They do not need to follow the coast or the border of the
country: only a place that is already of the country looks at them. For example, a region with its own orthophoto:

```json
"new_map": {
  "area": [[[7.5, 43.8], [18.8, 40.0], [12.4, 47.0]]],
  "options": {"DEM_SOURCE": "tinitaly", "ORTHO": "agea2012", "SIGN_STYLE_DEFAULT": "it"},
  "notes": ["Italy: TINITALY elevation, national orthophoto"],
  "zones": [
    {
      "name": "Sardinia",
      "area": [[[8.1, 38.8], [9.9, 38.8], [9.9, 41.3], [8.1, 41.3]]],
      "options": {"ORTHO": "sardegna"},
      "notes": ["Italy: TINITALY elevation, Regione Sardegna orthophoto"]
    }
  ]
}
```

## Region sign panels

The automatic region signs (`tools/region_signs.py`, `REGION_AUTO`) put one sign where a road crosses a region
(OSM `admin_level=4`, e.g. `ES-CL`) or province (`admin_level=6`, e.g. `ES-AV`) boundary. The code is the
`ISO3166-2` tag of the OSM boundary, and the country is its first two letters: a crossing into another country shows
`entry.json`. A boundary without that tag is not seen. A country whose `admin_level=4` areas have no code is known by its
national boundary instead (`admin_level=2`), so it gets its country sign, and no other: its districts give none.

The code of `entry.json` is the name of its folder. The files of `regions/` are named `<code>.json`, with a code that
starts with that of the folder.

A green row (coat of arms + two lines of text), joined with the province row below it when both change:

```json
{
  "row": {"shield": "escudo_avila.png", "top": "PROVINCIA DE", "bottom": "ÁVILA", "big_bottom": true}
}
```
`shield` defaults to `<code>.png`; `big_bottom: true` writes the second line large and the shield without a white
background.

A complete panel that goes alone (`style`: `red`, `brown`, `green`, `eu` = EU stars, `ch` = Swiss flag; `size` in m):

```json
{
  "style": "eu",
  "size": [1.5, 1.2],
  "title": "ITALIA"
}
```
Optional keys: `shield` (image), `subtitle`.

## Images and maps' own panels

An image named by a panel is looked for in `maps/<id>/signs/`, then in the folder of the panel's country (`regions/`
or the folder itself), then in those of the other countries. Put it in `regions/`.

A map can add or replace panels without touching the common ones: put `<code>.json` (the panel of a country is also
named by its code, `ES.json`) and its images in `maps/<id>/signs/`. A file there wins over the common one. If an
image is missing everywhere, that sign is left out and the build log says so (`no sign for lack of a coat of arms`);
a code without a panel is listed in the log too.

An update of AssettoMapper overwrites the files it ships, and leaves the ones you add. To change one of the shipped
panels or images for your maps, use `maps/<id>/signs/`.

## The former `signs/regions/`

The panels were in `signs/regions/`. For now it is still read for what AssettoMapper did not ship there: panels and
images of your own are used, and the build log says where to move them; a shipped one that you changed, or one whose
name is now in `countries/`, is not used, and the log says so.

## Licences

Coats of arms are official insignia: besides copyright, their use may be restricted by law. Only add images whose
licence allows redistribution (public domain or a free licence), and record them in `ATTRIBUTION.txt`.
