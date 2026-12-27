"""The scene of a test map drawn in an .osm file (SCENE = "<file>.osm" in its config): its relief and what its photo shows.
synth_map.py uses it; the roads, buildings… reach data/osm/ through the real queries (providers/osm_file.py).

The relief is said with tags that do not exist in OpenStreetMap (`synth` and `synth:*`), on a gently sloping plain. All
lengths in m. docs/testbed.md explains how to draw it; what each thing needs:

  node synth=base       the plain: ele at that point; synth:slope_e, synth:slope_n (m/m), synth:rough (m of undulation)
  node synth=hill       synth:height, synth:radius (sigma of the bell)
  way  synth=ridge      synth:height in its nodes (or in the way). synth:left:width / synth:right:width = m from the crest to the
                        foot of that side; synth:<side>:rest = part of the height that never goes away (0);
                        synth:<side>:straight = 1 a straight slope, 0 rounded (0)
  node synth=crag       synth:height, synth:radius, synth:step: knobs and ledges on the hillside
  way  synth=cliff      synth:height (negative: it goes down) of the ground on its synth:side (left / right); synth:slope of its
                        face, synth:width of the raised ground, synth:fade and synth:taper (m) of its back and its ends,
                        synth:rough
  way  synth=valley, or a waterway, with synth:floor (half-width of the bottom): cut through what is above it. In the
                        nodes, ele = the water; synth:floor and synth:bank_slope can change along it. synth:bank = bottom
                        above the water; synth:width = the water itself, flat
  roads                 ele in a node: the road goes through that height, on a platform cut and filled in the ground (the
                        nodes without ele, in line between the others; the ends without ele, on the ground).
                        synth:platform=yes: a platform with no ele at all. The pieces of a road (same ref) count as one;
                        nothing is cut or filled on bridges and in tunnels
  area natural=water    with ele: a flat sheet at that height, dug or raised inside its outline

synth:ground=meadow on a hill or a ridge paints meadows on it instead of fields, and bare rock where it is steep or high.
"""
from __future__ import annotations

import numpy as np
from matplotlib.path import Path as MPath
from scipy.ndimage import gaussian_filter
from scipy.spatial import cKDTree

import mapcfg as M
from providers import osm_file

BUMPS = 0.23                # deviation of the noise of the cliffs before it is scaled

# colours of the photo by tag (synth:paint is for what is only in the photo, not in the data)
WATER, PARKING = (58, 84, 92), (132, 126, 114)
AREAS = {("synth:paint", "rock"): "rock", ("synth:paint", "asphalt"): (78, 78, 76), ("synth:paint", "soil"): (164, 140, 106),
         ("natural", "bare_rock"): "rock", ("natural", "scree"): "rock",
         ("natural", "grassland"): (112, 122, 72), ("landuse", "meadow"): (112, 122, 72), ("natural", "scrub"): (98, 102, 62),
         ("landuse", "farmland"): (168, 142, 108), ("natural", "water"): WATER,
         ("amenity", "parking"): PARKING, ("amenity", "fuel"): (78, 78, 76)}
LINES = {"stream": ((62, 80, 78), 3.0), "canal": (WATER, 5.0), "dam": ((176, 172, 164), 7.0)}
LAST = (WATER, PARKING)     # painted over the other areas, in this order


def dense(p, step=2.0):
    """The polyline with a point every `step` m at most, its vertices kept."""
    p = np.asarray(p, float)
    out = []
    for a, b in zip(p[:-1], p[1:]):
        n = max(2, int(np.ceil(np.linalg.norm(b - a) / step)) + 1)
        out.append((a + np.linspace(0, 1, n)[:, None] * (b - a))[:-1])
    return np.vstack(out + [p[-1:]])


def lengths(p):
    return np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]


def near(X, Y, pts):
    """Distance from each point to a dense polyline, and the index of the nearest point of it."""
    d, i = cKDTree(pts).query(np.column_stack([X.ravel(), Y.ravel()]), workers=-1)
    return d.reshape(X.shape), i.reshape(X.shape)


def on_left(X, Y, p, i):
    """True on the left of the dense polyline p, whose nearest point is p[i]."""
    t = np.gradient(p, axis=0)[i]
    return t[..., 0] * (Y - p[i, 1]) - t[..., 1] * (X - p[i, 0]) > 0


def closed(p):
    return len(p) > 3 and np.hypot(*(p[0] - p[-1])) < 0.01


