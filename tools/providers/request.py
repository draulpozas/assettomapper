"""Addresses of the requests to the services of countries/<ISO>/country.json (sources).

The url of a source is the address of its service, and the standard request of its type is added here; or, for a service
that needs another one, the whole request, with {x0} {y0} {x1} {y1} (and {w} {h}, pixels). In url, layer and label,
{epsg} is the code of the CRS of the request and, in crs too, {zone} its UTM zone. place() says which CRS that is: the one of
the map wherever the service has it.
Every other function returns a template to be filled with .format(x0=, y0=, x1=, y1=, ...).
"""
from __future__ import annotations

import functools

ZONE_REACH = 3.5            # degrees from the central meridian (the zone has 3) where a service by zones still answers


def utm(crs):
    """UTM zone (31) of a CRS ETRS89 or WGS 84 north, or None."""
    epsg = crs.split(":")[-1]
    return int(epsg[3:]) if len(epsg) == 5 and epsg[:3] in ("258", "326") else None


@functools.lru_cache(maxsize=None)
def transformer(a, b):
    from pyproj import Transformer
    return Transformer.from_crs(a, b, always_xy=True)


def same_grid(a, b, x, y):
    """Are the coordinates of the CRS b those of a at x, y? (ETRS89 and WGS 84 UTM: the same within a millimetre.)"""
    if a == b:
        return True
    u, v = transformer(a, b).transform(x, y)
    return max(abs(u - x), abs(v - y)) < 0.01


def place(src, crs, x, y):
    """(source with the CRS to ask in, that CRS) for a place, x and y in the CRS of the map, crs. It is the one of the map if the
    service has it there; if not, the one of the UTM zone of the place; and if not, the only or first one that it has."""
    has = src.get("crs")
    if has is None or has == crs:
        return src, crs
    lon = transformer(crs, "EPSG:4326").transform(x, y)[0]
    here = int((lon + 180) // 6) + 1
    own = utm(crs)
    near = own if own and abs(lon - (own * 6 - 183)) <= ZONE_REACH else here         # zone to ask a service by zones in
    codes = [c.replace("{zone}", f"{near:02d}") for c in ([has] if isinstance(has, str) else has)]
    for good in (lambda c: c == crs, lambda c: own is not None and utm(c) == own, lambda c: utm(c) == here, lambda c: True):
        c = next((c for c in codes if good(c)), None)
        if c:
            break
    # {epsg} stays that of the map where the coordinates are the same
    return dict(src, crs=c), crs if same_grid(crs, c, x, y) else c


def fill(text, crs):
    """The text with {epsg} and {zone} of a CRS."""
    epsg = crs.split(":")[-1]
    if "{zone}" in text:
        if not (len(epsg) == 5 and epsg[:3] in ("258", "326")):
            raise SystemExit(f"a source of this map is served by UTM zones ({text}), and {crs} is not UTM ETRS89 or WGS 84")
        text = text.replace("{zone}", epsg[3:])
    return text.replace("{epsg}", epsg)


def _add(url, query):
    return url + ("&" if "?" in url else "?") + query


def crs_of(src, crs):
    """CRS in which the service is asked: its own (the first one of a list without crs), or crs."""
    own = src.get("crs") or crs
    if not isinstance(own, str):
        own = crs if crs in own else own[0]
    return fill(own, crs)


def coverage(src, crs):
    """GetCoverage of a WCS 2.0.1 as GeoTIFF."""
    url = src["url"] if "{x0}" in src["url"] else _add(
        src["url"], "SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage&COVERAGEID=" + src["layer"]
        + "&SUBSET=x({x0},{x1})&SUBSET=y({y0},{y1})&FORMAT=image/tiff")
    return fill(url, crs)


def getmap(src, crs, image="image/jpeg", size=("{n}", "{n}")):
    """GetMap of a WMS. With WMS 1.3.0 and a projected CRS the BBOX goes x, y."""
    version = src.get("version", "1.3.0")
    url = src["url"].replace("{w}", size[0]).replace("{h}", size[1]) if "{x0}" in src["url"] else _add(
        src["url"], f"SERVICE=WMS&VERSION={version}&REQUEST=GetMap&LAYERS={src['layer']}&STYLES=&"
        + ("CRS=" if version >= "1.3" else "SRS=") + crs_of(src, crs)
        + "&BBOX={x0},{y0},{x1},{y1}&WIDTH=" + size[0] + "&HEIGHT=" + size[1] + "&FORMAT=" + image)
    return fill(url, crs)


def features(src, count):
    """GetFeature of an INSPIRE buildings service (WFS 2.0) with the box and the answer in the map's CRS."""
    return src["url"] if "{x0}" in src["url"] else _add(
        src["url"], "SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature&TYPENAMES={layer}"
        "&BBOX={x0},{y0},{x1},{y1},urn:ogc:def:crs:EPSG::{epsg}&SRSNAME=urn:ogc:def:crs:EPSG::{epsg}" + f"&COUNT={count}")
