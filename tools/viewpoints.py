"""Viewpoints and lay-bys: flat areas next to the road where in reality you can stop.

They come from OSM (data/osm/viewpoints.json: tourism=viewpoint, amenity=parking, highway=rest_area; downloaded if
missing): the car parks right next to a road at ground level, of 30 to 2500 m² inside built-up areas and up to
5000 m² outside them or with a tourism=viewpoint nearby (built-up: in landuse=residential, near a place node or
among 8 or more building footprints). Each one is a drivable flat area (the
OSM shape joined to the edge of the carriageway) at the height of the edge, with the terrain levelled below it and a
short slope around it, and a 0.6 m stone low wall on the edges that do not face the road where the terrain drops.
Along those stretches there is no guardrail or edge wall on that side, and no trees inside.

Config (optional): VIEWPOINTS = dict(max_dist=25, min_area=30, max_area=2500, max_area_open=5000,
add=[[(x, y), ...]], remove=[(x, y)]) or VIEWPOINTS = None. add: UTM polygons of lay-bys that OSM does not have.
"""
from __future__ import annotations

import json

import numpy as np
from matplotlib.path import Path as MPath
from scipy.spatial import ConvexHull, cKDTree

import mapcfg as M
import ramps

_V = getattr(M.C, "VIEWPOINTS", {})
ON = _V is not None
_V = _V or {}
MAX_DIST = float(_V.get("max_dist", 25.0))
MIN_AREA = float(_V.get("min_area", 30.0))
MAX_AREA = float(_V.get("max_area", 2500.0))                  # inside built-up areas: bigger is a square or a shop's
MAX_AREA_OPEN = max(MAX_AREA, float(_V.get("max_area_open", 5000.0)))   # open road or scenic stop
VIEW_NEAR = 150.0    # m from a tourism=viewpoint: the larger limit even in a built-up area
PLACE_R = dict(town=400.0, village=250.0, hamlet=120.0)   # m round a place node that count as built-up
HOUSES, HOUSES_R = 8, 100.0                                # footprints within that distance of the car park
FILE = M.DATA / "osm" / "viewpoints.json"
X0, Y0 = float(M.WIN["x0"]), float(M.WIN["y0"])
SLOPE = 8.0          # m of terrain transition around the flat area
WALL_H = 0.6
EDGE_W = 1.5         # m of the strip of earth from an open edge down to the terrain
MAX_GRADE = 0.25     # steepest triangle of a flat area (steeper: it joins two arms of a hairpin)
VERGE_W = 0.5        # m verge of the road in front of a flat area (straight, so its edge on the flat area is too)


def _area2(Q, t):
    """Twice the signed area of each triangle t of the points Q (n, 2)."""
    a, b, c = Q[t[:, 0]], Q[t[:, 1]], Q[t[:, 2]]
    return (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])


def _inside(path, Q, r=0.0):
    """Points Q (n, 2) inside the closed path, grown by r m (shrunk if r < 0), whatever its orientation."""
    if r == 0:
        return path.contains_points(Q)
    a, b = path.contains_points(Q, radius=r), path.contains_points(Q, radius=-r)
    return (a | b) if r > 0 else (a & b)


def _area(g):
    return 0.5 * abs(np.dot(g[:-1, 0], g[1:, 1]) - np.dot(g[1:, 0], g[:-1, 1]))


def _json(path):
    if path.exists() and path.read_bytes()[:1] == b"{":
        return json.loads(path.read_text(encoding="utf-8"))["elements"]
    return []


