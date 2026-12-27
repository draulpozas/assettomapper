"""Villages: stone and rendered houses with Spanish clay-tile roofs over the OSM building footprints,
churches with towers and lighthouses.

Data: data/osm/buildings.json (Overpass, building=*, place_of_worship and man_made=lighthouse in the window),
or the Catastro.
Roofs: gabled on rectangular footprints (or hipped), and elsewhere an envelope of roof planes by
convex parts (Hertel-Mehlhorn decomposition). Walls with collision.
Used by tools/build_track.py (village_meshes, textures).
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer
from scipy.ndimage import gaussian_filter

import building_regions
import building_styles
import corridor
import mapcfg as _M

ROOT = Path(__file__).resolve().parents[1]
OSM_B = _M.OSM_BUILDINGS
CC0 = _M.CC0
NET = _M.network()
WIN = NET["window"]

LEVEL_H = 3.0
# storeys=True styles: heights of the facade texture (m from its foot) with no openings between them, to draw blank wall
BLANK = dict(flats=(2.55, 3.1), persiane_flats=(2.55, 3.1))
BLANK_DEF = (2.55, 3.75)
FACADE = 6.0               # m covered by the facade texture (2 storeys, windows every 3 m)
ROOF_TEX = 2.0             # m per tile repeat
TILE = 250.0
# building style (config BUILDING_STYLE, see building_styles.py): None = the usual one; "auto" = each house that of the
# region where it is, and then STYLE is None and AUTO holds the styles
_CFG = getattr(_M.C, "BUILDING_STYLE", None)
AUTO = building_styles.Auto() if _CFG == building_regions.AUTO else None
STYLE = None if AUTO else building_styles.style(_CFG)


# ------------------------------------------------------------------------------ data
_LOADED = None


def load_buildings():
    """([(local ring, tags)], places of worship). Read once per process: a big cadastre takes 12 s and the build needs it
    several times. The lists are the caller's; the rings and the tags are shared, and nobody changes them."""
    global _LOADED
    if _LOADED is None:
        _LOADED = _read_buildings()
    return list(_LOADED[0]), _LOADED[1].copy()


def _read_buildings():
    tr = _M.to_utm()
    def loc(geom):
        x, y = tr.transform([g["lon"] for g in geom], [g["lat"] for g in geom])
        return np.column_stack([np.array(x) - WIN["x0"], np.array(y) - WIN["y0"]])
    d = json.loads(OSM_B.read_text(encoding="utf-8"))
    out, worship = [], []
    if getattr(_M.C, "BUILDINGS_SOURCE", "osm") == "catastro":
        return load_catastro(d, loc)
    for e in d["elements"]:
        tg = e.get("tags", {})
        if e["type"] == "node" and tg.get("amenity") == "place_of_worship":
            worship.append(loc([e])[0])
            continue
        if ("building" not in tg and tg.get("amenity") != "place_of_worship") or tg.get("building") in ("ruins", "construction", "no"):
            continue
        rings = []
        if e["type"] == "way" and "geometry" in e:
            rings = [loc(e["geometry"])]
        elif e["type"] == "relation":
            rings = [loc(m["geometry"]) for m in e.get("members", []) if m.get("role") == "outer" and "geometry" in m]
        for r in rings:
            if len(r) >= 4:
                out.append((r[:-1] if np.allclose(r[0], r[-1]) else r, tg))
    return out, np.array(worship).reshape(-1, 2)


def load_lighthouses():
    """[dict(xy, tags, ring or None)] in local m from OSM man_made=lighthouse (node or way). A node and a way of the
    same lighthouse are one."""
    if not (OSM_B.exists() and OSM_B.read_bytes()[:1] == b"{"):
        return []
    tr = _M.to_utm()
    found = []
    for e in json.loads(OSM_B.read_text(encoding="utf-8"))["elements"]:
        tg = e.get("tags", {})
        if not building_styles.is_lighthouse(tg) or tg.get("building") in ("ruins", "construction"):
            continue
        g = e.get("geometry") or ([e] if e["type"] == "node" else [])
        if not g:
            continue
        x, y = tr.transform([q["lon"] for q in g], [q["lat"] for q in g])
        p = np.column_stack([np.array(x) - WIN["x0"], np.array(y) - WIN["y0"]])
        ring = p[:-1] if len(p) >= 4 and np.allclose(p[0], p[-1]) else None
        found.append(dict(xy=p.mean(0) if ring is None else ring.mean(0), tags=tg, ring=ring))
    out = []
    for lh in sorted(found, key=lambda q: q["ring"] is None):        # ways first: they have the position of the tower
        same = next((o for o in out if np.linalg.norm(o["xy"] - lh["xy"]) < 25.0), None)
        if same:
            same["tags"] = {**lh["tags"], **same["tags"]}
        else:
            out.append(lh)
    return out


def _minor_light(tags):
    """A harbour light or beacon: tagged as minor and without a height."""
    return "height" not in tags and (tags.get("seamark:type") == "light_minor"
                                     or tags.get("lighthouse") in ("minor", "light_minor"))


def _lighthouse_size(tags):
    """(total height, radius of the base) of the invented tower."""
    if _minor_light(tags):
        return 5.0, 0.7
    try:
        h = float(str(tags["height"]).replace("m", "").strip())
    except (KeyError, ValueError):
        h = 15.0
    h = float(np.clip(h, 7.0, 80.0))
    return h, float(np.clip(0.17 * h, 1.8, 4.5))


def _seg_dist(q, poly):
    """Distance from the point q to the outline of the polygon."""
    a = poly; e = np.roll(poly, -1, 0) - a
    t = np.clip(((q - a) * e).sum(1) / np.maximum((e * e).sum(1), 1e-9), 0, 1)
    return float(np.linalg.norm(a + t[:, None] * e - q, axis=1).min())


def lighthouse_tags(poly, tg, lighthouses):
    """Tags of a footprint next to a lighthouse: a small one under it is the tower itself (man_made=lighthouse, not
    built as a house); the others that touch it are the keeper's house, with 1 storey unless OSM / Catastro say.
    Minor lights have no keeper's house."""
    from matplotlib.path import Path as MPath
    for lh in lighthouses:
        q = lh["xy"]
        if np.linalg.norm(poly - q, axis=1).min() > 200:
            continue
        r = _lighthouse_size(lh["tags"])[1]
        inside = MPath(np.vstack([poly, poly[:1]])).contains_point(q)
        touches = inside or _seg_dist(q, poly) < r + 1.0 or             (lh["ring"] is not None and min(_seg_dist(v, poly) for v in lh["ring"]) < 1.0)
        if not touches:
            continue
        if inside and abs(area2(poly)) <= max(120.0, np.pi * r * r * 1.5):
            return dict(tg, man_made="lighthouse")
        if _minor_light(lh["tags"]):
            if building_styles.is_lighthouse(tg):         # a big building tagged as a minor light: a normal building
                tg = {k: v for k, v in tg.items() if k != "man_made"}
            continue
        out = {k: v for k, v in tg.items() if k != "man_made"}
        out.update({"lighthouse_house": "yes", "building": "house"})
        out.setdefault("building:levels", "1")
        return out
    return tg


def footprint_mask(margin=1.5, res=1.0):
    """Function (x, y) local -> True inside a building footprint (+ margin m): to remove the trees that
    fall inside houses (the orthophoto canopy knows nothing about roofs)."""
    blds, _ = load_buildings()
    W, H = int(WIN["w"] / res), int(WIN["h"] / res)
    shapes = []                                          # (ImageDraw method, points in pixels of the window)
    for poly, _tg in blds:
        if len(poly) < 3:
            continue
        c = poly.mean(0); d = poly - c
        grow = poly + d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-6) * margin
        shapes.append(("polygon", [(x / res, (WIN["h"] - y) / res) for x, y in grow]))
    for lh in load_lighthouses():
        r = _lighthouse_size(lh["tags"])[1] + 1.0 + margin
        x, y = lh["xy"]
        shapes.append(("ellipse", [((x - r) / res, (WIN["h"] - y - r) / res), ((x + r) / res, (WIN["h"] - y + r) / res)]))
    return _shape_mask(shapes, W, H, res, WIN["h"])


