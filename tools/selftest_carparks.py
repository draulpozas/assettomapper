"""Checks the car parks off the road and the painted bays (car_parks.py) on invented roads, without building a track (a few seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_carparks.py [--png <file>]
  1. the way in: by the ways of OSM, straight from a road that is next to it, and none (left out); not through a house;
  2. the ground: it covers the car park, reaches the edge of the road at its height, keeps off the asphalt of the others and off the
     houses, has no holes, faces up, is not steep, and the terrain is under it;
  3. the bays: those of OSM, in rows along the aisles and with invented aisles; none over another, over a lane or outside;
  4. no paint on gravel, and none with bays=False.
--png draws the plan of the car parks.
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

import numpy as np
from scipy.spatial import cKDTree

PNG = sys.argv[sys.argv.index("--png") + 1] if "--png" in sys.argv else None
sys.argv = [sys.argv[0], "--map", "testbed"]          # any map: only its window is read

import car_parks as cp                                # noqa: E402
from build_track import terrain_sampler               # noqa: E402

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def ground(x, y):
    """Terrain that climbs to the north, with bumps."""
    return 100 + 0.05 * np.asarray(y, float) + 0.4 * np.sin(np.asarray(x, float) / 3) * np.cos(np.asarray(y, float) / 4)


def road(ref, a, b, hw=3.0):
    a, b = np.asarray(a, float), np.asarray(b, float)
    n = int(np.linalg.norm(b - a) / 2) + 1
    xy = np.linspace(a, b, n)
    t = np.tile((b - a) / np.linalg.norm(b - a), (n, 1))
    s = np.linalg.norm(xy - a, axis=1)
    z = 100 + 0.05 * xy[:, 1]
    return SimpleNamespace(ref=ref, xy=xy, s=s, t=t, left=np.column_stack([-t[:, 1], t[:, 0]]), z=z, hw=hw, hwv=np.full(n, hw),
                           tree=cKDTree(xy), keep=np.ones(n, bool), free=np.zeros(n, int), no_verge=np.zeros(n, bool), splits={},
                           no_rail=np.zeros(n, bool), edge_z=lambda i, side: z[i] - 0.05)


R = lambda x0, y0, x1, y1: np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], float)       # noqa: E731
W = lambda *p, **tg: (np.array(p, float), dict(highway="service", **tg))                    # noqa: E731
P = lambda ring, **tg: dict(ring=ring, tags=dict(amenity="parking", **tg))                  # noqa: E731
strokes = [road("A", (20, 100), (480, 100)), road("B", (250, 100), (250, 400))]
parks = dict(
    aisles=P(R(50, 150, 118, 184)),
    plain=P(np.array([(290, 156), (338, 160), (335, 196), (288, 190)], float)),
    gravel=P(R(180, 200, 215, 225), surface="gravel"),
    beside=P(R(380, 106, 420, 122)),
    drawn=P(R(150, 130, 190, 150)),
    lost=P(R(400, 300, 440, 330)),
    shut=P(R(300, 250, 330, 280)),
)
spaces = [(R(x, 143, x + 2.5, 148), {}) for x in np.arange(155, 185, 2.5)] + [(R(155, 131, 185, 136), dict(capacity="12"))]
ways = [W((75, 100), (75, 159), (75, 175)), W((75, 159), (54, 159), (54, 175), (75, 175), (114, 175), (114, 159), (75, 159), service="parking_aisle"),
        W((250, 172), (290, 174)), W((250, 212), (212, 212)), W((152.5, 100), (152.5, 139.5), (187, 139.5)), W((250, 265), (302, 265))]
houses = [R(88, 146, 100, 156), R(270, 255, 280, 275), R(60, 120, 71, 135)]


def tiles_of(res):
    out = []
    for tx in (0, 250):
        for ty in (0, 250):
            X, Y = np.meshgrid(tx + np.arange(0, 250 + res / 2, res), ty + np.arange(0, 250 + res / 2, res))
            out.append((float(tx), float(ty), res, X, Y, ground(X, Y)))
    return out


def outer(T):
    """Edges of only one triangle."""
    e = np.sort(np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
    u, n = np.unique(e, axis=0, return_counts=True)
    return u[n == 1], n.max()


for res in (2.5, 5.0):
    print(f"terrain every {res} m")
    park = cp.CarParks(strokes, data=(list(parks.values()), spaces, ways), buildings=houses)
    tiles = tiles_of(res)
    got, _ = park.meshes(tiles, terrain_sampler(tiles))
    lots = {k: next((q for q in park.lots if q["ring"] is p["ring"]), None) for k, p in parks.items()}
    check(all(lots[k] for k in ("aisles", "plain", "gravel", "beside", "drawn")), "the five with a way in are made")
    check(lots["lost"] is None and lots["shut"] is None and sum(park.why.values()) == 2, f"the other two are left out: {park.summary()}")
    tz = terrain_sampler(tiles)
    for name, lot in lots.items():
        if lot is None:
            continue
        Q, T = lot["mesh"]
        c = Q[T].mean(1)
        a, b, d = (Q[T[:, i], :2] for i in range(3))
        area = 0.5 * ((b - a)[:, 0] * (d - a)[:, 1] - (b - a)[:, 1] * (d - a)[:, 0])
        g = R(*lot["ring"].min(0), *lot["ring"].max(0))
        X, Y = np.meshgrid(np.arange(g[0, 0], g[1, 0], 0.7), np.arange(g[0, 1], g[2, 1], 0.7))
        q = np.column_stack([X.ravel(), Y.ravel()])
        want = cp._closed(lot["ring"]).contains_points(q)
        for h in houses:
            want &= cp._signed(h, q) > 1.0
        q = q[want & (cp._signed(lot["ring"], q) < -0.6)]
        full = np.isfinite(cp.height_on(Q, T, q)).mean()
        check(full > 0.999 and (area > 0).all(), f"{name}: {area.sum():.0f} m², covers its outline ({full * 100:.1f} %) facing up")
        roads = [r.gap(np.vstack([Q[:, :2], c[:, :2]]))[0].min() for r in park.roads]
        joined = {w[2] for w in lot["ways"]}
        check(all(abs(v - cp.EDGE) < 0.05 if k in joined else v >= cp.CLEAR - 0.1 for k, v in enumerate(roads)),
              f"{name}: up to the asphalt of its road ({min(roads):.2f} m), not on it")
        check(min(cp._signed(h, np.vstack([Q[:, :2], c[:, :2]])).min() for h in houses) > 0.25, f"{name}: off the houses")
        e, most = outer(T)
        rim = np.vstack(lot["outline"])
        far = cKDTree(cp._dense(rim[:1], 1) if len(rim) < 2 else np.vstack([cp._dense(o, 0.2, closed=True) for o in lot["outline"]])).query(Q[e].mean(1)[:, :2])[0].max()
        check(most == 2 and far < 0.3, f"{name}: no holes (open edges at {far:.2f} m from the outline)")
        gap = park.roads[lot["ways"][0][2]].gap(Q[:, :2])[0]
        k = gap < 0.1
        y = Q[k, 1] if lot["ways"][0][2] == 1 else 100.0     # the A is level, the B climbs
        dz = np.abs(Q[k, 2] - (100 + 0.05 * y - 0.05 - cp.DROP))
        check(k.sum() >= 3 and dz.max() < 0.03, f"{name}: at the height of the edge of the road ({dz.max():.3f} m)")
        check(lot["grade"] < 0.12, f"{name}: 95 % of it under {lot['grade'] * 100:.0f} % of slope")
        pts = np.vstack([Q, c])
        over = pts[:, 2] - tz(pts[:, 0], pts[:, 1])
        over = over[np.min([r.gap(pts[:, :2])[0] for r in park.roads], axis=0) > 2.0]
        check(over.min() > 0.02, f"{name}: terrain under it ({over.min():.2f} m at least)")
        check(park.drop(*lot["ring"].mean(0)), f"{name}: no trees")
    check(len(park.areas()) == len(park.lots) and all(a["path"].contains_point(q["ring"].mean(0)) for a, q in zip(park.areas(), park.lots)), "no rocks")
    check(strokes[1].no_rail[:5].sum() == 0 and strokes[1].no_rail[36] and not strokes[1].no_rail[70], "no guardrail at the ways in, only there")
    for e, n, z in park.edges():
        if not (np.isfinite(z).all() and np.abs(np.linalg.norm(n, axis=1) - 1).max() < 1e-6 and min(r.gap(e)[0].min() for r in park.roads) > 0.9):
            check(False, "strip of earth around a car park")

print("bays")
lines = {}
for name, lot in lots.items():
    if lot is None:
        continue
    can = lambda p, lot=lot: park._f(lot, p) < -0.15                                        # noqa: E731
    lines[name] = park.rows(lot["ring"], can, [w[0] for w in lot["ways"]], None)
n = {k: sum(c for c, _ in v) for k, v in lines.items()}
check(n["drawn"] == 24, f"drawn in OSM: {n['drawn']} of 24")
check(n["aisles"] >= 60, f"along the aisles of OSM: {n['aisles']} in 68 x 34 m")
check(n["plain"] >= 45, f"with invented aisles: {n['plain']} in 1650 m²")
check(n["beside"] >= 14, f"next to the road: {n['beside']} in 40 x 16 m")
for name in ("aisles", "plain", "beside"):
    q = np.vstack([np.linspace(a, b, 30) for _, r in lines[name] for a, b in r])
    lot = lots[name]
    check((cp._signed(lot["ring"], q) < 0.05).all() and np.isfinite(cp.height_on(*lot["mesh"], q)).all(), f"{name}: inside, on the ground")
    lanes = [w[0] for w in lot["ways"]] + park._lanes(lot["ring"], cp._closed(lot["ring"]))[0]
    d = cKDTree(np.vstack([cp._dense(w, 0.2) for w in lanes])).query(q)[0].min()
    check(d > cp.AISLE_FREE - 0.1, f"{name}: no line on a lane ({d:.1f} m from its middle)")
    mids = np.array([(r[k][0] + r[k][1] + r[k + 1][0] + r[k + 1][1]) / 4 for c, r in lines[name] for k in range(c)])
    d = cKDTree(mids).query(mids, k=2)[0][:, 1].min()
    check(d > 2.1, f"{name}: no bay over another (centres {d:.2f} m apart at least)")
paint = park.paint()
check(park.nbays == sum(v for k, v in n.items() if k != "gravel"), f"painted: {park.nbays}, none on the gravel")
Q = np.vstack([p for p, _, _ in paint])
up = np.concatenate([np.cross(p[t[:, 1], :2] - p[t[:, 0], :2], p[t[:, 2], :2] - p[t[:, 0], :2]) if np.__version__ < "2"
                     else (lambda a, b: a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])(p[t[:, 1], :2] - p[t[:, 0], :2], p[t[:, 2], :2] - p[t[:, 0], :2])
                     for p, _, t in paint])
check((up > 0).all(), "the paint faces up")
over = np.concatenate([Q[:, 2] - np.nanmax([cp.height_on(*lot["mesh"], Q[:, :2]) for lot in park.lots], axis=0)])
check(over.min() > 0.004 and over.max() < 0.02, f"and lies {over.min() * 1000:.0f} to {over.max() * 1000:.0f} mm over the ground")
cp.BAYS = False
check(not park.paint(), "bays=False: none")

if PNG:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    f, axs = plt.subplots(2, 3, figsize=(15, 9))
    for ax, (name, lot) in zip(axs.ravel(), ((k, v) for k, v in lots.items() if v)):
        p, t = lot["mesh"]
        ax.triplot(p[:, 0], p[:, 1], t, lw=0.3, color="#999")
        for st in strokes:
            ax.fill_between(st.xy[:, 0], st.xy[:, 1] - 3, st.xy[:, 1] + 3, color="#555") if st.ref == "A" else ax.axvspan(247, 253, color="#555")
        for h in houses:
            ax.fill(*h.T, color="#c86")
        for _, r in lines[name]:
            for a, b in r:
                ax.plot([a[0], b[0]], [a[1], b[1]], "b-", lw=1)
        for w in lot["ways"]:
            ax.plot(*w[0].T, "r--", lw=0.6)
        ax.set_xlim(p[:, 0].min() - 5, p[:, 0].max() + 5); ax.set_ylim(p[:, 1].min() - 5, p[:, 1].max() + 5)
        ax.set_aspect("equal"); ax.set_title(f"{name}: {n[name]}")
    f.savefig(PNG, dpi=70)

print("OK" if not bad else f"{bad} FAILED")
sys.exit(bool(bad))
