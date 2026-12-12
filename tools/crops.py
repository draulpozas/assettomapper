"""Crops: which parcels are which crop (OSM + zones drawn by hand) and where the trees of an orchard stand.

Config (maps/<id>/config.py):
  CROPS = None | "auto" | dict(unknown=None)
      None: no crops from OSM; "auto": the orchards that OSM has near the roads.
      unknown = the crop of an orchard that OSM does not name: None = the commonest one among the named orchards of the
      window, or the one of the biome if none is named; "none" = leave those parcels alone.
  CROP_ZONES = [dict(name=, crop=, poly=[(x, y) UTM...], spacing=(m, m), angle=degrees)]
      parcels drawn by hand: they count even with CROPS = None, and win over OSM. crop = "none" leaves a parcel as if
      OSM did not have it. spacing / angle are optional (measured on the photo, otherwise the crop's typical ones).
The trees are placed by trees.py (one on each crown of the photo). vineyards.py leaves the orchards out of the vineyard.
Only tree crops: the vineyard is VINEYARDS, and there are no other crops in rows.

No mapcfg at import: the GUI uses the catalogue without an active map.
"""
from __future__ import annotations

import json
import re
import unicodedata

import numpy as np

import biomes

# ------------------------------------------------------------------------------------------ catalogue
# trees: species of biomes.SPECIES, height m, typical spacing m (between rows, in the row); closed = its crowns
# normally touch, so a closed canopy in the photo is that crop (an olive grove with a closed canopy is a wood)
TREES = {
    "olivo":    dict(h=4.5, spacing=(7.0, 7.0), closed=False),
    "almendro": dict(h=4.5, spacing=(6.0, 6.0), closed=False),
    "frutal":   dict(h=4.0, spacing=(5.0, 4.0), closed=False),
    "citrico":  dict(h=3.5, spacing=(6.0, 4.0), closed=True),
    "aguacate": dict(h=6.0, spacing=(6.0, 5.0), closed=True),
}
NONE = "none"
NAMES = [*TREES]

# words of the OSM values (trees=, crop=, produce=, genus=, species=): whole word or its plural; 5 letters or more, prefix
_WORDS = {
    "olivo": "olive olivo oliva olivar olea olio",
    "almendro": "almond almendro almendra mandorlo amendoa",
    "citrico": "orange lemon citrus citric mandarin tangerine clementine grapefruit lime naranjo naranja limon taronja tarongers "
               "taronges arancio agrumi",
    "aguacate": "avocado persea aguacate",
    "frutal": "apple cherry pear peach plum apricot nectarine fig pomegranate persimmon quince walnut hazel hazelnut pistachio "
              "malus prunus pyrus ficus juglans corylus manzano cerezo peral melocoton frutal fruit kiwi",
    "vinedo": "grape vine vineyard vinedo uva vitis",
}
_KEYS = ("trees", "crop", "produce", "genus", "species")


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[_\-]+", " ", s)


def _word_crop(value):
    """Crop of one OSM value, or None."""
    v = _norm(value).strip()
    if v.startswith("prunus dulcis") or v.startswith("prunus amygdalus"):
        return "almendro"
    for tok in v.split():
        for crop, words in _WORDS.items():
            for w in words.split():
                if tok in (w, w + "s", w + "es") or (w.endswith("y") and tok == w[:-1] + "ies") or (len(w) >= 5 and tok.startswith(w)):
                    return crop
    return None


def classify(tags):
    """What an OSM area grows: a crop of the catalogue, "unknown" (an orchard that does not say of what) or None (not a
    crop of ours: vegetables, an unlisted tree, or several crops mixed in a field). Vineyards are not looked at here."""
    lu = tags.get("landuse")
    if lu not in ("orchard", "farmland"):
        return None
    found, said = [], False
    for k in _KEYS:
        for v in str(tags.get(k, "")).split(";"):
            if v.strip():
                said = True
                c = _word_crop(v)
                if c and c not in found:
                    found.append(c)
    if len(found) == 1 or (found and lu == "orchard"):
        return None if found[0] == "vinedo" else found[0]
    return "unknown" if lu == "orchard" and not said else None


# --------------------------------------------------------------------------------------------- config
def _get(cfg, name, default=None):
    return cfg.get(name, default) if isinstance(cfg, dict) else getattr(cfg, name, default)


