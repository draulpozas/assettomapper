"""Road structures: bridges (culvert, slab or girder, viaduct) and tunnels.

Detection: bridge=* / tunnel=* tags of the OSM ways that coincide in plan with a stroke (by geometry:
network.json need not be regenerated), plus STRUCTURES in the map's config (UTM coordinates, never ids):

    STRUCTURES = [
        dict(at=(x, y), kind="none"),                     # remove the nearest structure
        dict(at=(x, y), kind="viaduct", style="stone"),   # force type and/or style
        dict(start=(x, y), end=(x, y), kind="tunnel"),    # add one OSM does not have (on the nearest road)
    ]
    BRIDGE_STYLE = "concrete"                             # or "stone" (default for all bridges)

Types (automatic from the span and the clearance under the grade line, measured on the DEM; a bridge that crosses
OSM water (a wide river or lake outline, a river or canal line) is never a culvert, whatever the DEM says: many DEMs have
no channel under a bridge. Force `kind="culvert"` in STRUCTURES to undo it):
  culvert  culvert or drainage work: embankment as before and parapets on both sides (its mouths, if a stream passes: culverts.py).
  bridge   slab or girders: deck, parapets with collision, abutments and piers every <= 25 m; natural terrain below.
  viaduct  tall piers every <= 50 m and box-girder deck.
  tunnel   tube with vault, walkways, lights (CSP); portal with a headwall and a hole in the terrain.
  open     short tunnel with no hill above (underpass of another road that is not in the map): left open to the sky.
  gallery  avalanche gallery or covered road (tunnel=avalanche_protector, covered=yes): normal terrain and grade
           line, wall on the hill side, flat roof and pillars with parapet on the valley side.
  (galleries, covered viaducts and tunnels with a junction inside: covered.py)
  cbridge  covered viaduct (bridge=* with covered=yes, bridge=covered): deck on piers on both sides,
           parapets, high side panels and roof. Also the ends of a tunnel with no hill above that
           cross a valley (the tunnel is trimmed: OSM often tags as tunnel the gallery that follows the portal).

Rules used by build_track: free (straight) grade line between the ends of each structure; `st.free` per row
(1 = deck: the terrain does not adapt and stays below it; 2 = tunnel: the terrain is not touched and covers the tube);
`st.no_verge` (no green verge), `st.no_rail` (no guardrail or posts: there is a parapet).
"""
from __future__ import annotations

import json
import math
import sys

import numpy as np
from scipy.spatial import cKDTree

import mapcfg as M
from meshutil import strip_tris

X0, Y0 = float(M.WIN["x0"]), float(M.WIN["y0"])
CFG = list(getattr(M.C, "STRUCTURES", []) or [])
_OLD_STYLE = {"piedra": "stone", "hormigon": "concrete"}   # names before the English translation (migrate_config.py renames them)


def _style_name(v, where):
    """Bridge style with the old Spanish names mapped to the new ones (with a note)."""
    if v in _OLD_STYLE:
        print(f"note: {where} style \"{v}\" is now \"{_OLD_STYLE[v]}\" (the old name will be removed in the next version)",
              file=sys.stderr)
        return _OLD_STYLE[v]
    return v


STYLE = _style_name(getattr(M.C, "BRIDGE_STYLE", "concrete"), "BRIDGE_STYLE")

VEHICLE = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "service",
           "track", "living_street", "road", "motorway_link", "trunk_link", "primary_link", "secondary_link",
           "tertiary_link"}

CULVERT_GAP = 2.5        # m of clearance under the grade line below which a bridge is a culvert (embankment)
CULVERT_LEN = 6.0        # m: shorter than this and with clearance < 4 m, culvert
VIADUCT_LEN = 150.0      # m: longer than this (or clearance > VIADUCT_GAP), viaduct
VIADUCT_GAP = 20.0
SPAN_MAX = {"bridge": 25.0, "viaduct": 50.0}
CORNICE = {"bridge": 0.6, "viaduct": 1.0}     # m of walkway / parapet base between the carriageway edge and the parapet
KERB = 0.15
PARAPET_H = 0.85
PARAPET_T = 0.30
UNDER_CLEAR = 0.5        # minimum m between the bottom of the deck and the terrain

OPEN_TUNNEL_LEN = 30.0   # tunnel shorter than this and with no hill above: open to the sky
T_WALK = 0.9             # tunnel walkway
T_KERB = 0.20
T_WALL_H = 3.2           # vertical side wall over the walkway
T_CROWN = 7.0            # crown of the vault above the centreline
T_COVER = 0.6            # minimum m of terrain over the crown
PORTAL_IN = 0.3          # m behind the portal from which the terrain is over the tube; the cells with a corner before it are removed
T_SHALLOW = 4.0          # m of ground over the road (median) below which a tunnel without a hill above is made as a gallery
LAMP_EVERY = 20.0
G_ROOF = 5.5             # gallery: underside of the roof above the centreline
G_SLAB = 0.6
G_PILLAR_EVERY = 5.0
G_UNDER = 0.8            # gallery: depth of the slab under the carriageway (seen from below where the terrain does not reach)
CB_THICK = 1.2           # covered viaduct: depth of the deck
CB_PIER_EVERY = 12.0
CLEAR_UNDER = 5.0        # free headroom over a road passing under another
WATER_MIN_AREA = 400.0   # m²: smallest OSM water outline that counts as water under a bridge
WATER_MIN_LEN = 6.0      # m of the structure inside a water outline for it to be over water
WATER_DECK_MAX = 1.2     # m: deck depth of a bridge that the DEM says is a culvert but that crosses water
MATCH_COVER = 0.6        # an OSM structure counts if it coincides with the road over >= 60 % of its length (or < 15 m
                         # are missing): it is not enough for the pass road to run over the tunnel in plan


# ------------------------------------------------------------------------------------------- detection
class Struct:
    def __init__(self, st, i0, i1, kind, tags=None, force=None, style=None):
        self.st, self.i0, self.i1 = st, int(i0), int(i1)
        self.osm_kind = kind                      # "bridge" | "tunnel" (what OSM or the config says)
        self.tags = tags or {}
        self.force = force
        self.style = style or _style_from_tags(self.tags)
        self.kind = None                          # final type (classify)
        self.gap = self.cover = 0.0
        self.thick = 0.0
        self.spans = 1
        self.portals = {}
        self.water = False                        # crosses OSM water (over_water)
        self.span = None                          # (row, row) of the original portals: straight grade line
        self.inner = {}                           # end (0, 1) -> height of the tunnel it joins underground (inner_ends)

    @property
    def rows(self):
        return np.arange(self.i0, self.i1 + 1)

    @property
    def length(self):
        return float(self.st.s[self.i1] - self.st.s[self.i0])

    @property
    def name(self):
        return self.tags.get("name", "")

    def utm(self):
        p = self.st.xy[(self.i0 + self.i1) // 2]
        return p[0] + X0, p[1] + Y0


def _style_from_tags(t):
    mat = (t.get("bridge:material") or t.get("material") or "").lower()
    if mat in ("stone", "masonry", "brick") or t.get("bridge:structure") == "arch" or "historic" in t:
        return "stone"
    return STYLE


def _densify(g, step=1.0):
    seg = np.linalg.norm(np.diff(g, axis=0), axis=1)
    s = np.r_[0, np.cumsum(seg)]
    if s[-1] < 1e-6:
        return g[:1]
    u = np.linspace(0, s[-1], max(2, int(s[-1] / step) + 1))
    return np.column_stack([np.interp(u, s, g[:, 0]), np.interp(u, s, g[:, 1])])


def _osm_ways():
    if not M.OSM.exists():
        return []
    d = json.loads(M.OSM.read_text(encoding="utf-8"))
    T = M.to_utm()
    out = []
    for e in d["elements"]:
        t = e.get("tags", {})
        if e.get("type") != "way" or t.get("highway") not in VEHICLE or "geometry" not in e:
            continue
        b, tu, cov = t.get("bridge"), t.get("tunnel"), t.get("covered")
        if tu == "avalanche_protector":
            kind = "gallery"
        elif b not in (None, "no") and (cov == "yes" or b == "covered"):
            kind = "cbridge"                              # covered viaduct (elevated gallery on piers)
        elif b not in (None, "no"):
            kind = "bridge"
        elif cov == "yes" and tu in (None, "no", "culvert"):
            kind = "gallery"
        elif tu not in (None, "no", "culvert"):
            kind = "tunnel"
        else:
            continue
        g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [X0, Y0]
        if len(g) < 2:
            continue
        out.append((kind, _densify(g, 1.0), t))
    return out


_WATER = None


def _water_shapes():
    """(outlines [MPath], centrelines [points, one per metre]) of the OSM water that a road can bridge, in local metres:
    closed natural=water ways and relations (water_areas.json, if it is there) of WATER_MIN_AREA m² or more, and
    waterway=river / canal lines. Streams and ditches are left out: a culvert is right for them."""
    global _WATER
    if _WATER is not None:
        return _WATER
    from matplotlib.path import Path as MPath
    import osm_areas
    T = M.to_utm()
    local = lambda pts: np.column_stack(T.transform(*np.array(pts, float).T)) - [X0, Y0]
    area = lambda g: 0.5 * abs(np.dot(g[:-1, 0], g[1:, 1]) - np.dot(g[1:, 0], g[:-1, 1]))
    polys, lines = [], []
    if M.OSM.exists():
        for e in json.loads(M.OSM.read_text(encoding="utf-8"))["elements"]:
            t = e.get("tags", {})
            if e.get("type") != "way" or not e.get("geometry"):
                continue
            g = local([(q["lon"], q["lat"]) for q in e["geometry"] if q])
            if len(g) < 2:
                continue
            if t.get("natural") == "water" and len(g) > 3 and np.linalg.norm(g[0] - g[-1]) < 1 and area(g) >= WATER_MIN_AREA:
                polys.append(MPath(g))
            elif t.get("waterway") in ("river", "canal"):
                lines.append(_densify(g, 1.0))
    wa = M.DATA / "osm" / "water_areas.json"
    if wa.exists():
        for e in json.loads(wa.read_text(encoding="utf-8"))["elements"]:
            t = e.get("tags", {})
            if e.get("type") == "relation" and t.get("type") == "multipolygon" and t.get("natural") == "water":
                for r, _ in osm_areas.members(e)["outer"]:
                    g = local(r)
                    if area(g) >= WATER_MIN_AREA:
                        polys.append(MPath(g))
    _WATER = (polys, lines)
    return _WATER


def over_water(st, i0, i1):
    """True if the stroke rows i0..i1 cross OSM water that a bridge is built for: at least WATER_MIN_LEN m of them inside a
    water outline, or a river / canal centreline passing under them. The DEM cannot say it: it often has no channel under
    a bridge (it is filled up to the deck), and the bridge would be taken for a culvert."""
    polys, lines = _water_shapes()
    r = np.arange(i0, i1 + 1)
    P = st.xy[r]
    for pa in polys:
        v = pa.get_extents()
        if (P[:, 0].max() < v.x0 or P[:, 0].min() > v.x1 or P[:, 1].max() < v.y0 or P[:, 1].min() > v.y1):
            continue
        ins = pa.contains_points(P)
        if ins.any():
            ds = np.diff(st.s[r], prepend=st.s[r][0])
            if ds[ins].sum() >= WATER_MIN_LEN:
                return True
    if lines:
        lo, hi = P.min(0) - 5, P.max(0) + 5
        for g in lines:
            if (g.max(0) < lo).any() or (g.min(0) > hi).any():
                continue
            d = cKDTree(g).query(P)[0]
            if (d < float(st.hw) + 1.5).any():
                return True
    return False


def _runs(mask):
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    return [(r[0], r[-1]) for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)]


