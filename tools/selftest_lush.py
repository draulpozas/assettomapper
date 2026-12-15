"""Checks tools/lush.py with invented roads and canopy (no map, a few seconds); with --map <id>, also the trees of a
map's build/trees/instances.npz: no trunk of the leafy edges closer than 2.5 m to the asphalt, no leaf in the
clearance and nothing of the edges at junctions.

  .venv\\Scripts\\python.exe tools\\selftest_lush.py [--map <id>]
"""
from __future__ import annotations

import sys

import numpy as np

sys.path.insert(0, __file__.rsplit("\\", 1)[0].rsplit("/", 1)[0])
import lush as L  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


# a straight road along x (y = 0, half width 3 m), 600 m: wood on the north side from x = 100 to 400, open south
pts = np.column_stack([np.linspace(0, 600, 61), np.zeros(61)])
hw = np.full(61, 3.0)
ok = np.ones(61, bool)
ok[45:50] = False                                            # a bridge at x 450-490


def cover(x, y):
    return ((y > 3) & (x > 100) & (x < 400)).astype(float) * 0.9


S = L.stretches([(pts, hw, ok)], cover)
check(len(S["x"]) > 0 and np.all(S["ny"] > 0.99), "leafy samples only on the wooded side")
check(S["x"].min() > 90 and S["x"].max() < 410, f"leafy run where the wood is ({S['x'].min():.0f}-{S['x'].max():.0f} m)")
S2 = L.stretches([(pts, hw, np.zeros(61, bool))], cover)
check(len(S2["x"]) == 0, "nothing on bridges or in tunnels")
S3 = L.stretches([(pts, hw, ok)], lambda x, y: ((y > 3) & (x > 100) & (x < 112)).astype(float))
check(len(S3["x"]) == 0, "a 12 m leafy patch is too short")

rng = np.random.default_rng(3)
xy, h, yaw, row = L.curtain(S, rng)
off = xy[:, 1] - 3.0
check(len(xy) > 100, f"curtain: {len(xy)} clumps on 300 m")
check(np.all((off[row == 0] >= L.ROW1[0] - 1e-6) & (off[row == 0] <= L.ROW1[1] + 1e-6)), "row 1 at 1-2.5 m")
check(np.all((off[row == 1] >= L.ROW2[0] - 1e-6) & (off[row == 1] <= L.ROW2[1] + 1e-6)), "row 2 at 3-6 m")
check(np.all(h[row == 0] <= 2.0) and np.all(h[row == 1] >= 2.0), "row heights")
a_ = np.degrees(np.abs(np.arcsin(np.sin(yaw))))      # angle to the road (along x)
check(np.all((a_ > L.CURTAIN_TURN - 10.1) & (a_ < L.CURTAIN_TURN + 10.1)), "clumps at 20-40 deg to the road")
f_ = np.degrees(L.facing(np.tile([0.0, 1.0], (500, 1)), rng)) % 90   # road along x: planes at 30-60 deg
check(np.all((f_ > 29.9) & (f_ < 60.1)), "trees near the road: no plane within 30 deg of it")
et = L.edge_trees(S, rng)
check(len(et) > 0 and np.all(et[:, 1] - 3.0 >= 2.5 - 1e-6), f"edge trees from 2.5 m ({len(et)})")
uxy, uh = L.understorey(S, rng)
check(len(uxy) > 0 and np.all(uxy[:, 1] - 3.0 >= L.UNDER[0] - 1e-6), f"understorey inside ({len(uxy)})")
check(len(L.curtain(S, rng, edge=0.5)[0]) < 0.7 * len(xy), "edge = 0.5: fewer clumps")