def settings(cfg):
    """(osm, zones): osm = None (no parcels of OSM) or dict(unknown); zones = CROP_ZONES."""
    v = _get(cfg, "CROPS")
    if v is None or v is False:
        osm = None
    elif isinstance(v, str) and v.lower() == "auto":
        osm = dict(unknown=None)
    elif isinstance(v, dict):
        bad = set(v) - {"unknown"}
        if bad:
            raise SystemExit(f"CROPS: unknown keys {', '.join(sorted(bad))} (only unknown)")
        osm = dict(unknown=v.get("unknown") or None)
    else:
        raise SystemExit(f'CROPS = {v!r}: use None, "auto" or dict(unknown=)')
    if osm and osm["unknown"] not in (None, NONE, *TREES):
        raise SystemExit(f"CROPS unknown = {osm['unknown']!r}: use one of {', '.join(TREES)}, or \"none\"")
    zs = list(_get(cfg, "CROP_ZONES") or [])
    for z in zs:
        if z.get("crop") not in (NONE, *NAMES) or len(z.get("poly") or []) < 3:
            raise SystemExit(f"CROP_ZONES: each zone needs crop= ({', '.join(NAMES)}, none) and poly= (at least 3 UTM points): {z!r}")
    return osm, zs


def active(cfg):
    osm, zs = settings(cfg)
    return bool(osm or zs)


def unknown_crop(cfg, center_latlon, named=None):
    """Crop of the orchards that OSM does not name: CROPS unknown; otherwise the commonest one among the named orchards of
    the window (named = crop -> number of parcels); with none named, the one of the biome (with a tree_weights() of the
    map's own, the biome of the place)."""
    osm, _ = settings(cfg)
    if osm and osm["unknown"]:
        return osm["unknown"]
    b = _get(cfg, "TREE_BIOME")
    b = b if b in biomes.BIOMES else biomes.propose(*center_latlon)[0]
    own = biomes.BIOMES[b].get("orchard", "frutal")
    return max(named, key=lambda c: (named[c], c == own)) if named else own


# -------------------------------------------------------------------------------------------- parcels
def _rings(e):
    """(outer rings, inner rings) as lists of (lon, lat): the way, or the members of a multipolygon joined end to end."""
    def ll(g):
        return [(q["lon"], q["lat"]) for q in g if q]
    if "geometry" in e:
        return [ll(e["geometry"])], []
    out = {"outer": [], "inner": []}
    for role in out:
        segs = [ll(m["geometry"]) for m in e.get("members", []) if (m.get("role") or "outer") == role and m.get("geometry")]
        while segs:
            r = segs.pop(0)
            while r[0] != r[-1]:
                k = next((k for k, s in enumerate(segs) if r[-1] in (s[0], s[-1])), None)
                if k is None:
                    break
                s = segs.pop(k)
                r = r + (s[1:] if s[0] == r[-1] else s[::-1][1:])
            if len(r) >= 4 and r[0] == r[-1]:
                out[role].append(r)
    return out["outer"], out["inner"]


def in_poly(poly, x, y):
    from matplotlib.path import Path
    x, y = np.asarray(x, float), np.asarray(y, float)
    out = np.zeros(x.shape, bool)
    i = np.flatnonzero((x >= poly[:, 0].min()) & (x <= poly[:, 0].max()) & (y >= poly[:, 1].min()) & (y <= poly[:, 1].max()))
    if len(i):
        out[i] = Path(poly).contains_points(np.column_stack([x[i], y[i]]))
    return out


class Parcel:
    """One parcel in local coordinates (m from the window's SW corner)."""
    def __init__(self, crop, poly, holes=(), zone=None, osm_id=None, named=True):
        self.crop, self.poly, self.holes, self.zone, self.osm_id, self.named = crop, np.asarray(poly, float), list(holes), zone, osm_id, named

    def contains(self, x, y):
        m = in_poly(self.poly, x, y)
        for h in self.holes:
            m &= ~in_poly(h, x, y)
        return m


