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
  signs.json          the generic European signs, which every country starts from: a preset, not a country
  ATTRIBUTION.txt     where its figures come from
```

Every file is optional. Only `tools/countries.py` reads these folders.

## Adding a country, from start to finish

1. **Make the folder**, `countries/<ISO>/`, with a `country.json` that has only `name`: its roads already have the generic European signs.
   `entry.json`, the [panel on entering the country](#region-sign-panels), can be there already.
2. **Look at them**: `.venv\Scripts\python.exe tools\sign_sheet.py <ISO>` draws all of its signs in one picture, in seconds and without
   any map. Look up in the regulations of the country what is different, and note the source of each sign: colours, curve panel, town entry and
   exit, mountain pass, direction signs, road codes, kilometre posts, and the warnings.
3. **Write only what is different** in [`signs`](#fields-of-signs), from the least to the most: another colour
   ([`colors`](#colours-with-a-name)), another field of a sign, another [drawing](#drawings-shapes-and-designs). Draw the sheet again after each change.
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

A text file in [JSON](https://www.json.org/), with straight quotes and no comments. Only `name` is needed: a country
without `signs`, or without a folder, has the generic European signs of [`_europe/signs.json`](_europe/signs.json).

```json
{
  "name": "San Marino",
  "signs": {"inherit": "IT"}
}
```

| Field | Type | Default | What it is |
|---|---|---|---|
| `name` | text | **required** | name of the country, in English |
| `signs` | object | the generic ones | what its signs look like: [the fields below](#fields-of-signs) |
| `sources` | object | none | the services its elevation, orthophoto and buildings are downloaded from: [sources](#sources) |
| `new_map` | object | no new maps of its own | where the country is and what a new map there starts with: [new maps](#new-maps) |

The easiest way to write one is to copy the `country.json` of the country that looks most like it
([`ES`](ES/country.json), [`IT`](IT/country.json), [`CH`](CH/country.json), [`FR`](FR/country.json)) and change what is different.

Types used below:

- **colour**: `"#RRGGBB"`, for example `"#C8141E"`, or the name of one of [`colors`](#colours-with-a-name), for example `"red"`;
- **number**: from 0 to 1000, without quotes, with a point for the decimals (`0.03`);
- **yes/no**: `true` or `false`, without quotes.

The **generic** value of a field is the one of `_europe/signs.json`, which a country has if it says nothing. The defaults below are those of a
file that has the object and leaves the field out, also in what it inherits.

### Fields of `signs`

| Field | Type | Default | What it does |
|---|---|---|---|
| `inherit` | folder of a country, `"IT"`, or of a preset | `"_europe"` | takes the signs of that country, or what the preset has; see [inheritance](#inheritance) |
| `colors` | `{name: colour}` | those inherited | [colours with a name](#colours-with-a-name) |
| `measures` | `{name: metres}` | those inherited | [measures with a name](#measures) |
| `shapes`, `designs` | objects | the generic ones | the [drawings](#drawings-shapes-and-designs) of all the signs |
| `font` | text | the one of AssettoMapper | file of the letters (`.ttf`, `.otf`) in the folder of the country, for all its signs. Its licence has to allow redistribution, and goes in `ATTRIBUTION.txt` |
| `decimal` | text | `","` | decimal separator: `1,5 km` |
| `thousands` | text | `""` | thousands separator of the altitudes: `"."` writes `1.773 m` |
| `km_post` | object or `null` | `{"kind": "post"}` | kilometre posts, below; `null`: none |
| `chevron` | object or `null` | `{"kind": "module"}` | curve panels, below; `null`: none |
| `town` | object | the generic one | what is written on the town signs, below |
| `pass` | object | the generic one | what is written on the mountain pass signs, below |
| `direction` | object | the generic one | what is written on the direction signs, below |
| `road_codes` | object | the generic one | road codes (`N-403`, `SP25`) and their colours, below |

**`km_post`**: which drawing stands at each kilometre.

| Field | Type | Default | What it does |
|---|---|---|---|
| `kind` | name of a design | **required** | the usual post. The generic one, `post`, is a white post on the ground with a coloured head |
| `every` | list of `{"km": 10, "kind": "tall"}` | `null`: none | another drawing at the kilometres that are a multiple of `km` (a whole number). At one that fits several, the first of the list |

The generic post has two colours of its own, `post_head` and `post_text`: those of the code of each road (`road.bg` and `road.fg`), unless the
country gives them others in its `colors` (Italy: always red and white).

**`chevron`**: the panels on the outside of tight curves.

| Field | Type | Default | What it does |
|---|---|---|---|
| `kind` | name of a design | **required** | the panel that points to the right; the one to the left is its mirror. The generic one, `module`, is a square with one chevron, of the colours `chevron_bg` and `chevron_fg` |
| `size` | `[width, height]` in m | that of the design | real size, if it is another one. The drawing is stretched to it |
| `narrow` | list of widths in m | `null`: none | narrower panels, from the widest to the narrowest, for the curves without room for the normal one: the same drawing, cut. All the panels of a curve are the same size: the one of which most fit |
| `apart` | number, m | `null` | for long panels: m along the road between two of them. They are also turned each to its own driver, clear of the asphalt from end to end and at least 6 m from the next one |

These three say what is **written**; what the signs look like is in their [designs](#drawings-shapes-and-designs) (`town`, `townend`, `pass`,
`arrow_r`, `arrow_l`, `advance`).

| Field | Type | Generic value | What it does |
|---|---|---|---|
| `town.upper` | yes/no | `true` | writes the name of the town in capitals |
| `pass.wrap` | number | `20` | a name with more letters than this goes in two lines; `0` = never |
| `pass.ele_text` | text with one `{}` | `"{} m"` | the altitude, with `{}` in the place of the number: `"{} m s.l.m."` |
| `pass.names` | list of texts | `["name"]` | OpenStreetMap tags with the name, in the order they are written. Those that exist and are different go joined with " / ": `["name:es", "name"]` writes `Puerto del Viento / Haizea mendatea`. There is no way to say "the second only if there is no first" |
| `direction.upper` | yes/no | `false` | writes the names of the towns in capitals |
| `direction.distance` | text with one `{}` | `"{}"` | the distance on the arrows, with `{}` in the place of the number: `"{} km"` |

**`road_codes`**: the codes of the roads and their colours. The box they are written in is the design `code`.

| Field | Type | Generic value | What it does |
|---|---|---|---|
| `colors` | list of rules | one: white, black letters | background and letters of the box: the first rule that fits the road wins. The kilometre posts use them too |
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
  {"prefix": ["A-", "AP-"], "bg": "blue", "fg": "white"},
  {"class": "primary", "bg": "orange", "fg": "black"},
  {"bg": "yellow", "fg": "black"}
]
```

