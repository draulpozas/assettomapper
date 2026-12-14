"""Checks ROUTE['exact'] (network.py: the junctions do not move the route) on an invented map, without building a track. Takes
about a minute.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_route.py [--keep <folder>]
It copies maps/testbed/route.py to a temporary workspace as the map testbed_route, invents its data (synth_map.py: one junction
of each kind along a route that closes a loop on itself) and makes its network in several ways. In each one:
  1. the route is less than 1 m from its OSM line smoothed on its own, without gaps, except where the log says it is moved:
     the small roundabout, the access of the large one and the curves of TRANSITIONS;
  2. the other roads end on it (0.5 m), away from the ends of its strokes, at the point where OSM has them, and only one
     branch of each triangle does;
  3. the route is cut in two strokes only away from the junctions, and the signs do not notice (direction_signs.py);
and build_track.py --check finds no kinks and solves the route before a road of a higher class that ends on it.
Without the option, the network of testbed is the one in git.
--keep <folder> leaves the workspace there, to build the map and look at it:
    $env:ASSETTOMAPPER_WORKSPACE = "<folder>"; then terrain_tex.py, trees.py, build_track.py, junction_views.py --check --map testbed_route
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

TOOLS = Path(__file__).resolve().parent
TESTBED = TOOLS.parent / "maps" / "testbed"
MAP = "testbed_route"
SMALL, BIG = (2000.0, 1500.0), (1400.0, 1500.0)      # roundabouts of the scene
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def tool(ws, script, *args, map_id=MAP):
    r = subprocess.run([sys.executable, str(TOOLS / script), "--map", map_id, *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env={**os.environ, "ASSETTOMAPPER_WORKSPACE": str(ws), "PYTHONIOENCODING": "utf-8"})
    if r.returncode:
        raise SystemExit(f"{script}: {r.stdout[-1500:]}{r.stderr[-3000:]}")
    return r.stdout


def route_line():
    """The route of the scene in OSM, put together by hand from its ways: [local points]."""
    import synth_map as sm
    e = {}
    for t, p in sm.route_scene():
        e.setdefault(t["ref"], []).append((t, p))
    e3 = [(t, p) for t, p in e["E-3"] if t.get("junction") is None]
    small, big = (p for t, p in e["E-3"] if t.get("junction"))
    # east to west: the top half of both roundabouts (they are driven anticlockwise), and the entry of the large one
    parts = [p for _, p in e["E-1"][:3]] + [e["E-2"][0][1], e3[0][1], small[:7], e3[1][1], e3[2][1], big[2:13]] + [p for _, p in e3[4:]]
    line = parts[0]
    for p in parts[1:]:
        assert np.allclose(line[-1], p[0]), (line[-1], p[0])
        line = np.vstack([line, p[1:]])
    return line


def to_line(q, p):
    """Distance from each point of q to the polyline p, and length along p of the nearest point."""
    a, ab = p[:-1], np.diff(p, axis=0)
    s = np.r_[0, np.cumsum(np.linalg.norm(ab, axis=1))]
    t = np.clip(((q[:, None] - a) * ab).sum(2) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
    d = np.linalg.norm(q[:, None] - (a + t[..., None] * ab), axis=2)
    j = d.argmin(1); i = np.arange(len(q))
    return d[i, j], s[j] + t[i, j] * (s[j + 1] - s[j])


def variant(ws, name, line, moved=(), n_cuts=3, **options):
    """Network of the map with some options changed, and the checks of every variant. Returns (strokes, log)."""
    import curves
    d = ws / "maps" / MAP
    extra = "".join(f"\nROUTE[{k[6:]!r}] = {v!r}" if k.startswith("ROUTE_") else f"\n{k} = {v}" for k, v in options.items())
    (d / "config.py").write_text((TESTBED / "route.py").read_text(encoding="utf-8") + extra + "\n", encoding="utf-8")
    log = tool(ws, "network.py")
    net = json.loads((d / "network.json").read_text(encoding="utf-8"))
    strokes = [dict(s, pts=np.array(s["pts"])) for s in net["strokes"]]
    print(f"{name}:")
    route = [s for s in strokes if s.get("route")]
    main = [s for s in strokes if s.get("route") or s.get("ring")]
    x = curves.smooth(line, straight=(True, True))[0]
    x = x[min(range(len(x)), key=lambda i: np.hypot(*(x[i] - line[0]))):]
    free = np.ones(len(x), bool)
    for c, r in ((SMALL, 110.0), (BIG, 110.0), *moved):
        free &= np.hypot(*(x - c).T) > r
    off = np.min([to_line(x, s["pts"])[0] for s in main], axis=0)
    check(off[free].max() < 1.0, f"route {off[free].max():.2f} m from its OSM line at most, without gaps")
    check(off.max() < 30, f"and {off.max():.1f} m at the roundabouts" + (" and where TRANSITIONS says" if moved else ""))
    check(all(s.get("ring") or s["ends"][0] != s["ends"][1] for s in main), "no stroke starts and ends at the same junction")
    # the other roads
    nodes = {n["id"]: np.array((n["x"], n["y"])) for n in net["nodes"]}
    far, room, count = 0.0, 1e9, 0
    for s in strokes:
        if s.get("route") or s.get("ring"):
            continue
        for k, n in enumerate(s["ends"]):
            q = s["pts"][[0 if k == 0 else -1]]
            if not isinstance(n, int) or min(to_line(q, o["pts"])[0][0] for o in main) > 10:
                continue
            o = min(main, key=lambda o: to_line(q, o["pts"])[0][0])
            dd, at = to_line(q, o["pts"])
            L = np.linalg.norm(np.diff(o["pts"], axis=0), axis=1).sum()
            count += 1; far = max(far, dd[0])
            if not o.get("ring"):
                room = min(room, at[0], L - at[0])
    check(count >= 20 and far < 0.5 and room > 15, f"{count} ends of other roads {far:.2f} m from it at most, {room:.0f} m or more from its ends")
    cuts = [n for n in {n for s in route for n in s["ends"] if isinstance(n, int)} if sum(n in s["ends"] for s in route) == 2]
    ends = np.array([s["pts"][0 if k == 0 else -1] for s in strokes if not s.get("route") for k in (0, 1) if isinstance(s["ends"][k], int)])
    gap = min((np.hypot(*(ends - nodes[n]).T).min() for n in cuts), default=1e9)
    check(gap > 20 and len(cuts) == n_cuts, f"it is cut in {len(cuts)} places, {gap:.0f} m or more from the other roads")
    return strokes, log


TOWNS = dict(Inicio=(200, 600), Levante=(2900, 590), Nortes=(2720, 2200), Poniente=(260, 1800), Gredos=(1390, 1210), Cima=(2420, 2300))


def add_towns(ws):
    """Towns at the ends of the roads, for the signs."""
    from pyproj import Transformer
    p = ws / "maps" / MAP / "data" / "osm" / "osm.json"
    osm = json.loads(p.read_text(encoding="utf-8"))
    tr = Transformer.from_crs("EPSG:25830", "EPSG:4326", always_xy=True)
    for k, (name, (x, y)) in enumerate(TOWNS.items()):
        lon, lat = tr.transform(500000 + x, 4400000 + y)
        osm["elements"].append(dict(type="node", id=900000000 + k, lat=lat, lon=lon, tags=dict(place="village", name=name)))
    p.write_text(json.dumps(osm), encoding="utf-8")


def advance_signs():
    """Advance signs over the network as it is now: [(x, y, town and road of each branch)]."""
    import direction_signs as ds
    import sign_art as art
    ds._arrow_layout = lambda *a: []
    art.SPECS.clear()
    strokes, town_of, _ = ds._strokes_of_network()
    out = []
    for s in ds.place(strokes, town_of, log=lambda *a: None)[0]:
        b = art.SPECS[s["key"]][1]["branches"]
        out.append((*s["st"].xy[s["i"]], s["dir"], {n: q["ref"] for q in b for n in q["names"]}))
    return out


def run(ws):
    line = route_line()
    at = lambda st, ref, y=None: sorted(float(q[0]) for s in st if s["ref"] == ref for q in (s["pts"][0], s["pts"][-1])
                                        if y is None or abs(q[1] - y) < 1.5)

    st, log = variant(ws, "everything, with the roads of the route in INCLUDE too", line)
    for g, c in ((10, 700), (16, 1000), (20, 1300), (25, 1600), (30, 1900), (60, 2240)):
        x = at(st, f"S-{g}", 600)
        check(len(x) == 2 and np.allclose(x, [c - g / 2, c + g / 2], atol=0.7), f"two roads {g} m apart stay where they are: {np.round(x, 1)}")
    x = at(st, "X-1", 600); check(np.allclose(x, [440, 450], atol=0.7), f"the two arms of a displaced X too: {np.round(x, 1)}")
    x = at(st, "TR-1", 600); check(np.allclose(x, [1100], atol=0.7), f"triangle: one branch reaches the route, at {np.round(x, 1)}")
    x = at(st, "Y-1", 600); check(np.allclose(x, [500], atol=0.7), "Y at 15 degrees")
    for g, c in ((12, 640), (18, 910), (30, 1180)):
        n = len(at(st, f"A-{g}", 1500)); want = 2 if g < 22 else 1
        check(n == want, f"junction {g} m from the route: {n} road{'s' * (n > 1)} reach{'es' * (n == 1)} it")
    check(any(s["ref"] == "P-1" and s["cls"] == "primary" and isinstance(s["ends"][0], int) for s in st), "a road of a higher class ends on it")
    check("crossed through its centre" in log and "single access of a large roundabout" in log and "junction or tight corner" not in log,
          "the log says where the route is moved, and why")
    out = tool(ws, "build_track.py", "--check")
    kinks = [v for v in out.splitlines() if "ERROR" in v or ("kink" in v and "none" not in v and "max kink" not in v)]
    check(not kinks, "build_track.py --check: no kinks" + "".join("\n        " + v for v in kinks))
    order = [v.split("grade line")[1].split()[0] for v in out.splitlines() if "grade line" in v and " km " in v]
    check(order.index("P-1") > max(i for i, r in enumerate(order) if r in ("E-2", "E-3")), "its grade line is solved before that of the primary road")

    split = advance_signs()
    _, log = variant(ws, "without split_refs", line, n_cuts=1, ROUTE_split_refs=False)
    one = advance_signs()
    # the name changes about 50 m after the turns of 45 and 90 degrees: the signs are the same, with the right names
    same = [[q for q in one if np.hypot(q[0] - p[0], q[1] - p[1]) < 45 and q[2] == p[2] and set(q[3]) == set(p[3])] for p in split]
    check(len(split) == len(one) >= 20 and all(len(m) == 1 for m in same), f"split_refs neither loses nor repeats an advance sign: {len(split)}")
    turn = [p for p in split if np.hypot(p[0] - 2500, p[1] - 600) < 190 and len(p[3]) == 2]        # one on each road of the turn
    names = {n: {p[3][n] for p in turn if n in p[3]} for n in ("Inicio", "Levante", "Cima")}
    check(len(turn) == 3 and names == dict(Inicio={"E-1"}, Levante={"E-1"}, Cima={"E-2"}), f"the signs of the turn have the right names: {names}")
    variant(ws, "the roads of the route only in ROUTE", line, INCLUDE="{k: v for k, v in INCLUDE.items() if k != 'E-3'}")
    # (without prefer, or the waypoint would go to the E-3; the whole route is then called E-1)
    _, log = variant(ws, "a waypoint on a side road", line, n_cuts=2, ROUTE_prefer=[],
                     ROUTE_points=[(500200, 4400600), (501700, 4400600), (502740, 4401200), (501700, 4401495), (500900, 4401500),
                                   (500690, 4401448), (500260, 4401800), (500590, 4401800), (500580, 4401500)])
    check("detour of" in log, "the detour is left out")
    st, log = variant(ws, "a curve asked for in TRANSITIONS", line, moved=(((2740.0, 1500.0), 60.0),),
                      TRANSITIONS=[dict(at=(502740, 4401500), mode="merge")])
    d = min(to_line(np.array([[2740.0, 1500.0]]), s["pts"])[0][0] for s in st if s.get("route"))
    check(d > 5 and "curve of TRANSITIONS" in log, f"the turn is a curve, {d:.1f} m inside the corner, and the log says so")

    print("without the option:")
    (ws / "maps" / MAP / "config.py").write_text((TESTBED / "route.py").read_text(encoding="utf-8") + '\nROUTE.pop("exact")\n', encoding="utf-8")
    log = tool(ws, "network.py")
    txt = (ws / "maps" / MAP / "network.json").read_text(encoding="utf-8")
    check('"route": true' not in txt and "exact route" not in log, "no trace of it in network.json")
    shutil.copytree(TESTBED, ws / "maps" / "testbed", ignore=shutil.ignore_patterns("data", "build", "out", "__pycache__"))
    tool(ws, "synth_map.py", map_id="testbed"); tool(ws, "network.py", map_id="testbed")
    check((ws / "maps/testbed/network.json").read_text(encoding="utf-8") == (TESTBED / "network.json").read_text(encoding="utf-8"),
          "the network of testbed is the one in git")


def main():
    sys.path.insert(0, str(TOOLS))
    keep = Path(sys.argv[sys.argv.index("--keep") + 1]).resolve() if "--keep" in sys.argv else None
    tmp = None if keep else tempfile.mkdtemp(prefix="am_route_")
    ws = keep or Path(tmp)
    try:
        d = ws / "maps" / MAP
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy(TESTBED / "route.py", d / "config.py")
        os.environ["ASSETTOMAPPER_WORKSPACE"] = str(ws)
        tool(ws, "synth_map.py")
        add_towns(ws)
        sys.argv = [sys.argv[0], "--map", MAP]
        run(ws)
        shutil.copy(TESTBED / "route.py", d / "config.py"); tool(ws, "network.py")
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    print("route: ALL OK" if not bad else f"route: {bad} FAILED")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
