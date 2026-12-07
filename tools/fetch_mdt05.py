"""Descarga el MDT de la ventana + 1 km de margen, en rejilla de 5 m.

Uso:  .venv\\Scripts\\python.exe tools\\fetch_mdt05.py [--map <id>]
Salida: maps/<id>/data/dem/mdt05.npy (fila 0 = sur) y mdt05_meta.json (x0, y0 = centro del píxel SO);
        con mar, además sea.npy (True = mar, misma rejilla).
Fuente: DEM_SOURCE en la config ("ign" por defecto, "tinitaly", "swiss+tinitaly"); las fuentes están en
tools/providers/dem.py.
"""
import json

import numpy as np

import mapcfg as _M
from providers import dem as _P

WIN = _M.WIN
SOURCE = getattr(_M.C, "DEM_SOURCE", "ign")
RES, M = _P.RES, 1000.0


def main():
    x0, y0 = WIN["x0"] - M, WIN["y0"] - M
    x1, y1 = WIN["x0"] + WIN["w"] + M, WIN["y0"] + WIN["h"] + M
    if SOURCE not in _P.SOURCES:
        raise SystemExit(f"DEM_SOURCE desconocido: {SOURCE}")
    out, sea, source = _P.SOURCES[SOURCE](x0, y0, x1, y1)
    if sea is not None:
        sea = sea[::-1].copy()
    out = out[::-1].copy()                              # fila 0 = sur
    _M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(_M.DEM_NPY, out)
    has_sea = bool(sea is not None and sea.any())
    if has_sea:
        np.save(_M.DEM / "sea.npy", sea)
    _M.DEM_META.write_text(json.dumps(dict(
        crs=_M.CRS, x0=x0 + RES / 2, y0=y0 + RES / 2, res=RES, shape=list(out.shape), window=WIN,
        sea=has_sea, source=source), indent=1), encoding="utf-8")
    print(f"MDT: {out.shape}, {out.min():.0f}-{out.max():.0f} m" + (f", mar {sea.mean() * 100:.0f} %" if has_sea else ""))


if __name__ == "__main__":
    main()
