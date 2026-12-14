"""Names of the building styles and the region where each one is built (config BUILDING_STYLE = "auto").

Only numpy, and no mapcfg: the app and tools/migrate_config.py read it with no active map. The styles themselves
(finishes, colours, roofs) are in tools/building_styles.py.

The regions are our own, not the vegetation biomes, and the altitude does not count. They are rough polygons of
(longitude, latitude); the first one that holds a point wins, and outside all of them the style is "generic".
Within BAND km of the border between two regions each house takes one of the two, more often its own the farther it
is from the border (CITY_BAND round a city). "generic" is not a region: it never takes part in that mix, so a house on
the coast or next to France or Portugal keeps the style of its region.
"""
from __future__ import annotations

import hashlib

import numpy as np

AUTO = "auto"
GENERIC = "generic"

# id -> name for the user; the order is that of the lists, and the first style of two that share a finish names it
NAMES = {
    "spain_castile": "Spain: Castile",
    "spain_rioja": "Spain: Rioja and Álava",
    "spain_mountains_central": "Spain: central mountains",
    "spain_mediterranean": "Spain: Mediterranean coast and Balearics",
    "italy_tuscan": "Italy: Tuscany",
    "alpine": "Alps",
    "spain_galicia": "Spain: Galicia",
    "spain_cantabrian": "Spain: Cantabrian coast",
    "pyrenees": "Pyrenees",
    "spain_aragon": "Spain: Aragon and Ebro valley",
    "spain_catalonia": "Spain: inland Catalonia",
    "spain_manchego": "Spain: La Mancha",
    "spain_andalusia": "Spain: Andalusia",
    "sardinia_corsica": "Sardinia and Corsica",
    "city_mediterranean": "Large Mediterranean city",
    "generic": "Generic",
}

# names of 0.2 (kept for one version; tools/migrate_config.py rewrites them)
RENAMED = {"castilian": "spain_castile", "rioja": "spain_rioja", "sierra": "spain_mountains_central",
           "whitewashed": "spain_mediterranean", "tuscan": "italy_tuscan"}
# every old name -> the current one
ALIASES = {**RENAMED, "castellano": "spain_castile", "riojano": "spain_rioja", "mediterraneo": "italy_tuscan",
           "mediterranean": "italy_tuscan", "alpino": "alpine"}

BAND = 2.0          # km
CITY_BAND = 1.0     # km, when one of the two sides is a city
CITY = "city_mediterranean"

# (longitude, latitude, radius km)
CITIES = [
    (-3.70, 40.42, 10.0),       # Madrid
    (2.17, 41.39, 8.0),         # Barcelona
    (-0.38, 39.47, 8.0),        # Valencia
    (-5.98, 37.39, 8.0),        # Seville
    (-0.88, 41.65, 8.0),        # Zaragoza
    (-4.42, 36.72, 8.0),        # Málaga
    (-2.93, 43.26, 5.0),        # Bilbao
]

