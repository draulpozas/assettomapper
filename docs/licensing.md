# Licensing

## What is in this repository

| Part | Licence | Notes |
|---|---|---|
| Code (`tools/`), docs, template and test map | [GPL-3.0-or-later](https://www.gnu.org/licenses/gpl-3.0.html) | `LICENSE`. Copyright © 2026 draulpozas |
| `fonts/LiberationSans-Bold.ttf` | SIL Open Font License 1.1 | `fonts/LICENSE-LiberationSans.txt`. The letters of signs and markings |
| `docs/img/logo/`, and its copies in `tools/gui/static/` | same as the code | Original drawing of this project. The name is set in Liberation Sans Bold (SIL OFL 1.1), converted to paths |
| `countries/*/country.json`, `countries/_europe/signs.json`, `countries/*/entry.json`, `countries/*/regions/*.json` | same as the code | signs and panels of each country |
| the outlines of the countries (`new_map.area` of `countries/*/country.json`) | public domain | [Natural Earth](https://www.naturalearthdata.com) 1:10m Admin 0 – Countries, version 5.2.0-pre, simplified to about 500 m, with the coasts drawn by hand and some points of the borders corrected |
| the outlines of their zones (`new_map.zones`: Álava, Navarre, Biscay and Gipuzkoa, Treviño, Tuscany) | public domain | [Natural Earth](https://www.naturalearthdata.com) 1:10m Admin 1 – States, Provinces, version 5.1.1, simplified in the same way, with the coasts and the border with France drawn loosely, and the Ebro, Orduña and some points of Tuscany drawn by hand between the towns of both sides |
| the figures of the speed camera panel (`shapes` of `countries/ES/country.json`) and of the warning signs (`shapes` of `countries/_europe/signs.json`) | public domain | outlines of the official drawings on Wikimedia Commons (Spanish traffic sign catalogue), see the `ATTRIBUTION.txt` of each folder |
| `countries/ES/regions/escudo_avila.png`, `escudo_alava.png` | public domain | Wikimedia Commons, see `countries/ES/ATTRIBUTION.txt`. Coats of arms are official insignia: their use may be restricted by law regardless of copyright |
| `countries/ES/escudo_estado_blanco.png` | public domain | coat of arms of the kilometre post S-574, cut out of the official drawing `Spain_traffic_signal_S-574.svg` on Wikimedia Commons (BOE-A-2025-12199); the same note on coats of arms applies |

## Assets downloaded by `fetch_assets.py`

| Asset | Source | Licence |
|---|---|---|
| Textures in `assets/cc0/` | [ambientCG](https://ambientcg.com) | CC0 1.0 |
| Tree models in `assets/polyhaven/` (optional) | [Poly Haven](https://polyhaven.com) | CC0 1.0 |
| Tree sprites in `assets/sprites/` | rendered by this project from the Poly Haven models and the procedural trees | CC0 1.0 |
| Leaves and barks in `assets/foliage/` (optional, for the procedural trees) | [ambientCG](https://ambientcg.com) (LeafSet001, 013, 014, 016 and 023; Bark001, 004, 006, 007 and 009) and [Poly Haven](https://polyhaven.com) (pine_bark, japanese_zelkova_bark, bark_willow_02, chinese_cedar_bark, metasequoia_bark, palm_bark, palm_tree_bark) | CC0 1.0 |
| Procedural trees in `assets/procedural/` (optional) | made by `tools/proc_trees.py`, with the images of `assets/foliage/` | CC0 1.0 |

CC0 needs no attribution. The built tracks contain these textures, so sharing a track is allowed.

## The data of each map

A built track contains data derived from the sources it was made from. You need nothing for your own use. **If you
share a track** (a download, a mod site, a server), these are the obligations of the built-in sources:

| Source | Licence | What you must do |
|---|---|---|
| OpenStreetMap (roads, buildings, land use, names) | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/) | Credit "© OpenStreetMap contributors" visibly. The track is a *produced work*: credit is enough. `network.json` (and any other file of OSM data you share as data) is a *derivative database*: it must be shared under the ODbL too |
| IGN vegetation heights `mdsn_v025` (Spain, `TREE_HEIGHTS`; used to size the trees, not shipped) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Credit, e.g. "Tree heights from the LiDAR of the PNOA © Instituto Geográfico Nacional" |
| IGN MDT05 / MDT25 and PNOA orthophoto (Spain) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Credit, e.g. "PNOA orthophoto courtesy of © Instituto Geográfico Nacional" |
| TINITALY 1.1 (INGV, Italy) | CC BY 4.0 | Credit "TINITALY/01 – INGV" |
| swisstopo swissALTI3D, SWISSIMAGE | Swiss open government data (OGD), free use with attribution | Credit "© swisstopo" |
| IGN France RGE ALTI, BD ORTHO | [Licence Ouverte](https://www.etalab.gouv.fr/licence-ouverte-open-licence/) | Credit "© IGN France", with the date of the data if you know it |
| Mapterhorn (`"mapterhorn"`) | that of each national model: [mapterhorn.com/attribution](https://mapterhorn.com/attribution) | Credit Mapterhorn and the producers. The credits of the map name them with their licences, from the index of Mapterhorn, which goes by tiles of some km: near a border it can name one too many. Read the licence of the ones that are not Creative Commons or another open one (Japan, for example) before you share the map |
| GEM-15 v1.1 (`"gem15"`) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Credit "GEM-15 v1.1 © Google" |
| GEDTM30 v1.2 (`"gedtm30"`) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Credit "GEDTM30 v1.2 © OpenGeoHub" |
| Sentinel-2 cloudless 2017 (`"sentinel2"`) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (the photos from 2018 on are not: they forbid commercial use) | Credit "Sentinel-2 cloudless 2017 (s2maps.eu) by EOX IT Services GmbH, contains modified Copernicus Sentinel data 2017" |
| Regional Italian orthophotos (e.g. Regione Toscana), PCN | usually CC BY 4.0; check each service | Credit the provider |
| Spanish Catastro (DGC) | free use with attribution | Credit "Dirección General del Catastro" |
| Cadastre of Álava, Navarra | CC BY 4.0 | Credit "© Diputación Foral de Álava" / "Gobierno de Navarra" |

The installed track carries its credits in `ui/ui_track.json` (and in each layout's `ui/<layout>/ui_track.json`).
This is the description that Content Manager shows: the map's description followed by the data credits. The same
credits go at the foot of the reference map (`out/reference_map.png`).

- **By default** (`DATA_CREDITS = None`) the credits are built from the sources the config uses: "Roads, land use and
  buildings © OpenStreetMap contributors (ODbL)", then the credit of the `DEM_SOURCE`, of the `ORTHO` source(s) and,
  with `BUILDINGS_SOURCE = "catastro"`, of the cadastre(s). For example, with the defaults:
  `Roads, land use and buildings © OpenStreetMap contributors (ODbL); Relief MDT05 © Instituto Geográfico Nacional
  (CC BY 4.0); Orthophoto PNOA © Instituto Geográfico Nacional (CC BY 4.0)`.
- **An `ORTHO` or `CATASTRO_SOURCE` entry of your own** should carry its credit: `dict(url=, layer=, credit="Orthophoto
  © Regione Toscana (CC BY 4.0)")`. Without it, the credit is the server's host name (orthophoto) or the `name`
  (cadastre). A `DEM_SOURCE` of your own, too.
- **`DATA_CREDITS`** replaces the whole text. Always include "© OpenStreetMap contributors". For example:

```python
DATA_CREDITS = ("Real terrain: TINITALY/01 (INGV, CC BY 4.0); orthophoto Regione Toscana (CC BY 4.0); "
                "roads and buildings © OpenStreetMap contributors (ODbL)")
```

Check the licence of any service you add (see [data-sources.md](data-sources.md)) before sharing a track made
with it.

## AC and CSP

Assetto Corsa, Content Manager and Custom Shaders Patch are not part of this project and are not distributed with it.
The tracks are content for them. Follow each tool's terms when you share a track.
