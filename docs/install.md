# Installation

## Quick way: the setup program

Download
[AssettoMapper-Setup.exe](https://github.com/draulpozas/assettomapper/releases/latest/download/AssettoMapper-Setup.exe)
and run it. It does the rest of this page with a window and no console:

1. downloads the code of the latest release from GitHub into the folder you choose (by default
   `%USERPROFILE%\AssettoMapper`; a folder with other files in it gets an `AssettoMapper` subfolder);
2. finds Python 3.13, or downloads the official installer from python.org (for your user only, no administrator;
   it checks that the installer is signed by the Python Software Foundation);
3. creates `.venv`, checks that it really has Python 3.13 and installs `requirements.txt`. If Python cannot be made to work,
   a message says what is wrong and what to do;
4. finds your Assetto Corsa folder in the Steam libraries (or you choose it with **Browse…**) and writes `settings.json`;
5. downloads the shared assets (about 330 MB; it resumes if it is interrupted);
6. optionally adds a shortcut on the desktop and starts the app.

You still need Assetto Corsa, Content Manager and CSP (step 1). It is safe to run again: it repairs what is missing.
Run from a folder that already has the code (the one of a zip or a clone, or a previous installation), it uses that
code: see [Updating](#updating). The window is in English or Spanish (the language of Windows; the box at the top right
changes it). Everything it does is also written in `setup.log`. The `.exe` is not signed:
if Windows SmartScreen warns, choose **More info** → **Run anyway**. For support there is
`AssettoMapper-Setup.exe --silent [--dir "<folder>"] [--ac-root "<folder>"] [--skip-assets] [--update] [--lang es]`, with
no window. If a
download fails with a certificate error, see [troubleshooting.md](troubleshooting.md#downloads). The manual steps are
below.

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

Disk space: about 300 MB for the shared assets, plus 2–10 GB per real map. The downloaded data, the build files and
the installed track are the largest parts.

## 2. Clone and create the Python environment

```powershell
git clone https://github.com/draulpozas/assettomapper.git AssettoMapper
cd AssettoMapper
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

In Windows PowerShell 5.1, pip's notice `A new release of pip is available` can appear in red as a
`NativeCommandError`, even though the installation worked. It is only a notice: if the lines above it end with
`Successfully installed …`, go on.

Always run the scripts with `.venv\Scripts\python.exe`, from the root of the repository. They find the maps and
assets relative to that folder.

Git is optional. If you download the repository as a zip instead of cloning it (or keep your maps in a folder
without git), the scripts and `tools\rebuild.ps1` work the same, without what reads the git history: the mapper
version in the build log, the build registry (`BUILDS.txt`), `mapper.lock` and the warning about other branches. The
log says what was left out.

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
- `content/tracks` inside `ac_root` is created if it is missing. Nothing checks `ac_root` before the first
  `--install`: if the path is wrong, the track is copied to the wrong place and you only find out in Content Manager.
  Check it now: the folder must contain `acs.exe`.

  ```powershell
  Test-Path "<ac_root>\acs.exe"        # must print True
  ```

  After an install, the build log says where it went (`installed in …`): it must be inside your AC folder.
- `blender`: only needed for the optional Blender tools. Without Blender, delete the line or leave it as it is:
  nothing reads it unless you run those tools.
- `workspace` (optional, not in the example): the folder that holds your `maps\`, when it is not this repository.
  See [Optional: maps in another folder](#optional-maps-in-another-folder).

`settings.json` is not tracked by git. Each PC keeps its own.

## 4. Shared assets

```powershell
.venv\Scripts\python.exe tools\fetch_assets.py
```

This downloads the CC0 textures listed in `assets.json` (ambientCG) into `assets/cc0/` and installs the tree sprite
pack into `assets/sprites/`. It checks every file by its SHA-256, can resume an interrupted download, and prints one
progress line per MB. It ends with `assets complete`.

- The sprite pack (`assettomapper-sprites.zip`, about 330 MB) is attached to the GitHub release of the version
  named in `assets.json`. If you already have the zip (or the download is blocked), install it from the file:
  `tools\fetch_assets.py --pack sprites=<path to assettomapper-sprites.zip>`. The SHA-256 is checked either way.
- `--check` only verifies what is already there.
- `--procedural` and `--models` download the source tree models. You only need them to re-render sprites.

## 5. Check the installation

Build the test map (about 2 minutes; see [quickstart.md](quickstart.md)). It installs the track into AC and
replaces `content\tracks\testbed` without asking: if you already have a track with that folder name, move it first.

```powershell
powershell -ExecutionPolicy Bypass -File maps\testbed\chain.ps1
```

The last line should be `=== end <time>`. The track `testbed` then appears in Content Manager.

## 6. Start the app

Double-click `AssettoMapper.exe` in the root of the repository, or run:

```powershell
powershell -ExecutionPolicy Bypass -File tools\gui.ps1
```

It opens `http://127.0.0.1:8765/` in the browser. The console window has to stay open while you use it. If it says
`Python environment not found`, step 2 is missing. The `.exe` is not signed: if Windows asks, choose **More info** →
**Run anyway**, or use the command. Now make your first map: [new-map.md](new-map.md).

## Optional: maps in another folder

By default the maps live in `maps/` inside the repository, and git ignores every map except `_template` and
`testbed`. To keep your maps somewhere else, for example in a repository of your own, add
`"workspace": "<folder>"` to `settings.json`, or set the environment variable `ASSETTOMAPPER_WORKSPACE=<folder>`
(it wins over `settings.json`). The scripts then look for maps in `<folder>\maps\`, and `new_map.py` creates them
there. The assets and the code are still the ones of this repository, and `testbed` is still found here.

With a workspace, `tools\rebuild.ps1` writes its log in `<folder>\maps\<id>\`, checks the branches of the
workspace's git repository (if it is one) for changes to the map, and records both versions in the log header and
in `<folder>\BUILDS.txt`: the mapper's (its tag, or commit) and the commit of the maps repository. To go back to the
mapper version of an old build, check out that tag or commit in this repository.

To pin the mapper version your maps expect, write `<folder>\mapper.lock` with
`powershell -ExecutionPolicy Bypass -File tools\rebuild.ps1 -Lock` and commit it with the maps. When the mapper is at
another commit, `rebuild.ps1` warns, on screen and in the log, and builds anyway. Run `-Lock` again to accept the new
version.

## Updating

Close the app first, and start it again afterwards.

**With the setup program** (the way for an installation made with it, or from a zip): download
[AssettoMapper-Setup.exe](https://github.com/draulpozas/assettomapper/releases/latest/download/AssettoMapper-Setup.exe)
again and run it from your AssettoMapper folder (or run it from anywhere and choose that folder). It reads the `VERSION`
file (`unknown` if there is none), asks GitHub for the latest release and, if that is newer, says so and asks whether to
update. If you accept, it downloads the new code, installs the libraries and downloads the tree sprites and textures if
they changed. It does not touch your maps (`maps\<id>`), `settings.json`, the downloaded assets or the tracks already
installed in Assetto Corsa: to get the improvements in a map you built, build it again (the `CHANGELOG.md` says from which
step). If you say no, it only repairs what is missing. A folder that is a git clone is not overwritten: use `git pull`.
Files that a newer version no longer has stay where they are. With `--silent` it only says that there is a newer version;
add `--update` to install it.

**By hand:**

```powershell
git pull
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe tools\fetch_assets.py
.venv\Scripts\python.exe tools\migrate_config.py --all --dry-run
```

`migrate_config.py` shows the option names in your maps' configs that have been renamed. It rewrites them if you run
it without `--dry-run`, and it keeps a copy of each old file as `config.py.bak`. The old names keep working for one
version, with a note in the log.
