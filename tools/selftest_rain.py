"""Checks the rain of CSP (tools/rain.py) on an invented map, without building a track. Takes a few seconds.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_rain.py
On the map of maps/testbed/covered.py (tunnels, galleries, bends and junctions inside them), in a temporary workspace, it checks that:
  1. every material has a rule, the puddles are only on the road and nothing is matt and shiny at once;
  2. [RAIN_FX] names each material once per group, and the materials inside the tunnels in none;
  3. the asphalt of every tunnel, gallery and covered viaduct is under a box, and no box goes below its roof nor far beyond its ends;
  4. the names read from a KN5 without loading it are the ones that were written.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

TOOLS = Path(__file__).resolve().parent
MAP = "testbed_rain"
ROADSIDE = ("paint", "granite", "wood", "block", "mesh", "gate")     # roadside.textures(), which needs the assets
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def tool(script):
    r = subprocess.run([sys.executable, str(TOOLS / script), "--map", MAP], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if r.returncode:
        raise SystemExit(f"{script}: {r.stdout[-1500:]}{r.stderr[-3000:]}")


def known_materials():
    """The materials whose names come from tables of the code, and one of each of the others."""
    import powerlines
    import structures as SX
    out = [f"svz_str_{m}" for m in SX.MAT_LIGHT] + [f"svz_{m}" for m in powerlines.textures()]
    out += [f"svz_rs_{m}" for m in ROADSIDE]
    out += [f"svz_bar_{m}" for m in [*ROADSIDE, "concrete_w", "cap", "hedge", "leaves", "wire", "bars", "wall_stone"]]
    out += [f"svz_road_secondary_{e}_a{b}{t}" for e in "enw" for b in range(3) for t in ("", "_tun")]
    out += ["svz_concrete", "svz_asphalt_plain", "svz_terrain_0_1", "svz_terrain_0_1_maize", "svz_nograss_0_1", "svz_horizon_0_0",
            "svz_decals", "svz_worn", "svz_leaves", "svz_talud_rock_0_1", "svz_rock_0", "svz_sea", "svz_water", "svz_center",
            "svz_center_worn", "svz_marks", "svz_studs", "svz_hatch", "svz_kerb", "svz_paving", "svz_guardrail", "svz_delineator",
            "svz_stone_rail", "svz_trees", "svz_scrub", "svz_vines", "svz_bld_roof", "svz_signs", "svz_region_signs",
            "svz_lamp_metal", "svz_lamp_glass"]
    return out


def inside(P, q):
    """Points q (n, 2) inside the convex quadrilateral P (4, 2)."""
    e = np.roll(P, -1, 0) - P
    c = np.array([e[k, 0] * (q[:, 1] - P[k, 1]) - e[k, 1] * (q[:, 0] - P[k, 0]) for k in range(4)])
    return (c >= -1e-6).all(0) | (c <= 1e-6).all(0)


def main():
    sys.argv = [sys.argv[0], "--map", MAP]
    import build_track as bt
    import kn5
    import rain
    import structures as SX
    bt.log = lambda *a: None

    print("1. rules")
    names = known_materials()
    G = {n: rain.classify(n) for n in names}
    lost = [n for n, g in G.items() if g is None]
    check(not lost, f"{len(names)} materials, {len(lost)} without a rule {lost[:5]}")
    check(rain.classify("svz_something_new") is None, "a material nobody knows is told apart")
    road = ("svz_road_", "svz_asphalt", "svz_decals", "svz_worn", "svz_center", "svz_marks", "svz_hatch", "svz_kerb", "svz_paving")
    check(all(n.startswith(road) for n, g in G.items() if "PUDDLES" in g), "puddles only on the road")
    check(not [n for n, g in G.items() if "ROUGH" in g and {"SMOOTH", "PUDDLES"} & set(g)], "nothing matt has puddles or drops")

    print("2. [RAIN_FX]")
    text = rain.rain_fx(names)
    lines = dict(x.split(" = ", 1) for x in text.splitlines() if " = " in x)
    check(set(lines) == {f"{g}_MATERIALS" for g in rain.GROUPS}, f"{len(lines)} groups")
    lists = {k: v.split(", ") for k, v in lines.items()}
    check(all(len(v) == len(set(v)) for v in lists.values()), "no material twice in a group")
    check("_tun" not in text and "svz_str_tunnel" not in text, "nothing of the inside of the tunnels")
    check(all(len({G[n] for n in names if n.startswith(f)}) == 1 for f in rain.FAMILIES), "each wildcard covers materials of the same groups")

    print("3. boxes over the covered roads")
    sample, _ = bt.load_dem()
    strokes, _ = bt.profiles(sample)
    check(rain.load() is None, "a map built before has no file of boxes")
    bt.M.BUILD.mkdir(parents=True, exist_ok=True)
    rain.save(rain.boxes(strokes))
    dry_boxes = rain.load()
    B = [np.array(P) for _, P in dry_boxes]
    kinds = {}
    for st in strokes:
        for s_ in st.structs:
            if s_.kind not in ("tunnel", "gallery", "cbridge"):
                continue
            kinds[s_.kind] = kinds.get(s_.kind, 0) + 1
            rows = s_.rows
            z = SX.axis_z(st, rows)
            roof = z + (SX.T_CROWN if s_.kind == "tunnel" else SX.G_ROOF)
            dry = np.zeros((3, len(rows)), bool)
            for k, o in enumerate((-1, 0, 1)):
                q = st.xy[rows] + (o * st.hwv[rows])[:, None] * st.left[rows]
                for P in B:
                    plane = np.linalg.lstsq(np.column_stack([P[:, :2] - P[0, :2], np.ones(4)]), P[:, 2], rcond=None)[0]
                    top = np.column_stack([q - P[0, :2], np.ones(len(q))]) @ plane
                    dry[k] |= inside(P[:, :2], q) & (top > roof - rain.BOX_SAG) & (top < roof + 2.0)
            check(dry.all(), f"{s_.kind} {st.ref}, {s_.length:.0f} m: {(~dry).sum()} points of the asphalt in the rain")
    check({"tunnel", "gallery"} <= set(kinds), f"the map has {kinds}")
    size = [np.linalg.norm(P[1] - P[0]) for P in B]
    covered = sum(s_.length for st in strokes for s_ in st.structs if s_.kind in ("tunnel", "gallery", "cbridge"))
    check(max(size) < rain.BOX_LEN + 20 and sum(size) < 1.02 * covered + 2.5 * len(B), f"{len(B)} boxes, {sum(size):.0f} m for {covered:.0f} m of covered road")
    ini = rain.occluders(dry_boxes, bt.L)
    check(ini.count("[TRACK_OCCLUDER_BOX_") == len(B) and ini.count("POINT_") == 4 * len(B) and "nan" not in ini, "sections with 4 points each")
    check(rain.occluders([], bt.L) == "", "a map without tunnels has no boxes")

    print("4. names of the materials in a KN5")
    k = kn5.Kn5()
    k.textures = [kn5.Texture("a.dds", bytes(1000)), kn5.Texture("b.dds", bytes(7))]
    k.materials = [bt.material("svz_one", "a.dds", nm="b.dds"), bt.material("svz_two", "b.dds")]
    f = Path(os.environ["ASSETTOMAPPER_WORKSPACE"]) / "t.kn5"
    kn5.write(k, f)
    check(kn5.material_names(f) == ["svz_one", "svz_two"] == [m.name for m in kn5.read(f).materials], "the same as reading all of it")
    print("OK" if not bad else f"{bad} FAILED")
    return bool(bad)


if __name__ == "__main__":
    ws = Path(tempfile.mkdtemp(prefix="assettomapper_rain_"))
    d = ws / "maps" / MAP
    d.mkdir(parents=True)
    shutil.copy(TOOLS.parent / "maps" / "testbed" / "covered.py", d / "config.py")
    os.environ["ASSETTOMAPPER_WORKSPACE"] = str(ws)
    try:
        tool("synth_map.py"); tool("network.py")
        code = main()
    finally:
        shutil.rmtree(ws, ignore_errors=True)
    sys.exit(code)
