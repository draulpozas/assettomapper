"""Checks what depends on the country: the region signs (region_signs.py), the country of each point (signs.style_at) and
the signs that change with it. An invented map in a temporary folder, no build nor downloads (some seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_countries.py
  1. border crossings: country, region (with and without province) and province alone, with the right panel each way;
  2. a border beside the road: one sign, or none if the road comes back (REGION_MIN_RUN);
  3. a code without a panel and a missing coat of arms: no sign, and what the log says;
  4. REGION_SIGNS_REMOVE, REGION_SIGNS, REGION_AUTO, REGION_PANELS and the panels of maps/<id>/signs/;
  5. signs.style_at on both sides of a border, with SIGN_STYLE, SIGN_STYLE_DEFAULT and neither;
  6. the signs of each country: legal speeds, kilometre posts, speed cameras, passes (also on a border), town names, road
     codes;
  7. every piece of the snapshot is drawn;
  8. where the panels and images are looked for (countries.py): countries/, maps/<id>/signs/ and the former
     signs/regions/, with what the log says of it; and every image of countries/ is in an ATTRIBUTION.txt;
  9. country.json: what is accepted, inheritance, and what each mistake says;
  10. a country that inherits its signs (San Marino) and an invented one are drawn as their files say;
  11. the signs of France, against the drawings they were agreed with: colours of the road codes and posts, frames, capitals;
  12. what a new map takes from its place (new_map of country.json, locale_defaults.py): sources, zones, CRS, the towns
      and passes next to a border, a country chosen by hand, the same by command and in the app, the mistakes of a
      new_map and the countries the app offers for the signs;
 13. countries without regions in OSM, known by their national boundary (border_map.Areas): signs both ways, enclaves
     (also between regions, such as Treviño), parts of a country without a region, old boundaries.json, country of each point and of a grid;
 14. which national boundaries fetch_osm.py downloads (an invented Overpass);
 15. kilometre posts of a road that crosses a border and has another code there;
 16. Spain: the kilometre posts (S-572, S-574, S-575) and curve panels, against the official drawings, and where they go;
 17. nothing twice in countries/: no colour in two files, nor a field that says what the country would have without it;
 19. (with 9 and 10) the drawings of a country.json: each mistake, the generic signs, signs of its own, the example of the guide;
 18. kilometre posts for both directions, each one on the right of its driver.

Every sign as a picture, to prove that a change of the code does not change them:
  selftest_countries.py --snapshot <folder>   one PNG per sign and country and per panel of the catalogue, its back, and
                                              manifest.json with the sizes in metres (the folder must not have one yet)
  selftest_countries.py --compare <folder>    draws them again and lists the ones missing, new or different (exit code 1)
The comparison is exact: only valid with the versions of Pillow, FreeType and NumPy in the manifest (it warns otherwise).
"""
from __future__ import annotations

import contextlib
import gc
import hashlib
import importlib
import io
import json
import os
import platform
import re
import sys
import tempfile
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import PIL
from PIL import Image, ImageDraw, features
from scipy.spatial import cKDTree

COUNTRIES = ("es", "it", "ch", "fr")                      # those with signs of their own
X0, Y0, W, H = 500000.0, 4400000.0, 30000.0, 12000.0  # window of the invented map (EPSG:25830)
MAP = "countries"
# coats of arms of the catalogue that are not in the repository: invented ones, in the map's folder
SHIELDS = ("escudo_castillayleon.png", "escudo_madrid.png", "escudo_navarra.png", "escudo_euskadi.png", "escudo_larioja.png")
MANIFEST = "manifest.json"
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


