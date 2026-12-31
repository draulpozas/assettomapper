"""Checks how the app knows that only the starts changed after a build, and what relayout.py deletes. On made-up maps in a
temporary workspace (the config is testbed's); never touches a real map, builds nothing and does not need AC.

Usage:  .venv\\Scripts\\python.exe tools\\gui\\selftest_starts.py
  1. fingerprints: a start option changes only the starts' one; anything else, functions too, only the world's one;
     comments and spaces change none, and another Python process gives the same ones;
  2. server.build_outdated() after changing starts, other options and both, after updating the starts, with a newer
     network.json, and in a build without fingerprints (older mapper);
  3. relayout.remove_old_starts(): only the files of the starts that are gone;
  4. server.plan() (rebuild.ps1 -DryRun): where «full» starts and which downloads it runs, and the missing data the
     server sends for the warning before Generate;
  5. progress.state() on made-up logs: a chain that stops at network before its downloads goes on with «full»;
  6. server.plan() of a map that cannot be built (no start, AI line without a loop): only chains that build stop.
"""
from __future__ import annotations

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


def same(what, got, want):
    global bad
    if got != want:
        bad += 1
        print(f"   FAIL {what}: {got!r}, expected {want!r}")


def fingerprints(netinputs, configio, src: str) -> None:
    both = lambda s: (netinputs.world_fingerprint(ns := configio.run_source(s)), netinputs.starts_fingerprint(ns))     # noqa: E731
    w, s = both(src)
    values = dict(LAYOUTS="{}", DEFAULT_LAYOUT="'loma'", LOOP="[('T-1', (0, 0), (1, 1))]", AI_LINE="False", TV_CAMERAS="False", TRAFFIC="False",
                  LOOP_DESC="'x'", EXTRA_DESC="'x'")
    same("start options tested", sorted(values), sorted(netinputs.START_OPTIONS))
    for k, v in values.items():
        w2, s2 = both(f"{src}\n{k} = {v}\n")
        same(f"{k} changed (world same, starts same)", (w2 == w, s2 == s), (True, False))
    for line in ("TURN_PAD = 7.0", "TRACK_NAME = 'x'", "MARKINGS = {}", "WATER = None", "HORIZON = None", "WAY_EXCLUDE = {5}",
                 "tree_weights = lambda *a: 1", "TAGS = ['test', 'freeroam']"):
        w2, s2 = both(f"{src}\n{line}\n")
        same(f"{line} (world same, starts same)", (w2 == w, s2 == s), (False, True))
    fn = "\ndef tree_weights(z):\n    return z * {}\n"
    same("the body of a function counts", both(src + fn.format(2))[0] == both(src + fn.format(3))[0], False)
    same("comments and spaces do not count", both("# a comment\n" + src.replace("TURN_PAD = 6.0", "TURN_PAD   =  6   # m")), (w, s))
    code = ("import sys; sys.path[:0] = sys.argv[1:3]; import configio, netinputs; "
            "ns = configio.run_source(sys.stdin.read()); print(netinputs.world_fingerprint(ns), netinputs.starts_fingerprint(ns))")
    many = src + "\nWAY_EXCLUDE = {'a', 'b', 'c', 'd', 5}\ndef f(x):\n    return x in {'a', 'b', 'c'}\n"
    out = {subprocess.run([sys.executable, "-c", code, str(HERE), str(TOOLS)], input=many, capture_output=True, text=True, check=True,
                          encoding="utf-8", env=dict(os.environ, PYTHONHASHSEED=str(i), PYTHONIOENCODING="utf-8")).stdout for i in (1, 2, 3)}
    same("the same in another process", out, {"{} {}\n".format(*both(many))})


def make_map(ws: Path, mid: str, src: str, prints: bool) -> Path:
    """A map that looks built: files in order config, network, widths, world KN5, starts' KN5."""
    import configio
    import netinputs
    d = ws / "maps" / mid
    t = d / "build/track/testbed"
    t.mkdir(parents=True)
    (d / "config.py").write_text(src, encoding="utf-8")
    for n in ("network.json", "widths.json"):
        (d / n).write_text("{}", encoding="utf-8")
    for n in ("testbed_0.kn5", "testbed_1.kn5", "svz_spawn_pueblo.kn5", "svz_spawn_loma.kn5"):
        (t / n).write_bytes(b"x")
    for i, f in enumerate([d / "config.py", d / "network.json", d / "widths.json", *sorted(t.glob("testbed*")), *t.glob("svz*")]):
        os.utime(f, (1e9 + i, 1e9 + i))
    if prints:
        ns = configio.load(d / "config.py")[1]
        netinputs.write_built(d, world=netinputs.world_fingerprint(ns), starts=netinputs.starts_fingerprint(ns))
    return d


