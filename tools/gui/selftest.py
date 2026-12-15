"""Checks that the GUI's config writer does not break configs (works on copies, never on the originals).

Usage:  .venv\\Scripts\\python.exe tools\\gui\\selftest.py [<maps folder> ...]
Without arguments it uses the maps of the workspace. For each config.py it checks, on a copy in a temporary folder:
  1. the form payload builds (every option can be encoded);
  2. saving with no changes leaves the file byte for byte identical;
  3. rewriting every editable option with its own value (all in one save) changes nothing that is read back;
  4. one real change per option kind: only that value differs afterwards, comments and code are intact.
And once, on a made-up config: changing one entry of a dict or list rewrites that entry's lines only.
And once, on a saved log: the errors and warnings the app places on the map (progress.issues).
"""
from __future__ import annotations

import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import configio  # noqa: E402
import progress  # noqa: E402
import schema  # noqa: E402


def check(cfg: Path) -> list[str]:
    msgs = []
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "config.py"
        f.write_bytes(cfg.read_bytes())
        src, ns = configio.load(f)
        stmts = configio.scan(src)
        # 1-2: no changes
        assert configio.save(f, {}) == [] and f.read_bytes() == cfg.read_bytes(), "no-op save changed the file"
        # 3: every editable option through encode -> decode with its own value
        same, n_edit = {}, 0
        for name, st in stmts.items():
            if not st.plain or name not in ns or not name.isupper():
                continue
            o = schema.option(name)
            enc, editable, _ = schema.encode(o, ns[name])
            if not editable or o.get("locked"):
                continue
            n_edit += 1
            new = schema.decode(o, enc, ns[name])
            if repr(new) != repr(ns[name]) and new != ns[name]:
                msgs.append(f"{name}: encode/decode changes the value: {ns[name]!r} -> {new!r}")
            same[name] = new
        configio.save(f, same)
        _, ns2 = configio.load(f)
        for k, v in ns.items():
            if not callable(v) and not k.startswith("__") and repr(ns2.get(k)) != repr(v) and ns2.get(k) != v:
                msgs.append(f"{k}: differs after rewriting with its own value")
        # 4: one change per option kind, then restore
        f.write_bytes(cfg.read_bytes())
        probes = {}
        for name in ("TRACK_NAME", "UI_LANG", "TRANSITION_AUTO", "TURN_PAD", "TAGS", "VINEYARDS", "WATER", "TREE_SPECIES", "LOOP_DESC"):
            if name in ns and stmts.get(name) and stmts[name].plain:
                o = schema.option(name)
                v = ns[name]
                new = (v + " X" if o["kind"] == "str" else "es" if name == "UI_LANG" and v == "en" else "en" if name == "UI_LANG"
                       else (not v) if o["kind"] == "bool" else v + 1 if o["kind"] in ("num", "int") else list(v) + ["x"] if o["kind"] == "strlist"
                       else "auto" if name == "VINEYARDS" else None)
                if new is None and name == "WATER":
                    new = dict(v, min_lake=1234.0) if isinstance(v, dict) else None
                if new is None and name == "TREE_SPECIES":
                    new = dict(v, probe=("pino_x", (1, 1, 1), 1.0, 5.0))
                if new is not None:
                    probes[name] = new
        for name, new in probes.items():
            f.write_bytes(cfg.read_bytes())
            configio.save(f, {name: new})
            out = f.read_text(encoding="utf-8-sig")
            if out == src:
                msgs.append(f"{name}: change not written")
            a, b = src.splitlines(), out.splitlines()
            diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
            if len(a) == len(b) and len(diff) > 1:
                msgs.append(f"{name}: {len(diff)} lines changed in a one-option change")
            if [l for l in a if l.lstrip().startswith("#")] != [l for l in out.splitlines() if l.lstrip().startswith("#")] and len(a) == len(b):
                msgs.append(f"{name}: comment lines changed")
        print(f"  {cfg.parent.name}: {len(stmts)} assignments, {n_edit} editable rewritten, {len(probes)} probe changes")
    return msgs