REGIONS = [
    ("spain_mountains_central", [(-6, 40.5), (-4.4, 40.75), (-3.6, 41.25), (-3.2, 41.1), (-3.75, 40.6), (-4.1, 40.3),
                                 (-4.5, 40.1), (-5.9, 40.1)]),
    ("spain_rioja", [(-3.1, 42.85), (-2.3, 42.9), (-1.7, 42.35), (-2, 42), (-3.1, 42.25)]),
    ("pyrenees", [(-1.5, 43.2), (0, 43.15), (1.6, 43), (2.6, 42.7), (2.5, 42.4), (1.6, 42.3), (0.8, 42.35),
                  (-0.3, 42.45), (-1.3, 42.68), (-1.9, 42.7), (-1.9, 42.95)]),
    ("spain_galicia", [(-9.8, 44), (-7, 44), (-6.9, 42.9), (-6.7, 42.1), (-7.2, 41.85), (-8.1, 41.85), (-8.2, 42.1),
                       (-8.6, 42.05), (-8.9, 41.85), (-9.3, 41.85)]),
    ("spain_cantabrian", [(-7, 44), (-1.6, 43.8), (-1.5, 43.2), (-2.2, 42.95), (-4, 43), (-5.2, 43), (-6.9, 42.9)]),
    ("spain_mediterranean", [(3.5, 42.5), (3.05, 42.47), (2.7, 41.9), (1.5, 41.4), (0.4, 40.9), (-0.6, 39.8),
                             (-0.7, 38.6), (-1.5, 38.1), (-1.9, 37.4), (-4, 36.85), (-5, 36.62), (-5.7, 36.5),
                             (-6.1, 36.75), (-6.6, 36.7), (-5.6, 35.9), (-4.3, 36.5), (-2, 36.5), (-0.5, 37.5),
                             (0.5, 38.75), (0.2, 39.9), (1, 40.8), (2.4, 41.2), (3.5, 41.8)]),
    ("spain_mediterranean", [(1.1, 38.6), (4.4, 39.6), (4.4, 40.1), (3, 40.1), (1.1, 39.2)]),        # Balearics
    ("spain_catalonia", [(0.7, 42.4), (2.5, 42.45), (3.1, 42.45), (3, 41.8), (1.2, 41.1), (0.3, 40.8), (0.3, 41.6)]),
    ("spain_aragon", [(-1.9, 42.72), (-0.3, 42.55), (0.7, 42.4), (0.3, 41.6), (0.3, 40.8), (-0.6, 40), (-1.7, 40.1),
                      (-2.1, 41.1)]),
    ("spain_manchego", [(-4.6, 39.9), (-2.2, 40.1), (-1.2, 39.5), (-1.2, 38.3), (-2.4, 38.3), (-4.9, 38.4),
                        (-5, 39.1)]),
    ("spain_andalusia", [(-7.1, 38.9), (-5, 39.1), (-4.9, 38.4), (-2.4, 38.3), (-1.5, 38), (-1.9, 37.2), (-4, 36.7),
                         (-5.3, 36.4), (-6, 36.6), (-6.6, 36.9), (-7.4, 37.1), (-7.45, 37.55), (-7.3, 38.0),
                         (-7.2, 38.45), (-7.15, 38.6)]),
    ("spain_castile", [(-6.9, 42.95), (-3.2, 43), (-2.3, 42), (-1.9, 41.1), (-1.6, 40.1), (-2.2, 40), (-4.6, 39.8),
                       (-5, 39), (-7.1, 38.9), (-7.3, 39.45), (-7.45, 39.65), (-6.95, 39.85), (-7, 40.3),
                       (-6.7, 41.3), (-6.7, 42.1)]),
    ("sardinia_corsica", [(8, 38.7), (9.72, 38.7), (9.72, 43.1), (8, 43.1)]),
    ("italy_tuscan", [(9.73, 44.4), (11.3, 44.1), (12.4, 43.6), (12.2, 42.3), (11.2, 42.1), (9.73, 42.5)]),
    ("alpine", [(5.5, 44), (7.6, 43.9), (7.6, 45), (8.5, 45.9), (11, 45.7), (13.5, 46.1), (16, 46.8), (16, 47.8),
                (10, 47.6), (6.5, 46.6), (5.5, 45.5)]),
    # what the polygons above leave empty inside Spain (they only count where none of those holds the point)
    ("spain_mediterranean", [(-2.4, 40.2), (0.45, 41.0), (0.45, 39.0), (-1.5, 37.3), (-2.4, 38.0)]),    # Valencia, Murcia
    ("spain_rioja", [(-3.3, 43.05), (-2.2, 43.05), (-1.7, 43.15), (-1.05, 43.15), (-1.05, 42.4),
                     (-3.3, 42.4)]),                                                                     # Álava, Navarre
    ("spain_andalusia", [(-6.55, 36.4), (-5.5, 36.4), (-5.5, 36.85), (-6.55, 36.85)]),                   # Cadiz
    ("spain_castile", [(-6.95, 43.05), (-3, 43.05), (-1.6, 42.4), (-1.6, 40), (-6.7, 40), (-6.7, 41.88),
                       (-7.1, 41.89), (-7.1, 42.15)]),                                                   # slivers
]


def _xy(lon, lat, lat0):
    """Degrees to km on a plane, good enough for a few km round lat0."""
    return lon * 111.32 * np.cos(np.radians(lat0)), lat * 111.32


