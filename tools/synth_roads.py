"""Invented roads (SYNTH_ROADS in the config) added to the OSM data of the map, to test specific cases on real
terrain (junction test maps): each road is drawn as one more OSM way, with its tags (highway, ref,
junction=roundabout, bridge, layer, oneway), so all the code treats it like a real one.

Usage:  .venv\\Scripts\\python.exe tools\\synth_roads.py [--map <id>]   (network.py runs it by itself when needed)
Input: data/osm/osm.json (the real download, left untouched) and SYNTH_ROADS in the config:
    SYNTH_ROADS = dict(
        roads={name: dict(pts=[(x, y) UTM, ...], ref="CT-1", highway="tertiary", smooth=True,
                          bridge=[((x, y) UTM, length m), ...],      # stretches on a bridge (bridge=yes, layer=1)
                          auto=[i, ...])},     # stretches pts[i] -> pts[i+1] routed over the terrain (see _route)
        rings={name: dict(c=(x, y) UTM, r=25.0, ref="CT-R", highway="tertiary")},   # roundabout (counter-clockwise)
    )
Output: data/osm/osm_synth.json = osm.json + the invented ways (negative ids). mapcfg.OSM points to it.
Joins: the end of a road closer than SNAP m to another one (invented or real) is moved onto it and that vertex is
inserted in both (junction); two invented roads that cross in plan without a bridge form an X junction.
"""
from __future__ import annotations

import json

import numpy as np

import mapcfg as M

SNAP = 12.0
STEP = 4.0


_DEM = None


