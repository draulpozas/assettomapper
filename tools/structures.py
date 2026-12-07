"""Estructuras de las vías: puentes (caño, losa o vigas, viaducto) y túneles.

Detección: etiquetas bridge=* / tunnel=* de los ways de OSM que coinciden en planta con un trazo (por geometría:
no hace falta regenerar network.json), más STRUCTURES de la config del mapa (coordenadas UTM, nunca ids):

    STRUCTURES = [
        dict(at=(x, y), kind="none"),                     # quitar la estructura más cercana
        dict(at=(x, y), kind="viaduct", style="piedra"),  # forzar tipo y/o estilo
        dict(start=(x, y), end=(x, y), kind="tunnel"),    # añadir una que OSM no tiene (sobre la vía más cercana)
    ]
    BRIDGE_STYLE = "hormigon"                             # o "piedra" (por defecto para todos los puentes)

Tipos (automáticos por la luz y el hueco bajo la rasante, que se mide en el MDT):
  culvert  caño u obra de drenaje: terraplén como hasta ahora y pretiles a los dos lados.
  bridge   losa o vigas: tablero, pretiles con colisión, estribos y pilas cada <= 25 m; terreno natural debajo.
  viaduct  pilas altas cada <= 50 m y tablero cajón.
  tunnel   tubo con bóveda, aceras, luces (CSP); boca con muro frontal y agujero en el terreno.
  open     túnel corto sin monte encima (paso bajo otra vía que no está en el mapa): queda a cielo abierto.
  gallery  galería de aludes o vía cubierta (tunnel=avalanche_protector, covered=yes): terreno y rasante
           normales, pared en el lado del monte, techo plano y pilares con pretil en el lado del valle.
  cbridge  viaducto cubierto (bridge=* con covered=yes, bridge=covered): tablero sobre pilas a los dos lados,
           pretiles, paneles laterales altos y techo. También los extremos de un túnel sin monte encima que
           cruzan un valle (el túnel se recorta: OSM suele marcar como tunnel la galería que sigue a la boca).

Reglas que usa build_track: rasante libre (recta) entre los extremos de cada estructura; `st.free` por fila
(1 = tablero: el terreno no se adapta y queda bajo él; 2 = túnel: el terreno no se toca y cubre el tubo);
`st.no_verge` (sin arcén verde), `st.no_rail` (sin bionda ni hitos: hay pretil).
"""
from __future__ import annotations

import json
import math

import numpy as np
from scipy.spatial import cKDTree

import mapcfg as M
from meshutil import strip_tris

X0, Y0 = float(M.WIN["x0"]), float(M.WIN["y0"])
CFG = list(getattr(M.C, "STRUCTURES", []) or [])
STYLE = getattr(M.C, "BRIDGE_STYLE", "hormigon")

VEHICLE = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "service",
           "track", "living_street", "road", "motorway_link", "trunk_link", "primary_link", "secondary_link",
           "tertiary_link"}

CULVERT_GAP = 2.5        # m de hueco bajo la rasante por debajo del cual un puente es un caño (terraplén)
CULVERT_LEN = 6.0        # m: más corto que esto y con hueco < 4 m, caño
VIADUCT_LEN = 150.0      # m: más largo que esto (o hueco > VIADUCT_GAP), viaducto
VIADUCT_GAP = 20.0
SPAN_MAX = {"bridge": 25.0, "viaduct": 50.0}
CORNICE = {"bridge": 0.6, "viaduct": 1.0}     # m de acera / imposta entre el borde de la calzada y el pretil
KERB = 0.15
PARAPET_H = 0.85
PARAPET_T = 0.30
UNDER_CLEAR = 0.5        # m mínimos entre el fondo del tablero y el terreno

OPEN_TUNNEL_LEN = 30.0   # túnel más corto que esto y sin monte encima: a cielo abierto
T_WALK = 0.9             # acera del túnel
T_KERB = 0.20
T_WALL_H = 3.2           # hastial vertical sobre la acera
T_CROWN = 7.0            # clave de la bóveda sobre el eje
T_COVER = 0.6            # m mínimos de terreno sobre la clave
LAMP_EVERY = 20.0
G_ROOF = 5.5             # galería: intradós del techo sobre el eje
G_SLAB = 0.6
G_PILLAR_EVERY = 5.0
G_UNDER = 0.8            # galería: canto de la losa bajo la calzada (se ve desde abajo donde el terreno no llega)
CB_THICK = 1.2           # viaducto cubierto: canto del tablero
CB_PIER_EVERY = 12.0
CLEAR_UNDER = 5.0        # gálibo libre sobre una vía que pasa por debajo de otra
MATCH_COVER = 0.6        # una estructura de OSM cuenta si coincide con la vía en >= 60 % de su longitud (o le faltan
                         # < 15 m): no vale que la vía del puerto pase en planta sobre el túnel