def update_starts(d: Path) -> None:
    """What relayout.py leaves: new svz_spawn_*.kn5 and the starts' fingerprint."""
    import configio
    import netinputs
    ns = configio.load(d / "config.py")[1]
    netinputs.adopt_built(d, ns)
    for f in d.glob("build/track/*/svz_spawn_*.kn5"):
        os.utime(f)
    netinputs.write_built(d, starts=netinputs.starts_fingerprint(ns))


def outdated(ws: Path, src: str) -> None:
    import netinputs
    import server
    state = lambda d: tuple(server.build_outdated(d).values())                       # noqa: E731
    ok, starts, world = ([], False), (["config.py"], True), (["config.py"], False)

    for mid, prints in (("new", True), ("older", False)):             # older: no fingerprints; saving from the app adds them
        d = make_map(ws, mid, src, prints)
        cfg = d / "config.py"
        same(f"{mid}: just built", state(d), ok)
        server.save_cfg(cfg, {"DEFAULT_LAYOUT": "loma"})
        same(f"{mid}: default start changed", state(d), starts)
        server.save_cfg(cfg, {"DEFAULT_LAYOUT": "pueblo"})
        same(f"{mid}: and changed back", state(d), ok)
        server.delete_layout(mid, "loma")
        same(f"{mid}: start deleted", state(d), starts)
        update_starts(d)
        same(f"{mid}: starts updated", state(d), ok)
        server.save_cfg(cfg, {"TURN_PAD": 7.0})
        same(f"{mid}: another option changed", state(d), world)
        server.save_cfg(cfg, {"TRAFFIC": False})
        same(f"{mid}: both changed", state(d), world)
        update_starts(d)
        same(f"{mid}: both changed, starts updated", state(d), world)
        server.save_cfg(cfg, {"TURN_PAD": 6.0})
        same(f"{mid}: the other option back", state(d), ok)
        os.utime(d / "network.json")
        update_starts(d)
        same(f"{mid}: new network, starts updated after it", state(d), (["network.json"], False))
        server.save_cfg(cfg, {"LOOP_DESC": "x"})
        same(f"{mid}: new network and starts", state(d), (["network.json", "config.py"], False))

    # older build changed by hand (no save of the app before): nobody knows what changed, so it is a build
    d = make_map(ws, "by_hand", src + "\nTRAFFIC = False\n", False)
    os.utime(d / "config.py")
    same("by hand: changed", state(d), world)
    update_starts(d)
    same("by hand: starts updated", state(d), world)
    server.save_cfg(d / "config.py", {"LOOP_DESC": "x"})
    same("by hand: saved later", (state(d), netinputs.read_built(d).get("world")), (world, None))
    (d / "build" / netinputs.BUILT).write_text("{ broken", encoding="utf-8")
    same("broken inputs.json counts as none", netinputs.read_built(d), {})

    d = make_map(ws, "stopped", src, True)                            # the build stopped in the AI line, after the world
    (d / "build" / netinputs.BUILT).unlink()
    netinputs.write_built(d, world=netinputs.world_fingerprint(server.configio.load(d / "config.py")[1]))
    same("stopped after the world", state(d), starts)

    d = make_map(ws, "unbuilt", src, False)
    shutil.rmtree(d / "build")
    os.utime(d / "config.py")
    same("not built", state(d), ok)
    server.save_cfg(d / "config.py", {"LOOP_DESC": "x"})
    same("not built: nothing is made in build/", (d / "build").exists(), False)


def deleting(ws: Path) -> None:
    os.environ["ASSETTOMAPPER_MAP"] = "new"                           # mapcfg wants a map; nothing of it is used here
    import relayout
    t = ws / "track"

    def put(*names):
        for n in names:
            (t / n).parent.mkdir(parents=True, exist_ok=True)
            (t / n).write_bytes(b"x")

    def files():
        return sorted(p.relative_to(t).as_posix() for p in t.rglob("*") if p.is_file())
    start = lambda s: [f"svz_spawn_{s}.kn5", f"models_{s}.ini", f"{s}/data/map.ini", f"{s}/ai/fast_lane.ai", f"ui/{s}/ui_track.json"]      # noqa: E731
    keep = ["testbed_0.kn5", "models.ini", "data/map.ini", "ai/fast_lane.ai", "map.png", "ui/ui_track.json", "extension/ext_config.ini",
            "svz_spawn_pueblo.kn5", "other_folder/file.txt", "models_other.ini", "ui/other_folder/x.txt", *start("Loma")]
    put(*keep, *start("old"), *start("with space"))
    put("pueblo/data/map.ini", "ui/pueblo/ui_track.json", "models_pueblo.ini")          # pueblo was not the default one
    same("starts deleted", relayout.remove_old_starts(t, ["pueblo", "loma"], "pueblo"), ["old", "with space"])
    same("files left", files(), sorted(keep))
    same("empty folders of deleted starts", [(t / n).exists() for n in ("old", "ui/old", "with space")], [False] * 3)
    # names that are not a folder of a start: only their KN5 and models file go
    put("svz_spawn_.kn5", "svz_spawn_...kn5", "svz_spawn_data.kn5", "svz_spawn_UI.kn5", "models_UI.ini", "svz_spawn_extension.kn5")
    relayout.remove_old_starts(t, ["pueblo", "loma"], "pueblo")
    same("files left after odd names", files(), sorted(keep))
    relayout.remove_old_starts(t, ["pueblo", "loma", "ai"], "ai")
    same("default start called like a track folder", (t / "ai/fast_lane.ai").exists(), True)


