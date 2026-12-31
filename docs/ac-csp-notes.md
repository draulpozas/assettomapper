# Notes on Assetto Corsa and CSP

How AC and Custom Shaders Patch behave with large generated tracks, and the rules the code follows because of it.
Each point cost a debugging round. Read this before changing how meshes, layouts or the AI line are written.

## Geometry and KN5

- **Z points south.** KN5 X = east, Y = up, Z = −north. Using Z = north mirrors the world: junctions turn the wrong
  way. A face is front-facing along cross(b − a, c − a). Dummy matrices are stored as rows: right, up, forward,
  position.
- **Large meshes disappear** depending on the camera position, because AC culls by bounding sphere. Visible meshes
  must stay under ~800 m radius:
  - road chunks of ~300 m;
  - terrain blocks of at most 1 km;
  - props merged per 250–500 m tile;
  - one roundabout kerb mesh per roundabout.

  The build refuses meshes above 800 m (`vertex data: FAILING …`). KN5 indices are 16-bit, so a mesh can have at
  most 65 535 vertices.
- **One zero-length normal blanks the whole scene.** This happens with double-sided faces that share vertices, or
  with degenerate triangles. Back faces get their own vertices, `make_mesh` drops degenerate triangles, and the
  build validates the vertex data before writing.
- The origin is at the centre of the window, for float precision. ±15 km is fine.
- Big worlds are split into several KN5 files by X bands. Each file has only its own materials and textures
  (the meshes that use a texture of 4 MB or more in several bands, such as the trees, go together to one more file, so that it is not copied), and all
  of them are listed in `models*.ini`.

## Physics

- **Never define `KEY=WALL` in `surfaces.ini`.** Kunos tracks never do. If the `1WALL_*` key is a defined surface,
  AC treats it as drivable ground and cars pass through walls and guardrails.
- Invisible collision meshes use `visible=True, renderable=False`, the Kunos convention. `visible=False` disables
  them for physics, even though CSP still logs their surface type.
- Walls need thickness: a closed prism. Two coincident faces back to back let cars through at some angles.
- Tree trunks near the road are six-sided closed prisms (`1WALL_trees_*`, one mesh per 250 m tile). The crossed planes
  of a tree are not physical.
- The island kerb of the large roundabouts (`1KERB_roundabout_*`, surface `KEY=KERB`) can be climbed: both sides are
  slopes (0.18 m up in 0.15 m), the feet are 5 cm under the ground and the mesh is the same one that is seen. It is not a
  `1WALL_*`: a vertical face would stop the car dead.
- Physics surfaces are named by a digit prefix plus the key: `1ROAD_*`, `1GRASS_*`, `1DIRT_*`, `1KERB_*`. `custom_shaders_patch.log` lists
  every physics mesh as "Surface type for `NAME`". Use it to confirm what AC loaded.

## Layouts and Content Manager

- A track with several layouts needs a **default layout at the track root**: `data/`, `ai/`, `models.ini` and
  `ui/ui_track.json`. Without it CM may launch layout "", which has no spawns, and AC crashes with
  "CANNOT HAVE 0 CARS". `DEFAULT_LAYOUT` selects it.
- Each other layout has `<layout>/data`, `<layout>/ai`, `models_<layout>.ini` and `ui/<layout>/`.
- Covers go in `ui/<layout>/preview.png` (16:9, 1280 × 720). Source: `covers/<layout>.jpg`, else `covers/cover.jpg` (`tools/cover.py`;
  any aspect is cropped to 16:9 around the centre).
- **The CSP loading screen ignores `preview.png`.** It uses `extension/backgrounds/<track>_9NN.jpg` and
  `<track>__<layout>_9NN.jpg`. If there are none, it shows the player's own screenshots of that track. `install()`
  copies the covers there at 1920 × 1080 on every `--install`.
- **Content Manager keeps the track's files locked while it shows them.** `install()` copies over the old folder
  when it cannot delete it. It skips a locked file if it is identical; otherwise it stops and asks you to close CM
  or AC.
- Renaming a track folder loses CM's setups and lap times for it. The old folder has to be deleted by hand.

## AI line (`fast_lane.ai`, version 7)