ENTRIES = '''LAYOUTS = {
    "a": dict(name="A", utm=(1, 2), road="R", toward=(3, 4), desc="d"),
    'b': dict(name="B", utm=(5, 6), road='R', toward=(7, 8),
              desc="e"),
}
LINKS = {"x": [(1, 2), (3, 4)],
         "y": [(5, 6), (7, 8)]}
W = [
    dict(road="a", width=5.0),
]
'''


def check_entries() -> list[str]:
    ns = configio.run_source(ENTRIES)
    lay, links, w = ns["LAYOUTS"], ns["LINKS"], ns["W"]
    cases = [("LAYOUTS", dict(lay, a=dict(lay["a"], toward=(9, 9))), 1, 1),       # name, new value, lines out, lines in
             ("LAYOUTS", dict(lay, c=dict(name="C", utm=(1, 1), road="R", toward=(2, 2))), 0, 1),
             ("LAYOUTS", {"a": lay["a"]}, 2, 0),
             ("LINKS", dict(links, z=[(9, 9), (8, 8)]), 1, 2),
             ("W", w + [dict(road="b", width=None)], 0, 1)]
    msgs = []
    for name, new, gone, added in cases:
        out = configio.apply(ENTRIES, {name: new})
        configio.verify(ENTRIES, out, {name: new})
        a, b = ENTRIES.splitlines(), out.splitlines()
        lost, got = sum((Counter(a) - Counter(b)).values()), sum((Counter(b) - Counter(a)).values())
        if lost > gone or got > added:
            msgs.append(f"entries of {name}: {lost} lines removed and {got} written, expected {gone} and {added}")
    return msgs


# lines of real logs (a failed build, a tunnel), plus an AI line without asphalt and a failed Network
LOG = """=== madrid_ciudad from osm, 2026-12-13 12:01
=== build  12:39:41
[12:39:48]   overlap at grade without a structure in OSM: ruta / main_link (UTM 441230 4473596): no overpass
[12:39:48]   overlap at grade without a structure in OSM: ruta / main_link (UTM 441577 4479550): no overpass
[12:39:48]   long join: ruta into main_link, height difference 0.73 m -> 27 m
[12:39:48]   long join: ruta into ramp, height difference 0.60 m -> 20 m
  tunnel   M-30                                 612 m  clearance  5.0 m  concrete  UTM 441580 4479545
[12:40:49]    ruta    junction 105: +0.004 m | -0.051 m | 0.010 m  <-- check
[12:40:49]    1ROAD_ruta_1_2: min clearance 0.04 m, 0 points (UTM 441570 4479540)
[12:40:49]    1ROAD_ruta_1_3: min clearance -0.10 m, 3 points (UTM 441800 4479900)
[12:40:49]    kink 0.72 m on ruta at 3353 m (UTM 441577 4479542)  <-- ERROR
[12:40:49]    kink 0.11 m on ruta at 120 m (UTM 441216 4473446)
[12:41:00]    AI point 812 without asphalt: local (100, 200), UTM (438100, 4468200)
[12:41:00]    AI point 813 without asphalt: local (104, 200), UTM (438104, 4468200)
[12:41:00]    AI point 814 without asphalt: local (108, 200), UTM (438108, 4468200)
kink of 0.72 m in the carriageway (> 0.25 m): step or bump
FAILED in build (exit code 1, 1.1 min). To go on from here: -From build"""

NETWORK_LOG = """ROUTE: no path between (441000, 4470000) and (441900, 4471000)
[exit code 1]"""

NO_POSITION = """=== build  12:39:41
invalid vertices: the KN5 is not written
FAILED in build (exit code 1, 0.4 min). To go on from here: -From build
Log: x"""

# messages the rules of progress.py read -> the script that prints them
# the report of build_track.py --profiles: a step that joins another road, which no warning names
STEPS_LOG = """[12:00:01]    kink 1.46 m on CT-L at 20 m (UTM 384445 4066438)  <-- ERROR  joins CT-1
[12:00:01]    kink 0.20 m on CT-L at 131 m (UTM 384520 4066373)  joins CT-4
[12:00:01] kink of 1.46 m in the carriageway (> 0.25 m): step or bump
[exit code 3]"""

