"""Layouts (salidas en los pueblos), línea de IA del bucle, tráfico de CSP y alumbrado de travesías.

El bucle (LOOP) y las salidas (LAYOUTS) están en maps/<id>/config.py, en UTM (independientes de la numeración de
nudos de la red, que cambia al regenerarla). La línea de IA va por el carril derecho; las parrillas de salida de
cada layout se colocan sobre ella, en el tramo más recto cerca del pueblo.
"""
from __future__ import annotations

import struct

import numpy as np
from scipy.ndimage import gaussian_filter1d

STEP = 4.0                 # m entre puntos de la línea de IA: AC se cuelga (AISpline::calculateNormals) con
                           # más de ~32k puntos; 70 km a 2 m eran 35k. A 4 m: ~18k
MAX_AI_POINTS = 30000
LANE = 0.5                 # el coche va a hw * LANE a la derecha del eje (centro del carril derecho)
import mapcfg as _M
_WIN = _M.WIN


def _loc(utm):
    return np.array([utm[0] - _WIN["x0"], utm[1] - _WIN["y0"]])


# bucle de IA (vía, cruce de entrada, cruce de salida) en UTM y salidas por pueblo: maps/<id>/config.py
LOOP = _M.C.LOOP
LAYOUTS = _M.C.LAYOUTS
DEFAULT_LAYOUT = _M.C.DEFAULT_LAYOUT      # layout de la raíz de la pista
TURN_PAD = float(getattr(_M.C, "TURN_PAD", 6.0))   # m que la explanada de giro de un final de mapa sobresale de la calzada
VMAX = {"primary": 90 / 3.6, "secondary": 80 / 3.6, "tertiary": 70 / 3.6}
A_LAT, A_DEC, A_ACC = 4.0, 3.5, 1.8


def _surface_z(st, idx, lat):
    """Cota real de la calzada en la fila idx y posición lateral lat: plano de la principal (zover) en los
    empalmes, sección con peralte en el resto."""
    z = st.lat_z(idx, lat)
    if st.zover is not None:
        base = np.array([-1, -0.5, 0, 0.5, 1]) * st.hwv[idx]
        row = st.zover[idx]
        if not np.isnan(row).all():
            own = st.z[idx] + _section(st, idx, base)
            row = np.where(np.isnan(row), own, row)
            z = float(np.interp(np.clip(lat, -st.hwv[idx], st.hwv[idx]), base, row))
    return z


def _section(st, idx, o):
    import surface
    return surface.section(st.e[idx], o)


def _uturn(sg, nx):
    """Si el bucle vuelve por la misma vía desde un final de mapa (LOOP = [(vía, A, B), (vía, B, A)] en un mapa
    lineal), media vuelta a izquierdas por la explanada de giro (mapend_meshes de build_track): curva hasta el borde
    derecho de un círculo centrado en la explanada, semicírculo por delante y curva al carril de vuelta.
    Devuelve los puntos intermedios (sin P0 ni P2) o None si no es una media vuelta."""
    st = sg["st"]
    if nx["st"] is not st:
        return None
    n = len(st.xy); b = sg["b"]
    end_k = 0 if b == 0 else 1 if b == n - 1 else None
    if end_k is None or st.ends[end_k] != "mapend":
        return None
    end_i = 0 if end_k == 0 else n - 1
    t = st.t[end_i] * (1 if end_i == n - 1 else -1)           # hacia fuera
    left = np.array([-t[1], t[0]]); right = -left
    R = st.hwv[end_i] + TURN_PAD
    c = st.xy[end_i] - t * (R * 0.4)                          # centro de la explanada
    r = max(R - 2.4, st.hwv[end_i] * LANE + 1.0)                      # el coche (≈ 1,9 m de ancho) no pisa el borde
    E, F = c + right * r, c + left * r

    def bez(P0, T0, P3, T3):
        Lb = np.linalg.norm(P3 - P0)
        u = np.linspace(0, 1, max(3, int(Lb / 1.0)))[:, None]
        C1, C2 = P0 + T0 * Lb / 3, P3 - T3 * Lb / 3
        return (1 - u) ** 3 * P0 + 3 * (1 - u) ** 2 * u * C1 + 3 * (1 - u) * u ** 2 * C2 + u ** 3 * P3

    P0, P2 = sg["xy"][-1], nx["xy"][0]
    a0 = np.arctan2(right[1], right[0])
    ang = a0 + np.linspace(0, np.pi, max(8, int(np.pi * r / 1.0)))  # a izquierdas: derecha -> delante -> izquierda
    arc = c + r * np.column_stack([np.cos(ang), np.sin(ang)])
    return np.vstack([bez(P0, sg["t"][-1], E, t)[1:-1], arc, bez(F, -t, P2, nx["t"][0])[1:-1]])


