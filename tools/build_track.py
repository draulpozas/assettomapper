"""Pista completa del mapa activo: rasantes, cruces, terreno, mallas, props, validación, KN5 y layouts.

Uso:  .venv\\Scripts\\python.exe tools\\build_track.py [--map <id>] [--install] [--check]
Entradas: maps/<id>/network.json (network.py), data/dem (fetch_mdt05.py), build/tex|trees|vines (terrain_tex,
          trees, vineyards)
Salida:   maps/<id>/build/track/<TRACK_ID>/ (+ copia en AC con --install); --check: solo rasantes y cruces
Coordenadas KN5: X = este, Y = altura, Z = sur; origen en el centro de la ventana.
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.ndimage import binary_erosion, gaussian_filter, gaussian_filter1d, map_coordinates, minimum_filter1d
from scipy.optimize import lsq_linear
from scipy.spatial import cKDTree

import dds
import kn5
import corridor
import roundabouts
import structures as SX
import surface
import widthmap
from meshutil import orient_up, strip_tris, tex_grass, tile_noise

import mapcfg as M

ROOT = M.ROOT
TRACK_ID = M.C.TRACK_ID
TRACK_NAME = M.C.TRACK_NAME
TRACK_NAME_SHORT = M.C.TRACK_NAME_SHORT
TRAFFIC = getattr(M.C, "TRAFFIC", True)   # traffic.json de CSP en cada layout
# línea de IA (fast_lane.ai): solo hace falta para correr contra la IA de AC. Sin ella la pista vale para práctica,
# contrarreloj y multijugador, y la build no tiene que encajar el bucle en el asfalto
AI_LINE = getattr(M.C, "AI_LINE", True)
EXT_EXTRA = ""          # secciones de ext_config propias de la build (luces de túnel: structures.EXT_TUNNEL)
WATER_MATS = []         # materiales de agua de tierra (lagos, ríos: water.py) para el Material_Water de CSP
BUILD = M.TRACK_BUILD
AC_TRACKS = M.AC_TRACKS
NET = M.network()
SECTIONS = NET["sections"]
WIN = NET["window"]
OX, OY = WIN["w"] / 2, WIN["h"] / 2   # origen KN5 en el centro de la ventana (precisión de coma flotante)
STEP = 2.0
CROWN = 0.02
DASH = 12.5
MAX_GRADE = {"primary": 0.08, "secondary": 0.11, "tertiary": 0.12}
RING_GRADE = 0.04       # pendiente máxima del anillo de una rotonda
CLEAR_UNDER_M = 5.0     # gálibo libre en los pasos a distinto nivel (grade_separation)
RANK = {"primary": 3, "secondary": 2, "tertiary": 1}
TURN_PAD = float(getattr(M.C, "TURN_PAD", 6.0))   # m que la explanada de giro de un final de mapa sobresale de la calzada
VERGE_W = 4.0
VERGE_DROP = 0.30        # m que baja el arcén verde en sus 4 m (cuneta tendida, ~7 %: se puede volver a la calzada)


def log(*a):
    print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


# ------------------------------------------------------------------------------ terreno base
def load_dem():
    meta = json.loads(M.DEM_META.read_text(encoding="utf-8"))
    h = gaussian_filter(np.load(M.DEM_NPY), 1.2)
    def sample(lx, ly):  # coordenadas locales de la ventana
        x = np.asarray(lx) + WIN["x0"]; y = np.asarray(ly) + WIN["y0"]
        return map_coordinates(h, [(y - meta["y0"]) / meta["res"], (x - meta["x0"]) / meta["res"]], order=1, mode="nearest")
    # extensión cubierta por el MDT: los bordes de los píxeles (meta x0/y0 son centros), no los centros; si no, las
    # teselas de 250 m (ceil/floor) se quedaban a 750 m fuera de la ventana en vez de 1 km (hueco con el horizonte)
    r2 = meta["res"] / 2
    ext = (meta["x0"] - WIN["x0"] - r2, meta["y0"] - WIN["y0"] - r2,
           meta["x0"] - WIN["x0"] + (meta["shape"][1] - 1) * meta["res"] + r2,
           meta["y0"] - WIN["y0"] + (meta["shape"][0] - 1) * meta["res"] + r2)
    return sample, ext


# ------------------------------------------------------------------------------ rasantes
def design_profile(t, gmax, anchors=(), ds=10.0, smooth=120.0, w_anchor=60.0, w=None):
    """Mínimos cuadrados frente al terreno, |pendiente| <= gmax, acuerdos suaves y anclajes (índice, cota).
    w: peso del ajuste al terreno por muestra (casi 0 en puentes y túneles: ahí manda el acuerdo suave)."""
    s_full = np.arange(len(t)) * STEP
    s_c = np.arange(0, s_full[-1] + ds, ds)
    if len(s_c) < 3:
        return t.copy()
    t_c = np.interp(s_c, s_full, t)
    n = len(s_c); m = n - 1
    fit = np.zeros((n, m + 1)); fit[:, 0] = 1.0
    fit[1:, 1:] = np.tril(np.ones((m, m))) * ds
    dif = np.zeros((m - 1, m + 1)); i = np.arange(m - 1)
    dif[i, i + 1], dif[i, i + 2] = -smooth, smooth
    wc = np.ones(n) if w is None else np.interp(s_c, s_full, w)
    rows, rhs = [fit * wc[:, None], dif], [t_c * wc, np.zeros(m - 1)]
    for idx, z in anchors:
        c = min(int(round(idx * STEP / ds)), n - 1)
        rows.append(fit[c:c + 1] * w_anchor); rhs.append([z * w_anchor])
    g = np.full(m, gmax) if np.isscalar(gmax) else np.interp(s_c[:-1] + ds / 2, s_full, gmax)
    sol = lsq_linear(np.vstack(rows), np.concatenate(rhs),
                     bounds=(np.r_[-np.inf, -g], np.r_[np.inf, g]), method="bvls")
    z = np.interp(s_full, s_c, fit @ sol.x)
    return gaussian_filter1d(z, 3, mode="nearest")


CORNER_MARGIN = 1.5   # m: radio mínimo del eje = semiancho de la clase + esto (round_corners)


def _circ_r(P):
    """Radio de la circunferencia por cada vértice y sus dos vecinos (inf en los extremos)."""
    a, b, c = P[:-2], P[1:-1], P[2:]
    ab = np.linalg.norm(b - a, axis=1); bc = np.linalg.norm(c - b, axis=1); ca = np.linalg.norm(a - c, axis=1)
    cr = np.abs((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0])
    return np.r_[np.inf, ab * bc * ca / np.maximum(2 * cr, 1e-12), np.inf]


def round_corners(P, rmin, iters=60):
    """Redondea las esquinas del eje más cerradas que rmin (esquinas de calle de OSM, radio 1-4 m): suavizado local
    solo en esos vértices y sus vecinos, extremos fijos (cruces). Con el semiancho mayor que el radio, el lado de
    dentro de la curva se doblaba sobre sí mismo (pico de asfalto) y, aun deshecho el bucle, las dos ramas de la esquina
    se tocaban en un punto separadas 4 m de eje: pliegue de 20-40 cm en el vértice interior si la calle sube."""
    P = np.array(P, float)
    if len(P) < 7:
        return P, 0
    moved = np.zeros(len(P), bool)
    for _ in range(iters):
        bad = _circ_r(P) < rmin
        bad[:3] = bad[-3:] = False
        if not bad.any():
            break
        m = bad.copy()
        for k in (1, 2):
            m[k:] |= bad[:-k]; m[:-k] |= bad[k:]
        m[:2] = m[-2:] = False
        Q = P.copy()
        Q[1:-1][m[1:-1]] = 0.25 * P[:-2][m[1:-1]] + 0.5 * P[1:-1][m[1:-1]] + 0.25 * P[2:][m[1:-1]]
        P = Q; moved |= m
    return P, int(moved.sum())


def untangle(P, t, W=40):
    """Polilínea paralela al eje (borde de calzada o de arcén) sin los bucles que forma por el lado de dentro de una
    curva más cerrada que su distancia al eje: cada bucle se sustituye por el punto donde se corta a sí misma. Las
    filas de la malla que van a ese borde convergen en abanico en ese punto en vez de cruzarse (antes, en las esquinas
    de calle de radio 3-5 m, un pico de asfalto doblado con escalones de 30-40 cm y rendijas). t: tangente del eje."""
    P = np.array(P, float)
    if len(P) < 4:
        return P
    back = np.flatnonzero((np.diff(P, axis=0) * t[:-1]).sum(1) <= 0)       # tramos del borde que van hacia atrás
    done = -1
    for b in back:
        if b <= done:
            continue
        lo, hi = max(0, b - W), min(len(P) - 2, b + W)
        I = np.arange(lo, b + 1); J = np.arange(b, hi + 1)
        a0, a1 = P[I][:, None], P[I + 1][:, None]; b0, b1 = P[J][None], P[J + 1][None]
        da, db = a1 - a0, b1 - b0
        den = da[..., 0] * db[..., 1] - da[..., 1] * db[..., 0]
        w_ = b0 - a0
        ok_ = np.abs(den) > 1e-12
        den_ = np.where(ok_, den, 1.0)
        u = (w_[..., 0] * db[..., 1] - w_[..., 1] * db[..., 0]) / den_
        v = (w_[..., 0] * da[..., 1] - w_[..., 1] * da[..., 0]) / den_
        hit = ok_ & (u >= 0) & (u <= 1) & (v >= 0) & (v <= 1) & (J[None] >= I[:, None] + 2)
        if not hit.any():
            continue
        ii, jj = np.nonzero(hit)
        k = int(np.argmax(J[jj] - I[ii]))                                    # el bucle más grande
        i, j = I[ii[k]], J[jj[k]]
        X = P[i] + u[ii[k], jj[k]] * (P[i + 1] - P[i])
        P[i + 1:j + 1] = X
        done = j
    return P


class Stroke:
    def __init__(self, d):
        self.id, self.ref, self.cls = d["id"], d["ref"], d["cls"]
        self.ends = d["ends"]
        self.ring = bool(d.get("ring", False))              # arco de una rotonda entera (network.py)
        self.exit_s = {}                                    # extremo -> s donde sale entera de la principal (cruces)
        self.xy = np.array(d["pts"], float)
        self.rounded = 0                                   # vértices movidos al redondear esquinas cerradas
        if not self.ring:
            self.xy, self.rounded = round_corners(self.xy, SECTIONS[self.cls]["hw"] + CORNER_MARGIN)
        seg = np.linalg.norm(np.diff(self.xy, axis=0), axis=1)
        self.s = np.concatenate([[0], np.cumsum(seg)])
        t = np.gradient(self.xy, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-12
        self.t = t
        self.left = np.column_stack([-t[:, 1], t[:, 0]])
        head = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
        self.k = gaussian_filter1d(np.gradient(head) / np.maximum(np.gradient(self.s), 1e-6), 2)
        sec = SECTIONS[self.cls]
        # semiancho por punto: medido en la ortofoto (widths.json, tools/road_widths.py) o el de la clase.
        # hw = el máximo de la vía (holguras); la calzada se genera con hw y se escala fila a fila por q = hwv / hw
        self.hwv = widthmap.halfwidths(self.ref, self.xy, sec["hw"])
        self.hw = float(self.hwv.max())
        self.q = self.hwv / self.hw
        self.z = None
        self._edges = {}; self._cusp = {}
        self.tree = cKDTree(self.xy)
        self.keep = np.ones(len(self.xy), bool)          # muestras que se mallan (recorte en cruces)
        # filas de la malla de la calzada: las de keep más las que se meten JUNCTION_OVERLAP m en la principal (por
        # debajo de su superficie), para que no quede hueco entre el borde de la principal y la primera fila
        self.mesh_keep = np.ones(len(self.xy), bool)
        self.verge_skip = {+1: np.zeros(len(self.xy), bool), -1: np.zeros(len(self.xy), bool)}
        # filas sin arcén porque ese lado va aún dentro de otra calzada (cruces): llevan un arcén hundido (verge_mesh)
        self.verge_sunk = {+1: np.zeros(len(self.xy), bool), -1: np.zeros(len(self.xy), bool)}
        self.verge_w = {+1: np.full(len(self.xy), 99.0), -1: np.full(len(self.xy), 99.0)}   # anchura libre (cruces)
        self.zover = None                                  # cotas forzadas por calzada principal
        self.e = np.zeros(len(self.xy))                    # peralte (surface.superelevation)
        self.structs = []                                  # puentes y túneles (structures.py)
        SX._init_flags(self)

    def edge_xy(self, side, extra=None):
        """Puntos del borde side (±1) a hwv (+ extra, m por fila) del eje, sin bucles por dentro de las curvas
        cerradas (untangle). Las columnas de la calzada y del arcén van del eje (o del borde) hacia estos puntos."""
        if extra is None:
            if side not in self._edges:
                raw = self.xy + (side * self.hwv)[:, None] * self.left
                E = untangle(raw, self.t)
                # filas cuyo borde se ha juntado en un mismo punto (vértice interior de una esquina cerrada)
                grp = np.full(len(E), -1)
                ch = np.flatnonzero(np.linalg.norm(E - raw, axis=1) > 1e-9)
                g = -1
                for k, i in enumerate(ch):
                    if k == 0 or i != ch[k - 1] + 1 or np.linalg.norm(E[i] - E[ch[k - 1]]) > 1e-9:
                        g += 1
                    grp[i] = g
                self._edges[side] = E; self._cusp[side] = grp
            return self._edges[side]
        return untangle(self.xy + (side * (self.hwv + extra))[:, None] * self.left, self.t)

    def cusp_z(self, side):
        """Cota única (por fila; NaN fuera) del borde en los vértices interiores de las esquinas cerradas, donde
        varias filas acaban en el mismo punto (edge_xy): la media de sus cotas de borde con el desplazamiento del firme.
        Con la de cada fila, el mismo punto tenía hasta 40 cm de diferencia entre triángulos (escalón en la esquina)."""
        self.edge_xy(side)
        grp = self._cusp[side]
        zc = np.full(len(self.xy), np.nan)
        for g in range(grp.max() + 1):
            rows = np.flatnonzero(grp == g)
            ze = self.edge_z(rows, side) + surface.displacement(self, self.s[rows], np.array([side * self.hw]),
                                                                 self.surf_fade[rows])[:, 0]
            zc[rows] = ze.mean()
        return zc

    def lat_z(self, idx, o):
        """Cota de la calzada (sin irregularidades) a la distancia lateral o del eje (+ izquierda). En las filas de un
        empalme (zover: plano de la principal y transición hasta la rasante propia, hasta 120 m del cruce) la de esas
        columnas, como la malla: con la rasante propia, arcenes, guardarraíles y señales quedaban hasta 0,4 m por
        encima o por debajo del asfalto junto a los cruces."""
        z = self.z[idx] + surface.section(self.e[idx], o)
        if self.zover is None:
            return z
        idx_b, o_b = np.broadcast_arrays(np.asarray(idx), np.asarray(o, float))
        zo = self.zover[idx_b]
        ok = ~np.isnan(zo).any(-1)
        if not ok.any():
            return z
        z = np.array(np.broadcast_to(z, idx_b.shape), float)
        hw = self.hwv[idx_b][ok]; oo = o_b[ok]
        oc = np.clip(oo, -hw, hw)
        u = (oc / hw + 1) * 2                                  # columnas en -1, -1/2, 0, 1/2, 1 semiancho
        i0 = np.clip(np.floor(u).astype(int), 0, 3); f = u - i0
        zr = zo[ok]; k = np.arange(len(i0))
        zz = zr[k, i0] * (1 - f) + zr[k, i0 + 1] * f
        e = self.e[idx_b][ok]
        z[ok] = zz + surface.section(e, oo) - surface.section(e, oc)      # fuera del borde, la sección sigue
        return z if z.ndim else float(z)

    def edge_z(self, idx, side):
        return self.lat_z(idx, side * self.hwv[idx])

    def surface_z(self, idx, lateral):
        return self.z[idx] - CROWN * np.minimum(np.abs(lateral), self.hwv[idx])


def solve_profiles(strokes, sample, nodes):
    # las rotondas enteras primero: son la vía principal de todas sus ramas (y casi planas)
    base = sorted(strokes, key=lambda st: (not st.ring, -RANK[st.cls], -st.s[-1]))
    # una vía que acaba en mitad de otra de igual o mayor rango se resuelve después de ella (si no, la principal
    # se ancla a la cota de la secundaria: una secundaria resuelta antes que su principal en un mapa de prueba); ciclos: orden base
    deps = {}
    for st in base:
        dd = set()
        for k, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            q = st.xy[0 if k == 0 else -1]
            for o in base:
                if o is st or RANK[o.cls] < RANK[st.cls] or (st.ring and not o.ring):
                    continue
                d, j = o.tree.query(q)
                if d < 15 and 3 < j < len(o.xy) - 4:
                    dd.add(id(o))
        deps[id(st)] = dd
    order, left = [], list(base)
    while left:
        done = {id(o) for o in order}
        st = next((o for o in left if deps[id(o)] <= done), left[0])
        order.append(st); left.remove(st)
    solved = []
    for st in order:
        lat = [-(st.hw - 1), 0, st.hw - 1]
        z_nat = np.mean([sample(st.xy[:, 0] + o * st.left[:, 0], st.xy[:, 1] + o * st.left[:, 1]) for o in lat], axis=0)
        anchors = []
        for k, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            idx = 0 if k == 0 else len(st.xy) - 1
            for o in solved:
                d, j = o.tree.query(st.xy[idx])
                if d < 15:
                    anchors.append((idx, float(o.z[j])))
                    # mientras la secundaria va pegada a la principal (cruce oblicuo, en Y), su rasante es la de la
                    # principal: anclajes a lo largo del solape; si no, al salir de ella hay que corregir de golpe
                    # la diferencia entre las dos rasantes (quiebro de 1 m en una Y a 15°)
                    step = 1 if k == 0 else -1
                    i = idx + step
                    while 0 < i < len(st.xy) - 1 and abs(st.s[i] - st.s[idx]) < 80:
                        d2, j2 = o.tree.query(st.xy[i])
                        if d2 > o.hw + st.hw + 1.0:
                            break
                        if abs(st.s[i] - st.s[idx]) >= 5 and i % 2 == 0:
                            anchors.append((i, float(o.z[j2]) - CROWN * min(d2, o.hw)))
                        i += step
                    break
        # vías ya resueltas que terminan sobre este trazo (en mitad de su recorrido)
        for o in solved:
            for k, n in enumerate(o.ends):
                if not isinstance(n, int):
                    continue
                oi = 0 if k == 0 else len(o.xy) - 1
                d, j = st.tree.query(o.xy[oi])
                if d < 15 and all(abs(j - a) > 5 for a, _ in anchors):
                    anchors.append((int(j), float(o.z[oi])))
        # rellano en los extremos que desembocan en una vía ya resuelta: 3 % los primeros 15 m, transición hasta 45 m
        gmax = np.full(len(st.xy), RING_GRADE if st.ring else MAX_GRADE[st.cls])
        for k, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            idx = 0 if k == 0 else len(st.xy) - 1
            if any(o.tree.query(st.xy[idx])[0] < 15 for o in solved):
                dj = np.abs(st.s - st.s[idx])
                landing = 0.03 + (MAX_GRADE[st.cls] - 0.03) * np.clip((dj - 15) / 30, 0, 1)
                gmax = np.minimum(gmax, landing)
        z_ref, w_fit = SX.profile_inputs(st, z_nat)
        zr = gaussian_filter1d(z_ref, 4, mode="nearest")
        if st.ring and not anchors and st.ends[0] == st.ends[-1] or st.ring and not anchors and                 any(o.ring and set(o.ends) == set(st.ends) for o in strokes if o is not st):
            # primera mitad de una rotonda: los dos extremos a la misma cota (la otra mitad cierra el anillo casi
            # plana; si no, le toca salvar sola el desnivel que deja esta)
            zm = float((zr[0] + zr[-1]) / 2)
            anchors = [(0, zm), (len(st.xy) - 1, zm)]
        st.z = design_profile(zr, gmax, anchors, w=w_fit)
        # extremos atados a dos vías ya resueltas con más desnivel del que permite la pendiente de la clase (tramo
        # corto entre un cruce y una rotonda): se repite con más pendiente; si no, el empalme
        # tendría que salvar la diferencia de golpe (quiebro de 1,9 m)
        ends_a = [(i, z) for i, z in anchors if i in (0, len(st.xy) - 1)]
        need = abs(ends_a[0][1] - ends_a[-1][1]) / max(st.s[-1], 1.0) if len(ends_a) == 2 else 0.0
        for f in (1.3, 1.7, 2.2):
            res = max([abs(st.z[i] - z) for i, z in ends_a] or [0.0])
            if res < 0.5 or st.ring or need < 0.85 * float(np.median(gmax)):
                break
            g0 = float(gmax.max())
            gmax = np.minimum(gmax * f, 0.20)
            st.z = design_profile(zr, gmax, anchors, w=w_fit)
            log(f"  rasante {st.ref}: no llega a sus dos extremos ({res:.1f} m) con {g0 * 100:.0f} %: "
                f"pendiente máxima {float(gmax.max()) * 100:.0f} %")
        st._pargs = (zr, gmax, list(anchors), w_fit)
        st.dev = st.z - z_nat
        solved.append(st)
        log(f"  rasante {st.ref:7} {st.s[-1] / 1000:5.2f} km  {st.z.min():5.0f}-{st.z.max():5.0f} m  "
            f"desvío p95 {np.percentile(np.abs(st.dev), 95):4.1f} m  anclajes {len(anchors)}")
    grade_separation(order, nodes)
    return order


def grade_separation(strokes, nodes):
    """Vías que se solapan en planta sin cruce en la red (una pasa por encima de la otra): la de arriba (la que va en
    puente o viaducto cubierto; si no, la más alta) se rehace una vez con anclajes a la cota de la de abajo más el
    gálibo, y donde no tiene estructura se le pone un puente."""
    # solo los cruces de verdad (nudos donde acaba alguna vía), no los vértices intermedios de la red
    ends = {e for st in strokes for e in st.ends if isinstance(e, int)}
    npts = np.array([(n["x"], n["y"]) for n in nodes if n["id"] in ends]) if nodes else np.zeros((0, 2))
    ntree = cKDTree(npts) if len(npts) else None
    # GRADE_SEP_REMOVE (config): puntos UTM donde un solape en planta NO es un paso a distinto nivel (bifurcaciones en
    # las que las calzadas se tocan más allá de 30 m del nudo, p. ej. con anchos medidos en la ortofoto)
    no_sep = np.array([(x - WIN["x0"], y - WIN["y0"]) for x, y in getattr(M.C, "GRADE_SEP_REMOVE", [])]).reshape(-1, 2)
    def near(st, i, k=20):
        return [s_ for s_ in st.structs if s_.i0 - k <= i <= s_.i1 + k]
    def struct_at(st, i):
        # las estructuras a +-40 m (OSM parte el paso en trozos: galería en capa -1 y puente en capa 1 seguidos):
        # manda el puente si lo hay
        lst = near(st, i)
        return next((s_ for s_ in lst if s_.osm_kind in ("bridge", "cbridge")), lst[0] if lst else None)
    def kind_at(st, i):
        s_ = struct_at(st, i)
        return s_.osm_kind if s_ is not None else None
    def layer_at(st, i):
        ls = []
        for s_ in near(st, i):
            try:
                ls.append(int(s_.tags.get("layer", 0)))
            except ValueError:
                pass
        return max(ls) if ls else 0
    extra = {id(st): [] for st in strokes}
    for a in strokes:
        for b in strokes:
            if a is b:
                continue
            d, j = b.tree.query(a.xy)
            ov = (d < a.hwv + b.hwv[j] + 0.5) & a.keep & b.keep[j]
            if ntree is not None:
                ov &= ntree.query(a.xy)[0] > 30
            idx = np.flatnonzero(ov)
            if not len(idx):
                continue
            for r in np.split(idx, np.flatnonzero(np.diff(idx) > 2) + 1):
                if len(r) < 2:
                    continue
                ka, kb = kind_at(a, int(r[len(r) // 2])), kind_at(b, int(j[r[len(r) // 2]]))
                if "tunnel" in (ka, kb):
                    continue                                  # bajo un túnel no hay conflicto
                ia, ib = int(r[len(r) // 2]), int(j[r[len(r) // 2]])
                la, lb = layer_at(a, ia), layer_at(b, ib)
                mound = False
                if la != lb:                                  # la capa de OSM manda
                    if la < lb:
                        continue
                elif kb == "gallery" and ka is None:
                    mound = True                              # a pasa por encima de la galería de b, sobre un montículo
                elif ka == "gallery" and kb is None:
                    continue                                  # se trata desde b
                else:
                    bridge_a, bridge_b = ka in ("bridge", "cbridge"), kb in ("bridge", "cbridge")
                    if bridge_b and not bridge_a:
                        continue                              # se trata desde b
                    if not bridge_a and not bridge_b and a.z[r].mean() < b.z[j[r]].mean():
                        continue
                    # sin puente, galería ni capa en OSM y casi a la misma cota: dos vías que se tocan a nivel sin nudo
                    # en la red (enlaces que pasan junto a una carretera provincial), no un paso elevado
                    if not bridge_a and not bridge_b and abs(a.z[r].mean() - b.z[j[r]].mean()) < 4.0:
                        log(f"  solape a nivel sin estructura en OSM: {a.ref} / {b.ref} (UTM "
                            f"{a.xy[r[0], 0] + WIN['x0']:.0f} {a.xy[r[0], 1] + WIN['y0']:.0f}): sin paso elevado")
                        continue
                if ka == "gallery" and not mound:             # una galería que pasa por encima de otra vía va en alto
                    struct_at(a, ia).osm_kind = "cbridge"; ka = "cbridge"
                clear = (SX.T_CROWN + SX.T_COVER + 0.5) if mound else CLEAR_UNDER_M + (SX.CB_THICK if ka == "cbridge" else 1.2)
                target = b.z[j[r]] + clear
                if np.all(a.z[r] >= target - 0.2):
                    continue
                if len(no_sep) and cKDTree(no_sep).query(a.xy[r])[0].min() < 80:
                    log(f"  paso a distinto nivel descartado (GRADE_SEP_REMOVE): {a.ref} / {b.ref} en UTM "
                        f"{a.xy[r[0], 0] + WIN['x0']:.0f} {a.xy[r[0], 1] + WIN['y0']:.0f}")
                    continue
                if mound:
                    # túnel artificial en b bajo todo lo que ocupa a en alto (el paso y sus rampas, con su terraplén):
                    # filas de b a menos de semianchos + 2 x gálibo de las filas de a entre las rampas
                    ramp = int(clear / 0.10 / STEP)
                    rr = np.arange(max(0, r[0] - ramp), min(len(a.xy), r[-1] + ramp + 1))
                    near_b = b.tree.query_ball_point(a.xy[rr], a.hw + b.hw + 2 * clear)
                    jb = np.unique([q for lst in near_b for q in lst])
                    t0, t1 = int(jb.min()), int(jb.max())
                    tags = dict(struct_at(b, ib).tags)
                    keep_ = []
                    for s_ in b.structs:                      # los trozos que se solapan se recortan
                        if s_.i1 < t0 or s_.i0 > t1:
                            keep_.append(s_); continue
                        if s_.i0 < t0 - 2:
                            keep_.append(SX.Struct(b, s_.i0, t0 - 1, s_.osm_kind, dict(s_.tags), force=s_.force))
                        if s_.i1 > t1 + 2:
                            keep_.append(SX.Struct(b, t1 + 1, s_.i1, s_.osm_kind, dict(s_.tags), force=s_.force))
                    keep_.append(SX.Struct(b, t0, t1, "tunnel", tags, force="tunnel"))
                    b.structs = sorted(keep_, key=lambda s_: s_.i0)
                    ka = "mound"
                extra[id(a)].append((r, target, ka, b, clear))
    for a in strokes:
        if not extra[id(a)]:
            continue
        anchors = list(a._pargs[2])
        for r, target, ka, b, clear in extra[id(a)]:
            anchors += [(int(i), float(z)) for i, z in zip(r[::3], target[::3])]
            if ka is None:                                    # puente nuevo sobre la otra vía (en un montículo no)
                pad = int((b.hw + 6) / STEP)
                a.structs.append(SX.Struct(a, max(0, r[0] - pad), min(len(a.xy) - 1, r[-1] + pad), "bridge",
                                           {"name": f"paso sobre {b.ref}"}))
            log(f"  paso a distinto nivel: {a.ref} sobre {b.ref} ({(r[-1] - r[0]) * STEP:.0f} m, UTM "
                f"{a.xy[r[0], 0] + WIN['x0']:.0f} {a.xy[r[0], 1] + WIN['y0']:.0f}): {a.ref} a >= {clear:.1f} m por encima")
        a.structs.sort(key=lambda s_: s_.i0)
        a._pargs = (a._pargs[0], a._pargs[1], anchors, a._pargs[3])
        a.z = design_profile(*a._pargs[:3], w=a._pargs[3])

def _smooth01(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def find_main(st, strokes, p_end):
    """Vía principal en un extremo de trazo: la de mayor rango que pasa por el cruce."""
    best = None
    for o in strokes:
        if o is st:
            continue
        d, j = o.tree.query(p_end)
        if d > 15:
            continue
        passing = 8 < j < len(o.xy) - 9
        score = (2 if passing else 0) + RANK[o.cls] * 0.1 + (0.5 if (RANK[o.cls], o.s[-1]) > (RANK[st.cls], st.s[-1]) else 0)
        if best is None or score > best[0]:
            best = (score, o, j, passing)
    if best is None:
        return None
    _, main, j, passing = best
    if not passing:
        # dos trazos que se continúan punta con punta (la misma carretera cambia de nombre, una travesía...): no hay
        # cruce ni principal; cada uno acaba en el nudo y se empalman (sin esto se recortaba el menor 120 m)
        i_st = int(st.tree.query(p_end)[1])
        t_st = st.t[i_st] * (1 if i_st > len(st.xy) // 2 else -1)          # saliendo de st por ese extremo
        t_mn = main.t[j] * (1 if j < len(main.xy) // 2 else -1)            # entrando en main por el suyo
        if float(np.dot(t_st, t_mn)) > np.cos(np.radians(45)):
            return None
    if not passing and (RANK[main.cls], main.s[-1]) < (RANK[st.cls], st.s[-1]):
        return None    # en un encuentro de extremos, este trazo es el principal
    return main


BLEND = 20.0   # m de transición desde la cota de la principal a la rasante propia
JUNCTION_OVERLAP = 1.5   # m que la malla de la secundaria entra bajo la principal (sin huecos)
BLEND_GRADE = 0.04   # pendiente añadida máxima en la transición (si el desnivel es grande, se alarga)


FILL_SINK = 0.012   # m que los rellenos quedan por debajo de las calzadas a las que se pegan (sin parpadeo donde se solapan)


def _surface_z(st, q):
    """Cota teórica de la calzada de st en los puntos q (n, 2): la de su fila más cercana con el lateral recortado al
    borde (plano de la principal si la fila lo tiene, bombeo si no), y distancia de q a la calzada (fuera del borde o
    pasado un extremo)."""
    _, j = st.tree.query(q)
    rel = q - st.xy[j]
    la = (rel * st.left[j]).sum(1); al = (rel * st.t[j]).sum(1)
    hw = st.hwv[j]
    lc = np.clip(la, -hw, hw)
    z = st.z[j] - CROWN * np.abs(lc)
    if st.zover is not None:
        ok = ~np.isnan(st.zover[j]).any(1)
        if ok.any():
            u = (lc[ok] / hw[ok] + 1) * 2                       # columnas en -1, -1/2, 0, 1/2, 1 semiancho
            i0 = np.clip(np.floor(u).astype(int), 0, 3); f = u - i0
            zo = st.zover[j[ok]]
            k = np.arange(len(i0))
            z[ok] = zo[k, i0] * (1 - f) + zo[k, i0 + 1] * f
    past = np.where(j == 0, np.maximum(-al, 0), 0) + np.where(j == len(st.xy) - 1, np.maximum(al, 0), 0)
    return z, np.hypot(np.maximum(np.abs(la) - hw, 0), past)


def _blend_z(a, b, q):
    """Cota de un relleno entre las calzadas a y b: la de cada una en su borde, ponderada por la distancia a la otra."""
    za, da = _surface_z(a, q)
    zb, db = _surface_z(b, q)
    w = (db + 1e-3) / (da + db + 2e-3)
    return w * za + (1 - w) * zb


def _fill(poly, zfun, center, step=0.7):
    """Relleno de asfalto de contorno poly (no tiene por qué ser convexo ni estrellado): contorno cada 0,5 m y puntos
    interiores cada step m, triangulación de Delaunay sin los triángulos que se salen del contorno, y cota zfun en
    cada vértice. Un abanico desde una esquina con la cota interpolada a lo largo del contorno se montaba sobre sí
    mismo en contornos cóncavos y quedaba hasta 40 cm por debajo de las calzadas (en varios cruces de un mapa de prueba)."""
    from matplotlib.path import Path as MPath
    from scipy.spatial import Delaunay, cKDTree
    P = np.asarray(poly, float)
    keep = np.r_[True, np.linalg.norm(np.diff(P, axis=0), axis=1) > 1e-3]
    P = P[keep]
    if len(P) > 1 and np.linalg.norm(P[0] - P[-1]) < 1e-3:
        P = P[:-1]
    if len(P) < 3:
        return None
    B = []
    for p0, p1 in zip(P, np.roll(P, -1, axis=0)):
        n = max(1, int(np.ceil(np.linalg.norm(p1 - p0) / 0.5)))
        B.append(p0 + (p1 - p0) * (np.arange(n) / n)[:, None])
    B = np.vstack(B)
    path = MPath(np.vstack([P, P[:1]]), closed=True); tb = cKDTree(B)
    lo, hi = P.min(0), P.max(0)
    gx, gy = np.meshgrid(np.arange(lo[0] + step / 2, hi[0], step), np.arange(lo[1] + step / 2, hi[1], step))
    G = np.column_stack([gx.ravel(), gy.ravel()])
    if len(G):
        G = G[path.contains_points(G)]
        G = G[tb.query(G)[0] > 0.3] if len(G) else G
    pts = np.vstack([B, G])
    pts = pts[np.unique(np.round(pts, 3), axis=0, return_index=True)[1]]
    try:
        tri = Delaunay(pts).simplices
    except Exception:
        return None
    S0, S1 = P, np.roll(P, -1, axis=0)
    def on_edge(X):                                   # a menos de 2 cm de algún lado del contorno
        d = S1 - S0
        u = np.clip(((X[:, None, :] - S0[None]) * d[None]).sum(2) / ((d * d).sum(1)[None] + 1e-12), 0, 1)
        return (np.linalg.norm(X[:, None, :] - (S0[None] + u[..., None] * d[None]), axis=2) < 0.02).any(1)
    inside = lambda X: path.contains_points(X) | on_edge(X)
    mids = ((pts[tri] + pts[np.roll(tri, -1, axis=1)]) / 2).reshape(-1, 2)
    ok = inside(pts[tri].mean(1)) & inside(mids).reshape(-1, 3).all(1)
    tri = tri[ok]
    if not len(tri):
        return None
    return dict(poly=P, z=zfun(P) - FILL_SINK, center=np.asarray(center, float),
                mesh=(pts, zfun(pts) - FILL_SINK, tri), bnd=B, zb=zfun(B) - FILL_SINK)


def _on_asphalt(q, strokes, fillets, pad, own=None):
    """Puntos q que caen sobre una calzada mallada (a menos de pad m fuera de su borde) o dentro de un relleno."""
    from matplotlib.path import Path as MPath
    hit = np.zeros(len(q), bool)
    for o in strokes:
        d, j = o.tree.query(q)
        lat = np.abs(((q - o.xy[j]) * o.left[j]).sum(1))
        # pasado el final de la malla no hay asfalto (antes el borde de un disco de codo, delante del final de las dos
        # vías, contaba como asfalto y se quedaba sin arcén: escalón de 25 cm alrededor)
        u = ((q - o.xy[j]) * o.t[j]).sum(1)
        mk = np.r_[False, o.mesh_keep, False]
        first = ~mk[j]; last = ~mk[j + 2]                 # fila sin vecina mallada antes / después
        past = (first & (u < -0.3)) | (last & (u > 0.3))
        hit |= (lat < o.hwv[j] + pad) & (d < o.hwv[j] + 3) & o.mesh_keep[j] & ~past
    for f in fillets:
        if f is own:
            continue
        m = np.linalg.norm(q - f["center"], axis=1) < 60
        if m.any():
            hm = np.zeros(len(q), bool)
            hm[m] = MPath(f["poly"]).contains_points(q[m])
            hit |= hm
    return hit


def fillet_edges(strokes, fillets):
    """Borde libre de cada relleno (el que no está bajo ninguna calzada ni otro relleno), su normal hacia fuera y la
    anchura de arcén que cabe: ahí van un arcén verde (fillet_verge_mesh) y el talud del terreno (build_terrain),
    como en el borde de cualquier vía. Sin esto, junto a los rellenos el terreno se hundía bajo una franja de 3 m y
    quedaba un escalón de 0,2-3 m al salirse del asfalto en los cruces."""
    from matplotlib.path import Path as MPath
    from scipy.spatial import cKDTree
    for f in fillets:
        B = f["bnd"]; n = len(B)
        t = np.roll(B, -1, axis=0) - np.roll(B, 1, axis=0)
        t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
        area = 0.5 * np.sum(B[:, 0] * np.roll(B[:, 1], -1) - np.roll(B[:, 0], -1) * B[:, 1])
        nrm = np.column_stack([t[:, 1], -t[:, 0]]) * (1.0 if area > 0 else -1.0)      # hacia fuera
        maxw = np.full(n, VERGE_W)
        exposed = ~_on_asphalt(B, strokes, fillets, 0.1, own=f)
        own = MPath(f["poly"])
        blocked = lambda q, f=f, own=own: _on_asphalt(q, strokes, fillets, 0.4, own=f) | own.contains_points(q)
        w = _edge_widths(B, nrm, exposed, blocked, True)
        f["edge"] = dict(exposed=exposed, nrm=nrm, w=w)


def fillet_verge_mesh(f):
    """Arcén verde a lo largo del borde libre de un relleno: misma sección que verge_mesh (baja VERGE_DROP en VERGE_W)."""
    e = f.get("edge")
    if e is None:
        return []
    ok = e["exposed"] & (e["w"] >= 0.35)
    closed = f.get("closed", True)
    if not closed:
        ok = ok.copy()
    if ok.all() or not ok.any() or not closed:
        start = 0
    else:
        start = int(np.flatnonzero(~ok)[0])                    # recorrer el contorno cerrado desde un punto sin arcén
    order = np.roll(np.arange(len(ok)), -start)
    out = []
    idx = order[ok[order]]
    pos_ = np.flatnonzero(ok[order])
    for run in np.split(idx, np.flatnonzero(np.diff(pos_) > 1) + 1):
        if len(run) < 2:
            continue
        if ok.all() and closed:
            run = np.r_[run, run[:1]]
        w = e["w"][run]
        widths = [np.zeros(len(run)), np.minimum(0.5, w * 0.5), w]
        V = np.zeros((len(run), 3, 3))
        for c, ww in enumerate(widths):
            q = f["bnd"][run] + ww[:, None] * e["nrm"][run]
            V[:, c, 0], V[:, c, 2] = L(q[:, 0], q[:, 1])
            V[:, c, 1] = f["zb"][run] + FILL_SINK - VERGE_DROP * ww / VERGE_W
        vp = V.reshape(-1, 3)
        out.append((vp, None, orient_up(vp, strip_tris(len(run), 3))))
    return out


APRON_R = 30.0   # m alrededor de cada cruce en los que se sigue el contorno de la mancha de asfalto (apron_edges)
APRON_H = 0.25   # m: paso de la rejilla de la mancha


def _strip_poly(a, b):
    """Polígono de una franja entre dos bordes (n, 2): a de ida y b de vuelta."""
    return np.vstack([a, b[::-1]])


def apron_edges(strokes, fillets):
    """Arcén en el contorno real de la mancha de asfalto de cada cruce (unión de calzadas y rellenos) donde no lo cubre
    ya el arcén de una vía o de un relleno: donde se juntan varias calzadas (ramal que entra en una rotonda, Y cerrada,
    secundaria que se abre) el borde visible salta de una a otra y el arcén de cada una se quitaba porque choca con el
    asfalto de la otra, con un escalón de 20-30 cm hasta el terreno. Devuelve bordes con el formato de los rellenos
    (bnd, zb, edge, closed) para fillet_verge_mesh y build_terrain, más la mancha (mask) para saber qué es asfalto."""
    from matplotlib.path import Path as MPath
    from scipy.spatial import cKDTree
    import contourpy
    nodes = {n["id"]: np.array((n["x"], n["y"])) for n in NET["nodes"]}
    centers = []
    for st in strokes:
        for nd in st.ends:
            if isinstance(nd, int) and all(np.linalg.norm(nodes[nd] - c) > 20 for c in centers):
                centers.append(nodes[nd])
    out = []
    radius = lambda st: 1 / np.maximum(np.abs(st.k), 1e-4)
    for c in centers:
        R = APRON_R
        gx = np.arange(c[0] - R, c[0] + R + 1e-9, APRON_H); gy = np.arange(c[1] - R, c[1] + R + 1e-9, APRON_H)
        X, Y = np.meshgrid(gx, gy); G = np.column_stack([X.ravel(), Y.ravel()])
        A = np.zeros(len(G), bool); V = np.zeros(len(G), bool)
        zA = np.full(len(G), -np.inf)
        for st in strokes:
            near = np.flatnonzero(np.all(np.abs(st.xy - c) < R + 8, axis=1))
            if not len(near):
                continue
            for side in (1, -1):
                inner = (st.k * side) > 0
                maxw = np.minimum(np.where(inner, np.clip(0.8 * radius(st) - st.hwv, 0.6, VERGE_W), VERGE_W), st.verge_w[side])
                okv = st.keep & ~st.verge_skip[side] & ~st.no_verge & (maxw >= 0.35)
                rv = near[okv[near]]
                for run in np.split(rv, np.flatnonzero(np.diff(rv) > 1) + 1):
                    if len(run) < 2:
                        continue
                    e0 = st.xy[run] + (side * st.hwv[run])[:, None] * st.left[run]
                    e1 = st.xy[run] + (side * (st.hwv[run] + maxw[run]))[:, None] * st.left[run]
                    V |= MPath(_strip_poly(e0, e1)).contains_points(G)
            ra = near[st.mesh_keep[near]]
            for run in np.split(ra, np.flatnonzero(np.diff(ra) > 1) + 1):
                if len(run) < 2:
                    continue
                l_ = st.xy[run] + st.hwv[run][:, None] * st.left[run]
                r_ = st.xy[run] - st.hwv[run][:, None] * st.left[run]
                m = MPath(_strip_poly(l_, r_)).contains_points(G)
                if m.any():
                    A |= m
                    z_, _ = _surface_z(st, G[m])
                    zA[m] = np.maximum(zA[m], z_)
        for f in fillets + out:
            if np.linalg.norm(f["center"] - c) > R + 40:
                continue
            if "mesh" in f:
                m = MPath(f["poly"]).contains_points(G)
                if m.any():
                    A |= m
                    mp_, mz_, _ = f["mesh"]
                    dk, jk = cKDTree(mp_).query(G[m], k=3); wk = 1 / (dk + 0.05) ** 2
                    zA[m] = np.maximum(zA[m], (wk * mz_[jk]).sum(1) / wk.sum(1) + FILL_SINK)
            e = f.get("edge")
            if e is not None:
                okv = e["exposed"] & (e["w"] >= 0.35)
                for k in np.flatnonzero(okv & np.roll(okv, -1))[:: 1]:
                    k2 = (k + 1) % len(okv)
                    if not f.get("closed", True) and k2 == 0:
                        continue
                    a_ = f["bnd"][[k, k2]]; b_ = a_ + e["w"][[k, k2], None] * e["nrm"][[k, k2]]
                    V |= MPath(_strip_poly(a_, b_)).contains_points(G)
        if not A.any():
            continue
        Am = A.reshape(X.shape); Vm = V.reshape(X.shape); Zm = zA.reshape(X.shape)
        def look(M, q, default=False):
            i = np.round((q[:, 1] - gy[0]) / APRON_H).astype(int); j = np.round((q[:, 0] - gx[0]) / APRON_H).astype(int)
            ok = (i >= 0) & (i < M.shape[0]) & (j >= 0) & (j < M.shape[1])
            r = np.full(len(q), default, dtype=M.dtype)
            r[ok] = M[i[ok], j[ok]]
            return r
        lines = contourpy.contour_generator(gx, gy, Am.astype(float)).lines(0.5)
        for ln in lines:
            ln = np.asarray(ln, float)
            if len(ln) < 4:
                continue
            closed = np.linalg.norm(ln[0] - ln[-1]) < 1e-6
            seg = np.linalg.norm(np.diff(ln, axis=0), axis=1); sl = np.r_[0, np.cumsum(seg)]
            if sl[-1] < 2:
                continue
            ss = np.arange(0, sl[-1], 0.5)
            B = np.column_stack([np.interp(ss, sl, ln[:, 0]), np.interp(ss, sl, ln[:, 1])])
            from scipy.ndimage import uniform_filter1d
            B = uniform_filter1d(B, 3, axis=0, mode="wrap" if closed else "nearest")     # sin escalera de la rejilla
            t = np.gradient(B, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
            nrm = np.column_stack([t[:, 1], -t[:, 0]])
            flip = look(Am, B + 0.4 * nrm) & ~look(Am, B - 0.4 * nrm)
            nrm[flip] *= -1
            zb = look(Zm, B - 0.2 * nrm, -np.inf)
            # el contorno de la rejilla va a ±APRON_H/2 del borde real: el arcén empieza un poco bajo el asfalto
            B = B - 0.12 * nrm
            exposed = (~look(Am, B + 0.4 * nrm) & ~look(Vm, B + 0.4 * nrm) & np.isfinite(zb)
                       & (np.linalg.norm(B - c, axis=1) < R - VERGE_W - 1))
            if not exposed.any():
                continue
            blocked = lambda q: look(Am, q) | look(Vm, q)
            w = _edge_widths(B, nrm, exposed, blocked, closed)
            if not (w >= 0.35).any():
                continue
            out.append(dict(bnd=B, zb=np.where(np.isfinite(zb), zb, 0.0) - FILL_SINK, center=c.copy(), closed=closed,
                            edge=dict(exposed=exposed, nrm=nrm, w=w),
                            # para el terreno, la mancha encogida 0,75 m: la de 25 cm marcaba como asfalto puntos justo
                            # fuera del borde de un relleno, que perdían su talud y su techo (escalón de 55 cm)
                            mask=(gx[0], gy[0], binary_erosion(Am, iterations=3))))
    return out


def _edge_widths(B, nrm, exposed, blocked, closed=True):
    """Anchura de arcén en cada punto de un borde: hasta donde empieza otra cosa (blocked), sin pliegues en lo cóncavo
    (el borde exterior avanza en el sentido del de dentro), sin acercarse a otro tramo del borde y sin cruzarse."""
    from scipy.spatial import cKDTree
    n = len(B)
    free = np.full(n, VERGE_W); prev = 0.0
    for frac in (0.03, 0.08, 0.2, 0.35, 0.5, 0.65, 0.8, 1.0):
        hit = blocked(B + (frac * VERGE_W) * nrm)
        free = np.where(hit & (free >= VERGE_W), prev * VERGE_W * 0.85, free)
        prev = frac
    nb = lambda a, k: np.roll(a, k) if closed else np.r_[a[:1], a[:-1]] if k == 1 else np.r_[a[1:], a[-1:]]
    free = np.minimum(free, np.minimum(nb(free, 1), nb(free, -1)))
    w = np.where(exposed, free, 0.0)
    nxt = (lambda a: np.roll(a, -1, axis=0)) if closed else (lambda a: np.r_[a[1:], a[-1:]])
    dB = nxt(B) - B
    both = exposed & nxt(exposed)
    tB = cKDTree(B)
    for _ in range(40):
        O = B + w[:, None] * nrm
        dO = nxt(O) - O
        fold = both & ((dO * dB).sum(1) < 0.3 * (dB * dB).sum(1)) & ((w > 0.05) | (nxt(w) > 0.05))
        close = exposed & (w > 0.05) & (tB.query(O)[0] < 0.9 * w)
        a, b = B[:, None, :], O[:, None, :]; c, d = B[None, :, :], O[None, :, :]
        cr = lambda p, q, r: (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])
        X_ = (cr(a, b, c) * cr(a, b, d) < -1e-9) & (cr(c, d, a) * cr(c, d, b) < -1e-9)
        X_ &= (w[:, None] > 0.05) & (w[None, :] > 0.05)
        cross = X_.any(1)
        if not fold.any() and not close.any() and not cross.any():
            break
        prev_fold = np.r_[False, fold[:-1]] if not closed else np.roll(fold, 1)
        w = np.where(fold | prev_fold | close | cross, w * 0.8, w)
    return w


def resolve_junctions(strokes):
    """Empalme general (cualquier ángulo):
    - la secundaria toma la cota del plano de la calzada principal prolongado (bombeo y pendiente incluidos);
    - se elimina lo que queda entero dentro de la principal;
    - transición suave de BLEND m hasta su propia rasante tras salir de la principal;
    - rellenos de esquina desde el punto donde cada borde de la secundaria cruza el borde de la principal."""
    fillets = []
    for st in strokes:
        if st.zover is None:
            st.zover = np.full((len(st.xy), 5), np.nan)
    offs_rel = np.array([-1, -0.5, 0, 0.5, 1])
    for st in strokes:
        for k, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            end_i = 0 if k == 0 else len(st.xy) - 1
            main = find_main(st, strokes, st.xy[end_i])
            if main is None:
                continue
            gmain = np.gradient(main.z, main.s)
            dist = np.abs(st.s - st.s[end_i])
            rows = np.where(dist < 120)[0]
            rows = rows[np.argsort(dist[rows])]
            lat = np.zeros((len(rows), 5)); zpl = np.zeros((len(rows), 5)); jm = np.zeros((len(rows), 5), int)
            offs = offs_rel[None, :] * st.hwv[rows][:, None]          # columnas por fila (ancho variable)
            for c in range(5):
                p = st.xy[rows] + offs[:, c, None] * st.left[rows]
                _, jj = main.tree.query(p)
                la = ((p - main.xy[jj]) * main.left[jj]).sum(1)
                al = ((p - main.xy[jj]) * main.t[jj]).sum(1)
                # plano de la principal: cota de eje + pendiente local a lo largo + bombeo transversal
                zpl[:, c] = main.z[jj] + gmain[jj] * al - CROWN * np.abs(la)
                # proyección más allá del extremo de la principal: no está dentro de ella aunque quede cerca de su
                # eje prolongado (secundaria que empieza en el final de la principal y sigue en su prolongación:
                # una carretera tras una rotonda; el tope de abajo la hundía 0,85 m a 100 m)
                past = ((jj == 0) & (al < -2.0)) | ((jj == len(main.xy) - 1) & (al > 2.0))
                lat[:, c] = np.where(past, 1e6, np.abs(la)); jm[:, c] = jj
            mhw = main.hwv[jm]                                        # semiancho de la principal en cada punto
            inside_all = (lat < mhw + 0.2).all(1)
            out_all = (lat > mhw + 0.05).all(1)
            # recorte de lo que queda entero dentro de la principal (tramo inicial contiguo)
            first_out = int(np.argmax(~inside_all)) if (~inside_all).any() else len(rows)
            st.keep[rows[:first_out]] = False
            # la malla sí entra en la principal hasta JUNCTION_OVERLAP m de su borde: el recorte por filas enteras
            # (cada 1 m, oblicuas al borde) dejaba franjas de 1-1,5 m sin asfalto entre las dos vías
            deep = (lat < mhw - JUNCTION_OVERLAP).all(1)
            first_sh = int(np.argmax(~deep)) if (~deep).any() else len(rows)
            st.mesh_keep[rows[:max(first_sh - 1, 0)]] = False      # una fila más: van cada 2 m
            exit_r = int(np.argmax(out_all)) if out_all.any() else len(rows) - 1
            s_exit = dist[rows[exit_r]]
            if out_all.any():
                # donde la secundaria sale entera de la principal: ahí acaba el ceda / STOP pintado (en una entrada
                # oblicua o tangente, como la de una rotonda, el recorte deja filas que aún pisan el carril de la
                # principal y el ceda quedaba pintado en mitad del anillo)
                st.exit_s[k] = float(st.s[rows[exit_r]])
            # cotas: dentro de la principal, su plano (2 cm por debajo); al salir, rasante propia con su
            # pendiente, corrigiendo solo la diferencia de cota en el punto de salida (se desvanece en BLEND m)
            sink = -0.02 * (1 - _smooth01((lat - (mhw - 0.6)) / 1.2))
            own = st.z[rows][:, None] - CROWN * np.abs(offs)
            plane = zpl + sink
            delta = plane[exit_r] - own[exit_r]
            # transición más larga si la diferencia de cota es grande (<= BLEND_GRADE de pendiente añadida)
            blend = float(np.clip(np.abs(delta).max() / BLEND_GRADE * 1.5, BLEND, max(BLEND, 118.0 - s_exit)))
            if blend > BLEND + 1:
                log(f"  empalme largo: {st.ref} en {main.ref}, desnivel {np.abs(delta).max():.2f} m -> {blend:.0f} m")
            w = _smooth01((dist[rows] - s_exit) / blend)[:, None]
            beyond = (dist[rows] > s_exit)[:, None]
            zz = np.where(beyond, own + delta[None, :] * (1 - w), plane)
            # acuerdo vertical en la salida: misma pendiente que el plano de la principal en el borde,
            # que se funde con la propia en LC m (h(x) = a·x·(1 - x/LC)², h(0)=0, h'(0)=a, h(LC)=h'(LC)=0)
            if 0 < exit_r < len(rows) - 2:
                LC = 16.0
                dd = dist[rows[exit_r]] - dist[rows[exit_r - 1]] + 1e-6
                g_in = (plane[exit_r] - plane[exit_r - 1]) / dd
                d2 = dist[rows[exit_r + 1]] - dist[rows[exit_r]] + 1e-6
                g_own = (zz[exit_r + 1] - zz[exit_r]) / d2
                x = np.clip(dist[rows] - s_exit, 0, LC)[:, None]
                h = (g_in - g_own)[None, :] * x * (1 - x / LC) ** 2
                zz = np.where(beyond, zz + h, zz)
            # nunca por encima de la calzada principal donde se solapan (solo hasta la salida de la principal)
            cap = (lat < mhw) & (dist[rows] <= s_exit + 2.0)[:, None]
            zz = np.where(cap, np.minimum(zz, zpl - 0.01), zz)
            cur = st.zover[rows]
            st.zover[rows] = np.where(np.isnan(cur), zz, np.minimum(cur, zz))
            # arcenes de la secundaria: cada lado, nada mientras su borde va dentro de la principal (antes los dos hasta
            # que salía entera: en una Y cerrada el borde de fuera quedaba 15 m al aire, sin arcén y con escalón)
            for c, side in ((4, +1), (0, -1)):
                ins_c = lat[:, c] < mhw[:, c] + 0.3
                k_c = int(np.argmax(~ins_c)) if (~ins_c).any() else len(rows)
                st.verge_skip[side][rows[:min(k_c + 1, len(rows))]] = True
                st.verge_sunk[side][rows[:min(k_c + 1, len(rows))]] = True
            # rellenos de esquina en cada lado
            for c, sgn in ((4, +1), (0, -1)):
                outc = np.where(lat[:, c] > mhw[:, c])[0]
                if not len(outc):
                    continue
                iC = outc[0]
                rC = rows[iC]
                jC = jm[iC, c]
                C = st.xy[rC] + offs[iC, c] * st.left[rC]
                side_main = np.sign(((C - main.xy[jC]) * main.left[jC]).sum()) or 1.0
                rA = rows[np.argmin(np.abs(dist[rows] - (dist[rC] + 7.0)))]
                A = st.xy[rA] + offs_rel[c] * st.hwv[rA] * st.left[rA]
                along = np.sign(np.dot(sgn * st.left[rC], main.t[jC])) or 1.0
                ext = 7.0 / max(abs(np.dot(st.t[rC], main.left[jC])), 0.25)   # más largo en ángulos cerrados
                jB = int(np.clip(jC + along * round(min(ext, 25.0) / STEP), 0, len(main.xy) - 1))
                B = main.xy[jB] + side_main * main.hwv[jB] * main.left[jB]
                # esquina: donde el borde de la secundaria corta de verdad el borde de la principal (interpolado entre
                # la última fila dentro y la primera fuera). El pie de la perpendicular desde C dejaba una cuña sin
                # asfalto entre el relleno y la secundaria en cruces oblicuos o con la principal curva (rotondas)
                if iC > 0:
                    rP = rows[iC - 1]
                    E0 = st.xy[rP] + offs[iC - 1, c] * st.left[rP]
                    l0, l1 = lat[iC - 1, c] - mhw[iC - 1, c], lat[iC, c] - mhw[iC, c]
                    f_ = float(np.clip(-l0 / max(l1 - l0, 1e-6), 0, 1)) if l0 < 0 else 0.0
                    Cm = E0 + f_ * (C - E0)
                else:
                    Cm = main.xy[jC] + side_main * main.hwv[jC] * main.left[jC]
                tt = np.linspace(0, 1, 12)[:, None]
                curve = (1 - tt) ** 2 * A + 2 * (1 - tt) * tt * Cm + tt ** 2 * B
                poly = np.vstack([Cm, curve])
                # lado pegado a la secundaria: su borde (filas entre C y A) si se separa de la cuerda Cm-A (secundaria
                # curva): la cuerda dejaba una rendija entre el relleno y la calzada
                rr_ = rows[iC:np.flatnonzero(rows == rA)[0]] if (rows == rA).any() else rows[:0]
                if len(rr_) > 1:
                    Es = st.xy[rr_] + (offs_rel[c] * st.hwv[rr_])[:, None] * st.left[rr_]
                    ch = A - Cm; nrm = np.array([-ch[1], ch[0]]) / (np.linalg.norm(ch) + 1e-9)
                    sd = (Es - Cm) @ nrm
                    if np.abs(sd).max() > 0.03 and (np.sign(sd[np.abs(sd) > 0.03]) == np.sign(sd[np.argmax(np.abs(sd))])).all():
                        poly = np.vstack([Cm, Es, curve])
                # lado sobre la principal: su borde, no la cuerda B-Cm, si el borde se mete hacia la principal (lado
                # cóncavo de una curva): la cuerda quedaba fuera del asfalto
                js = np.arange(jB, jC, -1 if jB > jC else 1)[1:]
                if len(js):
                    Ej = main.xy[js] + side_main * main.hwv[js][:, None] * main.left[js]
                    ch = B - Cm; nrm = np.array([-ch[1], ch[0]]) / (np.linalg.norm(ch) + 1e-9)
                    toward_A = np.sign(np.dot(A - Cm, nrm)) or 1.0
                    sd = ((Ej - Cm) @ nrm) * toward_A
                    if (sd < -0.03).all():
                        poly = np.vstack([poly, Ej])
                f_ = _fill(poly, lambda X, a_=main, b_=st: _blend_z(a_, b_, X), Cm)
                if f_ is not None:
                    fillets.append(f_)
    fillets += elbow_fills(strokes)
    return fillets


def elbow_fills(strokes):
    """Nudo donde acaban dos vías formando ángulo y no pasa ninguna de largo (se continúan punta con punta, o una
    entra por el final de la otra): el lado exterior del codo quedaba sin asfalto (dos casos en un mapa
    de prueba de cruces). Abanico de radio el semiancho, como los rellenos de esquina."""
    ends = {}
    for st in strokes:
        for k, n in enumerate(st.ends):
            if isinstance(n, int):
                ends.setdefault(n, []).append((st, 0 if k == 0 else len(st.xy) - 1))
    out = []
    for n, lst in ends.items():
        if len(lst) != 2:
            continue
        (a, ia), (b, ib) = lst
        if a is b:
            continue
        if any(o is not a and o is not b and 8 < o.tree.query(a.xy[ia])[1] < len(o.xy) - 9
               and o.tree.query(a.xy[ia])[0] < o.hw + 1 for o in strokes):
            continue                                                    # pasa otra vía: ya hay principal
        # también si siguen casi rectas: las filas finales de las dos no coinciden (rendija de 0,1 m entre las
        # dos mitades del anillo de una rotonda)
        # disco de radio el semiancho alrededor del nudo (cubre el lado exterior del codo y lo que queda pasado el
        # final de una de las dos; por dentro queda bajo las dos calzadas)
        P = (a.xy[ia] + b.xy[ib]) / 2
        R = float(max(a.hwv[ia], b.hwv[ib]))
        ang = np.linspace(0, 2 * np.pi, 33)
        ring = P + R * np.column_stack([np.cos(ang), np.sin(ang)])
        f_ = _fill(ring[:-1], lambda X, a_=a, b_=b: _blend_z(a_, b_, X), P)
        if f_ is not None:
            out.append(f_)
    return out


def verge_conflicts(strokes, fillets):
    """Quita los arcenes que caen sobre asfalto: otras vías, la propia en horquillas, o rellenos de esquina."""
    from matplotlib.path import Path as MPath
    paths = [MPath(f["poly"]) for f in fillets]
    for st in strokes:
        radius = 1 / np.maximum(np.abs(st.k), 1e-4)
        for side in (1, -1):
            inner = (st.k * side) > 0
            maxw = np.where(inner, np.clip(0.8 * radius - st.hwv, 0.6, VERGE_W), VERGE_W)
            # anchura libre por fila: el arcén se recorta hasta donde empieza otra calzada o un relleno de
            # esquina (antes se quitaba entero y en los cruces quedaba un escalón hasta el terreno)
            free = maxw.copy()
            prev = 0.0
            far = np.zeros(len(st.xy), bool)          # pisa una calzada a otra cota (horquilla, paso elevado)
            for frac in (0.03, 0.08, 0.2, 0.35, 0.5, 0.65, 0.8, 1.0):
                o_ = side * (st.hwv + frac * maxw)
                pts = st.xy + o_[:, None] * st.left
                hit_any = np.zeros(len(st.xy), bool)
                for o in strokes:
                    d, j = o.tree.query(pts)
                    lat = np.abs(((pts - o.xy[j]) * o.left[j]).sum(1))
                    # 0,15 m fuera de la otra calzada (antes 0,4: en una Y cerrada los arcenes de las dos se anulaban
                    # y quedaba una franja sin arcén con escalón al terreno)
                    hit = (lat < o.hwv[j] + 0.15) & (d < o.hwv[j] + 3) & o.keep[j]
                    if o is st:
                        hit &= np.abs(j - np.arange(len(pts))) > 30
                    hit_any |= hit
                    far |= hit & (np.abs(o.z[j] - st.z) > 0.5)
                for pth, f in zip(paths, fillets):
                    m = np.linalg.norm(pts - f["center"], axis=1) < 40
                    if m.any():
                        hm = np.zeros(len(pts), bool)
                        hm[m] = pth.contains_points(pts[m], radius=0.5)
                        hit_any |= hm
                free = np.where(hit_any & (free >= maxw), prev * maxw * 0.85, free)
                prev = frac
            free = minimum_filter1d(free, 5, mode="nearest")
            st.verge_w[side] = free
            st.verge_skip[side] |= free < 0.35
            # junto a un cruce, donde el arcén pisa asfalto a la misma cota (la otra vía o un relleno), arcén hundido
            # (verge_mesh sunk): tapado por ese asfalto, cubre la punta del relleno donde acaba su arcén
            if fillets:
                dcf, _ = cKDTree(np.array([f["center"] for f in fillets])).query(st.xy)
                st.verge_sunk[side] |= (free < 0.35) & ~far & (dcf < 25)


# ------------------------------------------------------------------------------ mallas de carretera
def L(x, y):
    """Local (este, norte) -> KN5 (X, Z). AC usa Z hacia el SUR (sistema dextrógiro): Z = -norte."""
    return x - OX, OY - y


def W(X, Z):
    """KN5 (X, Z) -> local (este, norte)."""
    return X + OX, OY - Z


CHUNK_ROWS = 150   # 300 m por malla: AC descarta mallas por su esfera envolvente; piezas cortas = sin desapariciones


def chunked(idx):
    """Tramos contiguos de índices, partidos en piezas de CHUNK_ROWS filas (con una fila de solape)."""
    out = []
    for run in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1):
        if len(run) < 2:
            continue
        for a in range(0, len(run) - 1, CHUNK_ROWS):
            out.append(run[a:a + CHUNK_ROWS + 1])
    return out


def _cusp_cols(st, r, i0, f, Z, offs):
    """Columnas de borde de una rejilla de calzada (filas interpoladas i0 + f de las filas r): cota única en los
    vértices interiores de las esquinas cerradas (Stroke.cusp_z)."""
    f = np.asarray(f).reshape(-1)
    for side, c in ((1, int(np.argmax(offs))), (-1, int(np.argmin(offs)))):
        zc = st.cusp_z(side)[r]
        a, b = zc[i0], zc[i0 + 1]
        v = np.where(f < 1e-9, a, np.where(f > 1 - 1e-9, b, np.where(np.isfinite(a) & np.isfinite(b), a, np.nan)))
        Z[:, c] = np.where(np.isfinite(v), v, Z[:, c])
    return Z


def road_mesh(st, rows=None):
    """Calzada: filas cada 1 m (las muestras de 2 m interpoladas) y columnas en bordes y rodadas, con la sección
    teórica (bombeo o plano de la principal en los cruces) más las irregularidades del firme (surface.py)."""
    base = np.array([-st.hw, -st.hw / 2, 0, st.hw / 2, st.hw])
    offs = surface.columns(st.hw)
    pieces = []
    mk = getattr(st, "mesh_keep", st.keep)
    idx = np.where(mk if rows is None else mk & rows)[0]
    if len(idx) < 2:
        return pieces
    for r in chunked(idx):
        Zb = st.z[r][:, None] + surface.section(st.e[r][:, None], base[None, :] * st.q[r][:, None])
        if st.zover is not None:
            Zb = np.where(np.isnan(st.zover[r]), Zb, st.zover[r])
        n = len(r)
        uu = np.arange(0, n - 1 + 1e-9, 0.5)
        i0 = np.minimum(np.floor(uu).astype(int), n - 2); f = (uu - i0)[:, None]
        lerp = lambda A: A[i0] * (1 - f) + A[i0 + 1] * f
        xy = lerp(st.xy[r]); left = lerp(st.left[r]); left /= np.linalg.norm(left, axis=1, keepdims=True)
        sf = lerp(st.s[r][:, None])[:, 0]; fade = lerp(st.surf_fade[r][:, None])[:, 0]
        qf = lerp(st.q[r][:, None])[:, 0]                        # escala lateral por fila (ancho variable)
        Zf = lerp(Zb)
        Z = np.stack([np.interp(offs, base, row) for row in Zf]) + surface.displacement(st, sf, offs, fade)
        Z = _cusp_cols(st, r, i0, f, Z, offs)
        m, nc = len(uu), len(offs)
        P = np.zeros((m, nc, 3)); UV = np.zeros((m, nc, 2))
        EL, ER = lerp(st.edge_xy(1)[r]), lerp(st.edge_xy(-1)[r])      # bordes sin bucles en las curvas cerradas
        for c, o in enumerate(offs):
            q_ = xy + (abs(o) / st.hw) * ((EL if o > 0 else ER) - xy)
            P[:, c, 0], P[:, c, 2] = L(q_[:, 0], q_[:, 1])
            P[:, c, 1] = Z[:, c]
            UV[:, c, 0] = (o + st.hw) / (2 * st.hw)
            UV[:, c, 1] = sf / DASH
        pos = P.reshape(-1, 3); uv = UV.reshape(-1, 2)
        pieces.append((pos, uv, orient_up(pos, strip_tris(m, nc))))
    return pieces


def road_grid(st):
    """Rejilla completa de la calzada por tramos contiguos: [(s (m,), offs (nc,), P (m, nc, 3) en el KN5)].
    Misma interpolación que road_mesh: los calcos (decals.py) reutilizan sus vértices exactos."""
    base = np.array([-st.hw, -st.hw / 2, 0, st.hw / 2, st.hw])
    offs = surface.columns(st.hw)
    out = []
    idx = np.where(st.keep)[0]
    for r in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1):
        if len(r) < 2:
            continue
        Zb = st.z[r][:, None] + surface.section(st.e[r][:, None], base[None, :] * st.q[r][:, None])
        if st.zover is not None:
            Zb = np.where(np.isnan(st.zover[r]), Zb, st.zover[r])
        n = len(r)
        uu = np.arange(0, n - 1 + 1e-9, 0.5)
        i0 = np.minimum(np.floor(uu).astype(int), n - 2); f = (uu - i0)[:, None]
        lerp = lambda A: A[i0] * (1 - f) + A[i0 + 1] * f
        xy = lerp(st.xy[r]); left = lerp(st.left[r]); left /= np.linalg.norm(left, axis=1, keepdims=True)
        sf = lerp(st.s[r][:, None])[:, 0]; fade = lerp(st.surf_fade[r][:, None])[:, 0]
        qf = lerp(st.q[r][:, None])[:, 0]                        # escala lateral por fila (ancho variable)
        Z = np.stack([np.interp(offs, base, row) for row in lerp(Zb)]) + surface.displacement(st, sf, offs, fade)
        Z = _cusp_cols(st, r, i0, f, Z, offs)
        P = np.zeros((len(uu), len(offs), 3))
        EL, ER = lerp(st.edge_xy(1)[r]), lerp(st.edge_xy(-1)[r])      # los mismos vértices que road_mesh
        for c, o in enumerate(offs):
            q_ = xy + (abs(o) / st.hw) * ((EL if o > 0 else ER) - xy)
            P[:, c, 0], P[:, c, 2] = L(q_[:, 0], q_[:, 1])
            P[:, c, 1] = Z[:, c]
        out.append((sf, offs, P, fade))
    return out


VERGE_SUNK = 0.04    # m bajo la cota normal del arcén hundido de los cruces


def verge_mesh(st, side, sunk=False):
    """Arcén de un lado de la vía. sunk=True: el de las filas en las que ese lado va aún dentro de otra calzada
    (verge_sunk), VERGE_SUNK más bajo: queda tapado por el asfalto de la otra vía y por los rellenos, y asoma solo en
    la punta del relleno, donde acaba su arcén y antes no había nada (el terreno, de rejilla de 2,5 m, quedaba hasta
    45 cm bajo el borde)."""
    radius = 1 / np.maximum(np.abs(st.k), 1e-4)
    inner = (st.k * side) > 0
    maxw = np.where(inner, np.clip(0.8 * radius - st.hwv, 0.6, VERGE_W), VERGE_W)
    if sunk:
        sk = st.verge_sunk[side]
        sk = sk | np.r_[False, sk[:-1]] | np.r_[sk[1:], False]      # una fila más: empalma con el arcén normal
        ok = st.keep & sk & ~st.no_verge
    else:
        maxw = np.minimum(maxw, st.verge_w[side])
        ok = st.keep & ~st.verge_skip[side] & ~st.no_verge
    idx = np.where(ok)[0]
    out = []
    if len(idx) < 2:
        return out
    E_all, V_all = st.edge_xy(side), st.edge_xy(side, maxw)        # borde y borde exterior sin bucles (untangle)
    for run in chunked(idx):
        widths = [np.zeros(len(run)), np.minimum(0.5, maxw[run] * 0.5), maxw[run]]
        drops = [0.0, -VERGE_DROP * widths[1] / VERGE_W, -VERGE_DROP * maxw[run] / VERGE_W]
        E_, V_ = E_all[run], V_all[run]
        if sunk:
            drops = [d_ - VERGE_SUNK for d_ in drops]
        V = np.zeros((len(run), 3, 3)); U = np.zeros((len(run), 3, 2))
        edge_z = st.edge_z(run, side)
        # el borde del arcén sigue al borde deformado de la calzada (sin escalón)
        d_edge = surface.displacement(st, st.s[run], np.array([side * st.hw]), st.surf_fade[run])[:, 0]
        zc = st.cusp_z(side)[run]                    # vértice interior de una esquina cerrada: la cota de la calzada
        cz = np.isfinite(zc)
        edge_z = np.where(cz, zc - d_edge, edge_z)
        for c, (ww, dz) in enumerate(zip(widths, drops)):
            dz = dz + d_edge * (1.0, 0.5, 0.0)[c]
            q_ = E_ + (ww / np.maximum(maxw[run], 1e-6))[:, None] * (V_ - E_)
            V[:, c, 0], V[:, c, 2] = L(q_[:, 0], q_[:, 1])
            V[:, c, 1] = edge_z + dz
            U[:, c, 0] = (st.hwv[run] + ww) / 4.0
            U[:, c, 1] = st.s[run] / 4.0
        vp = V.reshape(-1, 3)
        out.append((vp, U.reshape(-1, 2), orient_up(vp, strip_tris(len(run), 3))))
    return out


VERGE_COVER = 0.04   # m que el borde exterior del arcén queda sobre el terreno


def drape_verge(p, tz, cover=VERGE_COVER):
    """Arcén (filas de 3 columnas: borde del asfalto, 0,5 m, ancho) apoyado en el terreno ya hecho: el borde de dentro
    sigue en el asfalto y el de fuera queda VERGE_COVER sobre el terreno (la columna del medio, en la recta entre los
    dos y nunca bajo el terreno). Con la cota de diseño, donde el terreno mezcla los taludes de dos vías a distinta
    cota (esquinas de los cruces) el borde exterior quedaba volando hasta 1 m sobre él."""
    P = np.asarray(p, float).reshape(-1, 3, 3).copy()
    x, y = W(P[:, :, 0], P[:, :, 2])
    h = tz(x, y)
    zin = P[:, 0, 1]
    zo = np.where(np.isfinite(h[:, 2]), h[:, 2] + cover, P[:, 2, 1])
    w1 = np.hypot(P[:, 1, 0] - P[:, 0, 0], P[:, 1, 2] - P[:, 0, 2])
    w2 = np.hypot(P[:, 2, 0] - P[:, 0, 0], P[:, 2, 2] - P[:, 0, 2])
    zm = zin + (zo - zin) * w1 / np.maximum(w2, 1e-6)
    zm = np.where(np.isfinite(h[:, 1]), np.maximum(zm, h[:, 1] + cover), zm)
    P[:, 1, 1] = zm; P[:, 2, 1] = zo
    return P.reshape(-1, 3)


def fillet_mesh(fillets):
    pos, tris = [], []
    for f in fillets:
        base = len(pos)
        pts, zs, tri = f["mesh"]
        for (x, y), z in zip(pts, zs):
            pos.append([*L(x, y), z])
        tris += (np.asarray(tri) + base).tolist()
    if not pos:
        return None
    P = np.array(pos, float)[:, [0, 2, 1]]   # (este, norte, altura) -> (X, Y, Z) del KN5
    return P, P[:, [0, 2]] / 6.0, orient_up(P, np.array(tris))


def mapend_meshes(st, end_i):
    """Explanada de giro y barrera de hormigón al final de una vía en el borde del mapa."""
    t = st.t[end_i] * (1 if end_i == len(st.xy) - 1 else -1)   # hacia fuera
    left = np.array([-t[1], t[0]])
    p = st.xy[end_i]; z0 = st.z[end_i]
    back = st.xy[max(0, end_i - 10)] if end_i > 0 else st.xy[min(len(st.xy) - 1, 10)]
    grade = (z0 - st.z[max(0, end_i - 10)] if end_i > 0 else z0 - st.z[min(len(st.xy) - 1, 10)]) / (np.linalg.norm(p - back) + 1e-6)
    R = st.hwv[end_i] + TURN_PAD
    c = p - t * (R * 0.4)
    ang = np.linspace(0, 2 * np.pi, 33)[:-1]
    ring = c + R * np.column_stack([np.cos(ang), np.sin(ang)])
    def zf(q):
        return z0 + grade * np.dot(q - p, t) - 0.02
    pos = [[*L(*c), zf(c)]] + [[*L(*q), zf(q)] for q in ring]
    tris = [[0, 1 + i, 1 + (i + 1) % 32] for i in range(32)]
    P = np.array(pos)[:, [0, 2, 1]]
    pad = (P, P[:, [0, 2]] / 6.0, orient_up(P, np.array(tris)))
    # barrera: arco de 140° delante, 0,8 m de alto
    a0 = np.arctan2(t[1], t[0])
    arc = np.linspace(a0 - np.radians(70), a0 + np.radians(70), 15)
    wall_pos, wall_tris = [], []
    for i, a in enumerate(arc):
        q = c + (R + 0.3) * np.array([np.cos(a), np.sin(a)])
        zq = zf(q)
        for dz in (-0.3, 0.8):
            wall_pos.append([*L(*q), zq + dz])
    nv = len(wall_pos)
    for i in range(len(arc) - 1):
        a, b = 2 * i, 2 * i + 2
        wall_tris += [[a, a + 1, b], [b, a + 1, b + 1]]                         # cara 1
        wall_tris += [[nv + a, nv + b, nv + a + 1], [nv + b, nv + b + 1, nv + a + 1]]  # cara 2 (vértices propios)
    W = np.array(wall_pos)[:, [0, 2, 1]]
    W = np.vstack([W, W])
    uvw = np.column_stack([np.arange(len(W)) // 2 * 0.5, (np.arange(len(W)) % 2) * 1.0])
    return pad, (W, uvw, np.array(wall_tris))


# ------------------------------------------------------------------------------ terreno
SHOULDER_REACH = 60.0     # m desde el eje hasta donde el terreno se adapta a la carretera
MAX_SIDE_SLOPE = 0.22     # pendiente transversal objetivo del talud fuera de la cuneta


def TERRAIN_DROP(rel):
    """Bajada del terreno bajo el arcén verde respecto al borde de la calzada (6 cm bajo la malla de arcén: donde
    no hay arcén, p. ej. en los cruces, el salto al salirse del asfalto es mínimo)."""
    return 0.08 + VERGE_DROP * np.clip(rel, 0, VERGE_W) / VERGE_W


def cols_z(zc, h_w, lat):
    """Cota de la superficie real en la posición lateral lat (recortada a ± h_w) a partir de sus 5 columnas (zc[..., 5]
    en -1, -½, 0, ½, 1 × h_w)."""
    zc = np.asarray(zc, float)
    u = np.clip(np.asarray(lat, float) / np.maximum(h_w, 1e-6), -1, 1) * 2 + 2
    i0 = np.clip(np.floor(u).astype(int), 0, 3); f = u - i0
    a = np.take_along_axis(zc, i0[..., None], -1)[..., 0]; b = np.take_along_axis(zc, i0[..., None] + 1, -1)[..., 0]
    return a * (1 - f) + b * f


def shoulder_z(z_r, h_w, rel, e=0.0, lat=0.0, zc=None):
    """Cota del terreno junto a la calzada: 0,25 m bajo el asfalto (rel < 0) y, desde el borde, TERRAIN_DROP bajo él
    (bajo la cuneta tendida hasta VERGE_W). Antes bajaba 0,25 m hasta 0,5 m fuera del borde: donde no hay arcén (cruces)
    quedaba un escalón de 25 cm al salirse del asfalto.
    e, lat: peralte del punto de eje más cercano y distancia lateral con signo (para saber qué borde es).
    zc: cotas reales de la fila en sus 5 columnas (con el plano de empalme zover): con ellas, cada borde a su cota."""
    side = np.where(np.asarray(lat) >= 0, 1.0, -1.0)
    if zc is not None:
        z_edge = cols_z(zc, h_w, side * h_w)
        z = z_edge - TERRAIN_DROP(rel)
        under = cols_z(zc, h_w, lat) - (0.08 + 0.17 * np.clip(-np.asarray(rel) / 1.5, 0, 1))
        return np.where(rel < 0.0, under, z)
    z_edge = z_r + surface.section(e, side * h_w)
    z = z_edge - TERRAIN_DROP(rel)
    # bajo el asfalto: 0,25 m, salvo en el último 1,5 m antes del borde (de 0,08 a 0,25): con la rejilla de 2,5-5 m, el
    # vértice de dentro a 0,25 m arrastraba el terreno del borde 20 cm por debajo donde no hay arcén que lo tape
    under = z_r + surface.section(e, np.clip(lat, -h_w, h_w)) - (0.08 + 0.17 * np.clip(-np.asarray(rel) / 1.5, 0, 1))
    return np.where(rel < 0.0, under, z)


def terrain_sampler(tiles, holes=None):
    """Cota exacta de la malla de terreno (misma triangulación que strip_tris) en coordenadas locales. Con holes
    (structures.portal_holes), NaN en las celdas quitadas."""
    lut = {(int(round(tx)), int(round(ty))): (res, H) for tx, ty, res, X, Y, H in tiles}
    def f(x, y):
        x = np.asarray(x, float); y = np.asarray(y, float)
        shp = x.shape; x = x.ravel(); y = y.ravel()
        out = np.full(len(x), np.nan)
        tx = (np.floor(x / 250) * 250).astype(int); ty = (np.floor(y / 250) * 250).astype(int)
        key = tx.astype(np.int64) * 1_000_003 + ty
        order = np.argsort(key, kind="stable")
        for grp in np.split(order, np.flatnonzero(np.diff(key[order])) + 1):
            if not len(grp):
                continue
            k_ = (int(tx[grp[0]]), int(ty[grp[0]]))
            if k_ not in lut:
                continue
            res, H = lut[k_]
            n = H.shape[0]
            u = (x[grp] - k_[0]) / res; v = (y[grp] - k_[1]) / res
            j = np.clip(np.floor(u).astype(int), 0, n - 2); i = np.clip(np.floor(v).astype(int), 0, n - 2)
            fu = u - j; fv = v - i
            a, b, c, d = H[i, j], H[i, j + 1], H[i + 1, j], H[i + 1, j + 1]
            out[grp] = np.where(fu + fv <= 1, a + (b - a) * fu + (c - a) * fv,
                                d + (c - d) * (1 - fu) + (b - d) * (1 - fv))
            if holes is not None and k_ in holes:
                out[grp] = np.where(holes[k_][i, j], np.nan, out[grp])
        return out.reshape(shp)
    return f


def build_terrain(sample, ext, strokes, fillets=(), shore=None, aprons=()):
    """Teselas de 250 m con resolución según la distancia a las carreteras, adaptadas a las rasantes."""
    def eff_z(st):
        # cota de eje equivalente a la superficie real: en los empalmes, el plano de la principal (zover) por
        # columnas; fuera de ellos, la rasante propia
        if st.zover is None:
            return st.z
        offs = np.array([-1, -0.5, 0, 0.5, 1])[None, :] * st.hwv[:, None]
        Zb = st.z[:, None] + surface.section(st.e[:, None], offs)
        Zb = np.where(np.isnan(st.zover), Zb, st.zover)
        return np.min(Zb + CROWN * np.abs(offs), axis=1)
    def cols(st):
        # cota real de la superficie en sus 5 columnas: en un empalme el plano de la principal inclina la secundaria
        # de lado y con una sola cota de eje (la mínima) el borde alto quedaba hasta 0,6 m sobre el terreno
        offs = np.array([-1, -0.5, 0, 0.5, 1])[None, :] * st.hwv[:, None]
        Zb = st.z[:, None] + surface.section(st.e[:, None], offs)
        return Zb if st.zover is None else np.where(np.isnan(st.zover), Zb, st.zover)
    # solo las muestras que se mallan: el tramo recortado de una secundaria dentro de la principal no existe
    # como calzada y su rasante propia (más baja) hundía el terreno alrededor del cruce
    keep = np.concatenate([st.keep for st in strokes])
    xy = np.vstack([st.xy for st in strokes])[keep]
    zr = np.concatenate([eff_z(st) for st in strokes])[keep]
    zc = np.vstack([cols(st) for st in strokes])[keep]
    hw = np.concatenate([st.hwv for st in strokes])[keep]
    lf = np.vstack([st.left for st in strokes])[keep]
    ee = np.concatenate([st.e for st in strokes])[keep]
    # puentes y túneles (structures.py): sus filas no adaptan el terreno. Bajo un tablero queda el terreno natural
    # (con el cono de tierras de los estribos) por debajo del fondo del tablero; sobre un túnel, el natural, que
    # cubre el tubo. El resto de reglas solo ven las filas normales.
    fr_all = np.concatenate([st.free for st in strokes])[keep]
    zb_all = np.concatenate([st.zb for st in strokes])[keep]
    wf_all = np.concatenate([np.where(st.free == 2, SX.tunnel_width(st), st.hwv + SX.CORNICE["viaduct"] + SX.PARAPET_T + 0.3)
                             for st in strokes])[keep]
    tree_all = cKDTree(xy)
    has_free = bool((fr_all > 0).any())
    # primera / última fila de cada tramo libre (-1 / +1): ahí solo cuentan los puntos del lado de dentro de la boca
    # o del estribo (si no, la ladera natural tapaba la calzada que sigue fuera: trinchera, galería pegada al túnel)
    def _ends(st):
        f = st.free > 0
        e = np.zeros(len(f), np.int8)
        e[f & ~np.r_[False, f[:-1]]] = -1
        e[f & ~np.r_[f[1:], False]] = 1
        return e
    end_all = np.concatenate([_ends(st) for st in strokes])[keep]
    t_all = np.vstack([st.t for st in strokes])[keep]
    nf = fr_all == 0
    xy_all = xy
    keep_n = [st.keep & (st.free == 0) for st in strokes]
    xy, zr, hw, lf, ee, zc = xy[nf], zr[nf], hw[nf], lf[nf], ee[nf], zc[nf]
    # muros (slopes.detect_walls): distancia del borde a la cara y si es de contención, por lado
    def wall_arr(side, up):
        return np.concatenate([(st.wall_up[side] if up else st.wall[side]) if hasattr(st, "wall")
                               else (np.zeros(len(st.xy), bool) if up else np.full(len(st.xy), np.nan))
                               for st in strokes])[keep][nf]
    woL, woR, wuL, wuR = wall_arr(1, False), wall_arr(-1, False), wall_arr(1, True), wall_arr(-1, True)
    whL = np.concatenate([st.wall_h[1] if hasattr(st, "wall_h") else np.zeros(len(st.xy)) for st in strokes])[keep][nf]
    whR = np.concatenate([st.wall_h[-1] if hasattr(st, "wall_h") else np.zeros(len(st.xy)) for st in strokes])[keep][nf]
    wmask = np.isfinite(woL) | np.isfinite(woR)
    has_wall = bool(wmask.any())
    wtree = cKDTree(xy[wmask]) if has_wall else None
    # explanadas de giro en los finales de mapa (mapend_meshes): el terreno va por debajo
    pads = []
    for st in strokes:
        for kk, nd in enumerate(st.ends):
            if nd == "mapend":
                end_i = 0 if kk == 0 else len(st.xy) - 1
                t = st.t[end_i] * (1 if end_i == len(st.xy) - 1 else -1)
                p = st.xy[end_i]; z0 = st.z[end_i]
                back = st.xy[max(0, end_i - 10)] if end_i > 0 else st.xy[min(len(st.xy) - 1, 10)]
                zb_ = st.z[max(0, end_i - 10)] if end_i > 0 else st.z[min(len(st.xy) - 1, 10)]
                grade = (z0 - zb_) / (np.linalg.norm(p - back) + 1e-6)
                R = st.hwv[end_i] + TURN_PAD
                pads.append((p - t * (R * 0.4), R, p, t, z0, grade))
    tree = cKDTree(xy)
    from matplotlib.path import Path as _MP
    # bordes libres de los rellenos de esquina (fillet_edges): cota del borde del asfalto
    fe = [(f["bnd"][f["edge"]["exposed"]], f["zb"][f["edge"]["exposed"]] + FILL_SINK) for f in list(fillets) + list(aprons)
          if "edge" in f]
    fe = [(a, b) for a, b in fe if len(a)]
    fe_tree = cKDTree(np.vstack([a for a, _ in fe])) if fe else None
    fe_z = np.concatenate([b for _, b in fe]) if fe else None
    # un árbol por trozo de ~50 m de vía (para mezclar perfiles donde se juntan varias). Por trozos y no por vía
    # entera: en una horquilla los dos brazos son la misma vía y el más cercano tapaba al otro (el talud del brazo
    # alto asomaba por encima del brazo bajo, hasta 1,7 m en horquillas)
    stroke_trees = []
    base_i = 0
    CH = 25
    for st, kn in zip(strokes, keep_n):
        n_s = int(kn.sum())
        for c0 in range(0, n_s, CH):
            c1 = min(n_s, c0 + CH + 1)                   # una muestra de solape entre trozos
            if c1 - c0 < 2 and c0 > 0:
                continue
            sxy = xy[base_i + c0:base_i + c1]
            stroke_trees.append(((*sxy.min(0), *sxy.max(0)), cKDTree(sxy), base_i + c0, c1 - c0))
        base_i += n_s
    # cruces: teselas de 2,5 m para que el terreno siga de cerca los bordes donde no hay arcén
    nodes_xy = {n["id"]: (n["x"], n["y"]) for n in NET["nodes"]}
    jpts = np.array([nodes_xy[nd] for st in strokes for nd in st.ends if isinstance(nd, int)]).reshape(-1, 2)
    x0, y0, x1, y1 = ext
    x0, y0 = np.ceil(x0 / 250) * 250, np.ceil(y0 / 250) * 250
    x1, y1 = np.floor(x1 / 250) * 250, np.floor(y1 / 250) * 250
    tiles = []
    for ty in np.arange(y0, y1, 250):
        for tx in np.arange(x0, x1, 250):
            cx, cy = tx + 125, ty + 125
            d, _ = tree_all.query([cx, cy])
            d -= 177
            inside = -50 < cx < WIN["w"] + 50 and -50 < cy < WIN["h"] + 50
            dj = np.min(np.hypot(jpts[:, 0] - cx, jpts[:, 1] - cy)) if len(jpts) else 1e9
            res = 2.5 if dj < 200 else 5.0 if d < 60 else 10.0 if d < 700 else (20.0 if inside else 40.0)
            if res > 5.0 and shore is not None and shore.query([cx, cy])[0] < 177 + 30:
                # orilla de lago (water.py): fina; en el fondo lejano del modo pasillo, 10 m
                res = 10.0 if corridor.ON and d > corridor.MID else 5.0
            if has_wall and wtree.query([cx, cy])[0] < 180:
                res = 2.5                                    # muros: rejilla fina para que el escalón quede tras ellos
            if corridor.ON and res == 20.0 and d > corridor.MID:
                res = 40.0                                   # modo pasillo: fondo barato lejos del tramo
            n = int(250 / res) + 1
            gx = np.linspace(tx, tx + 250, n); gy = np.linspace(ty, ty + 250, n)
            X, Y = np.meshgrid(gx, gy)
            H = sample(X, Y)
            Hnat = H
            if d < 60 + 177 + 60:
                # puntos cuyo vecino más cercano es una fila de puente o túnel (reglas propias, al final)
                fp = np.zeros(X.size, bool)
                if has_free:
                    da, ia = tree_all.query(np.column_stack([X.ravel(), Y.ravel()]), distance_upper_bound=SHOULDER_REACH)
                    okf = np.isfinite(da); ia = np.minimum(ia, len(fr_all) - 1)
                    u_ = ((np.column_stack([X.ravel(), Y.ravel()]) - xy_all[ia]) * t_all[ia]).sum(1)
                    out_ = ((end_all[ia] == -1) & (u_ < 0)) | ((end_all[ia] == 1) & (u_ > 0))
                    fp = okf & (fr_all[ia] > 0) & ~out_
                fpg = fp.reshape(X.shape)
                dd, ii = tree.query(np.column_stack([X.ravel(), Y.ravel()]), distance_upper_bound=SHOULDER_REACH)
                dd = dd.reshape(X.shape); ii = ii.reshape(X.shape)
                nr = np.isfinite(dd)
                iic = np.minimum(ii, len(zr) - 1)
                z_r = np.where(nr, zr[iic], 0); h_w = np.where(nr, hw[iic], 3)
                rel = dd - h_w
                lat = ((X - xy[iic, 0]) * lf[iic, 0] + (Y - xy[iic, 1]) * lf[iic, 1])
                e_r = np.where(nr, ee[iic], 0.0)
                z_c = zc[iic]
                band = shoulder_z(z_r, h_w, rel, e_r, lat, z_c)
                # transición al terreno natural: más larga cuanto mayor es el desnivel, para que el talud
                # no pase de ~MAX_SIDE_SLOPE donde se pueda (en llano queda una cuneta tendida y transitable)
                foot = cols_z(z_c, h_w, np.where(lat >= 0, 1.0, -1.0) * h_w) - TERRAIN_DROP(VERGE_W)
                D = np.clip(1.5 * np.abs(H - foot) / MAX_SIDE_SLOPE, 14.0, SHOULDER_REACH - 10.0)
                # bajo un tablero, cono de tierras del estribo a 3:2 (no un terraplén tendido que llene el vano)
                D = np.where(fpg, np.clip(1.5 * np.abs(H - foot), 4.0, 40.0), D)
                bl = 1 - np.clip((np.where(nr, rel, 999) - VERGE_W) / D, 0, 1)
                bl = bl * bl * (3 - 2 * bl)
                Hs = np.where(rel <= VERGE_W, band, bl * foot + (1 - bl) * H)
                if has_wall:
                    # muro: plataforma (arcén y cuneta) hasta el cambio y, detrás, el terreno natural sin talud
                    # (contención: por encima del pie; sostenimiento: por debajo). El escalón de una celda queda
                    # detrás de la cara del muro (contención) o bajo su albardilla (sostenimiento).
                    wo = np.where(lat >= 0, woL[iic], woR[iic]); wu = np.where(lat >= 0, wuL[iic], wuR[iic])
                    wpt = nr & np.isfinite(wo)
                    if wpt.any():
                        sw = np.nan_to_num(wo) + np.where(wu, res, 0.0)
                        # contención: detrás, del remate del muro sube un talud 1:1 hasta el terreno natural
                        wh = np.where(lat >= 0, whL[iic], whR[iic])
                        ztop = foot + TERRAIN_DROP(VERGE_W) + wh
                        behind = np.minimum(np.maximum(H, ztop - 0.3), ztop + np.maximum(rel - sw, 0.0))
                        Hw = np.where(rel <= sw, np.where(rel <= VERGE_W, band, foot),
                                      np.where(wu, behind, np.minimum(H, foot - 0.5)))
                        Hs = np.where(wpt, Hw, Hs)
                H = np.where(nr, Hs, H)
                # varias vías cerca (cruces, bifurcaciones): dentro de las bandas de arcén se mezclan los perfiles
                # de todas por distancia (talud continuo de un borde a otro, sin cortados), y bajo el asfalto de
                # cada una el terreno queda siempre por debajo de ella
                PP = np.column_stack([X.ravel(), Y.ravel()])
                num = np.zeros(len(PP)); den = np.zeros(len(PP)); ceilu = np.full(len(PP), np.inf)
                cands = []; minrel = np.full(len(PP), np.inf)          # techos candidatos (borde más cercano)
                for (sx0, sy0, sx1, sy1), trs, base_i, n_s in stroke_trees:
                    if sx0 - 20 > gx[-1] or sx1 + 20 < gx[0] or sy0 - 20 > gy[-1] or sy1 + 20 < gy[0]:
                        continue
                    ds, js = trs.query(PP, distance_upper_bound=12.0)
                    ok = np.isfinite(ds)
                    if not ok.any():
                        continue
                    jj = base_i + np.minimum(js, n_s - 1)
                    rel_s = ds - hw[jj]
                    lat_s = ((PP - xy[jj]) * lf[jj]).sum(1)
                    z_s = shoulder_z(zr[jj], hw[jj], rel_s, ee[jj], lat_s, zc[jj])
                    if has_wall:
                        wo_s = np.where(lat_s >= 0, woL[jj], woR[jj]); wu_s = np.where(lat_s >= 0, wuL[jj], wuR[jj])
                        sw_s = np.where(np.isfinite(wo_s), np.nan_to_num(wo_s) + np.where(wu_s, res, 0.0), np.inf)
                    else:
                        sw_s = np.inf
                    inb = ok & (rel_s <= np.minimum(VERGE_W, sw_s))
                    w = np.where(inb, 1.0 / (np.maximum(rel_s, 0) + 0.3) ** 2, 0.0)
                    num += np.where(inb, w * z_s, 0.0); den += w
                    # techo hasta una celda de rejilla del borde: los triángulos del terreno que cruzan el borde
                    # no pueden asomar por encima de la calzada aunque el vértice exterior mire a otra vía
                    # (hasta la diagonal de la celda, res·√2: un triángulo une un vértice bajo el asfalto con otro a
                    # hasta 7 m en la de 5 m; en trinchera, con la ladera a 6 m sobre la vía, asomaba por el borde)
                    cm = ok & (rel_s < np.minimum(res * 1.42 + 0.5, sw_s))
                    cands.append((cm, rel_s, z_s)); minrel = np.where(ok, np.minimum(minrel, np.maximum(rel_s, 0)), minrel)
                near_f = [(f, _MP(f["poly"])) for f in fillets
                          if abs(f["center"][0] - (tx + 125)) < 160 and abs(f["center"][1] - (ty + 125)) < 160]
                near_a = [a_ for a_ in aprons
                          if abs(a_["center"][0] - (tx + 125)) < 170 and abs(a_["center"][1] - (ty + 125)) < 170]
                if (near_f or near_a) and fe_tree is not None:
                    ds, js = fe_tree.query(PP, distance_upper_bound=VERGE_W + 1)
                    ok = np.isfinite(ds)
                    if ok.any():
                        outside = ok.copy()
                        for f, pth in near_f:
                            outside[ok] &= ~pth.contains_points(PP[ok])
                        for a_ in near_a:                       # mancha de asfalto del cruce (apron_edges)
                            mx0, my0, Am_ = a_["mask"]
                            ii = np.round((PP[:, 1] - my0) / APRON_H).astype(int); jj_ = np.round((PP[:, 0] - mx0) / APRON_H).astype(int)
                            inb_ = (ii >= 0) & (ii < Am_.shape[0]) & (jj_ >= 0) & (jj_ < Am_.shape[1])
                            hit_ = np.zeros(len(PP), bool); hit_[inb_] = Am_[ii[inb_], jj_[inb_]]
                            outside &= ~hit_
                        js = np.minimum(js, len(fe_z) - 1)
                        z_s = fe_z[js] - TERRAIN_DROP(ds)
                        inb = outside & (ds <= VERGE_W)
                        w = np.where(inb, 1.0 / (ds + 0.3) ** 2, 0.0)
                        num += np.where(inb, w * z_s, 0.0); den += w
                        cm = outside & (ds < res * 1.42 + 0.5)
                        cands.append((cm, ds, z_s)); minrel = np.where(outside, np.minimum(minrel, ds), minrel)
                # techo: solo el del borde más cercano (± 0,75 m). Con el de todos los bordes a menos de una celda,
                # entre dos vías a distinta cota (esquina de un cruce en ladera) el talud de la más baja aplastaba el
                # terreno junto a la más alta: escalón de hasta 1,2 m al salirse del relleno de esquina
                for cm, rel_s, z_s in cands:
                    cm = cm & (np.maximum(rel_s, 0) <= minrel + 0.75)
                    ceilu = np.where(cm, np.minimum(ceilu, z_s), ceilu)
                Hf = H.ravel()
                Hf = np.where((den > 0) & ~fp, num / np.maximum(den, 1e-12), Hf)
                ceilu = np.where(fp, np.inf, ceilu)
                H = np.minimum(Hf, ceilu).reshape(X.shape)
                if fp.any():
                    Hf = H.ravel().copy(); Hn = Hnat.ravel()
                    j_ = ia[fp]; lat_ok = da[fp] <= wf_all[j_]
                    deck = fr_all[j_] == 1
                    # tablero: lo calculado (cono del estribo o natural), por debajo del fondo del tablero
                    hb = np.where(lat_ok, np.minimum(Hf[fp], zb_all[j_] - SX.UNDER_CLEAR), Hf[fp])
                    # túnel: terreno natural, y al menos T_COVER sobre la clave encima del tubo
                    ht = np.where(da[fp] <= wf_all[j_] + 1.5, np.maximum(Hn[fp], zb_all[j_] + SX.T_COVER), Hn[fp])
                    Hf[fp] = np.where(deck, hb, ht)
                    H = Hf.reshape(X.shape)
                for c_, R_, p_, t_, z0_, g_ in pads:
                    dpad = np.hypot(X - c_[0], Y - c_[1])
                    if dpad.min() < R_ + 2:
                        zpad = z0_ + g_ * ((X - p_[0]) * t_[0] + (Y - p_[1]) * t_[1]) - 0.02
                        H = np.where(dpad < R_ + res + 0.5, np.minimum(H, zpad - 0.25), H)
                # rellenos de esquina de los cruces: dentro, el terreno 0,25 m por debajo de su superficie
                if near_f:
                    Hf2 = H.ravel().copy()
                    for f, pth in near_f:
                        inside = pth.contains_points(PP)
                        if inside.any():
                            mp_, mz_, _ = f["mesh"]
                            dk, jk = cKDTree(mp_).query(PP[inside], k=3)
                            wk = 1 / (dk + 0.05) ** 2
                            Hf2[inside] = np.minimum(Hf2[inside], (wk * mz_[jk]).sum(1) / wk.sum(1) + FILL_SINK - 0.25)
                    H = Hf2.reshape(X.shape)
            tiles.append((tx, ty, res, X, Y, H))
    return tiles


def clamp_under_roads(tiles, strokes, fillets=(), margin=0.08, passes=3, extra=()):
    """Red de seguridad tras build_terrain: donde el terreno (su triangulación real) queda por encima de un vértice de
    calzada, baja los cuatro vértices de la celda que lo contiene a margin m por debajo de él. Cubre lo que se escapa a
    las reglas de build_terrain (trincheras profundas en curva con rejilla de 5 m, horquillas). Devuelve los vértices
    de terreno bajados. margin 0,08 (antes 0,25): con el terreno a 8 cm del borde donde no hay arcén, el borde hundido
    del firme lo disparaba y dejaba hoyos de 25 cm junto al asfalto en los cruces."""
    lut = {(int(round(tx)), int(round(ty))): (res, H) for tx, ty, res, X, Y, H in tiles}
    pts = []
    for st in strokes:
        for p, u, t in road_mesh(st, st.free == 0):        # sin tableros ni túneles (terreno libre ahí)
            gx, gy = W(p[:, 0], p[:, 2]); pts.append(np.column_stack([gx, gy, p[:, 1]]))
    for f in fillets:
        fm = fillet_mesh([f])
        if fm:
            p = fm[0]; gx, gy = W(p[:, 0], p[:, 2]); pts.append(np.column_stack([gx, gy, p[:, 1]]))
    for p in extra:                                   # otras superficies rodables (explanadas de los miradores)
        pts.append(np.asarray(p, float))
    P = np.vstack(pts)
    total = 0
    for _ in range(passes):
        h = terrain_sampler(tiles)(P[:, 0], P[:, 1])
        bad = np.flatnonzero(np.isfinite(h) & (h > P[:, 2] - 0.03))
        if not len(bad):
            break
        for k in bad:
            x, y, z = P[k]
            tx, ty = int(np.floor(x / 250) * 250), int(np.floor(y / 250) * 250)
            if (tx, ty) not in lut:
                continue
            res, H = lut[(tx, ty)]
            n = H.shape[0]
            j = int(np.clip(np.floor((x - tx) / res), 0, n - 2)); i = int(np.clip(np.floor((y - ty) / res), 0, n - 2))
            cell = H[i:i + 2, j:j + 2]
            total += int((cell > z - margin).sum())
            np.minimum(cell, z - margin, out=cell)
    return total


def corridor_walls(ext, tz, mat, below=30.0, above=60.0, piece=400.0):
    """Muro invisible con colisión que sigue el contorno a CORRIDOR["wall"] m de las vías (modo pasillo), en piezas
    de ~piece m (esferas envolventes pequeñas). De below m bajo el terreno a above m sobre él."""
    out = []
    for li, pl in enumerate(corridor.wall_polylines(ext)):
        seg = np.linalg.norm(np.diff(pl, axis=0), axis=1)
        s_ = np.r_[0, np.cumsum(seg)]
        su = np.arange(0, s_[-1], 5.0)
        q = np.column_stack([np.interp(su, s_, pl[:, 0]), np.interp(su, s_, pl[:, 1])])
        z = tz(q[:, 0], q[:, 1])
        z = np.where(np.isfinite(z), z, np.nanmean(z) if np.isfinite(z).any() else 0.0)
        step = int(piece / 5.0)
        for pi, a in enumerate(range(0, len(q) - 1, step)):
            b = min(a + step, len(q) - 1)
            qq, zz = q[a:b + 1], z[a:b + 1]
            X, Zk = L(qq[:, 0], qq[:, 1])
            pos = np.vstack([np.column_stack([X, zz - below, Zk]), np.column_stack([X, zz + above, Zk])])
            n = len(qq); tris = []
            for i in range(n - 1):
                tris += [[i, n + i, i + 1], [i + 1, n + i, n + i + 1], [i, i + 1, n + i], [i + 1, n + i + 1, n + i]]
            nd = kn5.make_mesh(f"1WALL_corridor_{li}_{pi}", pos, np.zeros((len(pos), 2)), np.array(tris), mat)
            nd.visible = True; nd.renderable = False; nd.cast_shadows = False
            out.append(nd)
    return out


def tile_mesh(X, Y, H, skirt, bx, by, hole=None):
    n = X.shape[0]
    pos = np.column_stack([*L(X.ravel(), Y.ravel()), H.ravel()])[:, [0, 2, 1]]
    uv = block_uv(X.ravel(), Y.ravel(), bx, by)
    tris = strip_tris(n, n)
    if hole is not None:                        # bocas de túnel: celdas quitadas (structures.portal_holes)
        tris = tris[np.r_[~hole.ravel(), ~hole.ravel()]]
    tris = orient_up(pos, tris)
    # faldón: franja vertical de una cara mirando hacia fuera de la tesela, con vértices propios
    # (tapa las grietas entre resoluciones vista desde la tesela vecina; no comparte normales)
    edges = [np.arange(n), np.arange(n) * n + n - 1, (n - 1) * n + np.arange(n)[::-1], (np.arange(n) * n)[::-1]]
    centre = pos[:, [0, 2]].mean(0)
    sp, su, st = [], [], []
    base = len(pos)
    for e in edges:
        top = pos[e]; bot = top.copy(); bot[:, 1] -= skirt
        m = len(e)
        idx0 = base + sum(len(x) for x in sp)
        sp.append(np.vstack([top, bot])); su.append(np.vstack([uv[e], uv[e]]))
        for i in range(m - 1):
            a, b, c, d = idx0 + i, idx0 + i + 1, idx0 + m + i, idx0 + m + i + 1
            # orientar hacia fuera: normal (cross) con componente horizontal opuesta al centro
            p0, p1, p2 = top[i], top[i + 1], bot[i]
            nrm = np.cross(p1 - p0, p2 - p0)
            mid = (p0[[0, 2]] + p1[[0, 2]]) / 2 - centre
            if nrm[0] * mid[0] + nrm[2] * mid[1] >= 0:
                st += [[a, b, c], [b, d, c]]
            else:
                st += [[a, c, b], [b, c, d]]
    pos = np.vstack([pos] + sp); uv = np.vstack([uv] + su)
    return pos, uv, np.vstack([tris, np.array(st)])


# ------------------------------------------------------------------------------ mar
SEA_MARGIN = float(getattr(M.C, "SEA_MARGIN", 6000.0))   # m de mar más allá de la ventana (horizonte)
SEA_LEVEL = 0.0


def has_sea():
    return bool(json.loads(M.DEM_META.read_text(encoding="utf-8")).get("sea"))


def sea_meshes():
    """Superficie del mar (cota SEA_LEVEL) en teselas de 1 km donde el MDT baja del nivel del mar, y en toda la franja
    de SEA_MARGIN m alrededor del MDT. Sin física (el fondo marino es el terreno). -> [(nombre, pos, uv, tris)]"""
    meta = json.loads(M.DEM_META.read_text(encoding="utf-8"))
    h = np.load(M.DEM_NPY); r = meta["res"]
    k0 = int(np.ceil(SEA_MARGIN / 1000))
    nbx, nby = int(np.ceil(WIN["w"] / 1000)), int(np.ceil(WIN["h"] / 1000))
    n = 11                                                       # vértices por lado (cada 100 m)
    g = np.linspace(0, 1000, n)
    out = []
    for by in range(-k0, nby + k0):
        for bx in range(-k0, nbx + k0):
            c0 = int(np.floor((WIN["x0"] + bx * 1000 - meta["x0"]) / r)); r0 = int(np.floor((WIN["y0"] + by * 1000 - meta["y0"]) / r))
            sub = h[max(r0, 0):max(r0 + int(1000 / r) + 1, 0), max(c0, 0):max(c0 + int(1000 / r) + 1, 0)]
            full = sub.shape == (int(1000 / r) + 1, int(1000 / r) + 1)
            if full and sub.min() > SEA_LEVEL + 0.5:
                continue                                         # tesela toda en tierra
            X, Y = np.meshgrid(bx * 1000 + g, by * 1000 + g)
            Xk, Zk = L(X.ravel(), Y.ravel())
            pos = np.column_stack([Xk, np.full(Xk.shape, SEA_LEVEL), Zk])
            uv = np.column_stack([X.ravel() / 40.0, Y.ravel() / 40.0])
            tris = orient_up(pos, strip_tris(n, n))
            out.append((f"SEA_{bx}_{by}", pos, uv, tris))
    return out


# ------------------------------------------------------------------------------ texturas
ROAD_TONE = {"primary": (0.27, 0.0), "secondary": (0.31, 0.0), "tertiary": (0.33, 0.0)}   # (gris, parches: 0 = sin parches; la textura se repite cada 12,5 m)


def asphalt_base():
    from PIL import Image
    f = next((M.CC0 / "Asphalt033").glob("*_Color.jpg"))
    a = np.asarray(Image.open(f).convert("L").resize((256, 256), Image.LANCZOS)).astype(np.float32) / 255
    return a / a.mean()      # grano de árido normalizado (media 1), ~2 m por repetición


def block_uv(x, y, bx, by):
    """UV de bloque de 1 km: u hacia el este, v = 0 en el borde norte (como la ortofoto)."""
    return np.column_stack([np.clip((x - bx * 1000) / 1000, 0, 1), np.clip((by * 1000 + 1000 - y) / 1000, 0, 1)])


def tex_road(width, edge_line, center, rng, cls="secondary", lines=True):
    from PIL import Image
    h, w = 1024, 512
    tone, patchy = ROAD_TONE.get(cls, (0.31, 0.2))
    base = asphalt_base()
    reps_u = max(1, int(round(width / 2.0))); reps_v = int(round(DASH / 2.0))
    tile = np.asarray(Image.fromarray((np.clip(base / 2, 0, 1) * 255).astype(np.uint8)).resize(
        (w // reps_u + 1, h // reps_v + 1), Image.LANCZOS)).astype(np.float32) / 255 * 2
    grainv = np.tile(tile, (reps_v + 1, reps_u + 1))[:h, :w]
    g = tone * (0.5 + 0.5 * grainv) * (1 + 0.06 * tile_noise((h, w), [30, 8], rng))
    px = w / width; py = h / DASH
    u = (np.arange(w) + 0.5) / px - width / 2
    # parches de sellado (más oscuros) y bordes desgastados (más claros)
    if patchy > 0:
        for _ in range(int(6 * patchy) + 1):
            pu0 = rng.uniform(-width / 2, width / 2 - 1.0); pw = rng.uniform(0.6, 2.2)
            pv0 = rng.integers(0, h); ph = int(rng.uniform(0.8, 4.0) * py)
            m = (u > pu0) & (u < pu0 + pw)
            rows = np.arange(pv0, pv0 + ph) % h
            g[np.ix_(rows, m)] *= rng.uniform(0.78, 0.9)
    edge = np.clip((np.abs(u) - (width / 2 - 0.35)) / 0.35, 0, 1)
    g = g * (1 + 0.12 * edge[None, :] * (0.5 + tile_noise((h, w), [3], rng)))
    col = np.dstack([g, g * 0.99, g * 0.965])
    if lines:
        paint = np.zeros((h, w), bool)
        if edge_line:
            paint[:, np.abs(np.abs(u) - edge_line) < 0.06] = True
        if center == "dashed":
            dash = np.zeros(h, bool); dash[: int(3.5 * py)] = True
            paint[np.ix_(dash, np.abs(u) < 0.05)] = True
        wear = np.clip(0.75 + 0.3 * tile_noise((h, w), [6, 1.2], rng), 0.3, 1)[..., None]
        col = np.where(paint[..., None], 0.82 * wear + col * (1 - wear), col)
    return (np.clip(col, 0, 1) * 255).astype(np.uint8)


def tex_road_old(width, edge_line, center, rng):
    h, w = 1024, 512
    n = tile_noise((h, w), [20, 4, 1.0, 0.5], rng, [0.6, 0.5, 0.5, 0.8])
    g = 0.30 + 0.045 * n
    g = np.where(rng.random((h, w)) > 0.985, g + 0.12, g)
    col = np.dstack([g, g * 0.99, g * 0.97])
    px = w / width; py = h / DASH
    u = (np.arange(w) + 0.5) / px - width / 2         # metros desde el eje
    paint = np.zeros((h, w), bool)
    if edge_line:
        paint[:, np.abs(np.abs(u) - edge_line) < 0.06] = True
    if center == "dashed":
        dash = np.zeros(h, bool); dash[: int(3.5 * py)] = True
        paint[np.ix_(dash, np.abs(u) < 0.05)] = True
    wear = np.clip(0.85 + 0.25 * tile_noise((h, w), [6, 1.2], rng), 0.4, 1)[..., None]
    col = np.where(paint[..., None], 0.88 * wear + col * (1 - wear), col)
    if edge_line and width / 2 > edge_line + 0.3:   # arcén pavimentado algo más claro
        col = np.where((np.abs(u) > edge_line + 0.06)[None, :, None], col * 1.06, col)
    col = np.clip(col, 0, 1)
    return np.dstack([col * 255, np.full((h, w), 255)]).astype(np.uint8)


def tex_concrete(rng):
    n = tile_noise((256, 256), [8, 2, 0.6], rng)
    g = np.clip(0.72 + 0.04 * n, 0, 1)
    img = np.dstack([g, g, g * 0.98]); img[110:146, :, :] *= np.array([0.85, 0.2, 0.15])  # franja roja
    return np.dstack([np.clip(img, 0, 1) * 255, np.full((256, 256), 255)]).astype(np.uint8)


def material(name, tex, amb=0.45, dif=0.45, spec=0.05, exp=15):
    m = kn5.Material(name).prop("ksAmbient", amb).prop("ksDiffuse", dif).prop("ksSpecular", spec) \
        .prop("ksSpecularEXP", exp).prop("ksEmissive").prop("ksAlphaRef")
    m.textures = [("txDiffuse", 0, tex)]
    return m


# ------------------------------------------------------------------------------ datos de pista
# Sin superficie WALL: como en las pistas de Kunos, los 1WALL_* no deben ser superficie rodable (si lo son,
# la carrocería los atraviesa); así AC los trata como muros.
SURFACES = """[SURFACE_0]
KEY=ROAD
FRICTION=0.99
DAMPING=0
WAV=
WAV_PITCH=0
FF_EFFECT=NULL
DIRT_ADDITIVE=0
IS_VALID_TRACK=1
BLACK_FLAG_TIME=0
SIN_HEIGHT=0
SIN_LENGTH=0
IS_PITLANE=0
VIBRATION_GAIN=0
VIBRATION_LENGTH=0

