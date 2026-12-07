"""Regenerates only the layouts (grids, AI line, maps, UI, ext_config) without rebuilding the world KN5.

Uses the profiles saved by build_track.py in maps/<id>/build/profiles.npz.
Usage:  .venv\\Scripts\\python.exe tools\\relayout.py [--map <id>] [--install]
"""
from __future__ import annotations

import re
import shutil
import sys

import numpy as np

import build_track as bt
import layouts as lay


def main():
    prof = np.load(bt.M.BUILD / "profiles.npz")
    strokes = []
    for d in bt.NET["strokes"]:
        st = bt.Stroke(d)
        xyz = prof[f"s{st.id}"]
        if len(xyz) != len(st.xy) or not np.allclose(xyz[:, :2], st.xy):
            raise SystemExit(f"profiles.npz does not match the network ({st.ref}): run build_track.py")
        st.z = xyz[:, 2]
        if xyz.shape[1] > 3:
            st.e = xyz[:, 3]
        strokes.append(st)
    bt.resolve_junctions(strokes)          # trimming at junctions and plane of the main road (zover): real heights
    ext = bt.BUILD / "extension" / "ext_config.ini"
    if ext.exists():
        cfg = ext.read_text(encoding="utf-8")
        mats = [m.strip() for m in re.search(r"GRASS_MATERIALS = (.*)", cfg).group(1).split(",")]
        if "svz_str_tunnel_lamp" in cfg:             # tunnel lights of the build
            import structures
            bt.EXT_EXTRA = structures.EXT_TUNNEL
    else:
        # the build stopped in the layouts (e.g. AI line) before writing ext_config: terrain materials taken
        # from the world KN5 files already written
        import kn5
        mats = sorted({m.name for f in bt.BUILD.glob(f"{bt.TRACK_ID}*.kn5") for m in kn5.read(f).materials
                       if m.name.startswith("svz_terrain_")})
    # leftovers of the previous structure (the default layout now goes in the root)
    for p in [bt.BUILD / lay.DEFAULT_LAYOUT, bt.BUILD / "ui" / lay.DEFAULT_LAYOUT]:
        if p.is_dir():
            shutil.rmtree(p)
    old = bt.BUILD / f"models_{lay.DEFAULT_LAYOUT}.ini"
    if old.exists():
        old.unlink()
    world = sorted(f.name for f in bt.BUILD.glob(f"{bt.TRACK_ID}*.kn5"))
    bt.write_layouts(strokes, mats, world)
    if "--install" in sys.argv:
        bt.install()


if __name__ == "__main__":
    main()
