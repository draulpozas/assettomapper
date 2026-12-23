---
name: assetto-map-builder
description: Build or fix an Assetto Corsa (Content Manager + CSP) map of a real place with the AssettoMapper toolkit in this repository — new map (area or single road), choosing roads, data sources, building, installing, and fixing in-game problems (crashes, junctions, terrain, widths, signs). Use it whenever the user wants a new AC map, more roads, new start points, or reports a problem with a generated track.
---

# Assetto Corsa map builder

The knowledge lives in `docs/` of this repository. This skill is only the order of work. Read `AGENTS.md` first for
the rules. To change the code, read `CONTRIBUTING.md` too.

## A new map

1. **Agree the brief in one round of questions.** The questions:
   - the place;
   - area or single road (corridor mode);
   - size (10 × 10 km is a good start);
   - road types;
   - season (`SEASON`), sign style (`SIGN_STYLE`), building style (`BUILDING_STYLE`, `"auto"` = by region, the default of new maps);
   - start points: inside villages.

   Then offer the optional layers as a checklist with your recommendation for that map:
   - `HORIZON` and `TREES_FAR` for views from passes;
   - `DESHADOW` for dark slopes in the photo;
   - `BUILDINGS_SOURCE="catastro"`, only if asked;
   - `AI_LINE`/`LOOP` to race the AI;
   - `TRAFFIC`;
   - `FENCES`, `GATES`, `TREE_ROWS`;
   - the map's own region panels.

   Structures, slopes, walls, water and viewpoints are on by default.
2. **Show a map before any long step.** Draw the window, roads and villages, and let the user confirm the window and
   the roads (`candidates_map.py`, `out/network.png`).
3. Follow [docs/new-map.md](../../../docs/new-map.md) step by step:
   - `new_map.py`;
   - `fetch_osm.py`, `fetch_dem.py`;
   - choose the roads (`INCLUDE`/`WAY_INCLUDE`);
   - `network.py`, then check the black dots and red squares in `out/network.png`;
   - `direction_signs.py --candidates` → `DIRECTION_TOWNS` (the user decides);
   - `fetch_ortho.py`, `road_widths.py`;
   - `MARKINGS` from the orthophoto;
   - `LAYOUTS`;
   - `terrain_tex.py`, `trees.py`, `vineyards.py`;
   - build (`tools\rebuild.ps1 <id>` in the background, at low priority);
   - `reference_map.py`. Send `out/reference_map.png` to the user.
4. Outside Spain, choose the data sources first ([docs/data-sources.md](../../../docs/data-sources.md)) and set
   `DATA_CREDITS` ([docs/licensing.md](../../../docs/licensing.md)).
5. Read the validation lines of every build log before saying it works
   ([docs/pipeline.md](../../../docs/pipeline.md#build-log-lines-to-read-every-time)).

## Fixing a map

- Find the symptom or log line in [docs/troubleshooting.md](../../../docs/troubleshooting.md). Most fixes are one
  config line. Check [docs/config-reference.md](../../../docs/config-reference.md) for the exact format.
- If AC crashes, read `Documents/Assetto Corsa/logs/` (`crash_*.report` is a zip), then
  [docs/ac-csp-notes.md](../../../docs/ac-csp-notes.md).
- Only start points, AI or traffic changed: `relayout.py --install` instead of a full build.

## Rules

- Map data goes in `maps/<id>/config.py`, positions as UTM coordinates, never node ids. Never put map data in `tools/`.
- Test changes to the code on `testbed`. Do not rebuild the user's other maps without asking.
- Speak the user's language. Ask only real choices (place, look, roads, names); decide the rest.
