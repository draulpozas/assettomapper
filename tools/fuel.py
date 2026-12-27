"""Petrol stations next to the roads: a paved area to drive through, canopy, pumps and a price sign, all of an invented brand.

They come from OSM (data/osm/fuel.json, providers/osm.py fuel(); downloaded by the build if missing): amenity=fuel, a point or
an outline, and the building=roof around, which say where the canopy is. Only those next to a road of the map.
- The ground is a flat area of viewpoints.py (joined to the edge of the road, with the terrain levelled under it): the outline
  of OSM or, for a point, a typical one around the canopy.
- The canopy has the place and the size of the building=roof. Its sides follow the nearest road, unless the outline is clearly
  turned (more than SNAP degrees). Without a building=roof it is a typical one, parallel to the road, in the nearest place clear
  of buildings and asphalt.
- Pumps and pillars stand on kerbed islands along the canopy. Pillars, pumps and sign have collision; the islands can be driven on.
- villages.py builds no house on the footprints that are the canopy (covers()).
At night CSP lights the lamps under the canopy, its edge and the sign (EXT).

Refuelling (refuel=True, off by default, not tried in the game yet): a CSP script fills the tank of a car that stops next to a
pump. It needs CSP's extended physics in surfaces.ini, and with that the track does not load without CSP.

Config (optional): FUEL_STATIONS = dict(add=[(x, y)], remove=[(x, y)], refuel=False) or None. add: UTM points of stations that OSM
does not have; remove: no station within 40 m of these UTM points.
"""
from __future__ import annotations

import json
import zlib

import numpy as np
from matplotlib.path import Path as MPath
from scipy.spatial import ConvexHull, cKDTree

import mapcfg as M
import osm_areas
import ramps

_F = getattr(M.C, "FUEL_STATIONS", {})
ON = _F is not None and _F is not False
_F = _F if isinstance(_F, dict) else {}
X0, Y0 = float(M.WIN["x0"]), float(M.WIN["y0"])

MAX_DIST = 25.0          # m from the asphalt to the outline (that of viewpoints.py)
NODE_DIST = 45.0         # m from the asphalt to a station that is only a point
AREA = (150.0, 10000.0)  # m² of an outline: a smaller one is the shop or the canopy, a larger one a whole service area
ROOF_AREA = (25.0, 1500.0)
ROOF_R = 35.0            # m from a point to the building=roof of its canopy
SAME = 30.0              # m: two stations nearer than this on one side of a road are the same one, mapped twice
SNAP = 20.0              # degrees between canopy and road up to which it is put parallel
TYPICAL = ((14.0, 12.0), (12.0, 7.0))    # m along and across the road of a canopy that is not in OSM: two rows of pumps, or one
CLEAR = 4.7              # m under the canopy, at the highest point of the ground
DECK = 0.9               # m of thickness of the canopy
ISLAND_W, ISLAND_H, CHAMFER = 1.1, 0.12, 0.12
PUMP = (0.9, 0.5, 1.75)  # along the island, across, height
SIGN = (1.8, 0.35, 6.0)  # across the road, along it, height
SOLID_GAP = 1.0          # m from anything solid to any asphalt of a road
LIVERIES = (((22, 112, 118), (240, 240, 236)), ((118, 34, 62), (242, 236, 222)), ((58, 70, 84), (196, 214, 92)))
POINTS = "fuel.json"     # in build/: pumps of the built track, for the refuelling script
SCRIPT = "fuel_stations.lua"


# ------------------------------------------------------------------------------------------------ where they are
def _download():
    """The file of the map, downloaded if it is missing (optional: the build goes on without it)."""
    if M.OSM_FUEL.exists() or getattr(M.C, "SYNTH_ROADS", None) or M.data_invented():
        return
    try:
        from providers import osm
        osm.fuel()
    except SystemExit as e:
        print(f"WARNING: {M.OSM_FUEL.name} NOT downloaded, no petrol stations: {e}")