def detect(strokes):
    """Structures of each stroke (st.structs) from OSM and STRUCTURES. Before the grade lines."""
    ways = _osm_ways()
    found = {id(st): [] for st in strokes}
    for kind, g, tags in ways:
        tr = cKDTree(g)
        gt = np.gradient(g, axis=0)
        gt /= np.linalg.norm(gt, axis=1, keepdims=True) + 1e-12
        lo, hi = g.min(0) - 30, g.max(0) + 30
        for st in strokes:
            inb = np.all((st.xy >= lo) & (st.xy <= hi), axis=1)
            if not inb.any():
                continue
            d, j = tr.query(st.xy)
            r = max(3.5, 0.6 * st.hw)
            align = np.abs((gt[j] * st.t).sum(1)) > 0.85
            inner = ((j > 0) & (j < len(g) - 1)) | (d < 1.0)
            Lw = len(g) - 1.0                                  # densified to 1 m
            for a, b in _runs(inb & (d < r) & align & inner):
                run = st.s[b] - st.s[a]
                if b > a and (run >= MATCH_COVER * Lw or Lw - run < 15.0):
                    found[id(st)].append([a, b, kind, dict(tags)])
    for st in strokes:
        lst = sorted(found[id(st)], key=lambda f: f[0])
        merged = []
        for f in lst:
            if merged and merged[-1][2] == f[2] and f[0] <= merged[-1][1] + 3:
                m = merged[-1]
                if (f[1] - f[0]) > (m[1] - m[0]):           # tags of the longest piece
                    m[3] = {**f[3], **{k: v for k, v in m[3].items() if k == "name" and v}}
                m[1] = max(m[1], f[1])
            else:
                merged.append(f)
        st.structs = [Struct(st, a, b, k, t) for a, b, k, t in merged]
    _apply_config(strokes)
    for st in strokes:
        _init_flags(st)


def _nearest_stroke(strokes, p):
    best = None
    for st in strokes:
        d, i = st.tree.query(p)
        if best is None or d < best[0]:
            best = (d, st, int(i))
    return best


def _apply_config(strokes):
    for c in CFG:
        kind = c.get("kind", "bridge")
        if "start" in c:
            a = np.asarray(c["start"], float) - [X0, Y0]
            b = np.asarray(c["end"], float) - [X0, Y0]
            da, st, ia = _nearest_stroke(strokes, a)
            db, ib = st.tree.query(b)
            if max(da, db) > 30:
                print(f"  STRUCTURES: {c} does not fall on any road ({max(da, db):.0f} m away)")
                continue
            ok = "tunnel" if kind in ("tunnel", "open") else "bridge"
            st.structs.append(Struct(st, min(ia, ib), max(ia, ib), ok, {"name": c.get("name", "")},
                                     force=None if kind in ("bridge", "tunnel") else kind, style=_style_name(c.get("style"), "STRUCTURES")))
            st.structs.sort(key=lambda s_: s_.i0)
            continue
        p = np.asarray(c["at"], float) - [X0, Y0]
        best = None
        for st in strokes:
            for s_ in st.structs:
                d = float(np.min(np.linalg.norm(st.xy[s_.rows] - p, axis=1)))
                if best is None or d < best[0]:
                    best = (d, st, s_)
        if best is None or best[0] > 40:
            print(f"  STRUCTURES: no structure near {c['at']}")
            continue
        _, st, s_ = best
        if kind == "none":
            st.structs.remove(s_)
        else:
            if kind not in ("bridge", "tunnel"):
                s_.force = kind
            if c.get("style"):
                s_.style = _style_name(c["style"], "STRUCTURES")


def _init_flags(st):
    n = len(st.xy)
    st.free = np.zeros(n, np.int8)
    st.zb = np.full(n, np.nan)
    st.no_verge = np.zeros(n, bool)
    st.no_rail = np.zeros(n, bool)


def inner_ends(strokes, sample):
    """Tunnels that end inside another tunnel (a junction under the hill): that end is not a portal. s_.inner = {end: height of the
    other tunnel there}, on the straight line between its portals: with the height of the ground, which there is the top of the
    hill, the grade line went up to it, and the first metres of the tube were taken for a stretch without a hill above (a gallery)."""
    tun = [(st, s_) for st in strokes for s_ in st.structs if s_.osm_kind == "tunnel"]
    links = []
    for st, s_ in tun:
        n = len(st.xy)
        for end, i, at_end in ((0, 0, s_.i0 <= 3), (1, n - 1, s_.i1 >= n - 4)):
            if not at_end:
                continue
            best = None
            for o, q in tun:
                if o is st:
                    continue
                d, j = o.tree.query(st.xy[i])
                if d < 15 and q.i0 - 3 <= j <= q.i1 + 3 and (best is None or d < best[0]):
                    best = (float(d), q, int(j))
            if best is None:
                continue
            q, j = best[1], best[2]
            # at the portal itself two tunnels start side by side: there is no hill over the junction yet
            if min(abs(q.st.s[j] - q.st.s[q.i0]) if q.i0 > 3 else np.inf,
                   abs(q.st.s[q.i1] - q.st.s[j]) if q.i1 < len(q.st.xy) - 4 else np.inf) < 10.0:
                continue
            links.append((s_, end, q, j))
            if end == 0:
                s_.i0 = 0
            else:
                s_.i1 = n - 1
    if not links:
        return
    ground = lambda s_, i: float(sample(s_.st.xy[[i], 0], s_.st.xy[[i], 1])[0])
    portal = lambda s_: [ground(s_, i) for e, i in ((0, max(0, s_.i0 - 2)), (1, min(len(s_.st.xy) - 1, s_.i1 + 2)))
                         if not any(l_[0] is s_ and l_[1] == e for l_ in links)]
    for s_, end, q, _ in links:
        zs = portal(s_) + portal(q)
        s_.inner[end] = float(np.mean(zs)) if zs else ground(s_, s_.i0 if end == 0 else s_.i1)
    for _ in range(20):                                       # a tunnel may join another that also ends in a third one
        for s_, end, q, j in links:
            za = q.inner.get(0); zb = q.inner.get(1)
            a, b = max(0, q.i0 - 2), min(len(q.st.xy) - 1, q.i1 + 2)
            s_.inner[end] = float(np.interp(q.st.s[j], [q.st.s[a], q.st.s[b]],
                                            [ground(q, a) if za is None else za, ground(q, b) if zb is None else zb]))