def _route(a, b, gmax=0.08):
    """Least-cost path between a and b (local) over the DEM at 10 m, with 16 neighbours: length x (1 + (slope /
    gmax)^4), as a mountain road would be laid out (it follows the contour lines and looks for the saddles)."""
    global _DEM
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    if _DEM is None:
        meta = json.loads(M.DEM_META.read_text())
        _DEM = (np.load(M.DEM_NPY)[::2, ::2], meta["x0"] - M.WIN["x0"], meta["y0"] - M.WIN["y0"], meta["res"] * 2)
    Z, ox, oy, r = _DEM
    lo = np.minimum(a, b) - 500; hi = np.maximum(a, b) + 500
    c0, c1 = [int(np.clip((v - ox) / r, 0, Z.shape[1] - 1)) for v in (lo[0], hi[0])]
    r0, r1 = [int(np.clip((v - oy) / r, 0, Z.shape[0] - 1)) for v in (lo[1], hi[1])]
    z = Z[r0:r1 + 1, c0:c1 + 1].astype(float)
    ny, nx = z.shape
    idx = np.arange(ny * nx).reshape(ny, nx)
    I, J, W_ = [], [], []
    for dy, dx in [(0, 1), (1, 0), (1, 1), (1, -1), (1, 2), (2, 1), (1, -2), (2, -1)]:
        ys, ye = 0, ny - dy
        xs, xe = max(0, -dx), nx - max(0, dx)
        A = idx[ys:ye, xs:xe]; B = idx[ys + dy:ye + dy, xs + dx:xe + dx]
        h = r * np.hypot(dx, dy)
        g = np.abs(z[ys + dy:ye + dy, xs + dx:xe + dx] - z[ys:ye, xs:xe]) / h
        w = h * (1 + (g / gmax) ** 4)
        I += [A.ravel(), B.ravel()]; J += [B.ravel(), A.ravel()]; W_ += [w.ravel(), w.ravel()]
    G = coo_matrix((np.concatenate(W_), (np.concatenate(I), np.concatenate(J))), shape=(ny * nx, ny * nx)).tocsr()
    cell = lambda q: (int(round((q[1] - oy) / r)) - r0, int(round((q[0] - ox) / r)) - c0)
    sa, sb = cell(a), cell(b)
    _, pred = dijkstra(G, indices=idx[sa], return_predecessors=True)
    path, k = [], idx[sb]
    while k >= 0 and k != idx[sa]:
        path.append(k); k = pred[k]
    path = path[::-1]
    pts = np.array([[ox + (c0 + k % nx) * r, oy + (r0 + k // nx) * r] for k in path])
    return np.vstack([a, pts[1:-1], b]) if len(pts) > 2 else np.vstack([a, b])


def _rdp(q, tol):
    """Douglas-Peucker: the vertices needed to follow q within tol m."""
    keep = np.zeros(len(q), bool); keep[[0, -1]] = True
    st = [(0, len(q) - 1)]
    while st:
        i, j = st.pop()
        if j <= i + 1:
            continue
        ab = q[j] - q[i]; L = np.linalg.norm(ab) + 1e-9
        d = np.abs(ab[0] * (q[i + 1:j, 1] - q[i, 1]) - ab[1] * (q[i + 1:j, 0] - q[i, 0])) / L
        k = int(np.argmax(d))
        if d[k] > tol:
            keep[i + 1 + k] = True; st += [(i, i + 1 + k), (i + 1 + k, j)]
    return q[keep]


AUTO_TOL = 25.0      # m: average deviation allowed from the least-cost path (approximating spline)
AUTO_GAP = 40.0      # m: spacing of the control points taken from the routed stretch


def _trace(pts, auto):
    """Control points with the 'auto' stretches routed over the terrain: least-cost path approximated by a smoothing
    spline (deviation ~AUTO_TOL m, fixed ends), so that road bends come out and not the zigzag of the grid."""
    from scipy.interpolate import splev, splprep
    out = [pts[0]]
    for i in range(len(pts) - 1):
        if i in auto:
            q = _rdp(_route(pts[i], pts[i + 1]), 3.0)
            d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
            if len(q) >= 4 and d[-1] > 3 * AUTO_GAP:
                # uniform resampling, ends with a high weight
                u = np.linspace(0, d[-1], int(d[-1] / 10) + 1)
                q = np.column_stack([np.interp(u, d, q[:, 0]), np.interp(u, d, q[:, 1])])
                w = np.ones(len(q)); w[[0, -1]] = 100
                tck, _ = splprep(q.T, u=u / u[-1], w=w, s=len(q) * AUTO_TOL ** 2, k=3)
                n = max(2, int(d[-1] / AUTO_GAP))
                c = np.array(splev(np.linspace(0, 1, n + 1), tck)).T
                out += list(c[1:-1]) + [pts[i + 1]]
            else:
                out.append(pts[i + 1])
        else:
            out.append(pts[i + 1])
    return np.array(out)


def _spline(pts, smooth=True):
    p = np.asarray(pts, float)
    p = p[np.r_[True, np.linalg.norm(np.diff(p, axis=0), axis=1) > 0.5]]     # no repeated points
    if smooth and len(p) >= 3:
        from scipy.interpolate import splev, splprep
        d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        tck, _ = splprep(p.T, u=d / d[-1], s=0, k=min(3, len(p) - 1))
        n = max(8, int(d[-1] / 1.0))
        q = np.array(splev(np.linspace(0, 1, n), tck)).T
    else:
        q = p
    # resampling every STEP m (exact ends)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
    s = np.linspace(0, d[-1], max(2, int(round(d[-1] / STEP)) + 1))
    return np.column_stack([np.interp(s, d, q[:, 0]), np.interp(s, d, q[:, 1])])


def _project(poly, q):
    """Point of the polyline nearest to q: (distance, segment index, point)."""
    a, b = poly[:-1], poly[1:]; ab = b - a
    t = np.clip(((q - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
    c = a + t[:, None] * ab
    d = np.linalg.norm(c - q, axis=1); j = int(np.argmin(d))
    return float(d[j]), j, c[j]


def _insert(poly, j, c):
    """Inserts c in segment j (unless it already matches a vertex) and returns the polyline."""
    for k in (j, j + 1):
        if np.linalg.norm(poly[k] - c) < 0.05:
            poly[k] = c
            return poly
    return np.vstack([poly[:j + 1], c, poly[j + 1:]])


def _seg_cross(p, q):
    """Crossings in plan between two polylines: [(i, j, point)]."""
    out = []
    for i in range(len(p) - 1):
        a, b = p[i], p[i + 1]
        lo, hi = np.minimum(a, b) - 1e-9, np.maximum(a, b) + 1e-9
        cand = np.where((np.maximum(q[:-1], q[1:]) >= lo).all(1) & (np.minimum(q[:-1], q[1:]) <= hi).all(1))[0]
        for j in cand:
            c, d = q[j], q[j + 1]
            r, s = b - a, d - c
            den = r[0] * s[1] - r[1] * s[0]
            if abs(den) < 1e-12:
                continue
            t = ((c - a)[0] * s[1] - (c - a)[1] * s[0]) / den
            u = ((c - a)[0] * r[1] - (c - a)[1] * r[0]) / den
            if 1e-6 < t < 1 - 1e-6 and 1e-6 < u < 1 - 1e-6:
                out.append((i, int(j), a + t * r))
    return out


def terrain():
    """SYNTH_TERRAIN = dict(box=(x0, y0, x1, y1) UTM, smooth=40, regional=300, relief=0.5, margin=200): relief
    smoothed inside the box (so that the invented roads do not run on 50 m embankments over a real mountain that is
    too rugged). z' = R + relief·(S − R), with S the DEM smoothed at 'smooth' m and R at 'regional' m (it keeps the
    general slope and softens ravines and ridges); it blends with the original over 'margin' m. The real DEM is saved
    in mdt05_real.npy and the meta carries 'synth' with the parameters: it is redone only if they change."""
    spec = json.loads(json.dumps(getattr(M.C, "SYNTH_TERRAIN", None)))       # tuples -> lists, as in the meta
    meta = json.loads(M.DEM_META.read_text())
    real = M.DEM_NPY.with_name(M.DEM_NPY.stem + "_real.npy")
    if "synth" not in meta:                        # the current npy is the real one (just downloaded or never touched)
        if not spec:
            return
        np.save(real, np.load(M.DEM_NPY))
    if meta.get("synth") == spec:
        return
    from scipy.ndimage import gaussian_filter
    z = np.load(real).astype(np.float64)
    if spec:
        r = meta["res"]
        S = gaussian_filter(z, spec.get("smooth", 40) / r, mode="nearest")
        R = gaussian_filter(z, spec.get("regional", 300) / r, mode="nearest")
        zs = R + spec.get("relief", 0.5) * (S - R)
        x0, y0, x1, y1 = spec["box"]
        X = meta["x0"] + r * np.arange(z.shape[1]); Y = meta["y0"] + r * np.arange(z.shape[0])
        m = spec.get("margin", 200)
        wx = np.clip(np.minimum(X - x0, x1 - X) / m, 0, 1); wy = np.clip(np.minimum(Y - y0, y1 - Y) / m, 0, 1)
        w = np.minimum(wy[:, None], wx[None, :]); w = w * w * (3 - 2 * w)
        z = z + w * (zs - z)
        print(f"invented terrain: relief smoothed over {(x1 - x0) / 1000:.1f} x {(y1 - y0) / 1000:.1f} km")
    np.save(M.DEM_NPY, z.astype(np.float32))
    if spec:
        meta["synth"] = spec
    else:
        meta.pop("synth", None)
    M.DEM_META.write_text(json.dumps(meta))


def build(force=False):
    spec = getattr(M.C, "SYNTH_ROADS", None)
    if not spec:
        return None
    src, dst = M.OSM_REAL, M.OSM
    cfg = M.DIR / "config.py"
    if not force and dst.exists() and dst.stat().st_mtime > max(src.stat().st_mtime, cfg.stat().st_mtime, __import__("os").path.getmtime(__file__)):
        return dst
    d = json.loads(src.read_text(encoding="utf-8"))
    T = M.to_utm()
    o = np.array([M.WIN["x0"], M.WIN["y0"]])
    # real drivable roads (to join the ends of the invented ones to them)
    real = []
    for e in d["elements"]:
        t = e.get("tags", {})
        if e["type"] == "way" and "geometry" in e and t.get("highway") in (
                "primary", "secondary", "tertiary", "unclassified", "residential", "trunk", "motorway"):
            real.append(np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - o)
    ways = []          # dict(name, tags, pts (local))
    for name, r in spec.get("rings", {}).items():
        c = np.array(r["c"], float) - o
        a = np.linspace(0, 2 * np.pi, max(24, int(2 * np.pi * r["r"] / STEP)) + 1)
        pts = c + r["r"] * np.column_stack([np.cos(a), np.sin(a)])            # counter-clockwise, closed
        ways.append(dict(name=name, ring=True, tags=dict(highway=r.get("highway", "tertiary"), junction="roundabout",
                                                          ref=r.get("ref", name), name=name), pts=pts))
    for name, r in spec.get("roads", {}).items():
        tags = dict(highway=r.get("highway", "tertiary"), name=name)
        if r.get("ref"):
            tags["ref"] = r["ref"]
        if r.get("oneway"):
            tags["oneway"] = "yes"
        ctrl = _trace(np.array(r["pts"], float) - o, set(r.get("auto", ())))
        ways.append(dict(name=name, ring=False, tags=tags, pts=_spline(ctrl, r.get("smooth", True)),
                         bridge=[(np.array(b[0], float) - o, float(b[1])) for b in r.get("bridge", [])]))
    # ends that touch another road: they are moved onto it and the vertex goes into both
    for w in ways:
        if w["ring"]:
            continue
        for k in (0, -1):
            q = w["pts"][k]
            best = None
            for v in ways:
                if v is w:
                    continue
                dd, j, c = _project(v["pts"], q)
                if dd < SNAP and (best is None or dd < best[0]):
                    best = (dd, v, j, c)
            if best is None:
                for g in real:
                    dd = np.linalg.norm(g - q, axis=1); j = int(np.argmin(dd))
                    if dd[j] < SNAP and (best is None or dd[j] < best[0]):
                        best = (float(dd[j]), None, j, g[j].copy())     # real vertex as it is
            if best is None:
                continue
            _, v, j, c = best
            w["pts"][k] = c
            if v is not None:
                v["pts"] = _insert(v["pts"], j, c)
    # crossings in plan without a bridge: X junction (shared vertex)
    for a_ in range(len(ways)):
        for b_ in range(a_ + 1, len(ways)):
            wa, wb = ways[a_], ways[b_]
            if wa["ring"] or wb["ring"]:
                continue
            for i, j, c in _seg_cross(wa["pts"], wb["pts"]):
                if any(np.linalg.norm(c - bp) < bl / 2 + 5 for bp, bl in wa.get("bridge", []) + wb.get("bridge", [])):
                    continue
                if min(np.linalg.norm(wa["pts"][[0, -1]] - c, axis=1).min(), np.linalg.norm(wb["pts"][[0, -1]] - c, axis=1).min()) < 1:
                    continue
                wa["pts"] = _insert(wa["pts"], *_project(wa["pts"], c)[1:])
                wb["pts"] = _insert(wb["pts"], *_project(wb["pts"], c)[1:])
    # stretches on a bridge: separate way with bridge=yes, layer=1 (as in OSM)
    out_ways = []
    for w in ways:
        cuts = []
        for bp, bl in w.get("bridge", []):
            s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(w["pts"], axis=0), axis=1))]
            _, j, c = _project(w["pts"], bp)
            sc = s[j] + np.linalg.norm(c - w["pts"][j])
            cuts.append((sc - bl / 2, sc + bl / 2))
        if not cuts:
            out_ways.append((w["tags"], w["pts"])); continue
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(w["pts"], axis=0), axis=1))]
        marks = sorted({0.0, s[-1]} | {v for c in cuts for v in c if 0 < v < s[-1]})
        P = w["pts"]
        for s0, s1 in zip(marks[:-1], marks[1:]):
            inner = (s > s0) & (s < s1)
            seg = np.vstack([[np.interp(s0, s, P[:, 0]), np.interp(s0, s, P[:, 1])], P[inner],
                             [np.interp(s1, s, P[:, 0]), np.interp(s1, s, P[:, 1])]])
            tags = dict(w["tags"])
            if any(a <= (s0 + s1) / 2 <= b for a, b in cuts):
                tags.update(bridge="yes", layer="1")
            out_ways.append((tags, seg))
    TL = M.to_lonlat()
    nid = -1
    for i, (tags, pts) in enumerate(out_ways):
        lon, lat = TL.transform(pts[:, 0] + o[0], pts[:, 1] + o[1])
        nodes = []
        for _ in range(len(pts)):
            nodes.append(nid); nid -= 1
        d["elements"].append(dict(type="way", id=-(i + 1), tags=tags, nodes=nodes,
                                  geometry=[dict(lat=float(a), lon=float(b)) for a, b in zip(lat, lon)]))
    dst.write_text(json.dumps(d), encoding="utf-8")
    km = sum(float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) for _, p in out_ways) / 1000
    print(f"invented roads: {len(out_ways)} ways, {km:.1f} km -> {dst.name}")
    return dst


if __name__ == "__main__":
    build(force=True)
