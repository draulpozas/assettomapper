"""Car parks of OpenStreetMap: those off the road, with their way in, and the painted bays of all of them.

viewpoints.py already makes a flat area of the car parks that are next to a road of the map. This module adds the others, as those
inside a town, and paints the bays on both.

- Where: amenity=parking, a closed way or a relation (data/osm/car_parks.json, providers/osm.py car_parks(); downloaded by the build
  if missing). Not the underground, multi-storey and rooftop ones, nor those that are kerbside lanes (parking=lane...).
- Way in: the ways of OSM (service, residential... of osm.json) from the car park to a road of the map, up to max_access m, up to
  MAX_WAYS_IN of them. A car park less than TOUCH m from a road needs none. Without any it is left out: nobody could drive to it.
- Outline: the one of OSM and the ways in, cut at the asphalt of every road and at the buildings. It is worked out on a grid of RES m,
  so any shape will do.
- Height: the ground made smooth (a plate over the terrain), joined to the edge of the road. The terrain is levelled under it.
- Ground: asphalt, or the photo of the terrain where OSM says that it is not paved. There it has no paint.
- Bays: those of OSM (amenity=parking_space); else rows on both sides of its aisles (the service ways inside it); else aisles are made
  up, in the direction and place where most bays fit. Perpendicular to the aisle, or parallel where there is no room for that.

Config (optional): CAR_PARKS = dict(max_area=10000, max_access=150, bays=True, remove=[(x, y)]) or None (neither these car parks nor
any paint). remove: no car park and no bays within 30 m of these UTM points (the flat areas of viewpoints.py have their own).
"""
from __future__ import annotations

import heapq
import json

import numpy as np
from contourpy import contour_generator
from matplotlib.path import Path as MPath
from scipy.ndimage import distance_transform_edt, label, map_coordinates
from scipy.spatial import ConvexHull, Delaunay, cKDTree

import mapcfg as M
import osm_areas
import ramps

_C = getattr(M.C, "CAR_PARKS", {})
ON = _C is not None and _C is not False
_C = _C if isinstance(_C, dict) else {}
MIN_AREA = 100.0                                          # m²: a smaller one off the road is a private yard
MAX_AREA = float(_C.get("max_area", 10000.0))
MAX_ACCESS = float(_C.get("max_access", 150.0))
BAYS = bool(_C.get("bays", True))
X0, Y0 = float(M.WIN["x0"]), float(M.WIN["y0"])

NOT_GROUND = ("underground", "multi-storey", "rooftop", "sheds", "carports", "garage_boxes")
KERBSIDE = ("lane", "on_street", "on_kerb", "half_on_kerb", "shoulder")
UNPAVED = ("unpaved", "gravel", "fine_gravel", "compacted", "ground", "dirt", "earth", "grass", "sand", "mud", "pebblestone",
           "grass_paver", "woodchips", "rock")
WAYS_IN = ("service", "residential", "living_street", "unclassified", "tertiary", "secondary", "primary", "road")
RES = 0.5                # m of the grid of the outline (the heights use every second node)
MARGIN = 14.0            # m of that grid around the car park and its ways in
TOUCH = 8.0              # m from the edge of a road: joined to it without a way of OSM
REACH = 4.0              # m from the edge of a road at which a way of OSM has reached it
MAX_WAYS_IN = 3
APART = 15.0             # m between two of them on the road
ACCESS_W, ONEWAY_W, OPEN_W = 5.0, 3.5, 6.0    # m wide: a way in, a one-way one, the joint of a car park that touches the road
EDGE = 0.05              # m between the asphalt of the road and the car park, where they join
CLEAR = 1.0              # m to any other asphalt of a road
HOUSE_GAP = 0.4          # m to a building
LANE_MIN = 2.2           # m: narrower than this no car goes through
KEEP_SHARE = 0.5         # least part of its outline that can be driven to
DROP = 0.10              # m under the edge of the road, as the flat areas of viewpoints.py
SMOOTH = 7.0             # m: bumps of the ground shorter than about 4 times this disappear
MAX_GRADE = 0.18         # a steeper one is left out
SLOPE = 8.0              # m of terrain transition around it
EDGE_W = 1.5             # m of the strip of earth from its edge down to the terrain
MESH = 2.5               # m of its triangles

BAY_W, BAY_D = 2.5, 5.0  # perpendicular bays
PAR_W, PAR_D = 5.5, 2.2  # parallel ones (along the aisle, across it)
AISLE = 3.0              # half of an aisle with bays
AISLE_FREE = 2.4         # half of the lane that no bay may take
LINE_W = 0.10
LIFT = 0.008             # m of the paint over the ground
ROW_MIN = 2              # bays: a shorter row is not painted
SHORT = 0.35             # share of the longest aisle: a shorter one only joins others, and has no bays
ROAD_AISLE = 0.6         # worth of a row that opens straight onto the road, against one with an aisle of its own


# ------------------------------------------------------------------------------------------------ data
def _download():
    if M.OSM_CARPARKS.exists() or getattr(M.C, "SYNTH_ROADS", None) or M.data_invented():
        return
    try:
        from providers import osm
        osm.car_parks()
    except SystemExit as e:
        print(f"WARNING: {M.OSM_CARPARKS.name} NOT downloaded, no car parks off the road and no bays: {e}")


def _elements(f):
    return json.loads(f.read_text(encoding="utf-8")).get("elements", []) if f.exists() else []


def on_ground(tags):
    """Is it a car park on the ground and off the carriageway?"""
    return (tags.get("parking") not in NOT_GROUND + KERBSIDE and tags.get("location") not in ("underground", "roof", "rooftop")
            and not str(tags.get("layer", "0")).startswith("-"))


