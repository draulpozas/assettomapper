"""What a new map takes from the country of its place (the new_map block of countries/<ISO>/country.json, see
countries/README.md): elevation source, orthophoto, cadastre, sign style, country name and CRS.

propose(lat, lon) -> dict(country, tag, options, notes)
  options  config.py values to write (only those that differ from the defaults of the template / code)
  notes    one line each: what was chosen and why, or what the user still has to choose
utm_crs(lat, lon) -> CRS of the new map

Used by new_map.py and by the app (gui/server.py propose_window), so that they agree. The areas are rough polygons,
enough to tell countries and provinces apart at the centre of the window; the proposal is only a starting point and can
be changed in the config.
"""
from __future__ import annotations

import countries
from biomes import in_area

NO_SOURCE = "set DEM_SOURCE and ORTHO (docs/data-sources.md)"


def _holds(area, lat, lon):
    return any(in_area(p, lat, lon) for p in area)


def _place(lat, lon):
    """(new_map block of the country of the place, its zone there or None); (None, None) outside every country. Where the
    areas of two countries overlap, the one with the higher priority wins; of a country, its first zone."""
    for spec in sorted(countries.new_maps().values(), key=lambda s: -s["priority"]):
        if _holds(spec["area"], lat, lon):
            return spec, next((z for z in spec["zones"] if _holds(z["area"], lat, lon)), None)
    return None, None


def propose(lat: float, lon: float) -> dict:
    """What the place of the window's centre says about the sources of the map; empty options where nothing is known."""
    country, zone = _place(lat, lon)
    if country is None:
        return dict(country="", tag="", options={},
                    notes=[f"no known elevation or orthophoto source for this place: {NO_SOURCE}"])
    name = country["name"]
    options = country["options"] | (zone["options"] if zone else {})
    notes = ((zone and zone["notes"]) or country["notes"]
             or [f"{name}: no known elevation or orthophoto source: {NO_SOURCE}"])
    return dict(country=name, tag=name.lower(), options=options, notes=list(notes))


def country_crs(lat: float, lon: float) -> tuple[str, str] | None:
    """(name, CRS) of the country of the place if it fixes one for its new maps."""
    country = _place(lat, lon)[0]
    return (country["name"], country["crs"]) if country and country["crs"] else None


def zone_crs(lon: float) -> str:
    """ETRS89 UTM zone of a longitude. ETRS89 only has zones 28 to 38 (Europe): ValueError outside them."""
    zone = int((lon + 180) // 6) + 1
    if not 28 <= zone <= 38:
        raise ValueError(f"no ETRS89 UTM zone at longitude {lon:.2f} (EPSG:258xx goes from zone 28 to 38): "
                         "create the map with tools/new_map.py --crs EPSG:xxxxx")
    return f"EPSG:258{zone:02d}"


def utm_crs(lat: float, lon: float) -> str:
    """CRS of a new map centred at lat, lon: the one its country fixes, if any; if not, the UTM zone of the longitude."""
    fixed = country_crs(lat, lon)
    return fixed[1] if fixed else zone_crs(lon)


def render(options: dict) -> str:
    """The options as config.py lines (plain assignments, editable from the app)."""
    out = []
    for k, v in options.items():
        if isinstance(v, dict):
            out.append(f"{k} = dict(\n" + "".join(f"    {a}={b!r},\n" for a, b in v.items()) + ")")
        else:
            out.append(f"{k} = {v!r}")
    return "\n".join(out)
