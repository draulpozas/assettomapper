"""Checks the sources of the data of a map: `sources` of countries/<ISO>/country.json and the types of service that the code
knows (tools/providers/, horizon.py, canopy.py). Invented services that answer a known terrain, no downloads (some seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_sources.py
  1. the sources of countries/: names, and no address of theirs in the code;
  2. the request of each type of service, and a whole request in url;
  3. elevation: wcs and wms, in the grid of the map or in another, the three rules of the sea, the fallback, the horizon;
  4. the options of a map: the name of a source, a dict with its fields, and a list of orthophotos by zone;
  5. the source of a zone wins over that of its country;
  6. what each mistake in a file, or in the config of a map, says.
"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import re
import sys
import tempfile
import urllib.parse
from pathlib import Path

import numpy as np
import tifffile
from pyproj import Transformer

X0, Y0 = 500000.0, 4400000.0            # window of 1 x 1 km of the invented map (EPSG:25830)
BOX = (X0, Y0, X0 + 2000, Y0 + 1000)
OWN = "https://example.org/wcs"
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def stops(f, *args):
    """The message of a function that has to stop (None if it does not)."""
    try:
        f(*args)
    except SystemExit as e:
        return str(e)


@contextlib.contextmanager
def country_files(**specs):
    """A folder of countries with these country.json, for a while."""
    before = countries.COUNTRIES_DIR
    with tempfile.TemporaryDirectory(prefix="assettomapper_sources_") as td:
        for c, spec in specs.items():
            (Path(td) / c).mkdir()
            (Path(td) / c / "country.json").write_text(json.dumps(dict(name=c) | spec), encoding="utf-8")
        countries.COUNTRIES_DIR = Path(td)
        countries.problems()
        try:
            yield
        finally:
            countries.COUNTRIES_DIR = before
            countries.problems()


# ------------------------------------------------------------------------------ the invented services
ASKED = []


def plane(x, y):
    """A slope that goes down to the west: the shore (0 m) at X0 + 400."""
    return (x - X0 - 400) * 0.05 + (y - Y0) * 0.0


def answer(height, nodata=-99999.0):
    """urlopen of a service that gives height(x, y) at the centre of each pixel of the box asked, as GeoTIFF."""
    def urlopen(req, timeout=None):
        url = req.full_url
        ASKED.append(url)
        q = {k.upper(): v for k, v in urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)}
        if "BBOX" in q:
            x0, y0, x1, y1 = map(float, q["BBOX"].split(","))
            nx, ny = int(q["WIDTH"]), int(q["HEIGHT"])
        else:
            (x0, x1), (y0, y1) = (map(float, re.search(rf"SUBSET={a}\(([^)]*)\)", url)[1].split(",")) for a in "xy")
            nx, ny = int(round((x1 - x0) / STEP)), int(round((y1 - y0) / STEP))
        X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) * (x1 - x0) / nx, y1 - (np.arange(ny) + 0.5) * (y1 - y0) / ny)
        h = np.asarray(height(X, Y), np.float32)
        out = io.BytesIO()
        tifffile.imwrite(out, np.where(np.isnan(h), nodata, h).astype(np.float32))
        return io.BytesIO(out.getvalue())
    return urlopen


STEP = 5.0                               # m per pixel of the WCS that answers


def dem(src, height, step=5.0, box=BOX):
    """fetch() of an elevation source given as in a config, with a service that answers that height."""
    global STEP
    STEP = step
    ASKED.clear()
    _dem.urllib.request.urlopen = answer(height)
    with contextlib.redirect_stdout(io.StringIO()):
        return _dem.fetch(countries.source("elevation", src), *box)


X, Y = np.meshgrid(BOX[0] + 2.5 + np.arange(400) * 5, BOX[3] - 2.5 - np.arange(200) * 5)      # centres of the grid of the box


# ------------------------------------------------------------------------------ the checks
def shipped_checks():
    print("1. the sources of countries/")
    check(countries.problems() == [], f"no problems {countries.problems()}")
    names = {k: list(countries.sources(k)) for k in countries.SOURCES}
    check(names == dict(elevation=["gedtm30", "gem15", "glo30", "ign", "mapterhorn", "rgealti", "swiss+tinitaly", "tinitaly"],
                        orthophoto=["agea2012", "agea2012_east", "bdortho", "pnoa", "sardegna", "sentinel2", "swissimage", "toscana"],
                        buildings=["araba", "dgc", "navarra"]), f"names {names}")
    urls = []
    for k in countries.SOURCES:
        for s in countries.sources(k).values():
            urls += [s["url"]] + ([s["index"]] if s.get("index") else []) + ([s["vegetation"]["url"]] if s.get("vegetation") else [])
    hosts = {urllib.parse.urlparse(u).netloc for u in urls}
    tools = Path(__file__).resolve().parent
    left = [f"{f.name}: {h}" for f in tools.rglob("*.py") if not f.name.startswith("selftest")
            for h in hosts if re.search(r"https?://" + re.escape(h), f.read_text(encoding="utf-8"))]
    check(len(hosts) >= 9 and not left, f"no address of the {len(hosts)} servers in tools/ {left}")


def request_checks():
    print("2. the request of each type")
    at = dict(x0=1, y0=2, x1=3, y1=4)
    s = countries.source("elevation", dict(type="wcs", url="https://a.org/w?map=1", layer="dtm{epsg}"))
    check(request.coverage(s, "EPSG:25830").format(**at) == "https://a.org/w?map=1&SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage"
          "&COVERAGEID=dtm25830&SUBSET=x(1,3)&SUBSET=y(2,4)&FORMAT=image/tiff", "WCS")
    o = dict(url="https://a.org/w", layer="photo")
    want = "https://a.org/w?SERVICE=WMS&VERSION={}&REQUEST=GetMap&LAYERS=photo&STYLES=&{}={}&BBOX=1,2,3,4&WIDTH=9&HEIGHT=9&FORMAT=image/jpeg"
    check(request.getmap(o, "EPSG:25830").format(n=9, **at) == want.format("1.3.0", "CRS", "EPSG:25830"), "WMS 1.3.0")
    check(request.getmap(o | dict(version="1.1.1"), "EPSG:25830").format(n=9, **at) == want.format("1.1.1", "SRS", "EPSG:25830"),
          "WMS 1.1.1")
    zone = o | dict(crs="EPSG:326{zone}")
    check(request.getmap(zone, "EPSG:25831").format(n=9, **at) == want.format("1.3.0", "CRS", "EPSG:32631"),
          "crs EPSG:326{zone}: the zone of the map")
    msg = stops(request.getmap, zone, "EPSG:2056")
    check(msg is not None and "EPSG:2056 is not UTM" in msg, f"in a map that is not UTM: {msg}")
    # which CRS each place is asked in: (what the service has, CRS of the map, place) -> CRS of the request
    from pyproj import Transformer as T
    utm = ["EPSG:25830", "EPSG:25829", "EPSG:25831"]
    for has, crs, lon, want_ in ((None, "EPSG:25830", 2.4, None), (utm, "EPSG:25831", 2.4, "EPSG:25831"), (utm, "EPSG:25830", 2.4, "EPSG:25830"),
                                 (utm, "EPSG:25832", 2.4, "EPSG:25831"), ("EPSG:326{zone}", "EPSG:25830", -0.2, "EPSG:32630"),
                                 ("EPSG:326{zone}", "EPSG:25830", 0.4, "EPSG:32630"), ("EPSG:326{zone}", "EPSG:25830", 2.4, "EPSG:32631"),
                                 ("EPSG:326{zone}", "EPSG:2056", 7.0, "EPSG:32632"), ("EPSG:25832", "EPSG:25833", 13.0, "EPSG:25832"),
                                 (["EPSG:2056", "EPSG:32632"], "EPSG:25832", 9.0, "EPSG:32632"), (["EPSG:3857", "EPSG:2154"], "EPSG:25831", 2.4, "EPSG:3857")):
        x, y = T.from_crs("EPSG:4326", crs, always_xy=True).transform(lon, 43.0)
        got, asked = request.place(o | (dict(crs=has) if has else {}), crs, x, y)
        near = want_ is None or want_[-2:] == crs[-2:] and want_ != "EPSG:3857"
        check(got.get("crs") == want_ and asked == (crs if near else want_), f"{has}, map in {crs}, longitude {lon}: {got.get('crs')}")
    whole = o | dict(url="https://a.org/x?b={x0},{y0},{x1},{y1}&s={w}x{h}&c={epsg}")
    check(request.getmap(whole, "EPSG:25830").format(n=9, **at) == "https://a.org/x?b=1,2,3,4&s=9x9&c=25830", "a whole request in url")
    check(request.features(dict(url="https://a.org/f"), 7).format(layer="BU", epsg=25830, **at)
          == "https://a.org/f?SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature&TYPENAMES=BU&BBOX=1,2,3,4,urn:ogc:def:crs:EPSG::25830"
          "&SRSNAME=urn:ogc:def:crs:EPSG::25830&COUNT=7", "INSPIRE WFS")
    svc = buildings.resolve(dict(name="mine", url="https://a.org/f", layer="x:B"))
    check((svc["type"], svc["label"], svc["layer"]) == ("inspire", "mine", "x:B") and "TYPENAMES={layer}" in svc["url"]
          and buildings.credit(dict(name="mine", url="https://a.org/f")) == "Buildings: mine", "a cadastre in the config of a map")
    msg = stops(buildings.resolve, dict(type="wfs", url="https://a.org/f"))
    check(msg is not None and "unknown type 'wfs'" in msg, f"of a type that there is not: {msg}")


def elevation_checks():
    print("3. elevation")
    land = lambda x, y: plane(x, y) + 100
    wcs, wms = dict(type="wcs", url=OWN, layer="dtm"), dict(type="wms", url=OWN, layer="dtm", crs="EPSG:326{zone}")
    for name, s in (("wcs", wcs), ("wms, in EPSG:326{zone}", wms)):
        g, sea, label = dem(s | dict(tile=800), land)
        check(g.shape == (200, 400) and np.abs(g - land(X, Y)).max() < 0.01 and sea is None and label == "example.org"
              and len(ASKED) == 6, f"{name}: the grid of the map, in {len(ASKED)} tiles")
    check("CRS=EPSG:32630" in ASKED[0] and "FORMAT=image/geotiff" in ASKED[0], "   asked in the CRS of the source")
    g, _, _ = dem(wcs | dict(res=10, crs="EPSG:25831", tile=8000), lambda x, y: x * 0 + 321, step=10.0)
    check(g.shape == (200, 400) and np.abs(g - 321).max() < 0.01 and len(ASKED) == 1, "at 10 m in another CRS: resampled at 5 m")

    to31 = Transformer.from_crs(M.CRS, "EPSG:25831", always_xy=True)
    hill = lambda x, y: 500 + 100 * np.sin(x / 900) + 80 * np.cos(y / 700)       # in the coordinates of the service
    g, _, label = dem(wcs | dict(layer="dtm{epsg}", label="L{epsg}", crs=["EPSG:25831", "EPSG:25832"]), hill)
    check(g.shape == (200, 400) and np.abs(g - hill(*to31.transform(X, Y))).max() < 0.05 and "COVERAGEID=dtm25831" in ASKED[0] and label == "L25831",
          "in the zone that the service has: brought to the grid of the map")

    west = X < X0 + 400
    shore = lambda x, y: np.maximum(plane(x, y), 0)
    flat = lambda x, y: np.where(x < X0 + 200, np.nan, np.where(x < X0 + 400, -0.5, plane(x, y)))
    for rule, height in (("nodata", lambda x, y: np.where(x < X0 + 400, np.nan, plane(x, y))), ("zero", shore), ("zero or less", flat)):
        g, sea, label = dem(wcs | dict(sea=rule), height)
        check(sea is not None and (sea == west).all() and g[west].max() <= -1 and g[~west].min() >= 0.3 and "sea = generated floor" in label,
              f'sea "{rule}": from the shore to the west, with a floor of {g[west].min():.0f} m')
    inland = lambda x, y: np.where((abs(x - X0 - 1000) < 100) & (abs(y - Y0 - 500) < 100), -0.5, plane(x, y) + 30)
    cliff = lambda x, y: np.where(x < X0 + 400, np.nan, 600.0)
    for name, height in (("a hollow inland", inland), ("the edge of the data in the mountains", cliff)):
        g, sea, _ = dem(wcs | dict(sea="zero or less"), height)
        check(sea is None and np.isfinite(g).all(), f'"zero or less": {name} is not sea')
    msg = stops(dem, wcs, lambda x, y: x * np.nan)
    check(msg is not None and "no data in this window" in msg, f"a window without data: {msg}")

    both = dict(XX=dict(sources=dict(elevation=dict(second=dict(type="wcs", url="https://second.org/w", layer="b", label="B", credit="B"),
                                                    first=wcs | dict(fallback="second", label="A", credit="A")))))
    with country_files(**both):
        def two(req, timeout=None):
            height = (lambda x, y: x * 0 + 50) if "second.org" in req.full_url else (lambda x, y: np.where(x < X0 + 1000, 100.0, np.nan))
            return answer(height)(req)
        global STEP
        STEP = 5.0
        _dem.urllib.request.urlopen = two
        with contextlib.redirect_stdout(io.StringIO()):
            g, sea, label = _dem.fetch(countries.source("elevation", "first"), *BOX)
        check(sea is None and label == "A" and (g[:, 0] == 100).all() and (g[:, 200:] == 50).all()
              and (np.diff(g[0, 160:200]) < 0).all(), "fallback: the second where the first has nothing, blended over 200 m")

    tile = np.full((500, 500), 2000.0, np.float32)
    tile[:, 250:] = -9999                                       # the country ends in the middle of the tile
    def stac(req, timeout=None):
        if req.full_url.endswith(".tif"):
            out = io.BytesIO()
            tifffile.imwrite(out, tile)
            return io.BytesIO(out.getvalue())
        name = "swissalti3d_2024_2600-1100"
        return io.BytesIO(json.dumps(dict(features=[dict(id=name, assets={"a_2_2056_5728.tif": dict(
            href=f"https://swiss.org/{name}_2_2056_5728.tif")})])).encode())
    _dem.urllib.request.urlopen = stac
    ex, ey = Transformer.from_crs("EPSG:2056", M.CRS, always_xy=True).transform(2600500, 1100500)
    with contextlib.redirect_stdout(io.StringIO()):
        g = _dem.swisstopo(dict(url="https://swiss.org/items"), ex - 300, ey - 300, ex + 300, ey + 300)
    check(0.3 < np.isfinite(g).mean() < 0.7 and np.nanmin(g) > 1999.9, "swisstopo: no false heights at the edge of its data")

    s = countries.source("elevation", wcs | dict(horizon=dict(layer="coarse", res=25, label="ring")))
    check(s["horizon"] == dict(layer="coarse", res=25.0, tile=None, label="ring") and s["vegetation"] is None,
          "horizon in the source of a config")
    M.C.HORIZON, M.C.DEM_SOURCE = dict(km=1), wcs | dict(sea="zero", horizon=dict(layer="coarse", res=25, label="ring"))
    horizon = importlib.reload(importlib.import_module("horizon"))
    STEP = 25.0
    ASKED.clear()
    _dem.urllib.request.urlopen = answer(land)
    with contextlib.redirect_stdout(io.StringIO()):
        horizon.fetch_dem()
    ring, meta = np.load(horizon.DEM_NPY), json.loads(horizon.DEM_META.read_text(encoding="utf-8"))
    x = meta["x0"] + np.arange(ring.shape[1]) * 25
    check(ring.shape == (200, 200) and np.abs(ring[0] - land(x, 0)).max() < 0.01 and "COVERAGEID=coarse" in ASKED[0] and meta["source"] == "ring",
          f"the ring of the horizon, {ring.shape} at 25 m")
    horizon.DEM_NPY.unlink()
    M.C.DEM_SOURCE = "tinitaly"
    msg = stops(horizon.fetch_dem)
    check(msg is not None and "tinitaly" in msg and "with one: " in msg and "ign" in msg, f"a source without it: {msg}")
    del M.C.HORIZON, M.C.DEM_SOURCE


def option_checks():
    print("4. the options of a map")
    from providers import ortho

    def photo(value):
        M.C.ORTHO = value
        importlib.reload(ortho)
        return ortho.URLS, ortho.credit()
    pnoa = photo(None)
    check(pnoa == photo("pnoa") and "pnoa-ma" in pnoa[0][0] and "Nacional" in pnoa[1], f"ORTHO = None is pnoa: {pnoa[1]}")
    old = dict(url="https://a.org/w", layer="photo", credit="Photo A")
    urls, credit = photo([dict(source="swissimage", where="swiss"), old | dict(match=True)])
    check(len(urls) == 2 and "geo.admin.ch" in urls[0] and "LAYERS=photo" in urls[1] and credit.endswith(" and Photo A")
          and ortho._OL[0]["where"] == "swiss" and ortho._OL[1]["match"], f"a list by zone, by name and with its address: {credit}")
    check(photo(dict(source="toscana"))[0] == photo("toscana")[0], "dict(source=) is the same as the name")
    # a photo that is only in another zone: each pixel where it is on the ground
    from PIL import Image
    tone = lambda x, y: np.stack([128 + 100 * np.sin(x / 60), 128 + 100 * np.cos(y / 45), 128 + 60 * np.sin((x + y) / 80)], -1)
    asked = []
    def wms(url):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        asked.append(q["CRS"])
        x0, y0, x1, y1 = map(float, q["BBOX"].split(","))
        n = int(q["WIDTH"])
        gx, gy = np.meshgrid(x0 + (np.arange(n) + 0.5) * (x1 - x0) / n, y1 - (np.arange(n) + 0.5) * (y1 - y0) / n)
        out = io.BytesIO()
        Image.fromarray(tone(gx, gy).astype(np.uint8)).save(out, "JPEG", quality=98)
        return out.getvalue()
    gx, gy = np.meshgrid(X0 + (np.arange(512) + 0.5) * 1000 / 512, Y0 + 1000 - (np.arange(512) + 0.5) * 1000 / 512)
    for crs, to in (("EPSG:25830", lambda x, y: (x, y)), ("EPSG:25831", Transformer.from_crs(M.CRS, "EPSG:25831", always_xy=True).transform)):
        photo(old | dict(crs=[crs]))
        ortho._get = wms
        im = np.asarray(Image.open(io.BytesIO(ortho.block(X0, Y0, 512))), float)
        off = np.abs(im - tone(*to(gx, gy))).mean()
        check(im.shape == (512, 512, 3) and off < 3 and asked[-1] == crs, f"a photo in {crs}: each pixel in its place ({off:.1f} levels off)")
    M.C.ORTHO = None
    importlib.reload(ortho)
    check(stops(photo, "nowhere").startswith("ORTHO: unknown source 'nowhere' (known: agea2012"), "a photo that there is not")
    M.C.ORTHO = None
    for kind, option in countries.SOURCE_OPTION.items():
        msg = stops(countries.source, kind, "nowhere")
        check(msg.startswith(f"{option}: unknown source 'nowhere' (known: "), msg)
    import providers
    M.C.DEM_SOURCE = dict(type="wcs", url=OWN, layer="dtm")
    check("Relief © example.org" in providers.credits(), "attribution of an elevation source without credit")
    M.C.DEM_SOURCE = M.C.DEM_SOURCE | dict(credit="Relief of mine")
    check("Relief of mine" in providers.credits(), "and with it")
    del M.C.DEM_SOURCE
    for what, change, says in (
            ("no type", dict(type=None), "DEM_SOURCE: type: "), ("another type", dict(type="wfs"), "DEM_SOURCE: type: must be"),
            ("no layer", dict(layer=None), "DEM_SOURCE: layer: missing"), ("unknown field", dict(resolution=5), "DEM_SOURCE: resolution: unknown field"),
            ("a fallback that there is not", dict(fallback="nowhere"), "DEM_SOURCE: fallback: unknown source 'nowhere'")):
        s = {k: v for k, v in (dict(type="wcs", url=OWN, layer="dtm") | change).items() if v is not None}
        msg = stops(countries.source, "elevation", s)
        check(msg is not None and msg.startswith(says), f"{what}: {msg}")


ELEVATION = dict(type="wcs", url=OWN, layer="dtm", label="L", credit="C")
PHOTO = dict(url=OWN, layer="photo", credit="C")
AREA = [[[0, 0], [10, 0], [10, 10], [0, 10]]]


def zone_checks():
    print("5. a zone wins over its country")
    import locale_defaults
    zone = dict(name="Z", area=[[[0, 0], [5, 0], [5, 10], [0, 10]]], options=dict(ORTHO="regional"))
    xx = dict(sources=dict(elevation=dict(relief=ELEVATION), orthophoto=dict(national=PHOTO, regional=PHOTO)),
              new_map=dict(area=AREA, options=dict(DEM_SOURCE="relief", ORTHO="national"), zones=[zone]))
    with country_files(XX=xx):
        got = [locale_defaults.propose(5, lon)["options"] for lon in (2, 8)]
        check(countries.problems() == [] and got == [dict(DEM_SOURCE="relief", ORTHO="regional"), dict(DEM_SOURCE="relief", ORTHO="national")],
              f"in the zone and outside it: {got}")


def mistake_checks():
    print("6. mistakes in a file")

    def says(what, field, sources=None, new_map=None, **others):
        """The only problem is of this field of XX, and a build stops with it."""
        spec = dict(sources=sources or {}) | (dict(new_map=dict(area=AREA) | new_map) if new_map else {})
        with country_files(XX=spec, **others):
            got = countries.problems()
            check(len(got) == 1 and got[0].startswith(f"countries/XX/country.json: {field}: ") and stops(countries.check) == got[0],
                  f"{what}: {got}")
    relief = lambda **kw: dict(elevation=dict(r={k: v for k, v in (ELEVATION | kw).items() if v is not None}))
    at = "sources.elevation.r."
    says("unknown kind", "sources.relief", dict(relief=dict(r=ELEVATION)))
    says("a kind that is not an object", "sources.elevation", dict(elevation=[ELEVATION]))
    says("a source that is only an address", "sources.elevation.r", dict(elevation=dict(r=OWN)))
    says("unknown field", at + "layers", relief(layers="x"))
    says("another type of service", at + "type", relief(type="wfs"))
    says("without its attribution", at + "credit", relief(credit=None))
    says("without layer", at + "layer", relief(layer=None))
    says("an address that is not one", at + "url", relief(url="example.org"))
    says("something else between {}", at + "url", relief(url=OWN + "?a={bbox}"))
    says("half a box", at + "url", relief(url=OWN + "?a={x0},{y0}"))
    says("a CRS that is not a code", at + "crs", relief(crs="25830"))
    says("nor in a list", at + "crs", relief(crs=["EPSG:25830", 25831]))
    says("a resolution of 0", at + "res", relief(res=0))
    says("another rule for the sea", at + "sea", relief(sea="0"))
    says("sea and fallback", at + "sea", dict(elevation=dict(r=ELEVATION | dict(sea="zero", fallback="s"), s=ELEVATION)))
    says("a fallback that there is not", at + "fallback", relief(fallback="nowhere"))
    says("horizon without its resolution", at + "horizon.res", relief(horizon=dict(label="L")))
    says("vegetation without a whole request", at + "vegetation.url",
         relief(vegetation=dict(url=OWN, crs="EPSG:25830", res=2.5, nodata=-1, label="L")))
    says("a photo without layer", "sources.orthophoto.p.layer", dict(orthophoto=dict(p=dict(url=OWN, credit="C"))))
    says("another type of cadastre", "sources.buildings.b.type", dict(buildings=dict(b=dict(type="wfs", url=OWN, label="L", credit="C"))))
    says("a name that another country has", "sources.elevation.r", relief(), AA=dict(sources=relief()))
    says("a new map with a source that there is not", "new_map.options", new_map=dict(options=dict(ORTHO="nowhere")))
    says("and in a zone", "new_map.zones",
         new_map=dict(zones=[dict(name="Z", area=AREA, options=dict(CATASTRO_SOURCE="nowhere"))]))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="assettomapper_sources_") as td:
        d = Path(td) / "maps" / "sources"
        d.mkdir(parents=True)
        (d / "config.py").write_text(f'TRACK_ID = "sources"\nTRACK_NAME = "Sources"\nCRS = "EPSG:25830"\n'
                                     f"WINDOW = dict(x0={X0}, y0={Y0}, w=1000.0, h=1000.0)\n", encoding="utf-8")
        os.environ["ASSETTOMAPPER_WORKSPACE"] = td    # before mapcfg is imported
        sys.argv = [sys.argv[0], "--map", "sources"]
        import countries
        import mapcfg as M
        from providers import buildings, request
        from providers import dem as _dem
        _dem.time.sleep = lambda s: None
        shipped_checks()
        request_checks()
        elevation_checks()
        option_checks()
        zone_checks()
        mistake_checks()
    print("FAILED" if bad else "all ok")
    sys.exit(1 if bad else 0)
