"""Marcas viales: línea central según visibilidad real, marcas de cruce, flechas de retorno y captafaros.

Qué vías tienen líneas lo dice la ortofoto PNOA a resolución completa (revisada a ojo cada ~1 km, recortes en
maps/<id>/data/pnoa_hires). Dónde la central es continua lo calcula la visibilidad: línea de vista entre dos coches
(1,1 m) bloqueada por el terreno real (desmontes) y por los árboles fuera de la calzada.
Todas las marcas son mallas sobre los vértices exactos de la calzada (build_track.road_grid), elevadas 5 mm.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter
from scipy.spatial import cKDTree

import surface

import mapcfg as _M

# por vía, según la ortofoto (maps/<id>/config.py): (líneas de borde, línea central); bordes por tramos (s en m);
# línea central por tramos (pares de puntos UTM)
MARKINGS = _M.C.MARKINGS
EDGE_RANGES = getattr(_M.C, "EDGE_RANGES", {})
CENTER_RANGES = getattr(_M.C, "CENTER_RANGES", {})
# visibilidad de adelantamiento exigida (m), calibrada contra la ortofoto: con estos valores la nacional sale con
# ~50 % de continua y comarcales y locales casi todo discontinua, como están pintadas
REQ = {"primary": 250.0, "secondary": 120.0, "tertiary": 100.0}
WARN = {"primary": 75.0, "secondary": 60.0, "tertiary": 50.0}      # línea de aviso antes de la continua
EYE = 1.1
PERIOD = 25.0                 # m de vía que cubre la textura de la línea central (12,5 y 5 caben)
LIFT = 0.005
STEP = 2.0
DASH, WARN_T, CONT = 0, 1, 2
FONT = _M.FONT


def edges(st):
    """¿Tiene la vía líneas de borde en algún tramo?"""
    return MARKINGS.get(st.ref, (True, True))[0] or st.ref in EDGE_RANGES


def edges_at(st, s):
    """Líneas de borde en la posición s (m a lo largo del trazo)."""
    s = np.asarray(s, float)
    if st.ref in EDGE_RANGES:
        out = np.zeros(s.shape, bool)
        for a, b in EDGE_RANGES[st.ref]:
            out |= (s >= a) & (s < b)
        return out
    return np.full(s.shape, MARKINGS.get(st.ref, (True, True))[0])


def center(st):
    return MARKINGS.get(st.ref, (True, True))[1] or st.ref in CENTER_RANGES


def center_at(st, s):
    """Línea central en la posición s (m a lo largo del trazo)."""
    s = np.asarray(s, float)
    if st.ref not in CENTER_RANGES:
        return np.full(s.shape, center(st))
    win = _M.WIN
    out = np.zeros(s.shape, bool)
    for a, b in CENTER_RANGES[st.ref]:
        sa, sb = (st.s[int(np.argmin(np.linalg.norm(st.xy - (np.array(q) - (win["x0"], win["y0"])), axis=1)))] for q in (a, b))
        out |= (s >= min(sa, sb)) & (s <= max(sa, sb))
    return out


# ------------------------------------------------------------------------------ visibilidad
def load_trees(root=None):
    z = np.load(_M.BUILD / "trees" / "instances.npz", allow_pickle=True)
    big = z["h"] > 2.5
    xy = np.column_stack([z["x"][big], z["y"][big]])
    return cKDTree(xy), (z["z"][big] + z["h"][big] * 0.9)


def no_passing(st, tz, trees):
    """{+1: bool[n], -1: bool[n]}: prohibido adelantar (visibilidad < REQ) para cada sentido de marcha."""
    kd, tops = trees if trees is not None else (None, None)
    n = len(st.xy); idx = np.arange(0, n, 4)
    req = REQ[st.cls]; ds = np.arange(25.0, req + 1, 25.0)
    ts = np.linspace(0.05, 0.95, 19)
    out = {}
    for dr in (1, -1):
        o_e, o_t = -dr * st.hw / 2, dr * st.hw / 2
        pe = st.xy[idx] + o_e * st.left[idx]; ze = st.lat_z(idx, o_e) + EYE
        vis = np.full(len(idx), req); done = np.zeros(len(idx), bool)
        for d in ds:
            j = idx + dr * int(d / STEP)
            valid = (j >= 0) & (j < n)
            jc = np.clip(j, 0, n - 1)
            pt = st.xy[jc] + o_t * st.left[jc]; zt = st.lat_z(jc, o_t) + EYE
            P = pe[:, None, :] * (1 - ts[None, :, None]) + pt[:, None, :] * ts[None, :, None]
            Z = ze[:, None] * (1 - ts[None, :]) + zt[:, None] * ts[None, :]
            ter = tz(P[..., 0], P[..., 1])
            blk = np.nan_to_num(ter, nan=-1e9) > Z
            if kd is not None:                          # árboles: la calibración con la ortofoto sale mejor sin ellos
                flat = P.reshape(-1, 2)
                dd, ii = kd.query(flat, distance_upper_bound=2.0)
                hit = np.isfinite(dd)
                top = np.full(len(dd), -1e9); top[hit] = tops[ii[hit]]
                droad, _ = st.tree.query(flat)
                blk |= (hit & (top > Z.ravel()) & (droad > st.hw + 2.5)).reshape(blk.shape)
            b = blk.any(1) & valid & ~done
            vis[b] = d - 25.0
            done |= b
        f = np.interp(np.arange(n), idx, (vis < req).astype(float)) > 0.5
        out[dr] = f
    return out


def _runs(mask):
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    return [(r[0], r[-1]) for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)]


def line_types(st, forbid, node_pts):
    """Tipo de línea por fila y sentido (DASH/WARN_T/CONT), con reglas de marcado: huecos cortos cerrados,
    continua junto a los cruces y aviso antes de cada continua."""
    n = len(st.xy)
    near_j = np.zeros(n, bool)
    for p in node_pts:
        d = np.linalg.norm(st.xy - p, axis=1)
        if d.min() < 15:
            near_j |= d < 50
    types = {}
    for dr in (1, -1):
        f = forbid[dr] | near_j
        # cerrar tramos permitidos de menos de 60 m entre dos prohibidos
        for a, b in _runs(~f):
            if a > 0 and b < n - 1 and (b - a + 1) * STEP < 60:
                f[a:b + 1] = True
        t = np.where(f, CONT, DASH)
        w = int(WARN[st.cls] / STEP)
        for a, b in _runs(f):
            start = a if dr == 1 else b                     # donde empieza la continua según la marcha
            if dr == 1:
                lo, hi = max(0, start - w), start
            else:
                lo, hi = start + 1, min(n, start + 1 + w)
            seg = t[lo:hi]
            seg[seg == DASH] = WARN_T
            t[lo:hi] = seg
        types[dr] = t
    return types


# ------------------------------------------------------------------------------ texturas
def _paint_noise(shape, rng, scale=6):
    return np.clip(0.8 + 0.35 * gaussian_filter(rng.standard_normal(shape), scale), 0.35, 1)


def center_atlas(rng):
    """Textura 1024x1024: 9 columnas de 64 px (combinación de tipo de línea para cada sentido), 25 m de vía."""
    H, Wc = 1024, 64
    img = np.zeros((H, 1024, 4), np.float32)
    s = (np.arange(H) + 0.5) / H * PERIOD
    o = (np.arange(Wc) - 2 + 0.5) / (Wc - 4) * 0.30 - 0.15        # 2 px de margen a cada lado
    def on(t):
        return {DASH: (s % 12.5) < 3.5, WARN_T: (s % 5.0) < 3.5, CONT: np.ones_like(s, bool)}[t]
    for ta in (DASH, WARN_T, CONT):
        for tb in (DASH, WARN_T, CONT):
            c = ta * 3 + tb
            m = np.zeros((H, Wc), bool)
            if ta == tb:
                m |= on(ta)[:, None] & (np.abs(o) < 0.06)[None, :]
            else:
                m |= on(ta)[:, None] & ((o > -0.15) & (o < -0.05))[None, :]
                m |= on(tb)[:, None] & ((o > 0.05) & (o < 0.15))[None, :]
            wear = _paint_noise((H, Wc), rng, 3)
            img[:, c * Wc:(c + 1) * Wc, :3] = (0.86 * wear)[..., None]
            img[:, c * Wc:(c + 1) * Wc, 3] = m
    img[..., :3] = np.where(img[..., 3:4] > 0, img[..., :3], 0.8)
    return img


def marks_atlas(rng):
    """Atlas 1024x1024 de marcas sueltas, dibujadas 'de pie' (conductor abajo mirando hacia arriba).
    Celdas: stop (3 x 7,5 m), ceda (3 x 7,5 m), flecha de retorno (1,5 x 5 m)."""
    A = Image.new("RGBA", (1024, 1024), (204, 204, 204, 0))
    d = ImageDraw.Draw(A)
    cells = {}
    W_ = (255, 255, 255, 255)
    # STOP: línea de detención de 0,4 m arriba y letras alargadas
    x0, y0, w, h = 0, 0, 256, 640                    # 3 m x 7,5 m -> 85 px/m
    pm = h / 7.5
    d.rectangle([x0 + 6, y0 + int(0.3 * pm), x0 + w - 6, y0 + int(0.7 * pm)], fill=W_)
    txt = Image.new("L", (300, 90), 0)
    ImageDraw.Draw(txt).text((8, 0), "STOP", font=ImageFont.truetype(FONT, 80), fill=255)
    txt = txt.crop(txt.getbbox()).resize((int(w * 0.8), int(2.6 * pm)))
    A.paste(Image.new("RGBA", txt.size, W_), (x0 + int(w * 0.1), y0 + int(2.0 * pm)), txt)
    cells["stop"] = (x0, y0, w, h)
    # CEDA: línea discontinua transversal y triángulo invertido (vértice hacia el conductor)
    x0 = 264
    for k in range(6):
        xa = x0 + 6 + k * 44
        d.rectangle([xa, y0 + int(0.3 * pm), xa + 28, y0 + int(0.7 * pm)], fill=W_)
    d.polygon([(x0 + 40, y0 + int(1.6 * pm)), (x0 + w - 40, y0 + int(1.6 * pm)), (x0 + w // 2, y0 + int(5.2 * pm))], fill=W_)
    cells["yield"] = (x0, y0, w, h)
    # flecha de retorno: tallo recto que se curva hacia la derecha
    x0, y0, w, h = 528, 0, 128, 426                  # 1,5 m x 5 m
    pts = [(x0 + 40 + 50 * (1 - np.cos(t * np.pi / 2)), y0 + h - 10 - (h - 120) * np.sin(t * np.pi / 2))
           for t in np.linspace(0, 1, 20)]
    d.line(pts, fill=W_, width=14)
    tip = pts[-1]
    d.polygon([(tip[0] + 22, tip[1] - 70), (tip[0] - 26, tip[1] + 6), (tip[0] + 34, tip[1] + 14)], fill=W_)
    cells["arrow"] = (x0, y0, w, h)
    img = np.asarray(A).astype(np.float32) / 255
    wear = _paint_noise(img.shape[:2], rng, 4)
    img[..., :3] = np.where(img[..., 3:4] > 0, 0.86 * wear[..., None], 0.8)
    return img, cells


# ------------------------------------------------------------------------------ mallas
def _col(offs, o):
    return int(np.argmin(np.abs(offs - o)))


def center_meshes(st, grids, types, col_index):
    """Franjas de la línea central (±0,15 m) por tramos de combinación constante; nada en filas de cruce."""
    out = []
    if not center(st):
        return out
    for sf, offs, P, fade in grids:
        i2 = np.clip(np.round(np.interp(sf, st.s, np.arange(len(st.s)))).astype(int), 0, len(st.s) - 1)
        combo = types[1][i2] * 3 + types[-1][i2]
        junction = (~np.isnan(st.zover[i2]).all(1)) if st.zover is not None else np.zeros(len(sf), bool)
        combo = np.where(junction | ~center_at(st, sf), -1, combo)
        ja, jb = _col(offs, -surface.CENTER_STRIP), _col(offs, surface.CENTER_STRIP)
        cols = np.arange(ja, jb + 1)
        brk = np.flatnonzero(np.diff(combo)) + 1
        for a, b in zip(np.r_[0, brk], np.r_[brk, len(sf)]):
            c = combo[a]
            if c < 0 or b - a < 2:
                continue
            o = offs[cols]
            u = (c * 64 + 2 + (o + 0.15) / 0.30 * 60) / 1024
            for a2 in range(a, b, 150):                    # piezas de <= 150 m (AC descarta mallas largas)
                b2 = min(a2 + 151, b + 1, len(sf))         # compartiendo la fila frontera
                Q = P[a2:b2][:, cols].copy(); Q[..., 1] += LIFT
                v = sf[a2:b2] / PERIOD
                UV = np.zeros(Q.shape[:2] + (2,)); UV[..., 0] = u[None, :]; UV[..., 1] = v[:, None]
                if len(Q) >= 2:
                    out.append((Q, UV))
    return out


def rect_world(grid, S0, Ls, O0, Lo, cell, dr, atlas_px=1024):
    """Marca 'de pie' sobre la rejilla de la calzada dentro de [S0, S0+Ls] x [O0, O0+Lo] para un conductor que
    circula en sentido dr. UV: celda (x, y, w, h) del atlas."""
    sf, offs, P, fade = grid
    ri = np.flatnonzero((sf >= S0 - 1e-6) & (sf <= S0 + Ls + 1e-6))
    ci = np.flatnonzero((offs >= O0 - 1e-6) & (offs <= O0 + Lo + 1e-6))
    if len(ri) < 2 or len(ci) < 2:
        return None
    Q = P[ri][:, ci].copy(); Q[..., 1] += LIFT
    a = (sf[ri] - S0) / Ls; b = (offs[ci] - O0) / Lo
    if dr == 1:
        vv, uu = 1 - a, 1 - b
    else:
        vv, uu = a, b
    x, y, w, h = cell
    UV = np.zeros(Q.shape[:2] + (2,))
    UV[..., 0] = ((x + uu * w) / atlas_px)[None, :]
    UV[..., 1] = ((y + vv * h) / atlas_px)[:, None]
    return Q, UV


def junction_marks(st, grids, strokes, find_main, cells):
    """STOP o ceda el paso pintados en la llegada de cada vía secundaria a un cruce."""
    out = []
    kidx = np.flatnonzero(st.keep)
    if not len(kidx) or getattr(st, "ring", False):     # arco de rotonda: tiene preferencia, sin ceda
        return out
    for kk, nd in enumerate(st.ends):
        if not isinstance(nd, int):
            continue
        end_i = 0 if kk == 0 else len(st.xy) - 1
        main = find_main(st, strokes, st.xy[end_i])
        if main is None:
            continue
        dr = 1 if kk == 1 else -1
        s_end = st.s[kidx[-1]] if dr == 1 else st.s[kidx[0]]
        if kk in getattr(st, "exit_s", {}):              # donde sale entera de la principal (entrada oblicua)
            s_end = min(s_end, st.exit_s[kk]) if dr == 1 else max(s_end, st.exit_s[kk])
        key = "stop" if (main.cls == "primary" or st.cls == "tertiary") else "yield"
        S0 = s_end - 7.8 if dr == 1 else s_end + 0.3
        O0, Lo = (-st.hw, st.hw) if dr == 1 else (0.0, st.hw)
        for g in grids:
            if g[0][0] <= S0 and S0 + 7.5 <= g[0][-1]:
                r = rect_world(g, S0, 7.5, O0, Lo, cells[key], dr)
                if r is not None:
                    out.append(r)
                break
    return out


def return_arrows(st, grids, types, cells):
    """Flecha de retorno en el carril contrario ~40 m antes de cada línea continua (nacional y comarcales)."""
    out = []
    if not center(st) or st.cls == "tertiary":
        return out
    for dr in (1, -1):
        t = types[dr]
        for a, b in _runs(t == CONT):
            start = a if dr == 1 else b
            s_arr = st.s[start] - dr * 40.0
            S0 = s_arr - 5.0 if dr == 1 else s_arr
            lane_c = dr * st.hw / 2                     # carril de adelantamiento de ese sentido
            for g in grids:
                if g[0][0] <= S0 and S0 + 5.0 <= g[0][-1]:
                    r = rect_world(g, S0, 5.0, lane_c - 0.75, 1.5, cells["arrow"], dr)
                    if r is not None:
                        out.append(r)
                    break
    return out


def studs(st, grids, L, edge_line):
    """Captafaros en las líneas de borde: cada 12,5 m en curva (R < 300 m), cada 25 m en recta."""
    out = []
    if not edges(st):
        return out
    R = 1 / np.maximum(np.abs(st.k), 1e-4)
    s_list, s = [], 5.0
    while s < st.s[-1] - 5:
        s_list.append(s)
        i = int(np.searchsorted(st.s, s))
        s += 12.5 if R[min(i, len(R) - 1)] < 300 else 25.0
    s_arr = np.array(s_list)
    for sf, offs, P, fade in grids:
        sel = s_arr[(s_arr > sf[0]) & (s_arr < sf[-1])]
        sel = sel[edges_at(st, sel)]
        for s0 in sel:
            k = int(np.searchsorted(sf, s0)) - 1; fk = (s0 - sf[k]) / (sf[k + 1] - sf[k])
            if fade[k] < 0.5:
                continue
            for side in (1, -1):
                o = side * edge_line
                j = int(np.searchsorted(offs, o)) - 1; j = min(max(j, 0), len(offs) - 2)
                fj = (o - offs[j]) / (offs[j + 1] - offs[j])
                q = lambda A: (A[k, j] * (1 - fj) + A[k, j + 1] * fj) * (1 - fk) + (A[k + 1, j] * (1 - fj) + A[k + 1, j + 1] * fj) * fk
                c = q(P)
                tv = P[k + 1, j] - P[k, j]; tv[1] = 0; tv /= np.linalg.norm(tv) + 1e-9
                nv = np.array([-tv[2], 0, tv[0]])
                out.append(_box(c + np.array([0, 0.002, 0]), tv, nv, 0.10, 0.10, 0.02))
    return out


def _box(c, t, n, lt, ln, h):
    pts = []
    for dy in (0.0, h):
        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            pts.append(c + t * a * lt / 2 + n * b * ln / 2 + np.array([0, dy, 0]))
    P = np.array(pts)
    quads = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7)]
    V, T = [], []
    cen = P.mean(0)
    for q in quads:
        base = len(V)
        V += [P[i] for i in q]
        tri = np.array([[base, base + 1, base + 2], [base, base + 2, base + 3]])
        a_, b_, c_ = np.array(V[base]), np.array(V[base + 1]), np.array(V[base + 2])
        nn = np.cross(b_ - a_, c_ - a_)
        if np.dot(nn, (a_ + b_ + c_) / 3 - cen) < 0:
            tri = tri[:, [0, 2, 1]]
        T.append(tri)
    V = np.array(V)
    return V, np.full((len(V), 2), 0.5), np.vstack(T)


def grid_mesh(Q, UV):
    from meshutil import orient_up, strip_tris
    pos = Q.reshape(-1, 3)
    return pos, UV.reshape(-1, 2), orient_up(pos, strip_tris(Q.shape[0], Q.shape[1]))
