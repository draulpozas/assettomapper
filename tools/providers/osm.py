"""OpenStreetMap through the Overpass API.

The list of servers can be set per map with OVERPASS_URLS = [url, ...] in config.py (default: the public ones below);
a server that fails passes straight to the next one; there is a wait only after every server has failed.
"""
from __future__ import annotations

import functools
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import mapcfg as M

# Overpass servers: a failed one passes straight to the next (the main one often gives 502 / 504)
CREDIT = "Roads, land use and buildings © OpenStreetMap contributors (ODbL)"      # required by the ODbL
# Measured 2026-12-19: openstreetmap.fr answered a 20 x 20 km query in 6 s with current data worldwide, while the
# main server and mail.ru gave 502/504 on it. kumi.systems serves months-old data without saying so and
# private.coffee returned errors, so both are left out; set them in OVERPASS_URLS if you want them.
DEFAULT_URLS = ["https://overpass.openstreetmap.fr/api/interpreter", "https://overpass-api.de/api/interpreter",
                "https://lz4.overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
URLS = list(getattr(M.C, "OVERPASS_URLS", None) or DEFAULT_URLS)
URL = URLS[0]


def bbox(margin):
    """(south, west, north, east) in degrees covered by the window + margin (m)."""
    w = M.WIN
    tr = M.to_lonlat()
    xs = (w["x0"] - margin, w["x0"] + w["w"] + margin)
    ys = (w["y0"] - margin, w["y0"] + w["h"] + margin)
    pts = [tr.transform(x, y) for x in xs for y in ys]
    lon = [p[0] for p in pts]; lat = [p[1] for p in pts]
    return f"{min(lat):.4f},{min(lon):.4f},{max(lat):.4f},{max(lon):.4f}"


def _host(url):
    return urllib.parse.urlparse(url).netloc


def _snippet(raw):
    t = " ".join(raw.decode("utf-8", "replace").split())
    return t[:150] + ("…" if len(t) > 150 else "")


def _get(url, data, banned):
    """One request. Returns (parsed, raw), or raises with a short reason; adds the server to `banned` when it refuses us."""
    try:
        req = urllib.request.Request(url, data=data, headers={"User-Agent": "AssettoMapper-osm-tool/0.1"})
        raw = urllib.request.urlopen(req, timeout=300).read()
    except urllib.error.HTTPError as e:
        why = f"HTTP {e.code}" + (f" {e.reason}" if e.reason else "")
        body = _snippet(e.read() or b"")
        if body:
            why += f" ({body})"
        if e.code == 403 or re.search(r"banned|blocked", body, re.I):
            banned.add(url)
        raise RuntimeError(why) from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"cannot connect: {e.reason}") from None
    try:
        return json.loads(raw), raw
    except ValueError:
        if re.search(rb"banned|blocked|forbidden", raw[:2000], re.I):
            banned.add(url)
        raise RuntimeError("empty answer" if not raw.strip() else f"not JSON: {_snippet(raw)}") from None


@functools.cache
def _scene():
    from providers import osm_file
    return osm_file.File(M.SCENE_OSM)


WAITS = (5, 10, 15, 30, 60)                 # s waited after each round in which every server failed


def fetch(query, out, tries=len(WAITS) + 1):
    """Download `query` into `out`. `tries` = rounds through the server list (OVERPASS_URLS): a server that fails
    passes straight to the next one, and only when every server of a round has failed is there a wait, 30, 60, 90 s...,
    before the next round starts again with the first one."""
    if out.exists():
        print(f"{out.name}: already there ({out.stat().st_size / 1e6:.1f} MB)")
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".overpassql").write_text(query, encoding="utf-8")
    if M.SCENE_OSM:                                 # a test map drawn in an .osm file: it answers the query
        d = _scene().answer(query)
        out.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        print(f"{out.name}: {len(d['elements'])} elements, from {M.SCENE_OSM.name}")
        return
    data = urllib.parse.urlencode({"data": query}).encode()
    d, raw, banned = None, None, set()              # servers that answered "banned" / 403 are not used again
    for rnd in range(tries):
        live = [u for u in URLS if u not in banned]
        if not live:
            break
        if rnd:
            wait = WAITS[min(rnd, len(WAITS)) - 1]
            print(f"  every server failed (round {rnd}/{tries}); waiting {wait} s before trying them again", flush=True)
            time.sleep(wait)
        for url in live:
            try:
                d, raw = _get(url, data, banned)
                break
            except Exception as e:                   # Overpass limits the load: the next server
                print(f"  round {rnd + 1}/{tries}, {_host(url)}: {e}"
                      + ("; this server will not be used again" if url in banned else ""), flush=True)
        if d is not None:
            break
    if d is None:
        raise SystemExit(f"could not download {out.name} from Overpass after {tries} rounds through the servers"
                         + (f" (refused: {', '.join(_host(u) for u in sorted(banned))})" if banned else "")
                         + ". Nothing is lost: the files already downloaded are kept; run fetch_osm.py again later"
                         " (the public servers are often overloaded), or set other servers in OVERPASS_URLS")
    out.write_bytes(raw)
    print(f"{out.name}: {len(d['elements'])} elements, {len(raw) / 1e6:.1f} MB")


