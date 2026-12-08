# Licensing

## What is in this repository

| Part | Licence | Notes |
|---|---|---|
| Code (`tools/`), docs, template and test map | *to be decided before the first release* | will be in `LICENSE` |
| `fonts/LiberationSans-Bold.ttf` | SIL Open Font License 1.1 | `fonts/LICENSE-LiberationSans.txt`. The letters of signs and markings |
| `signs/regions/*.json` | same as the code | panel definitions |
| `signs/regions/escudo_avila.png`, `escudo_alava.png` | public domain | Wikimedia Commons, see `signs/regions/ATTRIBUTION.txt`. Coats of arms are official insignia: their use may be restricted by law regardless of copyright |

## Assets downloaded by `fetch_assets.py`

| Asset | Source | Licence |
|---|---|---|
| Textures in `assets/cc0/` | [ambientCG](https://ambientcg.com) | CC0 1.0 |
| Tree models in `assets/polyhaven/` (optional) | [Poly Haven](https://polyhaven.com) | CC0 1.0 |
| Tree sprites in `assets/sprites/` | rendered by this project from the Poly Haven models and the procedural trees | CC0 1.0 |
| Procedural trees in `assets/procedural/` (optional) | made by `tools/proc_trees.py` | CC0 1.0 |

CC0 needs no attribution. The built tracks contain these textures, so sharing a track is allowed.

## The data of each map

A built track contains data derived from the sources it was made from. You need nothing for your own use. **If you
share a track** (a download, a mod site, a server), these are the obligations of the built-in sources:

| Source | Licence | What you must do |
|---|---|---|
| OpenStreetMap (roads, buildings, land use, names) | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/) | Credit "© OpenStreetMap contributors" visibly. The track is a *produced work*: credit is enough. `network.json` (and any other file of OSM data you share as data) is a *derivative database*: it must be shared under the ODbL too |
| IGN MDT05 / MDT25 and PNOA orthophoto (Spain) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Credit, e.g. "PNOA orthophoto courtesy of © Instituto Geográfico Nacional" |
| TINITALY 1.1 (INGV, Italy) | CC BY 4.0 | Credit "TINITALY/01 – INGV" |
| swisstopo swissALTI3D, SWISSIMAGE | Swiss open government data (OGD), free use with attribution | Credit "© swisstopo" |
| Regional Italian orthophotos (e.g. Regione Toscana), PCN | usually CC BY 4.0; check each service | Credit the provider |
| Spanish Catastro (DGC) | free use with attribution | Credit "Dirección General del Catastro" |
| Cadastre of Álava, Navarra | CC BY 4.0 | Credit "© Diputación Foral de Álava" / "Gobierno de Navarra" |

The installed track carries its credits in `ui/ui_track.json` (and in each layout's `ui/<layout>/ui_track.json`).
This is the description that Content Manager shows: the map's description followed by `DATA_CREDITS`.

- **Without `DATA_CREDITS`**, the default text credits IGN MDT05, OSM and the PNOA orthophoto, but it says only "OSM",
  not "© OpenStreetMap contributors" as the ODbL asks. Until the default is changed, set `DATA_CREDITS` on every
  map you share. The template has no such line: add it.
- **Set `DATA_CREDITS`** in any case for a source other than the default ones. Always include "© OpenStreetMap contributors". For example:

```python
DATA_CREDITS = ("Real terrain: TINITALY/01 (INGV, CC BY 4.0); orthophoto Regione Toscana (CC BY 4.0); "
                "roads and buildings © OpenStreetMap contributors (ODbL)")
```

Check the licence of any service you add (see [data-sources.md](data-sources.md)) before sharing a track made
with it.

## AC and CSP

Assetto Corsa, Content Manager and Custom Shaders Patch are not part of this project and are not distributed with it.
The tracks are content for them. Follow each tool's terms when you share a track.
