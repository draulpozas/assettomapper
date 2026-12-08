# Installation

## 1. What you need

| | Notes |
|---|---|
| Windows 10/11 | The scripts are Python plus a few PowerShell files (`.ps1`). |
| Assetto Corsa | The Steam version. You need the path of its folder (the one with `acs.exe`). |
| [Content Manager](https://acstuff.club/app/) | To launch the tracks. Any recent version. |
| [Custom Shaders Patch](https://acstuff.club/patch/) | The tracks use CSP for lights, traffic, grass and water. Without CSP they load, but they look worse and some features are missing. |
| Python 3.13 | From python.org (tick "Add to PATH") or `winget install Python.Python.3.13`. |
| git | To clone the repository (or download it as a zip). |
| Blender 4.2 *(optional)* | Only for `tools\render_sprites.ps1` (new tree models) and `tools\kn5_preview.py` (pictures of a built track without opening AC). |

Disk space: about 400 MB for the shared assets, plus 2–10 GB per real map. The downloaded data, the build files and
the installed track are the largest parts.

## 2. Clone and create the Python environment

```powershell
git clone <repository url> AssettoMapper
cd AssettoMapper
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Always run the scripts with `.venv\Scripts\python.exe`, from the root of the repository. They find the maps and
assets relative to that folder.

## 3. Settings of this PC

```powershell
copy settings.example.json settings.json
notepad settings.json
```

```json
{
  "ac_root": "C:/Program Files (x86)/Steam/steamapps/common/assettocorsa",
  "blender": "C:/Program Files/Blender Foundation/Blender 4.2/blender.exe"
}
```

- `ac_root`: the AC folder. Tracks are installed into `<ac_root>/content/tracks/<TRACK_ID>/`. The environment
  variable `AC_ROOT` overrides it, which is useful to install into a test folder.
- `blender`: only needed for the optional Blender tools.

`settings.json` is not tracked by git. Each PC keeps its own.

## 4. Shared assets

```powershell
.venv\Scripts\python.exe tools\fetch_assets.py
```

This downloads the CC0 textures listed in `assets.json` (ambientCG) into `assets/cc0/` and the tree sprite pack into
`assets/sprites/`. It checks every file by its SHA-256 and can resume an interrupted download.

- Until the first release is published, the sprite pack has no download URL. If you were given the zip, install
  it with `tools\fetch_assets.py --pack sprites=<path to assettomapper-sprites.zip>`.
- `--check` only verifies what is already there.
- `--procedural` and `--models` download the source tree models. You only need them to re-render sprites.

## 5. Check the installation

Build the test map (about 1 minute; see [quickstart.md](quickstart.md)):

```powershell
powershell -ExecutionPolicy Bypass -File maps\banco_pruebas\chain.ps1
```

The last line should be `=== end <time>`. The track `banco_pruebas` then appears in Content Manager.

## Optional: maps in another folder

By default the maps live in `maps/` inside the repository, and git ignores every map except `_template` and
`banco_pruebas`. To keep your maps somewhere else, for example in a repository of your own, set
`ASSETTOMAPPER_WORKSPACE=<folder>`. The scripts then look for maps in `<folder>\maps\`, and `new_map.py` creates them
there. The assets and the code are still the ones of this repository.

## Updating

```powershell
git pull
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe tools\fetch_assets.py
.venv\Scripts\python.exe tools\migrate_config.py --all --dry-run
```

`migrate_config.py` shows the option names in your maps' configs that have been renamed. It rewrites them if you run
it without `--dry-run`, and it keeps a copy of each old file as `config.py.bak`. The old names keep working for one
version, with a note in the log.