### Colours with a name

```json
"signs": {
  "colors": {"road_blue": "#005496", "direction_bg": "road_blue", "direction_fg": "white"}
}
```

`colors` gives names to colours, and any field that takes a colour takes one of those names: lower case, digits and `_`. A colour is
written once, and changing it there changes it in all the signs. A name can also stand for another name (`{"frame": "black"}`).

[`_europe/signs.json`](_europe/signs.json), which every country inherits without asking, has the common colours (`white`, `black`, `red`, `blue`…) and
those of the parts of its drawings. A country changes any of them for its own signs only, by giving it another value in its
`colors`: `"warning_bg": "yellow"` makes all its warnings yellow, and nothing else has to be written.

| Name | Part |
|---|---|
| `warning_bg`, `warning_frame`, `warning_fg` | the warning triangles |
| `chevron_bg`, `chevron_fg` | the curve panel `module` |
| `post_head`, `post_text` | the kilometre post `post` |
| `town_bg`, `town_fg`, `town_frame` | town signs: background, letters and the line around |
| `townend_frame`, `town_bar` | the exit sign: its line, if it is another one, and its bar |
| `pass_bg`, `pass_fg` | pass signs: background; letters, line and mountain |
| `direction_bg`, `direction_fg` | arrows and advance signs: background; letters and diagram |
| `direction_edge`, `direction_line` | their rim and the thin line inside it. White signs with a black rim: `direction_fg` and `direction_bg`, the generic ones. Blue signs with a white line: the other way round |
| `code_line` | the line around the box of a road code. `"road.bg"`: none to be seen |

