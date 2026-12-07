"""Caras de talud junto a las vías (desmontes y terraplenes).

El terreno lleva la ortofoto proyectada desde arriba: en una cara empinada se ve estirada y CSP le pone hierba.
Aquí los triángulos muy empinados del terreno que la carretera ha movido (desmonte o terraplén: el terreno final se
aparta del natural más de `moved` m) y que forman una mancha pegada a la calzada pasan a una malla propia (mismos
vértices, sin huecos) con UV a lo largo de la vía y en altura (u = s, v = z: sin estirar), revestimiento gris de
cemento / roca con la luminosidad media de la ortofoto del bloque (no destaca como una textura plantada), y fuera de
GRASS_MATERIALS. Las laderas naturales empinadas conservan la ortofoto. La geometría no cambia.

Config (opcional): SLOPES = dict(slope=1.1, rock=1.6, reach=40, moved=1.0, earth="Ground109", rock_tex="Rock058") o
SLOPES = None para no hacerlo.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

import mapcfg as M

_T = getattr(M.C, "SLOPES", {})          # old name TALUD: mapcfg.RENAMED
ON = _T is not None
_T = _T or {}
SLOPE = float(_T.get("slope", 1.1))       # tan: desde ~48° la cara es talud (antes 37°: salía en laderas normales)
ROCK = float(_T.get("rock", 1.6))         # tan: desde ~58° es roca
MOVED = float(_T.get("moved", 1.0))       # m que la carretera tiene que haber movido el terreno (desmonte o terraplén)
SEED = 8.0                                # m desde el borde de la calzada donde arranca una mancha de talud
REACH = float(_T.get("reach", 40.0))      # m desde el eje
TEX_EARTH = _T.get("earth", "Ground109")
TEX_ROCK = _T.get("rock_tex", "Rock058")
TILE = 4.0                                # m por repetición de textura
ABOVE_WALL = 25.0                         # m sobre un muro de contención que siguen siendo ladera (no talud de roca)
WALL_GROW = 5                             # filas (10 m) que esa ladera se alarga más allá de cada extremo del muro


class Faces:
    def __init__(self, strokes, natural=None):
        self.natural = natural                    # MDT natural en locales (para ver qué ha movido la carretera)
        keep = [st.keep & (st.free == 0) for st in strokes]
        self.xy = np.vstack([st.xy[k] for st, k in zip(strokes, keep)])
        self.s = np.concatenate([st.s[k] for st, k in zip(strokes, keep)])
        self.t = np.vstack([st.t[k] for st, k in zip(strokes, keep)])
        self.sid = np.concatenate([np.full(int(k.sum()), i) for i, k in enumerate(keep)])
        self.hw = np.concatenate([st.hwv[k] for st, k in zip(strokes, keep)])
        self.left = np.vstack([st.left[k] for st, k in zip(strokes, keep)])
        # muros de contención por lado (slopes.detect_walls), alargados WALL_GROW filas: encima, el talud de tierra
        # 1:1 que sube del muro es ladera y se queda con la textura del terreno (antes pasaba a roca / tierra CC0 y se
        # veía un cambio a piedra unos metros sobre cada muro)
        def wall_up(st, side):
            if not hasattr(st, "wall"):
                return np.zeros(len(st.xy), bool)
            m = np.isfinite(st.wall[side]) & st.wall_up[side]
            return np.convolve(m.astype(int), np.ones(2 * WALL_GROW + 1, int), "same") > 0
        self.wup = {sd: np.concatenate([wall_up(st, sd)[k] for st, k in zip(strokes, keep)]) for sd in (1, -1)}
        self.tree = cKDTree(self.xy)
        self.parts = {}                           # (tipo, bloque) -> piezas
        self.area = {"earth": 0.0, "rock": 0.0}

    def split(self, pos, tris, W, ngrid=None, block=(0, 0)):
        """pos: vértices del KN5 (X, Y altura, Z sur); devuelve los triángulos que se quedan en el terreno y guarda
        los de talud (con sus propios vértices y UV) en self.parts."""
        if not ON or not len(tris):
            return tris
        x, y = W(pos[:, 0], pos[:, 2])
        P = np.column_stack([x, y, pos[:, 1]])
        a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
        n = np.cross(b - a, c - a)
        nz = np.abs(n[:, 2]) / (np.linalg.norm(n, axis=1) + 1e-12)
        tan = np.sqrt(np.maximum(1 - nz ** 2, 0)) / np.maximum(nz, 1e-6)
        cen = (a + b + c) / 3
        d, j = self.tree.query(cen[:, :2], distance_upper_bound=REACH)
        near = np.isfinite(d)
        j = np.minimum(j, len(self.xy) - 1)
        # fuera de la calzada y del arcén (eso es asfalto / cuneta), cara empinada
        sel = near & (tan > SLOPE) & (d > self.hw[j] + 1.0)
        lat = ((cen[:, :2] - self.xy[j]) * self.left[j]).sum(1)
        behind_wall = np.where(lat >= 0, self.wup[1][j], self.wup[-1][j]) & (d - self.hw[j] < W_UP + ABOVE_WALL)
        sel &= ~behind_wall
        if ngrid is not None:                      # no los faldones de la tesela
            sel &= tris.max(1) < ngrid
        if self.natural is not None and sel.any():  # solo donde la carretera ha movido tierra
            moved = np.abs(cen[:, 2] - self.natural(cen[:, 0], cen[:, 1])) > MOVED
            sel &= moved
        if not sel.any():
            return tris
        # solo manchas pegadas a la calzada: componentes conexas (por vértices compartidos) que tocan la franja junto
        # al borde; las sueltas se quedan en el terreno
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        ids = np.flatnonzero(sel)
        if len(ids):
            tv = tris[ids]
            A = coo_matrix((np.ones(tv.size), (np.repeat(np.arange(len(ids)), 3), tv.ravel())),
                           shape=(len(ids), len(pos))).tocsr()
            ncomp, lab = connected_components(A @ A.T, directed=False)
            seed = (d[ids] - self.hw[j[ids]]) < SEED
            good = np.zeros(ncomp, bool); good[np.unique(lab[seed])] = True
            sel = np.zeros(len(tris), bool); sel[ids[good[lab]]] = True
        if not sel.any():
            return tris
        # un único trazo para los tres vértices (UV continuas)
        dv, jv = self.tree.query(P[:, :2])
        jv = np.minimum(jv, len(self.xy) - 1)
        tv = tris[sel]
        same = (self.sid[jv[tv[:, 0]]] == self.sid[jv[tv[:, 1]]]) & (self.sid[jv[tv[:, 1]]] == self.sid[jv[tv[:, 2]]])
        idx = np.flatnonzero(sel)[same]
        sel = np.zeros(len(tris), bool); sel[idx] = True
        sv = self.s[jv] + ((P[:, :2] - self.xy[jv]) * self.t[jv]).sum(1)     # abscisa a lo largo de la vía
        for kind, m in (("rock", sel & (tan > ROCK)), ("earth", sel & (tan <= ROCK))):
            if not m.any():
                continue
            tk = tris[m]
            used, inv = np.unique(tk.ravel(), return_inverse=True)
            uv = np.column_stack([sv[used] / TILE, -pos[used, 1] / TILE])
            self.parts.setdefault((kind, block), []).append((pos[used], uv, inv.reshape(-1, 3)))
            self.area[kind] += float(0.5 * np.linalg.norm(n[m], axis=1).sum())
        return tris[~sel]

    def summary(self):
        return f"caras de talud: tierra {self.area['earth'] / 1e4:.1f} ha, roca {self.area['rock'] / 1e4:.1f} ha"


_BASE = {}


def _base(kind):
    """Grano gris (media 1) de la textura CC0: solo su luminosidad, con el contraste suavizado."""
    if kind not in _BASE:
        from PIL import Image
        name = TEX_EARTH if kind == "earth" else TEX_ROCK
        f = next((M.CC0 / name).glob("*_Color.jpg"), None) if (M.CC0 / name).exists() else None
        if f is None:
            _BASE[kind] = np.ones((64, 64), np.float32)
        else:
            g = np.asarray(Image.open(f).convert("L").resize((512, 512), Image.LANCZOS)).astype(np.float32)
            g = g / g.mean()
            _BASE[kind] = 1 + (g - 1) * (0.55 if kind == "earth" else 0.7)
    return _BASE[kind]


def block_luminance(bx, by):
    """Luminosidad media (0-1) de la ortofoto del bloque de 1 km, o None."""
    from PIL import Image
    f = M.PNOA / f"blk_{bx}_{by}.jpg"
    if not f.exists():
        return None
    return float(np.asarray(Image.open(f).convert("L").resize((64, 64), Image.BOX)).mean() / 255)


def texture(kind, bx, by):
    """Revestimiento gris (cemento si es tierra, roca si es muy empinado) con la luminosidad de la ortofoto del bloque:
    gris, para que se lea como obra, pero sin destacar del entorno. RGB uint8 512 px."""
    lum = block_luminance(bx, by)
    target = float(np.clip((lum if lum is not None else 0.45) * 1.3, 0.36, 0.72))
    if kind == "rock":
        target *= 0.88
    g = np.clip(_base(kind) * target, 0, 1)
    tint = np.array([0.99, 1.0, 1.02])                    # gris neutro, apenas frío
    return (np.clip(g[..., None] * tint, 0, 1) * 255).astype(np.uint8)


# ------------------------------------------------------------------------------------------- muros
# Muro de contención (lado de arriba: la ladera queda detrás, con cuneta delante) y muro de sostenimiento (lado de
# abajo: la plataforma llega hasta el muro y detrás cae al terreno natural). El MDT ya trae el desmonte o el
# terraplén reales; donde es casi vertical junto al borde (desnivel > rise m entre 1 y 6 m del borde, sostenido) se
# pone un muro en vez de un talud de tierra. Config:
#   WALLS = dict(auto=True, rise=3.0, min_len=16, style="piedra",            # o WALLS = None: sin muros
#                add=[dict(start=(x, y), end=(x, y), side="up" | "down")],    # tramos que el MDT no ve
#                remove=[(x, y), ...])                                         # quitar el muro detectado más cercano
_WL = getattr(M.C, "WALLS", {})
WALLS_ON = _WL is not None
_WL = _WL or {}
W_AUTO = bool(_WL.get("auto", True))
W_RISE = float(_WL.get("rise", 3.0))
W_MIN = float(_WL.get("min_len", 20.0))
W_STYLE = _WL.get("style", "piedra")
W_UP = 1.5          # m del borde de la calzada a la cara del muro de contención (cuneta delante)
W_HMAX = float(_WL.get("height", 2.0))   # altura del muro de contención sobre el borde; encima, talud 1:1
W_TAPER = 4         # filas (8 m) en que el muro baja a la altura mínima en cada extremo
W_HMIN = 0.6
W_DOWN = 3.3        # m del borde a la cara del muro de sostenimiento (albardilla ancha de 2,5 m encima)
W_TIGHT = 0.6       # muro de sostenimiento pegado al borde, con pretil: plataforma sobre otra vía más baja
STACK_DROP = 1.5    # m que tiene que estar más baja la otra vía junto al borde


def _close(mask, gap):
    m = mask.copy()
    idx = np.flatnonzero(m)
    if len(idx) > 1:
        for a, b in zip(idx[:-1], idx[1:]):
            if 1 < b - a <= gap + 1:
                m[a:b] = True
    return m


def _wall_runs(mask, min_rows):
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    return [r for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1) if len(r) >= min_rows]


def detect_walls(strokes, sample, log=print):
    """st.wall[lado] = distancia del borde a la cara del muro (nan sin muro), st.wall_up[lado] = contención.
    Tras resolve_junctions (no hay muros en los cruces) y structures.classify (ni en puentes, caños o túneles)."""
    X0_, Y0_ = float(M.WIN["x0"]), float(M.WIN["y0"])
    tot = {True: 0.0, False: 0.0}
    for st in strokes:
        n = len(st.xy)
        st.wall = {1: np.full(n, np.nan), -1: np.full(n, np.nan)}
        st.wall_up = {1: np.zeros(n, bool), -1: np.zeros(n, bool)}
        st.wall_h = {1: np.zeros(n), -1: np.zeros(n)}
        st.wall_tight = {1: np.zeros(n, bool), -1: np.zeros(n, bool)}
        if not WALLS_ON:
            continue
        rows_all = np.arange(n)
        ok = st.keep & (st.free == 0) & ~st.no_rail
        for side in (1, -1):
            oks = ok & ~st.verge_skip[side]
            def zat(o):
                p = st.xy + (side * (st.hwv + o))[:, None] * st.left
                return sample(p[:, 0], p[:, 1])
            ze = st.edge_z(rows_all, side)
            z1, z6, z12 = zat(1.0), zat(6.0), zat(12.0)
            masks = {True: np.zeros(n, bool), False: np.zeros(n, bool)}
            if W_AUTO:
                masks[True] = (z6 - z1 > W_RISE) & (z12 - ze > W_RISE + 1.5)
                masks[False] = (z1 - z6 > W_RISE) & (ze - z12 > W_RISE + 1.5)
            for c in _WL.get("add", []):
                a = np.asarray(c["start"], float) - [X0_, Y0_]; b = np.asarray(c["end"], float) - [X0_, Y0_]
                da, ia = st.tree.query(a); db, ib = st.tree.query(b)
                if max(da, db) > 25:
                    continue
                r = np.arange(min(ia, ib), max(ia, ib) + 1)
                rise = np.median(z6[r] - z1[r])
                if (c.get("side", "up") == "up") == (rise >= 0):
                    masks[c.get("side", "up") == "up"][r] = True
            for is_up, m in masks.items():
                m = _close(m & oks, 8) & oks
                for r in _wall_runs(m, int(W_MIN / 2)):
                    st.wall[side][r] = W_UP if is_up else W_DOWN
                    st.wall_up[side][r] = is_up
                    k = np.arange(len(r))
                    ramp = np.clip(np.minimum(k, len(r) - 1 - k) / W_TAPER, 0, 1)
                    st.wall_h[side][r] = W_HMIN + (W_HMAX - W_HMIN) * ramp
                    tot[is_up] += st.s[r[-1]] - st.s[r[0]]
            # plataforma que vuela sobre otra vía más baja pegada al borde (brazos de una horquilla, vías paralelas a
            # distinto nivel): sin arcén, muro de sostenimiento en el borde hasta el terreno de abajo y pretil encima
            stack = np.zeros(n, bool)
            for o in strokes:
                if getattr(o, "z", None) is None:
                    continue
                for dd in (1.0, 3.5, 6.0):
                    p = st.xy + (side * (st.hwv + dd))[:, None] * st.left
                    d_, j_ = o.tree.query(p)
                    hit = (d_ < o.hwv[j_] + 0.5) & (o.z[j_] < ze - STACK_DROP)
                    if o is st:
                        hit &= np.abs(st.s[j_] - st.s) > 40
                    stack |= hit
            stack = _close(stack & oks, 3) & oks
            for r in _wall_runs(stack, 3):
                r = np.r_[max(0, r[0] - 2):min(n, r[-1] + 3)]
                st.wall[side][r] = W_TIGHT; st.wall_up[side][r] = False; st.wall_tight[side][r] = True
                st.wall_h[side][r] = 0.0
                st.no_rail[r] = True                       # el pretil hace de barrera
                tot[False] += st.s[r[-1]] - st.s[r[0]]
            w = st.wall[side]
            has = np.isfinite(w)
            st.verge_w[side] = np.where(has, np.minimum(st.verge_w[side], np.nan_to_num(w) - 0.2), st.verge_w[side])
    for p in _WL.get("remove", []):
        q = np.asarray(p, float) - [X0_, Y0_]
        best = None
        for st in strokes:
            for side in (1, -1):
                idx = np.flatnonzero(np.isfinite(st.wall[side]))
                if len(idx):
                    d = np.linalg.norm(st.xy[idx] - q, axis=1)
                    if best is None or d.min() < best[0]:
                        best = (d.min(), st, side, idx[np.argmin(d)])
        if best is None or best[0] > 40:
            continue
        _, st, side, i = best
        w = np.isfinite(st.wall[side])
        a = i
        while a > 0 and w[a - 1]:
            a -= 1
        b = i
        while b < len(w) - 1 and w[b + 1]:
            b += 1
        st.wall[side][a:b + 1] = np.nan; st.wall_up[side][a:b + 1] = False; st.wall_h[side][a:b + 1] = 0.0
    log(f"muros: contención {tot[True] / 1000:.2f} km, sostenimiento {tot[False] / 1000:.2f} km")


def wall_parts(strokes, tz, res=2.5):
    """Mallas de los muros sobre el terreno ya hecho (tz = cota de la malla de terreno). Partes como las de
    structures.meshes: (material, "wall", pos, uv, tris) en coordenadas locales."""
    import structures as SX
    out = []
    mat = "stone" if W_STYLE == "piedra" else "concrete"
    for st in strokes:
        if not hasattr(st, "wall"):
            continue
        for side in (1, -1):
            w = st.wall[side]
            for r in _wall_runs(np.isfinite(w), 2):
                r = np.r_[max(0, r[0] - 1), r, min(len(st.xy) - 1, r[-1] + 1)]
                up = bool(st.wall_up[side][r[len(r) // 2]])
                o = float(np.nanmedian(w[r]))
                ze = st.edge_z(r, side)
                def zat(off):
                    p = st.xy[r] + (side * (st.hwv[r] + off))[:, None] * st.left[r]
                    return tz(p[:, 0], p[:, 1])
                if up:
                    top = ze + np.maximum(st.wall_h[side][r], W_HMIN)
                    foot = ze - 0.7
                    prof = [("h", o + 0.6, top, "z"), ("h", o, top, "z"), ("h", o, foot, "z")]
                    # testeros: el muro es un bloque, no una lámina
                    for i, sgn in ((r[0], -1), (r[-1], 1)):
                        t = st.t[i] * sgn
                        p0 = st.xy[i] + side * (st.hwv[i] + o) * st.left[i]
                        p1 = st.xy[i] + side * (st.hwv[i] + o + 0.6) * st.left[i]
                        zt = float(st.edge_z(np.array([i]), side)[0] + max(st.wall_h[side][i], W_HMIN))
                        zf = float(st.edge_z(np.array([i]), side)[0] - 0.7)
                        q = [[*p0, zf], [*p1, zf], [*p1, zt], [*p0, zt]]
                        out.append((mat, "wall", *SX._quads([(q, [t[0], t[1], 0.0])], tex=3.5)))
                else:
                    below = np.nanmin(np.stack([zat(o + d) for d in (0.6, res, 2 * res)]), axis=0)
                    bot = np.minimum(np.nan_to_num(below, nan=ze - 3.0), ze - 1.0) - 0.6
                    bot = np.minimum.reduce([np.r_[bot[1:], bot[-1]], bot, np.r_[bot[0], bot[:-1]]])
                    top = ze + 0.05
                    if bool(st.wall_tight[side][r[len(r) // 2]]):   # pegado al borde: pretil de 0,9 m
                        prof = [("h", o, bot, "z"), ("h", o, top + 0.9, "z"), ("h", o - 0.4, top + 0.9, "z"),
                                ("h", o - 0.4, top - 0.1, "z")]
                    else:
                        prof = [("h", o, bot, "z"), ("h", o, top, "z"), ("h", max(o - 2.5, 0.1), top, "z")]
                out.append((mat, "wall", *SX._sweep(st, r, prof, side, tex=3.5)))
    return out
