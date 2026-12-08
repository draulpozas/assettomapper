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

Times are for a map of about 27 × 13 km with 170 km of road, on an 8-core PC with 16 GB of RAM.

| # | Script | Produces | Time | Re-run when |
|---|---|---|---|---|
| 0 | `new_map.py <id> --center lat lon --size w_km h_km` (or `--route …`) | `config.py` from `maps/_template/` | s | new map |
| 1 | `fetch_osm.py` | `data/osm/osm.json` (window + 3 km), `boundaries.json`, `buildings.json` (+300 m) | 1–3 min; 10+ when Overpass is busy | window change (delete the files) |
| 2 | `fetch_dem.py` | `data/dem/mdt05.npy` + `mdt05_meta.json` (5 m, window + 1 km) | s to 2 min | window change |
| 2b | `horizon.py` *(only with `HORIZON`)* | `data/dem/horizon.npy`, `data/pnoa/horizon/` | 5–15 min | window change |
| 3 | `network.py` | `network.json`, `out/network.png` | s | roads or window |
| 4 | `fetch_ortho.py` | `data/pnoa/blk_<bx>_<by>.jpg` (1 km blocks) | 15–40 min | window change; corridor maps: after `network.py` |
| 4b | `fetch_buildings.py` *(only with `BUILDINGS_SOURCE = "catastro"`)* | `data/catastro/buildings.json` | ~30 min | window change |
| 5 | `road_widths.py` | `widths.json`, `out/widths.png` | 1–2 min | network change |
| 6 | `terrain_tex.py` | `build/tex/blk_*_{d,m}.dds` and detail textures | ~10 min | network or window |
| 7 | `trees.py` | `build/trees/instances.npz`, `atlas.dds`, `out/trees_map.png` | ~5 min | network, window, species |
| 8 | `vineyards.py` *(only with `VINEYARDS`)* | `build/vines/rows.npz`, `mask.npz`, `out/vines_map.png` | ~10 min | network or window |
| 9 | `build_track.py [--install]` | `build/track/<TRACK_ID>/` (KN5 files per sector, layouts, ui, ai, extension), `build/profiles.npz` | 10–30 min | anything geometric |
| 9b | `relayout.py [--install]` | layouts only: spawns, AI line, traffic, maps, ui, `ext_config.ini` | ~2 min | start points, AI loop, traffic, lights |
| 10 | `reference_map.py` | `out/reference_map.png` (needs `build/profiles.npz`) | 1 min | after every build that changes the network |

`--install` copies the track into `<ac_root>/content/tracks/<TRACK_ID>/` and the covers into CSP's loading-screen
backgrounds. See [install.md](install.md) for `ac_root`.

### Running a long chain

`tools\rebuild.ps1 <id>` runs the usual rebuild chain: trees → vineyards → build + install → reference map. It
starts at `terrain` if the config has `TREE_SHADOW`.

- `-Full`: start at `network`.
- `-From <step>`: start at `network`, `widths`, `terrain`, `trees`, `vines`, `build` or `refmap`.
- `-NoInstall`: build without copying the track into AC.
- `-DryRun`: only show what it would do.
- `-Force`: go on even if another git branch has changes to this map that this copy does not have. Without it, the
  script warns and stops.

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
- `rebuild.ps1 <id> -DryRun`.
- `direction_signs.py`, `region_signs.py`, `pass_signs.py`: list the signs over `network.json`.

## What `build_track.py` does, in order

1. **Profiles**: a least-squares vertical alignment per road, with the grade bounded by the road class. Roundabouts
   are solved first. A road that ends on another one of equal or higher rank is solved after it.
2. **Junctions**: the minor road takes the main road's surface plane (`zover`) and is trimmed inside it. Corner
   fillets and elbow discs fill the gaps.
3. **Verges**: trimmed to the free width.
4. **Surface**: bumps, ruts, edge sag, potholes and superelevation.
5. **Meshes**: 1 m rows across the road, split into chunks of about 300 m.
6. **Decals**: cracks and patches.
7. **Terrain**: 250 m tiles; 2.5 m cells near junctions, then 5/10/20/40 m with distance. It is shaped to the road
   shoulders and blended between nearby roads, with height ceilings under every road, fillet and turning pad.
8. **Structures, slopes, walls, water and viewpoints.**
9. **Guardrails**: solid collision prisms.
10. **Markings**: centre line by sight distance, STOP and give-way, arrows, cat's eyes.
11. **Trees, vineyards and villages.**
12. **Signs and street lights.**
13. **Validation.**
14. **Output**: KN5 files per sector, then layouts. The AI line is fitted to the asphalt, followed by spawns,
    `traffic.json`, maps, ui and covers.

## Build log lines to read every time

| Line | Expected |
|---|---|
| `validation: road points with terrain above: N; minimum clearance …` | 0, or a few at 1–2 cm inside junctions |
| `step on leaving the asphalt without a verge: median …, p95 …` | median ≲ 0.3 m. Only printed when some road edge has no verge |
| `vertex data: OK` | otherwise the KN5 is not written |
| `carriageway kinks: none > 0.08 m (…)`, or `kink X m on REF at S m (UTM …)` | the build stops above 0.25 m (`<-- ERROR`) |
| junction report: `REF junction N: … <-- check` | look at flagged junctions with `junction_views.py --check` |
| `AI line on the physical carriageway: … 0 without asphalt` | only with `AI_LINE`; otherwise the build stops |
| `road markings: solid centre line …` | % of solid centre line per road; compare with the orthophoto |
| `structures:`, `grade separation:`, `walls:`, `water`, `viewpoints` | one line per structure: check the list matches reality |
| `curves: …`, `direction signs: …`, `passes: …`, `region signs: …` | numbers of signs; warnings name what is missing |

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

Windows larger than about 500 km² need more than 16 GB of RAM for `vineyards.py` and the building mask. Use
`VINEYARDS = None` when there are no vines on the route, or use corridor mode.