### Measures

`measures` gives names to metres, like `colors` to colours, for the measures that change from one country to another in the same drawing:

| Name | Measure |
|---|---|
| `town_radius`, `pass_radius` | rounding of the corners; `0` = square |
| `town_line` | thickness of the line of the town signs |
| `townend_line` | that of the exit sign, if it is another one |

So the French town signs, with a thick red line on entry and a thin black one on exit, are the generic ones with this:

```json
"colors": {"town_frame": "red", "townend_frame": "black"},
"measures": {"town_radius": 0.08, "town_line": 0.06, "townend_line": 0.022},
"designs": {"townend": {"base": "townend_up"}}
```

### Nothing twice

A colour that two countries use goes in `_europe`, not in both: `selftest_countries.py` fails if a colour, a shape or a design is in two
files, if a colour is written without a name, or if a field says what the country would have without it.

### Drawings: shapes and designs

A **design** is the drawing of a sign: a plate of a size in metres, how it stands, and a list of figures drawn one on top of another. A **shape** is a
figure with a name, that the designs use. Neither needs any code. This is the Spanish kilometre plate (S-572):

```json
"designs": {
  "plate": {"size": [0.4, 0.6], "px": 200, "mount": {"on": "post", "height": 0.7}, "draw": [
    {"rect": [0, 0, 0.4, 0.6], "radius": 0.04, "fill": "post_head"},
    {"rect": [0.0308, 0.1952, 0.3688, 0.5672], "radius": 0.01, "fill": "white"},
    {"text": "{ref}", "at": [0.2, 0.1392], "cap": 0.0872, "max": 0.344, "fill": "post_text"},
    {"text": "km", "at": [0.2, 0.3192], "cap": 0.076, "max": 0.304, "fill": "black"},
    {"text": "{km}", "at": [0.2, 0.5088], "cap": 0.1128, "max": 0.304, "fill": "black"}]}
},
"km_post": {"kind": "plate"}
```

All the measures are metres on the real sign, from its **top left corner**: x to the right and y downwards. The official drawings usually give them
in millimetres or centimetres. A measure can also be a sum in quotes, with `w` and `h`, the width and height of the plate, and the names of
`measures`: `"w-0.025"`, `"h/2"`, `"0.4h+town_line"`.

**These names are signs**: a design with one of them is what that sign looks like, and it is placed where it is needed. `null` takes the sign
off in that country. The others are placed only if something names them (`km_post`, `chevron`, `base`, `mirror`).