def _portal_z(s_, ground, a, b):
    """Heights of the ends of the straight line of a tunnel: the ground at its portals (rows a, b) or the tunnel it joins."""
    return s_.inner.get(0, ground[a]), s_.inner.get(1, ground[b])


# ------------------------------------------------------------------------------------------- grade line
def profile_inputs(st, z_nat):
    """Reference terrain for the grade line with each structure filled in a straight line between its ends (2 rows
    beyond each one) and near-zero fitting weights inside: the deck or the tunnel go straight / with a smooth curve."""
    from scipy.ndimage import maximum_filter1d
    z = np.asarray(z_nat, float).copy()
    w = np.ones(len(z))
    n = len(z)
    trim_tunnels(st, z_nat)
    for s_ in getattr(st, "structs", []):
        if s_.osm_kind == "gallery":                      # galleries hug the hillside: normal grade line
            continue
        if s_.span is not None:                           # trimmed tunnel and its pieces: the straight line between the portals
            A, B = s_.span
            r = np.arange(max(0, s_.i0 - 2), min(n - 1, s_.i1 + 2) + 1)
            z[r] = np.interp(st.s[r], [st.s[A], st.s[B]], _portal_z(s_, z_nat, A, B))
            w[s_.i0:s_.i1 + 1] = 0.02
            continue
        if s_.osm_kind == "cbridge" and s_.length > 400:
            # long covered viaduct halfway up a hillside: follows the terrain from above (envelope), without sinking into
            # the hollows it crosses
            r = s_.rows
            z[r] = maximum_filter1d(z_nat, 25, mode="nearest")[r] + 1.0
            continue
        a, b = max(0, s_.i0 - 2), min(n - 1, s_.i1 + 2)
        za = z_nat[a] if s_.i0 - 2 >= 0 else z_nat[b]
        zb = z_nat[b] if s_.i1 + 2 <= n - 1 else z_nat[a]
        za, zb = s_.inner.get(0, za), s_.inner.get(1, zb)
        r = np.arange(a, b + 1)
        z[r] = np.interp(st.s[r], [st.s[a], st.s[b]], [za, zb])
        w[s_.i0:s_.i1 + 1] = 0.02
    return z, w


def trim_tunnels(st, ground):
    """Trims at the ends the tunnels with no hill above (straight grade line between their ends against the terrain):
    the trimmed part becomes a covered viaduct if it crosses a gap, or a gallery if not."""
    out = []
    n = len(st.xy)
    for s_ in st.structs:
        if s_.osm_kind != "tunnel" or s_.force:
            out.append(s_)
            continue
        # the tunnel's grade line is the straight line between its original portals (OSM); whatever is left with no hill above at
        # the ends is trimmed, and each piece is measured against that same line
        A, B = max(0, s_.i0 - 2), min(n - 1, s_.i1 + 2)
        line = np.interp(st.s, [st.s[A], st.s[B]], _portal_z(s_, ground, A, B))
        covered = (ground[s_.i0:s_.i1 + 1] - line[s_.i0:s_.i1 + 1]) > T_CROWN + 1.0
        if not covered.any():
            over = ground[s_.i0:s_.i1 + 1] - line[s_.i0:s_.i1 + 1]
            if s_.length >= OPEN_TUNNEL_LEN and np.median(over) < T_SHALLOW and not s_.inner:
                # halfway up a hillside or almost on the surface: an avalanche gallery that OSM has as a tunnel. As a tunnel, its vault
                # stood out of the ground, under a ridge of earth that is not there
                s_.osm_kind = "cbridge" if (over < -CULVERT_GAP).mean() > 0.25 and over.min() < -4.0 else "gallery"
                s_.span = (A, B)
            out.append(s_)                                # no hill anywhere: it stays (short / open to the sky)
            continue
        k = np.flatnonzero(covered)
        i0, i1 = s_.i0 + k[0], s_.i0 + k[-1]
        for a, b in ((s_.i0, i0 - 1), (i1 + 1, s_.i1)):
            if b - a < 3:
                continue
            gap = line[a:b + 1] - ground[a:b + 1]
            kind = "cbridge" if (gap > CULVERT_GAP).mean() > 0.25 and gap.max() > 4.0 else "gallery"
            piece = Struct(st, a, b, kind, dict(s_.tags), style=s_.style)
            piece.span = (A, B); piece.inner = s_.inner
            out.append(piece)
        s_.i0, s_.i1 = i0, i1
        s_.span = (A, B)
        out.append(s_)
    st.structs = sorted(out, key=lambda q: q.i0)


def classify(strokes, sample, log=print):
    """Final type of each structure (with the grade line already solved) and per-row marks for the terrain and the props."""
    opened = []
    for st in strokes:
        _init_flags(st)
        ground = sample(st.xy[:, 0], st.xy[:, 1])
        keep = []
        for s_ in st.structs:
            r = s_.rows
            L = s_.length
            if s_.osm_kind == "gallery":
                kind = s_.force or "gallery"
            elif s_.osm_kind == "cbridge":
                s_.gap = float(np.max(st.z[r] - ground[r]))
                kind = s_.force or "cbridge"
            elif s_.osm_kind == "bridge":
                s_.gap = float(np.max(st.z[r] - ground[r]))
                s_.water = over_water(st, s_.i0, s_.i1)
                if s_.force:
                    kind = s_.force
                elif s_.water and L >= 4 and s_.gap < CULVERT_GAP:
                    kind = "bridge"                        # over water the DEM has no channel: not an embankment
                elif L < 4 or s_.gap < CULVERT_GAP or (L < CULVERT_LEN and s_.gap < 4):
                    kind = "culvert"
                elif L > VIADUCT_LEN or s_.gap > VIADUCT_GAP or (s_.tags.get("bridge") == "viaduct" and L > 60):
                    kind = "viaduct"
                else:
                    kind = "bridge"
            else:
                s_.cover = float(np.max(ground[r] - st.z[r]))
                kind = s_.force or ("open" if L < OPEN_TUNNEL_LEN and s_.cover < T_CROWN + 1.0 else "tunnel")
            s_.kind = kind
            if kind == "open":
                opened.append(s_)
                continue
            keep.append(s_)
            n = len(st.xy)
            if kind in ("bridge", "viaduct"):
                s_.spans = max(1, int(math.ceil(L / SPAN_MAX[kind])))
                span = L / s_.spans
                th = float(np.clip(0.45 + span / 22, 0.6, 1.8)) if kind == "bridge" else float(np.clip(span / 18, 2.2, 3.5))
                s_.thick = float(min(th, max(0.5, s_.gap - 1.0)))
                if s_.water and s_.gap < CULVERT_GAP:      # the DEM clearance means nothing: the water is under it
                    s_.thick = float(min(th, WATER_DECK_MAX))
                st.free[r] = 1
                st.zb[r] = st.z[r] - s_.thick
                st.no_verge[r] = True
                st.no_rail[max(0, s_.i0 - 1):min(n, s_.i1 + 2)] = True
            elif kind == "tunnel":
                st.free[r] = 2
                st.zb[r] = st.z[r] + T_CROWN
                st.no_verge[r] = True
                st.no_rail[max(0, s_.i0 - 1):min(n, s_.i1 + 2)] = True
            elif kind == "culvert":
                st.no_rail[max(0, s_.i0 - 2):min(n, s_.i1 + 3)] = True
            elif kind == "gallery":
                st.no_verge[r] = True
                st.no_rail[max(0, s_.i0 - 1):min(n, s_.i1 + 2)] = True
            elif kind == "cbridge":
                s_.thick = CB_THICK
                # free only where the terrain stays below the deck on the centreline and on both sides (halfway up a
                # hillside the hill side goes in a normal cutting)
                Wl = tunnel_width(st) + 2.0
                gl = sample(st.xy[r, 0] + Wl * st.left[r, 0], st.xy[r, 1] + Wl * st.left[r, 1])
                gr = sample(st.xy[r, 0] - Wl * st.left[r, 0], st.xy[r, 1] - Wl * st.left[r, 1])
                up = (st.z[r] - np.maximum.reduce([ground[r], gl, gr])) > CB_THICK + 1.0
                st.free[r[up]] = 1
                st.zb[r] = st.z[r] - CB_THICK
                st.no_verge[r] = True
                st.no_rail[max(0, s_.i0 - 1):min(n, s_.i1 + 2)] = True
                # contiguous pieces of the same type (OSM splits structures into ways; trims and mounds leave bits):
                # a single one, without intermediate ends or portals
        merged = []
        for s_ in sorted(keep, key=lambda q: q.i0):
            if merged and merged[-1].kind == s_.kind and s_.i0 <= merged[-1].i1 + 3:
                merged[-1].i1 = max(merged[-1].i1, s_.i1)
            else:
                merged.append(s_)
        for s_ in merged:                                 # gap rows between joined pieces: their marks
            r = s_.rows
            if s_.kind == "tunnel":
                st.free[r] = 2; st.zb[r] = st.z[r] + T_CROWN
            if s_.kind in ("tunnel", "gallery", "cbridge", "bridge", "viaduct"):
                st.no_verge[r] = True; st.no_rail[r] = True
        st.structs = merged
    cnt = {}
    for st in strokes:
        for s_ in st.structs:
            cnt[s_.kind] = cnt.get(s_.kind, 0) + 1
    log("structures: " + (", ".join(f"{k} {v}" for k, v in sorted(cnt.items())) or "none")
        + (f"; {len(opened)} short tunnels open to the sky" if opened else ""))
    for st in strokes:
        for s_ in st.structs:
            x, y = s_.utm()
            extra = (f"clearance {s_.gap:4.1f} m, {s_.spans} span(s), depth {s_.thick:.1f} m" + (" over water (DEM has no channel)" if s_.water and s_.gap < CULVERT_GAP else "")
                     if s_.kind in ("bridge", "viaduct")
                     else f"clearance up to {s_.gap:4.1f} m" if s_.kind == "cbridge"
                     else f"clearance {s_.gap:4.1f} m" if s_.kind == "culvert"
                     else "" if s_.kind == "gallery" else f"hill above up to {s_.cover:.0f} m")
            log(f"   {s_.kind:8} {st.ref:8} {s_.name[:26]:26} {s_.length:6.0f} m  {extra}  {s_.style}  UTM {x:.0f} {y:.0f}")
    return opened