def load():
    """(car parks [dict(ring, tags)], spaces [(ring, tags)], ways [(points, tags)]) of OSM, local coordinates, open rings."""
    if not ON:
        return [], [], []
    _download()
    tr = M.to_utm()

    def loc(pts):
        x, y = tr.transform([p[0] for p in pts], [p[1] for p in pts])
        return np.column_stack([x, y]) - [X0, Y0]
    parks, spaces, ways = [], [], []
    for e in _elements(M.OSM_CARPARKS):
        tg = e.get("tags") or {}
        if e["type"] == "node" or tg.get("amenity") not in ("parking", "parking_space"):
            continue
        for r in osm_areas.rings(e)[0]:
            if len(r) < 4 or r[0] != r[-1]:
                continue
            if tg["amenity"] == "parking":
                parks.append(dict(ring=loc(r)[:-1], tags=tg))
            else:
                spaces.append((loc(r)[:-1], tg))
    gone = [np.asarray(p, float)[:2] - [X0, Y0] for p in _C.get("remove", [])]
    parks = [p for p in parks if on_ground(p["tags"]) and all(np.linalg.norm(p["ring"].mean(0) - q) > 30 for q in gone)]
    if parks:
        for e in _elements(M.OSM):
            tg = e.get("tags") or {}
            if (e["type"] == "way" and tg.get("highway") in WAYS_IN and len(e.get("geometry") or ()) > 1
                    and tg.get("tunnel", "no") == "no" and tg.get("bridge", "no") == "no"):
                ways.append((loc([(p["lon"], p["lat"]) for p in e["geometry"]]), tg))
    return parks, spaces, ways


# ------------------------------------------------------------------------------------------------ geometry
def _area(g):
    return 0.5 * abs(np.dot(g[:, 0], np.roll(g[:, 1], -1)) - np.dot(np.roll(g[:, 0], -1), g[:, 1]))


def _closed(ring):
    return MPath(np.vstack([ring, ring[:1]]))


def _dense(p, step=0.25, closed=False):
    """Points every step m or less along a line, with its vertices."""
    p = np.vstack([p, p[:1]]) if closed else np.asarray(p, float)
    out = [np.linspace(a, b, max(1, int(np.ceil(np.linalg.norm(b - a) / step))), endpoint=False) for a, b in zip(p[:-1], p[1:])]
    return np.vstack(out + [p[-1:]])


def _length(p):
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


def _thin(p, tol):
    """Douglas-Peucker."""
    if len(p) < 3:
        return p
    a, b = p[0], p[-1]
    n = np.linalg.norm(b - a)
    d = np.linalg.norm(p - a, axis=1) if n < 1e-9 else np.abs((b - a)[0] * (p - a)[:, 1] - (b - a)[1] * (p - a)[:, 0]) / n
    k = int(d.argmax())
    return np.vstack([a, b]) if d[k] <= tol else np.vstack([_thin(p[:k + 1], tol)[:-1], _thin(p[k:], tol)])


def _signed(ring, P):
    """Distance from P to the outline, negative inside."""
    d = cKDTree(_dense(ring, closed=True)).query(P)[0]
    return np.where(_closed(ring).contains_points(P), -d, d)


def _runs(mask):
    """Indices of each run of True."""
    return [r for r in np.split(np.arange(len(mask)), np.flatnonzero(np.diff(mask.astype(int))) + 1) if len(r) and mask[r[0]]]


def _box(ring):
    """Smallest rectangle around a ring: (u, v, u from, u to, v from, v to)."""
    h, best = ring[ConvexHull(ring).vertices], None
    for d in np.roll(h, -1, axis=0) - h:
        u = d / np.linalg.norm(d)
        v = np.array([-u[1], u[0]])
        a, b = h @ u, h @ v
        if best is None or np.ptp(a) * np.ptp(b) < best[0] - 1e-6:
            best = (np.ptp(a) * np.ptp(b), u, v, a.min(), a.max(), b.min(), b.max())
    return best[1:]