def load():
    """(stations [dict(xy, ring or None, tags)], roofs [ring]) of OSM, in local coordinates; open rings."""
    if not ON:
        return [], []
    _download()
    found, roofs = [], []
    els = json.loads(M.OSM_FUEL.read_text(encoding="utf-8")).get("elements", []) if M.OSM_FUEL.exists() else []
    tr = M.to_utm()

    def loc(pts):
        x, y = tr.transform([p[0] for p in pts], [p[1] for p in pts])
        return np.column_stack([x, y]) - [X0, Y0]

    for e in els:
        tags = e.get("tags") or {}
        fuel = tags.get("amenity") == "fuel"
        if e["type"] == "node":
            if fuel:
                found.append(dict(xy=loc([(e["lon"], e["lat"])])[0], ring=None, tags=tags))
            continue
        for r in osm_areas.rings(e)[0]:
            if len(r) < 4 or r[0] != r[-1]:
                continue
            ring = loc(r)[:-1]
            if tags.get("building") == "roof":
                roofs.append(ring)
            if fuel:                                       # on the roof or the shop itself: only its place counts
                whole = tags.get("building", "no") == "no" and AREA[0] <= _area(ring) <= AREA[1]
                found.append(dict(xy=_centre(ring), ring=ring if whole else None, tags=tags))
    for p in _F.get("add", []):
        found.append(dict(xy=np.asarray(p, float)[:2] - [X0, Y0], ring=None, tags={}))
    gone = [np.asarray(p, float)[:2] - [X0, Y0] for p in _F.get("remove", [])]
    return [s for s in found if all(np.linalg.norm(s["xy"] - q) > 40 for q in gone)], roofs


def _area(g):
    return 0.5 * abs(np.dot(g[:, 0], np.roll(g[:, 1], -1)) - np.dot(np.roll(g[:, 0], -1), g[:, 1]))


def _centre(g):
    """Centroid of an open ring (not the mean of its vertices, which a side with many of them pulls)."""
    q = g - g[0]
    n = np.roll(q, -1, axis=0)
    c = q[:, 0] * n[:, 1] - n[:, 0] * q[:, 1]
    return g[0] + ((q + n) * c[:, None]).sum(0) / (3 * c.sum()) if abs(c.sum()) > 1e-6 else g.mean(0)


def _closed(ring):
    return MPath(np.vstack([ring, ring[:1]]))