def loop_path(strokes, nodes):
    """Puntos del bucle cada STEP m en el carril derecho: dict con xy, z, t, hw, cls, s.
    En cada cruce el paso de una vía a otra es una curva de Bézier por el interior del cruce (no una cuerda que
    se salga del asfalto) y la cota de cada punto es la de la superficie real de la calzada que pisa."""
    by_ref = {st.ref: st for st in strokes}
    segs = []
    for ref, p_in, p_out in LOOP:
        st = by_ref[ref]
        a = int(st.tree.query(_loc(p_in))[1]); b = int(st.tree.query(_loc(p_out))[1])
        idx = np.arange(a, b + 1) if b >= a else np.arange(a, b - 1, -1)
        trim = 6                                            # 12 m: el empalme es una curva por el cruce
        idx = idx[trim:len(idx) - trim]
        d = 1 if b >= a else -1
        t = st.t[idx] * d
        right = np.column_stack([t[:, 1], -t[:, 0]])
        xy = st.xy[idx] + right * (st.hwv[idx] * LANE)[:, None]
        segs.append(dict(xy=xy, t=t, hw=st.hwv[idx], cls=[st.cls] * len(idx), st=st, b=b))
    # empalmes: Bézier cuadrática entre el final de un tramo y el principio del siguiente
    parts = []
    for i, sg in enumerate(segs):
        nx = segs[(i + 1) % len(segs)]
        parts.append((sg["xy"], sg["hw"], sg["cls"]))
        P0, P2 = sg["xy"][-1], nx["xy"][0]
        U = _uturn(sg, nx)
        if U is not None:                                   # vuelta en la explanada del final del tramo
            parts.append((U, np.full(len(U), sg["hw"][-1]), [sg["cls"][-1]] * len(U)))
            continue
        Lj = np.linalg.norm(P2 - P0)
        C = 0.5 * ((P0 + sg["t"][-1] * Lj * 0.5) + (P2 - nx["t"][0] * Lj * 0.5))
        u = np.linspace(0, 1, max(3, int(Lj / 1.0)))[1:-1, None]
        B = (1 - u) ** 2 * P0 + 2 * (1 - u) * u * C + u ** 2 * P2
        parts.append((B, np.full(len(B), sg["hw"][-1]), [sg["cls"][-1]] * len(B)))
    xy = np.vstack([q[0] for q in parts])
    hw = np.concatenate([q[1] for q in parts]); cls = sum((q[2] for q in parts), [])
    # remuestreo uniforme (cerrado) y suavizado ligero (~6 m)
    xy_c = np.vstack([xy, xy[:1]])
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(xy_c, axis=0), axis=1))]
    su = np.arange(0, s[-1], STEP)
    X = np.interp(su, s, xy_c[:, 0]); Y = np.interp(su, s, xy_c[:, 1])
    src = np.minimum(np.searchsorted(s, su), len(hw) - 1)
    sig = max(1.0, 6.0 / STEP)
    X = gaussian_filter1d(X, sig, mode="wrap"); Y = gaussian_filter1d(Y, sig, mode="wrap")
    P = np.column_stack([X, Y])
    # cota: la de la calzada del bucle que pisa el punto (la de eje más cercano en proporción a su anchura; en
    # bifurcaciones en Y las dos calzadas pueden solaparse con distinta cota)
    loop_st = [by_ref[r] for r, _, _ in LOOP]
    Z = np.full(len(P), np.nan); best = np.full(len(P), np.inf)
    for st in loop_st:
        dd, jj = st.tree.query(P)
        lat = ((P - st.xy[jj]) * st.left[jj]).sum(1)
        on = (dd < st.hwv[jj] + 6) & (np.abs(lat) <= st.hwv[jj] + 0.3) & st.keep[jj]   # sin el tramo recortado en el cruce
        for k_ in np.flatnonzero(on):
            score = abs(lat[k_]) / st.hwv[jj[k_]]
            if score < best[k_]:
                best[k_] = score
                Z[k_] = _surface_z(st, int(jj[k_]), float(lat[k_]))
    miss = np.isnan(Z)
    if miss.any():
        good = np.flatnonzero(~miss)
        Z[miss] = np.interp(np.flatnonzero(miss), good, Z[good])
    Z = gaussian_filter1d(Z, 1.0, mode="wrap")
    t = np.gradient(P, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True)
    head = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
    k = gaussian_filter1d(np.gradient(head) / STEP, sig, mode="wrap")
    return dict(xy=P, z=Z, t=t, k=k, hw=hw[src], cls=[cls[i] for i in src], s=su, off_road=int(miss.sum()))