# ------------------------------------------------------------------------------------------- detección
class Struct:
    def __init__(self, st, i0, i1, kind, tags=None, force=None, style=None):
        self.st, self.i0, self.i1 = st, int(i0), int(i1)
        self.osm_kind = kind                      # "bridge" | "tunnel" (lo que dice OSM o la config)
        self.tags = tags or {}
        self.force = force
        self.style = style or _style_from_tags(self.tags)
        self.kind = None                          # tipo final (classify)
        self.gap = self.cover = 0.0
        self.thick = 0.0
        self.spans = 1
        self.portals = {}
        self.span = None                          # (fila, fila) de las bocas originales: recta de la rasante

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
        return "piedra"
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
            kind = "cbridge"                              # viaducto cubierto (galería elevada sobre pilas)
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


def _runs(mask):
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    return [(r[0], r[-1]) for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)]


def detect(strokes):
    """Estructuras de cada trazo (st.structs) a partir de OSM y de STRUCTURES. Antes de las rasantes."""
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
            Lw = len(g) - 1.0                                  # densificada a 1 m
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
                if (f[1] - f[0]) > (m[1] - m[0]):           # etiquetas del trozo más largo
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
                print(f"  STRUCTURES: {c} no cae sobre ninguna vía (a {max(da, db):.0f} m)")
                continue
            ok = "tunnel" if kind in ("tunnel", "open") else "bridge"
            st.structs.append(Struct(st, min(ia, ib), max(ia, ib), ok, {"name": c.get("name", "")},
                                     force=None if kind in ("bridge", "tunnel") else kind, style=c.get("style")))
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
            print(f"  STRUCTURES: no hay estructura cerca de {c['at']}")
            continue
        _, st, s_ = best
        if kind == "none":
            st.structs.remove(s_)
        else:
            if kind not in ("bridge", "tunnel"):
                s_.force = kind
            if c.get("style"):
                s_.style = c["style"]


def _init_flags(st):
    n = len(st.xy)
    st.free = np.zeros(n, np.int8)
    st.zb = np.full(n, np.nan)
    st.no_verge = np.zeros(n, bool)
    st.no_rail = np.zeros(n, bool)


# ------------------------------------------------------------------------------------------- rasante
def profile_inputs(st, z_nat):
    """Terreno de referencia de la rasante con cada estructura rellena en recta entre sus extremos (2 filas más
    allá de cada uno) y pesos del ajuste casi nulos dentro: el tablero o el túnel van en recta / acuerdo suave."""
    from scipy.ndimage import maximum_filter1d
    z = np.asarray(z_nat, float).copy()
    w = np.ones(len(z))
    n = len(z)
    trim_tunnels(st, z_nat)
    for s_ in getattr(st, "structs", []):
        if s_.osm_kind == "gallery":                      # las galerías van pegadas a la ladera: rasante normal
            continue
        if s_.span is not None:                           # túnel recortado y sus trozos: la recta de las bocas
            A, B = s_.span
            r = np.arange(max(0, s_.i0 - 2), min(n - 1, s_.i1 + 2) + 1)
            z[r] = np.interp(st.s[r], [st.s[A], st.s[B]], [z_nat[A], z_nat[B]])
            w[s_.i0:s_.i1 + 1] = 0.02
            continue
        if s_.osm_kind == "cbridge" and s_.length > 400:
            # viaducto cubierto largo a media ladera: sigue el terreno por encima (envolvente), sin hundirse en las
            # vaguadas que cruza
            r = s_.rows
            z[r] = maximum_filter1d(z_nat, 25, mode="nearest")[r] + 1.0
            continue
        a, b = max(0, s_.i0 - 2), min(n - 1, s_.i1 + 2)
        za = z_nat[a] if s_.i0 - 2 >= 0 else z_nat[b]
        zb = z_nat[b] if s_.i1 + 2 <= n - 1 else z_nat[a]
        r = np.arange(a, b + 1)
        z[r] = np.interp(st.s[r], [st.s[a], st.s[b]], [za, zb])
        w[s_.i0:s_.i1 + 1] = 0.02
    return z, w


