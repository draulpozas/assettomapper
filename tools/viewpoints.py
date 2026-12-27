"""Viewpoints and lay-bys: flat areas next to the road where in reality you can stop.

They come from OSM (data/osm/viewpoints.json: tourism=viewpoint, amenity=parking, highway=rest_area; downloaded if
missing): the car parks right next to a road at ground level, of 30 to 2500 m² inside built-up areas and up to
5000 m² outside them or with a tourism=viewpoint nearby (built-up: in landuse=residential, near a place node or
among 8 or more building footprints). Each one is a drivable flat area (the
OSM shape joined to the edge of the carriageway) at the height of the edge, with the terrain levelled below it and a
short slope around it, and a 0.6 m stone low wall on the edges that do not face the road where the terrain drops.
Along those stretches there is no guardrail or edge wall on that side, and no trees inside.
A flat area between the two arms of a hairpin follows the height of the nearest one, so it has a step where both are as
near: it is cut there in two levels, with a stone wall from the lower one to WALL_H m over the upper one (_steps).

The petrol stations (fuel.py) use the same flat areas for their ground, also with VIEWPOINTS = None.

Config (optional): VIEWPOINTS = dict(max_dist=25, min_area=30, max_area=2500, max_area_open=5000,
add=[[(x, y), ...]], remove=[(x, y)]) or VIEWPOINTS = None. add: UTM polygons of lay-bys that OSM does not have.
"""
from __future__ import annotations

import json

import numpy as np
from contourpy import contour_generator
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
STEP_MIN = 0.6       # m: least step between two arms of the road for which a flat area is cut in two levels
STEP_WALL = 0.3      # m: along that cut, the wall starts where the step is this high (before it, a slope joins both)
STEP_EASE = 7.0      # m around the start of that wall where the heights are evened out (they jump at the centre of the bend)
WALL_T = 0.4         # m of thickness of the low walls
TUBE_H = 10.0        # m over the road of a tunnel from which a wall can stand on the hill above it
WALL_CLEAR = 0.5     # m: no wall of a flat area nearer than this to any asphalt (_walls, the only place that makes them)
OPEN_DROP = 1.5      # m: a petrol station has a low wall only where the ground, SLOPE m outside, is this far below it
VERGE_W = 0.5        # m verge of the road in front of a flat area (straight, so its edge on the flat area is too)


