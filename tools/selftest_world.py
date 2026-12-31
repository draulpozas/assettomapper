"""Checks the reserve of the places that no country serves: the sources of countries/_world, tools/providers/worlddem.py and what a new
map takes there. Invented services that answer a known terrain, no downloads (some seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_world.py
  1. pieces: the heights in the colours of a tile, the addresses, the zoom, the licences, the UTM zones;
  2. tiles: each height in its place, and what the service copied from a coarser model does not count;
  3. GeoTIFF of one degree and of the whole world, on both sides of the equator, read by ranges;
  4. holes: a second model at another height leaves no step, a large one goes back to its own height, and nothing goes below the sea;
  5. the chain of sources: what each one gives, the sea, and what fetch_dem.py writes for the credits and the grade lines;
  6. the index: which source a place takes, and what the note says;
  7. what a new map and "auto" take in a country without sources, or in none;
  8. a coarse photo: asked for at its own resolution, small blocks, and no widths measured on it.
"""
from __future__ import annotations

import contextlib
import gzip
import importlib
import io
import json
import math
import os
import re
import struct
import sys
import tempfile
import urllib.error
import urllib.parse
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image
from pyproj import Transformer

CRS, X0, Y0, SIDE = "EPSG:32733", 384000.0, 7999000.0, 3000.0       # 3 x 3 km in the southern hemisphere, around 18.1 S 13.9 E
BOX = (X0, Y0, X0 + SIDE, Y0 + SIDE)
TO = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)
LON, LAT = TO.transform(X0 + SIDE / 2, Y0 + SIDE / 2)
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


# ------------------------------------------------------------------------------ the invented terrain and its services
def ground(lon, lat):
    """Hills of some km and of some hundred metres, 400-800 m high."""
    x, y = (np.asarray(lon) - LON) * 105800, (np.asarray(lat) - LAT) * 110700
    return 600 + 120 * np.sin(x / 700) * np.cos(y / 900) + 25 * np.sin(x / 160 + y / 210)


def rough(lon, lat):
    """The same as a coarse model sees it: without the small hills."""
    x, y = (np.asarray(lon) - LON) * 105800, (np.asarray(lat) - LAT) * 110700
    return 600 + 120 * np.sin(x / 700) * np.cos(y / 900)


WORLD = {}                                  # what each host has: function(lon, lat) -> height
FILES = {}                                  # the GeoTIFF of each address
ASKED = []
NOWHERE = lambda url: urllib.error.HTTPError(url, 404, "not found", {}, None)


def tile(who, z, x, y):
    n = 2 ** z
    i, j = np.meshgrid((x + (np.arange(512) + 0.5) / 512) / n, (y + (np.arange(512) + 0.5) / 512) / n)
    h = WORLD[who](i * 360 - 180, np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * j)))))
    if h is None or np.isnan(h).all():
        return None
    v = np.round((h + 32768) * 256).astype(np.int64)
    out = io.BytesIO()
    Image.fromarray(np.stack([v >> 16, (v >> 8) & 255, v & 255], -1).astype(np.uint8)).save(out, "PNG")
    return out.getvalue()


def geotiff(height, x0, y0, px, nx, ny, epsg, geographic=False, nodata=np.nan):
    """A tiled GeoTIFF with its NW corner at x0, y0."""
    X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) * px, y0 - (np.arange(ny) + 0.5) * px)
    if not geographic:
        X, Y = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True).transform(X, Y)
    h = np.asarray(height(X, Y), np.float32)
    keys = (1, 1, 0, 3, 1024, 0, 1, 2 if geographic else 1, 1025, 0, 1, 1, 2048 if geographic else 3072, 0, 1, epsg)
    out = io.BytesIO()
    tifffile.imwrite(out, np.where(np.isnan(h), nodata, h).astype(np.float32), tile=(128, 128), compression="zlib", predictor=3,
                     extratags=[(33550, 12, 3, (px, px, 0.0), True), (33922, 12, 6, (0.0, 0.0, 0.0, x0, y0, 0.0), True),
                                (34735, 3, len(keys), keys, True)])
    return out.getvalue()


