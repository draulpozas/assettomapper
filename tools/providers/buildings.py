"""Building footprint sources (cadastres, WFS INSPIRE). OSM buildings are downloaded by fetch_osm.py instead;
BUILDINGS_SOURCE = "osm" / "catastro" in config.py picks which ones villages.py uses.

CATASTRO_SOURCE in config.py:
  "dgc"       Dirección General del Catastro (España, WFS INSPIRE BU, CRS del mapa, huso 29/30/31 ETRS89); default.
  "araba"     catastro foral de Álava (geo.araba.eus, CC BY 4.0; edificio entero con plantas y altura en m).
  "navarra"   Registro de la Riqueza Territorial de Navarra (inspire.navarra.es, CC BY 4.0; plantas, altura, uso, año).
  dict(name=, url=, layer="BU:Building")   cualquier otro WFS 2.0 INSPIRE de edificios (bu-core2d) que sirva el CRS
              del mapa, sin tocar el código.
Interface: resolve(source) -> service (None = "dgc"); fetch_cell(service, x0, y0, epsg) -> building parts of the
1 km cell with SW corner (x0, y0): [{id, building, floors, use, rings, [height, year]}]; pause(service) -> s to wait
between cells; label(service) -> name for the log.
To add a known service: an entry in KNOWN (url template, layer, pause; parser if it is not bu-core2d).
"""
from __future__ import annotations

import re
import time
import urllib.request

import numpy as np

URL = ("http://ovc.catastro.meh.es/INSPIRE/wfsBU.aspx?service=WFS&version=2.0.0&request=GetFeature"
       "&typeNames={layer}&bbox={x0},{y0},{x1},{y1}&SRSname=EPSG::{epsg}")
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


def resolve(source):
    """Servicio de una fuente de CATASTRO_SOURCE (nombre o dict); None = Catastro estatal (dgc)."""
    if isinstance(source, dict):                    # servicio INSPIRE dado en la config
        return dict(label=source.get("name", source["url"]), url=inspire_url(source["url"]),
                    layer=source.get("layer", "BU:Building"), pause=source.get("pause", 0.5))
    if source == "dgc":
        return None
    if source in KNOWN:
        return KNOWN[source]
    raise SystemExit(f"CATASTRO_SOURCE: fuente desconocida '{source}' (dgc, {', '.join(KNOWN)} o dict(url=, layer=))")


def label(svc):
    return svc['label'] if svc else 'Catastro'


def pause(svc):
    return svc["pause"] if svc else 4.0              # el estatal corta (403) si se le pide deprisa


def fetch_cell(svc, x0, y0, epsg):
    """Partes de edificio de la cuadrícula de 1 km con esquina SO (x0, y0)."""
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
    return parts