def chains(ws: Path, src: str) -> None:
    import configio
    import server
    window = configio.run_source(src)["WINDOW"]
    extras = '\nHORIZON = {}\nBUILDINGS_SOURCE = "catastro"\n'

    def case(mid, config, source, win=window, files=("data/dem/mdt05.npy",), **body):
        d = ws / "maps" / mid
        (d / "data/dem").mkdir(parents=True, exist_ok=True)
        (d / "config.py").write_text(config, encoding="utf-8")
        for f in files:
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_bytes(b"x")
        if source:
            (d / "data/dem/mdt05_meta.json").write_text(json.dumps(dict(window=win, source=source)), encoding="utf-8")
        r = server.plan(mid, body)
        return " ".join(r["steps"]), [m["step"] for m in r["missing"]]

    real = "IGN MDT05"
    rest = "widths profiles terrain extras trees build refmap"  # vines left out: only if testbed uses them
    same("full", case("full", src, real, full=True)[0].replace(" vines", ""),
         f"osm network ortho {rest}")
    steps = case("nodem", src, real, files=(), full=True)[0]
    same("full without DEM", steps.split()[:3], ["osm", "dem", "network"])
    same("full, DEM of another window", case("window", src, real, dict(window, w=3000.0), full=True)[0].split()[:2], ["osm", "dem"])
    same("full without meta", case("nometa", src, None, full=True)[0].split()[:2], ["osm", "dem"])
    steps, miss = case("extras", src + extras, real, full=True)
    same("full with horizon and cadastre", steps.split()[:5], ["osm", "network", "horizon", "ortho", "buildings"])
    same("missing data", miss, ["horizon", "buildings"])
    have = ("data/dem/mdt05.npy", "data/dem/horizon.npy", "data/catastro/buildings.json")
    same("nothing missing", case("have", src + extras, real, files=have)[1], [])
    same("full from trees", case("fromtrees", src, real, full=True, **{"from": "trees"})[0].split()[:2], ["extras", "trees"])
    same("full from osm downloads the DEM", case("fromosm", src, real, full=True, **{"from": "osm"})[0].split()[:2], ["osm", "dem"])
    for mid, source in (("english", "invented (synth_map.py)"), ("spanish", "inventado (synth_map.py)")):
        steps, miss = case(mid, src + extras, source, full=True)
        same(f"invented data ({mid}): full", (steps.split()[0], sorted({"osm", "dem", "horizon", "ortho", "buildings", "extras"} & set(steps.split())), miss),
             ("network", [], []))
    # the extras step is only there to download what is missing; only missing power lines place the trees again
    power, fences = "data/osm/power.json", "data/osm/barriers.json"
    lines, walls, both = have[:1] + (power,), have[:1] + (fences,), have[:1] + (power, fences)
    off, nof = src + "\nPOWER_LINES = None\n", src + "\nBARRIERS = None\n"
    neither, filled = off + "\nBARRIERS = None\n", src + "\nBARRIERS = dict(osm=False)\n"
    vines = src + '\nVINEYARDS = "auto"\n'

    def chain(mid, config, files=have[:1], **body):
        return case(mid, config, real, files=files, **body)[0]

    for name, config, files, want in (
            ("both missing", src, have[:1], "extras trees build refmap"),
            ("only power missing", src, walls, "extras trees build refmap"),
            ("only barriers missing", src, lines, "extras build refmap"),
            ("none missing", src, both, "build refmap"),
            ("POWER_LINES = None, no barriers", off, have[:1], "extras build refmap"),
            ("POWER_LINES = None, barriers", off, walls, "build refmap"),
            ("BARRIERS = None, no power", nof, have[:1], "extras trees build refmap"),
            ("BARRIERS = None, power", nof, lines, "build refmap"),
            ("BARRIERS without OSM, power", filled, lines, "build refmap"),
            ("both None", neither, have[:1], "build refmap")):
        same(f"from build, {name}", chain(f"x{len(name)}{abs(hash(name)) % 10000}", config, files, **{"from": "build"}), want)
    same("files on disk: full", "extras" in chain("lines_full", src, both, full=True).split(), False)
    same("files on disk: from trees", chain("lines_trees", src, both, **{"from": "trees"}).split()[0], "trees")
    same("only barriers missing: from trees", chain("walls_trees", src, lines, **{"from": "trees"}).split()[:2], ["extras", "trees"])
    same("both None: full", "extras" in chain("off_full", neither, full=True).split(), False)
    same("from extras", chain("from_extras", src, both, **{"from": "extras"}).split()[:2], ["extras", "trees"])
    same("vines: full, nothing", "terrain extras trees vines build" in chain("vines_full", vines, full=True), True)
    same("vines: from build, nothing", chain("vines_build", vines, **{"from": "build"}), "extras trees build refmap")
    same("vines: from vines, nothing", chain("vines_vines", vines, **{"from": "vines"}), "extras trees vines build refmap")
    same("vines: from vines, files on disk", chain("vines_lines", vines, both, **{"from": "vines"}), "vines build refmap")
    same("vines: from vines, only barriers missing", chain("vines_walls", vines, lines, **{"from": "vines"}), "extras vines build refmap")