def urlopen(req, timeout=None):
    url, span = req.full_url, req.headers.get("Range")
    ASKED.append(url)
    who = urllib.parse.urlsplit(url).netloc.split(".")[0]
    if who.startswith("tiles"):
        data = tile(who, *map(int, re.findall(r"/(\d+)", url)))
    else:
        data = FILES.get(url)
    if data is None:
        raise NOWHERE(url)
    if span:
        a, b = map(int, re.findall(r"\d+", span))
        data = data[a:b + 1]
    return io.BytesIO(data)


def source(kind="cog", **kw):
    return dict(type=kind, label="L", credit="C") | kw


@contextlib.contextmanager
def reserve(elevation, options=None, orthophoto=None, **specs):
    """A folder of countries with these ones (their country.json) and this _world."""
    before = countries.COUNTRIES_DIR
    with tempfile.TemporaryDirectory(prefix="assettomapper_world_") as td:
        for c, spec in dict({"_world": None}, **specs).items():
            (Path(td) / c).mkdir()
            what = spec if spec else dict(options=options or {}, sources=dict(elevation=elevation) | (
                dict(orthophoto=orthophoto) if orthophoto else {}))
            (Path(td) / c / ("country.json" if spec else "sources.json")).write_text(
                json.dumps(dict(name=c) | spec if spec else what), encoding="utf-8")
        countries.COUNTRIES_DIR = Path(td)
        for cached in (W._file, W._tiff, W._exists, W.index):
            cached.cache_clear()
        try:
            yield countries.problems()
        finally:
            countries.COUNTRIES_DIR = before
            countries.problems()


def grid(step=5.0):
    n = int(SIDE / step)
    x, y = np.meshgrid(X0 + (np.arange(n) + 0.5) * step, Y0 + SIDE - (np.arange(n) + 0.5) * step)
    return TO.transform(x, y)


