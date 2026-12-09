# Changelog

All notable changes to AssettoMapper are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).
Before 1.0, a minor version (0.x.0) may rename config options or outputs; the old names keep working for one version,
with a note in the build log, and `tools/migrate_config.py` rewrites a config to the new names.

## [Unreleased]

## [0.1.0] - 2026-12-08

First public version.

### Added
- One folder per map (`maps/<id>/config.py`), a template (`maps/_template/`) and an invented 2 × 2 km test map
  (`maps/testbed/`) that builds in about two minutes without downloads.
- Maps of an area (`new_map.py --center --size`) or of a single road with a corridor (`--route`), with an optional
  horizon ring.
- Data providers in `tools/providers/`: OpenStreetMap through Overpass (configurable servers); elevation from IGN
  MDT05/MDT25 (Spain), TINITALY (Italy) and swissALTI3D (Switzerland); orthophoto from PNOA or any WMS, mixed by zone;
  buildings from OSM, the Spanish cadastre (DGC, Álava, Navarra) or a generic INSPIRE WFS.
- Road network from OSM: strokes, junctions, links, cuts, roundabouts, road-to-road transitions, and invented roads on
  real terrain (`SYNTH_ROADS`).
- Track build: road profiles fitted to the terrain, junctions with fillets and verges, kink validation, road surface
  with superelevation, cracks and patches, markings, guardrails and edge posts, bridges, tunnels, cut slopes and
  retaining walls, lakes, rivers and lay-bys. One KN5 per sector and `install()` into Assetto Corsa.
- Trees from sprites (CC0 pack), vineyards detected in the orthophoto, villages with house styles, fences and gates.
- Road signs in the Spanish, Italian and Swiss styles: direction, pass and region signs (catalogue of regions in
  `signs/regions/`, coats of arms added as files), border crossings. Letters in Liberation Sans Bold.
- Layouts with start points, an AI line fitted to the asphalt, CSP traffic and street lights.
- Data credits built from the sources of each map (`DATA_CREDITS`), in the Content Manager description and on the
  reference map; `UI_LANG` for the generated sentences (`en`, `es`).
- Review tools that need no game: network and reference maps, junction, structure and sign views, Blender previews.
- `tools/rebuild.ps1`: one-command rebuild with a log, resumable; `BUILDS.txt` registry of the mapper version of each
  build; maps in a workspace of their own (`settings.json` `"workspace"`) with `mapper.lock`.
- `tools/fetch_assets.py`: CC0 textures (ambientCG), the tree sprite pack and optional source models, checked by
  SHA-256.
- Documentation in `docs/`, `AGENTS.md` for AI coding agents, `llms.txt` and the generated `docs/llms-full.txt`.
- Continuous integration: compile, test map network and profiles, documentation up to date.
- `rebuild.ps1 -From osm`: the whole chain of a new map, from the downloads to the reference map.
- `new_map.py` uses EPSG:25830 in Spain (the only zone of the IGN elevation service) and puts the window on whole km;
  `build_track.py` stops if `LAYOUTS` is empty; `fetch_osm.py` ends with an error if the boundaries are not downloaded;
  `reference_map.py` says to run `build_track.py` first when there are no profiles.

### Release assets
- `assettomapper-sprites.zip`: tree sprites, required (installed by `tools/fetch_assets.py`).
- `assettomapper-procedural.zip`: procedural tree models, optional (only to re-render sprites).

[Unreleased]: https://github.com/draulpozas/assettomapper/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/draulpozas/assettomapper/releases/tag/v0.1.0