def trim_tunnels(st, ground):
    """Recorta por los extremos los túneles sin monte encima (rasante en recta entre sus extremos frente al terreno):
    lo recortado pasa a viaducto cubierto si cruza un hueco, o a galería si no."""
    out = []
    n = len(st.xy)
    for s_ in st.structs:
        if s_.osm_kind != "tunnel" or s_.force:
            out.append(s_)
            continue
        # la rasante del túnel es la recta entre sus bocas originales (OSM); lo que queda sin monte encima por los
        # extremos se recorta, y cada trozo se mide contra esa misma recta
        A, B = max(0, s_.i0 - 2), min(n - 1, s_.i1 + 2)
        line = np.interp(st.s, [st.s[A], st.s[B]], [ground[A], ground[B]])
        covered = (ground[s_.i0:s_.i1 + 1] - line[s_.i0:s_.i1 + 1]) > T_CROWN + 1.0
        if not covered.any():
            out.append(s_)                                # sin monte en ningún punto: se queda (corto / a cielo abierto)
            continue
        k = np.flatnonzero(covered)
        i0, i1 = s_.i0 + k[0], s_.i0 + k[-1]
        for a, b in ((s_.i0, i0 - 1), (i1 + 1, s_.i1)):
            if b - a < 3:
                continue
            gap = line[a:b + 1] - ground[a:b + 1]
            kind = "cbridge" if (gap > CULVERT_GAP).mean() > 0.25 and gap.max() > 4.0 else "gallery"
            piece = Struct(st, a, b, kind, dict(s_.tags), style=s_.style)
            piece.span = (A, B)
            out.append(piece)
        s_.i0, s_.i1 = i0, i1
        s_.span = (A, B)
        out.append(s_)
    st.structs = sorted(out, key=lambda q: q.i0)


def classify(strokes, sample, log=print):
    """Tipo final de cada estructura (con la rasante ya resuelta) y marcas por fila para el terreno y los props."""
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
                if s_.force:
                    kind = s_.force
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
                # libre solo donde el terreno queda bajo el tablero en el eje y a los dos lados (a media ladera el lado
                # del monte va en desmonte normal)
                Wl = tunnel_width(st) + 2.0
                gl = sample(st.xy[r, 0] + Wl * st.left[r, 0], st.xy[r, 1] + Wl * st.left[r, 1])
                gr = sample(st.xy[r, 0] - Wl * st.left[r, 0], st.xy[r, 1] - Wl * st.left[r, 1])
                up = (st.z[r] - np.maximum.reduce([ground[r], gl, gr])) > CB_THICK + 1.0
                st.free[r[up]] = 1
                st.zb[r] = st.z[r] - CB_THICK
                st.no_verge[r] = True
                st.no_rail[max(0, s_.i0 - 1):min(n, s_.i1 + 2)] = True
        # trozos contiguos del mismo tipo (OSM parte las estructuras en ways; recortes y montículos dejan pedazos):
        # uno solo, sin remates ni bocas intermedias
        merged = []
        for s_ in sorted(keep, key=lambda q: q.i0):
            if merged and merged[-1].kind == s_.kind and s_.i0 <= merged[-1].i1 + 3:
                merged[-1].i1 = max(merged[-1].i1, s_.i1)
            else:
                merged.append(s_)
        for s_ in merged:                                 # filas de hueco entre trozos juntados: sus marcas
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
    log("estructuras: " + (", ".join(f"{k} {v}" for k, v in sorted(cnt.items())) or "ninguna")
        + (f"; {len(opened)} túneles cortos a cielo abierto" if opened else ""))
    for st in strokes:
        for s_ in st.structs:
            x, y = s_.utm()
            extra = (f"hueco {s_.gap:4.1f} m, {s_.spans} vano(s), canto {s_.thick:.1f} m" if s_.kind in ("bridge", "viaduct")
                     else f"hueco hasta {s_.gap:4.1f} m" if s_.kind == "cbridge"
                     else f"hueco {s_.gap:4.1f} m" if s_.kind == "culvert"
                     else "" if s_.kind == "gallery" else f"monte encima hasta {s_.cover:.0f} m")
            log(f"   {s_.kind:8} {st.ref:8} {s_.name[:26]:26} {s_.length:6.0f} m  {extra}  {s_.style}  UTM {x:.0f} {y:.0f}")
    return opened