class Scene:
    """The .osm in local coordinates (m from the SW corner of the window)."""
    def __init__(self, path):
        if not path.exists():
            raise SystemExit(f"{path} does not exist (SCENE of the config)")
        self.f = osm_file.File(path)
        self.name = path.name
        ids = list(self.f.nodes)
        if not ids:
            raise SystemExit(f"{path}: nothing drawn")
        lon, lat = np.array([self.f.nodes[i][:2] for i in ids]).T
        x, y = M.to_utm().transform(lon, lat)
        self.xy = {i: (a - M.WIN["x0"], b - M.WIN["y0"]) for i, a, b in zip(ids, x, y)}

    # ---------------------------------------------------------------- reading the file
    def points(self, way):
        return np.array([self.xy[n] for n in self.f.ways[way][0]], float)

    def ways(self, test):
        """[(id, tags, local points)] of the ways of two nodes or more whose tags pass the test, oldest first."""
        return [(i, t, self.points(i)) for i, (nds, t) in sorted(self.f.ways.items()) if len(nds) > 1 and test(t)]

    def spots(self, kind):
        return [(i, t, self.xy[i]) for i, (_, _, t) in sorted(self.f.nodes.items()) if t.get("synth") == kind]

    def number(self, what, tags, key, default=None):
        if key not in tags:
            if default is None:
                raise SystemExit(f"{self.name}: {what} needs the tag {key}")
            return default
        try:
            return float(tags[key])
        except ValueError:
            raise SystemExit(f"{self.name}: {what}: {key} = {tags[key]!r} is not a number") from None

    def along(self, way, key, s, default=None):
        """A tag at the distances s along a way: from the nodes that have it (in line between them), or else from the way."""
        nds, tags = self.f.ways[way]
        at = lengths(self.points(way))
        have = [(at[k], self.number(f"node {n}", self.f.nodes[n][2], key)) for k, n in enumerate(nds)
                if key in self.f.nodes[n][2]]
        if have:
            return np.interp(s, *np.array(have).T)
        return np.full(len(s), self.number(f"way {way}", tags, key, default))

    def _has(self, way, key):
        nds, tags = self.f.ways[way]
        return key in tags or any(key in self.f.nodes[n][2] for n in nds)

    # ---------------------------------------------------------------- relief
    def relief(self, X, Y, noise):
        """(height of each point, m of it that come from hills and ridges with synth:ground=meadow, height of the plain).
        noise = the undulation of the plain, with a deviation of about 1."""
        num = self.number
        base = self.spots("base")
        if len(base) != 1:
            raise SystemExit(f"{self.name}: one node with synth=base is needed (there are {len(base)})")
        _, t, (bx, by) = base[0]
        ele = num("synth=base", t, "ele")
        z = ele + num("synth=base", t, "synth:rough", 0.0) * noise
        z = z + num("synth=base", t, "synth:slope_e", 0.0) * (X - bx) + num("synth=base", t, "synth:slope_n", 0.0) * (Y - by)
        bells = []
        for i, t, (x, y) in self.spots("hill"):
            sg = num(f"hill {i}", t, "synth:radius")
            bells.append((t, num(f"hill {i}", t, "synth:height") * np.exp(-((X - x) ** 2 + (Y - y) ** 2) / (2 * sg ** 2))))
        for i, t, p in self.ways(lambda t: t.get("synth") == "ridge"):
            bells.append((t, self._ridge(X, Y, i, t, p)))
        high = sum((h for _, h in bells), np.zeros(X.shape))
        meadow = sum((h for t, h in bells if t.get("synth:ground") == "meadow"), np.zeros(X.shape))
        z = z + high
        for i, t, p in self.ways(lambda t: t.get("synth") == "cliff"):
            z = z + self._cliff(X, Y, i, t, p)
        for k, (i, t, at) in enumerate(self.spots("crag")):
            z = z + self._crag(X, Y, i, t, at, high, 41 + k)
        flows = [self._flow(X, Y, i, t, p) for i, t, p in self.ways(lambda t: t.get("synth") == "valley" or "waterway" in t)
                 if self._has(i, "synth:floor")]
        for ground, _ in flows:
            z = np.minimum(z, ground)
        z = self._platforms(X, Y, z)
        for i, t, p in self.ways(lambda t: t.get("natural") == "water" and "ele" in t):
            z = np.where(self.depth(X, Y, p) >= 0, num(f"water {i}", t, "ele"), z)
        for _, water in flows:                                    # the surface of the water, as in the DEM of a real river
            z = np.minimum(z, water)
        return z, meadow, ele

    def _ridge(self, X, Y, i, t, p):
        q = dense(p, 0.5)
        d, j = near(X, Y, q)
        left = on_left(X, Y, q, j)
        f = np.zeros(X.shape)
        for side, here in (("left", left), ("right", ~left)):
            get = lambda k, v=None: self.number(f"ridge {i}", t, f"synth:{side}:{k}", v)
            u = np.clip(1 - d / get("width"), 0, 1)
            rest, straight = get("rest", 0.0), get("straight", 0.0)
            f = np.where(here, rest + (1 - rest) * (straight * u + (1 - straight) * u * u * (3 - 2 * u)), f)
        return self.along(i, "synth:height", lengths(q))[j] * f

    def _cliff(self, X, Y, i, t, p):
        num = lambda k, v=None: self.number(f"cliff {i}", t, k, v)
        side = t.get("synth:side")
        if side not in ("left", "right"):
            raise SystemExit(f"{self.name}: cliff {i} needs synth:side = left or right")
        q = dense(p)
        s = lengths(q)
        d, j = near(X, Y, q)
        d = np.where(on_left(X, Y, q, j) == (side == "left"), d, 0.0)
        h, width = num("synth:height"), num("synth:width", 100.0)
        ends = np.clip(np.minimum(s[j], s[-1] - s[j]) / num("synth:taper", 25.0), 0, 1)
        face = np.clip(d * num("synth:slope", 1.7) / abs(h), 0, 1) * np.clip((width - d) / num("synth:fade", 50.0), 0, 1)
        bumps = num("synth:rough", 0.0) * gaussian_filter(np.random.default_rng(6).standard_normal(X.shape), 1.2) / BUMPS
        return ends * face * (h + bumps * (d > 10))

    def _crag(self, X, Y, i, t, at, high, seed):
        """Knobs of a few m and ledges (terraces synth:step m apart, mostly kept) on a patch of a hillside: rough ground for
        the junctions and the verges on it."""
        num = lambda k, v=None: self.number(f"crag {i}", t, k, v)
        w = np.clip(1.4 - np.hypot(X - at[0], Y - at[1]) / num("synth:radius"), 0, 1)
        if not w.any():
            return np.zeros(X.shape)
        n = gaussian_filter(np.random.default_rng(seed).standard_normal(X.shape), 3.0)
        knobs, step = num("synth:height") * n / max(n[w > 0].std(), 1e-6), num("synth:step", 5.0)
        base = high + knobs
        ledges = np.floor(base / step) * step + step * np.clip((base / step) % 1 * 3 - 2, 0, 1)
        return w * (knobs + 0.8 * (ledges - base))

    def _flow(self, X, Y, i, t, p):
        """(highest ground, highest surface of the water) that a valley allows at each point; inf where it says nothing."""
        q = dense(p)
        s = lengths(q)
        d, j = near(X, Y, q)
        zw = self.along(i, "ele", s)[j]
        floor, slope = self.along(i, "synth:floor", s)[j], self.along(i, "synth:bank_slope", s, 0.35)[j]
        ground = zw + self.number(f"way {i}", t, "synth:bank", 1.0) + np.maximum(d - floor, 0) * slope
        wet = d < self.number(f"way {i}", t, "synth:width", 0.0) / 2
        for end, on in ((0, 1), (len(q) - 1, -2)):                # not round the ends (there may be a dam)
            out = q[end] - q[on]
            wet &= ~((j == end) & ((X - q[end, 0]) * out[0] + (Y - q[end, 1]) * out[1] > 0))
        return ground, np.where(wet, zw, np.inf)

    def _chains(self):
        """The roads with a platform: [[(way, reversed)]], their pieces (same ref or name) joined end to end."""
        left = {i: (t.get("ref") or t.get("name"), t["highway"])
                for i, t, _ in self.ways(lambda t: "highway" in t and t.get("junction") != "roundabout")}
        ends = lambda w: (self.f.ways[w][0][0], self.f.ways[w][0][-1])
        out = []
        while left:
            i = next(iter(left))
            key = left.pop(i)
            chain = [(i, False)]
            for forward in (True, False) if key[0] else ():
                while True:
                    w, rev = chain[-1 if forward else 0]
                    n = ends(w)[1 if forward != rev else 0]
                    nxt = [j for j, k in left.items() if k == key and n in ends(j)]
                    if len(nxt) != 1:                             # the end of the road, or a fork
                        break
                    del left[nxt[0]]
                    chain.insert(len(chain) if forward else 0, (nxt[0], (ends(nxt[0])[0] != n) == forward))
            if any(self._has(w, "ele") or self.f.ways[w][1].get("synth:platform") == "yes" for w, _ in chain):
                out.append(chain)
        return out

    def _platforms(self, X, Y, z):
        """Cut and fill at 1:1.5 from the edge of each road with heights, down (or up) to the natural ground."""
        for chain in self._chains():
            nds, skip = [], []                                    # skip, per segment: on a bridge or in a tunnel
            for w, rev in chain:
                n, t = self.f.ways[w]
                n = n[::-1] if rev else n
                nds += n if not nds else n[1:]
                skip += [t.get("bridge", "no") != "no" or t.get("tunnel", "no") != "no"] * (len(n) - 1)
            xy = np.array([self.xy[n] for n in nds], float)
            sv = lengths(xy)
            zv = np.array([self.number(f"node {n}", self.f.nodes[n][2], "ele", np.nan) for n in nds])
            for k in (0, -1):
                if np.isnan(zv[k]):
                    zv[k] = z.ravel()[np.argmin(np.hypot(X - xy[k, 0], Y - xy[k, 1]))]
            ok = ~np.isnan(zv)
            p = dense(xy)
            s = lengths(p)
            zp = np.interp(s, sv[ok], zv[ok])
            free = np.ones(len(p), bool)
            for k in np.flatnonzero(skip):
                free &= ~((s >= sv[k] - 1e-6) & (s <= sv[k + 1] + 1e-6))
            if not free.any():
                continue
            d, i = near(X, Y, p[free])
            hw = 3.5 if self.f.ways[chain[0][0]][1]["highway"] in ("tertiary", "unclassified") else 4.0
            dd, zz = np.maximum(d - hw - 2.0, 0) / 0.67, zp[free][i]
            z = np.clip(z, zz - dd, zz + dd)
        return z

    # ---------------------------------------------------------------- photo
    @staticmethod
    def depth(X, Y, ring):
        """m from each point to the outline: positive inside, negative outside."""
        d, _ = near(X, Y, dense(ring))
        return np.where(MPath(ring).contains_points(np.column_stack([X.ravel(), Y.ravel()])).reshape(X.shape), d, -d)

    def cover(self, X, Y, min_r=0.0):
        """Density (0..1) of the crowns of the drawn woods: 1 in the middle, 0.25 at the outline, 0 a little outside.
        min_r: leave out the woods narrower than that radius."""
        cov = np.zeros(X.shape)
        for _, _, ring in self.ways(lambda t: t.get("landuse") == "forest" or t.get("natural") == "wood"):
            if not closed(ring):
                continue
            lo, hi = ring.min(0), ring.max(0)
            g = np.linspace(0, 1, 61)[:, None] * (hi - lo) + lo
            r = max(float(self.depth(*np.meshgrid(*g.T), ring).max()), 1.0)     # radius of the widest place
            if r <= min_r:
                continue
            box = (X > lo[0] - r) & (X < hi[0] + r) & (Y > lo[1] - r) & (Y < hi[1] + r)
            cov[box] = np.maximum(cov[box], np.clip(0.25 + self.depth(X[box], Y[box], ring) / r, 0, 1))
        return cov

    def fields(self):
        """[(tags, ring, spacing, degrees)] of the parcels with synth:spacing ("7;7": between rows; in the row)."""
        return [(t, p, tuple(float(v) for v in t["synth:spacing"].split(";")), self.number(f"way {i}", t, "synth:angle", 0.0))
                for i, t, p in self.ways(lambda t: "synth:spacing" in t)]

    def paint(self):
        """What the photo shows under the roads, in order: [(points, colour or "rock", m of a line or None for an area)]."""
        areas = []
        for _, t, p in self.ways(lambda t: "synth:spacing" not in t):
            c = next((c for (k, v), c in AREAS.items() if t.get(k) == v), None)
            if c is not None and closed(p):
                areas.append((p, c, None))
        areas.sort(key=lambda a: LAST.index(a[1]) + 1 if a[1] in LAST else 0)
        return areas + [(p, *LINES[t["waterway"]]) for _, t, p in self.ways(lambda t: t.get("waterway") in LINES)]

    def buildings(self):
        """[(local ring without its last point, tags)]"""
        return [(p[:-1], t) for _, t, p in self.ways(lambda t: t.get("building", "no") != "no")]

    def roads(self):
        """[(tags, local points)]. A node with synth:width changes the width of the asphalt in the photo from there on: the way
        comes in two pieces."""
        out = []
        for i, t, p in self.ways(lambda t: "highway" in t):
            nds, k0 = self.f.ways[i][0], 0
            for k, n in enumerate(nds[:-1]):
                w = self.f.nodes[n][2].get("synth:width")
                if w is not None:
                    if k:
                        out.append((t, p[k0:k + 1]))
                    t, k0 = t | {"synth:width": w}, k
            out.append((t, p[k0:]))
        return out
