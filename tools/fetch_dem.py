"""Downloads the DEM of the window + 1 km margin, on a 5 m grid.

Usage:  .venv\\Scripts\\python.exe tools\\fetch_dem.py [--map <id>]   (old name: fetch_mdt05.py)
Output: maps/<id>/data/dem/mdt05.npy (row 0 = south) and mdt05_meta.json (x0, y0 = centre of the SW pixel);
        with sea, also sea.npy (True = sea, same grid); if the source lacks data somewhere, gaps.npy (True = the height is
        that of the neighbour; coverage.py warns if a road goes there); with a model of the world, coarse.npy (how much
        more the grade line of the roads is smoothed on each cell: `smooth` of its source).
Source: DEM_SOURCE in the config: the name of an elevation source of countries/<ISO>/country.json ("ign" by default), or a
dict with its fields; or "auto", the one of each country on its side of the border (where no country has one, that of
countries/_world). The download of each type of service is in tools/providers/dem.py.
"""
import json

import numpy as np

import countries
import coverage
import mapcfg as _M
import sources_union
from providers import dem as _P
from providers import worlddem

WIN = _M.WIN
SOURCE = getattr(_M.C, "DEM_SOURCE", "ign")
RES, M = _P.RES, 1000.0


def main():
    x0, y0 = WIN["x0"] - M, WIN["y0"] - M
    x1, y1 = WIN["x0"] + WIN["w"] + M, WIN["y0"] + WIN["h"] + M
    more = {}
    if sources_union.is_auto("elevation"):
        out, sea, source, names, gaps = _P.union(x0, y0, x1, y1)
        more = dict(sources=names, border=sources_union.border_kind())
    else:
        out, sea, source = _P.fetch(countries.source("elevation", SOURCE), x0, y0, x1, y1)
        gaps = _P.GAPS
    parts = _P.PARTS
    if parts:                                           # what each model of the world gave, for the credits and the grade lines
        more["used"] = {p.name: round(float(p.mask.mean()), 4) for p in parts if p.mask.any()}
        more["credits"] = {p.name: worlddem.credit_of(p.src, _M.CRS, x0, y0, x1, y1) for p in parts if p.mask.any()}
        print("relief from: " + ", ".join(f"{p.src['label']} {p.mask.mean() * 100:.1f} %" for p in parts if p.mask.any()))
    if sea is not None:
        sea = sea[::-1].copy()
    out = out[::-1].copy()                              # row 0 = south
    _M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(_M.DEM_NPY, out)
    has_sea = bool(sea is not None and sea.any())
    if has_sea:
        np.save(_M.DEM / "sea.npy", sea)
    if gaps is not None and gaps.any():
        np.save(_M.DEM / "gaps.npy", gaps[::-1])
    else:
        (_M.DEM / "gaps.npy").unlink(missing_ok=True)
    coarse = np.ones(out.shape, np.float32)
    for p in parts:
        coarse[p.mask[::-1]] = p.src["smooth"]
    if (coarse > 1).any():
        np.save(_M.DEM / "coarse.npy", coarse)
    else:
        (_M.DEM / "coarse.npy").unlink(missing_ok=True)
    _M.DEM_META.write_text(json.dumps(dict(
        crs=_M.CRS, x0=x0 + RES / 2, y0=y0 + RES / 2, res=RES, shape=list(out.shape), window=WIN,
        sea=has_sea, source=source, **more), indent=1), encoding="utf-8")
    print(f"DEM: {out.shape}, {out.min():.0f}-{out.max():.0f} m" + (f", sea {sea.mean() * 100:.0f} %" if has_sea else ""))
    if _M.NETWORK.exists():
        coverage.report_relief()


if __name__ == "__main__":
    main()
