"""Inland water: lakes and reservoirs (OSM natural=water), rivers and streams (waterway=river / stream) and dams.

- Lake: flat sheet at water level (median of the DEM inside the outline: the DEM has the water surface) that follows
  the OSM outline (1 m outside), terrain sunk under it (deeper towards the centre) and the outer shore strip a bit
  above the water, so that the terrain shore hides the edge of the sheet. Terrain tiles of lakes are at most 5 m
  (build_terrain) and there are no trees inside (drop).
- River / stream: water ribbon along the bed at a height that always goes down downstream, with the terrain sunk under
  it and at the sides; nothing next to the carriageways (there the water goes through a culvert, without cutting the
  embankment). Under the deck of a bridge it goes on: only the abutments and the approaches keep it away.
- Wide river (OSM natural=water with water=river / stream / canal): a sheet like that of a lake, but its height goes down
  downstream. Outlines that touch are one river with one profile (class Flow), taken from the DEM along the centreline
  (waterway=*) inside them, or along the outline if there is none. The ribbon is not drawn there.
- Big lakes and those with islands are relations in OSM (type=multipolygon). Each outer ring is a body of its own, with its
  islands: no sheet and no sunk terrain in them, and a shore around. OSM draws a reservoir full, and the DEM has the water
  where it was that day, like the photo: the part of the outline above it stays as dry ground (_survey), and the shore is
  where the DEM has it.
- An outline that leaves the terrain is cut at its edge (_terrain_ext), and each piece is a body of its own; those of a lake
  share the level. The cut is not a shore: the ground is not raised there and the bed does not rise towards it. The sheet
  goes on a little past the cut, straight, and ends just under the natural ground. (Not the outlines of a relation: those
  are still left out whole.)
- Dam (waterway=dam): crest with parapets and downstream face down to the terrain.

Data: data/osm/osm.json (lakes and rivers), data/osm/dams.json (dams, rivers and streams) and data/osm/water_areas.json (the
relations); these two are downloaded if missing.
Config (optional): WATER = dict(lakes=True, rivers=True, stream_reach=400, min_lake=1500, rocks=1.0, culverts=True) or WATER = None.
rocks = how many round rocks along the banks (bank_rocks.py; 1 = normal, 0 = none). culverts = their mouths (culverts.py).
"""
from __future__ import annotations

import json
from collections import defaultdict

import numpy as np
from matplotlib.path import Path as MPath
from scipy.ndimage import binary_dilation, gaussian_filter1d, label, median_filter, minimum_filter1d
from scipy.spatial import cKDTree

import corridor
import mapcfg as M
import osm_areas
import riverside
import structures as SX

_W = getattr(M.C, "WATER", {})
ON = _W is not None
_W = _W or {}
MIN_LAKE = float(_W.get("min_lake", 1500.0))        # minimum m² of a lake
STREAM_REACH = float(_W.get("stream_reach", 400.0))  # streams only closer than this to a road
WIDTH = {"river": 7.0, "stream": 2.5}
# trees stand in a river or stream only this close to a bank (m): narrow ones keep them, the middle of a wide one is clear
TREE_MARGIN = float(_W.get("tree_margin", 4.0))
ROCKS = float(_W.get("rocks", 1.0) or 0) if ON else 0.0       # round rocks on the banks (bank_rocks.py)
DEPTH = {"river": 0.9, "stream": 0.4}                # m of bed under the sheet
ROAD_GAP = 7.0                                       # m free of water and bed on each side of a carriageway
X0, Y0 = float(M.WIN["x0"]), float(M.WIN["y0"])
DAMS = M.DATA / "osm" / "dams.json"
# wide rivers (outlines with one of these water=* values)
FLOW = ("river", "canal", "stream")
FLOW_FLAT = 1.0        # m (p5-p95): without a centreline, an outline flatter than this is a flat sheet, like a lake
FLOW_SHORT = 60.0      # m: and so is one smaller than this
LINK_MAX = 3.0         # m: a river is joined to the level of a lake it touches if the DEM is this close to it
LINK_RAMP = 60.0       # m of river over which its height is bent to that level (or to that of another arm)
DAM_NEAR = 8.0         # m: two outlines that touch this close to a dam are not joined
# outlines cut at the edge of the terrain
CUT_OVER = 10.0 if corridor.ON else 5.0   # m of sheet past the cut: a terrain cell there (build_terrain), from the bed to the ground
CUT_DIP = 0.3          # m that the sheet goes down in them at least, to end under the ground (about as high as the water)
# lakes and rivers that OSM stores as a relation
MIN_ISLAND = 50.0      # m²: smaller islands are left out (a terrain cell next to a lake is 25 m²)
FLAT_SHARE = 0.3       # share of the DEM inside the outline at one height: that flat part is the water
DRY = 0.3              # m over it: dry ground inside the outline...
DRY_MIN = 400.0        # ...if it touches the shore or has this area (m²); less is noise of the DEM, and goes under water
SEAM = 1.5             # m between the edge of the sheet next to a road and the bed: the ground hides that edge


def _ways(d):
    T = M.to_utm()
    for e in d["elements"]:
        if e.get("type") == "way" and "geometry" in e:
            g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [X0, Y0]
            yield e, e.get("tags", {}), g


def _areas():
    """[dict(tags, g=outline, holes=[islands], ways=ids of the ways of the outline)] in local coordinates, and the names of
    the relations with a ring that does not close. Nothing if the file cannot be downloaded (the next build tries again)."""
    import providers.osm as F
    if not F.WATER_AREAS.exists():
        if M.data_invented():
            return [], []
        try:
            F.water_areas(tries=3)
        except SystemExit as e:
            print(f"WARNING: {e}\nWARNING: the lakes, reservoirs and wide rivers that OSM stores as a relation are left out of "
                  "this build; they come with the next one that has a connection", flush=True)
            return [], []
    T = M.to_utm()
    local = lambda r: np.column_stack(T.transform(*np.array(r).T)) - [X0, Y0]
    out, broken = [], []
    for e in json.loads(F.WATER_AREAS.read_text(encoding="utf-8"))["elements"]:
        t = e.get("tags", {})
        if e.get("type") != "relation" or t.get("type") != "multipolygon" or t.get("natural") != "water":
            continue                                   # (a river is also a relation as a route: type=waterway)
        m = osm_areas.members(e)
        if m["open"]:
            broken.append(t.get("name", "") or f"relation {e['id']}")
        outer = [(local(r), ways) for r, ways in m["outer"]]
        holes = [[] for _ in outer]
        for r, _ in m["inner"]:
            r = local(r)
            own = [i for i, (g, _) in enumerate(outer) if MPath(g).contains_points(r).mean() > 0.5]
            if own and _area(r) >= MIN_ISLAND:         # the smallest outline around it: an island can have a lake of its own
                holes[min(own, key=lambda i: _area(outer[i][0]))].append(r)
        out += [dict(tags=t, id=e["id"], g=g, holes=h, ways=ways) for (g, ways), h in zip(outer, holes)]
    return out, broken


def _width(t, kind):
    """Width (m) of a river or stream: the OSM width tag if it is a number, or the usual one of its kind."""
    w = str(t.get("width", ""))
    return float(w) if w.replace(".", "", 1).isdigit() else WIDTH[kind]


def mid_river(x, y):
    """True on a river or stream farther than TREE_MARGIN from both banks: no trees there (trees.py)."""
    x, y = np.ravel(x), np.ravel(y)
    out = np.zeros(len(x), bool)
    if not ON or not _W.get("rivers", True) or not len(x):
        return out
    lines = defaultdict(list)                        # width -> centreline points, one per metre
    for e, t, g in _ways(json.loads(M.OSM.read_text(encoding="utf-8"))):
        kind = t.get("waterway")
        if kind not in WIDTH or len(g) < 2 or _width(t, kind) / 2 <= TREE_MARGIN:
            continue
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(g, axis=0), axis=1))]
        u = np.arange(0, s[-1], 1.0)
        lines[_width(t, kind)].append(np.column_stack([np.interp(u, s, g[:, 0]), np.interp(u, s, g[:, 1])]))
    P = np.column_stack([x, y])
    for w, parts in lines.items():
        out |= cKDTree(np.vstack(parts)).query(P, distance_upper_bound=w / 2 - TREE_MARGIN)[0] < np.inf
    if out.any() and _W.get("lakes", True):          # an island next to the centreline keeps its trees
        for h in [h for a in _areas()[0] for h in a["holes"]]:
            k = np.flatnonzero(out & np.all((P >= h.min(0)) & (P <= h.max(0)), axis=1))
            out[k] = ~MPath(h).contains_points(P[k])
    return out


