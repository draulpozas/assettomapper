"""Downloads from OpenStreetMap (Overpass) the data the toolkit uses for the window of the active map.

Usage:  .venv\\Scripts\\python.exe tools\\fetch_osm.py [--map <id>] [--extras]
Output: maps/<id>/data/osm/osm.json        roads, rivers, land use, villages, peaks and passes (window + 3 km)
        maps/<id>/data/osm/boundaries.json region, province and district boundaries crossing the window or
                                           containing its centre (full geometry)
        maps/<id>/data/osm/water_areas.json lakes, reservoirs and wide rivers stored as a relation (window + 1 km)
        maps/<id>/data/osm/power.json      overhead power lines and their supports (window + 1 km)
        maps/<id>/data/osm/barriers.json   walls, fences, hedges, their gates and the footways (window + 200 m)
                                           --extras: only these two optional files, those that their option asks for
        maps/<id>/data/osm/buildings.json  buildings, churches, lighthouses and residential areas (window + 300 m)
        and the .overpassql queries used, to repeat them by hand if needed.
The window comes from maps/<id>/config.py (WINDOW, CRS). A file that already exists is not downloaded again
(delete it to update it: the way ids of WAY_INCLUDE can change between downloads).
Download provider: tools/providers/osm.py (Overpass servers: OVERPASS_URLS in the config).
"""
from __future__ import annotations

import json
import sys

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
  relation["landuse"="farmland"]["trees"]({b});
  relation["landuse"="farmland"]["crop"]({b});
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


def fetch_boundaries(out):
    """Administrative boundaries (region 4, province 6, district 7) that touch the window or contain its centre,
    with full geometry (the whole ring is needed to know on which side of the border each point is). The ones that
    contain the centre give the country of a window that lies inside one region (automatic sign style)."""
    if out.exists():
        print(f"{out.name}: already there ({out.stat().st_size / 1e6:.1f} MB)")
        return
    w = M.WIN
    lon, lat = M.to_lonlat().transform(w["x0"] + w["w"] / 2, w["y0"] + w["h"] / 2)
    sel = '["boundary"="administrative"]["admin_level"~"^(4|6|7)$"]'
    ids_q = (f'[out:json][timeout:120];relation{sel}({bbox(500)})->.b;is_in({lat:.6f},{lon:.6f})->.a;'
             f'rel(pivot.a){sel}->.c;(.b;.c;);out ids tags;')
    tmp = out.with_name("boundaries_ids.json")
    fetch(ids_q, tmp)
    ids = sorted({e["id"] for e in json.loads(tmp.read_text(encoding="utf-8"))["elements"]})
    tmp.unlink(); tmp.with_suffix(".overpassql").unlink(missing_ok=True)
    if not ids:
        raise SystemExit("no administrative boundaries found around the window: Overpass probably answered without its "
                         "area database. Repeat fetch_osm.py (it keeps what it already downloaded). If the window really "
                         f"has none (open sea), write {{\"elements\": []}} into {out}")
    fetch("[out:json][timeout:300];(" + "".join(f"rel({i});" for i in ids) + ");out geom;", out)


def extras() -> bool:
    """The optional files that the options of the map ask for, each on its own: one that fails does not stop the other.
    False if any is missing. A file already there is not asked for again, even with nothing in it."""
    wanted = []
    if getattr(M.C, "POWER_LINES", True) not in (None, False):
        wanted.append((M.OSM_POWER, osm.power))
    if getattr(M.C, "SPEED_CAMERAS", {}) not in (None, False):
        wanted.append((M.OSM_SPEEDCAMS, osm.speed_cameras))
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