def parcels(cfg, osm_file, to_utm, win, center_latlon, road=None, reach=None):
    """Parcels of the map: the zones first (they win), then OSM. road / reach: only those within reach m of the
    road points (cKDTree)."""
    osm, zs = settings(cfg)
    o = np.array([win["x0"], win["y0"]], float)
    out = [Parcel(z["crop"], np.array(z["poly"], float) - o, zone=z) for z in zs]
    if osm:
        els = [(e, c) for e in json.loads(osm_file.read_text(encoding="utf-8"))["elements"] if (c := classify(e.get("tags", {})))]
        count = {}
        for _, c in els:
            if c in TREES:
                count[c] = count.get(c, 0) + 1
        unk = unknown_crop(cfg, center_latlon, count)
        for e, c in els:
            named = c != "unknown"
            if not named:
                c = unk
            if c == NONE:
                continue
            outer, inner = _rings(e)
            loc = [[np.column_stack(to_utm.transform([p[0] for p in r], [p[1] for p in r])) - o for r in rs] for rs in (outer, inner)]
            for r in loc[0]:
                if len(r) >= 4:
                    out.append(Parcel(c, r, loc[1], osm_id=e["id"], named=named))
    if road is not None:
        out = [p for p in out if road.query(_border(p.poly))[0].min() < reach]
    return out


def _border(p, step=15.0):
    q = np.vstack([p, p[:1]])
    return np.vstack([a + (b - a) * np.linspace(0, 1, max(2, int(np.hypot(*(b - a)) / step) + 1))[:, None] for a, b in zip(q[:-1], q[1:])])


def in_earlier(ps, k, x, y):
    """Points of parcel k that belong to a zone listed before it."""
    m = np.zeros(np.shape(x), bool)
    for q in ps[:k]:
        if q.zone is not None:
            m |= q.contains(x, y)
    return m


# ----------------------------------------------------------------------------------------- photo -> crowns
PX = 1000.0 / 2048                # m per photo pixel
CELL = 100.0                      # m: an orchard is read in cells of this size (rows bend, plots change)
PAD = 16.0                        # m of context around each cell
CONTRAST = 0.035                  # how much darker than its surroundings a crown is (0..1)
CLOSED = 0.70                     # canopy cover above which the crowns cannot be told apart
MIN_SHARE = 0.25                  # crowns found / typical density in a cell: below it the photo shows no orchard there
MIN_PARCEL = 0.15                 # the same in the whole parcel: a few trees on the border of a field are not an orchard
WEAK = 0.35                       # crowns weaker than this share of the cell's clear ones are marks of the soil
BLUE = 1.25                       # blue / red of a spot over that of the dark areas (vegetation) of the photo block: above
                                  # it, plastic, benches and roofs. Relative, because each photo has its own tint
SIDES = 5                         # of 8 directions, how many are lighter than the crown 2.6-3.8 m away


