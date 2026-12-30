"""Downloads from OpenStreetMap (Overpass) the data the toolkit uses for the window of the active map.

Usage:  .venv\\Scripts\\python.exe tools\\fetch_osm.py [--map <id>] [--extras]
Output: maps/<id>/data/osm/osm.json        roads, rivers, land use, villages, peaks and passes (window + 3 km)
        maps/<id>/data/osm/boundaries.json region, province and district boundaries crossing the window or
                                           containing its centre, and the national ones where there are no regions
                                           (full geometry)
        maps/<id>/data/osm/water_areas.json lakes, reservoirs and wide rivers stored as a relation (window + 1 km)
        maps/<id>/data/osm/power.json      overhead power lines and their supports (window + 1 km)
        maps/<id>/data/osm/barriers.json   walls, fences, hedges, their gates and the footways (window + 200 m)
                                           --extras: only these two optional files, those that their option asks for
        maps/<id>/data/osm/buildings.json  buildings, churches, lighthouses and residential areas (window + 300 m)
        maps/<id>/data/osm/car_parks.json  car parks and their bays (window + 200 m; also with --extras)
        and the .overpassql queries used, to repeat them by hand if needed.
The window comes from maps/<id>/config.py (WINDOW, CRS). A file that already exists is not downloaded again
(delete it to update it: the way ids of WAY_INCLUDE can change between downloads).
Download provider: tools/providers/osm.py (Overpass servers: OVERPASS_URLS in the config).
"""
from __future__ import annotations

import json
import sys

import numpy as np

import barriers
import mapcfg as M
from providers import osm
from providers.osm import bbox, fetch, water_areas

MAIN = """[out:json][timeout:240];
(
  way["highway"~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|track|service|living_street|motorway_link|trunk_link|primary_link|secondary_link|tertiary_link)$"]({b});
  way["waterway"~"^(river|stream|canal)$"]({b});
  way["natural"="water"]({b});
  way["landuse"~"^(vineyard|farmland|forest|residential|orchard|meadow)$"]({b});
  way["natural"~"^(wood|scrub|bare_rock|scree|cliff|grassland)$"]({b});
  node["place"~"^(town|village|hamlet)$"]({b});
  node["natural"~"^(peak|saddle)$"]({b});
  node["mountain_pass"="yes"]({b});
  way["tunnel"="yes"]["highway"]({b});
);
out geom tags;
(
  relation["landuse"="orchard"]({b});
  relation["landuse"="farmland"]({b});
  relation["natural"~"^(bare_rock|scree)$"]({b});
);
out geom;
"""
BUILDINGS = """[out:json][timeout:240];
(
  way["building"]({b});
  relation["building"]({b});
  node["amenity"="place_of_worship"]({b});
  way["amenity"="place_of_worship"]({b});
  node["man_made"="lighthouse"]({b});
  way["man_made"="lighthouse"]({b});
  way["landuse"="residential"]({b});
);
out geom tags;
"""


REGIONS = '["boundary"="administrative"]["admin_level"~"^(4|6|7)$"]'
NATIONS = '["boundary"="administrative"]["admin_level"="2"]'
MAX_ASKS = 8                  # most places asked which country they are in (there is one per country that was missed)


def _ask(query, out):
    """fetch() of a temporary file and its elements. An answer with an error and nothing in it is not one."""
    fetch(query, out)
    d = json.loads(out.read_text(encoding="utf-8"))
    if "error" in str(d.get("remark", "")) and not d["elements"]:
        out.unlink()
        raise SystemExit(f"{out.name}: {d['remark']}")
    return d


def _road_points():
    """Points (local) of the roads of osm.json up to 500 m outside the window, one for each 100 m square."""
    if not M.OSM_REAL.exists():
        return np.empty((0, 2))
    ll = [(p["lon"], p["lat"]) for e in json.loads(M.OSM_REAL.read_text(encoding="utf-8"))["elements"]
          if e["type"] == "way" and "highway" in e.get("tags", {}) for p in e.get("geometry", ())]
    if not ll:
        return np.empty((0, 2))
    w = M.WIN
    x, y = M.to_utm().transform(*np.array(ll).T)
    p = np.column_stack([x - w["x0"], y - w["y0"]])
    p = p[((p >= -500) & (p <= (w["w"] + 500, w["h"] + 500))).all(1)]
    return p[np.sort(np.unique(np.floor(p / 100), axis=0, return_index=True)[1])]