def quiet(f, *args, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = f(*args, **kw)
    return got, out.getvalue()


# ------------------------------------------------------------------------------ the checks
def piece_checks():
    print("1. pieces")
    im = io.BytesIO()
    Image.fromarray(np.array([[[128, 0, 0], [131, 232, 128], [127, 246, 0]]], np.uint8)).save(im, "PNG")
    check(W.heights(im.getvalue()).tolist() == [[0.0, 1000.5, -10.0]], "heights of three colours")
    u = "{lat10}_{lon10}/w{lon}s{lat}|{N}{E}"
    got = [W.cell_url(u, a, b) for a, b in ((45, 24), (-35, 18), (-1, -78), (0, 0))]
    check(got == ["p40_p20/w24s45|N45E024", "m40_p10/w18sm35|S35E018", "m10_m80/wm78sm1|S01W078", "p0_p0/w0s0|N00E000"], f"addresses of a degree {got}")
    s = dict(zoom=14)
    check([W.zoom_of(s, r, 47) for r in (5, 25, 100)] == [14, 12, 10], "the zoom of a step")
    yes = ["CC BY 4.0", "CC-BY-4.0", "CC0", "Licence Ouverte 2.0", "Open Government Licence v3.0", "dl-de/by-2-0", "Creative Commons Attribution 4.0"]
    no = ["CC BY-NC 4.0", "CC-BY-NC-SA", "Creative Commons NonCommercial", "CC BY-ND 4.0", "Survey Act of the country", ""]
    check([x for x in yes if not W.free(x)] == [] and [x for x in no if W.free(x)] == [], "which licences are the usual open ones")
    zones = {(47.1, 12.8): 25833, (45.6, 24.6): 25835, (-45, 168.7): 32759, (35.4, 138.7): 32654, (-18.1, 13.9): 32733, (10, 0.1): 32631}
    got = {k: locale_defaults.utm_crs(*k) for k in zones}
    check(all(got[k] == f"EPSG:{v}" for k, v in zones.items()), f"the UTM zone of places of the world {sorted(got.values())}")


def tile_checks():
    print("2. tiles")
    lon, lat = grid()
    WORLD["tiles"] = ground
    with reserve(dict(t=source("terrarium", url="https://tiles.org/{z}/{x}/{y}", zoom=14))) as wrong:
        s = countries.source("elevation", "t")
        off = np.abs(quiet(W.read, s, CRS, *BOX, 5.0)[0] - ground(lon, lat))
        check(not wrong and off.max() < 0.15, f"each height in its place: {off.max():.2f} m off at most")
    # the west half of the tiles is the coarse model: whole tiles are of the service, so inside a tile it is told by its heights
    half = lambda a, b: np.where(np.asarray(a) < LON, coarse_model(a, b), ground(a, b))
    coarse_model = lambda a, b: rough(a, b) + 6
    WORLD.update(tiles=half, tilesb=coarse_model)
    more = dict(b=source("terrarium", url="https://tilesb.org/{z}/{x}/{y}", zoom=14),
                t=source("terrarium", url="https://tiles.org/{z}/{x}/{y}", zoom=14, best=5, filler="b"))
    with reserve(more) as wrong:
        (a, said) = quiet(W.read, countries.source("elevation", "t"), CRS, *BOX, 5.0)
        west = lon < LON
        lost, kept = np.isnan(a)[west].mean(), np.isfinite(a)[~west].mean()
        check(not wrong and lost > 0.97 and kept > 0.97 and "is a copy of b" in said, f"the copy of the coarse model: {lost:.0%} out, {kept:.0%} of the rest stays")
    WORLD["tiles"] = lambda a, b: ground(a, b) + 0.0
    with reserve(more):
        a = quiet(W.read, countries.source("elevation", "t"), CRS, *BOX, 5.0)[0]
        check(np.isfinite(a).all(), "a model that differs from it stays whole")


def cog_checks():
    print("3. GeoTIFF")
    lon, lat = grid()
    base_lon, base_lat = math.floor(LON), math.floor(LAT)
    x, y = Transformer.from_crs("EPSG:4326", "EPSG:32733", always_xy=True).transform(LON, LAT)
    FILES["https://c.org/w13sm19.tif"] = geotiff(ground, x - 4500, y + 4500, 15.0, 600, 600, 32733)
    with reserve(dict(c=source(url="https://c.org/w{lon}s{lat}.tif", res=15))) as wrong:
        s = countries.source("elevation", "c")
        W.READ = 0
        off = np.abs(quiet(W.read, s, CRS, *BOX, 5.0)[0] - ground(lon, lat))
        check(not wrong and (base_lat, base_lon) == (-19, 13) and off.max() < 0.4, f"one for each degree, south of the equator: {off.max():.2f} m off at most")
    px = 1 / 3600
    FILES["https://g.org/world.tif"] = geotiff(ground, LON - 0.2, LAT + 0.2, px, 1440, 1440, 4326, geographic=True, nodata=3.4e38)
    with reserve(dict(g=source(url="https://g.org/world.tif", res=30))):
        W.READ = 0
        s = countries.source("elevation", "g")
        off = np.abs(quiet(W.read, s, CRS, *BOX, 5.0)[0] - ground(lon, lat))
        whole = len(FILES["https://g.org/world.tif"])
        check(off.max() < 1.5 and W.READ < 0.35 * whole, f"one in degrees: {off.max():.2f} m off at most, {W.READ / whole:.0%} of the file read")
        north = Transformer.from_crs("EPSG:4326", "EPSG:32633", always_xy=True).transform(LON, LAT)
        b = (north[0] - 500, north[1] - 500, north[0] + 500, north[1] + 500)
        got = quiet(W.read, s, "EPSG:32633", *b, 5.0)[0]
        check(abs(got[100, 100] - ground(LON, LAT)) < 1.5, "and for a map in another zone")


def hole_checks():
    print("4. holes")
    lon, lat = grid()
    true = ground(lon, lat).astype(np.float32)
    n = true.shape[0]
    i, j = np.mgrid[:n, :n] - n / 2
    r = np.hypot(i, j) * 5
    for what, radius in (("a hole of 300 m", 150), ("one of 2 km", 1000)):
        first = np.where(r < radius, np.nan, true).astype(np.float32)
        second = (rough(lon, lat) + 14).astype(np.float32)
        out = W.fill(first, second, 5.0, 15.0)
        ring = np.abs(r - radius) < 60
        slope = lambda a: np.hypot(*np.gradient(a, 5.0))[ring]
        step = np.percentile(slope(out) - slope(true), 99)
        plain = np.percentile(slope(np.where(np.isnan(first), second, first)) - slope(true), 99)
        check(np.isfinite(out).all() and step < 0.2 < plain, f"{what}, filled 14 m higher: {step:.2f} of false slope at its edge (as it comes, {plain:.1f})")
        check(np.array_equal(out[r > radius + 200], first[r > radius + 200]), "and away from it nothing moves")
    far = np.where(j * 5 > -1000, np.nan, true).astype(np.float32)
    out = W.fill(far, (rough(lon, lat) + 14).astype(np.float32), 5.0, 15.0)
    check(np.abs(out - rough(lon, lat) - 14)[:, -100:].max() < 0.01, "2 km away from the first model, the second one is at its own height")
    low = np.full_like(true, 3.0)
    out = W.fill(np.where(r < 400, np.nan, 3.0).astype(np.float32), low + np.where(r < 400, 0, 40), 5.0, 15.0)
    check(out.min() > 0, f"next to the sea the correction does not dig: {out.min():.1f} m at least")


def chain_checks():
    print("5. the chain of sources")
    lon, lat = grid()
    x, y = Transformer.from_crs("EPSG:4326", CRS, always_xy=True).transform(LON, LAT)
    # the tiles end 600 m east of the centre, the first GeoTIFF 400 m west of it; the second one is the sea from 1 km west on
    east = lambda d: (lambda f: lambda a, b: np.where((np.asarray(a) - LON) * 105800 > d, f(a, b), np.nan))
    n = 2 ** 14
    edge = (math.floor((LON + 180) / 360 * n) + 1) / n * 360 - 180
    WORLD["tiles"] = lambda a, b: ground(a, b) if np.min(a) >= edge - 1e-9 else np.full(np.shape(a), np.nan)
    FILES["https://c.org/w13sm19.tif"] = geotiff(east(-400)(ground), x - 4500, y + 4500, 15.0, 600, 600, 32733)
    shore = lambda a, b: np.where((np.asarray(a) - LON) * 105800 > -1000, rough(a, b) - 590, 0)
    lower = lambda f: lambda a, b: f(a, b) - 590
    FILES["https://c.org/w13sm19.tif"] = geotiff(lower(east(-400)(ground)), x - 4500, y + 4500, 15.0, 600, 600, 32733)
    tiles = WORLD["tiles"]
    WORLD["tiles"] = lambda a, b: tiles(a, b) - 590
    FILES["https://g.org/world.tif"] = geotiff(shore, LON - 0.2, LAT + 0.2, 1 / 3600, 1440, 1440, 4326, geographic=True)
    ring = dict(res=25, label="ring")
    some = dict(t=source("terrarium", url="https://tiles.org/{z}/{x}/{y}", zoom=14, best=5, fallback="c", credit="Credit T", horizon=ring),
                c=source(url="https://c.org/w{lon}s{lat}.tif", res=15, fallback="g", smooth=3, credit="Credit C"),
                g=source(url="https://g.org/world.tif", res=30, sea="zero", smooth=5, credit="Credit G"))
    with reserve(some, None, dict(p=dict(url="https://p.org/w", layer="s", credit="P"))) as wrong:
        M.C.ORTHO = "p"
        s = countries.source("elevation", "t")
        (out, parts), said = quiet(W.chain, s, CRS, *BOX, 5.0)
        share = {p.name: float(p.mask.mean()) for p in parts}
        sea = np.isnan(out)
        d = (lon - LON) * 105800
        check(not wrong and list(share) == ["t", "c", "g"] and abs(sum(share.values()) + sea.mean() - 1) < 1e-6
              and sea[d < -1100].all() and not sea[d > -900].any(), f"each one where the ones before end, and the sea: {share}")
        M.C.DEM_SOURCE = "t"
        fetch_dem = importlib.reload(importlib.import_module("fetch_dem"))
        _, said = quiet(fetch_dem.main)
        meta = json.loads(M.DEM_META.read_text(encoding="utf-8"))
        z, coarse, wet = (np.load(M.DEM / f)[::-1] for f in ("mdt05.npy", "coarse.npy", "sea.npy"))
        check(set(meta["used"]) == {"t", "c", "g"} and set(np.unique(coarse)) == {1, 3, 5} and coarse.shape == z.shape and np.isfinite(z).all()
              and z[wet].max() < 0 and meta["sea"] and "relief from: " in said, f"fetch_dem.py: {meta['used']}, floor of the sea at {z[wet].min():.0f} m")
        check("Credit T and Credit C and Credit G" in providers.credits(), f"the credits: {providers.credits()[:80]}")
        M.C.HORIZON = dict(km=1)
        horizon = importlib.reload(importlib.import_module("horizon"))
        quiet(horizon.fetch_dem)
        h = np.load(horizon.DEM_NPY)
        check(np.isfinite(h).all() and h[:, 0].max() == 0 and h.max() > 50, f"the ring of HORIZON: {h.shape}, the sea at {np.unique(h[:, 0])[:3]} m, up to {h.max():.0f} m")
        horizon.DEM_NPY.unlink()
        del M.C.HORIZON
    build_track_check()
    for f in M.DEM.iterdir():
        f.unlink()
    with reserve(dict(some, t=some["t"] | dict(fallback="nowhere"))) as wrong:
        check(len(wrong) == 1 and wrong[0].startswith("countries/_world/sources.json: sources.elevation.t.fallback: unknown source"), f"a mistake: {wrong}")
    del M.C.DEM_SOURCE
    M.C.ORTHO = None


def build_track_check():
    """How much more the grade line of a road is smoothed, without the rest of build_track.py."""
    import ast
    tree = ast.parse((Path(__file__).parent / "build_track.py").read_text(encoding="utf-8"))
    code = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "coarseness"]
    import relief
    space = dict(np=np, M=M, relief=importlib.reload(relief), _COARSE=None)
    exec(compile(ast.Module(code, []), "coarseness", "exec"), space)
    at = lambda *xs: np.array([[x, 500.0] for x in xs])
    got = [space["coarseness"](at(*xs)) for xs in ((1900, 1950), (-400, -300), (-300, 1900))]
    check(got[1] > got[0] >= 1 and got[0] < got[2] < got[1], f"grade lines smoothed {got[0]:.1f}, {got[1]:.1f} and {got[2]:.1f} times as much, by the relief under each road")


