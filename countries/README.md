# Countries

One folder per country, named with its ISO 3166-1 code in capitals (`ES`, `IT`). Adding a folder needs no change in
the code. In the options of a map the country is the same code in lower case (`"es"`).

```
countries/ES/
  country.json        name of the country, what its signs look like and what a new map there starts with
  entry.json          panel shown on entering the country
  regions/            panels of its regions and provinces (ES-CL.json, ES-AV.json) and their images
  ATTRIBUTION.txt     source and licence of every image of this folder
```

Every file is optional. Only `tools/countries.py` reads these folders.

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
| `new_map` | object | no new maps of its own | where the country is and what a new map there starts with: [new maps](#new-maps) |

The easiest way to write one is to copy the `country.json` of the country that looks most like it
([`ES`](ES/country.json), [`IT`](IT/country.json), [`CH`](CH/country.json)) and change what is different.

Types used below:

- **colour**: `"#RRGGBB"`, for example `"#C8141E"`;
- **number**: from 0 to 1000, without quotes, with a point for the decimals (`0.03`);
- **yes/no**: `true` or `false`, without quotes.

**Required** means that the file must have it, unless it inherits it from another country.

### Fields of `signs`

| Field | Type | Default | What it does |
|---|---|---|---|
| `inherit` | folder of a country, `"IT"` | none | takes the signs of that country; see [inheritance](#inheritance) |
| `decimal` | text | `","` | decimal separator: `1,5 km` |
| `thousands` | text | `""` | thousands separator of the altitudes: `"."` writes `1.773 m` |
| `speed_camera_signs` | yes/no | `false` | warnings before the speed cameras of OpenStreetMap. They are the Spanish signs |
| `km_post` | object | `null`: no posts | kilometre posts, below |
| `chevron` | object | **required** | curve panels, below |
| `town` | object | **required** | town entry and exit signs, below |
| `pass` | object | **required** | mountain pass signs, below |
| `direction` | object | **required** | direction signs, below |
| `road_codes` | object | **required** | road codes (`N-403`, `SP25`) and their colours, below |

**`km_post`**: a white post with a coloured head that carries the road code, and the number in black.

| Field | Type | Default | What it does |
|---|---|---|---|
| `head` | object or `"road"` | **required** | `{"bg": colour, "fg": colour}`: background and letters of the head, the same on every road. `"road"`: those of the code of each road in `road_codes.colors` |

**`chevron`**: the panels on the outside of tight curves.

| Field | Type | Default | What it does |
|---|---|---|---|
| `kind` | `"tb"` or `"module"` | **required** | `tb`: a panel twice as wide as high, with three chevrons. `module`: a square with a single one from side to side |
| `bg`, `fg` | colour | **required** | background and chevrons |
| `size` | `[width, height]` in m | **required** | real size. The drawing is stretched to it: keep 2:1 for `tb` and a square for `module` |
| `outline` | colour | `null`: none | thin line around a `tb` panel |

**`town`**: the sign with the name of the town, and the same one with a bar across it on leaving.

| Field | Type | Default | What it does |
|---|---|---|---|
| `bg`, `fg` | colour | **required** | background and letters |
| `frame` | colour | **required** | line around the sign, 2.5 cm from the edge |
| `frame_width` | number, m | `0.022` | thickness of that line |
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
| `names` | list of texts | `["name"]` | OpenStreetMap tags with the name, in the order they are written. Those that exist and are different go joined with " / ": `["name:es", "name"]` writes `Puerto del Viento / Haizea mendatea` |

**`direction`**: the arrows at a junction and the advance sign before it. One background for all of them.

| Field | Type | Default | What it does |
|---|---|---|---|
| `bg`, `fg` | colour | **required** | background; letters, arrows and border |
| `border` | `"edge"` or `"line"` | **required** | `edge`: the border reaches the edge of the plate. `line`: a thin line a little inside it |

**`road_codes`**: the coloured box with the code of a road on the direction signs.

| Field | Type | Default | What it does |
|---|---|---|---|
| `colors` | list of rules | **required** | background and letters of the box: the first rule that fits the road wins |
| `outline` | colour | `null`: none | line around the box |
| `pattern` | [regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax) | one to four capitals, and a number: `M-501`, `SP25`, `N 205`, `AV-P-703` | how a code starts. A road whose reference does not fit it has a name, not a code, and gets no box. In JSON a backslash is written twice: `"\\d"` |

Fields of each rule of `colors`:

| Field | Type | Default | What it does |
|---|---|---|---|
| `bg`, `fg` | colour | **required** | background and letters |
| `prefix` | list of texts | any code | the code starts exactly with one of these texts: `["A-", "AP-"]` |
| `class` | `"primary"`, `"secondary"` or `"tertiary"` | any class | class of the road on the map |

A rule with `prefix` and `class` needs both. The last rule, and only that one, has neither: it is for the rest of the
roads. A kilometre post with `"head": "road"` does not know the class of its road, so rules with `class` are skipped there.

```json
"colors": [
  {"prefix": ["A-", "AP-"], "bg": "#143C96", "fg": "#F5F5F0"},
  {"class": "primary", "bg": "#F08214", "fg": "#161616"},
  {"bg": "#FAC800", "fg": "#161616"}
]
```

### Inheritance

With `inherit`, the country starts from the signs of another one, and its file only has what is different:

```json
"signs": {"inherit": "IT", "town": {"bar": "#0000FF"}, "km_post": null}
```

- An object (`town`, `pass`…) is mixed field by field: here only the colour of the bar changes, and the rest of the town sign
  is the Italian one.
- Anything else, also the whole list of `colors`, is replaced.
- `null` takes off something optional: no kilometre posts here. It is accepted where the default above is `null`.
- A country can inherit from one that inherits. The defaults are applied at the end, to what nobody says.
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
`tools/sign_art.py`, with a name that any country can use.

The signs of a country are used where OpenStreetMap has a region (`admin_level=4`) of it with an `ISO3166-2` code; in the
rest, choose the country with `SIGN_STYLE` or `SIGN_STYLE_DEFAULT` (its code in lower case: `"fr"`).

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
| `options` | object | none | values written into `config.py`: `DEM_SOURCE`, `ORTHO`, `CATASTRO_SOURCE` and `SIGN_STYLE_DEFAULT` ([config reference](../docs/config-reference.md)) |
| `notes` | list of texts | a line saying that the sources have to be chosen | what was chosen and why. `new_map.py` prints them, the app shows the first one |
| `zones` | list of objects with `name`, `area`, `options` and `notes` | none | parts of the country with other sources. The first zone that holds the place adds its `options` to those of the country (and wins over them), and its `notes` replace them |

The areas of the countries are rough outlines, on land usually within 1 km of the border and in places 2 km or more off
(mountains), and loose at sea: enough to propose, not a border. Neighbours have the same points on the border they share, so that there is no gap or overlap
between them: move a point in both files. Near a border the user can choose the country (`new_map.py --country`, or the
**Country** list of the app). A country with a folder and no sources has only its `area`.

## Region sign panels

The automatic region signs (`tools/region_signs.py`, `REGION_AUTO`) put one sign where a road crosses a region
(OSM `admin_level=4`, e.g. `ES-CL`) or province (`admin_level=6`, e.g. `ES-AV`) boundary. The code is the
`ISO3166-2` tag of the OSM boundary, and the country is its first two letters: a crossing into another country shows
`entry.json`. A boundary without that tag is not seen, so a country whose `admin_level=4` areas have no code gets no
country sign.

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