def fetch_boundaries(out):
    """Administrative boundaries with full geometry (the whole ring is needed to know on which side of the border each
    point is): the regions, provinces and districts (4, 6, 7) that touch the window or contain its centre, and the
    national boundary (2) of the countries that need it, where the region does not say the country (border_map.Areas):
    - a country that touches the window + 1 km and has no region (level 4) with a code among those, as Portugal, Slovenia
      or San Marino, and the Vatican, which the region around it takes in;
    - a country where a road, or the centre of the window, is in no region with a code.
    The national ones of the other countries are not downloaded (they are megabytes, and nothing would change)."""
    if out.exists():
        print(f"{out.name}: already there ({out.stat().st_size / 1e6:.1f} MB)")
        return
    import border_map
    w = M.WIN
    lon, lat = M.to_lonlat().transform(w["x0"] + w["w"] / 2, w["y0"] + w["h"] / 2)
    temps = []

    def temp(name):
        temps.append(out.with_name(f"boundaries_{name}.json"))
        temps[-1].unlink(missing_ok=True)
        return temps[-1]

    def geometry(ids, name):
        return _ask("[out:json][timeout:300];(" + "".join(f"rel({i});" for i in ids) + ");out geom;", temp(name))

    try:
        ids = _ask(f"[out:json][timeout:120];relation{REGIONS}({bbox(500)})->.b;is_in({lat:.6f},{lon:.6f})->.a;"
                   f"rel(pivot.a){REGIONS}->.c;relation{NATIONS}({bbox(1000)})->.n;(.b;.c;.n;);out ids tags;",
                   temp("ids"))["elements"]
        regions = sorted({e["id"] for e in ids if e["tags"].get("admin_level") != "2"})
        nations = {e["id"]: e["tags"]["ISO3166-1"] for e in ids
                   if e["tags"].get("admin_level") == "2" and e["tags"].get("ISO3166-1")}     # not the lines between two
        d = geometry(regions, "regions") if regions else dict(elements=[])
        d["national"] = True                        # the mark that the national boundaries were asked for
        coded = {e["tags"]["ISO3166-2"][:2] for e in d["elements"]
                 if e["tags"].get("admin_level") == "4" and e["tags"].get("ISO3166-2")}
        missing = sorted(i for i, c in nations.items() if c not in coded)
        if missing:
            d["elements"] += geometry(missing, "nations")["elements"]
        # roads in no region of a country that has regions elsewhere (or a country not seen above): ask where they are
        rest = np.vstack([_road_points(), [(w["w"] / 2, w["h"] / 2)]])
        for k in range(MAX_ASKS):
            rest = rest[border_map.Areas(d).codes(rest) == ""]
            if not len(rest):
                break
            p = rest[0]
            plon, plat = M.to_lonlat().transform(w["x0"] + p[0], w["y0"] + p[1])
            found = _ask(f"[out:json][timeout:120];is_in({plat:.6f},{plon:.6f})->.a;rel(pivot.a){NATIONS};out ids tags;",
                         temp(f"at{k}"))["elements"]
            new = sorted({e["id"] for e in found if e["tags"].get("ISO3166-1")} - {e["id"] for e in d["elements"]})
            if new:
                d["elements"] += geometry(new, f"nation{k}")["elements"]
            rest = rest[np.hypot(*(rest - p).T) > 2000]         # what is left there has no country: sea, mostly
        if not d["elements"]:
            raise SystemExit("no administrative boundaries found around the window: Overpass probably answered without its "
                             "area database. Repeat fetch_osm.py (it keeps what it already downloaded). If the window really "
                             f'has none (open sea), write {{"elements": [], "national": true}} into {out}')
        queries = [t.with_suffix(".overpassql") for t in temps]
        out.with_suffix(".overpassql").write_text(
            "".join(f"// query {k + 1}\n{q.read_text(encoding='utf-8')}\n" for k, q in enumerate(q for q in queries if q.exists())),
            encoding="utf-8")
        part = out.with_suffix(".part")
        part.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        part.replace(out)
        national = [e["tags"].get("ISO3166-1") for e in d["elements"] if e["tags"].get("admin_level") == "2"]
        print(f"{out.name}: {len(d['elements'])} boundaries, {out.stat().st_size / 1e6:.1f} MB"
              + (f" (national: {', '.join(national)})" if national else ""))
    finally:
        for t in temps:
            t.unlink(missing_ok=True)
            t.with_suffix(".overpassql").unlink(missing_ok=True)


def extras() -> bool:
    """The optional files that the options of the map ask for, each on its own: one that fails does not stop the other.
    False if any is missing. A file already there is not asked for again, even with nothing in it."""
    wanted = []
    if getattr(M.C, "POWER_LINES", True) not in (None, False):
        wanted.append((M.OSM_POWER, osm.power))
    if getattr(M.C, "SPEED_CAMERAS", {}) not in (None, False):
        wanted.append((M.OSM_SPEEDCAMS, osm.speed_cameras))
    if getattr(M.C, "CAR_PARKS", {}) not in (None, False):
        wanted.append((M.OSM_CARPARKS, osm.car_parks))
    fences = barriers.options(M.C)
    if fences is not None and fences["osm"]:
        wanted.append((M.OSM_BARRIERS, osm.barriers))
    ok = True
    for path, get in wanted:
        try:
            get()
        except SystemExit as e:              # optional: the build goes on without it
            print(f"WARNING: {path.name} NOT downloaded: {e}")
            ok = False
    return ok


def main():
    if "--extras" in sys.argv:               # only the optional files (the "extras" step of rebuild.ps1)
        if not extras():
            sys.exit(1)
        return
    fetch(MAIN.format(b=bbox(3000)), M.OSM_REAL)
    fetch(BUILDINGS.format(b=bbox(300)), M.OSM_BUILDINGS)
    try:
        water_areas()
    except SystemExit as e:                  # the build asks for them again, and goes on without them
        print(f"WARNING: water_areas.json NOT downloaded: {e}")
    extras()
    try:
        fetch_boundaries(M.DATA / "osm" / "boundaries.json")
    except SystemExit as e:                  # the boundaries are needed (sign style, region signs): do not go on without
        raise SystemExit(f"boundaries.json NOT downloaded: {e}\nosm.json and buildings.json are done; Overpass often "
                         "answers 502/504 for minutes. Run fetch_osm.py again until it ends without this message.")


if __name__ == "__main__":
    main()