# clearance: a round crown 3 m of half width at all heights, 6 m tall model
prof = ([0.5, 2.0, 4.0, 5.5], [3.0, 3.0, 3.0, 3.0], [0.5, 2.0, 4.0, 5.5], [1.0, 1.0, 1.0, 1.0])
road = L.Road(pts, hw)
clear, n = road.near(np.array([200.0, 200.0]), np.array([6.0, 20.0]))
check(np.allclose(clear, [3.0, 17.0]) and np.allclose(n[:, 1], 1), "distance to the asphalt and direction")
r0 = L.reach(prof, (1.0, 1.0), 0.0, np.array([0.0, 1.0]), 5.0)       # plane A along x: only B reaches the road
r90 = L.reach(prof, (1.0, 1.0), np.pi / 2, np.array([0.0, 1.0]), 5.0)
check(abs(r0 - 1.0) < 1e-6 and abs(r90 - 3.0) < 1e-6, f"reach by plane: {r0:.2f}, {r90:.2f}")
check(L.reach(prof, (1.0, 1.0), np.pi / 2, np.array([0.0, 1.0]), 1.0) == 3.0 and
      L.reach(([6.0], [3.0], [6.0], [3.0]), (1.0, 1.0), 0.0, np.array([0.0, 1.0]), 5.0) == 0.0,
      "only the leaves below `over` count")
cl = np.array([3.0, 1.2, 0.3, 30.0])
nn = np.tile([0.0, 1.0], (4, 1))
h2, y2, k2 = L.fit_clearance(cl, nn, np.full(4, 6.0), np.full(4, np.pi / 2), [prof] * 4, np.full(4, 6.0), np.ones(4),
                             5.0)
check(list(k2) == [True, True, False, True], f"fit: kept {k2.astype(int)}")
check(abs(np.sin(y2[0])) < 1e-6 and h2[0] == 6.0, "fit: turned before lowering")
check(h2[1] < 6.0, f"fit: lowered ({h2[1]:.1f} m)")
for t in range(4):
    if k2[t]:
        check(L.reach(prof, (h2[t] / 6.0, h2[t] / 6.0), y2[t], nn[t], 5.0) <= cl[t] - L.CLEAR + 1e-9, f"tree {t} clear")

# signs: the view in front of a sign is free, behind it not
p = np.array([[200.0, 4.0]]); f = np.array([[-1.0, 0.0]])                 # faces the traffic coming from the west
m = L.sign_free((p, f), np.array([150.0, 190.0, 230.0, 300.0]), np.array([5.0, 5.0, 5.0, 5.0]))
check(list(m) == [True, True, False, False], f"sign view {m.astype(int)}")
check(L.settings(None) is None and L.settings({})["over"] == 5.0 and L.settings(dict(over=None))["over"] is None,
      "settings")
check(L.edge_kind("pino") == "pinar" and L.edge_kind("encina") == "mediterraneo" and L.edge_kind("xx") == "atlantico",
      "edge kinds")


# branch tunnel: wood on both sides for x 100-400; the data closes over the road (16 m) for x 250-350 and has a gap
# over it elsewhere; the photo sees crowns over the asphalt for x 230-400 (x 350-400: a clearing the data sees clear);
# the data is 4 m north of the photo
def truth(x, y):
    wood = (x > 100) & (x < 400) & (np.abs(y) < 40)
    gap = (np.abs(y) < 3.5) & ~((x > 250) & (x < 350))
    return np.where(wood & ~gap, 16.0, 0.0)


def height(x, y):
    return truth(np.asarray(x, float), np.asarray(y, float) - 4.0)


def photo(x, y):
    on = np.abs(y) < 3.0
    return np.where(on, ((x > 230) & (x < 400)) * 0.8, ((x > 100) & (x < 400)) * 0.9)


def wood_cover(x, y):
    return ((np.abs(y) > 3) & (x > 100) & (x < 400)).astype(float) * 0.9


roads = [(pts, hw, np.ones(61, bool))]
lines = [(lambda r: (r[0], r[3], r[2]))(L.resample(pts, hw))]
steps = np.arange(-7.5, 7.6, 2.5)
sh, nst, moved, ds = L.align(lines, height, lambda x, y: np.zeros((len(x), 2)), steps)
check(moved >= 1 and np.all(np.abs(ds[:, 0]) < 1e-9) and np.all(np.abs(ds[:, 1] - 4.0) <= 1.5),
      f"data moved onto the road in {moved} of {nst} stretches ({ds.tolist()})")