def _rect(c, u, a, b):
    """Corners, counter-clockwise, of a rectangle: centre, unit vector of the side of a m, the other side of b m."""
    v = np.array([-u[1], u[0]])
    return np.array([c + sx * a / 2 * u + sy * b / 2 * v for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


def _grid(c, u, a, b, step=1.0):
    v = np.array([-u[1], u[0]])
    x = np.linspace(-a / 2, a / 2, max(2, int(np.ceil(a / step)) + 1))
    y = np.linspace(-b / 2, b / 2, max(2, int(np.ceil(b / step)) + 1))
    X, Y = np.meshgrid(x, y)
    return c + X.ravel()[:, None] * u + Y.ravel()[:, None] * v


def _roof_box(ring, t):
    """(centre, u, length along u, width) of the canopy of a building=roof. u: its side nearest to the direction t of the road,
    and t itself if they are less than SNAP degrees apart."""
    h = ring[ConvexHull(ring).vertices]
    best = None
    for d in np.roll(h, -1, axis=0) - h:                  # smallest rectangle around it
        d = d / np.linalg.norm(d)
        p, q = h @ d, h @ [-d[1], d[0]]
        a, b = np.ptp(p), np.ptp(q)
        if best is None or a * b < best[0]:
            best = (a * b, d, a, b, (p.max() + p.min()) / 2 * d + (q.max() + q.min()) / 2 * np.array([-d[1], d[0]]))
    whole, d, a, b, c = best
    if abs(d @ t) < np.sqrt(0.5):
        d, a, b = np.array([-d[1], d[0]]), b, a
    d = d if d @ t > 0 else -d
    if d @ t > np.cos(np.radians(SNAP)):
        d = t
    k = np.sqrt(min(1.0, _area(ring) / whole / 0.95))     # not a rectangle: one of its area
    return c, d, a * k, b * k


class Buildings:
    """Footprints of the map around the stations."""
    def __init__(self, rings):
        self.rings = [np.asarray(r, float) for r in rings]
        self.c = cKDTree([r.mean(0) for r in self.rings]) if self.rings else None

    def near(self, c, r=80.0):
        return [self.rings[i] for i in sorted(self.c.query_ball_point(c, r))] if self.c is not None else []


def _hits(P, corners, rings):
    """Points P, all over a rectangle with these corners, or the vertices of the rings in it: do they overlap?"""
    box = _closed(corners)
    return any(_closed(r).contains_points(P).any() or box.contains_points(r).any() for r in rings)


class Stations:
    """The petrol stations of the map. Before the terrain: outlines() for viewpoints.Pads; then bind() with the Pads made."""
    def __init__(self, strokes, found=None, buildings=None):
        """found: that of load(); buildings: [ring] of the footprints. Without them, those of the map."""
        self.list, self.why, self.total, self.lost = [], {}, 0, 0
        stations, roofs = load() if found is None else found
        self.total = len(stations)
        if not stations:
            return
        if buildings is None:
            buildings = []
            if M.OSM_BUILDINGS.exists():
                import villages
                buildings = [r for r, _ in villages.load_buildings()[0]]
        self.strokes = strokes
        lanes = [*strokes, *ramps.all_lanes(strokes)]
        self._road = cKDTree(np.vstack([o.xy for o in lanes])), np.concatenate([o.hwv for o in lanes])
        self.blds = Buildings(buildings)
        taken = []
        # outlines first: a point is often a second copy of one
        for s in sorted(stations, key=lambda s: (s["ring"] is None, round(s["xy"][0]), round(s["xy"][1]))):
            why = self._add(s, roofs, taken)
            if why:
                self.why[why] = self.why.get(why, 0) + 1

    def _gap(self, P):
        """Distance from the points to the edge of the nearest asphalt."""
        tree, h = self._road
        d, i = tree.query(P, k=min(8, len(h)))              # the nearest edge can be that of a wider road a little further
        return (d - h[i]).min(1)

    def _nearest(self, p):
        """(gap to the edge, road, row) of the road at ground level nearest to a point, or None."""
        best = None
        for st in self.strokes:
            ok = np.flatnonzero(st.keep & (st.free == 0) & ~st.no_verge & ~ramps.rows(st))
            if len(ok):
                d = np.linalg.norm(st.xy[ok] - p, axis=1)
                k = int(d.argmin())
                if best is None or d[k] - st.hwv[ok[k]] < best[0]:
                    best = (float(d[k] - st.hwv[ok[k]]), st, int(ok[k]))
        return best

    def _add(self, s, roofs, taken):
        ring, xy = s["ring"], s["xy"]
        if not (0 < xy[0] < M.WIN["w"] and 0 < xy[1] < M.WIN["h"]):
            return "outside the map"
        near = self._nearest(xy)
        if near is None:
            return "not next to a road"
        gap, st, i = near
        if ring is not None:
            gap = self._gap(np.vstack([np.linspace(a, b, 20) for a, b in zip(ring, np.roll(ring, -1, 0))])).min()
        if gap > (NODE_DIST if ring is None else MAX_DIST):
            return "not next to a road"
        t = st.t[i] / np.linalg.norm(st.t[i])
        side = 1 if (xy - st.xy[i]) @ st.left[i] >= 0 else -1
        n = side * np.array([-t[1], t[0]])
        for o, o_side, o_xy, o_ring in taken:
            if o is st and o_side == side and (np.linalg.norm(xy - o_xy) < SAME or
                                               (o_ring is not None and _closed(o_ring).contains_point(xy))):
                return "mapped twice"
        area = _closed(ring) if ring is not None else None
        boxes = []
        for r in roofs:
            c = _centre(r)
            if not (area.contains_point(c) if area else np.linalg.norm(c - xy) < ROOF_R):
                continue
            if not ROOF_AREA[0] <= _area(r) <= ROOF_AREA[1]:
                continue
            box = _roof_box(r, t)
            # on its own side of the road: the station across it has its own
            if min(box[2:]) >= 3.5 and (c - st.xy[i]) @ n > 0 and self._gap(_grid(*box)).min() > 0.5:
                boxes.append(box)
        if not boxes:
            box = self._typical(xy, st, i, t, n, area)
            if box is None and ring is None:
                return "no room for its canopy"
            boxes = [box] if box else []
        typical = ring is None
        if typical:                                        # typical outline: the canopies, and room to drive around them
            P = np.vstack([_rect(*b) for b in boxes]) - st.xy[i]
            al, la, e = P @ t, P @ n, st.hwv[i]
            a0, a1, b1 = al.min() - 10, al.max() + 10, la.max() + 5
            ring = np.array([st.xy[i] + a * t + b * n for a, b in ((a0, e + 0.5), (a1, e + 0.5), (a1, b1), (a0, b1))])
        seed = zlib.crc32(repr((int(round(xy[0] / 5)), int(round(xy[1] / 5)))).encode())
        self.list.append(dict(ring=ring, boxes=boxes, st=st, side=side, t=t, typical=typical, livery=seed % len(LIVERIES), xy=xy,
                              name=s["tags"].get("name", "")))
        taken.append((st, side, xy, ring))
        return None

    def _typical(self, xy, st, i, t, n, area):
        """The canopy (centre, u, a, b) of a station without a building=roof: in the free place nearest to xy, or None."""
        lat = float((xy - st.xy[i]) @ n)
        rings = self.blds.near(xy)
        best = None
        for k, (a, b) in enumerate(TYPICAL):
            low = st.hwv[i] + b / 2 + 4.5                  # a lane between the road and the canopy
            for la in sorted({low, max(low, lat), *(max(low, lat) + d for d in (-8, -4, 4, 8))}):
                for al in range(-24, 25, 4):
                    c = st.xy[i] + al * t + la * n
                    cost = np.linalg.norm(c - xy) + 10 * k
                    if la < low or la - st.hwv[i] > NODE_DIST or (best and cost >= best[0]):
                        continue
                    P = _grid(c, t, a + 6, b + 5)
                    if self._gap(P).min() < 1.5 or _hits(P, _rect(c, t, a + 6, b + 5), rings):
                        continue
                    if area is not None and not area.contains_points(_rect(c, t, a - 1, b - 1)).all():
                        continue
                    best = (cost, (c, t, a, b))
        return best[1] if best else None

    # ---------------------------------------------------------------- the ground
    def outlines(self):
        """[(closed ring, tags)] for viewpoints.Pads. Tags: "fuel", the index of the station; "road", that of a typical outline."""
        return [(np.vstack([s["ring"], s["ring"][:1]]), dict(name=s["name"], fuel=k, road=s["st"] if s["typical"] else None))
                for k, s in enumerate(self.list)]

    def bind(self, pads):
        """Keeps the stations whose flat area could be made, each with its own."""
        self.pads = pads
        by = {k: p for p in pads.pads for k in p["fuel"]}
        keep = [dict(s, pad=by[k]) for k, s in enumerate(self.list) if k in by]
        if len(keep) < len(self.list):
            self.why["no ground next to the road"] = len(self.list) - len(keep)
        self.list = keep

    def covers(self, poly):
        """True for the footprint of a building that is the canopy, or is under it: no house there."""
        poly = np.asarray(poly, float)
        lo, hi = poly.min(0), poly.max(0)
        for s in self.list:
            for box in s["boxes"]:
                if np.linalg.norm(box[0] - (lo + hi) / 2) > 60:
                    continue
                P = _grid((lo + hi) / 2, np.array([1.0, 0.0]), *(hi - lo))
                P = P[_closed(poly).contains_points(P)]
                if len(P) and _closed(_rect(box[0], box[1], box[2] + 1, box[3] + 1)).contains_points(P).mean() > 0.5:
                    return True
        return False

    def inside(self, x, y):
        """True on the ground of a station (no street lights there)."""
        P = np.column_stack([np.ravel(x), np.ravel(y)])
        out = np.zeros(len(P), bool)
        for s in self.list:
            out |= s["pad"]["path"].contains_points(P)
        return out.reshape(np.shape(x))

    # ---------------------------------------------------------------- what stands on it
    def _free(self, P):
        """May something solid stand on these points? Off every asphalt of a road and out of the houses."""
        return self.pads.off_asphalt(P).min() >= SOLID_GAP and not any(_closed(r).contains_points(P).any() for r in self.near)

    def meshes(self):
        """After viewpoints.Pads.meshes(). dict(parts=[(material, pos, uv, tris)], islands=[(pos, uv, tris)] to drive on,
        lamps=[(pos, uv, tris)] one per light, walls=[(pos, tris)] collision, pumps=[(x, y, z)]); local m, height last."""
        out = dict(parts=[], islands=[], lamps=[], walls=[], pumps=[])
        for s in self.list:
            self.near = [r for r in self.blds.near(s["xy"], 120.0) if not self.covers(r)]
            z = lambda P, p=s["pad"]: self.pads.z_at(p, np.atleast_2d(P))
            for box in list(s["boxes"]):
                P = _grid(*box)
                if self.pads.off_asphalt(P).min() < 0.3 or s["pad"]["path"].contains_points(P).mean() < 0.8:
                    s["boxes"] = [b for b in s["boxes"] if b is not box]
                    self.lost += 1
                else:
                    self._canopy(s, box, z, out)
            self._sign(s, z, out)
        return out

    def _canopy(self, s, box, z, out):
        c, u, a, b = box
        v = np.array([-u[1], u[0]])
        z0 = float(z(_grid(*box)).max()) + CLEAR
        z1 = z0 + DECK
        lv, flat, R = s["livery"], lambda h: np.full(4, h), _rect(*box)
        out["parts"].append(("fuel_sign", *_block(R, flat(z0), flat(z1), [("fascia", lv)] * 4, None, None)))
        out["parts"].append(("fuel", *_block(R, flat(z0), flat(z1), None, "metal", "ceiling")))
        nx, ny = min(4, max(1, round(a / 6))), min(2, max(1, round(b / 5)))
        for x in (np.arange(nx) + 0.5) / nx - 0.5:
            for y in (np.arange(ny) + 0.5) / ny - 0.5:
                q = _rect(c + x * a * u + y * b * v, u, 1.0, 0.3)
                out["lamps"].append(_block(q, flat(z0 - 0.06), flat(z0 + 0.02), ["lamp"] * 4, None, "lamp"))
        rows, cols = max(1, round(b / 7)), max(1, round(a / 11))
        size = float(np.clip(a / cols - 4.5, 2.4, 7.0))
        for y in (np.arange(rows) + 0.5) / rows - 0.5:
            for x in (np.arange(cols) + 0.5) / cols - 0.5:
                m = c + x * a * u + y * b * v
                foot = _rect(m, u, size, ISLAND_W)
                if not self._free(_grid(m, u, size, ISLAND_W, 0.5)) or not s["pad"]["path"].contains_points(foot).all():
                    continue                               # a shop of OSM reaches under the canopy
                zf = z(foot)
                out["islands"].append(_block(foot, zf - 0.3, zf + ISLAND_H, ["concrete"] * 4, "concrete", None, CHAMFER, zf - 0.02))
                for k in (-1, 1):                          # pillars
                    p = m + k * (size / 2 - 0.35) * u
                    q, zp = _rect(p, u, 0.35, 0.35), float(z(p)[0])
                    out["parts"].append(("fuel", *_block(q, flat(zp - 0.3), flat(z0 + 0.05), ["metal"] * 4, None, None)))
                    out["walls"].append(_prism(q, zp, z0))
                n = 2 if size >= 6 else 1
                for k in (np.arange(n) + 0.5) / n - 0.5:
                    p = m + k * (size - 1.4) * u
                    q, zp = _rect(p, u, PUMP[0], PUMP[1]), float(z(p)[0])
                    faces = [("pump", lv), ("pump_side", lv), ("pump", lv), ("pump_side", lv)]
                    out["parts"].append(("fuel", *_block(q, flat(zp), flat(zp + ISLAND_H + PUMP[2]), faces, "metal", None)))
                    out["walls"].append(_prism(q, zp, zp + ISLAND_H + PUMP[2]))
                    out["pumps"].append((*p, zp))

    def _sign(self, s, z, out):
        """The price sign, at one end of the ground next to the road, facing both directions."""
        pad = s["pad"]                                     # its road can be another one than the nearest to the point of OSM
        st, rows, side, path = pad["st"], pad["rows"], pad["side"], pad["path"]
        far = np.linalg.norm(st.xy[rows] - s["xy"], axis=1)
        for r in rows[np.argsort(-far, kind="stable")]:    # from the ends inwards
            n = side * st.left[r]
            for la in (2.4, 3.4, 4.4):
                p = st.xy[r] + (st.hwv[r] + la) * n
                q = _rect(p, n, SIGN[0], SIGN[1])
                P = np.vstack([_grid(p, n, SIGN[0], SIGN[1], 0.5), q])
                if not (path.contains_points(q, radius=0.6) & path.contains_points(q, radius=-0.6)).all() or not self._free(P):
                    continue
                if any(_closed(_rect(b[0], b[1], b[2] + 7, b[3] + 7)).contains_points(P).any() for b in s["boxes"]):
                    continue
                zp, lv, flat = float(z(p)[0]), s["livery"], lambda h: np.full(4, h)
                faces = [("price", lv), ("pump_side", lv), ("price", lv), ("pump_side", lv)]
                out["parts"].append(("fuel_sign", *_block(q, flat(zp - 0.05), flat(zp + SIGN[2]), faces, "pump_top", None)))
                out["walls"].append(_prism(q, zp, zp + SIGN[2]))
                return

    def summary(self, made=None):
        text = f"petrol stations: {len(self.list)} of {self.total} in OSM or the config"
        if made is not None and self.list:
            text += (f"; {sum(len(s['boxes']) for s in self.list)} canopies, {len(made['pumps'])} pumps, {len(made['lamps'])} lamps"
                     + (f", {self.lost} canopies left out (over a road or off their ground)" if self.lost else ""))
        if self.why:
            text += "; left out: " + ", ".join(f"{n} {w}" for w, n in sorted(self.why.items()))
        return text


# ------------------------------------------------------------------------------------------------ meshes
def _prism(q, z0, z1):
    """Closed box for the collision: sides and top, facing out. q: its corners, counter-clockwise."""
    P = np.vstack([np.column_stack([q, np.full(4, z0 - 0.5)]), np.column_stack([q, np.full(4, z1)])])
    T = [f for k in range(4) for f in ((k, (k + 1) % 4, 4 + (k + 1) % 4), (k, 4 + (k + 1) % 4, 4 + k))]
    return P, np.array(T + [(4, 5, 6), (4, 6, 7)])


def _block(q, zlo, zhi, sides, top, bottom, inset=0.0, zfoot=None):
    """Box on the corners q (4, 2), counter-clockwise, from zlo to zhi (one height per corner). sides: a piece of the atlas for
    each side (k: from corner k to k + 1), or None; top, bottom: likewise. inset: the top is this much smaller all round, with
    a slope from zfoot. Each face has its own vertices (flat). Returns (pos, uv, tris)."""
    P, U, T = [], [], []

    def quad(p, piece, turn=False):
        u0, v0, u1, v1 = uv_of(piece)
        n = len(P)
        P.extend(p); U.extend([(u0, v1), (u1, v1), (u1, v0), (u0, v0)])
        T.extend([(n, n + 2, n + 1), (n, n + 3, n + 2)] if turn else [(n, n + 1, n + 2), (n, n + 2, n + 3)])

    c = q.mean(0)
    size = np.array([np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[1])])
    axes = np.array([(q[1] - q[0]) / size[0], (q[2] - q[1]) / size[1]])
    small = c + (((q - c) @ axes.T) * (1 - 2 * inset / size)) @ axes
    base = zlo if zfoot is None else zfoot
    for k in range(4) if sides else ():
        j = (k + 1) % 4
        if zfoot is not None:
            quad([(*q[k], zlo[k]), (*q[j], zlo[j]), (*q[j], base[j]), (*q[k], base[k])], sides[k])
        quad([(*q[k], base[k]), (*q[j], base[j]), (*small[j], zhi[j]), (*small[k], zhi[k])], sides[k])
    if top:
        quad([(*small[k], zhi[k]) for k in range(4)], top)
    if bottom:
        quad([(*q[k], zlo[k]) for k in range(4)], bottom, turn=True)
    return np.array(P, float), np.array(U, float), np.array(T)


# ------------------------------------------------------------------------------------------------ texture
SIZE = 1024
_FLAT = dict(metal=(0, 960), ceiling=(64, 960), concrete=(128, 960), lamp=(192, 960), pump_top=(256, 960))


def _piece(name):
    """(x, y, w, h) in px of a piece of the atlas: "metal", or ("pump", livery)."""
    if isinstance(name, str):
        return (*_FLAT[name], 64, 64)
    kind, k = name
    return {"fascia": (0, 48 * k, 1024, 48), "price": (216 * k, 150, 216, 720),
            "pump": (656 + 120 * k, 150, 120, 240), "pump_side": (656 + 120 * k, 400, 60, 240)}[kind]


def uv_of(name):
    x, y, w, h = _piece(name)
    m = 4                                                  # px away from the neighbours, which the mipmaps mix in
    return (x + m) / SIZE, (y + m) / SIZE, (x + w - m) / SIZE, (y + h - m) / SIZE


def texture():
    """The atlas (SIZE, SIZE, 3) uint8, row 0 = top."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (SIZE, SIZE), (150, 150, 150))
    dr = ImageDraw.Draw(im)
    font = lambda px: ImageFont.truetype(str(M.FONT), px)

    def box(name, colour):
        x, y, w, h = _piece(name)
        dr.rectangle([x, y, x + w - 1, y + h - 1], fill=colour)
        return x, y, w, h

    for name, colour in (("metal", (186, 189, 192)), ("ceiling", (222, 224, 224)), ("concrete", (168, 165, 158)),
                         ("lamp", (250, 250, 245)), ("pump_top", (120, 122, 124))):
        box(name, colour)
    for k, (main, light) in enumerate(LIVERIES):
        x, y, w, h = box(("fascia", k), main)
        dr.rectangle([x, y + 28, x + w - 1, y + 36], fill=light)
        # price sign: a drop as emblem, and three rows of product and price
        x, y, w, h = box(("price", k), main)
        dr.ellipse([x + 58, y + 70, x + 158, y + 170], fill=light)
        dr.polygon([(x + 108, y + 18), (x + 64, y + 98), (x + 152, y + 98)], fill=light)
        for i, (what, price) in enumerate((("95", "1.549"), ("98", "1.699"), ("D", "1.479"))):
            t = y + 200 + 92 * i
            dr.rectangle([x + 12, t, x + 204, t + 80], fill=(20, 22, 24))
            dr.text((x + 38, t + 40), what, font=font(34), fill=light, anchor="mm")
            dr.text((x + 134, t + 40), price, font=font(44), fill=(255, 196, 60), anchor="mm")
        dr.rectangle([x, y + 490, x + w - 1, y + 502], fill=light)
        # pump: display, two nozzles and the colour of the station
        x, y, w, h = box(("pump", k), (214, 216, 216))
        dr.rectangle([x, y, x + w - 1, y + 34], fill=main)
        dr.rectangle([x, y + 34, x + w - 1, y + 40], fill=light)
        dr.rectangle([x + 22, y + 54, x + 98, y + 104], fill=(20, 24, 26))
        dr.text((x + 60, y + 68), "00.00", font=font(20), fill=(190, 220, 190), anchor="mm")
        dr.text((x + 60, y + 90), "1.549", font=font(16), fill=(190, 220, 190), anchor="mm")
        for j, colour in ((14, (32, 104, 60)), (84, (30, 30, 32))):
            dr.rectangle([x + j, y + 122, x + j + 22, y + 172], fill=(70, 72, 74))
            dr.rectangle([x + j + 5, y + 126, x + j + 17, y + 160], fill=colour)
            dr.arc([x + j - 6, y + 140, x + j + 28, y + 222], 0, 180, fill=(24, 24, 26), width=4)
        dr.rectangle([x, y + 226, x + w - 1, y + 239], fill=(90, 92, 94))
        box(("pump_side", k), main)
    a = np.asarray(im).astype(float)
    a += np.random.default_rng(23).normal(0, 2.0, a.shape[:2])[..., None]
    return np.clip(a, 0, 255).astype(np.uint8)


# ------------------------------------------------------------------------------------------------ CSP
EXT = """
[LIGHT_SERIES_10]
ACTIVE = 1
DESCRIPTION = lamps under the canopies of the petrol stations
MATERIALS = svz_fuel_lamp
OFFSET = 0, -0.15, 0
DIRECTION = 0, -1, 0
SPOT = 160
SPOT_SHARPNESS = 0.2
RANGE = 14
RANGE_GRADIENT_OFFSET = 0.3
FADE_AT = 500
FADE_SMOOTH = 80
CLUSTER_THRESHOLD = 2
DIFFUSE_CONCENTRATION = 0.85
COLOR = 235, 242, 255, 0.06
COLOR_OFF = 0
CONDITION = NIGHT_SMOOTH

[MATERIAL_ADJUSTMENT_10]
ACTIVE = 1
DESCRIPTION = glow of those lamps
MATERIALS = svz_fuel_lamp
KEY_0 = ksEmissive
VALUE_0 = 235, 242, 255, 0.6
VALUE_0_OFF = 0, 0, 0
CONDITION = NIGHT_SMOOTH

[MATERIAL_ADJUSTMENT_11]
ACTIVE = 1
DESCRIPTION = price signs and edges of the canopies, lit from inside
MATERIALS = svz_fuel_sign
KEY_0 = ksEmissive
VALUE_0 = 255, 255, 255, 0.12
VALUE_0_OFF = 0, 0, 0
CONDITION = NIGHT_SMOOTH
"""

LUA = """-- Fills the tank of the player's car while it stands next to a pump (AssettoMapper, tools/fuel.py).
-- It needs [_SCRIPTING_PHYSICS] ALLOW_TRACK_SCRIPTS=1 and the extended physics of data/surfaces.ini.
local pumps = {
%s
}
local REACH, RATE, WAIT = 4.5, 3.0, 1.5   -- m from the pump to the centre of the car, litres per second, s it has to stand still
local still, since, target, failed = 0, 0, nil, false

local function atPump()
  for i = 1, #pumps do
    local dx, dy, dz = car.position.x - pumps[i].x, car.position.y - pumps[i].y, car.position.z - pumps[i].z
    if dx * dx + dz * dz < REACH * REACH and math.abs(dy) < 3 then return true end
  end
  return false
end

function script.update(dt)
  if failed or sim.isReplayActive then return end
  if car.speedKmh > 1 or not atPump() then
    still, target = 0, nil
    return
  end
  still = still + dt
  if still < WAIT or car.fuel >= car.maxFuel - 0.05 then return end
  target = math.min(car.maxFuel, (target or car.fuel) + RATE * dt)
  since = since + dt
  if since < 0.25 then return end
  since = 0
  local ok, err = pcall(function () physics.setCarFuel(0, target) end)
  if ok then
    ac.setMessage('Petrol station', string.format('%%.0f / %%.0f l', target, car.maxFuel))
  else
    failed = true
    ac.log('petrol stations: ' .. tostring(err))
    ac.setMessage('Petrol station', 'Refuelling does not work: ' .. tostring(err))
  end
end
"""


def refuel():
    """The pumps [[X, Y, Z]] (KN5 axes) of the built track if the map asks for refuelling, or []."""
    f = M.BUILD / POINTS
    return json.loads(f.read_text(encoding="utf-8")) if ON and _F.get("refuel") and f.exists() else []


def write_script(folder):
    """The refuelling script, in the extension folder of the track. Returns its section of ext_config.ini ("" without it)."""
    pumps = refuel()
    (folder / SCRIPT).unlink(missing_ok=True)
    if not pumps:
        return ""
    lines = ",\n".join("  vec3({:.2f}, {:.2f}, {:.2f})".format(*p) for p in pumps)
    (folder / SCRIPT).write_text(LUA % lines, encoding="utf-8")
    return f"\n[SCRIPT_...]\nACTIVE = 1\nDESCRIPTION = refuelling at the petrol stations\nSCRIPT = {SCRIPT}\n"


def surfaces(text):
    """surfaces.ini with what the script needs: the extended physics of CSP and the permission."""
    if not refuel():
        return text
    return text.replace("WAV_PITCH=0", "WAV_PITCH=extended-0", 1).rstrip() + "\n\n[_SCRIPTING_PHYSICS]\nALLOW_TRACK_SCRIPTS=1\n"