def _fresh(sample):
    """Fresh water with riverside trees, also with WATER = None: the lines, kind -> [(points every 2 m, half width, height of
    the water)], and the outlines, [dict(kind, path, lo, hi, ring=points of the shore, z=height of the water at them)]."""
    lines, areas = [], []
    rel = _areas()[0]
    drawn = {w for a in rel for w in a["ways"]}
    for e, t, g in _ways(json.loads(M.OSM.read_text(encoding="utf-8"))):
        if t.get("natural") == "water":
            if len(g) > 3 and np.linalg.norm(g[0] - g[-1]) < 1 and e["id"] not in drawn:
                areas.append((g, [], t))
        elif len(g) > 1 and (kind := riverside.kind_of(t)):
            c = _along(g, 2.0)
            z = sample(c[:, 0], c[:, 1])                # downstream the water never goes up, whatever the DEM says
            z = np.minimum.accumulate(z) if z[0] >= z[-1] else np.minimum.accumulate(z[::-1])[::-1]
            lines.append((kind, c, _width(t, "river" if kind == "river" else "stream") / 2, z))
    areas += [(a["g"], a["holes"], a["tags"]) for a in rel]
    out = []
    for g, holes, t in areas:
        kind = riverside.kind_of(t, _area(g))
        ring = np.vstack([_along(r, 2.0) for r in (g, *holes)])
        o = dict(kind=kind, path=_Wet(g, holes), lo=g.min(0), hi=g.max(0), ring=ring)
        if kind in ("lake", "reservoir"):               # the flat part of the DEM: the lowest
            step = max(5.0, float(np.sqrt(_area(g))) / 40)
            P = _grid(o["lo"], o["hi"], step)
            P = P[o["path"].contains_points(P)]
            P = P if len(P) else ring
            o["z"] = np.full(len(ring), np.percentile(sample(P[:, 0], P[:, 1]), 10))
        elif kind:                                      # a river: the lowest point of its shore, 50 m up and down
            zr = sample(ring[:, 0], ring[:, 1])
            o["z"] = minimum_filter1d(zr, 51, mode="wrap" if not holes else "nearest")
        out.append(o)
    # inside an outline the line is not a shore (a river goes on through its reservoir)
    lo = np.array([o["lo"] for o in out]).reshape(-1, 2); hi = np.array([o["hi"] for o in out]).reshape(-1, 2)
    by = defaultdict(list)
    for kind, c, w, z in lines:
        keep = np.ones(len(c), bool)
        for i in np.flatnonzero((lo <= c.max(0)).all(1) & (hi >= c.min(0)).all(1)):
            keep &= ~out[i]["path"].contains_points(c)
        if keep.any():
            by[kind, w].append((c[keep], z[keep]))
    return ({k: (np.vstack([c for c, _ in v]), np.concatenate([z for _, z in v])) for k, v in by.items()},
            [o for o in out if o["kind"]])


_FRESH = {}


def wet(x, y, sample, margin=1.0):
    """True in the fresh water of OSM (lakes, wide rivers, rivers, streams: shore()) and up to margin m from it; the terrain of
    the build puts no grass there (dirt.NoGrass)."""
    d, kind, _, _ = shore(x, y, sample)
    return ((d <= margin) & (kind != "")).reshape(np.shape(x))


def shore(x, y, sample, reach=1.0):
    """The fresh water whose shore counts most at each local point (riverside.BANDS, stretched by reach), for the species of
    the trees. Returns (distance m to the shore, 0 in the water; kind, "" = none within its band; height of the water there,
    m; strength 0..1). sample: heights of the DEM at local points."""
    x, y = np.ravel(x), np.ravel(y)
    P = np.column_stack([x, y])
    n = len(P)
    dist, kind, level, best = np.full(n, np.inf), np.full(n, "", object), np.full(n, np.nan), np.zeros(n)
    if not n or not M.OSM.exists():
        return dist, kind, level, best
    key = (str(M.OSM), M.OSM.stat().st_mtime_ns)               # the outlines are read once per process (terrain_tex asks once per block)
    if _FRESH.get("key") != key:
        _FRESH.clear(); _FRESH.update(key=key, value=_fresh(sample))
    lines, areas = _FRESH["value"]

    def use(k, name, d, z):
        f = riverside.strength(name, d, reach)
        m = f > best[k]
        k = k[m]
        dist[k], kind[k], level[k], best[k] = d[m], name, z[m], f[m]
    for (name, half), (c, z) in lines.items():
        d, i = _FRESH.setdefault("trees", {}).setdefault((name, half), cKDTree(c)).query(P, distance_upper_bound=riverside.BANDS[name][0] * reach + half)
        k = np.flatnonzero(np.isfinite(d))
        use(k, name, np.maximum(d[k] - half, 0.0), z[i[k]])
    order = np.argsort(x, kind="stable"); xs = x[order]
    for o in areas:
        band = riverside.BANDS[o["kind"]][0] * reach
        k = order[np.searchsorted(xs, o["lo"][0] - band):np.searchsorted(xs, o["hi"][0] + band)]
        k = k[(y[k] > o["lo"][1] - band) & (y[k] < o["hi"][1] + band)]
        if not len(k):
            continue
        d, i = _FRESH.setdefault("trees", {}).setdefault(id(o), cKDTree(o["ring"])).query(P[k])
        d = np.where(o["path"].contains_points(P[k]), 0.0, d)
        m = d < band
        use(k[m], o["kind"], d[m], o["z"][i[m]])
    return dist, kind, level, best


def _terrain_ext(margin=30.0):
    """Box (local) that covers the terrain of the track (the map's DEM), minus a margin: the water cannot leave it
    (outside, the DEM repeats its edge: false heights and sheets floating over the horizon)."""
    m = json.loads(M.DEM_META.read_text(encoding="utf-8")); r2 = m["res"] / 2
    x0, y0 = m["x0"] - X0 - r2, m["y0"] - Y0 - r2
    return (x0 + margin, y0 + margin, x0 + (m["shape"][1] - 1) * m["res"] + 2 * r2 - margin,
            y0 + (m["shape"][0] - 1) * m["res"] + 2 * r2 - margin)


LAKE_FLAT = 10.0       # m: a lake has a flat surface in the DEM; a bigger difference (p5–p95) is not a lake


def _inside(P, ext):
    return (P[:, 0] > ext[0]) & (P[:, 0] < ext[2]) & (P[:, 1] > ext[1]) & (P[:, 1] < ext[3])


def _clip(g, ext):
    """Pieces of a closed outline inside a box, as closed outlines. One side of the box after another: the stretches inside
    are joined along that side, between its crossings 1-2, 3-4... in order (the line is inside the outline there)."""
    pieces = [np.asarray(g, float)]
    for ax, v, sgn in ((0, ext[0], 1), (1, ext[1], 1), (0, ext[2], -1), (1, ext[3], -1)):
        out = []
        for q in pieces:
            q = q[:-1] if np.allclose(q[0], q[-1]) else q
            inn = (q[:, ax] - v) * sgn > 0
            if inn.all():
                out.append(np.vstack([q, q[:1]]))
            if inn.all() or not inn.any():
                continue
            k = int(np.flatnonzero(inn & ~np.roll(inn, 1))[0])         # start with the first point of a stretch
            q, inn = np.roll(q, -k, 0), np.roll(inn, -k)
            def cross(i, j):
                p = q[i] + (q[j] - q[i]) * (v - q[i, ax]) / (q[j, ax] - q[i, ax])
                p[ax] = v
                return p
            runs = [np.vstack([cross(a - 1, a), q[a:b + 1], cross(b, (b + 1) % len(q))]) for a, b in _runs(inn)]
            order = np.argsort([e[1 - ax] for c in runs for e in (c[0], c[-1])], kind="stable")
            mate = np.empty(len(order), int)           # end 2i of the stretch i is its start, 2i + 1 its end
            mate[order[::2]], mate[order[1::2]] = order[1::2], order[::2]
            left = set(range(len(runs)))
            while left:
                e = first = 2 * min(left)
                ring = []
                while True:
                    left.discard(e // 2)
                    c = runs[e // 2]
                    ring.append(c if e % 2 == 0 else c[::-1])
                    e = int(mate[e ^ 1])
                    if e == first:
                        break
                ring = np.vstack(ring)
                out.append(np.vstack([ring, ring[:1]]))
        pieces = out
    return pieces


def _on_cut(P, box):
    """(n, 2) with -1 or 1 in x or y for the points of an outline on a side of the box where it was cut, and 0 elsewhere."""
    if box is None:
        return np.zeros((len(P), 2))
    return (np.abs(P - box[2:]) < 1e-6).astype(float) - (np.abs(P - box[:2]) < 1e-6)


def _along(g, step):
    """Points every step m at most along a polyline, keeping its vertices (shared by the ways that meet there)."""
    out = [g[:1]]
    for a, b in zip(g[:-1], g[1:]):
        n = max(1, int(np.ceil(np.linalg.norm(b - a) / step)))
        out.append(a + np.linspace(0, 1, n + 1)[1:, None] * (b - a))
    return np.vstack(out)


def _length(c):
    return np.r_[0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))]


def _runs(mask):
    idx = np.flatnonzero(mask)
    return [(q[0], q[-1]) for q in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)] if len(idx) else []


class _Wet:
    """The water of an outline: inside it, not on its islands nor on the dry ground of a reservoir (_survey). It answers like
    the matplotlib Path of an outline without them."""
    def __init__(self, g, holes):
        self.outer = MPath(g); self.holes = [(MPath(h), h.min(0), h.max(0)) for h in holes]
        self.dry = None

    def contains_points(self, P):
        P = np.asarray(P, float)
        out = self.outer.contains_points(P)
        for h, lo, hi in self.holes:
            k = np.flatnonzero(out & np.all((P >= lo) & (P <= hi), axis=1))
            out[k] = ~h.contains_points(P[k])
        if self.dry is not None:
            k = np.flatnonzero(out)
            out[k] = ~self.dry(P[k])
        return out

    def contains_point(self, p):
        return bool(self.contains_points(np.array([p]))[0])


def _outline(g, t, holes=(), box=None):
    """Outline of a lake or wide river, with a point every metre (distances to the shore). rings: that of the outline and the
    ones of its islands, each with the side of the water. box: the one it was cut with; the points on the cut are in "cut" and
    not in "ring", which is only the shore."""
    rings = []
    for i, r in enumerate([g, *holes]):
        sc = _length(r)
        u = np.arange(0, sc[-1], 1.0)
        ccw = (np.dot(r[:-1, 0], r[1:, 1]) - np.dot(r[1:, 0], r[:-1, 1])) > 0
        rings.append((np.column_stack([np.interp(u, sc, r[:, 0]), np.interp(u, sc, r[:, 1])]), ccw == (i == 0)))
    ring = np.vstack([r for r, _ in rings])
    on = _on_cut(ring, box).any(1)
    ring, cut = ring[~on], ring[on]
    return dict(g=g, holes=list(holes), path=_Wet(g, holes) if len(holes) else MPath(g), name=t.get("name", ""), rings=rings,
                box=box, cut=cut, ring=ring, rtree=cKDTree(ring), lo=g.min(0), hi=g.max(0))