def tunnel_width(st):
    return st.hw + T_WALK


def underground(s_, end):
    """True if that end of a tunnel is a junction inside another tunnel."""
    return end in s_.inner and (s_.i0 == 0 if end == 0 else s_.i1 == len(s_.st.xy) - 1)


# ------------------------------------------------------------------------------------------- terrain
def tube_margin(res):
    """m beside a tunnel where the terrain of a grid of res m is also raised over the crown: in a coarse grid, the slope from a corner
    over the tube to a low one beside it would cut the vault."""
    return 1.5 if res <= 2.5 else 1.5 * res


def tube_top(strokes):
    """f(x, y): lowest height that something hanging from the terrain can reach without showing inside a tunnel (-inf away from them)."""
    rows = [(st.xy[s_.rows], axis_z(st, s_.rows) + T_CROWN + 0.1, np.full(s_.i1 - s_.i0 + 1, tunnel_width(st) + 6.0))
            for st in strokes for s_ in st.structs if s_.kind == "tunnel"]
    if not rows:
        return None
    from scipy.spatial import cKDTree
    xy, z, w = (np.concatenate(c) for c in zip(*rows))
    tree = cKDTree(xy)

    def f(x, y):
        d, j = tree.query(np.column_stack([x, y]))
        return np.where(d < w[j], z[j], -np.inf)
    return f


def portal_holes(tiles, strokes, fronts=None):
    """Terrain cells removed at each tunnel portal (those crossing the portal plane and sticking out over the
    carriageway). Returns {(tx, ty): cell mask} and stores in each tunnel the height and width of the headwall.
    fronts: dict that takes, per tile, the ground that those cells had in front of the headwall ([(4, 3) corners of the cell]): it goes
    on level behind the wall, under the carriageway, so that there is no hole beside the road."""
    holes = {}
    for st in strokes:
        for s_ in st.structs:
            if s_.kind != "tunnel":
                continue
            Wt = tunnel_width(st)
            for end, ip, tin in ((0, s_.i0, st.t[s_.i0]), (1, s_.i1, -st.t[s_.i1])):
                if underground(s_, end):
                    continue                                  # it ends inside another tunnel: no portal
                P = st.xy[ip]
                lf = np.array([-tin[1], tin[0]])
                zr = float(axis_z(st, ip))
                ztop = zr + T_CROWN + 2.0
                wh = Wt + 2.0
                zlow = zr - 2.0
                near = [t for t in tiles if abs(t[0] + 125 - P[0]) <= 200 and abs(t[1] + 125 - P[1]) <= 200]
                for tx, ty, res, X, Y, H in near:
                    a = (X - P[0]) * tin[0] + (Y - P[1]) * tin[1]
                    lt = (X - P[0]) * lf[0] + (Y - P[1]) * lf[1]
                    # inside the portal the terrain covers the tube (also if the carriageway's safety net
                    # lowered some vertex shared with the cutting)
                    ins = (a >= PORTAL_IN) & (a < 3 * res + 5) & (np.abs(lt) <= Wt + tube_margin(res))
                    H[ins] = np.maximum(H[ins], zr + T_CROWN + T_COVER)
                    def cells(A):
                        return np.stack([A[:-1, :-1], A[:-1, 1:], A[1:, :-1], A[1:, 1:]])
                    Ac, Lc, Hc = cells(a), cells(lt), cells(H)
                    # cells crossing the portal, with one row of margin outwards (the points less than one
                    # row from the portal already take the natural terrain of the hill)
                    m = (Ac.min(0) < PORTAL_IN) & (Ac.max(0) > -(res + 1.0)) & (np.abs(Lc).min(0) <= Wt + max(res, tube_margin(res))) & (Hc.max(0) > zr + 0.2)
                    if not m.any():
                        continue
                    key = (int(round(tx)), int(round(ty)))
                    front = _front(near, P, tin, lf, Wt, zr, Wt + max(res, tube_margin(res))) if fronts is not None else None
                    if front is not None:
                        new = m & ~holes.get(key, np.zeros(m.shape, bool))
                        Zc = front(cells(X)[:, new], cells(Y)[:, new], Hc[:, new])
                        if Zc is not None:
                            xc, yc = cells(X)[:, new], cells(Y)[:, new]
                            fronts.setdefault(key, []).extend(np.stack([xc, yc, Zc], axis=2).transpose(1, 0, 2))
                            seen = np.abs(Lc[:, new]).min(0) < Wt + 2 * res
                            zlow = max(min(zlow, float(Zc[:, seen].min()) - 0.5), zr - 12.0) if seen.any() else zlow
                    holes[key] = holes.get(key, np.zeros(m.shape, bool)) | m
                    inner = (Ac > 0) & m[None]
                    if inner.any():
                        ztop = max(ztop, float(Hc[inner].max()) + 0.4)
                    wh = max(wh, float(np.abs(Lc[:, m]).max()) + 0.5)
                s_.portals[end] = dict(P=P, tin=tin, lf=lf, zr=zr, ztop=min(ztop, zr + T_CROWN + 30), wh=wh, zlow=zlow)
    return holes


def _front(tiles, P, tin, lf, Wt, zr, side):
    """Ground in front of a portal, for the cells that portal_holes removes: f(x, y, h) = height of the corners. Those more than 2 m in
    front of the wall keep theirs, and also those that a cell that stays can share: further than side from the axis, or low. The others
    (inside, or already with the height of the hill) take that of the nearest one in front."""
    from scipy.spatial import cKDTree
    out = []
    for _, _, _, X, Y, H in tiles:
        a = (X - P[0]) * tin[0] + (Y - P[1]) * tin[1]; lt = (X - P[0]) * lf[0] + (Y - P[1]) * lf[1]
        m = (a <= -2.2) & (a > -14.0) & (np.abs(lt) < Wt + 25.0)
        out.append(np.column_stack([lt[m], a[m] * 0.5, H[m]]))
    out = np.vstack(out) if out else np.zeros((0, 3))
    if not len(out):
        return None
    tree = cKDTree(out[:, :2])

    def f(x, y, h):
        a = (x - P[0]) * tin[0] + (y - P[1]) * tin[1]; lt = (x - P[0]) * lf[0] + (y - P[1]) * lf[1]
        z = out[tree.query(np.stack([lt, np.minimum(a, -2.2) * 0.5], axis=-1))[1], 2]
        z = np.where(np.abs(lt) < Wt + 0.3, np.minimum(z, zr - 0.35 - 0.15 * np.abs(a)), z)      # under the carriageway
        return np.where((a <= -2.2) | (np.abs(lt) > side) | (h <= zr + 0.2) & (np.abs(lt) >= Wt + 0.3), h, z) if x.size else None
    return f


