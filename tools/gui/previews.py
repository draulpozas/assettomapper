"""The review tools of the mapper as GUI buttons: what each one needs (to say why it is off) and the pictures it left."""
from __future__ import annotations

import re
import time
from pathlib import Path

# action -> label, script and arguments, what it needs (keys of state()), where its output goes
TOOLS = [
    dict(act="check", label="Profiles and junctions (--check)", needs=["network", "dem", "layouts"], build=False,
         out=["structures.png", "junctions.png"], cmd=["tools/build_track.py", "--check"],
         help="vertical profiles, structures and junction report, without building"),
    dict(act="refmap", label="Reference map (relief)", needs=["profiles", "trees"], build=True,
         out=["reference_map.png"], cmd=["tools/reference_map.py"], help="relief, roads and villages of the built map"),
    dict(act="junction_check", label="Measure junctions", needs=["kn5"], build=True,
         out=["junctions_check.txt", "junctions_check/"], cmd=["tools/junction_views.py", "--check"],
         help="holes and steps of each junction, on the built mesh"),
    dict(act="junction_3d", label="Junction 3D views", needs=["kn5"], build=True,
         out=["junctions_index.png", "junctions_3d/"], cmd=["tools/junction_views.py"], help="numbered views of each junction"),
    dict(act="struct_3d", label="Bridge and tunnel views", needs=["kn5", "profiles"], build=True,
         out=["structures_3d/"], cmd=["tools/struct_views.py"], help="each bridge and tunnel of the built track"),
    dict(act="sign_3d", label="Sign views (Blender)", needs=["kn5", "signs"], build=True,
         out=["signs_3d.png"], cmd=["tools/sign_views.py"], help="one sign of each kind, from the front and from behind"),
]
NEEDS = dict(network="network.json (network.py)", dem="the DEM (Download DEM)", layouts="a start in LAYOUTS",
             profiles="build/profiles.npz (a build)", trees="build/trees (the trees step)", kn5="the built track (a build)",
             signs="out/signs.json (a build)")
DIRS = ("junctions_check", "junctions_3d", "structures_3d")
NAME = re.compile(r"[\w\-.]+\.png$")


def state(d: Path, ns: dict) -> dict:
    track = d / "build" / "track" / str(ns.get("TRACK_ID", ""))
    return dict(network=(d / "network.json").exists(), dem=(d / "data/dem/mdt05.npy").exists(), layouts=bool(ns.get("LAYOUTS")),
                profiles=(d / "build/profiles.npz").exists(), trees=(d / "build/trees/instances.npz").exists(),
                kn5=any(track.glob("*.kn5")) if track.is_dir() else False, signs=(d / "out/signs.json").exists())


def _when(f: Path) -> str:
    return time.strftime("%d %b %H:%M", time.localtime(f.stat().st_mtime))


def listing(d: Path, ns: dict) -> dict:
    """Each tool with what it misses, and the files it has written (name under out/, date)."""
    st, out = state(d, ns), d / "out"
    tools = []
    for t in TOOLS:
        files = []
        for o in t["out"]:
            if o.endswith("/"):
                files += [dict(name=o + f.name, when=_when(f)) for f in sorted((out / o).glob("*.png")) if NAME.match(f.name)]
            elif (out / o).exists():
                files.append(dict(name=o, when=_when(out / o)))
        tools.append(dict(act=t["act"], label=t["label"], help=t["help"], build=t["build"],
                          missing=[NEEDS[n] for n in t["needs"] if not st[n]], files=files))
    return dict(tools=tools)


def file_path(d: Path, parts: list[str]) -> Path | None:
    """out/<name> or out/<known folder>/<name> for a picture or the junction report; None if it is not one of them."""
    ok = (len(parts) == 1 and (NAME.match(parts[0]) or parts[0] == "junctions_check.txt")) or \
         (len(parts) == 2 and parts[0] in DIRS and NAME.match(parts[1]))
    f = d.joinpath("out", *parts) if ok else None
    return f if f and f.is_file() else None