class Surroundings:
    """What there is around a car park: built-up areas and viewpoints (local m)."""
    def __init__(self, viewpoint_elements):
        T = M.to_utm()
        def loc(g):
            x, y = T.transform([p["lon"] for p in g], [p["lat"] for p in g])
            return np.column_stack([x, y]) - [X0, Y0]
        res, houses, places, seen = [], [], [], set()
        for e in _json(M.OSM_BUILDINGS) + _json(M.OSM):
            tg = e.get("tags", {})
            if e["type"] == "node" and tg.get("place") in PLACE_R:
                places.append((loc([e])[0], PLACE_R[tg["place"]]))
            if e["type"] != "way" or "geometry" not in e or e["id"] in seen:
                continue
            seen.add(e["id"])
            if tg.get("landuse") == "residential":
                res.append(MPath(loc(e["geometry"])))
            elif tg.get("building") not in (None, "no", "ruins"):
                houses.append(loc(e["geometry"]).mean(0))
        views = [loc(e.get("geometry") or [e]).mean(0) for e in viewpoint_elements
                 if e.get("tags", {}).get("tourism") == "viewpoint" and (e["type"] == "node" or "geometry" in e)]
        self.res, self.places = res, places
        self.houses = cKDTree(houses) if houses else None
        self.views = np.array(views).reshape(-1, 2)

    def max_area(self, g):
        """Size limit of the car park with outline g."""
        c = g.mean(0)
        if len(self.views) and np.linalg.norm(self.views[:, None] - g[None], axis=2).min() <= VIEW_NEAR:
            return MAX_AREA_OPEN
        built = any(p.contains_point(c) for p in self.res) or             any(np.linalg.norm(c - q) < r for q, r in self.places) or             (self.houses is not None and len(self.houses.query_ball_point(c, HOUSES_R)) >= HOUSES)
        return MAX_AREA if built else MAX_AREA_OPEN