# ------------------------------------------------------------------------------------------- meshes
def _orient(P, tris, nrm):
    """Flips the triangles whose normal does not face nrm (one per triangle)."""
    a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    fn = np.cross(b - a, c - a)
    tris = tris.copy()
    flip = (fn * nrm).sum(1) < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return tris


def axis_z(st, rows):
    """Height of the centreline of the finished road: next to a junction it follows the main road, up to 1 m away from st.z."""
    return st.lat_z(rows, 0.0)


def _sweep(st, rows, prof, side, tex=3.0):
    """Band swept along the rows with the profile prof = [(mode, o, dz, ref)]: o measured outwards from the centreline
    (mode "h": from the carriageway edge, "a": from the centreline), dz above the height of that side's edge (ref "e"),
    of the centreline (ref "a") or absolute (ref "z"); o and dz may be scalars or one value per row. Visible side to the
    right of the profile's path (seen with the left side of the road)."""
    rows = np.asarray(rows)
    m, k = len(rows), len(prof)
    ze = st.edge_z(rows, side)
    za = axis_z(st, rows)
    hw = st.hwv[rows]
    O = np.zeros((m, k)); Z = np.zeros((m, k))
    for c, (mode, o, dz, ref) in enumerate(prof):
        O[:, c] = (hw + o) if mode == "h" else o
        Z[:, c] = (ze if ref == "e" else za if ref == "a" else 0.0) + dz      # ref "z": absolute height
    P = np.zeros((m, k, 3))
    P[:, :, 0] = st.xy[rows, 0][:, None] + side * O * st.left[rows, 0][:, None]
    P[:, :, 1] = st.xy[rows, 1][:, None] + side * O * st.left[rows, 1][:, None]
    P[:, :, 2] = Z
    dl = np.hypot(np.diff(O[0]), np.diff(Z[0]))
    U = np.zeros((m, k, 2))
    U[:, :, 0] = np.r_[0, np.cumsum(dl)][None, :] / tex
    U[:, :, 1] = st.s[rows][:, None] / tex
    tris = strip_tris(m, k)
    # normal wanted per triangle: (dz·side, -do) in the (lateral, height) plane of the profile
    cell = np.r_[np.arange((m - 1) * (k - 1)), np.arange((m - 1) * (k - 1))]
    ri, ci = cell // (k - 1), cell % (k - 1)
    do = O[ri, ci + 1] - O[ri, ci]; dzz = Z[ri, ci + 1] - Z[ri, ci]
    lf = st.left[rows][ri]
    nrm = np.column_stack([side * dzz * lf[:, 0], side * dzz * lf[:, 1], -do])
    pos = P.reshape(-1, 3)
    return pos, U.reshape(-1, 2), _orient(pos, tris, nrm)


def _quads(quads, tex=2.0):
    """Flat faces [(4 corners (4, 3) in path order, normal (3,))] with their own vertices."""
    P, U, T = [], [], []
    for q, n in quads:
        q = np.asarray(q, float); n = np.asarray(n, float)
        base = len(P) * 4
        e1 = q[1] - q[0]; e1 /= np.linalg.norm(e1) + 1e-12
        e2 = np.cross(n, e1)
        P.append(q)
        U.append(np.column_stack([(q - q[0]) @ e1, (q - q[0]) @ e2]) / tex)
        t = np.array([[base, base + 1, base + 2], [base, base + 2, base + 3]])
        T.append(_orient(np.vstack(P), t, np.vstack([n, n])))
    return np.vstack(P), np.vstack(U), np.vstack(T)


