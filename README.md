<h1>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/logo/logo-dark.svg">
  <img src="docs/img/logo/logo.svg" alt="AssettoMapper" width="480">
</picture>
</h1>

Builds drivable [Assetto Corsa](https://www.assettocorsa.it/) maps of real places, for Content Manager with Custom
Shaders Patch (CSP). It uses real data for the terrain (a 5 m elevation model), the roads (OpenStreetMap) and the
ground texture (an aerial orthophoto). Then it generates the rest:

- road surfaces fitted to the terrain, with junctions, verges, markings and guardrails;
- bridges, tunnels, retaining walls, lakes and rivers;
- trees, vineyards and villages;
- road signs in the style of each country;
- start points, an optional AI line and CSP traffic.

You do it in a local web app: draw the area (or a road from A to B) on a map, choose the roads and a few options, and
press a button. It downloads the data, builds the track and installs it into Assetto Corsa. Each map is one plain
`config.py`, so it can also be made from the command line or by an AI coding agent.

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
- Data sources: the built-in ones cover Spain (IGN), Italy (TINITALY + regional WMS), Switzerland (swisstopo) and France (IGN). The rest of the world has the national models of Mapterhorn or, where there are none, a coarser relief (15–30 m), with a satellite photo.
  OpenStreetMap works everywhere. More countries will get sources of their own in future versions. Until then, you can add a
  better one yourself, often only a URL in the config (see [docs/data-sources.md](docs/data-sources.md)).

## Supported countries and the rest of the world

You can make a map anywhere, but it looks closest to the real place in the regions that AssettoMapper knows. The others get something generic:

| | Specific in | Everywhere else |
|---|---|---|
| Relief and photo | Spain, Italy, Switzerland and France | those of the whole world, often less detailed ([what to expect](docs/data-sources.md#places-without-sources-of-their-own)) |
| Road signs | Spain, Italy, Switzerland and France | [generic European signs](docs/regions-and-signs.md) |
| Vegetation (biome) | Spain, Portugal, the Pyrenees, the Alps, Tuscany, Sardinia and Corsica | a generic mix of trees, or that of high mountains ([biomes](docs/config-reference.md#biomes)) |
| Style of the buildings | Spain, the Pyrenees, the Alps, Tuscany, Sardinia and Corsica | a generic style ([building styles](docs/config-reference.md#building-styles)) |

The biome and the building style go by region, not by country: the Austrian Alps get alpine houses, and the north of France gets the
generic ones. You can choose another biome or building style from the list for any map.

## Install

Download **[AssettoMapper-Setup.exe](https://github.com/draulpozas/assettomapper/releases/latest/download/AssettoMapper-Setup.exe)**
and run it. That one file is all you need: it downloads the code of the latest release into the folder you choose,
installs Python 3.13 if it is missing and its libraries, finds your Assetto Corsa folder, and downloads the CC0 textures
and tree sprites (about 330 MB). You do not need git or a console. To update, run the setup of the new version in your AssettoMapper folder: it
asks before it changes anything, and leaves your maps alone. The `.exe` is not signed: if Windows SmartScreen
warns, choose **More info** → **Run anyway**.

To install by hand (or with git):

```powershell
git clone https://github.com/draulpozas/assettomapper.git AssettoMapper
cd AssettoMapper
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy settings.example.json settings.json      # then edit ac_root (your AC folder)
.venv\Scripts\python.exe tools\fetch_assets.py
```

The details are in [docs/install.md](docs/install.md).

## Start

The setup can start the app and put a shortcut on the desktop. Later, double-click that shortcut or
**`AssettoMapper.exe`** in the AssettoMapper folder. The app opens in the browser; closing the console window stops it.
`AssettoMapper.exe` is only a launcher and has to stay in its folder.

## Check it with the test map

`testbed` is an invented 2 × 3 km map, with a plain, a village and a sierra. It needs no downloads, and takes about two minutes:

```powershell
powershell -ExecutionPolicy Bypass -File maps\testbed\chain.ps1
```

It generates the data, builds the track and installs it in AC (replacing `content\tracks\testbed`, if there is one). Then open Content Manager and drive
"Testbed". See [docs/quickstart.md](docs/quickstart.md).

## A map of a real place

In the app:

1. Press **New map**, draw a rectangle (or press **A → B** and click along a road), and give the map a name.
2. Follow the step bar at the top: map data, elevation, roads, network, photo and start. It always says what comes next.
3. Set the season, the style of the houses and the other basics in the **General** tab, and press **Save**.
4. Press **Generate…**. When it ends, the track is in Content Manager.

[docs/new-map.md](docs/new-map.md) walks through it. A first map takes from half an hour to a few hours, mostly
downloads.

## With an AI agent or the command line

Everything the app does is a script in `tools/` and an option in the map's `config.py`, and the two ways can be mixed on
the same map. [AGENTS.md](AGENTS.md) tells an AI agent (Claude Code, Codex, Cursor…) how to make maps here; for a chat
without access to the repository, give it [docs/llms-full.txt](docs/llms-full.txt), the whole documentation in one file.
The same steps as commands are in [docs/new-map.md](docs/new-map.md#the-same-steps-as-commands). An agent is most useful
for what the app does not do: options that are code, odd junctions, and finding out why something looks wrong in the game.

## Documentation

| | |
|---|---|
| [docs/install.md](docs/install.md) | Installation and settings |
| [docs/quickstart.md](docs/quickstart.md) | The test map in two minutes |
| [docs/new-map.md](docs/new-map.md) | A new map, step by step, in the app and as commands |
| [docs/gui.md](docs/gui.md) | The app in detail: every tab and what it writes |
| [docs/config-reference.md](docs/config-reference.md) | Every option of a map's `config.py` |
| [docs/pipeline.md](docs/pipeline.md) | The scripts, their order, inputs, outputs and times |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Problems by symptom: log message → cause → what to change |
| [docs/data-sources.md](docs/data-sources.md) | Elevation, orthophoto, OSM and buildings; how to add a source |
| [docs/regions-and-signs.md](docs/regions-and-signs.md) | Sign styles per country, region signs and coats of arms |
| [docs/ac-csp-notes.md](docs/ac-csp-notes.md) | How AC and CSP behave, and the rules the code follows because of it |
| [docs/licensing.md](docs/licensing.md) | Licences of the code, assets and data; what to credit when you share a map |
| [AGENTS.md](AGENTS.md) | Instructions for AI agents that make maps |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to change the code: rules, checks and modules |

## Licence

Copyright © 2026 draulpozas.

AssettoMapper is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
version (GPL-3.0-or-later). It is distributed in the hope that it will be useful, but without any warranty. See
[LICENSE](LICENSE).

The GPL applies to the code of this repository. A track you build is output of the program: what you must credit
when you share one comes from the data, textures and font it contains (see [docs/licensing.md](docs/licensing.md)).

Changes: [CHANGELOG.md](CHANGELOG.md). Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).
