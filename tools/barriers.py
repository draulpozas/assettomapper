"""Fences, low walls and walls beside the roads, placed in plan view (config BARRIERS, FENCES, BARRIERS_REMOVE).

Three sources, in order of precedence: what the config places by hand (FENCES), the barriers of OpenStreetMap
(data/osm/barriers.json) and, only next to houses, a fill of invented ones. Nothing here needs the terrain or a build:
build_track.py, the app and the picture below use the same lines. The meshes are in roadside.py.

Usage:  .venv\\Scripts\\python.exe tools\\barriers.py [--map <id>] [--crop X Y SIZE]     (UTM centre and side, m)
Output: maps/<id>/out/barriers.png (with --crop, barriers_X_Y.png)
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter, defaultdict

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.spatial import cKDTree

import mapcfg as M

STYLES = ("wood_wire", "block_mesh", "stone_low", "plaster_wall", "concrete_wall", "chain_link", "railing", "hedge")
HEIGHT = dict(wood_wire=1.35, block_mesh=2.1, stone_low=1.05, plaster_wall=1.9, concrete_wall=1.7, chain_link=1.8,
              railing=1.6, hedge=1.5)
OLD_STYLES = ("wood_wire", "block_mesh")          # the two that FENCES had: their entries are drawn as before
DEFAULTS = dict(osm=True, fill=True, house_dist=40.0, offset=3.0, reach=50.0)
HOUSE_MIN = 10.0            # m: a house closer to the road than this has its facade on the street, nothing in front
FILL_SIDE = 15.0            # m of fill past the front of a house, each side
FILL_JOIN = 20.0            # fill stretches closer than this are one
FILL_MIN = 8.0
DRIVE = 4.0                 # m of the entrance in front of each house
STREET_EDGE = 1.0           # m from the asphalt: a way closer than this is the road itself, not a street beside it
GATE = 3.5                  # m of the opening at a barrier=gate node
MIN_PIECE = 2.0
FILL_PIECE = 4.0            # m: shorter bits of fill between two openings are not drawn
ROAD_MIN, ROAD_PUSH, ROAD_SHIFT = 1.0, 1.5, 4.0   # m from the asphalt: closer is moved, to this, by this much at most
CLASSES = ("wall", "fence", "hedge", "retaining_wall")
DWELLINGS = ("house", "detached", "apartments", "farm")
FILL_KINDS = DWELLINGS + ("industrial",)
NOT_HOUSES = ("shed", "garage")   # they neither ask for a wall nor stop one
FILL_STYLES = ("plaster_wall", "block_mesh", "railing", "stone_low", "hedge")
# share of each of FILL_STYLES beside the houses of each region (building_regions.NAMES)
WEIGHTS = dict(
    spain_mountains_central=(10, 25, 5, 50, 10), spain_castile=(25, 25, 5, 35, 10), spain_rioja=(30, 25, 5, 30, 10),
    spain_mediterranean=(45, 20, 15, 5, 15), spain_andalusia=(50, 10, 25, 10, 5), spain_manchego=(45, 30, 5, 15, 5),
    spain_galicia=(10, 15, 5, 60, 10), spain_cantabrian=(15, 15, 5, 40, 25), spain_aragon=(30, 30, 5, 25, 10),
    spain_catalonia=(25, 20, 10, 30, 15), italy_tuscan=(40, 10, 15, 10, 25), city_mediterranean=(40, 15, 30, 5, 10),
    generic=(30, 30, 10, 15, 15))
WAY_WIDTH = dict(motorway=9.0, trunk=8.0, primary=7.0, secondary=6.0, tertiary=5.5, unclassified=5.0, residential=5.0,
                 living_street=5.0, service=4.0, track=3.5, footway=1.6, path=1.0, cycleway=2.5, steps=2.0,
                 pedestrian=4.0, bridleway=2.0)
FOOT = ("footway", "path", "cycleway", "steps", "pedestrian", "bridleway")


def options(cfg) -> dict | None:
    """BARRIERS of a config with its defaults; None = neither OpenStreetMap nor fill (FENCES are still drawn)."""
    b = getattr(cfg, "BARRIERS", {})
    if b in (None, False):
        return None
    b = {} if b is True else dict(b)
    for k in sorted(set(b) - set(DEFAULTS)):
        print(f"WARNING: BARRIERS: unknown key {k!r} (the keys: {', '.join(DEFAULTS)})")
    return {**DEFAULTS, **{k: v for k, v in b.items() if k in DEFAULTS}}


def is_new(f) -> bool:
    """A FENCES entry that did not exist before BARRIERS: a new style, or written by the app (nearest=True). The others
    are drawn exactly as they always were."""
    return f.get("style", "wood_wire") not in OLD_STYLES or bool(f.get("nearest"))


def _rng(*key):
    return np.random.default_rng(int.from_bytes(hashlib.sha1("|".join(map(str, key)).encode()).digest()[:8], "big"))


def _local(utm):
    return np.asarray(utm, float) - (M.WIN["x0"], M.WIN["y0"])


def _length(p):
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) if len(p) > 1 else 0.0


def _resample(p, step):
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    if s[-1] < 1e-6:
        return p[:1], s[:1]
    u = np.linspace(0, s[-1], max(2, int(np.ceil(s[-1] / step)) + 1))
    u = np.unique(np.concatenate([u, s]))                      # the corners stay
    u = u[np.r_[True, np.diff(u) > 1e-3]]
    return np.column_stack([np.interp(u, s, p[:, 0]), np.interp(u, s, p[:, 1])]), u


def _thin(p, step=4.0):
    """The polyline p with a point every step m at most (for the rays, which look at every segment)."""
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    u = np.linspace(0, s[-1], max(2, int(np.ceil(s[-1] / step)) + 1))
    return np.column_stack([np.interp(u, s, p[:, 0]), np.interp(u, s, p[:, 1])])


def _runs(mask):
    i = np.flatnonzero(mask)
    return [] if not len(i) else np.split(i, np.flatnonzero(np.diff(i) > 1) + 1)


def _pieces(p, keep, least=MIN_PIECE):
    return [p[r] for r in _runs(keep) if len(r) > 1 and _length(p[r]) >= least]


def _cross(p, q):
    """Where the segments of the polyline p cross those of the polyline q: [(arc length on p, |sine| of the angle, point)]."""
    a, e = p[:-1], np.diff(p, axis=0)
    c, f = q[:-1], np.diff(q, axis=0)
    w = c[None] - a[:, None]
    den = e[:, None, 0] * f[None, :, 1] - e[:, None, 1] * f[None, :, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (w[..., 0] * f[None, :, 1] - w[..., 1] * f[None, :, 0]) / den
        u = (w[..., 0] * e[:, None, 1] - w[..., 1] * e[:, None, 0]) / den
    hit = (np.abs(den) > 1e-9) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
    s = np.r_[0, np.cumsum(np.linalg.norm(e, axis=1))]
    out = []
    for i, j in zip(*np.nonzero(hit)):
        sin = abs(den[i, j]) / max(np.linalg.norm(e[i]) * np.linalg.norm(f[j]), 1e-9)
        out.append((s[i] + t[i, j] * (s[i + 1] - s[i]), sin, a[i] + t[i, j] * e[i]))
    return out


def _to_line(q, p):
    """Distance from each point q (n, 2) to the polyline p, and the arc length of the nearest place on it."""
    a, e = p[:-1], np.diff(p, axis=0)
    L2 = np.maximum((e * e).sum(1), 1e-9)
    t = np.clip(((q[:, None] - a[None]) * e[None]).sum(2) / L2, 0, 1)
    d = np.linalg.norm(a[None] + t[..., None] * e[None] - q[:, None], axis=2)
    j = d.argmin(1)
    i = np.arange(len(q))
    s = np.r_[0, np.cumsum(np.sqrt(L2))]
    return d[i, j], s[j] + t[i, j] * np.sqrt(L2[j])


# ------------------------------------------------------------------------------------------------ what stands around
class Around:
    """Everything a barrier has to keep clear of or open for."""

    def __init__(self, opt):
        import houses as H
        self.opt = opt
        self.roads = H.roads()
        self.asphalt = H.Asphalt(self.roads)
        self.houses = H.load(self.roads)
        self.H = H
        self.notes = []
        self.gaps = []                                   # (point, kind) of the openings made, for the picture
        self.unmatched = set()                           # entries of BARRIERS_REMOVE that found nothing
        self.centres = np.array([h["centre"] for h in self.houses]).reshape(-1, 2)
        self.radius = np.array([np.linalg.norm(h["poly"] - h["centre"], axis=1).max() for h in self.houses])
        self.htree = cKDTree(self.centres) if len(self.houses) else None
        self.rmax = float(self.radius.max()) if len(self.houses) else 0.0
        self.ways, gates, self.decks, self.streets = self._ways()
        self.gates = np.array(gates).reshape(-1, 2)
        self.wlo = np.array([p.min(0) for p, _ in self.ways]).reshape(-1, 2)
        self.whi = np.array([p.max(0) for p, _ in self.ways]).reshape(-1, 2)
        # the asphalt beside a bridge or a tunnel
        self.on_deck = np.zeros(len(self.asphalt.p), bool)
        if len(self.decks):
            self.on_deck = cKDTree(self.decks).query(self.asphalt.p, distance_upper_bound=3.0)[0] < 3.0
        t = np.gradient(self.asphalt.p, axis=0)
        t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
        self.normal = np.column_stack([-t[:, 1], t[:, 0]])
        self.supports = self._supports()

    def _ways(self):
        """([(points, half-width of its opening)], gate nodes, points of roads on bridges and in tunnels, the ways for
        vehicles cut in short lines for the rays)."""
        tr = M.to_utm()

        def xy(g):
            x, y = tr.transform([p["lon"] for p in g], [p["lat"] for p in g])
            return np.column_stack([np.asarray(x) - M.WIN["x0"], np.asarray(y) - M.WIN["y0"]])

        ways, gates, decks, streets = [], [], [], []
        for path in (M.OSM, M.OSM_BARRIERS):
            if not path.exists():
                continue
            for e in json.loads(path.read_text(encoding="utf-8"))["elements"]:
                tg = e.get("tags", {})
                if e["type"] == "node" and tg.get("barrier") == "gate":
                    gates.append(xy([e])[0])
                hw = tg.get("highway")
                if e["type"] != "way" or hw is None or len(e.get("geometry", [])) < 2:
                    continue
                p = xy(e["geometry"])
                if tg.get("bridge") not in (None, "no") or tg.get("tunnel") not in (None, "no"):
                    decks.append(_resample(p, 2.0)[0])
                    continue
                base = hw.removesuffix("_link")
                if base not in WAY_WIDTH:
                    continue
                try:
                    width = float(str(tg["width"]).split()[0])
                except (KeyError, ValueError, IndexError):
                    width = WAY_WIDTH[base]
                # a footway opens what it is wide; vehicles need a metre more on each side
                ways.append((p, width / 2 if base in FOOT else width / 2 + 1.0))
                if base not in FOOT:
                    q = _thin(p)
                    streets += [q[i:i + 17] for i in range(0, len(q) - 1, 16)]
        decks = np.vstack(decks) if decks else np.zeros((0, 2))
        return ways, gates, decks, streets

    def _supports(self):
        """[(point, radius)] of the supports of the power lines."""
        if getattr(M.C, "POWER_LINES", True) in (None, False) or not M.OSM_POWER.exists():
            return []
        if not (M.DEM_NPY.exists() and M.DEM_META.exists()):
            self.notes.append("no elevation yet: the supports of the power lines are not looked at")
            return []
        import powerlines
        from trees import load_dem
        got = powerlines.plan(load_dem())
        return [] if got is None else [(s["xy"], powerlines._footprint(s["kind"], s["kv"]) + 0.3) for s in got[0]]

    def near_houses(self, q, margin):
        """True where point q (n, 2) is inside a house or closer than margin to one."""
        out = np.zeros(len(q), bool)
        if self.htree is None or not len(q):
            return out
        from matplotlib.path import Path as MPath
        qt = cKDTree(q)
        lo, hi = q.min(0) - self.rmax - margin, q.max(0) + self.rmax + margin
        for j in np.flatnonzero(((self.centres >= lo) & (self.centres <= hi)).all(1)):
            i = qt.query_ball_point(self.centres[j], self.radius[j] + margin)
            if not i:
                continue
            ring = self.houses[j]["poly"]; ring = np.vstack([ring, ring[:1]])
            inside = MPath(ring).contains_points(q[i])
            out[i] |= inside | (_to_line(q[i], ring)[0] < margin)
        return out

    def near_deck(self, q):
        """True where the barrier would be on a bridge or over a tunnel mouth."""
        d, i = self.asphalt.tree.query(q)
        return self.on_deck[i] & (d < self.asphalt.hw[i] + 4.0)

    def holes(self, p, length, ways=True):
        """Intervals (arc length) of the polyline p where something goes through it: ways, gates, power supports."""
        out = []
        lo, hi = p.min(0), p.max(0)
        if ways:
            for n in np.flatnonzero(((self.whi >= lo - 2) & (self.wlo <= hi + 2)).all(1)):
                q, half = self.ways[n]
                # only the segments of the way beside the barrier: ways can be kilometres long
                seg = np.flatnonzero(((np.maximum(q[:-1], q[1:]) >= lo - 2) & (np.minimum(q[:-1], q[1:]) <= hi + 2)).all(1))
                for s, sin, at in (h for r in np.split(seg, np.flatnonzero(np.diff(seg) > 1) + 1) if len(r)
                                   for h in _cross(p, q[r[0]:r[-1] + 2])):
                    h = half / max(sin, 0.5)
                    out.append((s - h, s + h, at, "way"))
                d, s = _to_line(q[[0, -1]], p)                    # a way that ends at the barrier
                for k in np.flatnonzero(d < 1.0):
                    out.append((s[k] - half, s[k] + half, q[[0, -1]][k], "way"))
            for g in self.gates[((self.gates >= lo - 1) & (self.gates <= hi + 1)).all(1)]:
                d, s = _to_line(g[None], p)
                if d[0] < 1.0:
                    out.append((s[0] - GATE / 2, s[0] + GATE / 2, g, "gate"))
        for c, r in self.supports:
            if (c < lo - r).any() or (c > hi + r).any():
                continue
            d, s = _to_line(c[None], p)
            if d[0] < r:
                h = float(np.sqrt(r * r - d[0] ** 2))
                out.append((s[0] - h, s[0] + h, c, "support"))
        return [(max(a, 0.0), min(b, length), at, k) for a, b, at, k in out if b > 0 and a < length]

    def cut(self, p, ways=True, extra=()):
        """The polyline p with its openings: the pieces left."""
        q, s = _resample(p, 0.5)
        keep = np.ones(len(q), bool)
        for a, b, at, kind in [*self.holes(p, s[-1], ways), *extra]:      # (p has the corners of q: same arcs)
            inside = (s > a) & (s < b)
            if inside.any():
                keep &= ~inside
                self.gaps.append((np.asarray(at, float), kind))
        return _pieces(q, keep)


def line(pts, style, src, look=None, height=None, seed=0, **more):
    return dict(pts=pts, style=style, src=src, look=look, height=float(height or HEIGHT[style]), seed=int(seed), **more)


# ------------------------------------------------------------------------------------------------ by hand
def manual_lines(rds):
    """The FENCES of the config. The old ones keep the random numbers, the order and the road they always had (in plan:
    the build also cuts them at other roads)."""
    import roadside
    out, rng = [], np.random.default_rng(21)
    cover = {}
    old = sorted(((n, f) for n, f in enumerate(roadside.FENCES) if not is_new(f)), key=lambda q: q[1].get("style") != "block_mesh")
    for n, f in old:
        st = roadside._stroke(rds, f["road"])
        if st is None:
            continue
        style = f.get("style", "wood_wire")
        for side, runs in roadside._fence_lines(st, f, None, rng).items():
            for idx, q in runs:
                if style == "block_mesh":
                    cover.setdefault((id(st), side), set()).update(idx.tolist())
                else:
                    keep = np.array([i not in cover.get((id(st), side), set()) for i in idx])
                    idx, q = idx[keep], q[keep]
                if len(idx) > 2:
                    out.append(line(q, style, "manual", old=True, i=n))
    for n, f in ((n, f) for n, f in enumerate(roadside.FENCES) if is_new(f)):
        style = f.get("style", "wood_wire")
        if style not in STYLES:
            print(f"WARNING: FENCES: unknown style {style!r} (the styles: {', '.join(STYLES)})")
            continue
        a, b = _local(f["frm"]), _local(f["to"])
        best = [(cKDTree(r.xy).query([a, b])[0].sum(), i) for i, r in enumerate(rds) if r.ref == f["road"]]
        if not best:
            print(f"WARNING: FENCES: there is no road {f['road']!r}")
            continue
        st = rds[min(best)[1]]
        rng_f = _rng("fence", f["road"], np.round(f["frm"]).tolist(), np.round(f["to"]).tolist(), style)
        for side, runs in roadside._fence_lines(st, f, None, rng_f).items():
            for idx, q in runs:
                out.append(line(q, style, "manual", height=f.get("height"), seed=rng_f.integers(2 ** 31), i=n))
    return out


# ------------------------------------------------------------------------------------------------ OpenStreetMap
def _osm_lines():
    """[(points, tags)]: the barrier ways of barriers.json, those with the same tags that meet end to end joined."""
    tr = M.to_utm()
    groups = defaultdict(list)
    for e in json.loads(M.OSM_BARRIERS.read_text(encoding="utf-8"))["elements"]:
        tg = e.get("tags", {})
        if e["type"] != "way" or tg.get("barrier") not in CLASSES or len(e.get("geometry", [])) < 2:
            continue
        x, y = tr.transform([p["lon"] for p in e["geometry"]], [p["lat"] for p in e["geometry"]])
        p = np.column_stack([np.asarray(x) - M.WIN["x0"], np.asarray(y) - M.WIN["y0"]])
        groups[tuple(tg.get(k) for k in ("barrier", "fence_type", "wall", "height"))].append(p)
    out = []
    for key, lines_ in sorted(groups.items(), key=lambda g: str(g[0])):
        tags = {k: v for k, v in zip(("barrier", "fence_type", "wall", "height"), key) if v is not None}
        lines_.sort(key=lambda p: tuple(np.round(np.sort(p, axis=0)[0], 1)) + (len(p),))
        ends = defaultdict(list)
        k = lambda q: (round(float(q[0]), 1), round(float(q[1]), 1))
        for i, p in enumerate(lines_):
            ends[k(p[0])].append(i); ends[k(p[-1])].append(i)
        used = set()
        for i, p in enumerate(lines_):
            if i in used:
                continue
            used.add(i)
            for _ in range(2):                                    # grow at one end, then at the other
                while True:
                    here = ends[k(p[-1])]
                    nxt = [j for j in here if j not in used]
                    if len(here) != 2 or not nxt:
                        break
                    q = lines_[nxt[0]]
                    used.add(nxt[0])
                    p = np.vstack([p, (q if k(q[0]) == k(p[-1]) else q[::-1])[1:]])
                p = p[::-1]
            out.append((p, tags))
    return out


def _stone_houses(region) -> bool:
    import building_styles
    S = building_styles.style(dict(base=region))
    return sum(w for name, w in S["kinds"]["house"]["walls"].items() if S["walls"][name].get("gen") in ("stone", "granite", "sillar")) >= 0.5


def osm_style(tags, near, region, rng):
    """(style, height) of an OSM line. near: there is a house within 40 m of it."""
    barrier = tags.get("barrier")
    fence, wall = tags.get("fence_type"), tags.get("wall")
    style = None
    if barrier == "hedge":
        style = "hedge"
    elif barrier == "retaining_wall":
        style = "stone_low" if (getattr(M.C, "WALLS", None) or {}).get("style", "stone") in ("stone", "piedra") else "concrete_wall"
    elif barrier == "fence":
        style = {"wire": "wood_wire", "barbed_wire": "wood_wire", "split_rail": "wood_wire", "chain_link": "chain_link",
                 "railing": "railing"}.get(fence)
        style = style or (str(rng.choice(["block_mesh", "chain_link"])) if near else "wood_wire")
    else:
        style = {"stone": "stone_low", "dry_stone": "stone_low", "concrete": "concrete_wall"}.get(wall)
        style = style or ("stone_low" if not near or _stone_houses(region) else "plaster_wall")
    try:
        height = float(np.clip(float(str(tags["height"]).replace("m", "").strip()), 0.5, 3.0))
    except (KeyError, ValueError):
        height = None
    return style, height


def _off_asphalt(around, p):
    """Moves or removes what of the polyline p is on the asphalt or right beside it. Returns (points, keep, moved)."""
    q = _resample(p, 1.0)[0]
    asphalt = around.asphalt
    bad = asphalt.clearance(q) < ROAD_MIN
    keep = np.ones(len(q), bool)
    if not bad.any():
        return q, keep, False
    d, i = asphalt.tree.query(q)
    normal = around.normal
    lat = ((q - asphalt.p[i]) * normal[i]).sum(1)
    out, moved = q.copy(), False
    for r in _runs(bad):
        ends = [j for j in (r[0] - 1, r[-1] + 1) if 0 <= j < len(q)]
        signs = [np.sign(lat[j]) for j in ends]
        if len(signs) == 2 and signs[0] != signs[1]:            # it comes out on the other side: it crosses the road
            keep[r] = False
            continue
        side = signs[0] if signs else (1.0 if (lat[r] >= 0).mean() >= 0.5 else -1.0)
        # the sense of the road can turn between two strokes: take that of the nearest point of each
        ref = asphalt.road[i[ends[0]]] if ends else asphalt.road[i[r[0]]]
        for j in r:
            if asphalt.road[i[j]] != ref and ends:
                keep[j] = False
                continue
            new = asphalt.p[i[j]] + side * (asphalt.hw[i[j]] + ROAD_PUSH) * normal[i[j]]
            if np.linalg.norm(new - q[j]) > ROAD_SHIFT:
                keep[j] = False
            else:
                out[j], moved = new, True
    keep &= asphalt.clearance(out) >= ROAD_MIN - 0.05
    return out, keep, moved


def osm_lines(around, stats):
    if not around.opt["osm"]:
        return []
    if not M.OSM_BARRIERS.exists():
        around.notes.append("no data/osm/barriers.json: only the fill and the FENCES (python tools/fetch_osm.py --extras)")
        return []
    reach = around.opt["reach"]
    out = []
    dwell = [h for h in around.houses if h["kind"] in DWELLINGS]
    dtree = cKDTree(np.array([h["centre"] for h in dwell])) if dwell else None
    allxy = np.vstack([r.xy for r in around.roads]); allhw = np.concatenate([r.hwv for r in around.roads])
    rtree = cKDTree(allxy)
    for p, tags in _osm_lines():
        if (p.max(0) < -reach).any() or (p.min(0) > np.array([M.WIN["w"], M.WIN["h"]]) + reach).any():
            continue
        q = _resample(p, 1.0)[0]
        d, i = rtree.query(q)
        inreach = d - allhw[i] <= reach
        if not inreach.any():
            continue
        # one style for the whole line, from its own shape and not from ids
        rng = _rng("osm", np.round(p.mean(0)).tolist(), round(_length(p)), tags.get("barrier"))
        region, near = "generic", False
        if dtree is not None:
            dd, j = dtree.query(q)
            region = dwell[int(j[dd.argmin()])]["region"]
            near = bool(_to_line(dtree.data[dtree.query_ball_point(p.mean(0), _length(p) / 2 + 60)], p)[0].min(initial=np.inf) < 40) \
                if dtree.query_ball_point(p.mean(0), _length(p) / 2 + 60) else False
        style, height = osm_style(tags, near, region, rng)
        look = None
        if dtree is not None:
            look = dwell[int(dtree.query(p.mean(0))[1])]["look"]
        seed = rng.integers(2 ** 31)
        for part in _pieces(q, inreach):
            moved_pts, keep, moved = _off_asphalt(around, part)
            stats["moved"] += moved
            stats["cut"] += bool((~keep).any())
            keep &= ~around.near_houses(moved_pts, 0.5)
            keep &= ~around.near_deck(moved_pts)
            for piece in _pieces(moved_pts, keep):
                for final in around.cut(piece):
                    out.append(line(final, style, "osm", look=look, height=height, seed=seed))
    return out


# ------------------------------------------------------------------------------------------------ fill
def fill_lines(around, taken):
    """Invented fences and walls in front of the houses set back from the road. taken: the lines already placed."""
    if not around.opt["fill"] or not around.houses:
        return []
    opt, H = around.opt, around.H
    far = float(opt["house_dist"])
    real = [h for h in around.houses if h["kind"] not in NOT_HOUSES and h["kind"] != "lighthouse"]
    front = H.frontage(around.roads, real, far, around.asphalt)
    any_front = H.first_hits(around.roads, [h["poly"] for h in around.houses], far)
    between = H.first_hits(around.roads, [_thin(l["pts"]) for l in taken], far, closed=False)
    gates = [(_local(g["at"]), max((abs(it.get("ds", 0.0)) + it.get("length", 4.0) for it in g["items"]), default=0.0) + 8.0)
             for g in getattr(M.C, "GATES", [])]
    across = H.first_hits(around.roads, around.streets, far, closed=False)
    out = []
    placed = defaultdict(list)                       # 3 m cells of the fill already there: no second line beside it
    for ri, r in enumerate(around.roads):
        deck = np.zeros(len(r.xy), bool)
        if len(around.decks):
            deck = cKDTree(around.decks).query(r.xy)[0] < 3.0
        for side in (1, -1):
            dist, who = front[ri][side]
            has = who >= 0
            if not has.any():
                continue
            kind = np.array([real[j]["kind"] if j >= 0 else "" for j in who])
            trigger = has & (dist >= HOUSE_MIN) & np.isin(kind, FILL_KINDS)
            if not trigger.any():
                continue
            block = (has & ((dist < HOUSE_MIN) | ~np.isin(kind, FILL_KINDS))) | deck
            block |= between[ri][side][0] < np.where(has, dist, far)      # already something between road and house
            # a street in between: the house is on that street, and an entrance here would lead nowhere
            street = across[ri][side][0]
            block |= (street > STREET_EDGE) & (street < np.where(has, dist, far))
            cover = np.zeros(len(r.xy), bool)
            fronts = {}
            for j in np.unique(who[trigger]):
                rows = np.flatnonzero(trigger & (who == j))
                fronts[j] = rows
                cover |= (r.s >= r.s[rows[0]] - FILL_SIDE) & (r.s <= r.s[rows[-1]] + FILL_SIDE)
            for gap in _runs(~cover):
                if len(gap) and gap[0] > 0 and gap[-1] < len(cover) - 1 and r.s[gap[-1]] - r.s[gap[0]] < FILL_JOIN:
                    cover[gap] = True
            cover &= ~block
            for run in _runs(cover):
                if r.s[run[-1]] - r.s[run[0]] < FILL_MIN:
                    continue
                here = sorted((j for j, rows in fronts.items() if cover[rows].any() and np.isin(rows, run).any()),
                              key=lambda j: fronts[j][0])
                if not here:
                    continue
                mid = r.xy[run[len(run) // 2]]
                if any(np.linalg.norm(mid - c) < reach for c, reach in gates):
                    continue
                rng = _rng("fill", r.ref, side, np.round(mid / 5).tolist())
                house = real[here[len(here) // 2]]
                weights = np.array(WEIGHTS.get(house["region"], WEIGHTS["generic"]), float)
                style = "chain_link" if house["kind"] == "industrial" else str(rng.choice(FILL_STYLES, p=weights / weights.sum()))
                off = float(opt["offset"]) + rng.uniform(-1.0, 1.0)
                # never closer than 2 m to a facade, and without steps
                room = np.minimum(off, any_front[ri][side][0][run] - 2.0)
                pad = np.r_[np.full(3, room[0]), room, np.full(3, room[-1])]
                low = np.array([pad[k:k + 7].min() for k in range(len(room))])
                q = r.xy[run] + side * (r.edge[side][run] + low)[:, None] * r.left[run]
                keep = (low >= ROAD_MIN) & (around.asphalt.clearance(q) >= np.minimum(low, 3.0) - 0.5)
                for n, (x, y) in enumerate(q):
                    i, j = int(x // 3), int(y // 3)
                    if keep[n] and any((x - a) ** 2 + (y - b) ** 2 <= 6.25 for di in (-1, 0, 1) for dj in (-1, 0, 1)
                                       for a, b in placed.get((i + di, j + dj), ())):
                        keep[n] = False
                keep &= ~around.near_houses(q, 0.5)
                drives = []
                for j in here:
                    k = fronts[j][len(fronts[j]) // 2]
                    if k in run:
                        drives.append(int(k - run[0]))
                for piece_rows in _runs(keep):
                    piece = q[piece_rows]
                    if len(piece) < 2 or _length(piece) < MIN_PIECE:
                        continue
                    arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(piece, axis=0), axis=1))]
                    extra = [(arc[k - piece_rows[0]] - DRIVE / 2, arc[k - piece_rows[0]] + DRIVE / 2,
                              piece[k - piece_rows[0]], "drive") for k in drives if piece_rows[0] <= k <= piece_rows[-1]]
                    for final in around.cut(piece, extra=extra):
                        if _length(final) >= FILL_PIECE:
                            out.append(line(final, style, "fill", look=house["look"], seed=rng.integers(2 ** 31)))
                for piece_rows in _runs(keep):
                    for x, y in (_resample(q[piece_rows], 1.0)[0] if len(piece_rows) > 1 else q[piece_rows]):
                        placed[int(x // 3), int(y // 3)].append((x, y))
    return out


# ------------------------------------------------------------------------------------------------ remove
def remove(around, lines_, entries):
    """BARRIERS_REMOVE on what was placed automatically. at=UTM: the piece that passes nearest, 3 m at most;
    frm, to, side_point: everything on that side of that stretch of road."""
    lines_ = list(lines_)
    for n, e in enumerate(entries):
        auto = [i for i, l in enumerate(lines_) if l["src"] != "manual"]
        if "at" in e:
            p = _local(e["at"])
            near = [(_to_line(p[None], lines_[i]["pts"])[0][0], i) for i in auto]
            d, i = min(near, default=(np.inf, -1))
            if d > 3.0:
                around.notes.append(f"BARRIERS_REMOVE[{n}]: nothing within 3 m of UTM ({e['at'][0]:.0f}, {e['at'][1]:.0f})")
                around.unmatched.add(n)
            else:
                del lines_[i]
            continue
        a, b, s = (_local(e[k]) for k in ("frm", "to", "side_point"))
        r = min(around.roads, key=lambda r: cKDTree(r.xy).query([a, b])[0].sum())
        tree = cKDTree(r.xy)
        i0, i1 = sorted(tree.query([a, b])[1])
        k = tree.query(s)[1]
        side = np.sign((s - r.xy[k]) @ r.left[k]) or 1.0
        hit = 0
        for i in auto[::-1]:
            p = lines_[i]["pts"]
            d, j = tree.query(p)
            gone = (j >= i0) & (j <= i1) & (((p - r.xy[j]) * r.left[j]).sum(1) * side > 0) & (d - r.hwv[j] <= around.opt["reach"])
            if gone.any():
                hit += 1
                lines_[i:i + 1] = [dict(lines_[i], pts=q) for q in _pieces(p, ~gone)]
        if not hit:
            around.notes.append(f"BARRIERS_REMOVE[{n}]: nothing automatic on that stretch of road")
            around.unmatched.add(n)
    return lines_


# ------------------------------------------------------------------------------------------------ plan
def plan() -> dict:
    """dict(lines=[dict(pts (local), style, height, src "manual" | "osm" | "fill", look, seed)], gaps=[(point, kind)],
    log=[text], around=Around)."""
    opt = options(M.C)
    around = Around(opt or dict(DEFAULTS, osm=False, fill=False))
    stats = Counter()
    lines_ = manual_lines(around.roads)
    lines_ += osm_lines(around, stats)
    lines_ += fill_lines(around, lines_)
    lines_ = remove(around, lines_, getattr(M.C, "BARRIERS_REMOVE", None) or [])
    km = lambda key: {k: sum(_length(l["pts"]) for l in lines_ if l[key] == k) / 1000 for k in {l[key] for l in lines_}}
    log = ["barriers: " + (", ".join(f"{dict(osm='OpenStreetMap', fill='fill', manual='by hand')[k]} {v:.2f} km"
                                      for k, v in sorted(km("src").items())) or "none"),
           "barriers by style: " + (", ".join(f"{k} {v:.2f} km" for k, v in sorted(km("style").items(), key=lambda q: -q[1])) or "none"),
           f"barriers: {stats['moved']} OSM lines moved off the asphalt, {stats['cut']} cut at a road"]
    return dict(lines=lines_, gaps=around.gaps, log=log + around.notes, around=around, km_src=km("src"), km_style=km("style"))


# ------------------------------------------------------------------------------------------------ in the build
CHUNK = 100.0               # m: longer stretches are split, or a mesh would be too large to be drawn
FILL_DZ = 1.5               # m of terrain above or below the road edge at the barrier: no invented one there
WALL_NEAR = 5.0             # m from a retaining wall of slopes.py: no second wall of OpenStreetMap
SIGN_CLEAR = 1.2            # m from a sign post
TREE_CLEAR = 0.7            # m: no tree closer than this to a barrier
MESH_STEP = dict(stone_low=0.8, hedge=0.8)        # m between cross sections (the others, 2 m)
FENCE_STYLES = ("wood_wire", "chain_link", "hedge")    # seen less far than the walls


def _simplify(p, tol=0.06):
    """The polyline p without the points that are less than tol off the line between those kept."""
    keep = np.zeros(len(p), bool)
    keep[[0, -1]] = True
    stack = [(0, len(p) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        d = _to_line(p[a + 1:b], p[[a, b]])[0]
        j = int(d.argmax())
        if d[j] > tol:
            keep[a + 1 + j] = True
            stack += [(a, a + 1 + j), (a + 1 + j, b)]
    return p[keep]


class Road3D:
    """What the build knows of the roads and the plan does not: heights, bridges and tunnels, walls, guardrails."""

    def __init__(self, strokes, space, sides):
        P, hw, z, side_z, deck, wall, rail, left = [], [], [], [], [], [], [], []
        for k, st in enumerate(strokes):
            r = np.flatnonzero(st.keep)
            if not len(r):
                continue
            n = len(st.xy)
            d = np.zeros(n, bool)
            for st_ in getattr(st, "structs", []):
                d[max(st_.i0 - 2, 0):st_.i1 + 3] = True
            P.append(st.xy[r]); hw.append(st.hwv[r]); left.append(st.left[r]); deck.append(d[r])
            side_z.append(np.column_stack([st.edge_z(r, 1), st.edge_z(r, -1)]))
            has = getattr(st, "wall", None)
            wall.append(np.column_stack([has[side][r] if has else np.full(len(r), np.nan) for side in (1, -1)]))
            g = sides[k]
            rail.append(np.column_stack([g[side][r] for side in (1, -1)]))
        self.p, self.hw, self.left = np.vstack(P), np.concatenate(hw), np.vstack(left)
        self.edge_z, self.deck = np.vstack(side_z), np.concatenate(deck)
        self.wall, self.rail = np.vstack(wall), np.vstack(rail)
        self.tree = cKDTree(self.p)
        self.space = space

    def beside(self, q):
        """For each point: (row of the nearest road, 0 left / 1 right of it, m from the edge of its asphalt)."""
        d, i = self.tree.query(q)
        side = np.where(((q - self.p[i]) * self.left[i]).sum(1) > 0, 0, 1)
        return i, side, d - self.hw[i]

    def on_asphalt(self, q):
        """True on the carriageway or the junction fills, or closer than 0.8 m to them."""
        sp = self.space
        out = np.zeros(len(q), bool)
        for n, nb in enumerate(sp.kd.query_ball_point(q, float(sp.hw.max()) + 0.8)):
            if nb:
                out[n] = bool((np.linalg.norm(sp.p[nb] - q[n], axis=1) < sp.hw[nb] + 0.8).any())
        for pth in sp.fillets:
            out |= pth.contains_points(q, radius=0.8) | pth.contains_points(q, radius=-0.8)
        return out


def trim(lines_, road, ground, drops=()):
    """The lines cut with what only the build knows. Returns (lines with their ground "zb", {reason: m removed})."""
    from road_props import GR_OFFSET
    out, gone = [], Counter()
    for l in lines_:
        step = MESH_STEP.get(l["style"], 2.0)
        q = _resample(l["pts"], 0.5)[0]
        if len(q) < 2:
            continue
        zb = ground(q[:, 0], q[:, 1])
        i, side, d = road.beside(q)
        auto, fill = l["src"] != "manual", l["src"] == "fill"
        why = [("outside the terrain", ~np.isfinite(zb)), ("asphalt or junction", road.on_asphalt(q))]
        for name, fn in drops:
            why.append((name, fn(q[:, 0], q[:, 1])))
        if auto:
            near = d < 12.0
            why.append(("bridge or tunnel", road.deck[i] & near))
            why.append(("behind a guardrail closer than 1 m", road.rail[i, side] & (d < GR_OFFSET + 1.0)))
            face = road.wall[i, side]
            why.append(("retaining wall already", np.isfinite(face) & (np.abs(d - face) < WALL_NEAR)
                        & (fill or l["style"] in ("stone_low", "plaster_wall", "concrete_wall"))))
        if fill:
            why.append(("too far above or below the road", np.abs(np.nan_to_num(zb, nan=1e9) - road.edge_z[i, side]) > FILL_DZ))
        keep = np.ones(len(q), bool)
        for name, bad in why:
            gone[name] += 0.5 * int((keep & bad).sum())
            keep &= ~bad
        for run in _runs(keep):
            least = FILL_PIECE if fill else MIN_PIECE
            if len(run) < 2 or _length(q[run]) < least:
                continue
            piece = _simplify(q[run])
            total = _length(piece)
            arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(piece, axis=0), axis=1))]
            cuts = np.linspace(0, total, int(np.ceil(total / CHUNK)) + 1)
            for a, b in zip(cuts, cuts[1:]):
                u = np.unique(np.r_[a, arc[(arc > a) & (arc < b)], b])
                part = np.column_stack([np.interp(u, arc, piece[:, 0]), np.interp(u, arc, piece[:, 1])])
                part = _resample(part, step)[0]
                out.append(dict(l, pts=part, zb=ground(part[:, 0], part[:, 1])))
    return [l for l in out if np.isfinite(l["zb"]).all()], {k: v for k, v in gone.items() if v}


def meshes(lines_):
    """[(material, lod_out, P, uv, tris, collision)] of the lines of trim(). The old FENCES are not here: roadside.fence_meshes
    draws them as it always has."""
    import roadside
    out = []
    for n, l in enumerate(lines_):
        rng = _rng("mesh", l["seed"], np.round(l["pts"][0], 1).tolist())
        lod = 400.0 if l["style"] in FENCE_STYLES else 900.0
        for mat, P, U, T, coll in roadside.style_meshes(l["style"], l["pts"], l["zb"], l["height"], rng, l["look"]):
            out.append((mat, lod, P, U, T, coll))
    return out


def build(strokes, ground, space, sides, drops=()):
    """For build_track.py, before the trees: (lines as built, without the old FENCES, {reason: m removed}, the plan)."""
    if options(M.C) is None and not any(is_new(f) for f in getattr(M.C, "FENCES", [])):
        return [], {}, None
    got = plan()
    lines_, gone = trim([l for l in got["lines"] if not l.get("old")], Road3D(strokes, space, sides), ground, drops)
    return lines_, gone, got


def clear_posts(lines_, posts, gone):
    """After the signs, which do not move: the automatic pieces cut SIGN_CLEAR m from their posts."""
    if not len(posts):
        return lines_
    tree = cKDTree(posts)
    out = []
    for l in lines_:
        keep = np.ones(len(l["pts"]), bool)
        if l["src"] != "manual":
            keep = tree.query(l["pts"])[0] >= SIGN_CLEAR
        if keep.all():
            out.append(l)
            continue
        gone["sign"] = gone.get("sign", 0) + float(_length(l["pts"]))
        for run in _runs(keep):
            if len(run) > 1 and _length(l["pts"][run]) >= MIN_PIECE:
                gone["sign"] -= float(_length(l["pts"][run]))
                out.append(dict(l, pts=l["pts"][run], zb=l["zb"][run]))
    return out


def summary(lines_, gone, got):
    """The log lines of what was built."""
    if got is None:
        return []
    km = lambda key: Counter({k: sum(_length(l["pts"]) for l in lines_ if l[key] == k) / 1000 for k in {l[key] for l in lines_}})
    names = dict(osm="OpenStreetMap", fill="fill", manual="by hand")
    log = [x for x in got["log"] if not x.startswith(("barriers: fill", "barriers: by hand", "barriers: OpenStreetMap",
                                                      "barriers: none", "barriers by style"))]
    log.append("barriers: " + (", ".join(f"{names[k]} {v:.2f} km" for k, v in sorted(km("src").items())) or "none"))
    if lines_:
        log.append("barriers by style: " + ", ".join(f"{k} {v:.2f} km" for k, v in km("style").most_common()))
    if gone:
        log.append("barriers left out: " + ", ".join(f"{k} {v:.0f} m" for k, v in sorted(gone.items(), key=lambda g: -g[1])))
    return log


def tree_mask(lines_, x, y):
    """True where a tree stays: not closer than TREE_CLEAR to a barrier."""
    q = np.column_stack([np.ravel(x), np.ravel(y)])
    if not lines_ or not len(q):
        return np.zeros(len(q), bool).reshape(np.shape(x))
    P = np.vstack([_resample(l["pts"], 0.4)[0] for l in lines_])
    return (cKDTree(P).query(q, distance_upper_bound=TREE_CLEAR)[0] < TREE_CLEAR).reshape(np.shape(x))


# ------------------------------------------------------------------------------------------------ picture
COLOURS = dict(manual=(0, 90, 255), osm=(215, 20, 20), fill=(240, 140, 0))
LABELS = dict(title="Fences and walls", manual="by hand (FENCES)", osm="OpenStreetMap", fill="fill next to houses",
              gap="opening", support="power line support", house="house", other="shed or garage", road="road",
              km="km by source and style",
              styles=dict((s, s) for s in STYLES), shown="in this view")


def draw(got, path, crop=None, labels=LABELS, size=2400):
    """Plan view. crop: (x, y, side) in local coordinates."""
    around = got["around"]
    if crop:
        x0, y0, w, h = crop[0] - crop[2] / 2, crop[1] - crop[2] / 2, crop[2], crop[2]
    else:
        pts = np.vstack([r.xy for r in around.roads])
        x0, y0 = pts.min(0) - 60
        w, h = pts.max(0) + 60 - (x0, y0)
    k = size / max(w, h)
    if not crop:
        k = min(max(size / max(w, h), 1.0), 6000 / max(w, h))
    W, Ht = int(w * k), int(h * k)
    img = Image.new("RGB", (W, Ht), (244, 242, 236))
    dr = ImageDraw.Draw(img)
    px = lambda p: [(float((x - x0) * k), float(Ht - (y - y0) * k)) for x, y in np.asarray(p).reshape(-1, 2)]
    inview = lambda p: not ((p.max(0) < (x0, y0)).any() or (p.min(0) > (x0 + w, y0 + h)).any())
    for q, half in around.ways:
        if inview(q) and crop:
            dr.line(px(q), fill=(200, 190, 170), width=max(1, int(k)))
    for r in around.roads:
        if inview(r.xy):
            left, right = r.xy + r.left * r.edge[1][:, None], r.xy - r.left * r.edge[-1][:, None]
            for i in range(len(r.xy) - 1):
                dr.polygon(px([left[i], left[i + 1], right[i + 1], right[i]]), fill=(92, 92, 96))
    for h_ in around.houses:
        if inview(h_["poly"]):
            small = h_["kind"] in NOT_HOUSES
            dr.polygon(px(h_["poly"]), fill=(205, 205, 200) if small else (166, 150, 132), outline=(90, 80, 70))
    width = max(2, int(round(min(0.6 * k, 6))))
    for l in got["lines"]:
        if inview(l["pts"]):
            dr.line(px(l["pts"]), fill=COLOURS[l["src"]], width=width, joint="curve")
    r = max(2.0, min(1.2 * k, 9.0))
    if crop:
        for at, kind in got["gaps"]:
            (x, y), = px(at)
            colour = dict(drive=(0, 150, 70), way=(0, 150, 70), gate=(150, 0, 170), support=(0, 0, 0))[kind]
            dr.ellipse([x - r, y - r, x + r, y + r], outline=colour, width=2)
        for c, rad in around.supports:
            (x, y), = px(c)
            dr.rectangle([x - rad * k * 0.6, y - rad * k * 0.6, x + rad * k * 0.6, y + rad * k * 0.6], fill=(0, 0, 0))
    # legend
    f = ImageFont.truetype(M.FONT, max(15, W // 110))
    fs = f.size
    rows = [("", labels["title"])]
    rows += [(s, labels[s]) for s in ("manual", "osm", "fill")]
    rows += [("gap", labels["gap"]), ("house", labels["house"]), ("other", labels["other"]), ("road", labels["road"]), ("", ""),
             ("", labels["km"])]
    rows += [(s, f"{labels[s]}: {v:.2f} km") for s, v in sorted(got["km_src"].items())]
    rows += [("", f"{labels['styles'][s]}: {v:.2f} km") for s, v in sorted(got["km_style"].items(), key=lambda q: -q[1])]
    if crop:                                                    # scale bar
        rows.append(("scale", "50 m"))
    lw = max(dr.textlength(t, font=f) for _, t in rows) + fs * 3.2
    lw = max(lw, 50 * k + fs * 4 if crop else lw)
    dr.rectangle([8, 8, 8 + lw, 8 + fs * 1.4 * len(rows) + 10], fill=(255, 255, 255), outline=(60, 60, 60))
    for i, (key, text) in enumerate(rows):
        y = 14 + fs * 1.4 * i
        if key in COLOURS:
            dr.line([(16, y + fs / 2), (16 + fs * 1.8, y + fs / 2)], fill=COLOURS[key], width=5)
        elif key == "gap":
            dr.ellipse([16 + fs * 0.4, y, 16 + fs * 1.4, y + fs], outline=(0, 150, 70), width=2)
        elif key in ("house", "other", "road"):
            dr.rectangle([16, y, 16 + fs * 1.8, y + fs], fill=dict(house=(166, 150, 132), other=(205, 205, 200), road=(92, 92, 96))[key])
        if key == "scale":
            dr.line([(16, y + fs / 2), (16 + 50 * k, y + fs / 2)], fill=(0, 0, 0), width=4)
            dr.text((24 + 50 * k, y), text, font=f, fill=(0, 0, 0))
        else:
            dr.text((16 + fs * 2.4 if key else 16, y), text, font=f, fill=(20, 20, 20))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def as_json(got, printed=""):
    """For the app: the segments and the entries of the config in lat/lon, and what was said while placing them."""
    around = got["around"]
    tr = M.to_utm()

    def ll(p):
        p = np.asarray(p, float).reshape(-1, 2)
        lon, lat = tr.transform(p[:, 0] + M.WIN["x0"], p[:, 1] + M.WIN["y0"], direction="INVERSE")
        return [[round(float(a), 6), round(float(b), 6)] for a, b in zip(lat, lon)]

    fences = list(getattr(M.C, "FENCES", []))
    drawn = {l["i"] for l in got["lines"] if l["src"] == "manual"}
    removes = []
    for n, e in enumerate(getattr(M.C, "BARRIERS_REMOVE", None) or []):
        keys = ("at",) if "at" in e else ("frm", "to", "side_point")
        removes.append(dict(i=n, kind="at" if "at" in e else "stretch", matched=n not in around.unmatched,
                            ll=ll([_local(e[k]) for k in keys])))
    return dict(lines=[dict(pts=ll(_simplify(l["pts"], 0.3) if len(l["pts"]) > 2 else l["pts"]), style=l["style"], src=l["src"],
                            i=l.get("i"), m=round(_length(l["pts"]))) for l in got["lines"]],
                fences=[dict(i=n, road=f.get("road", ""), style=f.get("style", "wood_wire"), drawn=n in drawn,
                             ll=ll([_local(f["frm"]), _local(f["to"])])) for n, f in enumerate(fences)],
                removes=removes, auto=options(M.C) is not None,
                notes=[x for x in printed.splitlines() if x.strip()] + [x for x in around.notes])


def main():
    if "--json" in sys.argv:
        import contextlib, io
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            got = plan()
        print(json.dumps(as_json(got, said.getvalue())))
        return
    crop = None
    name = "barriers.png"
    if "--crop" in sys.argv:
        i = sys.argv.index("--crop")
        x, y, side = (float(v) for v in sys.argv[i + 1:i + 4])
        crop = (x - M.WIN["x0"], y - M.WIN["y0"], side)
        name = f"barriers_{x:.0f}_{y:.0f}.png"
    got = plan()
    print("\n".join(got["log"]))
    print(draw(got, M.OUT / name, crop))


if __name__ == "__main__":
    main()
