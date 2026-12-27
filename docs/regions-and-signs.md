# Signs, sign styles and region signs

All signs are placed automatically from the road geometry, the towns and the boundaries in OSM. The config only
adjusts them. The signs are drawn into one texture atlas by `tools/sign_art.py`. Sign texts (town names, "Puerto
de…", "centro abitato") are in the language of each country, as on real signs.

## The signs of each country

| Code | Country | Look |
|---|---|---|
| `es` | Spain | white town signs with a black border (S-500; exits with a red stripe), blue curve panels of 1.60 x 0.40 m with four white chevrons (of 0.80 m with two, or 0.40 m with one, where there is no room), kilometre plates on a small post (S-572) and a post 1.80 m high every 10 km (S-574 with the coat of arms on the N- roads, S-575 on the others), direction signs in white/black with coloured road-code boxes. The colour of a road is that of its network: red N-, orange first regional level (`primary` in OSM), brown second (`secondary`; S-440 of the 2025 regulation, many real signs are still green) and yellow third |
| `it` | Italy | black curve modules with white chevrons, "centro abitato" with rounded frame, blue direction signs |
| `ch` | Switzerland | blue town signs, white curve panels with black chevrons, no kilometre posts |
| `fr` | France | town names in capitals: red frame on entry (EB10), thin black one and a red bar on exit (EB20); blue square curve panels with one chevron (J4); black pass signs (E31); white direction signs with names in capitals (D21, D42); road codes and kilometre posts red for A and N, yellow for D, cyan for M and T, white for the rest. Not as the real ones: upright letters on the pass signs, the road code inside the direction signs and not above them, a town sign in every hamlet |
| `sm`, `va` | San Marino, Vatican City | those of Italy |
| any other | Portugal, Austria, Germany, Slovenia... | generic European signs: white town signs in capitals with a black frame, blue square curve panels with one chevron, white kilometre posts, white direction signs, road codes in black on white on every road, brown pass signs |

They are data, not code, down to the drawing of each sign: `countries/_europe/signs.json` has the generic ones, and
`countries/<ISO>/country.json` only what is different in a country. [countries/README.md](../countries/README.md) explains every
field, how to draw a sign and how to add a country. `python tools/sign_sheet.py ES` draws all the signs of a country in one picture, without a map.

`SIGN_STYLE = "auto"` (the default) takes the country of each point from the OSM boundary that contains
it, so a map across a border has the signs of both. That is the region (`admin_level=4`) with an `ISO3166-2` code; where
there is none, or the point is in the national boundary of another country (an enclave such as the Vatican inside Lazio),
the national boundary. Both are in `data/osm/boundaries.json`. A point whose
country is not known (at sea, or with no boundary at all) takes `SIGN_STYLE_DEFAULT` or, without it, the signs of the first point with a known
country, and the generic ones if there is none. A fixed country (`SIGN_STYLE = "it"`) applies to the whole map. When no boundary is found, the build log
says `sign style: no country boundary found, using the generic signs`.

## What is placed automatically

- **Kilometre posts**: every km, one on each side of the road, facing the driver of that direction, with the code of the road (its
  name in the network). Where a road crosses into another
  country and has another code there in OSM, the posts on that side have that one (`C-38`, then `D 115`), also in a `ROUTE`
  without `split_refs`, which joins both under one name; and its colour is that of the class of the road on that side. A name given in the config that is not a code of OSM is kept.
- **Town entry and exit**: per road, the stretch through each town is the union of its OSM `landuse=residential`
  areas, with gaps under 500 m filled. The entry sign is on one side and the exit sign of the same town is on the
  other side, at the same place.
- **Dangerous curves**: computed from a legal speed profile. A warning goes where the approach speed is at least
  20 km/h above the curve speed (≈ 5·√R km/h). Advisory speed plates go under curves of 60 km/h or less. A
  "series of curves" sign with a length plate is used for groups of 3 or more curves. The legal speed is
  taken as 90 km/h on the open road in every country, and 50 in towns. `SIGN_VMAX = {"ch": 80}` changes the first one for a
  country.
- **Chevron panels** on the outside of curves with a radius under 90 m.
- **Direction signs** at junctions of three or more roads where at least two branches lead to a town: an advance
  sign with the junction drawn at its angles, and arrows at the junction. Each branch shows the next town plus the
  towns of `DIRECTION_TOWNS` for which it is the shortest way. Choose them with
  `python tools/direction_signs.py --candidates`. A branch without a destination gets no arrow and no advance sign;
  where only two branches have one, the advance signs also draw the other roads, without names.
  On a roundabout's advance sign, each arm is drawn where it leaves the ring; where the roads go through the ring as a plain
  junction, in the direction its road leaves.
  On every advance sign, arrows that would merge are opened: at least 38° between them (28° on a roundabout's sign) and
  28° from the stem, keeping their left to right order and each on its side. So two roads that leave almost together are
  drawn further apart than they are. Names that would cover each other, an arrow, the ring or the stem move to another
  side of their arrow, which grows if needed.
  Where a road of the network ends but the real road goes on (the edge of the map, or a road you left out), it is
  followed through the OSM data (the window + 3 km), so towns outside the network are destinations too. A town that
  is farther than that is not found. A town with a much shorter way to the network by some side road is not shown
  through such an end. The log lists what each end leads to (`direction signs: CV-230 goes on at UTM …`).
- **Mountain passes**: name and altitude at the summit, one sign in each direction. They come from OSM
  `mountain_pass=yes` / `natural=saddle` nodes that really are the top of the road. At a pass on a border, each sign has the look and
  the language of the country it stands in. Adjust with
  `PASS_SIGNS = dict(add=[…], remove=[…])`; `python tools/pass_signs.py` checks them without a build.
- **Speed cameras** (where the country has the signs: Spain): a warning 1 km before each fixed camera of OSM (`highway=speed_camera`) in each direction,
  with an R-301 of its limit, and before each average-speed section (`type=enforcement` relation) a radar sign with a
  distance panel giving the length of the section. Not inside a town. They are decoration: the cameras do not exist.
  `SPEED_CAMERAS = dict(advance=…, fixed=…, sections=…)` or `None`; `tools\selftest_speedcams.py` checks it without a build.
- **Narrowing of the carriageway**: a P-17 warning 500 m before each place where the road gets 30 cm or more narrower
  (widths measured on the orthophoto, or `WIDTH_OVERRIDES`), on the right, in the direction in which it narrows. Not inside
  a town. `NARROWING_SIGNS = dict(advance=…, min_drop=…)` or `None`; `tools\selftest_narrow.py` checks it without a build.
- **Speed humps**: a hump warning (P-15a) 50 m before the first of each series, in each direction, also in towns.
  `TRAFFIC_CALMING = dict(signs=False)` leaves them out.
- **Roundabouts** (radius ≥ `ROUNDABOUT_MIN_R`): a roundabout warning, give-way and roundabout signs, and a painted
  give-way line. With `ROUNDABOUT_ISLANDS` the give-way and roundabout signs stand on the right of each entry.
- **Region signs** at border crossings (below).

Signs never stand on asphalt. A sign that would is moved up to 20 m along the road, made smaller, or dropped. In
tunnels and on bridges signs are hung from the wall or mounted on the parapet.

The build log line `signs that stood on the carriageway, another sign or a tunnel / bridge: …` counts the moved, smaller and dropped signs.
`out/signs.json` lists every sign with its mounting. `python tools/sign_views.py [--kinds curve_r,town] [--n 2]`
renders each sign close up from the built track into `out/signs_3d.png`. This needs Blender.

## Region signs

A large sign where a road enters a country, a region (OSM `admin_level=4`) or a province (`admin_level=6`). A country
without regions with a code in OSM (Portugal, Slovenia, San Marino, the Vatican, Andorra, Monaco...) is known by its
national boundary (`admin_level=2`): entering it or leaving it gives a country sign, if the country has a panel (San
Marino and the Vatican have none: the log says so), and nothing inside it gives one. It goes
in both directions and shows the panel of the area being entered. It is placed only where the road stays at least
`REGION_MIN_RUN` = 400 m inside the new area, so a border that runs along the road gives one sign, or none if the
road comes back.

`python tools/region_signs.py` lists the automatic signs of a map over its `network.json`, without a build.
`python tools/border_map.py` draws `out/border_signs.png` with every crossing.
`tools\selftest_countries.py` checks the region signs and the signs of each country on an invented map, without a build. With
`--snapshot <folder>` it saves every sign and panel as a picture with its size, and with `--compare <folder>` it says which ones
a change of the code has altered.

### The catalogue

The panels are in `countries/`, a folder per country: `countries/<ISO>/entry.json` for the entry to the country and
`countries/<ISO>/regions/<code>.json` for its regions and provinces. The code is the `ISO3166-2` tag of the OSM
boundary, for example `ES-AV`; the country is its first two letters. The format is described in
[countries/README.md](../countries/README.md#region-sign-panels). Two kinds of panel:

- a **row**, stacked with that of the province when both change: in Spain, green, with a coat of arms and two lines of text;
- a **complete panel** that stands alone.

What each one looks like is its `style`, a drawing in `countries/` like those of the other signs: `eu` (blue with the EU stars), the common one;
`ch`, only of Switzerland; and `green`, `green_big`, `red` and `brown`, of Spain. A country with another one draws its own there, without code.

The catalogue comes with entries for Spain, several Spanish regions and provinces, and some European countries
(AT, CH, DE, ES, FR, IT, PT, SI). Only two coats of arms are included, Ávila and Álava, because their licence allows
redistribution (see `countries/ES/ATTRIBUTION.txt`).

### Adding a region or a coat of arms

1. Create `countries/<ISO>/regions/<code>.json` (`countries/<ISO>/entry.json` for a country), or
   `maps/<id>/signs/<code>.json` for one map only. A file in the map's folder wins over the common one.
2. Put the image next to it: `shield` in the JSON, by default `<code>.png`. Use a PNG with transparency, a few
   hundred pixels high.
3. Record the source and licence of the image in the `ATTRIBUTION.txt` of the country. Coats of arms are official insignia. Only add
   images whose licence allows redistribution (public domain or a free licence), and remember that their use can be
   restricted by law even then.

Without the image the sign is left out, and the log says `region signs: no sign for lack of a coat of arms …`. A
crossing whose code has no JSON is listed as `region signs: no panel in the catalogue …`. No code change is needed
in either case.

Files of your own in the former `signs/regions/` are still read for now, and the build log says where to move them
([countries/README.md](../countries/README.md#the-former-signsregions)).

### Removing or placing region signs by hand

- `REGION_SIGNS_REMOVE = [(x, y)]` removes automatic signs within 150 m of a point.
- The map's own panels (a district, a wine route) are defined with `REGION_PANELS = {key: panel dict}`, using the same
  format as the catalogue JSON, with images in `maps/<id>/signs/`. They are placed with
  `REGION_SIGNS = [dict(road=, at=(x, y) of the border, toward=(x, y), panel=key, after=m)]`. A map with
  `REGION_SIGNS` places only those signs, unless `REGION_AUTO = True`.