def _box(c, ax, ay, hx, hy, z0, z1, tex=2.0, bottom=False):
    """Prism with a rectangular footprint (centre c, unit axes ax, ay, half-sides hx, hy) between z0 and z1."""
    c = np.asarray(c, float)
    corners = [c + sx * hx * ax + sy * hy * ay for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    qs = []
    for i in range(4):
        a, b = corners[i], corners[(i + 1) % 4]
        mid = (a + b) / 2 - c
        n = np.array([mid[0], mid[1], 0.0])
        qs.append(([[*a, z0], [*b, z0], [*b, z1], [*a, z1]], n))
    qs.append(([[*p, z1] for p in corners], [0, 0, 1.0]))
    if bottom:
        qs.append(([[*p, z0] for p in corners[::-1]], [0, 0, -1.0]))
    return _quads(qs, tex)


def _mat(s_, base):
    return ("stone" if s_.style == "stone" else "concrete") if base == "struct" else base


def bridge_parts(s_, ground):
    """Deck, parapets, abutments and piers of a bridge / viaduct. Parts: (material, role, pos, uv, tris) with
    role "wall" (visible and with collision), "road" (drivable) or "vis" (visual only). Local coordinates."""
    st = s_.st
    out = []
    c = CORNICE[s_.kind]
    th = s_.thick
    ph = PARAPET_H + (0.1 if s_.style == "stone" else 0.0)
    pt = PARAPET_T + (0.2 if s_.style == "stone" else 0.0)
    mat = _mat(s_, "struct")
    rows = s_.rows
    for side in (1, -1):
        vis = [("a", 0.0, -th, "a"), ("h", c + pt, -th, "e"), ("h", c + pt, KERB + ph, "e")]
        wall = [("h", c + pt, KERB + ph, "e"), ("h", c, KERB + ph, "e"), ("h", c, KERB, "e")]
        road = [("h", c, KERB, "e"), ("h", 0.0, KERB, "e"), ("h", 0.0, 0.0, "e")]
        out.append((mat, "vis", *_sweep(st, rows, vis, side)))
        out.append((mat, "wall", *_sweep(st, rows, wall, side)))
        out.append(("walk", "road", *_sweep(st, rows, road, side)))
        # parapet end caps
        for i, sgn in ((s_.i0, -1), (s_.i1, 1)):
            t = st.t[i] * sgn
            ze = float(st.edge_z(np.array([i]), side)[0])
            o0, o1 = st.hwv[i] + c, st.hwv[i] + c + pt
            p0 = st.xy[i] + side * o0 * st.left[i]; p1 = st.xy[i] + side * o1 * st.left[i]
            q = [[*p0, ze + KERB], [*p1, ze + KERB], [*p1, ze + KERB + ph], [*p0, ze + KERB + ph]]
            out.append((mat, "wall", *_quads([(q, [t[0], t[1], 0.0])])))
    # abutments: block under each end, from the bottom of the deck to the terrain
    half = st.hw + c + pt + 0.2
    for i, sgn in ((s_.i0, 1), (s_.i1, -1)):
        tin = st.t[i] * sgn
        lf = np.array([-tin[1], tin[0]])
        cen = st.xy[i] + tin * 0.5
        foot = [cen + a * tin + b * lf for a in (-1, 1) for b in (-half, 0, half)]
        zg = float(np.nanmin(ground(np.array([p[0] for p in foot]), np.array([p[1] for p in foot]))))
        ztop = float(st.z[i] - th - 0.01)
        if ztop - zg > 0.3:
            out.append((mat, "wall", *_box(cen, tin, lf, 1.0, half, zg - 1.0, ztop)))
    # piers
    if s_.spans > 1:
        s0, s1 = st.s[s_.i0], st.s[s_.i1]
        for k in range(1, s_.spans):
            sk = s0 + (s1 - s0) * k / s_.spans
            i = int(np.clip(np.searchsorted(st.s, sk), s_.i0, s_.i1))
            t = st.t[i]; lf = st.left[i]; cen = st.xy[i]
            if s_.kind == "viaduct":
                hx, hy = 1.25, max(1.5, 0.45 * st.hw)
            else:
                hx, hy = 0.5, max(1.2, 0.6 * st.hw)
            foot = [cen + a * hx * t + b * hy * lf for a in (-1, 1) for b in (-1, 1)]
            zg = float(np.nanmin(ground(np.array([p[0] for p in foot]), np.array([p[1] for p in foot]))))
            ztop = float(st.z[i] - th - 0.01)
            if ztop - zg < 0.5:
                continue
            out.append((mat, "wall", *_box(cen, t, lf, hx, hy, zg - 1.5, ztop - (0.8 if s_.kind == "bridge" else 0.0))))
            if s_.kind == "bridge":                  # crossbeam under the deck
                out.append((mat, "vis", *_box(cen, t, lf, 0.7, st.hw + c, ztop - 0.8, ztop, bottom=True)))
    return out


def culvert_parts(s_):
    """Parapets (low walls) on both sides of a culvert, from the verge to 0.55 m above the carriageway."""
    st = s_.st
    n = len(st.xy)
    rows = np.arange(max(0, s_.i0 - 1), min(n, s_.i1 + 2))
    o_in, o_out = 0.35, 0.65
    mat = "stone" if s_.style == "stone" else "whitewash"
    out = []
    prof = [("h", o_out, -0.45, "e"), ("h", o_out, 0.55, "e"), ("h", o_in, 0.55, "e"), ("h", o_in, -0.45, "e")]
    for side in (1, -1):
        out.append((mat, "wall", *_sweep(st, rows, prof, side, tex=1.5)))
        for i, sgn in ((rows[0], -1), (rows[-1], 1)):
            t = st.t[i] * sgn
            ze = float(st.edge_z(np.array([i]), side)[0])
            p0 = st.xy[i] + side * (st.hwv[i] + o_in) * st.left[i]
            p1 = st.xy[i] + side * (st.hwv[i] + o_out) * st.left[i]
            q = [[*p0, ze - 0.45], [*p1, ze - 0.45], [*p1, ze + 0.55], [*p0, ze + 0.55]]
            out.append((mat, "wall", *_quads([(q, [t[0], t[1], 0.0])], tex=1.5)))
    return out


def _vault(st, n=8):
    Wt = tunnel_width(st)
    pts = []
    for k in range(n + 1):
        th = (math.pi / 2) * k / n
        pts.append(("a", Wt * math.sin(th), T_WALL_H + T_KERB + (T_CROWN - T_WALL_H - T_KERB) * math.cos(th), "a"))
    return pts


def _no_hit(p):
    return False


def tunnel_parts(s_, hit=_no_hit):
    """Tube (vault and side walls with collision, drivable walkways), luminaires and portal headwalls. hit(point): inside another
    road of a junction (covered.py)."""
    st = s_.st
    out, lamps = [], []
    Wt = tunnel_width(st)
    rows = s_.rows
    for side in (1, -1):
        lining = _vault(st) + [("a", Wt, T_KERB, "e")]
        walk = [("a", Wt, T_KERB, "e"), ("h", 0.0, T_KERB, "e"), ("h", 0.0, 0.0, "e")]
        out.append(("tunnel", "wall", *_sweep(st, rows, lining, side)))
        out.append(("tunnel_walk", "road", *_sweep(st, rows, walk, side)))
    # luminaires on the crown
    s0, s1 = st.s[s_.i0] + 6, st.s[s_.i1] - 6
    for sk in np.arange(s0, s1 + 1e-6, LAMP_EVERY):
        i = int(np.clip(np.searchsorted(st.s, sk), s_.i0, s_.i1))
        z = float(axis_z(st, i) + T_CROWN - 0.12)
        if hit((*st.xy[i], z - 3.0)):
            continue                                          # in the junction, those of the main road
        lamps.append(_box(st.xy[i], st.t[i], st.left[i], 0.7, 0.18, z - 0.1, z, bottom=True, tex=1.0))
    # portals: headwall with the tube opening (also where a gallery follows: it covers the hole in the terrain and the
    # step in the hill; the gap between the vault and the flat roof is closed by collar_parts)
    for end, pr in s_.portals.items():
        P, tin, lf, zr = pr["P"], pr["tin"], pr["lf"], pr["zr"]
        hw = float(st.hwv[s_.i0 if end == 0 else s_.i1])
        wh, ztop, zlow = pr["wh"], pr["ztop"], pr.get("zlow", zr - 2.0)
        # opening (left -> right in lf): carriageway edge, walkway, side wall, vault
        vault = _vault(st, 12)
        inner = [(-hw, zlow), (-hw, zr + T_KERB), (-Wt, zr + T_KERB)]
        inner += [(-o, zr + dz) for _, o, dz, _ in vault[::-1]]
        inner += [(o, zr + dz) for _, o, dz, _ in vault[1:]]
        inner += [(Wt, zr + T_KERB), (hw, zr + T_KERB), (hw, zlow)]
        outer = [(-wh, zlow), (-wh, ztop), (wh, ztop), (wh, zlow)]
        def resample(pl, n=72):
            pl = np.asarray(pl, float)
            sl = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pl, axis=0), axis=1))]
            u = np.linspace(0, sl[-1], n)
            return np.column_stack([np.interp(u, sl, pl[:, 0]), np.interp(u, sl, pl[:, 1])])
        A, B = resample(inner), resample(outer)
        nq = len(A)
        pos = np.zeros((2 * nq, 3))
        for j, (l, z) in enumerate(A):
            pos[j] = [*(P + l * lf), z]
        for j, (l, z) in enumerate(B):
            pos[nq + j] = [*(P + l * lf), z]
        uv = np.column_stack([np.r_[A[:, 0], B[:, 0]], np.r_[A[:, 1], B[:, 1]]]) / 3.0
        tris = []
        for j in range(nq - 1):
            tris += [[j, j + 1, nq + j], [j + 1, nq + j + 1, nq + j]]
        tris = np.array(tris)
        out.append(("portal", "wall", pos, uv, _orient(pos, tris, np.tile([-tin[0], -tin[1], 0.0], (len(tris), 1)))))
        # top and sides of the wall (1 m thick inwards)
        a0, a1 = P - wh * lf, P + wh * lf
        qs = [([[*a0, ztop], [*a1, ztop], [*(a1 + tin), ztop], [*(a0 + tin), ztop]], [0, 0, 1.0]),
              ([[*a0, zlow], [*(a0 + tin), zlow], [*(a0 + tin), ztop], [*a0, ztop]], [-lf[0], -lf[1], 0.0]),
              ([[*a1, zlow], [*(a1 + tin), zlow], [*(a1 + tin), ztop], [*a1, ztop]], [lf[0], lf[1], 0.0])]
        out.append(("portal", "wall", *_quads(qs, tex=3.0)))
    return out, lamps


def _both(parts, mats=("gallery", "panel")):
    """Walls, roofs and panels visible from both sides (from inside and outside): copy with their own vertices and
    the triangles reversed."""
    out = []
    for p in parts:
        out.append(p)
        if (mats is None or p[0] in mats) and p[1] != "road":
            mat, role, P, U, T = p
            out.append((mat, "vis", P.copy(), U.copy(), np.asarray(T)[:, [0, 2, 1]]))
    return out


def covered_road(s_):
    """Gallery that is a covered road (covered=yes) and not an avalanche gallery (tunnel=avalanche_protector) nor the
    piece of a trimmed tunnel."""
    t = s_.tags
    return t.get("covered") == "yes" and t.get("tunnel") in (None, "no", "building_passage") and s_.span is None


def hill_side(s_, ground):
    """Side (+1 left) of the hill in a gallery: the one with the highest natural terrain at Wt + 6 m."""
    st, rows = s_.st, s_.rows
    zs = {}
    for side in (1, -1):
        p = st.xy[rows] + (side * (tunnel_width(st) + 6.0)) * st.left[rows]
        zs[side] = float(np.nanmean(ground(p[:, 0], p[:, 1])))
    return 1 if zs[1] >= zs[-1] else -1


def _pillar(st, i, side, c, hx, hy, foot):
    """Pillar of a gallery or covered viaduct at row i, centre c, from foot m over the edge up to the roof."""
    ze = float(st.edge_z(np.array([i]), side)[0])
    return ("gallery", "wall", *_box(c, st.t[i], st.left[i], hx, hy, ze + foot, float(axis_z(st, i) + G_ROOF)))


def gallery_parts(s_, ground, hit=_no_hit):
    """Gallery: wall and walkway on the hill side, flat roof, walkway, parapet and pillars on the valley side."""
    st = s_.st
    out = []
    Wt = tunnel_width(st)
    rows = s_.rows
    hill = hill_side(s_, ground)
    s_.hill = hill                                     # signs.py: on the valley side, hung from a pillar
    for side in (1, -1):
        # slab under the carriageway: buried where the terrain reaches the edge; where it does not (another road passing
        # underneath, cut hillside), it is the bottom of the gallery seen from outside (formerly its ceiling was seen from inside)
        if side == hill:
            under = [("a", 0.0, -G_UNDER, "a"), ("a", Wt, -G_UNDER, "e"), ("a", Wt, T_KERB, "e")]
            out.append(("concrete", "wall", *_sweep(st, rows, under, side)))
        we = Wt + (0.4 if side == hill else 0.6)
        roof = [("a", 0.0, G_ROOF, "a"), ("a", we, G_ROOF, "a"), ("a", we, G_ROOF + G_SLAB, "a"), ("a", 0.0, G_ROOF + G_SLAB, "a")]
        out.append(("gallery", "wall", *_sweep(st, rows, roof, side)))
        walk = [("a", Wt, T_KERB, "e"), ("h", 0.0, T_KERB, "e"), ("h", 0.0, 0.0, "e")]
        out.append(("tunnel_walk", "road", *_sweep(st, rows, walk, side)))
        if side == hill:
            wall = [("a", Wt, G_ROOF, "a"), ("a", Wt, T_KERB, "e")]
            out.append(("gallery", "wall", *_sweep(st, rows, wall, side)))
        else:
            par = [("a", 0.0, -G_UNDER, "a"), ("a", Wt + 0.3, -G_UNDER, "e"), ("a", Wt + 0.3, T_KERB + 1.0, "e"),
                   ("a", Wt, T_KERB + 1.0, "e"), ("a", Wt, T_KERB, "e")]
            out.append(("gallery", "wall", *_sweep(st, rows, par, side)))
            s0, s1 = st.s[s_.i0], st.s[s_.i1]
            for sk in np.arange(s0 + 1.0, s1 - 0.5, G_PILLAR_EVERY):
                i = int(np.clip(np.searchsorted(st.s, sk), s_.i0, s_.i1))
                c = st.xy[i] + side * (Wt + 0.15) * st.left[i]
                if not hit((*c, float(axis_z(st, i)) + 1.5)):
                    out.append(_pillar(st, i, side, c, 0.3, 0.25, T_KERB + 1.0))
    return out


