"""F4 · Elementos de carretera: guardarraíles (bionda) en desniveles y hitos de arista.

Funciones que reciben los trazos ya resueltos de build_track (xy, z, left, t, s, k, hw, keep) y devuelven mallas.
"""
from __future__ import annotations

import numpy as np

STEP = 2.0
GR_OFFSET = 0.6        # m desde el borde de la calzada hasta la bionda
# (m desde el borde, desnivel que pide guardarraíl) sobre la malla real: ~talud 1:3 sostenido
GR_PROBES = ((6.0, 1.8), (12.0, 3.0), (20.0, 4.5), (30.0, 6.5), (40.0, 8.5))
GR_NATURAL = 2.0       # o desnivel natural (MDT) a 6 m del borde: ladera fuerte
POST_EVERY = 4.0


def _runs(mask, min_len):
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    out = []
    for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
        if len(r) * STEP >= min_len:
            out.append(r)
    return out


GR_CLEAR = 2.0         # m libres entre la bionda y el borde de otra calzada (o relleno de cruce)


class RoadSpace:
    """Ocupación en planta de todas las calzadas (ejes cada 2 m con su semiancho) y de los rellenos de los
    cruces, para no tender guardarraíles por encima del asfalto de otra vía (cruces, bifurcaciones en Y,
    horquillas de la misma vía)."""

    def __init__(self, strokes, fillets=()):
        from scipy.spatial import cKDTree
        from matplotlib.path import Path
        # solo filas conservadas: lo recortado dentro de la calzada principal ya es asfalto de esa vía
        keep = [st.keep for st in strokes]
        self.p = np.vstack([st.xy[k] for st, k in zip(strokes, keep)])
        self.hw = np.concatenate([st.hwv[k] for st, k in zip(strokes, keep)])
        self.sid = np.concatenate([np.full(int(k.sum()), j) for j, (st, k) in enumerate(zip(strokes, keep))])
        self.s = np.concatenate([st.s[k] for st, k in zip(strokes, keep)])
        self.kd = cKDTree(self.p)
        self.ids = {id(st): k for k, st in enumerate(strokes)}
        self.fillets = [Path(f["poly"]) for f in fillets]
        self.rmax = float(self.hw.max()) + GR_CLEAR

    def blocked(self, st, q, rows):
        """True donde el punto q (n, 2) queda a menos de GR_CLEAR del asfalto de otra vía o de otro tramo
        (a más de 40 m a lo largo) de la misma."""
        me = self.ids[id(st)]
        out = np.zeros(len(q), bool)
        for i, nb in enumerate(self.kd.query_ball_point(q, self.rmax)):
            if not nb:
                continue
            nb = np.array(nb)
            d = np.linalg.norm(self.p[nb] - q[i], axis=1)
            near = d < self.hw[nb] + GR_CLEAR
            other = self.sid[nb] != me
            far_own = (~other) & (np.abs(self.s[nb] - st.s[rows[i]]) > 40.0)
            out[i] = bool((near & (other | far_own)).any())
        for pth in self.fillets:
            out |= pth.contains_points(q, radius=GR_CLEAR) | pth.contains_points(q, radius=-GR_CLEAR)
        return out


def guardrail_sides(st, sample, natural=None, space=None):
    """Máscaras por lado (+1 izquierda, -1 derecha) donde el terreno (malla real) cae fuerte junto a la
    calzada: talud de terraplén de más de ~25-30 % del que no se podría volver a subir. Con `space`, se corta
    donde la bionda pisaría (o rozaría) otra calzada."""
    out = {}
    allr = np.arange(len(st.xy))
    for side in (1, -1):
        edge_z = st.edge_z(allr, side)                 # con peralte: cada borde a su cota
        m = np.zeros(len(st.xy), bool)
        for off, lim in GR_PROBES:
            p = st.xy + (side * (st.hwv + off))[:, None] * st.left
            drop = edge_z - sample(p[:, 0], p[:, 1])
            m |= np.nan_to_num(drop) > lim
        if natural is not None:
            p = st.xy + (side * (st.hwv + 6.0))[:, None] * st.left
            m |= (edge_z - natural(p[:, 0], p[:, 1])) > GR_NATURAL
        m &= st.keep & ~getattr(st, "no_rail", np.zeros(len(st.xy), bool))
        # cerrar huecos cortos y alargar 10 m por cada extremo
        m = np.convolve(m.astype(int), np.ones(9, int), "same") > 0
        m = np.convolve(m.astype(int), np.ones(11, int), "same") > 0
        m &= st.keep & ~getattr(st, "no_rail", np.zeros(len(st.xy), bool))
        if space is not None and m.any():
            idx = np.flatnonzero(m)
            q = st.xy[idx] + (side * (st.hwv[idx] + GR_OFFSET))[:, None] * st.left[idx]
            m[idx[space.blocked(st, q, idx)]] = False
        out[side] = m
    return out