def _shape_mask(shapes, W, H, res, wh, tile=256):
    """The lookup of footprint_mask. The same pixels as drawing the shapes on an image of the whole window (GB in a long
    corridor map), but drawn a strip of rows at a time and kept only in the tiles that have something."""
    from PIL import ImageDraw
    strips = defaultdict(list)                           # strip -> (method, x, row) of the shapes that reach it
    for kind, pts in shapes:
        xs = [px for px, _ in pts]
        ys = [int(py) for _, py in pts]                  # Pillow truncates; done here, a strip is a whole offset
        for k in range(max(min(ys), 0) // tile, min(max(ys), H - 1) // tile + 1):
            strips[k].append((kind, xs, ys))
    ntx = (W + tile - 1) // tile
    table = np.full(((H + tile - 1) // tile, ntx), -1, np.int32)    # tile of the window -> index in tiles
    tiles = []
    for k, todo in strips.items():
        y0 = k * tile - 2                                # 2 rows more on each side
        im = Image.new("1", (W, tile + 4), 0); dr = ImageDraw.Draw(im)
        for kind, xs, ys in todo:
            getattr(dr, kind)([(px, py - y0) for px, py in zip(xs, ys)], fill=1)
        rows = np.asarray(im, bool)[2:2 + min(tile, H - k * tile)]
        for t in np.unique(np.flatnonzero(rows.any(0)) // tile):
            part = np.zeros((tile, tile), bool)
            part[:len(rows), :min(tile, W - t * tile)] = rows[:, t * tile:(t + 1) * tile]
            table[k, t] = len(tiles)
            tiles.append(np.packbits(part, axis=1))
    bits = np.stack(tiles) if tiles else np.zeros((0, tile, tile // 8), np.uint8)

    def f(x, y):
        c = (np.asarray(x) / res).astype(int); r = ((wh - np.asarray(y)) / res).astype(int)
        ok = (c >= 0) & (c < W) & (r >= 0) & (r < H)
        out = np.zeros(np.shape(x), bool)
        c, r = c[ok], r[ok]
        t = table[r // tile, c // tile]
        hit = np.zeros(len(t), bool)
        k = t >= 0
        hit[k] = bits[t[k], r[k] % tile, (c[k] % tile) // 8] >> (7 - c[k] % 8) & 1
        out[ok] = hit
        return out
    return f


_CAT_USE = {"1_residential": "house", "2_agriculture": "agricultural", "3_industrial": "industrial",
            "ancillary": "shed"}                     # Álava regional catastro: annexes (garages, txokos, stables)


def load_catastro(osm, loc):
    """Building parts from the Catastro (tools/fetch_buildings.py) within BUILDINGS_MAX_DIST m of the roads, with
    their real storeys; from OSM, the churches (to mark the part containing them) and the buildings the
    Catastro does not have. Same format as load_buildings: ([(local ring, tags)], places of worship)."""
    from matplotlib.path import Path as MPath
    from scipy.spatial import cKDTree
    maxd = float(getattr(_M.C, "BUILDINGS_MAX_DIST", 200.0))
    road = cKDTree(np.vstack([np.array(s["pts"]) for s in NET["strokes"]]))
    off = np.array([WIN["x0"], WIN["y0"]])
    # areas with a complete catastro (CATASTRO_AREAS): all of the catastro, at any distance, and nothing from OSM except
    # to mark churches
    areas = [(a[0] - off[0], a[1] - off[1], a[2] - off[0], a[3] - off[1]) for a in getattr(_M.C, "CATASTRO_AREAS", None) or []]
    def in_area(q):
        return any(a[0] <= q[0] <= a[2] and a[1] <= q[1] <= a[3] for a in areas)
    out = []
    for p in json.loads((_M.DATA / "catastro" / "buildings.json").read_text(encoding="utf-8")):
        if p["floors"] == 0:                         # below ground, porches, pergolas
            continue
        tg = {"building": _CAT_USE.get(p["use"], "yes"), "catastro": p["building"]}
        if p["floors"]:
            tg["building:levels"] = str(p["floors"])
        for r in p["rings"]:
            r = np.array(r) - off
            if len(r) >= 4 and (road.query(r)[0].min() <= maxd or in_area(r.mean(0))):   # 2-3 blocks from the road
                out.append((r[:-1] if np.allclose(r[0], r[-1]) else r, tg))
    paths = [MPath(r) for r, _ in out]
    cents = np.array([r.mean(0) for r, _ in out]).reshape(-1, 2)
    ctree = cKDTree(cents) if len(cents) else None
    def covered(q):
        """Index of the Catastro part containing the point q (local), or None."""
        if ctree is None:
            return None
        for j in ctree.query_ball_point(q, 60.0):
            if paths[j].contains_point(q):
                return j
        return None
    worship, extra = [], 0
    for e in osm["elements"]:
        tg = e.get("tags", {})
        if e["type"] == "node" and tg.get("amenity") == "place_of_worship":
            worship.append(loc([e])[0])
            continue
        if "building" not in tg and tg.get("amenity") != "place_of_worship":
            continue
        rings = [loc(e["geometry"])] if e["type"] == "way" and "geometry" in e else \
            [loc(m["geometry"]) for m in e.get("members", []) if m.get("role") == "outer" and "geometry" in m]
        for r in rings:
            if len(r) < 4:
                continue
            j = covered(r.mean(0))
            church = tg.get("building") in ("church", "chapel", "cathedral") or tg.get("amenity") == "place_of_worship"
            if j is not None:
                if church:                            # the OSM church marks the Catastro part containing it
                    out[j] = (out[j][0], dict(out[j][1], building="church"))
                continue
            # OSM footprint shifted a few metres from the Catastro one: it is the same house, not duplicated
            if in_area(r.mean(0)) or (ctree is not None and ctree.query_ball_point(r.mean(0), 10.0)):
                continue
            if tg.get("building") in ("ruins", "construction", "no"):
                continue
            out.append((r[:-1] if np.allclose(r[0], r[-1]) else r, tg)); extra += 1
    print(f"buildings: {len(out) - extra} Catastro parts within {maxd:.0f} m of the roads + {extra} from OSM")
    return out, np.array(worship).reshape(-1, 2)


# ------------------------------------------------------------------------------ 2D geometry
def area2(p):
    return 0.5 * np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])


def simplify(p, min_len=0.6, min_ang=8.0):
    p = np.asarray(p, float)
    changed = True
    while changed and len(p) > 3:
        changed = False
        q = np.roll(p, -1, 0)
        keep = np.linalg.norm(q - p, axis=1) > min_len
        if not keep.all() and keep.sum() >= 3:
            p = p[keep]; changed = True; continue
        a = np.roll(p, 1, 0); b = np.roll(p, -1, 0)
        v1 = p - a; v2 = b - p
        cr = np.abs(v1[:, 0] * v2[:, 1] - v1[:, 1] * v2[:, 0]) / (np.linalg.norm(v1, axis=1) * np.linalg.norm(v2, axis=1) + 1e-9)
        dt = (v1 * v2).sum(1)
        col = (np.degrees(np.arcsin(np.clip(cr, 0, 1))) < min_ang) & (dt > 0)
        if col.any():
            i = int(np.argmax(col)); p = np.delete(p, i, 0); changed = True
    if area2(p) < 0:
        p = p[::-1]
    return p


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def is_convex(p):
    n = len(p)
    return all(_cross(p[i], p[(i + 1) % n], p[(i + 2) % n]) >= -1e-6 for i in range(n))


def ear_clip(p):
    idx = list(range(len(p))); tris = []
    guard = 0
    while len(idx) > 3 and guard < 5000:
        guard += 1
        n = len(idx)
        for k in range(n):
            i0, i1, i2 = idx[(k - 1) % n], idx[k], idx[(k + 1) % n]
            a, b, c = p[i0], p[i1], p[i2]
            if _cross(a, b, c) <= 1e-9:
                continue
            ok = True
            for j in idx:
                if j in (i0, i1, i2):
                    continue
                q = p[j]
                if _cross(a, b, q) >= 0 and _cross(b, c, q) >= 0 and _cross(c, a, q) >= 0:
                    ok = False; break
            if ok:
                tris.append((i0, i1, i2)); idx.pop(k); break
        else:
            break
    if len(idx) == 3:
        tris.append(tuple(idx))
    return tris


def poly_tris(q):
    """Triangles (indices) covering the 2D polygon q exactly once, in q's winding: a fan if it is convex
    (allows collinear vertices), ear clipping if not."""
    q = np.asarray(q, float)
    s = 1.0 if area2(q) >= 0 else -1.0
    qq = q * np.array([1.0, s])                       # CCW for the tests
    if is_convex(qq):
        return [[0, k, k + 1] for k in range(1, len(q) - 1)]
    tris = ear_clip(qq)
    covered = sum(abs(_cross(qq[a], qq[b], qq[c])) for a, b, c in tris) / 2
    if len(tris) != len(q) - 2 or abs(covered - abs(area2(qq))) > 1e-3 * max(abs(area2(qq)), 1):
        return [[0, k, k + 1] for k in range(1, len(q) - 1)]          # should not happen: the usual
    return [list(t) for t in tris]


def convex_parts(p):
    """Hertel-Mehlhorn: triangles merged while the result stays convex. Returns lists of indices."""
    if is_convex(p):
        return [list(range(len(p)))]
    parts = [list(t) for t in ear_clip(p)]
    merged = True
    while merged:
        merged = False
        for a in range(len(parts)):
            for b in range(a + 1, len(parts)):
                A, B = parts[a], parts[b]
                sh = set(A) & set(B)
                if len(sh) != 2:
                    continue
                # join along the shared edge (u, v): A runs u->v, B runs v->u
                for i in range(len(A)):
                    u, v = A[i], A[(i + 1) % len(A)]
                    if {u, v} == sh:
                        break
                else:
                    continue
                j = B.index(v)
                Bseq = [B[(j + k) % len(B)] for k in range(len(B))]      # starts at v ... ends at u
                if Bseq[-1] != u:
                    continue
                M = A[:i + 1] + Bseq[1:-1] + A[i + 1:]
                if is_convex(p[M]):
                    parts[a] = M; parts.pop(b); merged = True; break
            if merged:
                break
    return parts


def cut_parts(p, depth=0):
    """Partition into convex pieces cutting from each reflex vertex along the extension of one of its
    edges (L, U, T footprints... give rectangles, like the real building bays). Returns polygons."""
    n = len(p)
    if is_convex(p) or depth > 12 or n < 4:
        return [p]
    best = None
    for i in range(n):
        a, b, c = p[i - 1], p[i], p[(i + 1) % n]
        if _cross(a, b, c) >= -1e-6:
            continue                                     # not reflex
        for d in ((b - a), (b - c)):
            d = d / (np.linalg.norm(d) + 1e-12)
            for j in range(n):
                if j in (i, (i - 1) % n) or (j + 1) % n == i:
                    continue
                q0, q1 = p[j], p[(j + 1) % n]
                e = q1 - q0
                den = d[0] * e[1] - d[1] * e[0]
                if abs(den) < 1e-9:
                    continue
                w = q0 - b
                t = (w[0] * e[1] - w[1] * e[0]) / den       # along the ray
                s = (w[0] * d[1] - w[1] * d[0]) / den       # along the edge
                if t > 1e-6 and -1e-9 <= s <= 1 + 1e-9 and (best is None or t < best[0]):
                    best = (t, i, j, b + t * d)
    if best is None:
        return [p]
    _, i, j, h = best
    # polygon 1: i .. j, h ; polygon 2: h, j+1 .. i
    idx1 = [(i + k) % n for k in range((j - i) % n + 1)]
    idx2 = [((j + 1) + k) % n for k in range((i - (j + 1)) % n + 1)]
    p1 = np.vstack([p[idx1], h]); p2 = np.vstack([h, p[idx2]])
    out = []
    for q in (p1, p2):
        q = simplify(q, 0.05, 1.0)
        if len(q) >= 3 and abs(area2(q)) > 0.5:
            out += cut_parts(q, depth + 1)
    return out


def clip_halfplane(poly, a, b, c):
    """Part of `poly` with a*x + b*y + c <= 0 (Sutherland-Hodgman)."""
    out = []
    n = len(poly)
    for i in range(n):
        P, Q = poly[i], poly[(i + 1) % n]
        fp, fq = a * P[0] + b * P[1] + c, a * Q[0] + b * Q[1] + c
        if fp <= 0:
            out.append(P)
        if (fp < 0 < fq) or (fq < 0 < fp):
            t = fp / (fp - fq); out.append(P + t * (Q - P))
    return np.array(out) if len(out) >= 3 else None


# ------------------------------------------------------------------------------ building
class Roof:
    """Lower envelope of roof planes: h(p) = h0 + k * (n . p - c) for each edge with a roof plane, and a flat top."""
    def __init__(self, poly, roof_edges, eave, pitch, cap):
        self.planes = []          # (nx, ny, c, k, h0, edge)
        k = np.tan(np.radians(pitch))
        for (a, b) in roof_edges:
            t = (b - a) / np.linalg.norm(b - a); n = np.array([-t[1], t[0]])     # inwards (CCW polygon)
            self.planes.append((n[0], n[1], n @ a, k, eave, (a, t)))
        self.cap = eave + cap
        self.poly = poly

    def h(self, p):
        p = np.atleast_2d(p)
        if not self.planes:                            # flat roof
            return np.full(len(p), self.cap)
        hs = [h0 + k * (p @ np.array([nx, ny]) - c) for nx, ny, c, k, h0, _ in self.planes]
        return np.minimum(np.min(hs, axis=0), self.cap)

    def faces(self):
        """(2D polygon, plane index or -1 for the flat top)."""
        out = []
        allp = [(nx * k, ny * k, h0 - k * c) for nx, ny, c, k, h0, _ in self.planes] + [(0.0, 0.0, self.cap)]
        for i, (ai, bi, ci) in enumerate(allp):
            poly = self.poly.copy()
            for j, (aj, bj, cj) in enumerate(allp):
                if i == j or poly is None:
                    continue
                # h_i - h_j <= 0  (ties: the lower index wins)
                poly = clip_halfplane(poly, ai - aj, bi - bj, ci - cj + (1e-6 if j < i else -1e-6))
            if poly is not None:                       # no repeated points (zero-area slivers)
                keep = np.linalg.norm(poly - np.roll(poly, 1, 0), axis=1) > 0.02
                poly = poly[keep] if keep.sum() >= 3 else None
            if poly is not None and abs(area2(poly)) > 0.05:
                out.append((poly, i if i < len(self.planes) else -1))
        return out

    def profile(self, a, b):
        """Points (t, h) of the roof profile over edge a->b (concave: minimum of lines)."""
        lines = []
        for nx, ny, c, k, h0, _ in self.planes:
            ha = h0 + k * (np.array([nx, ny]) @ a - c); hb = h0 + k * (np.array([nx, ny]) @ b - c)
            lines.append((ha, hb - ha))
        lines.append((self.cap, 0.0))
        ts = {0.0, 1.0}
        for i in range(len(lines)):
            for j in range(i + 1, len(lines)):
                d = lines[i][1] - lines[j][1]
                if abs(d) > 1e-9:
                    t = (lines[j][0] - lines[i][0]) / d
                    if 0 < t < 1:
                        ts.add(float(t))
        ts = sorted(ts)
        return [(t, min(h + s * t for h, s in lines)) for t in ts]


def kind(tg, area):
    b = tg.get("building", "yes")
    if tg.get("lighthouse_house"):
        return "house"
    if b in ("church", "chapel", "cathedral") or tg.get("amenity") == "place_of_worship":
        return "church"
    try:                                               # 3+ storeys (catastro): block of flats even if large
        if float(str(tg.get("building:levels", "0")).split(";")[0]) >= 3 and area >= 30:
            return "house"
    except ValueError:
        pass
    if b in ("garage", "garages", "shed", "hut", "barn", "farm_auxiliary", "roof", "cabin", "stable", "carport") or area < 30:
        return "shed"
    if b in ("industrial", "warehouse", "winery", "commercial", "retail", "agricultural", "manufacture") or area > 600:
        return "industrial"
    return "house"


def building_parts(poly, tg, zfun, rng):
    """Meshes (material, pos, uv, tris) of a building in local coordinates (x east, y north, z)."""
    area = area2(poly)
    kd = kind(tg, area)
    try:
        lv = float(str(tg.get("building:levels", "")).split(";")[0])
    except ValueError:
        lv = None
    if kd == "church":
        wall_h, pitch, mat = 11.0 + rng.uniform(-1, 2), 22.0, "stone"
    elif kd == "shed":
        wall_h, pitch, mat = 2.8 + rng.uniform(0, 0.6), 15.0, rng.choice(["stone_plain", "plaster_plain"])
    elif kd == "industrial":
        wall_h, pitch, mat = 6.5 + rng.uniform(0, 1.5), 12.0, "plaster_plain"
    else:
        lv = lv or (2 if rng.random() < 0.6 else 3 if rng.random() < 0.6 else 1)
        wall_h, pitch = lv * LEVEL_H + 0.4, 18.0 + rng.uniform(0, 6)
        mat = "stone" if rng.random() < 0.55 else "plaster"
    if "height" in tg:
        try:
            wall_h = max(2.5, float(str(tg["height"]).replace("m", "").strip()) - 2.0)
        except ValueError:
            pass
    zs = zfun(poly[:, 0], poly[:, 1])
    if not np.isfinite(zs).all():
        return []
    floor = float(np.median(zs)); base = float(zs.min()) - 0.6
    eave = floor + wall_h
    out = {"walls": [], "roof": []}
    n = len(poly)
    rect = n == 4 and is_convex(poly) and all(
        abs(np.dot(poly[(i + 1) % 4] - poly[i], poly[(i + 2) % 4] - poly[(i + 1) % 4])) <
        0.12 * np.linalg.norm(poly[(i + 1) % 4] - poly[i]) * np.linalg.norm(poly[(i + 2) % 4] - poly[(i + 1) % 4]) for i in range(4))
    pieces = [poly] if rect else cut_parts(poly)
    # outer edges: the ones lying on the original outline
    def on_boundary(a, b):
        m_ = (a + b) / 2
        for i in range(n):
            q0, q1 = poly[i], poly[(i + 1) % n]
            e = q1 - q0; L2 = e @ e
            t = np.clip((m_ - q0) @ e / L2, 0, 1)
            if np.linalg.norm(q0 + t * e - m_) < 0.05 and abs(_cross(q0, q1, a)) < 0.05 * np.sqrt(L2) and abs(_cross(q0, q1, b)) < 0.05 * np.sqrt(L2):
                return True
        return False
    for pp in pieces:
        m = len(pp)
        edges = [(pp[i], pp[(i + 1) % m]) for i in range(m)]
        ext_flag = [on_boundary(a, b) for a, b in edges]
        exterior = [e for e, f in zip(edges, ext_flag) if f]
        if rect:
            L = [np.linalg.norm(poly[(i + 1) % 4] - poly[i]) for i in range(4)]
            long_first = L[0] + L[2] >= L[1] + L[3]
            gable = rng.random() < 0.65 and kd != "industrial"
            roof_e = [e for i, e in enumerate(edges) if not gable or ((i % 2 == 0) == long_first)]
        else:
            roof_e = exterior
        if not roof_e:
            roof_e = exterior or edges
        roof = Roof(pp, roof_e, eave, pitch, cap=min(4.0, 0.25 * np.sqrt(abs(area2(pp))) + 1.5))
        # roof planes
        for fp, pi in roof.faces():
            hz = roof.h(fp)
            if pi >= 0:
                a, t = roof.planes[pi][5]; nin = np.array([-t[1], t[0]])
                u = (fp - a) @ t / ROOF_TEX
                v = ((fp - a) @ nin) / np.cos(np.radians(pitch)) / ROOF_TEX
            else:
                u, v = fp[:, 0] / ROOF_TEX, fp[:, 1] / ROOF_TEX
            P = np.column_stack([fp, hz])
            tris = np.array(poly_tris(fp))
            out["roof"].append((P, np.column_stack([u, v]), tris))
        # walls: outer (up to the roof profile) and inner between parts (double-sided)
        for (a, b), is_ext in zip(edges, ext_flag):
            prof = roof.profile(a, b)
            L = np.linalg.norm(b - a)
            top = [np.r_[a + t * (b - a), h] for t, h in prof]
            pts = [np.r_[a, base], np.r_[b, base]] + top[::-1]
            P = np.array(pts)
            s0 = rng.uniform(0, FACADE)
            uv = np.column_stack([(s0 + np.array([0, L] + [t * L for t, _ in prof][::-1])) / FACADE,
                                  (P[:, 2] - floor) / FACADE])
            # (formerly, with 4 vertices [[0,1,2],[0,1,3]]: two overlapping triangles and a gap at the top, under the eaves)
            tris = np.array(poly_tris(np.column_stack([(P[:, :2] - a) @ ((b - a) / L), P[:, 2]])))
            # outer face: normal outwards (to the right of a->b in a CCW polygon)
            out["walls"].append((P, uv, _orient(P, tris, np.array([(b - a)[1], -(b - a)[0]]))))
            if not is_ext:
                out["walls"].append((P.copy(), uv.copy(), _orient(P, tris, -np.array([(b - a)[1], -(b - a)[0]]))))
    res = [("roof", *x) for x in out["roof"]] + [(mat, *x) for x in out["walls"]]
    if kd == "church":
        res += tower(poly, floor, base, eave, rng)
    return res


def _clip_z(P, zc, keep_below):
    """Part of a flat (vertical) 3D polygon below (or above) height zc."""
    out = []
    n = len(P)
    for i in range(n):
        A, B = P[i], P[(i + 1) % n]
        fa, fb = (A[2] - zc), (B[2] - zc)
        if keep_below:
            fa, fb = -fa, -fb
        if fa >= 0:
            out.append(A)
        if (fa > 0 > fb) or (fb > 0 > fa):
            t = fa / (fa - fb); out.append(A + t * (B - A))
    return np.array(out) if len(out) >= 3 else None


def _wall_piece(P, a, b, s0, floor, out2d, tag):
    """(material, P, uv, tris) of a convex piece of wall over edge a->b (u along, v = height)."""
    L = np.linalg.norm(b - a)
    t = (P[:, :2] - a) @ (b - a) / max(L, 1e-9)
    uv = np.column_stack([(s0 + t) / FACADE, (P[:, 2] - floor) / FACADE])
    tris = poly_tris(np.column_stack([t, P[:, 2]]))
    return (tag, P, uv, _orient(P, tris, out2d))


def building_parts_styled(poly, tg, zfun, rng, isolated, sid=None):
    """Like building_parts but with a style: building type by tags, finish and colour per house, plinth, gabled and
    hipped roofs, single-pitch (garages) and flat roofs with parapet. The style is that of the map (STYLE) or, with
    "auto", that of the house (sid)."""
    S = STYLE if sid is None else AUTO.styles[sid]
    def mat(fam, name, i):
        return f"{'w_' if fam == 'walls' else 'roof_'}{name}_{i}" if sid is None else AUTO.names[sid, fam, name, int(i)]
    area = area2(poly)
    kd = styled_kind(tg, area, isolated, S)
    K = S["kinds"][kd]
    wall = building_styles.pick(rng, K["walls"])
    wmat = mat("walls", wall, rng.integers(len(S["walls"][wall]["colors"])))
    base_f = building_styles.pick(rng, K.get("base", {"none": 1.0}))
    bmat = None if base_f == "none" else mat("walls", base_f, rng.integers(len(S["walls"][base_f]["colors"])))
    roof_f = building_styles.pick(rng, K["roofs"])
    rmat = mat("roofs", roof_f, rng.integers(len(S["roofs"][roof_f]["colors"])))
    shape = tg.get("roof:shape") if tg.get("roof:shape") in ("flat", "gabled", "hipped", "skillion") else None
    shape = {"gabled": "gable"}.get(shape, shape) or building_styles.pick(rng, K["shapes"])
    if shape == "flat":
        rmat = mat("roofs", "flat", 0) if "flat" in S["roofs"] else rmat
    try:
        lv = float(str(tg.get("building:levels", "")).split(";")[0])
    except ValueError:
        lv = None
    if "height" in K and not lv:
        wall_h = rng.uniform(*K["height"])
    else:
        lv = lv or int(rng.choice(K["levels"][0], p=np.array(K["levels"][1]) / sum(K["levels"][1])))
        wall_h = lv * LEVEL_H + 0.4
    if "height" in tg:
        try:
            wall_h = max(2.5, float(str(tg["height"]).replace("m", "").strip()) - 2.0)
        except ValueError:
            pass
    pitch = rng.uniform(*K["pitch"])
    zs = zfun(poly[:, 0], poly[:, 1])
    if not np.isfinite(zs).all():
        return []
    floor = float(np.median(zs)); base = float(zs.min()) - 0.6
    eave = floor + wall_h
    plinth = floor + float(S.get("plinth", 1.0))
    out = []
    n = len(poly)
    rect = n == 4 and is_convex(poly) and all(
        abs(np.dot(poly[(i + 1) % 4] - poly[i], poly[(i + 2) % 4] - poly[(i + 1) % 4])) <
        0.12 * np.linalg.norm(poly[(i + 1) % 4] - poly[i]) * np.linalg.norm(poly[(i + 2) % 4] - poly[(i + 1) % 4]) for i in range(4))
    pieces = [poly] if rect else cut_parts(poly)

    def on_boundary(a, b):
        m_ = (a + b) / 2
        for i in range(n):
            q0, q1 = poly[i], poly[(i + 1) % n]
            e = q1 - q0; L2 = e @ e
            t = np.clip((m_ - q0) @ e / L2, 0, 1)
            if np.linalg.norm(q0 + t * e - m_) < 0.05 and abs(_cross(q0, q1, a)) < 0.05 * np.sqrt(L2) and abs(_cross(q0, q1, b)) < 0.05 * np.sqrt(L2):
                return True
        return False
    parapet = float(S.get("parapet", 0.6)) if shape == "flat" else 0.0
    storeys = max(1, int((wall_h + 1e-6) / LEVEL_H)) if S.get("storeys") else 0
    windows = S["walls"][wall].get("windows")
    blank = BLANK.get(windows, BLANK_DEF) if storeys and windows else None

    def facade(P, a, b, s0, sd):                       # the wall (not the base finish) of one side of an edge
        if not storeys:
            out.append(_wall_piece(P, a, b, s0, floor, sd, wmat))
            return

        def band(z0, z1, foot):                        # the part between z0 and z1, the texture's foot at height `foot`
            Q = P if z0 is None else _clip_z(P, z0, False)
            if Q is not None and z1 is not None:
                Q = _clip_z(Q, z1, True)
            if Q is not None and np.ptp(Q[:, 2]) > 1e-3:
                out.append(_wall_piece(Q, a, b, s0, foot, sd, wmat))
        top = floor + storeys * LEVEL_H
        band(None, floor + LEVEL_H, floor)             # ground floor: the lower row
        for k in range(1, storeys):                    # the others: the upper row
            band(floor + k * LEVEL_H, floor + (k + 1) * LEVEL_H, floor + (k - 1) * LEVEL_H)
        if blank is None:
            band(top, None, floor)
            return
        z, step = top, blank[1] - blank[0]
        while z < P[:, 2].max() - 1e-3:
            band(z, z + step, z - blank[0])
            z += step
    def ridge(q):                                      # tallest roof over the eaves (steep styles need more)
        return min(S.get("roof_max", 4.0), S.get("roof_rise", 0.25) * np.sqrt(abs(area2(q))) + 1.5)
    for pp in pieces:
        m = len(pp)
        edges = [(pp[i], pp[(i + 1) % m]) for i in range(m)]
        ext_flag = [on_boundary(a, b) for a, b in edges]
        exterior = [e for e, f in zip(edges, ext_flag) if f]
        Ls = [np.linalg.norm(b - a) for a, b in edges]
        if shape == "flat":
            roof_e, cap = [], 0.0
        elif shape == "skillion":                      # single pitch: rises from the longest outer edge
            ext_i = [i for i, f in enumerate(ext_flag) if f] or list(range(m))
            roof_e, cap = [edges[max(ext_i, key=lambda i: Ls[i])]], 50.0
        elif rect and shape == "gable":
            long_first = Ls[0] + Ls[2] >= Ls[1] + Ls[3]
            roof_e = [e for i, e in enumerate(edges) if (i % 2 == 0) == long_first]
            cap = ridge(pp)
        else:
            roof_e = exterior or edges
            cap = ridge(pp)
        roof = Roof(pp, roof_e, eave, pitch, cap=cap)
        for fp, pi in roof.faces():
            hz = roof.h(fp)
            if pi >= 0:
                a, t = roof.planes[pi][5]; nin = np.array([-t[1], t[0]])
                u = (fp - a) @ t / ROOF_TEX
                v = ((fp - a) @ nin) / np.cos(np.radians(pitch)) / ROOF_TEX
            else:
                u, v = fp[:, 0] / ROOF_TEX, fp[:, 1] / ROOF_TEX
            P = np.column_stack([fp, hz])
            out.append((rmat, P, np.column_stack([u, v]), np.array(poly_tris(fp))))
        for (a, b), is_ext in zip(edges, ext_flag):
            prof = roof.profile(a, b)
            top = [np.r_[a + t * (b - a), h + (parapet if is_ext else 0.0)] for t, h in prof]
            P = np.array([np.r_[a, base], np.r_[b, base]] + top[::-1])
            s0 = rng.uniform(0, FACADE)
            nrm = np.array([(b - a)[1], -(b - a)[0]])
            sides = [nrm] if is_ext else [nrm, -nrm]
            if parapet and is_ext:                      # inner face of the parapet (seen from above)
                Q = np.array([np.r_[a, eave], np.r_[b, eave], np.r_[b, eave + parapet], np.r_[a, eave + parapet]])
                out.append(_wall_piece(Q, a, b, s0, eave - blank[0] if blank else floor, -nrm, wmat))
            for sd in sides:
                if bmat and plinth < eave:
                    lo, hi = _clip_z(P, plinth, True), _clip_z(P, plinth, False)
                    if lo is not None:
                        out.append(_wall_piece(lo, a, b, s0, floor, sd, bmat))
                    if hi is not None:
                        facade(hi, a, b, s0, sd)
                else:
                    facade(P, a, b, s0, sd)
    if kd == "church":
        tw = mat("walls", K.get("tower", wall), 0)
        out += [((tw if m_ == "stone_plain" else rmat), P, uv, t) for m_, P, uv, t in tower(poly, floor, base, eave, rng)]
    return out


def _orient(P, tris, out2d):
    """Turns the triangles so their normal faces `out2d` (x, y)."""
    tris = np.array(tris)
    a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    nrm = np.cross(b - a, c - a)
    flip = nrm[:, 0] * out2d[0] + nrm[:, 1] * out2d[1] < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return tris


def tower(poly, floor, base, eave, rng):
    """Ashlar bell tower at the west end of the church's long axis, with a tiled spire."""
    c = poly.mean(0)
    w, v = np.linalg.eigh((poly - c).T @ (poly - c))
    ax = v[:, 1]
    if ax[0] > 0:
        ax = -ax                                         # westwards
    ext = ((poly - c) @ ax).max()
    side = 5.5
    tc = c + ax * (ext - side / 2 - 0.3)
    perp = np.array([-ax[1], ax[0]])
    sq = np.array([tc + ax * dx * side / 2 + perp * dy * side / 2 for dx, dy in ((1, 1), (-1, 1), (-1, -1), (1, -1))])
    if area2(sq) < 0:
        sq = sq[::-1]
    top = eave + 11.0 + rng.uniform(0, 4)
    res = []
    for i in range(4):
        a, b = sq[i], sq[(i + 1) % 4]
        P = np.array([np.r_[a, base], np.r_[b, base], np.r_[b, top], np.r_[a, top]])
        uv = np.array([[0, (base - floor) / FACADE], [side / FACADE, (base - floor) / FACADE],
                       [side / FACADE, (top - floor) / FACADE], [0, (top - floor) / FACADE]])
        res.append(("stone_plain", P, uv, _orient(P, [[0, 1, 2], [0, 2, 3]], np.array([(b - a)[1], -(b - a)[0]]))))
    apex = np.r_[tc, top + 4.5]
    for i in range(4):
        a, b = sq[i], sq[(i + 1) % 4]
        P = np.array([np.r_[a, top], np.r_[b, top], apex])
        uv = np.array([[0, 0], [side / ROOF_TEX, 0], [side / 2 / ROOF_TEX, 5.0 / ROOF_TEX]])
        res.append(("roof", P, uv, _orient(P, [[0, 1, 2]], np.array([(b - a)[1], -(b - a)[0]]))))
    # cornice/bells: dark band (belfry openings) as a darker stone wall
    return res


# lighthouse materials (flat colours): walls "lh_*" have collision, "roof_lh" (the dome) is only visual
_LH_COLOURS = {"white": (0.93, 0.93, 0.90), "red": (0.68, 0.13, 0.10), "black": (0.10, 0.10, 0.10),
               "grey": (0.55, 0.55, 0.54), "gray": (0.55, 0.55, 0.54), "green": (0.16, 0.38, 0.22),
               "blue": (0.15, 0.28, 0.55), "yellow": (0.90, 0.72, 0.15), "orange": (0.88, 0.45, 0.10),
               "brown": (0.45, 0.28, 0.18)}


def _lh_colours(tags):
    """Colour names of the tower (lighthouse:colour or colour, e.g. "red;white" or "#c00000"); white if not tagged."""
    out = []
    for c in str(tags.get("lighthouse:colour") or tags.get("colour") or "").lower().replace("/", ";").replace(
            ",", ";").split(";"):
        c = c.strip()
        if c in _LH_COLOURS or (len(c) == 7 and c[0] == "#" and all(h in "0123456789abcdef" for h in c[1:])):
            out.append(c.lstrip("#"))
    return out or ["white"]


def _lh_texture(name):
    rng = np.random.default_rng(sum(map(ord, name)))
    key = name.split("_", 1)[1] if name != "roof_lh" else "dome"
    col = {"glass": (0.22, 0.30, 0.36), "metal": (0.13, 0.13, 0.14), "dome": (0.20, 0.21, 0.23)}.get(key) \
        or _LH_COLOURS.get(key) or tuple(int(key[i:i + 2], 16) / 255 for i in (0, 2, 4))
    size = 256
    n = gaussian_filter(rng.random((size, size)).astype(np.float32), 6, mode="wrap")
    img = np.ones((size, size, 3), np.float32) * np.array(col, np.float32) * (0.94 + 0.12 * (n - n.min()) / np.ptp(n))[..., None]
    if key == "glass":                                   # glazing bars of the lantern
        img[:, ::64] = img[:, 1::64] = img[:, 2::64] = 0.12
        img[::128] = img[1::128] = img[2::128] = 0.12
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def _lh_quad(mat, pts, out):
    """Quad (a, b, c, d around) facing `out` (x, y, z)."""
    P = np.array(pts, float)
    tris = np.array([[0, 1, 2], [0, 2, 3]])
    n = np.cross(P[1] - P[0], P[2] - P[0]) + np.cross(P[2] - P[0], P[3] - P[0])
    if n @ np.asarray(out, float) < 0:
        tris = tris[:, [0, 2, 1]]
    uv = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float)
    return (mat, P, uv, tris)


def _lh_ring(mat, c, r0, z0, r1, z1, n=16, up=1.0):
    """Side of a frustum (radius r0 at z0, r1 at z1) as n flat faces; with z0 == z1, a flat ring facing `up`."""
    res = []
    for i in range(n):
        a0, a1 = 2 * np.pi * i / n, 2 * np.pi * (i + 1) / n
        d0, d1 = np.array((np.cos(a0), np.sin(a0))), np.array((np.cos(a1), np.sin(a1)))
        am = (a0 + a1) / 2
        out = (np.cos(am), np.sin(am), (r0 - r1) / max(z1 - z0, 1e-6)) if z1 > z0 else (0, 0, up)
        res.append(_lh_quad(mat, [np.r_[c + r0 * d0, z0], np.r_[c + r0 * d1, z0],
                                  np.r_[c + r1 * d1, z1], np.r_[c + r1 * d0, z1]], out))
    return res


def lighthouse(c, tags, zfun):
    """Invented lighthouse at c: three tapering bodies with cornices (white, one colour, or bands of the two tagged),
    a balcony with a railing and a glazed lantern with a dome."""
    h, r = _lighthouse_size(tags)
    a = np.linspace(0, 2 * np.pi, 12, endpoint=False)
    zs = zfun(c[0] + r * np.cos(a), c[1] + r * np.sin(a))
    if not np.isfinite(zs).all():
        return []
    floor = float(np.median(zs)); base = float(zs.min()) - 0.6
    cols = [f"lh_{k}" for k in _lh_colours(tags)]
    if _minor_light(tags):
        return _minor_tower(c, r, floor, base, cols)
    top = floor + h - 3.2                              # balcony: the lantern takes the last 3.2 m
    res, tier = [], (top - floor) / 3
    bands = 2 if len(cols) > 1 else 1
    radii = [(1.00, 0.93), (0.86, 0.80), (0.73, 0.68)]
    for i, (k0, k1) in enumerate(radii):
        z0, z1 = floor + i * tier, floor + (i + 1) * tier
        for j in range(bands):
            f0, f1 = j / bands, (j + 1) / bands
            res += _lh_ring(cols[(i * bands + j) % len(cols)], c, r * (k0 + (k1 - k0) * f0),
                            z0 + (z1 - z0) * f0 if i or j else base, r * (k0 + (k1 - k0) * f1), z0 + (z1 - z0) * f1)
        if i < 2:                                      # cornice between bodies
            rc, rn = r * k1 + 0.18, r * radii[i + 1][0]
            res += _lh_ring("lh_white", c, r * k1, z1, rc, z1, up=-1) + _lh_ring("lh_white", c, rc, z1 - 0.01, rc, z1 + 0.18)
            res += _lh_ring("lh_white", c, rc, z1 + 0.18, rn, z1 + 0.18)
    rt = r * radii[-1][1]
    rb = rt + 0.8
    res += _lh_ring("lh_metal", c, rt, top, rb, top, up=-1) + _lh_ring("lh_metal", c, rb, top, rb, top + 0.2)
    res += _lh_ring("lh_metal", c, rb, top + 0.2, 0.02, top + 0.2)
    deck, rr = top + 0.2, rb - 0.08
    for i in range(16):                                # railing posts
        ang = 2 * np.pi * i / 16
        res += _lh_ring("lh_metal", c + rr * np.array((np.cos(ang), np.sin(ang))), 0.03, deck, 0.03, deck + 1.0, n=4)
    res += _lh_ring("lh_metal", c, rr, deck + 0.95, rr, deck + 1.03)
    res += _lh_ring("lh_metal", c, rr - 0.05, deck + 0.95, rr - 0.05, deck + 1.03)
    res += _lh_ring("lh_metal", c, rr - 0.05, deck + 1.03, rr, deck + 1.03)
    rl = max(rt * 0.72, 0.9)
    res += _lh_ring("lh_white", c, rl + 0.1, deck, rl + 0.1, deck + 0.4) + _lh_ring("lh_white", c, rl + 0.1, deck + 0.4, rl, deck + 0.4)
    res += _lh_ring("lh_glass", c, rl, deck + 0.4, rl, deck + 2.1, n=12)
    z = deck + 2.1
    res += _lh_ring("lh_metal", c, rl, z, rl + 0.25, z, n=12, up=-1) + _lh_ring("lh_metal", c, rl + 0.25, z, rl + 0.25, z + 0.12, n=12)
    for r0, z0, r1, z1 in ((rl + 0.25, 0.12, rl * 0.78, 0.55), (rl * 0.78, 0.55, rl * 0.35, 0.85), (rl * 0.35, 0.85, 0.08, 0.95)):
        res += _lh_ring("roof_lh", c, r0, z + z0, r1, z + z1, n=12)
    res += _lh_ring("lh_metal", c, 0.08, z + 0.95, 0.03, z + 1.5, n=6)
    # door at the foot (south side)
    y = -(r * 0.995 + 0.03)
    res.append(_lh_quad("lh_metal", [np.r_[c + (-0.5, y), floor], np.r_[c + (0.5, y), floor],
                                     np.r_[c + (0.5, y), floor + 2.1], np.r_[c + (-0.5, y), floor + 2.1]], (0, -1, 0)))
    return res


def _minor_tower(c, r, floor, base, cols):
    """Harbour light of about 5 m: a single body (bands if two colours), a small deck, a lantern and its dome."""
    res, top = [], floor + 3.7
    bands = 3 if len(cols) > 1 else 1
    for j in range(bands):
        f0, f1 = j / bands, (j + 1) / bands
        res += _lh_ring(cols[j % len(cols)], c, r * (1 - 0.2 * f0), floor + 3.7 * f0 if j else base,
                        r * (1 - 0.2 * f1), floor + 3.7 * f1, n=12)
    rd = r * 0.8 + 0.2
    res += _lh_ring("lh_metal", c, r * 0.8, top, rd, top, n=12, up=-1) + _lh_ring("lh_metal", c, rd, top, rd, top + 0.1, n=12)
    res += _lh_ring("lh_metal", c, rd, top + 0.1, 0.02, top + 0.1, n=12)
    res += _lh_ring("lh_glass", c, 0.38, top + 0.1, 0.38, top + 0.8, n=8)
    res += _lh_ring("lh_metal", c, 0.38, top + 0.8, 0.5, top + 0.8, n=8, up=-1)
    res += _lh_ring("roof_lh", c, 0.5, top + 0.8, 0.3, top + 1.1, n=8) + _lh_ring("roof_lh", c, 0.3, top + 1.1, 0.03, top + 1.3, n=8)
    return res


def house_styles(blds):
    """With "auto", the style of each footprint of load_buildings(): that of the region at its centre, mixed near the
    borders. What decides there is its position (the building reference in the Catastro, so that the parts of a
    building stay together), not the order."""
    if not blds:
        return []
    c = np.array([p.mean(0) for p, _ in blds]) + (WIN["x0"], WIN["y0"])
    lon, lat = _M.to_utm().transform(c[:, 0], c[:, 1], direction="INVERSE")
    keys = [tg.get("catastro") or f"{x:.0f} {y:.0f}" for (x, y), (_, tg) in zip(c, blds)]
    return building_regions.pick(lat, lon, keys)


def drawn_buildings(blds, worship, lighthouses, road_xy, road_hw, skip=None):
    """The footprints of load_buildings() that are built as houses: ([(index in blds, simplified ring, tags)], how many
    are dropped for standing on the road). skip(ring): True for those that something else draws (fuel.py). Also used by houses.py (what stands by each road)."""
    from scipy.spatial import cKDTree
    tree = cKDTree(road_xy)
    out, dropped = [], 0
    for bi, (poly, tg) in enumerate(blds):
        if poly[:, 0].max() < -50 or poly[:, 0].min() > WIN["w"] + 50 or poly[:, 1].max() < -50 or poly[:, 1].min() > WIN["h"] + 50:
            continue
        if corridor.ON and tree.query(poly)[0].min() > max(corridor.DETAIL, float(getattr(_M.C, "BUILDINGS_MAX_DIST", 0))):
            continue                                   # corridor mode: nothing in the far background (BUILDINGS_MAX_DIST extends it)
        p = simplify(poly)
        if len(p) < 3 or abs(area2(p)) < 6 or (skip is not None and skip(p)):
            continue
        # off the carriageway: a building standing on the road (OSM offset) is discarded
        dense = np.vstack([p[i] + np.linspace(0, 1, 8)[:, None] * (p[(i + 1) % len(p)] - p[i]) for i in range(len(p))])
        d, ii = tree.query(np.vstack([dense, p.mean(0)]))
        if (d < road_hw[ii] + 1.2).any():
            dropped += 1
            continue
        if lighthouses:
            tg = lighthouse_tags(p, tg, lighthouses)
            if building_styles.is_lighthouse(tg):          # the tower is built on its own (lighthouse())
                continue
        if len(worship) and tg.get("building") not in ("church", "chapel"):
            from matplotlib.path import Path as MPath
            if MPath(p).contains_points(worship).any() and abs(area2(p)) > 80:
                tg = dict(tg, building="church")
        out.append((bi, p, tg))
    return out, dropped


def styled_kind(tg, area, isolated, S):
    """Building type with a style S: that of building_styles.kind_of, and a large building=yes is what S says."""
    kd = building_styles.kind_of(tg, area, isolated)
    if kd == "industrial" and tg.get("building", "yes") == "yes":
        kd = S.get("big_yes", kd)
    return kd


def detached_test(blds):
    """Function (index in blds) -> no other footprint within 3 m of it."""
    from scipy.spatial import cKDTree
    if not blds:
        return lambda bi: True
    vid = np.concatenate([np.full(len(p_), i) for i, (p_, _) in enumerate(blds)])
    vtree = cKDTree(np.vstack([p_ for p_, _ in blds]))
    return lambda bi: {int(vid[j]) for q in blds[bi][0] for j in vtree.query_ball_point(q, 3.0)} <= {bi}


def village_meshes(zfun, road_xy, road_hw, skip=None):
    """List of (material, unconverted KN5 pos (x east, y north, z), uv, tris) grouped by tile. skip: that of drawn_buildings()."""
    from scipy.spatial import cKDTree
    blds, worship = load_buildings()
    rng = np.random.default_rng(7)
    tree = cKDTree(road_xy)
    parts, nb = [], 0
    lighthouses = load_lighthouses()
    sids = house_styles(blds) if AUTO else [None] * len(blds)
    per_style = defaultdict(int)
    if STYLE is not None or AUTO:
        detached = detached_test(blds)                 # detached houses: no other within 3 m
    built, dropped = drawn_buildings(blds, worship, lighthouses, road_xy, road_hw, skip)
    for bi, p, tg in built:
        try:
            if STYLE is None and not AUTO:
                parts += building_parts(p, tg, zfun, rng)
            else:
                got = building_parts_styled(p, tg, zfun, rng, isolated=detached(bi), sid=sids[bi])
                parts += got
                if AUTO and got:
                    per_style[sids[bi]] += 1
            nb += 1
        except Exception:
            continue
    nl = 0
    for lh in lighthouses:
        c = lh["xy"]
        if not (-50 <= c[0] <= WIN["w"] + 50 and -50 <= c[1] <= WIN["h"] + 50):
            continue
        d, i = tree.query(c)
        if corridor.ON and d > max(corridor.DETAIL, float(getattr(_M.C, "BUILDINGS_MAX_DIST", 0))):
            continue
        if d < road_hw[i] + _lighthouse_size(lh["tags"])[1]:
            dropped += 1
            continue
        got = lighthouse(c, lh["tags"], zfun)
        parts += got
        nl += bool(got)
    if per_style:
        print(f"villages: {sum(per_style.values())} buildings by style — " + ", ".join(f"{k} {v}" for k, v in sorted(per_style.items(), key=lambda q: -q[1])))
    if nl:
        print(f"lighthouses: {nl}")
    return parts, nb + nl, dropped


# ------------------------------------------------------------------------------ textures
def _grain(name, size):
    f = next((CC0 / name).glob("*_Color.jpg"))
    a = np.asarray(Image.open(f).convert("L").resize((size, size), Image.LANCZOS)).astype(np.float32) / 255
    return a / a.mean()


def tex_stone(windows=True, seed=1, size=1024):
    """Golden sandstone ashlar (6 x 6 m), courses of 0.35-0.45 m; with windows with wooden shutters."""
    rng = np.random.default_rng(seed)
    px = size / FACADE
    img = np.zeros((size, size, 3), np.float32)
    grain = _grain("Rock058", size)
    y = 0
    base = np.array((0.70, 0.58, 0.42))
    while y < size:
        hh = int(rng.uniform(0.33, 0.46) * px)
        x = int(-rng.uniform(0, 0.6) * px)
        while x < size:
            ww = int(rng.uniform(0.45, 0.95) * px)
            col = base * (0.82 + 0.3 * rng.random()) * np.array([1, 0.98 + 0.05 * rng.random(), 0.95 + 0.1 * rng.random()])
            x0, x1 = max(x, 0), min(x + ww, size); y0, y1 = y, min(y + hh, size)
            img[y0:y1, x0:x1] = col
            # joint
            img[y0:y1, x0:min(x0 + 3, x1)] *= 0.62
            x += ww
        img[y:min(y + 3, size)] *= 0.62
        y += hh
    img *= grain[..., None] ** 0.45
    img = gaussian_filter(img, (0.7, 0.7, 0))
    if windows:
        _windows(img, px, rng, shutter=(0.30, 0.20, 0.12))
    return np.flipud(np.clip(img, 0, 1))      # v = 0 at the bottom


def tex_plaster(windows=True, seed=2, size=1024):
    rng = np.random.default_rng(seed)
    px = size / FACADE
    g = _grain("Plaster001", size)
    tint = np.array((0.86, 0.80, 0.68))
    img = np.ones((size, size, 3), np.float32) * tint * (g[..., None] ** 1.3)
    stain = gaussian_filter(rng.random((size, size)), 40)
    stain = (stain - stain.min()) / (stain.max() - stain.min())
    img *= (0.88 + 0.16 * stain)[..., None]
    # stone plinth at the base (not the first 0.8 m of each 3 m storey; only the bottom one: v near 0 is at the top here)
    if windows:
        _windows(img, px, rng, shutter=(0.20, 0.28, 0.20))
    return np.flipud(np.clip(img, 0, 1))


def _windows(img, px, rng, shutter):
    """Windows (2 per storey, every 3 m) with frame, dark glass and shutters; the ground floor with a door."""
    size = img.shape[0]
    for storey in range(2):
        for k in range(2):
            cx = (k * 3.0 + 1.5) * px
            if storey == 0 and k == 0:
                w, h, y0 = 1.1 * px, 2.2 * px, 0.0          # door
            else:
                w, h, y0 = 0.9 * px, 1.25 * px, (storey * 3.0 + 1.0) * px
            # image rows: 0 at the top -> convert height from the bottom
            r1 = int(size - y0); r0 = int(size - y0 - h)
            c0, c1 = int(cx - w / 2), int(cx + w / 2)
            img[r0 - 6:r1, c0 - 6:c1 + 6] = (0.80, 0.74, 0.62)                        # stone surround
            img[r0:r1, c0:c1] = (0.06, 0.07, 0.08) if not (storey == 0 and k == 0) else np.array(shutter) * 0.8
            if not (storey == 0 and k == 0):
                img[r0:r1, c0 - int(0.45 * px):c0 - 6] = shutter
                img[r0:r1, c1 + 6:c1 + int(0.45 * px)] = shutter
                img[r0:r1, c0 - int(0.45 * px):c0 - 6] *= (0.85 + 0.15 * (np.arange(r1 - r0) % 9 < 6))[:, None, None]
                img[r0:r1, c1 + 6:c1 + int(0.45 * px)] *= (0.85 + 0.15 * (np.arange(r1 - r0) % 9 < 6))[:, None, None]
            img[r1 - 8:r1 + 4, c0 - 12:c1 + 12] = (0.72, 0.66, 0.55)                    # sill


def tex_roof(seed=3, size=512):
    """Spanish clay tile (2 x 2 m): alternating channels and covers of ~0.2 m, courses of 0.4 m, aged clay tones."""
    rng = np.random.default_rng(seed)
    px = size / ROOF_TEX
    x = np.arange(size) / px; y = np.arange(size) / px
    X, Y = np.meshgrid(x, y)
    col_w = 0.2
    ci = np.floor(X / col_w).astype(int)
    fx = (X / col_w) % 1
    cover = ci % 2 == 0                                    # cover (convex) / channel (concave)
    prof = np.where(cover, np.sin(np.pi * fx), 0.55 + 0.45 * np.cos(np.pi * (2 * fx - 1)) * 0 + 0.3 * (1 - np.sin(np.pi * fx)))
    row_l = 0.4
    off = np.where(cover, 0.0, 0.2)
    ry = ((Y + off) / row_l) % 1
    rid = np.floor((Y + off) / row_l).astype(int)
    lap = np.clip(1 - ry / 0.12, 0, 1) * 0.35               # shadow of the course overlap
    tile_id = (ci * 131 + rid * 17) % 997
    rnd = np.random.default_rng(seed).random(1000)[tile_id]
    base = np.stack([0.66 - 0.12 * rnd, 0.40 - 0.08 * rnd, 0.27 - 0.06 * rnd], -1)
    lichen = gaussian_filter(rng.random((size, size)), 6) > 0.53
    base = np.where(lichen[..., None], base * 0.7 + np.array((0.55, 0.52, 0.38)) * 0.3, base)
    shade = (0.62 + 0.45 * prof) * (1 - lap)
    img = base * shade[..., None] * _grain("Plaster001", size)[..., None] ** 0.5
    return np.flipud(np.clip(img, 0, 1))


def textures(used=None):
    """dict name -> uint8 RGB image (with BUILDING_STYLE, only those of the materials in `used`)."""
    extra = {n: _lh_texture(n) for n in sorted(used or ()) if n == "roof_lh" or n.startswith("lh_")}
    if AUTO:
        return {**AUTO.textures(AUTO.finish if used is None else used), **extra}
    if STYLE is not None:
        return {**building_styles.textures(STYLE, used), **extra}
    to8 = lambda a: (np.clip(a, 0, 1) * 255).astype(np.uint8)
    return {"stone": to8(tex_stone(True)), "plaster": to8(tex_plaster(True)),
            "stone_plain": to8(tex_stone(False, seed=4)), "plaster_plain": to8(tex_plaster(False, seed=5)),
            "roof": to8(tex_roof()), **extra}


if __name__ == "__main__":
    out = _M.BUILD / "villages"; out.mkdir(parents=True, exist_ok=True)
    t = textures()
    strip = np.hstack([np.asarray(Image.fromarray(v).resize((256, 256))) for v in t.values()])
    Image.fromarray(strip).save(out / "textures_preview.png")
    if OSM_B.exists() and OSM_B.read_bytes()[:1] == b"{":
        b, w = load_buildings()
        print(f"OSM buildings: {len(b)}; places of worship: {len(w)}")
