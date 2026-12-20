"""Options of a new map that depend on where it is: elevation source, orthophoto, cadastre, sign style, country.

propose(lat, lon) -> dict(country, tag, options, notes)
  options  config.py values to write (only those that differ from the defaults of the template / code)
  notes    one line each: what was chosen and why, or what the user still has to choose

Used by new_map.py (so the app and the command line agree) and by the app to show the proposal while the window is
drawn (gui/server.py propose_window). Areas are rough boxes and polygons (lon, lat), enough to tell countries and
provinces apart at the centre of the window; the proposal is only a starting point and can be changed in the config.
"""
from __future__ import annotations

from biomes import in_area


def _box(lat0, lat1, lon0, lon1):
    return [(lon0, lat0), (lon1, lat0), (lon1, lat1), (lon0, lat1)]


SPAIN = _box(35.8, 44.0, -9.6, 4.5)                          # mainland and Balearic Islands (not the Canary Islands)
ARABA = [(-3.2, 42.55), (-2.45, 42.5), (-2.3, 42.65), (-2.4, 42.95), (-2.7, 43.2), (-3.2, 43.1), (-3.2, 42.9)]
NAVARRA = [(-2.5, 42.4), (-1.9, 42.0), (-1.2, 41.95), (-0.7, 42.2), (-0.75, 42.8), (-1.3, 43.1), (-1.8, 43.3),
           (-2.3, 42.95)]
BISCAY_GIPUZKOA = [(-3.45, 43.2), (-2.4, 42.95), (-1.8, 43.3), (-2.3, 43.45), (-3.1, 43.5)]
SWITZERLAND = _box(45.8, 47.8, 5.95, 10.5)
ITALY = _box(36.5, 47.1, 6.6, 18.6)
TUSCANY = _box(42.3, 44.5, 9.7, 12.4)                        # includes the Tuscan archipelago (Elba)
SARDINIA = _box(38.8, 41.3, 8.1, 9.9)

IT_AGEA = dict(url="http://wms.pcn.minambiente.it/ogc?map=/ms_ogc/WMS_v1.3/raster/ortofoto_colore_12.map",
               layer="OI.ORTOIMMAGINI.2012.32", version="1.3.0",
               credit="Ortofoto AGEA 2012 © Geoportale Nazionale (MASE)")
IT_TUSCANY = dict(url="https://www502.regione.toscana.it/ows_ofc/com.rt.wms.RTmap/wms?map=owsofc",
                  layer="rt_ofc.5k22.32bit", version="1.3.0",
                  credit="Ortofoto OFC 2022 AGEA – Regione Toscana (Geoscopio)")
IT_SARDINIA = dict(url="https://webgis.regione.sardegna.it/geoserverraster/ows", layer="raster:Mosaico_ortofoto_2022",
                   version="1.3.0", credit="Ortofoto © Regione Autonoma della Sardegna")
CH_SWISSIMAGE = dict(url="https://wms.geo.admin.ch/", layer="ch.swisstopo.swissimage", version="1.3.0",
                     credit="Orthophoto SWISSIMAGE © swisstopo (OGD)")


def propose(lat: float, lon: float) -> dict:
    """What the place of the window's centre says about the sources of the map; empty options where nothing is known."""
    opts: dict = {}
    notes: list[str] = []
    country, tag = "", ""
    if in_area(SPAIN, lat, lon):
        country, tag = "Spain", "spain"
        opts["SIGN_STYLE_DEFAULT"] = "es"
        notes.append("Spain: IGN elevation (MDT05) and PNOA orthophoto, Spanish signs")
        if in_area(ARABA, lat, lon):
            opts["CATASTRO_SOURCE"] = "araba"
            notes.append("cadastre: Álava foral cadastre (BUILDINGS_SOURCE = catastro to use it)")
        elif in_area(NAVARRA, lat, lon):
            opts["CATASTRO_SOURCE"] = "navarra"
            notes.append("cadastre: Navarre foral cadastre (BUILDINGS_SOURCE = catastro to use it)")
        elif in_area(BISCAY_GIPUZKOA, lat, lon):
            notes.append("Biscay and Gipuzkoa have no cadastre source: buildings from OSM")
        else:
            notes.append("cadastre: Dirección General del Catastro (BUILDINGS_SOURCE = catastro to use it)")
    elif in_area(SWITZERLAND, lat, lon):
        country, tag = "Switzerland", "switzerland"
        opts.update(DEM_SOURCE="swiss+tinitaly", ORTHO=CH_SWISSIMAGE, SIGN_STYLE_DEFAULT="ch")
        notes.append("Switzerland: swissALTI3D elevation (TINITALY across the border) and SWISSIMAGE orthophoto, Swiss signs")
        notes.append("an area that crosses into Italy: set ORTHO as a list by zone (see maps of gran_san_bernardo)")
    elif in_area(ITALY, lat, lon):
        country, tag = "Italy", "italy"
        opts.update(DEM_SOURCE="tinitaly", SIGN_STYLE_DEFAULT="it")
        if in_area(TUSCANY, lat, lon):
            opts["ORTHO"] = IT_TUSCANY
            where = "Regione Toscana orthophoto (20 cm)"
        elif in_area(SARDINIA, lat, lon):
            opts["ORTHO"] = IT_SARDINIA
            where = "Regione Sardegna orthophoto"
        else:
            opts["ORTHO"] = IT_AGEA
            where = "national AGEA 2012 orthophoto"
        notes.append(f"Italy: TINITALY elevation, {where}, Italian signs; no cadastre (buildings from OSM)")
    else:
        notes.append("no known elevation or orthophoto source for this place: set DEM_SOURCE and ORTHO "
                     "(docs/data-sources.md)")
    return dict(country=country, tag=tag, options=opts, notes=notes)


def render(options: dict) -> str:
    """The options as config.py lines (plain assignments, editable from the app)."""
    out = []
    for k, v in options.items():
        if isinstance(v, dict):
            out.append(f"{k} = dict(\n" + "".join(f"    {a}={b!r},\n" for a, b in v.items()) + ")")
        else:
            out.append(f"{k} = {v!r}")
    return "\n".join(out)
