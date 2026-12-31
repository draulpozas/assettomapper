"""Data providers: one module per kind of data, each with the types of service it knows how to download. The services
themselves are data: `sources` in countries/<ISO>/country.json (fields: countries/README.md).

Every provider writes exactly the files the mapper already reads (same format, same paths under maps/<id>/data/),
so the rest of the pipeline does not know or care where the data came from. The source is chosen in the map's
config.py, as before:

    module      config option                 types of service                            written by
    osm         OVERPASS_URLS (servers)       Overpass API (roads, land use, places,       tools/fetch_osm.py
                                              boundaries, buildings)
    dem         DEM_SOURCE                    WCS, WMS, STAC catalogue of swisstopo;       tools/fetch_dem.py
                                              tiles and GeoTIFF of the whole world
                                              (worlddem.py)
    ortho       ORTHO                         WMS, several by zone (where="swiss" / OSM    tools/fetch_ortho.py
                                              boundary name)
    buildings   CATASTRO_SOURCE               INSPIRE WFS, those of the DGC and Álava      tools/fetch_buildings.py
                (BUILDINGS_SOURCE picks OSM
                 or cadastre in villages.py)

The option names a source of any country (countries.source()), or is a dict with the fields of one. request.py writes the
addresses. DEM_SOURCE and ORTHO can also be "auto": each country's own on its side of the border (tools/sources_union.py; the
joining is in dem.union() and ortho_union.py).

Interface of each module:
    dem         fetch(source, x0, y0, x1, y1) -> (grid, sea, label): grid at RES m, row 0 = north, in the map CRS;
                sea = bool mask of sea pixels (row 0 = north) or None; label = text stored in mdt05_meta.json.
    ortho       block(x0, y0, n) -> JPEG bytes of the 1 km block with SW corner (x0, y0) at n x n px.
    buildings   resolve(source) -> service; fetch_cell(service, x0, y0, epsg) -> list of building parts
                [{id, building, floors, use, rings, ...}] of the 1 km cell with SW corner (x0, y0).
    osm         fetch(query, out) -> downloads an Overpass QL query into a JSON file (skipped if it exists).
A new source of a known type is only data. A new type is a function of the matching module and its name in
countries.SOURCES.

credits() is the default data attribution of the map (track description, reference map): OpenStreetMap plus the
sources the config uses. DATA_CREDITS in the config replaces it whole.
"""
from __future__ import annotations


def credits(sep="; "):
    """OpenStreetMap + DEM_SOURCE + ORTHO (+ CATASTRO_SOURCE when BUILDINGS_SOURCE = "catastro"), or DATA_CREDITS."""
    import mapcfg as M
    own = getattr(M.C, "DATA_CREDITS", None)
    if own:
        return own
    import countries
    from providers import ortho, osm
    relief = getattr(M.C, "DEM_SOURCE", "ign")
    if relief == "auto":
        import sources_union
        names = sources_union.used("elevation")
    else:
        names = [relief]
    # what the relief on disk was really made of, for the models of the world (fetch_dem.py); a source that is a dict has no name
    made = {}
    if M.DEM_META.exists():
        import json
        made = json.loads(M.DEM_META.read_text(encoding="utf-8")).get("credits", {})
    relief = []
    for n in names:
        src = countries.source("elevation", n)
        relief.append(made.get(n, src["credit"]) if isinstance(n, str) else src["credit"])
        while made and src["fallback"]:                        # and those that filled its holes
            if src["fallback"] in made:
                relief.append(made[src["fallback"]])
            src = countries.source("elevation", src["fallback"])
    relief = " and ".join(dict.fromkeys(relief))
    parts = [osm.CREDIT, relief, ortho.credit()]
    if getattr(M.C, "BUILDINGS_SOURCE", "osm") == "catastro":
        from providers import buildings
        src = getattr(M.C, "CATASTRO_SOURCE", "dgc")
        for one in (src if isinstance(src, list) else [src]):       # a list of sources, or (source, boundary)
            c = buildings.credit(one[0] if isinstance(one, tuple) else one)
            if c not in parts:
                parts.append(c)
    return sep.join(parts)
