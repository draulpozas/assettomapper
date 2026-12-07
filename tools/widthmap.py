"""Anchos de calzada medidos (maps/<id>/widths.json, de tools/road_widths.py) por punto del eje.

Sin widths.json (o con ROAD_WIDTHS = False en la config) cada vía lleva el semiancho de su clase (network.json).
"""
from __future__ import annotations

import json

import numpy as np

import mapcfg as M

TAPER = 40.0          # m de transición entre dos tramos de ancho distinto
_W = None


def _load():
    global _W
    if _W is None:
        f = M.DIR / "widths.json"
        on = getattr(M.C, "ROAD_WIDTHS", True)
        _W = json.loads(f.read_text(encoding="utf-8"))["widths"] if (on and f.exists()) else {}
    return _W


def halfwidths(ref, xy_local, default_hw):
    """Semiancho (m) por punto del eje (coordenadas locales, en orden) de la vía ref: el del punto de widths.json
    más cercano, con transición de TAPER m en los cambios; default_hw si la vía no tiene medidas."""
    xy = np.asarray(xy_local, float)
    pts = _load().get(ref)
    out = np.full(len(xy), float(default_hw))
    # correcciones de la config: valen para la vía que pasa por sus dos puntos (el nombre es orientativo: en las rutas
    # los trazos se funden y toman el nombre de una de sus carreteras)
    over = list(getattr(M.C, "WIDTH_OVERRIDES", []))
    if (not pts and not over) or len(xy) == 0:
        return out
    from scipy.ndimage import uniform_filter1d
    from scipy.spatial import cKDTree
    if pts:
        P = np.array(pts, float)
        P[:, :2] -= [M.WIN["x0"], M.WIN["y0"]]
        d, j = cKDTree(P[:, :2]).query(xy)
        out = np.where(d < 600, P[j, 2] / 2, float(default_hw))
        # WIDTH_CLAMP = (min, max) relativos al ancho de la clase: donde la ortofoto confunde arcenes de tierra o
        # caminos con el asfalto (viñedo en verano) la medida se va de largo; las correcciones a mano no se limitan
        clamp = getattr(M.C, "WIDTH_CLAMP", None)
        if clamp:
            out = np.clip(out, clamp[0] * float(default_hw), clamp[1] * float(default_hw))
    # correcciones a mano de la config (WIDTH_OVERRIDES): ancho fijo entre dos puntos UTM de la vía; width=None
    # vuelve al ancho de la clase
    for o in over:
        ab = []
        for u in (o["frm"], o["to"]):
            dd = np.linalg.norm(xy - (np.array(u, float) - [M.WIN["x0"], M.WIN["y0"]]), axis=1)
            ab.append((int(np.argmin(dd)), float(dd.min())))
        if max(d_ for _, d_ in ab) > 100:
            continue                                   # otra vía con el mismo nombre: no es esta
        a, b = sorted(i for i, _ in ab)
        out[a:b + 1] = float(default_hw) if o.get("width") is None else o["width"] / 2
    if len(xy) > 2:
        step = float(np.median(np.linalg.norm(np.diff(xy, axis=0), axis=1))) or 2.0
        out = uniform_filter1d(out, max(1, int(TAPER / step)), mode="nearest")
    return out


def summary():
    w = _load()
    if not w:
        return "anchos por clase (sin widths.json)"
    return "anchos medidos: " + ", ".join(f"{r} {min(p[2] for p in v):.1f}-{max(p[2] for p in v):.1f} m"
                                         for r, v in w.items())
