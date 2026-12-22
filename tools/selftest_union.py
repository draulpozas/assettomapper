"""Checks the maps that cross a border with DEM_SOURCE = "auto" and ORTHO = "auto" (sources_union.py, dem.union, ortho_union.py) and the
warning of the places without photo or relief (coverage.py). Invented countries, services and terrain, no downloads (about a minute).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_union.py [number of one part]      (all of them: four at a time)
  1. whose each place is: borders, zones, a country without sources, the rough outlines;
  2. relief: two and three countries, services in another UTM zone, a source without data on its own side, the sea;
  3. photo: each one on its side and in its place, holes, colour, what nobody has;
  4. a map in one country: the same requests and the same files as with the name of the source;
  5. what is on disk when the option changes; the border that cannot be downloaded;
  6. the warnings: a photo that is missing, and snow, salt pans, roofs and the sea, which are not;
  7. the ring of HORIZON, the cadastre and the credits;
  8. what a new map takes.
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
from PIL import Image
from pyproj import Transformer

X0, Y0, W, H = 754000.0, 4400000.0, 4000.0, 3000.0          # the meridian 0, where the UTM zone changes, crosses it
CRS = "EPSG:25830"
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def quiet(f, *args, **kw):
    """(what f returns, what it prints)"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = f(*args, **kw)
    return got, out.getvalue()


# ------------------------------------------------------------------------------ the invented world (coordinates of the map)
def ground(x, y):
    return 800 + 60 * np.sin(x / 700) + 40 * np.cos(y / 500)


OFFSET = dict(a=0.0, b=6.0, c=-4.0)                            # m: what each model says, more or less than the ground
SERVES = dict(a=("EPSG:25830",), b=("EPSG:25831", "EPSG:32631"), c=("EPSG:25830", "EPSG:32630"), n=("EPSG:25830",))
LAND = {}                                                      # {source: f(x, y) -> bool, where its services have data}
HEIGHT = {}                                                    # {source: f(x, y)}, instead of the ground
TINT = dict(a=lambda c: c, b=lambda c: c * 0.75 + 45, c=lambda c: c * 0.9 + (20, 5, -5), n=lambda c: c)
BLANK = dict(a=255, b=0, c=255, n=255)
ASKED = []
_TR = {}


def picture(x, y):
    """Fields and woods, with detail."""
    v = 90 + 25 * np.sin(x / 90) * np.cos(y / 70) + 18 * np.sin(x / 13 + y / 17)
    return np.clip(np.stack([v, v + 12 + 8 * np.sin(x / 300), v - 18], -1), 2, 235)


PICTURE = {}


def urlopen(req, timeout=None):
    url = req.full_url
    ASKED.append(url)
    who = re.search(r"//(\w)\.org", url)[1]
    q = {k.upper(): v for k, v in urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)}
    crs = q["CRS"]
    if crs not in SERVES[who]:
        raise OSError(f"HTTP 400: {who} does not serve {crs}")
    x0, y0, x1, y1 = map(float, q["BBOX"].split(","))
    nx, ny = int(q["WIDTH"]), int(q["HEIGHT"])
    X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) * (x1 - x0) / nx, y1 - (np.arange(ny) + 0.5) * (y1 - y0) / ny)
    if crs[-2:] != CRS[-2:]:
        if crs not in _TR:
            _TR[crs] = Transformer.from_crs(crs, CRS, always_xy=True)
        X, Y = _TR[crs].transform(X, Y)
    has = LAND.get(who, lambda x, y: np.ones(np.shape(x), bool))(X - X0, Y - Y0)
    out = io.BytesIO()
    if "tif" in q["FORMAT"]:
        h = HEIGHT.get(who, ground)(X, Y) + OFFSET.get(who, 0)
        tifffile.imwrite(out, np.where(has, h, 0.0 if who == "a" else -9999.0).astype(np.float32))
    else:
        im = TINT[who](PICTURE.get(who, picture)(X, Y))
        Image.fromarray(np.where(has[..., None], np.clip(im, 1, 254), BLANK[who]).astype(np.uint8)).save(out, "JPEG", quality=95)
    return io.BytesIO(out.getvalue())


def service(who, layer, **kw):
    crs = list(SERVES[who])
    return dict(url=f"https://{who}.org/w", layer=layer, credit=f"{layer} of {who}", crs=crs if len(crs) > 1 else crs[0]) | kw


def country(who, area, zones=(), **relief):
    dem = service(who, "relief", type="wms", label=f"model {who}", **relief)
    return dict(sources=dict(elevation={f"dem_{who}": dem}, orthophoto={f"photo_{who}": service(who, "photo")}),
                new_map=dict(area=area, options=dict(DEM_SOURCE=f"dem_{who}", ORTHO=f"photo_{who}"), zones=list(zones)))


def lonlat(points):
    lon, lat = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True).transform([X0 + p[0] for p in points], [Y0 + p[1] for p in points])
    return list(zip(lon, lat))


