"""Descarga de OpenStreetMap (Overpass) los datos que usa el toolkit para la ventana del mapa activo.

Uso:  .venv\\Scripts\\python.exe tools\\fetch_osm.py [--map <id>]
Salida: maps/<id>/data/osm/osm.json        vías, ríos, usos del suelo, pueblos, cumbres y puertos (ventana + 3 km)
        maps/<id>/data/osm/boundaries.json límites de comunidad, provincia y comarca (geometría completa)
        maps/<id>/data/osm/buildings.json  edificios, iglesias y zonas residenciales (ventana + 300 m)
        y las consultas .overpassql usadas, para repetirlas a mano si hace falta.
La ventana sale de maps/<id>/config.py (WINDOW, CRS). Si un fichero ya existe no se vuelve a descargar
(bórralo para actualizarlo: los ids de way de WAY_INCLUDE pueden cambiar entre descargas).
Download provider: tools/providers/osm.py (Overpass servers: OVERPASS_URLS in the config).
"""
from __future__ import annotations

import json

import mapcfg as M
from providers.osm import bbox, fetch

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