# ------------------------------------------------------------------------------ línea IA sobre el asfalto real
# AC (AISpline::calculateNormals, al cargar) lanza un rayo en cada punto de la línea y en sus dos bordes
# (sideLeft/sideRight) y lee la superficie que toca: si un rayo no toca nada, lee un puntero nulo y el juego se
# cierra. Por eso cada punto y cada borde tiene que caer sobre una malla física 1ROAD.
SIDE_STEP = 0.25
SIDE_MARGIN = 0.3
# Lo que hace AC de verdad (desensamblado de acs.exe): por cada punto i, un rayo vertical desde 2 m por encima
# (comprueba si toca) y dos rayos más a ±0.6 m en perpendicular a (p_i − p_i−1), cuyo resultado lee SIN
# comprobar: si cualquiera de los dos cae sobre algo que no es calzada (terreno, arcén) o sobre nada, se cierra.
RAY_OFF = 0.6
RAY_MARGIN = 0.3


def _rays_ok(cover, P, Z, i):
    d = P[i] - P[i - 1]
    nd = np.linalg.norm(d)
    if nd < 1e-6:
        return False
    perp = np.array([-d[1], d[0]]) / nd
    return all(not np.isnan(cover.height(P[i] + e * perp, Z[i]))
               for e in (0.0, RAY_OFF, -RAY_OFF, RAY_OFF + RAY_MARGIN, -(RAY_OFF + RAY_MARGIN)))


def road_triangles(nodes, near, radius=25.0):
    """Triángulos (m, 3, 3) en coordenadas locales (x, y, cota) de las mallas 1ROAD a menos de `radius` m de los
    puntos `near` (centroides)."""
    from scipy.spatial import cKDTree
    kd = cKDTree(near); out = []
    ox, oy = _WIN["w"] / 2, _WIN["h"] / 2
    for nd in nodes:
        P = nd.vertices["pos"].astype(np.float64)
        T = nd.indices.reshape(-1, 3).astype(np.int64)
        loc = np.column_stack([P[:, 0] + ox, oy - P[:, 2], P[:, 1]])
        tri = loc[T]
        d, _ = kd.query(tri[:, :, :2].mean(1), distance_upper_bound=radius)
        m = np.isfinite(d)
        if m.any():
            out.append(tri[m])
    return np.concatenate(out)


class RoadCover:
    """Consulta de la calzada física en planta: cota de la malla 1ROAD bajo un punto (nan si no hay)."""

    def __init__(self, tri):
        from scipy.spatial import cKDTree
        self.tri = tri
        self.c = tri[:, :, :2].mean(1)
        self.kd = cKDTree(self.c)
        self.r = float(np.linalg.norm(tri[:, :, :2] - self.c[:, None, :], axis=2).max()) + 1e-3

    def height(self, p, zref):
        idx = self.kd.query_ball_point(p, self.r)
        if not idx:
            return np.nan
        T = self.tri[idx]
        a, b, c = T[:, 0], T[:, 1], T[:, 2]
        v0 = c[:, :2] - a[:, :2]; v1 = b[:, :2] - a[:, :2]; v2 = p[None, :] - a[:, :2]
        den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        ok = np.abs(den) > 1e-12
        den = np.where(ok, den, 1.0)
        u = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
        w = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
        ins = ok & (u >= -1e-6) & (w >= -1e-6) & (u + w <= 1 + 1e-6)
        if not ins.any():
            return np.nan
        z = (a[:, 2] + u * (c[:, 2] - a[:, 2]) + w * (b[:, 2] - a[:, 2]))[ins]
        return float(z[np.argmin(np.abs(z - zref))])

    def nearest_inside(self, p, zref):
        """Centroide del triángulo de calzada más cercano (con cota parecida a zref)."""
        d, idx = self.kd.query(p, k=32)
        for j in idx:
            if abs(self.tri[j, :, 2].mean() - zref) < 2.0:
                return self.c[j].copy()
        return self.c[idx[0]].copy()