WATER_AREAS = M.DATA / "osm" / "water_areas.json"


def water_areas(tries=len(WAITS) + 1):
    """Lakes, reservoirs and wide rivers that OSM stores as a relation, with their members: the big ones and those with
    islands. In a file of their own, so that a map already made gets them without downloading osm.json again (its way ids
    may change). Raises SystemExit if they cannot be downloaded."""
    fetch('[out:json][timeout:180];relation["natural"="water"]["type"="multipolygon"]({b});out geom;'.format(b=bbox(1000)),
          WATER_AREAS, tries)
    d = json.loads(WATER_AREAS.read_text(encoding="utf-8"))
    if "error" in str(d.get("remark", "")) and not d["elements"]:       # the server gave up: an empty answer that is not one
        WATER_AREAS.unlink()
        raise SystemExit(f"{WATER_AREAS.name}: {d['remark']}")


DAMS = M.DATA / "osm" / "dams.json"
VIEWPOINTS = M.DATA / "osm" / "viewpoints.json"


def dams():
    """Dams, and the rivers and streams near the window, in a file of their own."""
    fetch('[out:json][timeout:120];(way["waterway"="dam"]({b});way["man_made"="dam"]({b});'
          'way["waterway"~"^(river|stream)$"]({b}););out geom tags;'.format(b=bbox(1000)), DAMS)


def viewpoints():
    """Viewpoints, car parks and rest areas, in a file of their own."""
    fetch('[out:json][timeout:120];(node["tourism"="viewpoint"]({b});way["tourism"="viewpoint"]({b});'
          'node["amenity"="parking"]({b});way["amenity"="parking"]({b});way["highway"="rest_area"]({b});'
          'node["highway"="rest_area"]({b}););out geom tags;'.format(b=bbox(200)), VIEWPOINTS)


def power(tries=2):                         # optional data: give up sooner
    """Overhead power lines around the window and the towers and poles on them, in a file of their own, so that a map
    already made gets them without downloading osm.json again. Raises SystemExit if they cannot be downloaded."""
    fetch(('[out:json][timeout:180];way["power"~"^(line|minor_line)$"]({b})->.w;.w out tags geom;'
           'node(w.w)["power"~"^(tower|pole|portal)$"];out;').format(b=bbox(1000)), M.OSM_POWER, tries)
    d = json.loads(M.OSM_POWER.read_text(encoding="utf-8"))
    if "error" in str(d.get("remark", "")) and not d["elements"]:
        M.OSM_POWER.unlink()
        raise SystemExit(f"{M.OSM_POWER.name}: {d['remark']}")


def speed_cameras(tries=2):                 # optional data: give up sooner
    """Speed cameras (nodes highway=speed_camera) and the enforcement relations (average-speed sections, red-light
    cameras) with their member nodes, in a file of their own. Raises SystemExit if they cannot be downloaded."""
    fetch(('[out:json][timeout:120];node["highway"="speed_camera"]({b});out;'
           'rel["type"="enforcement"]({b})->.r;.r out body;node(r.r);out;').format(b=bbox(200)),
          M.OSM_SPEEDCAMS, tries)
    d = json.loads(M.OSM_SPEEDCAMS.read_text(encoding="utf-8"))
    if "error" in str(d.get("remark", "")) and not d["elements"]:
        M.OSM_SPEEDCAMS.unlink()
        raise SystemExit(f"{M.OSM_SPEEDCAMS.name}: {d['remark']}")


def barriers(tries=2):                      # optional data: give up sooner
    """Walls, fences and hedges around the window, the gates on them and the footways (osm.json has no footways, and a
    barrier is open where one crosses it), in a file of their own. Raises SystemExit if they cannot be downloaded."""
    fetch(('[out:json][timeout:180];way["barrier"~"^(wall|fence|hedge|retaining_wall)$"]({b})->.w;.w out tags geom;'
           'node(w.w)["barrier"="gate"];out;'
           'way["highway"~"^(footway|path|cycleway|steps|pedestrian|bridleway)$"]({b});out tags geom;').format(b=bbox(200)),
          M.OSM_BARRIERS, tries)
    d = json.loads(M.OSM_BARRIERS.read_text(encoding="utf-8"))
    if "error" in str(d.get("remark", "")) and not d["elements"]:
        M.OSM_BARRIERS.unlink()
        raise SystemExit(f"{M.OSM_BARRIERS.name}: {d['remark']}")