PRINTED = {"<-- ERROR": "build_track.py", "without asphalt: local": "build_track.py", "kink {v:.2f} m on {ref} at": "build_track.py",
           "overlap at grade without a structure in OSM: {a.ref} / {b.ref} (UTM": "build_track.py",
           "long join: {st.ref} into {main.ref}, height difference": "build_track.py", ": min clearance {g:.2f} m, {b} points (UTM": "build_track.py",
           "no path between (": "network.py", "does not pass near (": "network.py", "stay one road at UTM": "network.py",
           "  joins {join}": "build_track.py", "route: detour of": "network.py", " m at UTM {utm(q)}: {why}": "network.py"}


def check_issues() -> list[str]:
    msgs = []

    def want(ok, what):
        if not ok:
            msgs.append("issues: " + what)

    items = progress.issues(LOG.splitlines(), {"ruta", "main_link", "ramp"})
    marks, nopos = progress.marks(items)
    errors = sorted((m for m in marks if m["level"] == "error"), key=lambda m: m["y"])
    want(len(errors) == 2 and not nopos, f"{len(errors)} error markers and {len(nopos)} errors without position, expected 2 and 0")
    if len(errors) == 2:
        ai, kink = errors
        want(len(ai["lines"]) == 3 and (ai["x"], ai["y"]) == (438100, 4468200), "the three AI points are not one marker")
        want((kink["x"], kink["y"]) == (441577, 4479542) and kink["lines"][0]["step"] == "build", "the kink is misplaced")
        rel = [w["text"] for w in kink["related"]]
        want(len(rel) == 2 and "4479550" in rel[0] and rel[1].startswith("long join: ruta into main_link"),
             f"related lines of the kink: {rel}")
        want(kink["near"] == ["main_link"], f"near the kink: {kink['near']}")
    want(any(i["level"] == "info" and "tunnel" in i["text"] for i in items), "the tunnel is not information")
    want(sum(m["level"] == "warning" for m in marks) == 4, "expected 4 warning markers (2 overlaps, 1 clearance, 1 small kink)")

    marks, nopos = progress.marks(progress.issues(NETWORK_LOG.splitlines(), step="network"))
    want([(m["level"], m["x"]) for m in marks] == [("error", 441000), ("error", 441900)] and not nopos,
         "«no path between» does not mark both ends")
    marks, nopos = progress.marks(progress.issues(NO_POSITION.splitlines()))
    want(not marks and [(i["text"], i["step"]) for i in nopos] == [("invalid vertices: the KN5 is not written", "build")],
         "a failed step without a position is not reported")
    items = progress.issues(STEPS_LOG.splitlines(), {"CT-L", "CT-1", "CT-4"}, "profiles")
    marks, nopos = progress.marks(items)
    err = [m for m in marks if m["level"] == "error"]
    want(len(err) == 1 and not nopos, "a step of the check of slopes and junctions is not one error with a position")
    if err:
        first = err[0]["lines"][0]
        want((first["v"], first["roads"], first["joins"]) == ("1.46", ["CT-L"], "CT-1") and err[0]["near"] == ["CT-1"],
             f"the step: {first['v']} m on {first['roads']} joins {first['joins']}, near {err[0]['near']}")
    want(not progress.issues(["=== build  12:00:00", "[12:00:01] roads ready", "--- build OK (2.0 min)"]), "a good build has issues")
    for text, script in PRINTED.items():
        want(text in (HERE.parent / script).read_text(encoding="utf-8"),
             f"{script} no longer prints «{text}»: update RULES in gui/progress.py")

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        for i, (name, body) in enumerate((("1", LOG), ("2", "=== x\n--- layouts OK (1.0 min)"), ("3", "=== x\n=== build  10:00:00"))):
            f = d / f"rebuild_{name}.log"
            f.write_text(body, encoding="utf-8")
            os.utime(f, (1000 + i, 1000 + i))
        want(progress.verdict_log(d) == d / "rebuild_1.log", "a run without the step build replaces the errors of the build")
        (d / "rebuild_4.log").write_text("=== x\n--- build OK (9.0 min)", encoding="utf-8")
        want(progress.verdict_log(d) == d / "rebuild_4.log", "a good build does not replace the errors")
    return msgs


