"""Edificios del Catastro (INSPIRE, España) cerca de las carreteras del mapa: huellas reales por partes con su
número de plantas. OSM suele no tener las urbanizaciones ni muchos pueblos; el Catastro sí.

Uso:  .venv\\Scripts\\python.exe tools\\fetch_catastro.py [--map <id>]
Entrada: maps/<id>/network.json (solo se piden las cuadrículas de 1 km a menos de NEAR m de alguna vía).
Salida: maps/<id>/data/catastro/tiles/<bx>_<by>.json (caché por cuadrícula, se puede reanudar) y
        maps/<id>/data/catastro/buildings.json: [{id, use, floors, ring: [[x, y] UTM...]}]
Lo usa tools/villages.py (BUILDINGS_SOURCE = "catastro" en la config).
Fuente: Dirección General del Catastro (WFS INSPIRE BU), CRS del mapa (huso 29/30/31 ETRS89). Los territorios
forales tienen catastro propio y el estatal no devuelve nada allí: CATASTRO_SOURCE = "araba" usa el de la
Diputación Foral de Álava (geo.araba.eus, CC BY 4.0; edificio entero con plantas y altura en m).
Opcional en la config: CATASTRO_AREAS = [(x0, y0, x1, y1) UTM, ...] para pedir solo esas zonas (p. ej. un pueblo)
en vez de todo lo cercano a las vías; con CATASTRO_NEAR_ROADS = True, esas zonas además de lo cercano a las vías.
CATASTRO_SOURCE puede ser una lista (p. ej. ["araba", "dgc"] en un mapa a caballo entre Álava y La Rioja): cada
fuente devuelve solo lo suyo y se juntan. Una fuente puede ir como (fuente, "nombre de límite de OSM") para pedirla solo
en las cuadrículas que tocan ese límite (data/osm/boundaries.json), p. ej. ("dgc", "La Rioja"): menos peticiones al
Catastro estatal, que corta con 403 si se le pide mucho.
Navarra: CATASTRO_SOURCE = "navarra" (Registro de la Riqueza Territorial, inspire.navarra.es, CC BY 4.0 «Servicio
proporcionado por el Gobierno de Navarra»; edificio entero con plantas, altura, uso y año).
Cualquier otro servicio INSPIRE de edificios (BU, esquema bu-core2d: otra comunidad, otro país) sin tocar el código:
CATASTRO_SOURCE = dict(name="bizkaia", url="https://.../wfs", layer="bu:Building") (WFS 2.0 que sirva el CRS del mapa).
Las fuentes (descarga y lectura de cada servicio) están en tools/providers/buildings.py.
"""
from __future__ import annotations

import json
import time

import numpy as np
from scipy.spatial import cKDTree

import mapcfg as M
from providers import buildings as _P

NEAR = float(getattr(M.C, "BUILDINGS_MAX_DIST", 200.0)) + 50.0   # m: cuadrículas con alguna vía a esta distancia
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
            # distancia de la cuadrícula a la vía más cercana (muestreo de la cuadrícula cada 100 m)
            g = np.stack(np.meshgrid(np.arange(bx * 1000, bx * 1000 + 1001, 100.0),
                                     np.arange(by * 1000, by * 1000 + 1001, 100.0)), -1).reshape(-1, 2)
            if tree.query(g)[0].min() < NEAR:
                todo.append((bx, by))
    areas = getattr(M.C, "CATASTRO_AREAS", None)
    if areas:                                       # las cuadrículas que tocan las zonas pedidas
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
        if isinstance(source, tuple):               # (fuente, límite): solo las cuadrículas que tocan ese límite
            source, region = source
            cells = [c for c in todo if _touches(region, c)]
        name = source.get("name", "inspire") if isinstance(source, dict) else source
        tiles = fetch_source(source, cells, epsg, (OUT / "tiles" / name) if multi else (OUT / "tiles"))
        for f in tiles:
            for p in json.loads(f.read_text(encoding="utf-8")):
                if p["id"] not in seen:             # una parte que cae en dos cuadrículas viene repetida
                    seen.add(p["id"]); allp.append(p)
    (OUT / "buildings.json").write_text(json.dumps(allp), encoding="utf-8")
    print(f"buildings.json: {len(allp)} partes de {len({p['building'] for p in allp})} edificios")


_REGIONS = None


def _touches(region, cell):
    """¿La cuadrícula de 1 km (bx, by) toca el límite administrativo de OSM llamado region?"""
    global _REGIONS
    from matplotlib.path import Path as MPath
    if _REGIONS is None:
        import border_map
        _REGIONS = border_map.load_regions()
    rings = [r for name, _lvl, rr in _REGIONS.values() if name == region for r in rr]
    if not rings:
        raise SystemExit(f"CATASTRO_SOURCE: no hay límite '{region}' en data/osm/boundaries.json")
    bx, by = cell
    g = np.stack(np.meshgrid(np.arange(bx * 1000, bx * 1000 + 1001, 100.0),
                             np.arange(by * 1000, by * 1000 + 1001, 100.0)), -1).reshape(-1, 2)
    return any(MPath(r).contains_points(g).any() for r in rings)


def fetch_source(source, todo, epsg, tdir):
    """Pide las cuadrículas de una fuente (caché por cuadrícula en tdir) y devuelve la lista de ficheros."""
    W = M.WIN
    svc = _P.resolve(source)
    tdir.mkdir(parents=True, exist_ok=True)
    print(f"cuadrículas de 1 km a pedir: {len(todo)} ({_P.label(svc)})")
    for k, (bx, by) in enumerate(todo):
        f = tdir / f"{bx}_{by}.json"
        if f.exists():
            continue
        x0, y0 = W["x0"] + bx * 1000, W["y0"] + by * 1000
        parts = _P.fetch_cell(svc, x0, y0, epsg)
        f.write_text(json.dumps(parts), encoding="utf-8")
        print(f"{tdir.name} {k + 1}/{len(todo)} {bx}_{by}: {len(parts)} partes", flush=True)
        time.sleep(_P.pause(svc))
    return [tdir / f"{bx}_{by}.json" for bx, by in todo]


if __name__ == "__main__":
    main()