- Format: int32 version = 7, count, lapTime, sampleCount; count × (x, y, z, length, id); int32 count;
  count × 18 floats (speed, gas, brake, obsoleteLatG, radius, sideLeft, sideRight, camber, direction, normal xyz,
  length, forward xyz, tag, grade). Nothing after that.
- **Crash in `AISpline::calculateNormals`** (access violation reading 0x90). For each point, AC casts a vertical ray
  from 2 m above the point. It casts two more rays from ±0.6 m to the sides (perpendicular to the previous segment in
  plan), and reads their hit surface without checking it. If a side ray lands on anything that is not road
  (`1GRASS` terrain or verge), or on nothing, AC crashes. `sideLeft`/`sideRight` are not used for these rays.
  **So every AI point needs `1ROAD` asphalt under it and 0.6 m to each side.**
- `layouts.fit_to_road` enforces this on every build and relayout:
  - it moves uncovered points onto the asphalt, shifting them up to 3 m sideways until the centre and ±0.9 m are
    over `1ROAD`;
  - it smooths the resulting kinks only where the rays stay valid;
  - it takes the exact mesh height and trims `sideLeft`/`sideRight` to the asphalt.

  The build stops if any point still fails.
- Keep the loop under about 30 000 points (≈ 120 km at 4 m spacing).
- For debugging: the minidump inside `crash_*.report` (a zip) has the registers. In that function `rdi` is the point
  index.

## CSP

- **Traffic mode ignores `fast_lane.ai`.** It needs `<layout>/data/traffic.json` in the format of the CSP Traffic
  Planner (lanes, intersections, rules). The reference is `extension/lua/tools/csp-traffic-tool/src` in an AC
  install with CSP.
- `ext_config.ini` syntax that works:
  - `[INCLUDE]` with `INCLUDE = common/conditions.ini`, not `[INCLUDE: …]`;
  - numbered sections such as `[LIGHT_SERIES_0]` and `[MATERIAL_ADJUSTMENT_0]`;
  - `CONDITION = NIGHT_SMOOTH` and `*_OFF` values.