def check_barriers() -> list[str]:
    """The «Fences and walls» tab: the entries it writes, on an invented map with one straight road."""
    import json
    import barriers_view
    from pyproj import Transformer
    msgs = []

    def want(ok, what):
        if not ok:
            msgs.append("fences: " + what)

    def refused(body, what):
        try:
            barriers_view.edit(d, body, configio.save)
        except configio.ConfigError:
            return
        want(False, what)

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        cfg = d / "config.py"
        cfg.write_text('CRS = "EPSG:25830"\nWINDOW = dict(x0=500000, y0=4400000, w=1000, h=1000)\n', encoding="utf-8")
        (d / "network.json").write_text(json.dumps(dict(window=dict(x0=500000, y0=4400000, w=1000, h=1000),
            sections=dict(secondary=dict(hw=3.5)),
            strokes=[dict(ref="T-1", cls="secondary", pts=[[x, 500] for x in range(100, 901, 10)])])), encoding="utf-8")
        inv = Transformer.from_crs("EPSG:25830", "EPSG:4326", always_xy=True)
        ll = lambda x, y: list(reversed(inv.transform(500000 + x, 4400000 + y)))          # noqa: E731

        add = dict(op="add", style="stone_low", frm=ll(400, 500), to=ll(200, 501), side=ll(300, 492.5))
        r = barriers_view.edit(d, add, configio.save)
        e = configio.load(cfg)[1]["FENCES"][0]
        want((e["road"], e["frm"], e["to"]) == ("T-1", (500200.0, 4400500.0), (500400.0, 4400500.0)),
             f"ends not on the road, in its direction: {e['road']} {e['frm']} {e['to']}")
        want((e["sides"], e["offset"], r["offset"]) == ((-1,), (4.0, 4.0), 4.0), f"side and offset: {e['sides']} {e['offset']}")
        want((e["nearest"], e["gaps"], e["brush"]) == (True, False, False), "not a clean segment of the new drawing")
        barriers_view.edit(d, dict(add, side=ll(300, 560)), configio.save)
        e = configio.load(cfg)[1]["FENCES"][1]
        want((e["sides"], e["offset"]) == ((1,), (10.0, 10.0)), f"a far click on the other side: {e['sides']} {e['offset']}")
        barriers_view.edit(d, dict(op="del", i=0), configio.save)
        want([f["sides"] for f in configio.load(cfg)[1]["FENCES"]] == [(1,)], "delete took another entry")

        refused(dict(add, to=ll(300, 900)), "accepted an end off the road")
        refused(dict(add, to=add["frm"]), "accepted two ends in the same place")
        refused(dict(add, style="wall"), "accepted an unknown style")

        barriers_view.edit(d, dict(op="remove", at=ll(123, 456)), configio.save)
        want(configio.load(cfg)[1]["BARRIERS_REMOVE"] == [dict(at=(500123.0, 4400456.0))], "remove did not write the point")
        barriers_view.edit(d, dict(op="restore", i=0), configio.save)
        want(configio.load(cfg)[1]["BARRIERS_REMOVE"] == [], "restore left the entry")
        refused(dict(op="restore", i=0), "restored an entry that is not there")

        cfg.write_text(cfg.read_text(encoding="utf-8").replace("BARRIERS_REMOVE = []", "BARRIERS_REMOVE = [e for e in []]"), encoding="utf-8")
        refused(dict(op="remove", at=ll(1, 2)), "rewrote a BARRIERS_REMOVE computed by code")
    return msgs


def main():
    from workspace import MAPS
    bases = [Path(a) for a in sys.argv[1:]] or [MAPS]
    bad = 0
    for m in check_entries() + check_issues() + check_barriers():
        print("   FAIL", m)
        bad += 1
    for base in bases:
        for cfg in sorted(base.glob("*/config.py")):
            if cfg.parent.name.startswith("_"):
                continue
            for m in check(cfg):
                print("   FAIL", m)
                bad += 1
    print("OK" if not bad else f"{bad} problem(s)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
