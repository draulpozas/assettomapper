"""Data providers: one module per kind of data, each with the sources it knows how to download.

Every provider writes exactly the files the mapper already reads (same format, same paths under maps/<id>/data/),
so the rest of the pipeline does not know or care where the data came from. The source is chosen in the map's
config.py, as before:

    module      config option                 sources                                     written by
    osm         OVERPASS_URLS (servers)       Overpass API (roads, land use, places,       tools/fetch_osm.py
                                              boundaries, buildings)
    dem         DEM_SOURCE                    "ign", "tinitaly", "swiss+tinitaly"          tools/fetch_dem.py
    ortho       ORTHO                         IGN PNOA (default), any WMS, several WMS     tools/fetch_ortho.py
                                              by zone (where="swiss" / OSM boundary name)
    buildings   CATASTRO_SOURCE               "dgc", "araba", "navarra",                   tools/fetch_buildings.py
                (BUILDINGS_SOURCE picks OSM   dict(url=, layer=) for any INSPIRE WFS
                 or cadastre in villages.py)

Common interface of a source:
    dem         SOURCES[name](x0, y0, x1, y1) -> (grid, sea, label): grid at RES m, row 0 = north, in the map CRS;
                sea = bool mask of sea pixels (row 0 = north) or None; label = text stored in mdt05_meta.json.
    ortho       block(x0, y0, n) -> JPEG bytes of the 1 km block with SW corner (x0, y0) at n x n px.
    buildings   resolve(source) -> service; fetch_cell(service, x0, y0, epsg) -> list of building parts
                [{id, building, floors, use, rings, ...}] of the 1 km cell with SW corner (x0, y0).
    osm         fetch(query, out) -> downloads an Overpass QL query into a JSON file (skipped if it exists).
To add a source, add a function to the matching module and register it (SOURCES / KNOWN); see each module, and give
it its attribution (dem.CREDIT, credit= in ORTHO / KNOWN / CATASTRO_SOURCE).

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
    from providers import dem, ortho, osm
    dem_src = getattr(M.C, "DEM_SOURCE", "ign")
    parts = [osm.CREDIT, dem.CREDIT.get(dem_src, f"Relief: {dem_src}"), ortho.credit()]
    if getattr(M.C, "BUILDINGS_SOURCE", "osm") == "catastro":
        from providers import buildings
        src = getattr(M.C, "CATASTRO_SOURCE", "dgc")
        for one in (src if isinstance(src, list) else [src]):       # a list of sources, or (source, boundary)
            c = buildings.credit(one[0] if isinstance(one, tuple) else one)
            if c not in parts:
                parts.append(c)
    return sep.join(parts)
