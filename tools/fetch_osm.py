"""Descarga de OpenStreetMap (Overpass) los datos que usa el toolkit para la ventana del mapa activo.

Uso:  .venv\\Scripts\\python.exe tools\\fetch_osm.py [--map <id>]
Salida: maps/<id>/data/osm/osm.json        vías, ríos, usos del suelo, pueblos, cumbres y puertos (ventana + 3 km)
        maps/<id>/data/osm/boundaries.json límites de comunidad, provincia y comarca (geometría completa)
        maps/<id>/data/osm/buildings.json  edificios, iglesias y zonas residenciales (ventana + 300 m)
        y las consultas .overpassql usadas, para repetirlas a mano si hace falta.
La ventana sale de maps/<id>/config.py (WINDOW, CRS). Si un fichero ya existe no se vuelve a descargar
(bórralo para actualizarlo: los ids de way de WAY_INCLUDE pueden cambiar entre descargas).
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request

import mapcfg as M

# servidores de Overpass: se prueba el siguiente en cada reintento (el principal da a menudo 502 / 504)
URLS = ["https://overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
        "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
URL = URLS[0]
MAIN = """[out:json][timeout:240];
(
  way["highway"~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|track|service|living_street|motorway_link|trunk_link|primary_link|secondary_link|tertiary_link)$"]({b});
  way["waterway"~"^(river|stream|canal)$"]({b});
  way["natural"="water"]({b});
  way["landuse"~"^(vineyard|farmland|forest|residential|orchard|meadow)$"]({b});
  way["natural"~"^(wood|scrub|bare_rock|grassland)$"]({b});
  node["place"~"^(town|village|hamlet)$"]({b});
  node["natural"~"^(peak|saddle)$"]({b});
  node["mountain_pass"="yes"]({b});
  way["tunnel"="yes"]["highway"]({b});
);
out geom tags;
"""
BUILDINGS = """[out:json][timeout:240];
(
  way["building"]({b});
  relation["building"]({b});
  node["amenity"="place_of_worship"]({b});
  way["amenity"="place_of_worship"]({b});
  way["landuse"="residential"]({b});
);
out geom tags;
"""


def bbox(margin):
    """(sur, oeste, norte, este) en grados que cubre la ventana + margen (m)."""
    w = M.WIN
    tr = M.to_lonlat()
    xs = (w["x0"] - margin, w["x0"] + w["w"] + margin)
    ys = (w["y0"] - margin, w["y0"] + w["h"] + margin)
    pts = [tr.transform(x, y) for x in xs for y in ys]
    lon = [p[0] for p in pts]; lat = [p[1] for p in pts]
    return f"{min(lat):.4f},{min(lon):.4f},{max(lat):.4f},{max(lon):.4f}"


def fetch(query, out):
    if out.exists():
        print(f"{out.name}: ya está ({out.stat().st_size / 1e6:.1f} MB)")
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".overpassql").write_text(query, encoding="utf-8")
    data = urllib.parse.urlencode({"data": query}).encode()
    for attempt in range(8):
        try:
            req = urllib.request.Request(URLS[attempt % len(URLS)], data=data, headers={"User-Agent": "AssettoMapper-osm-tool/0.1"})
            raw = urllib.request.urlopen(req, timeout=300).read()
            d = json.loads(raw)
            break
        except Exception as e:                       # Overpass limita la carga: esperar y reintentar
            print(f"  reintento {attempt + 1}: {e}", flush=True)
            time.sleep(30 * (attempt + 1))
    else:
        raise SystemExit(f"no se pudo descargar {out.name} de Overpass")
    out.write_bytes(raw)
    print(f"{out.name}: {len(d['elements'])} elementos, {len(raw) / 1e6:.1f} MB")


def fetch_boundaries(out):
    """Límites administrativos (comunidad 4, provincia 6, comarca 7) que tocan la ventana, con geometría completa
    (hace falta el anillo entero para saber de qué lado de la frontera está cada punto)."""
    if out.exists():
        print(f"{out.name}: ya está ({out.stat().st_size / 1e6:.1f} MB)")
        return
    ids_q = f'[out:json][timeout:120];relation["boundary"="administrative"]["admin_level"~"^(4|6|7)$"]({bbox(500)});out ids tags;'
    tmp = out.with_name("boundaries_ids.json")
    fetch(ids_q, tmp)
    ids = [e["id"] for e in json.loads(tmp.read_text(encoding="utf-8"))["elements"]]
    tmp.unlink(); tmp.with_suffix(".overpassql").unlink(missing_ok=True)
    fetch("[out:json][timeout:300];(" + "".join(f"rel({i});" for i in ids) + ");out geom;", out)


def main():
    fetch(MAIN.format(b=bbox(3000)), M.OSM_REAL)
    fetch(BUILDINGS.format(b=bbox(300)), M.OSM_BUILDINGS)
    fetch_boundaries(M.DATA / "osm" / "boundaries.json")


if __name__ == "__main__":
    main()