def cbridge_parts(s_, ground, others=(), hit=_no_hit):
    """Covered viaduct: deck, low parapet, pillars and high side panels on both sides, roof and paired piers
    under the edges (they do not rest on another carriageway: others = [(xy, half-width)] of the other roads)."""
    st = s_.st
    out = []
    Wt = tunnel_width(st)
    rows = s_.rows
    th = getattr(s_, "thick", None) or CB_THICK
    for side in (1, -1):
        under = [("a", 0.0, -th, "a"), ("a", Wt + 0.3, -th, "e"), ("a", Wt + 0.3, T_KERB + 1.0, "e"),
                 ("a", Wt, T_KERB + 1.0, "e"), ("a", Wt, T_KERB, "e")]
        out.append(("concrete", "wall", *_sweep(st, rows, under, side)))
        walk = [("a", Wt, T_KERB, "e"), ("h", 0.0, T_KERB, "e"), ("h", 0.0, 0.0, "e")]
        out.append(("tunnel_walk", "road", *_sweep(st, rows, walk, side)))
        we = Wt + 0.5
        roof = [("a", 0.0, G_ROOF, "a"), ("a", we, G_ROOF, "a"), ("a", we, G_ROOF + G_SLAB, "a"), ("a", 0.0, G_ROOF + G_SLAB, "a")]
        out.append(("gallery", "wall", *_sweep(st, rows, roof, side)))
        # band of panels at the top (outside and inside)
        band = [("a", Wt + 0.2, G_ROOF - 2.4, "a"), ("a", Wt + 0.2, G_ROOF, "a")]
        out.append(("panel", "vis", *_sweep(st, rows, band, side)))
        band_in = [("a", Wt + 0.1, G_ROOF, "a"), ("a", Wt + 0.1, G_ROOF - 2.4, "a")]
        out.append(("panel", "vis", *_sweep(st, rows, band_in, side)))
        s0, s1 = st.s[s_.i0], st.s[s_.i1]
        for sk in np.arange(s0 + 1.0, s1 - 0.5, G_PILLAR_EVERY):
            i = int(np.clip(np.searchsorted(st.s, sk), s_.i0, s_.i1))
            c = st.xy[i] + side * (Wt + 0.15) * st.left[i]
            if not hit((*c, float(axis_z(st, i)) + 1.5)):
                out.append(_pillar(st, i, side, c, 0.25, 0.25, T_KERB + 1.0))
        for sk in np.arange(s0 + 3.0, s1 - 2.0, CB_PIER_EVERY):
            i = int(np.clip(np.searchsorted(st.s, sk), s_.i0, s_.i1))
            if st.free[i] != 1:
                continue
            c = st.xy[i] + side * (Wt - 0.4) * st.left[i]
            if any(np.min(np.linalg.norm(xy_ - c, axis=1) - hw_) < 1.0 for xy_, hw_ in others):
                continue                                  # do not rest a pier on the other carriageway
            zg = float(ground(np.array([c[0]]), np.array([c[1]]))[0])
            ztop = float(st.z[i] - th)
            if ztop - zg > 0.5:
                out.append(("concrete", "wall", *_box(c, st.t[i], st.left[i], 0.45, 0.45, zg - 1.5, ztop)))
    return out


def _adjacent_cover(st, s_, end):
    return any(q.kind in ("gallery", "cbridge") and (abs(q.i1 - s_.i0) <= 3 if end == 0 else abs(q.i0 - s_.i1) <= 3)
               for q in st.structs if q is not s_)


def collar_parts(strokes):
    """Collar between a tunnel portal and the gallery or covered viaduct that follows: covers the gap between the vault
    and the flat roof (on both sides) so the sky is not seen when passing from one to the other."""
    out = []
    for st in strokes:
        Wt = tunnel_width(st)
        for s_ in st.structs:
            if s_.kind != "tunnel":
                continue
            for end, ip, sgn in ((0, s_.i0, -1), (1, s_.i1, 1)):
                adj = [q for q in st.structs if q.kind in ("gallery", "cbridge") and
                       (abs(q.i1 - s_.i0) <= 3 if end == 0 else abs(q.i0 - s_.i1) <= 3)]
                if not adj:
                    continue
                P = st.xy[ip]; t = st.t[ip] * sgn; lf = np.array([-t[1], t[0]]); zr = float(axis_z(st, ip))
                vault = _vault(st, 16)
                arch = [(-o, zr + dz) for _, o, dz, _ in vault[::-1]] + [(o, zr + dz) for _, o, dz, _ in vault[1:]]
                arch = [(-Wt, zr + G_ROOF)] + [p for p in arch if p[1] >= zr + G_ROOF] + [(Wt, zr + G_ROOF)]
                pos = [[*(P + l * lf), z] for l, z in arch]
                pos = np.array(pos + [[*(P + l * lf), zr + G_ROOF] for l, _ in arch])
                k = len(arch)
                tris = []
                for j in range(k - 1):
                    tris += [[j, j + 1, k + j], [j + 1, k + j + 1, k + j]]
                tris = np.array(tris)
                uv = pos[:, [0, 2]] / 3.0
                for nrm in (t, -t):
                    out.append(("tunnel", "vis", pos.copy(), uv.copy(),
                                _orient(pos, tris, np.tile([nrm[0], nrm[1], 0.0], (len(tris), 1)))))
    return out


def meshes(strokes, ground, fillets=()):
    """All structure parts: ([(material, role, pos, uv, tris)], [tunnel luminaires]). fillets: corner fills of the junctions, for
    those inside galleries and tunnels (covered.py)."""
    import covered
    parts, lamps = [], []
    joins = covered.Junctions(strokes, fillets, ground)
    for st in strokes:
        jambs = [(s_, c, i) for s_ in st.structs if s_.kind in ("gallery", "cbridge") for c, i in joins.jambs(st, s_, (1, -1))]
        hit = lambda p, st=st, jambs=jambs: joins.hit(st, p) or any(np.hypot(*(c - p[:2])) < 1.5 for _, c, _ in jambs)
        st.mouths = joins.mouths(st)                           # signs.py: no sign hangs where there is no wall
        done, parts = parts, []
        for s_ in st.structs:
            if s_.kind in ("bridge", "viaduct"):
                parts += bridge_parts(s_, ground)
            elif s_.kind == "culvert":
                parts += culvert_parts(s_)
            elif s_.kind == "tunnel":
                p_, l_ = tunnel_parts(s_, lambda p, st=st: joins.hit(st, p, 0.0, "main"))
                parts += p_; lamps += l_
            elif s_.kind == "gallery" and covered_road(s_):
                # covered road (covered=yes, not avalanche): like the covered viaduct that usually follows it (panels and
                # pillars on both sides, deck visible from below); no piers where it runs on the terrain
                others = [(o.xy[o.keep], float(o.hw)) for o in strokes if o is not st]
                parts += cbridge_parts(s_, ground, others, hit)
            elif s_.kind == "gallery":
                parts += gallery_parts(s_, ground, hit)
            elif s_.kind == "cbridge":
                others = [(o.xy[o.keep], float(o.hw)) for o in strokes if o is not st]
                parts += cbridge_parts(s_, ground, others, hit)
        parts += collar_parts([st])
        parts = joins.trim(st, parts)
        parts += [_pillar(st, i, 1 if (c - st.xy[i]) @ st.left[i] > 0 else -1, c, 0.3, 0.3, -G_UNDER) for _, c, i in jambs]
        parts = done + parts
    parts += joins.corner_parts(ground)
    return parts, lamps


