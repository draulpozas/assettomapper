"""Regenerates only the starts (grids, AI line, traffic, maps, UI, ext_config) without rebuilding the world KN5.

Uses the profiles saved by build_track.py in maps/<id>/build/profiles.npz. It is the step `layouts` of rebuild.ps1
(-From layouts) and what «Update starts in AC» runs in the app.
Usage:  .venv\\Scripts\\python.exe tools\\relayout.py [--map <id>] [--install]
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import numpy as np

import countries
import mapcfg as M
import netinputs

# folders of the track that are not of a start
TRACK_FOLDERS = {"ai", "data", "extension", "ui", "skins", "sfx", "content"}


def check_config(full_build: bool = False, ai_line: bool = True) -> None:
    """What layouts.py needs of the config, said without a traceback and before anything is written.
    full_build: for build_track.py, which also needs the country.json files (signs) and does not stop for a DEFAULT_LAYOUT
    that is not a start (no start then goes at the root of the track). ai_line=False: build_track.py --check, which makes no AI line."""
    if full_build:
        countries.check()
    starts = getattr(M.C, "LAYOUTS", None)
    if not starts:
        raise SystemExit("LAYOUTS in the config is empty: the track needs at least one start (Spawns & Layouts tab of the app, or see "
                         "docs/new-map.md, 'Start points'). Nothing was changed.")
    if not full_build and getattr(M.C, "DEFAULT_LAYOUT", None) not in starts:
        raise SystemExit(f"DEFAULT_LAYOUT = {getattr(M.C, 'DEFAULT_LAYOUT', None)!r} is not one of the starts of LAYOUTS "
                         f"({', '.join(starts)}): choose the default one (☆ in the Spawns & Layouts tab). Nothing was changed.")
    if ai_line and getattr(M.C, "AI_LINE", True) and not getattr(M.C, "LOOP", None):
        raise SystemExit("AI_LINE is on but LOOP is empty: mark the AI loop (AI loop in the General tab of the app) or turn "
                         "the AI line off (untick AI opponents there, or set AI_LINE = False). Nothing was changed.")


def build_problem() -> str:
    """For rebuild.ps1, before a chain that builds: what build_track.py would stop for at its start, or ""."""
    try:
        check_config(full_build=True)
    except SystemExit as e:
        return str(e)
    return ""


def world_files(track: Path, track_id: str) -> list[str]:
    return sorted(f.name for f in track.glob(f"{track_id}*.kn5") if not f.name.startswith(netinputs.SPAWN))


def start_files(track: Path, start: str) -> list[Path]:
    """What write_layouts makes for a start that is not the default one. Without the folders if its name is not safe as
    one: empty, with dots or spaces at the ends (Windows drops them), or that of a folder of the track itself."""
    out = [track / f"models_{start}.ini"]
    if start and start == start.strip(". ") and start.casefold() not in TRACK_FOLDERS:
        out += [track / start, track / "ui" / start]
    return out


def remove_old_starts(track: Path, starts, default: str) -> list[str]:
    """Deletes from the built track the files of the starts that are no longer in the config, known by their
    svz_spawn_<id>.kn5, and the subfolders of the default one (it goes in the root). Returns the deleted starts."""
    def delete(p: Path):
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()

    keep = {s.casefold() for s in starts}            # Windows: Loma and loma are the same files
    gone = []
    for f in sorted(track.glob(f"{netinputs.SPAWN}*.kn5")):
        start = f.stem[len(netinputs.SPAWN):]
        if start.casefold() in keep:
            continue
        for p in start_files(track, start):
            delete(p)
        f.unlink()                                    # the last one: if something fails before, the next run finds it again
        gone.append(start)
    for p in start_files(track, default):
        delete(p)
    return gone


def main():
    check_config()
    world = world_files(M.TRACK_BUILD, M.C.TRACK_ID)
    if not world or not (M.BUILD / "profiles.npz").exists():
        raise SystemExit(f"{M.MAP_ID} has no built track ({M.TRACK_BUILD}): build the map first (Generate… in the app, or "
                         f"rebuild.ps1 {M.MAP_ID}). Nothing was changed.")
    netinputs.adopt_built(M.DIR, M.C)
    import build_track as bt
    import layouts as lay
    prof = np.load(M.BUILD / "profiles.npz")
    strokes = []
    changed = "the roads are not the ones of the built track ({}): build the map again (Generate… in the app, or rebuild.ps1 " \
              f"{M.MAP_ID} -Full). Nothing was changed."
    if {f"s{d['id']}" for d in bt.NET["strokes"]} != set(prof.files):
        raise SystemExit(changed.format("network.json has other roads"))
    order = {name: i for i, name in enumerate(prof.files)}        # the order in which the build solved them: the same files come out
    for d in sorted(bt.NET["strokes"], key=lambda d: order[f"s{d['id']}"]):
        st = bt.Stroke(d)
        xyz = prof[f"s{st.id}"]
        if len(xyz) != len(st.xy) or not np.allclose(xyz[:, :2], st.xy):
            raise SystemExit(changed.format(st.ref))
        st.z = xyz[:, 2]
        if xyz.shape[1] > 3:
            st.e = xyz[:, 3]
        strokes.append(st)
    bt.resolve_junctions(strokes)          # trimming at junctions and plane of the main road (zover): real heights
    ext = bt.BUILD / "extension" / "ext_config.ini"
    if ext.exists():
        cfg = ext.read_text(encoding="utf-8")
        mats = [m.strip() for m in re.search(r"GRASS_MATERIALS = (.*)", cfg).group(1).split(",")]
        special = cfg
    else:
        # the build stopped in the layouts (e.g. AI line) before writing ext_config: terrain materials taken
        # from the world KN5 files already written
        import kn5
        names = sorted({m.name for f in world for m in kn5.read(bt.BUILD / f).materials})
        mats = [n for n in names if n.startswith("svz_terrain_")]
        special = " ".join(names)
    # sections of ext_config that depend on what the build made: tunnel lights and the water of lakes and rivers
    if "svz_str_tunnel_lamp" in special:
        import structures
        bt.EXT_EXTRA = structures.EXT_TUNNEL
    if re.search(r"\bsvz_water\b", special):
        bt.WATER_MATS = ["svz_water"]
    bt.write_layouts(strokes, mats, world)
    gone = remove_old_starts(bt.BUILD, lay.LAYOUTS, lay.DEFAULT_LAYOUT)
    if gone:
        bt.log("removed the files of the starts that are no longer in the config: " + ", ".join(gone))
    if "--install" in sys.argv:
        bt.install()
    netinputs.write_built(M.DIR, starts=M.INPUTS["starts"])


if __name__ == "__main__":
    main()