def tunnel_width(st):
    return st.hw + T_WALK


# ------------------------------------------------------------------------------------------- terreno
def portal_holes(tiles, strokes):
    """Celdas del terreno que se quitan en cada boca de túnel (las que cruzan el plano de la boca y asoman sobre la
    calzada). Devuelve {(tx, ty): máscara de celdas} y guarda en cada túnel la altura y el ancho del muro frontal."""
    holes = {}
    for st in strokes:
        for s_ in st.structs:
            if s_.kind != "tunnel":
                continue
            Wt = tunnel_width(st)
            for end, ip, tin in ((0, s_.i0, st.t[s_.i0]), (1, s_.i1, -st.t[s_.i1])):
                P = st.xy[ip]
                lf = np.array([-tin[1], tin[0]])
                zr = float(st.z[ip])
                ztop = zr + T_CROWN + 2.0
                wh = Wt + 2.0
                for tx, ty, res, X, Y, H in tiles:
                    if abs(tx + 125 - P[0]) > 200 or abs(ty + 125 - P[1]) > 200:
                        continue
                    a = (X - P[0]) * tin[0] + (Y - P[1]) * tin[1]
                    lt = (X - P[0]) * lf[0] + (Y - P[1]) * lf[1]
                    # dentro de la boca el terreno cubre el tubo (también si la red de seguridad de la calzada
                    # bajó algún vértice compartido con la trinchera)
                    ins = (a > 0.5) & (a < 3 * res + 5) & (np.abs(lt) <= Wt + 1.5)
                    H[ins] = np.maximum(H[ins], zr + T_CROWN + T_COVER)
                    def cells(A):
                        return np.stack([A[:-1, :-1], A[:-1, 1:], A[1:, :-1], A[1:, 1:]])
                    Ac, Lc, Hc = cells(a), cells(lt), cells(H)
                    # celdas que cruzan la boca, con una fila de margen hacia fuera (los puntos a menos de una
                    # fila de la boca ya toman el terreno natural del monte)
                    m = (Ac.min(0) < 0.3) & (Ac.max(0) > -(res + 1.0)) & (np.abs(Lc).min(0) <= Wt + res) & (Hc.max(0) > zr + 0.2)
                    if not m.any():
                        continue
                    key = (int(round(tx)), int(round(ty)))
                    holes[key] = holes.get(key, np.zeros(m.shape, bool)) | m
                    inner = (Ac > 0) & m[None]
                    if inner.any():
                        ztop = max(ztop, float(Hc[inner].max()) + 0.4)
                    wh = max(wh, float(np.abs(Lc[:, m]).max()) + 0.5)
                s_.portals[end] = dict(P=P, tin=tin, lf=lf, zr=zr, ztop=min(ztop, zr + T_CROWN + 30), wh=wh)
    return holes


# ------------------------------------------------------------------------------------------- mallas
def _orient(P, tris, nrm):
    """Gira los triángulos cuya normal no mira hacia nrm (una por triángulo)."""
    a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    fn = np.cross(b - a, c - a)
    tris = tris.copy()
    flip = (fn * nrm).sum(1) < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return tris