def _near(o, q):
    """Distance to the road o and its nearest row; not its tunnels: what is over them does not touch the road."""
    d, j = o.tree.query(q)
    return (np.where(o.free[j] == 2, np.inf, d) if hasattr(o, "free") else d), j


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
    def __init__(self, strokes, fuel=()):
        """fuel: outlines of the petrol stations [(closed ring, tags with "fuel": its number)] (fuel.Stations.outlines)."""
        self.pads = []
        self.strokes = strokes
        if not ON and not fuel:
            return
        if ON and not FILE.exists():
            import providers.osm as F
            F.fetch('[out:json][timeout:120];(node["tourism"="viewpoint"]({b});way["tourism"="viewpoint"]({b});'
                    'node["amenity"="parking"]({b});way["amenity"="parking"]({b});way["highway"="rest_area"]({b});'
                    'node["highway"="rest_area"]({b}););out geom tags;'.format(b=F.bbox(200)), FILE)
        polys = []
        if ON and FILE.exists():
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
        polys += fuel
        rm = [np.asarray(p, float) - [X0, Y0] for p in _V.get("remove", [])]
        # only rows at ground level and outside structures
        for g, tags in polys:
            c = g.mean(0)
            if "fuel" not in tags and any(np.linalg.norm(c - q) < 30 for q in rm):
                continue
            best = None
            own = tags.get("road")                      # a typical outline was made for this road; the others only if it cannot be
            for st in [own] * (own is not None) + strokes:
                if best is not None and best[1] is own:
                    break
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
            good = (st.free[rows] == 0) & ~st.no_verge[rows] & st.keep[rows]
            if not good.all():
                if "fuel" not in tags or i not in rows[good]:
                    continue
                # a station by a junction or a bridge: joined to the road only along the stretch in front of it
                rows = next(r for r in np.split(rows, np.flatnonzero(np.diff(good.astype(int))) + 1) if i in r)
                if len(rows) < 4:
                    continue
            edge = st.xy[rows] + (side * (st.hwv[rows] + 0.05))[:, None] * st.left[rows]   # just outside the asphalt
            pts = np.vstack([g[:-1], edge])
            try:
                hull = pts[ConvexHull(pts).vertices]
            except Exception:
                continue
            self.pads.append(dict(st=st, side=side, rows=rows, hull=hull, path=MPath(np.vstack([hull, hull[:1]])),
                                  name=tags.get("name", ""), surface=tags.get("surface", "asphalt"),
                                  fuel=[tags["fuel"]] if "fuel" in tags else []))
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
                             name=p["name"] or q["name"], fuel=p["fuel"] + q["fuel"])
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

    def _z_row(self, p, P, rows, tree):
        """Height of the flat area at points P (n, 2) from the nearest of these rows (tree: that of their points)."""
        st = p["st"]
        _, k = tree.query(P)
        i = rows[k]
        sp = st.s[i] + ((P - st.xy[i]) * st.t[i]).sum(1)  # continuous abscissa (no steps from row to row)
        # 10 cm below the edge: it never shows above the asphalt (the edge has its sinking and irregularities)
        return np.interp(sp, st.s[p["rows"]], st.edge_z(p["rows"], p["side"])) - 0.10

    def z_at(self, p, P, arm=None):
        """Height of the flat area at points P (n, 2): that of the carriageway edge of the nearest row. arm: only the rows
        of that arm of the road (one number, or one per point); without it, those of the nearest arm (_steps)."""
        if "tree" not in p:                               # only the rows in front of the flat area (in a hairpin
            p["tree"] = cKDTree(p["st"].xy[p["rows"]])    # the nearest one can be that of the other arm)
        self._steps(p)
        if not p["steps"]:
            return self._z_row(p, P, p["rows"], p["tree"])
        arm = np.broadcast_to(self._arm(p, P) if arm is None else arm, len(P))
        z = np.empty(len(P))
        for a, (rows, tree, _) in enumerate(p["arms"]):
            m = arm == a
            if m.any():
                z[m] = self._z_row(p, P[m], rows, tree)
        return z

    def _arm(self, p, P):
        """Number of the nearest arm of the road at points P (n, 2)."""
        if not p["steps"]:
            return np.zeros(len(P), int)
        return np.argmin([dense.query(P)[0] for _, _, dense in p["arms"]], axis=0)

    def _steps(self, p):
        """Finds the steps of a flat area: where the nearest row jumps from one arm of the road to another at another height
        (inside a hairpin). p["arms"] = [(rows, tree, tree of the dense centreline)], cut where the jump is born (the
        apex); p["steps"] = [dict(arms=(i, j), xy=line at the same distance from both, also outside the outline, inner=its
        stretch inside the outline, ends=[ends of inner that are on the outline], hi=, lo=heights on both sides of inner, up=upper arm)]."""
        if "steps" in p:
            return
        st, rows = p["st"], p["rows"]
        p["steps"], p["arms"] = [], [(rows, p["tree"], None)]
        lo, hi = p["hull"].min(0), p["hull"].max(0)
        X, Y = np.meshgrid(np.arange(lo[0], hi[0] + 0.5, 0.5), np.arange(lo[1], hi[1] + 0.5, 0.5))
        G = np.column_stack([X.ravel(), Y.ravel()])
        ins = _inside(p["path"], G).reshape(X.shape)
        S = st.s[rows[p["tree"].query(G)[1]]].reshape(X.shape)
        Z = self._z_row(p, G, rows, p["tree"]).reshape(X.shape)
        jumps = []                                        # (from s, to s) between neighbouring points
        for u, v in (((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
                     ((slice(1, None), slice(None)), (slice(None, -1), slice(None)))):
            m = ins[u] & ins[v] & (np.abs(S[u] - S[v]) > 6.0) & (np.abs(Z[u] - Z[v]) >= STEP_MIN)
            jumps.append(np.column_stack([np.minimum(S[u], S[v])[m], np.maximum(S[u], S[v])[m]]))
        jumps = np.vstack(jumps)
        cuts, mid = [], 0.5 * (st.s[rows][1:] + st.s[rows][:-1])
        while len(jumps):
            n = ((jumps[:, None, 0] < mid) & (jumps[:, None, 1] > mid)).sum(0)      # jumps over each point of the road
            best = np.flatnonzero(n == n.max())
            c = int(best[len(best) // 2])
            if n[c] < 8:                                   # a few at the centre of a round bend, not a step
                break
            cuts.append(c + 1)
            jumps = jumps[~((jumps[:, 0] < mid[c]) & (jumps[:, 1] > mid[c]))]
        if not cuts:
            return
        arms = []
        for r in np.split(rows, sorted(cuts)):
            # up to half way to the next arm, every 0.25 m, so the line between both has no waves
            s_ = np.arange(st.s[r[0]] - (1.0 if r[0] > rows[0] else 0.0), st.s[r[-1]] + (1.0 if r[-1] < rows[-1] else 0.0) + 0.01, 0.25)
            arms.append((r, cKDTree(st.xy[r]), cKDTree(np.column_stack([np.interp(s_, st.s, st.xy[:, 0]), np.interp(s_, st.s, st.xy[:, 1])]))))
        p["arms"] = arms
        p["steps"] = [None]                               # the arms already count for z_at
        gx, gy = np.arange(lo[0] - SLOPE - 5, hi[0] + SLOPE + 5.5, 0.5), np.arange(lo[1] - SLOPE - 5, hi[1] + SLOPE + 5.5, 0.5)
        X, Y = np.meshgrid(gx, gy)
        D = np.array([d.query(np.column_stack([X.ravel(), Y.ravel()]))[0].reshape(X.shape) for _, _, d in arms])
        steps = []
        for i in range(len(arms)):
            for j in range(i + 1, len(arms)):
                other = np.min([D[k] for k in range(len(arms)) if k not in (i, j)], axis=0) if len(arms) > 2 else np.inf
                F = np.ma.masked_where(np.minimum(D[i], D[j]) > other, D[i] - D[j])
                for q in contour_generator(gx, gy, F).lines(0.0):
                    step = self._step(p, i, j, q)
                    if step is not None:
                        steps.append(step)
        p["steps"] = steps or [dict(arms=(0, 0), xy=np.zeros((0, 2)), inner=np.zeros((0, 2)), ends=[], up=0)]

    def _step(self, p, i, j, q):
        """One step of _steps from its line q (n, 2), or None if it is not high enough inside the outline."""
        s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
        if s[-1] < 2.0:
            return None
        at = lambda t: np.column_stack([np.interp(t, s, q[:, 0]), np.interp(t, s, q[:, 1])])
        t = np.arange(0.0, s[-1], 0.05)
        t = t[_inside(p["path"], at(t))]                  # convex outline: a single stretch
        if len(t) < 40:
            return None
        t = np.linspace(t[0], t[-1], int(round(t[-1] - t[0])) + 1)
        e = at(t)
        ends = [k for k in (0, -1) if 0.1 < t[k] < s[-1] - 0.1]
        zi, zj = self.z_at(p, e, i), self.z_at(p, e, j)
        up = i if (zi - zj)[np.argmax(np.abs(zi - zj))] > 0 else j
        zu, zl = (zi, zj) if up == i else (zj, zi)
        if (zu - zl).max() < STEP_WALL:
            return None
        return dict(arms=(i, j), xy=at(np.arange(0.0, s[-1], 0.25)), inner=e, ends=ends, hi=zu, lo=zl, up=up)

    def step_points(self):
        """Points (n, 2) of the steps of the flat areas, local m: the terrain needs a fine grid there."""
        for p in self.pads:
            self.z_at(p, p["hull"][:1])
        q = [e["inner"] for p in self.pads for e in p["steps"]]
        return np.vstack(q) if q else np.zeros((0, 2))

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
                zp = self.z_at(p, Q)
                for e in p["steps"]:                       # beside a step, the lower level: the terrain goes up behind the wall
                    if len(e["xy"]):
                        m = cKDTree(e["xy"]).query(Q)[0] < 1.5 * res
                        zp[m] = np.minimum(self.z_at(p, Q[m], e["arms"][0]), self.z_at(p, Q[m], e["arms"][1]))
                zp = zp - 0.15
                Hf = H.reshape(-1)
                h0 = Hf[near]
                w = np.clip(1 - d / SLOPE, 0, 1)
                w = w * w * (3 - 2 * w)
                Hf[near] = np.where(w > 0, w * zp + (1 - w) * h0, h0)
                n += int((w > 0).sum())
        return n

    def _outline_mesh(self, p):
        """Triangles of a flat area cut to its outline and to the edge of the carriageways (no staircase edge, no
        gap to the asphalt): Delaunay of the outline, the edges of the carriageway inside it, its steps and a 1.5 m grid,
        keeping the triangles inside the outline and off every carriageway. Returns (points, heights, triangles); on a
        step there are two points at the same place, one per level."""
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
            d_, j_ = _near(o, Q)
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
        self.z_at(p, p["hull"][:1])                        # finds its steps
        for e in p["steps"]:
            q = e["inner"]
            for o in self.strokes:
                d_, j_ = _near(o, q)
                q = q[d_ > o.hwv[j_] + (0.7 if o is st else 1.0)]
            if len(q):                                     # no other point so near that a triangle crosses the line
                Q = np.vstack([Q[cKDTree(q).query(Q)[0] > 0.6], q])
        if len(Q) < 3:
            return None, None, None
        t = Delaunay(Q).simplices
        c = Q[t].mean(1)
        ok = _inside(p["path"], c, 0.05)
        for o in self.strokes:
            d_, j_ = _near(o, c)
            own = (o is st) & (j_ >= rows[0]) & (j_ <= rows[-1])
            ok &= d_ > o.hwv[j_] + np.where(own, 0.0, 1.0)
        ok &= np.abs(_area2(Q, t)) > 1e-3
        if p["steps"]:                                     # each triangle at the level of its arm of the road
            arm = np.repeat(self._arm(p, c), 3)
            key, inv = np.unique(np.column_stack([t.ravel(), arm]), axis=0, return_inverse=True)
            Q, t = Q[key[:, 0]], inv.reshape(-1, 3)
            z = self._ease(p, Q, self.z_at(p, Q, key[:, 1]), key[:, 1], t)
        else:
            z = self.z_at(p, Q)
            zt, qt = z[t], Q[t]                            # no triangle across two stretches at other heights
            run = np.linalg.norm(qt - np.roll(qt, 1, axis=1), axis=2).max(1)
            ok &= (zt.max(1) - zt.min(1)) <= MAX_GRADE * np.maximum(run, 0.5)
        t = t[ok]
        if not len(t):
            return None, None, None
        used, inv = np.unique(t.ravel(), return_inverse=True)
        return Q[used], z[used], inv.reshape(-1, 3)

    def _ease(self, p, Q, z, arm, t):
        """Heights z of the vertices Q of the mesh t (arm: level of each one) with both levels joined where the step is still
        low, and evened out around the start of its wall. Leaves in each step the heights that its wall must follow."""
        from scipy.sparse import coo_matrix, diags
        from scipy.sparse.linalg import spsolve
        z, same = z.copy(), np.arange(len(Q))              # same: vertex that stands for each one (joined levels)
        starts, on_line = [], []
        for e in p["steps"]:
            if not len(e["inner"]):
                continue
            d, k = cKDTree(e["inner"]).query(Q)
            on = np.flatnonzero(d < 1e-6)
            on_line.append((e, on, k[on]))
            high = e["hi"] - e["lo"] >= STEP_WALL
            starts += list(e["inner"][:-1][high[1:] != high[:-1]])
            for m in np.unique(k[on][~high[k[on]]]):
                v = on[k[on] == m]
                same[v] = v[0]
                z[v] = 0.5 * (e["hi"][m] + e["lo"][m])
        if starts:
            free = cKDTree(np.array(starts)).query(Q)[0] < STEP_EASE
            for o in self.strokes:                         # the edge of the asphalt does not move
                d, j = _near(o, Q)
                free &= d > o.hwv[j] + 1.0
            free &= ~_inside(p["path"], Q, 0.05) | _inside(p["path"], Q, -0.05)      # nor the outline
            free &= same == np.arange(len(Q))
            a, b = same[np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])].T
            n = len(Q)
            A = coo_matrix((np.ones(2 * len(a)), (np.r_[a, b], np.r_[b, a])), (n, n)).tocsr()
            A.data[:] = 1.0
            f = np.flatnonzero(free & (np.asarray(A.sum(1)).ravel() > 0))
            if len(f):                                     # each free vertex at the mean of its neighbours
                Af = A[f]
                rest = np.ones(n, bool); rest[f] = False
                M_ = diags(np.asarray(Af.sum(1)).ravel()) - Af[:, f]
                z[f] = spsolve(M_.tocsc(), Af[:, np.flatnonzero(rest)] @ z[rest])
            z = z[same]
        for e, on, k in on_line:
            for key, up in (("hi", True), ("lo", False)):
                m = (arm[on] == e["up"]) == up
                e[key][k[m]] = z[on[m]]
        return z

    def _hull_edges(self, p):
        """[(points (n, 2) every metre, out normal, arm of each point)] of the sides of the outline, cut at the steps."""
        hull = np.vstack([p["hull"], p["hull"][:1]])
        for side, (a, b) in enumerate(zip(hull[:-1], hull[1:])):
            L = np.linalg.norm(b - a)
            if L < 1.0:
                continue
            e = np.linspace(a, b, max(2, int(L / 1.0) + 1))
            tg = (b - a) / L
            nrm = np.array([tg[1], -tg[0]])                # out of the hull (hull counter-clockwise)
            if p["path"].contains_point(tuple((a + b) / 2 + nrm * 0.5)):
                nrm = -nrm
            d, i = p["st"].tree.query(e)
            wall = (d - p["st"].hwv[i]).min() >= 2.5       # away from the road: low wall; road side: open
            if p["fuel"]:                                  # a petrol station: only above a drop
                wall = wall and side in p.get("drops", ())
            arm = self._arm(p, e)
            first = 0
            head = np.zeros((0, 2))
            for m in np.flatnonzero(np.diff(arm)):
                u, v = e[m], e[m + 1]
                for _ in range(20):                        # where the step crosses the side
                    c = 0.5 * (u + v)
                    if self._arm(p, c[None])[0] == arm[m]:
                        u = c
                    else:
                        v = c
                yield np.vstack([head, e[first:m + 1], u[None]]), nrm, int(arm[m]), wall
                head, first = v[None], m + 1
            yield np.vstack([head, e[first:]]), nrm, int(arm[-1]), wall

    def _drops(self, p, tiles):
        """Sides of the outline of a petrol station where the natural ground outside is OPEN_DROP m or more below it."""
        hull, out = np.vstack([p["hull"], p["hull"][:1]]), set()
        for side, (a, b) in enumerate(zip(hull[:-1], hull[1:])):
            L = np.linalg.norm(b - a)
            if L < 1.0:
                continue
            e = np.linspace(a, b, max(2, int(L / 2.0) + 1))
            nrm = np.array([b[1] - a[1], a[0] - b[0]]) / L
            if p["path"].contains_point(tuple((a + b) / 2 + nrm * 0.5)):
                nrm = -nrm
            q, z = e + nrm * SLOPE, self.z_at(p, e)
            for tx, ty, res, X, Y, H in tiles:
                r, c = np.rint((q[:, 1] - Y[0, 0]) / res).astype(int), np.rint((q[:, 0] - X[0, 0]) / res).astype(int)
                m = (r >= 0) & (c >= 0) & (r < H.shape[0]) & (c < H.shape[1])
                if (z[m] - H[r[m], c[m]] > OPEN_DROP).any():
                    out.add(side)
        return out

    def _beside_step(self, p, e, arm):
        """Of the points e of a side of the outline at the level arm: the height of the lower level where the terrain has
        gone down to it, next to the end of a step (nan elsewhere)."""
        low = np.full(len(e), np.nan)
        for q in p["steps"]:
            if not len(q["inner"]) or arm != q["up"]:
                continue
            for k in q["ends"]:
                if q["hi"][k] - q["lo"][k] >= STEP_WALL:
                    m = np.linalg.norm(e - q["inner"][k], axis=1) < 2.5 * p.get("res", 2.5) + 1.0
                    low[m] = self.z_at(p, e[m], q["arms"][0] if arm == q["arms"][1] else q["arms"][1])
        return low

    def off_asphalt(self, P):
        """After meshes(): distance from the points P (n, 2) to the nearest asphalt that is not a flat area (_off_asphalt)."""
        return self._off_asphalt(np.asarray(P, float))

    def _off_asphalt(self, P, z=None):
        """Distance seen from above from the points P (n, 2) to the nearest asphalt, whatever it is and at any height: every
        carriageway, the ramps of the split accesses, and the corner fills and turning pads given to meshes(). 0 or less: on
        it. Only the road of a tunnel that goes more than TUBE_H m under the height z (n,) of the points does not count."""
        if self._asphalt is None:
            q, h, top = [], [], []
            for o in [*self.strokes, *ramps.all_lanes(self.strokes)]:
                n = np.arange(0.0, len(o.xy) - 1 + 1e-9, 0.1)       # rows every 2 m: a point every 20 cm
                i = np.arange(len(o.xy))
                q.append(np.column_stack([np.interp(n, i, o.xy[:, 0]), np.interp(n, i, o.xy[:, 1])]))
                h.append(np.interp(n, i, o.hwv))
                bored = (np.asarray(o.free) == 2)
                bored = bored[np.floor(n).astype(int)] & bored[np.ceil(n - 1e-9).astype(int)]
                top.append(np.where(bored, np.interp(n, i, o.z) + TUBE_H, np.inf) if bored.any() else np.full(len(n), np.inf))
            q, h, top = np.vstack(q), np.concatenate(h), np.concatenate(top)
            wide = np.ceil(h / 0.1).astype(int)                      # one tree per width: the nearest point can be of a narrower road
            open_ = np.isinf(top)
            self._asphalt = ([(cKDTree(q[m]), h[m].max()) for m in (open_ & (wide == w) for w in np.unique(wide)) if m.any()],
                             (cKDTree(q[~open_]), h[~open_], top[~open_]) if (~open_).any() else None)
        d = np.full(len(P), np.inf)
        roads, bored = self._asphalt
        for tree, h in roads:
            d = np.minimum(d, tree.query(P)[0] - h)
        if bored is not None:
            tree, h, top = bored
            reach = h.max() + 2.0
            for k, near in enumerate(tree.query_ball_point(P, reach)):
                near = np.asarray(near, int)
                if z is not None:
                    near = near[top[near] > z[k]]
                if len(near):
                    d[k] = min(d[k], (np.linalg.norm(tree.data[near] - P[k], axis=1) - h[near]).min())
        for Q, T in self._fills:
            lo, hi = Q.min(0) - 2.0, Q.max(0) + 2.0
            m = np.flatnonzero(((P > lo) & (P < hi)).all(1))
            for a, b, c in Q[T] if len(m) else ():
                p, e = P[m], np.full(len(m), np.inf)
                w = []
                for u, v in ((a, b), (b, c), (c, a)):
                    t = np.clip(((p - u) @ (v - u)) / max((v - u) @ (v - u), 1e-9), 0, 1)
                    e = np.minimum(e, np.linalg.norm(p - u - t[:, None] * (v - u), axis=1))
                    w.append((v[0] - u[0]) * (p[:, 1] - u[1]) - (v[1] - u[1]) * (p[:, 0] - u[0]))
                e[(np.min(w, axis=0) >= 0) | (np.max(w, axis=0) <= 0)] = 0.0
                d[m] = np.minimum(d[m], e)
        return d

    def _walls(self, e, nrm, zin, zbot, caps=False):
        """The low walls along the points e (_low_wall), without the stretches at less than WALL_CLEAR m from any asphalt.
        Every wall of a flat area is made here, so none can stand on a road."""
        nrm = np.broadcast_to(nrm, (len(e), 2))
        t = np.linspace(0, 1, 6)[None, :, None]                      # each stretch between two points, on both faces
        ok = np.ones(len(e) - 1, bool)
        for f in (e, e + nrm * WALL_T):
            q = f[:-1, None] * (1 - t) + f[1:, None] * t
            low = np.repeat(np.minimum(zbot[:-1], zbot[1:]), t.size)
            ok &= (self._off_asphalt(q.reshape(-1, 2), low).reshape(len(ok), -1) >= WALL_CLEAR).all(1)
        if ok.all():
            return [self._low_wall(e, nrm, zin, zbot, caps)]
        res = []
        for r in np.split(np.arange(len(ok)), np.flatnonzero(np.diff(ok.astype(int))) + 1):
            if ok[r[0]]:
                k = np.r_[r, r[-1] + 1]
                res.append(self._low_wall(e[k], nrm[k], zin[k], zbot[k], True))
        return res

    @staticmethod
    def _low_wall(e, nrm, zin, zbot, caps=False):
        """Stone low wall along the points e: inner face on them, WALL_T m thick towards nrm (one normal, or one per
        point), WALL_H m over zin, outer face down to zbot. caps: also closed at both ends."""
        import structures as SX
        kk = len(e)
        nrm = np.broadcast_to(nrm, (kk, 2))
        L = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(e, axis=0), axis=1))]
        out, top = e + nrm * WALL_T, zin + WALL_H
        P = np.vstack([np.column_stack([out, zbot]), np.column_stack([out, top]), np.column_stack([e, top]),
                       np.column_stack([e, zin - 0.2])])
        tr = []
        for row in range(3):
            for m in range(kk - 1):
                a_ = row * kk + m; b_ = a_ + 1; c_ = a_ + kk; d_ = c_ + 1
                tr += [[a_, c_, b_], [b_, c_, d_]]
        # normal: out (outer face), up (top), in (inner face)
        n2 = np.column_stack([np.repeat(nrm[:-1], 2, axis=0), np.zeros(2 * (kk - 1))])
        nn = np.vstack([n2, np.tile([0, 0, 1.0], (2 * (kk - 1), 1)), -n2])
        uv = np.column_stack([np.tile(L, 4) / 2.0, P[:, 2] / 2.0])
        if caps:
            for k, back in ((0, e[0] - e[1]), (kk - 1, e[-1] - e[-2])):
                n0 = len(P)
                P = np.vstack([P, [[*out[k], zbot[k]], [*out[k], top[k]], [*e[k], top[k]], [*e[k], min(zbot[k], zin[k] - 0.2)]]])
                uv = np.vstack([uv, np.column_stack([np.array([0, 0, WALL_T, WALL_T]) / 2.0, P[n0:, 2] / 2.0])])
                tr += [[n0, n0 + 1, n0 + 2], [n0, n0 + 2, n0 + 3]]
                nn = np.vstack([nn, np.tile(np.r_[back, 0.0], (2, 1))])
        return ("stone", "wall", P, uv, SX._orient(P, np.array(tr), nn))

    def _step_walls(self, p):
        """The wall of each step of a flat area, from under the lower level to WALL_H m over the upper one."""
        walls = []
        for q in p["steps"]:
            if not len(q["inner"]):
                continue
            e, hi, lo = q["inner"], q["hi"], q["lo"]
            ok = hi - lo > 0.02                            # the heights of the mesh: before, both levels meet
            zin = hi
            ok = ok | np.r_[ok[1:], False] | np.r_[False, ok[:-1]]     # from the last point where both levels meet
            for o in self.strokes:                         # not on a carriageway
                d, j = _near(o, e)
                ok &= d > o.hwv[j] + 1.0
            low = q["arms"][0] if q["up"] == q["arms"][1] else q["arms"][1]
            for r in np.split(np.arange(len(e)), np.flatnonzero(np.diff(ok.astype(int))) + 1):
                if not ok[r[0]] or len(r) < 2:
                    continue
                w, zi, zb = e[r], zin[r], lo[r] - 0.3
                tg = np.gradient(w, axis=0)
                tg /= np.linalg.norm(tg, axis=1)[:, None]
                nrm = np.column_stack([tg[:, 1], -tg[:, 0]])
                if (self._arm(p, w + nrm) == low).mean() < 0.5:
                    nrm = -nrm                             # towards the lower level
                # on the outline, WALL_T m more: it closes the corner with the wall of that side
                if 0 in q["ends"] and r[0] == 0:
                    w, nrm = np.vstack([w[:1] - tg[:1] * WALL_T, w]), np.vstack([nrm[:1], nrm])
                    zi, zb = np.r_[zi[0], zi], np.r_[zb[0], zb]
                if -1 in q["ends"] and r[-1] == len(e) - 1:
                    w, nrm = np.vstack([w, w[-1:] + tg[-1:] * WALL_T]), np.vstack([nrm, nrm[-1:]])
                    zi, zb = np.r_[zi, zi[-1]], np.r_[zb, zb[-1]]
                walls += self._walls(w, nrm, zi, zb, caps=True)
        return walls

    def _open_runs(self, p, e, nrm, low):
        """Runs of the points e of an open side: [(indices, True: wall beside a step / False: strip of earth)]."""
        ok = np.ones(len(e), bool)
        for o in self.strokes:                             # not along a carriageway or the first metre of its verge
            d_, j_ = _near(o, e)
            ok &= d_ > o.hwv[j_] + 1.0
            d_, j_ = _near(o, e + nrm * EDGE_W)
            ok &= d_ > o.hwv[j_] + 0.3
        kind = np.where(ok, np.where(np.isfinite(low), 2, 1), 0)
        res = []
        for r in np.split(np.arange(len(e)), np.flatnonzero(np.diff(kind)) + 1):
            k = kind[r[0]]
            if k == 1:                                     # the strip starts where the wall ends
                if r[0] > 0 and kind[r[0] - 1] == 2:
                    r = np.r_[r[0] - 1, r]
                if r[-1] < len(e) - 1 and kind[r[-1] + 1] == 2:
                    r = np.r_[r, r[-1] + 1]
            if k and len(r) >= 2:
                res.append((r, k == 2))
        return res

    def meshes(self, tiles=(), fills=()):
        """(drivable flat areas [(local pos, uv, tris, surface)], low walls [structure parts]). tiles: those of the terrain,
        for its resolution beside the steps. fills: other asphalt [(points (n, 2), triangles)], where no wall may stand."""
        import structures as SX
        self._asphalt = None
        self._fills = [(np.asarray(q, float), np.asarray(t, int)) for q, t in fills]
        pads, walls = [], []
        for p in self.pads:
            Q, z, t = self._outline_mesh(p)
            if Q is None:
                continue
            q = np.vstack([e["inner"] for e in p["steps"]] or [np.zeros((0, 2))])
            p["res"] = max([res for tx, ty, res, *_ in tiles if len(q) and
                            np.any((q[:, 0] > tx - res) & (q[:, 0] < tx + 250 + res) & (q[:, 1] > ty - res) & (q[:, 1] < ty + 250 + res))] or [2.5])
            pos = np.column_stack([Q, z])
            t = SX._orient(pos, t, np.tile([0, 0, 1.0], (len(t), 1)))
            if p["fuel"]:
                p["drops"] = self._drops(p, tiles)
            pads.append((pos, Q / 4.0, t, p["surface"]))
            walls += self._step_walls(p)
            # low walls: edges of the hull away from the carriageway where the terrain outside drops
            for e, nrm, arm, wall in self._hull_edges(p):
                if len(e) < 2:
                    continue
                zin, low = self.z_at(p, e, arm), self._beside_step(p, e, arm)
                if wall:
                    walls += self._walls(e, nrm, zin, np.fmin(zin - 1.2, low - 0.3))
                    continue
                for r, by_step in self._open_runs(p, e, nrm, low):
                    if by_step:                            # the ground outside is down at the lower level
                        walls += self._walls(e[r], nrm, zin[r], np.fmin(zin[r] - 1.2, low[r] - 0.3), caps=True)
        return pads, walls

    def edges(self):
        """The open edges of the flat areas (no low wall, off the carriageway): [(points (n, 2), out normals (n, 2),
        heights (n,))], local m, for the strip of earth that goes down from them to the terrain (as a verge)."""
        res = []
        for p in self.pads:
            for e, nrm, arm, wall in self._hull_edges(p):
                if wall or len(e) < 2:
                    continue
                for r, by_step in self._open_runs(p, e, nrm, self._beside_step(p, e, arm)):
                    if not by_step:
                        res.append((e[r], np.tile(nrm, (len(r), 1)), self.z_at(p, e[r], arm)))
        return res

    def drop(self, x, y):
        """True where there must be no trees (inside a flat area, with a 2 m margin)."""
        P = np.column_stack([np.ravel(x), np.ravel(y)])
        out = np.zeros(len(P), bool)
        for p in self.pads:
            out |= p["path"].contains_points(P, radius=2.0) | p["path"].contains_points(P, radius=-2.0)
        return out.reshape(np.shape(x))

    def step_report(self):
        """One line of the log per step with a wall."""
        return [f"viewpoints: wall at a step of up to {(e['hi'] - e['lo']).max():.1f} m between two arms of {p['st'].ref}, "
                f"UTM {e['inner'][:, 0].mean() + X0:.0f} {e['inner'][:, 1].mean() + Y0:.0f}"
                for p in self.pads for e in p.get("steps", ()) if len(e["inner"])]

    def summary(self):
        n = sum(bool(p["fuel"]) for p in self.pads)
        return f"viewpoints: {len(self.pads)} flat areas" + (f", {n} of them petrol stations" if n else "") + (
            " (" + ", ".join(p["name"] for p in self.pads if p["name"])[:120] + ")" if any(p["name"] for p in self.pads) else "")
