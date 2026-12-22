"""Cadastre buildings (INSPIRE, Spain by default) near the roads of the map: real footprints by parts with their
number of floors. OSM often lacks housing estates and many villages; the cadastre has them.

Usage:  .venv\\Scripts\\python.exe tools\\fetch_buildings.py [--map <id>]   (old name: fetch_catastro.py)
Input: maps/<id>/network.json (only the 1 km cells closer than NEAR m to some road are requested).
Output: maps/<id>/data/catastro/tiles/<bx>_<by>.json (cache per cell, can be resumed) and
        maps/<id>/data/catastro/buildings.json: [{id, use, floors, ring: [[x, y] UTM...]}]
Used by tools/villages.py (BUILDINGS_SOURCE = "catastro" in the config).
Source: CATASTRO_SOURCE, the name of a buildings source of countries/<ISO>/country.json. By default "dgc", the Spanish
Dirección General del Catastro (INSPIRE BU WFS), in the map CRS (zone 29/30/31 ETRS89). The foral
territories have their own cadastre and the national one returns nothing there: CATASTRO_SOURCE = "araba" uses the
one of the Diputación Foral de Álava (geo.araba.eus, CC BY 4.0; whole building with floors and height in m).
Optional in the config: CATASTRO_AREAS = [(x0, y0, x1, y1) UTM, ...] to request only those areas (e.g. a village)
instead of everything near the roads; with CATASTRO_NEAR_ROADS = True, those areas plus what is near the roads.
CATASTRO_SOURCE can be a list (e.g. ["araba", "dgc"] on a map that straddles Álava and La Rioja): each source returns
only its own and they are joined. A source can be given as (source, "OSM boundary name") to request it only in the
cells that touch that boundary (data/osm/boundaries.json), e.g. ("dgc", "La Rioja"): fewer requests to the national
cadastre, which cuts you off with 403 if asked too much.
On a map that crosses a border with DEM_SOURCE or ORTHO = "auto", a cadastre is only asked for the cells of its country.
Navarre: CATASTRO_SOURCE = "navarra" (Registro de la Riqueza Territorial, inspire.navarra.es, CC BY 4.0 «Servicio
proporcionado por el Gobierno de Navarra»; whole building with floors, height, use and year).
Any other INSPIRE buildings service (BU, bu-core2d schema: another region, another country) without touching code:
CATASTRO_SOURCE = dict(name="bizkaia", url="https://.../wfs", layer="bu:Building") (WFS 2.0 serving the map CRS).
The download and the parsing of each type of service are in tools/providers/buildings.py.
"""
from __future__ import annotations

import json
import time

import numpy as np
from scipy.spatial import cKDTree

import countries
import mapcfg as M
import sources_union
from providers import buildings as _P

NEAR = float(getattr(M.C, "BUILDINGS_MAX_DIST", 200.0)) + 50.0   # m: cells with some road at this distance
OUT = M.DATA / "catastro"