def box(x0, y0, x1, y1):
    """A rectangle of the map, with points every 2 km or so along its sides."""
    c = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    out = []
    for p, q in zip(c, c[1:] + c[:1]):
        n = max(int(np.hypot(q[0] - p[0], q[1] - p[1]) // 2000), 1)
        out += [(p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n) for i in range(n)]
    return out


FAR = 30000
AREAS = dict(XX=box(-FAR, -FAR, 2000, FAR), YY=box(2000, -FAR, FAR, 1500), ZZ=box(2000, 1500, FAR, FAR))
TWO = dict(XX=AREAS["XX"], YY=box(2000, -FAR, FAR, FAR))


def boundaries(areas):
    f = M.DATA / "osm" / "boundaries.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    if areas is None:
        f.unlink(missing_ok=True)
        return
    rels = []
    for i, (code, ring) in enumerate(areas.items()):
        g = [dict(lon=a, lat=b) for a, b in lonlat(ring + ring[:1])]
        rels.append(dict(type="relation", id=i + 1, members=[dict(type="way", ref=1, role="outer", geometry=g)],
                         tags={"boundary": "administrative", "admin_level": "4", "ISO3166-2": f"{code}-1", "name": code}))
    f.write_text(json.dumps(dict(elements=rels, national=True)), encoding="utf-8")


@contextlib.contextmanager
def world(files, areas, dem="auto", photo="auto", land=None, height=None, tint=None, image=None, keep=False, **options):
    """These countries, borders and data, and a map with these options, for a while."""
    import shutil
    before = countries.COUNTRIES_DIR
    if not keep:
        shutil.rmtree(M.DATA, ignore_errors=True)
    LAND.clear(); HEIGHT.clear(); PICTURE.clear(); ASKED.clear()
    LAND.update(land or {}); HEIGHT.update(height or {}); PICTURE.update(image or {})
    tints = dict(TINT)
    TINT.update(tint or {})
    with tempfile.TemporaryDirectory(prefix="assettomapper_union_") as td:
        for c, spec in files.items():
            (Path(td) / c).mkdir()
            (Path(td) / c / "country.json").write_text(json.dumps(dict(name=c) | spec), encoding="utf-8")
        countries.COUNTRIES_DIR = Path(td)
        found = countries.problems()
        if found:
            check(False, f"the invented countries: {found}")
        boundaries(areas)
        for k, v in dict(DEM_SOURCE=dem, ORTHO=photo, **options).items():
            setattr(M.C, k, v)
        sources_union._AREAS.clear()
        for m in ("providers.ortho", "providers.ortho_union", "fetch_dem", "corridor", "fetch_ortho"):
            importlib.reload(importlib.import_module(m))
        sys.modules["fetch_ortho"].RETRY_WAIT = 0
        try:
            yield
        finally:
            for k in ("DEM_SOURCE", "ORTHO", *options):
                delattr(M.C, k)
            TINT.clear()
            TINT.update(tints)
            countries.COUNTRIES_DIR = before


def poly(ring):
    return [[list(p) for p in lonlat(ring)]]


XX, YY, ZZ = (country(w, poly(AREAS[c])) for w, c in (("a", "XX"), ("b", "YY"), ("c", "ZZ")))


def fetch(which):
    return quiet(sys.modules[which].main)[1]


def dem_grid():
    """The relief on disk and the local coordinates of its cells."""
    g = np.load(M.DEM_NPY)
    x, y = np.meshgrid(-1000 + 2.5 + np.arange(g.shape[1]) * 5, -1000 + 2.5 + np.arange(g.shape[0]) * 5)
    return g, x, y


def photo_grid(px=512):
    """The photo of the window as one image, row 0 = north, and the local coordinates of its pixels."""
    nx, ny = int(W // 1000), int(H // 1000)
    out = np.zeros((ny * px, nx * px, 3), np.float32)
    for by in range(ny):
        for bx in range(nx):
            im = Image.open(M.PNOA / f"blk_{bx}_{by}.jpg").convert("RGB").resize((px, px), Image.BOX)
            out[(ny - 1 - by) * px:(ny - by) * px, bx * px:(bx + 1) * px] = np.asarray(im)
    s = 1000 / px
    x, y = np.meshgrid((np.arange(nx * px) + 0.5) * s, H - (np.arange(ny * px) + 0.5) * s)
    return out, x, y


# ------------------------------------------------------------------------------ the checks
def share_checks():
    print("1. whose each place is")
    size = (-1000, -1000, 20.0, 300, 250)
    x, y = np.meshgrid(-990 + np.arange(300) * 20, -990 + np.arange(250) * 20)
    want = np.where(x < 2000, 0, np.where(y < 1500, 1, 2))
    named = lambda s: np.array(s.names, object)[s.own]
    three = np.array(["dem_a", "dem_b", "dem_c"], object)[want]
    with world(dict(XX=XX, YY=YY, ZZ=ZZ), AREAS):
        s = sources_union.share("elevation", *size)
        check((named(s) == three).mean() > 0.995 and s.names[0] == "dem_a", f"three countries: {s.names}")
        check(sources_union.share("orthophoto", *size).names == ["photo_a", "photo_b", "photo_c"], "and the same for the photo")
    with world(dict(XX=XX, YY=YY, ZZ=ZZ), None):
        fetch_osm.fetch_boundaries = no_network
        s, said = quiet(lambda: (sources_union.borders(download=True), sources_union.share("elevation", *size))[1])
        check((named(s) == three).mean() > 0.99 and said.count("WARNING: the border could not be downloaded") == 1 and sources_union.border_kind() == "rough",
              "the border cannot be downloaded: the rough outlines, and it says so once")
    with world(dict(XX=XX, YY=YY), AREAS):
        s = sources_union.share("elevation", *size)
        near = np.where(x < 2000, "dem_a", np.where(x - 2000 < y - 1500, "dem_a", "dem_b"))
        check(s.names == ["dem_a", "dem_b"] and (named(s) == np.where(want == 2, near, three)).mean() > 0.98,
              "a country without sources (ZZ): each place, those of the nearest one")
    zone = dict(name="Z", area=poly(box(-FAR, -FAR, FAR, 0)), options=dict(ORTHO="photo_c"))
    lonely = country("a", poly(box(-FAR, -FAR, FAR, FAR)), [zone])
    lonely["sources"]["orthophoto"]["photo_c"] = service("c", "photo")
    with world(dict(XX=lonely), dict(XX=box(-FAR, -FAR, FAR, FAR))):
        p, e = sources_union.share("orthophoto", *size), sources_union.share("elevation", *size)
        check((named(p) == "photo_a").all() and p.names == ["photo_a", "photo_c"] and e.names == ["dem_a"],
              f"one country with a zone of its own: the larger one, and the other for its holes: {p.names}")
    with world(dict(XX=lonely), dict(XX=box(-FAR, -FAR, FAR, FAR)), "dem_a", "auto", land=dict(a=lambda x, y: y > 700),
               tint=dict(c=lambda c: c * 0.8 + (20, 30, 40))):
        log = fetch("fetch_ortho")
        im, px, py = photo_grid()
        off = np.abs(im - picture(X0 + px, Y0 + py)).mean(-1)
        check(off[py < 600].mean() < 5 and off[py > 800].mean() < 2 and "colour of photo_c brought to that of photo_a" in log,
              f"where the photo of the larger one ends, that of the other, with its colour ({off[py < 600].mean():.1f} levels off)")
    only = country("a", poly(AREAS["XX"]))
    del only["new_map"]["options"]["DEM_SOURCE"]
    with world(dict(XX=only, YY=YY), TWO):
        check(set(sources_union.share("elevation", *size).names) == {"dem_a", "dem_b"}, "a country that does not say which one, but has only one")
    with world(dict(XX=dict(new_map=dict(area=poly(AREAS["XX"])))), dict(XX=box(-FAR, -FAR, FAR, FAR))):
        try:
            sources_union.share("elevation", *size)
            check(False, "nobody has sources: it does not stop")
        except SystemExit as e:
            check('DEM_SOURCE = "auto": no country of this window' in str(e), f"nobody has sources: {e}")


def no_network(out):
    raise SystemExit("Overpass does not answer")


def steepest(g):
    return max(np.abs(np.diff(g, axis=0)).max(), np.abs(np.diff(g, axis=1)).max()) / 5


def relief_checks():
    print("2. relief")
    steep = steepest(ground(*np.meshgrid(X0 + np.arange(1200) * 5.0, Y0 + np.arange(1000) * 5.0)))
    with world(dict(XX=XX, YY=YY), TWO):
        log = fetch("fetch_dem")
        g, x, y = dem_grid()
        off = g - ground(X0 + x, Y0 + y)
        west, east = x < 2000 - 420, x > 2000 + 420
        meta = json.loads(M.DEM_META.read_text(encoding="utf-8"))
        check(np.abs(off[west]).max() < 0.01 and np.abs(off[east] - 6).max() < 0.05, "two countries, the second in the next UTM zone: each its own model")
        check(off.min() > -0.05 and off.max() < 6.05 and steepest(g) < steep + 0.05 and "6.0 m apart at the border" in log,
              f"the step of 6 m becomes a slope: {steep * 100:.1f} % at most in the ground, {steepest(g) * 100:.1f} % in the map")
        check(meta["sources"] == ["dem_a", "dem_b"] and meta["source"] == "model a + model b" and not (M.DEM / "gaps.npy").exists()
              and all("32631" in u or "25831" in u for u in ASKED if "b.org" in u), "what the map says of its relief")
    with world(dict(XX=XX, YY=YY, ZZ=ZZ), AREAS):
        fetch("fetch_dem")
        g, x, y = dem_grid()
        off = g - ground(X0 + x, Y0 + y)
        ne, se = (x > 2420) & (y > 1920), (x > 2420) & (y < 1080)
        check(np.abs(off[x < 1580]).max() < 0.01 and np.abs(off[se] - 6).max() < 0.05 and np.abs(off[ne] + 4).max() < 0.01 and steepest(g) < steep + 0.09,
              f"three countries that meet at a point: {steepest(g) * 100:.1f} % at most")
    # what a source lacks on its own side
    hole = lambda x, y: (np.abs(x - 3500) < 300) & (np.abs(y - 1000) < 300)
    with world(dict(XX=XX, YY=YY), TWO, land=dict(b=lambda x, y: ~hole(x, y))):
        fetch("fetch_dem")
        g, x, y = dem_grid()
        off = g - ground(X0 + x, Y0 + y)
        check(np.abs(off[hole(x, y)]).max() < 0.2 and np.abs(off[(x > 2420) & ~((np.abs(x - 3500) < 600) & (np.abs(y - 1000) < 600))] - 6).max() < 0.05
              and steepest(g) < steep + 0.08 and not (M.DEM / "gaps.npy").exists(), "a hole on its own side: the neighbour comes in, without a step")
    zero = dict(XX=country("a", poly(AREAS["XX"]), sea="zero"), YY=YY)          # its service gives 0 where it has nothing
    with world(zero, TWO, land=dict(a=lambda x, y: ~hole(x, y) & (x < 2600), b=lambda x, y: ~hole(x, y))):
        fetch("fetch_dem")
        g, x, y = dem_grid()
        gaps = np.load(M.DEM / "gaps.npy")
        check((gaps == hole(x, y)).mean() > 0.999 and np.isfinite(g).all() and g.min() > 690, "a hole of both: the neighbour's height, and noted in gaps.npy")
    # the sea: west of a shore that goes down to 0, where neither has anything
    shore = lambda x, y: np.maximum((y - Y0 - 200) * 0.05, 0.4)
    wet = lambda x, y: y < 200
    sea = dict(XX=country("a", poly(AREAS["XX"]), sea="zero"), YY=country("b", poly(TWO["YY"]), sea="nodata"))
    with world(sea, TWO, land=dict(a=lambda x, y: ~wet(x, y), b=lambda x, y: ~wet(x, y)), height=dict(a=shore, b=shore)):
        fetch("fetch_dem")
        g, x, y = dem_grid()
        s = np.load(M.DEM / "sea.npy")
        check((s == wet(x, y)).mean() > 0.995 and g[s].max() <= -1 and g[~s].min() >= 0.3 and not (M.DEM / "gaps.npy").exists(),
              "the sea on both sides of the border, with a rule in each")


def photo_checks():
    print("3. photo")
    flat = lambda who: (lambda c: c * 0 + dict(a=(60, 90, 40), b=(120, 100, 80), c=(30, 60, 120))[who])
    tones = {k: flat(k) for k in "abc"}
    tone = {k: np.array(v(np.zeros(3))) for k, v in tones.items()}
    with world(dict(XX=XX, YY=YY, ZZ=ZZ), AREAS, tint=tones):
        ou = sys.modules["providers.ortho_union"]
        ou.match = lambda *a: (None, "colour: off in this check")
        log = fetch("fetch_ortho")
        im, x, y = photo_grid()
        at = lambda mask, who: np.abs(im[mask] - tone[who]).max()
        check(at(x < 1930, "a") < 4 and at((x > 2070) & (y < 1430), "b") < 4 and at((x > 2070) & (y > 1570), "c") < 4 and "failed" not in log,
              "three countries, one in the next UTM zone: each one on its side, blended in some 60 m")
        line = im[200, :, 0]
        check((np.diff(line) > -2).all() or (np.diff(line) < 2).all(), "from one to the other without going through other colours")
        raw = [u for u in ASKED if "a.org" in u and "2048" in u and f"BBOX={X0:.0f}" in u.replace(".0,", ",")]
        raw = [u for u in raw if f",{Y0:.0f}," in u.replace(".0,", ",")]
        one = (M.PNOA / "blk_0_0.jpg").read_bytes()
        ASKED.clear()
        check(len(raw) == 1 and one == urlopen(type("R", (), dict(full_url=raw[0]))()).read(), "a block of one country is kept as the service gives it")
    with world(dict(XX=XX, YY=YY), TWO):                        # the same photo, only that of b comes in the other zone
        sys.modules["providers.ortho_union"].match = lambda *a: (None, "")
        TINT["b"] = lambda c: c
        fetch("fetch_ortho")
        im, x, y = photo_grid()
        off = np.abs(im - picture(X0 + x, Y0 + y)).mean(-1)
        check(off[x > 2100].mean() < 3 and off[x < 1900].mean() < 3 and off[np.abs(x - 2000) < 60].mean() < 3,
              f"each pixel in its place on both sides ({off[x < 1900].mean():.1f} and {off[x > 2100].mean():.1f} levels off)")
    # holes: white in one country, black in the other
    disc = lambda cx, cy, r: (lambda x, y: np.hypot(x - cx, y - cy) < r)
    ha, hb, both = disc(700, 1500, 250), disc(3300, 1500, 250), disc(3300, 500, 250)
    with world(dict(XX=XX, YY=YY), TWO, tint=tones, land=dict(a=lambda x, y: ~ha(x, y) & ~both(x, y), b=lambda x, y: ~hb(x, y) & ~both(x, y))):
        sys.modules["providers.ortho_union"].match = lambda *a: (None, "")
        fetch("fetch_ortho")
        im, x, y = photo_grid()
        check(np.abs(im[disc(700, 1500, 230)(x, y)] - tone["b"]).max() < 5 and np.abs(im[disc(3300, 1500, 230)(x, y)] - tone["a"]).max() < 5,
              "a white hole and a black one: the photo of the other country")
        inside = im[both(x, y)]
        check(np.abs(inside - tone["b"]).max() < 45 and inside.min() > 40 and inside.max() < 200, "a hole of both: the colour of the surroundings")
        cells = sys.modules["providers.ortho_union"].empty_cells(Image.open(M.PNOA / "blk_3_0.jpg").info.get("comment"))
        check(cells is not None and abs(cells.sum() * 625 - np.pi * 250 ** 2) < 40000 and Image.open(M.PNOA / "blk_3_1.jpg").info.get("comment") is None,
              "and the block says where")
    # colour
    with world(dict(XX=XX, YY=YY), TWO):
        log = fetch("fetch_ortho")
        im, x, y = photo_grid()
        off = im - picture(X0 + x, Y0 + y)
        a, b = off[x < 1900].mean(0), off[x > 2100].mean(0)
        plain = TINT["b"](picture(X0 + x, Y0 + y)) - picture(X0 + x, Y0 + y)
        check("colour of photo_b brought to that of photo_a" in log and np.abs(b - a).max() < 6 < np.abs(plain).mean(),
              f"another tone: {np.abs(plain).mean():.0f} levels apart, now {np.abs(b - a).max():.1f}")
        t = np.array(json.loads((M.PNOA / "sources.json").read_text(encoding="utf-8"))["curves"]["photo_b"])
        check(t.shape == (256, 3) and (np.diff(t, axis=0) >= 0).all() and t[0].max() == 0 and t[255].min() == 255, "its curve goes from 0 to 255 and never down")
    turn = lambda x, y: picture(x, y) * np.where(np.abs(x - X0 - 2000) < 700, 1.35, 0.9)[..., None]
    snowy = lambda x, y: np.where((np.sin(x / 400) > 0)[..., None], 215.0, picture(x, y))
    for what, kw, says in (("a photo with snow", dict(image=dict(b=snowy)), "is snow, ice or bare rock"),
                           ("one that is already alike", dict(tint=dict(b=lambda c: c + 2)), "already like that of"),
                           ("another tone at the border than further away", dict(image=dict(b=turn), tint=dict(b=lambda c: c)), "does not improve it enough"),
                           ("photos that end at the border", dict(land=dict(a=lambda x, y: x < 2000, b=lambda x, y: x > 2000)), "too little ground"),
                           ("and a little further", dict(land=dict(a=lambda x, y: x < 2250, b=lambda x, y: x > 1750)), "nowhere to test it")):
        with world(dict(XX=XX, YY=YY), TWO, **kw):
            _, log = quiet(sys.modules["providers.ortho_union"].prepare)
            check(says in log and "brought to" not in log and not json.loads((M.PNOA / "sources.json").read_text(encoding="utf-8"))["curves"],
                  f"{what}: left as it is ({log.strip().splitlines()[-1].strip()})")


def one_country_checks():
    print("4. a map in one country")
    whole = dict(XX=box(-FAR, -FAR, FAR, FAR))
    patch = lambda x, y: ~((np.abs(x - 700) < 300) & (np.abs(y - 1500) < 300))
    got = []
    for dem, photo in (("dem_a", "photo_a"), ("auto", "auto")):
        with world(dict(XX=country("a", poly(whole["XX"]), sea="zero")), whole, dem, photo, land=dict(a=patch)):
            fetch("fetch_dem"); fetch("fetch_ortho")
            got.append((sorted(ASKED), {f.name: f.read_bytes() for f in [M.DEM_NPY, *sorted(M.PNOA.glob("*.jpg"))]}, providers.credits()))
    check(got[0][0] == got[1][0] and len(got[0][0]) > 30, f'"auto" and the name: the same {len(got[0][0])} requests')
    check(got[0][1] == got[1][1] and got[0][2] == got[1][2], f"and the same {len(got[0][1])} files, also where the photo has a hole, and credits")


def disk_checks():
    print("5. what is on disk")
    both = dict(XX=XX, YY=YY)
    with world(both, TWO, "dem_a", "photo_a"):
        fetch("fetch_ortho")
        check(not (M.PNOA / "sources.json").exists(), "a map with the name of a source: nothing new on disk")
        old = (M.PNOA / "blk_3_1.jpg").read_bytes()
    back = 3600
    for f in M.PNOA.glob("*"):
        os.utime(f, (f.stat().st_atime, f.stat().st_mtime - back))
    with world(both, TWO, keep=True):
        fetch("fetch_ortho")
        new = (M.PNOA / "blk_3_1.jpg").read_bytes()
        check(old != new, 'from a name to "auto": the photo is asked for again')
        ASKED.clear()
    with world(both, TWO, keep=True):
        fetch("fetch_ortho")
        check(not ASKED, "and once more: nothing to ask for")
    for f in M.PNOA.glob("*.jpg"):
        os.utime(f, (f.stat().st_atime, f.stat().st_mtime - back))
    with world(both, TWO, "auto", "photo_a", keep=True):
        fetch("fetch_ortho")
        check((M.PNOA / "blk_3_1.jpg").read_bytes() == old, 'from "auto" to a name: asked for again too')
    with world(both, None):
        fetch_osm.fetch_boundaries = no_network
        log = fetch("fetch_ortho")
        check("ROUGH border" in log and "WARNING: the border could not be downloaded" in log and len(list(M.PNOA.glob("blk_*.jpg"))) == 30,
              "without the border: a rough one, said in the log, and the map goes on")
        for f in M.PNOA.glob("*.jpg"):
            os.utime(f, (f.stat().st_atime, f.stat().st_mtime - back))
        boundaries(TWO)
        ASKED.clear()
    with world(both, TWO, keep=True):
        fetch("fetch_ortho")
        check(len(ASKED) > 30, "when the border arrives, the photo is made with it")


def network(*roads):
    M.NETWORK.write_text(json.dumps(dict(strokes=[dict(id=i, ref=ref, cls="primary", length=1, ends=["mapend"] * 2, bridge_tag=bridge, pts=pts)
                                                  for i, (ref, pts, bridge) in enumerate(roads)], nodes=[])), encoding="utf-8")


def warning_checks():
    print("6. the warnings")
    both = dict(XX=XX, YY=YY)
    network(("R 1", [[100, 1500], [3900, 1500]], False), ("R 2", [[100, 200], [1500, 200]], False))
    with world(both, TWO, "dem_a", "photo_a", land=dict(a=lambda x, y: x < 2500)):
        relief_log, log = fetch("fetch_dem"), fetch("fetch_ortho")
        line = next((x for x in log.splitlines() if "no photo" in x), "")
        km = re.search(r"no photo on ([\d.]+) km of R 1 \(UTM (\d+), (\d+)\)", line)
        check(km and abs(float(km[1]) - 1.5) <= 0.1 and abs(int(km[2]) - X0 - 3150) < 60 and 'set ORTHO = "auto": photo_a and photo_b' in line
              and "R 2" not in log, f"the photo of one country ends on the road: {line}")
        line = next((x for x in relief_log.splitlines() if "no relief" in x), "")
        check("of R 1 (" in line and 'DEM_SOURCE = "auto": dem_a and dem_b' in line and "R 2" not in relief_log, f"and so does its relief: {line}")
        items = progress.issues(log.splitlines(), {"R 1", "R 2"}, "ortho")
        marks = [i for i in items if i["level"] == "warning"]
        check(len(marks) == 2 and all(i["roads"] == ["R 1"] and i["x"] for i in marks) and "blank" in marks[1]["why"], "the app puts them on the map, on that road")
    with world(both, TWO, land=dict(a=lambda x, y: x < 2500)):
        log = fetch("fetch_dem") + fetch("fetch_ortho")
        check("WARNING" not in log, 'the same map with "auto": nothing to say')
    with world(both, TWO, land=dict(a=lambda x, y: x < 2500, b=lambda x, y: x < 3200)):
        log = fetch("fetch_dem") + fetch("fetch_ortho")
        lines = [x for x in log.splitlines() if x.startswith("WARNING")]
        check(any("no photo on 0.8 km of R 1" in x and "colour of the surroundings" in x and "another ORTHO" in x for x in lines)
              and any("no relief on 0.7 km of R 1" in x for x in lines), f"what nobody has is said too, although it is not white: {lines[-1] if lines else ''}")
    far = lambda x, y: ~((np.abs(x - 1500) < 300) & (np.abs(y - 2300) < 300))
    small = lambda x, y: ~((np.abs(x - 1500) < 60) & (np.abs(y - 1500) < 60))
    rng = np.random.default_rng(3)
    grain = rng.normal(0, 2.0, (4096, 4096))
    noise = lambda x, y: grain[(np.floor(y / 0.6).astype(int)) % 4096, (np.floor(x / 0.6).astype(int)) % 4096]
    snow = lambda x, y: np.repeat((250 + noise(x, y))[..., None], 3, -1)
    salt = lambda x, y: np.where(((x // 60 + y // 60) % 2 == 0)[..., None], 254.0, 236.0) * np.ones(3)
    dark = lambda x, y: np.repeat((3 + np.abs(noise(x, y)))[..., None], 3, -1)
    for what, kw in (("a hole 500 m away from the roads", dict(land=dict(a=far))), ("one of 1.4 ha", dict(land=dict(a=small))),
                     ("snow", dict(image=dict(a=snow))), ("salt pans", dict(image=dict(a=salt))), ("shadows", dict(image=dict(a=dark)))):
        with world(dict(XX=country("a", poly(box(-FAR, -FAR, FAR, FAR)))), dict(XX=box(-FAR, -FAR, FAR, FAR)), "dem_a", "photo_a", **kw):
            fetch("fetch_ortho")                # the roads go through it (R 1), except the first
            found = coverage.photo()
            check(not found, f"{what}: no warning {found}")
    wet = lambda x, y: y < 120
    shore = lambda x, y: np.maximum((y - Y0 - 120) * 0.02, 0.4)
    with world(dict(XX=country("a", poly(box(-FAR, -FAR, FAR, FAR)), sea="zero")), dict(XX=box(-FAR, -FAR, FAR, FAR)), "dem_a", "photo_a",
               land=dict(a=lambda x, y: ~wet(x, y)), height=dict(a=shore)):
        log = fetch("fetch_dem") + fetch("fetch_ortho")
        check("WARNING" not in log and (M.DEM / "sea.npy").exists(), "a road by the sea, white in the photo: no warning")
        network(("R 3", [[100, 50], [1500, 50]], False), ("R 4", [[100, 20], [1500, 20]], True))
        found = coverage.relief()
        check([f[0] for f in found] == ["R 3"], f"a road in the sea: a warning, except on a bridge {found}")
        network()
        with contextlib.redirect_stdout(io.StringIO()) as said:
            coverage.report()
        check(not said.getvalue(), "a network without roads: nothing to say")
    M.NETWORK.unlink()


def other_checks():
    print("7. the ring, the cadastre and the credits")
    ring = dict(horizon=dict(layer="coarse", res=25, label="ring"))
    both = dict(XX=country("a", poly(AREAS["XX"]), **ring), YY=country("b", poly(TWO["YY"]), **ring))
    for files, dem, areas in ((both, "auto", TWO), (dict(XX=both["XX"], YY=YY), "auto", TWO)):
        with world(files, areas, dem, HORIZON=dict(km=3, px=32)):
            horizon = importlib.reload(importlib.import_module("horizon"))
            try:
                quiet(horizon.fetch_dem)
                h, meta = np.load(horizon.DEM_NPY), json.loads(horizon.DEM_META.read_text(encoding="utf-8"))
                x, y = np.meshgrid(meta["x0"] + np.arange(h.shape[1]) * 25, meta["y0"] + np.arange(h.shape[0]) * 25)
                off = h - ground(x, y)
                lx = x - X0
                if len(meta["sources"]) == 2:
                    check(np.abs(off[lx < 1500]).max() < 0.3 and np.abs(off[lx > 2500] - 6).max() < 0.3, "the ring: the coarse model of each country")
                    quiet(horizon.fetch_ortho)
                    pieces = [np.asarray(Image.open(f).convert("RGB")) for f in horizon.PNOA.glob("hz_*.jpg")]
                    check(len(pieces) == len(horizon.chunks()) and min(p.max() for p in pieces) > 30 and max(np.mean(p) for p in pieces) < 200, "and its photo")
                else:
                    check(np.abs(off).max() < 0.3, "a country without a coarse model: that of the neighbour, where it reaches")
            except SystemExit as e:
                check(False, f"the ring: {e}")
    zero = country("a", poly(AREAS["XX"]), sea="zero", **ring)
    with world(dict(XX=zero, YY=YY), TWO, HORIZON=dict(km=3, px=32), land=dict(a=lambda x, y: x < 2300)):
        horizon = importlib.reload(importlib.import_module("horizon"))
        try:
            quiet(horizon.fetch_dem)
            check(False, "a ring that half of it has no model: it does not stop")
        except SystemExit as e:
            check("of the ring is in the area of dem_b" in str(e), f"half of the ring without a model: {e}")
    road = [[x, 1500] for x in range(100, 4000, 100)]
    cadastre = dict(type="inspire", url="https://a.org/bu", label="A", credit="Buildings of a")
    files = dict(XX=XX | dict(sources=XX["sources"] | dict(buildings=dict(cad_a=cadastre))), YY=YY)
    network(("R 1", road, False))
    for auto, cells in ((True, 2), (False, 4)):
        with world(files, TWO, *(("auto", "auto") if auto else ("dem_a", "photo_a")), BUILDINGS_SOURCE="catastro", CATASTRO_SOURCE="cad_a"):
            fb = importlib.reload(importlib.import_module("fetch_buildings"))
            seen = []
            fb._P.fetch_cell = lambda svc, x0, y0, epsg: seen.append((x0, y0)) or []
            fb.time.sleep = lambda s: None
            quiet(fb.main)
            check(len({x for x, _ in seen}) == cells, f"the cadastre of a country, {'only on its side' if auto else 'with the names of the sources: as always'}: {len(seen)} cells")
            if auto:
                c = quiet(providers.credits)[0]
                check(all(w in c for w in ("relief of a and relief of b", "photo of a and photo of b", "Buildings of a", "OpenStreetMap")), f"credits: {c}")
    M.NETWORK.unlink()
    heights = dict(url="https://a.org/v?b={x0},{y0},{x1},{y1}", crs=CRS, res=2.5, nodata=-1, label="heights")
    with world(dict(XX=country("a", poly(AREAS["XX"]), vegetation=heights), YY=YY), TWO):
        import canopy
        check(canopy.source(M)["label"] == "heights", "the heights of the trees, from the country that has them")


def proposal_checks():
    print("8. what a new map takes")
    zone = dict(name="Z", area=poly(box(-FAR, -FAR, FAR, -8000)), options=dict(ORTHO="photo_n"))
    a = country("a", poly(AREAS["XX"]), [zone])
    a["sources"]["orthophoto"]["photo_n"] = service("n", "photo")
    files = dict(XX=a, YY=YY, ZZ=dict(new_map=dict(area=poly(AREAS["ZZ"]))))
    with world(files, TWO):
        ask = lambda x, y, w=2000, h=2000, c=None: locale_defaults.propose_window(X0 + x, Y0 + y, w, h, CRS, c)
        own_a, own_b = dict(DEM_SOURCE="dem_a", ORTHO="photo_a"), dict(DEM_SOURCE="dem_b", ORTHO="photo_b")
        auto = dict(DEM_SOURCE="auto", ORTHO="auto")
        for what, args, want, says in (
                ("inside a country", (-9000, 0), own_a, "XX: "), ("over the border", (1000, -5000), auto, "Crosses a border: XX (dem_a, photo_a) and YY (dem_b, photo_b)"),
                ("1 km from it", (-1000, -5000), auto, "Crosses a border"), ("next to a country without sources", (9000, 0), own_b, "no sources yet for ZZ"),
                ("another country chosen by hand, that it touches", (1000, -5000, 2000, 2000, "yy"), auto, "Crosses"),
                ("and one that it does not", (-9000, 0, 2000, 2000, "yy"), own_b, "YY: "),
                ("two photos in one country", (-9000, -9000), dict(DEM_SOURCE="dem_a", ORTHO="auto"), "XX (dem_a, photo_a or photo_n): one where the other ends")):
            p = ask(*args)
            check(p["options"] == want and says in p["notes"][0], f"{what}: {p['options']}; {p['notes'][0]}")


PARTS = [share_checks, relief_checks, photo_checks, one_country_checks, disk_checks, warning_checks, other_checks, proposal_checks]


def all_parts():
    """Each part in its own process."""
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    run = lambda k: subprocess.run([sys.executable, __file__, str(k + 1)], capture_output=True, text=True, encoding="utf-8",
                                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    failed = False
    with ThreadPoolExecutor(4) as ex:
        for r in ex.map(run, range(len(PARTS))):
            print(r.stdout + r.stderr, end="", flush=True)
            failed |= r.returncode != 0
    print("FAILED" if failed else "all ok")
    return failed


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(all_parts())
    part = PARTS[int(sys.argv[1]) - 1]
    with tempfile.TemporaryDirectory(prefix="assettomapper_union_") as td:
        d = Path(td) / "maps" / "union"
        d.mkdir(parents=True)
        (d / "config.py").write_text(f'TRACK_ID = "union"\nTRACK_NAME = "Union"\nCRS = "{CRS}"\n'
                                     f"WINDOW = dict(x0={X0}, y0={Y0}, w={W}, h={H})\n", encoding="utf-8")
        os.environ["ASSETTOMAPPER_WORKSPACE"] = td    # before mapcfg is imported
        sys.argv = [sys.argv[0], "--map", "union"]
        sys.path.insert(0, str(Path(__file__).resolve().parent / "gui"))
        import countries
        import coverage
        import fetch_osm
        import locale_defaults
        import mapcfg as M
        import progress
        import providers
        import sources_union
        import fetch_dem  # noqa: F401
        import fetch_ortho  # noqa: F401
        from providers import dem as _dem
        from providers import ortho_union  # noqa: F401
        _dem.time.sleep = lambda s: None
        _dem.urllib.request.urlopen = urlopen
        part()
    sys.exit(1 if bad else 0)