[SURFACE_1]
KEY=GRASS
FRICTION=0.65
DAMPING=0.1
WAV=grass.wav
WAV_PITCH=0
FF_EFFECT=0
DIRT_ADDITIVE=1
IS_VALID_TRACK=0
BLACK_FLAG_TIME=0
SIN_HEIGHT=0.03
SIN_LENGTH=0.6
IS_PITLANE=0
VIBRATION_GAIN=0.15
VIBRATION_LENGTH=0.6

"""


# créditos de los datos (por defecto, los de los mapas españoles); DATA_CREDITS en la config los sustituye
CREDITS = getattr(M.C, "DATA_CREDITS", None) or (
    f"{M.C.CITY} real (IGN MDT05 + OSM). Ortofoto PNOA cedida por © Instituto Geográfico Nacional (CC-BY 4.0)")


def _ascii(s):
    import unicodedata
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")


def write_ext_config(terrain_mats):
    (BUILD / "extension").mkdir(parents=True, exist_ok=True)
    cfg = f"""[ABOUT]
AUTHOR = AssettoMapper
VERSION = 0.5
DESCRIPTION = {TRACK_NAME}. {_ascii(CREDITS)}.

[GRASS_FX]
GRASS_MATERIALS = {", ".join(terrain_mats)}
OCCLUDING_MESHES = 1ROAD_?
MASK_MAIN_THRESHOLD = 0.25
MASK_RED_THRESHOLD = 0.15
MASK_MIN_LUMINANCE = -1.0
MASK_MAX_LUMINANCE = 1.0
SHAPE_SIZE = 1.2
SHAPE_TIDY = 0.0
SHAPE_CUT = 0.0
SHAPE_WIDTH = 1.0
"""
    if has_sea() or WATER_MATS:
        # superficie del mar con el material de agua de CSP (plantilla Material_Water de materials_track.ini, como
        # los lagos de las pistas de Kunos); sin CSP queda el ksPerPixel azul de svz_sea
        cfg += "\n[INCLUDE: common/materials_track.ini]\n"
    if has_sea() or WATER_MATS:
        # una sola sección: dos [Material_Water] con el mismo nombre se pisan en el ini de CSP (con mar, el agua de
        # tierra va también como SEA: lagos pequeños)
        mats = (["svz_sea"] if has_sea() else []) + list(WATER_MATS)
        cfg += f"""