def pmtiles(entries, zoom):
    """A PMTiles file with one directory: {(x, y): data} at a zoom."""
    ids, blobs = [], []
    for (x, y), data in entries.items():
        n, d, s, a, b = (4 ** zoom - 1) // 3, 0, 2 ** zoom // 2, x, y
        while s:
            rx, ry = int(bool(a & s)), int(bool(b & s))
            d += s * s * ((3 * rx) ^ ry)
            if not ry:
                if rx:
                    a, b = s - 1 - a, s - 1 - b
                a, b = b, a
            s //= 2
        ids.append(n + d); blobs.append(gzip.compress(json.dumps(data).encode()))
    order = np.argsort(ids)
    ids, blobs = [ids[i] for i in order], [blobs[i] for i in order]

    def varint(v):
        out = b""
        while v > 127:
            out, v = out + bytes([v & 127 | 128]), v >> 7
        return out + bytes([v])
    cols = [len(ids)] + [b - a for a, b in zip([0] + ids, ids)] + [1] * len(ids) + [len(b) for b in blobs] + [1] + [0] * (len(ids) - 1)
    root = gzip.compress(b"".join(map(varint, cols)))
    body = b"".join(blobs)
    at = 127 + len(root)
    head = b"PMTiles\x03" + struct.pack("<8Q", 127, len(root), at, 0, at, 0, at, len(body)) + bytes(24) + bytes([1, 2, 2, 0, zoom, zoom]) + bytes(25)
    return head + root + body