def _sweep(st, rows, prof, side, tex=3.0):
    """Banda barrida a lo largo de las filas con el perfil prof = [(modo, o, dz, ref)]: o medido hacia fuera del eje
    (modo "h": desde el borde de la calzada, "a": desde el eje), dz sobre la cota del borde de ese lado (ref "e"),
    del eje (ref "a") o absoluta (ref "z"); o y dz pueden ser escalares o un valor por fila. Lado visible a la derecha del recorrido del perfil (visto con el lado izquierdo de la vía)."""
    rows = np.asarray(rows)
    m, k = len(rows), len(prof)
    ze = st.edge_z(rows, side)
    za = st.z[rows]
    hw = st.hwv[rows]
    O = np.zeros((m, k)); Z = np.zeros((m, k))
    for c, (mode, o, dz, ref) in enumerate(prof):
        O[:, c] = (hw + o) if mode == "h" else o
        Z[:, c] = (ze if ref == "e" else za if ref == "a" else 0.0) + dz      # ref "z": cota absoluta
    P = np.zeros((m, k, 3))
    P[:, :, 0] = st.xy[rows, 0][:, None] + side * O * st.left[rows, 0][:, None]
    P[:, :, 1] = st.xy[rows, 1][:, None] + side * O * st.left[rows, 1][:, None]
    P[:, :, 2] = Z
    dl = np.hypot(np.diff(O[0]), np.diff(Z[0]))
    U = np.zeros((m, k, 2))
    U[:, :, 0] = np.r_[0, np.cumsum(dl)][None, :] / tex
    U[:, :, 1] = st.s[rows][:, None] / tex
    tris = strip_tris(m, k)
    # normal buscada por triángulo: (dz·lado, -do) en el plano (lateral, altura) del perfil
    cell = np.r_[np.arange((m - 1) * (k - 1)), np.arange((m - 1) * (k - 1))]
    ri, ci = cell // (k - 1), cell % (k - 1)
    do = O[ri, ci + 1] - O[ri, ci]; dzz = Z[ri, ci + 1] - Z[ri, ci]
    lf = st.left[rows][ri]
    nrm = np.column_stack([side * dzz * lf[:, 0], side * dzz * lf[:, 1], -do])
    pos = P.reshape(-1, 3)
    return pos, U.reshape(-1, 2), _orient(pos, tris, nrm)


def _quads(quads, tex=2.0):
    """Caras planas [(4 esquinas (4, 3) en orden de recorrido, normal (3,))] con vértices propios."""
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
    """Prisma de planta rectangular (centro c, ejes unitarios ax, ay, semilados hx, hy) entre z0 y z1."""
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
    return ("stone" if s_.style == "piedra" else "concrete") if base == "struct" else base


def bridge_parts(s_, ground):
    """Tablero, pretiles, estribos y pilas de un puente / viaducto. Partes: (material, papel, pos, uv, tris) con
    papel "wall" (visible y con colisión), "road" (rodable) o "vis" (solo visual). Coordenadas locales."""
    st = s_.st
    out = []
    c = CORNICE[s_.kind]
    th = s_.thick
    ph = PARAPET_H + (0.1 if s_.style == "piedra" else 0.0)
    pt = PARAPET_T + (0.2 if s_.style == "piedra" else 0.0)
    mat = _mat(s_, "struct")
    rows = s_.rows
    for side in (1, -1):
        vis = [("a", 0.0, -th, "a"), ("h", c + pt, -th, "e"), ("h", c + pt, KERB + ph, "e")]
        wall = [("h", c + pt, KERB + ph, "e"), ("h", c, KERB + ph, "e"), ("h", c, KERB, "e")]
        road = [("h", c, KERB, "e"), ("h", 0.0, KERB, "e"), ("h", 0.0, 0.0, "e")]
        out.append((mat, "vis", *_sweep(st, rows, vis, side)))
        out.append((mat, "wall", *_sweep(st, rows, wall, side)))
        out.append(("walk", "road", *_sweep(st, rows, road, side)))
        # remates de los pretiles en los extremos
        for i, sgn in ((s_.i0, -1), (s_.i1, 1)):
            t = st.t[i] * sgn
            ze = float(st.edge_z(np.array([i]), side)[0])
            o0, o1 = st.hwv[i] + c, st.hwv[i] + c + pt
            p0 = st.xy[i] + side * o0 * st.left[i]; p1 = st.xy[i] + side * o1 * st.left[i]
            q = [[*p0, ze + KERB], [*p1, ze + KERB], [*p1, ze + KERB + ph], [*p0, ze + KERB + ph]]
            out.append((mat, "wall", *_quads([(q, [t[0], t[1], 0.0])])))
    # estribos: bloque bajo cada extremo, del fondo del tablero al terreno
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
    # pilas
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
            if s_.kind == "bridge":                  # dintel bajo el tablero
                out.append((mat, "vis", *_box(cen, t, lf, 0.7, st.hw + c, ztop - 0.8, ztop, bottom=True)))
    return out