R, data_m = L.roof_sides(roads, wood_cover, photo, 5.0, height, sh)
xs = R["x"][R["src"] == 1]
check(len(xs) > 0 and xs.min() > 240 and xs.max() < 360 and len(set(np.sign(R["ny"]).tolist())) == 2,
      f"covered from the data where it closes, both sides ({xs.min() if len(xs) else 0:.0f}-{xs.max() if len(xs) else 0:.0f} m)")
check(not np.any((R["x"] > 360) & (R["x"] < 400)), "clearing: photo and data disagree -> open")
check(np.all(R["both"]), "both halves covered")
R0, _ = L.roof_sides(roads, wood_cover, photo, 5.0, height, None)
check(np.any((R0["x"] > 360) & (R0["x"] < 400)), "(without moving the data, the clearing would be covered)")
Rp, _ = L.roof_sides(roads, wood_cover, photo, 5.0)
check(len(Rp["x"]) > 0 and np.all(Rp["src"] == 2) and Rp["x"].min() > 225 and Rp["x"].max() < 405,
      f"without data: from the photo where it sees crowns over the asphalt ({Rp['x'].min():.0f}-{Rp['x'].max():.0f} m)")
short = lambda x, y: np.where(np.abs(y) < 3.0, ((x > 230) & (x < 260)) * 0.8, wood_cover(x, y))   # noqa: E731
check(len(L.roof_sides(roads, wood_cover, short, 5.0)[0]["x"]) == 0, "without data: 30 m is too short")
check(len(L.roof_sides([(pts, hw, np.zeros(61, bool))], wood_cover, photo, 5.0, height, sh)[0]["x"]) == 0,
      "no roof on bridges or in tunnels")
Rf, _ = L.roof_sides(roads, wood_cover, photo, 5.0, height, sh, free=lambda x, y: np.abs(x - 300) < 30)
check(not np.any(np.abs(Rf["x"] - 300) < 26), "nothing in the free places (junctions, signs, FREE_HOOKS)")
C = L.roof_cards(R, np.random.default_rng(1), 5.0)
q = C["quad"]
u, v = np.meshgrid(np.linspace(0, 1, 11), np.linspace(0, 1, 11))
u, v = u.ravel()[None, :, None], v.ravel()[None, :, None]
pt = (1 - u) * (1 - v) * q[:, None, 0] + u * (1 - v) * q[:, None, 1] + u * v * q[:, None, 2] + (1 - u) * v * q[:, None, 3]
over_road = np.abs(pt[..., 1]) < 3.0 + L.CLEAR
low = pt[..., 2][over_road].min() if over_road.any() else 99
check(len(q) > 0 and low >= 5.0 + L.ROOF_MARGIN - 1e-6, f"roof: {len(q)} cards, lowest leaf over the asphalt {low:.2f} m")
vert = q[C["kind"] == 0]
inner = vert[:, 1, 1] * -np.sign(vert[:, 0, 1])               # how far past the centreline each card reaches
check(np.all(inner > -1.5) and np.median(inner) > 0.3, f"cards reach the middle when both halves are covered "
      f"(median {np.median(inner):.2f} m past it)")
fx = np.sort(C["foot"][C["foot"][:, 1] > 0, 0])
gaps = np.diff(fx)
check(len(gaps) > 5 and gaps.std() > 1.0 and abs(gaps.mean() - L.ROOF_STEP) < 2.5,
      f"branches at irregular spacing (mean {gaps.mean():.1f} m, sd {gaps.std():.1f} m)")
check(len(L.roof_cards(R, np.random.default_rng(1), 5.0, density=0.0)["quad"]) == 0, "roof = 0: no cards")
check(L.settings({})["roof"] == 1.0 and L.settings(dict(roof=0))["roof"] == 0.0, "settings: roof")