def fit_to_road(lp, cover):
    """Encaja la línea sobre la calzada física: mueve al asfalto más cercano los puntos que caen fuera (esquinas
    interiores de los cruces), toma la cota exacta de la malla y recorta cada borde (sideLeft/sideRight) hasta
    donde todavía hay asfalto debajo. Devuelve (puntos movidos, bordes recortados, fallos)."""
    P = lp["xy"].copy(); Z = lp["z"].copy(); n = len(P)
    moved = 0; touched = set()
    for i in range(n):
        h = cover.height(P[i], Z[i])
        if np.isnan(h):
            P[i] = cover.nearest_inside(P[i], Z[i]); moved += 1; touched.add(i)
            h = cover.height(P[i], Z[i])
        Z[i] = h
    # rayos laterales de AC: a ±RAY_OFF en perpendicular a (p_i − p_i−1); tienen que tocar asfalto
    for _ in range(4):
        fixed = 0
        for i in range(n):
            if _rays_ok(cover, P, Z, i):
                continue
            d = P[i] - P[i - 1]; perp = np.array([-d[1], d[0]]) / np.linalg.norm(d)
            for off in sorted(np.arange(-3.0, 3.01, 0.1), key=abs):
                q = P[i] + off * perp
                h = cover.height(q, Z[i])
                if np.isnan(h):
                    continue
                P0, Z0 = P[i].copy(), Z[i]
                P[i], Z[i] = q, h
                if _rays_ok(cover, P, Z, i):
                    fixed += 1; moved += 1; touched.add(i)
                    break
                P[i], Z[i] = P0, Z0
        if not fixed:
            break
    # los que aún fallan (esquina interior de un giro cerrado hacia una vía estrecha: el desplazamiento lateral
    # cambia la dirección del paso y los rayos siguen fuera): búsqueda en un disco de 3 m, aceptando el punto solo
    # si los rayos de este y del siguiente caen en asfalto
    disc = sorted(((dx, dy) for dx in np.arange(-3.0, 3.01, 0.2) for dy in np.arange(-3.0, 3.01, 0.2)
                   if dx * dx + dy * dy <= 9.0), key=lambda o: o[0] ** 2 + o[1] ** 2)
    for i in range(n):
        if _rays_ok(cover, P, Z, i) and _rays_ok(cover, P, Z, (i + 1) % n):
            continue
        P0, Z0 = P[i].copy(), Z[i]
        for dx, dy in disc:
            q = P0 + (dx, dy)
            h = cover.height(q, Z0)
            if np.isnan(h):
                continue
            P[i], Z[i] = q, h
            if _rays_ok(cover, P, Z, i) and _rays_ok(cover, P, Z, (i + 1) % n):
                moved += 1; touched.add(i)
                break
            P[i], Z[i] = P0, Z0
    # alisado de los quiebros que dejan los desplazamientos (solo cerca de los puntos movidos, para no cerrar
    # las curvas normales), aceptando cada cambio solo si los rayos siguen cayendo en asfalto
    zone = sorted({(i + k) % n for i in touched for k in range(-4, 5)})
    def kink(i):
        a = P[i] - P[i - 1]; b = P[(i + 1) % n] - P[i]
        return abs(np.degrees(np.arctan2(a[0] * b[1] - a[1] * b[0], a @ b)))
    for _ in range(40):
        changed = 0
        for i in zone:
            if kink(i) < 6.0:
                continue
            q = 0.5 * P[i] + 0.25 * (P[i - 1] + P[(i + 1) % n])
            h = cover.height(q, Z[i])
            if np.isnan(h):
                continue
            P0, Z0 = P[i].copy(), Z[i]
            P[i], Z[i] = q, h
            if _rays_ok(cover, P, Z, i) and _rays_ok(cover, P, Z, (i + 1) % n):
                changed += 1
            else:
                P[i], Z[i] = P0, Z0
        if not changed:
            break
    t = np.roll(P, -1, 0) - np.roll(P, 1, 0); t /= np.linalg.norm(t, axis=1, keepdims=True)
    head = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
    sig = max(1.0, 6.0 / STEP)
    k = gaussian_filter1d((np.roll(head, -1) - np.roll(head, 1)) / (2 * STEP), sig, mode="wrap")
    left = np.column_stack([-t[:, 1], t[:, 0]])
    side_l = lp["hw"] * (1 + LANE); side_r = lp["hw"] * (1 - LANE)
    trimmed = 0
    for sides, sgn in ((side_l, 1.0), (side_r, -1.0)):
        for i in range(n):
            d = float(sides[i])
            # el borde tiene que quedar SIDE_MARGIN dentro del asfalto (AC calcula su dirección lateral a su manera)
            while d > 0 and any(np.isnan(cover.height(P[i] + sgn * e * left[i], Z[i])) for e in (d, d + SIDE_MARGIN)):
                d -= SIDE_STEP
            if d < sides[i]:
                trimmed += 1
            sides[i] = max(d, 0.0)
    bad_idx = [i for i in range(n) if np.isnan(Z[i]) or not _rays_ok(cover, P, Z, i)]
    bad = len(bad_idx)
    lp.update(xy=P, z=Z, t=t, k=k, side_l=side_l, side_r=side_r, bad=bad_idx)
    return moved, trimmed, bad


