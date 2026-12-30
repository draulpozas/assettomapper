# Pipeline

Every script runs as `.venv\Scripts\python.exe tools\<script>.py [--map <id>]` from the root of the repository.
Paths below are inside `maps/<id>/`.

## Coordinates

| Frame | Definition |
|---|---|
| UTM | the map's CRS (`config.CRS`, e.g. EPSG:25830). Used by every position in the config |
| local | metres from the SW corner of the window: x east, y north. Used in `network.json` and inside the code |
| KN5 (AC) | X = x − W/2, Y = height, **Z = H/2 − y**. Z points south, and the origin is the centre of the window |

## Steps

`network.py` and `candidates_map.py` read the elevation model: run `fetch_osm.py` and `fetch_dem.py` before them.

Times are for a map of about 27 × 13 km with 170 km of road, on an 8-core PC with 16 GB of RAM.

| # | Script | Produces | Time | Re-run when |
|---|---|---|---|---|
| 0 | `new_map.py <id> --center lat lon --size w_km h_km` (or `--route …`) | `config.py` from `maps/_template/` | s | new map |
| 1 | `fetch_osm.py` | `data/osm/osm.json` (window + 3 km), `boundaries.json`, `buildings.json` (+300 m), `water_areas.json` and `power.json` (+1 km), `barriers.json` (+200 m) | 1–3 min; 10+ when Overpass is busy | window change (delete the files) |
| 2 | `fetch_dem.py` | `data/dem/mdt05.npy` + `mdt05_meta.json` (5 m, window + 1 km) | s to 2 min | window change |
| 3 | `network.py` *(needs 1 and 2)* | `network.json`, `out/network.png` | s | roads or window |
| 3b | `horizon.py` *(only with `HORIZON`)* | `data/dem/horizon.npy`, `data/pnoa/horizon/` | 5–15 min | window change; corridor maps: network change |
| 4 | `fetch_ortho.py` | `data/pnoa/blk_<bx>_<by>.jpg` (1 km blocks; retries the failed ones, 5 more rounds) | 15–40 min | window change, or `ORTHO` to or from `"auto"`; corridor maps: after `network.py`, and when the network changes |
| 4b | `fetch_buildings.py` *(only with `BUILDINGS_SOURCE = "catastro"`)* | `data/catastro/buildings.json` | ~30 min | window change |
| 5 | `road_widths.py` | `widths.json`, `out/widths.png` | 1–2 min | network change |
| 5b | `build_track.py --profiles` | nothing: it stops the chain (exit code 3) if the road has a step | 3 s for 40 km, 13 s for 135 km | network, widths, elevation |
| 6 | `terrain_tex.py` | `build/rock.npz` and its plan `out/rock.png` (`rocks.py`), `build/tex/blk_*_{d,m}.dds` and detail textures | ~10 min | network or window |
| 6b | `fetch_osm.py --extras` *(only with `POWER_LINES` or `BARRIERS` and without their file; a failure only warns)* | `data/osm/power.json`, `barriers.json` | s | new option on a map already downloaded |
| 7 | `trees.py` | `build/trees/instances.npz`, `atlas.dds`, `out/trees_map.png` | ~5 min | network, window, species |
| 8 | `vineyards.py` *(only with `VINEYARDS`; `"auto"` skips itself without OSM vineyard plots near the roads)* | `build/vines/rows.npz`, `mask.npz`, `out/vines_map.png` | ~10 min | network or window |
| 9 | `build_track.py [--install]` | `build/track/<TRACK_ID>/` (KN5 files per sector, layouts, ui, ai, extension), `build/profiles.npz` | 10–30 min | anything geometric |
| 9b | `relayout.py [--install]` (`rebuild.ps1 <id> -From layouts`) | layouts only, of a map that is already built: spawns, AI line, traffic, maps, ui, `ext_config.ini` | ~2 min | start points, AI loop, traffic, lights |
| 10 | `reference_map.py` | `out/reference_map.png` (needs `build/profiles.npz`) | 1 min | after every build that changes the network |

`--install` copies the track into `<ac_root>/content/tracks/<TRACK_ID>/` and the covers into CSP's loading-screen
backgrounds. See [install.md](install.md) for `ac_root`.

### The whole chain of a new map

For the first build of a map, once `config.py` has its roads (`INCLUDE`, or `ROUTE`/`SEGMENT`) and at least one layout:

