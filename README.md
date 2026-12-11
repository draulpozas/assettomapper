# AssettoMapper

Builds drivable [Assetto Corsa](https://www.assettocorsa.it/) maps of real places, for Content Manager with Custom
Shaders Patch (CSP). It uses real data for the terrain (a 5 m elevation model), the roads (OpenStreetMap) and the
ground texture (an aerial orthophoto). Then it generates the rest:

- road surfaces fitted to the terrain, with junctions, verges, markings and guardrails;
- bridges, tunnels, retaining walls, lakes and rivers;
- trees, vineyards and villages;
- road signs in the style of each country;
- start points, an optional AI line and CSP traffic.

You choose a window on the map, a list of roads and a few options in one `config.py` per map. The scripts do the
rest and install the track into Assetto Corsa.

[![CI](https://github.com/draulpozas/assettomapper/actions/workflows/ci.yml/badge.svg)](https://github.com/draulpozas/assettomapper/actions/workflows/ci.yml)

![A road built by AssettoMapper, driven in Assetto Corsa](docs/img/hero.jpg)

| | |
|---|---|
| ![A village generated from OpenStreetMap](docs/img/village.jpg) | ![The track in Content Manager](docs/img/content-manager.jpg) |

<sub>Screenshots of tracks built from real places in Spain. Terrain and orthophoto © Instituto Geográfico Nacional
(CC BY 4.0); roads, land use and buildings © OpenStreetMap contributors (ODbL).</sub>

## Requirements

- Windows 10/11. The scripts are Python and PowerShell. The tracks are for the Windows version of AC.
- Assetto Corsa with [Content Manager](https://acstuff.club/app/) and [Custom Shaders Patch](https://acstuff.club/patch/).
- Python 3.13.
- About 2–10 GB of free disk per map. 16 GB of RAM is enough for maps of up to ~30 × 15 km.
- Optional: Blender 4.2, only to re-render tree sprites or to make previews without opening AC.
- Data sources: the built-in ones cover Spain (IGN), Italy (TINITALY + regional WMS) and Switzerland (swisstopo).
  OpenStreetMap works everywhere. Other regions need a data source, often only a URL in the config (see
  [docs/data-sources.md](docs/data-sources.md)).

## Install

```powershell
git clone https://github.com/draulpozas/assettomapper.git AssettoMapper
cd AssettoMapper
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy settings.example.json settings.json      # then edit ac_root (your AC folder)
.venv\Scripts\python.exe tools\fetch_assets.py
```

`fetch_assets.py` downloads the CC0 textures and the tree sprite pack (about 300 MB, from the
[release](https://github.com/draulpozas/assettomapper/releases)). The details are in [docs/install.md](docs/install.md).

## First map in two minutes

`testbed` is an invented, flat 2 × 2 km test map. It needs no downloads:

```powershell
powershell -ExecutionPolicy Bypass -File maps\testbed\chain.ps1
```

It generates the data, builds the track and installs it in AC (replacing `content\tracks\testbed`, if there is one). Then open Content Manager and drive
"Testbed". See [docs/quickstart.md](docs/quickstart.md).

## A map of a real place

```powershell
.venv\Scripts\python.exe tools\new_map.py my_valley --center 40.85 -4.05 --size 10 8 --name "My valley" --activate
.venv\Scripts\python.exe tools\fetch_osm.py
.venv\Scripts\python.exe tools\fetch_dem.py
.venv\Scripts\python.exe tools\candidates_map.py      # choose the roads, write them into maps\my_valley\config.py
```

[docs/new-map.md](docs/new-map.md) walks through every step: roads, orthophoto, textures, trees, build and test in
the game.

## Documentation

| | |
|---|---|
| [docs/install.md](docs/install.md) | Installation and settings |
| [docs/quickstart.md](docs/quickstart.md) | The test map in one minute |
| [docs/new-map.md](docs/new-map.md) | A new map, step by step (area or single road) |
| [docs/gui.md](docs/gui.md) | The local web GUI: draw the window, edit the config, run the checks |
| [docs/config-reference.md](docs/config-reference.md) | Every option of a map's `config.py` |
| [docs/pipeline.md](docs/pipeline.md) | The scripts, their order, inputs, outputs and times |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Problems by symptom: log message → cause → what to change |
| [docs/data-sources.md](docs/data-sources.md) | Elevation, orthophoto, OSM and buildings; how to add a source |
| [docs/regions-and-signs.md](docs/regions-and-signs.md) | Sign styles per country, region signs and coats of arms |
| [docs/ac-csp-notes.md](docs/ac-csp-notes.md) | How AC and CSP behave, and the rules the code follows because of it |
| [docs/licensing.md](docs/licensing.md) | Licences of the code, assets and data; what to credit when you share a map |
| [AGENTS.md](AGENTS.md) | Instructions for AI coding agents working on this repository |

## Licence

Copyright © 2026 draulpozas.

AssettoMapper is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
version (GPL-3.0-or-later). It is distributed in the hope that it will be useful, but without any warranty. See
[LICENSE](LICENSE).

The GPL applies to the code of this repository. A track you build is output of the program: what you must credit
when you share one comes from the data, textures and font it contains (see [docs/licensing.md](docs/licensing.md)).

Changes: [CHANGELOG.md](CHANGELOG.md). Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).
