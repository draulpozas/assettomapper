"""Which source serves each place of a map with DEM_SOURCE = "auto" or ORTHO = "auto": that of the country (and of the zone of
the country) that the place is in.

    share(kind, x0, y0, res, nx, ny) -> Share: the source of each cell of a grid
    Share.names                         the sources that the grid touches, the one with the largest area first; at the end, those
                                        with no cell of their own, that only fill the holes of the others
    Share.own                           (ny, nx) index into names; row 0 = SOUTH

The country comes from the boundaries of OpenStreetMap (data/osm/boundaries.json: border_map.Areas), and beyond what they
cover from the rough outlines of new_map (countries/<ISO>/country.json). The source of a country is the one that a new map
takes there (its options and those of its zones), or the only one that it has of that kind. A country without sources takes
the one of the whole world (countries/_world, locale_defaults.world_source()); the sea and what is not known, that of the
nearest one that has it. Where the grid touches several zones of one country, the whole country takes the source of
the largest, and the others only fill what that one lacks: the outline of a zone is rough, the end of its data is not.

The joining itself is in providers/dem.py (relief) and providers/ortho_union.py (photo); the ring of HORIZON uses both.
"""
from __future__ import annotations

from typing import NamedTuple

import numpy as np

import border_map
import countries
import locale_defaults
import mapcfg as M

AUTO = "auto"
KNOWN_REACH = 3000.0      # m: a cell in no known country takes the one of the nearest known cell up to here (sea, or a
#                           region beyond those downloaded); further away, the rough outlines


class Share(NamedTuple):
    names: list
    own: np.ndarray


def default(kind):
    """The value of the option of a kind of source in this map."""
    return getattr(M.C, countries.SOURCE_OPTION[kind], None) or {"elevation": "ign", "orthophoto": "pnoa"}[kind]


def is_auto(kind):
    return default(kind) == AUTO


_AREAS = {}


def borders(download=False):
    """Areas of boundaries.json, or None: then the rough outlines are used. download: get the file first if it is missing."""
    f = M.DATA / "osm" / "boundaries.json"
    if download and not f.exists() and "failed" not in _AREAS:
        import fetch_osm
        f.parent.mkdir(parents=True, exist_ok=True)
        try:
            fetch_osm.fetch_boundaries(f)
        except (Exception, SystemExit) as e:                        # Overpass is down: a rough border is better than no map
            _AREAS["failed"] = True
            print(f"WARNING: the border could not be downloaded ({e}): each source is used up to a rough outline of its country, "
                  "which can be kilometres off. Repeat Map data (fetch_osm.py), then Elevation and Photo", flush=True)
    if not f.exists():
        return None
    key = (f, f.stat().st_mtime_ns)
    if _AREAS.get("key") != key:
        _AREAS.update(key=key, areas=border_map.areas())
    return _AREAS["areas"]


def border_kind():
    """"osm" or "rough": what the shares are made with."""
    return "osm" if borders() is not None else "rough"


def _outline(area, x0, y0, res, nx, ny):
    """Cells of the grid (local metres) inside a rough outline: polygons of (longitude, latitude)."""
    out = np.zeros((ny, nx), bool)
    for poly in area:
        q = np.array(poly, float)
        # a long side is a line in degrees: it is cut into pieces before it goes to metres
        n = 1 + int(np.abs(np.roll(q, -1, 0) - q).max() / 0.1)
        t = np.arange(n)[None, :, None] / n
        q = (q[:, None] * (1 - t) + np.roll(q, -1, 0)[:, None] * t).reshape(-1, 2)
        x, y = M.to_utm().transform(q[:, 0], q[:, 1])
        ring = np.column_stack([np.asarray(x) - M.WIN["x0"], np.asarray(y) - M.WIN["y0"]])
        ring = ring[np.isfinite(ring).all(1)]
        if len(ring) > 2:
            out |= border_map._fill([ring], x0, y0, res, nx, ny)
    return out