def index_checks():
    print("6. the index")
    model = lambda res, licence, who: dict(name=who, website=f"https://{who}.org", license=licence, producer=who, producer_short=None, resolution=res)
    at = lambda lat, lon: W._tile_of(lat, lon, 12)
    fine, licensed = (47.0, 12.8), (35.4, 138.7)
    FILES["https://i.org/index"] = pmtiles({at(*fine): dict(a=model(1, "CC BY 4.0", "Tirol"), w=model(30, "CC BY 4.0", "World")),
                                            at(*licensed): dict(b=model(5, "Survey Act", "Japan")), at(45.6, 24.6): dict(w=model(30, "CC BY", "World"))}, 12)
    FILES["https://c.org/w24s45.tif"] = b"x"
    WORLD["tiles"] = lambda a, b: np.full(np.shape(a), 5.0) if abs(np.mean(b) + 45) < 0.1 else None
    some = dict(t=source("terrarium", url="https://tiles.org/{z}/{x}/{y}", zoom=14, best=5, index="https://i.org/index", fallback="c", credit="Tiles"),
                c=source(url="https://c.org/w{lon}s{lat}.tif", res=15, fallback="g"), g=source(url="https://g.org/world.tif", res=30))
    with tempfile.TemporaryDirectory(prefix="assettomapper_index_") as td, reserve(some, dict(DEM_SOURCE="t")) as wrong:
        before, W.CACHE = W.CACHE, Path(td)
        try:
            got = {w: W.best_at([p]) for w, p in (("fine", fine), ("licensed", licensed), ("coarse", (45.6, 24.6)), ("new tile", (-45.0, 168.7)), ("no degree", (30.0, 100.0)))}
            check(not wrong and {k: v[0] for k, v in got.items()} == {"fine": "t", "licensed": "t", "coarse": "c", "new tile": "t", "no degree": "g"},
                  f"which one: {({k: v[0] for k, v in got.items()})}")
            say = {k: W.expect(*v) for k, v in got.items()}
            check("1 m (Tirol): as good as" in say["fine"] and "licence" not in say["fine"] and "licence is not one of the usual" in say["licensed"]
                  and "15 m (no national model" in say["coarse"] and "5 m or better" in say["new tile"] and "30 m" in say["no degree"], "what the note says of each")
            asked = len(ASKED)
            W.index.cache_clear()
            check(W.best_at([fine])[0] == "t" and len(ASKED) == asked, "the index is kept on disk")
            (Path(td) / "i.org_index").unlink()
            W.index.cache_clear()
            data = FILES.pop("https://i.org/index")
            check(W.best_at([(45.6, 24.6)])[0] == "c", "without the index, the tiles say it")
            FILES["https://i.org/index"] = data
            W.index.cache_clear()
            x, y = Transformer.from_crs("EPSG:4326", "EPSG:25833", always_xy=True).transform(fine[1], fine[0])
            c = W.credit_of(countries.source("elevation", "t"), "EPSG:25833", x - 500, y - 500, x + 500, y + 500)
            check(c == "Tiles: © Tirol (CC BY 4.0)", f"the credit names the models there: {c}")
        finally:
            W.CACHE = before


