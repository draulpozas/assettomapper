"""Checks ROUNDABOUT_ISLANDS (tools/ramps.py: entry and exit of the large roundabouts apart, with an island) on an invented map on a
hillside, without building a track. Takes about a minute.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_islands.py [--keep <folder>]
It copies maps/testbed/islands.py to a temporary workspace as the map testbed_islands, invents its data (islands_scene() of
synth_map.py: an access with a wide island, one so narrow that it is only painted, one without ramps, normal ones, and two close
together) and makes its network and the heights of its roads and terrain, like build_track.py. It checks that:
  1. without the option the network is the same, without the ramps, and so are the fingerprints of the config;
  2. each lane follows its OSM ramp, on its side, and is never narrower than half of the road or ROUNDABOUT_LANE;
  3. there is asphalt everywhere on the lanes and around the island, without steps between the meshes nor along each lane;
  4. the terrain stays under the asphalt, and beside the lanes it is like beside any road;
  5. the islands stay off the lanes and their kerb can be climbed like that of the central island;
  6. the AI line, the traffic, the starts and the signs use the lane of their direction and stay off the islands.
--keep <folder> leaves the workspace there, to build the map and look at it:
    $env:ASSETTOMAPPER_WORKSPACE = "<folder>"; then terrain_tex.py, trees.py, build_track.py, kn5_preview.py --map testbed_islands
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
MAP = "testbed_islands"
ACCESSES = {("W-1", 0): True, ("N-1", 0): False, ("M-1", 0): True, ("M-1", 1): True, ("C-1", 0): True, ("C-2", 0): True}    # -> with a kerb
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
    return r.stdout


def networks(d):
    """The network with the option and without it; the first one stays in the workspace."""
    cfg = d / "config.py"; text = cfg.read_text(encoding="utf-8")
    assert "ROUNDABOUT_ISLANDS = True" in text
    nets = []
    for t in (text.replace("ROUNDABOUT_ISLANDS = True\n", ""), text.replace("ROUNDABOUT_ISLANDS = True", "ROUNDABOUT_ISLANDS = False"), text):
        cfg.write_text(t, encoding="utf-8")
        tool("network.py")
        nets.append(json.loads((d / "network.json").read_text(encoding="utf-8")))
    return nets


def main():
    print("1. network")
    without, off, net = networks(Path(os.environ["ASSETTOMAPPER_WORKSPACE"]) / "maps" / MAP)
    check(without == off, "False is like not having the option")
    check("accesses" not in off and off["inputs"] != net["inputs"], "without it there are no ramps in network.json, and the app sees the change")
    check(all(off[k] == net[k] for k in ("nodes", "strokes", "window", "sections")), "the roads are the same with it")

    sys.argv = [sys.argv[0], "--map", MAP]
    import build_track as bt
    import layouts as lay
    import kn5
    import ramps
    import roundabouts
    import signs
    import surface
    import synth_map as sm
    from matplotlib.path import Path as MPath
    from scipy.spatial import cKDTree
    bt.log = lambda *a: None
    sample, ext = bt.load_dem()
    strokes, fillets = bt.profiles(sample)
    bt.verge_conflicts(strokes, fillets); bt.fillet_edges(strokes, fillets)
    aprons = bt.apron_edges(strokes, fillets)
    surface.prepare(strokes, {n["id"]: (n["x"], n["y"]) for n in bt.NET["nodes"]})
    for st in strokes:
        surface.superelevation(st)

    print("2. lanes")
    got = {(st.ref, k): sp for st in strokes for k, sp in st.splits.items()}
    check(set(got) == set(ACCESSES), f"accesses with the entry and the exit apart: {', '.join(f'{r} {k}' for r, k in sorted(got))}")
    osm = [(t["ref"], i, p) for i, (t, p) in enumerate(sm.islands_scene()) if t.get("oneway")]
    far, width, side = 0.0, np.inf, True
    for (ref, k), sp in got.items():
        for kind, ln in sp["lanes"].items():
            end = ln.xy[-1]
            line = min((p if kind == "entry" else p[::-1] for r, _, p in osm if r == ref), key=lambda p: np.hypot(*(p[-1] - end)))
            t = np.linspace(0, 1, 400); s = ramps._s(line)
            dense = np.column_stack([np.interp(t * s[-1], s, line[:, c]) for c in (0, 1)])
            rows = ln.off > 0.5                                        # where the lane is out of the road
            far = max(far, float(cKDTree(dense).query(ln.xy[rows])[0].max()))
            width = min(width, float((2 * ln.hwv - min(ramps.LANE, ln.st.hwv.min())).min()))
            side &= (ln.side < 0) == (kind == "entry")
    check(side, "the entry is on the right of who goes to the roundabout")
    check(far < 1.0, f"each lane less than 1 m from its OSM ramp ({far:.2f} m)")
    check(width > -0.1, f"no lane narrower than half of the road or ROUNDABOUT_LANE ({width:+.2f} m)")

    print("3. asphalt")
    nodes = [kn5.make_mesh("1ROAD_x", p, u, t, 0) for st in strokes for p, u, t in bt.road_mesh(st)]
    nodes += [kn5.make_mesh("1ROAD_f", *bt.fillet_mesh([f]), 0) for f in fillets]
    lanes = ramps.all_lanes(strokes)
    cover = lay.RoadCover(lay.road_triangles(nodes, np.vstack([ln.xy for ln in lanes]), 40.0))
    holes, step, n = 0, 0.0, 0
    for sp in got.values():
        a, b = sp["lanes"]["entry"], sp["lanes"]["exit"]
        P = np.vstack([a.outer[a.off > 0], b.outer[b.off > 0][::-1]])
        gx, gy = np.meshgrid(np.arange(P[:, 0].min(), P[:, 0].max(), 0.7), np.arange(P[:, 1].min(), P[:, 1].max(), 0.7))
        G = np.column_stack([gx.ravel(), gy.ravel()])
        G = G[MPath(P).contains_points(G)]
        G = G[cKDTree(np.vstack([ramps._at(v.outer, np.arange(0, len(v.outer) - 1, 0.1)) for v in (a, b)])).query(G)[0] > 0.1]
        want = sp["zfun"](G)
        z = np.array([cover.height(q, w) for q, w in zip(G, want)])
        holes += int(np.isnan(z).sum()); n += len(G)
        step = max(step, float(np.nanmax(np.abs(z - want))))
    check(holes == 0, f"asphalt under every point between the outer edges of the two lanes ({holes} of {n} without)")
    check(step < 0.03, f"the meshes of the road, the ring and the fills at the same height ({step * 100:.1f} cm)")
    kink = max(float(np.abs(np.diff(ln.zover[ln.ride], 2, axis=0)).max()) for ln in lanes)
    check(kink < bt.KINK_WARN, f"no steps along the lanes ({kink:.3f} m of second difference)")
    said = []
    ln = got["W-1", 0]["lanes"]["exit"]; was = ln.zover[10].copy(); ln.zover[10] += 0.4; bt.log = lambda m, *a: said.append(str(m))
    try:
        bt.surface_kinks(strokes)
        stopped = False
    except SystemExit:
        stopped = True
    ln.zover[10] = was; bt.log = lambda *a: None
    check(stopped and any(" on W-1 at " in m and "<-- ERROR" in m for m in said), "a step in a lane stops the build and names its road")

    was, kinks, said = bt.KINK_MAX, bt.surface_kinks, []
    bt.KINK_MAX, bt.surface_kinks, bt.log = 0.0, lambda *a: None, lambda m, *a: said.append(str(m))
    plain, joins = bt.profiles(sample)
    bt.KINK_MAX, bt.surface_kinks, bt.log = was, kinks, lambda *a: None
    check(not any(st.splits for st in plain) and len(joins) >= 2 * len(ACCESSES) and not any("reach" in f for f in joins)
          and sum("would have a step" in m for m in said) == len(ACCESSES), "an access whose ramps would have a step stays as a single road")

    print("4. terrain")
    tiles = bt.build_terrain(sample, ext, strokes, fillets, aprons=aprons)
    bt.clamp_under_roads(tiles, strokes, fillets)
    tz = bt.terrain_sampler(tiles)
    over = max(float(np.nanmax(tz(*f["mesh"][0].T) - f["mesh"][1])) for f in fillets if "reach" in f)
    check(over < -0.03, f"the terrain stays under the fills ({over:.2f} m)")
    lo, hi = np.inf, -np.inf
    for ln in lanes:
        q = ln.outer + 1.0 * ln.side * ln.left
        m = ln.keep & (ln.off > 0.3) & ~bt._on_asphalt(ln.outer + 5 * ln.side * ln.left, strokes, fillets, 0.3)
        d = ln.zfun(ln.outer[m]) - tz(*q[m].T)
        lo, hi = min(lo, float(d.min())), max(hi, float(d.max()))
    check(0.0 < lo and hi < 0.45, f"1 m from the lanes, the ground is {lo:.2f} to {hi:.2f} m under their edge")

    print("5. islands")
    isl = ramps.island_meshes(strokes, bt._fill, bt.L)
    raised = {a: sp["island"]["raised"] is not None for a, sp in got.items()}
    check(raised == ACCESSES, f"with a kerb: {', '.join(f'{r} {k}' for (r, k), v in sorted(raised.items()) if v)}")
    check(bool(got["N-1", 0]["island"]["painted"]) and len(ramps.hatch(strokes, bt._fill, bt.L)) > 0, "the narrow one is painted")
    gap = np.inf
    for sp in got.values():
        if sp["island"]["raised"] is not None:
            for ln in sp["lanes"].values():
                inner = ramps._at(ln.inner, np.arange(0, len(ln.inner) - 1, 0.05))
                gap = min(gap, float(cKDTree(inner).query(sp["island"]["raised"])[0].min()))
    check(gap > 0.2, f"the kerbs at least 0.2 m from the lanes ({gap:.2f} m)")
    up, steep, top = True, 0.0, 0.0
    for kerb, paving in isl:
        for P, U, T in (kerb, paving):
            v = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]); v /= np.linalg.norm(v, axis=1)[:, None]
            up &= bool((v[:, 1] > 0).all()); steep = max(steep, float(np.degrees(np.arccos(v[:, 1].min()))))
        x, y = bt.W(kerb[0][:, 0], kerb[0][:, 2]); z = kerb[0][:, 1]
        sp = min(got.values(), key=lambda sp: np.inf if sp["island"]["raised"] is None else np.hypot(*(sp["island"]["raised"].mean(0) - [x.mean(), y.mean()])))
        top = max(top, float((z - sp["zfun"](np.column_stack([x, y]))).max()))
    ref = np.degrees(np.arctan2(0.18, 0.15))                            # that of roundabouts.kerb_mesh
    check(up and steep < ref + 8 and top < 0.19, f"nothing vertical nor overhanging: {steep:.0f}° at most ({ref:.0f}° in the central island), {top * 100:.0f} cm high")

    print("6. traffic, AI, starts and signs")
    off_limits = ramps.on_island(strokes)
    on_wrong = lambda q, d: [kind for sp in got.values() for kind, ln in sp["lanes"].items()
                             for dd, j in [ln.tree.query(q)] if dd < 1.0 and ln.off[j] > 1.5 and ln.keep[j] and (ln.t[j] * ln.travel) @ d < 0.3]
    ids = {n["id"]: (n["x"], n["y"]) for n in bt.NET["nodes"]}
    lp = lay.loop_path(strokes, ids)
    moved, _, fail = lay.fit_to_road(lp, lay.RoadCover(lay.road_triangles(nodes, lp["xy"]), off_limits))
    check(fail == 0 and not off_limits(lp["xy"]).any(), f"AI line: {len(lp['xy'])} points on the asphalt ({moved} moved), none on an island")
    check(not any(on_wrong(q, d) for q, d in zip(lp["xy"], lp["t"])), "AI line: by the entry to go in and by the exit to go out")
    P, seen = np.vstack([ln.xy for ln in (got["M-1", 0]["lanes"]["entry"], got["M-1", 1]["lanes"]["entry"])]), cKDTree(lp["xy"])
    check(seen.query(P[5:15])[0].max() < 2.5, "AI line: it follows the ramps")
    js = lay.traffic_json(strokes, ids, lambda x, y: (x, y))
    wrong, isle, ends = 0, 0, 0
    for l_ in js["lanes"]:
        q = np.array([[p[0], p[2]] for p in l_["points"]]); s = ramps._s(q); si = np.arange(0, s[-1], 1.0)
        q = np.column_stack([np.interp(si, s, q[:, c]) for c in (0, 1)]); t = np.gradient(q, axis=0); t /= np.hypot(*t.T)[:, None]
        isle += int(off_limits(q).sum()); wrong += sum(bool(on_wrong(a, b)) for a, b in zip(q, t))
        for e in (q[0], q[-1]):
            ends += not any(MPath([[p[0], p[2]] for p in I["points"]]).contains_point(e) for I in js["intersections"])
    check(wrong == 0 and isle == 0, f"traffic: every lane by its ramp and off the islands ({wrong} and {isle} points)")
    check(ends == 0, "traffic: each lane ends inside an intersection")
    dums = {d.name: d for d in lay.spawn_on_road(strokes, "isleta", lambda x, y: (x, y), kn5)[0]}
    pos = {n_: np.asarray(d.matrix).reshape(4, 4)[3, [0, 2]] for n_, d in dums.items()}
    cars = np.array([p for n_, p in pos.items() if n_.startswith("AC_START")])
    entry = got["W-1", 0]["lanes"]["entry"]
    check(not off_limits(cars).any() and entry.tree.query(cars[0])[0] < 1.0, "a grid beside the island starts on the entry")
    for g in ("AC_AB_START", "AC_AB_FINISH"):
        a, b = pos[g + "_L"], pos[g + "_R"]
        check(np.hypot(*(a - b)) > 8 and not bt._on_asphalt(np.array([a, b]), strokes, fillets, 0.0).any(),
              f"{g} reaches from one side of the access to the other ({np.hypot(*(a - b)):.1f} m)")
    out = [dict(x, key=x["key"].split(":")[0]) for x in signs.place(strokes, bt.find_main, tz)]
    out = [x for x in out if x["key"] in ("yield", "round_ahead", "roundabout", "stop", "cross")]
    per = {a: sorted(x["key"] for x in out if isinstance(x["st"], ramps.Lane) and x["st"] is sp["lanes"]["entry"]) for a, sp in got.items()}
    check(all(v == ["round_ahead", "yield"] for v in per.values()), "each entry has its give way and its roundabout sign")
    check(sum(x["key"] == "stop" for x in out) == 1, "the STOP is only at the access that is not split (S-1)")
    import markings as mk
    cells = mk.marks_atlas(np.random.default_rng(1))[1]
    marks = sum(len(ramps.give_way(st, mk.rect_world, cells["yield"], bt.L)) for st in strokes)
    old = sum(len(mk.junction_marks(st, bt.road_grid(st), strokes, bt.find_main, cells)) for st in strokes)
    check(marks == len(ACCESSES) and old == 1, f"a give way painted at each entry ({marks}), and the old mark only at S-1 ({old})")
    print(f"\n{bad} failures" if bad else "\nall ok")
    return 1 if bad else 0


if __name__ == "__main__":
    keep = sys.argv[sys.argv.index("--keep") + 1] if "--keep" in sys.argv else None
    ws = Path(keep or tempfile.mkdtemp(prefix="assettomapper_islands_"))
    d = ws / "maps" / MAP
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy(TOOLS.parent / "maps" / "testbed" / "islands.py", d / "config.py")
    os.environ["ASSETTOMAPPER_WORKSPACE"] = str(ws)
    try:
        tool("synth_map.py")
        code = main()
    finally:
        if not keep:
            shutil.rmtree(ws, ignore_errors=True)
    sys.exit(code)
