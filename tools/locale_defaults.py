"""What a new map takes from the country of its place (the new_map block of countries/<ISO>/country.json, see
countries/README.md): elevation source, orthophoto, cadastre, sign style, country name and CRS.

propose(lat, lon, country=None) -> dict(country, tag, options, notes)
  options  config.py values to write (only those that differ from the defaults of the template / code)
  notes    one line each: what was chosen and why, or what the user still has to choose
utm_crs(lat, lon, country=None) -> CRS of the new map
country_at(lat, lon) -> code of the country detected at a place ("es"), or ""
country is the code of the country when the user says it (new_map.py --country, the app); without it, the one detected.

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


def country_at(lat: float, lon: float) -> str:
    """Code of the country whose area holds the place, or "". Where the areas of two overlap, the one with the higher
    priority wins."""
    specs = countries.new_maps()
    return next((c for c in sorted(specs, key=lambda c: -specs[c]["priority"]) if _holds(specs[c]["area"], lat, lon)), "")


def _place(lat, lon, country):
    """(new_map block of the country, its zone at the place or None); (None, None) for no country. country None or "": the
    one detected. ValueError if there is no new_map for the one said."""
    specs = countries.new_maps()
    code = country.lower() if country else country_at(lat, lon)
    if not code:
        return None, None
    if code not in specs:
        raise ValueError(f"no country {country!r} for a new map: use one of {', '.join(sorted(specs)).upper()}")
    return specs[code], next((z for z in specs[code]["zones"] if _holds(z["area"], lat, lon)), None)


def propose(lat: float, lon: float, country: str | None = None) -> dict:
    """What the place of the window's centre says about the sources of the map; empty options where nothing is known."""
    spec, zone = _place(lat, lon, country)
    if spec is None:
        return dict(country="", tag="", options={},
                    notes=[f"no known elevation or orthophoto source for this place: {NO_SOURCE}"])
    name = spec["name"]
    options = spec["options"] | (zone["options"] if zone else {})
    notes = ((zone and zone["notes"]) or spec["notes"]
             or [f"{name}: no known elevation or orthophoto source: {NO_SOURCE}"])
    return dict(country=name, tag=name.lower(), options=options, notes=list(notes))


def country_crs(lat: float, lon: float, country: str | None = None) -> tuple[str, str] | None:
    """(name, CRS) of the country of the place if it fixes one for its new maps."""
    spec = _place(lat, lon, country)[0]
    return (spec["name"], spec["crs"]) if spec and spec["crs"] else None


def utm_zone(lon: float) -> int:
    return int((lon + 180) // 6) + 1


def utm_crs(lat: float, lon: float, country: str | None = None) -> str:
    """CRS of a new map centred at lat, lon: the one its country fixes, if any; if not, the ETRS89 UTM zone of the
    longitude. ETRS89 only has zones 28 to 38 (Europe): ValueError outside them."""
    fixed = country_crs(lat, lon, country)
    if fixed:
        return fixed[1]
    zone = utm_zone(lon)
    if not 28 <= zone <= 38:
        raise ValueError(f"no ETRS89 UTM zone at longitude {lon:.2f} (EPSG:258xx goes from zone 28 to 38): "
                         "create the map with tools/new_map.py --crs EPSG:xxxxx")
    return f"EPSG:258{zone:02d}"


def render(options: dict) -> str:
    """The options as config.py lines (plain assignments, editable from the app)."""
    out = []
    for k, v in options.items():
        if isinstance(v, dict):
            out.append(f"{k} = dict(\n" + "".join(f"    {a}={b!r},\n" for a, b in v.items()) + ")")
        else:
            out.append(f"{k} = {v!r}")
    return "\n".join(out)