def culvert_parts(s_):
    """Pretiles (muretes) a los dos lados de un caño, del arcén a 0,55 m sobre la calzada."""
    st = s_.st
    n = len(st.xy)
    rows = np.arange(max(0, s_.i0 - 1), min(n, s_.i1 + 2))
    o_in, o_out = 0.35, 0.65
    mat = "stone" if s_.style == "piedra" else "whitewash"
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


def tunnel_parts(s_):
    """Tubo (bóveda y hastiales con colisión, aceras rodables), luminarias y muros frontales de las bocas."""
    st = s_.st
    out, lamps = [], []
    Wt = tunnel_width(st)
    rows = s_.rows
    for side in (1, -1):
        lining = _vault(st) + [("a", Wt, T_KERB, "e")]
        walk = [("a", Wt, T_KERB, "e"), ("h", 0.0, T_KERB, "e"), ("h", 0.0, 0.0, "e")]
        out.append(("tunnel", "wall", *_sweep(st, rows, lining, side)))
        out.append(("tunnel_walk", "road", *_sweep(st, rows, walk, side)))
    # luminarias en la clave
    s0, s1 = st.s[s_.i0] + 6, st.s[s_.i1] - 6
    for sk in np.arange(s0, s1 + 1e-6, LAMP_EVERY):
        i = int(np.clip(np.searchsorted(st.s, sk), s_.i0, s_.i1))
        z = float(st.z[i] + T_CROWN - 0.12)
        lamps.append(_box(st.xy[i], st.t[i], st.left[i], 0.7, 0.18, z - 0.1, z, bottom=True, tex=1.0))
    # bocas: muro frontal con el hueco del tubo (también donde sigue una galería: tapa el agujero del terreno y el
    # escalón del monte; el hueco entre la bóveda y el techo plano lo cierra collar_parts)
    for end, pr in s_.portals.items():
        P, tin, lf, zr = pr["P"], pr["tin"], pr["lf"], pr["zr"]
        hw = float(st.hwv[s_.i0 if end == 0 else s_.i1])
        wh, ztop, zlow = pr["wh"], pr["ztop"], zr - 2.0
        # hueco (izquierda -> derecha en lf): borde de calzada, acera, hastial, bóveda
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
        # coronación y costados del muro (1 m de espesor hacia dentro)
        a0, a1 = P - wh * lf, P + wh * lf
        qs = [([[*a0, ztop], [*a1, ztop], [*(a1 + tin), ztop], [*(a0 + tin), ztop]], [0, 0, 1.0]),
              ([[*a0, zlow], [*(a0 + tin), zlow], [*(a0 + tin), ztop], [*a0, ztop]], [-lf[0], -lf[1], 0.0]),
              ([[*a1, zlow], [*(a1 + tin), zlow], [*(a1 + tin), ztop], [*a1, ztop]], [lf[0], lf[1], 0.0])]
        out.append(("portal", "wall", *_quads(qs, tex=3.0)))
    return out, lamps


def _both(parts, mats=("gallery", "panel")):
    """Paredes, techos y paneles visibles por las dos caras (desde dentro y desde fuera): copia con vértices propios y
    los triángulos al revés."""
    out = []
    for p in parts:
        out.append(p)
        if (mats is None or p[0] in mats) and p[1] != "road":
            mat, role, P, U, T = p
            out.append((mat, "vis", P.copy(), U.copy(), np.asarray(T)[:, [0, 2, 1]]))
    return out


def covered_road(s_):
    """Galería que es una vía cubierta (covered=yes) y no una galería de aludes (tunnel=avalanche_protector) ni el
    trozo de un túnel recortado."""
    t = s_.tags
    return t.get("covered") == "yes" and t.get("tunnel") in (None, "no", "building_passage") and s_.span is None


def gallery_parts(s_, ground):
    """Galería: pared y acera en el lado del monte, techo plano, acera, pretil y pilares en el lado del valle."""
    st = s_.st
    out = []
    Wt = tunnel_width(st)
    rows = s_.rows
    # lado del monte: el de terreno natural más alto a Wt + 6 m
    zs = {}
    for side in (1, -1):
        p = st.xy[rows] + (side * (Wt + 6.0)) * st.left[rows]
        zs[side] = float(np.nanmean(ground(p[:, 0], p[:, 1])))
    hill = 1 if zs[1] >= zs[-1] else -1
    s_.hill = hill                                     # signs.py: en el lado del valle, colgadas de un pilar
    for side in (1, -1):
        # losa bajo la calzada: enterrada donde el terreno llega al borde; donde no (otra vía que pasa por debajo,
        # ladera cortada), es el fondo de la galería visto desde fuera (antes se veía su techo por dentro)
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
                ze = float(st.edge_z(np.array([i]), side)[0])
                out.append(("gallery", "wall", *_box(c, st.t[i], st.left[i], 0.3, 0.25, ze + T_KERB + 1.0,
                                                     float(st.z[i] + G_ROOF))))
    return out