def place_checks():
    print("7. what a new map takes")
    some = dict(t=source(url="https://g.org/world.tif", res=15))
    photo = dict(p=dict(url="https://p.org/w", layer="s", crs="EPSG:3857", res=10, credit="P"))
    d = 0.1
    box = lambda a, b, w=d: [[[a, b], [a + w, b], [a + w, b + d], [a, b + d]]]
    own = dict(sources=dict(elevation=dict(e=source("wcs", url="https://e.org/w", layer="d")), orthophoto=dict(o=dict(url="https://e.org/p", layer="s", credit="O"))),
               new_map=dict(area=box(LON - d, LAT - d / 2), options=dict(DEM_SOURCE="e", ORTHO="o")))
    bare = dict(new_map=dict(area=box(LON, LAT - d / 2)))
    half = dict(sources=dict(orthophoto=dict(h=dict(url="https://h.org/p", layer="s", credit="H"))), new_map=dict(area=box(LON + d, LAT - d / 2), options=dict(ORTHO="h")))
    x, y = Transformer.from_crs("EPSG:4326", CRS, always_xy=True).transform(LON, LAT)
    ask = lambda dx, dy=0, c=None: locale_defaults.propose_window(x + dx - 500, y + dy - 500, 1000, 1000, CRS, c)
    with reserve(some, dict(DEM_SOURCE="t", ORTHO="p"), photo, XA=own, XB=bare, XC=half) as wrong:
        W.best_at, before = (lambda points: ("t", [])), W.best_at
        try:
            world_, auto = dict(DEM_SOURCE="t", ORTHO="p"), dict(DEM_SOURCE="auto", ORTHO="auto")
            for what, args, want, says in (
                    ("in no country", (0, 30000), world_, "no sources of a country for this place: relief t, 15 m"),
                    ("in one without sources", (5000,), world_, "XB: no sources of its own"),
                    ("in one with a photo only", (15800,), dict(DEM_SOURCE="t", ORTHO="h"), "XC: no source of its own"),
                    ("in one with both", (-5000,), dict(DEM_SOURCE="e", ORTHO="o"), "XA: "),
                    ("between one with sources and one without", (0,), auto, "Crosses a border: XB (t, p) and XA (e, o)"),
                    ("the one with sources chosen by hand, far from it", (0, 30000, "xa"), dict(DEM_SOURCE="e", ORTHO="o"), "XA: ")):
                p = ask(*args)
                right = ("driving on the right" in p["notes"][0]) == (want["DEM_SOURCE"] != "e")
                check(not wrong and p["options"] == want and says in p["notes"][0] and right, f"{what}: {p['options']}; {p['notes'][0][:120]}")
            import sources_union
            names = {k: sources_union.share(k, 0, 0, 50.0, 60, 60).names for k in locale_defaults.KINDS}
            check(sorted(names["elevation"]) == ["e", "t"] and sorted(names["orthophoto"]) == ["o", "p"], f'"auto" on that border: {names}')
        finally:
            W.best_at = before


