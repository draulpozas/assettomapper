"""Checks the Widths and bumps tab of the app (widths_view.py) on a copy of testbed; never touches a real map.

Usage:  .venv\\Scripts\\python.exe tools\\gui\\selftest_surface.py
  1. info(): every stretch has a level, the default ones by class and width, and the corrections say if they apply;
  2. 'level' on one stretch and on several, on top of others, and back to the default, changing only SURFACE_OVERRIDES;
  3. what the build resolves is what the tab shows;
  4. 'add' of several widths, 'level_del', wrong levels and a SURFACE_OVERRIDES with code are refused.
Needs network.json of testbed (maps\\testbed\\chain.ps1 makes it).
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path[:0] = [str(HERE), str(TOOLS)]
import configio  # noqa: E402
import surface  # noqa: E402
import widthmap  # noqa: E402
import widths_view as V  # noqa: E402

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def refused(fn, msg):
    try:
        fn()
        check(False, msg)
    except configio.ConfigError as e:
        check(True, f"{msg}: {e}")


def main():
    src = TOOLS.parent / "maps" / "testbed"
    if not (src / "network.json").exists():
        raise SystemExit("testbed has no network.json: run maps\\testbed\\chain.ps1 first")
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        for f in ("config.py", "network.json"):
            shutil.copy(src / f, d / f)
        cfg = d / "config.py"

        def info():
            text, ns = configio.load(cfg)
            return V.info(d, ns, configio.scan(text))

        def over():
            return configio.load(cfg)[1]["SURFACE_OVERRIDES"]

        edit = lambda **b: V.edit(d, b, configio.save)      # noqa: E731
        configio.save(cfg, {"SURFACE_OVERRIDES": []})
        base = configio.load(cfg)[1]
        r = info()
        k = next(i for i, s in enumerate(r["strokes"]) if s["ref"] == "T-1")
        kk = next(i for i, s in enumerate(r["strokes"]) if s["ref"] == "T-2")
        levels = lambda r, k: [g["lv"] for g in r["strokes"][k]["levels"]]      # noqa: E731
        print("1. info")
        check(levels(r, k) == [2] and levels(r, kk) == [3] and not r["bumps"], "T-1 (6.0 m, secondary) 2 and T-2 (5.8 m, tertiary) 3 by default")
        check(len(r["level_names"]) == 7 and r["bumps_editable"], "seven levels, editable")

        print("2. setting levels")
        p, q = r["strokes"][k]["levels"][0]["pts"], r["strokes"][kk]["levels"][0]["pts"]
        edit(op="level", k=k, frm=p[40], to=p[120], level="5")
        check(levels(info(), k) == [2, 5, 2] and len(over()) == 1, "one stretch")
        edit(op="level", pieces=[dict(k=k, frm=p[100], to=p[160]), dict(k=kk, frm=q[10], to=q[60])], level="0")
        r = info()
        check(levels(r, k) == [2, 5, 0, 2] and levels(r, kk) == [3, 0, 3] and len(over()) == 3, "two roads at once, over part of the other")
        check(all(b["applies"] for b in r["bumps"]), "all apply")
        edit(op="level", k=k, frm=p[60], to=p[80], level="")
        check(levels(info(), k) == [2, 5, 2, 5, 0, 2], "default in the middle of one")

        print("3. the same as the build")
        ns = configio.load(cfg)[1]
        st = V._network(d, ns)
        origin = np.array([ns["WINDOW"]["x0"], ns["WINDOW"]["y0"]])
        # with the corrections of testbed: the G-1 narrows to 5 m, and its default level changes there
        hws = [widthmap.resolve(s["xy"], s["hw"], None, ns["WIDTH_OVERRIDES"], origin)[0] for s in st]
        res, _ = surface.resolve_levels([s["xy"] for s in st], [s["cls"] for s in st], hws, ns["SURFACE_OVERRIDES"], origin)
        runs = [[float(v) for i, v in enumerate(lv) if i == 0 or lv[i - 1] != v] for lv, _ in res]
        r = info()
        check(all(runs[i] == levels(r, i) for i in range(len(st))), "levels along every road")
        g1 = next(i for i, s in enumerate(r["strokes"]) if s["ref"] == "G-1")
        check(levels(r, g1) == [2, 3], "G-1 (6.0 m, secondary) 2, and 3 where it is 5 m wide")

        edit(op="level", pieces=[dict(k=i, frm=g[0], to=g[-1]) for i, g in ((k, p), (kk, q))], level="")
        check(over() == [], "default everywhere leaves no correction")
        now = configio.load(cfg)[1]
        check(all(repr(now[n]) == repr(base[n]) for n in configio.scan(cfg.read_text(encoding="utf-8")) if n in base), "nothing else changed")

        print("4. widths, deleting and refusals")
        edit(op="add", pieces=[dict(k=k, frm=p[10], to=p[50]), dict(k=kk, frm=q[10], to=q[60])], width="8.2")
        r = info()
        check(len(r["corrections"]) == len(base["WIDTH_OVERRIDES"]) + 2 and levels(r, k) == [2, 1, 2] and levels(r, kk) == [3, 2, 3], "two widths at once; the default level follows the width")
        edit(op="level", k=k, frm=p[100], to=p[160], level=6)
        edit(op="level_del", i=0)
        check(over() == [], "level_del")
        refused(lambda: edit(op="level", k=k, frm=p[10], to=p[20], level="9"), "level 9")
        refused(lambda: edit(op="level", k=k, frm=p[10], to=p[20], level="bad"), "level 'bad'")
        refused(lambda: edit(op="level", k=k, frm=p[10], to=p[10], level="3"), "one point")
        text = cfg.read_text(encoding="utf-8").replace("SURFACE_OVERRIDES = []", "SURFACE_OVERRIDES = [x for x in ()]")
        cfg.write_text(text, encoding="utf-8")
        refused(lambda: edit(op="level", k=k, frm=p[10], to=p[20], level="3"), "SURFACE_OVERRIDES with code")
        check(not info()["bumps_editable"], "shown as read-only")
    print("FAILED" if bad else "all ok")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
