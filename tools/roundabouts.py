"""Rotondas de OSM (junction=roundabout) por las que pasa una vía del mapa, para que se vean venir.

Las pequeñas (radio < ROUNDABOUT_MIN_R) ya quedan como un cruce o un paso recto (network.py funde sus nudos). En
las grandes la vía sigue el anillo y aquí se añade: bordillo rojo y blanco alrededor de la isleta (y matorral dentro,
trees.py), aviso de rotonda (P-4) antes de llegar, ceda el paso (R-1) y rotonda (R-402) a la entrada, y la marca de
ceda el paso pintada en el carril. En los dos sentidos de la vía.

Config (opcional): ROUNDABOUT_MARKS = True, ROUNDABOUT_MIN_R = 18.0 (m, radio del eje del anillo).
"""
from __future__ import annotations

import json

import numpy as np

import mapcfg as M

ON = getattr(M.C, "ROUNDABOUT_MARKS", True)
MIN_R = float(getattr(M.C, "ROUNDABOUT_MIN_R", 18.0))
_RINGS = None


def rings():
    """Rotondas de OSM en coordenadas locales: [dict(c=(x, y), r=radio mediano del eje, ta/tr=forma del anillo en polar
    alrededor de c (ángulos ordenados y radio))]. Las vías de una rotonda se agrupan porque comparten nudos (antes, por
    cercanía de 80 m: juntaba dos rotondas vecinas en una falsa de radio 10-70 m)."""
    global _RINGS
    if _RINGS is not None:
        return _RINGS
    _RINGS = []
    if not ON or not M.OSM.exists():
        return _RINGS
    T = M.to_utm()
    d = json.loads(M.OSM.read_text(encoding="utf-8"))
    ways = []
    for e in d["elements"]:
        t = e.get("tags", {})
        if e["type"] != "way" or t.get("junction") not in ("roundabout", "circular") or "geometry" not in e:
            continue
        g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [M.WIN["x0"], M.WIN["y0"]]
        nodes = set(e.get("nodes", [])) or {tuple(np.round(g[0], 1)), tuple(np.round(g[-1], 1))}
        ways.append((g, nodes))
    # unión de ways que comparten algún nudo (o extremo)
    par = list(range(len(ways)))
    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i
    for i in range(len(ways)):
        for j in range(i + 1, len(ways)):
            if ways[i][1] & ways[j][1]:
                par[find(i)] = find(j)
    groups = {}
    for i, (g, _) in enumerate(ways):
        groups.setdefault(find(i), []).append(g)
    for gr in groups.values():
        # puntos cada 1 m a lo largo de los ways: el centro no se va hacia donde OSM pone más vértices
        S = []
        for g in gr:
            seg = np.linalg.norm(np.diff(g, axis=0), axis=1); sl = np.r_[0, np.cumsum(seg)]
            if sl[-1] <= 0:
                continue
            ss = np.arange(0, sl[-1], 1.0)
            S.append(np.column_stack([np.interp(ss, sl, g[:, 0]), np.interp(ss, sl, g[:, 1])]))
        if not S:
            continue
        G = np.vstack(S)
        c = G.mean(0)
        dd = np.hypot(*(G - c).T)
        r = float(np.median(dd))
        # anillo de verdad (no un trozo suelto ni dos rotondas juntas): puntos alrededor del centro y radio parecido
        ang = np.arctan2(*(G - c)[:, ::-1].T)
        sa = np.sort(ang)
        gap = np.max(np.diff(np.r_[sa, sa[0] + 2 * np.pi]))
        if r >= MIN_R and gap < np.radians(150) and dd.max() - dd.min() < 0.6 * r:
            o = np.argsort(ang)
            _RINGS.append(dict(c=c, r=r, ta=ang[o], tr=dd[o]))
    return _RINGS


def r_osm(rb, ang):
    """Radio del eje del anillo de OSM en los ángulos ang (alrededor de rb["c"])."""
    return np.interp(ang, rb["ta"], rb["tr"], period=2 * np.pi)


def _polar(rb, P):
    P = np.asarray(P, float)
    return np.arctan2(P[:, 1] - rb["c"][1], P[:, 0] - rb["c"][0]), np.hypot(*(P - rb["c"]).T)


def on_ring(rb, xy, band=6.0):
    """Puntos de una vía sobre el anillo: a menos de band m del eje de OSM en su ángulo (la red puede apartarse unos
    metros de OSM en las entradas). Antes, a ±4 m de un círculo: en un anillo ovalado se partía el paso."""
    ang, d = _polar(rb, xy)
    return np.abs(d - r_osm(rb, ang)) < band


def passes(xy, keep=None, only=None):
    """Tramos de una vía (puntos xy en orden) que van por el anillo de alguna rotonda (o solo de 'only'):
    [(rotonda, a, b)] con a, b índices de entrada y salida en el sentido de la vía."""
    out = []
    xy = np.asarray(xy, float)
    for rb in ([only] if only is not None else rings()):
        on = on_ring(rb, xy)
        if keep is not None:
            on &= keep
        idx = np.flatnonzero(on)
        if len(idx) < 10:                          # menos de ~20 m sobre el anillo: no pasa por ella
            continue
        for run in np.split(idx, np.flatnonzero(np.diff(idx) > 3) + 1):
            if len(run) >= 10:
                out.append((rb, int(run[0]), int(run[-1])))
    return out