def speeds(lp):
    R = 1 / np.maximum(np.abs(lp["k"]), 1e-4)
    v = np.minimum(np.array([VMAX[c] for c in lp["cls"]]), np.sqrt(A_LAT * R))
    n = len(v)
    for _ in range(2):                                      # frenada hacia atrás y aceleración hacia delante (cerrado)
        for i in range(2 * n, -1, -1):
            j, jn = i % n, (i + 1) % n
            v[j] = min(v[j], np.sqrt(v[jn] ** 2 + 2 * A_DEC * STEP))
        for i in range(2 * n):
            j, jp = i % n, (i - 1) % n
            v[j] = min(v[j], np.sqrt(v[jp] ** 2 + 2 * A_ACC * STEP))
    return v, R


def write_ai(path, lp, L):
    """fast_lane.ai versión 7: cabecera, puntos (pos, longitud acumulada, id) y 18 floats de datos por punto."""
    n = len(lp["xy"])
    if n > MAX_AI_POINTS:
        raise SystemExit(f"línea de IA con {n} puntos: AC no carga más de ~32k (sube STEP)")
    X, Zk = L(lp["xy"][:, 0], lp["xy"][:, 1])
    pos = np.column_stack([X, lp["z"], Zk]).astype(np.float32)
    seg = np.linalg.norm(np.roll(pos, -1, 0) - pos, axis=1)
    length = np.r_[0, np.cumsum(seg)[:-1]]
    v, R = speeds(lp)
    dv = np.roll(v, -1) - v
    gas = np.clip(dv / 0.05, 0, 1); brake = np.clip(-dv / 0.07, 0, 1)
    fwd = np.roll(pos, -1, 0) - pos; fwd /= np.linalg.norm(fwd, axis=1, keepdims=True)
    grade = np.gradient(lp["z"]) / STEP
    if "side_l" not in lp:
        raise SystemExit("línea de IA sin encajar en la calzada (fit_to_road): AC se cerraría al cargarla")
    side_l, side_r = lp["side_l"], lp["side_r"]
    with open(path, "wb") as f:
        f.write(struct.pack("<iiii", 7, n, 0, 0))
        for i in range(n):
            f.write(struct.pack("<ffffi", *pos[i], length[i], i))
        f.write(struct.pack("<i", n))
        for i in range(n):
            f.write(struct.pack("<18f", v[i], gas[i], brake[i], 0.0, R[i], side_l[i], side_r[i], 0.0, 1.0,
                                0.0, 1.0, 0.0, length[i], *fwd[i], 0.0, grade[i]))
    return float(length[-1] + seg[-1])


def grid_index(lp, layout, nodes, n_cars=12, gap=13.0):
    """Índice del coche de cabeza: tramo de ~(n_cars*gap) m más recto en los 600 m tras el ancla."""
    d = LAYOUTS[layout]
    anchor = _loc(d["utm"])
    i0 = int(np.argmin(np.linalg.norm(lp["xy"] - anchor, axis=1))) + int(d["after"] / STEP)
    n = len(lp["xy"])
    span = int(n_cars * gap / STEP) + 10
    best, bk = i0 + span, 1e9
    for front in range(i0 + span, i0 + span + int(600 / STEP), 5):
        win = np.arange(front - span, front + 15) % n
        kk = np.abs(lp["k"][win]).max()
        if kk < bk:
            best, bk = front, kk
    return best % n


def spawn_dummies(lp, front, L, kn5, n_cars=12, gap=13.0):
    n = len(lp["xy"])
    out = []
    def pose(i):
        i %= n
        X, Z = L(*lp["xy"][i])
        return np.array([X, lp["z"][i] + 0.3, Z]), np.array([lp["t"][i, 0], 0.0, -lp["t"][i, 1]])
    for q in range(n_cars):
        p, f = pose(front - int((q * gap) / STEP))
        out.append(kn5.dummy(f"AC_PIT_{q}", p, f)); out.append(kn5.dummy(f"AC_START_{q}", p, f))
    p, f = pose(front + 2)
    out.append(kn5.dummy("AC_HOTLAP_START_0", p, f))
    i = (front + 6) % n
    for side, nm in ((1, "L"), (-1, "R")):
        left = np.array([-lp["t"][i, 1], lp["t"][i, 0]])
        off = lp["hw"][i] * (LANE + 1.0) + 0.5 if side > 0 else lp["hw"][i] * (1 - LANE) + 0.5
        q = lp["xy"][i] + side * off * left
        X, Z = L(*q)
        out.append(kn5.dummy(f"AC_TIME_0_{nm}", np.array([X, lp["z"][i], Z]), np.array([lp["t"][i, 0], 0, -lp["t"][i, 1]])))
    return out


