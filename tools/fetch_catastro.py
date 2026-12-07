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
"""
from __future__ import annotations

import json
import re
import time
import urllib.request

import numpy as np
from scipy.spatial import cKDTree

import mapcfg as M

URL = ("http://ovc.catastro.meh.es/INSPIRE/wfsBU.aspx?service=WFS&version=2.0.0&request=GetFeature"
       "&typeNames={layer}&bbox={x0},{y0},{x1},{y1}&SRSname=EPSG::{epsg}")
NEAR = float(getattr(M.C, "BUILDINGS_MAX_DIST", 200.0)) + 50.0   # m: cuadrículas con alguna vía a esta distancia
OUT = M.DATA / "catastro"
UA = {"User-Agent": "AssettoMapper-buildings-tool/0.1"}
ARABA_URL = ("https://geo.araba.eus/WFS_INSPIRE_BU?SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature"
             "&TYPENAMES={layer}&BBOX={x0},{y0},{x1},{y1},urn:ogc:def:crs:EPSG::{epsg}&COUNT=20000")
PAGE = 5000                                       # máximo de edificios por petición en los WFS INSPIRE genéricos


def inspire_url(base):
    """Plantilla GetFeature (WFS 2.0) de un servicio INSPIRE de edificios con la caja y la respuesta en el CRS del mapa."""
    return (base + ("&" if "?" in base else "?") + "SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature&TYPENAMES={layer}"
            "&BBOX={x0},{y0},{x1},{y1},urn:ogc:def:crs:EPSG::{epsg}&SRSNAME=urn:ogc:def:crs:EPSG::{epsg}"
            f"&COUNT={PAGE}")


# servicios de edificios conocidos además del Catastro estatal ("dgc"): nombre -> url, capa, lector, pausa entre cuadrículas
KNOWN = {
    "araba": dict(label="catastro foral de Álava", url=ARABA_URL, layer="INSPIRE_BU:BU.Building", pause=0.3),
    "navarra": dict(label="catastro foral de Navarra", url=inspire_url("https://inspire.navarra.es/services/BU/wfs"),
                    layer="BU:Building", pause=0.3),
}


def get(url, tries=6):
    for attempt in range(tries):
        try:
            raw = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180).read()
            enc = re.search(rb'encoding="([^"]+)"', raw[:200])
            return raw.decode(enc.group(1).decode() if enc else "utf-8", errors="replace")
        except Exception as e:                      # servidor saturado: reintento con espera creciente
            print(f"  reintento {attempt + 1}: {e}", flush=True)
            # 403: el Catastro estatal corta por exceso de peticiones; hay que esperar minutos, no segundos
            time.sleep(120 * (attempt + 1) if getattr(e, "code", None) == 403 else 5 * 2 ** attempt)
    return None


def fetch_box(layer, x0, y0, size, epsg, parse, url=URL):
    """Pide la capa en la caja; si el servidor falla (error 500 con cascos urbanos densos), la parte en cuatro
    hasta 125 m de lado."""
    xml = get(url.format(layer=layer, x0=x0, y0=y0, x1=x0 + size, y1=y0 + size, epsg=epsg), tries=2 if size > 125 else 6)
    if xml is not None:
        r = parse(xml)
        if not (url is not URL and len(r) >= PAGE and size > 125):   # caja llena: puede faltar algo, se parte
            return r
        xml = None
    if size <= 125:
        raise SystemExit(f"el Catastro no responde ({layer} {x0} {y0} {size} m)")
    h = size / 2
    print(f"  partiendo {x0:.0f},{y0:.0f} ({size:.0f} m) en cuatro", flush=True)
    out = [] if parse in (parse_parts, parse_araba, parse_inspire) else {}
    for dx in (0, h):
        for dy in (0, h):
            r = fetch_box(layer, x0 + dx, y0 + dy, h, epsg, parse, url)
            out = out + r if isinstance(out, list) else {**out, **r}
    return out


def parse_parts(xml):
    """BuildingPart: id del edificio, plantas sobre rasante y anillos exteriores."""
    out = []
    for m in re.finditer(r'<bu-ext2d:BuildingPart gml:id="ES\.SDGC\.BU\.([^"]+)"(.*?)</bu-ext2d:BuildingPart>', xml, re.S):
        pid, body = m.group(1), m.group(2)
        fl = re.search(r"numberOfFloorsAboveGround>(\d+)<", body)
        rings = [np.array(p.split(), float).reshape(-1, 2).round(2).tolist()
                 for p in re.findall(r"<gml:exterior>\s*<gml:LinearRing>\s*<gml:posList[^>]*>([^<]+)<", body)]
        out.append(dict(id=pid, building=pid.split("_part")[0], floors=int(fl.group(1)) if fl else None, rings=rings))
    return out


# CurrentUseValue de INSPIRE -> códigos del Catastro estatal (villages.py); las subclases de vivienda son residencial
_ARABA_USE = {"residential": "1_residential", "agriculture": "2_agriculture", "industrial": "3_industrial",
              **{u: "1_residential" for u in ("individualResidence", "collectiveResidence", "twoDwellings",
                                               "moreThanTwoDwellings", "residenceForCommunities")}}


def parse_araba(xml):
    """Catastro foral de Álava: BU.Building con plantas, altura (m), uso y año; mismo formato que parse_parts
    (cada edificio es su propia parte)."""
    out = []
    for m in re.finditer(r'<INSPIRE_BU:BU\.Building gml:id="BU\.Building\.ES\.AFA\.BU\.([^"]+)"(.*?)</INSPIRE_BU:BU\.Building>',
                         xml, re.S):
        bid, body = m.group(1), m.group(2)
        def tag(name):
            t = re.search(rf"<INSPIRE_BU:{name}>([^<]+)<", body)
            return t.group(1) if t else None
        fl, hg, use, year = tag("numberOfFloorsAboveGround"), tag("heightAboveGround"), tag("currentUse"), tag("dateOfConstruction")
        rings = [np.array(p.split(), float).reshape(-1, 2).round(2).tolist()
                 for p in re.findall(r"<gml:exterior>\s*<gml:LinearRing>\s*<gml:posList[^>]*>([^<]+)<", body)]
        out.append(dict(id=bid, building=bid, floors=int(fl) if fl else None, height=float(hg) if hg else None,
                        use=_ARABA_USE.get(use or "", use or ""), year=int(year[:4]) if year else None, rings=rings))
    return out


def parse_inspire(xml):
    """Edificios de un WFS INSPIRE bu-core2d genérico (Navarra y cualquier otro): BU.Building con plantas, altura,
    uso (CurrentUseValue) y año; mismo formato que parse_parts (cada edificio es su propia parte)."""
    out = []
    for m in re.finditer(r'<(\w+):Building gml:id="([^"]+)"(.*?)</\1:Building>', xml, re.S):
        bid, body = m.group(2), m.group(3)
        fl = re.search(r":numberOfFloorsAboveGround>(\d+)<", body)
        hg = re.search(r":heightAboveGround>.*?:value[^>]*>([\d.]+)<", body, re.S)
        use = re.search(r':currentUse xlink:href="[^"]*/([^/"]+)"', body)
        year = re.search(r":dateOfConstruction>.*?>(\d{4})-", body, re.S)
        rings = [np.array(q.split(), float).reshape(-1, 2).round(2).tolist()
                 for q in re.findall(r"<gml:exterior>\s*<gml:LinearRing>\s*<gml:posList[^>]*>([^<]+)<", body)]
        u = use.group(1) if use else ""
        out.append(dict(id=bid, building=bid, floors=int(fl.group(1)) if fl else None,
                        height=float(hg.group(1)) if hg else None, use=_ARABA_USE.get(u, u),
                        year=int(year.group(1)) if year else None, rings=rings))
    return out


def parse_uses(xml):
    """Building: uso actual (1_residential, 2_agriculture, 3_industrial, 4_x_...)."""
    return {m.group(1): m.group(2) for m in re.finditer(
        r'<bu-ext2d:Building gml:id="ES\.SDGC\.BU\.([^"]+)".*?<bu-ext2d:currentUse>([^<]+)<', xml, re.S)}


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
    if isinstance(source, dict):                    # servicio INSPIRE dado en la config
        svc = dict(label=source.get("name", source["url"]), url=inspire_url(source["url"]),
                   layer=source.get("layer", "BU:Building"), pause=source.get("pause", 0.5))
    elif source == "dgc":
        svc = None
    elif source in KNOWN:
        svc = KNOWN[source]
    else:
        raise SystemExit(f"CATASTRO_SOURCE: fuente desconocida '{source}' (dgc, {', '.join(KNOWN)} o dict(url=, layer=))")
    tdir.mkdir(parents=True, exist_ok=True)
    print(f"cuadrículas de 1 km a pedir: {len(todo)} ({svc['label'] if svc else 'Catastro'})")
    for k, (bx, by) in enumerate(todo):
        f = tdir / f"{bx}_{by}.json"
        if f.exists():
            continue
        x0, y0 = W["x0"] + bx * 1000, W["y0"] + by * 1000
        # cajas de 500 m: con 1 km el servidor da error 500 en los cascos urbanos y tarda en fallar
        parts, uses = [], {}
        for dx in (0, 500):
            for dy in (0, 500):
                if svc:
                    parts += fetch_box(svc["layer"], x0 + dx, y0 + dy, 500.0, epsg,
                                       parse_araba if svc["url"] is ARABA_URL else parse_inspire, svc["url"])
                    continue
                pp = fetch_box("BU:BuildingPart", x0 + dx, y0 + dy, 500.0, epsg, parse_parts)
                parts += pp
                if pp:
                    uses.update(fetch_box("BU:Building", x0 + dx, y0 + dy, 500.0, epsg, parse_uses))
        for p in parts:
            p["use"] = p.get("use") or uses.get(p["building"], "")
        f.write_text(json.dumps(parts), encoding="utf-8")
        print(f"{tdir.name} {k + 1}/{len(todo)} {bx}_{by}: {len(parts)} partes", flush=True)
        time.sleep(svc["pause"] if svc else 4.0)              # el estatal corta (403) si se le pide deprisa
    return [tdir / f"{bx}_{by}.json" for bx, by in todo]


if __name__ == "__main__":
    main()
