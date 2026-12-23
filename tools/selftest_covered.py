"""Checks the junctions inside galleries and tunnels (tools/covered.py, structures.inner_ends) on an invented map, without building a
track. Takes about a minute.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_covered.py [--keep <folder>]
It copies maps/testbed/covered.py to a temporary workspace as the map testbed_covered, invents its data (covered_scene() of
synth_map.py: a gallery and a tunnel, each one with a covered Y at 25 degrees and a T) and makes its network and the heights of its
roads, structures and terrain, like build_track.py. It checks that:
  1. a tunnel that ends inside another one is a tunnel up to there, at its height;
  2. no wall, walkway, pillar nor roof stands over the asphalt of any road (and that without covered.py they do);
  3. there are no holes: from the junctions, no line of sight leaves the tunnel, nor the gallery through its roof;
  4. away from the junctions the structures are the same as without it;
  5. the hill stays over the junction of the tunnels, and only real portals open the terrain;
  6. no sign hangs where the wall is open;
  7. a tunnel of OSM without a hill above is a gallery; no terrain gets into a short tunnel under a thin spur, and there is no hole
     in the ground beside its portals;
  8. a primary road at 12 % follows the ground, also over a tunnel, which does not cut the hillside nor leaves the edge of the
     asphalt in the air;
  9. a road that joins another one follows it when a grade separation raises it afterwards.
--keep <folder> leaves the workspace there, to build the map and look at it:
    $env:ASSETTOMAPPER_WORKSPACE = "<folder>"; then terrain_tex.py, trees.py, build_track.py, kn5_preview.py --map testbed_covered
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

TOOLS = Path(__file__).resolve().parent
MAP = "testbed_covered"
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


def on_asphalt(parts, strokes, step=0.25):
    """Points of the parts that stand over the carriageway of a road, from 8 cm to 4.3 m over it: [(material, x, y, m over it)]."""
    import covered
    roads = [(st, covered.Road(st, np.flatnonzero(st.mesh_keep))) for st in strokes]
    out = []
    for mat, role, P, U, T in parts:
        tri = P[T]
        size = np.linalg.norm(tri - tri.mean(1, keepdims=True), axis=2).max(1)
        for n in np.unique(np.ceil(size / step).astype(int)):
            m = np.ceil(size / step).astype(int) == n
            k = max(int(n), 1)
            a, b = np.meshgrid(np.arange(k + 1), np.arange(k + 1)); ok = a + b <= k
            w = np.column_stack([a[ok], b[ok], k - a[ok] - b[ok]]) / k
            q = np.einsum("pk,nkc->npc", w, tri[m]).reshape(-1, 3)
            for st, v in roads:
                near = ((q[:, :2] > np.array(v.box[:2])) & (q[:, :2] < np.array(v.box[2:]))).all(1)
                p = q[near]
                if not len(p):
                    continue
                h = p[:, 2] - v.frame(p[:, :2])[4]
                hit = (v.plan(p[:, :2], "road") > 0.10) & (h > 0.08) & (h < 4.3)
                out += [(mat, *x) for x in np.column_stack([p[hit, :2], h[hit]])]
    return out


def uncovered(tri, at, ahead, step=0.1):
    """m2 of the ground in front of a portal (8 m long, 28 m wide) without anything on it."""
    side = np.array([-ahead[1], ahead[0]])
    r = tri[:, :, :2] - at
    q = np.stack([r @ ahead, r @ side], -1)
    q = q[(q[:, :, 0].max(1) > -8) & (q[:, :, 0].min(1) < 0) & (q[:, :, 1].max(1) > -14) & (q[:, :, 1].min(1) < 14)]
    a, b = np.meshgrid(np.arange(-8, 0, step), np.arange(-14, 14, step)); g = np.column_stack([a.ravel(), b.ravel()])
    free = np.ones(len(g), bool)
    for t in q:
        e = np.roll(t, -1, 0) - t
        c = np.array([e[k, 0] * (g[:, 1] - t[k, 1]) - e[k, 1] * (g[:, 0] - t[k, 0]) for k in range(3)])
        free &= ~((c >= -1e-6).all(0) | (c <= 1e-6).all(0))
    return free.sum() * step ** 2


def leaks(tri, eyes, dirs):
    """Number of rays from eyes (n, 3) along dirs (m, 3) that hit no triangle."""
    n = 0
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    for o in eyes:
        free = np.ones(len(dirs), bool)
        s = o - tri[:, 0]
        q = np.cross(s, e1); t0 = (e2 * q).sum(1)
        for i in np.array_split(np.arange(len(dirs)), max(1, len(dirs) // 24)):
            h = np.cross(dirs[i][:, None], e2[None])
            a = (e1 * h).sum(2); a = np.where(np.abs(a) < 1e-12, np.nan, a)
            u = (s * h).sum(2) / a; v = (dirs[i] @ q.T) / a; t = t0 / a
            with np.errstate(invalid="ignore"):
                free[i] = ~((u > -1e-6) & (v > -1e-6) & (u + v < 1 + 1e-6) & (t > 0)).any(1)
        n += int(free.sum())
    return n


def main():
    sys.argv = [sys.argv[0], "--map", MAP]
    import build_track as bt
    import covered
    import signs
    import slopes
    import structures as SX
    import surface
    bt.log = lambda *a: None
    sample, ext = bt.load_dem()
    strokes, fillets = bt.profiles(sample)
    slopes.detect_walls(strokes, sample, log=lambda *a: None)
    bt.verge_conflicts(strokes, fillets); bt.fillet_edges(strokes, fillets)
    aprons = bt.apron_edges(strokes, fillets)
    surface.prepare(strokes, {n["id"]: (n["x"], n["y"]) for n in bt.NET["nodes"]})
    R = {st.ref: st for st in strokes}

    print("1. tunnels that end inside another")
    for ref in ("TY-1", "TT-1"):
        st = R[ref]
        s_ = next(q for q in st.structs if q.i0 == 0)
        d, j = R["TU-1"].tree.query(st.xy[0])
        check(s_.kind == "tunnel" and SX.underground(s_, 0) and not SX.underground(s_, 1) and s_.length > 100,
              f"{ref}: a tunnel of {s_.length:.0f} m from the junction ({s_.kind})")
        check(abs(st.z[0] - R["TU-1"].z[j]) < 0.5 and np.abs(np.diff(st.z)).max() / bt.STEP < 0.08,
              f"{ref}: starts at the height of the TU-1 ({st.z[0] - R['TU-1'].z[j]:+.2f} m), {np.abs(np.diff(st.z)).max() / bt.STEP * 100:.1f} % at most")

    print("2. nothing over the asphalt")
    parts, lamps = SX.meshes(strokes, sample, fillets)
    whole = covered.Junctions
    empty = whole(strokes[:0])                               # as if there were no junctions
    empty.cuts = {id(st): [] for st in strokes}
    covered.Junctions = lambda *a: empty
    old, _ = SX.meshes(strokes, sample, fillets)
    covered.Junctions = whole
    J = whole(strokes, fillets, sample)
    for st in strokes:
        st.mouths = J.mouths(st)
    over, was = on_asphalt(parts, strokes), on_asphalt(old, strokes)
    check(not over, f"{len(over)} points over a carriageway" + "".join(f"; {m} at {x:.1f} {y:.1f}, {h:.2f} m" for m, x, y, h in over[:3]))
    check(len(was) > 1000, f"without covered.py there were {len(was)}")
    lamp = [p for p, _, _ in lamps if min(abs(p[:, 2].mean() - st.lat_z(st.tree.query(p[:, :2].mean(0))[1], 0.0)) for st in (R["TU-1"], R["TY-1"], R["TT-1"])) > 8]
    check(not lamp, "the lights hang under the vaults")

    print("3. no holes")
    tri = [P[T] for _, _, P, _, T in parts]
    for st in strokes:
        for p, _, t in bt.road_mesh(st):
            x, y = bt.W(p[:, 0], p[:, 2]); tri.append(np.column_stack([x, y, p[:, 1]])[t])
    for f in fillets:
        p, _, t = bt.fillet_mesh([f]); x, y = bt.W(p[:, 0], p[:, 2]); tri.append(np.column_stack([x, y, p[:, 1]])[t])
    tri = np.concatenate(tri)
    rng = np.random.default_rng(1)
    # in the gallery only up: a lower line can leave between the pillars
    for name, main_, sides, el0 in (("tunnel", "TU-1", ("TY-1", "TT-1"), 8), ("gallery", "GA-1", ("GY-1",), 62)):
        for ref in sides:
            node = R[ref].xy[0]
            sel = tri[np.linalg.norm(tri[:, :, :2] - node, axis=2).min(1) < 75]
            eyes = []
            for st in (R[main_], R[ref]):
                i = int(st.tree.query(node)[1])
                for r in range(max(0, i - 14), min(len(st.xy), i + 15), 4):
                    eyes.append([*(st.xy[r] + rng.uniform(-2, 2) * st.left[r]), st.z[r] + rng.uniform(0.6, 2.5)])
            az, el = rng.uniform(0, 2 * np.pi, 150), np.radians(np.degrees(np.arcsin(rng.uniform(np.sin(np.radians(el0)), 1, 150))))
            dirs = np.column_stack([np.cos(az) * np.cos(el), np.sin(az) * np.cos(el), np.sin(el)])
            if name == "tunnel":                             # and down: the walls and the floor
                dirs = np.vstack([dirs, dirs * [1, 1, -1]])
            n = leaks(sel, np.array(eyes), dirs)
            check(n == 0, f"{name}, junction of the {ref}: {n} of {len(eyes) * len(dirs)} lines of sight get out")

    print("4. the rest does not change")
    nodes = np.array([R[r].xy[0] for r in ("GY-1", "GT-1", "TY-1", "TT-1")])

    def far(ps):
        t = np.concatenate([P[T] for _, _, P, _, T in ps])
        t = t[np.linalg.norm(t[:, :, None, :2] - nodes, axis=3).min(2).min(1) > 45]
        t = np.round(t, 3).reshape(len(t), 9)
        return t[np.lexsort(t.T)]
    a, b = far(parts), far(old)
    check(a.shape == b.shape and np.allclose(a, b), f"{len(a)} triangles more than 45 m from the junctions, the same as before ({len(b)})")

    print("5. terrain")
    tiles = bt.build_terrain(sample, ext, strokes, fillets, aprons=aprons)
    bt.clamp_under_roads(tiles, strokes, fillets)
    fronts = {}
    holes = SX.portal_holes(tiles, strokes, fronts)
    tz = bt.terrain_sampler(tiles, holes)
    for ref in ("TY-1", "TT-1"):
        c = R[ref].xy[0]
        g = np.stack(np.meshgrid(np.arange(-25, 25.1, 1.0), np.arange(-25, 25.1, 1.0)), -1).reshape(-1, 2) + c
        h = tz(*g.T)
        check(np.isfinite(h).all() and (h - R[ref].z[0]).min() > SX.T_CROWN, f"over the junction of the {ref}, the ground is {np.nanmin(h) - R[ref].z[0]:.1f} m over the road, without holes")
    n = sum(len(s_.portals) for r in ("TU-1", "TY-1", "TT-1") for s_ in R[r].structs if s_.kind == "tunnel" and R[r].xy[s_.i0, 0] < 900)
    check(n == 4, f"{n} portals: two of the TU-1 and one of each branch")
    top = max(float(np.nanmax(tz(*f["mesh"][0].T) - f["mesh"][1])) for f in fillets if not bt.bored(f))
    check(top < -0.03 and sum(bt.bored(f) for f in fillets) == 4, f"in the gallery, the ground stays under the corners ({top:.2f} m)")

    print("6. signs")
    st = R["GA-1"]
    i = int(st.tree.query(R["GT-1"].xy[0])[1])
    m = st.mouths
    check(m[-1][i] and not m[1].any() and m[-1].sum() < 40, f"the wall is open on the side of the branches ({m[-1].sum()} rows), not on the other")
    r = signs._spot_struct(R["TU-1"], int(R["TU-1"].tree.query(R["TT-1"].xy[0])[1]), 1, 1, 0.9, "tunnel", None)
    check(r is None or not R["TU-1"].mouths[1][r[0]], "a sign at the junction hangs from a wall that is there" if r else "no sign without a wall")

    print("7. tunnels with little ground above")
    kinds = lambda r: [s_.kind for s_ in R[r].structs]
    check(kinds("TH-1") == ["gallery"], f"TH-1, almost without ground above: {kinds('TH-1')}")
    check("tunnel" in kinds("TF-1"), f"TF-1, under a spur: {kinds('TF-1')}")
    ground, tube = [], SX.tube_top(strokes)
    bores = cKDTree(np.vstack([st.xy[s_.rows] for st in strokes for s_ in st.structs if s_.kind == "tunnel"]))
    for tx, ty, res, X, Y, H in tiles:
        k = (int(round(tx)), int(round(ty)))
        p, u, t = bt.tile_mesh(X, Y, H, skirt=6.0, bx=0, by=0, hole=holes.get(k), floor=tube, patch=fronts.get(k))
        q = np.column_stack([*bt.W(p[:, 0], p[:, 2]), p[:, 1]])
        near = bores.query(q[t][:, :, :2].mean(1))[0] < 25                # only the ground around the tunnels: the rest is slow
        if near.any():
            ground.append(("terrain", "", q, u, t[near]))
    over = on_asphalt(ground, strokes)
    check(not over, f"{len(over)} points of the terrain over a carriageway" + "".join(f"; at {x:.1f} {y:.1f}, {h:.2f} m" for _, x, y, h in over[:3]))
    all_ = np.concatenate([tri] + [p[t] for _, _, p, _, t in ground])
    worst = max((uncovered(all_, pr["P"], pr["tin"]), st.ref) for st in strokes for s_ in st.structs for pr in s_.portals.values())
    check(worst[0] < 0.1, f"beside the portals, at most {worst[0]:.2f} m2 without ground ({worst[1]})")

    print("8. a steep primary road over a tunnel")
    st = R["PA-1"]
    check(bt._steepest(st) > 0.11 and np.abs(st.dev).max() < 3.5, f"PA-1: up to {bt._steepest(st) * 100:.0f} %, at most {np.abs(st.dev).max():.1f} m from the ground")
    x, y = np.meshgrid(np.arange(1470, 1531, 2.5), np.arange(660, 741, 2.5))
    cut = float((sample(x, y) - tz(x, y)).max())
    tight = sum(int(st.wall_tight[s].sum()) for s in (1, -1))
    check(tight == 0 and cut < 4.0, f"over the TU-1: {tight} rows with a wall as if it were beside a lower road, the ground cut {cut:.1f} m at most")

    rows = np.flatnonzero((np.abs(st.xy[:, 1] - 700) < 40) & (st.free == 0))
    air = {}
    for sd in (1, -1):
        for o in (-1.0, -0.2):
            q = st.xy[rows] + (sd * (st.hwv[rows] + o))[:, None] * st.left[rows]
            air[sd, o] = float((st.edge_z(rows, sd) - tz(*q.T)).max())
    check(len(rows) > 30 and max(air.values()) < 0.6, f"its asphalt lies on the ground up to both edges: at most {max(air.values()):.2f} m of air under it")
    slope = float((st.z[rows] - sample(st.xy[rows, 0] + 8, st.xy[rows, 1])).max())
    check(slope > 2.5, f"(beside it the natural ground is up to {slope:.1f} m lower)")

    print("9. a road raised after the one that joins it")
    a, b = R["GA-1"], R["GT-1"]
    j = int(a.tree.query(b.xy[0])[1])
    a.z = a.z + 1.5
    bt.retie([a, b])
    check(abs(b.z[0] - a.z[j]) < 0.1 and abs(b.dev[0] - (b.z[0] - sample(*b.xy[:1].T)[0])) < 0.5, f"GT-1: {b.z[0] - a.z[j]:+.2f} m from the GA-1 after raising it 1.5 m")
    print(f"\n{bad} failures" if bad else "\nall ok")
    return 1 if bad else 0


if __name__ == "__main__":
    keep = sys.argv[sys.argv.index("--keep") + 1] if "--keep" in sys.argv else None
    ws = Path(keep or tempfile.mkdtemp(prefix="assettomapper_covered_"))
    d = ws / "maps" / MAP
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy(TOOLS.parent / "maps" / "testbed" / "covered.py", d / "config.py")
    os.environ["ASSETTOMAPPER_WORKSPACE"] = str(ws)
    try:
        tool("synth_map.py"); tool("network.py")
        code = main()
    finally:
        if not keep:
            shutil.rmtree(ws, ignore_errors=True)
    sys.exit(code)