# ------------------------------------------------------------------------------ alumbrado
def streetlights(strokes, residential, every=32.0):
    """Farolas a lo largo de las travesías (tramos dentro de landuse=residential): (pie xy, z, dirección al eje)."""
    from matplotlib.path import Path as MPath
    out = []
    for poly in residential:
        path = MPath(poly)
        for st in strokes:
            inside = path.contains_points(st.xy) & st.keep
            if inside.sum() < 10:
                continue
            side = 1
            last = -1e9
            for i in np.flatnonzero(inside):
                if st.s[i] - last < every:
                    continue
                last = st.s[i]
                side = -side
                foot = st.xy[i] + side * (st.hwv[i] + 1.3) * st.left[i]
                out.append((foot, float(st.edge_z(i, side)), -side * st.left[i], st.t[i]))
    return out


def lamp_meshes(lamps, L):
    """Báculo de 7 m con brazo de 1,4 m y luminaria. Devuelve (metal [(pos, uv, tris)], cabezas [(pos, uv, tris)])."""
    metal, heads = [], []
    def box(c0, c1, w, h):
        """Prisma de sección w x h entre c0 y c1 (X, Y, Z del KN5)."""
        d = c1 - c0; d /= np.linalg.norm(d)
        up = np.array([0, 1.0, 0]) if abs(d[1]) < 0.9 else np.array([1.0, 0, 0])
        a = np.cross(d, up); a /= np.linalg.norm(a); b = np.cross(a, d)
        pts = []
        for c in (c0, c1):
            for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                pts.append(c + a * sa * w / 2 + b * sb * h / 2)
        P = np.array(pts)
        tris = []
        for q in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (3, 2, 1, 0), (4, 5, 6, 7)):
            tris += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]]
        tris = np.array(tris)
        cen = P.mean(0)
        A, B, C = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
        nn = np.cross(B - A, C - A); mid = (A + B + C) / 3 - cen
        flip = (nn * mid).sum(1) < 0
        tris[flip] = tris[flip][:, [0, 2, 1]]
        # caras con vértices propios (normales planas)
        Pv = P[tris].reshape(-1, 3)
        return Pv, np.zeros((len(Pv), 2)) + 0.5, np.arange(len(Pv)).reshape(-1, 3)
    for foot, z, to_road, t in lamps:
        X, Z = L(*foot)
        base = np.array([X, z - 0.5, Z]); top = np.array([X, z + 7.0, Z])
        r = np.array([to_road[0], 0, -to_road[1]])
        arm_end = top + r * 1.4 + np.array([0, 0.15, 0])
        metal.append(box(base, top, 0.14, 0.14))
        metal.append(box(top - np.array([0, 0.1, 0]), arm_end, 0.08, 0.08))
        heads.append(box(arm_end - r * 0.05 + np.array([0, -0.1, 0]), arm_end + r * 0.55 + np.array([0, -0.12, 0]), 0.32, 0.16))
    return metal, heads


EXT_LIGHTS = """
[INCLUDE]
INCLUDE = common/conditions.ini

[LIGHT_SERIES_0]
ACTIVE = 1
DESCRIPTION = farolas de las travesías (una luz por luminaria)
MATERIALS = svz_lamp_glass
OFFSET = 0, -0.15, 0
DIRECTION = 0, -1, 0
SPOT = 150
SPOT_SHARPNESS = 0.3
RANGE = 32
RANGE_GRADIENT_OFFSET = 0.3
FADE_AT = 900
FADE_SMOOTH = 100
CLUSTER_THRESHOLD = 4
DIFFUSE_CONCENTRATION = 0.85
COLOR = 255, 170, 85, 0.06
COLOR_OFF = 0
CONDITION = NIGHT_SMOOTH

[MATERIAL_ADJUSTMENT_0]
ACTIVE = 1
DESCRIPTION = brillo de las luminarias
MATERIALS = svz_lamp_glass
KEY_0 = ksEmissive
VALUE_0 = 255, 180, 100, 0.6
VALUE_0_OFF = 0, 0, 0
CONDITION = NIGHT_SMOOTH

[MATERIAL_ADJUSTMENT_1]
ACTIVE = 1
DESCRIPTION = captafaros: brillo tenue de noche (reflectantes)
MATERIALS = svz_studs
KEY_0 = ksEmissive
VALUE_0 = 255, 250, 235, 0.08
VALUE_0_OFF = 0, 0, 0
CONDITION = NIGHT_SMOOTH
"""


# ------------------------------------------------------------------------------ tráfico (CSP Traffic Planner)
ROLE = {"primary": 4, "secondary": 3, "tertiary": 2}       # Highway 90 / Main 80 / Secondary 60 (reglas por defecto)


