"""What a new map takes from the country of its place (the new_map block of countries/<ISO>/country.json, see
countries/README.md): elevation source, orthophoto, cadastre, sign style, country name and CRS.

propose(lat, lon, country=None) -> dict(country, tag, options, notes)
  options  config.py values to write (only those that differ from the defaults of the template / code)
  notes    one line each: what was chosen and why, or what the user still has to choose
propose_window(x0, y0, w, h, crs, country=None) -> the same for a whole window: where it touches the areas of two sources of
  elevation, or of photo, that option is "auto" (each one on its side: sources_union.py)
source_names(code, kind) -> the source of a country and those of its zones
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


def source_names(code: str, kind: str) -> tuple[str | None, list]:
    """(name or None, [(name, area)]) of a country: the source of a kind that a new map takes there, and those of its zones.
    A country that does not say which one, but has only one, takes that."""
    spec = countries.new_maps().get(code)
    option = countries.SOURCE_OPTION[kind]
    if spec is None:
        return None, []
    own = spec["options"].get(option)
    if own is None:
        mine = countries.sources_of(code, kind)
        own = mine[0] if len(mine) == 1 else None
    return own, [(z["options"][option], z["area"]) for z in spec["zones"] or () if option in z["options"]]


KINDS = ("elevation", "orthophoto")
REACH, EVERY = 2000.0, 500.0         # m: how far beyond the window a border counts (the data go 1 km beyond, and the outlines are rough)


def _around(x0, y0, w, h, crs, reach):
    """[(latitude, longitude)] every EVERY m or so of a window and what is around it."""
    from pyproj import Transformer
    steps = lambda a, d: [a - reach + (d + 2 * reach) * i / n for n in [min(max(int((d + 2 * reach) / EVERY), 1), 60)] for i in range(n + 1)]
    at = [(x, y) for y in steps(y0, h) for x in steps(x0, w)]
    lon, lat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform([p[0] for p in at], [p[1] for p in at])
    return list(zip(lat, lon))


def _sources_at(lat, lon):
    """(country code or "", {kind: name or None}) of a place."""
    code = country_at(lat, lon)
    out = {}
    for kind in KINDS if code else ():
        own, zones = source_names(code, kind)
        out[kind] = next((n for n, area in zones if _holds(area, lat, lon)), own)
    return code, out


def _and(words):
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def propose_window(x0: float, y0: float, w: float, h: float, crs: str, country: str | None = None) -> dict:
    """What a new map with this window takes: propose() of its centre and, where it touches more than one source, "auto". A
    country chosen by hand that the window does not touch keeps its own sources: the user knows why."""
    from pyproj import Transformer
    lon, lat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(x0 + w / 2, y0 + h / 2)
    base = propose(lat, lon, country)
    specs = countries.new_maps()
    places = [_sources_at(*p) for p in _around(x0, y0, w, h, crs, REACH)]
    if country and country.lower() not in {c for c, _ in places}:
        return base
    used = {}                                                   # {country: {kind: {name}}}, the most frequent first
    count = {}
    for code, got in places:
        count[code] = count.get(code, 0) + 1
        for kind, name in got.items():
            if name:
                used.setdefault(code, {}).setdefault(kind, set()).add(name)
    auto = [k for k in KINDS if len({n for kinds in used.values() for n in kinds.get(k, ())}) > 1]
    bare = sorted({specs[c]["name"] for c in {country_at(*p) for p in _around(x0, y0, w, h, crs, 0)} if c and c not in used})
    notes = list(base["notes"])
    if auto:
        base["options"] = {countries.SOURCE_OPTION[k]: "auto" for k in auto} | {
            o: v for o, v in base["options"].items() if o not in {countries.SOURCE_OPTION[k] for k in auto}}
        order = sorted(used, key=lambda c: -count[c])
        said = [f"{specs[c]['name']} ({', '.join(' or '.join(sorted(used[c][k])) for k in KINDS if k in used[c])})" for c in order]
        notes[0] = (f"Crosses a border: {_and(said)}, each on its own side" if len(order) > 1 else
                    f"{said[0]}: one where the other ends")
    bare = [n for n in bare if n != base["country"]]
    if bare and used:
        notes[0] += f"; no sources yet for {_and(bare)}: there may be no relief or photo on that side"
    return base | dict(notes=notes)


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
    return "\n".join(f"{k} = {v!r}" for k, v in options.items())