def split_parts(parts, tile=250.0):
    """Splits the long parts (tubes, galleries, kilometres of deck) into zones of `tile` m: AC culls meshes
    by their bounding sphere."""
    out = []
    for mat, role, P, U, T in parts:
        lo, hi = P[:, :2].min(0), P[:, :2].max(0)
        if (hi - lo).max() <= tile:
            out.append((mat, role, P, U, T))
            continue
        c = P[T].mean(1)[:, :2]
        key = np.floor(c / tile).astype(np.int64)
        kk = key[:, 0] * 1_000_003 + key[:, 1]
        for v in np.unique(kk):
            tk = T[kk == v]
            used, inv = np.unique(tk.ravel(), return_inverse=True)
            out.append((mat, role, P[used], U[used], inv.reshape(-1, 3)))
    return out


class _Light:
    """network.json stroke with just enough for detect() (no grade line): for terrain_tex and trees."""
    def __init__(self, d):
        self.ref = d["ref"]
        self.xy = np.array(d["pts"], float)
        self.s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(self.xy, axis=0), axis=1))]
        t = np.gradient(self.xy, axis=0)
        self.t = t / (np.linalg.norm(t, axis=1, keepdims=True) + 1e-12)
        self.hw = 3.5
        self.keep = np.ones(len(self.xy), bool)
        self.tree = cKDTree(self.xy)
        self.structs = []


def surface_mask(sample, portal=8):
    """For each network.json stroke (in its order), True where the road is on the surface and False in the tunnels with
    a hill above: there the orthophoto is not erased (terrain_tex) nor trees removed (trees). sample: DEM in local coordinates.
    portal: points (2 m) of each mouth counted as surface; the rock mask (rocks.road_edges) takes fewer."""
    sts = [_Light(d) for d in M.network()["strokes"]]
    detect(sts)
    inner_ends(sts, sample)
    out = []
    for st in sts:
        ground = sample(st.xy[:, 0], st.xy[:, 1])
        trim_tunnels(st, ground)
        m = np.ones(len(st.xy), bool)
        n = len(st.xy)
        for s_ in st.structs:
            if s_.osm_kind != "tunnel" or s_.length < OPEN_TUNNEL_LEN:
                continue
            r = s_.rows
            a, b = max(0, s_.i0 - 2), min(n - 1, s_.i1 + 2)
            line = np.interp(st.s[r], [st.s[a], st.s[b]], _portal_z(s_, ground, a, b))
            deep = ground[r] - line > T_CROWN + 3.0
            if not underground(s_, 0):
                deep[:portal] = False                        # 16 m of portal: the cutting is visible
            if not underground(s_, 1):
                deep[-portal:] = False
            m[r[deep]] = False
        out.append(m)
    return out


def has_tunnels(strokes):
    return any(s_.kind == "tunnel" for st in strokes for s_ in st.structs)


# ------------------------------------------------------------------------------------------- textures
def textures(rng):
    """Own textures: formwork concrete, masonry (from PavingStones070 if present), whitewash, tunnel
    lining, walkway and luminaire. {name: RGB uint8 image}."""
    from meshutil import tile_noise
    from PIL import Image
    out = {}
    n = tile_noise((256, 256), [12, 3, 0.8], rng)
    g = np.clip(0.62 + 0.035 * n, 0, 1)
    g[::64, :] *= 0.86; g[:, ::128] *= 0.9                       # formwork joints
    out["concrete"] = np.dstack([g, g * 0.99, g * 0.96])
    f = next((M.CC0 / "PavingStones070").glob("*_Color.jpg"), None) if (M.CC0 / "PavingStones070").exists() else None
    if f is not None:
        st_ = np.asarray(Image.open(f).convert("RGB").resize((512, 512), Image.LANCZOS)).astype(np.float32) / 255
        out["stone"] = np.clip(st_ * np.array([1.0, 0.97, 0.9]) * 0.95, 0, 1)
    else:
        m = tile_noise((256, 256), [6, 1.5], rng)
        g2 = np.clip(0.5 + 0.08 * m, 0, 1)
        out["stone"] = np.dstack([g2, g2 * 0.95, g2 * 0.85])
    w = np.clip(0.82 + 0.03 * tile_noise((128, 128), [8, 2], rng), 0, 1)
    out["whitewash"] = np.dstack([w, w, w * 0.97])
    t = np.clip(0.55 + 0.03 * tile_noise((256, 256), [10, 2], rng), 0, 1)
    t[:, ::85] *= 0.8                                          # ring joints every ~2.5 m
    out["tunnel"] = np.dstack([t, t * 0.98, t * 0.95])
    out["portal"] = out["concrete"]
    out["gallery"] = np.clip(out["concrete"] * 0.92, 0, 1)
    pn = np.clip(0.6 + 0.03 * tile_noise((128, 128), [4, 1], rng), 0, 1)
    pn[:, ::16] *= 0.6                                         # vertical slats of the panels
    out["panel"] = np.dstack([pn, pn * 0.98, pn * 0.94])
    k = np.clip(0.45 + 0.03 * tile_noise((128, 128), [6, 1.5], rng), 0, 1)
    out["walk"] = np.dstack([k, k, k * 0.98])
    out["tunnel_walk"] = out["walk"]
    out["tunnel_lamp"] = np.full((16, 16, 3), 0.95)
    out["culvert_dark"] = np.full((16, 16, 3), 0.03)            # the inside of a pipe (culverts.py)
    return {k_: (np.clip(v, 0, 1) * 255).astype(np.uint8) for k_, v in out.items()}


# material lighting: the tunnel lining barely receives ambient light (there is no sky inside)
MAT_LIGHT = {"concrete": (0.30, 0.32), "stone": (0.28, 0.30), "whitewash": (0.32, 0.34), "portal": (0.30, 0.32),
             "walk": (0.27, 0.27), "tunnel": (0.07, 0.25), "tunnel_walk": (0.06, 0.25), "tunnel_lamp": (0.5, 0.5),
             "gallery": (0.22, 0.30), "panel": (0.26, 0.30), "culvert_dark": (0.05, 0.05)}

EXT_TUNNEL = """
[LIGHT_SERIES_9]
ACTIVE = 1
DESCRIPTION = tunnel luminaires (always on)
MATERIALS = svz_str_tunnel_lamp
OFFSET = 0, -0.15, 0
DIRECTION = 0, -1, 0
SPOT = 160
SPOT_SHARPNESS = 0.2
RANGE = 22
RANGE_GRADIENT_OFFSET = 0.3
FADE_AT = 600
FADE_SMOOTH = 80
CLUSTER_THRESHOLD = 6
DIFFUSE_CONCENTRATION = 0.8
COLOR = 255, 214, 160, 0.05

[MATERIAL_ADJUSTMENT_9]
ACTIVE = 1
DESCRIPTION = glow of the tunnel luminaires
MATERIALS = svz_str_tunnel_lamp
KEY_0 = ksEmissive
VALUE_0 = 255, 220, 170, 0.5
"""


# ------------------------------------------------------------------------------------------- report
def plot(strokes, sample, out):
    """Profile of each bridge and tunnel: grade line, natural terrain, deck / tube."""
    import matplotlib.pyplot as plt
    items = [(st, s_) for st in strokes for s_ in st.structs if s_.kind in ("bridge", "viaduct", "tunnel", "culvert", "gallery", "cbridge")]
    if not items:
        return
    n = len(items)
    cols = min(3, n); rws = int(math.ceil(n / cols))
    fig, axs = plt.subplots(rws, cols, figsize=(6 * cols, 2.8 * rws), squeeze=False)
    for ax, (st, s_) in zip(axs.ravel(), items):
        a, b = max(0, s_.i0 - 40), min(len(st.xy) - 1, s_.i1 + 40)
        r = np.arange(a, b + 1)
        s = st.s[r] - st.s[s_.i0]
        g = sample(st.xy[r, 0], st.xy[r, 1])
        ax.fill_between(s, g, g.min() - 5, color="#c9b48a", lw=0)
        ax.plot(s, st.z[r], color="#222", lw=1.5)
        sr = st.s[s_.rows] - st.s[s_.i0]
        if s_.kind in ("bridge", "viaduct"):
            ax.fill_between(sr, st.z[s_.rows] - s_.thick, st.z[s_.rows], color="#8a8f96")
            for k in range(1, s_.spans):
                x = sr[-1] * k / s_.spans
                ax.axvline(x, color="#666", lw=2)
        elif s_.kind == "tunnel":
            ax.fill_between(sr, st.z[s_.rows], st.z[s_.rows] + T_CROWN, color="#555", alpha=0.6)
        else:
            ax.axvspan(sr[0], sr[-1], color="#e0e0e0", alpha=0.7)
        x, y = s_.utm()
        ax.set_title(f"{s_.kind} {st.ref} {s_.name[:24]} · {s_.length:.0f} m · UTM {x:.0f} {y:.0f}", fontsize=8)
        ax.set_aspect("auto"); ax.tick_params(labelsize=7)
    for ax in axs.ravel()[n:]:
        ax.axis("off")
    fig.tight_layout()
    fig.savefig(out, dpi=90)
    plt.close(fig)
