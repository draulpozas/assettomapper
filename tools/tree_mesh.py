"""Mallas de árboles a partir de build/trees/instances.npz y atlas.json: dos planos verticales cruzados (doble cara) y,
si el atlas trae vista cenital (TREE_VARIATION con top), un plano horizontal hacia arriba a la altura de la copa más
ancha (la copa vista desde arriba: sin él, desde un puerto o en ladera los árboles son cruces)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

import mapcfg as _M

ROOT = Path(__file__).resolve().parents[1]
TREES = _M.BUILD / "trees"
TILE = 500.0
VERTS_MAX = 64000         # índices uint16: <= 65 k vértices por malla (16 o 20 por árbol)
SINK = 0.25               # m que se entierra el pie en llano
SINK_SLOPE = 0.35         # + fracción del desnivel bajo media copa en ladera (la copa baja no queda colgando)


def tree_groups(L, zfun=None, drop=None):
    """Genera (nombre, pos, uv, tris, normales, cercanos, n.º de árboles) por tesela de 500 m y banda.
    L: función (este, norte) -> (X, Z) del KN5. zfun: cota de la malla de terreno real (la del MDT
    difiere de la malla de 10-40 m y de los taludes junto a la carretera)."""
    inst = np.load(TREES / "instances.npz", allow_pickle=True)
    cells = json.loads((TREES / "atlas.json").read_text())
    vary = cells.pop("_vary", {})
    species = list(inst["species"])
    x, y, z, h, yaw, sp, var, near = (inst[k] for k in ("x", "y", "z", "h", "yaw", "sp", "var", "near"))
    if drop is not None:                       # p. ej. dentro del viñedo: la ortofoto confunde cepas con copas
        keep = ~drop(x, y)
        x, y, z, h, yaw, sp, var, near = (a[keep] for a in (x, y, z, h, yaw, sp, var, near))
    # entrada del atlas de cada árbol y su variación (ancho, espejo) a partir de los bits de var
    n = len(x)
    ent = [cells[s_] for s_ in species]
    E = [ent[sp[t]][var[t] % len(ent[sp[t]])] for t in range(n)]
    uvA = np.array([e[1] for e in E], float).reshape(-1, 4); aspA = np.array([e[2] for e in E], float)
    if n and len(E[0]) > 3:
        uvB = np.array([e[3] for e in E], float).reshape(-1, 4); aspB = np.array([e[4] for e in E], float)
        has_top = np.array([e[5] is not None for e in E], bool)
        uvT = np.array([e[5] if e[5] is not None else [0, 0, 0, 0] for e in E], float).reshape(-1, 4)
        crown = np.array([e[6][0] for e in E], float); tsz = np.array([e[6][1] for e in E], float)
    else:                                      # atlas antiguo: la misma vista en los dos planos
        uvB, aspB = uvA, aspA
        has_top = np.zeros(n, bool); uvT = np.zeros((n, 4)); crown = np.zeros(n); tsz = np.zeros(n)
    wh = np.array([vary.get(s_, {}).get("wh", 0.0) for s_ in species])[sp] if n else np.zeros(0)
    mir = np.array([vary.get(s_, {}).get("mirror", False) for s_ in species], bool)[sp] if n else np.zeros(0, bool)
    u1 = ((var >> 8) & 1023) / 1023.0
    ws = 1 + wh * (2 * u1 - 1)                                   # ancho ±wh
    flip = mir & (((var >> 20) & 1) == 1)                       # espejo
    sink = np.full(n, SINK)
    tn = np.tile([0.0, 1.0, 0.0], (n, 1))                     # normal del terreno bajo cada árbol (KN5: Y arriba)
    if zfun is not None:
        zm = zfun(x, y)
        e = 1.5
        gx = (zfun(x + e, y) - zfun(x - e, y)) / (2 * e)
        gy = (zfun(x, y + e) - zfun(x, y - e)) / (2 * e)
        slope = np.nan_to_num(np.hypot(gx, gy))
        z = np.where(np.isfinite(zm), zm, z)
        legacy = (uvA == uvB).all(1)                    # sin TREE_VARIATION: aspecto medio de la especie (como siempre)
        aspM = np.array([np.mean([c[2] for c in cells[s_]]) for s_ in species])[sp]
        sink = SINK + SINK_SLOPE * np.minimum(slope, 1.0) * h * np.where(legacy, aspM, np.maximum(aspA, aspB) * ws) / 2
        # orientación de la ladera (a 12 m, sin el microrrelieve): las normales de la copa se inclinan con ella y en
        # la umbría los árboles quedan tan oscuros como el suelo (antes, normales hacia arriba: claros como en llano)
        E_ = 12.0
        hx = np.nan_to_num((zfun(x + E_, y) - zfun(x - E_, y)) / (2 * E_))
        hy = np.nan_to_num((zfun(x, y + E_) - zfun(x, y - E_)) / (2 * E_))
        tn = np.column_stack([-hx, np.ones(n), hy])               # local (-dz/dx, -dz/dy, 1) -> KN5 (X, Y, Z = -norte)
        tn /= np.linalg.norm(tn, axis=1, keepdims=True)
    P = dict(sgnB=np.where((uvA == uvB).all(1), -1.0, 1.0),x=x, y=y, z=z - sink, h=h, yaw=yaw, uvA=uvA, aspA=aspA, uvB=uvB, aspB=aspB, has_top=has_top, uvT=uvT,
             crown=crown, tsz=tsz, ws=ws, flip=flip, tn=tn)
    key = np.floor(x / TILE).astype(int) * 1000 + np.floor(y / TILE).astype(int) * 1 + near.astype(int) * 10_000_000
    order = np.argsort(key, kind="stable")
    bounds = np.flatnonzero(np.diff(key[order])) + 1
    for grp in np.split(order, bounds):
        if not len(grp):
            continue
        # trozos de <= VERTS_MAX vértices (16 por árbol + 4 si tiene copa cenital)
        vpt = 16 + 4 * has_top[grp]
        cut = np.searchsorted(np.cumsum(vpt), np.arange(VERTS_MAX, int(vpt.sum()) + VERTS_MAX, VERTS_MAX), side="right")
        c0 = 0
        for c1 in cut:
            if c1 > c0:
                idx = grp[c0:c1]
                yield _build(idx, P, L, bool(near[idx[0]]))
            c0 = c1


def _sph_normals(pos, centre, up=np.array([0.0, 1.0, 0.0])):
    """Normales «esféricas» de la copa: hacia fuera del centro y hacia `up` (la normal del terreno bajo el árbol)."""
    v = pos - centre
    v = v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-6)
    nn = 0.6 * v + 0.7 * up
    return nn / np.linalg.norm(nn, axis=-1, keepdims=True)


def _build(idx, P, L, is_near):
    n = len(idx)
    X, Z = L(P["x"][idx], P["y"][idx])
    H = P["h"][idx]; ws = P["ws"][idx]; yw = P["yaw"][idx]; flip = P["flip"][idx]
    base = np.column_stack([X, P["z"][idx], Z])                               # (n, 3)
    centre = base + np.column_stack([np.zeros(n), H * 0.55, np.zeros(n)])
    up = np.column_stack([np.zeros(n), H, np.zeros(n)])
    # direcciones en el KN5 (X este, Z sur): plano A a lo largo de d0 (+x del modelo), plano B a lo largo de e (+y del
    # modelo = d0 girado 90° a la izquierda en planta), para que las dos vistas casen con la cenital
    d0 = np.column_stack([np.cos(yw), np.zeros(n), np.sin(yw)])
    e1 = np.column_stack([np.sin(yw), np.zeros(n), -np.cos(yw)])
    eB = e1 * P["sgnB"][idx][:, None]                      # la misma vista en los dos planos (sin variación): como antes
    pos = np.zeros((n, 16, 3)); uv = np.zeros((n, 16, 2))
    for p, (d, uvk, aspk) in enumerate(((d0, "uvA", "aspA"), (eB, "uvB", "aspB"))):
        W2 = (H * P[aspk][idx] * ws / 2)[:, None] * d
        quad = np.stack([base - W2, base + W2, base + W2 + up, base - W2 + up], 1)       # (n, 4, 3)
        u0, v0, u1, v1 = P[uvk][idx].T
        if p == 0:                                        # espejo: solo el eje x del modelo (plano A y cenital)
            u0, u1 = np.where(flip, u1, u0), np.where(flip, u0, u1)
        quv = np.stack([np.column_stack([u0, v1]), np.column_stack([u1, v1]), np.column_stack([u1, v0]),
                        np.column_stack([u0, v0])], 1)
        for side in range(2):                             # doble cara con vértices propios
            o = p * 8 + side * 4
            pos[:, o:o + 4] = quad; uv[:, o:o + 4] = quv
    nrm = _sph_normals(pos, centre[:, None, :], P["tn"][idx][:, None, :])
    base_tris = []
    for p in range(2):
        o = p * 8
        base_tris += [[o, o + 1, o + 2], [o, o + 2, o + 3]]              # cara A
        base_tris += [[o + 4, o + 6, o + 5], [o + 4, o + 7, o + 6]]      # cara B (orden inverso)
    base_tris = np.array(base_tris)
    tris = (base_tris[None, :, :] + (np.arange(n) * 16)[:, None, None]).reshape(-1, 3)
    pos = pos.reshape(-1, 3); uv = uv.reshape(-1, 2); nrm = nrm.reshape(-1, 3)
    top = P["has_top"][idx]
    if top.any():
        ti = np.flatnonzero(top); m = len(ti)
        r = (H[ti] * P["tsz"][idx][ti] * ws[ti] / 2)[:, None]
        c = base[ti] + np.column_stack([np.zeros(m), H[ti] * P["crown"][idx][ti], np.zeros(m)])
        a, b = d0[ti] * r, e1[ti] * r
        tq = np.stack([c - a + b, c + a + b, c + a - b, c - a - b], 1)   # (-x,+y) (+x,+y) (+x,-y) (-x,-y)
        u0, v0, u1, v1 = P["uvT"][idx][ti].T
        f = flip[ti]
        u0, u1 = np.where(f, u1, u0), np.where(f, u0, u1)
        tuv = np.stack([np.column_stack([u0, v0]), np.column_stack([u1, v0]), np.column_stack([u1, v1]),
                        np.column_stack([u0, v1])], 1)
        tn = _sph_normals(tq, centre[ti][:, None, :], P["tn"][idx][ti][:, None, :])
        tt = np.array([[0, 1, 2], [0, 2, 3]])
        # cara hacia arriba: normal geométrica = cross(b - a, c - a) con y > 0
        g = np.cross(tq[0, 1] - tq[0, 0], tq[0, 2] - tq[0, 0])
        if g[1] < 0:
            tt = tt[:, [0, 2, 1]]
        off = len(pos)
        tris = np.vstack([tris, (tt[None] + off + (np.arange(m) * 4)[:, None, None]).reshape(-1, 3)])
        pos = np.vstack([pos, tq.reshape(-1, 3)]); uv = np.vstack([uv, tuv.reshape(-1, 2)])
        nrm = np.vstack([nrm, tn.reshape(-1, 3)])
    cx, cy = np.floor(P["x"][idx[0]] / TILE), np.floor(P["y"][idx[0]] / TILE)
    name = f"TREES_{'N' if is_near else 'F'}_{int(cx)}_{int(cy)}_{idx[0]}"
    return name, pos, uv, tris, nrm, is_near, n