def _outwards(ring, ccw):
    """Unit normals of an outline (to move it outwards)."""
    tg = np.roll(ring, -1, 0) - np.roll(ring, 1, 0)
    tg /= np.linalg.norm(tg, axis=1, keepdims=True) + 1e-9
    return np.column_stack([tg[:, 1], -tg[:, 0]]) * (1 if ccw else -1)


def _sheet_edge(ring, ccw, box):
    """Edge of the sheet: 1 m outside the shore, and CUT_OVER m past a cut, straight."""
    e = ring + _outwards(ring, ccw) * 1.0
    side = _on_cut(ring, box)
    on = side.any(1)
    e[on] = ring[on] + CUT_OVER * side[on]
    return e


def _grid(lo, hi, step):
    X, Y = np.meshgrid(np.arange(lo[0], hi[0], step), np.arange(lo[1], hi[1], step))
    return np.column_stack([X.ravel(), Y.ravel()])


def _grid_near(lo, hi, step, polys, block=80.0):
    """The points of _grid(lo, hi, step) in the blocks (about block m) that the outline of one of polys crosses or that are
    inside one, in the same order, a row of blocks at a time. A long diagonal river has little water in a box of hundreds
    of km²: the grid of the whole box is GB, and the distances from its dry points take hours."""
    xs = np.arange(lo[0], hi[0], step); ys = np.arange(lo[1], hi[1], step)
    if not len(xs) or not len(ys):
        return
    n = max(1, int(round(block / step)))
    nbx, nby = (len(xs) - 1) // n + 1, (len(ys) - 1) // n + 1
    hit = np.zeros((nby, nbx), bool)
    ring = np.vstack([p[k] for p in polys for k in ("ring", "cut")])       # a point per metre: with 2 m around, no block it crosses is missed
    for off in ((-2, -2), (-2, 2), (2, -2), (2, 2)):
        i, j = np.floor((ring + off - lo) / (n * step)).astype(int).T
        k = (i >= 0) & (i < nbx) & (j >= 0) & (j < nby)
        hit[j[k], i[k]] = True
    centres = lo + (np.stack(np.meshgrid(np.arange(nbx), np.arange(nby)), -1).reshape(-1, 2) + 0.5) * n * step
    flat = hit.reshape(-1)
    for p in polys:                                    # a block that no outline crosses is all inside or all outside
        k = np.flatnonzero(~flat)
        flat[k] = p["path"].contains_points(centres[k])
    for j in np.flatnonzero(hit.any(1)):
        ix = np.flatnonzero(hit[j])
        ix = (ix[:, None] * n + np.arange(n)).ravel()
        X, Y = np.meshgrid(xs[ix[ix < len(xs)]], ys[j * n:(j + 1) * n])
        yield np.column_stack([X.ravel(), Y.ravel()])


def _inner(poly, step):
    """The points of the grid of step m of an outline's box that are inside it."""
    return np.vstack([np.zeros((0, 2))] + [P[poly["path"].contains_points(P)]
                                           for P in _grid_near(poly["lo"], poly["hi"], step, [poly])])


def _bed_depth(dd):
    """m of water at dd m from the shore: from 0.2 m there to 1.5 m."""
    return np.minimum(1.5, 0.2 + 0.35 * dd)


def _area(g):
    return 0.5 * abs(np.dot(g[:-1, 0], g[1:, 1]) - np.dot(g[1:, 0], g[:-1, 1]))