| Name | Sign | What can be written on it |
|---|---|---|
| `curve_r`, `curve_l`, `curves_r`, `curves_l` | dangerous curve, and series of curves, the first one to the right or to the left | |
| `cross`, `roundabout`, `narrow` | junction, roundabout ahead, the road narrows | |
| `yield`, `stop`, `round_ahead` | give way, stop, roundabout (at its entry) | |
| `adv` | advisory speed, under a curve sign | `{speed}` |
| `len` | length of a series of curves, under its sign | `{length}` |
| `radar`, `radar_tramo` | speed camera, and average-speed section, 1 km before (only Spain has them) | `{speed}` in `radar` |
| `dist` | length of that section, under its sign | `{length}` |
| any in `km_post` | kilometre post | `{ref}`, `{km}` |
| `town`, `townend` | entry to a town and exit from it | `{name}`, with a line for each language, or `{first}` and `{others}` |
| `pass` | top of a mountain pass | the same and `{altitude}` |
| `arrow_r`, `arrow_l` | arrow at a junction, to the right and to the left | `{ref}`, `{names}`, `{distances}` |
| `advance` | sign before a junction, with its diagram | `{ref}`, `{names}`, in the label of each road |
| `panel_…` | [region signs](#region-sign-panels) | any text of the panel |

Fields of a design:

| Field | Type | Default | What it does |
|---|---|---|---|
| `size` | `[width, height]` in m | **required**, or `content` | the plate |
| `content`, `pad`, `ratio` | | | instead of `size`, a plate that [stretches](#signs-that-stretch) |
| `mount` | object | **required** | `{"on": "post", "height": 1.5}`: on a post, with its lower edge at that height. `{"on": "ground", "sink": 0.1}`: it stands on the ground by itself, that much of it buried |
| `draw` | list | **required** | the figures, below, from the back to the front |
| `radius` | number, m | `0` | rounded corners of the whole plate: nothing is drawn out of them |
| `px` | whole number | 400 per metre | width of its picture. Only for a sign seen from close by, or a very large one |
| `base` | name of a design | none | draws on top of that design, with its plate, instead of `size`. `"base": "triangle"` and one figure make a warning |
| `mirror` | name of a design | none | the same as that one, seen in a mirror. It goes alone |

Where there is no figure, there is no plate: the outline of a sign, and of its grey back, is that of what is drawn.

Figures of `draw`. Each one has **one** of these fields, and `fill`, its colour:

| Field | Figure | Other fields |
|---|---|---|
| none | the whole plate | `outline` |
| `rect`: `[x0, y0, x1, y1]` | rectangle | `radius` of its corners, `outline` |
| `circle`: `[x, y, radius]` | circle | `outline` |
| `line`: list of `[x, y]` | a line through those points | `width` (**required**) |
| `polygon`: list of `[x, y]` | polygon | `outline`; `inset`: its sides moved that much inwards; `radius` of its corners, if it has no dents: they are rounded inwards, so the sharp ones can be outside the plate |
| `shape`: name | a shape | `at`: `[x, y]`, how far it is moved; `scale`; `every`: repeats it to the right every so many m; `mirror`: `true` |
| `arc`: `[x, y, radius, from, to]` | arc with an arrowhead at its end, in degrees from the right, anticlockwise | `width` of the stroke (**required**) |
| `text`: `"{km}"`, `"STOP"` | a line of text | `at`: `[x, y]`, the middle of its baseline; `cap`: height of the capitals; `max`: it is made smaller to fit this width. Or `box`: `[x0, y0, x1, y1]`, letters stretched to fill it |
| `image`: `"file.png"` | a picture, without `fill` | `box` it has to fit in (**required**). The file goes in the folder of the country, and in its `ATTRIBUTION.txt` |

- `content` (without `fill`) puts a [piece](#signs-that-stretch) in the middle of a `box` (**required**), with its letters as small as they need to fit. `align`: `"left"` or `"right"`.
- `outline`: `{"color": …, "width": 0.01}`, a line inside the edge. With it, `fill` can be left out.
- `only`: `["N-"]`: the figure is only on the roads whose code starts with one of these. In kilometre posts.
- The colours `road.bg` and `road.fg` are those of the code of the road (`road_codes.colors`). In kilometre posts and direction signs, also through another name, such as
  `post_head`.

A **shape** is a list of points `[[0, 0], [0.5, 0], …]`, or the text of the `d` of a path of an SVG file, in metres: `"M 0 0 h 0.5 v 0.2 Z"`, with the
commands M, L, H, V, C and Z, in capitals or not. Where two parts of a path overlap there is a hole. Official drawings are often free on
Wikimedia Commons: check the licence of each one, note it in the `ATTRIBUTION.txt` of the country, and convert its units to metres.

#### Signs that stretch

The plate of a sign with a text of any length (town, pass, direction) is as large as its text. Such a design has `content` instead of `size`:

| Field | Type | Default | What it does |
|---|---|---|---|
| `content` | piece, below | **required** | what the plate is made for |
| `pad` | `[sides, top and bottom]` or `[left, top, right, bottom]` in m | **required** | margins around it. Those of the sides can use `h`: the tip of an arrow |
| `ratio` | number | `0` | the plate is at least this many times as wide as it is high |

The figures of `draw` go under the content, with `w` and `h` for the size that the plate has in the end. The figures of a design with this one as its `base`
go over it. The town sign and the exit sign:

```json
"town_plate": {"pad": [0.38, 0.26], "ratio": 1.6, "mount": {"on": "post", "height": 1.6},
  "draw": [{"radius": "town_radius", "fill": "town_bg"}],
  "content": {"text": "{name}", "cap": 0.3, "pitch": 0.54, "fill": "town_fg"}},
"townend": {"base": "town_plate", "draw": [
  {"line": [[0.05, 0.05], ["w-0.05", "h-0.05"]], "width": 0.075, "fill": "town_bar"}]}
```

A **piece** has one of these fields:

| Field | Piece | Other fields |
|---|---|---|
| `text`: `"{names}"` | a line of text, or several | `cap`, height of the capitals, and `fill` (**required**); `pitch`: from one line to the next; `align` |
| `shape`: name | a shape | `fill` (**required**); `scale`; `height` |
| `image`: `"file.png"` | a picture | `size`: `[width, height]` (**required**); `height` |
| `rect`: `[width, height]` | a rectangle, such as a rule between two lines | `fill` (**required**), `radius`. It can use `w` and `h`, the width and height of the other pieces: `["0.9w", 0.025]` |
| `design`: name | another design that stretches, with its plate: the box of a road code | `height` |
| `row`: list of pieces | from left to right | `gap` between them; `align`: `"top"`, `"middle"` or `"bottom"` |
| `column`: list of pieces | from the top down | `gap`, or `pitch`: from the middle of the last line of one to that of the first line of the next; `align`: `"left"`, `"center"` or `"right"` |
| `junction` | the diagram of an advance sign; only there, and always there | `fill`; `label`: the piece at the end of each road (both **required**) |

- A piece whose texts are all empty is left out, with its gap: an arrow to a road without a code has no box.
- `height` is the height a piece counts as, if it is not to push the others away: it sticks out evenly.
- `junction` is `{"width", "arm", "stem", "ring", "gap", "clear"}`, all in m: thickness of the arrows, length of the arms and of the road one
  comes by, radius of the roundabout, from an arrow to its label, and least distance between labels. Where each arm and label goes, so that nothing touches,
  is worked out by `tools/sign_junction.py`, for all the countries.
- In the `mirror` of a design that stretches the plate and its margins are turned round, and what is written is not.

A country can so change the look of these signs with `colors` and `measures`, choose another drawing of `_europe` (`{"base": "pass_icon"}`: passes with a small mountain;
`{"base": "townend_up"}`: the bar from the bottom left corner), or draw its own.

**An example**: a country with its stop sign in another shape, the kilometres of the generic post and a post of its own every 10 km.

```json
{
  "name": "Example",
  "signs": {
    "designs": {
      "stop": {"size": [0.9, 0.9], "mount": {"on": "post", "height": 1.5}, "draw": [
        {"circle": [0.45, 0.45, 0.45], "fill": "red"},
        {"text": "STOP", "at": [0.45, 0.54], "cap": 0.2, "max": 0.7, "fill": "white"}]},
      "big": {"size": [0.5, 1.6], "mount": {"on": "ground"}, "draw": [
        {"fill": "road.bg", "outline": {"color": "road.fg", "width": 0.02}},
        {"text": "{ref}", "at": [0.25, 0.3], "cap": 0.1, "max": 0.4, "fill": "road.fg"},
        {"text": "{km}", "at": [0.25, 0.6], "cap": 0.18, "max": 0.4, "fill": "road.fg"}]}
    },
    "km_post": {"every": [{"km": 10, "kind": "big"}]}
  }
}
```

### Inheritance

With `inherit`, the country starts from the signs of another one, and its file only has what is different:

```json
"signs": {"inherit": "IT", "colors": {"town_bar": "#0000FF"}, "km_post": null}
```

- An object (`colors`, `pass`…) is mixed field by field: here only the bar across the exit signs changes, and the rest of them
  is as in Italy.
- Anything else, also the whole list `road_codes.colors`, is replaced.
- A design is replaced whole: to change part of the drawing of another one, use `base` or its colours.
- `null` takes off something optional: no kilometre posts here. It is accepted in `km_post`, `chevron`, each design, and where the default above
  is `null`.
- A country can inherit from one that inherits.
- A colour of `colors` that changes, changes in all the inherited signs that have it: `"colors": {"direction_bg": "#1A67BB"}`.
- Without `inherit`, a country starts from the preset `_europe`. A preset is a folder with a name like `_europe` and a `signs.json` with the
  same fields as `signs`, any of them; it can inherit from another. Countries with signs of another family (those of America, say) can have
  their own preset and name it in `inherit`: only what they share is written there, once.
- The option `SIGN_VMAX = {"it": 80}` of a map also counts for the countries that inherit from Italy.

### Checking it

```
.venv\Scripts\python.exe tools\selftest_countries.py            every country.json is well written
.venv\Scripts\python.exe tools\sign_sheet.py ES FR --out .      all the signs of those countries, with their region signs: signs_es.png, signs_fr.png
```

Any mistake (an unknown or misspelt field, another type, something missing) is named with its file and field:
`countries/FR/country.json: signs.pass.wrap: must be a number from 0 to 1000`. No map can be built or created until it is
corrected. The app opens without that country and shows the message under the map.

Two more to compare the signs before and after a change: `selftest_countries.py --snapshot <folder>` and `--compare <folder>`.

Not data, but the same for every country: where each sign goes (`tools/signs.py`), which towns the direction signs name (`tools/direction_signs.py`)
and how the arms of an advance sign are set apart. Not possible yet: distances in miles, and letters that the font does not have.

The signs of a country are used where OpenStreetMap has a region (`admin_level=4`) of it with an `ISO3166-2` code. Where there
is none (Portugal, Slovenia, San Marino, the Vatican...), its national boundary (`admin_level=2`, `ISO3166-1`) says the country.
Where neither is known, choose with `SIGN_STYLE_DEFAULT` (its code in lower case:
`"fr"`), and `SIGN_STYLE` puts the signs of one country in the whole map. At a pass on a border, the sign on each side is of the country it stands in.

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

A map is in one CRS, in Europe ETRS89 (`EPSG:258xx`) and elsewhere WGS 84 (`EPSG:326xx`, or `EPSG:327xx` in the southern hemisphere), also where it crosses into the zone, or the country, of another one. The service is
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
| `res` | number | that of the map | metres per pixel, for a coarse photo: it is asked for at that size and enlarged, and from 3 m on no road is measured on it |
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

### The whole world: `_world/sources.json`

The reserve: the sources of the places that no country serves ([what they are](../docs/data-sources.md#places-without-sources-of-their-own)). It has `sources`,
with the same fields as those of a country, and `options`, with the name that a new map writes in `DEM_SOURCE` and `ORTHO`. The elevation
in `options` is the first of a chain: the program goes along its `fallback` to the first source that has something in the place.

A country with sources of only one kind takes the other one from here. When you add a country, its own sources are worth it only if they are better than these.

Two more types of elevation are for services that are not asked for a box. They can also be used in a country or in one map:

- `"terrarium"`: tiles of a web map with the heights in their colours. `url` has `{z}`, `{x}` and `{y}`. A tile that does not exist is a place without data;
- `"cog"`: a GeoTIFF in tiles for the whole world, or one for each degree, read by ranges of bytes. `url` can have the south-west corner of the degree, as `{lat}`
  and `{lon}` (`45`, `m35`), `{lat10}` and `{lon10}` (that of 10 degrees: `p40`, `m40`), or `{N}` and `{E}` (`N45`, `W005`). Its CRS is read from the file.

Their fields are those of [elevation](#elevation), without `layer`, `crs` nor `tile`, and these. `sea` can go together with `fallback`:

| Field | Type | Default | What it does |
|---|---|---|---|
| `zoom` | whole number | **required** in `terrarium` | zoom of the tiles for the relief of the map |
| `index` | text | none | `terrarium`: a PMTiles file that says which models each tile is made of, with their resolution, producer and licence |
| `best` | number | any | `terrarium`: only the models of this many metres or finer count |
| `filler` | text | none | `terrarium`: name of the elevation source that the service fills its gaps with. Where the tiles are a copy of it, they count as without data |
| `smooth` | number | `1` | how much more the grade line of the roads is smoothed on this model. For any type |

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
| `crs` | text, `"EPSG:25830"` | the UTM zone of the place | projection of its new maps, when its elevation service serves only one |
| `options` | object | none | names written into `config.py`: `DEM_SOURCE`, `ORTHO` and `CATASTRO_SOURCE` (a [source](#sources), of this country or of another) and `SIGN_STYLE_DEFAULT` (a country) |
| `notes` | list of texts | what the sources of the whole world are like there | what was chosen and why. `new_map.py` prints them, the app shows the first one |
| `zones` | list of objects with `name`, `area`, `options` and `notes` | none | parts of the country with other sources. The first zone that holds the place adds its `options` to those of the country (and wins over them), and its `notes`, if any, replace them. An enclave with the sources of the country goes first, with only `name` and `area` |

The areas of the countries are rough outlines, on land usually within 1 km of the border and in places 2 km or more off
(mountains), and loose at sea: enough to propose, not a border. Neighbours have the same points on the border they share, so that there is no gap or overlap
between them: move a point in both files. Near a border the user can choose the country (`new_map.py --country`, or the
**Country** list of the app). A country with a folder and no sources has only its `area`, and its maps take [those of the whole world](#the-whole-world-_worldsourcesjson).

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

```json
{
  "style": "eu",
  "title": "ITALIA"
}
```

`style` is the drawing: the design `panel_<style>` of the country of the panel or, if it does not have it, of `_europe` or of any other country. The other
fields are what is written in it, in the place of `{title}`, `{subtitle}`…, and `shield` or `image`, the name of a picture. `size`, in m, only if it is not
that of the design: the drawing adapts to it where its measures have `w` and `h`.

| Style | Drawing | In |
|---|---|---|
| `eu` | blue with the stars of the European Union: `title` | [`_europe`](_europe/signs.json) |
| `ch` | the Swiss one, with its flag: `title`, `subtitle` | [`CH`](CH/country.json) |
| `green`, `green_big` | coat of arms and two lines, `top` and `bottom`: with a rule between them, or with the second one large | [`ES`](ES/country.json) |
| `red` | coat of arms, `title` and `subtitle` | [`ES`](ES/country.json) |
| `brown` | picture (`image`), `top` and `bottom` | [`ES`](ES/country.json) |

A country with a sign like no other draws its own, as any [design](#drawings-shapes-and-designs), with `size`:

```json
"panel_wide": {"size": [3.0, 1.0], "mount": {"on": "post", "height": 1.4}, "draw": [
  {"radius": 0.05, "fill": "blue"},
  {"image": "{shield}", "box": ["0.1h", "0.1h", "0.9h", "0.9h"]},
  {"text": "{title}", "at": ["w/2+0.5h", "0.62h"], "cap": "0.3h", "max": "w-1.2h", "fill": "white"}]}
```

A panel that can go joined with that of the province, one under the other when both change, has its fields inside `row`:

```json
{
  "row": {"style": "green_big", "shield": "escudo_avila.png", "top": "PROVINCIA DE", "bottom": "ÁVILA"}
}
```

In a row, `shield` is `<code>.png` if it is not said, and `style`, `green`. `"big_bottom": true`, the former way to say `green_big`, still works.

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
