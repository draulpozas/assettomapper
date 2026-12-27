# The test map, drawn in JOSM

The scene of `testbed` is `maps/testbed/testbed.osm`: its roads, buildings, woods, water, power lines, walls and border, and also
its relief and what its photo shows. To add a test case, draw it there with [JOSM](https://josm.openstreetmap.de/); there is no code to
change.

`tools/synth_map.py` turns the file into the data of a real map (`maps\testbed\data\`). The files of `data\osm\` come from **the same
Overpass queries as those of a real map**: the .osm answers them instead of the servers (`tools/providers/osm_file.py`). So something that is
drawn but does not reach the track may be missing in a query, as it would be on a real map.

## Add something

1. Open `maps/testbed/testbed.osm` in JOSM. It is in the Atlantic, west of Portugal, where OpenStreetMap has nothing.
2. Draw with the normal tags of OpenStreetMap. A road needs `highway`, and `ref` or `name`.
3. Save, and build:

   ```powershell
   powershell -ExecutionPolicy Bypass -File maps\testbed\chain.ps1
   ```

   To see only the network, in seconds: `synth_map.py` and `network.py`, both with `--map testbed`; then look at
   `maps\testbed\out\network.png`.

**Never upload the file to OpenStreetMap**: everything in it is invented. It is marked `upload='never'`, and JOSM refuses to upload it.
Do not download real data into it either.

What to know:

- **Every road drawn is in the map**, also those that `INCLUDE` does not name (`network.py` lists them in its log). Tracks (`track`) and
  `service` roads are only data, unless `INCLUDE` or `WAY_INCLUDE` name them. To leave a road out, put its id in `WAY_EXCLUDE` (its id in JOSM without the minus sign).
- The map ends at `WINDOW` in `maps/testbed/config.py`: 2 × 3 km, and what is outside is only seen from afar.
- The species of a wood is that of the nearest place of `STANDS` in the config; the wood itself is drawn (`landuse=forest`).
- Starts, widths, bumpiness and the AI loop are still options of the config, as on any map.
- After a change of the roads, `maps/testbed/network.json` changes too. Commit both: `selftest_route.py` checks that they agree.
- A query that the .osm does not understand stops with `Overpass query for testbed.osm, not understood`. Add what it uses to
  `tools/providers/osm_file.py`.

## Relief

The ground is a gently sloping plain with things on it. They use tags of this project, `synth` and `synth:*`, which do not exist in OpenStreetMap and are
left out of `data\osm\`. All lengths and heights are in metres, with a point for the decimals.

| Draw | Tags | What it makes |
|---|---|---|
| a node, only one | `synth=base`, `ele`; `synth:slope_e`, `synth:slope_n` (m per m), `synth:rough` | the plain: its height at that node, its slope to the east and the north, its undulation |
| a node | `synth=hill`, `synth:height`, `synth:radius` | a rounded hill. At `radius` from the top it still has 60 % of its height |
| a way along the crest | `synth=ridge`; `synth:height` in its nodes or in the way; `synth:left:width`, `synth:right:width` | a range of mountains, with the distance from the crest to the foot of each side. `synth:left:rest` = part of the height that stays beyond the foot; `synth:left:straight` = from 0 (rounded slope) to 1 (straight) |
| a node | `synth=crag`, `synth:height`, `synth:radius`, `synth:step` | rough ground on a hillside: knobs, and ledges `step` apart |
| a way along the foot | `synth=cliff`, `synth:height`, `synth:side` (`left` or `right`) | a rock face, up from the way on that side (a negative height goes down). `synth:slope` of the face, `synth:width` of the high ground, `synth:fade` of its back, `synth:taper` of its ends, `synth:rough` |
| a `waterway`, or a way with `synth=valley` | `ele` in its nodes = the water; `synth:floor` = half the width of the bottom; `synth:bank_slope`, `synth:bank` | a valley cut through all of the above. The nodes can change `ele`, `synth:floor` and `synth:bank_slope`. `synth:width` = width of the water |
| a road | `ele` in its nodes | the ground is cut and filled to that height, except on bridges and in tunnels. Between two nodes with `ele` the slope is even; the ends without it take the ground. `synth:platform=yes` on the way does it with no `ele` at all |
| an area with `natural=water` | `ele` | a flat lake: draw it up to its banks |

A road without `ele` lies on the ground as it is, and the build works out its profile, as on a real map.

`synth:ground=meadow` on a hill or a ridge paints meadows on it instead of fields, and bare rock where it is steep or high.

## Photo

Each area is painted according to its tag: `forest` and `wood` (crowns), `farmland`, `meadow`, `grassland`, `scrub`, `bare_rock`, `scree`, water, car
parks and petrol stations; also buildings, dams, streams and the asphalt of the roads. Three things need a tag of their own:

- `synth:paint` = `rock`, `asphalt` or `soil` on an area: it is painted, but the data do not say what it is.
- `synth:spacing` on a crop: the metres between the rows, and between the trees of a row (`6;4`), or only between the rows (`2.7`).
  `synth:angle` turns them (degrees).
- `synth:width` on a road: the width of its asphalt. On one of its nodes, from there on.

A new colour is a line of `AREAS` in `tools/scene_osm.py`.

## The other test scenes

`river.py`, `route.py`, `islands.py`, `covered.py` and `lush.py`, in the same folder, are still made by code in `synth_map.py`: their selftests need its exact
geometry. A config of your own can use another drawing with `SCENE = "<file>.osm"`, with the file next to the config.