def height_on(P, T, q):
    """Height at the points q (n, 2) of the mesh (P (m, 3), T): nan off it."""
    z = np.full(len(q), np.nan)
    if not len(T) or not len(q):
        return z
    A, B, C = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    _, near = cKDTree((A + B + C)[:, :2] / 3).query(q, k=min(16, len(T)))
    for k in near.reshape(len(q), -1).T:
        a, b, c = A[k], B[k], C[k]
        den = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
        den = np.where(np.abs(den) < 1e-12, np.nan, den)
        v = ((q[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (q[:, 1] - a[:, 1])) / den
        w = ((b[:, 0] - a[:, 0]) * (q[:, 1] - a[:, 1]) - (q[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])) / den
        m = np.isnan(z) & (v >= -1e-6) & (w >= -1e-6) & (v + w <= 1 + 1e-6)
        z[m] = (a[:, 2] + v * (b[:, 2] - a[:, 2]) + w * (c[:, 2] - a[:, 2]))[m]
    return z


class _Road:
    """The asphalt of a road (lane: a ramp of a split access, that nothing may join): gap to its edge, and height of the edge."""
    def __init__(self, st, lane=False):
        self.st = st
        n = np.arange(0.0, len(st.xy) - 1 + 1e-9, 0.125)     # rows every 2 m: a point every 25 cm
        i = np.arange(len(st.xy))
        self.row = n
        self.xy = np.column_stack([np.interp(n, i, st.xy[:, 0]), np.interp(n, i, st.xy[:, 1])])
        self.hw = np.interp(n, i, st.hwv)
        near = np.rint(n).astype(int)
        free = np.asarray(getattr(st, "free", np.zeros(len(i), int)))
        ok = np.zeros(len(i), bool) if lane else st.keep & (free == 0) & ~st.no_verge & ~ramps.rows(st)
        self.join = ok[near]                                 # may a car park be joined here?
        self.solid = free[near] != 2                         # not over a tunnel
        self.ground = (free[near] == 0) & (not lane)         # its edge says the height of the ground
        self.tree = cKDTree(self.xy)
        self.lo, self.hi = self.xy.min(0) - 12, self.xy.max(0) + 12

    def near(self, lo, hi):
        return bool((self.lo < hi).all() and (self.hi > lo).all())

    def gap(self, P):
        d, j = self.tree.query(P)
        return d - self.hw[j], j

    def edge_z(self, P, j):
        st, r = self.st, np.arange(len(self.st.xy))
        i = np.rint(self.row[j]).astype(int)
        v = P - st.xy[i]
        s = st.s[i] + (v * st.t[i]).sum(1)
        left = (v * st.left[i]).sum(1) >= 0
        return np.where(left, np.interp(s, st.s, st.edge_z(r, 1)), np.interp(s, st.s, st.edge_z(r, -1)))


class _Ways:
    """Graph of the ways of OSM, with a point every 2 m or less, and what each point has of the roads of the map."""
    def __init__(self, ways, roads):
        ids, self.xy, self.next, self.wide, self.roads = {}, [], [], [], roads
        for p, tg in ways:
            last = None
            for q in _dense(p, 2.0):
                k = (round(float(q[0]), 1), round(float(q[1]), 1))   # ways that meet share a node
                if k not in ids:
                    ids[k] = len(self.xy)
                    self.xy.append(q); self.next.append([]); self.wide.append(0.0)
                i = ids[k]
                self.wide[i] = max(self.wide[i], ONEWAY_W if tg.get("oneway") in ("yes", "-1") else ACCESS_W)
                if last is not None and last != i:
                    w = float(np.linalg.norm(self.xy[i] - self.xy[last]))
                    self.next[i].append((last, w)); self.next[last].append((i, w))
                last = i
        self.xy = np.array(self.xy).reshape(-1, 2)
        n = len(self.xy)
        self.at, self.road = np.full(n, np.inf), np.full(n, -1)
        self.pos, self.join = np.zeros(n, int), np.zeros(n, bool)
        for k, r in enumerate(roads if n else ()):
            g, j = r.gap(self.xy)
            m = g < self.at
            self.at[m], self.road[m], self.pos[m], self.join[m] = g[m], k, j[m], r.join[j[m]]

    def ways_in(self, ring):
        """[(points from the car park to the centreline of the road, width, road, its dense row)], the shortest first."""
        if not len(self.xy):
            return []
        d = _signed(ring, self.xy)
        cost = {int(i): 0.0 for i in np.flatnonzero(d < 1.5)}
        back, done, heap, ends = {}, set(), [(0.0, i) for i in cost], []
        heapq.heapify(heap)
        while heap:
            c, i = heapq.heappop(heap)
            if i in done:
                continue
            done.add(i)
            if self.at[i] < REACH:                            # a road of the map: it ends here
                if self.join[i]:
                    ends.append((c, i))
                continue
            for j, w in self.next[i]:
                e = c + (w if d[j] > 0 else 0.0)
                if e <= MAX_ACCESS and e < cost.get(j, np.inf):
                    cost[j] = e
                    back[j] = i
                    heapq.heappush(heap, (e, j))
        lo, hi = ring.min(0), ring.max(0)
        X, Y = np.meshgrid(np.arange(lo[0], hi[0], 0.5), np.arange(lo[1], hi[1], 0.5))
        deep = np.column_stack([X.ravel(), Y.ravel()])
        own = _signed(ring, deep)
        deep = deep[own <= max(-3.0, 0.9 * own.min())]        # well inside: the way goes on up to there
        out = []
        for _, i in ends:
            if len(out) == MAX_WAYS_IN:
                break
            if any(np.linalg.norm(self.xy[i] - o[0][-2]) < APART for o in out):
                continue
            q, k = [i], i
            while k in back:
                k = back[k]
                q.append(k)
            q = self.xy[q[::-1]]
            if _signed(ring, q[:1])[0] > -3.0:
                q = np.vstack([deep[np.linalg.norm(deep - q[0], axis=1).argmin()], q])
            k, j = int(self.road[i]), int(self.pos[i])
            out.append((np.vstack([q, self.roads[k].xy[j]]), self.wide[i], k, j))
        return out


# ------------------------------------------------------------------------------------------------ the car parks
class CarParks:
    """The car parks of the map. Before the terrain: CarParks(strokes, pads); with it, meshes(); then paint()."""
    def __init__(self, strokes, pads=(), fills=(), data=None, buildings=None):
        """pads: viewpoints.Pads.pads, the car parks that are made already. fills: corner fills [(points, triangles)], asphalt too.
        data: that of load(); buildings: [ring] of the footprints. Without them, those of the map."""
        self.lots, self.pads, self.why, self.found, self.nbays = [], list(pads), {}, 0, 0
        self.painted = []                                     # (pad, ring, tags): the car parks inside the flat areas
        parks, self.spaces, self.ways = load() if data is None else data
        if not parks:
            return
        self.roads = [_Road(st) for st in strokes] + [_Road(o, True) for o in ramps.all_lanes(strokes)]
        self.fills = [np.asarray(q, float)[np.asarray(t, int)] for q, t in fills if len(t)]
        if buildings is None:
            buildings = []
            if M.OSM_BUILDINGS.exists():
                import villages
                buildings = [r for r, _ in villages.load_buildings()[0]]
        self.houses = [np.asarray(r, float) for r in buildings if len(r) > 2]
        self._hc = cKDTree([r.mean(0) for r in self.houses]) if self.houses else None
        graph = None
        for p in sorted(parks, key=lambda p: (-round(_area(p["ring"])), round(p["ring"][0, 0]), round(p["ring"][0, 1]))):
            c = p["ring"].mean(0)
            pad = next((q for q in self.pads if q["path"].contains_point(c)), None)
            if pad is not None:
                self.painted.append((pad, p["ring"], p["tags"]))
                continue
            if not (0 < c[0] < M.WIN["w"] and 0 < c[1] < M.WIN["h"]):
                continue
            self.found += 1
            graph = graph or _Ways(self.ways, self.roads)
            why = self._add(p, graph)
            if why:
                self._left_out(why)

    def _left_out(self, why):
        self.why[why] = self.why.get(why, 0) + 1

    def _beside(self, ring):
        """The way in of a car park next to a road that has none in OSM: as _Ways.ways_in."""
        q, best = _dense(ring, 1.0, closed=True), None
        for k, r in enumerate(self.roads):
            if not r.near(ring.min(0) - TOUCH, ring.max(0) + TOUCH):
                continue
            g, j = r.gap(q)
            g = np.where(r.join[j], g, np.inf)
            if g.min() < min(TOUCH, best[0] if best else np.inf):
                m = np.flatnonzero(g < g.min() + 0.5)         # the middle of the side that is nearest
                i = int(m[len(m) // 2])
                best = (float(g.min()), q[i], k, int(j[i]))
        if best is None:
            return []
        _, a, k, j = best
        b = self.roads[k].xy[j]
        return [(np.array([a + 3.0 * (a - b) / max(np.linalg.norm(a - b), 1e-6), b]), OPEN_W, k, j)]

    def _add(self, p, graph):
        """Makes one car park. Returns why not, or None."""
        ring, tags = p["ring"], p["tags"]
        if not MIN_AREA <= _area(ring) <= MAX_AREA:
            return "too small or too large"
        if any(self.inside(lot, ring.mean(0)[None])[0] for lot in self.lots):
            return "mapped twice"
        ways = graph.ways_in(ring) or self._beside(ring)
        if not ways:
            return "without a way in from a road of the map"
        pts = np.vstack([ring] + [w[0] for w in ways])
        lo, hi = np.floor(pts.min(0) - MARGIN), np.ceil(pts.max(0) + MARGIN)
        if (lo < 0).any() or hi[0] > M.WIN["w"] or hi[1] > M.WIN["h"]:
            return "at the edge of the map"
        gx, gy = np.arange(lo[0], hi[0] + RES / 2, RES), np.arange(lo[1], hi[1] + RES / 2, RES)
        X, Y = np.meshgrid(gx, gy)
        G = np.column_stack([X.ravel(), Y.ravel()])
        # every shape is a distance to its outline, negative inside: min joins two of them, max cuts one with another
        own = _signed(ring, G)
        way = np.full(len(G), np.inf)
        for q, w, *_ in ways:
            way = np.minimum(way, cKDTree(_dense(q)).query(G)[0] - w / 2)
        F = np.minimum(own, way)
        joined = {w[2] for w in ways}
        for k, r in enumerate(self.roads):
            if r.near(lo, hi):                               # it reaches the asphalt only where it is joined to it
                g, j = r.gap(G)
                need = np.where(way < 0.5, EDGE, CLEAR) if k in joined else CLEAR
                F = np.maximum(F, np.where(r.solid[j], need - g, -np.inf))
        for tri in (t for f in self.fills for t in f if (f.reshape(-1, 2).min(0) < hi).all() and (f.reshape(-1, 2).max(0) > lo).all()):
            if (tri.min(0) < hi).all() and (tri.max(0) > lo).all() and _area(tri) > 1e-3:
                F = np.maximum(F, EDGE - _signed(tri, G))
        if self._hc is not None:
            for i in self._hc.query_ball_point((lo + hi) / 2, np.linalg.norm(hi - lo) / 2 + 60):
                h = self.houses[i]
                if (h.min(0) < hi).all() and (h.max(0) > lo).all():
                    F = np.maximum(F, HOUSE_GAP - _signed(h, G))
        F = F.reshape(X.shape)
        # what a car can reach from the road
        core = F < -LANE_MIN / 2
        if not core.any():
            return "no room"
        lab = label(core)[0]
        I = np.flatnonzero(core.ravel())
        near = [np.linalg.norm(G[I] - self.roads[k].xy[j], axis=1) - self.roads[k].hw[j] < LANE_MIN / 2 + 1.0 for _, _, k, j in ways]
        got = np.isin(lab, np.unique(lab.ravel()[I][np.any(near, axis=0)])) & core
        ins = (own < -LANE_MIN / 2).reshape(X.shape)
        if not got.any() or (got & ins).sum() < KEEP_SHARE * ins.sum():
            return "with its way in blocked by a building or another road"
        reach = distance_transform_edt(~got) * RES
        F = np.where(reach < LANE_MIN / 2 + 1.0, F, np.maximum(F, 0.5))     # the pieces out of reach
        lot = dict(ring=ring, tags=tags, F=F, x=gx, y=gy, ways=[w for w, n in zip(ways, near) if n.any()],
                   paved=tags.get("surface") not in UNPAVED)
        lot["outline"] = self._outline(lot)
        if not lot["outline"]:
            return "no room"
        lot["path"] = _closed(max(lot["outline"], key=_area))
        self.lots.append(lot)
        self._flags(lot)
        return None

    def _flags(self, lot):
        """No guardrail, post, wall or wide verge across its ways in."""
        import viewpoints
        for q, w, k, j in lot["ways"]:
            st = self.roads[k].st
            i = int(round(self.roads[k].row[j]))
            r = np.flatnonzero(np.abs(st.s - st.s[i]) <= w / 2 + 2.0)
            side = 1 if (q[-2] - st.xy[i]) @ st.left[i] >= 0 else -1
            st.no_rail[r] = True
            if hasattr(st, "verge_w"):
                st.verge_w[side][r] = np.minimum(st.verge_w[side][r], viewpoints.VERGE_W)
            if hasattr(st, "wall"):
                st.wall[side][r] = np.nan
                st.wall_up[side][r] = False
                if hasattr(st, "wall_tight"):
                    st.wall_tight[side][r] = False

    @staticmethod
    def _outline(lot):
        """Closed lines (open rings) of the outline, with a point every metre or less and at the corners."""
        out = []
        for q in contour_generator(lot["x"], lot["y"], lot["F"]).lines(0.0):
            if len(q) < 4 or np.linalg.norm(q[0] - q[-1]) > 1e-6 or _area(q[:-1]) < 1.0:
                continue
            k = int(np.argmax(np.linalg.norm(q - q[0], axis=1)))
            out.append(_dense(np.vstack([_thin(q[:k + 1], 0.04)[:-1], _thin(q[k:], 0.04)]), 1.0)[:-1])
        return out

    # ---------------------------------------------------------------- where it is
    @staticmethod
    def _f(lot, P):
        """The field of the outline at P: negative inside, about the distance to it."""
        return map_coordinates(lot["F"], [(P[:, 1] - lot["y"][0]) / RES, (P[:, 0] - lot["x"][0]) / RES], order=1, mode="constant", cval=99.0)

    def inside(self, lot, P, margin=0.0):
        return self._f(lot, np.asarray(P, float)) < margin

    def drop(self, x, y, margin=2.0):
        """True where there must be no tree, fence or street light (inside a car park, with a margin)."""
        P = np.column_stack([np.ravel(x), np.ravel(y)])
        out = np.zeros(len(P), bool)
        for lot in self.lots:
            m = (P[:, 0] > lot["x"][0]) & (P[:, 0] < lot["x"][-1]) & (P[:, 1] > lot["y"][0]) & (P[:, 1] < lot["y"][-1])
            if m.any():
                out[m] |= self.inside(lot, P[m], margin)
        return out.reshape(np.shape(x))

    def areas(self):
        """[dict(path=outline)] for rocks.KeepOut, as the flat areas of viewpoints.py."""
        return [dict(path=lot["path"]) for lot in self.lots]

    # ---------------------------------------------------------------- heights and mesh
    def _heights(self, lot, ground):
        """Fills lot["Z"], every 2 RES m: the terrain made smooth and joined to the roads. False if it is too steep."""
        from scipy.sparse import coo_matrix, diags
        from scipy.sparse.linalg import spsolve
        X, Y = np.meshgrid(lot["x"][::2], lot["y"][::2])
        res = 2 * RES
        near = distance_transform_edt(lot["F"][::2, ::2] >= 0) * res <= 3.0
        idx = np.full(X.shape, -1)
        idx[near] = np.arange(near.sum())
        P = np.column_stack([X[near], Y[near]])
        z = ground(P[:, 0], P[:, 1])
        w = np.where(np.isfinite(z), 1.0, 0.0)
        z = np.where(np.isfinite(z), z, 0.0)
        best = np.full(len(P), np.inf)
        for r in self.roads:
            if not r.near(P.min(0), P.max(0)):
                continue
            g, j = r.gap(P)
            m = (g < 1.0) & r.ground[j] & (g < best)
            if m.any():
                z[m] = r.edge_z(P[m], j[m]) - DROP
                w[m], best[m] = 1e4, g[m]
        n, A = len(P), None
        for nodes, k in (((idx[:, :-2], idx[:, 1:-1], idx[:, 2:]), np.array([1.0, -2.0, 1.0])),       # the bending of a plate
                         ((idx[:-2], idx[1:-1], idx[2:]), np.array([1.0, -2.0, 1.0])),
                         ((idx[:-1, :-1], idx[:-1, 1:], idx[1:, :-1], idx[1:, 1:]), np.sqrt(2.0) * np.array([1.0, -1.0, -1.0, 1.0]))):
            m = np.logical_and.reduce([q >= 0 for q in nodes])
            c = np.column_stack([q[m] for q in nodes])
            D = coo_matrix((np.tile(k, len(c)), (np.repeat(np.arange(len(c)), len(k)), c.ravel())), (len(c), n)).tocsr()
            A = D.T @ D if A is None else A + D.T @ D
        z = spsolve(((SMOOTH / res) ** 4 * A + diags(w + 1e-9)).tocsc(), w * z)
        Z = np.full(X.shape, np.nan)
        Z[near] = z
        gy, gx = np.gradient(Z, res)
        g = np.hypot(gx, gy)[(lot["F"][::2, ::2] < 0)]
        g = g[np.isfinite(g)]
        lot["grade"] = float(np.percentile(g, 95)) if len(g) else 0.0
        i, j = distance_transform_edt(~near, return_distances=False, return_indices=True)
        lot["Z"] = Z[i, j]                                    # out of it, the height of the nearest point
        return lot["grade"] <= MAX_GRADE

    @staticmethod
    def z_at(lot, P):
        return map_coordinates(lot["Z"], [(P[:, 1] - lot["y"][0]) / (2 * RES), (P[:, 0] - lot["x"][0]) / (2 * RES)], order=1, mode="nearest")

    def meshes(self, tiles, ground):
        """Heights, meshes and terrain of the car parks. ground(x, y): height of the terrain, with the roads already in it. The tiles
        change in place. Returns ([(pos (n, 3), uv, triangles, paved)], terrain vertices levelled)."""
        made = []
        for lot in self.lots:
            if not self._heights(lot, ground):
                self._left_out("too steep")
                continue
            Q, T = self._mesh(lot)
            if not len(T):
                self._left_out("no room")
                continue
            lot["mesh"] = np.column_stack([Q, self.z_at(lot, Q)]), T
            made.append(lot)
        self.lots = made
        n = sum(self._terrain(lot, tiles) for lot in made)
        return [(lot["mesh"][0], lot["mesh"][0][:, :2] / 4.0, lot["mesh"][1], lot["paved"]) for lot in made], n

    def _mesh(self, lot):
        """(points (n, 2), triangles) of the ground: Delaunay of the outline and a grid, without the triangles outside."""
        B = np.vstack(lot["outline"])
        lo, hi = B.min(0), B.max(0)
        X, Y = np.meshgrid(np.arange(lo[0], hi[0], MESH) + 0.013, np.arange(lo[1], hi[1], MESH) + 0.017)
        G = np.column_stack([X.ravel(), Y.ravel()])
        G = G[self._f(lot, G) < -0.8]
        keep = np.ones(len(B), bool)
        for i, j in sorted(cKDTree(B).query_pairs(0.2)):
            if keep[i] and keep[j]:
                keep[j] = False
        Q = np.vstack([B[keep], G])
        T = Delaunay(Q).simplices
        a, b, c = Q[T[:, 0]], Q[T[:, 1]], Q[T[:, 2]]
        area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        ok = (np.abs(area) > 2e-3) & (self._f(lot, (a + b + c) / 3) < 0.0)
        for u, v in ((a, b), (b, c), (c, a)):                # not across a corner of the outline
            ok &= self._f(lot, (u + v) / 2) < 0.35
        T = np.where((area < 0)[:, None], T[:, [0, 2, 1]], T)[ok]
        used, inv = np.unique(T.ravel(), return_inverse=True)
        return Q[used], inv.reshape(-1, 3)

    def _terrain(self, lot, tiles):
        """Levels the terrain under the car park, in the tiles, with a short slope around it."""
        lo, hi = np.array([lot["x"][0], lot["y"][0]]), np.array([lot["x"][-1], lot["y"][-1]])
        D = distance_transform_edt(lot["F"] >= 0) * RES
        roads = [r for r in self.roads if r.near(lo, hi)]
        n = 0
        for tx, ty, res, X, Y, H in tiles:
            if tx + 250 < lo[0] or tx > hi[0] or ty + 250 < lo[1] or ty > hi[1]:
                continue
            near = (X >= lo[0]) & (X <= hi[0]) & (Y >= lo[1]) & (Y <= hi[1])
            if not near.any():
                continue
            P = np.column_stack([X[near], Y[near]])
            d = map_coordinates(D, [(P[:, 1] - lo[1]) / RES, (P[:, 0] - lo[0]) / RES], order=1)
            d = np.maximum(d - (res + 0.5), 0.0)              # the cells that it touches, whole
            w = np.clip(1 - d / SLOPE, 0, 1)
            w = w * w * (3 - 2 * w)
            for r in roads:                                  # the terrain of the roads stays as it is, but at the joint
                w = np.where(d > 0, w * np.clip(r.gap(P)[0] / 2.0, 0, 1), w)
            H[near] = w * (self.z_at(lot, P) - 0.15) + (1 - w) * H[near]
            n += int((w > 0).sum())
        return n

    def edges(self):
        """Edges that are not at a road: [(points (n, 2), out normals, heights)], for the strip of earth down to the terrain."""
        res = []
        for lot in self.lots:
            for q in lot["outline"]:
                e = np.vstack([q, q[:1]])
                t = np.gradient(e, axis=0)
                t[0] = t[-1] = e[1] - e[-2]
                nrm = np.column_stack([t[:, 1], -t[:, 0]]) / np.maximum(np.linalg.norm(t, axis=1), 1e-6)[:, None]
                if np.median(self._f(lot, e + nrm * 0.6) - self._f(lot, e - nrm * 0.6)) < 0:
                    nrm = -nrm
                ok = np.ones(len(e), bool)
                for r in self.roads:
                    if r.near(e.min(0) - 3, e.max(0) + 3):
                        for p, least in ((e, 0.95), (e + nrm * EDGE_W, 0.3)):
                            g, j = r.gap(p)
                            ok &= (g > least) | ~r.solid[j]
                if not ok.all():                             # start at a road, so no run is cut in two
                    k = int(np.flatnonzero(~ok)[0])
                    e, nrm, ok = (np.roll(v[:-1], -k, axis=0) for v in (e, nrm, ok))
                res += [(e[r], nrm[r], self.z_at(lot, e[r])) for r in _runs(ok) if len(r) >= 2]
        return res

    # ---------------------------------------------------------------- the paint
    def paint(self, pads=()):
        """After the meshes: [(pos (n, 3), uv, triangles)] of the lines of the bays. pads: [(pos, uv, triangles, surface)] of
        viewpoints.Pads.meshes()."""
        self.nbays, out = 0, []
        if not BAYS:
            return out
        for lot in self.lots:
            if lot["paved"]:
                out += self._draw(lot["ring"], lot["mesh"], lambda P, lot=lot: self._f(lot, P) < -0.15, [w[0] for w in lot["ways"]], None)
        for pad, ring, tags in self.painted:
            if tags.get("surface") in UNPAVED or any(len(e["inner"]) for e in pad.get("steps", ())):
                continue                                     # two levels with a wall between them: no paint
            mesh = next(((P, T) for P, _, T, _ in pads if pad["path"].contains_point(P[:, :2].mean(0))
                         and np.abs(P[:, :2].mean(0) - pad["hull"].mean(0)).max() < 30.0), None)
            if mesh is None:
                continue
            st, rows = pad["st"], pad["rows"]
            i = int(rows[np.linalg.norm(st.xy[rows] - ring.mean(0), axis=1).argmin()])
            road = (st.xy[i], st.t[i] / np.linalg.norm(st.t[i]), float(st.hwv[i]))
            out += self._draw(ring, mesh, lambda P, mesh=mesh: np.isfinite(height_on(*mesh, P)), [], road)
        return out

    def _draw(self, ring, mesh, can, ways_in, road):
        rows, out = self.rows(ring, can, ways_in, road), []
        self.nbays += sum(n for n, _ in rows)
        for a, b in (q for _, lines in rows for q in lines):
            L = np.linalg.norm(b - a)
            if L < 0.5:
                continue
            u = (b - a) / L
            v = np.array([-u[1], u[0]]) * LINE_W / 2
            q = a + np.linspace(0, L, int(np.ceil(L / 0.8)) + 1)[:, None] * u
            P = np.stack([q + v, q - v], 1).reshape(-1, 2)
            z = height_on(*mesh, P)
            if not np.isfinite(z).all():
                continue
            s = np.repeat(np.linalg.norm(q - a, axis=1), 2) / 4.0 + (a[0] * 0.37) % 1
            k = np.arange(len(q) - 1)[:, None] * 2
            out.append((np.column_stack([P, z + LIFT]), np.column_stack([np.tile([0.1, 0.9], len(q)), s]),
                        np.vstack([k + [0, 1, 2], k + [2, 1, 3]])))
        return out

    def rows(self, ring, can, ways_in, road):
        """[(number of bays, [lines (a, b)])] of a car park. can(P): may there be paint? ways_in: lanes to it. road: (point, direction,
        half-width) of the road that it is open to, or None."""
        path = _closed(ring)
        mapped = [(r, tg) for r, tg in self.spaces if path.contains_point(r.mean(0))]
        lanes, aisles = self._lanes(ring, path)
        if mapped:
            return self._spaces(mapped, lanes + ways_in, can)
        # where there may be bays, on a grid: thousands of places are tried
        lo, res = ring.min(0) - 1.0, 0.2
        nx, ny = (np.ceil((ring.max(0) + 1.0 - lo) / res) + 1).astype(int)
        X, Y = np.meshgrid(lo[0] + np.arange(nx) * res, lo[1] + np.arange(ny) * res)
        G = np.column_stack([X.ravel(), Y.ravel()])
        free = path.contains_points(G, radius=0.1) | path.contains_points(G, radius=-0.1)
        free[free] = can(G[free])
        free = free.reshape(X.shape)

        def box(P):
            j, i = np.rint((P - lo) / res).astype(int).T
            ok = (i >= 0) & (j >= 0) & (i < ny) & (j < nx)
            return ok & free[np.clip(i, 0, ny - 1), np.clip(j, 0, nx - 1)]
        if lanes:
            return self._along(aisles or lanes, lanes + ways_in, box)
        return self._invent(ring, path, box, ways_in, road)

    def _lanes(self, ring, path):
        """The stretches of the ways of OSM inside the car park: (all, those that are tagged as aisles)."""
        out, aisles, lo, hi = [], [], ring.min(0), ring.max(0)
        for p, tg in self.ways:
            if (p.max(0) < lo).any() or (p.min(0) > hi).any():
                continue
            q = _dense(p, 0.5)
            new = [_thin(q[r], 0.4) for r in _runs(path.contains_points(q)) if len(r) > 1 and _length(q[r]) >= 4.0]
            out += new
            if tg.get("service") == "parking_aisle":
                aisles += new
        return out, aisles

    @staticmethod
    def _spaces(mapped, lanes, can):
        """Lines of the bays drawn in OSM: the sides that do not face the aisle, each once."""
        tree = cKDTree(np.vstack([_dense(q, 0.5) for q in lanes])) if lanes else None
        out, seen = [], []
        for ring, tags in mapped:
            u, v, a0, a1, b0, b1 = _box(ring)
            n = str(tags.get("capacity", ""))
            n = int(n) if n.isdigit() and 0 < int(n) < 200 else 1
            if n == 1 and _area(ring) > 25:                  # a whole row in one outline
                n = max(1, int(round(max(a1 - a0, b1 - b0) / BAY_W)))
            if (n > 1) == (a1 - a0 < b1 - b0):               # u along the row, or across a single bay
                u, v, a0, a1, b0, b1 = v, -u, b0, b1, -a1, -a0
            sides = [(c * u + b0 * v, c * u + b1 * v) for c in np.linspace(a0, a1, n + 1)]
            ends = [(a0 * u + b * v, a1 * u + b * v) for b in (b0, b1)]
            if tree is None:                                 # not known where the aisle is: only between bays
                lines = sides
            else:
                every = ends if n > 1 else ends + sides
                front = int(np.argmin([tree.query((p + q) / 2)[0] for p, q in every]))
                lines = [q for k, q in enumerate(ends + sides) if k != front]
            new = []
            for p, q in lines:
                mid, w = (p + q) / 2, (q - p) / max(np.linalg.norm(q - p), 1e-6)
                if any(np.linalg.norm(mid - m) < 0.6 and abs(w @ o) > 0.95 for m, o in seen) or not can(np.linspace(p, q, 8)).all():
                    continue
                seen.append((mid, w))
                new.append((p, q))
            out.append((n, new))
        return out

    @staticmethod
    def _along(lanes, every, box, quick=False):
        """Rows of bays on both sides of the lanes, the longest first. every: all the lanes, that no bay may take. quick: to compare
        parallel aisles, whose bays never meet: coarser, and without looking for bays over others."""
        ds = 0.5 if quick else 0.25
        tree = cKDTree(np.vstack([_dense(q, 0.5) for q in every]))
        taken, out = [], []                                  # taken: (centre, u, v, along u, along v) of each bay

        def points(c, u, v, a, b):
            x, y = np.meshgrid(np.linspace(-a / 2, a / 2, 3 if quick else 4), np.linspace(-b / 2, b / 2, 4 if quick else 6))
            return c + x.ravel()[:, None] * u + y.ravel()[:, None] * v

        def over(P, c, u, v, a, b):
            return ((np.abs((P - c) @ u) < a / 2 - 0.05) & (np.abs((P - c) @ v) < b / 2 - 0.05)).any()

        def row(p, u, v, L, along, deep):
            """Bays along the stretch of L m from p: [s where each one starts], by runs."""
            s = np.arange(0.0, L - along + 1e-6, ds)
            if not len(s):
                return []
            one = points(p + along / 2 * u + (AISLE + deep / 2) * v, u, v, along, deep)
            P = (one[None] + s[:, None, None] * u).reshape(-1, 2)
            ok = box(P)
            ok[ok] = tree.query(P[ok])[0] >= AISLE_FREE
            ok = ok.reshape(len(s), -1).all(1)
            runs, k, step, last = [], 0, int(round(along / ds)), None
            while k < len(s):
                c = p + (s[k] + along / 2) * u + (AISLE + deep / 2) * v
                if not ok[k] or not quick and any(np.linalg.norm(c - t[0]) < 8.0 and (over(one + s[k] * u, *t) or over(points(*t), c, u, v, along, deep))
                                    for t in taken):
                    k += 1
                    continue
                if last == k:
                    runs[-1].append(s[k])
                else:
                    runs.append([s[k]])
                k += step
                last = k
            return [r for r in runs if len(r) >= ROW_MIN]
        parts = sorted(((round(float(np.linalg.norm(b - a)), 1), a, b) for q in lanes for a, b in zip(q[:-1], q[1:])), key=lambda e: -e[0])
        for L, a, b in parts:
            if L < max(ROW_MIN * BAY_W, SHORT * parts[0][0]):
                continue
            u = (b - a) / L
            for v in (np.array([-u[1], u[0]]), np.array([u[1], -u[0]])):
                along, deep = BAY_W, BAY_D
                runs = row(a, u, v, L, along, deep)
                if not runs:
                    along, deep = PAR_W, PAR_D
                    runs = row(a, u, v, L, along, deep)
                for r in runs:
                    p = a + AISLE * v
                    lines = [(p + s * u, p + s * u + deep * v) for s in (*r, r[-1] + along)]
                    if deep == PAR_D:                        # parallel: also the line next to the aisle
                        lines.append((p + r[0] * u, p + (r[-1] + along) * u))
                    taken += [(p + (s + along / 2) * u + deep / 2 * v, u, v, along, deep) for s in r]
                    out.append((len(r), lines))
        return out

    def _invent(self, ring, path, box, ways_in, road):
        """Aisles where OSM has none: straight ones, along a side of the car park or of the road, where most bays fit."""
        h = ring[ConvexHull(ring).vertices]
        d = np.roll(h, -1, axis=0) - h
        size = np.linalg.norm(d, axis=1)
        dirs = [d[k] / size[k] for k in np.argsort(-size)[:2]]
        dirs = ([road[1]] if road is not None else []) + dirs
        dirs.append(np.array([-dirs[0][1], dirs[0][0]]))
        best, tried, module = (0.0, []), [], 2 * (AISLE + BAY_D)
        for u in dirs:
            if any(abs(u @ t) > 0.999 for t in tried):
                continue
            tried.append(u)
            v = np.array([-u[1], u[0]])
            a, b = ring @ u, ring @ v
            out = AISLE + 0.5 if road is not None else 0.0    # the road can be the aisle
            for n in sorted({1, max(1, int((np.ptp(b) + 1.0) // module))}):
                for c in np.arange(b.min() - out, b.max() - (n - 1) * module + out, 0.5 if np.ptp(b) < 25 else 1.0):
                    aisles, worth = [], 1.0
                    for k in range(n):
                        q = np.arange(a.min(), a.max() + 0.25, 0.5)[:, None] * u + (c + k * module) * v
                        m = path.contains_points(q)
                        if m.any():
                            aisles.append(q[m][[0, -1]])
                        elif road is not None and n == 1 and np.abs((q - road[0]) @ [-road[1][1], road[1][0]]).max() < road[2] + 0.5:
                            aisles.append(q[[0, -1]])
                            worth = ROAD_AISLE
                    if len(aisles) < n:
                        continue
                    links = self._links(aisles, ways_in, road, u) if worth == 1.0 else []
                    every = aisles + links + ways_in
                    score = worth * sum(k for k, _ in self._along(aisles, every, box, True)) - 0.1 * n
                    if score > best[0]:
                        best = (score, (aisles, every))
        return self._along(*best[1], box) if best[1] else []

    @staticmethod
    def _links(aisles, ways_in, road, u):
        """Lanes that join the aisles with each other and with the way in."""
        out = []
        if ways_in:
            doors = [w[0] for w in ways_in]                   # where each way in gets into the car park
        else:
            doors = [road[0] + ((aisles[0].mean(0) - road[0]) @ road[1]) * road[1]]
        if len(aisles) > 1:                                  # across the ends that are nearest to it
            k = int(np.argmin([np.linalg.norm(doors[0] - np.mean([q[e] for q in aisles], axis=0)) for e in (0, 1)]))
            off = (3.0 if k == 0 else -3.0) * u
            out.append(np.array([aisles[0][k] + off, aisles[-1][k] + off]))
        for p in doors:
            best = None
            for a, b in aisles:
                L = max(np.linalg.norm(b - a), 1e-6)
                q = a + np.clip((p - a) @ (b - a) / L, min(2.5, L / 2), max(L - 2.5, L / 2)) * (b - a) / L
                if best is None or np.linalg.norm(q - p) < best[0]:
                    best = (np.linalg.norm(q - p), q)
            if best[0] > 0.5:
                out.append(np.array([p, best[1]]))
        return out

    # ---------------------------------------------------------------- log
    def summary(self):
        text = f"car parks: {len(self.lots)} of {self.found} off the road in OSM"
        if self.why:
            text += "; left out: " + ", ".join(f"{n} {w}" for w, n in sorted(self.why.items(), key=lambda q: -q[1]))
        return text


def texture(rng, h=256, w=16):
    """Worn white paint (RGBA, 0..1), 4 m long."""
    from scipy.ndimage import gaussian_filter
    n = gaussian_filter(rng.standard_normal((h, w)), (2.0, 1.0), mode="wrap")
    wear = np.clip(0.8 + 0.12 * n / n.std(), 0.4, 1.0)
    n = gaussian_filter(rng.standard_normal((h, w)), (3.0, 2.0), mode="wrap")
    img = np.zeros((h, w, 4), np.float32)
    img[..., :3] = (0.84 * wear)[..., None]
    img[..., 3] = n / n.std() > -1.7
    return img
