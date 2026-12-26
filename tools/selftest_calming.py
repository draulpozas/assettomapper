"""Checks the speed humps, the transverse rumble strips and the rumble edge line (calming.py) on invented roads, with no build
(a few seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_calming.py
  1. each kind has its height and length, the mesh has rows on its ramps and follows its shape, and the edge does not move;
  2. a car at 30 km/h over a hump or a table does not take off (vertical acceleration under 1 g);
  3. one on a junction moves away from it, one with no room is left out, and so are the repeated ones and those of other streets;
  4. the options: humps, strips, height, add, remove, None, and wrong values;
  5. the kink check does not see them;
  6. signs: one before the first of a series, in each direction, and its piece is in the atlas;
  7. rumble edge line: only with a shoulder, outside towns and away from junctions; over the painted line and the asphalt;
  8. the AI line does not take it for road.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from scipy.spatial import cKDTree

sys.argv = [sys.argv[0], "--map", "testbed"]          # for the imports and its window: nothing of the map is read or written

import calming as ca                                  # noqa: E402
import layouts as lay                                 # noqa: E402
import mapcfg as M                                    # noqa: E402
import markings as mk                                 # noqa: E402
import sign_art as art                                # noqa: E402
import surface as S                                   # noqa: E402

bad = 0
SEC = dict(hw=4.25, edge_line=3.50)
O = np.array([M.WIN["x0"], M.WIN["y0"]], float)


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def road(L=1000.0, hw=4.25, cls="primary", y=0.0, ref="N-1"):
    s = np.arange(0, L + 1, 2.0); n = len(s)
    xy = np.column_stack([s, np.full(n, y)])
    no = lambda: {1: np.zeros(n, bool), -1: np.zeros(n, bool)}               # noqa: E731
    return SimpleNamespace(id=1, ref=ref, cls=cls, ends=[0, 1], ring=False, s=s, xy=xy, t=np.tile([1.0, 0.0], (n, 1)),
                           left=np.tile([0.0, 1.0], (n, 1)), hw=hw, hwv=np.full(n, hw), q=np.ones(n), keep=np.ones(n, bool), free=np.zeros(n, int),
                           verge_skip=no(), verge_sunk=no(), splits={}, tree=cKDTree(xy), surf_lv=np.zeros(n), surf_holes=np.zeros((0, 4)),
                           surf_rng_seed=1, surf_fade=np.zeros(n), zover=None, calm=[])


def grid(st):
    """The mesh of a flat road, as build_track.road_grid."""
    offs = S.columns(st.hw)
    sf = np.interp(S.mesh_rows(st, st.s), np.arange(len(st.s)), st.s)
    P = np.zeros((len(sf), len(offs), 3))
    P[..., 0] = sf[:, None]; P[..., 2] = -offs[None, :]
    P[..., 1] = S.displacement(st, sf, offs, np.zeros(len(sf)))
    return sf, offs, P, np.zeros(len(sf))


def put(st, items, nodes=(), **kw):
    return ca.place([st], [(x, st.xy[0, 1] + dy, k) for x, dy, k in items], list(nodes), **kw)


print("1. shape and mesh")
for kind, h, length in (("hump", 0.06, 4.0), ("bump", 0.05, 0.9), ("table", 0.10, 9.0), ("cushion", 0.065, 3.5), ("rumble_strip", 0.01, 6.5)):
    st = road(); put(st, [(500.3, 0.0, kind)])
    sf, offs, P, _ = grid(st)
    Z = P[..., 1]; on = sf[(Z > 1e-4).any(1)]
    fine = np.arange(490, 511, 0.01)
    lane = int(np.argmin(np.abs(offs - (st.hw / 2 + 0.8))))
    true = ca.relief(st, fine, offs)[:, lane]
    err = np.abs(np.interp(fine, sf, Z[:, lane]) - true).max()
    check(abs(Z.max() - h) < 1e-3 and length - 1.0 < np.ptp(on) < length and err < 0.1 * h,
          f"{kind}: {Z.max() * 100:.1f} cm high, {np.ptp(on):.1f} m long, the mesh strays {err * 1000:.1f} mm from it")
    check(np.abs(Z[:, [0, -1]]).max() == 0 and np.diff(sf).min() > 0.019, "   its edges do not move, no rows on top of each other")
st = road(); before = S.mesh_rows(st, st.s)
check(np.array_equal(before, np.arange(0, len(st.s) - 1 + 1e-9, 0.5)), "a road without them keeps its usual rows")

print("2. comfort at 30 km/h")
for kind in ("hump", "table"):
    st = road(); put(st, [(500, 0, kind)])
    x = np.arange(490, 510, 0.05)
    acc = np.gradient(np.gradient(ca.relief(st, x, [st.hw / 2])[:, 0], x), x) * (30 / 3.6) ** 2
    check(np.abs(acc).max() < 9.81, f"{kind}: {np.abs(acc).max():.1f} m/s2 following its shape")

print("3. where they go")
st = road(); n = put(st, [(503, 0, "hump")], nodes=[(500, 0)])
check(n["placed"] == 1 and abs(st.calm[0]["s"] - 500) >= 2 + ca.NODE_CLEAR - 0.01, f"moved {abs(st.calm[0]['s'] - 503):.0f} m from a junction")
st = road(); st.verge_skip[1][(st.s > 490) & (st.s < 540)] = True; n = put(st, [(500, 0, "table")])
check(n["placed"] == 1 and st.calm[0]["s"] + 4.5 < 490, "moved out of the rows with other asphalt beside them")
st = road(); st.keep[:] = False; n = put(st, [(500, 0, "hump")])
check(n["junction"] == 1 and not st.calm, "left out where there is no room")
st = road(); n = put(st, [(500, 0, "cushion"), (501, 1.8, "cushion"), (700, 9, "hump"), (2, 0, "hump")])
check((n["placed"], n["same"], n["off"]) == (2, 1, 1), f"one per lane is one; another street is not this one {n}")
st = road(); put(st, [(500, 0, "hump"), (507, 0, "table")])
check(len(st.calm) == 2 and np.diff([c["s"] for c in st.calm])[0] > 6.5, "two in a row do not overlap")

print("4. options and data")
with tempfile.TemporaryDirectory() as tmp:
    M.OSM_CALMING = Path(tmp) / "traffic_calming.json"
    T = M.to_lonlat()

    def ll(x, y):
        lon, lat = T.transform(x + O[0], y + O[1])
        return dict(lat=float(lat), lon=float(lon))
    M.OSM_CALMING.write_text(json.dumps(dict(elements=[
        dict(type="node", id=1, tags=dict(traffic_calming="hump"), **ll(300, 0)),
        dict(type="way", id=2, tags=dict(traffic_calming="table", highway="residential"), geometry=[ll(400, 0), ll(410, 0)]),
        dict(type="node", id=3, tags=dict(traffic_calming="rumble_strip"), **ll(600, 0)),
        dict(type="node", id=4, tags=dict(traffic_calming="choker"), **ll(700, 0))])), encoding="utf-8")

    def run(cfg):
        M.C.TRAFFIC_CALMING = cfg
        st = road()
        ca.prepare([st], {}, lambda *_: None, download=False)
        return st, [(c["kind"], round(c["s"])) for c in st.calm]
    check(run({})[1] == [("hump", 300), ("table", 405), ("rumble_strip", 600)], "nodes, the middle of a way, and nothing else")
    check(run(None)[1] == [] and run(dict(humps=False))[1] == [("rumble_strip", 600)] and len(run(dict(strips=False))[1]) == 2, "off, and each on its own")
    check(run(dict(remove=[tuple(O + (302, 3))], add=[dict(at=tuple(O + (800, 1)), kind="bump")]))[1]
          == [("table", 405), ("rumble_strip", 600), ("bump", 800)], "remove and add")
    st, _ = run(dict(height=0.5))
    check([round(c["h"], 4) for c in st.calm] == [0.03, 0.05, 0.01], "height: the humps, not the strips")
    for cfg in (dict(height=0), dict(height="high"), dict(add=[dict(at=(0, 0), kind="wall")])):
        try:
            run(cfg); check(False, f"{cfg} accepted")
        except SystemExit:
            check(True, f"{cfg} refused")
M.C.TRAFFIC_CALMING = {}

print("5. the kink check")
import build_track as bt                              # noqa: E402
st = road(); put(st, [(500, 0, "table"), (600, 0, "bump")]); st.z = np.zeros(len(st.s))
log = []; old, bt.log = bt.log, lambda *a: log.append(" ".join(map(str, a)))
bt.surface_kinks([st]); bt.log = old
check(len(log) == 1 and "none" in log[0], log[0])

print("6. signs")
st = road(); put(st, [(400, 0, "hump"), (480, 0, "table"), (800, 0, "rumble_strip")])
got = sorted((x["key"], x["dir"], int(st.s[x["i"]])) for x in ca.signs([st], lambda *_: None))
check(got == [("hump", -1, 530), ("hump", 1, 350)], f"one per series and direction, none for a rumble strip {got}")
A = art.draw_atlas(["hump:es", "narrow:es"])
check(A.uv("hump:es").tolist() != A.uv("narrow:es").tolist(), "its piece in the atlas")
cells = mk.marks_atlas(np.random.default_rng(1))[1]
kinds = [len(ca.paint(s_, [grid(s_)], mk.rect_world, cells)) for k in ca.KINDS for s_ in [road()] if put(s_, [(500, 0, k)])]
check(kinds == [2, 2, 2, 2, 10], f"paint on both lanes of each kind {kinds}")

print("7. rumble edge line")
auto = dict(roads="auto", min_shoulder=0.6)
st = road(); n = len(st.s); town = np.full(n, "", object); town[(st.s >= 200) & (st.s <= 300)] = "Villa"
st.verge_skip[1][(st.s >= 600) & (st.s <= 620)] = True
paint = np.ones(n, bool)
a, b = (ca.edge_rows(st, side, SEC, town, auto, paint) for side in (1, -1))
check(not a[(st.s >= 200) & (st.s <= 300)].any() and a[(st.s < 200) | ((st.s > 302) & (st.s < 588))].all(), "not in the town")
check(not a[(st.s >= 591) & (st.s <= 629)].any() and b[(st.s > 302)].all(), "open at the junction, on its side only")
none = lambda st, sec=SEC, cfg=auto, p=paint: not ca.edge_rows(st, 1, sec, np.full(n, "", object), cfg, p).any()          # noqa: E731
sec2 = dict(hw=3.0, edge_line=2.85)
check(none(road(cls="secondary", hw=3.0), sec2) and none(road(hw=3.0)) and none(road(), p=~paint), "not on a secondary road, a narrow one or without a painted line")
check(not none(road(cls="secondary", hw=3.0, ref="M-1"), sec2, dict(roads=["M-1"], min_shoulder=0.6)), "on the roads of the list, whatever their class")
st = road(); put(st, [(500, 0, "rumble_strip")]); g = grid(st)
ok = ca.edge_rows(st, -1, SEC, np.full(n, "", object), auto, paint)
parts = ca.edge_meshes(st, [g], -1, ok, SEC)
p = np.vstack([q[0] for q in parts])
check(abs(-p[:, 2].min() + 3.375) < 0.01 and abs(-p[:, 2].max() + 3.625) < 0.01, f"over the line at 3.5 m of the centre ({p[:, 2].min():.3f} to {p[:, 2].max():.3f})")
road_z = np.array([[np.interp(-q[2], g[1], g[2][np.argmin(np.abs(g[0] - q[0])), :, 1]) for q in p]])
check(np.abs(p[:, 1] - road_z - ca.LIFT).max() < 1e-6, "8 mm over the asphalt everywhere, also on a transverse strip")
check(all(np.ptp(q[0][:, 0]) <= 150.01 for q in parts) and abs(sum(np.ptp(q[1][:, 1]) for q in parts) - 1000) < 1, "in pieces of 150 m without gaps")

print("8. AI line")
from meshutil import strip_tris                       # noqa: E402
ox, oy = M.WIN["w"] / 2, M.WIN["h"] / 2
local = lambda P: np.column_stack([P[:, 0] + ox, oy - P[:, 2], P[:, 1]])      # noqa: E731
R = local(g[2].reshape(-1, 3))[strip_tris(len(g[0]), len(g[1]))]
E = np.concatenate([local(q[0])[q[2]] for q in parts])
near = lambda T: T[(np.abs(T[:, :, 0].mean(1) - ox - 300) < 30)]             # noqa: E731
cover = ca.ai_cover(near(R), near(E))
at = lambda lat: cover.height(np.array([ox + 300.4, oy + lat]), 0.0)          # noqa: E731
check(np.isnan(at(-3.5)) and np.isnan(at(-3.34)) and not np.isnan(at(-3.2)) and not np.isnan(at(-3.8)), "no road on it or beside it, road on both sides")
check(all(not np.isnan(at(-4.25 / 2 + e)) for e in (0, 0.6, -0.6, 0.9, -0.9)), "the rays from the centre of the lane are free")
check(len(lay.road_triangles([], np.zeros((1, 2)))) == 0, "a map without it")

print("\nALL OK" if not bad else f"\n{bad} FAILED")
sys.exit(bool(bad))