def cbridge_parts(s_, ground, others=()):
    """Viaducto cubierto: tablero, pretil bajo, pilares y paneles laterales altos a los dos lados, techo y pilas
    pareadas bajo los bordes (no se apoyan sobre otra calzada: others = [(xy, semiancho)] de las demás vías)."""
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
        # banda de paneles en la parte alta (por fuera y por dentro)
        band = [("a", Wt + 0.2, G_ROOF - 2.4, "a"), ("a", Wt + 0.2, G_ROOF, "a")]
        out.append(("panel", "vis", *_sweep(st, rows, band, side)))
        band_in = [("a", Wt + 0.1, G_ROOF, "a"), ("a", Wt + 0.1, G_ROOF - 2.4, "a")]
        out.append(("panel", "vis", *_sweep(st, rows, band_in, side)))
        s0, s1 = st.s[s_.i0], st.s[s_.i1]
        for sk in np.arange(s0 + 1.0, s1 - 0.5, G_PILLAR_EVERY):
            i = int(np.clip(np.searchsorted(st.s, sk), s_.i0, s_.i1))
            c = st.xy[i] + side * (Wt + 0.15) * st.left[i]
            ze = float(st.edge_z(np.array([i]), side)[0])
            out.append(("gallery", "wall", *_box(c, st.t[i], st.left[i], 0.25, 0.25, ze + T_KERB + 1.0,
                                                 float(st.z[i] + G_ROOF))))
        for sk in np.arange(s0 + 3.0, s1 - 2.0, CB_PIER_EVERY):
            i = int(np.clip(np.searchsorted(st.s, sk), s_.i0, s_.i1))
            if st.free[i] != 1:
                continue
            c = st.xy[i] + side * (Wt - 0.4) * st.left[i]
            if any(np.min(np.linalg.norm(xy_ - c, axis=1) - hw_) < 1.0 for xy_, hw_ in others):
                continue                                  # no apoyar una pila sobre la otra calzada
            zg = float(ground(np.array([c[0]]), np.array([c[1]]))[0])
            ztop = float(st.z[i] - th)
            if ztop - zg > 0.5:
                out.append(("concrete", "wall", *_box(c, st.t[i], st.left[i], 0.45, 0.45, zg - 1.5, ztop)))
    return out


def _adjacent_cover(st, s_, end):
    return any(q.kind in ("gallery", "cbridge") and (abs(q.i1 - s_.i0) <= 3 if end == 0 else abs(q.i0 - s_.i1) <= 3)
               for q in st.structs if q is not s_)


def collar_parts(strokes):
    """Remate entre la boca de un túnel y la galería o el viaducto cubierto que sigue: tapa el hueco entre la bóveda
    y el techo plano (por las dos caras) para que no se vea el cielo al pasar de uno a otro."""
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
                P = st.xy[ip]; t = st.t[ip] * sgn; lf = np.array([-t[1], t[0]]); zr = float(st.z[ip])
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


def meshes(strokes, ground):
    """Todas las partes de las estructuras: ([(material, papel, pos, uv, tris)], [luminarias de túnel])."""
    parts, lamps = [], []
    for st in strokes:
        for s_ in st.structs:
            if s_.kind in ("bridge", "viaduct"):
                parts += bridge_parts(s_, ground)
            elif s_.kind == "culvert":
                parts += culvert_parts(s_)
            elif s_.kind == "tunnel":
                p_, l_ = tunnel_parts(s_)
                parts += p_; lamps += l_
            elif s_.kind == "gallery" and covered_road(s_):
                # vía cubierta (covered=yes, no de aludes): como el viaducto cubierto que suele seguirla (paneles y
                # pilares a los dos lados, tablero visible desde abajo); sin pilas donde va sobre el terreno
                others = [(o.xy[o.keep], float(o.hw)) for o in strokes if o is not st]
                parts += cbridge_parts(s_, ground, others)
            elif s_.kind == "gallery":
                parts += gallery_parts(s_, ground)
            elif s_.kind == "cbridge":
                others = [(o.xy[o.keep], float(o.hw)) for o in strokes if o is not st]
                parts += cbridge_parts(s_, ground, others)
    parts += collar_parts(strokes)
    return parts, lamps