def island(rb, samples, fallback, n=None, caps=()):
    """Contorno de la isleta en polar: (ang (n,), radio (n,)). samples = [(puntos (m, 2), retranqueo m)] del borde
    interior de la calzada del anillo; en cada sector, el más interior; donde no pasa ninguna vía, el anillo de OSM
    menos fallback m. caps = lo mismo, pero solo recortan (asfalto de otras vías que entra en la isleta: el final de
    una vía que acaba en el anillo de una rotonda de la que la red solo usa un lado). Suavizado sin salirse hacia la
    calzada."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    n = n or max(72, int(2 * np.pi * rb["r"] / 1.0))
    ang = np.linspace(-np.pi, np.pi, n, endpoint=False)
    r = np.full(n, np.inf)
    for P, inset in samples:
        if len(P) == 0:
            continue
        a_, d_ = _polar(rb, P)
        k = np.floor((a_ + np.pi) / (2 * np.pi) * n).astype(int) % n
        np.minimum.at(r, k, d_ - inset)
    miss = ~np.isfinite(r)
    if miss.all():
        r = r_osm(rb, ang) - fallback
    elif miss.any():
        # huecos cortos entre muestras: interpolados; tramos sin vía (más de 20 m): forma de OSM
        idx = np.flatnonzero(~miss)
        ri = np.interp(np.arange(n), idx, r[idx], period=n)
        runs = np.split(np.flatnonzero(miss), np.flatnonzero(np.diff(np.flatnonzero(miss)) > 1) + 1)
        for run in runs:
            if len(run) * 2 * np.pi * rb["r"] / n > 20:
                ri[run] = r_osm(rb, ang[run]) - fallback
        r = ri
    for P, inset in caps:
        if len(P) == 0:
            continue
        a_, d_ = _polar(rb, P)
        k = np.floor((a_ + np.pi) / (2 * np.pi) * n).astype(int) % n
        np.minimum.at(r, k, d_ - inset)
    r = minimum_filter1d(r, 3, mode="wrap")
    r = uniform_filter1d(r, 5, mode="wrap")
    return ang, r


def _ring_edges(rb, st_list):
    """Borde interior (hacia la isleta) de las filas de las vías que van por el anillo: [(puntos, semiancho)]."""
    out = []
    for st in st_list:
        rows = np.flatnonzero(on_ring(rb, st.xy) & st.keep)
        if len(rows) < 3:
            continue
        rad = st.xy[rows] - rb["c"]; rad /= np.linalg.norm(rad, axis=1, keepdims=True) + 1e-9
        rows = rows[np.abs((st.t[rows] * rad).sum(1)) < 0.5]          # tangentes al anillo, no las entradas
        if len(rows) < 3:
            continue
        EL, ER = st.edge_xy(1)[rows], st.edge_xy(-1)[rows]
        dl, dr_ = np.hypot(*(EL - rb["c"]).T), np.hypot(*(ER - rb["c"]).T)
        out.append((np.where((dl < dr_)[:, None], EL, ER), float(np.median(st.hwv[rows]))))
    return out


def island_points(rng, strokes_pts):
    """Matorral dentro de las isletas de las rotondas por las que pasa alguna vía: puntos (n, 2) locales, a más de
    2,5 m del borde interior de la calzada (con la forma real del anillo, no un círculo)."""
    pts = []
    for rb in rings():
        P = [np.asarray(p, float) for p in strokes_pts if passes(p, only=rb)]
        if not P:
            continue
        near = [p[on_ring(rb, p)] for p in P]
        ang, ri = island(rb, [(q, 3.0 + 2.5) for q in near], 5.5)
        if np.median(ri) < 3:
            continue
        n = int(np.pi * np.median(ri) ** 2 / 18.0)
        aa = rng.random(n) * 2 * np.pi - np.pi; uu = np.sqrt(rng.random(n))
        rr = uu * np.interp(aa, ang, ri, period=2 * np.pi)
        pts.append(rb["c"] + np.column_stack([rr * np.cos(aa), rr * np.sin(aa)]))
    return np.vstack(pts) if pts else np.zeros((0, 2))


def kerb_mesh(st_list, tz, L, height=0.18, width=0.45):
    """Bordillo de la isleta (prisma bajo, sin colisión) de cada rotonda con paso: [(pos, uv, tris)], una malla por
    rotonda (todas en una pasaban del radio de malla de 800 m con dos rotondas a 1,9 km).
    Sigue el borde interior real de la calzada del anillo, 0,3 m dentro (island); donde la ruta no va por el anillo, el
    anillo de OSM menos el semiancho. Antes era un círculo (centro y radio medianos de OSM): en un anillo ovalado, o
    donde la red se aparta de OSM, cruzaba el carril por un lado y dejaba hierba por el otro."""
    P_all, U_all, T_all = [], [], []
    for rb in rings():
        zr = None
        for st in st_list:
            if passes(st.xy, st.keep, only=rb):
                zr = st
                break
        if zr is None:
            continue
        edges = _ring_edges(rb, st_list)
        hw = float(np.median([h for _, h in edges])) if edges else float(np.median(zr.hwv))
        caps = []
        for st in st_list:                                   # asfalto de cualquier vía dentro del anillo de OSM
            Q = np.vstack([st.xy[st.keep]] + [st.edge_xy(sd)[st.keep] for sd in (1, -1)])
            a_, d_ = _polar(rb, Q)
            caps.append((Q[d_ < r_osm(rb, a_)], 0.3))
        ang, ro = island(rb, [(E, 0.3) for E, _ in edges], hw + 0.3, caps=caps)
        if np.min(ro) < 2.0:
            continue
        ang = np.r_[ang, ang[0] + 2 * np.pi]; ro = np.r_[ro, ro[0]]
        n = len(ang) - 1
        rings_xy = [rb["c"] + rr[:, None] * np.column_stack([np.cos(ang), np.sin(ang)]) for rr in (ro, ro - width)]
        z0 = tz(rings_xy[0][:, 0], rings_xy[0][:, 1])
        # nunca enterrado bajo la calzada: al menos la cota del borde de la vía más cercana del anillo
        zs = [(st, st.tree.query(rings_xy[0])) for st in st_list if passes(st.xy, st.keep, only=rb)]
        best = np.argmin(np.vstack([d_ for _, (d_, _) in zs]), axis=0)
        zedge = np.array([zs[b][0].z[zs[b][1][1][k]] - 0.02 * zs[b][0].hwv[zs[b][1][1][k]] for k, b in enumerate(best)])
        base = np.maximum(np.nan_to_num(z0, nan=-1e9), zedge - 0.05)
        cols = [(rings_xy[0], base), (rings_xy[0], base + height), (rings_xy[1], base + height), (rings_xy[1], base)]
        V = np.zeros((n + 1, 4, 3)); U = np.zeros((n + 1, 4, 2))
        s_ = np.r_[0, np.cumsum(np.hypot(*np.diff(rings_xy[0], axis=0).T))]
        for k, (q, z) in enumerate(cols):
            X, Z = L(q[:, 0], q[:, 1])
            V[:, k, 0], V[:, k, 1], V[:, k, 2] = X, z, Z
            U[:, k, 0] = s_ / 1.0                      # franjas rojas y blancas de 1 m
            U[:, k, 1] = (0.0, 0.3, 0.7, 1.0)[k]
        from meshutil import strip_tris
        P_all.append(V.reshape(-1, 3)); U_all.append(U.reshape(-1, 2))
        t = strip_tris(n + 1, 4)
        T_all.append(np.vstack([t, t[:, ::-1]]))                     # las dos caras
    return list(zip(P_all, U_all, T_all))


def kerb_texture():
    """64 x 16: mitad roja, mitad blanca (u se repite cada 2 m de bordillo)."""
    img = np.zeros((16, 64, 3), np.uint8)
    img[:, :32] = (190, 30, 35); img[:, 32:] = (235, 235, 230)
    return img


def signs(strokes, advance):
    """Señales de las rotondas: dict(kind, key, st, i, dir) como signs.place (P-4 antes, R-1 y R-402 a la entrada)."""
    out = []
    for st in strokes:
        for rb, a, b in passes(st.xy, st.keep):
            for dr, ent in ((1, a), (-1, b)):
                adv = int(advance / 2)
                for key, kind, back in (("roundabout", "tri", adv), ("yield", "tri", 4), ("round_ahead", "round", 9)):
                    i = ent - dr * back
                    if 0 <= i < len(st.xy) and st.keep[i]:
                        out.append(dict(kind=kind, key=key, st=st, i=int(i), dir=dr))
    return out


def near_ring(st, i, margin=40):
    """¿Está la muestra i de la vía a menos de margin muestras de un paso por rotonda?"""
    return any(a - margin <= i <= b + margin for _, a, b in passes(st.xy, st.keep))


def marks(st, grids, cells, rect_world):
    """Marca de ceda el paso pintada en el carril de entrada a la rotonda, en los dos sentidos."""
    out = []
    if st.ring:                                    # el anillo tiene preferencia: nunca un ceda en él
        return out
    for rb, a, b in passes(st.xy, st.keep):
        if a == 0 or b == len(st.xy) - 1:          # la vía acaba en el anillo: su ceda lo pone junction_marks
            continue
        for dr, ent in ((1, a), (-1, b)):
            s_ent = st.s[ent]
            S0 = s_ent - 7.8 if dr == 1 else s_ent + 0.3
            O0, Lo = (-st.hw, st.hw) if dr == 1 else (0.0, st.hw)
            for g in grids:
                if g[0][0] <= S0 and S0 + 7.5 <= g[0][-1]:
                    r = rect_world(g, S0, 7.5, O0, Lo, cells["yield"], dr)
                    if r is not None:
                        out.append(r)
                    break
    return out
