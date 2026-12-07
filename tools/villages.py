"""F4 · Pueblos: casas de piedra y revoco con tejado de teja árabe sobre las huellas de edificios de OSM,
e iglesias con torre.

Datos: data/raw/osm/buildings.json (Overpass, building=* y place_of_worship en la ventana B2).
Tejados: a dos aguas en plantas rectangulares (o a cuatro), y en el resto envolvente de faldones por
partes convexas (descomposición de Hertel-Mehlhorn). Muros con colisión.
Lo usa tools/build_track.py (village_meshes, textures).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer
from scipy.ndimage import gaussian_filter

import building_styles
import corridor
import mapcfg as _M

ROOT = Path(__file__).resolve().parents[1]
OSM_B = _M.OSM_BUILDINGS
CC0 = _M.CC0
NET = _M.network()
WIN = NET["window"]

LEVEL_H = 3.0
FACADE = 6.0               # m que cubre la textura de fachada (2 plantas, ventanas cada 3 m)
ROOF_TEX = 2.0             # m por repetición de la teja
TILE = 250.0
# estilo de los edificios (config BUILDING_STYLE, ver building_styles.py); None = el de siempre
STYLE = building_styles.style(getattr(_M.C, "BUILDING_STYLE", None))


# ------------------------------------------------------------------------------ datos
def load_buildings():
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


def footprint_mask(margin=1.5, res=1.0):
    """Función (x, y) locales -> True dentro de una huella de edificio (+ margin m): para quitar los árboles que
    caen dentro de las casas (la copa de la ortofoto no sabe de tejados)."""
    from PIL import ImageDraw
    blds, _ = load_buildings()
    W, H = int(WIN["w"] / res), int(WIN["h"] / res)
    im = Image.new("1", (W, H), 0); dr = ImageDraw.Draw(im)
    for poly, _tg in blds:
        if len(poly) < 3:
            continue
        c = poly.mean(0); d = poly - c
        grow = poly + d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-6) * margin
        dr.polygon([(x / res, (WIN["h"] - y) / res) for x, y in grow], fill=1)
    mask = np.asarray(im, bool)
    def f(x, y):
        c = (np.asarray(x) / res).astype(int); r = ((WIN["h"] - np.asarray(y)) / res).astype(int)
        ok = (c >= 0) & (c < W) & (r >= 0) & (r < H)
        out = np.zeros(np.shape(x), bool)
        out[ok] = mask[r[ok], c[ok]]
        return out
    return f


_CAT_USE = {"1_residential": "house", "2_agriculture": "agricultural", "3_industrial": "industrial",
            "ancillary": "shed"}                     # catastro foral de Álava: anejos (garajes, txokos, cuadras)


def load_catastro(osm, loc):
    """Partes de edificio del Catastro (tools/fetch_catastro.py) a menos de BUILDINGS_MAX_DIST m de las vías, con
    sus plantas reales; de OSM, las iglesias (para marcar la parte que las contiene) y los edificios que el
    Catastro no tiene. Mismo formato que load_buildings: ([(anillo local, etiquetas)], puntos de culto)."""
    from matplotlib.path import Path as MPath
    from scipy.spatial import cKDTree
    maxd = float(getattr(_M.C, "BUILDINGS_MAX_DIST", 200.0))
    road = cKDTree(np.vstack([np.array(s["pts"]) for s in NET["strokes"]]))
    off = np.array([WIN["x0"], WIN["y0"]])
    # zonas con catastro completo (CATASTRO_AREAS): todo el catastro, a cualquier distancia, y nada de OSM salvo para
    # marcar iglesias
    areas = [(a[0] - off[0], a[1] - off[1], a[2] - off[0], a[3] - off[1]) for a in getattr(_M.C, "CATASTRO_AREAS", None) or []]
    def in_area(q):
        return any(a[0] <= q[0] <= a[2] and a[1] <= q[1] <= a[3] for a in areas)
    out = []
    for p in json.loads((_M.DATA / "catastro" / "buildings.json").read_text(encoding="utf-8")):
        if p["floors"] == 0:                         # bajo rasante, porches, pérgolas
            continue
        tg = {"building": _CAT_USE.get(p["use"], "yes"), "catastro": p["building"]}
        if p["floors"]:
            tg["building:levels"] = str(p["floors"])
        for r in p["rings"]:
            r = np.array(r) - off
            if len(r) >= 4 and (road.query(r)[0].min() <= maxd or in_area(r.mean(0))):   # a 2-3 manzanas de la carretera
                out.append((r[:-1] if np.allclose(r[0], r[-1]) else r, tg))
    paths = [MPath(r) for r, _ in out]
    cents = np.array([r.mean(0) for r, _ in out]).reshape(-1, 2)
    ctree = cKDTree(cents) if len(cents) else None
    def covered(q):
        """Índice de la parte del Catastro que contiene el punto q (local), o None."""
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
                if church:                            # la iglesia de OSM marca la parte del Catastro que la contiene
                    out[j] = (out[j][0], dict(out[j][1], building="church"))
                continue
            # huella de OSM desplazada unos metros respecto a la del Catastro: es la misma casa, no se duplica
            if in_area(r.mean(0)) or (ctree is not None and ctree.query_ball_point(r.mean(0), 10.0)):
                continue
            if tg.get("building") in ("ruins", "construction", "no"):
                continue
            out.append((r[:-1] if np.allclose(r[0], r[-1]) else r, tg)); extra += 1
    print(f"edificios: {len(out) - extra} partes del Catastro a <= {maxd:.0f} m de las vías + {extra} de OSM")
    return out, np.array(worship).reshape(-1, 2)


# ------------------------------------------------------------------------------ geometría 2D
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
    """Triángulos (índices) que cubren el polígono 2D q una sola vez, en el sentido de q: abanico si es convexo
    (admite vértices alineados), recorte de orejas si no."""
    q = np.asarray(q, float)
    s = 1.0 if area2(q) >= 0 else -1.0
    qq = q * np.array([1.0, s])                       # CCW para las pruebas
    if is_convex(qq):
        return [[0, k, k + 1] for k in range(1, len(q) - 1)]
    tris = ear_clip(qq)
    covered = sum(abs(_cross(qq[a], qq[b], qq[c])) for a, b, c in tris) / 2
    if len(tris) != len(q) - 2 or abs(covered - abs(area2(qq))) > 1e-3 * max(abs(area2(qq)), 1):
        return [[0, k, k + 1] for k in range(1, len(q) - 1)]          # no debería pasar: lo de siempre
    return [list(t) for t in tris]


def convex_parts(p):
    """Hertel-Mehlhorn: triángulos fusionados mientras el resultado siga convexo. Devuelve listas de índices."""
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
                # unir por la arista compartida (u, v): A recorre u->v, B recorre v->u
                for i in range(len(A)):
                    u, v = A[i], A[(i + 1) % len(A)]
                    if {u, v} == sh:
                        break
                else:
                    continue
                j = B.index(v)
                Bseq = [B[(j + k) % len(B)] for k in range(len(B))]      # empieza en v ... termina en u
                if Bseq[-1] != u:
                    continue
                M = A[:i + 1] + Bseq[1:-1] + A[i + 1:]
                if is_convex(p[M]):
                    parts[a] = M; parts.pop(b); merged = True; break
            if merged:
                break
    return parts


def cut_parts(p, depth=0):
    """Partición en piezas convexas cortando desde cada vértice reflejo por la prolongación de una de sus
    aristas (en plantas en L, U, T... salen rectángulos, como las crujías reales). Devuelve polígonos."""
    n = len(p)
    if is_convex(p) or depth > 12 or n < 4:
        return [p]
    best = None
    for i in range(n):
        a, b, c = p[i - 1], p[i], p[(i + 1) % n]
        if _cross(a, b, c) >= -1e-6:
            continue                                     # no es reflejo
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
                t = (w[0] * e[1] - w[1] * e[0]) / den       # a lo largo del rayo
                s = (w[0] * d[1] - w[1] * d[0]) / den       # a lo largo de la arista
                if t > 1e-6 and -1e-9 <= s <= 1 + 1e-9 and (best is None or t < best[0]):
                    best = (t, i, j, b + t * d)
    if best is None:
        return [p]
    _, i, j, h = best
    # polígono 1: i .. j, h ; polígono 2: h, j+1 .. i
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
    """Parte de `poly` con a*x + b*y + c <= 0 (Sutherland-Hodgman)."""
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


# ------------------------------------------------------------------------------ edificio
class Roof:
    """Envolvente inferior de faldones: h(p) = h0 + k * (n . p - c) para cada arista con faldón, y techo plano."""
    def __init__(self, poly, roof_edges, eave, pitch, cap):
        self.planes = []          # (nx, ny, c, k, h0, arista)
        k = np.tan(np.radians(pitch))
        for (a, b) in roof_edges:
            t = (b - a) / np.linalg.norm(b - a); n = np.array([-t[1], t[0]])     # hacia dentro (polígono CCW)
            self.planes.append((n[0], n[1], n @ a, k, eave, (a, t)))
        self.cap = eave + cap
        self.poly = poly

    def h(self, p):
        p = np.atleast_2d(p)
        if not self.planes:                            # azotea
            return np.full(len(p), self.cap)
        hs = [h0 + k * (p @ np.array([nx, ny]) - c) for nx, ny, c, k, h0, _ in self.planes]
        return np.minimum(np.min(hs, axis=0), self.cap)

    def faces(self):
        """(polígono 2D, índice de plano o -1 para el techo plano)."""
        out = []
        allp = [(nx * k, ny * k, h0 - k * c) for nx, ny, c, k, h0, _ in self.planes] + [(0.0, 0.0, self.cap)]
        for i, (ai, bi, ci) in enumerate(allp):
            poly = self.poly.copy()
            for j, (aj, bj, cj) in enumerate(allp):
                if i == j or poly is None:
                    continue
                # h_i - h_j <= 0  (empates: el de menor índice gana)
                poly = clip_halfplane(poly, ai - aj, bi - bj, ci - cj + (1e-6 if j < i else -1e-6))
            if poly is not None:                       # sin puntos repetidos (astillas de área nula)
                keep = np.linalg.norm(poly - np.roll(poly, 1, 0), axis=1) > 0.02
                poly = poly[keep] if keep.sum() >= 3 else None
            if poly is not None and abs(area2(poly)) > 0.05:
                out.append((poly, i if i < len(self.planes) else -1))
        return out

    def profile(self, a, b):
        """Puntos (t, h) del perfil del tejado sobre la arista a->b (cóncavo: mínimo de rectas)."""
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
    if b in ("church", "chapel", "cathedral") or tg.get("amenity") == "place_of_worship":
        return "church"
    try:                                               # 3+ plantas (catastro): casa de pisos aunque sea grande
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
    """Mallas (material, pos, uv, tris) de un edificio en coordenadas locales (x este, y norte, z)."""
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
    # aristas exteriores: las que caen sobre el contorno original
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
        # faldones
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
        # muros: exteriores (hasta el perfil del tejado) e interiores entre partes (doble cara)
        for (a, b), is_ext in zip(edges, ext_flag):
            prof = roof.profile(a, b)
            L = np.linalg.norm(b - a)
            top = [np.r_[a + t * (b - a), h] for t, h in prof]
            pts = [np.r_[a, base], np.r_[b, base]] + top[::-1]
            P = np.array(pts)
            s0 = rng.uniform(0, FACADE)
            uv = np.column_stack([(s0 + np.array([0, L] + [t * L for t, _ in prof][::-1])) / FACADE,
                                  (P[:, 2] - floor) / FACADE])
            # (antes, con 4 vértices [[0,1,2],[0,1,3]]: dos triángulos solapados y un hueco arriba, bajo el alero)
            tris = np.array(poly_tris(np.column_stack([(P[:, :2] - a) @ ((b - a) / L), P[:, 2]])))
            # cara exterior: normal hacia fuera (a la derecha de a->b en un polígono CCW)
            out["walls"].append((P, uv, _orient(P, tris, np.array([(b - a)[1], -(b - a)[0]]))))
            if not is_ext:
                out["walls"].append((P.copy(), uv.copy(), _orient(P, tris, -np.array([(b - a)[1], -(b - a)[0]]))))
    res = [("roof", *x) for x in out["roof"]] + [(mat, *x) for x in out["walls"]]
    if kd == "church":
        res += tower(poly, floor, base, eave, rng)
    return res


def _clip_z(P, zc, keep_below):
    """Parte de un polígono 3D plano (vertical) por debajo (o encima) de la cota zc."""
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
    """(material, P, uv, tris) de un trozo convexo de muro sobre la arista a->b (u a lo largo, v = altura)."""
    L = np.linalg.norm(b - a)
    t = (P[:, :2] - a) @ (b - a) / max(L, 1e-9)
    uv = np.column_stack([(s0 + t) / FACADE, (P[:, 2] - floor) / FACADE])
    tris = poly_tris(np.column_stack([t, P[:, 2]]))
    return (tag, P, uv, _orient(P, tris, out2d))


def building_parts_styled(poly, tg, zfun, rng, isolated):
    """Como building_parts pero con el estilo del mapa (STYLE): tipo de edificio por etiquetas, acabado y color por
    casa, zócalo, cubiertas a dos y cuatro aguas, a un agua (garajes) y azoteas con peto."""
    S = STYLE
    area = area2(poly)
    kd = building_styles.kind_of(tg, area, isolated)
    K = S["kinds"][kd]
    wall = building_styles.pick(rng, K["walls"])
    wmat = f"w_{wall}_{rng.integers(len(S['walls'][wall]['colors']))}"
    base_f = building_styles.pick(rng, K.get("base", {"none": 1.0}))
    bmat = None if base_f == "none" else f"w_{base_f}_{rng.integers(len(S['walls'][base_f]['colors']))}"
    roof_f = building_styles.pick(rng, K["roofs"])
    rmat = f"roof_{roof_f}_{rng.integers(len(S['roofs'][roof_f]['colors']))}"
    shape = tg.get("roof:shape") if tg.get("roof:shape") in ("flat", "gabled", "hipped", "skillion") else None
    shape = {"gabled": "gable"}.get(shape, shape) or building_styles.pick(rng, K["shapes"])
    if shape == "flat":
        rmat = f"roof_flat_0" if "flat" in S["roofs"] else rmat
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
    for pp in pieces:
        m = len(pp)
        edges = [(pp[i], pp[(i + 1) % m]) for i in range(m)]
        ext_flag = [on_boundary(a, b) for a, b in edges]
        exterior = [e for e, f in zip(edges, ext_flag) if f]
        Ls = [np.linalg.norm(b - a) for a, b in edges]
        if shape == "flat":
            roof_e, cap = [], 0.0
        elif shape == "skillion":                      # a un agua: sube desde la arista exterior más larga
            ext_i = [i for i, f in enumerate(ext_flag) if f] or list(range(m))
            roof_e, cap = [edges[max(ext_i, key=lambda i: Ls[i])]], 50.0
        elif rect and shape == "gable":
            long_first = Ls[0] + Ls[2] >= Ls[1] + Ls[3]
            roof_e = [e for i, e in enumerate(edges) if (i % 2 == 0) == long_first]
            cap = min(4.0, 0.25 * np.sqrt(abs(area2(pp))) + 1.5)
        else:
            roof_e = exterior or edges
            cap = min(4.0, 0.25 * np.sqrt(abs(area2(pp))) + 1.5)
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
            if parapet and is_ext:                      # cara interior del peto (se ve desde arriba)
                Q = np.array([np.r_[a, eave], np.r_[b, eave], np.r_[b, eave + parapet], np.r_[a, eave + parapet]])
                out.append(_wall_piece(Q, a, b, s0, floor, -nrm, wmat))
            for sd in sides:
                if bmat and plinth < eave:
                    lo, hi = _clip_z(P, plinth, True), _clip_z(P, plinth, False)
                    if lo is not None:
                        out.append(_wall_piece(lo, a, b, s0, floor, sd, bmat))
                    if hi is not None:
                        out.append(_wall_piece(hi, a, b, s0, floor, sd, wmat))
                else:
                    out.append(_wall_piece(P, a, b, s0, floor, sd, wmat))
    if kd == "church":
        tw = f"w_{K.get('tower', wall)}_0"
        out += [((tw if m_ == "stone_plain" else rmat), P, uv, t) for m_, P, uv, t in tower(poly, floor, base, eave, rng)]
    return out


def _orient(P, tris, out2d):
    """Gira los triángulos para que su normal mire hacia `out2d` (x, y)."""
    tris = np.array(tris)
    a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    nrm = np.cross(b - a, c - a)
    flip = nrm[:, 0] * out2d[0] + nrm[:, 1] * out2d[1] < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return tris


def tower(poly, floor, base, eave, rng):
    """Torre campanario de sillería en el extremo oeste del eje largo de la iglesia, con chapitel de teja."""
    c = poly.mean(0)
    w, v = np.linalg.eigh((poly - c).T @ (poly - c))
    ax = v[:, 1]
    if ax[0] > 0:
        ax = -ax                                         # hacia el oeste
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
    # cornisa/campanas: franja oscura (huecos del campanario) como muro de piedra más oscuro
    return res


def village_meshes(zfun, road_xy, road_hw):
    """Lista de (material, pos KN5 sin convertir (x este, y norte, z), uv, tris) agrupada por tesela."""
    from scipy.spatial import cKDTree
    blds, worship = load_buildings()
    rng = np.random.default_rng(7)
    tree = cKDTree(road_xy)
    parts, dropped, nb = [], 0, 0
    if STYLE is not None:                              # casas sueltas (chalés): ninguna otra a menos de 3 m
        vid = np.concatenate([np.full(len(p_), i) for i, (p_, _) in enumerate(blds)]) if blds else np.zeros(0, int)
        vtree = cKDTree(np.vstack([p_ for p_, _ in blds])) if blds else None
    for bi, (poly, tg) in enumerate(blds):
        if poly[:, 0].max() < -50 or poly[:, 0].min() > WIN["w"] + 50 or poly[:, 1].max() < -50 or poly[:, 1].min() > WIN["h"] + 50:
            continue
        if corridor.ON and tree.query(poly)[0].min() > max(corridor.DETAIL, float(getattr(_M.C, "BUILDINGS_MAX_DIST", 0))):
            continue                                   # modo pasillo: nada en el fondo lejano (BUILDINGS_MAX_DIST lo amplía)
        p = simplify(poly)
        if len(p) < 3 or abs(area2(p)) < 6:
            continue
        # fuera de la calzada: un edificio que pisa la carretera (desfase de OSM) se descarta
        dense = np.vstack([p[i] + np.linspace(0, 1, 8)[:, None] * (p[(i + 1) % len(p)] - p[i]) for i in range(len(p))])
        d, ii = tree.query(np.vstack([dense, p.mean(0)]))
        if (d < road_hw[ii] + 1.2).any():
            dropped += 1
            continue
        if len(worship) and tg.get("building") not in ("church", "chapel"):
            from matplotlib.path import Path as MPath
            if MPath(p).contains_points(worship).any() and abs(area2(p)) > 80:
                tg = dict(tg, building="church")
        try:
            if STYLE is None:
                parts += building_parts(p, tg, zfun, rng)
            else:
                near_ids = {int(vid[j]) for q in poly for j in vtree.query_ball_point(q, 3.0)}
                parts += building_parts_styled(p, tg, zfun, rng, isolated=near_ids <= {bi})
            nb += 1
        except Exception:
            continue
    return parts, nb, dropped


# ------------------------------------------------------------------------------ texturas
def _grain(name, size):
    f = next((CC0 / name).glob("*_Color.jpg"))
    a = np.asarray(Image.open(f).convert("L").resize((size, size), Image.LANCZOS)).astype(np.float32) / 255
    return a / a.mean()


def tex_stone(windows=True, seed=1, size=1024):
    """Sillería de arenisca dorada (6 x 6 m), hiladas de 0,35-0,45 m; con ventanas de contraventanas de madera."""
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
            # junta
            img[y0:y1, x0:min(x0 + 3, x1)] *= 0.62
            x += ww
        img[y:min(y + 3, size)] *= 0.62
        y += hh
    img *= grain[..., None] ** 0.45
    img = gaussian_filter(img, (0.7, 0.7, 0))
    if windows:
        _windows(img, px, rng, shutter=(0.30, 0.20, 0.12))
    return np.flipud(np.clip(img, 0, 1))      # v = 0 abajo


def tex_plaster(windows=True, seed=2, size=1024):
    rng = np.random.default_rng(seed)
    px = size / FACADE
    g = _grain("Plaster001", size)
    tint = np.array((0.86, 0.80, 0.68))
    img = np.ones((size, size, 3), np.float32) * tint * (g[..., None] ** 1.3)
    stain = gaussian_filter(rng.random((size, size)), 40)
    stain = (stain - stain.min()) / (stain.max() - stain.min())
    img *= (0.88 + 0.16 * stain)[..., None]
    # zócalo de piedra en la base (primer 0,8 m de cada planta de 3 m no; solo el de abajo: v cerca de 0 está arriba aquí)
    if windows:
        _windows(img, px, rng, shutter=(0.20, 0.28, 0.20))
    return np.flipud(np.clip(img, 0, 1))


def _windows(img, px, rng, shutter):
    """Ventanas (2 por planta, cada 3 m) con marco, cristal oscuro y contraventanas; la planta baja con puerta."""
    size = img.shape[0]
    for storey in range(2):
        for k in range(2):
            cx = (k * 3.0 + 1.5) * px
            if storey == 0 and k == 0:
                w, h, y0 = 1.1 * px, 2.2 * px, 0.0          # puerta
            else:
                w, h, y0 = 0.9 * px, 1.25 * px, (storey * 3.0 + 1.0) * px
            # filas de la imagen: 0 arriba -> convertir altura desde abajo
            r1 = int(size - y0); r0 = int(size - y0 - h)
            c0, c1 = int(cx - w / 2), int(cx + w / 2)
            img[r0 - 6:r1, c0 - 6:c1 + 6] = (0.80, 0.74, 0.62)                        # recercado de piedra
            img[r0:r1, c0:c1] = (0.06, 0.07, 0.08) if not (storey == 0 and k == 0) else np.array(shutter) * 0.8
            if not (storey == 0 and k == 0):
                img[r0:r1, c0 - int(0.45 * px):c0 - 6] = shutter
                img[r0:r1, c1 + 6:c1 + int(0.45 * px)] = shutter
                img[r0:r1, c0 - int(0.45 * px):c0 - 6] *= (0.85 + 0.15 * (np.arange(r1 - r0) % 9 < 6))[:, None, None]
                img[r0:r1, c1 + 6:c1 + int(0.45 * px)] *= (0.85 + 0.15 * (np.arange(r1 - r0) % 9 < 6))[:, None, None]
            img[r1 - 8:r1 + 4, c0 - 12:c1 + 12] = (0.72, 0.66, 0.55)                    # alféizar


def tex_roof(seed=3, size=512):
    """Teja árabe (2 x 2 m): canales y cobijas alternas de ~0,2 m, hiladas de 0,4 m, tonos de barro envejecido."""
    rng = np.random.default_rng(seed)
    px = size / ROOF_TEX
    x = np.arange(size) / px; y = np.arange(size) / px
    X, Y = np.meshgrid(x, y)
    col_w = 0.2
    ci = np.floor(X / col_w).astype(int)
    fx = (X / col_w) % 1
    cover = ci % 2 == 0                                    # cobija (convexa) / canal (cóncava)
    prof = np.where(cover, np.sin(np.pi * fx), 0.55 + 0.45 * np.cos(np.pi * (2 * fx - 1)) * 0 + 0.3 * (1 - np.sin(np.pi * fx)))
    row_l = 0.4
    off = np.where(cover, 0.0, 0.2)
    ry = ((Y + off) / row_l) % 1
    rid = np.floor((Y + off) / row_l).astype(int)
    lap = np.clip(1 - ry / 0.12, 0, 1) * 0.35               # sombra del solape de la hilada
    tile_id = (ci * 131 + rid * 17) % 997
    rnd = np.random.default_rng(seed).random(1000)[tile_id]
    base = np.stack([0.66 - 0.12 * rnd, 0.40 - 0.08 * rnd, 0.27 - 0.06 * rnd], -1)
    lichen = gaussian_filter(rng.random((size, size)), 6) > 0.53
    base = np.where(lichen[..., None], base * 0.7 + np.array((0.55, 0.52, 0.38)) * 0.3, base)
    shade = (0.62 + 0.45 * prof) * (1 - lap)
    img = base * shade[..., None] * _grain("Plaster001", size)[..., None] ** 0.5
    return np.flipud(np.clip(img, 0, 1))


def textures(used=None):
    """dict nombre -> imagen uint8 RGB (con BUILDING_STYLE, solo las de los materiales de `used`)."""
    if STYLE is not None:
        return building_styles.textures(STYLE, used)
    to8 = lambda a: (np.clip(a, 0, 1) * 255).astype(np.uint8)
    return {"stone": to8(tex_stone(True)), "plaster": to8(tex_plaster(True)),
            "stone_plain": to8(tex_stone(False, seed=4)), "plaster_plain": to8(tex_plaster(False, seed=5)),
            "roof": to8(tex_roof())}


if __name__ == "__main__":
    out = _M.BUILD / "villages"; out.mkdir(parents=True, exist_ok=True)
    t = textures()
    strip = np.hstack([np.asarray(Image.fromarray(v).resize((256, 256))) for v in t.values()])
    Image.fromarray(strip).save(out / "textures_preview.png")
    if OSM_B.exists() and OSM_B.read_bytes()[:1] == b"{":
        b, w = load_buildings()
        print(f"edificios OSM: {len(b)}; lugares de culto: {len(w)}")