def split_parts(parts, tile=250.0):
    """Trocea las partes largas (tubos, galerías, tableros de kilómetros) por zonas de `tile` m: AC descarta las mallas
    por su esfera envolvente."""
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
    """Trazo de network.json con lo justo para detect() (sin rasante): para terrain_tex y trees."""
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


def surface_mask(sample):
    """Por cada trazo de network.json (en su orden), True donde la vía va en superficie y False en los túneles con
    monte encima: ahí la ortofoto no se borra (terrain_tex) ni se quitan árboles (trees). sample: MDT en locales."""
    sts = [_Light(d) for d in M.network()["strokes"]]
    detect(sts)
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
            line = np.interp(st.s[r], [st.s[a], st.s[b]], [ground[a], ground[b]])
            deep = ground[r] - line > T_CROWN + 3.0
            deep[:8] = False; deep[-8:] = False              # 16 m de boca: la trinchera sí se ve
            m[r[deep]] = False
        out.append(m)
    return out


def has_tunnels(strokes):
    return any(s_.kind == "tunnel" for st in strokes for s_ in st.structs)


# ------------------------------------------------------------------------------------------- texturas
def textures(rng):
    """Texturas propias: hormigón de encofrado, mampostería (de PavingStones070 si está), encalado, revestimiento
    de túnel, acera y luminaria. {nombre: imagen RGB uint8}."""
    from meshutil import tile_noise
    from PIL import Image
    out = {}
    n = tile_noise((256, 256), [12, 3, 0.8], rng)
    g = np.clip(0.62 + 0.035 * n, 0, 1)
    g[::64, :] *= 0.86; g[:, ::128] *= 0.9                       # juntas de encofrado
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
    t[:, ::85] *= 0.8                                          # juntas de anillo cada ~2,5 m
    out["tunnel"] = np.dstack([t, t * 0.98, t * 0.95])
    out["portal"] = out["concrete"]
    out["gallery"] = np.clip(out["concrete"] * 0.92, 0, 1)
    pn = np.clip(0.6 + 0.03 * tile_noise((128, 128), [4, 1], rng), 0, 1)
    pn[:, ::16] *= 0.6                                         # lamas verticales de los paneles
    out["panel"] = np.dstack([pn, pn * 0.98, pn * 0.94])
    k = np.clip(0.45 + 0.03 * tile_noise((128, 128), [6, 1.5], rng), 0, 1)
    out["walk"] = np.dstack([k, k, k * 0.98])
    out["tunnel_walk"] = out["walk"]
    out["tunnel_lamp"] = np.full((16, 16, 3), 0.95)
    return {k_: (np.clip(v, 0, 1) * 255).astype(np.uint8) for k_, v in out.items()}


# luz de los materiales: el revestimiento del túnel casi no recibe el ambiente (por dentro no hay cielo)
MAT_LIGHT = {"concrete": (0.30, 0.32), "stone": (0.28, 0.30), "whitewash": (0.32, 0.34), "portal": (0.30, 0.32),
             "walk": (0.27, 0.27), "tunnel": (0.07, 0.25), "tunnel_walk": (0.06, 0.25), "tunnel_lamp": (0.5, 0.5),
             "gallery": (0.22, 0.30), "panel": (0.26, 0.30)}

EXT_TUNNEL = """
[LIGHT_SERIES_9]
ACTIVE = 1
DESCRIPTION = luminarias de los túneles (siempre encendidas)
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
DESCRIPTION = brillo de las luminarias de los túneles
MATERIALS = svz_str_tunnel_lamp
KEY_0 = ksEmissive
VALUE_0 = 255, 220, 170, 0.5
"""


# ------------------------------------------------------------------------------------------- informe
def plot(strokes, sample, out):
    """Perfil de cada puente y túnel: rasante, terreno natural, tablero / tubo."""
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