# ------------------------------------------------------------------------------ the invented map
def shield(path, k):
    """An invented coat of arms: a shape with transparency, different for each k."""
    im = Image.new("RGBA", (180 + 20 * k, 240), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = im.width
    d.polygon([(4, 4), (w - 4, 4), (w - 4, 150), (w / 2, 236), (4, 150)], fill=(40 * k + 30, 60, 220 - 40 * k, 255))
    d.ellipse([w / 2 - 40, 60, w / 2 + 40, 140], fill=(250, 210, 60, 255))
    im.save(path)


def make_map(ws, panels):
    """The map in the workspace ws. panels: {code: panel} of its own signs/ folder."""
    d = ws / "maps" / MAP
    (d / "data" / "osm").mkdir(parents=True)
    (d / "signs").mkdir()
    (d / "config.py").write_text(
        f'TRACK_ID = "{MAP}"\nTRACK_NAME = "Countries"\nCRS = "EPSG:25830"\n'
        f"WINDOW = dict(x0={X0}, y0={Y0}, w={W}, h={H})\n", encoding="utf-8")
    (d / "network.json").write_text(json.dumps(dict(window=dict(x0=X0, y0=Y0, w=W, h=H), nodes=[], strokes=[])),
                                    encoding="utf-8")
    for k, name in enumerate(SHIELDS):
        shield(d / "signs" / name, k)
    Image.linear_gradient("L").convert("RGBA").save(d / "signs" / "picture.png")
    for code, spec in panels.items():
        (d / "signs" / f"{code}.json").write_text(json.dumps(spec), encoding="utf-8")
    (d / "data" / "osm" / "osm.json").write_text('{"elements": []}', encoding="utf-8")
    (d / "data" / "osm" / "speed_cameras.json").write_text('{"elements": []}', encoding="utf-8")


def lonlat(p):
    lon, lat = M.to_lonlat().transform(np.asarray(p, float)[:, 0] + X0, np.asarray(p, float)[:, 1] + Y0)
    return [dict(lat=float(a), lon=float(o)) for o, a in zip(lon, lat)]


def node(i, x, y, **tags):
    return dict(type="node", id=i, tags=tags, **lonlat([(x, y)])[0])


def write_osm(name, elements):
    (M.DATA / "osm" / name).write_text(json.dumps(dict(elements=elements)), encoding="utf-8")


def borders(zones):
    """boundaries.json as fetch_osm.py writes it. zones: [(x0, x1, region code, province code or "")], strips of the map."""
    rels = []
    for x0, x1, *codes in zones:
        ring = lonlat([(x0, -900), (x1, -900), (x1, H + 900), (x0, H + 900), (x0, -900)])
        for level, code in zip((4, 6), codes):
            if code:
                rels.append(dict(type="relation", id=len(rels) + 1, members=[dict(type="way", ref=1, role="outer", geometry=ring)],
                                 tags={"boundary": "administrative", "admin_level": str(level), "ISO3166-2": code, "name": code}))
    write_osm("boundaries.json", rels)
    signs._ZONES = None                               # read once per run


@contextlib.contextmanager
def options(**opts):
    """Options of the map's config, for a while."""
    for k, v in opts.items():
        setattr(M.C, k, v)
    try:
        yield
    finally:
        for k in opts:
            delattr(M.C, k)


def road(xy, ref="R-1", z=None, k=None):
    xy = np.asarray(xy, float)
    n = len(xy)
    t = np.gradient(xy, axis=0)
    t /= np.hypot(*t.T)[:, None]
    s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    z = np.zeros(n) if z is None else z
    return SimpleNamespace(xy=xy, s=s, t=t, left=np.column_stack([-t[:, 1], t[:, 0]]), ref=ref, cls="primary", ring=False,
                           ends=["mapend", "mapend"], tree=cKDTree(xy), keep=np.ones(n, bool), hw=3.0, hwv=np.full(n, 3.0),
                           k=np.zeros(n) if k is None else k, z=z, edge_z=lambda i, side: z[i],
                           lat_z=lambda i, o: z[np.atleast_1d(i)])


def straight(x0, y0, x1, y1, **kw):
    n = int(np.hypot(x1 - x0, y1 - y0) / 2) + 1       # a sample every 2 m, like build_track
    return road(np.column_stack([np.linspace(x0, x1, n), np.linspace(y0, y1, n)]), **kw)


def bend(x, y, R, deg=45.0):
    """800 m, a curve to the right of radius R, and 800 m."""
    ds = 2.0
    n = int(np.radians(deg) * R / ds)
    k = np.r_[np.zeros(400), np.full(n, -1.0 / R), np.zeros(400)]
    a = np.pi / 2 + np.cumsum(k * ds)
    return road(np.array([x, y]) + np.cumsum(np.column_stack([np.cos(a), np.sin(a)]) * ds, axis=0), k=k)


# ------------------------------------------------------------------------------ region signs
def crossing(zones, **opts):
    """Region signs of a road of 10 km along x over the zones (None: the boundaries already written):
    ([(direction, panel, m along it)], log, signs)."""
    if zones is not None:
        borders(zones)
    st, log = straight(0, 5000, 10000, 5000), []
    with options(**opts):
        out = rs.place([st], log=log.append)
    for x in out:                                     # on the driver's right, facing them
        dr = -1 if x["face"][0] > 0 else 1
        x["dir"] = dr
        if (x["p"][1] - 5000) * dr > -3.0:
            check(False, f"{x['key']} is not on the right of the road")
    return sorted((x["dir"], x["key"], int(round(x["s"]))) for x in out), "\n".join(log), out


def same(got, want):
    """The signs of crossing(), each within 4 m of its place."""
    return len(got) == len(want) and all(g[:2] == w[:2] and abs(g[2] - w[2]) <= 4 for g, w in zip(got, sorted(want)))


def region_checks():
    P = 25                                            # m from the border to the sign
    print("1. border crossings")
    for what, a, b, to_b, to_a in (
            ("country", ("ES-NC", ""), ("FR-NAQ", ""), "FR", "ES"),
            ("country, with regions and provinces in the catalogue", ("ES-PV", "ES-VI"), ("PT-11", ""), "PT", "ES"),
            ("region", ("ES-MD", ""), ("ES-RI", ""), "auto:ES-RI", "auto:ES-MD"),
            ("region whose panel goes alone", ("ES-RI", ""), ("ES-NC", ""), "ES-NC", "auto:ES-RI"),
            ("region and province", ("ES-CL", "ES-AV"), ("ES-PV", "ES-VI"), "auto:ES-PV+ES-VI", "auto:ES-CL+ES-AV"),
            ("region, province without a panel", ("ES-MD", ""), ("ES-CL", "ES-SG"), "auto:ES-CL", "auto:ES-MD")):
        got, log, _ = crossing([(-900, 5001, *a), (5001, 10900, *b)])
        check(same(got, [(1, to_b, 5001 + P), (-1, to_a, 5001 - P)]) and not log, f"{what}: {got} {log}")
    got, log, _ = crossing([(-900, 5001, "ES-CL", "ES-SG"), (5001, 10900, "ES-CL", "ES-AV")])
    check(same(got, [(1, "auto:ES-AV", 5001 + P)]) and "ES-SG" in log, f"province alone: {got} {log}")
    got, log, _ = crossing([(-900, 5001, "ES-MD", ""), (5001, 10900, "ES-MD", "")])
    check(not got and not log, "two areas with the same code: none")
    os.remove(M.DATA / "osm" / "boundaries.json")
    check(rs.place([straight(0, 5000, 10000, 5000)]) == [], "without boundaries.json: none")

    print("2. a border beside the road")
    es, fr = ("ES-NC", ""), ("FR-NAQ", "")
    zigzag = [(-900, 3001, *es), (3001, 3101, *fr), (3101, 3201, *es), (3201, 3301, *fr), (3301, 3401, *es), (3401, 10900, *fr)]
    got, _, _ = crossing(zigzag)
    check(same(got, [(1, "FR", 3401 + P), (-1, "ES", 3001 - P)]), f"crossed five times: one sign each way, at the last crossing {got}")
    got, _, _ = crossing([(-900, 3001, *es), (3001, 3301, *fr), (3301, 10900, *es)])
    check(not got, f"300 m on the other side: none {got}")
    got, _, _ = crossing([(-900, 3001, *es), (3001, 3501, *fr), (3501, 10900, *es)])
    check(same(got, [(1, "FR", 3001 + P), (1, "ES", 3501 + P), (-1, "FR", 3501 - P), (-1, "ES", 3001 - P)]),
          f"500 m on the other side: a sign at each crossing {got}")
    got, _, _ = crossing([(-900, 9801, *es), (9801, 10900, *fr)])
    check(same(got, [(1, "FR", 9801 + P), (-1, "ES", 9801 - P)]), f"the road ends 200 m after the border: signs {got}")

    print("3. no panel, no coat of arms")
    got, log, _ = crossing([(-900, 5001, *es), (5001, 10900, "MA-01", "")])
    check(same(got, [(-1, "ES", 5001 - P)]) and "no panel in the catalogue" in log and log.endswith("MA"), f"country without a panel: {got} {log}")
    got, log, _ = crossing([(-900, 5001, "ES-MD", ""), (5001, 10900, "ES-AN", "")])
    check(same(got, [(-1, "auto:ES-MD", 5001 - P)]) and log.endswith("ES-AN"), f"region without a panel: {got} {log}")
    zones = [(-900, 5001, "ES-MD", ""), (5001, 10900, "ES-CL", "ES-AV")]
    f = M.DIR / "signs" / "escudo_castillayleon.png"
    f.rename(f.with_suffix(".off"))
    got, log, _ = crossing(zones)
    f.with_suffix(".off").rename(f)
    check(same(got, [(-1, "auto:ES-MD", 5001 - P)]) and "lack of a coat of arms" in log and f.name in log,
          f"without the coat of arms of the region: no sign, not even of the province {got} {log}")
    got, log, _ = crossing([(-900, 5001, "ES-MD", ""), (5001, 10900, "ES-CL", "ES-ZA")])
    check(same(got, [(1, "auto:ES-CL", 5001 + P), (-1, "auto:ES-MD", 5001 - P)]) and not log,
          f"without that of the province: the region alone, and the log does not say so {got} {log}")

    print("4. options of the map")
    zones = [(-900, 3001, *es), (3001, 7001, *fr), (7001, 10900, *es)]
    got, _, _ = crossing(zones, REGION_SIGNS_REMOVE=[(X0 + 3010, Y0 + 5000)])
    check(same(got, [(1, "ES", 7001 + P), (-1, "FR", 7001 - P)]), f"REGION_SIGNS_REMOVE: only the ones of the other crossing {got}")
    panels = {"here": dict(style="brown", size=(2.0, 1.6), image="picture.png", top="AQUÍ", bottom="HEMEN")}
    hand = [dict(road="R-1", at=(X0 + 1000, Y0 + 5000), toward=(X0 + 2000, Y0 + 5000), panel="here", after=50.0),
            dict(road="R-1", at=(X0 + 1000, Y0 + 5000), toward=(X0, Y0 + 5000), panel="IT")]
    mine = [(1, "here", 1050), (-1, "IT", 975)]
    got, _, out = crossing(zones, REGION_PANELS=panels, REGION_SIGNS=hand)
    check(same(got, mine), f"REGION_SIGNS: only those of the config {got}")
    check([(x["w"], x["h"]) for x in out if x["key"] == "here"] == [(2.0, 1.6)], "with the size of the panel of REGION_PANELS")
    got, _, _ = crossing(zones, REGION_PANELS=panels, REGION_SIGNS=hand, REGION_AUTO=True)
    check(len(got) == 6 and same([g for g in got if g[2] < 2000], mine), "and REGION_AUTO = True: also the automatic ones")
    got, _, _ = crossing(zones, REGION_AUTO=False)
    check(not got, "REGION_AUTO = False: none")
    got, _, out = crossing([(-900, 5001, *es), (5001, 10900, "SI-001", "")])
    check([(x["w"], x["h"]) for x in out if x["key"] == "SI"] == [(3.0, 1.0)] and rs.spec_of("SI")["title"] == "OF THE MAP",
          "a panel of maps/<id>/signs/ wins over the common one")
    got, _, _ = crossing([(-900, 5001, "ES-MD", ""), (5001, 10900, "ES-GA", "")])
    check(same(got, [(1, "ES-GA", 5001 + P), (-1, "auto:ES-MD", 5001 - P)]), f"and adds codes to the catalogue {got}")


# ------------------------------------------------------------------------------ country of a point
def point(x):
    return (x, 5000.0)


def style_checks():
    print("5. country of each point (signs.style_at)")
    at = lambda *xs: list(signs.style_at([point(x) for x in xs]))
    ES, IT, PT, SM, VA, SEA = 1000, 3000, 5000, 7000, 9000, 20000
    zones = [(-900, 2000, "ES-CT", "ES-GI"), (2000, 4000, "IT-23", ""), (4000, 6000, "PT-11", ""), (6000, 8000, "SM-07", ""),
             (8000, 10000, "VA-01", "")]
    borders(zones)
    check(at(1998, 2002) == ["es", "it"], "each side of the border has its own")
    check(at(SM) == ["sm"] and at(VA) == ["va"], "San Marino and the Vatican: themselves, not Italy")
    check(at(SEA, IT, ES) == ["it", "it", "es"], "where it is not known: the first known one of the points asked")
    check(at(SEA) == ["es"] and at(SEA, PT) == ["pt", "pt"], "alone: the first of the map")
    with options(SIGN_STYLE_DEFAULT="ch"):
        check(at(PT, IT, ES, SEA) == ["pt", "it", "es", "ch"], "with SIGN_STYLE_DEFAULT: that one, only where it is not known")
    with options(SIGN_STYLE="it", SIGN_STYLE_DEFAULT="ch"):
        check(at(ES, IT, PT, SEA) == ["it"] * 4, "SIGN_STYLE: the same in all the map")
    with options(SIGN_STYLE="auto"):
        check(at(ES, IT) == ["es", "it"], 'SIGN_STYLE = "auto": as without it')
    borders([(4000, 6000, "HR-18", "")])
    check(at(PT) == ["hr"] and countries.signs("hr") is countries.signs(countries.PRESET), "a country without a folder: the generic signs")
    borders([(6000, 8000, "", "IT-GE")])
    check(at(PT, SM) == [countries.PRESET] * 2, "no known country in the map (a province does not count): the generic signs")
    signs._ZONES = None
    with options(SIGN_STYLE_DEFAULT="it"):
        check(at(PT) == ["it"], "or SIGN_STYLE_DEFAULT")
    signs._ZONES = None
    for name in ("SIGN_STYLE_DEFAULT", "SIGN_STYLE"):
        for value in ("xx", "_europe"):               # not a country
            with options(**{name: value}):
                try:
                    at(PT)
                    check(False, f"{name} = {value} stops")
                except SystemExit as e:
                    check(name in str(e) and repr(value) in str(e), f"it stops: {e}")


# ------------------------------------------------------------------------------ signs of each country
STRIPS = dict(es=("ES-CT", 0), it=("IT-23", 1), ch=("CH-VS", 2), sm=("SM-07", 3), pt=("PT-11", 4), fr=("FR-ARA", 5))  # 5 km each, in this order
SIGNS_OF = dict(es="es", it="it", ch="ch", sm="sm", pt="pt", fr="fr")          # country of a point asked alone


def border_passes():
    """The signs of a pass at x = 5000, with a border at some m from it."""
    write_osm("osm.json", [node(1, 5000, 5000, natural="saddle", name="Haizea mendatea", ele="1773", **{"name:es": "Puerto del Viento"})])
    x = np.arange(0.0, 10000.1, 2.0)
    st = road(np.column_stack([x, np.full(len(x), 5000.0)]), z=1773.0 - 0.1 * np.abs(x - 5000))
    es, plain = "Puerto del Viento / Haizea mendatea", "Haizea mendatea"

    def signs_at(border, west, east, region_signs=False):
        """[(direction, country, name, x)] of the two signs."""
        borders([(-900, border, west, ""), (border, 10900, east, "")])
        quiet = lambda *a: None
        out = pass_signs.place([st], quiet, avoid=rs.place([st], log=quiet) if region_signs else ())
        return sorted((p["dir"], *p["key"].split("|")[0].split(":")[1:], int(x[p["i"]])) for p in out)

    for what, west, east, a, b in (("ES / IT", "ES-CT", "IT-23", ("es", es), ("it", plain)), ("CH / IT", "CH-VS", "IT-23", ("ch", plain), ("it", plain)),
                                   ("ES / PT, without signs of its own", "ES-CT", "PT-11", ("es", es), ("pt", plain))):
        got = signs_at(5001, west, east)
        check(got == [(-1, *a, 4988), (1, *b, 5012)], f"a pass on the border {what}: each sign of the country it stands in {got}")
    got = signs_at(5031, "CH-VS", "IT-23")
    check(got == [(-1, "ch", plain, 4988), (1, "ch", plain, 5012)], f"the border 30 m past the pass: both of the same country {got}")
    got = signs_at(5021, "ES-CT", "IT-23", True)
    check(got == [(-1, "es", es, 4958), (1, "it", plain, 5080)],
          f"and where the sign makes room for that of the border: that of the place where it ends up {got}")


def country_checks():
    print("6. signs of each country")
    borders([(5000 * k, 5000 * k + 5000, iso, "") for iso, k in STRIPS.values()])
    els, cams, rds = [], [], {}
    for c, (_, k) in STRIPS.items():
        x = 5000 * k + 2500
        els += [node(10 * k + 1, x, 8200, place="village", name=f"Villa {c}"),
                dict(type="way", id=10 * k + 2, tags=dict(landuse="residential"),
                     geometry=lonlat([(x - 90, 8000), (x + 90, 8000), (x + 90, 8400), (x - 90, 8400), (x - 90, 8000)])),
                node(10 * k + 3, x, 3000, natural="saddle", name="Haizea mendatea", ele="1773", **{"name:es": "Puerto del Viento"})]
        cams.append(node(10 * k + 4, x, 6000, highway="speed_camera", maxspeed="70"))
        y = np.arange(500.0, 9500.1, 2.0)
        rds[c] = road(np.column_stack([np.full(len(y), x), y]), ref=f"X-{k}", z=1773.0 - 0.1 * np.abs(y - 3000))
    write_osm("osm.json", els)
    write_osm("speed_cameras.json", cams)
    with contextlib.redirect_stdout(None):
        placed = signs.place(list(rds.values()), lambda *a: None)
    of = lambda c, kind: [x["key"] for x in placed if x["st"] is rds[c] and x["key"].split(":")[0] == kind]
    for c, sty in SIGNS_OF.items():
        check(of(c, "town") == [f"town:{sty}:Villa {c}"] * 2 and of(c, "townend") == [f"townend:{sty}:Villa {c}"] * 2,
              f"{c}: town entry and exit on both sides, {sty}")
        km = of(c, "km")
        check(len(km) == (0 if sty == "ch" else 18) and all(k.startswith(f"km:{sty}:X-") for k in km), f"{c}: {len(km)} kilometre posts")
        ways = [{(x["key"], x["i"]) for x in placed if x["st"] is rds[c] and x["kind"] == "km" and x["dir"] == dr} for dr in (1, -1)]
        check(ways[0] == ways[1] and 2 * len(ways[0]) == len(km), f"{c}: the same ones at the same places for both directions")
        check(of(c, "radar") == (["radar:es:70"] * 2 if sty == "es" else []), f"{c}: speed camera signs {of(c, 'radar')}")
        got = {x["key"] for x in pass_signs.place([rds[c]], log=lambda *a: None)}
        name = "Puerto del Viento / Haizea mendatea" if sty == "es" else "Haizea mendatea"
        check(got == {f"pass:{sty}:{name}|1773"}, f"{c}: pass {got}")

    border_passes()
    borders([(5000 * k, 5000 * k + 5000, iso, "") for iso, k in STRIPS.values()])

    def curve(c, R, town=False):
        """Is there a sign before a curve of radius R in the country c?"""
        st = bend(5000 * STRIPS[c][1] + 1500, 1000, R, 120.0 if town else 45.0)
        got = signs.curve_signs(st, [st], lambda *a: None, np.full(len(st.xy), "Villa" if town else "", object), None,
                                dict(curve=0, series=0, advise=0, hidden=0))
        return any(x["key"] in ("curve_l", "curve_r") for x in got)

    # a sign goes where the legal speed is 20 km/h over the one of the curve: 5 x sqrt(R)
    check([curve(c, 166.0) for c in SIGNS_OF] == [True] * 6, "a curve of 65 km/h: in all, at 90 km/h")
    check([curve(c, 128.0) for c in SIGNS_OF] == [True] * 6, "a curve of 57 km/h: in all")
    check([curve(c, 198.0) for c in SIGNS_OF] == [False] * 6, "a curve of 71 km/h: in none")
    check([curve(c, 41.0, True) for c in SIGNS_OF] == [False] * 6 and [curve(c, 31.0, True) for c in SIGNS_OF] == [True] * 6,
          "in a town, 50 km/h: not before a curve of 32 km/h, yes before one of 28")
    with options(SIGN_VMAX={"it": 80}):
        check([curve(c, 166.0) for c in SIGNS_OF] == [True, False, True, False, True, True], "SIGN_VMAX = 80 in Italy: not there, nor in San Marino")
    with options(SIGN_VMAX={"it": 80, "sm": 90}):
        check([curve(c, 166.0) for c in ("it", "sm")] == [False, True], "and with 90 of its own, yes in San Marino")
    for c, want in (("es", "1.773 m"), ("it", "1773 m s.l.m."), ("sm", "1773 m s.l.m."), ("ch", "1773 m"), ("fr", "alt. 1773 m")):
        check(sign_text.altitude_text(1773, c) == want, f"{c}: altitude {sign_text.altitude_text(1773, c)!r}")
    check(sign_text.altitude_text(616, "es") == "616 m", "es: 616 m")
    for m, want in ((100, "0,5 km"), (1500, "1,5 km"), (3100, "3 km"), (9900, "10 km")):
        check(sign_text.length_text(m, "es") == want, f"length panel of {m} m: {want}")
    codes = ("A-6", "AP-7", "N-403", "M-501", "AV-P-703", "SP25", "SS 26", "A9", "E 62")
    check(all(art.is_code(r, "es") for r in codes), "road codes: " + ", ".join(codes))
    check(not any(art.is_code(r, "es") for r in ("21", "", None, "Belvedere", "Col")), "not codes: 21, none, names")


# ------------------------------------------------------------------------------ the pieces
# The names of the pieces are of this test, not the keys of the atlas: they do not change when those do. Everything that
# calls the drawing code is in sign_pieces() and panel_pieces().
CODES = dict(es=dict(motorway=("A-6", "primary"), toll=("AP-7", "primary"), national=("N-403", "primary"),
                     primary=("M-501", "primary"), secondary=("M-501", "secondary"), tertiary=("M-501", "tertiary")),
             it=dict(primary=("SS 26", "primary"), secondary=("SP25", "secondary")),
             ch=dict(primary=("A9", "primary"), secondary=("H21", "secondary")),
             fr=dict(motorway=("A 9", "primary"), national=("N 116", "primary"), departmental=("D 914", "secondary"),
                     metropolitan=("M 6", "secondary"), corsica=("T 10", "primary"), communal=("C 5", "tertiary"),
                     primary=("N 20", "primary")))
CODES["sm"] = CODES["it"]
TOWN, TWO = "Peñaranda del Río", "Villafría / Ibarrondo"


def sign_pieces(c):
    """{name: (image, (width, height) in m, image of the back)} of every sign of a country."""
    has = countries.signs(c)["designs"]
    keys = {k: f"{k}:{c}" for k in ("curve_r", "curve_l", "curves_r", "curves_l", "cross", "narrow", "roundabout", "yield", "stop", "round_ahead")}
    keys |= {k: f"{k}:{c}" for k in ("chev_l", "chev_r")}
    for kind in ("town", "townend"):
        keys |= {kind: f"{kind}:{c}:{TOWN}", f"{kind}_two_lines": f"{kind}:{c}:{TWO}", f"{kind}_short": f"{kind}:{c}:Oz"}
    keys["town_capitals"] = f"town:{c}:{TOWN.upper()}"
    keys |= {"pass_1773m": f"pass:{c}:Collado Alto|1773", "pass_616m_two_lines": f"pass:{c}:{TWO}|616",
             "pass_long_name": f"pass:{c}:Puerto de la Peña del Águila|2469"}
    if c != "ch":                                     # no kilometre posts in Switzerland
        keys |= {"km_7": f"km:{c}:{'N-1' if c == 'es' else 'SP25'}:7", "km_123_long_code": f"km:{c}:AV-P-703:123"}
        keys |= {f"km_{km}_short_code": f"km:{c}:T-1:{km}" for km in (7, 43, 510)} | {"km_510_long_code": f"km:{c}:AV-P-703:510"}
    if c == "es":                                     # S-572, S-574 (State) and S-575, of the colour of the road; narrow panels
        keys |= {f"km_{what}_{km}": f"km:es:{ref}:{km}:{cls}" for what, (ref, cls) in CODES["es"].items() for km in (7, 510)}
        keys |= {f"chev_{side}_narrow_{k}": f"chev_{side}:es:{k}" for side in "lr" for k in (1, 2)}
    if c == "fr":                                     # the head of the post is of the colour of the road
        keys |= {f"km_{what}": f"km:fr:{ref}:23" for what, (ref, _) in CODES["fr"].items()}
    keys |= {f"advise_{v}": f"adv:{c}:{v}" for v in (30, 60, 100)}
    keys |= {f"length_{m}m": f"len:{c}:{sign_text.length_text(m, c)}" for m in (1500, 3000)}
    if has.get("radar"):
        keys |= {f"camera_{v}": f"radar:{c}:{v}" for v in (70, 100)} | {"camera_section": f"radar_tramo:{c}"}
        keys |= {f"distance_{m}m": f"dist:{c}:{sign_text.section_text(m, c)}" for m in (800, 2500, 16000)}
    art.SPECS.clear()
    arrow = lambda **sp: ("arrow", dict(dict(country=c, side="R", ref="", cls="primary", lines=[("Fuentesauce", 12000), (TOWN, 145000)]), **sp))
    pre = lambda ring, *br: ("pre", dict(country=c, ring=ring, branches=[dict(th=t, ref=r, cls=k, names=n) for t, r, k, n in br]))
    for what, (ref, cls) in CODES[c].items():
        art.SPECS[f"arrow_{what}"] = arrow(ref=ref, cls=cls)
        art.SPECS[f"advance_{what}"] = pre(False, (-90, ref, cls, ["Navalosa"]), (0, ref, cls, [TOWN, "Los Pinares"]))
    art.SPECS["arrow_left"] = arrow(side="L", ref=CODES[c]["primary"][0], lines=[("Poggiorosso", 3000)])
    art.SPECS["arrow_left_name"] = arrow(side="L", ref="Belvedere")
    art.SPECS["advance_ring"] = pre(True, (-100, "SP25", "primary", ["La Fonte"]), (10, "SP30b", "secondary", ["Porto Chiaro", TOWN]),
                                    (110, "", "tertiary", ["Marina di Valle"]))
    art.SPECS["advance_no_name"] = pre(False, (-60, "", "tertiary", []), (5, "", "tertiary", [TOWN]), (80, "21", "tertiary", ["Aosta"]))
    keys |= {k: k for k in art.SPECS}
    A = art.draw_atlas(set(keys.values()), maxh=art.ATLAS_HARD)
    imgs = A.pictures()
    out = {}
    for name, key in keys.items():
        one = art.Atlas()                             # in the atlas, one back serves several plates: here, each has its own
        one.add(key, imgs[key], A.size[key], "own")
        out[f"{c}/{name}"] = (imgs[key], A.size[key], one.pictures()[one.back[key]])
    art.SPECS.clear()
    return out


def panel_pieces():
    """The same of every panel of the catalogue, those of a region with its province, and two of REGION_PANELS."""
    row = lambda code: "row" in rs.CATALOG[code]
    names = {code: f"auto:{code}" if row(code) else code for code in rs.CATALOG}
    names |= {two: "auto:" + two for two in ("ES-CL+ES-AV", "ES-PV+ES-VI")}
    names |= {"map_brown": "map_brown", "map_green": "map_green"}
    own = dict(map_brown=dict(style="brown", size=(2.0, 1.6), image="picture.png", top="CUADRILLA DE AQUÍ", bottom="HEMENGO KUADRILLA"),
               map_green=dict(style="green", size=(2.6, 2.3), rows=[
                   dict(shield="escudo_madrid.png", top="ARRIBA", bottom="GOIAN"),
                   dict(shield="escudo_navarra.png", top="COMARCA DE", bottom="AQUÍ", big_bottom=True)]))
    out = {}
    with options(REGION_PANELS=own):
        for name, key in names.items():
            if rs.missing_shields(key):               # not placed either; in a comparison, it comes out as missing
                continue
            A = rs.draw_atlas([key])
            out[f"panels/{name}"] = (A.img.crop(A.cells[key]), rs.size_of(rs.spec_of(key)), A.img.crop(A.cells[A.back[key]]))
    return out


def pieces():
    out = {}
    for c in COUNTRIES:
        out |= sign_pieces(c)
    return out | panel_pieces()


def versions():
    return dict(python=platform.python_version(), pillow=PIL.__version__, freetype=features.version("freetype2"), numpy=np.__version__)


def snapshot(folder):
    if (folder / MANIFEST).exists():
        raise SystemExit(f"{folder / MANIFEST} exists: delete the folder first, or give another one")
    got = pieces()
    for name, (img, _, back) in got.items():
        f = folder / f"{name}.png"
        f.parent.mkdir(parents=True, exist_ok=True)
        img.save(f)
        back.save(f.with_name(f.stem + ".back.png"))
    (folder / MANIFEST).write_text(json.dumps(dict(versions=versions(), pieces={n: list(map(float, p[1])) for n, p in got.items()}),
                                              indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(got)} pieces -> {folder}")


def difference(img, path):
    """What changes in a picture, or None."""
    if not path.exists():
        return "no picture in the reference"
    a, b = np.asarray(img.convert("RGBA")).astype(int), np.asarray(Image.open(path).convert("RGBA")).astype(int)
    if a.shape != b.shape:
        return f"{b.shape[1]} x {b.shape[0]} px -> {a.shape[1]} x {a.shape[0]} px"
    d = np.abs(a - b).max(2)
    return f"{(d > 0).sum()} px different, by {d.max()} at most" if d.any() else None


def compare(folder):
    """Number of pieces missing, new or different from the snapshot in folder."""
    if not (folder / MANIFEST).exists():
        raise SystemExit(f"{folder / MANIFEST} does not exist: make it with --snapshot")
    ref = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    now = versions()
    if now != ref["versions"]:
        print(f"WARNING: other versions ({now}) than those of the reference ({ref['versions']}): the text may change by itself")
    got, n = pieces(), 0
    for name in sorted(set(got) | set(ref["pieces"])):
        why = []
        if name not in got:
            why = ["missing"]
        elif name not in ref["pieces"]:
            why = ["new"]
        else:
            img, size, back = got[name]
            old = ref["pieces"][name]
            if np.abs(np.subtract(size, old)).max() > 0.0005:
                why.append(f"{old} m -> {list(map(float, size))} m")
            f = folder / f"{name}.png"
            why += [f"{part}: {d}" for part, d in (("front", difference(img, f)), ("back", difference(back, f.with_name(f.stem + ".back.png")))) if d]
        if why:
            n += 1
            print(f"   {name}: {'; '.join(why)}")
    print(f"{len(got)} pieces, {len(ref['pieces'])} in the reference: {n} differences")
    return n


def piece_checks():
    print("7. pieces")
    got = pieces()
    empty = [n for n, (img, size, back) in got.items() if not img.getchannel("A").getbbox() or not back.getchannel("A").getbbox() or min(size) <= 0]
    check(not empty, f"{len(got)} pieces drawn {empty}")
    for c in COUNTRIES:                               # where capitals are the rule, a name in capitals is the same drawing
        equal = np.array_equal(*(np.asarray(got[f"{c}/{k}"][0]) for k in ("town", "town_capitals")))
        check(equal == (c in ("es", "fr")), f"{c}: town names {'in capitals' if equal else 'as written'}")


# ------------------------------------------------------------------------------ the folders
@contextlib.contextmanager
def folders(**values):
    """Other folders (or shipped files) for countries.py, for a while."""
    old = {k: getattr(countries, k) for k in values}
    for k, v in values.items():
        setattr(countries, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(countries, k, v)


def put(path, what):
    """A panel (dict: its title) or the text or bytes of a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(what, str) and not what.startswith("{"):
        what = json.dumps(dict(style="eu", size=[1.5, 1.2], title=what))
    path.write_bytes(what if isinstance(what, bytes) else what.encode())


def stops(f, path):
    try:
        f()
    except SystemExit as e:
        return str(path) in str(e)
    return False


def folder_checks():
    print("8. the folders of the panels")
    listed = {d.name: (d / "ATTRIBUTION.txt").read_text(encoding="utf-8") if (d / "ATTRIBUTION.txt").exists() else ""
              for d in (countries.COUNTRIES_DIR / c for c in countries.codes())}
    loose = [f.name for f in countries.COUNTRIES_DIR.rglob("*") if f.suffix.lower() in (".png", ".jpg", ".jpeg")
             and f.name not in listed.get(f.relative_to(countries.COUNTRIES_DIR).parts[0], "")]
    check(not loose, f"every image of countries/ is in the ATTRIBUTION.txt of its country {loose}")
    own = dict(here=dict(style="green", size=(2.6, 1.3), rows=[dict(shield="escudo_avila.png", top="A", bottom="B")]))
    with options(REGION_PANELS=own):
        found = countries.image("escudo_avila.png", None, M.DIR)
        check(not rs.missing_shields("here") and found == countries.COUNTRIES_DIR / "ES" / "regions" / "escudo_avila.png",
              f"a common coat of arms named by REGION_PANELS: {found}")

    with tempfile.TemporaryDirectory(prefix="assettomapper_folders_") as td:
        td = Path(td)
        com, old, mine = td / "countries", td / "signs" / "regions", td / "map"
        put(com / "ES" / "entry.json", "common")
        put(com / "ES" / "regions" / "ES-AA.json", '{"row": {"top": "A", "bottom": "B"}}')
        put(com / "ES" / "regions" / "a.png", b"of ES")
        put(com / "FR" / "regions" / "a.png", b"of FR")
        put(com / "FR" / "regions" / "f.png", b"f")
        (com / "_base").mkdir()
        for f in ("_europe/signs.json", "ES/country.json", "ES/escudo_estado_blanco.png"):          # the drawings of the panels
            put(com / f, (countries.COUNTRIES_DIR / f).read_bytes())
        shipped = {"ES.json": '{"title": "old", "size": [1, 1], "style": "eu"}', "s.png": b"shipped"}
        hashes = {"ES.json": hashlib.sha256(json.dumps(json.loads(shipped["ES.json"]), sort_keys=True,
                                                       ensure_ascii=False).encode()).hexdigest(),
                  "s.png": hashlib.sha256(shipped["s.png"]).hexdigest()}
        with folders(COUNTRIES_DIR=com, LEGACY_DIR=old, _SHIPPED=hashes):
            check(countries.codes() == ["ES", "FR"] and countries.legacy_notes() == [], "without signs/regions/: nothing to say")
            put(old / "ES.json", json.dumps(json.loads(shipped["ES.json"]), indent=4).replace("\n", "\r\n").encode("utf-8-sig"))
            put(old / "s.png", shipped["s.png"])
            put(old / "README.md", b"as shipped or not")
            check(countries.legacy_notes() == [] and countries.panel("ES")["title"] == "common",
                  f"signs/regions/ as shipped (another layout, CRLF, BOM): no notes {countries.legacy_notes()}")

            put(old / "ES-ZZ.json", '{"row": {"shield": "z.png", "top": "A", "bottom": "Z"}}')
            put(old / "GB.json", "added")
            put(old / "z.png", b"z")
            put(old / "loose.png", b"loose")
            cat = countries.catalog()
            check(cat["GB"]["title"] == "added" and cat["ES-ZZ"]["row"]["country"] == "ES"
                  and countries.image("z.png", "ES") == old / "z.png", "a panel and a coat of arms added there are used")
            notes = countries.legacy_notes()
            want = ["ES-ZZ.json is still read, for now: move it to countries/ES/regions/ES-ZZ.json",
                    "GB.json is still read, for now: move it to countries/GB/entry.json",
                    "loose.png is still read, for now: move it to maps/<id>/signs/",
                    "z.png is still read, for now: move it to countries/ES/regions/"]
            check(sorted(notes) == sorted("signs/regions/" + w for w in want), f"and the notes say where to: {notes}")

            for f in ("ES-ZZ.json", "GB.json", "z.png", "loose.png"):
                (old / f).unlink()
            put(old / "ES.json", "changed")
            put(old / "ES-AA.json", "of the user")
            put(old / "a.png", b"changed")
            check(countries.panel("ES")["title"] == "common" and "row" in countries.panel("ES-AA")
                  and countries.image("a.png", "ES") == com / "ES" / "regions" / "a.png",
                  "changed there, or with a code or name of countries/: countries/ wins")
            notes = countries.legacy_notes()
            keep = " wins): to keep yours, put it in maps/<id>/signs/"
            want = [f"{n} is no longer used (countries/ES/{w}{keep}" for n, w in
                    (("ES-AA.json", "regions/ES-AA.json"), ("ES.json", "entry.json"), ("a.png", "regions/a.png"))]
            check(sorted(notes) == sorted("signs/regions/" + w for w in want), f"and the notes say so: {notes}")
            log = []
            borders([(-900, 5001, "ES-MD", ""), (5001, 10900, "ES-RI", "")])
            rs.place([straight(0, 5000, 10000, 5000)], log=log.append)
            check([m for m in log if "signs/regions/" in m] == ["region signs: " + n for n in notes],
                  "rs.place logs them once, not once per sign")

            check(countries.image("a.png", "ES") == com / "ES" / "regions" / "a.png"
                  and countries.image("a.png", "FR") == com / "FR" / "regions" / "a.png"
                  and countries.image("f.png", "ES") == com / "FR" / "regions" / "f.png"
                  and countries.image("s.png", "ES") == old / "s.png" and countries.image("no.png", "ES") is None,
                  "image: the folder of its country, those of the others, signs/regions/")
            put(mine / "signs" / "a.png", b"of the map")
            put(mine / "signs" / "ES.json", "of the map")
            check(countries.image("a.png", "ES", mine) == mine / "signs" / "a.png"
                  and countries.panel("ES", mine)["title"] == "of the map", "maps/<id>/signs/ wins: images and panels")

            for bad_file in (old / "ES.json", com / "ES" / "entry.json"):
                text = bad_file.read_bytes()
                bad_file.write_text("{ broken", encoding="utf-8")
                check(stops(countries.legacy_notes, bad_file), f"a broken JSON stops with its name: {bad_file.relative_to(td)}")
                bad_file.write_bytes(text)


# ------------------------------------------------------------------------------ country.json
# a complete country that needs no preset, different from the ones there are
WHOLE = {
    "shapes": {"tip": [[0, 0], [0.4, 0.3], [0, 0.6]]},
    "designs": {
        "stake": {"size": [0.4, 1.0], "mount": {"on": "ground"}, "draw": [
            {"fill": "#F5F5F0"}, {"rect": [0, 0, 0.4, 0.4], "fill": "road.bg"},
            {"text": "{ref}", "at": [0.2, 0.3], "cap": 0.06, "max": 0.36, "fill": "road.fg"},
            {"text": "{km}", "at": [0.2, 0.7], "cap": 0.12, "max": 0.36, "fill": "#161616"}]},
        "board": {"size": [1.2, 0.6], "mount": {"on": "post", "height": 1.0}, "draw": [
            {"fill": "#143C96"}, {"shape": "tip", "every": 0.4, "fill": "#F5F5F0"}]}},
    "decimal": ",", "thousands": "",
    "km_post": {"kind": "stake"},
    "chevron": {"kind": "board"},
    "colors": {"town_frame": "#C8141E"}, "measures": {"town_line": 0.05},
    "town": {"upper": False},
    "pass": {"wrap": 0, "ele_text": "{} m", "names": ["name"]},
    "direction": {"upper": False, "distance": "{}"},
    "road_codes": {"pattern": "[A-Z]+ ?\\d", "colors": [{"prefix": ["A", "N"], "bg": "#C8141E", "fg": "#F5F5F0"},
                              {"prefix": ["D"], "bg": "#FAC800", "fg": "#161616"}, {"bg": "#F5F5F0", "fg": "#161616"}]},
}


def raw_signs(c):
    """The signs of a country or a preset of countries/, as they are in its file."""
    folder = countries.ROOT / "countries" / c
    read = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))
    return read("signs.json") if c[0] == "_" else read("country.json").get("signs", {})


@contextlib.contextmanager
def country_files(**specs):
    """A folder of countries with these country.json (their "signs", or the text of the file) and the coat of arms of those that
    name it, for a while. _name=...: the signs.json of a preset; without _europe, that of countries/."""
    arms = countries.COUNTRIES_DIR / "ES" / "escudo_estado_blanco.png"
    with tempfile.TemporaryDirectory(prefix="assettomapper_countries_") as td:
        for c, spec in ({"_europe": raw_signs("_europe")} | specs).items():
            put(Path(td) / c / ("signs.json" if c[0] == "_" else "country.json"),
                spec.encode() if isinstance(spec, str) else json.dumps(spec if c[0] == "_" else dict(name=c, signs=spec)).encode())
            if arms.name in str(spec):
                put(Path(td) / c / arms.name, arms.read_bytes())
        with folders(COUNTRIES_DIR=Path(td)):
            yield


def country_file_checks():
    print("9. country.json")
    check(countries.problems() == [], f"those of countries/: no problems {countries.problems()}")
    known = sorted(c.lower() for c in countries.codes())
    check(countries.with_signs() == known and countries.own_signs().keys() == {c for c in known if raw_signs(c.upper()).keys() - {"inherit"}}, f"countries with signs: {countries.with_signs()}")
    plain = countries.signs(countries.PRESET)
    check(all((countries.signs(c) == plain) == (not raw_signs(c.upper())) for c in known), "those that say nothing of theirs have the generic ones")
    check(countries.signs("sm") == countries.signs("it") and countries.lineage("sm") == ["sm", "it"], "San Marino: the signs of Italy")
    with country_files(XA=WHOLE, XB=dict(inherit="XA", decimal=".", km_post=None, **{"pass": dict(wrap=9)}),
                       XC=dict(inherit="XB", km_post=dict(kind="post")), XD='{"name": "Only a name"}'):
        a, b, c = map(countries.signs, ("xa", "xb", "xc"))
        check(countries.with_signs() == ["xa", "xb", "xc", "xd"] and countries.lineage("xc") == ["xc", "xb", "xa"], "inheritance in a chain")
        check(countries.signs("xd") == countries.signs(countries.PRESET) and "yield" in a["designs"], "what is left out, from _europe")
        check(b["pass"] == a["pass"] | dict(wrap=9) and b["town"] == a["town"], "a field of a group changes only that field")
        check((a["decimal"], b["decimal"], c["decimal"]) == (",", ".", ".") and b["km_post"] is None and c["km_post"]["kind"] == "post",
              "null takes off what is inherited, and another can put it again")

    with country_files(_base=dict(colors=dict(ink="#101010", paper="#F0F0F0")), _other=dict(inherit="_base", colors=dict(line="ink"), decimal="."),
                       XA={k: v for k, v in WHOLE.items() if k != "decimal"} | dict(inherit="_other", colors=dict(mine="line"),
                                       road_codes=WHOLE["road_codes"] | dict(colors=[dict(prefix=["A"], bg="paper", fg="ink"), dict(prefix=["B"], bg="paper", fg="line"),
                                                                                     dict(bg="paper", fg="mine")])),
                       XB=dict(inherit="XA", colors=dict(ink="#0000FF"))):
        a, b = map(countries.signs, ("xa", "xb"))
        inks = lambda s: [r["fg"] for r in s["road_codes"]["colors"]]
        check(inks(a) == [(16, 16, 16, 255)] * 3 and inks(b) == [(0, 0, 255, 255)] * 3 and a["pass"] == b["pass"] and a["decimal"] == ".",
              f"a colour with a name, also by another name: a country that changes it changes it everywhere {inks(b)}")
        check(countries.lineage("xb") == ["xb", "xa"] and countries.with_signs() == ["xa", "xb"], "a preset that inherits; none is a country")
    rule = dict(colors=[dict(bg="red", fg="white")])
    with country_files(XA=dict(colors=dict(red="#0000FF"), road_codes=rule), XB=dict(road_codes=rule)):
        a, b = (countries.signs(c)["road_codes"]["colors"][0]["bg"] for c in ("xa", "xb"))
        check((a, b) == ((0, 0, 255, 255), (200, 20, 30, 255)), "without inherit, the colours of _europe; one can be changed, only there")
    for what, files in (("a preset with a mistake", dict(_europe=dict(town=dict(upper="no")))),
                        ("a preset that names a colour that is not there", dict(_europe=dict(road_codes=dict(colors=[dict(bg="purple", fg="#161616")]))))):
        with country_files(XA=WHOLE, XB=dict(inherit="XA"), **files):
            got = countries.problems()
            check(len(got) == 1 and got[0].startswith(f"countries/_europe/signs.json: {next(iter(files['_europe']))}.") and countries.with_signs() == [],
                  f"{what}: said once, of its file {got}")

    def says(msg, files, field):
        """The only problem of the files is of this field of XX; the build stops with it; the others are still there."""
        with country_files(XA=WHOLE, **files):
            got = countries.problems()
            try:
                countries.signs("xa")
                stopped = None
            except SystemExit as e:
                stopped = str(e)
            check(len(got) == 1 and got[0].startswith(f"countries/XX/country.json: {field}: ") and stopped == got[0]
                  and countries.with_signs() == ["xa"], f"{msg}: {got}")

    change = lambda **kw: dict(XX=dict(inherit="XA", **kw))
    says("unknown field", change(decimals="."), "signs.decimals")
    says("unknown field in a group", change(town=dict(color="#000000")), "signs.town.color")
    says("another type", change(**{"pass": dict(wrap="20")}), "signs.pass.wrap")
    says("true is not a number", change(**{"pass": dict(wrap=True)}), "signs.pass.wrap")
    says("a colour that is not in colors", change(road_codes=dict(colors=[dict(bg="purple", fg="#161616")])), "signs.road_codes.colors")
    says("a colour that is not written as one", change(colors=dict(mine="C8141E")), "signs.colors")
    says("a name in capitals", change(colors=dict(Mine="#C8141E")), "signs.colors")
    says("a name for a colour that is not there", change(colors=dict(mine="purple")), "signs.colors.mine")
    says("names in a circle", change(colors=dict(mine="mine")), "signs.colors.mine")
    says("said once, not in those that inherit", change(town=dict(upper="no")) | dict(XB=dict(inherit="XX")), "signs.town.upper")
    says("a preset that is not there", dict(XX=dict(inherit="_nowhere")), "signs.inherit")
    says("a group that is not one", change(**{"pass": "brown"}), "signs.pass")
    says("every so many km, a whole number", change(km_post=dict(every=[dict(km=2.5, kind="stake")])), "signs.km_post.every")
    says("a post without its drawing", change(km_post=dict(every=[dict(km=10, kind="tall")])), "signs.km_post.every")
    says("nor the usual one", change(km_post=dict(kind="tall")), "signs.km_post.kind")
    says("nor the curve panel", change(chevron=dict(kind="tall")), "signs.chevron.kind")
    says("narrow panels: from the widest", change(chevron=dict(narrow=[0.4, 0.8])), "signs.chevron.narrow")
    says("not one of the options", change(road_codes=dict(colors=[{"class": "motorway", "bg": "red", "fg": "white"}, dict(bg="red", fg="white")])), "signs.road_codes.colors")
    says("a text instead of yes or no", change(direction=dict(upper="true")), "signs.direction.upper")
    says("a measure with a name that is not there", change(measures=dict(town_radius="big")), "signs.measures.town_radius")
    says("measures in a circle", change(measures=dict(a="a")), "signs.measures.a")
    says("a letter that is not in the folder", change(font="letters.ttf"), "signs.font")
    says("null where it cannot be", change(town=None), "signs.town")
    says("a text without its place for the number", change(**{"pass": dict(ele_text="m")}), "signs.pass.ele_text")
    says("a bad regular expression", change(road_codes=dict(pattern="(")), "signs.road_codes.pattern")
    says("no rule for the rest of the roads", change(road_codes=dict(colors=WHOLE["road_codes"]["colors"][:2])), "signs.road_codes.colors")
    bare = dict(_bare={})                              # without the generic signs, all of it has to be there
    says("something missing", bare | dict(XX=dict({k: v for k, v in WHOLE.items() if k != "town"}, inherit="_bare")), "signs.town")
    says("something missing in a group", bare | dict(XX=WHOLE | dict(inherit="_bare", chevron=dict(narrow=[0.8]))), "signs.chevron.kind")
    says("inherits from a country that is not there", dict(XX=dict(inherit="XB")), "signs.inherit")
    says("inherits from itself", dict(XX=dict(inherit="XX")), "signs.inherit")
    says("without a name", dict(XX='{"signs": {"inherit": "XA"}}'), "name")
    says("unknown block", dict(XX='{"name": "X", "sings": {}}'), "sings")
    says("and one that inherits from it is left out too", dict(XX=dict(inherit="XA", town=dict(upper="no")), XB=dict(inherit="XX")), "signs.town.upper")
    design_file_checks(says, change)
    with country_files(XA=dict(inherit="XB"), XB=dict(inherit="XA"), XC=dict(inherit="XA")):
        got = countries.problems()
        check(len(got) == 2 and all("circle" in m for m in got) and countries.with_signs() == [], f"inheritance in a circle: {got}")
    with country_files(XX="{ broken"):
        got = countries.problems()
        check(len(got) == 1 and "country.json" in got[0] and "JSON" in got[0], f"not JSON: {got}")
    print("   a mistake, in a build and in the app")
    with country_files(XA=WHOLE, XX=dict(inherit="XA", town=dict(upper="no"))):
        want = countries.problems()
        import relayout
        check(relayout.build_problem() == want[0], f"rebuild.ps1 and build_track.py stop before they start: {relayout.build_problem()}")
        import server                                 # the app, opened with the mistake already there
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def get(path):
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", headers={"X-GUI-Token": server.TOKEN})
            with urllib.request.urlopen(req) as r:
                return r.read()
        page, got = get("/"), json.loads(get("/api/maps"))
        check(b"<html" in page and got["notices"] == want and MAP in [m["id"] for m in got["maps"]],
              f"the app opens, with its maps and the notice: {got['notices']}")
        check(json.loads(get(f"/api/map/{MAP}"))["id"] == MAP, "and opens a map")
        put(countries.COUNTRIES_DIR / "XX" / "country.json", b'{"name": "X"}')
        check(json.loads(get("/api/maps"))["notices"] == [], "corrected, without opening the app again: no notice")
        srv.shutdown()
        srv.server_close()
    countries.problems()                              # reads again those of countries/
    check("LAYOUTS" in relayout.build_problem(), "without mistakes, the build goes on to the next check")


def design_file_checks(says, change):
    print("   its drawings")
    plate = dict(size=[1.0, 0.5], mount=dict(on="post", height=1.5))
    new = lambda *draw, **kw: change(designs={"stop": plate | dict(draw=list(draw)) | kw})
    bad = lambda msg, *draw, field="signs.designs", **kw: says(msg, new(*draw, **kw), field)
    solved = "signs.designs.stop"
    bad("a plate without size", dict(fill="red"), size=None)
    bad("a height on the ground", dict(fill="red"), mount=dict(on="ground", height=1.0))
    bad("a post without height", dict(fill="red"), mount=dict(on="post"))
    bad("another place to stand", dict(fill="red"), mount=dict(on="wall"))
    bad("something that is not a figure", dict(oval=[0, 0, 1, 1], fill="red"))
    bad("two figures in one element", dict(rect=[0, 0, 1, 0.5], circle=[0.5, 0.2, 0.1], fill="red"))
    bad("a field of another figure", dict(rect=[0, 0, 1, 0.5], every=0.2, fill="red"))
    bad("a figure without colour", dict(rect=[0, 0, 1, 0.5]))
    bad("a colour that is not there", dict(fill="purple"))
    bad("a text without its place", dict(text="A", fill="red"))
    bad("coordinates that are not numbers", dict(rect=[0, 0, "one", 0.5], fill="red"))
    bad("a polygon of two points", dict(polygon=[[0, 0], [1, 0]], fill="red"))
    bad("a figure out of the plate", dict(circle=[0.5, 0.25, 0.3], fill="red"), field=solved)
    bad("a shape that is not there", dict(shape="star", fill="red"), field=solved)
    bad("an image that is not there", dict(image="no.png", box=[0, 0, 1, 0.5]), field=solved)
    bad("something to write that this sign does not have", dict(text="{km}", at=[0.5, 0.4], cap=0.1, fill="red"), field=solved)
    bad("the colour of the road out of a kilometre post", dict(fill="road.bg"), field=solved)
    bad("only for some roads, the same", dict(only=["N-"], fill="red"), field=solved)
    says("a base that is not there", change(designs=dict(stop=dict(base="plate", draw=[]))), solved)
    says("a base with its size", change(designs=dict(stop=dict(base="triangle", size=[1, 1], draw=[]))), "signs.designs")
    says("the mirror of one that is not there", change(designs=dict(stop=dict(mirror="pots"))), solved)
    says("bases in a circle", change(designs=dict(a=dict(base="b", draw=[]), b=dict(base="a", draw=[]), stop=dict(base="a", draw=[]))), solved)
    says("a sign that nothing uses", change(designs=dict(stpo=plate | dict(draw=[dict(fill="red")]))), "signs.designs.stpo")
    says("a path with a letter that is not one", change(shapes=dict(tip="M 0 0 L 1 0 Q 1 1 0 1 Z")), "signs.shapes")
    says("a path that does not start with M", change(shapes=dict(tip="L 1 0 1 1 Z")), "signs.shapes")
    says("the colour of the road in a pass sign", change(colors=dict(pass_bg="road.bg")), "signs.designs.pass")
    print("   those that stretch")
    name = dict(text="{name}", cap=0.3, fill="black")
    grows = lambda sign="pass", content=name, **kw: change(designs={sign: dict(pad=[0.2, 0.2], mount=dict(on="post", height=1.5), draw=[dict(fill="red")], content=content) | kw})
    says("a size and a content", grows(size=[1, 1]), "signs.designs")
    says("a content without margins", grows(pad=None), "signs.designs")
    says("margins from the width", grows(pad=["0.1w", 0.2]), "signs.designs")
    says("a sign of a fixed size that stretches", grows("stop", dict(name, text="STOP")), "signs.designs.stop")
    says("something to write that a pass does not have", grows(content=dict(name, text="{km}")), "signs.designs.pass")
    says("a piece of two kinds", grows(content=dict(name, shape="arrow")), "signs.designs")
    says("a field of another piece", grows(content=dict(name, scale=2)), "signs.designs")
    says("a mistake deep inside", grows(content=dict(column=[name, dict(row=[name, dict(shape="arrow")])])), "signs.designs")
    says("a shape that is not there, deep inside", grows(content=dict(column=[name, dict(row=[dict(shape="star", fill="red")])])), solved.replace("stop", "pass"))
    says("a design inside itself", grows(content=dict(row=[dict(design="pass")])), "signs.designs.pass")
    says("a junction in another sign", grows(content=dict(junction=raw_signs("_europe")["designs"]["advance"]["content"]["junction"], fill="red", label=name)), "signs.designs.pass")
    says("an advance sign without one", grows("advance", dict(name, text="{names}")), "signs.designs.advance")


def stretching_checks():
    print("   the signs that stretch, in an invented country")
    square = lambda *draw, content, **kw: dict(pad=[0.1, 0.1], mount=dict(on="post", height=3.0), draw=[dict(fill="blue"), *draw], content=content) | kw
    line = lambda text, **kw: dict(text=text, cap=0.2, fill="white") | kw
    mine = dict(town=square(content=dict(column=[line("{first}"), line("{others}", cap=0.1)], gap=0.1), ratio=3),
                arrow_r=square(content=dict(gap=0.1, row=[line("{names}", pitch=0.5), line("{distances}", pitch=0.5)])))
    with country_files(XX=dict(designs=mine | {"pass": None, "advance": None, "townend": None}, direction=dict(distance="{} km"))):
        one, two = (art.picture(f"town:xx:{n}") for n in ("Villa", "Villa / Uri"))
        check(one[1] == (3 * 0.4, 0.4) and np.allclose(two[1], (3 * 0.6, 0.6)) and one[0].size == (360, 120),
              f"as high as its lines, at least 3 times as wide, and nothing for the one it does not have {one[1]} {two[1]}")
        art.SPECS.update({s: ("arrow", dict(country="xx", side=s, ref="N-1", cls="primary", lines=[("Uno", 3000), ("Dos", 12000)])) for s in "RL"})
        right, left = art.picture("R"), art.picture("L")
        flip = np.asarray(left[0])[:, ::-1]
        check(np.isclose(right[1][1], 0.9) and right[1] == left[1] == art.size("L") and not np.array_equal(flip, np.asarray(right[0])),
              f"its own arrow of two lines; to the left, its mirror with the text the right way round {right[1]}")
        art.SPECS["pre"] = ("pre", dict(country="xx", branches=[dict(th=0, ref="", names=["Uno"])]))
        x = dict(kind="town", st=straight(500, 5000, 9600, 5000), i=5, dir=1)
        with options(SIGN_STYLE="xx"):
            got = [y["key"] for y in signs.of_country([dict(x, key="town:xx:Villa"), dict(x, key="townend:xx:Villa")])]
        check(got == ["town:xx:Villa"] and art.lift(got[0]) == 3.0 and art.design("pre") is None and art.design("pass:xx:Col|7") is None,
              f"without end of town, passes nor advance signs (null): they are not placed {got}")
        art.SPECS.clear()
        check(sign_text.distance_text(12000, "xx") == "12 km", "distances with their unit")
        size = art.size("town:xx:Villa")
        put(countries.COUNTRIES_DIR / "XX" / "own.ttf", Path(sign_text.FONT).read_bytes())
        put(countries.COUNTRIES_DIR / "XX" / "country.json", json.dumps(dict(name="XX", signs=dict(font="own.ttf", designs=mine))).encode())
        check(countries.problems() == [] and sign_text.font(20, "xx").path.endswith("own.ttf") and sign_text.font(20, "pt").path == sign_text.FONT
              and np.allclose(art.size("town:xx:Villa"), size, atol=0.01), "letters of its own, only for its signs")
        sign_text._font.cache_clear()                     # it keeps the file open, and the folder could not be deleted
        gc.collect()
    countries.problems()


def panel_checks():
    print("   the region signs are designs too")
    mine = dict(designs=dict(panel_wide=dict(size=[3.0, 1.0], mount=dict(on="post", height=2.0), draw=[
        dict(fill="red"), dict(text="{title}", at=[1.5, 0.6], cap=0.3, max=2.8, fill="white"), dict(text="{motto}", at=[1.5, 0.9], cap=0.1, max=2.8, fill="white")])))
    panel_ = lambda **kw: json.dumps(dict(style="wide", title="EXAMPLE") | kw).encode()
    with country_files(XX=mine, XY={}):
        put(countries.COUNTRIES_DIR / "XX" / "entry.json", panel_())
        put(countries.COUNTRIES_DIR / "XY" / "entry.json", panel_(motto="HELLO"))
        check(countries.problems() == [], f"a style of its own, that another country can use {countries.problems()}")
        with options(REGION_PANELS=dict(here=dict(style="wide", title="A"), rows=dict(rows=[dict(style="wide", title="A"), dict(style="eu", title="B")]), no=dict(style="wild"))):
            check(rs.size_of(rs.spec_of("here")) == (3.0, 1.0) and rs.lift("here") == 2.0 and rs.colour("here") == "#c8141e" and
                  rs.draw_panel(rs.spec_of("here")).size == (3 * rs.PPM, rs.PPM), "and a panel of a map, with its size, height and colour")
            check(np.isclose(rs.size_of(rs.spec_of("rows"))[1], rs.STACKED * 2.2) and rs.lift("rows") == 1.4, "rows of two styles")
            check(stops(lambda: rs.size_of(rs.spec_of("no")), "there is no style 'wild'"), "a style that nobody has stops, with the ones there are")
        put(countries.COUNTRIES_DIR / "XX" / "entry.json", panel_(style="wild"))
        put(countries.COUNTRIES_DIR / "XY" / "entry.json", panel_(subtitle="HELLO"))
        got = countries.problems()
        check(len(got) == 2 and "/XX/entry.json: " in got[0] and "'wild'" in got[0] and "/XY/entry.json: subtitle: " in got[1],
              f"a style that is not there, or a text that it does not write: {got}")
    countries.problems()


def example_checks():
    """The country that countries/README.md gives as an example is drawn; and sign_sheet.py draws any."""
    text = (countries.ROOT / "countries" / "README.md").read_text(encoding="utf-8")
    example = text.split("**An example**", 1)[1].split("```json", 1)[1].split("```", 1)[0]
    import sign_sheet
    with country_files(XX=example):
        check(countries.problems() == [], f"the example of countries/README.md is well written {countries.problems()}")
        A = art.draw_atlas({"stop:xx", "stop:pt", "km:xx:N-1:7", "km:xx:N-1:10"})
        check([A.size[f"km:xx:N-1:{km}"] for km in (7, 10)] == [(0.4, 0.725), (0.5, 1.6)] and A.uv("stop:xx").tolist() != A.uv("stop:pt").tolist(),
              "its own stop, and a big post every 10 km")
        im = sign_sheet.sheet("xx")
        check(im.width == sign_sheet.WIDE and im.height > 1000, f"sign_sheet.py: {im.width} x {im.height} px")
    countries.problems()


def changed(a, b):
    """Names of the pieces that are different in two results of sign_pieces(), without the country."""
    pic = lambda p: (p[1], np.asarray(p[0]).tobytes(), np.asarray(p[2]).tobytes())
    return sorted(n.split("/")[1] for n, m in zip(a, b, strict=True) if pic(a[n]) != pic(b[m]))


def own_signs_checks():
    print("10. signs of a country that inherits, and of a new one")
    it, sm = sign_pieces("it"), sign_pieces("sm")
    check(all(n.startswith("sm/") for n in sm) and changed(it, sm) == [], f"San Marino: the {len(sm)} pieces, as those of Italy {changed(it, sm)}")
    raw = raw_signs("IT")
    with country_files(IT=raw, SM=dict(inherit="IT", colors=dict(town_bar="#0000FF"))):
        got = changed(sm, sign_pieces("sm"))
        check(got == ["townend", "townend_short", "townend_two_lines"], f"its own colour of the bar of the end of town: changes {got}")
        check(changed(it, sign_pieces("it")) == [], "and nothing in Italy")
    with country_files(IT=raw, SM=dict(inherit="IT", colors=dict(direction_bg="#00AA00"))):
        got = changed(sm, sign_pieces("sm"))
        check(got == sorted(n[3:] for n in sm if n[3:].startswith(("arrow", "advance"))),
              f"one colour with a name changed: in the {len(got)} signs that have it, and no other")
    raw = raw_signs("ES")
    more = dict(XB=dict(colors=dict(townend_frame="#0000FF")), XC=dict(measures=dict(townend_line=0.06)), XD=dict(direction=dict(upper=True)))
    with country_files(XA=raw, **{c: dict(inherit="XA", **v) for c, v in more.items()}):
        new = ("xa", "xb", "xc", "xd")
        CODES.update(dict.fromkeys(new, CODES["es"]))
        plain, *others = [sign_pieces(c) for c in new]
        got = [changed(plain, p) for p in others]
        check(got[0] == got[1] == ["townend", "townend_short", "townend_two_lines"], f"townend_frame, townend_line: change the exit sign alone {got[:2]}")
        check(got[2] == sorted(n[3:] for n in plain if n[3:].startswith(("arrow", "advance"))),
              f"direction.upper: changes the {len(got[2])} direction signs and nothing else")
        for c in new:
            del CODES[c]
    with country_files(XX=WHOLE, XY=dict(inherit="XX", measures=dict(town_line=0.022))):
        keys = [f"km:xx:{r}:7" for r in ("D 12", "N 205", "A40", "C 3")] + [f"town:{c}:Villa" for c in ("xx", "xy")]
        imgs = art.draw_atlas(set(keys)).pictures()
        top = [imgs[k].getpixel((80, 12)) for k in keys[:4]]          # head of the post, over the letters
        want = [(250, 200, 0, 255), (200, 20, 30, 255), (200, 20, 30, 255), (245, 245, 240, 255)]
        check(top == want, f"kilometre post with the head of the colour of its road: {top}")
        red = [int((np.asarray(imgs[k])[60, :60, 1] < 100).sum()) for k in keys[4:]]      # little green: the frame
        check(14 <= red[0] <= 16 and 6 <= red[1] <= 8, f"frame of the town sign of 5 cm and of 2.2 cm (3 px per cm): {red} px")
        check(sign_text.altitude_text(1773, "xx") == "1773 m" and sign_text.osm_name({"name": "Col", "name:es": "Collado"}, "xx") == "Col",
              "altitude and name of a pass by default")
    generic_checks()
    stretching_checks()
    panel_checks()
    example_checks()
    countries.problems()


def generic_checks():
    print("   the generic signs, and invented countries that change something of them")
    CODES.update(dict.fromkeys(("pt", "xa", "xb", "xc"), CODES["es"]))
    pt = sign_pieces("pt")
    same_as = [c for c in ("de", "at", "si") if CODES.update({c: CODES["es"]}) or changed(pt, sign_pieces(c))]
    check(len(pt) > 30 and not same_as, f"Portugal, Austria, Germany and Slovenia: the same {len(pt)} pieces")
    disc = dict(size=[0.9, 0.9], mount=dict(on="post", height=2.0), draw=[dict(circle=[0.45, 0.45, 0.45], fill="red")])
    mast = lambda w, h, **m: dict(size=[w, h], mount=dict(on="ground", **m), draw=[dict(fill="post_head"), dict(text="{km}", at=[w / 2, 0.5], cap=0.1, max=0.9 * w, fill="post_text")])
    with country_files(PT={}, XA=dict(designs=dict(stop=disc)), XB=dict(colors=dict(warning_bg="yellow")),
                       XC=dict(designs=dict({"cross": None}, big=mast(0.5, 2.0), small=mast(0.3, 1.2, sink=0.2)),
                               km_post=dict(every=[dict(km=100, kind="big"), dict(km=10, kind="small")]))):
        got = changed(pt, sign_pieces("xa"))
        check(got == ["stop"] and art.lift("stop:xa") == 2.0 and art.lift("stop:pt") == 1.5, f"its own STOP, higher: that sign and no other {got}")
        got = changed(pt, sign_pieces("xb"))
        check(got == ["cross", "curve_l", "curve_r", "curves_l", "curves_r", "narrow", "roundabout", "yield"], f"one colour: all the warnings yellow {got}")
        keys = [art.km_key("xc", "N-1", km, "primary") for km in (7, 20, 200)] + ["stop:pt", "stop:xc", "stop:xa"]
        A = art.draw_atlas(keys)
        check([A.size[k] for k in keys[:3]] == [(0.4, 0.725), (0.3, 1.2), (0.5, 2.0)] and [art.lift(k) for k in keys[:3]] == [0, -0.2, 0],
              "two tall posts of its own, each at its km, one of them 20 cm into the ground")
        check(len({A.back[k] for k in keys[:3]}) == 3, "each one with its back")
        check(A.uv(keys[3]).tolist() == A.uv(keys[4]).tolist() != A.uv(keys[5]).tolist(), "the signs that two countries share, once in the atlas")
        x = dict(kind="tri", st=straight(500, 5000, 9600, 5000), i=5, dir=1)
        with options(SIGN_STYLE="xc"):
            got = [y["key"] for y in signs.of_country([dict(x, key="cross"), dict(x, key="yield"), dict(x, key="radar:70")])]
        check(got == ["yield:xc"], f"a sign that the country does not have (null) is not placed {got}")
        got = {art.road_colours(c, r, k) for c in ("pt", "de", "at", "si") for r in ("A 23", "A-1", "N-338", "B 107")
               for k in ("primary", "secondary", "tertiary", None)}
        check(got == {((245, 245, 240, 255), (22, 22, 22, 255))}, f"generic road codes: black on white on every road {got}")
    for c in ("pt", "de", "at", "si", "xa", "xb", "xc"):
        del CODES[c]


def spain_checks():
    print("16. Spain: kilometre posts and curve panels")
    white, black = (245, 245, 240, 255), (22, 22, 22, 255)
    red, orange, brown, yellow = (200, 20, 30, 255), (240, 130, 20, 255), (153, 94, 52, 255), (250, 200, 0, 255)
    roads = {"N-204": ("primary", red), "NA-666": ("primary", orange), "ZA-320": ("secondary", brown), "CV-400": ("tertiary", yellow)}
    A = art.draw_atlas({art.km_key("es", r, km, cls) for r, (cls, _) in roads.items() for km in (43, 510)}
                       | {f"chev_{d}:{n}" for d in "lr" for n in art.chevron_sizes("es")} | {"chev_l:it", "chev_l:ch", "chev_l:fr"})
    pics = A.pictures()
    for r, (cls, bg) in roads.items():
        plate, tall = (art.km_key("es", r, km, cls) for km in (43, 510))
        im, big = pics[plate], pics[tall]
        W = im.width
        check(A.size[plate] == (0.4, 0.6) and im.getpixel((W // 2, 8)) == im.getpixel((6, im.height // 2)) == bg
              and im.getpixel((W // 2, int(0.55 * W))) == white, f"{r} km 43: plate with a frame of its colour, white inside")
        check(big.getpixel((3, 3))[3] == 0 and big.getpixel((W - 4, 12)) == big.getpixel((W // 2, big.height - 9)) == bg
              and A.size[tall][1] == 1.8 and 0.36 < A.size[tall][0] < 0.38, f"{r} km 510: tall post with a slanted top, all of its colour")
        arms = np.asarray(big)[int(2.2 * W):int(3.6 * W), :, :3]
        check(bool((arms != bg[:3]).any()) == r.startswith("N-"), "   with the coat of arms" if r.startswith("N-") else "   without coat of arms")
    check([art.km_kind("es", k) for k in (9, 10, 11, 100)] == ["plate", "tall", "plate", "tall"]
          and {art.km_kind(c, k) for c in ("it", "fr") for k in (9, 10)} == {"post"}, "tall every 10 km in Spain; in Italy and France, all as before")

    check(art.chevron_sizes("es") == {"es": (1.6, 0.4), "es:1": (0.8, 0.4), "es:2": (0.4, 0.4)}, "panels of 1.6, 0.8 and 0.4 m")
    blue = (0, 63, 255)
    for n, name in ((4, "es"), (2, "es:1"), (1, "es:2")):
        for d in "lr":
            a = np.asarray(pics[f"chev_{d}:{name}"])[..., :3].astype(int)
            mid = np.abs(a[a.shape[0] // 2] - blue).sum(1) > 200                   # white along the middle and near the top
            top = np.abs(a[a.shape[0] // 8] - blue).sum(1) > 200
            shift = np.flatnonzero(np.diff(mid.astype(int)) > 0), np.flatnonzero(np.diff(top.astype(int)) > 0)
            inner = np.diff(np.r_[0, mid.astype(int), 0])
            ahead = np.flatnonzero(mid).mean() - np.flatnonzero(top).mean()          # the tips are ahead of the arms
            check((inner == 1).sum() == n and abs(mid.mean() - 0.5) < 0.02 and (ahead > 0) == (d == "r"),
                  f"chev_{d}:{name}: {n} chevrons, half of it white, pointing {dict(l='left', r='right')[d]}")

    print("   where they go")
    borders([(-900, 10900, "ES-MD", "")])
    st = straight(1000, 500, 1000, 9500, ref="M-501")
    with contextlib.redirect_stdout(None):
        km = [x for x in signs.place([st], lambda *a: None) if x["kind"] == "km"]
        fr = straight(1000, 500, 1000, 9500, ref="D 45")
    A = signs.draw_atlas([x["key"] for x in km])
    plates, posts = signs.meshes(km, A, lambda x, y: (x, y))
    check(len(km) == len(plates) / 2 == 18, f"{len(km)} posts on 9 km, for both directions")
    tall = [int(x["key"].split(":")[3]) % 10 == 0 for x in km]
    low = [float(plates[2 * k][0][:, 1].min()) for k in range(len(km))]
    check(any(tall) and all(lo == (-0.1 if t else 0.7) for lo, t in zip(low, tall)) and len(posts) == tall.count(False),
          f"bottom edge at 0.70 m on a post, the tall one 10 cm into the ground {low}")
    borders([(-900, 10900, "FR-OCC", "")])
    with contextlib.redirect_stdout(None):
        km = [x for x in signs.place([fr], lambda *a: None) if x["kind"] == "km"]
    plates, posts = signs.meshes(km, signs.draw_atlas([x["key"] for x in km]), lambda x, y: (x, y))
    check(len(km) == 18 and not posts and all(p[0][:, 1].min() == 0 for p in plates), "in France, on the ground without post, as before")

    def panels(region, wall=None, other=None):
        """[(key, point)] of the panels of a curve of 40 m; wall: m from the asphalt to a retaining wall; other: another road."""
        borders([(-900, 10900, region, "")])
        st = bend(1000, 1000, 40.0, 120.0)
        if wall is not None:
            st.wall = {s: np.full(len(st.xy), wall) for s in (1, -1)}
            st.wall_up = {s: np.ones(len(st.xy), bool) for s in (1, -1)}
        got = signs.chevron_panels([st], signs.Clearance([st] + ([other(st)] if other else [])))
        return [x["key"] for x in got], got, st
    keys, got, st = panels("ES-MD")
    check(keys and {k.split(":", 1)[1] for k in keys} == {"es"} and len({k[:6] for k in keys}) == 2, f"with room: {len(keys)} of 1.6 m, both ways")
    ends = [np.asarray(x["p"]) + s * 0.8 * np.array([-x["face"][1], x["face"][0]]) for x in got for s in (-1, 1)]
    check(min(st.tree.query(e)[0] for e in ends) >= 3.0 + signs.PLATE_CLEAR, "no end of a panel over the asphalt")
    P, F = (np.array([x[k] for x in got]) for k in ("p", "face"))
    pairs = [(i, j) for i in range(len(got)) for j in range(i) if keys[i][:6] != keys[j][:6] and np.hypot(*(P[i] - P[j])) < 3]
    apart = [np.hypot(*(P[i] - P[j])) for i, j in pairs]
    check(len(pairs) == len(keys) / 2 and min(apart) >= 2.15 and max(F[i] @ F[j] for i, j in pairs) < 0,
          f"those of the two directions, {min(apart):.2f} m between centres and turned away from each other")
    n = len(keys)
    for wall, size in ((1.8, "es:1"), (1.5, "es:2")):
        keys, *_ = panels("ES-MD", wall)
        check(len(keys) == n and {k.split(":", 1)[1] for k in keys} == {size}, f"a wall {wall} m from the asphalt: {len(keys)} of {art.chevron_sizes('es')[size][0]} m {set(keys)}")
    keys, *_ = panels("IT-25")
    check(keys and {k.split(":", 1)[1] for k in keys} == {"it"}, f"in Italy, its own: {len(keys)}")


def nothing_twice_checks():
    print("17. nothing twice in countries/")
    raw = {c: s for c in ("_europe", *countries.codes()) if (s := raw_signs(c))}

    def leaves(v, path=()):
        for k, x in v.items():
            yield from leaves(x, (*path, k)) if isinstance(x, dict) else [(*path, k)]

    def without(v, path):
        return {k: without(x, path[1:]) if k == path[0] else x for k, x in v.items() if (k,) != path}

    def twice(raw):
        """What is written twice in {country or preset: its signs}."""
        out, of = [], {}
        for c, s in raw.items():
            for name, x in s.get("colors", {}).items():
                if x[0] == "#":
                    of.setdefault(x.upper(), []).append(f"{c} {name}")
            for kind in ("shapes", "designs"):
                for name, x in s.get(kind, {}).items():
                    if x is not None and not (isinstance(x, dict) and x.keys() == {"base"}):      # to name another is not a copy
                        of.setdefault(json.dumps(x, sort_keys=True), []).append(f"{c} {name}")
            loose = set(re.findall("#[0-9A-Fa-f]{6}", json.dumps({k: v for k, v in s.items() if k != "colors"})))
            out += [f"{c}: {x} without a name" for x in sorted(loose)]
        out += [f"{x[:40]}: {', '.join(names)}" for x, names in of.items() if len(names) > 1]
        for c in raw:
            if c[0] == "_":
                continue
            with country_files(**raw):
                full = countries.signs(c.lower())
            for path in leaves(raw[c]):
                with country_files(**raw | {c: without(raw[c], path)}):
                    if not countries.problems() and countries.signs(c.lower()) == full:
                        out.append(f"{c}: {'.'.join(path)}: the same without it")
        return out
    got = twice(raw)
    check(not got, f"{len(raw)} files, no colour or field twice {got}")
    bad = {k: raw[k] for k in ("_europe", "IT", "SM")}
    bad["SM"] = dict(inherit="IT", shapes=dict(tip=raw["_europe"]["shapes"]["arrow"]), measures=dict(town_radius=0.07), colors=dict(rosso="#D40000", other="#123456"), road_codes=dict(colors=[dict(bg="#FFFFFF", fg="black")]))
    got = twice(bad)
    check(got == ["SM: #FFFFFF without a name", "[[0, 0], [0.5, 0], [1, 0.5], [0.5, 1], [: _europe arrow, SM tip", "#D40000: IT town_bar, SM rosso",
                  "SM: shapes.tip: the same without it", "SM: measures.town_radius: the same without it",
                  "SM: colors.rosso: the same without it", "SM: colors.other: the same without it"], f"and it finds them {got}")
    countries.problems()


def france_checks():
    print("11. France")
    red, yellow, cyan, white, black = (200, 20, 30, 255), (250, 180, 0, 255), (0, 145, 210, 255), (245, 245, 240, 255), (22, 22, 22, 255)
    want = {"A 9": red, "N 116": red, "D 914": yellow, "D19A": yellow, "M 6": cyan, "T 10": cyan, "C 5": white, "VC 12": white}
    got = {ref: art.road_colours("fr", ref, "secondary") for ref in want}
    check(all(got[r] == (bg, white if bg in (red, cyan) else black) for r, bg in want.items()), "road codes: A and N red, D yellow, M and T cyan, the rest white")
    pics = dict(art.draw_atlas({f"km:fr:{r}:7" for r in want} | {f"{k}:fr:Céret" for k in ("town", "townend")} | {"chev_l:fr"}).pictures())
    check(all(pics[f"km:fr:{r}:7"].getpixel((80, 12)) == bg for r, bg in want.items()), "and the head of the kilometre posts")
    px = {k: pics[f"{k}:fr:Céret"].getpixel((300, 10)) for k in ("town", "townend")}      # the frame, 3.3 cm from the edge
    check(px == dict(town=red, townend=black), f"town signs: red frame on entry, black on exit {px}")
    one = dict(country="fr", ref="D 45", cls="tertiary")
    for what, kind, spec in (("arrows", "arrow", lambda n: one | dict(side="R", lines=[(n, 3000)])),
                             ("advance signs", "pre", lambda n: dict(country="fr", branches=[dict(one, th=0, names=[n]), dict(th=90, ref="", cls="", names=[n])]))):
        art.SPECS.update(a=(kind, spec("Bourg-d'Essai")), b=(kind, spec("BOURG-D'ESSAI")))
        two = dict(art.draw_atlas({"a", "b"}).pictures())
        check(np.array_equal(np.asarray(two["a"]), np.asarray(two["b"])), f"{what}: names in capitals")
    art.SPECS.clear()
    A = art.draw_atlas({"chev_l:fr", "pass:fr:Col d'Essai|715"})
    check(A.size["chev_l:fr"] == (0.6, 0.6) and A.pictures()["pass:fr:Col d'Essai|715"].getpixel((60, 60)) == black, "curve panel of 60 cm, black pass sign")
    name = lambda **t: sign_text.osm_name(t, "fr")
    check(name(**{"name:fr": "Col d'Essai", "name": "Puerto de Prueba"}) == "Col d'Essai / Puerto de Prueba" and name(name="Col") == "Col",
          "name of a pass: name:fr and name")


# ------------------------------------------------------------------------------ new maps
# name, lat, lon, country, CRS, DEM_SOURCE, cadastre, orthophoto, sign style
PLACES = [
    ("Madrid", 40.42, -3.70, "Spain", 25830, None, None, None, "es"),
    ("Barcelona", 41.39, 2.17, "Spain", 25830, None, None, None, "es"),
    ("Santiago de Compostela", 42.88, -8.54, "Spain", 25830, None, None, None, "es"),
    ("Vitoria", 42.85, -2.67, "Spain", 25830, None, "araba", None, "es"),
    ("Pamplona", 42.81, -1.65, "Spain", 25830, None, "navarra", None, "es"),
    ("Bern", 46.95, 7.45, "Switzerland", 25832, "swiss+tinitaly", None, "swissimage", "ch"),
    ("Turin", 45.07, 7.69, "Italy", 25832, "tinitaly", None, "agea2012", "it"),
    ("Florence", 43.77, 11.26, "Italy", 25832, "tinitaly", None, "toscana", "it"),
    ("Cagliari", 39.22, 9.12, "Italy", 25832, "tinitaly", None, "sardegna", "it"),
    ("Rome", 41.90, 12.50, "Italy", 25833, "tinitaly", None, "agea2012_east", "it"),
    ("Perpignan", 42.70, 2.89, "France", 25831, "rgealti", None, "bdortho", "fr"),
    ("Chamonix", 45.924, 6.869, "France", 25832, "rgealti", None, "bdortho", "fr"),
    ("Nice", 43.70, 7.26, "France", 25832, "rgealti", None, "bdortho", "fr"),
    ("London", 51.51, -0.13, "", 25830, "gem15", None, "sentinel2", None),
    ("Innsbruck", 47.27, 11.39, "Austria", 25832, "gem15", None, "sentinel2", None),
    ("Reykjavik", 64.1, -21.9, "", 32627, "gem15", None, "sentinel2", None),
    ("Kazan", 55.8, 49.1, "", 32639, "gem15", None, "sentinel2", None),
    ("Cape Town", -33.9, 18.4, "", 32734, "gem15", None, "sentinel2", None),
    ("Quito, just south of the equator", -0.2, -78.5, "", 32717, "gem15", None, "sentinel2", None),
]


def proposed(lat, lon):
    p = locale_defaults.propose(lat, lon)
    o = p["options"]
    return (p["country"], int(locale_defaults.utm_crs(lat, lon)[5:]), o.get("DEM_SOURCE"), o.get("CATASTRO_SOURCE"),
            o.get("ORTHO"), o.get("SIGN_STYLE_DEFAULT"))


# towns next to the border of a zone with its own source, by the option and the source ("" = that of the country)
ZONES = {
    ("CATASTRO_SOURCE", "navarra"): """Pamplona 42.817 -1.643;Tudela 42.062 -1.606;Cortes 41.924 -1.421;Fitero 42.056 -1.857;
        Castejon 42.169 -1.690;Milagro 42.241 -1.765;Azagra 42.314 -1.895;San Adrian 42.333 -1.935;Lodosa 42.425 -2.079;
        Mendavia 42.443 -2.202;Viana 42.515 -2.372;Genevilla 42.644 -2.393;Altsasu 42.896 -2.168;Leitza 43.080 -1.913;
        Bera 43.281 -1.683;Zugarramurdi 43.269 -1.541;Luzaide 43.089 -1.303;Isaba 42.861 -0.924;Sanguesa 42.575 -1.283;
        Petilla de Aragon 42.459 -1.093""",
    ("CATASTRO_SOURCE", "araba"): """Vitoria 42.850 -2.673;Laguardia 42.554 -2.584;Lapuebla de Labarca 42.496 -2.573;
        Oyon 42.506 -2.436;Labastida 42.590 -2.795;Banos de Ebro 42.530 -2.680;Zambrana 42.661 -2.879;Puentelarra 42.749 -3.048;
        Araia 42.891 -2.314;Legutio 42.979 -2.642;Amurrio 43.053 -3.001;Llodio 43.143 -2.962;Okondo 43.165 -3.021;
        Artziniega 43.121 -3.128""",
    ("CATASTRO_SOURCE", ""): """Logrono 42.466 -2.445;Calahorra 42.305 -1.965;Alfaro 42.180 -1.750;Haro 42.576 -2.847;
        Abalos 42.571 -2.709;Miranda de Ebro 42.686 -2.947;Trevino 42.736 -2.747;La Puebla de Arganzon 42.767 -2.832;
        Castro Urdiales 43.384 -3.215;Onton 43.343 -3.172;Villaverde de Trucios 43.254 -3.290;Ejea 42.126 -1.137;
        Sos 42.496 -1.215;Tarazona 41.904 -1.725;Mallen 41.901 -1.419;Anso 42.758 -0.829;
        Bilbao 43.263 -2.935;Hondarribia 43.363 -1.794;Irun 43.339 -1.789;Tolosa 43.135 -2.077;Orduna 42.994 -3.009;
        Lanestosa 43.219 -3.440;Otxandio 43.040 -2.655""",
    ("ORTHO", "toscana"): """Pontremoli 44.376 9.880;Carrara 44.079 10.098;Abetone 44.146 10.665;Firenzuola 44.119 11.380;
        Marradi 44.075 11.612;Badia Tedalda 43.707 12.187;Sestino 43.708 12.297;Sansepolcro 43.571 12.141;Cortona 43.275 11.986;
        Chiusi 43.017 11.949;Pitigliano 42.635 11.669;Capalbio 42.453 11.422;Livorno 43.550 10.310;Portoferraio 42.815 10.330;
        Capraia 43.050 9.840;Giglio 42.365 10.901;Giannutri 42.253 11.100;Montecristo 42.332 10.310""",
    ("ORTHO", "agea2012"): """Bologna 44.494 11.343;Faenza 44.286 11.883;Fiumalbo 44.181 10.648;Collagna 44.347 10.275;
        La Spezia 44.107 9.828;Sarzana 44.111 9.963;Genoa 44.410 8.930;Milan 45.460 9.190""",
    ("ORTHO", "agea2012_east"): """Ravenna 44.417 12.199;Cesena 44.139 12.243;Perugia 43.111 12.389;Citerna 43.499 12.116;
        Citta di Castello 43.457 12.240;Orvieto 42.718 12.111;Allerona 42.812 11.973;Acquapendente 42.744 11.865;
        Viterbo 42.417 12.105;Tarquinia 42.254 11.757;Pescia Romana 42.402 11.495;Venice 45.438 12.336;Naples 40.852 14.268;
        Palermo 38.116 13.361""",
}

# towns and passes next to a border: the country whose area they are in ("" = none). A pass on the border itself counts
# as the side that has sources.
BORDERS = {
    "Spain": ["La Jonquera 42.419 2.874", "Portbou 42.427 3.1585", "Puigcerda 42.432 1.928", "Llivia 42.465 1.981",
              "Canfranc 42.716 -0.526", "Somport 42.796 -0.527", "Portalet 42.805 -0.4165", "Roncesvalles 43.009 -1.319",
              "Luzaide/Valcarlos 43.089 -1.303", "Irun 43.339 -1.789", "Hondarribia 43.363 -1.794", "Tui 42.047 -8.644",
              "Goian 41.947 -8.757", "Badajoz 38.878 -6.97", "Fuentes de Onoro 40.593 -6.813", "Gibraltar 36.141 -5.353",
              "Ceuta 35.889 -5.319"],
    "France": ["Le Perthus 42.4635 2.8635", "Cerbere 42.443 3.164", "Bourg-Madame 42.4345 1.9445", "Hendaye 43.36 -1.774",
               "Perpignan 42.70 2.89", "Toulouse 43.60 1.44", "Chamonix 45.924 6.869", "Annecy 45.899 6.129",
               "Nice 43.70 7.26", "Ajaccio 41.927 8.737", "Menton 43.775 7.50", "Montgenevre 44.931 6.723",
               "Mont Cenis 45.26 6.901", "Ferney-Voltaire 46.256 6.108", "Monaco 43.737 7.421"],
    "Portugal": ["Lisbon 38.72 -9.14", "Valenca 42.028 -8.643", "Elvas 38.881 -7.163", "Vilar Formoso 40.605 -6.835"],
    "Italy": ["Ventimiglia 43.791 7.608", "Petit St-Bernard 45.68 6.884", "Domodossola 46.115 8.293", "Como 45.81 9.085",
              "Tirano 46.216 10.169", "Livigno 46.538 10.135", "Brenner 47.004 11.507", "Tarvisio 46.505 13.578",
              "Trieste 45.649 13.777", "Gorizia 45.941 13.622", "San Marino 43.936 12.447"],
    "Switzerland": ["Gd St-Bernard 45.869 7.171", "Simplon 46.251 8.031", "Chiasso 45.833 9.03", "Geneva 46.204 6.143",
                    "Campocologno 46.236 10.142", "Gondo 46.196 8.14", "Vaduz 47.141 9.521"],
    "Germany": ["Konstanz 47.663 9.175", "Lorrach 47.615 7.661"],
    "Austria": ["Bregenz 47.503 9.747", "Sillian 46.752 12.422"],
    "Slovenia": ["Ljubljana 46.05 14.51", "Nova Gorica 45.956 13.648"],
    "": ["Andorra la Vella 42.507 1.521", "Pas de la Casa 42.542 1.734", "Algiers 36.754 3.059", "Tunis 36.806 10.181",
         "Tangier 35.76 -5.834", "London 51.507 -0.128", "Zagreb 45.813 15.978", "Las Palmas 28.124 -15.436"],
}
ES_MADRID = ("Spain", 25830, "es")                  # country, CRS, sign style of a map with Spain chosen by hand


def refused(f):
    try:
        f()
    except (SystemExit, ValueError) as e:
        return str(e)


def new_map_checks():
    print("12. what a new map takes from its place")
    from providers import worlddem
    worlddem.best_at = lambda points: ("gem15", [])         # without asking the index of the tiles (selftest_world.py)
    for name, lat, lon, *want in PLACES:
        got = list(proposed(lat, lon))
        check(got == want, f"{name}: {got}")
    for (option, source), places in ZONES.items():
        wrong = []
        for place in places.split(";"):
            name, lat, lon = place.strip().rsplit(" ", 2)
            got = locale_defaults.propose(float(lat), float(lon))["options"].get(option, "")
            if got != source:
                wrong.append(f"{name}: {got or 'none'}")
        check(not wrong, f"{option} {source or 'of the country'}, {places.count(';') + 1} places {wrong}")
    notes = locale_defaults.propose(43.26, -2.94)["notes"]
    check("Biscay" in notes[-1] and notes[0].startswith("Spain:"), f"Bilbao: {notes[-1]}")
    note = locale_defaults.propose(51.51, -0.13)["notes"][0]
    check(all(w in note for w in ("relief gem15, 15 m", "photo sentinel2, 10 m", "driving on the right")), f"London: {note}")
    msg = refused(lambda: locale_defaults.utm_crs(87, 10))
    check(msg is not None and "no UTM zone" in msg, f"next to the pole: {msg}")
    check(locale_defaults.utm_crs(28.1, -15.4) == "EPSG:25828" and locale_defaults.utm_crs(55.7, 37.6) == "EPSG:25837",
          "the zones at both ends")

    for country, places in BORDERS.items():
        wrong = []
        for place in places:
            name, lat, lon = place.rsplit(" ", 2)
            got = locale_defaults.propose(float(lat), float(lon))["country"]
            if got != country:
                wrong.append(f"{name}: {got or 'none'}")
        check(not wrong, f"{country or 'no country'}, {len(places)} places next to its borders {wrong}")

    print("   a country chosen by hand")
    for name, lat, lon in (("Font-Romeu, a few km into France", 42.505, 2.04), ("Cerbere", 42.443, 3.164)):
        p, crs = locale_defaults.propose(lat, lon, "ES"), locale_defaults.utm_crs(lat, lon, "es")
        check(locale_defaults.propose(lat, lon)["country"] == "France"
              and (p["country"], int(crs[5:]), p["options"].get("SIGN_STYLE_DEFAULT")) == ES_MADRID, f"{name}, with ES: {crs}, {p['options']}")
    p = locale_defaults.propose(40.42, -3.70, "pt")
    check(p["country"] == "Portugal" and p["options"] == dict(DEM_SOURCE="gem15", ORTHO="sentinel2") and p["notes"][0].startswith("Portugal: no sources of its own: ")
          and locale_defaults.utm_crs(40.42, -3.70, "PT") == "EPSG:25830" and locale_defaults.utm_crs(41.39, 2.17, "PT") == "EPSG:25831",
          f"Madrid with PT: no sources, the zone of the longitude ({p['notes'][0]})")
    check(locale_defaults.propose(43.0, -1.2, "ES")["options"].get("CATASTRO_SOURCE") == "navarra"
          and locale_defaults.propose(45.07, 7.69, "ES")["options"] == {"SIGN_STYLE_DEFAULT": "es"},
          "the zone of the country chosen that holds the place, or none")
    for bad_code in ("XX", "SM"):
        msg = refused(lambda: locale_defaults.propose(40.42, -3.70, bad_code))
        check(msg is not None and bad_code in msg and "ES" in msg, f"{bad_code}: {msg}")

    import new_map
    import server

    def command(*args):
        """new_map.py in this process: (message if it stops, config.py of the map)."""
        argv, sys.argv = sys.argv, ["new_map.py", *args]
        with contextlib.redirect_stdout(io.StringIO()):
            msg = refused(new_map.main)
        sys.argv = argv
        f = Path(os.environ["ASSETTOMAPPER_WORKSPACE"]) / "maps" / args[0] / "config.py"
        return msg, server.configio.load(f)[1] if f.is_file() else None

    msg = command("nowhere", "--center", "42.505", "2.04", "--size", "2", "2", "--country", "XX")[0]
    check(msg is not None and "XX" in msg and "ES, FR" in msg, f"new_map.py --country XX: {msg}")
    lat, lon = 42.505, 2.04                                            # in France, with Spain chosen in the app
    body = dict(mode="area", west=lon - 0.02, south=lat - 0.02, east=lon + 0.02, north=lat + 0.02)
    auto, forced = server.propose_window(body), server.propose_window(body | dict(country="es"))
    check((auto["detected"], auto["country"], auto["crs"]) == ("fr", "", "EPSG:25831")
          and (forced["detected"], forced["country"], forced["crs"]) == ("fr", "es", "EPSG:25830")
          and forced["note"] != auto["note"] and ["es", "Spain"] in auto["countries"],
          f"the app: detected {auto['detected']} {auto['crs']}; chosen {forced['country']} {forced['crs']}")
    log = server.new_map(dict(id="forced_app", window=forced))["log"]
    cfg = server.configio.load(Path(os.environ["ASSETTOMAPPER_WORKSPACE"]) / "maps" / "forced_app" / "config.py")[1]
    center = server.locale_defaults.utm_crs(lat, lon, "es")
    w = forced
    from pyproj import Transformer
    c_lon, c_lat = Transformer.from_crs(w["crs"], "EPSG:4326", always_xy=True).transform(w["x0"] + w["w"] / 2, w["y0"] + w["h"] / 2)
    msg, cmd = command("forced_cmd", "--center", str(c_lat), str(c_lon), "--size", str(w["w"] / 1000), str(w["h"] / 1000),
                       "--country", "ES")
    same_keys = ("CRS", "WINDOW", "COUNTRY", "TAGS", "SIGN_STYLE_DEFAULT")
    check(msg is None and center == "EPSG:25830" and all(cfg[k] == cmd[k] for k in same_keys) and cfg["COUNTRY"] == "Spain"
          and "place: Spain:" in log, f"app and command write the same with a country chosen: {[cfg[k] for k in same_keys]}")

    redrawn, moved = (server.propose_window(body | dict(map_country=name)) for name in ("Spain", "Italy"))
    check(redrawn["crs"] == "EPSG:25830" and moved["crs"] == "EPSG:25831",
          f"redrawing the window of a map: its COUNTRY decides the CRS ({redrawn['crs']} Spain, {moved['crs']} Italy)")

    for k, (lat, lon) in enumerate(((42.85, -2.67), (46.95, 7.45), (43.77, 11.26), (42.70, 2.89), (45.924, 6.869), (43.70, 7.26))):
        body = dict(mode="area", west=lon - 0.02, south=lat - 0.02, east=lon + 0.02, north=lat + 0.02)
        win = server.propose_window(body)
        mid = f"place{k}"
        log = server.new_map(dict(id=mid, window=win))["log"]
        cfg = server.configio.load(Path(os.environ["ASSETTOMAPPER_WORKSPACE"]) / "maps" / mid / "config.py")[1]
        p = locale_defaults.propose(lat, lon)
        check(cfg["CRS"] == win["crs"] == locale_defaults.utm_crs(lat, lon) and cfg["COUNTRY"] == p["country"]
              and all(cfg.get(n) == v for n, v in p["options"].items()) and p["notes"][0] in win["note"]
              and f"place: {p['notes'][-1]}" in log,
              f"{mid}, {p['country']}: new_map.py and the app write and say the same")

    print("   a mistake in new_map")
    box = [[[0, 0], [1, 0], [1, 1]]]
    zone = dict(name="Z", area=box)
    for what, block, field in (
            ("unknown field", dict(area=box, areas=box), "new_map.areas"),
            ("a priority that is not a number", dict(area=box, priority="1"), "new_map.priority"),
            ("without area", dict(options={}), "new_map.area"),
            ("an area that is not a list of polygons", dict(area=box[0]), "new_map.area"),
            ("a polygon of two points", dict(area=[[[0, 0], [1, 1]]]), "new_map.area"),
            ("a latitude that is not one", dict(area=[[[0, 0], [1, 95], [1, 1]]]), "new_map.area"),
            ("another option", dict(area=box, options=dict(DEM_SOUCE="ign")), "new_map.options"),
            ("an option that is not a name", dict(area=box, options=dict(ORTHO=dict(url="https://a.org"))), "new_map.options"),
            ("a CRS that is not a code", dict(area=box, crs="25830"), "new_map.crs"),
            ("notes that are not a list", dict(area=box, notes="a note"), "new_map.notes"),
            ("unknown field in a zone", dict(area=box, zones=[zone | dict(crs="EPSG:25830")]), "new_map.zones"),
            ("a zone without name", dict(area=box, zones=[dict(area=box)]), "new_map.zones")):
        with country_files(XX=json.dumps(dict(name="X", new_map=block))):
            got = countries.problems()
            check(len(got) == 1 and got[0].startswith(f"countries/XX/country.json: {field}: ") and countries.new_maps() == {}
                  and refused(countries.check) == got[0], f"{what}: {got}")
    with country_files(XX=json.dumps(dict(name="X", new_map=dict(area=box, order=1))),
                       XY=json.dumps(dict(name="Y", new_map=dict(area=box)))):
        countries.problems()
        check(list(countries.new_maps()) == ["xy"] and locale_defaults.propose(0.3, 0.6)["country"] == "Y",
              "the app leaves that country out and goes on with the others")
        msg = command("place9", "--center", "40.4", "-3.7", "--size", "2", "2")[0]
        check(msg is not None and "new_map.order" in msg, f"new_map.py stops with the message: {msg}")
    with country_files(XA=json.dumps(dict(name="Without sources", new_map=dict(area=box)))):
        p = locale_defaults.propose(0.3, 0.6)
        check(p["country"] == "Without sources" and p["tag"] == "without sources" and p["options"] == {}
              and "set DEM_SOURCE and ORTHO" in p["notes"][0], f"a country without sources: {p['notes']}")
    countries.problems()

    import schema
    importlib.reload(schema)                 # it read the countries when section 9 imported the app, with invented ones
    want = {"fr": "France (fr)", "it": "Italy (it)", "es": "Spain (es)", "ch": "Switzerland (ch)"}      # not those that only inherit
    for name, first in (("SIGN_STYLE", "auto"), ("SIGN_STYLE_DEFAULT", None)):
        o = schema.option(name)
        check(o["choices"] == [first, *want] and o["labels"] == want, f"the app offers for {name}: {o['choices']}")


# ------------------------------------------------------------------------------ countries without regions in OSM
def box(x0, x1, y0=-900.0, y1=H + 900):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def relation(i, level, code, outer, holes=()):
    """A boundary relation as Overpass gives it: a national one (level 2) with its ISO3166-1 code, the others with the
    ISO3166-2 one ("" = without)."""
    tags = {"boundary": "administrative", "admin_level": str(level), "name": code or f"area {i}"}
    if code:
        tags["ISO3166-1" if level == 2 else "ISO3166-2"] = code
    rings = [("outer", outer), *(("inner", h) for h in holes)]
    return dict(type="relation", id=i, tags=tags,
                members=[dict(type="way", ref=k, role=role, geometry=lonlat(r)) for k, (role, r) in enumerate(rings)])


def world(*areas, mark=True):
    """boundaries.json with those areas, (level, code, outer ring[, holes]); mark=False: as before the national ones."""
    d = dict(elements=[relation(k + 1, *a) for k, a in enumerate(areas)])
    if mark:
        d["national"] = True
    (M.DATA / "osm" / "boundaries.json").write_text(json.dumps(d), encoding="utf-8")
    signs._ZONES = None


def both_ways(east, west, at=5001):
    """The two signs of a border at `at`: entering `east` going east and `west` going west (None: no sign)."""
    return [(d, key, at + 25 * d) for d, key in ((1, east), (-1, west)) if key]


def missing(*codes):
    return "for " + ", ".join(codes)


def area_checks():
    print("13. countries without regions in OSM: signs")
    west, east = box(-900, 5001), box(5001, 10900)
    for a, b, region_a, region_b in (("ES", "PT", "ES-CL", "PT-30"), ("IT", "SM", "IT-45", "SM-07")):
        for has_a, has_b in ((True, False), (True, True), (False, True), (False, False)):
            world((4, region_a, west) if has_a else (2, a, west), (4, region_b, east) if has_b else (2, b, east))
            got, log, _ = crossing(None)
            panel_b = b if b == "PT" else None          # San Marino has no panel: only the line in the log
            ok = same(got, both_ways(panel_b, a)) and (log == "" if panel_b else log.endswith(missing(b)))
            check(ok, f"{a} {'with' if has_a else 'without'} a region, {b} {'with' if has_b else 'without'}: {got} "
                      f"{log[-12:]}")
    world((4, "ES-CL", west), (2, "ES", west), (2, "PT", east))
    got, log, _ = crossing(None)
    check(same(got, both_ways("PT", "ES")) and not log, f"and with the national boundary of the one with regions too: {got}")

    world((2, "SI", west), (2, "HR", east))
    got, log, _ = crossing(None)
    check(same(got, both_ways(None, "SI")) and log.endswith(missing("HR")), f"two neighbours without regions: {got} {log[-12:]}")

    world((4, "ES-CL", west), (2, "PT", east), (6, "PT-09", box(5001, 5101)), (6, "PT-11", box(5101, 10900)))
    got, log, _ = crossing(None)
    check(same(got, both_ways("PT", "ES")) and not log,
          f"the districts of a country without regions give no sign nor log, and do not move that of the border: {got} {log}")

    # an enclave inside a region, whose outer ring takes it in (the Vatican in Lazio); the country around has its hole
    hole = box(5001, 6001, 4000, 6000)
    for what, more in (("alone", ()), ("with the national boundary around it", ((2, "IT", box(-900, 10900), [hole]),))):
        world((4, "IT-62", box(-900, 10900)), (2, "VA", hole), *more)
        got, log, _ = crossing(None)
        check(same(got, [(1, "IT", 6001 + 25), (-1, "IT", 5001 - 25)]) and log.endswith(missing("VA")),
              f"an enclave inside a region, {what}: its country, not the region {got} {log[-12:]}")
    world((4, "IT-62", box(-900, 10900)), (2, "VA", box(5001, 5301, 4000, 6000)))
    got, log, _ = crossing(None)
    check(not got and not log, f"an enclave of 300 m: no sign {got} {log}")

    # a country with regions, with and without a code
    fr = (2, "FR", box(3001, 10900))
    world((4, "ES-CT", box(-900, 3001)), (4, "FR-ARA", box(6001, 10900)), fr)
    got, log, _ = crossing(None)
    check(same(got, both_ways("FR", "ES", 3001)) and not log, f"into a part without region, then into one: only the country {got} {log}")
    world((4, "ES-MD", box(-900, 3001)), (2, "ES", box(-900, 10900)), (4, "ES-MD", box(4001, 10900)))
    got, log, _ = crossing(None)
    check(not got and not log, f"out of a region into a part without and back: nothing, as before {got} {log}")
    world((4, "ES-MD", box(-900, 3001)), (2, "ES", box(-900, 10900)), (4, "ES-RI", box(4001, 10900)))
    got, log, _ = crossing(None)
    check(same(got, [(1, "auto:ES-RI", 4001 + 25), (-1, "auto:ES-MD", 3001 - 25)]) and not log,
          f"and into another region: its sign where it starts, as before {got} {log}")

    print("    boundaries.json from before the national boundaries")
    world((4, "ES-CL", west), mark=False)
    got, log, _ = crossing(None)
    check(not got and "delete maps/countries/data/osm/boundaries.json" in log and log.count("region signs") == 1,
          f"roads in no region: no sign, and how to download them {log[:60]}...")
    world((4, "ES-CL", box(-900, 10900)), mark=False)
    got, log, _ = crossing(None)
    check(not got and not log, "every road in a region: not a word")
    world((4, "ES-CL", west))
    got, log, _ = crossing(None)
    check(not got and not log, "downloaded with the national ones (sea, say): not a word")

    print("    country of each point (signs.style_at)")
    at = lambda *xs: list(signs.style_at([point(x) for x in xs]))
    world((4, "ES-CL", west), (2, "PT", east))
    check(at(1000, 9000) == ["es", "pt"], "Portugal, without signs of its own, is itself: the generic ones")
    with options(SIGN_STYLE_DEFAULT="fr"):
        check(at(1000, 9000) == ["es", "pt"], "also with SIGN_STYLE_DEFAULT, which is for where the country is not known")
    world((4, "IT-45", west), (2, "SM", east))
    check(at(1000, 9000) == ["it", "sm"], "San Marino is itself")
    world((2, "SM", box(-900, 10900)))
    check(at(1000, 9000) == ["sm", "sm"], "also in a map with no region at all")
    world((4, "IT-62", box(-900, 10900)), (2, "VA", hole))
    check(at(1000, 5500, 9000) == ["it", "va", "it"], "and the Vatican inside Lazio")

    print("    enclaves between regions")
    for first in (0, 1):                                      # whatever the order of the file
        lands = [((4, "ES-PV", box(-900, 10900), [hole]), (6, "ES-VI", box(-900, 10900), [hole])),
                 ((4, "ES-CL", hole), (6, "ES-BU", hole))]
        world(*lands[first], *lands[1 - first])
        a = __import__("border_map").areas()
        xy = [point(1000), point(5500), point(9000)]
        check(list(a.codes(xy)) == ["ES-PV", "ES-CL", "ES-PV"] and list(a.provinces(xy)) == ["ES-VI", "ES-BU", "ES-VI"],
              f"Treviño: {list(a.codes(xy))} {list(a.provinces(xy))}")

    print("    many points at once")
    world((4, "ES-CT", box(-900, 3001)), (4, "IT-62", box(3001, 20000)), (2, "VA", box(8000, 9000, 4000, 6000)),
          (2, "PT", box(20000, 31000), [box(22000, 25000, 3000, 9000)]), (2, "SM", box(22000, 25000, 3000, 9000)))
    a = __import__("border_map").areas()
    nx, ny, res = 300, 120, 100.0
    names, grid = a.country_grid(0.0, 0.0, res, nx, ny)
    xy = np.stack(np.meshgrid((np.arange(nx) + 0.5) * res, (np.arange(ny) + 0.5) * res), -1).reshape(-1, 2)
    got = np.array(names, object)[grid].ravel()
    check(names[0] == "" and set(got) == {"ES", "IT", "VA", "PT", "SM"} and (got == a.countries(xy)).all(),
          f"country_grid() of {nx * ny} cells = countries() of their centres ({', '.join(names[1:])})")
    check(list(a.codes([(1000, 100), (4000, 100), (8500, 5000), (23000, 5000), (26000, 5000), (40000, 100)]))
          == ["ES-CT", "IT-62", "VA", "SM", "PT", ""], "codes(): region, or country where there is none")


def km_post_checks():
    print("15. kilometre posts of a road that changes its code at the border")
    line = lambda x0, x1, y=5000: lonlat([(x0, y), (x1, y)])
    way = lambda i, ref, x0, x1, hw="tertiary": dict(type="way", id=i, tags=dict(highway=hw, **({"ref": ref} if ref else {})), geometry=line(x0, x1))
    cross = dict(type="way", id=90, tags=dict(highway="primary", ref="D 9"), geometry=lonlat([(7000, 3000), (7000, 7000)]))
    both = ((4, "ES-CT", box(-900, 5001)), (4, "FR-OCC", box(5001, 10900)))

    def posts(ref, ways, *areas, parts=slice(1, 3), **opts):
        world(*areas)
        write_osm("osm.json", ways)
        with options(**opts), contextlib.redirect_stdout(None):
            return [":".join(x["key"].split(":")[parts]) for x in signs.km_posts([straight(500, 5000, 9600, 5000, ref=ref)])]

    es, fr = ["es:C-38"] * 4, lambda ref: [f"fr:{ref}"] * 5
    joined = [way(1, "C-38", 0, 5000), way(2, "D 115;D 3", 5000, 10000), cross]
    got = posts("C-38", joined, *both)
    check(got == es + fr("D 115"), f"the code of each side, and not that of the road it crosses {got}")
    got = posts("D 115", joined, *both)
    check(got == es + fr("D 115"), f"also with the name of the other side {got}")
    got = posts("C-38", [way(1, "C-38", 0, 5000), way(2, "", 5000, 8000), way(3, "D 115", 8000, 10000), cross], *both)
    check(got[:4] == es and set(got[4:]) <= {"fr:D 115", "fr:C-38", "fr:D 9"} and "fr:D 9" not in got, f"without a code there, the nearest one of its country {got}")
    got = posts("C-38", [way(1, "C-38", 0, 5000), way(2, "", 5000, 10000)], *both)
    check(got == es + fr("C-38"), f"without any, its name {got}")
    got = posts("Coll", joined, *both)
    check(got == ["es:Coll"] * 4 + fr("Coll"), f"a name given in the config stays {got}")
    got = posts("C-38", joined, (4, "ES-CT", box(-900, 5001)), (4, "ES-AR", box(5001, 10900)))
    check(got == ["es:C-38"] * 9, f"in one country, the name of the road, as before {got}")
    got = posts("C-38", joined, *both, SIGN_STYLE="es")
    check(got == es + ["es:D 115"] * 5, f"with a single sign style too {got}")

    # the stroke is "primary", the highest class of both sides: the colour of a post goes by that of its own side
    for a, b, want in (("tertiary", "trunk", ("tertiary", "primary")), ("primary_link", "secondary", ("primary", "secondary"))):
        got = posts("C-38", [way(1, "C-38", 0, 5000, a), way(2, "D 115", 5000, 10000, b), cross], *both, parts=slice(4, 5))
        check(got == [want[0]] * 4 + [want[1]] * 5, f"{a} and {b}: the class of each side {got}")
    with contextlib.redirect_stdout(None):
        both_sides = signs.km_posts([straight(500, 5000, 9600, 5000, ref="C-38")])
    want = [0.0 if x["key"].startswith("km:fr") else -0.1 if int(x["key"].split(":")[3]) % 10 == 0 else 0.7 for x in both_sides]
    check([art.lift(x["key"]) for x in both_sides] == want, f"and the height of those of its country {want}")
    got = posts("C-38", [way(1, "C-38", 0, 5000), way(2, "C-38", 5000, 10000, "primary")], (4, "ES-CT", box(-900, 10900)), parts=slice(4, 5))
    check(got == ["primary"] * 9, f"in one country, that of the road, as before {got}")


def km_side_checks():
    print("18. kilometre posts on both sides of the road")
    world((4, "ES-CT", box(-900, 10900)))
    st = straight(500, 5000, 9600, 5000, ref="C-38")
    st.keep = np.ones(len(st.xy), bool)
    with contextlib.redirect_stdout(None):
        km = [x for x in signs.place([st], lambda *a: None) if x["kind"] == "km"]
        A = signs.draw_atlas({x["key"] for x in km})
        signs.meshes(km, A, lambda x, y: (x, -y), signs.Clearance([st]))
    y = {dr: np.array([x["p"][1] - 5000 for x in km if x["dir"] == dr]) for dr in (1, -1)}
    check(len(km) == 18 and not any(x.get("dropped") for x in km), f"{len(km)} posts on 9 km, none left out")
    check((y[1] < -st.hwv[0]).all() and (y[-1] > st.hwv[0]).all(), "each one on the right of its driver, off the asphalt")
    check(all(x["face"] @ st.t[x["i"]] * x["dir"] < -0.99 for x in km), "with its face towards that driver")


def fake_overpass(areas, asked):
    """fetch() of fetch_osm.py answering from invented areas {id: (level, code, outer[, holes])}."""
    from matplotlib.path import Path as MPath

    def touches(area, bbox):
        s, w, n, e = map(float, bbox.split(","))
        for ring in (area[2], *(area[3] if len(area) > 3 else ())):
            for a, b in zip(ring[:-1], ring[1:]):
                p = np.linspace(a, b, int(np.hypot(*np.subtract(b, a)) // 100) + 2)
                if any(w <= q["lon"] <= e and s <= q["lat"] <= n for q in lonlat(p)):
                    return True
        return False

    def holds(area, lat, lon):
        x, y = M.to_utm().transform(float(lon), float(lat))
        inside_ = False
        for ring in (area[2], *(area[3] if len(area) > 3 else ())):
            inside_ ^= MPath(ring).contains_point((x - X0, y - Y0))
        return inside_

    def fetch(query, out, tries=0):
        level = lambda i: areas[i][0]
        if geometry := re.findall(r"rel\((\d+)\);", query):
            els = [relation(int(i), *areas[int(i)]) for i in geometry]
            asked.append("geometry")
        else:
            lat, lon = re.search(r"is_in\(([-\d.]+),([-\d.]+)\)", query).groups()
            if "->.b;" in query:
                b500, b1000 = (re.search(rf"\(([-\d.,]+)\)->\.{n};", query).group(1) for n in "bn")
                ids = [i for i in areas if (level(i) != 2 and (touches(areas[i], b500) or holds(areas[i], lat, lon)))
                       or (level(i) == 2 and touches(areas[i], b1000))]
                asked.append("ids")
            else:
                ids = [i for i in areas if level(i) == 2 and holds(areas[i], lat, lon)]
                asked.append("is_in")
            els = [{k: v for k, v in relation(i, *areas[i]).items() if k != "members"} for i in ids]
        out.write_text(json.dumps(dict(elements=els)), encoding="utf-8")
        out.with_suffix(".overpassql").write_text(query, encoding="utf-8")
    return fetch


def download(areas, roads=()):
    """boundaries.json that fetch_osm.py writes with those areas and roads [(x0, x1) along y = 5000]:
    (national codes, places asked about, content), or the message it stops with."""
    import fetch_osm
    folder = M.DATA / "osm"
    write_osm("osm.json", [dict(type="way", id=k + 1, tags=dict(highway="primary"),
                                geometry=lonlat([(x, 5000.0) for x in np.arange(x0, x1 + 1, 50.0)]))
                           for k, (x0, x1) in enumerate(roads)])
    out, asked, real = folder / "boundaries.json", [], fetch_osm.fetch
    out.unlink(missing_ok=True)
    fetch_osm.fetch = fake_overpass(areas, asked)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fetch_osm.fetch_boundaries(out)
    except SystemExit as e:
        return str(e)
    finally:
        fetch_osm.fetch = real
        left = [f.name for f in folder.glob("boundaries*") if f.name not in ("boundaries.json", "boundaries.overpassql")]
        if left:
            check(False, f"temporary files left: {left}")
    d = json.loads(out.read_text(encoding="utf-8"))
    nations = sorted(e["tags"]["ISO3166-1"] for e in d["elements"] if e["tags"]["admin_level"] == "2")
    return nations, asked.count("is_in"), d


def download_checks():
    print("14. which national boundaries fetch_osm.py downloads")
    far = box(-60000, 90000, -60000, 70000)                      # no line of it near the window

    def case(what, areas, roads, nations, asks):
        got = download(dict(enumerate(areas, 1)), roads)
        check(not isinstance(got, str) and got[:2] == (nations, asks) and got[2]["national"] is True,
              f"{what}: {got if isinstance(got, str) else (got[0], got[1])}")
        return got

    es, pt = (4, "ES-CL", box(-2000, 15000, -2000, 14000)), (2, "PT", box(15000, 40000, -2000, 14000))
    spain = (2, "ES", box(-40000, 15000, -40000, 50000))
    got = case("a border with a country without regions: only that one", [es, spain, pt], [(1000, 25000)], ["PT"], 0)
    a = __import__("border_map").Areas(got[2])
    check(list(a.codes([(1000, 5000), (20000, 5000)])) == ["ES-CL", "PT"], "and each side is what it is")
    case("the same without a road on that side", [es, spain, pt], [(1000, 9000)], ["PT"], 0)
    case("a border between two countries with regions: none", [es, spain, (4, "FR-OCC", box(15000, 40000, -2000, 14000)),
         (2, "FR", box(15000, 70000, -40000, 50000))], [(1000, 25000)], [], 0)
    case("a coast with every road and the centre on land: nothing more", [(4, "ES-CT", box(-2000, 20000, -2000, 14000)), (2, "ES", far)],
         [(1000, 19000)], [], 0)
    case("the centre of the window at sea, with no country there: asked once, and no error",
         [(4, "ES-CT", box(-2000, 10000, -2000, 14000))], [(1000, 9000)], [], 1)
    case("all the window inside a country without regions", [(2, "SM", far)], [(1000, 25000)], ["SM"], 1)
    hole = box(14000, 16000, 4000, 6000)
    case("an enclave inside a region", [(4, "IT-62", box(-2000, 40000, -2000, 14000)), (2, "IT", far, [hole]), (2, "VA", hole)],
         [(1000, 25000)], ["VA"], 0)
    case("a part without region of a country with regions: asked once", [(4, "FR-OCC", box(-2000, 15000, -2000, 14000)), (2, "FR", far)],
         [(1000, 25000), (16000, 29000)], ["FR"], 1)
    case("two neighbours without regions", [(2, "SI", box(-2000, 15000, -2000, 14000)), (2, "HR", box(15000, 40000, -2000, 14000))],
         [(1000, 25000)], ["HR", "SI"], 0)
    case("and a district does not count as a region", [(6, "PT-05", box(-2000, 40000, -2000, 14000)), (2, "PT", far)],
         [(1000, 25000)], ["PT"], 1)
    got = download({}, [(1000, 25000)])
    check(isinstance(got, str) and "no administrative boundaries found" in got and not (M.DATA / "osm" / "boundaries.json").exists(),
          "nothing anywhere: it stops and writes no file")


if __name__ == "__main__":
    mode = next((m for m in ("--snapshot", "--compare") if m in sys.argv), None)
    if mode and sys.argv.index(mode) + 1 >= len(sys.argv):
        raise SystemExit(f"{mode} needs a folder")
    target = Path(sys.argv[sys.argv.index(mode) + 1]).resolve() if mode else None
    # its own panels only for the checks: the snapshot is of the common catalogue
    own = {} if mode else {"SI": dict(style="eu", size=(3.0, 1.0), title="OF THE MAP"),
                           "ES-GA": dict(style="eu", size=(1.5, 1.2), title="GALICIA"),
                           "ES-ZA": dict(row=dict(shield="not_there.png", top="PROVINCIA DE", bottom="ZAMORA"))}
    with tempfile.TemporaryDirectory(prefix="assettomapper_countries_") as td:
        make_map(Path(td), own)
        os.environ["ASSETTOMAPPER_WORKSPACE"] = td    # before mapcfg is imported
        sys.argv = [sys.argv[0], "--map", MAP]
        sys.path.append(str(Path(__file__).resolve().parent / "gui"))
        import countries
        import locale_defaults
        import mapcfg as M
        import pass_signs
        import region_signs as rs
        import sign_art as art
        import sign_text
        import signs
        if mode == "--snapshot":
            snapshot(target)
        elif mode == "--compare":
            bad = compare(target)
        else:
            region_checks()
            style_checks()
            country_checks()
            piece_checks()
            folder_checks()
            country_file_checks()
            own_signs_checks()
            france_checks()
            new_map_checks()
            area_checks()
            download_checks()
            km_post_checks()
            spain_checks()
            nothing_twice_checks()
            km_side_checks()
            print("FAILED" if bad else "all ok")
    sys.exit(1 if bad else 0)
