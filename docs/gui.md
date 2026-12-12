# The local GUI

A small web app to create a map, set its options and run the cheap checks without editing `config.py` by hand. It is
a Python server on your PC (standard library plus `pyproj`) and a Leaflet map in the browser. Nothing is installed
and nothing leaves the PC except the map tiles and the Leaflet library, which the browser loads from the internet.

```powershell
powershell -ExecutionPolicy Bypass -File tools\gui.ps1
```

It opens `http://127.0.0.1:8765/` (`-Port` and `-NoBrowser` change that). It uses the same workspace as every other
script ([install.md](install.md#optional-maps-in-another-folder)). `config.py` stays the only source of truth: the GUI
reads it and writes it back, so you can mix GUI edits and hand edits.

## New map

1. On the map, press **Rectangle** and drag, or press **A → B** and click the points of a road (at least two).
   - Rectangle: the window snaps to whole km in the UTM zone of the place (EPSG:25830 for all of Spain, as
     `new_map.py` does). The orange polygon is the real window; the text above the map gives its size.
   - A → B: corridor map (`CORRIDOR`); the window is the box around the points plus the margin, and the points are
     written as `ROUTE = dict(points=[(x, y), …])` (UTM, to the metre). `network.py` follows OSM roads through them,
     so click on the road; a point is snapped to the nearest road node. Add more points where the road makes a big
     bend or where there are two possible ways.
2. Type an id (lower case, digits, `_`) and a name, and press **Create map**. It runs `new_map.py` and, for a
   rectangle, writes the exact window you drew.

### Switching an option on

Options that are `None` when off (`CORRIDOR`, `HORIZON`, `TREES_FAR`, `TREE_VARIATION`, `TREE_SHADOW`, `VINEYARDS` in
Manual…) are a selector Off / On. Switching to On fills every field with the value the mapper really uses (see
[config-reference.md](config-reference.md)), and Save writes the **complete** `dict(...)`, so the config is valid without
typing anything; change what you want. Fields with no default (`VINEYARDS` `max_z`, `south_of`; `CORRIDOR` `wall`) stay empty
and are not written. Switching off and on again without saving keeps what you typed. An option that is already on (for
example `SLOPES = dict()`) is left as it is: an empty field means the default and is not written.

## Route points of an open map (A → B)

With a corridor map open (or any map that has `ROUTE`), the bar above the map edits the points of `ROUTE`: numbered
markers joined by a dashed line.

- **Add point**: click on the map to add at the end, or click on the line to insert between two points.
- Drag a marker to move it. Click a marker to select it, then **Delete point** (without a selection: the last one);
  **Delete all** empties the route (`ROUTE = None`).
- **Save route** rewrites `ROUTE = dict(points=[...])` and keeps its other keys (`prefer`, `pad_end`, `pad_start`,
  `split_refs`). If `ROUTE` is code or has comments inside, it is read-only here, like any other option.
- A red marker is outside `WINDOW`: the road beyond it would be cut. The window is never changed by itself;
  **Recalculate window** proposes the box around the points plus the margin, asks, and puts it in the form (Save
  writes it; the `data/` of the old window must be downloaded again).
- **View route (network.py)** runs `network.py` and draws the resulting strokes (blue, with ref and km) over the map.
  Save the route first. `network.py` keeps no cache: it rebuilds `network.json` and `out/network.png` from `osm.json` each
  time and overwrites hand edits of `network.json`. Steps after it (widths, terrain, build) are not redone: use
  `rebuild.ps1 -Full`. When `network.json` is older than `config.py` the status line says so.

## Starts (LAYOUTS)

The bar «Starts (LAYOUTS)» lists the starts of the open map (★ = `DEFAULT_LAYOUT`; green dot = start, red = finish on the
map). The build stops without at least one.

- **Automatic**: in a corridor map, when `network.py` finishes from **View route** and `LAYOUTS` is empty, the GUI adds
  `a_to_b`: a timed stretch from the first to the last point of `ROUTE`.
- **Add start**: choose the start (a route point or «click on the map…») and the finish («none» = free start; a route
  point or a click = timed stretch), type a name and press **Add start**. Needs `network.json` (run **View route** or
  `network.py`): the start is moved to the nearest road point, `road` is the ref of that road (`ruta` if none),
  `toward` is ~60 m ahead (towards the finish or the end of the route) and `finish` is the nearest road point. The first start
  also becomes `DEFAULT_LAYOUT`. The message says if a point was more than 100 m from the road.
- **×** deletes a start (and moves `DEFAULT_LAYOUT` to another one).
- If `LAYOUTS` is code or has comments inside it is read-only here. The log warns before `--check`, `-DryRun` and Generate
  when `LAYOUTS` is empty. Fine details (`desc`, `finish_toward`, `via`) are edited in the `LAYOUTS` field of the form.

## Open, edit, save

**Open** loads `config.py` into the form on the right, grouped as in [config-reference.md](config-reference.md).
Changed options turn yellow. **Save** writes only those. What the writer does:

- It rewrites the value of each changed assignment in place (with `tokenize`, like `migrate_config.py`). Comments,
  functions such as `tree_weights()` and every other line stay byte for byte. The previous file is kept as `config.py.bak`.
- It only edits **plain values**: numbers, text, lists, tuples, dicts, `dict(…)`, `set()`, `None`. A value that is code
  or has a comment inside it is shown as read-only ("edit it in config.py").
- Options that are not in the file yet are shown with their default and a dot after the name; they are appended at
  the end of the file under `# ---- added by the GUI` only if you change them.
- Before writing it checks that the new text loads and that nothing else changed; if not, nothing is written.
- Options that take a nested value (`INCLUDE`, `LAYOUTS`, `MARKINGS`…) are edited as Python text.
- The window and CRS are not typed in: draw a new rectangle and press **Use as window of the open map**. The
  downloads of the old window do not match: delete `data/` and download again.

`VINEYARDS` has three states: **Auto** (`"auto"`: only if OSM has vineyard parcels by the chosen roads), **No**
(`None`) and **Manual** (`max_z`, `south_of`). The preview `out/vines_map.png` appears under it once `vineyards.py` has run.

## Run

The buttons run the scripts of [new-map.md](new-map.md) for the open map, at BelowNormal priority, and show their
output in the log. One command at a time; **Stop** kills it.

| Button | Runs |
|---|---|
| Download OSM / DEM | `fetch_osm.py`, `fetch_dem.py` |
| network.py | `network.py` (then the **network** tab shows `out/network.png`) |
| build_track.py --check | profiles and junction report only, no mesh |
| rebuild -DryRun | `rebuild.ps1 <id> -DryRun [-From …]`: what a rebuild would do |
| Generate… | `rebuild.ps1 <id> [-From …] [-NoInstall]`: the real build, installed in AC. Asks first; 10–30 min |

Commands read `config.py` from disk: save before running.

## Limits

- Roads are still chosen by `INCLUDE` / `LINKS` in the form (plan: phase 2 draws them on the map).
- `tree_weights()` and the other functions are code and are not edited.
- The server only answers `127.0.0.1`, and every request needs a token that only the page it serves knows.

`tools\gui\selftest.py [<maps folder>]` checks the writer on copies of configs (no-op save identical, rewriting every
option with its own value changes nothing, one change touches one line).