def country_cells(x0, y0, res, nx, ny):
    """(codes, grid): the country ("es") of each cell of a grid in local metres, row 0 = south; "" = not known."""
    areas = borders()
    names, grid = [""], np.zeros((ny, nx), np.uint8)
    if areas is not None:
        names, grid = areas.country_grid(x0, y0, res, nx, ny)
        names, grid = [n.lower() for n in names], grid.copy()
    gap = grid == 0
    if gap.any():
        near = np.zeros_like(gap)
        if not gap.all():
            from scipy.ndimage import distance_transform_edt
            d, idx = distance_transform_edt(gap, return_indices=True)
            near = gap & (d * res <= KNOWN_REACH)
            grid[near] = grid[tuple(idx)][near]
        gap &= ~near
        if gap.any():
            specs = countries.new_maps()
            for c in sorted(specs, key=lambda c: -specs[c]["priority"]):
                mine = gap & _outline(specs[c]["area"], x0, y0, res, nx, ny)
                if mine.any():
                    if c not in names:
                        names = names + [c]
                    grid[mine] = names.index(c)
                    gap &= ~mine
    return names, grid


def _places(cells, x0, y0, res):
    """[(lat, lon)] of some of the cells of a grid, every km or so."""
    k = max(1, int(1000 / res))
    r, c = np.nonzero(cells[::k, ::k])
    if not len(r):
        r, c = (a[:1] // k for a in np.nonzero(cells))
    lon, lat = M.to_lonlat().transform(x0 + (c * k + 0.5) * res + M.WIN["x0"], y0 + (r * k + 0.5) * res + M.WIN["y0"])
    return list(zip(np.atleast_1d(lat).tolist(), np.atleast_1d(lon).tolist()))


def share(kind, x0, y0, res, nx, ny, has=lambda name: True):
    """The Share of a grid with its south-west corner at x0, y0 (local metres). has(name) -> bool leaves out a source: its
    country then takes the nearest one. It stops if there is none for any place there, not even of the whole world."""
    codes, land = country_cells(x0, y0, res, nx, ny)
    names, own = [None], np.zeros((ny, nx), np.uint8)               # 0 = without a source
    spare = []

    def put(name, cells):
        if name and has(name) and cells.any():
            if name not in names:
                names.append(name)
            own[cells] = names.index(name)

    for i, code in enumerate(codes):
        cells = land == i
        if not code or not cells.any():
            continue
        name, zones = locale_defaults.source_names(code, kind)
        if not name and not zones:
            name = locale_defaults.world_source(kind, _places(cells, x0, y0, res))[0]
        put(name, cells)
        for zname, area in reversed(zones):                         # the first zone wins, as in locale_defaults
            put(zname, cells & _outline(area, x0, y0, res, nx, ny))
        if zones:
            n = np.bincount(own[cells], minlength=len(names))
            n[0] = 0
            own[cells & (own > 0)] = n.argmax()
            spare += [names[i] for i in np.nonzero(n)[0] if i != n.argmax()]
    if len(names) == 1:                                             # nobody there is known: the world
        every = np.ones_like(own, bool)
        put(locale_defaults.world_source(kind, _places(every, x0, y0, res))[0], every)
    if len(names) == 1:
        option = countries.SOURCE_OPTION[kind]
        raise SystemExit(f'{option} = "auto": no country of this window has a source of its own: set {option} '
                         "(docs/data-sources.md)")
    if (own == 0).any():
        from scipy.ndimage import distance_transform_edt
        own = own[tuple(distance_transform_edt(own == 0, return_distances=False, return_indices=True))]
    n = np.bincount(own.ravel(), minlength=len(names))
    order = [i for i in np.argsort(-n, kind="stable") if n[i] and i]
    back = np.zeros(len(names), np.uint8)
    back[order] = np.arange(len(order))
    main = [names[i] for i in order]
    return Share(main + [s for s in dict.fromkeys(spare) if s not in main], back[own])


def window_share(kind, res=20.0, margin=1000.0):
    """The Share of the window and its margin, for what only asks which sources there are."""
    w = M.WIN
    return share(kind, -margin, -margin, res, int(np.ceil((w["w"] + 2 * margin) / res)), int(np.ceil((w["h"] + 2 * margin) / res)))


def used(kind):
    """Names of the sources of a map with "auto": those that its data was made with, or the ones that it would take."""
    if kind == "elevation" and M.DEM_META.exists():
        import json
        names = json.loads(M.DEM_META.read_text(encoding="utf-8")).get("sources")
        if names:
            return names
    return window_share(kind).names