[Material_Water]
Materials = {", ".join(mats)}
Type = {"SEA" if has_sea() else "LAKE"}
UseRecommendedTextures = 1
UseRecommendedDetailTexture = 1
UseNormalMapTwice = 1
"""
    (BUILD / "extension" / "ext_config.ini").write_text(cfg, encoding="utf-8")


SECTOR_W = 9000.0     # m de ancho de cada KN5 del mundo (franjas este-oeste)


def write_sectors(k):
    """Parte el mundo en varios KN5 por franjas de X (centroide de cada malla): ficheros más pequeños, cada uno con
    solo sus materiales y texturas. AC los carga todos desde models*.ini. Devuelve los nombres de fichero."""
    import copy
    n_sec = max(1, int(np.ceil(WIN["w"] / SECTOR_W)))
    edges = -OX + SECTOR_W * np.arange(1, n_sec)

    def sector(nd):
        return int(np.searchsorted(edges, float(nd.vertices["pos"][:, 0].mean())))

    files = []
    for si in range(n_sec):
        used = {}

        def copy_tree(node):
            if node.cls == 2:
                if sector(node) != si:
                    return None
                if node.material not in used:
                    used[node.material] = len(used)
                new = copy.copy(node)
                new.material = used[node.material]
                return new
            kids = [c for c in (copy_tree(ch) for ch in node.children) if c is not None]
            if not kids and node is not k.root:
                return None
            new = copy.copy(node)
            new.children = kids
            return new

        sub = kn5.Kn5(version=k.version)
        sub.root = copy_tree(k.root)
        sub.root.name = f"{TRACK_ID}_{si}"
        sub.materials = [k.materials[m] for m, _ in sorted(used.items(), key=lambda kv: kv[1])]
        names = {t for m in sub.materials for (_, _, t) in m.textures}
        sub.textures = [t for t in k.textures if t.name in names]
        fn = f"{TRACK_ID}_{si}.kn5" if n_sec > 1 else f"{TRACK_ID}.kn5"
        kn5.write(sub, BUILD / fn)
        files.append(fn)
    return files


AC_BACKGROUNDS = M.AC_BACKGROUNDS


def install():
    """Copia la pista a AC y pone las portadas como fondos de la pantalla de carga de CSP
    (extension/backgrounds/<pista>_9NN.jpg y <pista>__<layout>_901.jpg). Sin ellos, CSP usa las capturas
    del jugador de esa pista (Documents/Assetto Corsa/screens), que pueden ser cualquier cosa."""
    import layouts as lay
    from PIL import Image
    dst = AC_TRACKS / TRACK_ID
    locked = []
    def _copy(src, d):
        """Copia; un fichero que Content Manager tiene abierto se deja si ya es igual al nuevo."""
        try:
            return shutil.copy2(src, d)
        except PermissionError:
            if Path(d).exists() and Path(d).read_bytes() == Path(src).read_bytes():
                return d
            locked.append(str(d))
    try:
        if dst.exists():
            shutil.rmtree(dst)
    except PermissionError as e:                     # Content Manager abierto con la pista: se copia encima
        log(f"no se puede borrar la pista instalada ({e.filename}): se copia encima")
        keep = {p.relative_to(BUILD) for p in BUILD.rglob("*")}
        for p in sorted(dst.rglob("*"), reverse=True):   # quitar lo que ya no está en la build
            if p.relative_to(dst) not in keep:
                try:
                    p.unlink() if p.is_file() else p.rmdir()
                except OSError:
                    pass
    shutil.copytree(BUILD, dst, copy_function=_copy, dirs_exist_ok=True)
    if locked:
        raise SystemExit("ficheros bloqueados (¿Content Manager o AC abiertos?), cerrarlos y repetir la instalación: "
                         + ", ".join(locked))
    log(f"instalado en {dst}")
    if not AC_BACKGROUNDS.is_dir():
        return
    for f in AC_BACKGROUNDS.glob(f"{TRACK_ID}_*.jpg"):      # solo los nuestros (prefijo de la pista)
        f.unlink()
    n = 0
    for name in lay.LAYOUTS:
        cover = M.COVERS / f"{name}.jpg"
        if not cover.exists():
            continue
        im = Image.open(cover).convert("RGB")
        w_, h_ = im.size; th = int(w_ * 9 / 16)
        if h_ > th:
            im = im.crop((0, (h_ - th) // 2, w_, (h_ - th) // 2 + th))
        im = im.resize((1920, 1080), Image.LANCZOS)
        n += 1
        im.save(AC_BACKGROUNDS / f"{TRACK_ID}_{900 + n}.jpg", quality=90)
        if name != lay.DEFAULT_LAYOUT:
            im.save(AC_BACKGROUNDS / f"{TRACK_ID}__{name}_901.jpg", quality=90)
    log(f"fondos de carga: {n} portadas en {AC_BACKGROUNDS}")


def _road_nodes_from(files):
    """Mallas 1ROAD de los KN5 de mundo ya escritos (para relayout.py), fichero a fichero."""
    for f in files:
        k_ = kn5.read(BUILD / f)
        for nd in k_.root.walk():
            if getattr(nd, "cls", 0) == 2 and nd.name.startswith("1ROAD"):
                yield nd
        del k_


def write_layouts(strokes, terrain_mats, world=(f"{TRACK_ID}.kn5",), road_nodes=None):
    """Un KN5 de mundo compartido + por layout: KN5 con la parrilla, models_*.ini, data/, ai/, map.png y ui/.
    road_nodes: mallas 1ROAD del mundo (si no se dan, se leen de los KN5 escritos) para encajar la línea de IA."""
    import layouts as lay
    nodes = {n["id"]: (n["x"], n["y"]) for n in NET["nodes"]}
    lp = lay.loop_path(strokes, nodes) if AI_LINE else None
    if lp is None:
        log("sin línea de IA (AI_LINE = False en la config)")
    else:
        _fit_ai(lp, road_nodes, world)
    _write_layouts(strokes, terrain_mats, world, lp, nodes)


def _fit_ai(lp, road_nodes, world):
    import layouts as lay
    log(f"línea IA: {len(lp['xy'])} puntos; buscando la calzada bajo el bucle")
    cover = lay.RoadCover(lay.road_triangles(road_nodes if road_nodes is not None else _road_nodes_from(world), lp["xy"]))
    log(f"línea IA: {len(cover.tri)} triángulos de calzada; encajando")
    moved, trimmed, bad = lay.fit_to_road(lp, cover)
    log(f"línea IA sobre la calzada física: {moved} puntos llevados al asfalto, {trimmed} bordes recortados, {bad} sin asfalto")
    if bad:
        for i in lp["bad"][:20]:
            x, y = lp["xy"][i]
            log(f"   punto IA {i} sin asfalto: local ({x:.0f}, {y:.0f}), UTM ({x + WIN['x0']:.0f}, {y + WIN['y0']:.0f})")
        raise SystemExit("línea de IA con puntos sin calzada debajo: AC se cerraría al cargarla")


def _write_layouts(strokes, terrain_mats, world, lp, nodes):
    import layouts as lay
    traffic = lay.traffic_json(strokes, nodes, L) if TRAFFIC else None
    write_ext_config(terrain_mats)
    with open(BUILD / "extension" / "ext_config.ini", "a", encoding="utf-8") as f:
        f.write(lay.EXT_LIGHTS)
        f.write(EXT_EXTRA)
    scale = 10.0
    wpx, hpx = int(WIN["w"] / scale), int(WIN["h"] / scale)
    net_km = sum(st.s[-1] for st in strokes) / 1000
    lon, lat = M.to_lonlat().transform(WIN["x0"] + WIN["w"] / 2, WIN["y0"] + WIN["h"] / 2)
    geotags = [f"{lat:.3f}", f"{lon:.3f}"]
    for name, d in lay.LAYOUTS.items():
        # el layout por defecto va en la raíz (data/, ai/, map.png, ui/ui_track.json, models.ini): AC y CM lo cargan
        # aunque no se elija layout; los demás en subcarpetas con models_<layout>.ini
        default = name == lay.DEFAULT_LAYOUT
        ld = BUILD if default else BUILD / name
        (ld / "data").mkdir(parents=True, exist_ok=True)
        if lp is not None:
            (ld / "ai").mkdir(parents=True, exist_ok=True)
        elif (ld / "ai").is_dir():
            shutil.rmtree(ld / "ai")                      # de una build anterior con IA
        ui = BUILD / "ui" if default else BUILD / "ui" / name
        ui.mkdir(parents=True, exist_ok=True)
        dums, (fx, fy), _ = lay.spawn_on_road(strokes, name, L, kn5)
        ks = kn5.Kn5(version=6); ks.root.name = f"svz_spawn_{name}"
        ks.root.children += dums
        kn5.write(ks, BUILD / f"svz_spawn_{name}.kn5")
        models = list(world) + [f"svz_spawn_{name}.kn5"]
        (BUILD / ("models.ini" if default else f"models_{name}.ini")).write_text(
            "".join(f"[MODEL_{i}]\nFILE={f}\nPOSITION=0,0,0\nROTATION=0,0,0\n\n" for i, f in enumerate(models)),
            encoding="ascii")
        loop_len = lay.write_ai(ld / "ai" / "fast_lane.ai", lp, L) if lp is not None else None
        if traffic is not None:
            (ld / "data" / "traffic.json").write_text(json.dumps(traffic, separators=(",", ":")), encoding="utf-8")
        (ld / "data" / "surfaces.ini").write_text(SURFACES, encoding="ascii")
        (ld / "data" / "lighting.ini").write_text("[LIGHTING]\nSUN_PITCH_ANGLE=45\nSUN_HEADING_ANGLE=0\n", encoding="ascii")
        (ld / "data" / "map.ini").write_text(
            f"[PARAMETERS]\nWIDTH={wpx}\nHEIGHT={hpx}\nX_OFFSET={OX}\nZ_OFFSET={OY}\nMARGIN=0\nSCALE_FACTOR={scale}\nDRAWING_SIZE=10\n",
            encoding="ascii")
        # mapa en juego: toda la red, el bucle resaltado (norte arriba: fila = (alto - norte) / escala)
        fig = plt.figure(figsize=(wpx / 100, hpx / 100), dpi=100)
        ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, wpx); ax.set_ylim(0, hpx); ax.axis("off")
        for st in strokes:
            ax.plot(st.xy[:, 0] / scale, st.xy[:, 1] / scale, color="#bbbbbb", lw=3, solid_capstyle="round")
        if lp is not None:
            ax.plot(lp["xy"][:, 0] / scale, lp["xy"][:, 1] / scale, color="white", lw=5, solid_capstyle="round")
        fig.savefig(ld / "map.png", transparent=True); plt.close(fig)
        # UI: contorno y vista previa con la salida marcada
        fig, ax = plt.subplots(figsize=(3.55, 3.55), dpi=100)
        for st in strokes:
            ax.plot(st.xy[:, 0], st.xy[:, 1], color="white", lw=1.0, alpha=0.6)
        if lp is not None:
            ax.plot(lp["xy"][:, 0], lp["xy"][:, 1], color="white", lw=2.2)
        ax.set_aspect("equal"); ax.axis("off")
        fig.savefig(ui / "outline.png", transparent=True); plt.close(fig)
        fig, ax = plt.subplots(figsize=(3.55, 3.55), dpi=100)
        fig.patch.set_facecolor("#2a3a2a"); ax.set_facecolor("#2a3a2a")
        for st in strokes:
            ax.plot(st.xy[:, 0], st.xy[:, 1], color={"primary": "#d62828", "secondary": "#f08c2a"}.get(st.cls, "#ffd23f"), lw=1.6)
        ax.plot([fx], [fy], "o", color="white", ms=9, mec="black")
        ax.set_aspect("equal"); ax.axis("off"); ax.set_title(f"{TRACK_NAME} · {d['name']}", color="white", fontsize=10)
        fig.savefig(ui / "preview.png"); plt.close(fig)
        # portada: captura del jugador para esta salida (design/covers/<layout>.jpg), si existe
        cover = M.COVERS / f"{name}.jpg"
        if cover.exists():
            from PIL import Image
            im = Image.open(cover).convert("RGB")
            w_, h_ = im.size; th = int(w_ * 9 / 16)
            if h_ > th:                                   # recorte 16:9 centrado
                im = im.crop((0, (h_ - th) // 2, w_, (h_ - th) // 2 + th))
            im.resize((1280, 720), Image.LANCZOS).save(ui / "preview.png")
        # salida con cronometraje A→B (finish en LAYOUTS)
        stage = lay.stage_length(lp, name) if lp is not None else lay.stage_length_roads(strokes, name)
        if stage:
            what = (f" {stage / 1000:.1f} km de salida a llegada"
                    + (f"; línea de IA de ida y vuelta de {loop_len / 1000:.1f} km" if loop_len else "")
                    + f"{' y tráfico' if TRAFFIC else ''}. ")
        elif loop_len is None:
            what = f" {net_km:.0f} km de carretera{' con tráfico' if TRAFFIC else ''}. "
        else:
            extra = f"; además {M.C.EXTRA_DESC}" if M.C.EXTRA_DESC else ""
            what = (f" Bucle de {loop_len / 1000:.1f} km ({M.C.LOOP_DESC}) con línea de IA{' y tráfico' if TRAFFIC else ''}"
                    f"{extra}: {net_km:.0f} km de carretera. ")
        meta = {"name": f"{TRACK_NAME_SHORT} · {d['name']}",
                "description": d["desc"] + what +
                               f"{CREDITS}; texturas CC0 de "
                               "ambientCG y modelos CC0 de Poly Haven. Generado por AssettoMapper.",
                "tags": list(M.C.TAGS) + (["point to point"] if stage and "point to point" not in M.C.TAGS else []),
                "geotags": geotags,
                "country": M.C.COUNTRY, "city": M.C.CITY, "length": str(int(stage or loop_len or net_km * 1000)), "width": "6-8.5",
                "pitboxes": "12", "run": d.get("run", "A to B" if stage else "Freeroam"), "author": "AssettoMapper",
                "version": "0.5", "year": 2026}
        (ui / "ui_track.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"layout {name}: salida en ({fx:.0f}, {fy:.0f})"
            + (f", tramo A→B {stage / 1000:.2f} km" if stage else "")
            + (f", bucle IA {loop_len / 1000:.1f} km, {len(lp['xy'])} puntos, {lp['off_road']} fuera de las vías del "
               "bucle antes de encajar" if lp is not None else ", sin IA"))


# ------------------------------------------------------------------------------ validación
def validate(strokes, tiles, road_nodes, fillets, holes=None):
    h_at = terrain_sampler(tiles, holes)
    worst = []
    for n in road_nodes:
        p = n.vertices["pos"]; t = n.indices.reshape(-1, 3).astype(int)
        pts = np.vstack([p, p[t].mean(1), (p[t[:, 0]] + p[t[:, 1]]) / 2])
        gx, gy = W(pts[:, 0], pts[:, 2])
        gap = pts[:, 1] - h_at(gx, gy)
        bad = gap < 0.02
        k_ = int(np.nanargmin(gap)) if np.isfinite(gap).any() else 0
        worst.append((n.name, np.nanmin(gap), int(np.nansum(bad)), (gx[k_] + WIN["x0"], gy[k_] + WIN["y0"])))
    nbad = sum(w[2] for w in worst)
    log(f"validación: puntos de carretera con terreno encima: {nbad}; holgura mínima {min(w[1] for w in worst):.2f} m")
    for name, g, b, (ux, uy) in sorted(worst, key=lambda w: w[1])[:5]:
        log(f"   {name}: holgura mín {g:.2f} m, {b} puntos (UTM {ux:.0f} {uy:.0f})")
    return nbad


def junction_report(strokes):
    """Escalones y quiebros en los empalmes."""
    worst = []
    for st in strokes:
        offs = np.array([-1, -0.5, 0, 0.5, 1]) * st.hw
        for k, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            end_i = 0 if k == 0 else len(st.xy) - 1
            main = find_main(st, strokes, st.xy[end_i])
            if main is None:
                continue
            dist = np.abs(st.s - st.s[end_i])
            rows = np.where((dist < 60) & st.keep)[0]
            rows = rows[np.argsort(dist[rows])]
            if len(rows) < 4:
                continue
            Z = np.where(np.isnan(st.zover[rows]), st.z[rows][:, None] - CROWN * np.abs(offs), st.zover[rows])
            above, below = 0.0, 0.0
            gmain = np.gradient(main.z, main.s)
            for c, o in enumerate(offs):
                p = st.xy[rows] + o * st.left[rows]
                _, jj = main.tree.query(p)
                la = np.abs(((p - main.xy[jj]) * main.left[jj]).sum(1))
                al = ((p - main.xy[jj]) * main.t[jj]).sum(1)
                inside = la < main.hw - 0.1
                if inside.any():
                    zm = main.z[jj] + gmain[jj] * al - CROWN * la
                    diff = Z[:, c] - zm
                    above = max(above, float(diff[inside].max()))
                    below = min(below, float(diff[inside].min()))
            kink = float(np.abs(np.diff(Z, 2, axis=0)).max())
            worst.append((st.ref, n, above, below, kink))
    log("empalmes (secundaria respecto a la principal):  encima máx | debajo máx | quiebro máx (2ª dif. cada 2 m)")
    for ref, n, a, b, kk in worst:
        flag = "  <-- revisar" if a > 0.005 or b < -0.05 or kk > 0.06 else ""
        log(f"   {ref:7} cruce {n:3}: {a:+.3f} m | {b:+.3f} m | {kk:.3f} m{flag}")
    return worst


KINK_WARN = 0.08    # m: 2ª diferencia (cada 2 m) de la superficie final a partir de la que se avisa
KINK_MAX = 0.25     # m: a partir de aquí la build se para (escalón o bache en la calzada)


def surface_kinks(strokes):
    """Quiebros de la superficie final (rasante + planos de cruce zover) a lo largo de TODA la vía, en las 5 columnas:
    un bache que el empalme deja lejos del cruce no salía en el informe de empalmes."""
    offs_rel = np.array([-1, -0.5, 0, 0.5, 1])
    bad = []
    for st in strokes:
        rows = np.flatnonzero(st.keep)
        if len(rows) < 5:
            continue
        offs = offs_rel[None, :] * st.hwv[rows][:, None]
        Z = st.z[rows][:, None] - CROWN * np.abs(offs)
        if st.zover is not None:
            Z = np.where(np.isnan(st.zover[rows]), Z, st.zover[rows])
        run = np.r_[True, np.diff(rows) == 1]               # solo filas seguidas (no a través del recorte)
        d2 = np.abs(Z[2:] - 2 * Z[1:-1] + Z[:-2]).max(1)
        d2[~(run[2:] & run[1:-1])] = 0
        k = int(np.argmax(d2)); v = float(d2[k])
        if v > KINK_WARN:
            i = rows[k + 1]
            bad.append((v, st.ref, st.s[i], st.xy[i] + [WIN["x0"], WIN["y0"]]))
    if not bad:
        log(f"quiebros de la calzada: ninguno > {KINK_WARN:.2f} m (2ª dif. cada 2 m)")
        return
    for v, ref, s_, (ux, uy) in sorted(bad, reverse=True)[:10]:
        log(f"   quiebro {v:.2f} m en {ref} a {s_:.0f} m (UTM {ux:.0f} {uy:.0f})" + ("  <-- ERROR" if v > KINK_MAX else ""))
    if bad[0][0] > KINK_MAX or max(b[0] for b in bad) > KINK_MAX:
        raise SystemExit(f"quiebro de {max(b[0] for b in bad):.2f} m en la calzada (> {KINK_MAX} m): escalón o bache")


def junction_views(strokes, fillets, out):
    """Vista cenital de cada cruce con la malla de asfalto, para revisar a ojo."""
    centers = []
    for f in fillets:
        if all(np.linalg.norm(f["center"] - c) > 25 for c in centers):
            centers.append(f["center"])
    if not centers:
        return
    n = len(centers); cols = min(n, 5); rows = int(np.ceil(n / cols))
    fig, axs = plt.subplots(rows, cols, figsize=(4 * cols, 4 * rows), dpi=110, squeeze=False)
    # mallas una sola vez, en coordenadas locales; cada vista dibuja solo los triángulos a < 50 m del cruce
    # (antes cada vista dibujaba la red entera: ~1 h y varios GB de memoria con 58 cruces)
    layers = []
    for st in strokes:
        for p, u, t in road_mesh(st):
            layers.append((np.column_stack(W(p[:, 0], p[:, 2])), t, 0.2, "#555"))
        for side in (1, -1):
            for p, u, t in verge_mesh(st, side):
                layers.append((np.column_stack(W(p[:, 0], p[:, 2])), t, 0.2, "#4a8a3a"))
    fm = fillet_mesh(fillets)
    if fm:
        p, u, t = fm
        layers.append((np.column_stack(W(p[:, 0], p[:, 2])), t, 0.4, "#d62828"))
    for ax, c in zip(axs.ravel(), centers):
        for q, t, lw, col in layers:
            near = (np.abs(q[t] - c).max(axis=(1, 2)) < 50)
            if near.any():
                ax.triplot(q[:, 0], q[:, 1], t[near], lw=lw, color=col)
        ax.set_xlim(c[0] - 35, c[0] + 35); ax.set_ylim(c[1] - 35, c[1] + 35); ax.set_aspect("equal")
        ax.set_xticks([]); ax.set_yticks([])
    for ax in axs.ravel()[n:]:
        ax.axis("off")
    fig.suptitle("Cruces: asfalto (gris), arcenes (verde), rellenos de esquina (rojo)")
    fig.tight_layout(); fig.savefig(out); plt.close(fig)


# ------------------------------------------------------------------------------ principal
def main():
    rng = np.random.default_rng(7)
    sample, ext = load_dem()
    global EXT_EXTRA, WATER_MATS
    strokes = [Stroke(d) for d in NET["strokes"]]
    log(f"{len(strokes)} trazos, {sum(s.s[-1] for s in strokes) / 1000:.1f} km")
    SX.detect(strokes)
    strokes = solve_profiles(strokes, sample, NET["nodes"])
    SX.classify(strokes, sample, log)
    SX.plot(strokes, sample, M.OUT / "estructuras.png")
    fillets = resolve_junctions(strokes)
    verge_conflicts(strokes, fillets)
    fillet_edges(strokes, fillets)
    aprons = apron_edges(strokes, fillets)
    log(f"contorno de los cruces: {sum(int((a['edge']['exposed'] & (a['edge']['w'] >= 0.35)).sum()) for a in aprons) * 0.5:.0f} m "
        f"de arcén añadido en {len(aprons)} bordes")
    import slopes
    slopes.detect_walls(strokes, sample, log)
    import viewpoints
    vp = viewpoints.Pads(strokes)
    log(vp.summary())
    surface.prepare(strokes, {n["id"]: (n["x"], n["y"]) for n in NET["nodes"]})
    for st in strokes:
        surface.superelevation(st)
    log("peralte: máx " + ", ".join(f"{st.ref} {np.abs(st.e).max() * 100:.1f} %" for st in strokes))
    log(f"rellenos de esquina: {len(fillets)}")
    junction_report(strokes)
    surface_kinks(strokes)
    if "--check" in sys.argv:
        junction_views(strokes, fillets, M.OUT / "junctions.png")
        return

    k = kn5.Kn5(version=6)
    TEX = M.BUILD / "tex"
    k.textures = []
    def add_tex(name, data):
        k.textures.append(kn5.Texture(name, data))
    import markings as mk
    for cls, sec in SECTIONS.items():
        for ek in ("e", "n"):            # con / sin líneas de borde; la central es una malla aparte (markings.py)
            add_tex(f"svz_road_{cls}_{ek}.dds", dds.encode_bc(tex_road(2 * sec["hw"], sec["edge_line"] if ek == "e" else None,
                                                                         None, rng, cls), "DXT1"))
    add_tex("svz_asphalt_plain.dds", dds.encode_bc(tex_road(6.0, None, None, rng, "secondary", lines=False), "DXT1"))
    add_tex("svz_concrete.dds", dds.encode_bc(tex_concrete(rng)[..., :3], "DXT1"))
    for key in "RGBA":
        add_tex(f"svz_detail_{key}.dds", (TEX / f"detail_{key}.dds").read_bytes())
    add_tex("svz_flat_nm.dds", (TEX / "flat_nm.dds").read_bytes())
    mats = {"concrete": material("svz_concrete", "svz_concrete.dds", amb=0.25, dif=0.25, spec=0.05, exp=10),
            "plain": material("svz_asphalt_plain", "svz_asphalt_plain.dds", amb=0.25, dif=0.25, spec=0.08, exp=25)}
    for cls in SECTIONS:
        for ek in ("e", "n"):
            mats[f"{cls}_{ek}"] = material(f"svz_road_{cls}_{ek}", f"svz_road_{cls}_{ek}.dds", amb=0.25, dif=0.25, spec=0.08, exp=25)
            # dentro de los túneles: casi sin luz ambiente (no hay cielo); la dan las luminarias de CSP
            mats[f"{cls}_{ek}_t"] = material(f"svz_road_{cls}_{ek}_tun", f"svz_road_{cls}_{ek}.dds", amb=0.06, dif=0.25, spec=0.08, exp=25)
    names = list(mats)
    k.materials = [mats[n] for n in names]
    mid = {n: i for i, n in enumerate(names)}
    terrain_mats = []

    def block_mat(bx, by):
        """Material ksMultilayer_fresnel_nm del bloque de 1 km (foto otoñal + máscara + 4 granos CC0)."""
        key = f"blk_{bx}_{by}"
        if key in mid:
            return mid[key]
        add_tex(f"svz_{key}_d.dds", (TEX / f"{key}_d.dds").read_bytes())
        add_tex(f"svz_{key}_m.dds", (TEX / f"{key}_m.dds").read_bytes())
        m = kn5.Material(f"svz_terrain_{bx}_{by}", shader="ksMultilayer_fresnel_nm")
        for pn, val in (("ksAmbient", 0.23), ("ksDiffuse", 0.2), ("ksSpecular", 0.0), ("ksSpecularEXP", 5.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.0), ("multR", 1 / 2.0), ("multG", 1 / 3.0),
                        ("multB", 1 / 4.0), ("multA", 1 / 2.5), ("magicMult", 1.0), ("fresnelC", 0.0),
                        ("fresnelEXP", 2.0), ("fresnelMaxLevel", 0.0), ("tarmacSpecularMultiplier", 0.0),
                        ("detailNMMult", 0.0)):
            m.prop(pn, val)
        m.textures = [("txDiffuse", 0, f"svz_{key}_d.dds"), ("txMask", 1, f"svz_{key}_m.dds"),
                      ("txDetailR", 2, "svz_detail_R.dds"), ("txDetailG", 3, "svz_detail_G.dds"),
                      ("txDetailB", 4, "svz_detail_B.dds"), ("txDetailA", 5, "svz_detail_A.dds"),
                      ("txDetailNM", 21, "svz_flat_nm.dds")]
        k.materials.append(m)
        mid[key] = len(k.materials) - 1
        terrain_mats.append(m.name)
        return mid[key]
    root = k.root; root.name = TRACK_ID
    roads = kn5.Node("ROADS"); verges = kn5.Node("VERGES"); terr = kn5.Node("TERRAIN"); misc = kn5.Node("MISC")
    root.children += [roads, verges, terr, misc]

    pending_verges = []                  # arcenes: se mallan tras el terreno (drape_verge)
    for st in strokes:
        tun = st.free == 2
        tun_x = tun | np.r_[tun[1:], False] | np.r_[False, tun[:-1]]      # una fila de solape con la calzada exterior
        for rows, tag, suf in ((~tun, "", ""), (tun_x, "TUN_", "_t")):
            if not (rows & st.keep).any():
                continue
            for pi, (p, u, t) in enumerate(road_mesh(st, rows)):
                s_mid = float(np.mean(u[:, 1])) * DASH          # v = s / DASH: las líneas de borde pueden ir por tramos
                ek = "e" if bool(mk.edges_at(st, s_mid)) else "n"
                roads.children.append(kn5.make_mesh(f"1ROAD_{tag}{st.ref}_{st.id}_{pi}", p, u, t, mid[f"{st.cls}_{ek}{suf}"]))
        for side in (1, -1):
            for pi, (p, u, t) in enumerate(verge_mesh(st, side)):
                pending_verges.append((f"1GRASS_verge_{st.id}_{'L' if side > 0 else 'R'}{pi}", p, t))
            for pi, (p, u, t) in enumerate(verge_mesh(st, side, sunk=True)):
                pending_verges.append((f"1GRASS_verge_sunk_{st.id}_{'L' if side > 0 else 'R'}{pi}", p, t))
    for fi, f in enumerate(fillets):
        fm = fillet_mesh([f])
        if fm:
            roads.children.append(kn5.make_mesh(f"1ROAD_junction_{fi}", *fm, mid["plain"]))
        for pi, (p, _u, t) in enumerate(fillet_verge_mesh(f)):
            pending_verges.append((f"1GRASS_verge_junction_{fi}_{pi}", p, t))
    for ai, a_ in enumerate(aprons):
        for pi, (p, _u, t) in enumerate(fillet_verge_mesh(a_)):
            pending_verges.append((f"1GRASS_verge_apron_{ai}_{pi}", p, t))
    ne = 0
    for st in strokes:
        for kk, n in enumerate(st.ends):
            if n == "mapend":
                (pp, pu, pt), (wp, wu, wt) = mapend_meshes(st, 0 if kk == 0 else len(st.xy) - 1)
                misc.children.append(kn5.make_mesh(f"1ROAD_turnaround_{ne}", pp, pu, pt, mid["plain"]))
                misc.children.append(kn5.make_mesh(f"1WALL_end_{ne}", wp, wu, wt, mid["concrete"]))
                ne += 1
    log(f"carreteras listas; {ne} finales de mapa")

    # calcos del firme: baches rotos, parches, piel de cocodrilo, grietas de borde y sellados (sin física)
    import decals as dc
    import road_props as rp0
    atl = dc.draw_atlas()
    add_tex("svz_decals.dds", dds.encode_bc((np.clip(atl.img, 0, 1) * 255).astype(np.uint8), "DXT5"))
    mdc = kn5.Material("svz_decals", alpha_tested=True)
    for pn, val in (("ksAmbient", 0.25), ("ksDiffuse", 0.25), ("ksSpecular", 0.08), ("ksSpecularEXP", 25.0),
                    ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
        mdc.prop(pn, val)
    mdc.textures = [("txDiffuse", 0, "svz_decals.dds")]
    k.materials.append(mdc); mid["decals"] = len(k.materials) - 1
    dnode = kn5.Node("ROAD_DECALS"); root.children.append(dnode)
    drng = np.random.default_rng(17)
    dparts, dcount = [], {}
    for st in strokes:
        out_, cnt_ = dc.place(st, road_grid(st), atl, drng)
        dparts += out_
        for k_, v_ in cnt_.items():
            dcount[k_] = dcount.get(k_, 0) + v_
    for i, (p, u, t) in enumerate(rp0.merge(dparts, 30000, tile=250.0)):
        nd = kn5.make_mesh(f"DECALS_{i}", p, u, t, mid["decals"])
        nd.lod_out = 150.0; nd.cast_shadows = False
        dnode.children.append(nd)
    log("calcos del firme: " + ", ".join(f"{k_} {v_}" for k_, v_ in sorted(dcount.items())))

    import water
    wat = water.Water(sample, strokes)
    tiles = build_terrain(sample, ext, strokes, fillets, shore=wat.shore(), aprons=aprons)
    if water.ON:
        log(wat.summary() + f"; terreno hundido bajo el agua: {wat.carve(tiles)} vértices")
    vp_pads, vp_walls = vp.meshes()
    if vp.pads:
        log(f"miradores: terreno nivelado en {vp.terrain(tiles)} vértices")
    # explanadas: sus vértices y los puntos medios de sus triángulos, para la red de seguridad del terreno
    pad_pts = [np.vstack([P_, P_[T_].mean(1)]) for P_, U_, T_, s_ in vp_pads]
    nlow = clamp_under_roads(tiles, strokes, fillets, extra=pad_pts)
    log(f"terreno bajado bajo la calzada (red de seguridad): {nlow} vértices")
    tz_v = terrain_sampler(tiles)
    for name, p, t in pending_verges:
        # el hundido, bajo los demás también por fuera (donde se cruza con el arcén de un relleno)
        p = drape_verge(p, tz_v, VERGE_COVER / 2 if "_sunk_" in name else VERGE_COVER)
        lx, ly = W(p[:, 0], p[:, 2])
        bx, by = int(np.floor(lx.mean() / 1000)), int(np.floor(ly.mean() / 1000))
        verges.children.append(kn5.make_mesh(name, p, block_uv(lx, ly, bx, by), t, block_mat(bx, by)))
    # agrupar teselas en bloques de 1 km (o menos si superan 65k vértices)
    holes = SX.portal_holes(tiles, strokes)
    if holes:
        log(f"bocas de túnel: {sum(int(h.sum()) for h in holes.values())} celdas de terreno quitadas")
    blocks = {}
    for tx, ty, res, X, Y, H in tiles:
        blocks.setdefault((int(tx // 1000), int(ty // 1000)), []).append(
            ((int(tx // 500), int(ty // 500)), res, X, Y, H, holes.get((int(round(tx)), int(round(ty))))))
    nverts = 0
    faces = slopes.Faces(strokes, natural=sample)
    for (bx, by), lst in sorted(blocks.items()):
        acc_p, acc_u, acc_t, cnt, part = [], [], [], 0, 0
        def flush():
            nonlocal acc_p, acc_u, acc_t, cnt, part
            if acc_p:
                terr.children.append(kn5.make_mesh(f"1GRASS_terrain_{bx}_{by}_{part}", np.vstack(acc_p), np.vstack(acc_u),
                                                   np.vstack(acc_t), block_mat(bx, by)))
                part += 1
            acc_p, acc_u, acc_t, cnt = [], [], [], 0
        # mallas de 500 m como máximo: en alta montaña un bloque de 1 km con 800 m de desnivel pasa de la esfera
        # envolvente que AC admite
        lst = sorted(lst, key=lambda e: e[0])
        last_q = None
        for q_, res, X, Y, H, hole in lst:
            if last_q is not None and q_ != last_q:
                flush()
            last_q = q_
            p, u, t = tile_mesh(X, Y, H, skirt=2.0 if res <= 10 else 6.0, bx=bx, by=by, hole=hole)
            if res <= 5.0:                      # caras de talud junto a las vías: malla propia (slopes.py)
                t = faces.split(p, t, W, ngrid=X.shape[0] ** 2, block=(bx, by))
            if cnt + len(p) > 65000:
                flush()
            acc_t.append(t + cnt); acc_p.append(p); acc_u.append(u); cnt += len(p)
            nverts += len(p)
        flush()
    log(f"terreno: {len(tiles)} teselas, {nverts / 1e6:.2f} M vértices, {len(terr.children)} mallas")
    if faces.parts:
        # un material por tipo y bloque de 1 km: gris con la luminosidad de la ortofoto de ese bloque
        for (kind, (bx_, by_)), parts in sorted(faces.parts.items()):
            key_ = f"talud_{kind}_{bx_}_{by_}"
            add_tex(f"svz_{key_}.dds", dds.encode_bc(slopes.texture(kind, bx_, by_), "DXT1"))
            k.materials.append(material(f"svz_{key_}", f"svz_{key_}.dds", amb=0.24, dif=0.26, spec=0.02, exp=8))
            mid[key_] = len(k.materials) - 1
            for i, (p, u, t) in enumerate(rp0.merge(parts, 60000, tile=500.0)):
                terr.children.append(kn5.make_mesh(f"1GRASS_{key_}_{i}", p, u, t, mid[key_]))
        log(faces.summary())
    if has_sea():
        from PIL import Image as _Im
        sea_rgb = np.zeros((64, 64, 3), np.uint8); sea_rgb[...] = (22, 64, 88)
        add_tex("svz_sea.dds", dds.encode_bc(sea_rgb, "DXT1"))
        nm_ = np.zeros((64, 64, 3), np.uint8); nm_[...] = (128, 128, 255)
        add_tex("svz_sea_nm.dds", dds.encode_bc(nm_, "DXT1"))
        msea = kn5.Material("svz_sea", shader="ksPerPixel")
        for pn, val in (("ksAmbient", 0.35), ("ksDiffuse", 0.35), ("ksSpecular", 0.9), ("ksSpecularEXP", 120.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.0)):
            msea.prop(pn, val)
        msea.textures = [("txDiffuse", 0, "svz_sea.dds")]
        k.materials.append(msea); mid["sea"] = len(k.materials) - 1
        snode = kn5.Node("SEA"); root.children.append(snode)
        for nm, p_, u_, t_ in sea_meshes():
            nd = kn5.make_mesh(nm, p_, u_, t_, mid["sea"]); nd.cast_shadows = False
            snode.children.append(nd)
        log(f"mar: {len(snode.children)} teselas de 1 km a cota {SEA_LEVEL} m (+{SEA_MARGIN / 1000:.0f} km alrededor)")
    import horizon
    if horizon.ON:                       # anillo de relieve de fondo (horizon.py): sin física, sin sombras
        tx0, ty0 = np.ceil(ext[0] / 250) * 250, np.ceil(ext[1] / 250) * 250
        tx1, ty1 = np.floor(ext[2] / 250) * 250, np.floor(ext[3] / 250) * 250
        want = (horizon.INNER[0] * 1000, horizon.INNER[1] * 1000, (horizon.INNER[2] + 1) * 1000, (horizon.INNER[3] + 1) * 1000)
        if (tx0, ty0, tx1, ty1) != tuple(float(v) for v in want):
            raise SystemExit(f"horizonte: el terreno cubre {(tx0, ty0, tx1, ty1)} y el anillo empieza en {want}: "
                             "quedaría un hueco entre los dos")
        add_tex("svz_hz_mask.dds", (TEX / "hz_mask.dds").read_bytes())
        hnode = kn5.Node("HORIZON"); root.children.append(hnode)
        hv = 0; hmat = {}
        for nm, p_, u_, t_, (hx, hy) in horizon.meshes(L):
            key = f"hz_{hx}_{hy}"
            if key in hmat:
                nd = kn5.make_mesh(nm, p_, u_, t_, hmat[key]); nd.cast_shadows = False
                hnode.children.append(nd); hv += len(p_)
                continue
            add_tex(f"svz_{key}_d.dds", (TEX / f"{key}_d.dds").read_bytes())
            m = kn5.Material(f"svz_horizon_{hx}_{hy}", shader="ksMultilayer_fresnel_nm")
            for pn, val in (("ksAmbient", 0.23), ("ksDiffuse", 0.2), ("ksSpecular", 0.0), ("ksSpecularEXP", 5.0),
                            ("ksEmissive", 0.0), ("ksAlphaRef", 0.0), ("multR", 1 / 2.0), ("multG", 1 / 3.0),
                            ("multB", 1 / 4.0), ("multA", 1 / 2.5), ("magicMult", 1.0), ("fresnelC", 0.0),
                            ("fresnelEXP", 2.0), ("fresnelMaxLevel", 0.0), ("tarmacSpecularMultiplier", 0.0),
                            ("detailNMMult", 0.0)):
                m.prop(pn, val)
            m.textures = [("txDiffuse", 0, f"svz_{key}_d.dds"), ("txMask", 1, "svz_hz_mask.dds"),
                          ("txDetailR", 2, "svz_detail_R.dds"), ("txDetailG", 3, "svz_detail_G.dds"),
                          ("txDetailB", 4, "svz_detail_B.dds"), ("txDetailA", 5, "svz_detail_A.dds"),
                          ("txDetailNM", 21, "svz_flat_nm.dds")]
            k.materials.append(m); hmat[key] = len(k.materials) - 1     # fuera de GRASS_MATERIALS (CSP)
            nd = kn5.make_mesh(nm, p_, u_, t_, hmat[key]); nd.cast_shadows = False
            hnode.children.append(nd); hv += len(p_)
        log(f"horizonte: {len(hnode.children)} mallas, {hv / 1e6:.2f} M vértices, anillo de {horizon.KM} km a "
            f"{horizon.RES:.0f} m")
    # escalón asfalto -> terreno donde no hay arcén (cruces): terreno a 0,3 m del borde frente a la cota del borde
    tz_ = terrain_sampler(tiles); steps = []
    for st in strokes:
        for side in (1, -1):
            rows = np.flatnonzero(st.keep & st.verge_skip[side] & ~st.verge_sunk[side])  # sin arcén hundido
            if len(rows):
                q = st.xy[rows] + (side * (st.hwv[rows] + 0.3))[:, None] * st.left[rows]
                on_other = np.zeros(len(q), bool)          # puntos que caen sobre asfalto (otra vía o relleno): no cuentan
                for f in fillets:
                    if np.min(np.linalg.norm(q - f["center"], axis=1)) < 40:
                        from matplotlib.path import Path as _MP
                        on_other |= _MP(f["poly"]).contains_points(q, radius=0.3) | _MP(f["poly"]).contains_points(q, radius=-0.3)
                for o in strokes:
                    if o is st:
                        continue
                    d_, j_ = o.tree.query(q)
                    on_other |= (d_ < o.hwv[j_] + 0.2) & o.keep[j_]
                if (~on_other).any():
                    steps.append((st.edge_z(rows, side) - tz_(q[:, 0], q[:, 1]))[~on_other])
    if steps:
        st_ = np.concatenate(steps); st_ = st_[np.isfinite(st_)]
        log(f"escalón al salir del asfalto sin arcén: mediana {np.median(st_):.2f} m, p95 {np.percentile(st_, 95):.2f} m, "
            f"máx {st_.max():.2f} m ({len(st_)} puntos)")

    # marcas viales (vías con líneas según la ortofoto; continua donde no hay visibilidad de adelantamiento)
    mrng = np.random.default_rng(23)
    add_tex("svz_center.dds", dds.encode_bc((np.clip(mk.center_atlas(mrng), 0, 1) * 255).astype(np.uint8), "DXT5"))
    marr, mcells = mk.marks_atlas(mrng)
    add_tex("svz_marks.dds", dds.encode_bc((np.clip(marr, 0, 1) * 255).astype(np.uint8), "DXT5"))
    add_tex("svz_studs.dds", dds.encode_bc(np.full((16, 16, 3), 235, np.uint8), "DXT1"))
    for nm_, tex_ in (("svz_center", "svz_center.dds"), ("svz_marks", "svz_marks.dds")):
        m_ = kn5.Material(nm_, alpha_tested=True)
        for pn, val in (("ksAmbient", 0.27), ("ksDiffuse", 0.27), ("ksSpecular", 0.1), ("ksSpecularEXP", 30.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            m_.prop(pn, val)
        m_.textures = [("txDiffuse", 0, tex_)]
        k.materials.append(m_); mid[nm_] = len(k.materials) - 1
    k.materials.append(material("svz_studs", "svz_studs.dds", amb=0.3, dif=0.3, spec=0.6, exp=60)); mid["svz_studs"] = len(k.materials) - 1
    node_pts = [np.array((n["x"], n["y"])) for n in NET["nodes"]
                if any(n["id"] in [e for e in st_.ends if isinstance(e, int)] for st_ in strokes)]
    strips, marks_p, stud_p = [], [], []
    stats = []
    for st in strokes:
        grids = road_grid(st)
        if mk.center(st):
            types = mk.line_types(st, mk.no_passing(st, tz_, None), node_pts)
            for Q, UV in mk.center_meshes(st, grids, types, None):
                strips.append(mk.grid_mesh(Q, UV))
            for Q, UV in mk.return_arrows(st, grids, types, mcells):
                marks_p.append(mk.grid_mesh(Q, UV))
            cont = np.mean((types[1] == mk.CONT) | (types[-1] == mk.CONT))
            stats.append(f"{st.ref} {cont * 100:.0f} %")
        for Q, UV in mk.junction_marks(st, grids, strokes, find_main, mcells):
            marks_p.append(mk.grid_mesh(Q, UV))
        for Q, UV in roundabouts.marks(st, grids, mcells, mk.rect_world):
            marks_p.append(mk.grid_mesh(Q, UV))
        stud_p += mk.studs(st, grids, L, SECTIONS[st.cls]["edge_line"])
    mnode = kn5.Node("ROAD_MARKINGS"); root.children.append(mnode)
    for nm_, parts_, mat_, lod_ in (("MARK_CENTER", strips, "svz_center", 450.0), ("MARK_SYMBOLS", marks_p, "svz_marks", 200.0),
                                    ("MARK_STUDS", stud_p, "svz_studs", 350.0)):
        for i, (p, u, t) in enumerate(rp0.merge(parts_, 30000, tile=250.0)):
            nd = kn5.make_mesh(f"{nm_}_{i}", p, u, t, mid[mat_])
            nd.lod_out = lod_; nd.cast_shadows = False
            mnode.children.append(nd)
    log(f"marcas viales: línea central continua (algún sentido) {', '.join(stats)}; símbolos {len(marks_p)}; captafaros {len(stud_p)}")

    # muro perimetral invisible en el borde del terreno
    x0, y0, x1, y1 = ext
    corners = [(x0 + 20, y0 + 20), (x1 - 20, y0 + 20), (x1 - 20, y1 - 20), (x0 + 20, y1 - 20)]
    wp, wt = [], []
    for i in range(4):
        a, b = corners[i], corners[(i + 1) % 4]
        base = len(wp)
        for q in (a, b):
            for z in (0.0, 1800.0):
                wp.append([*L(*q), z])
        wt += [[base, base + 1, base + 2], [base + 2, base + 1, base + 3], [base, base + 2, base + 1], [base + 2, base + 3, base + 1]]
    Wp = np.array(wp)[:, [0, 2, 1]]
    wall = kn5.make_mesh("1WALL_perimeter", Wp, np.zeros((len(Wp), 2)), np.array(wt), mid["concrete"])
    wall.visible = True; wall.renderable = False; wall.cast_shadows = False
    misc.children.append(wall)
    # modo pasillo: muro invisible a CORRIDOR["wall"] m de las vías (no deja salir al fondo de baja resolución)
    cw = corridor_walls(ext, terrain_sampler(tiles), mid["concrete"])
    misc.children += cw
    if corridor.ON:
        log(corridor.summary() + (f"; muro del pasillo: {len(cw)} mallas" if cw else ""))

    # rotondas: bordillo rojo y blanco de la isleta (roundabouts.py), solo visual
    kbs = roundabouts.kerb_mesh(strokes, terrain_sampler(tiles), L)
    if kbs:
        add_tex("svz_kerb.dds", dds.encode_bc(roundabouts.kerb_texture(), "DXT1"))
        k.materials.append(material("svz_kerb", "svz_kerb.dds", amb=0.3, dif=0.3, spec=0.05, exp=10))
        for i, kb in enumerate(kbs):
            kn = kn5.make_mesh("ROUNDABOUT_KERB" + (f"_{i}" if i else ""), *kb, len(k.materials) - 1)
            kn.lod_out = 800.0
            misc.children.append(kn)
        log(f"rotondas: {len(roundabouts.rings())} en OSM con radio >= {roundabouts.MIN_R:.0f} m; bordillo en las de paso")

    # puentes y túneles (structures.py): tableros, pretiles, estribos, pilas, caños, tubos, bocas y luminarias
    import road_props as rp
    sparts, slamps = SX.meshes(strokes, sample)
    sparts += slopes.wall_parts(strokes, terrain_sampler(tiles))
    sparts += wat.dam_parts()
    sparts += vp_walls
    for i_, (P_, U_, T_, surf_) in enumerate(vp_pads):          # explanadas rodables de los miradores
        X_, Z_ = L(P_[:, 0], P_[:, 1])
        roads.children.append(kn5.make_mesh(f"1ROAD_PAD_{i_}", np.column_stack([X_, P_[:, 2], Z_]), U_, T_, mid["plain"]))
    wmeshes = wat.meshes(terrain_sampler(tiles, holes))
    if wmeshes:
        add_tex("svz_water.dds", dds.encode_bc(np.full((64, 64, 3), (30, 66, 72), np.uint8), "DXT1"))
        mw = kn5.Material("svz_water", shader="ksPerPixel")
        for pn, val in (("ksAmbient", 0.3), ("ksDiffuse", 0.3), ("ksSpecular", 0.8), ("ksSpecularEXP", 100.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.0)):
            mw.prop(pn, val)
        mw.textures = [("txDiffuse", 0, "svz_water.dds")]
        k.materials.append(mw); mid["water"] = len(k.materials) - 1
        wnode_ = kn5.Node("WATER"); root.children.append(wnode_)
        for nm_, P_, U_, T_ in wmeshes:
            X_, Z_ = L(P_[:, 0], P_[:, 1])
            nd = kn5.make_mesh(nm_, np.column_stack([X_, P_[:, 2], Z_]), U_, T_, mid["water"])
            nd.cast_shadows = False
            wnode_.children.append(nd)
        WATER_MATS = ["svz_water"]
        log(f"agua: {len(wmeshes)} mallas de lámina")
    if sparts or slamps:
        smid = {}
        for nm_, img in SX.textures(np.random.default_rng(31)).items():
            add_tex(f"svz_str_{nm_}.dds", dds.encode_bc(img, "DXT1"))
            amb_, dif_ = SX.MAT_LIGHT[nm_]
            k.materials.append(material(f"svz_str_{nm_}", f"svz_str_{nm_}.dds", amb=amb_, dif=dif_, spec=0.05, exp=12))
            smid[nm_] = len(k.materials) - 1
        stn = kn5.Node("STRUCTURES"); root.children.append(stn)
        groups = {}
        # todo lo no rodable visible por las dos caras (muretes, pretiles, muros, bajos de galerías y viaductos
        # cubiertos): se pasa por debajo o por detrás; la copia es solo visual
        sparts = SX.split_parts(SX._both(sparts, mats=None))
        for mat_, role, P_, U_, T_ in sparts:
            X_, Z_ = L(P_[:, 0], P_[:, 1])
            groups.setdefault((mat_, role), []).append((np.column_stack([X_, P_[:, 2], Z_]), U_, T_))
        for (mat_, role), lst in sorted(groups.items()):
            pref = {"wall": "1WALL_STR", "road": "1ROAD_STR", "vis": "STR"}[role]
            for i, (p, u, t) in enumerate(rp.merge(lst, 30000)):
                stn.children.append(kn5.make_mesh(f"{pref}_{mat_}_{i}", p, u, t, smid[mat_]))
        for i, (P_, U_, T_) in enumerate(slamps):        # una malla por luminaria: CSP pone una luz en cada una
            X_, Z_ = L(P_[:, 0], P_[:, 1])
            nd = kn5.make_mesh(f"SVZ_TLAMP_{i}", np.column_stack([X_, P_[:, 2], Z_]), U_, T_, smid["tunnel_lamp"])
            nd.cast_shadows = False; nd.lod_out = 1500.0
            stn.children.append(nd)
        if SX.has_tunnels(strokes):
            EXT_EXTRA = SX.EXT_TUNNEL
        log(f"estructuras: {len(stn.children)} mallas, {len(slamps)} luminarias de túnel")

    # elementos de carretera (F4): guardarraíles en desniveles y hitos de arista
    add_tex("svz_guardrail.dds", dds.encode_bc(rp.tex_guardrail(), "DXT1"))
    add_tex("svz_delineator.dds", dds.encode_bc(rp.tex_delineator(), "DXT1"))
    mats_extra = {"guardrail": material("svz_guardrail", "svz_guardrail.dds", amb=0.3, dif=0.3, spec=0.4, exp=40),
                  "delineator": material("svz_delineator", "svz_delineator.dds", amb=0.3, dif=0.3, spec=0.1, exp=10)}
    for nm, m in mats_extra.items():
        k.materials.append(m); mid[nm] = len(k.materials) - 1
    propn = kn5.Node("PROPS"); root.children.append(propn)
    beams_all, posts_all, walls_all, delis = [], [], [], []
    gr_len = 0.0
    tz = terrain_sampler(tiles)
    space = rp.RoadSpace(strokes, fillets)
    for st in strokes:
        sides = rp.guardrail_sides(st, tz, sample, space)
        b_, p_, w_ = rp.guardrail_meshes(st, sides, L)
        beams_all += b_; posts_all += p_; walls_all += w_
        gr_len += sum(m.sum() for m in sides.values()) * STEP
        delis += rp.delineators(st, L, space=space)
    for i, (p, u, t) in enumerate(rp.merge(beams_all, 20000)):
        propn.children.append(kn5.make_mesh(f"GUARDRAIL_{i}", p, u, t, mid["guardrail"]))
    for i, (p, u, t) in enumerate(rp.merge(posts_all, 20000)):
        propn.children.append(kn5.make_mesh(f"GUARDRAIL_POSTS_{i}", p, u, t, mid["guardrail"]))
    for i, (p, u, t) in enumerate(rp.merge(walls_all, 20000)):
        wnode = kn5.make_mesh(f"1WALL_guardrail_{i}", p, u, t, mid["concrete"])
        wnode.visible = True; wnode.renderable = False; wnode.cast_shadows = False   # convención Kunos: física sí, dibujo no
        propn.children.append(wnode)
    for i, (p, u, t) in enumerate(rp.merge(delis, 20000)):
        dn = kn5.make_mesh(f"DELINEATORS_{i}", p, u, t, mid["delineator"])
        dn.lod_out = 600.0
        propn.children.append(dn)
    log(f"guardarraíles: {gr_len / 1000:.1f} km; hitos de arista: {len(delis) // 2}")

    # vallados y puertas de urbanización (config FENCES / GATES)
    import roadside
    if roadside.FENCES or roadside.GATES:
        rmid = {}
        for nm, (img, alpha) in roadside.textures().items():
            add_tex(f"svz_rs_{nm}.dds", dds.encode_bc(img, "DXT5" if alpha else "DXT1"))
            m = material(f"svz_rs_{nm}", f"svz_rs_{nm}.dds", amb=0.28, dif=0.3, spec=0.05, exp=12)
            if alpha:
                m.alpha_tested = True; m.prop("ksAlphaRef", 0.5)
            k.materials.append(m); rmid[nm] = len(k.materials) - 1
        rs_parts = roadside.fence_meshes(strokes, tz, space) + roadside.gate_meshes(strokes, tz)
        groups = {}
        for mat, P, U, T, coll in rs_parts:
            X, Z = L(P[:, 0], P[:, 1])
            groups.setdefault((mat, coll), []).append((np.column_stack([X, P[:, 2], Z]), U, T))
        for (mat, coll), lst in sorted(groups.items()):
            for i, (p, u, t) in enumerate(rp.merge(lst, 30000)):
                nd = kn5.make_mesh(f"{'1WALL_rs' if coll else 'RS'}_{mat}_{i}", p, u, t, rmid[mat])
                nd.lod_out = 900.0
                propn.children.append(nd)
        log(f"vallados y puertas: {len(rs_parts)} piezas")

    # árboles (F4): planos cruzados con el atlas renderizado en Blender
    atlas = M.BUILD / "trees" / "atlas.dds"
    if atlas.exists() and (M.BUILD / "trees" / "instances.npz").exists():
        import tree_mesh
        add_tex("svz_trees.dds", atlas.read_bytes())
        mt = kn5.Material("svz_trees", shader="ksTree", alpha_tested=True)
        for pn, val in (("ksAmbient", 0.22), ("ksDiffuse", 0.2), ("ksSpecular", 0.0), ("ksSpecularEXP", 10.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            mt.prop(pn, val)
        mt.textures = [("txDiffuse", 0, "svz_trees.dds")]
        k.materials.append(mt); mid["trees"] = len(k.materials) - 1
        vegn = kn5.Node("VEGETATION"); root.children.append(vegn)
        ntrees = 0
        import vineyards
        drops = [vineyards.in_vineyard()]
        if M.OSM_BUILDINGS.exists():                   # nada de árboles dentro de las casas
            import villages
            drops.append(villages.footprint_mask())
        if vp.pads:                                    # ni dentro de los miradores
            drops.append(vp.drop)
        if wat.lakes:                                  # ni en los lagos
            drops.append(wat.drop)
        drops = [d_ for d_ in drops if d_ is not None]
        def drop_fn(x, y):
            return np.logical_or.reduce([d_(x, y) for d_ in drops])
        nvt = 0
        for name, p, u, t, nr, is_near, nt in tree_mesh.tree_groups(L, terrain_sampler(tiles), drop=drop_fn if drops else None):
            node = kn5.make_mesh(name, p, u, t, mid["trees"], normals=nr)
            node.lod_out = 900.0 if is_near else 2500.0
            node.cast_shadows = is_near
            vegn.children.append(node)
            ntrees += nt; nvt += len(p)
        log(f"árboles: {ntrees} en {len(vegn.children)} mallas, {nvt / 1e6:.2f} M vértices")

    # viñedo (F4): hileras de cepas otoñales sobre las hileras reales de la ortofoto
    vines = M.BUILD / "vines"
    if (vines / "rows.npz").exists() and (vines / "vines.dds").exists():
        import vineyards
        add_tex("svz_vines.dds", (vines / "vines.dds").read_bytes())
        mv = kn5.Material("svz_vines", shader="ksTree", alpha_tested=True)
        for pn, val in (("ksAmbient", 0.24), ("ksDiffuse", 0.22), ("ksSpecular", 0.0), ("ksSpecularEXP", 10.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            mv.prop(pn, val)
        mv.textures = [("txDiffuse", 0, "svz_vines.dds")]
        k.materials.append(mv); mid["vines"] = len(k.materials) - 1
        vinen = kn5.Node("VINEYARD"); root.children.append(vinen)
        nv = 0
        for name, p, u, t, nr in vineyards.vine_groups(L, terrain_sampler(tiles)):
            node = kn5.make_mesh(name, p, u, t, mid["vines"], normals=nr)
            node.lod_out = 400.0
            node.cast_shadows = False
            vinen.children.append(node)
            nv += len(p)
        log(f"viñedo: {nv / 1e6:.2f} M vértices en {len(vinen.children)} mallas")

    # pueblos (F4): casas de piedra y revoco con teja árabe sobre las huellas de OSM, iglesias con torre
    bfile = M.OSM_BUILDINGS
    if bfile.exists() and bfile.read_bytes()[:1] == b"{":
        import villages
        road_xy = np.vstack([st.xy for st in strokes])
        road_hw = np.concatenate([st.hwv for st in strokes])
        parts, nb, dropped = villages.village_meshes(terrain_sampler(tiles), road_xy, road_hw)
        vm = {}
        for nm, img in villages.textures({p_[0] for p_ in parts}).items():     # solo las texturas que se usan
            add_tex(f"svz_bld_{nm}.dds", dds.encode_bc(img, "DXT1"))
            k.materials.append(material(f"svz_bld_{nm}", f"svz_bld_{nm}.dds", amb=0.24, dif=0.26,
                                        spec=0.06 if nm.startswith("roof") else 0.03, exp=12))
            vm[nm] = len(k.materials) - 1
        groups = {}
        for mat, P, uv, t in parts:
            c = P.mean(0)
            groups.setdefault((mat, int(np.floor(c[0] / 250)), int(np.floor(c[1] / 250))), []).append((P, uv, t))
        bn = kn5.Node("VILLAGES"); root.children.append(bn)
        for (mat, gx, gy), lst in sorted(groups.items()):
            chunks, cur, cnt = [], [], 0
            for P, uv, t in lst:
                if cnt + len(P) > 60000 and cur:
                    chunks.append(cur); cur, cnt = [], 0
                cur.append((P, uv, t + cnt)); cnt += len(P)
            if cur:
                chunks.append(cur)
            for ci, ch in enumerate(chunks):
                P = np.vstack([c[0] for c in ch]); U = np.vstack([c[1] for c in ch]); T = np.vstack([c[2] for c in ch])
                X, Z = L(P[:, 0], P[:, 1])
                pos = np.column_stack([X, P[:, 2], Z])
                # muros con colisión (WALL); tejados solo visuales
                nm = f"{'BLD_ROOF' if mat.startswith('roof') else '1WALL_bld_' + mat}_{gx}_{gy}_{ci}"
                node = kn5.make_mesh(nm, pos, U, T, vm[mat])
                node.lod_out = 3000.0
                bn.children.append(node)
        log(f"pueblos: {nb} edificios ({dropped} descartados por pisar la calzada), {len(bn.children)} mallas, "
            f"{len(vm)} materiales")

    # señalización vertical (F4)
    import signs as sg_
    sgl = sg_.place(strokes, find_main, tz)
    cst = sg_.place.stats
    log(f"curvas: {cst['curve']} señales de curva ({cst['advise']} con velocidad aconsejada, {cst['hidden']} de curva "
        f"escondida), {cst['series']} de sucesión de curvas")
    import region_signs as rs_                             # antes que los de puerto, que se apartan de ellos
    rsl = rs_.place(strokes, log)
    import pass_signs as ps_                               # puertos de montaña: en la cima, uno por sentido
    sgl += ps_.place(strokes, log, avoid=rsl)
    clear = sg_.Clearance(strokes, fillets)                 # ningún poste sobre el asfalto (curvas cerradas, cruces)
    chev = sg_.chevron_panels(strokes, clear)
    import direction_signs as ds_                          # preavisos (con las señales) y flechas en los cruces
    dpre, darr = ds_.place(strokes, sg_.place.town_of, clear, log)
    sgl += dpre
    A = sg_.draw_atlas([k_ for x in sgl for k_ in [x["key"]] + x.get("sub", [])] + [x["key"] for x in chev]
                       + [k_ for x in darr for k_ in x["keys"]])
    add_tex("svz_signs.dds", dds.encode_bc(np.asarray(A.img), "DXT5"))
    log(f"atlas de señales: {A.img.width} x {A.H} px" + (f", carteles grandes al {A.scale:.0%} para caber"
                                                        if A.scale < 1 else ""))
    ms = kn5.Material("svz_signs", alpha_tested=True)
    for pn, val in (("ksAmbient", 0.3), ("ksDiffuse", 0.3), ("ksSpecular", 0.1), ("ksSpecularEXP", 20.0),
                    ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
        ms.prop(pn, val)
    ms.textures = [("txDiffuse", 0, "svz_signs.dds")]
    k.materials.append(ms); mid["signs"] = len(k.materials) - 1
    plates, sposts = sg_.meshes(sgl, A, L, clear)
    n_mv = sum(bool(x.get("moved")) for x in sgl); n_dr = sum(bool(x.get("dropped")) for x in sgl)
    n_sm = sum(bool(x.get("small")) for x in sgl)
    from collections import Counter
    why = Counter(x["why"] for x in sgl if x.get("dropped"))       # por qué no había sitio
    sgl = [x for x in sgl if not x.get("dropped")]
    log(f"señales que pisaban la calzada, otra señal o un túnel / puente: {n_mv} movidas a lo largo de la vía, "
        f"{n_sm} de tamaño pequeño, {n_dr} quitadas"
        + (" (" + ", ".join(f"{k_}: {v_}" for k_, v_ in sorted(why.items())) + ")" if n_dr else ""))
    cpl, cpo = sg_.panel_meshes(chev, A, L)
    plates += cpl; sposts += cpo
    log(f"paneles direccionales: {len(chev)}")
    apl, apo = ds_.meshes(darr, A, L)
    plates += apl; sposts += apo
    chev = chev + darr                                      # en senales.json
    sn = kn5.Node("SIGNS"); root.children.append(sn)
    for i, (p, u, t) in enumerate(rp.merge(plates + sposts, 20000)):
        node = kn5.make_mesh(f"SIGNS_{i}", p, u, t, mid["signs"])
        node.lod_out = 700.0
        sn.children.append(node)
    cnt = {}
    for x in sgl:
        cnt[x["key"].split(":")[0]] = cnt.get(x["key"].split(":")[0], 0) + 1
    log(f"señales: {len(sgl)} " + ", ".join(f"{k_} {v_}" for k_, v_ in sorted(cnt.items())))

    # carteles de región (entrada a país / comunidad / provincia / comarca): automáticos en los cruces de límites
    # (catálogo común de region_signs.py) o REGION_SIGNS de maps/<id>/config.py
    if rsl:
        RA = rs_.draw_atlas({x["key"] for x in rsl})
        add_tex("svz_region_signs.dds", dds.encode_bc(np.asarray(RA.img), "DXT5"))
        mr = kn5.Material("svz_region_signs", alpha_tested=True)
        for pn, val in (("ksAmbient", 0.3), ("ksDiffuse", 0.3), ("ksSpecular", 0.1), ("ksSpecularEXP", 20.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            mr.prop(pn, val)
        mr.textures = [("txDiffuse", 0, "svz_region_signs.dds")]
        k.materials.append(mr); mid["region_signs"] = len(k.materials) - 1
        rpl, rpo = rs_.meshes(rsl, RA, L, ground=terrain_sampler(tiles))
        for i, (p, u, t) in enumerate(rp.merge(rpl + rpo, 20000)):
            node = kn5.make_mesh(f"REGION_SIGNS_{i}", p, u, t, mid["region_signs"])
            node.lod_out = 900.0
            sn.children.append(node)
        log("carteles de región: " + ", ".join(f"{x['key']} ({x['road']} s={x['s']:.0f})" for x in rsl))
    sg_.dump(sgl, chev + rsl, M.OUT / "senales.json")      # para revisarlas con tools/sign_views.py

    road_nodes = [n for n in roads.children + misc.children if n.cls == 2 and n.name.startswith("1ROAD")]
    validate(strokes, tiles, [n for n in road_nodes if not n.name.startswith("1ROAD_TUN")], fillets, holes)
    junction_views(strokes, fillets, M.OUT / "junctions.png")

    # alumbrado de travesías (F5): báculos con luminaria; CSP enciende una luz por cabeza de noche
    import layouts as lay
    import signs as sg2
    lamps = lay.streetlights(strokes, sg2.towns()[1])
    metal, heads = lay.lamp_meshes(lamps, L)
    add_tex("svz_lamp_metal.dds", dds.encode_bc(np.full((16, 16, 3), (92, 96, 98), np.uint8), "DXT1"))
    add_tex("svz_lamp_glass.dds", dds.encode_bc(np.full((16, 16, 3), (235, 225, 200), np.uint8), "DXT1"))
    k.materials.append(material("svz_lamp_metal", "svz_lamp_metal.dds", amb=0.3, dif=0.3, spec=0.3, exp=30))
    mid["lamp_metal"] = len(k.materials) - 1
    k.materials.append(material("svz_lamp_glass", "svz_lamp_glass.dds", amb=0.4, dif=0.4, spec=0.2, exp=20))
    mid["lamp_glass"] = len(k.materials) - 1
    ln = kn5.Node("STREETLIGHTS"); root.children.append(ln)
    for i, (p, u, t) in enumerate(rp.merge(metal, 30000)):
        nd = kn5.make_mesh(f"SVZ_POLES_{i}", p, u, t, mid["lamp_metal"]); nd.lod_out = 1200.0; ln.children.append(nd)
    for i, (p, u, t) in enumerate(heads):
        nd = kn5.make_mesh(f"SVZ_LAMP_{i}", p, u, t, mid["lamp_glass"]); nd.lod_out = 2500.0; ln.children.append(nd)
    log(f"farolas: {len(lamps)}")

    # datos de vértice sanos: nada no finito, normales y tangentes unitarias, sin triángulos degenerados
    bad = []
    for nd in k.root.walk():
        if nd.cls != 2:
            continue
        v = nd.vertices; t = nd.indices.reshape(-1, 3)
        ok = all(np.isfinite(v[f]).all() for f in ("pos", "normal", "uv", "tangent"))
        ok &= bool((np.abs(np.linalg.norm(v["normal"], axis=1) - 1) < 1e-3).all())
        ok &= bool((np.abs(np.linalg.norm(v["tangent"], axis=1) - 1) < 1e-3).all())
        ok &= not ((t[:, 0] == t[:, 1]) | (t[:, 1] == t[:, 2]) | (t[:, 0] == t[:, 2])).any()
        if nd.renderable and nd.visible:          # mallas visibles pequeñas: AC las descarta por esfera envolvente
            pc = v["pos"]; c = (pc.min(0) + pc.max(0)) / 2
            if np.sqrt(((pc - c) ** 2).sum(1)).max() > 800:
                ok = False
        if not ok:
            bad.append(nd.name)
    log(f"datos de vértice: {'OK' if not bad else 'FALLAN ' + ', '.join(bad[:10])}")
    for nm_ in bad[:10]:
        nd = next(n for n in k.root.walk() if n.name == nm_)
        v = nd.vertices; pc = v["pos"]; c = (pc.min(0) + pc.max(0)) / 2
        log(f"   {nm_}: finitos {all(np.isfinite(v[f]).all() for f in ('pos', 'normal', 'uv', 'tangent'))}, "
            f"radio {np.sqrt(((pc - c) ** 2).sum(1)).max():.0f} m, vértices {len(v)}")
    if bad:
        raise SystemExit("vértices inválidos: no se escribe el KN5")
    # todo lo generado (agua, árboles, casas, estructuras, señales...) dentro del terreno de la pista: fuera solo van
    # el anillo del horizonte y el mar (fondo). Lo que asome sobre el horizonte flota o se corta (lámina de El Villar)
    tx0, ty0 = np.ceil(ext[0] / 250) * 250, np.ceil(ext[1] / 250) * 250
    tx1, ty1 = np.floor(ext[2] / 250) * 250, np.floor(ext[3] / 250) * 250
    outside = []
    for nd in k.root.walk():
        if nd.cls != 2 or nd.name.startswith(("HORIZON_", "SEA_")):
            continue
        pc = nd.vertices["pos"]
        if not len(pc):
            continue
        x_, y_ = pc[:, 0] + OX, OY - pc[:, 2]
        over = max(tx0 - x_.min(), ty0 - y_.min(), x_.max() - tx1, y_.max() - ty1)
        if over > 1.0:
            outside.append((over, nd.name))
    if outside:
        outside.sort(reverse=True)
        log("fuera del terreno: " + ", ".join(f"{n} ({o:.0f} m)" for o, n in outside[:10]))
        raise SystemExit("mallas fuera del terreno de la pista (solo el horizonte y el mar pueden salir): no se escribe el KN5")
    log("todo dentro del terreno (salvo horizonte y mar): OK")

    if BUILD.exists():
        shutil.rmtree(BUILD)
    BUILD.mkdir(parents=True)
    world = write_sectors(k)
    # rasantes antes de los layouts: si falla la línea de IA, relayout.py puede rehacerlos sin repetir la build
    np.savez_compressed(M.BUILD / "profiles.npz", **{f"s{st.id}": np.column_stack([st.xy, st.z, st.e]) for st in strokes})
    write_layouts(strokes, terrain_mats, world, road_nodes)
    log("KN5: " + ", ".join(f"{f} {(BUILD / f).stat().st_size / 1e6:.0f} MB" for f in world))

    if "--install" in sys.argv:
        install()


if __name__ == "__main__":
    main()
