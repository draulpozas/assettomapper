"""What is written on a sign, by country: numbers with their rounding and unit, the font, and which name of OSM.

The rest of the code works in metres and km/h; a number is turned into text only here, when the sign is placed or drawn.
country = code of countries.signs() ("es"). Like countries.py, it does not import mapcfg.
"""
from __future__ import annotations

from PIL import ImageFont

import countries

FONT = str(countries.ROOT / "fonts" / "LiberationSans-Bold.ttf")   # SIL OFL 1.1


def font(size, country=None):
    """Font of the signs of a country (None: of the signs common to all), size in px."""
    return ImageFont.truetype(FONT, max(4, int(size)))


def _decimal(x, country):
    """One decimal, with the separator of the country: 2,5."""
    return f"{x:.1f}".replace(".", countries.signs(country)["decimal"])


def distance_text(m, country):
    """Distance to a town on a direction sign, without unit: 12."""
    return str(max(1, int(round(m / 1000.0))))


def length_text(m, country):
    """Length of a stretch on the panel under a warning sign (S-860), by halves of a km: 0,5 km, 1,5 km, 3 km."""
    km = max(0.5, round(m / 500.0) * 0.5)
    return (str(int(km)) if km == int(km) else _decimal(km, country)) + " km"


def section_text(m, country):
    """Length of an average-speed section (S-810), rounder the longer it is: 800 m, 2,5 km, 16 km."""
    if m < 950:
        return f"{int(round(m / 100.0) * 100)} m"
    km = m / 1000.0
    if km < 3:
        return _decimal(round(km * 2) / 2, country) + " km"
    return f"{int(round(km))} km"


def speed_text(kmh, country):
    """Speed on a sign, by tens: 60."""
    return str(int(round(kmh / 10.0) * 10))


def altitude_text(m, country):
    """Altitude of a pass, as the country writes it: 1.773 m, 616 m s.l.m."""
    s = countries.signs(country)
    return s["pass"]["ele_text"].replace("{}", f"{int(round(m)):,}".replace(",", s["thousands"]))


def osm_name(tags, country):
    """Name of a mountain pass from its OSM tags: those of pass.names that it has, without repeating ("Puerto del Viento /
    Haizea mendatea")."""
    names = [tags[k] for k in countries.signs(country)["pass"]["names"] if tags.get(k)]
    return " / ".join(dict.fromkeys(names)) or tags["name"]
