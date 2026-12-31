"""What a new map takes from the country of its place (the new_map block of countries/<ISO>/country.json, see
countries/README.md): elevation source, orthophoto, cadastre, sign style, country name and CRS.

propose(lat, lon, country=None) -> dict(country, tag, options, notes)
  options  config.py values to write (only those that differ from the defaults of the template / code)
  notes    one line each: what was chosen and why, or what the user still has to choose
propose_window(x0, y0, w, h, crs, country=None) -> the same for a whole window: where it touches the areas of two sources of
  elevation, or of photo, that option is "auto" (each one on its side: sources_union.py)
source_names(code, kind) -> the source of a country and those of its zones
world_source(kind, points) -> the one of a place that no country serves (countries/_world), and what to expect of it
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
RIGHT = "The traffic and the signs are always for driving on the right"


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


def world_source(kind: str, points: list) -> tuple[str | None, str]:
    """(name or None, what to expect of it in words) of the source of the whole world for some places [(lat, lon)]. The relief is
    chosen by what there is there (providers/worlddem.py); it may need internet, the first time."""
    name = countries.world(kind)
    if not name:
        return None, ""
    if kind == "elevation":
        from providers import worlddem
        name, found = worlddem.best_at(points)
        return name, worlddem.expect(name, found) if name else ""
    return name, (f"photo {name}, {countries.source(kind, name)['res'] or 0:.0f} m a pixel: it only gives the ground its colour, blurred "
                  "next to the road; the width of the roads comes from OSM or from their class")


def _reserve(points: list, code: str = "") -> tuple[dict, list]:
    """({option: source of the world}, [what to expect]) for the kinds of source that a country (or none) does not have."""
    options, said = {}, []
    for kind in KINDS:
        own, zones = source_names(code, kind) if code else (None, ())
        if not own and not zones:
            name, words = world_source(kind, points)
            if name:
                options[countries.SOURCE_OPTION[kind]] = name
                said.append(words)
    return options, said


def _reserve_note(where: str, said: list) -> str:
    return f"{where}: " + "; ".join(said) + f". {RIGHT}"


def propose(lat: float, lon: float, country: str | None = None, points: list | None = None) -> dict:
    """What the place of the window's centre says about the sources of the map; empty options where nothing is known. points: those
    of the whole window [(lat, lon)], for the sources of the world."""
    spec, zone = _place(lat, lon, country)
    points = points or [(lat, lon)]
    if spec is None:
        options, said = _reserve(points)
        return dict(country="", tag="", options=options,
                    notes=[_reserve_note("no sources of a country for this place", said) if said else
                           f"no known elevation or orthophoto source for this place: {NO_SOURCE}"])
    name = spec["name"]
    more, said = _reserve(points, country.lower() if country else country_at(lat, lon))
    options = more | spec["options"] | (zone["options"] if zone else {})
    if said:
        own = (zone and zone["notes"]) or spec["notes"] or []
        return dict(country=name, tag=name.lower(), options=options,
                    notes=[_reserve_note(f"{name}: no {'sources' if len(said) > 1 else 'source'} of its own", said), *own])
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
WORLD = "that of the world"          # in _sources_at(): which one it is depends on the whole window
REACH, EVERY = 2000.0, 500.0         # m: how far beyond the window a border counts (the data go 1 km beyond, and the outlines are rough)


def _around(x0, y0, w, h, crs, reach):
    """[(latitude, longitude)] every EVERY m or so of a window and what is around it."""
    from pyproj import Transformer
    steps = lambda a, d: [a - reach + (d + 2 * reach) * i / n for n in [min(max(int((d + 2 * reach) / EVERY), 1), 60)] for i in range(n + 1)]
    at = [(x, y) for y in steps(y0, h) for x in steps(x0, w)]
    lon, lat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform([p[0] for p in at], [p[1] for p in at])
    return list(zip(lat, lon))


def _sources_at(lat, lon):
    """(country code or "", {kind: name, WORLD for that of the whole world, or None}) of a place."""
    code = country_at(lat, lon)
    out = {}
    for kind in KINDS if code else ():
        own, zones = source_names(code, kind)
        out[kind] = next((n for n, area in zones if _holds(area, lat, lon)), own)
        if not own and not zones and countries.world(kind):
            out[kind] = WORLD
    return code, out


def _and(words):
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def propose_window(x0: float, y0: float, w: float, h: float, crs: str, country: str | None = None) -> dict:
    """What a new map with this window takes: propose() of its centre and, where it touches more than one source, "auto". A
    country chosen by hand that the window does not touch keeps its own sources: the user knows why."""
    from pyproj import Transformer
    lon, lat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(x0 + w / 2, y0 + h / 2)
    inside = _around(x0, y0, w, h, crs, 0)
    # outside every country, all of the window that is in none of them; the sea of a country is no reason for the world
    alone = not country and not country_at(lat, lon)
    lost = [p for p in inside if alone and not country_at(*p)]
    base = propose(lat, lon, country, lost or inside)
    specs = countries.new_maps()
    places = [_sources_at(*p) for p in _around(x0, y0, w, h, crs, REACH)]
    if country and country.lower() not in {c for c, _ in places}:
        return base
    if alone:
        places = [(c, got or {k: WORLD for k in KINDS if countries.world(k)}) for c, got in places]
    used = {}                                                   # {country: {kind: {name}}}, the most frequent first
    count = {}
    for code, got in places:
        count[code] = count.get(code, 0) + 1
        for kind, name in got.items():
            if name:
                used.setdefault(code, {}).setdefault(kind, set()).add(name)
    auto = [k for k in KINDS if len({n for kinds in used.values() for n in kinds.get(k, ())}) > 1]
    bare = sorted({specs[c]["name"] for c in {country_at(*p) for p in inside} if c and c not in used})
    notes = list(base["notes"])
    if auto:
        base["options"] = {countries.SOURCE_OPTION[k]: "auto" for k in auto} | {
            o: v for o, v in base["options"].items() if o not in {countries.SOURCE_OPTION[k] for k in auto}}
        order = sorted(used, key=lambda c: -count[c])
        world = {}
        for k in KINDS:                                         # the name of that of the world, and what to expect of it
            there = [p for p, (_, got) in zip(_around(x0, y0, w, h, crs, REACH), places) if got.get(k) == WORLD]
            if there:
                name, words = world_source(k, there)
                world[k] = words
                for kinds in used.values():
                    if WORLD in kinds.get(k, ()):
                        kinds[k] = kinds[k] - {WORLD} | {name}
        said = [f"{specs[c]['name'] if c else 'the rest'} ({', '.join(' or '.join(sorted(used[c][k])) for k in KINDS if k in used[c])})" for c in order]
        notes[0] = (f"Crosses a border: {_and(said)}, each on its own side" if len(order) > 1 else
                    f"{said[0]}: one where the other ends")
        if world:
            notes[0] += f". Without sources of its own: {'; '.join(world.values())}. {RIGHT}"
    bare = [n for n in bare if n != base["country"]]
    if bare and used:
        notes[0] += f"; no sources yet for {_and(bare)}: there may be no relief or photo on that side"
    return base | dict(notes=notes)


def country_crs(lat: float, lon: float, country: str | None = None) -> tuple[str, str] | None:
    """(name, CRS) of the country of the place if it fixes one for its new maps."""
    spec = _place(lat, lon, country)[0]
    return (spec["name"], spec["crs"]) if spec and spec["crs"] else None


EUROPE = 27.0           # latitude from which the zones 28 to 38 are those of ETRS89 (the Canary Islands and Cyprus included)


def utm_zone(lon: float) -> int:
    return int((lon + 180) // 6) % 60 + 1


def utm_of(lat: float, lon: float) -> str:
    """The UTM zone of a place: that of ETRS89 in Europe (EPSG:25828 to 25838), that of WGS 84 in the rest of the world
    (EPSG:326xx, and 327xx south of the equator). ValueError next to the poles, where there is no UTM."""
    zone = utm_zone(lon)
    if not -80 <= lat <= 84:
        raise ValueError(f"no UTM zone at latitude {lat:.2f}: they go from 80 degrees south to 84 north")
    if 28 <= zone <= 38 and lat >= EUROPE:
        return f"EPSG:258{zone:02d}"
    return f"EPSG:32{'6' if lat >= 0 else '7'}{zone:02d}"


def utm_crs(lat: float, lon: float, country: str | None = None) -> str:
    """CRS of a new map centred at lat, lon: the one its country fixes, if any; if not, that of utm_of()."""
    fixed = country_crs(lat, lon, country)
    return fixed[1] if fixed else utm_of(lat, lon)


def render(options: dict) -> str:
    """The options as config.py lines (plain assignments, editable from the app)."""
    return "\n".join(f"{k} = {v!r}" for k, v in options.items())