def photo_checks():
    print("8. a coarse photo")
    from providers import ortho
    asked = []

    def wms(url):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        w, h = int(q["WIDTH"]), int(q["HEIGHT"])
        asked.append((w, h, q["CRS"]))
        out = io.BytesIO()
        g = np.linspace(40, 200, w)[None, :, None] * np.ones((h, 1, 3))
        Image.fromarray(g.astype(np.uint8)).save(out, "JPEG", quality=95)
        return out.getvalue()
    for crs in ("EPSG:3857", CRS):
        with reserve(dict(t=source(url="https://g.org/world.tif")), None, dict(p=dict(url="https://p.org/w", layer="s", crs=crs, res=10, credit="P"))):
            M.C.ORTHO = "p"
            importlib.reload(ortho)
            ortho._get = wms
            im = Image.open(io.BytesIO(ortho.block(X0, Y0, 512)))
            check(im.size == (512, 512) and max(asked[-1][:2]) < 130, f"in {crs}: asked for {asked[-1][0]} x {asked[-1][1]} px, given at 512")
            check([ortho.most_px(0, 0, n) for n in (2048, 256)] == [512, 256] and not ortho.fine([10.0], [10.0]).any(), "blocks of 512 px, or fewer, and nothing to measure on them")
    with reserve(dict(t=source(url="https://g.org/world.tif")), None, dict(p=dict(url="https://p.org/w", layer="s", crs=CRS, res=10, credit="P"))):
        importlib.reload(ortho)
        way = lambda y, a, b, **t: dict(type="way", tags=dict(highway="tertiary", **t), geometry=[
            dict(zip(("lon", "lat"), TO.transform(M.WIN["x0"] + x, M.WIN["y0"] + y))) for x in (a, b)])
        M.OSM.parent.mkdir(parents=True, exist_ok=True)
        M.OSM.write_text(json.dumps(dict(elements=[way(300, 0, 500, width="4.5 m"), way(300, 500, 1000), way(700, 0, 1000, width="16'")])), encoding="utf-8")
        line = lambda k, y: dict(id=k, ref=f"R{k}", cls="tertiary", pts=[[x, y] for x in range(0, 1001, 5)], ends=[None, None], length=1000)
        M.NETWORK.write_text(json.dumps(dict(window=M.WIN, sections=dict(tertiary=dict(hw=3.0)), nodes=[], strokes=[line(0, 300), line(1, 700)])), encoding="utf-8")
        road_widths = importlib.import_module("road_widths")
        _, said = quiet(road_widths.main)
        got = json.loads(road_widths.OUT.read_text(encoding="utf-8"))["widths"]
        check(list(got) == ["R0"] and [w for *_, w in got["R0"]] == [4.5] * 5 + [6.0] * 5 and "nothing measured on the photo" in said,
              f"widths of OpenStreetMap, and of the class where it has none: {[w for *_, w in got.get('R0', [])]}")
        M.NETWORK.unlink()
    with reserve(dict(t=source(url="https://g.org/world.tif")), None, dict(p=dict(url="https://p.org/w", layer="s", crs=CRS, credit="P"))):
        importlib.reload(ortho)
        ortho._get = wms
        ortho.block(X0, Y0, 700)
        check(asked[-1][0] == 700 and ortho.most_px(0, 0, 2048) == 2048 and ortho.fine([10.0], [10.0]).all(), "a source without res: as always")
    M.C.ORTHO = None


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="assettomapper_worldtest_") as td:
        d = Path(td) / "maps" / "world"
        d.mkdir(parents=True)
        (d / "config.py").write_text(f'TRACK_ID = "world"\nTRACK_NAME = "World"\nCRS = "{CRS}"\n'
                                     f"WINDOW = dict(x0={X0 + 1000}, y0={Y0 + 1000}, w={SIDE - 2000}, h={SIDE - 2000})\n", encoding="utf-8")
        os.environ["ASSETTOMAPPER_WORKSPACE"] = td          # before mapcfg is imported
        sys.argv = [sys.argv[0], "--map", "world"]
        import countries
        import locale_defaults
        import mapcfg as M
        import providers
        from providers import worlddem as W
        W.urllib.request.urlopen = urlopen
        W.time.sleep = lambda s: None
        for part in (piece_checks, tile_checks, cog_checks, hole_checks, chain_checks, index_checks, place_checks, photo_checks):
            part()
    print("FAILED" if bad else "all ok")
    sys.exit(1 if bad else 0)
