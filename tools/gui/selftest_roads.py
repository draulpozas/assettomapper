"""Checks the phase-2 GUI code (road selection, links, start direction, real shape) on copies; never touches a real map.

Usage:  .venv\\Scripts\\python.exe tools\\gui\\selftest_roads.py [<maps folder with testbed>] [<maps folder with a map that has osm.json and network.json>]
Defaults: maps/testbed of this repo (or of the workspace) and the first map of the workspace that has both files.
  1. candidates() finds the INCLUDE roads of the config and flags them as included;
  2. edit_roads / edit_links change exactly one assignment (one line) and refuse a config where the option is code;
  3. flip_layout reverses a start;
  4. shape.block_px agrees with tools/corridor.block_px for every block of a corridor map (run in another process).
"""
from __future__ import annotations

import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path[:0] = [str(HERE), str(TOOLS)]
bad = 0


def fail(msg):
    global bad
    bad += 1
    print("   FAIL", msg)


def lines_changed(a: str, b: str) -> int:
    ops = difflib.SequenceMatcher(None, a.splitlines(), b.splitlines(), autojunk=False).get_opcodes()
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in ops if tag != "equal")


def find_maps():
    ws = os.environ.get("ASSETTOMAPPER_WORKSPACE")      # not imported from workspace.py: it must not be fixed before the temp one
    roots = [Path(a) for a in sys.argv[1:]] or [TOOLS.parent / "maps"] + ([Path(ws) / "maps"] if ws else [])
    tb = next((r / "testbed" for r in roots if (r / "testbed" / "network.json").exists()), None)
    big = None
    for r in roots[1:] + roots[:1]:
        for d in sorted(r.glob("*/")):
            if (d / "network.json").exists() and (d / "data/osm/osm.json").exists() and d.name != "testbed" and not d.name.startswith("_"):
                big = big or d
    return tb, big


def stage(td: Path, src: Path, mid: str) -> None:
    d = td / "maps" / mid
    (d / "data/osm").mkdir(parents=True)
    shutil.copy(src / "config.py", d / "config.py")
    shutil.copy(src / "network.json", d / "network.json")
    if (src / "data/osm/osm.json").exists():
        shutil.copy(src / "data/osm/osm.json", d / "data/osm/osm.json")


def synth_osm(td: Path) -> None:
    """The osm.json of the copy of testbed, from its config: the one in data/ is not in git and may be of an older testbed."""
    code = "import sys; sys.path.insert(0, sys.argv.pop()); import synth_map as s; s.make_osm(*s.buildings())"
    subprocess.run([sys.executable, "-c", code, str(TOOLS)], check=True, cwd=TOOLS.parent,
                   env=dict(os.environ, ASSETTOMAPPER_MAP="tb", ASSETTOMAPPER_WORKSPACE=str(td), PYTHONIOENCODING="utf-8"))