def _inside(lon, lat, poly):
    """Even-odd rule, for arrays of points."""
    p = np.asarray(poly, float)
    out = np.zeros(lon.shape, bool)
    cand = np.flatnonzero((lon >= p[:, 0].min()) & (lon <= p[:, 0].max()) & (lat >= p[:, 1].min()) & (lat <= p[:, 1].max()))
    x, y = lon[cand], lat[cand]
    c = np.zeros(len(cand), bool)
    for (x1, y1), (x2, y2) in zip(p, np.roll(p, 1, 0)):
        if y1 == y2:
            continue
        c ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
    out[cand] = c
    return out


def style_at(lat, lon):
    """Style of the region at lat, lon: a name, or an array of names for arrays."""
    la, lo = np.atleast_1d(np.asarray(lat, float)), np.atleast_1d(np.asarray(lon, float))
    shape = la.shape
    la, lo = la.ravel(), lo.ravel()
    out = np.full(la.shape, GENERIC, dtype="U32")
    free = np.ones(la.shape, bool)
    for cx, cy, r in CITIES:
        dx, dy = _xy(lo - cx, la - cy, cy)
        hit = free & (np.hypot(dx, dy) <= r)
        out[hit], free[hit] = CITY, False
    for name, poly in REGIONS:
        i = np.flatnonzero(free)
        hit = i[_inside(lo[i], la[i], poly)]
        out[hit], free[hit] = name, False
    return str(out[0]) if np.ndim(lat) == 0 else out.reshape(shape)


def _near_border(lat, lon):
    """Points that have some polygon edge or city circle within BAND km (the others cannot be in the mix)."""
    near = np.zeros(len(lat), bool)
    lat0 = float(np.median(lat))
    px, py = _xy(lon, lat, lat0)
    reach = BAND * 1.1
    for cx, cy, r in CITIES:
        dx, dy = _xy(lon - cx, lat - cy, cy)
        near |= np.abs(np.hypot(dx, dy) - r) <= reach
    for _name, poly in REGIONS:
        p = np.asarray(poly, float)
        ax, ay = _xy(p[:, 0], p[:, 1], lat0)
        for i in range(len(p)):
            ex, ey = ax[i] - ax[i - 1], ay[i] - ay[i - 1]
            t = np.clip(((px - ax[i - 1]) * ex + (py - ay[i - 1]) * ey) / max(ex * ex + ey * ey, 1e-12), 0, 1)
            near |= np.hypot(px - ax[i - 1] - t * ex, py - ay[i - 1] - t * ey) <= reach
    return near


def _draw(key) -> float:
    """A number in [0, 1) that only depends on the key."""
    return int.from_bytes(hashlib.sha1(str(key).encode("utf-8")).digest()[:4], "big") / 2 ** 32


def pick(lat, lon, keys, step=0.1, directions=24) -> list[str]:
    """Style of each house at lat, lon (arrays). keys: one per house, what makes its choice near a border (its position
    or its building reference), so that it does not depend on the order or on the rest of the map."""
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    if not len(lat):
        return []
    own = style_at(lat, lon)
    out = [str(s) for s in own]
    todo = np.flatnonzero(_near_border(lat, lon) & (own != GENERIC))
    ang = 2 * np.pi * np.arange(directions) / directions
    for r in np.arange(step, BAND + step / 2, step):           # rings, the nearest first: r is the distance to the other side
        if not len(todo):
            break
        dlat = r * np.sin(ang) / 111.32
        dlon = r * np.cos(ang)[None, :] / (111.32 * np.cos(np.radians(lat[todo])))[:, None]
        ring = style_at(lat[todo][:, None] + dlat[None, :], lon[todo][:, None] + dlon)
        left = []
        for row, i in enumerate(todo):
            other = next((str(s) for s in ring[row] if s != own[i] and s != GENERIC
                          and r <= (CITY_BAND if CITY in (s, own[i]) else BAND) + 1e-9), None)
            if other is None:
                left.append(i)
                continue
            width = CITY_BAND if CITY in (other, own[i]) else BAND
            p_own = 0.5 + 0.5 * min((r - step / 2) / width, 1.0)
            if _draw(keys[i]) >= p_own:
                out[i] = other
        todo = np.array(left, int)
    return out