def guardrail_meshes(st, sides, L):
    """Bionda (cinta de 0,31 m entre 0,45 y 0,76 m), postes cada 4 m y muro de colisión invisible."""
    beams, posts, walls = [], [], []
    for side, mask in sides.items():
        pieces = []
        for rr in _runs(mask, 20.0):
            pieces += [rr[a:a + 151] for a in range(0, len(rr) - 1, 150)]
        for r in pieces:
            if len(r) < 2:
                continue
            o = side * (st.hwv[r] + GR_OFFSET)
            p = st.xy[r] + o[:, None] * st.left[r]
            zb = st.edge_z(r, side) - 0.05
            X, Z = L(p[:, 0], p[:, 1])
            s = st.s[r] - st.s[r[0]]
            # cinta: 2 filas (abajo/arriba), doble cara con vértices propios
            for face in (0, 1):
                v = np.zeros((len(r), 2, 3)); uv = np.zeros((len(r), 2, 2))
                for j, hgt in enumerate((0.45, 0.76)):
                    v[:, j] = np.column_stack([X, zb + hgt, Z])
                    uv[:, j] = np.column_stack([s / 4.0, np.full(len(r), 1.0 - j)])
                n = len(r)
                a = np.arange(n - 1)
                t = np.column_stack([a * 2, a * 2 + 2, a * 2 + 1]), np.column_stack([a * 2 + 1, a * 2 + 2, a * 2 + 3])
                tri = np.vstack(t)
                if face == 1:
                    tri = tri[:, [0, 2, 1]]
                beams.append((v.reshape(-1, 3), uv.reshape(-1, 2), tri))
            # postes: prisma 0,1 x 0,15 m, 0,8 m de alto, cada 4 m
            for q in np.arange(0, s[-1], POST_EVERY):
                i = int(np.argmin(np.abs(s - q)))
                c = np.array([X[i], zb[i], Z[i]])
                tdir = np.array([st.t[r[i], 0], 0, -st.t[r[i], 1]])
                ndir = np.array([st.left[r[i], 0], 0, -st.left[r[i], 1]]) * side
                pts = []
                for dz in (-0.5, 0.8):
                    for a_, b_ in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                        pts.append(c + tdir * 0.05 * a_ + ndir * (0.075 * b_ + 0.12) + [0, dz, 0])
                pts = np.array(pts)
                quads = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
                tri = []
                for qa in quads:
                    tri += [[qa[0], qa[2], qa[1]], [qa[0], qa[3], qa[2]]]
                posts.append((pts, np.column_stack([np.arange(8) % 2, np.arange(8) // 4]).astype(float), np.array(tri)))
            # colisión: bloque macizo de 0,4 m de grueso (cara a la calzada, trasera, techo y testeros).
            # Una pared de grosor cero con dos caras coincidentes deja pasar el coche según cómo entre.
            walls.append(_wall_block(st, r, side, zb, L))
    return beams, posts, walls


def _orient(P, tris, want):
    """Gira cada triángulo para que su normal (cross(b-a, c-a)) apunte hacia `want` (por triángulo o común)."""
    tris = np.array(tris)
    a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    n = np.cross(b - a, c - a)
    flip = (n * np.broadcast_to(want, n.shape)).sum(1) < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return tris


def _wall_block(st, r, side, zb, L, front=GR_OFFSET - 0.05, depth=0.4, lo=-0.4, hi=1.0):
    """Prisma de colisión a lo largo de la bionda: (pos, uv, tris) con vértices propios por cara."""
    n = len(r)
    lk = np.column_stack([st.left[r, 0], np.zeros(n), -st.left[r, 1]])          # 'left' en X/Y/Z del KN5
    def line(off, h):
        q = st.xy[r] + (side * (st.hwv[r] + off))[:, None] * st.left[r]
        X, Z = L(q[:, 0], q[:, 1])
        return np.column_stack([X, zb + h, Z])
    fb, ft = line(front, lo), line(front, hi)
    bb, bt = line(front + depth, lo), line(front + depth, hi)
    out_dir = lk * side                                                      # hacia fuera de la calzada
    P, T = [], []
    def strip(A, B, want):
        base = sum(len(x) for x in P)
        a = np.arange(n - 1)
        t = np.vstack([np.column_stack([a, a + 1, n + a]), np.column_stack([a + 1, n + a + 1, n + a])]) + base
        Q = np.vstack([A, B])
        P.append(Q)
        w = np.vstack([want[:-1], want[:-1]])
        T.append(_orient(np.vstack(P), t, w))
    strip(fb, ft, -out_dir)                         # cara a la calzada
    strip(bb, bt, out_dir)                          # trasera
    strip(ft, bt, np.tile([0.0, 1.0, 0.0], (n, 1)))  # techo
    for i, sgn in ((0, -1), (n - 1, 1)):            # testeros
        base = sum(len(x) for x in P)
        Q = np.array([fb[i], ft[i], bt[i], bb[i]])
        P.append(Q)
        tdir = np.array([st.t[r[i], 0], 0.0, -st.t[r[i], 1]]) * sgn
        T.append(_orient(np.vstack(P), np.array([[0, 1, 2], [0, 2, 3]]) + base, tdir))
    Pv = np.vstack(P)
    return Pv, np.zeros((len(Pv), 2)), np.vstack(T)


def delineators(st, L, every=50.0, space=None):
    """Hitos de arista: poste blanco de 1,05 m con banda negra, a 0,8 m del borde, ambos lados.
    Más juntos en curva (cada 25 m si R < 200 m, 12 m si R < 60 m)."""
    radius = 1 / np.maximum(np.abs(st.k), 1e-4)
    out = []
    s_next = {1: 0.0, -1: 0.0}
    for i in range(len(st.xy)):
        if not st.keep[i] or (getattr(st, "no_rail", None) is not None and st.no_rail[i]):
            continue
        gap = 12.0 if radius[i] < 60 else 25.0 if radius[i] < 200 else every
        for side in (1, -1):
            if st.s[i] < s_next[side]:
                continue
            s_next[side] = st.s[i] + gap
            p = st.xy[i] + side * (st.hwv[i] + 0.8) * st.left[i]
            if space is not None and space.blocked(st, p[None, :], [i])[0]:
                continue                       # en la boca de un cruce o sobre otra calzada
            X, Z = L(p[0], p[1])
            zb = float(st.edge_z(i, side)) - 0.1
            tdir = np.array([st.t[i, 0], 0, -st.t[i, 1]])
            w = 0.06
            for face in (0, 1):
                quad = np.array([[X, zb, Z] - tdir * w, [X, zb, Z] + tdir * w,
                                 [X, zb + 1.15, Z] + tdir * w, [X, zb + 1.15, Z] - tdir * w])
                uv = np.array([[0, 1], [1, 1], [1, 0], [0, 0]], float)
                tri = np.array([[0, 1, 2], [0, 2, 3]]) if face == 0 else np.array([[0, 2, 1], [0, 3, 2]])
                out.append((quad, uv, tri))
    return out


def merge(parts, max_verts=60000, tile=500.0):
    """Agrupa piezas (pos, uv, tris) por zonas de `tile` m (centroide en X/Z del KN5) y en mallas de
    < max_verts vértices. Nunca mezcla piezas lejanas: AC descarta mallas por su esfera envolvente."""
    buckets = {}
    for p, u, t in parts:
        c = p.mean(0)
        buckets.setdefault((int(np.floor(c[0] / tile)), int(np.floor(c[2] / tile))), []).append((p, u, t))
    out = []
    for key in sorted(buckets):
        cur, cnt = [], 0
        for p, u, t in buckets[key]:
            if cnt + len(p) > max_verts and cur:
                out.append(cur); cur, cnt = [], 0
            cur.append((p, u, t + cnt)); cnt += len(p)
        if cur:
            out.append(cur)
    return [(np.vstack([c[0] for c in g]), np.vstack([c[1] for c in g]), np.vstack([c[2] for c in g])) for g in out]


def tex_guardrail():
    h, w = 128, 512
    y = np.linspace(0, 1, h)[:, None]
    # perfil en W: dos ondas -> sombreado vertical
    shade = 0.62 + 0.25 * np.cos(y * 2 * np.pi * 2) * np.ones((1, w))
    rng = np.random.default_rng(3)
    noise = rng.normal(0, 0.02, (h, w))
    g = np.clip(shade + noise, 0, 1)
    img = np.dstack([g * 0.95, g * 0.97, g])
    img[:, ::128] *= 0.6          # juntas cada metro de textura
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def tex_delineator():
    h, w = 256, 32
    img = np.ones((h, w, 3)) * 0.92
    img[30:75] = 0.08                                     # banda negra
    img[38:66, 8:24] = (0.95, 0.6, 0.1)                   # reflectante ámbar
    img[230:] *= 0.7                                      # base sucia
    return (img * 255).astype(np.uint8)