def traffic_json(strokes, nodes, L):
    """Datos del Traffic Planner de CSP (formato del editor: data/traffic.json del layout).
    Dos carriles por vía (uno por sentido, a la derecha), intersecciones poligonales en cada cruce y en cada final
    de mapa (para dar la vuelta). CSP re-muestrea los carriles cada 3 m y los apoya en el asfalto por raycast."""
    def p3(xy, z):
        X, Z = L(xy[0], xy[1])
        return [round(float(X), 2), round(float(z) + 0.3, 2), round(float(Z), 2)]

    lanes, inters = [], []
    lid = 0
    for st in strokes:
        n = len(st.xy)
        idx = np.unique(np.r_[np.arange(0, n, 5), n - 1])
        for d, name in ((1, "ida"), (-1, "vuelta")):
            ii = idx if d == 1 else idx[::-1]
            t = st.t[ii] * d
            right = np.column_stack([t[:, 1], -t[:, 0]])
            pts = st.xy[ii] + right * (st.hwv[ii] * LANE)[:, None]
            lid += 1
            lanes.append({"name": f"{st.ref} {name}", "id": lid, "loop": False, "role": ROLE[st.cls],
                          "priorityOffset": 0, "points": [p3(p, z) for p, z in zip(pts, st.z[ii])],
                          "params": {"allowUTurns": True, "allowLaneChanges": False}})
    # intersecciones: nudos que son extremo de algún trazo, y finales de mapa
    centres = []
    for st in strokes:
        for kk, nd in enumerate(st.ends):
            end_i = 0 if kk == 0 else len(st.xy) - 1
            if isinstance(nd, int):
                c = np.array(nodes[nd], float); key = ("n", nd)
            else:
                c = st.xy[end_i]; key = ("m", st.id, kk)
            if any(k_ == key for k_, _, _, _ in centres):
                continue
            # radio: que cubra el final de los carriles que llegan y el ancho de la vía que pasa
            centres.append((key, c, float(st.z[end_i]), float(st.hwv[end_i])))
    iid = 0
    for key, c, z, hw in centres:
        R = 16.0 if key[0] == "n" else max(10.0, hw + TURN_PAD)
        ang = np.linspace(0, 2 * np.pi, 13)[:-1]
        ring = c + R * np.column_stack([np.cos(ang), np.sin(ang)])
        iid += 1
        inters.append({"name": f"I{iid}", "id": iid, "points": [p3(q, z) for q in ring]})
    rules = {"laneRoles": [{"name": "Parking", "priority": -8, "speedLimit": 40},
                           {"name": "Secondary", "priority": -4, "speedLimit": 60},
                           {"name": "Main", "priority": 0, "speedLimit": 80},
                           {"name": "Highway", "priority": 4, "speedLimit": 90}]}
    return {"lanes": lanes, "intersections": inters, "areas": [], "rules": rules}


def spawn_on_road(strokes, layout, L, kn5, n_cars=12, gap=13.0):
    """Parrilla en la travesía del pueblo: coche de cabeza en el punto de la vía más cercano al centro del
    pueblo, el resto detrás siguiendo la carretera, en el carril derecho del sentido hacia 'toward'.
    Devuelve (dummies, (x, y) del coche de cabeza, dirección (x, y))."""
    d = LAYOUTS[layout]
    # la vía de ese nombre más cercana al punto de salida; si no hay ninguna con ese nombre (en las rutas los trazos se
    # funden y toman el nombre de una de sus carreteras), la más cercana
    cand = [s_ for s_ in strokes if s_.ref == d["road"]] or strokes
    st = min(cand, key=lambda s_: s_.tree.query(_loc(d["utm"]))[0])
    i0 = int(st.tree.query(_loc(d["utm"]))[1])
    it = int(st.tree.query(_loc(d["toward"]))[1])
    dr = 1 if it > i0 else -1
    n = len(st.xy)
    rows = int(gap / 2.0)                                   # muestras de la vía cada 2 m
    # que quepa la parrilla detrás sin salirse del trazo
    i0 = int(np.clip(i0, rows * n_cars + 2 if dr == 1 else 2, n - 3 if dr == 1 else n - rows * n_cars - 3))
    out = []

    def pose(i, lift=0.3):
        i = int(np.clip(i, 0, n - 1))
        o = -dr * st.hwv[i] * LANE                          # carril derecho del sentido de marcha
        q = st.xy[i] + o * st.left[i]
        X, Z = L(*q)
        t = st.t[i] * dr
        return np.array([X, _surface_z(st, i, o) + lift, Z]), np.array([t[0], 0.0, -t[1]])

    for q in range(n_cars):
        p, f = pose(i0 - dr * q * rows)
        out.append(kn5.dummy(f"AC_PIT_{q}", p, f)); out.append(kn5.dummy(f"AC_START_{q}", p, f))
    p, f = pose(i0 + dr * 2)
    out.append(kn5.dummy("AC_HOTLAP_START_0", p, f))
    def gate(name, g, i, dr_):
        i = int(np.clip(i, 0, len(g.xy) - 1))
        for side, nm in ((1, "L"), (-1, "R")):
            q = g.xy[i] + side * (g.hwv[i] + 0.5) * g.left[i]
            X, Z = L(*q)
            out.append(kn5.dummy(f"{name}_{nm}", np.array([X, float(g.z[i]) + 1.0, Z]),
                                 np.array([g.t[i, 0] * dr_, 0, -g.t[i, 1] * dr_])))
    if d.get("finish") is None:
        gate("AC_TIME_0", st, i0 + dr * 4, dr)
    else:
        # tramo cronometrado de A a B: salida un poco por delante del primer coche, llegada en 'finish' (puede ser
        # otra vía); las puertas AC_TIME_0.. serían parciales intermedios (no se ponen)
        gate("AC_AB_START", st, i0 + dr * 4, dr)
        fst, i_f, dr_f = _finish_on(strokes, d)
        gate("AC_AB_FINISH", fst, i_f, dr_f)
    return out, st.xy[i0], st.t[i0] * dr


