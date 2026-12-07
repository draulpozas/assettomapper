"""Modo pasillo: mapa lineal que cubre una carretera concreta en vez de un área.

La ventana sigue siendo un rectángulo (el que encierra el tramo), pero el detalle se reparte por distancia a las
vías de network.json:
    hasta DETAIL m   ortofoto y texturas a 2048 px/km, terreno normal (2,5-10 m), árboles, pueblos, viñedo
    hasta MID m      ortofoto y texturas a 1024 px/km, terreno a 20 m
    más lejos        fondo barato: ortofoto y textura a FAR_PX px/km, terreno a 40 m, nada encima
Opcionalmente, un muro invisible a WALL m de las vías que no deja salir del pasillo.

Config del mapa (maps/<id>/config.py):
    CORRIDOR = dict(detail=500.0, mid=1500.0, far_px=256, wall=None)    # None (o ausente) = mapa de área normal
Las vías del tramo se recortan entre dos puntos con SEGMENT (network.py) y el cronometraje A→B se define en
LAYOUTS con finish= (layouts.py).
"""
from __future__ import annotations

import numpy as np

import mapcfg as M

CFG = getattr(M.C, "CORRIDOR", None) or None
ON = CFG is not None
DETAIL = float((CFG or {}).get("detail", 500.0))
MID = float((CFG or {}).get("mid", 1500.0))
FAR_PX = int((CFG or {}).get("far_px", 256))
WALL = (CFG or {}).get("wall")
WALL = float(WALL) if WALL else None

_TREE = None


def road_tree():
    """KD-tree de los puntos de eje de todas las vías (coordenadas locales)."""
    global _TREE
    if _TREE is None:
        from scipy.spatial import cKDTree
        net = M.network()
        _TREE = cKDTree(np.vstack([np.array(s["pts"]) for s in net["strokes"]]))
    return _TREE


def dist(x, y):
    """Distancia (m) de cada punto local al eje de vía más cercano."""
    x = np.asarray(x, float); y = np.asarray(y, float)
    d, _ = road_tree().query(np.column_stack([x.ravel(), y.ravel()]))
    return d.reshape(x.shape)


def block_dist(bx, by):
    """Distancia mínima aproximada de un bloque de 1 km a las vías (centro − media diagonal)."""
    return float(dist(bx * 1000 + 500, by * 1000 + 500)) - 707.0


_SEA = None
SEA_PX = int(getattr(M.C, "SEA_PX", 256))     # px/km de los bloques que son todo mar (ortofoto y textura)


def sea_frac(bx, by):
    """Fracción de mar de un bloque de 1 km (data/dem/sea.npy de fetch_mdt05; 0 si el mapa no tiene mar)."""
    global _SEA
    if _SEA is None:
        import json
        f = M.DEM / "sea.npy"
        if not f.exists():
            _SEA = False
        else:
            meta = json.loads(M.DEM_META.read_text(encoding="utf-8"))
            _SEA = (np.load(f), meta)
    if _SEA is False:
        return 0.0
    sea, meta = _SEA
    r = meta["res"]
    c0 = int(round((M.WIN["x0"] + bx * 1000 - meta["x0"]) / r)); r0 = int(round((M.WIN["y0"] + by * 1000 - meta["y0"]) / r))
    n = int(round(1000 / r))
    blk = sea[max(r0, 0):max(r0 + n, 0), max(c0, 0):max(c0 + n, 0)]
    return float(blk.mean()) if blk.size else 1.0


def block_px(bx, by, inside):
    """Resolución (px por km) de ortofoto y textura de color de un bloque de 1 km. Bloques todo mar: SEA_PX."""
    if sea_frac(bx, by) >= 0.995:
        return SEA_PX
    d = block_dist(bx, by)
    if not ON:
        return 2048 if (inside and d < 250) else 1024 if inside else 512
    if inside and d < DETAIL:
        return 2048
    if d < MID:
        return 1024
    return FAR_PX


def wall_polylines(ext, step=20.0):
    """Contorno (polilíneas locales) de la línea a WALL m de las vías dentro de ext = (x0, y0, x1, y1)."""
    if WALL is None:
        return []
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x0, y0, x1, y1 = ext
    gx = np.arange(x0 + 25, x1 - 25, step); gy = np.arange(y0 + 25, y1 - 25, step)
    X, Y = np.meshgrid(gx, gy)
    D = dist(X, Y)
    # el borde de la rejilla cuenta como lejos: el contorno se cierra en vez de salir por el borde de la ventana
    D[0, :] = D[-1, :] = D[:, 0] = D[:, -1] = WALL * 4
    fig = plt.figure()
    cs = plt.contour(X, Y, D, levels=[WALL])
    lines = [np.asarray(p) for p in cs.allsegs[0] if len(p) > 2]
    plt.close(fig)
    return lines


def summary():
    if not ON:
        return "mapa de área (sin modo pasillo)"
    return (f"modo pasillo: detalle a {DETAIL:.0f} m, medio a {MID:.0f} m, fondo a {FAR_PX} px/km"
            + (f", muro a {WALL:.0f} m" if WALL else ", sin muro"))