# anchored on trees: only where a tree holds the branch, starting at it, never above its crown
def anchor(e, nv, t):
    ok = e[:, 0] < 300                                         # trees only along x < 300
    cap = np.where(e[:, 0] < 270, 11.0, 7.0)                   # 270-300: trees too low for a card of 2.5 m
    return ok, np.full(len(e), 4.0), cap, np.arange(len(e))


Ca = L.roof_cards(R, np.random.default_rng(1), 5.0, anchor=anchor)
qa, fa = Ca["quad"], Ca["foot"][Ca["branch"]]
check(len(qa) > 0 and fa[:, 0].max() < 270, f"anchored: branches only where a tree holds them "
      f"({len(Ca['foot'])} of {len(C['foot'])}, x up to {fa[:, 0].max():.0f} m)")
check(qa[..., 2].max() <= 11.0 + 1e-6, f"anchored: no card above the crown of its tree ({qa[..., 2].max():.2f} m)")
va = qa[Ca["kind"] == 0]
d_out = np.abs(va[:, 0, 1]) - 3.0
check(np.all(np.abs(d_out - 4.0) < 2.0), "anchored: the vertical card starts at its tree")
pa = (1 - u) * (1 - v) * qa[:, None, 0] + u * (1 - v) * qa[:, None, 1] + u * v * qa[:, None, 2] + (1 - u) * v * qa[:, None, 3]
ora = np.abs(pa[..., 1]) < 3.0 + L.CLEAR
check(pa[..., 2][ora].min() >= 5.0 + L.ROOF_MARGIN - 1e-6, "anchored: lowest leaf over the asphalt still over + 0.5 m")


def check_map(mid):
    """The trees of a built map: lush 2 (edge trees) >= 2.5 m; no leaf below `over` within CLEAR of the asphalt."""
    sys.argv += ["--map", mid] if "--map" not in sys.argv else []
    import json
    import mapcfg as M
    import widthmap
    inst = np.load(M.BUILD / "trees" / "instances.npz", allow_pickle=True)
    if "lush" not in inst.files:
        check(False, f"{mid}: instances.npz without the field lush (TREE_LUSH = None?)")
        return
    net = M.network()
    HW = {"primary": 4.25, "secondary": 3.0, "tertiary": 2.9}
    P = np.vstack([np.array(s["pts"]) for s in net["strokes"]])
    H = np.concatenate([widthmap.halfwidths(s["ref"], s["pts"], HW.get(s["cls"], 3.0)) for s in net["strokes"]])
    road = L.Road(P, H)
    x, y, lu = inst["x"], inst["y"], inst["lush"]
    clear, n = road.near(x, y)
    check(np.all(clear[lu == 2] >= L.EDGE_TREES[0] - 0.05), f"{mid}: edge trees >= 2.5 m from the asphalt "
          f"(min {clear[lu == 2].min() if (lu == 2).any() else float('nan'):.2f})")
    check(np.all(clear[lu == 1] > L.CLEAR), f"{mid}: clumps off the asphalt")
    nodes = np.array([(d["x"], d["y"]) for d in net["nodes"]
                      if any(d["id"] in s["ends"] for s in net["strokes"])]).reshape(-1, 2)
    if len(nodes):
        from scipy.spatial import cKDTree
        dj = cKDTree(nodes).query(np.column_stack([x, y]))[0]
        check(not np.any((lu > 0) & (dj < L.JUNCTION)), f"{mid}: nothing of the leafy edges at junctions")
    print(f"  {mid}: {int((lu == 1).sum())} clumps, {int((lu == 2).sum())} edge trees, {len(x)} sprites; "
          f"cfg over {json.dumps(getattr(M.C, 'TREE_LUSH', {}))}")


if "--map" in sys.argv:
    check_map(sys.argv[sys.argv.index("--map") + 1])
print("ALL OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
