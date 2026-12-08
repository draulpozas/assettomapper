"""Building footprint sources (cadastres, WFS INSPIRE). OSM buildings are downloaded by fetch_osm.py instead;
BUILDINGS_SOURCE = "osm" / "catastro" in config.py picks which ones villages.py uses.

CATASTRO_SOURCE in config.py:
  "dgc"       Spanish Dirección General del Catastro (INSPIRE BU WFS, map CRS, zone 29/30/31 ETRS89); default.
  "araba"     foral cadastre of Álava (geo.araba.eus, CC BY 4.0; whole building with floors and height in m).
  "navarra"   Registro de la Riqueza Territorial de Navarra (inspire.navarra.es, CC BY 4.0; floors, height, use, year).
  dict(name=, url=, layer="BU:Building", credit=)   any other INSPIRE WFS 2.0 buildings service (bu-core2d) that serves the map
              CRS, without touching code.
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
PAGE = 5000                                       # maximum buildings per request in the generic INSPIRE WFS


def inspire_url(base):
    """GetFeature template (WFS 2.0) of an INSPIRE buildings service with the box and the response in the map CRS."""
    return (base + ("&" if "?" in base else "?") + "SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature&TYPENAMES={layer}"
            "&BBOX={x0},{y0},{x1},{y1},urn:ogc:def:crs:EPSG::{epsg}&SRSNAME=urn:ogc:def:crs:EPSG::{epsg}"
            f"&COUNT={PAGE}")


# known building services besides the national cadastre ("dgc"): name -> url, layer, parser, pause between cells
KNOWN = {
    "araba": dict(label="foral cadastre of Álava", url=ARABA_URL, layer="INSPIRE_BU:BU.Building", pause=0.3,
                  credit="Buildings © Diputación Foral de Álava (CC BY 4.0)"),
    "navarra": dict(label="foral cadastre of Navarre", url=inspire_url("https://inspire.navarra.es/services/BU/wfs"),
                    layer="BU:Building", pause=0.3, credit="Buildings © Gobierno de Navarra (CC BY 4.0)"),
}
DGC_CREDIT = "Buildings © Dirección General del Catastro"


def credit(source):
    """Attribution of a CATASTRO_SOURCE source (name or dict with an optional credit=)."""
    svc = resolve(source)
    if svc is None:
        return DGC_CREDIT
    return svc.get("credit") or f"Buildings: {svc['label']}"


def get(url, tries=6):
    for attempt in range(tries):
        try:
            raw = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180).read()
            enc = re.search(rb'encoding="([^"]+)"', raw[:200])
            return raw.decode(enc.group(1).decode() if enc else "utf-8", errors="replace")
        except Exception as e:                      # server overloaded: retry with growing wait
            print(f"  retry {attempt + 1}: {e}", flush=True)
            # 403: the national cadastre cuts off for too many requests; the wait has to be minutes, not seconds
            time.sleep(120 * (attempt + 1) if getattr(e, "code", None) == 403 else 5 * 2 ** attempt)
    return None


def fetch_box(layer, x0, y0, size, epsg, parse, url=URL):
    """Requests the layer in the box; if the server fails (error 500 in dense town centres), splits it in four down
    to 125 m a side."""
    xml = get(url.format(layer=layer, x0=x0, y0=y0, x1=x0 + size, y1=y0 + size, epsg=epsg), tries=2 if size > 125 else 6)
    if xml is not None:
        r = parse(xml)
        if not (url is not URL and len(r) >= PAGE and size > 125):   # full box: something may be missing, split it
            return r
        xml = None
    if size <= 125:
        raise SystemExit(f"the cadastre does not respond ({layer} {x0} {y0} {size} m)")
    h = size / 2
    print(f"  splitting {x0:.0f},{y0:.0f} ({size:.0f} m) in four", flush=True)
    out = [] if parse in (parse_parts, parse_araba, parse_inspire) else {}
    for dx in (0, h):
        for dy in (0, h):
            r = fetch_box(layer, x0 + dx, y0 + dy, h, epsg, parse, url)
            out = out + r if isinstance(out, list) else {**out, **r}
    return out


def parse_parts(xml):
    """BuildingPart: building id, floors above ground and outer rings."""
    out = []
    for m in re.finditer(r'<bu-ext2d:BuildingPart gml:id="ES\.SDGC\.BU\.([^"]+)"(.*?)</bu-ext2d:BuildingPart>', xml, re.S):
        pid, body = m.group(1), m.group(2)
        fl = re.search(r"numberOfFloorsAboveGround>(\d+)<", body)
        rings = [np.array(p.split(), float).reshape(-1, 2).round(2).tolist()
                 for p in re.findall(r"<gml:exterior>\s*<gml:LinearRing>\s*<gml:posList[^>]*>([^<]+)<", body)]
        out.append(dict(id=pid, building=pid.split("_part")[0], floors=int(fl.group(1)) if fl else None, rings=rings))
    return out


# INSPIRE CurrentUseValue -> codes of the national cadastre (villages.py); the dwelling subclasses are residential
_ARABA_USE = {"residential": "1_residential", "agriculture": "2_agriculture", "industrial": "3_industrial",
              **{u: "1_residential" for u in ("individualResidence", "collectiveResidence", "twoDwellings",
                                               "moreThanTwoDwellings", "residenceForCommunities")}}


def parse_araba(xml):
    """Foral cadastre of Álava: BU.Building with floors, height (m), use and year; same format as parse_parts
    (each building is its own part)."""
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
    """Buildings of a generic bu-core2d INSPIRE WFS (Navarre and any other): BU.Building with floors, height, use
    (CurrentUseValue) and year; same format as parse_parts (each building is its own part)."""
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
    """Building: current use (1_residential, 2_agriculture, 3_industrial, 4_x_...)."""
    return {m.group(1): m.group(2) for m in re.finditer(
        r'<bu-ext2d:Building gml:id="ES\.SDGC\.BU\.([^"]+)".*?<bu-ext2d:currentUse>([^<]+)<', xml, re.S)}


def resolve(source):
    """Service of a CATASTRO_SOURCE source (name or dict); None = national cadastre (dgc)."""
    if isinstance(source, dict):                    # INSPIRE service given in the config
        return dict(label=source.get("name", source["url"]), url=inspire_url(source["url"]),
                    layer=source.get("layer", "BU:Building"), pause=source.get("pause", 0.5),
                    credit=source.get("credit"))
    if source == "dgc":
        return None
    if source in KNOWN:
        return KNOWN[source]
    raise SystemExit(f"CATASTRO_SOURCE: unknown source '{source}' (dgc, {', '.join(KNOWN)} or dict(url=, layer=))")


def label(svc):
    return svc['label'] if svc else 'Catastro'


def pause(svc):
    return svc["pause"] if svc else 4.0              # the national one cuts off (403) if asked too fast


def fetch_cell(svc, x0, y0, epsg):
    """Building parts of the 1 km cell with SW corner (x0, y0)."""
    # 500 m boxes: with 1 km the server gives error 500 in town centres and takes long to fail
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