class Water:
    def __init__(self, sample, strokes):
        self.lakes, self.rivers, self.dams, self.flows = [], [], [], []
        self.jumps = []                                # [(m, at a dam, point)] between outlines that touch
        self.sample = sample
        self.skipped = []
        self.ncut, self.beyond = 0, []                 # outlines cut at the edge of the terrain, and whole: [Path]
        if not ON:
            return
        self.ext = _terrain_ext()
        self.sea = bool(json.loads(M.DEM_META.read_text(encoding="utf-8")).get("sea"))
        # the rows on the deck of a bridge (free == 1) do not keep the water away: its abutments and approaches do
        on = [st.keep & (st.free != 1) for st in strokes]
        self.road = np.vstack([st.xy[k] for st, k in zip(strokes, on)])
        self.rhw = np.concatenate([st.hwv[k] for st, k in zip(strokes, on)])
        self.rtree = cKDTree(self.road)
        self.all_roads = cKDTree(np.vstack([st.xy[st.keep] for st in strokes]))
        deck = [st.keep & (st.free == 1) for st in strokes]
        self.deck = np.vstack([np.column_stack([st.xy[k], st.zb[k], st.hwv[k]]) for st, k in zip(strokes, deck)])
        self.abut = np.vstack([np.zeros((0, 2))] + [_abutment(st, i, sgn) for st, k in zip(strokes, deck)
                                                    for a, b in _runs(k) for i, sgn in ((a, 1), (b, -1))])
        self.atree = cKDTree(self.abut) if len(self.abut) else None
        if not DAMS.exists():
            import providers.osm as F
            F.fetch('[out:json][timeout:120];(way["waterway"="dam"]({b});way["man_made"="dam"]({b});'
                    'way["waterway"~"^(river|stream)$"]({b}););out geom tags;'.format(b=F.bbox(1000)), DAMS)
        areas, broken = _areas() if _W.get("lakes", True) else ([], [])
        self.skipped += [f"{n} (its outline does not close in OSM)" for n in broken]
        drawn = {w for a in areas for w in a["ways"]}  # an outline can also have natural=water on its way: only once
        osm = json.loads(M.OSM.read_text(encoding="utf-8"))
        dams = json.loads(DAMS.read_text(encoding="utf-8")) if DAMS.exists() else {"elements": []}
        seen = set()
        wide, lines, dam_pts = [], [], []              # outlines of rivers; centrelines (kind, points); dams
        for e, t, g in list(_ways(osm)) + list(_ways(dams)):
            if e["id"] in seen:
                continue
            seen.add(e["id"])
            if t.get("waterway") in FLOW and len(g) > 1:
                lines.append((t["waterway"], g))
            if t.get("natural") == "water" and len(g) > 3 and np.linalg.norm(g[0] - g[-1]) < 1 and _area(g) >= MIN_LAKE:
                if e["id"] in drawn:
                    continue
                if t.get("water") in FLOW:
                    wide.append((g, t, None))
                else:
                    self._lake(g, t)
            elif t.get("waterway") in ("river", "stream") and _W.get("rivers", True):
                self._river(g, t)
            elif t.get("waterway") == "dam" or t.get("man_made") == "dam":
                if len(g) >= 2:
                    dam_pts.append(_along(g, 1.0))
                if (len(g) >= 2 and np.linalg.norm(np.diff(g, axis=0), axis=1).sum() > 40
                        and _inside(g, self.ext).all()):
                    self.dams.append((g, t))
        lakes = defaultdict(list)                      # the outlines of one relation are one lake
        for a in areas:
            if _area(a["g"]) - sum(map(_area, a["holes"])) < MIN_LAKE:
                continue
            if a["tags"].get("water") in FLOW:
                wide.append((a["g"], a["tags"], a["holes"]))
            else:
                lakes[a["id"]].append(a)
        for parts in lakes.values():
            self._reservoir([(a["g"], a["holes"]) for a in parts], parts[0]["tags"])
        self.dam_tree = cKDTree(np.vstack(dam_pts)) if dam_pts else None
        self._wide_rivers(wide, lines)
        self._backwater()
        for lk in self.lakes:
            lk["low"] = self._low_decks(lk["lo"], lk["hi"], lambda P, lv=lk["level"]: np.full(len(P), lv))
        for rv in self.rivers:
            tr = cKDTree(rv["c"])
            rv["low"] = self._low_decks(rv["c"].min(0), rv["c"].max(0), lambda P, tr=tr, z=rv["z"]: z[tr.query(P)[1]])

    # --------------------------------------------------------------------------------------------- lakes
    def _pieces(self, g, t):
        """[(outline, points of the 5 m grid inside it, their heights)]: the whole of it, or what is left inside the terrain."""
        whole = _inside(g, self.ext).all()
        box = None if whole else np.array(self.ext, float)
        out = []
        for q in [g] if whole else [q for q in _clip(g, self.ext) if _area(q) >= MIN_LAKE]:
            o = _outline(q, t, box=box)
            P = _inner(o, 5.0)
            if len(P) < 10:
                continue
            z = self.sample(P[:, 0], P[:, 1])
            if whole or not self.sea or np.median(z) >= 0:     # a piece that is mostly sea has the sheet of the sea
                out.append((o, P, z))
        if not whole and not out:
            self.skipped.append(f"{t.get('name', '') or '?'} (leaves the terrain)")
        return out

    def _was_cut(self, g):
        self.ncut += 1
        self.beyond.append(MPath(g))

    def _lake(self, g, t, pieces=None):
        """pieces: those of _pieces, if it was already cut."""
        if not _W.get("lakes", True):
            return
        new = pieces is None
        pieces = self._pieces(g, t) if new else pieces
        if not pieces:
            return
        zin = np.concatenate([z for *_, z in pieces])
        if np.percentile(zin, 95) - np.percentile(zin, 5) > LAKE_FLAT:
            self.skipped.append(f"{t.get('name', '') or '?'} (not flat)"); return
        level = float(np.median(zin))
        self.lakes += [dict(o, level=level) for o, *_ in pieces]
        if new and pieces[0][0]["box"] is not None:
            self._was_cut(g)

    def _reservoir(self, parts, t):
        """Lake of a relation: [(outline, islands)]. Its outlines share the level, unless the DEM says that they do not."""
        if not _W.get("lakes", True):
            return
        name, found = t.get("name", "") or "?", []
        for g, holes in parts:
            o = _outline(g, t, holes)
            P = _inner(o, 5.0)
            if len(P) < 10:
                continue
            if not _inside(g, self.ext).all():
                self.skipped.append(f"{name} (leaves the terrain)"); continue
            z = self.sample(P[:, 0], P[:, 1])
            v, n = np.unique(np.round(z, 1), return_counts=True)
            m = np.abs(z - v[np.argmax(n)]) < 0.15     # the flat part: the water of the DEM
            if m.mean() >= FLAT_SHARE:
                found.append((o, P, z, z[m]))
            elif np.percentile(z, 95) - np.percentile(z, 5) > LAKE_FLAT:
                self.skipped.append(f"{name} (not flat)")
            else:
                found.append((o, P, z, None))
        if not found:
            return
        own = [float(np.median(z if flat is None else flat)) for _, _, z, flat in found]
        level = float(np.median(np.concatenate([z if flat is None else flat for _, _, z, flat in found])))
        for (o, P, z, flat), lv in zip(found, own):
            lv = level if abs(lv - level) <= LINK_MAX else lv
            if flat is not None and abs(np.median(flat) - lv) < DRY:
                self._survey(o, P, z, lv)
            self.lakes.append(dict(o, level=lv, area=True))

    def _survey(self, o, P, z, level):
        """Dry ground inside the outline of a lake: where the DEM is more than DRY m over the water. The shore of the lake is
        then also the line between both. P, z: the 5 m grid inside the outline and its heights."""
        step = 5.0
        ij = np.round((P - o["lo"]) / step).astype(int) + 1
        size = tuple(ij.max(0) + 2)
        dry = np.zeros(size, bool); inn = np.zeros(size, bool)
        inn[tuple(ij.T)] = True
        dry[tuple(ij.T)] = z > level + DRY
        lab, n = label(dry)
        if not n:
            return
        shore = binary_dilation(~inn, iterations=2)
        keep = np.bincount(lab.ravel(), minlength=n + 1) * step ** 2 >= DRY_MIN
        keep[np.unique(lab[shore])] = True
        keep[0] = False
        at = lambda k: (np.argwhere(k) - 1) * step + o["lo"]
        specks = dry & ~keep[lab]
        specks = cKDTree(at(specks)) if specks.any() else None
        dry = keep[lab]

        def is_dry(Q):
            out = self.sample(Q[:, 0], Q[:, 1]) > level + DRY
            k = np.flatnonzero(out)
            if specks is not None:
                out[k] = specks.query(Q[k], distance_upper_bound=step)[0] > step
            return out
        edge = []
        for ax, half in ((0, (step / 2, 0)), (1, (0, step / 2))):
            a, b = [tuple(slice(*s) if i == ax else slice(None) for i in (0, 1)) for s in ((None, -1), (1, None))]
            edge.append(at((dry[a] != dry[b]) & inn[a] & inn[b]) + half)
        if not isinstance(o["path"], _Wet):
            o["path"] = _Wet(o["g"], o["holes"])
        o["path"].dry = is_dry
        o["ring"] = np.vstack([o["ring"], *edge])
        o["rtree"] = cKDTree(o["ring"])

    def _backwater(self):
        """The rivers and streams that reach a lake of a relation end at its level: upstream of it, the ribbon is not lower
        than the lake. Also in the ways before that one."""
        ends = []                                      # (end of a river already raised, height of the ribbon there, way)
        def lift(rv, i, step, level):
            """From the row i on, in that direction, while the ribbon is a little lower than the lake."""
            z = level + DEPTH[rv["kind"]] + 0.02       # the ribbon lies on the bed (meshes): a hair over the sheet
            while 0 <= i < len(rv["z"]) and 0 < z - rv["z"][i] < LINK_MAX + 1.0:
                rv["z"][i] = z; i += step
            if not 0 <= i < len(rv["z"]):
                ends.append((rv["c"][0 if i < 0 else -1], level, rv))
        for lk in self.lakes:
            if not lk.get("area"):
                continue
            for rv in self.rivers:
                c = rv["c"]
                if (c.max(0) < lk["lo"]).any() or (c.min(0) > lk["hi"]).any():
                    continue
                for a, b in _runs(lk["path"].contains_points(c)):
                    if a > 0:                          # rv["c"] goes downstream
                        lift(rv, a, -1, lk["level"])
                    elif len(c):
                        ends.append((c[0], lk["level"], rv))
            done = set()
            while ends:
                q, level, rv = ends.pop()
                done.add(id(rv))
                for r2 in self.rivers:
                    if id(r2) not in done and np.linalg.norm(r2["c"][-1] - q) < 4.0:
                        lift(r2, len(r2["c"]) - 1, -1, level)

    # --------------------------------------------------------------------------------------------- wide rivers
    def _wide_rivers(self, wide, lines):
        """Outlines of rivers (natural=water with water=river, stream or canal) -> self.flows. The ones that touch are a
        single Flow with a single profile, except at a dam. A lone flat or tiny one without a centreline is a lake."""
        if not _W.get("lakes", True):
            return
        polys = []
        for g, t, holes in wide:                       # holes: None without a relation
            if holes is None:
                found = self._pieces(g, t)
                polys += [dict(o, tags=t, area=False, P=P, z=z) for o, P, z in found]
                if found and found[0][0]["box"] is not None:
                    self._was_cut(g)
                continue
            o = _outline(g, t, holes)
            P = _inner(o, 5.0)
            if len(P) < 10:
                continue
            if not _inside(g, self.ext).all():
                self.skipped.append(f"{t.get('name', '') or '?'} (leaves the terrain)"); continue
            polys.append(dict(o, tags=t, area=True, z=self.sample(P[:, 0], P[:, 1])))
        touch, group = [], list(range(len(polys)))
        for i, a in enumerate(polys):
            for j in range(i):
                q = _contact(a, polys[j])
                if not len(q):
                    q = _contact(polys[j], a)          # a small one inside a big one
                if len(q):
                    dam = self._at_dam(q)
                    touch.append((i, j, q, dam))
                    if not dam:
                        gi, gj = group[i], group[j]
                        group = [gj if k == gi else k for k in group]
        # centrelines inside each outline: those of its own kind, or the biggest kind there is
        dense = [(k, _along(g, 3.0)) for k, g in lines]
        for p in polys:
            near = defaultdict(int)                    # kind -> points inside
            for k, c in dense:
                if (c.max(0) > p["lo"]).all() and (c.min(0) < p["hi"]).all() and (m := p["path"].contains_points(c).sum()) > 2:
                    near[k] += m
            p["kind"] = next((k for k in (p["tags"]["water"], *FLOW) if k in near), None)
            if p["box"] is not None and near:          # the longest: a water=stream can have a waterway=river along it, and its
                p["kind"] = max(near, key=near.get)    # streams are only the mouths of others
        body, rest = [None] * len(polys), []
        for v in dict.fromkeys(group):
            ids = [i for i, k in enumerate(group) if k == v]
            p = polys[ids[0]]
            if len(ids) == 1 and p["kind"] is None and (np.ptp(np.percentile(p["z"], (5, 95))) <= FLOW_FLAT
                                                        or np.linalg.norm(p["hi"] - p["lo"]) < FLOW_SHORT):
                n = len(self.lakes)
                if p["area"]:
                    self._reservoir([(p["g"], p["holes"])], p["tags"])
                else:
                    self._lake(p["g"], p["tags"], [(p, p["P"], p["z"])])
                if len(self.lakes) > n:
                    body[ids[0]] = self.lakes[-1]
            else:
                rest.append(ids)
        at_lake = [(i, lk, q, self._at_dam(q)) for i, p in enumerate(polys) for lk in self.lakes if lk is not body[i]
                   for q in [_contact(p, lk)] if len(q)]
        for ids in rest:
            pins = [(q.mean(0), lk["level"]) for i, lk, q, dam in at_lake if i in ids and not dam]
            self.flows.append(Flow([polys[i] for i in ids], dense, pins, self))
            for i in ids:
                body[i] = self.flows[-1]
        level = lambda b, q: b.height(q) if isinstance(b, Flow) else np.full(len(q), b["level"])
        for a, b, q, dam in ([(body[i], body[j], q, dam) for i, j, q, dam in touch]
                             + [(body[i], lk, q, dam) for i, lk, q, dam in at_lake]):
            if a is not None and b is not None:
                dz = np.abs(level(a, q) - level(b, q))
                if dz.max() > 0.3:
                    self.jumps.append((float(dz.max()), dam, q[int(np.argmax(dz))]))

    def _at_dam(self, q):
        return self.dam_tree is not None and (self.dam_tree.query(q)[0] < DAM_NEAR).mean() > 0.5

    def _low_decks(self, lo, hi, level):
        """The deck rows with less than UNDER_CLEAR m between their underside and the water there, as (cKDTree, points,
        radius): they keep the water away like any road. None if there are none (the usual case)."""
        D = self.deck[np.all((self.deck[:, :2] > lo - 20) & (self.deck[:, :2] < hi + 20), axis=1)]
        if len(D):
            D = D[level(D[:, :2]) > D[:, 2] - SX.UNDER_CLEAR]
        return (cKDTree(D[:, :2]), D[:, :2], D[:, 3] + ROAD_GAP) if len(D) else None

    def shore(self):
        """cKDTree of the lake shores (one point per metre) or None: build_terrain meshes finely only the tiles that
        touch the shore (not the whole box of the lake: a long diagonal reservoir meant thousands of 5 m tiles). And those
        of a cut: the cell from the bed to the ground has to fit under the sheet (CUT_OVER)."""
        if not self.lakes and not self.flows:
            return None
        return cKDTree(np.vstack([lk["ring"] for lk in self.lakes] + [fl.ring for fl in self.flows]
                                 + [p["cut"] for p in self.lakes + [p for fl in self.flows for p in fl.polys]]))

    def _sink_end(self, P, z):
        """Heights of a sheet that was cut: past the cut it goes down until it is under the natural ground."""
        box = np.array(self.ext, float)
        u = np.clip(np.maximum(box[:2] - P, P - box[2:]).max(1) / CUT_OVER, 0, 1)
        k = np.flatnonzero(u)
        z = np.array(z, float)
        end = np.minimum(z[k] - CUT_DIP, self.sample(P[k, 0], P[k, 1]) - 0.1)
        z[k] += u[k] * (end - z[k])
        return z

    def _past_cut(self, P):
        """True in an outline that was cut, on the cut or past it."""
        out = np.zeros(len(P), bool)
        k = np.flatnonzero(~_inside(P, self.ext))
        for p in self.beyond if len(k) else ():
            out[k] |= p.contains_points(P[k])
        return out

    def banks(self):
        """The banks, for the rocks of bank_rocks.py: [dict(P=points, N=unit normals towards the land, level=height of the
        water at them or None where the ribbon lies on the bed, room=m of the water next to the bank where a rock fits,
        kind)]. Points of the banks next to a road, and where a sheet covers the ribbon, are left out."""
        out = []
        for lk in self.lakes:
            out.append(self._bank(lk["ring"], lk["path"].contains_points, np.full(len(lk["ring"]), float(lk["level"])), 6.0, "lake"))
        for fl in self.flows:
            out.append(self._bank(fl.ring, fl.inside, fl.height(fl.ring), 3.0, "river"))
        for rv in self.rivers:
            c, w = rv["c"], rv["w"]
            t = np.gradient(c, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
            lf = np.column_stack([-t[:, 1], t[:, 0]])
            keep = ~self.near_road(c, 1.0, rv["low"]) & ~self.under_sheet(c)
            for sgn in (1, -1):
                out.append(dict(P=(c + sgn * lf * w / 2)[keep], N=(sgn * lf)[keep], level=None, room=min(w / 2, 2.5), kind=rv["kind"]))
        return [b for b in out if b and len(b["P"])]

    def _bank(self, ring, inside, level, room, kind):
        """Bank of a closed outline: the points of its shore, with the normal that looks away from the water."""
        ring = np.asarray(ring, float)
        if len(ring) < 5:
            return None
        t = np.gradient(ring, axis=0)
        n = np.column_stack([-t[:, 1], t[:, 0]])
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
        step = np.linalg.norm(np.diff(ring, axis=0), axis=1)
        ok = np.r_[True, step < 4.0] & np.r_[step < 4.0, True]        # where two outlines meet, the normal is wrong
        wet = inside(ring + n * 0.8)
        n = np.where(wet[:, None], -n, n)
        ok &= ~inside(ring + n * 0.8)
        ok &= ~self.near_road(ring, 0.0)
        return dict(P=ring[ok], N=n[ok], level=np.asarray(level, float)[ok], room=room, kind=kind)

    def drop(self, x, y, margin=2.5):
        """True inside a lake (or closer than margin m to its shore): no trees in the water (the photo of dark water
        looks like a crown)."""
        P = np.column_stack([np.ravel(x), np.ravel(y)])
        out = np.zeros(len(P), bool)
        for lk in self.lakes:
            b = (P[:, 0] > lk["lo"][0] - margin) & (P[:, 0] < lk["hi"][0] + margin) & \
                (P[:, 1] > lk["lo"][1] - margin) & (P[:, 1] < lk["hi"][1] + margin)
            if b.any():
                q = P[b]
                out[np.flatnonzero(b)] |= (lk["path"].contains_points(q)
                                           | (lk["rtree"].query(q, distance_upper_bound=margin)[0] < margin))
        for fl in self.flows:
            out |= fl.inside(P) | (fl.rtree.query(P, distance_upper_bound=margin)[0] < margin)
        if self.beyond:                                # nor in the water of the photo from a cut to the end of the terrain
            out |= self._past_cut(P)
        return out.reshape(np.shape(x))

    # --------------------------------------------------------------------------------------------- rivers
    def _river(self, g, t):
        kind = t.get("waterway")
        seg = np.linalg.norm(np.diff(g, axis=0), axis=1)
        s = np.r_[0, np.cumsum(seg)]
        if s[-1] < 30:
            return
        u = np.arange(0, s[-1], 3.0)
        c = np.column_stack([np.interp(u, s, g[:, 0]), np.interp(u, s, g[:, 1])])
        ins = _inside(c, self.ext)                     # only inside the terrain: the longest inner stretch
        if not ins.all():
            if not ins.any():
                return
            e = np.flatnonzero(np.diff(np.r_[0, ins.astype(int), 0]))
            a, b = max(zip(e[::2], e[1::2]), key=lambda q: q[1] - q[0])
            c = c[a:b]
            if len(c) < 10:
                return
        # the search stops a little beyond the reach: the exact distance to a far road is slow and not needed
        if kind == "stream" and self.all_roads.query(c, distance_upper_bound=STREAM_REACH + 1)[0].min() > STREAM_REACH:
            return
        z = gaussian_filter1d(self.sample(c[:, 0], c[:, 1]), 3, mode="nearest")
        # downstream = towards the lowest height; the sheet never goes up
        if z[0] < z[-1]:
            c, z = c[::-1], z[::-1]
        z = np.minimum.accumulate(z) - 0.25
        w = _width(t, kind)
        self.rivers.append(dict(c=c, z=z, w=w, kind=kind, name=t.get("name", "")))

    def gap(self, P, low=None):
        """(m from each point to the zone without water around the roads and abutments, negative inside; centre and radius
        of the nearest piece of it). low: decks too close to this water (_low_decks)."""
        d, i = self.rtree.query(P)
        c, rad = self.road[i], self.rhw[i] + ROAD_GAP
        g = d - rad
        more = [(self.atree, self.abut, np.full(len(self.abut), ROAD_GAP))] if self.atree is not None else []
        for tr, xy, rr in more + ([low] if low is not None else []):
            d, i = tr.query(P)
            m = d - rr[i] < g
            g = np.where(m, d - rr[i], g); c = np.where(m[:, None], xy[i], c); rad = np.where(m, rr[i], rad)
        return g, c, rad

    def near_road(self, P, extra=0.0, low=None):
        return self.gap(P, low)[0] < extra

    def in_wide_river(self, P):
        out = np.zeros(len(P), bool)
        for fl in self.flows:
            out |= fl.inside(P)
        return out

    def under_sheet(self, P):
        """True more than 3 m inside a lake or a wide river: no ribbon there, the sheet covers it."""
        out = np.zeros(len(P), bool)
        for tree, inside in ([(lk["rtree"], lk["path"].contains_points) for lk in self.lakes]
                             + [(fl.rtree, fl.inside) for fl in self.flows]):
            k = np.flatnonzero(inside(P))
            out[k] |= tree.query(P[k])[0] > 3.0
        return out

    def ground(self, x, y):
        """Height of the DEM, or of the bed where it is sunk under the water (the piers of a bridge stand on it)."""
        z = self.sample(x, y)
        P = np.column_stack([np.ravel(x), np.ravel(y)]); zb = np.array(z, float).ravel()
        for lk in self.lakes:
            k = lk["path"].contains_points(P) & ~self.near_road(P, 0.0, lk["low"])
            zb[k] = np.minimum(zb[k], lk["level"] - _bed_depth(lk["rtree"].query(P[k])[0]))
        for fl in self.flows:
            k, bed = fl.bed(P)
            zb[k] = np.minimum(zb[k], bed)
        for rv in self.rivers:
            d, j = cKDTree(rv["c"]).query(P)
            k = (d < rv["w"] / 2 + 6.0) & ~self.near_road(P, 0.0, rv["low"])        # 6 m: the sides of carve in a 5 m tile
            zb[k] = np.minimum(zb[k], rv["z"][j[k]] - DEPTH[rv["kind"]] + np.clip(d[k] - rv["w"] / 2, 0, None) * 0.8)
        return zb.reshape(np.shape(z))

    # --------------------------------------------------------------------------------------------- terrain
    def carve(self, tiles):
        """Sinks the terrain under the lakes and in the beds (in place in the tiles). Before clamp_under_roads."""
        n = 0
        # boxes and trees once, not per tile: a big window has 60,000 tiles and hundreds of lakes and rivers
        rivers = [(rv, rv["c"].min(0) - 10, rv["c"].max(0) + 10, cKDTree(rv["c"])) for rv in self.rivers]
        for tx, ty, res, X, Y, H in tiles:
            box = (tx - 20, ty - 20, tx + 270, ty + 270)
            P = None
            for fl in self.flows:
                n += fl.carve(tx, ty, res, X, Y, H)
            for lk in self.lakes:
                lo, hi = lk["lo"], lk["hi"]
                if hi[0] < box[0] or lo[0] > box[2] or hi[1] < box[1] or lo[1] > box[3]:
                    continue
                P = np.column_stack([X.ravel(), Y.ravel()]) if P is None else P
                Hf = H.reshape(-1)
                # only the points in the lake or next to its shore: a long reservoir has most of its box dry
                reach = max(3.0, 1.5 * res)
                cont = lk["path"].contains_points(P)
                if lk["box"] is not None:              # past a cut, and on it, the ground as it is
                    cont &= _inside(P, self.ext)
                dd = lk["rtree"].query(P, distance_upper_bound=reach)[0]
                j = np.flatnonzero(cont | (dd < reach))
                road = self.near_road(P[j], 0.0, lk["low"])
                # inside: under the water, deeper towards the centre (from 0.2 m at the shore to 1.5 m)
                inn = j[cont[j] & ~road]
                if len(inn):
                    Hf[inn] = np.minimum(Hf[inn], lk["level"] - _bed_depth(lk["rtree"].query(P[inn])[0]))
                    n += len(inn)
                # outside, in the shore strip: a hair above the water to hide the edge of the sheet (only where the
                # DEM is a little below: next to a dam the downstream terrain stays at its height)
                band = j[~cont[j] & ~road]                     # (those are closer than reach)
                lift = band[(Hf[band] < lk["level"] + 0.1) & (Hf[band] > lk["level"] - 1.0)]
                if lk["box"] is not None:
                    lift = lift[_inside(P[lift], self.ext)]
                if self.flows:                         # not across the mouth of a wide river
                    lift = lift[~self.in_wide_river(P[lift])]
                for o in self.lakes:                   # nor in another lake (two outlines that touch, a lake in an island)
                    if o is not lk and (o.get("area") or lk.get("area")) and len(lift) and \
                            (o["hi"] > P[lift].min(0)).all() and (o["lo"] < P[lift].max(0)).all():
                        lift = lift[~o["path"].contains_points(P[lift])]
                if len(lift):
                    Hf[lift] = lk["level"] + 0.1
                    n += len(lift)
            for rv, lo, hi, tree in rivers:
                if hi[0] < box[0] or lo[0] > box[2] or hi[1] < box[1] or lo[1] > box[3]:
                    continue
                P = np.column_stack([X.ravel(), Y.ravel()]) if P is None else P
                d, j = tree.query(P, distance_upper_bound=rv["w"] / 2 + res + 1.0)
                ok = np.isfinite(d)
                if not ok.any():
                    continue
                k = np.flatnonzero(ok)
                ok[k] = ~self.near_road(P[k], 0.0, rv["low"])
                if self.flows:                         # a wide river has its own bed
                    k = np.flatnonzero(ok)
                    ok[k] = ~self.in_wide_river(P[k])
                if self.beyond:                        # nor past the cut of an outline: a hole at the end of its sheet
                    k = np.flatnonzero(ok)
                    ok[k] = ~self._past_cut(P[k])
                jj = np.minimum(j, len(rv["c"]) - 1)
                bed = rv["z"][jj] - DEPTH[rv["kind"]] + np.clip(d - rv["w"] / 2, 0, None) * 0.8
                Hf = H.reshape(-1)
                Hf[ok] = np.minimum(Hf[ok], bed[ok])
                n += int(ok.sum())
        return n

    # --------------------------------------------------------------------------------------------- meshes
    def runs(self, rv):
        """Rows of the ribbon of a river or stream that are drawn, in stretches: not next to the roads nor under a sheet, nor behind
        the mouth of a culvert (culverts.py)."""
        keep = ~self.near_road(rv["c"], 1.0, rv["low"]) & ~self.under_sheet(rv["c"])
        keep[rv.get("cut", [])] = False
        keep = np.flatnonzero(keep)
        return [r for r in np.split(keep, np.flatnonzero(np.diff(keep) > 1) + 1) if len(r) >= 3]

    def ribbon(self, rv, rr, tz=None):
        """(left edge, right edge, their heights) of the ribbon at the rows rr. tz: as in meshes."""
        c, z, w = rv["c"], rv["z"], rv["w"]
        t = np.gradient(c, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
        lf = np.column_stack([-t[:, 1], t[:, 0]])
        L_ = c[rr] + lf[rr] * (w / 2 + 0.5); R_ = c[rr] - lf[rr] * (w / 2 + 0.5)
        if tz is None:
            return L_, R_, z[rr], z[rr]
        zl, zr = tz(L_[:, 0], L_[:, 1]), tz(R_[:, 0], R_[:, 1])          # on the finished terrain, each edge at its height
        zc = tz(c[rr, 0], c[rr, 1])
        zl = np.where(np.isfinite(zl), zl, z[rr]); zr = np.where(np.isfinite(zr), zr, z[rr])
        zc = np.where(np.isfinite(zc), zc, z[rr])
        return L_, R_, np.minimum(zl, zc) + 0.07, np.minimum(zr, zc) + 0.07

    def meshes(self, tz=None):
        """[(name, local pos (n, 3), uv, tris)] of the water sheets, with the faces upwards. tz: height of the terrain
        mesh (rivers and streams rest on it: the DEM is at another resolution and hid them in places)."""
        up = lambda P, T: SX._orient(P, np.asarray(T), np.tile([0, 0, 1.0], (len(T), 1)))
        out = []
        from scipy.spatial import Delaunay
        for k, lk in enumerate(self.lakes):
            # sheet that follows the outline (1 m outside, under the shore raised by carve): outline every 3 m +
            # 10 m grid inside, triangulated, and out with the triangles that fall outside the outline or on a road
            edges = [_sheet_edge(r[::3], ccw, lk["box"]) for r, ccw in lk["rings"]]
            edge = np.vstack(edges)
            G = _inner(lk, 10.0)
            G = G[lk["rtree"].query(G, distance_upper_bound=5.0)[0] > 4.0]
            P = np.vstack([edge, G])
            if len(P) < 3:
                continue
            tri = Delaunay(P).simplices
            cen = P[tri].mean(1)
            closed = [np.vstack([r, r[:1]]) for r in edges]
            ok = _Wet(closed[0], closed[1:]).contains_points(cen)
            if getattr(lk["path"], "dry", None) is not None:       # and a little under the dry ground
                ok &= lk["rtree"].query(cen, distance_upper_bound=12.0)[0] < 12.0
            ok = (ok | lk["path"].contains_points(cen)) & ~self.near_road(cen, -3, lk["low"])
            if not ok.any():
                continue
            used, inv = np.unique(tri[ok].ravel(), return_inverse=True)
            pos = np.column_stack([P[used], np.full(len(used), lk["level"])])
            if lk["box"] is not None:
                pos[:, 2] = self._sink_end(pos[:, :2], pos[:, 2])
            for part, (pp, uu, tt) in enumerate(_split_grid(pos, inv.reshape(-1, 3))):
                out.append((f"WATER_lake_{k}_{part}", pp, uu, up(pp, tt)))
        for k, fl in enumerate(self.flows):
            pos, tris = fl.sheet()
            for part, (pp, uu, tt) in enumerate(_split_grid(pos, tris)):
                out.append((f"WATER_wide_{k}_{part}", pp, uu, up(pp, tt)))
        for k, rv in enumerate(self.rivers):
            for run in self.runs(rv):
                for a in range(0, len(run) - 1, 80):                     # pieces of 240 m
                    rr = run[a:a + 81]
                    if len(rr) < 2:
                        continue
                    L_, R_, zl, zr = self.ribbon(rv, rr, tz)
                    pos = np.vstack([np.column_stack([L_, zl]), np.column_stack([R_, zr])])
                    m = len(rr)
                    tris = []
                    for i in range(m - 1):
                        tris += [[i, m + i, i + 1], [i + 1, m + i, m + i + 1]]
                    out.append((f"WATER_river_{k}_{a}", pos, pos[:, :2] / 8.0, up(pos, tris)))
        return out

    def dam_parts(self):
        """Dams: 4 m crest with parapets and downstream face down to the terrain (structure parts)."""
        out = []
        for g, t in self.dams:
            seg = np.linalg.norm(np.diff(g, axis=0), axis=1)
            s = np.r_[0, np.cumsum(seg)]
            u = np.arange(0, s[-1] + 1e-6, 2.0)
            c = np.column_stack([np.interp(u, s, g[:, 0]), np.interp(u, s, g[:, 1])])
            tg = np.gradient(c, axis=0); tg /= np.linalg.norm(tg, axis=1, keepdims=True) + 1e-9
            lf = np.column_stack([-tg[:, 1], tg[:, 0]])
            # reservoir side: that of the nearest lake (or that of the higher terrain)
            zl = self.sample(*(c + lf * 15).T); zr = self.sample(*(c - lf * 15).T)
            near = [lk for lk in self.lakes if np.min(np.linalg.norm(lk["g"] - c.mean(0), axis=1)) < 150]
            # (a reservoir of a relation may be far from full: there the ground gives the crest and the side)
            lake = next((lk for lk in near if not lk.get("area")), None)
            if lake is not None:
                up = 1 if lake["path"].contains_point(tuple(c[len(c) // 2] + lf[len(c) // 2] * 20)) else -1
                crest = lake["level"] + 3.0
            elif (zw := self._both_sides(c, lf)) is not None:     # wide river: the higher side is the one held back
                up = 1 if zw[0] >= zw[1] else -1
                crest = max(zw) + 3.0
            else:
                up = 1 if np.mean(zl) > np.mean(zr) else -1
                crest = float(np.max(self.sample(c[:, 0], c[:, 1]))) + 1.0
            crest = max([crest] + [lk["level"] + 1.0 for lk in near if lk.get("area")])
            crest = max(crest, float(np.percentile(self.sample(c[:, 0], c[:, 1]), 90)))
            down = -up
            n = len(c)
            ground_d = self.sample(*(c + down * lf * 3.0).T)
            # crest (4 m wide) and downstream face down to the terrain
            A = c + up * lf * 2.0; B = c + down * lf * 2.0
            top = np.full(n, crest)
            lfm = lf.mean(0)
            def strip(r0, r1, nrm):
                P = np.vstack([r0, r1])
                t_ = np.array([[i, n + i, i + 1] for i in range(n - 1)] + [[i + 1, n + i, n + i + 1] for i in range(n - 1)])
                return ("concrete", "wall", P, np.column_stack([np.r_[u, u], P[:, 2]]) / 4.0,
                        SX._orient(P, t_, np.tile(nrm, (len(t_), 1))))
            out.append(strip(np.column_stack([A, top]), np.column_stack([B, top]), [0, 0, 1.0]))
            low = np.minimum(ground_d - 1.0, crest - 2.0)
            out.append(strip(np.column_stack([B, top]), np.column_stack([B + down * lf * 0.5, low]), np.r_[down * lfm, 0.0]))
            # upstream: from the edge of the crest down to 6 m under the water
            out.append(strip(np.column_stack([A, top]), np.column_stack([A + up * lf * 1.5, np.full(n, crest - 9.0)]),
                             np.r_[up * lfm, 0.0]))
            # 1 m parapets on both sides of the crest
            for side_xy, sgn in ((A, up), (B, down)):
                for nn in (sgn, -sgn):
                    out.append(strip(np.column_stack([side_xy, top]), np.column_stack([side_xy, top + 1.0]),
                                     np.r_[nn * lfm, 0.0]))
        return out

    def _both_sides(self, c, lf):
        """Height of the wide rivers at the left and at the right of a dam (-inf without water), or None without any."""
        z = [-np.inf, -np.inf]
        for fl in self.flows:
            for i, sg in enumerate((1, -1)):
                q = c + sg * lf * 20
                k = fl.inside(q)
                if k.any():
                    z[i] = max(z[i], float(np.median(fl.height(q[k]))))
        return z if max(z) > -np.inf else None

    def report(self):
        """Log lines of the wide rivers: the fall of each one and the jumps between outlines that touch."""
        if not self.flows:
            return []
        out = [f"   wide river {fl.name or '?'}: {len(fl.polys)} outline(s), {fl.z.max():.1f} -> {fl.z.min():.1f} m "
               f"(falls {np.ptp(fl.z):.1f} m), height from {fl.source}" for fl in self.flows]
        free = [j for j in self.jumps if not j[1]]
        out.append(f"   wide rivers: {len(free)} jumps > 0.3 m between outlines that touch"
                   + (f", and {len(self.jumps) - len(free)} at a dam" if len(self.jumps) > len(free) else ""))
        return out + [f"   jump of {dz:.1f} m in the water at UTM {q[0] + X0:.0f} {q[1] + Y0:.0f}  <-- check" for dz, _, q in free]

    def summary(self):
        names = ", ".join("%s %.0f m" % (lk["name"] or "?", lk["level"]) for lk in self.lakes[:6])
        return (f"water: {len(self.lakes)} lakes ({names}), "
                f"{len(self.flows)} wide rivers, {sum(1 for r in self.rivers if r['kind'] == 'river')} rivers, "
                f"{sum(1 for r in self.rivers if r['kind'] == 'stream')} streams, {len(self.dams)} dams"
                + (f"; {self.ncut} outlines cut at the edge of the terrain" if self.ncut else "")
                + (f"; outlines rejected: {', '.join(self.skipped)}" if self.skipped else ""))


def _abutment(st, i, sgn):
    """Outline of the abutment of a bridge at its first or last row (structures.bridge_parts), a point every metre."""
    t = st.t[i] * sgn
    lf = np.array([-t[1], t[0]])
    half = float(st.hw) + SX.CORNICE["viaduct"] + SX.PARAPET_T + 0.4
    a, b = np.meshgrid([-1.0, 0.0, 1.0], np.linspace(-half, half, int(np.ceil(2 * half)) + 1))
    return st.xy[i] + (a.ravel()[:, None] + 0.5) * t + b.ravel()[:, None] * lf


def _contact(a, b):
    """Points of the outline a on the outline b, or inside it (they touch or overlap)."""
    if (a["hi"] < b["lo"] - 1).any() or (a["lo"] > b["hi"] + 1).any():
        return a["ring"][:0]
    return a["ring"][(b["rtree"].query(a["ring"], distance_upper_bound=1.0)[0] < 1.0) | b["path"].contains_points(a["ring"])]


class Flow:
    """Wide river: outlines that touch, with one height of the water per point. The bed, the shore and the sheet use
    the same height(): the one of the nearest point of the profile, which only goes down downstream."""
    def __init__(self, polys, dense, pins, water):
        self.polys, self.w = polys, water
        self.name = next((p["name"] for p in polys if p["name"]), "")
        self.lo = np.min([p["lo"] for p in polys], axis=0); self.hi = np.max([p["hi"] for p in polys], axis=0)
        # shore: the outlines without the stretches shared by two of them
        ring, edge, shared = [], [], [np.zeros((0, 2))]
        self.box = next((p["box"] for p in polys if p["box"] is not None), None)       # cut at the edge of the terrain
        corner = []                                    # points next to the end of a cut
        for p in polys:
            n = np.vstack([_outwards(r, ccw) for r, ccw in p["rings"]])
            pts = np.vstack([r for r, _ in p["rings"]])
            inner = np.zeros(len(n), bool)
            for q in polys:
                if q is not p:
                    inner |= q["path"].contains_points(pts + 0.5 * n)
            on = _on_cut(pts, p["box"]).any(1)
            ring.append(pts[~inner & ~on]); shared.append(pts[inner & ~on])
            edge.append(np.vstack([_sheet_edge(r, ccw, p["box"]) for r, ccw in p["rings"]])[~inner])
            corner.append(((on != np.roll(on, 1)) | (on != np.roll(on, -1)))[~inner])
        self.ring, self.edge, self.corner = np.vstack(ring), np.vstack(edge), np.concatenate(corner)
        self.rtree = cKDTree(self.ring)
        shared = np.vstack(shared)
        self.shared = cKDTree(shared) if len(shared) else None
        # profile
        chains = _merge([self._downhill(c) for c in self._centrelines(dense)])
        self.source = "its centreline" if chains else "the terrain along the outline"
        lone = [p for p in polys if p["kind"] is None]
        if lone and (not chains or np.ptp(np.percentile(np.concatenate([p["z"] for p in lone]), (5, 95))) > FLOW_FLAT):
            chains += self._axes(lone)
        self.xy, self.z = np.zeros((0, 2)), np.zeros(0)
        trees = [cKDTree(c) for c in chains]
        owner = [int(np.argmin([t.query(q)[0] for t in trees])) for q, _ in pins]
        for k, c in enumerate(chains):
            c, z = self._solve(c, [p for p, o in zip(pins, owner) if o == k])
            s = _length(c)
            u = np.r_[np.arange(0, s[-1], 1.0), s[-1]]
            self.xy = np.vstack([self.xy, np.column_stack([np.interp(u, s, c[:, 0]), np.interp(u, s, c[:, 1])])])
            self.z = np.r_[self.z, np.interp(u, s, z)]
        self.tree = cKDTree(self.xy)
        self.low = water._low_decks(self.lo, self.hi, self.height)

    def inside(self, P):
        out = np.zeros(len(P), bool)
        b = np.flatnonzero(np.all((P > self.lo) & (P < self.hi), axis=1))
        if len(b):
            q = P[b]
            hit = np.zeros(len(b), bool)
            for p in self.polys:
                k = np.flatnonzero(~hit & np.all((q >= p["lo"]) & (q <= p["hi"]), axis=1))
                hit[k] = p["path"].contains_points(q[k])
            if self.shared is not None:                # on the edge shared by two outlines, neither contains it
                k = np.flatnonzero(~hit)
                k = k[self.shared.query(q[k], distance_upper_bound=0.6)[0] < 0.6]
                hit[k] = self.rtree.query(q[k], distance_upper_bound=1.0)[0] > 0.6
            out[b] = hit if self.box is None else hit & _inside(q, self.box)
        return out

    def height(self, P):
        return self.z[self.tree.query(P)[1]]

    # ---- profile
    def _centrelines(self, dense):
        """Stretches of the centrelines inside the outlines (a stretch outside shorter than 60 m does not cut them)."""
        out = []
        for kind, c in dense:
            ps = [p for p in self.polys if p["kind"] == kind]
            if not ps or (c.max(0) < self.lo).any() or (c.min(0) > self.hi).any():
                continue
            k = np.logical_or.reduce([getattr(p["path"], "outer", p["path"]).contains_points(c) for p in ps])      # over an island too
            s = _length(c)
            runs = []
            for a, b in _runs(k):
                if runs and s[a] - s[runs[-1][1]] < 60.0 and (self.box is None or _inside(c[runs[-1][1]:a], self.box).all()):
                    runs[-1][1] = b
                else:
                    runs.append([a, b])
            out += [c[a:b + 1] for a, b in runs if b > a]
        return out

    def _downhill(self, c):
        """OSM draws the rivers downstream; turned round only if the DEM clearly says the opposite."""
        z = self.w.sample(c[:, 0], c[:, 1])
        n = max(1, min(15, len(c) // 2))
        return c[::-1] if np.median(z[-n:]) > np.median(z[:n]) + 1.0 else c

    def _axes(self, polys):
        """Axis of the outlines without a centreline (one per group that touches): the middle of each strip of equal
        distance, measured inside the water, to its farthest end."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components, dijkstra
        lo = np.min([p["lo"] for p in polys], axis=0); hi = np.max([p["hi"] for p in polys], axis=0)
        cell = max(4.0, float(np.sqrt(sum(_area(p["g"]) for p in polys) / 4000.0)))
        nx, ny = np.ceil((hi - lo) / cell).astype(int) + 1
        P = lo + np.stack(np.meshgrid(np.arange(nx), np.arange(ny)), -1).reshape(-1, 2) * cell
        inn = np.zeros(len(P), bool)
        for p in polys:                                # in an outline, or at less than half a cell from it
            k = np.flatnonzero(~inn)
            inn[k] = p["path"].contains_points(P[k])
            k = k[~inn[k]]
            inn[k] = p["rtree"].query(P[k], distance_upper_bound=0.5 * cell)[0] < 0.5 * cell
        idx = np.full(len(P), -1); idx[inn] = np.arange(inn.sum())
        grid = idx.reshape(ny, nx)
        ii, jj, ww = [], [], []
        for a, b, w in ((grid[:, :-1], grid[:, 1:], 1.0), (grid[:-1], grid[1:], 1.0),
                        (grid[:-1, :-1], grid[1:, 1:], 2 ** 0.5), (grid[:-1, 1:], grid[1:, :-1], 2 ** 0.5)):
            m = (a >= 0) & (b >= 0)
            ii.append(a[m]); jj.append(b[m]); ww.append(np.full(m.sum(), w * cell))
        Q = P[inn]
        G = coo_matrix((np.concatenate(ww), (np.concatenate(ii), np.concatenate(jj))), shape=(len(Q), len(Q))).tocsr()
        _, lab = connected_components(G, directed=False)
        out = []
        for v in np.unique(lab):
            mine = lab == v
            if mine.sum() < 10 and len(np.unique(lab)) > 1:
                continue
            far = lambda k: np.where(mine, dijkstra(G, directed=False, indices=k), -1.0)
            d = far(int(np.argmax(far(int(np.flatnonzero(mine)[0])))))
            b = np.floor(d / max(12.0, 2 * cell)).astype(int)
            c = np.array([Q[b == k].mean(0) for k in range(b.max() + 1) if (b == k).any()])
            out.append(self._downhill(_along(c, 3.0)))
        return out

    def _solve(self, c, pins):
        """Heights along a chain of centrelines, downstream: the DEM smoothed (not across a dam), bent to the lakes it
        touches and to the chains already solved that it meets, and never going up."""
        ends = [None, None]                            # heights of the chains it starts from and ends in
        if len(self.xy):
            t = cKDTree(self.xy)
            d, j = t.query(c[[0, -1]])
            for e in (0, 1):
                if d[e] < 1.0:
                    ends[e] = float(self.z[j[e]])
            if ends == [None, None] and d.min() < 150.0:   # an axis has no shared node: its nearest end
                ends[int(np.argmin(d))] = float(self.z[j[int(np.argmin(d))]])
            if None not in ends and ends[0] < ends[1]:
                c, ends = c[::-1], ends[::-1]
        s = _length(c)
        raw = np.asarray(self.w.sample(c[:, 0], c[:, 1]), float)
        seg = np.zeros(len(c), int)
        if self.w.dam_tree is not None:                # the jump of a dam stays: each side is smoothed on its own
            for a, b in _runs(self.w.dam_tree.query(c)[0] < 3.0):
                seg[(a + b + 1) // 2:] += 1
        for v in np.unique(seg):
            k = seg == v
            raw[k] = gaussian_filter1d(median_filter(raw[k], size=15, mode="nearest"), 3, mode="nearest")
        links = [(int(np.argmin(np.linalg.norm(c - q, axis=1))), lv) for q, lv in pins]
        links = [(j, lv) for j, lv in links if abs(raw[j] - lv) <= LINK_MAX]
        links += [(j, lv) for j, lv in ((0, ends[0]), (len(c) - 1, ends[1])) if lv is not None]
        for j, lv in links:
            raw += np.where(seg == seg[j], np.clip(1 - np.abs(s - s[j]) / LINK_RAMP, 0, 1), 0) * (lv - raw[j])
        for j, lv in links:
            raw[:j + 1] = np.maximum(raw[:j + 1], lv); raw[j:] = np.minimum(raw[j:], lv)
        return c, np.minimum.accumulate(raw)

    # ---- terrain and sheet
    def bed(self, P):
        """(mask of the points with the bed under the water, its height there)."""
        k = self.inside(P)
        if not k.any():
            return k, np.zeros(0)
        q = P[k]
        g = self.w.gap(q, self.low)[0] - SEAM
        dd = np.minimum(self.rtree.query(q)[0], g)
        ok = g > 0
        k[k] = ok
        return k, self.height(q[ok]) - _bed_depth(dd[ok])

    def carve(self, tx, ty, res, X, Y, H):
        """Like the lakes in Water.carve, for one tile."""
        if (np.array([tx, ty]) > self.hi + 10).any() or (np.array([tx, ty]) + 250 < self.lo - 10).any():
            return 0
        P = np.column_stack([X.ravel(), Y.ravel()])
        Hf = H.reshape(-1)
        k, bed = self.bed(P)
        Hf[k] = np.minimum(Hf[k], bed)
        # shore, and strip between the bed and the edge of the sheet next to a road: a hair above the water, to hide that
        # edge (only where the DEM is a little below, as in the lakes, and not inside other water)
        reach = max(3.0, 1.5 * res)
        m = ~k & (self.inside(P) | (self.rtree.query(P, distance_upper_bound=reach)[0] < reach))
        if self.box is not None:                       # past a cut, the ground as it is
            m &= _inside(P, self.box)
        if m.any():
            q = P[m]
            lv = self.height(q) + 0.1
            up = (Hf[m] < lv) & (Hf[m] > lv - 1.1) & (self.w.gap(q, self.low)[0] > -1.0)
            for lk in self.w.lakes:
                up &= ~lk["path"].contains_points(q)
            for fl in self.w.flows:
                if fl is not self:
                    up &= ~fl.inside(q)
            m[m] = up
            Hf[m] = lv[up]
        return int(k.sum() + m.sum())

    def sheet(self):
        """(positions, triangles): shore 1 m outside the outline (under the ground raised by carve), 10 m grid inside, and
        next to the roads and dams a 2.5 m one that ends exactly ROAD_GAP m from the carriageway or abutment."""
        gap = lambda P: self.w.gap(P, self.low)
        G = np.vstack([np.zeros((0, 2))] + [Q[self.inside(Q)] for Q in _grid_near(self.lo, self.hi, 10.0, self.polys)])
        F, g, cen, rad = [np.zeros((0, 2))], [np.zeros(0)], [np.zeros((0, 2))], [np.zeros(0)]
        for Q in _grid_near(self.lo, self.hi, 2.5, self.polys):    # a row of blocks at a time, keeping only what is near
            Q = Q[self.inside(Q)]
            gq, cq, rq = gap(Q)
            near = np.abs(gq) < 10
            if self.w.dam_tree is not None:
                near |= self.w.dam_tree.query(Q, distance_upper_bound=12)[0] < 12
            F.append(Q[near]); g.append(gq[near]); cen.append(cq[near]); rad.append(rq[near])
        F, g, cen, rad = map(np.concatenate, (F, g, cen, rad))
        b = np.abs(g) < 3                              # moved to the edge of the zone without water
        v = F[b] - cen[b]
        B = cen[b] + v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9) * (rad[b] + 0.15)[:, None]
        inner = np.vstack([B[self.inside(B)], F[g > 1.2], G])
        inner = inner[self.rtree.query(inner)[0] > 1.5]
        eg = gap(self.edge)[0]
        P = np.vstack([self.edge[(np.arange(len(eg)) % 3 == 0) | (np.abs(eg) < 6) | self.corner], inner])
        P = P[gap(P)[0] >= 0]
        P = P[np.sort(np.unique(np.round(P / 0.7), axis=0, return_index=True)[1])]
        if len(P) < 3:
            return np.zeros((0, 3)), np.zeros((0, 3), int)
        from scipy.spatial import Delaunay
        tri = Delaunay(P).simplices
        cen = P[tri].mean(1)
        ok = self.inside(cen)                          # (most triangles of a river with bends are over dry land)
        k = np.flatnonzero(~ok)
        ok[k] = self.rtree.query(cen[k], distance_upper_bound=0.8)[0] < 0.8
        if self.box is not None:                       # past a cut: where there is water at the cut
            k = np.flatnonzero(~ok & ~_inside(cen, self.box))
            ok[k] = self.inside(np.clip(cen[k], self.box[:2] + 0.05, self.box[2:] - 0.05))
        k = np.flatnonzero(ok)
        ok[k] = gap(cen[k])[0] > 0
        tri = tri[ok]
        used, inv = np.unique(tri.ravel(), return_inverse=True)
        z = self.height(P[used])
        return np.column_stack([P[used], z if self.box is None else self.w._sink_end(P[used], z)]), inv.reshape(-1, 3)


def _merge(runs):
    """Chains of centrelines, the longest first: each way continues in the one that starts at its last node."""
    pool = sorted(runs, key=lambda c: -_length(c)[-1])
    out = []
    while pool:
        c = pool.pop(0)
        grown = True
        while grown:
            grown = False
            for i, q in enumerate(pool):
                after = np.linalg.norm(q[0] - c[-1]) < 0.1
                if after or np.linalg.norm(q[-1] - c[0]) < 0.1:
                    c = np.vstack([c, q[1:]] if after else [q[:-1], c])
                    pool.pop(i); grown = True
                    break
        out.append(c)
    return sorted(out, key=lambda c: -_length(c)[-1])


def _split_grid(pos, tris, tile=400.0):
    c = pos[tris].mean(1)[:, :2]
    key = np.floor(c / tile).astype(np.int64)
    kk = key[:, 0] * 1_000_003 + key[:, 1]
    for v in np.unique(kk):
        tk = tris[kk == v]
        used, inv = np.unique(tk.ravel(), return_inverse=True)
        p = pos[used]
        yield p, p[:, :2] / 20.0, inv.reshape(-1, 3)
