"""Addresses of the requests to the services of countries/<ISO>/country.json (sources).

The url of a source is the address of its service, and the standard request of its type is added here; or, for a service
that needs another one, the whole request, with {x0} {y0} {x1} {y1} (and {w} {h}, pixels). In url, layer and label,
{epsg} is the code of the map's CRS and, in crs too, {zone} its UTM zone.
Every function returns a template to be filled with .format(x0=, y0=, x1=, y1=, ...).
"""
from __future__ import annotations


def fill(text, crs):
    """The text with {epsg} and {zone} of the CRS of the map."""
    epsg = crs.split(":")[-1]
    if "{zone}" in text:
        if not (len(epsg) == 5 and epsg[:3] in ("258", "326")):
            raise SystemExit(f"a source of this map is served by UTM zones ({text}), and {crs} is not UTM ETRS89 or WGS 84")
        text = text.replace("{zone}", epsg[3:])
    return text.replace("{epsg}", epsg)


def _add(url, query):
    return url + ("&" if "?" in url else "?") + query


def crs_of(src, crs):
    """CRS in which the service is asked: its own, or that of the map."""
    return fill(src.get("crs") or crs, crs)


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