class Pads:
    def __init__(self, strokes):
        self.pads = []
        self.strokes = strokes
        if not ON:
            return
        if not FILE.exists():
            import providers.osm as F
            F.fetch('[out:json][timeout:120];(node["tourism"="viewpoint"]({b});way["tourism"="viewpoint"]({b});'
                    'node["amenity"="parking"]({b});way["amenity"="parking"]({b});way["highway"="rest_area"]({b});'
                    'node["highway"="rest_area"]({b}););out geom tags;'.format(b=F.bbox(200)), FILE)
        polys = []
        if FILE.exists():
            T = M.to_utm()
            elements = json.loads(FILE.read_text(encoding="utf-8"))["elements"]
            around = None                              # only read if some car park is over max_area
            for e in elements:
                if e.get("type") != "way" or "geometry" not in e:
                    continue
                g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [X0, Y0]
                if len(g) < 4 or not MIN_AREA <= _area(g) <= MAX_AREA_OPEN:
                    continue
                if _area(g) > MAX_AREA:
                    around = around or Surroundings(elements)
                    if _area(g) > around.max_area(g):
                        continue
                polys.append((g, e.get("tags", {})))
        for ring in _V.get("add", []):
            g = np.asarray(ring, float) - [X0, Y0]
            polys.append((np.vstack([g, g[:1]]), {"name": "viewpoint"}))
        rm = [np.asarray(p, float) - [X0, Y0] for p in _V.get("remove", [])]
        # only rows at ground level and outside structures
        for g, tags in polys:
            c = g.mean(0)
            if any(np.linalg.norm(c - q) < 30 for q in rm):
                continue
            best = None
            for st in strokes:
                ok = st.keep & (st.free == 0) & ~st.no_verge & ~ramps.rows(st)
                if not ok.any():
                    continue
                d, i = st.tree.query(c)
                dist = np.min(np.linalg.norm(g[:, None, :] - st.xy[None, ok, :], axis=2), axis=1).min() - st.hw
                if dist < MAX_DIST and ok[i] and (best is None or dist < best[0]):
                    best = (dist, st, int(i))
            if best is None:
                continue
            _, st, i = best
            side = 1 if np.dot(c - st.xy[i], st.left[i]) >= 0 else -1
            # rows of the road in front of the flat area (projection of the polygon) with a 3 m margin
            _, js = st.tree.query(g)
            r0, r1 = max(0, js.min() - 2), min(len(st.xy) - 1, js.max() + 2)
            rows = np.arange(r0, r1 + 1)
            if (st.free[rows] != 0).any() or st.no_verge[rows].any() or not st.keep[rows].all():
                continue
            edge = st.xy[rows] + (side * (st.hwv[rows] + 0.05))[:, None] * st.left[rows]   # just outside the asphalt
            pts = np.vstack([g[:-1], edge])
            try:
                hull = pts[ConvexHull(pts).vertices]
            except Exception:
                continue
            self.pads.append(dict(st=st, side=side, rows=rows, hull=hull, path=MPath(np.vstack([hull, hull[:1]])),
                                  name=tags.get("name", ""), surface=tags.get("surface", "asphalt")))
        self._merge()
        self._flags()

    def _merge(self):
        """Flat areas that touch on the same side of the same road: a single one (hull of both), without overlaps that
        flicker."""
        changed = True
        while changed:
            changed = False
            for a in range(len(self.pads)):
                for b in range(a + 1, len(self.pads)):
                    p, q = self.pads[a], self.pads[b]
                    if p["st"] is not q["st"] or p["side"] != q["side"]:
                        continue
                    touch = p["path"].contains_points(q["hull"], radius=3.0).any() or                         q["path"].contains_points(p["hull"], radius=3.0).any() or                         p["path"].contains_points(q["hull"], radius=-3.0).any() or                         q["path"].contains_points(p["hull"], radius=-3.0).any()
                    if not touch:
                        continue
                    pts = np.vstack([p["hull"], q["hull"]])
                    hull = pts[ConvexHull(pts).vertices]
                    rows = np.arange(min(p["rows"][0], q["rows"][0]), max(p["rows"][-1], q["rows"][-1]) + 1)
                    p.update(hull=hull, path=MPath(np.vstack([hull, hull[:1]])), rows=rows,
                             name=p["name"] or q["name"])
                    del self.pads[b]
                    changed = True
                    break
                if changed:
                    break

    def _flags(self):
        for p in self.pads:
            st, side, r = p["st"], p["side"], p["rows"]
            st.no_rail[r] = True
            if hasattr(st, "verge_w"):                    # the flat area reaches the asphalt: the verge only bridges
                st.verge_w[side][r] = np.minimum(st.verge_w[side][r], VERGE_W)   # the 10 cm down to it
            if hasattr(st, "wall"):
                st.wall[side][r] = np.nan
                st.wall_up[side][r] = False
                if hasattr(st, "wall_tight"):
                    st.wall_tight[side][r] = False

    def z_at(self, p, P):
        """Height of the flat area at points P (n, 2): that of the carriageway edge of the nearest row."""
        st, side = p["st"], p["side"]
        if "tree" not in p:                               # only the rows in front of the flat area (in a hairpin
            p["tree"] = cKDTree(st.xy[p["rows"]])         # the nearest one can be that of the other arm)
        _, k = p["tree"].query(P)
        rows = p["rows"]
        i = rows[k]
        sp = st.s[i] + ((P - st.xy[i]) * st.t[i]).sum(1)  # continuous abscissa (no steps from row to row)
        # 10 cm below the edge: it never shows above the asphalt (the edge has its sinking and irregularities)
        return np.interp(sp, st.s[rows], st.edge_z(rows, side)) - 0.10

    def terrain(self, tiles):
        """Levels the terrain under each flat area (in the tiles, in place) with a short slope around it."""
        n = 0
        for p in self.pads:
            lo, hi = p["hull"].min(0) - SLOPE - 5, p["hull"].max(0) + SLOPE + 5
            for tx, ty, res, X, Y, H in tiles:
                if tx + 250 < lo[0] or tx > hi[0] or ty + 250 < lo[1] or ty > hi[1]:
                    continue
                P = np.column_stack([X.ravel(), Y.ravel()])
                near = (P[:, 0] > lo[0]) & (P[:, 0] < hi[0]) & (P[:, 1] > lo[1]) & (P[:, 1] < hi[1])
                if not near.any():
                    continue
                Q = P[near]
                inside = p["path"].contains_points(Q, radius=res + 0.5) | p["path"].contains_points(Q, radius=-(res + 0.5))
                # distance to the outline (through the densified vertices of the hull)
                hull = np.vstack([p["hull"], p["hull"][:1]])
                seg = []
                for a, b in zip(hull[:-1], hull[1:]):
                    k = max(2, int(np.linalg.norm(b - a) / 1.0))
                    seg.append(np.linspace(a, b, k))
                d, _ = cKDTree(np.vstack(seg)).query(Q)
                d = np.where(inside, 0.0, d)
                zp = self.z_at(p, Q) - 0.15
                Hf = H.reshape(-1)
                h0 = Hf[near]
                w = np.clip(1 - d / SLOPE, 0, 1)
                w = w * w * (3 - 2 * w)
                Hf[near] = np.where(w > 0, w * zp + (1 - w) * h0, h0)
                n += int((w > 0).sum())
        return n

    def _outline_mesh(self, p):
        """Triangles of a flat area cut to its outline and to the edge of the carriageways (no staircase edge, no
        gap to the asphalt): Delaunay of the outline, the edges of the carriageway inside it and a 1.5 m grid, keeping
        the triangles inside the outline and off every carriageway."""
        from scipy.spatial import Delaunay
        ring = np.vstack([p["hull"], p["hull"][:1]])
        pts = [np.linspace(a, b, max(2, int(np.linalg.norm(b - a) / 1.0) + 1)) for a, b in zip(ring[:-1], ring[1:])]
        lo, hi = p["hull"].min(0), p["hull"].max(0)
        X, Y = np.meshgrid(np.arange(lo[0], hi[0] + 1.5, 1.5), np.arange(lo[1], hi[1] + 1.5, 1.5))
        G = np.column_stack([X.ravel(), Y.ravel()])
        pts.append(G[_inside(p["path"], G, -0.7)])
        Q = np.vstack(pts)
        st, side, rows = p["st"], p["side"], p["rows"]
        # its own road, in front of it and on its side: up to the edge; any other carriageway (another road, another
        # arm of a hairpin of the same one, at another height): kept 1 m off it, as before
        drop = np.zeros(len(Q), bool)
        for o in self.strokes:
            d_, j_ = o.tree.query(Q)
            own = (o is st) & (j_ >= rows[0]) & (j_ <= rows[-1]) & ((((Q - o.xy[j_]) * o.left[j_]).sum(1) * side) > 0)
            m_ = own & (d_ < o.hwv[j_] + 0.05)
            if m_.any():
                v_ = Q[m_] - o.xy[j_[m_]]
                v_ /= np.maximum(np.linalg.norm(v_, axis=1), 1e-6)[:, None]
                Q[m_] = o.xy[j_[m_]] + v_ * (o.hwv[j_[m_]] + 0.05)[:, None]
            drop |= ~own & (d_ < o.hwv[j_] + 1.0)
        Q = Q[~drop]
        e = st.xy[rows] + (side * (st.hwv[rows] + 0.05))[:, None] * st.left[rows]     # its edge inside the outline
        near = [e[_inside(p["path"], e, 0.5)]]
        Q = np.vstack([Q] + near)
        # one point per 0.3 m
        keep = np.ones(len(Q), bool)
        tr = cKDTree(Q)
        for i, j in sorted(tr.query_pairs(0.3)):
            if keep[i] and keep[j]:
                keep[j] = False
        Q = Q[keep]
        if len(Q) < 3:
            return None, None
        t = Delaunay(Q).simplices
        c = Q[t].mean(1)
        ok = _inside(p["path"], c, 0.05)
        for o in self.strokes:
            d_, j_ = o.tree.query(c)
            own = (o is st) & (j_ >= rows[0]) & (j_ <= rows[-1])
            ok &= d_ > o.hwv[j_] + np.where(own, 0.0, 1.0)
        ok &= np.abs(_area2(Q, t)) > 1e-3
        z = self.z_at(p, Q)                                # no triangle across two stretches at other heights
        zt, qt = z[t], Q[t]
        run = np.linalg.norm(qt - np.roll(qt, 1, axis=1), axis=2).max(1)
        ok &= (zt.max(1) - zt.min(1)) <= MAX_GRADE * np.maximum(run, 0.5)
        t = t[ok]
        if not len(t):
            return None, None
        used, inv = np.unique(t.ravel(), return_inverse=True)
        return Q[used], inv.reshape(-1, 3)

    def meshes(self):
        """(drivable flat areas [(local pos, uv, tris, surface)], low walls [structure parts])."""
        import structures as SX
        pads, walls = [], []
        for p in self.pads:
            Q, t = self._outline_mesh(p)
            if Q is None:
                continue
            pos = np.column_stack([Q, self.z_at(p, Q)])
            t = SX._orient(pos, t, np.tile([0, 0, 1.0], (len(t), 1)))
            pads.append((pos, Q / 4.0, t, p["surface"]))
            # low walls: edges of the hull away from the carriageway where the terrain outside drops
            st, side = p["st"], p["side"]
            hull = np.vstack([p["hull"], p["hull"][:1]])
            for a, b in zip(hull[:-1], hull[1:]):
                L = np.linalg.norm(b - a)
                if L < 1.0:
                    continue
                k = max(2, int(L / 1.0) + 1)
                e = np.linspace(a, b, k)
                d, i = st.tree.query(e)
                if (d - st.hwv[i]).min() < 2.5:
                    continue                               # road side: open
                tg = (b - a) / L
                nrm = np.array([tg[1], -tg[0]])            # out of the hull (hull counter-clockwise)
                if p["path"].contains_point(tuple((a + b) / 2 + nrm * 0.5)):
                    nrm = -nrm
                zin = self.z_at(p, e)
                pos_in = e - nrm * 0.0; pos_out = e + nrm * 0.4
                ztop = zin + WALL_H
                zbot = zin - 1.2
                quads = []
                P_ = np.vstack([np.column_stack([pos_out, zbot]), np.column_stack([pos_out, ztop]),
                                np.column_stack([pos_in, ztop]), np.column_stack([pos_in, zin - 0.2])])
                kk = len(e)
                tr = []
                for row in range(3):
                    for m in range(kk - 1):
                        a_ = row * kk + m; b_ = a_ + 1; c_ = a_ + kk; d_ = c_ + 1
                        tr += [[a_, c_, b_], [b_, c_, d_]]
                tr = np.array(tr)
                # normal: out (outer face), up (top), in (inner face)
                nn = np.vstack([np.tile(np.r_[nrm, 0.0], (2 * (kk - 1), 1)), np.tile([0, 0, 1.0], (2 * (kk - 1), 1)),
                                np.tile(np.r_[-nrm, 0.0], (2 * (kk - 1), 1))])
                walls.append(("stone", "wall", P_, np.column_stack([np.tile(np.linspace(0, L, kk), 4) / 2.0,
                                                                     P_[:, 2] / 2.0]), SX._orient(P_, tr, nn)))
        return pads, walls

    def edges(self):
        """The open edges of the flat areas (no low wall, off the carriageway): [(points (n, 2), out normals (n, 2),
        heights (n,))], local m, for the strip of earth that goes down from them to the terrain (as a verge)."""
        res = []
        for p in self.pads:
            st = p["st"]
            hull = np.vstack([p["hull"], p["hull"][:1]])
            for a, b in zip(hull[:-1], hull[1:]):
                L = np.linalg.norm(b - a)
                if L < 1.0:
                    continue
                e = np.linspace(a, b, max(2, int(L / 1.0) + 1))
                d, i = st.tree.query(e)
                if (d - st.hwv[i]).min() >= 2.5:
                    continue                               # low wall there
                tg = (b - a) / L
                nrm = np.array([tg[1], -tg[0]])
                if p["path"].contains_point(tuple((a + b) / 2 + nrm * 0.5)):
                    nrm = -nrm
                ok = np.ones(len(e), bool)
                for o in self.strokes:                     # not along a carriageway or the first metre of its verge
                    d_, j_ = o.tree.query(e)
                    ok &= d_ > o.hwv[j_] + 1.0
                    d_, j_ = o.tree.query(e + nrm * EDGE_W)
                    ok &= d_ > o.hwv[j_] + 0.3
                runs = np.split(np.arange(len(e)), np.where(np.diff(ok.astype(int)) != 0)[0] + 1)
                for r in runs:
                    if ok[r[0]] and len(r) >= 2:
                        res.append((e[r], np.tile(nrm, (len(r), 1)), self.z_at(p, e[r])))
        return res

    def drop(self, x, y):
        """True where there must be no trees (inside a flat area, with a 2 m margin)."""
        P = np.column_stack([np.ravel(x), np.ravel(y)])
        out = np.zeros(len(P), bool)
        for p in self.pads:
            out |= p["path"].contains_points(P, radius=2.0) | p["path"].contains_points(P, radius=-2.0)
        return out.reshape(np.shape(x))

    def summary(self):
        return f"viewpoints: {len(self.pads)} flat areas" + (
            " (" + ", ".join(p["name"] for p in self.pads if p["name"])[:120] + ")" if any(p["name"] for p in self.pads) else "")