def main():
    tb, big = find_maps()
    if not tb:
        sys.exit("no testbed with network.json found (pass the maps folder)")
    with tempfile.TemporaryDirectory() as td_:
        td = Path(td_)
        os.environ["ASSETTOMAPPER_WORKSPACE"] = str(td)
        stage(td, tb, "tb")
        synth_osm(td)
        if big:
            stage(td, big, "big")
        import configio
        import server as S
        cfg = td / "maps/tb/config.py"

        # 1 candidates
        c = S.map_candidates("tb")
        inc = [r["ref"] for r in c["refs"] if r["included"]]
        ns = configio.load(cfg)[1]
        if set(inc) != set(ns["INCLUDE"]):
            fail(f"candidates: included {inc} != INCLUDE {sorted(ns['INCLUDE'])}")
        print(f"  candidates: {len(c['refs'])} numbered, {len(c['plain'])} unnumbered, included {inc}")

        # 2 edits
        def one(body, fn=S.edit_roads_cfg, expect_lines=1):
            before = cfg.read_text(encoding="utf-8")
            fn(cfg, body)
            n = lines_changed(before, cfg.read_text(encoding="utf-8"))
            if n != expect_lines:
                fail(f"{body}: {n} lines changed (expected {expect_lines})")
        ref = sorted(ns["INCLUDE"])[0]
        one(dict(op="remove_ref", ref=ref))
        if ref in configio.load(cfg)[1]["INCLUDE"]:
            fail("remove_ref did not remove")
        one(dict(op="include_ref", ref=ref, name=ref + "x"))
        if configio.load(cfg)[1]["INCLUDE"].get(ref) != ref + "x":
            fail("include_ref did not write the name")
        one(dict(op="include_ways", name="probe", ids=[111, 222]), expect_lines=1)
        if configio.load(cfg)[1]["WAY_INCLUDE"].get("probe") != [111, 222]:
            fail("include_ways")
        one(dict(op="remove_ways", ids=[111, 222]))
        one(dict(op="exclude_way", id=5))
        if 5 not in configio.load(cfg)[1]["WAY_EXCLUDE"]:
            fail("exclude_way")
        one(dict(op="unexclude_way", id=5))
        # several segments at once (delete / restore in area): the ones already there stay, nothing else changes
        configio.save(cfg, {"WAY_EXCLUDE": {7}})
        base = configio.load(cfg)[1]
        rest = lambda n: {k: v for k, v in n.items() if k.isupper() and k != "WAY_EXCLUDE"}       # noqa: E731
        one(dict(op="exclude_ways", ids=[5, 6, 7]))
        if configio.load(cfg)[1]["WAY_EXCLUDE"] != {5, 6, 7}:
            fail(f"exclude_ways: {configio.load(cfg)[1]['WAY_EXCLUDE']}")
        one(dict(op="unexclude_ways", ids=[5, 6]))
        if configio.load(cfg)[1]["WAY_EXCLUDE"] != {7}:
            fail(f"unexclude_ways: {configio.load(cfg)[1]['WAY_EXCLUDE']}")
        one(dict(op="unexclude_ways", ids=[7]))
        got = configio.load(cfg)[1]["WAY_EXCLUDE"]
        if got != set() or not isinstance(got, set):
            fail(f"unexclude_ways down to empty: {got!r} (the set must stay a set)")
        one(dict(op="exclude_ways", ids=[5]))
        if not isinstance(configio.load(cfg)[1]["WAY_EXCLUDE"], set):
            fail("exclude_ways from set(): no longer a set")
        one(dict(op="unexclude_ways", ids=[5]))
        configio.save(cfg, {"WAY_EXCLUDE": (7,)})
        one(dict(op="exclude_ways", ids=[5, 6]))
        if configio.load(cfg)[1]["WAY_EXCLUDE"] != (5, 6, 7):
            fail("exclude_ways: a tuple must stay a tuple")
        if rest(configio.load(cfg)[1]) != rest(base):
            fail("exclude_ways / unexclude_ways changed another option")
        for body in (dict(op="exclude_ways", ids=[]), dict(op="unexclude_ways", ids=[])):
            try:
                S.edit_roads_cfg(cfg, body)
                fail(f"{body}: an empty list was accepted")
            except configio.ConfigError:
                pass
        configio.save(cfg, {"WAY_EXCLUDE": set()})
        data = json.loads((tb / "network.json").read_text(encoding="utf-8"))
        links = S.links_info(*[configio.load(cfg)[1], configio.scan(cfg.read_text(encoding="utf-8"))])
        from pyproj import Transformer
        inv = Transformer.from_crs(configio.load(cfg)[1]["CRS"], "EPSG:4326", always_xy=True)
        w = data["window"]
        pts = [list(reversed(inv.transform(p[0] + w["x0"], p[1] + w["y0"]))) for p in data["strokes"][0]["pts"][:2]]
        one(dict(op="set", name="probe", points=pts, pad=True), fn=S.edit_links_cfg, expect_lines=3)   # a dict value is written on several lines
        got = configio.load(cfg)[1]["LINKS"]["probe"]
        if not (isinstance(got, dict) and got["pad"] and len(got["points"]) == 2):
            fail(f"links set: {got}")
        one(dict(op="del", name="probe"), fn=S.edit_links_cfg)
        del links
        if big:
            try:
                S.edit_roads_cfg(td / "maps/big/config.py", dict(op="include_ref", ref="ZZ-1"))
                nsb, stb = configio.load(td / "maps/big/config.py")[1], None
                if "INCLUDE" in configio.scan(td.joinpath("maps/big/config.py").read_text(encoding="utf-8")) and not \
                        configio.scan(td.joinpath("maps/big/config.py").read_text(encoding="utf-8"))["INCLUDE"].plain:
                    fail("code INCLUDE was written")
            except configio.ConfigError as e:
                print("  code INCLUDE refused:", str(e)[:60])
        print("  edits: one line each")

        # 3 flip
        lay = dict(name="Probe", utm=None)
        st = data["strokes"][0]
        a = [st["pts"][len(st["pts"]) // 2][0] + w["x0"], st["pts"][len(st["pts"]) // 2][1] + w["y0"]]
        lay_new, _ = S._snap_layout(tb if False else td / "maps/tb", configio.load(cfg)[1], a, None, "Probe", "d")
        configio.save(cfg, {"LAYOUTS": {"p": lay_new}, "DEFAULT_LAYOUT": "p"})
        before = configio.load(cfg)[1]["LAYOUTS"]["p"]["toward"]
        S.flip_layout("tb", "p")
        after = configio.load(cfg)[1]["LAYOUTS"]["p"]["toward"]
        if tuple(before) == tuple(after):
            fail("flip_layout: toward unchanged")
        S.flip_layout("tb", "p")
        if tuple(configio.load(cfg)[1]["LAYOUTS"]["p"]["toward"]) != tuple(before):
            fail("flip_layout twice does not come back")
        print("  flip: toward", before, "->", after)

        # 4 shape == corridor.block_px
        for mid in ["tb"] + (["big"] if big else []):
            dd = dict(detail=500.0, mid=1500.0, far_px=256, wall=None)
            if mid == "big":
                dd = dict(detail=300.0, mid=2200.0, far_px=128, wall=None)
            configio.save(td / "maps" / mid / "config.py", {"CORRIDOR": dd})
            nsx = configio.load(td / "maps" / mid / "config.py")[1]
            code = ("import sys, json; sys.path.insert(0, %r); import corridor, mapcfg as M\n"
                    "W, H = M.WIN['w'], M.WIN['h']; nbx, nby = int(-(-W // 1000)), int(-(-H // 1000))\n"
                    "print(json.dumps([[bx, by, corridor.block_px(bx, by, 0 <= bx < nbx and 0 <= by < nby)] "
                    "for by in range(-1, nby + 1) for bx in range(-1, nbx + 1)]))") % str(TOOLS)
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=TOOLS.parent,
                               env=dict(os.environ, ASSETTOMAPPER_MAP=mid, ASSETTOMAPPER_WORKSPACE=str(td), PYTHONIOENCODING="utf-8"))
            if r.returncode:
                fail(f"corridor.block_px could not run: {r.stderr[-300:]}")
                continue
            ref_px = {(b, y): p for b, y, p in json.loads(r.stdout.strip().splitlines()[-1])}
            import numpy as np
            import shape
            nd = json.loads((td / "maps" / mid / "network.json").read_text(encoding="utf-8"))
            nw = nd["window"]
            xy = np.vstack([np.asarray(s["pts"]) + [nw["x0"] - nsx["WINDOW"]["x0"], nw["y0"] - nsx["WINDOW"]["y0"]] for s in nd["strokes"]])
            mine = {(bx, by): px for bx, by, px, _ in shape.blocks(xy, nsx["WINDOW"]["w"], nsx["WINDOW"]["h"], shape.corridor_cfg(dd))}
            diff = [k for k in ref_px if ref_px[k] != mine.get(k)]
            if diff or set(ref_px) != set(mine):
                fail(f"{mid}: shape.py and corridor.block_px differ on {len(diff)} of {len(ref_px)} blocks, e.g. {diff[:3]}")
            else:
                print(f"  shape: {mid}: {len(ref_px)} blocks identical to corridor.block_px")
            # with HORIZON the corridor is cut: the same blocks in both, and only those
            for cut in (None, 900.0, False):
                configio.save(td / "maps" / mid / "config.py", {"CORRIDOR": dict(dd, cut=cut), "HORIZON": dict(km=15, res=50.0, px=128)})
                nsc = configio.load(td / "maps" / mid / "config.py")[1]
                r = subprocess.run([sys.executable, "-c", code.replace("for bx in range(-1, nbx + 1)]", "for bx in range(-1, nbx + 1) if corridor.kept(bx, by)]")],
                                   capture_output=True, text=True, cwd=TOOLS.parent,
                                   env=dict(os.environ, ASSETTOMAPPER_MAP=mid, ASSETTOMAPPER_WORKSPACE=str(td), PYTHONIOENCODING="utf-8"))
                kept = {(b, y): p for b, y, p in json.loads(r.stdout.strip().splitlines()[-1])} if not r.returncode else r.stderr[-300:]
                mine = {(bx, by): px for bx, by, px, _ in shape.blocks(xy, nsx["WINDOW"]["w"], nsx["WINDOW"]["h"], shape.corridor_cfg(nsc["CORRIDOR"]),
                                                                       shape.config_cut(nsc))}
                if kept != mine:
                    fail(f"{mid}, cut={cut}: shape.py and corridor.py do not keep the same blocks")
                else:
                    print(f"  shape: {mid}, cut={cut}: {len(mine)} of {len(ref_px)} blocks kept in both")
            sh = S.map_shape(mid, {})
            if not sh["runs"] or sh["approx"]:
                fail(f"{mid}: map_shape returned no runs")
    print("OK" if not bad else f"{bad} problem(s)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
