"""Data providers: one module per kind of data, each with the sources it knows how to download.

Every provider writes exactly the files the mapper already reads (same format, same paths under maps/<id>/data/),
so the rest of the pipeline does not know or care where the data came from. The source is chosen in the map's
config.py, as before:

    module      config option                 sources                                     written by
    osm         OVERPASS_URLS (servers)       Overpass API (roads, land use, places,       tools/fetch_osm.py
                                              boundaries, buildings)
    dem         DEM_SOURCE                    "ign", "tinitaly", "swiss+tinitaly"          tools/fetch_mdt05.py
    ortho       ORTHO                         IGN PNOA (default), any WMS, several WMS     tools/fetch_pnoa.py
                                              by zone (where="swiss" / OSM boundary name)
    buildings   CATASTRO_SOURCE               "dgc", "araba", "navarra",                   tools/fetch_catastro.py
                (BUILDINGS_SOURCE picks OSM   dict(url=, layer=) for any INSPIRE WFS
                 or cadastre in villages.py)

Common interface of a source:
    dem         SOURCES[name](x0, y0, x1, y1) -> (grid, sea, label): grid at RES m, row 0 = north, in the map CRS;
                sea = bool mask of sea pixels (row 0 = north) or None; label = text stored in mdt05_meta.json.
    ortho       block(x0, y0, n) -> JPEG bytes of the 1 km block with SW corner (x0, y0) at n x n px.
    buildings   resolve(source) -> service; fetch_cell(service, x0, y0, epsg) -> list of building parts
                [{id, building, floors, use, rings, ...}] of the 1 km cell with SW corner (x0, y0).
    osm         fetch(query, out) -> downloads an Overpass QL query into a JSON file (skipped if it exists).
To add a source, add a function to the matching module and register it (SOURCES / KNOWN); see each module.
"""
