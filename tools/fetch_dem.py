"""Downloads the DEM of the window + 1 km margin, on a 5 m grid.

Usage:  .venv\\Scripts\\python.exe tools\\fetch_dem.py [--map <id>]   (old name: fetch_mdt05.py)
Output: maps/<id>/data/dem/mdt05.npy (row 0 = south) and mdt05_meta.json (x0, y0 = centre of the SW pixel);
        with sea, also sea.npy (True = sea, same grid).
Source: DEM_SOURCE in the config ("ign" by default, "tinitaly", "swiss+tinitaly"); the sources are in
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
        raise SystemExit(f"unknown DEM_SOURCE: {SOURCE}")
    out, sea, source = _P.SOURCES[SOURCE](x0, y0, x1, y1)
    if sea is not None:
        sea = sea[::-1].copy()
    out = out[::-1].copy()                              # row 0 = south
    _M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(_M.DEM_NPY, out)
    has_sea = bool(sea is not None and sea.any())
    if has_sea:
        np.save(_M.DEM / "sea.npy", sea)
    _M.DEM_META.write_text(json.dumps(dict(
        crs=_M.CRS, x0=x0 + RES / 2, y0=y0 + RES / 2, res=RES, shape=list(out.shape), window=WIN,
        sea=has_sea, source=source), indent=1), encoding="utf-8")
    print(f"DEM: {out.shape}, {out.min():.0f}-{out.max():.0f} m" + (f", sea {sea.mean() * 100:.0f} %" if has_sea else ""))


if __name__ == "__main__":
    main()