- GrassFX: `[GRASS_FX] GRASS_MATERIALS = <terrain materials>`. Cut faces and walls are kept out of it, so no grass
  grows on them. One track can have five kinds of grass at most: the base and `[GRASS_FX_CONFIGURATION_A]`…`D` (size, cut,
  tidiness, colour mask, share of each texture group), placed by `[GRASS_FX_ADJUSTMENT_...]` per material, per mesh, or over a
  rectangle with a mask texture whose RGBA are A–D. Own plants go in one atlas per track (`TEXTURE`, `TEXTURE_GRID`), in up to 4
  groups of 8 pieces, and appear from the third generation pass on (near the car there is still normal grass). The mapper
  uses A–D for the field crops, by material (`tools/field_crops.py`), and numbers kinds and groups without gaps (with only
  the groups 0 and 3 in the file, the plants of group 3 were not seen). Rectangles (`CENTER`, `SIZE`) came and went on a 2 km map and
  never showed on a 13 km one, with or without the height in `CENTER`, while the same crop by material did (CSP 0.2.7-preview1; the
  cause was not found). Source: [CSP wiki](https://github.com/ac-custom-shaders-patch/acc-extension-config/wiki/Tracks-%E2%80%93-Grass-FX).
- GrassFX decides where grass spawns by the **colour of the surface**: green-ish, not too bright or dark (`MASK_MAIN_THRESHOLD` = how
  green, `MASK_RED_THRESHOLD` lets yellow and red through, `MASK_MIN/MAX_LUMINANCE`). It does not read the `txMask` of the terrain
  material, so painting the mask does not take grass away from a brown field. What works: a terrain material that is **not** in
  `GRASS_MATERIALS` (the mapper cuts the triangles of earth, rock, vineyards and water into `svz_nograss_*`, `tools/dirt.py`), or
  `OCCLUDING_MESHES`. The field crops use thresholds of -1/0/-1/1, i.e. they spawn on any colour: only the material limits them.
- Dust and debris under the tyres (SurfacesFX) come from the type of the surface: the `DIRT` of `surfaces.ini` has `_EXT_SURFACE_TYPE=SAND`
  (CSP: EXTRATURF, GRASS, GRAVEL, KERB, OLD, SAND, ICE, SNOW; `_EXT_SURFACE_TYPE_MODIFIER` = LOOSE, REGULAR, FIRM). `SAND` works: the tyres kick up dust. For another look try
  `GRAVEL` or a modifier. `[DIRT]` of `ext_config.ini` is only the colour of the dirt on the tyres.
- Rain (RainFX): `tools/rain.py` puts every material of the KN5 files in the groups of `[RAIN_FX]`. Source:
  [CSP wiki](https://github.com/ac-custom-shaders-patch/acc-extension-config/wiki/Tracks-%E2%80%93-RainFX).
  - The free version of CSP has no rain (its log says `Rain FX disabled: not available yet`); only the preview builds have it (Patreon). Sources:
    [real-roads-assetto-corsa](https://github.com/Monomas11/real-roads-assetto-corsa/blob/a84743d057dda2ee6821ffb964d8312e32d2539e/docs/03_LESSONS.md)
    and a [guide of 2026](https://simracingsetup.com/assetto-corsa/assetto-corsa-realistic-rain-install-guide/). Not checked in AC.
  - `PUDDLES_MATERIALS` only for the road, with the lines and decals drawn over it. CSP places the puddles itself, from a height map of
    the track. Whether the ruts and sunken edges of `surface.py` (from a few millimetres to 8 cm) are enough for it has not been checked in AC.
  - `ROUGH_MATERIALS` takes the reflections away. The terrain needs it, or the grass shines. Bare earth is in `ROUGH` and `SOAKING`: dark and matt.
  - The edge lines are part of the texture of the carriageway, so those materials go in `LINES_FILTER_MATERIALS` (only the bright parts
    count as paint). The centre line and the symbols are meshes of their own: `LINES_MATERIALS`.
  - `[TRACK_OCCLUDER_BOX_n]`: four points of a roof; it does not rain under it. One every 200 m at most of tunnel, gallery or covered
    viaduct, and shorter in bends. The carriageway of the tunnels (`…_tun`) is in no group.
  - There is no permeability or drainage per surface: the CSP wiki has no such key for `surfaces.ini`, and no public track or config on GitHub
    was found with one (December 2026).
- Water: lakes and sea use one `[Material_Water]` section listing all water materials. Two sections override each
  other.

## Terrain under and around roads

- The terrain must stay under every road surface without digging a moat. It sits:
  - 0.25 m under the asphalt;
  - 0.08 m under a road edge without a verge;
  - 0.08 m under the verge.

  The profiles of all nearby roads are blended by distance in the gores. Each road's height ceiling applies only
  within one grid cell of its edge, and also under fillets and turning pads. `clamp_under_roads` lowers any terrain
  cell that pokes through a road vertex, first only by what sticks out and flat to that height if it is not enough.
- Beyond the verge the terrain keeps the natural slope and only the offset between the road and the natural ground (measured where the verge ends) fades out over 14–50 m (`SIDE_FOLLOW`); blending with a horizontal plane left flat ledges on hillsides.
- Hairpins and deep cuts: the terrain is blended per ~50 m piece of road, so one leg of a hairpin cannot hide the
  other. The height ceiling reaches out to the cell diagonal.
- Verges are trimmed to the free width, never removed whole. Where a verge must be removed near a junction it is
  kept 4 cm lower instead (`1GRASS_verge_sunk_*`): hidden under the other asphalt, and visible at the tip of the
  fillet, where there would otherwise be a gap.
- Guardrails and edge posts are cut within 2 m of another road's asphalt or a junction fillet (`road_props.RoadSpace`).
  Otherwise they cross other roads at junctions, Y forks and hairpins.

## Junction surfaces

`tools/junction_views.py --check` measures each junction on a 25 cm raster of the built KN5:

- holes: m² without asphalt enclosed by asphalt;
- asphalt steps;
- ground steps.

It writes `out/junctions_check.txt` and `out/junctions_check/<n>.png`. The rules that keep these small apply to every
map and need no config:

- A minor road ending short of, or past, the main road's axis is moved onto the axis (`network.snap_ends`).
- On the ring of a large roundabout (`KEEP_ROUNDABOUTS`), each access is a junction of its own: `cluster_nodes` and
  `_collapse_triangles` never merge two of them nor move them off the ring. `join_ramps` turns the entry and exit ramps of
  a road into one access before that, recognising them by their shape (same tip, same ring), not by distance.
  In the build, an access always joins the nearest half of the ring, and where the two halves meet there is no junction
  (`find_main`): otherwise an access close to that cut left a step across the ring.
- With `ROUNDABOUT_ISLANDS` (`ramps.py`), that single road stays, down to the ring, and two fills widen it up to the ramps of OSM
  (`accesses` in `network.json`). The road keeps its grade line, its name and its place in `LOOP` and the starts. Each ramp is a
  `Lane`, which counts as a road for the terrain, the trees, the signs and the `kink` check, but has no mesh of its own.
  The height of the fills is interpolated between the rows of the road (`ramps._height`). With that of the nearest row, like in the
  corner fillets, a 60 m fill on a 5 % slope was a staircase that buried the lines.
- The islands stand on asphalt, so the AI line must be told to avoid them (`RoadCover(blocked=…)`): a ray of AC that finds the
  island instead of `1ROAD` crashes the game.
- The minor road's mesh goes `JUNCTION_OVERLAP` m under the main road, so no strip is left without asphalt.
- Corner fillets are a triangulation of their outline. The height of each vertex is mixed from both road surfaces
  (`_blend_z`, interpolated between the two nearest rows of each road), 1.2 cm under them. A fan with interpolated heights overlapped itself and sat up to 40 cm under the
  asphalt. Before the meshes, the vertices that lie on a carriageway go 2.2 cm under its finished surface, with its
  irregularities (`sink_fills`): otherwise they showed through where the asphalt dips.
- Free fillet edges get a verge (`fillet_edges`). The contour of the asphalt union around each junction gets a verge
  wherever there is no road or fillet verge (`apron_edges`, meshes `1GRASS_verge_apron_*`).
- The outer edge of every verge is laid on the finished terrain (`drape_verge`), 4 cm above it so as not to flicker. It gets
  more vertices where the terrain strays from it (`densify_verge`), and a 10 cm skirt into the terrain under it, visual only
  (`verge_skirt`, `VERGE_SKIRT_*`). Where the terrain under it is rough, the verge is narrowed (`narrow_verge`), down to 0.5 m.
- Where a lower carriageway or corner fill runs within the verge width of an edge, and it is 4 cm–1.5 m lower (an acute
  junction on a slope), that edge gets a wedge verge instead (`wedge_verges`, `1GRASS_verge_wedge_*`). It goes straight to
  the lower edge and 0.4 m under it, and it is not draped. The sunk verge went across the lower asphalt and stood above it.
  With no verge at all, the higher edge stood up to 0.9 m above the terrain.
- Lay-bys (`viewpoints.py`) are 10 cm under the edge of the asphalt and the terrain 15 cm under them. Their mesh is a
  Delaunay of the outline, the edge of their own road and a 1.5 m grid (no staircase edge). They keep 1 m off any other
  carriageway (another arm of a hairpin is at another height), and no triangle is steeper than 25 %. Their open edges get
  a strip of earth down to the terrain (`1GRASS_verge_pad_*`), draped like a verge.
- A lay-by between the two arms of a hairpin takes the height of the nearest arm, so its ground has a step on the line at the same
  distance from both. From 0.6 m on (`STEP_MIN`), its mesh is cut along that line in two levels, with a stone wall from
  the lower one to 0.6 m over the upper one. The wall also goes round the corner of the outline. The terrain beside the line stays
  at the lower level (2.5 m tiles), so it never shows in front of the wall. Where the step starts, the two levels join in a slope.
- No wall of a lay-by stands on asphalt: `Pads._walls` makes them all and leaves out the stretches at less than 0.5 m
  (`WALL_CLEAR`) from any carriageway, ramp, corner fill or turning pad, seen from above. Only the road
  of a tunnel more than 10 m under the wall does not count.
- Tight street corners from OSM (radius 1–4 m) are rounded to at least the class half-width + 1.5 m
  (`round_corners`). Otherwise the inner side of the road mesh folds over itself.
- Vertical profiles: the minor road is anchored to the main road's height along their whole overlap. A road that ends
  on another is solved after it. A short link between two fixed points is solved again with a steeper grade, up to
  20 %. Half of a roundabout ring is solved with both ends at the same height.
- `surface_kinks` checks the final carriageway: the second difference every 2 m. It warns above 0.08 m and stops the
  build above 0.25 m.

## Structures and water

- A false grade separation (two roads overlapping in plan, away from their junction) raised one road on an invented
  bridge. A grade separation now needs OSM evidence (bridge, tunnel or layer) or at least 4 m of natural height
  difference. Otherwise the log says `overlap at grade without a structure in OSM`.
- Junctions inside a gallery or a tunnel (`covered.py`): each road near the junction, and each corner fill, is a volume, and only the
  surface of their union stays. The main road goes first, then the side road, then the corner. The vaults overlap by 5 cm
  (`SEAM`); with 3 cm there were slits of 2 mm. The inner end of a tunnel that starts in another one is at the height of that road, not of the
  hill: with the hill, its first 30 m became a gallery with a portal inside the mountain (`structures.inner_ends`).
- The grade line has no maximum by class (`NO_LIMIT` in `build_track.py`). With one, a road steeper than it leaves the ground by tens of metres,
  and the terrain follows the road: cliffs, fins and stepped walls that look like a bad DEM. If the relief beside a road looks wrong, compare first
  the `deviation p95` of its grade line in the log.
- Tunnels with little ground above: with less than 4 m over the road (median) they are galleries (`T_SHALLOW`). In the others the terrain is
  raised over the crown, the skirts of the tiles stop above it (`structures.tube_top`; at 6 m they hung inside the tube), and
  the cells removed at a portal are replaced by ground that goes on under the headwall (`structures._front`). The corners shared with a cell that
  stays keep their height, or a slit opens. A road in a tunnel is never the "lower road next to the edge" of `slopes.detect_walls`.
- Over a tunnel rules the road that passes above it, if there is one (`over` in `build_terrain`): with the natural ground, on a hillside its
  outer edge was left in the air. What looks for other carriageways in plan (verges, guardrails, signs, viewpoints, rock
  faces) must leave out the rows in a tunnel (`free == 2`).
- Lakes: the water sheet follows the OSM outline. The terrain is carved under it and the shore band is lifted
  slightly above the water, so there is no z-fighting. Lake terrain tiles are at most 5 m. No trees are placed in
  lakes (dark water looks like canopy to the tree detector).
- Wide rivers (`natural=water` with `water=river`, `stream` or `canal`): a sheet like a lake's that goes down downstream.
  OSM splits them into several outlines: the ones that touch share one profile, from the DEM along the `waterway`
  centreline inside them (or along the outline if there is none), so there is no step at the joints. The bed, the shore and
  the sheet use the same height for each point. Only a dam leaves a jump. The narrow ribbon of the centreline is not drawn there.
- Water that leaves the terrain is cut at a line 30 m before its end. That line is not a shore: the ground is not raised and
  the bed does not rise there. The sheet goes on 5 m (10 m in corridor mode: one terrain cell) while it sinks under the
  natural ground, so the step from the bed to the ground is never seen.
- Water stays 7 m away from the carriageways and the abutments, because an embankment fills that space. Under the deck of a
  bridge there is no embankment, so the water goes on; where it would be less than 0.5 m below the deck, it stays away.
- Sea (see [data-sources.md](data-sources.md#the-sea)): flat 1 km tiles at 0 m with no physics. The material uses CSP's `SEA` water type.

## Rock

- The terrain material projects its textures from above, so a steep face shows them stretched. Within 80 m of a road, steep
  rock leaves the terrain and gets its own mesh, projected from the side. Farther away the photo with the rock grain
  looks better than one repeated texture. The outline of that mesh cuts the triangles: choosing whole triangles left saw teeth.
- Next to the road the rock takes the place of a masonry wall with the same platform and the same step, so the road profile
  is the same with `ROCKS` and with `None`. Its bumps go away from the road.
- Rugged heights start 12 m from the asphalt and 6 m from a shore. Everything that decides the road reads the smoothed DEM.
- Loose rocks: flat-faced blocks (about 30 triangles a small one, 70 to 240 a large one, made of several). Round shapes took more
  triangles and did not look like rock. The collision of each block is its own closed convex volume, not the drawn mesh.

## Logs and screenshots

- `Documents/Assetto Corsa/logs/`: `log.txt`, `custom_shaders_patch.log`, and `crash_*.report` (a zip with both,
  plus a minidump).
- Screenshots: `Documents/Assetto Corsa/screens/`.