def stopping(ws: Path, src: str) -> None:
    import server

    def stop(mid, extra, **body):
        d = ws / "maps" / mid
        (d / "data").mkdir(parents=True, exist_ok=True)
        (d / "config.py").write_text(f"{src}\n{extra}\n", encoding="utf-8")
        r = server.plan(mid, body)
        same(f"{mid}: the dry run goes on", (r["ok"], bool(r["steps"])), (True, True))
        return r["stop"].split(" ")[0]

    off = "\nLOOP = []"                                                # testbed has a loop
    ai = "AI_LINE = True" + off
    loop = ai + "\nLOOP = [('T-1', (0, 0), (1, 1))]"
    same("AI without loop", stop("noloop", ai), "AI_LINE")
    same("AI without loop, full", stop("noloop_full", ai, full=True), "AI_LINE")
    same("AI without loop, from build", stop("noloop_build", ai, **{"from": "build"}), "AI_LINE")
    same("AI_LINE not set counts as on", stop("unset", "del AI_LINE" + off), "AI_LINE")
    same("AI without loop, reference map only", stop("noloop_ref", ai, **{"from": "refmap"}), "")
    same("AI with loop", stop("loop", loop), "")
    same("no AI", stop("noai", "AI_LINE = False" + off), "")
    same("no starts", stop("nostarts", "LAYOUTS = {}"), "LAYOUTS")
    same("default start that is not one: builds today", stop("nodefault", "DEFAULT_LAYOUT = 'x'"), "")


def resuming(ws: Path) -> None:
    import progress
    full = "osm network ortho widths profiles terrain trees build refmap"
    cases = [("failed at network, full chain", full, "network", True, ("network", True)),
             ("stopped at network, full chain", full, "network", False, ("network", True)),
             ("-From network on purpose", "network widths profiles terrain trees build refmap", "network", True, ("network", False)),
             ("failed at ortho", full, "ortho", True, ("ortho", False)),
             ("failed at osm", full, "osm", True, ("osm", False))]
    for i, (what, steps, at, failed, want) in enumerate(cases):
        d = ws / "maps" / f"resume{i}"
        d.mkdir(parents=True)
        lines = [f"=== resume from {steps.split()[0]}, 2026-01-01 10:00  (x)", f"Steps: {steps}", f"=== {at}  10:00:00"]
        if failed:
            lines.append(f"FAILED in {at} (exit code 1, 0.1 min). To go on from here: x")
        (d / "rebuild_20260101_1000.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
        st = progress.state(d)
        same(what, (st["run"], st["resume"], st["resume_full"]), ("failed" if failed else "stopped", *want))


def main():
    src = (TOOLS.parent / "maps/testbed/config.py").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td).resolve()
        os.environ["ASSETTOMAPPER_WORKSPACE"] = str(ws)               # before workspace.py is imported
        import configio
        import netinputs
        fingerprints(netinputs, configio, src)
        outdated(ws, src)
        deleting(ws)
        chains(ws, src)
        resuming(ws)
        stopping(ws, src)
    print(f"{bad} problem(s)" if bad else "fingerprints, build_outdated, deleted starts, chains, resume and stops: OK")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