class Photo:
    """Orthophoto blocks (the last few in memory). Blocks of less than 1024 px/km (corridor background) count as missing."""
    def __init__(self, folder):
        self.folder, self.blk, self.ref = folder, {}, {}

    def _load(self, bx, by):
        from PIL import Image
        if (bx, by) not in self.blk:
            f = self.folder / f"blk_{bx}_{by}.jpg"
            a = None
            if f.exists():
                im = Image.open(f).convert("RGB")
                if im.size[0] >= 1024:
                    a = np.asarray(im if im.size[0] == 2048 else im.resize((2048, 2048), Image.BILINEAR))
            if len(self.blk) >= 9:
                self.blk.pop(next(iter(self.blk)))
            self.blk[(bx, by)] = a
        return self.blk[(bx, by)]

    def dark_tint(self, x, y):
        """Blue / red of the dark third of the block at x, y (vegetation and shade)."""
        k = int(x // 1000), int(y // 1000)
        if k not in self.ref:
            a = self._load(*k)
            t = 1.0
            if a is not None:
                q = a[8::16, 8::16].reshape(-1, 3).astype(float)
                v = q.sum(1)
                q = q[(v <= np.percentile(v, 33)) & (q[:, 0] > 8)]
                t = float(np.median(q[:, 2] / q[:, 0])) if len(q) else 1.0
            self.ref[k] = t
        return self.ref[k]

    def crop(self, x0, y0, n_c, n_r):
        """(n_r, n_c, 3) floats 0..1, row 0 = north, west edge x0, south edge y0; None if any part has no photo."""
        c0 = int(round(x0 / PX)); r0 = -int(round(y0 / PX)) - n_r
        out = np.zeros((n_r, n_c, 3), np.float32)
        for by in range((-(r0 + n_r)) // 2048, (-r0 - 1) // 2048 + 1):
            for bx in range(c0 // 2048, (c0 + n_c - 1) // 2048 + 1):
                a = self._load(bx, by)
                if a is None:
                    return None
                gc, gr = bx * 2048, -(by + 1) * 2048
                cs, ce = max(c0, gc), min(c0 + n_c, gc + 2048); rs, re_ = max(r0, gr), min(r0 + n_r, gr + 2048)
                out[rs - r0:re_ - r0, cs - c0:ce - c0] = a[rs - gr:re_ - gr, cs - gc:ce - gc] / 255.0
        return out


def _crowns(rgb, spacing, tint):
    """(dark-blob response, pixel (row, col) of the crowns): dark round spots the size of a crown. Straight dark lines
    (rows of vines, plot edges, walls) are left out by their curvature, which is only across them."""
    from scipy.ndimage import gaussian_filter, maximum_filter
    L = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    s = 2.2
    g = gaussian_filter(L, s)
    wide = gaussian_filter(L, 7.0)
    dog = 0.7 * (wide - g) / (wide + 0.15)                 # relative: a dark photo has less contrast
    hyy = gaussian_filter(L, s, order=(2, 0)); hxx = gaussian_filter(L, s, order=(0, 2)); hxy = gaussian_filter(L, s, order=(1, 1))
    tr, det = hxx + hyy, hxx * hyy - hxy ** 2
    root = np.sqrt(np.maximum(tr * tr / 4 - det, 0))
    lo, hi = tr / 2 - root, tr / 2 + root
    pk = (dog == maximum_filter(dog, size=5)) & (dog > CONTRAST) & (lo > 0.22 * hi) & (hi > 0)
    q = np.argwhere(pk)
    if not len(q):
        return dog, q
    q = q[_is_crown(rgb, L, q, tint) & ~_in_vine_rows(L, q)]
    if not len(q):
        return dog, q
    v = dog[q[:, 0], q[:, 1]]
    q = q[v > WEAK * np.percentile(v, 75)]
    # the strongest first; two spots closer than half the spacing are one crown
    q = q[np.argsort(-dog[q[:, 0], q[:, 1]], kind="stable")]
    return dog, q[_thin(q * PX, 0.5 * min(spacing))]


def _is_crown(rgb, L, q, tint):
    """Spots with the colour of a plant (tint = Photo.dark_tint) and lighter ground on most sides (not a hedge, a wall or the edge of a wood)."""
    from scipy.ndimage import gaussian_filter, map_coordinates
    g = gaussian_filter(L, 1.2)
    r, b = (gaussian_filter(rgb[..., k], 2.0)[q[:, 0], q[:, 1]] for k in (0, 2))
    t = np.arange(8) * np.pi / 4
    side = np.max([map_coordinates(g, [q[:, :1] + np.sin(t) * R / PX, q[:, 1:] + np.cos(t) * R / PX], order=1, mode="nearest")
                   for R in (2.6, 3.2, 3.8)], axis=0)
    light = side > 1.12 * g[q[:, 0], q[:, 1]][:, None] + 0.01
    return (b < BLUE * tint * r) & (light.sum(1) >= SIDES)


def _in_vine_rows(L, q):
    """Spots in rows 1.6-3.8 m apart, i.e. vines or furrows: the rule of vineyards.detect_block (31 m windows)."""
    n, step = 64, 16
    if min(L.shape) < n:
        return np.zeros(len(q), bool)
    win = np.lib.stride_tricks.sliding_window_view(L, (n, n))[::step, ::step]
    w = (win - win.mean((2, 3), keepdims=True)) * np.outer(np.hanning(n), np.hanning(n)).astype(np.float32)
    F = np.abs(np.fft.fft2(w)) ** 2
    f = np.fft.fftfreq(n); R = np.hypot(*np.meshgrid(f, f))
    ring = F[..., (R > PX / 3.8) & (R < PX / 1.6)]
    vine = (ring.max(-1) > 40 * ring.mean(-1)) & (ring.sum(-1) > 0.45 * F[..., R > 0.02].sum(-1))
    i = np.clip(np.round((q - n / 2) / step).astype(int), 0, np.array(vine.shape) - 1)
    return vine[i[:, 0], i[:, 1]]


def _thin(p, dmin):
    """Indices kept so that no two points are closer than dmin (earlier ones win)."""
    from scipy.spatial import cKDTree
    keep = np.ones(len(p), bool)
    if len(p) < 2:
        return np.flatnonzero(keep)
    nb = cKDTree(p).query_ball_point(p, dmin)
    for i, js in enumerate(nb):
        if keep[i]:
            for j in js:
                if j > i:
                    keep[j] = False
    return np.flatnonzero(keep)


def _lattice(dog, mask, p):
    """Planting grid of the crowns p (n, 2 local m): (dual vectors (2, 2), phases, steps m) or None if they are not on one."""
    from scipy.ndimage import maximum_filter
    if len(p) < 12:
        return None
    d = np.where(mask, dog - dog[mask].mean(), 0)
    n = 2 * max(d.shape)
    ac = np.fft.fftshift(np.fft.irfft2(np.abs(np.fft.rfft2(d, (n, n))) ** 2, (n, n)))
    R = int(13 / PX); c = n // 2
    a = ac[c - R:c + R + 1, c - R:c + R + 1] / max(ac[c, c], 1e-9)
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
    r = np.hypot(yy, xx) * PX
    pk = np.argwhere((a == maximum_filter(a, 7)) & (r > 2.8) & (r < 12.5) & (a > 0.06) & ((yy > 0) | ((yy == 0) & (xx > 0))))
    pk = sorted(pk.tolist(), key=lambda q: np.hypot(q[0] - R, q[1] - R))[:10]
    best = None
    for i in range(len(pk)):
        for j in range(i + 1, len(pk)):
            u, v = (np.array([pk[k][1] - R, -(pk[k][0] - R)]) * PX for k in (i, j))      # east, north
            if abs(u[0] * v[1] - u[1] * v[0]) < 0.75 * np.linalg.norm(u) * np.linalg.norm(v):
                continue
            s = a[tuple(pk[i])] + a[tuple(pk[j])]
            if best is None or s > best[0]:
                best = (s, u, v)
    if best is None:
        return None
    K = np.linalg.inv(np.stack(best[1:], 1))               # rows = dual vectors: K @ (grid vector) = whole numbers
    ext = max(np.ptp(p[:, 0]), np.ptp(p[:, 1]), 1.0)
    e = np.linspace(-1.2, 1.2, 25) / ext
    ph = []
    for k in range(2):                                     # fine-tune each on the crowns (the peak is known to ±1 px only)
        E1, E2 = np.meshgrid(e, e)
        kk = K[k] + np.column_stack([E1.ravel(), E2.ravel()])
        m = np.exp(2j * np.pi * kk @ p.T).mean(1)
        b = int(np.argmax(np.abs(m)))
        if abs(m[b]) < 0.6:
            return None
        K[k] = kk[b]; ph.append(np.angle(m[b]) / (2 * np.pi))
    A = np.linalg.inv(K)
    return K, np.array(ph), np.linalg.norm(A, axis=0)


def _nodes(K, ph, x0, y0, x1, y1):
    """Nodes of the grid inside a rectangle."""
    c = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]) @ K.T - ph
    a, b = np.floor(c.min(0)).astype(int), np.ceil(c.max(0)).astype(int)
    I, J = np.meshgrid(np.arange(a[0], b[0] + 1), np.arange(a[1], b[1] + 1))
    P = (np.column_stack([I.ravel(), J.ravel()]) + ph) @ np.linalg.inv(K).T
    return P[(P[:, 0] >= x0) & (P[:, 0] < x1) & (P[:, 1] >= y0) & (P[:, 1] < y1)]


def _typical(par, spacing, angle):
    """The crop's grid laid along the longest side of the parcel (or at `angle` degrees from east)."""
    q = np.vstack([par.poly, par.poly[:1]])
    if angle is None:
        s = np.diff(q, axis=0)
        s = s[np.argmax(np.hypot(s[:, 0], s[:, 1]))]
        angle = np.degrees(np.arctan2(s[1], s[0]))
    a = np.radians(float(angle))
    u, v = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    K = np.stack([u / spacing[1], v / spacing[0]])         # spacing = (between rows, in the row)
    return K, (K @ par.poly.mean(0)) % 1.0


class Orchards:
    """Result of tree_layout(): xy (n, 2 local m), crop (n), and where the photo has been read as an orchard."""
    def __init__(self):
        self.xy = np.zeros((0, 2)); self.crop = np.array([], object); self.cells = []; self.stats = []

    def crop_at(self, x, y):
        """Crop of each point that is inside a cell read as an orchard ('' outside)."""
        x, y = np.asarray(x, float), np.asarray(y, float)
        out = np.full(x.shape, "", object)
        for ps, k, done in self.cells:
            i = np.flatnonzero(ps[k].contains(x, y) & (out == ""))
            if not len(i):
                continue
            cx, cy = np.floor(x[i] / CELL).astype(int), np.floor(y[i] / CELL).astype(int)
            ok = np.array([(a, b) in done for a, b in zip(cx.tolist(), cy.tolist())], bool) & ~in_earlier(ps, k, x[i], y[i])
            out[i[ok]] = ps[k].crop
        return out


def tree_layout(ps, photo, clear_fn, band=300.0, reach=650.0, min_clear=5.0):
    """Trees of the tree crops: one on each crown of the photo, plus the nodes of the measured grid where the photo shows a
    faint one; a regular grid where the crowns touch. clear_fn(x, y) = m to the nearest carriageway edge. Trees are placed
    up to `band` m from it; the cells up to `reach` m are read only to know whether they are an orchard."""
    from PIL import Image, ImageDraw
    from scipy.ndimage import binary_erosion, gaussian_filter
    res = Orchards()
    n_px = int(round((CELL + 2 * PAD) / PX))
    XY, CR = [], []
    for k, par in enumerate(ps):
        if par.crop == NONE:
            continue
        t, z = TREES[par.crop], par.zone
        sp = tuple(float(v) for v in (z or {}).get("spacing") or t["spacing"])
        typ = _typical(par, sp, (z or {}).get("angle"))
        typical_ha = 1e4 / (sp[0] * sp[1])
        seen, found, mine_xy = 0.0, 0, []                          # ha and crowns read in the whole parcel
        done, ways = set(), dict(crowns=0, filled=0, grid=0, left=0)
        x0, y0 = np.floor(par.poly.min(0) / CELL).astype(int); x1, y1 = np.floor(par.poly.max(0) / CELL).astype(int)
        for cy in range(y0, y1 + 1):
            for cx in range(x0, x1 + 1):
                wx, wy = cx * CELL, cy * CELL
                gx, gy = np.meshgrid(wx + np.arange(5) * CELL / 4, wy + np.arange(5) * CELL / 4)
                dmin = clear_fn(gx.ravel(), gy.ravel()).min()
                if dmin > reach:
                    continue
                west, south = round((wx - PAD) / PX) * PX, round((wy - PAD) / PX) * PX
                north = south + n_px * PX
                im = Image.new("L", (n_px, n_px), 0); dr = ImageDraw.Draw(im)
                for ring, fill in [(par.poly, 1)] + [(h, 0) for h in par.holes]:
                    dr.polygon([((x - west) / PX, (north - y) / PX) for x, y in ring], fill=fill)
                mask = np.asarray(im).astype(bool)
                if not mask.any():
                    continue
                inner = binary_erosion(mask, iterations=2, border_value=1)
                core = np.zeros_like(mask); p_ = int(PAD / PX); core[p_:n_px - p_, p_:n_px - p_] = True
                area = float((inner & core).sum()) * PX * PX / 1e4
                if area < 0.004:
                    continue
                in_cell = lambda q: (q[:, 0] >= wx) & (q[:, 0] < wx + CELL) & (q[:, 1] >= wy) & (q[:, 1] < wy + CELL)
                rgb = photo.crop(west, south, n_px, n_px)
                pts, kind, n_fill = None, "left", 0
                if rgb is None:                                   # no detailed photo: the crop's own grid
                    kind = "grid"; K, ph = typ
                else:
                    dog, pk = _crowns(rgb, sp, photo.dark_tint(wx + CELL / 2, wy + CELL / 2))
                    pk = pk[inner[pk[:, 0], pk[:, 1]]] if len(pk) else pk
                    q = np.column_stack([west + (pk[:, 1] + 0.5) * PX, north - (pk[:, 0] + 0.5) * PX]) if len(pk) else np.zeros((0, 2))
                    mine = in_cell(q)
                    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
                    v = rgb.max(-1)
                    green = (g > r) & (v < 0.42) & ((v - rgb.min(-1)) > 0.08 * v)
                    seen += area; found += int(mine.sum())
                    cover = float(gaussian_filter(green.astype(np.float32), 3)[inner & core].mean())
                    lat = _lattice(dog, inner, q)
                    if cover > CLOSED:
                        if (t["closed"] and par.named) or z:      # crowns that touch: this crop is like that
                            kind = "grid"; K, ph = (lat[0], lat[1]) if lat else typ
                    elif mine.sum() / area >= MIN_SHARE * min(typical_ha, 200.0) and mine.sum() >= 3:
                        kind = "crowns"; pts = q[mine]
                        if lat is not None:
                            nd = _nodes(lat[0], lat[1], wx, wy, wx + CELL, wy + CELL)
                            c = ((nd[:, 0] - west) / PX).astype(int); rr = ((north - nd[:, 1]) / PX).astype(int)
                            nd = nd[inner[rr, c] & (dog[rr, c] > 0.4 * CONTRAST)]
                            if len(nd):
                                from scipy.spatial import cKDTree
                                nd = nd[cKDTree(q).query(nd)[0] > 0.6 * lat[2].min()]
                                pts = np.vstack([pts, nd]); n_fill = len(nd)
                    elif z:                                       # drawn by hand: it is an orchard whatever the photo shows
                        kind = "grid"; K, ph = typ
                if kind == "left":
                    ways["left"] += 1
                    continue
                if kind == "grid":
                    pts = _nodes(K, ph, wx, wy, wx + CELL, wy + CELL)
                    rng = np.random.default_rng([abs(cx), abs(cy), k])
                    pts = pts[rng.random(len(pts)) > 0.03] if len(pts) else pts
                    pts = pts + rng.normal(0, 0.15, pts.shape)
                    c = np.clip(((pts[:, 0] - west) / PX).astype(int), 0, n_px - 1); rr = np.clip(((north - pts[:, 1]) / PX).astype(int), 0, n_px - 1)
                    pts = pts[inner[rr, c]]
                done.add((cx, cy))
                if dmin > band or not len(pts):
                    continue
                cl = clear_fn(pts[:, 0], pts[:, 1])
                keep = (cl > min_clear) & (cl < band) & ~in_earlier(ps, k, pts[:, 0], pts[:, 1])
                f = int(keep[len(pts) - n_fill:].sum()) if n_fill else 0
                pts = pts[keep]
                ways["filled"] += f; ways["crowns" if kind == "crowns" else "grid"] += len(pts) - f
                mine_xy.append(pts)
        if not z and ways["grid"] == 0 and seen > 0.1 and found < MIN_PARCEL * min(typical_ha, 200.0) * seen:
            ways = dict(crowns=0, filled=0, grid=0, left=ways["left"] + len(done)); done, mine_xy = set(), []
        for pts in mine_xy:
            XY.append(pts); CR += [par.crop] * len(pts)
        if done:
            res.cells.append((ps, k, done))
        res.stats.append((par, ways))
    if XY:
        P, C = np.vstack(XY), np.array(CR, object)
        i = _thin(P, 2.0)                                         # overlapping parcels, borders between cells
        res.xy, res.crop = P[i], C[i]
    return res


def describe(res):
    """Log lines of a layout."""
    from collections import Counter
    n = Counter(res.crop.tolist())
    w = Counter()
    for _, d in res.stats:
        w.update(d)
    out = [f"orchards near the roads: {len(res.stats)}; trees: {len(res.xy)} " + ", ".join(f"{k} {v}" for k, v in n.most_common())]
    if res.stats:
        out.append(f"  from the photo's crowns {w['crowns']}, faint ones on the measured grid {w['filled']}, regular grid {w['grid']}; "
                   f"cells where the photo shows no orchard (left as they were): {w['left']}")
    return out


_LAYOUT = None


def map_layout():
    """tree_layout() of the active map (once per process): (parcels near the roads, Orchards)."""
    global _LAYOUT
    if _LAYOUT is None:
        import mapcfg as M
        import widthmap
        from scipy.spatial import cKDTree
        net = M.network(); win = net["window"]
        hw_ = {"primary": 4.25, "secondary": 3.0, "tertiary": 2.9}
        pts = np.vstack([np.array(s["pts"]) for s in net["strokes"]])
        hw = np.concatenate([widthmap.halfwidths(s["ref"], s["pts"], hw_[s["cls"]]) for s in net["strokes"]])
        road = cKDTree(pts)

        def clear(x, y):
            d, i = road.query(np.column_stack([np.ravel(x), np.ravel(y)]))
            return d - hw[i]
        lon, lat = M.to_lonlat().transform(win["x0"] + win["w"] / 2, win["y0"] + win["h"] / 2)
        ps = parcels(M.C, M.OSM, M.to_utm(), win, (lat, lon), road, 650.0)
        _LAYOUT = (ps, tree_layout(ps, Photo(M.PNOA), clear))
    return _LAYOUT