```powershell
powershell -ExecutionPolicy Bypass -File tools\rebuild.ps1 <id> -From osm
```

It runs, in order: `fetch_osm.py` → `fetch_dem.py` → `network.py` → `horizon.py` (only with `HORIZON`) →
`fetch_ortho.py` → `fetch_buildings.py` (only with the cadastre) → `road_widths.py` → `build_track.py --profiles` → `terrain_tex.py` → `trees.py` →
`vineyards.py` (only with `VINEYARDS`) → `build_track.py --install` → `reference_map.py`. It stops at the first failure;
resume with `-From <step>` (the downloads that were done are kept, and the ones that failed only fetch what is missing).
For an area map you normally run the first steps by hand and choose the roads in between (see
[new-map.md](new-map.md)), then `rebuild.ps1 <id> -From ortho`. Corridor maps can go straight through, because
`ROUTE` and `SEGMENT` already choose the roads.

**Time of a corridor map**, measured once: 24 km of road in a window of 18 × 14 km took about 2 hours from `-From osm`
to the reference map, almost all of it `fetch_ortho.py`. As a rule of thumb, count ~0.5 min per km² of window for the
downloads and textures of a corridor map (with `HORIZON`, only the km² around the roads count: see `cut` in
[config-reference.md](config-reference.md#corridor-mode-and-background)), plus the build (about as many minutes as km of road, with 10 as the minimum).
Area maps take longer per km², because all the window is at full resolution: the table above has their times.

### Running a long chain

`tools\rebuild.ps1 <id>` runs the usual rebuild chain: trees → vineyards → build + install → reference map. It
starts at `terrain` if the config has `TREE_SHADOW`.

- `-Full`: the whole chain, with the downloads that are missing. It is `-From osm`, except that the elevation is not
  downloaded again when `data/dem/mdt05.npy` is there for the same window. The other downloads keep what is already on
  disk, so only what is new is asked for: cadastre cells along new roads, sharper photo blocks in a corridor map,
  `boundaries.json` in an old map. It needs internet when something is missing, and a download that fails (a 403 from
  the cadastre, say) stops the chain; go on with `-From <step>`, or with `-Full` again if it stopped at `network`
  (`-From network` skips the downloads of the photo and the cadastre, except the photo of a corridor that is cut). A map with invented data (`synth_map.py`, such as
  `testbed`) starts at `network` and downloads nothing. With `-From`, `-From` says where the chain starts.
- `-From <step>`: start at `osm`, `dem`, `network`, `horizon`, `ortho`, `buildings`, `widths`, `profiles`, `terrain`,
  `trees`, `vines`, `build`, `layouts` or `refmap`. With `osm` or `dem` the elevation is downloaded again. With `osm`, `dem` or
  `horizon` the chain includes the orthophoto (and the cadastre with `BUILDINGS_SOURCE = "catastro"`); `horizon` and
  `vines` only run if the config uses them.
- The step `profiles` only runs in a chain that starts at it or before it: from `terrain` on, `build` does the same check.
- `-From layouts`: `relayout.py --install` → reference map. Only the starts, the AI line and the traffic of a map that is
  already built: the world KN5 are not touched. It also deletes the files of the starts that are no longer in `LAYOUTS`.
  It does not include any other change of the config. The other chains skip this step, because `build` does it too.
- `-NoInstall`: build without copying the track into AC.
- `-DryRun`: only show what it would do.
- A chain with `build` in it does not start, before any download, when `LAYOUTS` is empty or `AI_LINE` is on without
  `LOOP`: it says `Cannot build: …` (`-DryRun` says it too). Other chains (`-From refmap`) are not stopped.
  `build_track.py` run by itself checks the same at its start; with `--check` it only needs `LAYOUTS`.
- `-Force`: go on even if another git branch has changes to this map that this copy does not have. Without it, the
  script warns and stops.

`road_widths.py` rewrites `widths.json` and keeps the previous one as `widths.json.bak`; fixed widths belong in
`WIDTH_OVERRIDES`. `network.py` stores in `network.json` a fingerprint (`inputs`) of the road options it was made from,
which the GUI uses to say when it is out of date. `build_track.py` stores two more in `build/inputs.json`: the one of the
options that only change the starts (`LAYOUTS`, `DEFAULT_LAYOUT`, `LOOP`, `AI_LINE`, `TRAFFIC`, `LOOP_DESC`,
`EXTRA_DESC`) and the one of the rest of the config. `relayout.py` only stores the first, so a change that still needs a
build is not forgotten after updating the starts.

It runs at BelowNormal priority, so the PC stays usable, and stops at the first failure. It writes
`maps/<id>/rebuild_<date>.log` and records the build in `BUILDS.txt` (`-Registry` only refreshes that file). With
the maps in another folder (`workspace`, see [install.md](install.md#optional-maps-in-another-folder)), the log and
`BUILDS.txt` go to that folder, and both the mapper version and the maps commit are recorded. A `mapper.lock` there
(`-Lock` writes it) gives a warning when the mapper is at another commit.

For a chain of your own, run each step with BelowNormal priority, append to a log, and stop at the first non-zero
exit code. After a failure, fix the cause and resume from the failed step: the outputs of the earlier steps are on
disk.

### Checking without a build

- `network.py`, and the `out/network.png` it draws.
- `build_track.py --check`: vertical profiles and the junction report only, in seconds to minutes.
- `build_track.py --profiles`: only the steps and bumps of the road (the `kink` lines), in seconds. It writes nothing, needs
  no `LAYOUTS` and ends with exit code 3 if the build would stop. The app runs it after **Network**.
- `rebuild.ps1 <id> -DryRun`.
- `direction_signs.py`, `region_signs.py`, `pass_signs.py`: list the signs over `network.json`.
  `direction_signs.py --json` prints the junctions, destinations and candidate towns as JSON; `--towns '["A","B"]'` tries
  a `DIRECTION_TOWNS` list without saving it.

## What `build_track.py` does, in order

1. **Profiles**: a least-squares vertical alignment per road, with the grade bounded by the road class. Roundabouts
   are solved first. A road that ends on another one of equal or higher rank is solved after it.
2. **Junctions**: the minor road takes the main road's surface plane (`zover`) and is trimmed inside it. Corner
   fillets and elbow discs fill the gaps.
3. **Verges**: trimmed to the free width.
4. **Surface**: bumps, ruts, edge sag and potholes by bumpiness level (the `bumpiness:` line of the log gives the km of each
   level and the overrides applied), and superelevation.
5. **Meshes**: 1 m rows across the road, split into chunks of about 300 m.
6. **Decals**: cracks and patches.
7. **Terrain**: 250 m tiles; 2.5 m cells near junctions, then 5/10/20/40 m with distance. It is shaped to the road
   shoulders and blended between nearby roads, with height ceilings under every road, fillet and turning pad.
8. **Structures, slopes, walls, water and viewpoints.** The lakes and wide rivers that OSM stores as a relation come from
   `data/osm/water_areas.json` (downloaded here if it is missing). Their islands keep the ground and the trees, and so does
   the part of a reservoir's outline that is dry in the elevation model. An outline that goes out of the map is cut 30 m
   before the end of the terrain, with the heights of the part inside (not those of a relation, which are left out whole).
   Car parks off the road (`car_parks.py`) come after the lay-bys, from `data/osm/car_parks.json` (also downloaded here if it is
   missing) and the ways of `osm.json` that lead to them.
9. **Guardrails**: solid collision prisms. On narrow, worn roads above a large drop they are of granite blocks
   (`stone_rails.py`, `STONE_GUARDRAILS`); the `guardrails:` line of the log gives the km of each.
10. **Markings**: centre line by sight distance, STOP and give-way, arrows, cat's eyes.
11. **Power lines** (`powerlines.py`), then **trees, vineyards and villages.** The supports near a road (towers within 3 km,
    poles within 800 m) with their cables; `trees.py` keeps clear of them. Near the road the trees get a collision prism
    around their trunk (`TREE_COLLISION`, meshes `1WALL_trees_*`).
12. **Signs, fences and walls** (`barriers.py`), **and street lights.** The signs and the fences are placed before the trees,
    which keep the view of the signs free and are removed from the fences; both are drawn after the trees.
13. **Validation.**
14. **Output**: KN5 files per sector, and one more with the meshes of the atlases that several sectors share, then layouts. The AI line is fitted to the asphalt, followed by spawns,
    `traffic.json`, maps, ui and covers.

## Build log lines to read every time

| Line | Expected |
|---|---|
| `validation: road points with terrain above: N; minimum clearance …` | 0, or a few at 1–2 cm inside junctions |
| `step on leaving the asphalt without a verge: median …, p95 …` | median ≲ 0.3 m. Only printed when some road edge has no verge |
| `vertex data: OK` | otherwise the KN5 is not written |
| `carriageway kinks: none > 0.08 m (…)`, or `kink X m on REF at S m (UTM …)` (`joins OTHER` if a junction shapes the road there) | the build stops above 0.25 m (`<-- ERROR`). Every place over it is listed, one per 20 m of road, then the 10 worst below it |
| junction report: `REF junction N: … <-- check` | look at flagged junctions with `junction_views.py --check` |
| `AI line on the physical carriageway: … 0 without asphalt` | only with `AI_LINE`; otherwise the build stops |
| `road markings: solid centre line …` | % of solid centre line per road; compare with the orthophoto |
| `wide river …: N outline(s), A -> B m (falls …)`, `wide rivers: N jumps > 0.3 m between outlines that touch` | the fall is the one of the real river; 0 jumps (the ones at a dam are counted apart). Each one that is left has its line `jump of … m in the water at UTM …  <-- check` |
| `water: … N outlines cut at the edge of the terrain; outlines rejected: … (leaves the terrain)` | the cut ones are rivers and reservoirs that go out of the map; the rejected ones have nothing useful inside, or are relations |
| `barriers: …`, `barriers by style: …`, `barriers left out: …` | km of fences and walls by source and style, and what the build removed and why |
| `rock:`, `natural rock walls:`, `relief:`, `loose rocks:` | share of rock near the roads, area of the natural walls, growth of the terrain mesh, and number of rocks; check `out/rock.png` if it is not what the place looks like |
| `structures:`, `grade separation:`, `walls:`, `water`, `viewpoints` | one line per structure: check the list matches reality |
| `car parks: N of M off the road in OSM; left out: …`, `car parks: N bays painted …` | the car parks made, and why the others were not: no way in from a road of the map, their way in blocked, too steep (over 18 %), too small (100 m²) or too large, or at the edge of the map |
| `curves: …`, `direction signs: …`, `passes: …`, `region signs: …` | numbers of signs; warnings name what is missing |
| `speed cameras: N fixed + M sections in OSM -> A + B signs, …` | the cameras of OSM and the signs they got; the rest say why not (not on a road of the map, without 1000 m of road before them, in a town, in a country without these signs, on a junction, repeated) |
| `direction signs: … goes on at UTM …` | the towns reached past each end of the network; `no town off the network in the OSM data`: none within the window + 3 km, or only ones already on the network |

## After `--install`: check the installed folder

The validation lines are not enough: they say the geometry is right, not that the track was installed whole. Open
`<ac_root>\content\tracks\<TRACK_ID>\` and check:

- the sector KN5 files and `extension\`;
- `ui\` with `ui_track.json` and `preview.png`;
- `models.ini` and `data\` in the root, which come from the default layout;
- for each other layout, a `models_<layout>.ini` in the root and a `<layout>\` folder with its own `data\` and `ui\`.

If only the KN5 files and `extension\` are there, `LAYOUTS` is empty (the build refuses that now) or the install was
cut short: read the end of the log. Then open Content Manager and see that the track appears with its layouts.

## Review tools that read the built track

| Tool | Output | Needs |
|---|---|---|
| `junction_views.py` | `out/junctions_index.png` (numbered plan), `out/junctions_3d/<n>.png` | — |
| `junction_views.py --check` / `--curves` | `out/junctions_check.txt`, `out/curves_check.txt`: holes (m² without asphalt) and steps per junction or tight curve | — |
| `struct_views.py` | `out/structures_3d/` | — |
| `sign_views.py` | `out/signs_3d.png` | Blender |
| `kn5_preview.py [--tag x]` | `out/preview/<view>[_x].png` from `PREVIEW_VIEWS` | Blender |

## Sizes seen

For a map of 27 × 13 km with 172 km of road:

- 3 sector KN5 files of about 2.5 GB in total;
- about 2 minutes to load in AC;
- about 440 000 trees;
- vineyards of about 11 million vertices.

Windows larger than about 500 km² need more than 16 GB of RAM for the building mask. `vineyards.py` only works on the
strip next to the roads and no longer depends on the window size. Use corridor mode for very large windows.