def main():
    W = M.WIN
    epsg = M.CRS.split(":")[-1]
    pts = np.vstack([np.array(s["pts"]) for s in M.network()["strokes"]])
    tree = cKDTree(pts)
    (OUT / "tiles").mkdir(parents=True, exist_ok=True)
    nbx, nby = int(-(-W["w"] // 1000)), int(-(-W["h"] // 1000))
    todo = []
    for by in range(nby):
        for bx in range(nbx):
            # distance from the cell to the nearest road (cell sampled every 100 m)
            g = np.stack(np.meshgrid(np.arange(bx * 1000, bx * 1000 + 1001, 100.0),
                                     np.arange(by * 1000, by * 1000 + 1001, 100.0)), -1).reshape(-1, 2)
            if tree.query(g)[0].min() < NEAR:
                todo.append((bx, by))
    areas = getattr(M.C, "CATASTRO_AREAS", None)
    if areas:                                       # the cells that touch the requested areas
        in_areas = [(bx, by) for by in range(nby) for bx in range(nbx)
                    if any(W["x0"] + bx * 1000 < a[2] and W["x0"] + bx * 1000 + 1000 > a[0] and
                           W["y0"] + by * 1000 < a[3] and W["y0"] + by * 1000 + 1000 > a[1] for a in areas)]
        todo = sorted(set(todo) | set(in_areas)) if getattr(M.C, "CATASTRO_NEAR_ROADS", False) else in_areas
    src = getattr(M.C, "CATASTRO_SOURCE", "dgc")
    sources = list(src) if isinstance(src, list) else [src]
    multi = isinstance(src, list)
    seen, allp = set(), []
    for source in sources:
        cells = todo
        if isinstance(source, tuple):               # (source, boundary): only the cells that touch that boundary
            source, region = source
            cells = [c for c in todo if _touches(region, c)]
        name = source.get("name", "inspire") if isinstance(source, dict) else source
        if isinstance(source, str) and any(sources_union.is_auto(k) for k in ("elevation", "orthophoto")):
            cells = [c for c in cells if _at_home(source, c)]
        tiles = fetch_source(source, cells, epsg, (OUT / "tiles" / name) if multi else (OUT / "tiles"))
        for f in tiles:
            for p in json.loads(f.read_text(encoding="utf-8")):
                if p["id"] not in seen:             # a part that falls in two cells comes twice
                    seen.add(p["id"]); allp.append(p)
    (OUT / "buildings.json").write_text(json.dumps(allp), encoding="utf-8")
    print(f"buildings.json: {len(allp)} parts of {len({p['building'] for p in allp})} buildings")


_REGIONS = None


def _touches(region, cell):
    """Does the 1 km cell (bx, by) touch the OSM administrative boundary called region?"""
    global _REGIONS
    from matplotlib.path import Path as MPath
    if _REGIONS is None:
        import border_map
        _REGIONS = border_map.load_regions()
    rings = [r for name, _lvl, rr in _REGIONS.values() if name == region for r in rr]
    if not rings:
        raise SystemExit(f"CATASTRO_SOURCE: no boundary '{region}' in data/osm/boundaries.json")
    bx, by = cell
    g = np.stack(np.meshgrid(np.arange(bx * 1000, bx * 1000 + 1001, 100.0),
                             np.arange(by * 1000, by * 1000 + 1001, 100.0)), -1).reshape(-1, 2)
    return any(MPath(r).contains_points(g).any() for r in rings)


def _at_home(source, cell):
    """Is some of the 1 km cell in the country whose cadastre this is? (Also if its country is not known.)"""
    names, grid = sources_union.country_cells(cell[0] * 1000.0, cell[1] * 1000.0, 50.0, 20, 20)
    return any(not c or source in countries.sources_of(c, "buildings") for c in (names[i] for i in np.unique(grid)))


def fetch_source(source, todo, epsg, tdir):
    """Requests the cells of a source (cache per cell in tdir) and returns the list of files."""
    W = M.WIN
    svc = _P.resolve(source)
    tdir.mkdir(parents=True, exist_ok=True)
    print(f"1 km cells to request: {len(todo)} ({svc['label']})")
    for k, (bx, by) in enumerate(todo):
        f = tdir / f"{bx}_{by}.json"
        if f.exists():
            continue
        x0, y0 = W["x0"] + bx * 1000, W["y0"] + by * 1000
        parts = _P.fetch_cell(svc, x0, y0, epsg)
        f.write_text(json.dumps(parts), encoding="utf-8")
        print(f"{tdir.name} {k + 1}/{len(todo)} {bx}_{by}: {len(parts)} parts", flush=True)
        time.sleep(svc["pause"])           # a cadastre cuts off (403) who asks too fast
    return [tdir / f"{bx}_{by}.json" for bx, by in todo]


if __name__ == "__main__":
    main()