def _finish_on(strokes, d):
    """(trazo, índice, sentido) de la llegada de una salida A→B: la vía más cercana a 'finish'; sentido de marcha
    hacia 'finish_toward' si se da, si no el que se aleja de la salida."""
    q = _loc(d["finish"])
    fst = min(strokes, key=lambda s_: s_.tree.query(q)[0])
    i_f = int(fst.tree.query(q)[1])
    ref = _loc(d["finish_toward"]) if d.get("finish_toward") is not None else None
    t = fst.t[i_f]
    if ref is not None:
        dr = 1 if np.dot(ref - fst.xy[i_f], t) >= 0 else -1
    else:
        dr = 1 if np.dot(fst.xy[i_f] - _loc(d["utm"]), t) >= 0 else -1
    return fst, i_f, dr


def stage_length(lp, layout):
    """Longitud (m) del tramo cronometrado de una salida A→B (LAYOUTS[...]['finish']) medida sobre la línea de IA
    (en el carril de ida), o None si la salida no es A→B."""
    d = LAYOUTS[layout]
    if d.get("finish") is None:
        return None
    P, T_ = lp["xy"], lp["t"]
    a_, b_ = _loc(d["utm"]), _loc(d["finish"])
    out = T_ @ ((b_ - a_) / np.linalg.norm(b_ - a_))           # puntos que avanzan hacia la llegada
    def near(q, mask):
        dd = np.linalg.norm(P - q, axis=1) + np.where(mask, 0.0, 1e9)
        return int(np.argmin(dd))
    ia = near(a_, out > -0.2); ib = near(b_, np.ones(len(P), bool))
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    total = s[-1] + np.linalg.norm(P[0] - P[-1])
    return float((s[ib] - s[ia]) % total)


def stage_length_roads(strokes, layout):
    """Longitud (m) del tramo A→B de una salida medida por la red (camino más corto entre la salida y 'finish'
    por los ejes de las vías, pasando por los puntos 'via' si los hay), para mapas sin línea de IA. None si la
    salida no es A→B."""
    import heapq
    d = LAYOUTS[layout]
    if d.get("finish") is None:
        return None
    base, offs = {}, 0
    for st in strokes:
        base[st.id] = offs; offs += len(st.xy)
    adj = [[] for _ in range(offs)]
    for st in strokes:
        b = base[st.id]; seg = np.diff(st.s)
        for i, w in enumerate(seg):
            adj[b + i].append((b + i + 1, w)); adj[b + i + 1].append((b + i, w))
        for i_end in (0, len(st.xy) - 1):                 # extremos: unión con la vía que pasa a menos de 30 m
            for o in strokes:
                if o is st:
                    continue
                dd, j = o.tree.query(st.xy[i_end])
                if dd < 30:
                    adj[b + i_end].append((base[o.id] + int(j), float(dd)))
                    adj[base[o.id] + int(j)].append((b + i_end, float(dd)))

    def node(q):
        best = min(strokes, key=lambda s_: s_.tree.query(q)[0])
        return base[best.id] + int(best.tree.query(q)[1])
    def leg(a, z):
        dist = {a: 0.0}; h = [(0.0, a)]
        while h:
            dd, v = heapq.heappop(h)
            if v == z:
                return float(dd)
            if dd > dist[v]:
                continue
            for u, w in adj[v]:
                if dd + w < dist.get(u, 1e18):
                    dist[u] = dd + w; heapq.heappush(h, (dd + w, u))
        return None
    # 'via' (UTM) en la salida: puntos de paso del tramo (recorridos que no van por el camino más corto, bucles)
    pts = [node(_loc(q)) for q in [d["utm"], *d.get("via", []), d["finish"]]]
    legs = [leg(a, z) for a, z in zip(pts, pts[1:])]
    return None if None in legs else float(sum(legs))
