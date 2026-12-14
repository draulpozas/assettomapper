"""Checks the regions of the building styles and the renamed style names (tools/building_regions.py). No map and no build.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_regions.py
"""
from __future__ import annotations

import sys

import numpy as np

import building_regions as R
import migrate_config
import netinputs

# places and the style that must come out (latitude, longitude)
PLACES = {
    "spain_andalusia": dict(Ronda=(36.74, -5.17), Arcos=(36.75, -5.81), Granada=(37.18, -3.60), Cordoba=(37.89, -4.78),
                            Jaen=(37.77, -3.79), Badajoz=(38.88, -6.97)),
    "spain_mediterranean": dict(Cadiz=(36.53, -6.29), Murcia=(37.99, -1.13), Palma=(39.57, 2.65), Ibiza=(38.91, 1.43),
                                Cadaques=(42.29, 3.28), Requena=(39.49, -1.10),
                                Mahon=(39.89, 4.27), Soller=(39.77, 2.71)),
    "pyrenees": dict(Pamplona=(42.81, -1.64), Jaca=(42.57, -0.55), Bielsa=(42.63, 0.22)),
    "spain_aragon": dict(Tudela=(42.06, -1.61), Tafalla=(42.53, -1.67), Teruel=(40.34, -1.11)),
    "spain_catalonia": dict(Ripoll=(42.20, 2.19), Vic=(41.93, 2.25), Lleida=(41.62, 0.62)),
    "spain_manchego": dict(Toledo=(39.86, -4.03), Albacete=(38.99, -1.86), CiudadReal=(38.99, -3.93)),
    "spain_castile": dict(Cuenca=(40.07, -2.13), Caceres=(39.47, -6.37), Soria=(41.76, -2.46), Burgos=(42.34, -3.70),
                          Leon=(42.60, -5.57), Riano=(42.97, -5.01), ValenciaDeAlcantara=(39.41, -7.24)),
    "spain_rioja": dict(Vitoria=(42.85, -2.67), Logrono=(42.47, -2.45), Alsasua=(42.89, -2.17)),
    "spain_galicia": dict(Santiago=(42.88, -8.54), Coruna=(43.37, -8.40), AGuarda=(41.90, -8.87)),
    "spain_cantabrian": dict(Santander=(43.46, -3.80), Oviedo=(43.36, -5.85), Donostia=(43.32, -1.98)),
    "city_mediterranean": dict(Madrid=(40.42, -3.70), Sevilla=(37.39, -5.98), Bilbao=(43.26, -2.93),
                               MadridNorth=(40.505, -3.70)),
    "sardinia_corsica": dict(Cagliari=(39.22, 9.12), Ajaccio=(41.93, 8.74)),
    "italy_tuscan": dict(Florence=(43.77, 11.26), Portoferraio=(42.81, 10.33)),
    "alpine": dict(Aosta=(45.74, 7.32)),
    # centres of real maps
    "generic": dict(Lisbon=(38.72, -9.14), Porto=(41.15, -8.61), Milan=(45.46, 9.19), Elvas=(38.88, -7.16),
                    Chaves=(41.74, -7.47), Braganca=(41.81, -6.76), Valenca=(42.02, -8.64), Perpignan=(42.70, 2.89),
                    Bayonne=(43.49, -1.47), Toulouse=(43.60, 1.44), Beja=(38.02, -7.87), CasteloBranco=(39.82, -7.49)),
}

# centre of the window of the user's maps (latitude, longitude)
MAPS = dict(albacete=(38.600, -2.420), albacete3=(38.518, -2.415), cap_de_creus=(42.291, 3.246), elba=(42.792, 10.272),
            entrepinos_guisando=(40.419, -4.261), gran_san_bernardo=(45.885, 7.190), la_vall=(39.851, -0.189),
            madrid_ciudad=(40.433, -3.696), rioja_alavesa=(42.587, -2.599), ripoll=(42.263, 2.183),
            rozas_cadalso=(40.290, -4.512), sierra_norte=(40.887, -3.760))
MAP_STYLES = dict(albacete="spain_manchego", albacete3="spain_manchego", cap_de_creus="spain_mediterranean",
                  elba="italy_tuscan", entrepinos_guisando="spain_mountains_central", gran_san_bernardo="alpine",
                  la_vall="spain_mediterranean", madrid_ciudad="city_mediterranean", rioja_alavesa="spain_rioja",
                  ripoll="spain_catalonia", rozas_cadalso="spain_mountains_central",
                  sierra_norte="spain_mountains_central")

# a rough outline of mainland Spain drawn a few km inside its borders and coasts (longitude, latitude)
SPAIN = [(-8.95, 43.0), (-8.3, 43.3), (-7.5, 43.65), (-5.9, 43.5), (-4.5, 43.33), (-3.6, 43.38), (-2.5, 43.28),
         (-1.85, 43.25), (-1.5, 43.0), (-0.7, 42.85), (0.7, 42.7), (1.45, 42.42), (2.0, 42.33), (2.9, 42.38),
         (3.1, 42.25), (3.0, 41.85), (2.1, 41.35), (1.0, 41.1), (0.6, 40.7), (0.0, 40.0), (-0.4, 39.45),
         (-0.1, 38.9), (0.1, 38.75), (-0.55, 38.4), (-0.8, 37.95), (-0.85, 37.7), (-1.6, 37.45), (-2.2, 36.85),
         (-3.0, 36.77), (-4.4, 36.77), (-5.3, 36.35), (-5.6, 36.1), (-6.2, 36.45), (-6.4, 36.8), (-7.0, 37.25),
         (-7.35, 37.3), (-7.3, 37.6), (-7.15, 37.95), (-7.0, 38.2), (-7.2, 38.35), (-6.95, 38.9), (-7.1, 39.15),
         (-7.2, 39.45), (-7.4, 39.65), (-6.9, 39.75), (-6.9, 40.25), (-6.75, 40.95), (-6.6, 41.3), (-6.25, 41.55),
         (-6.6, 41.9), (-7.2, 41.95), (-8.1, 41.95), (-8.25, 42.15), (-8.6, 42.1), (-8.75, 42.0), (-9.1, 42.9)]

# towns on the coast: no house of theirs may come out as generic
COAST = [(36.53, -6.29), (36.01, -5.61), (36.19, -5.92), (36.74, -6.43), (37.21, -7.32), (37.21, -6.95),
         (36.13, -5.45), (36.51, -4.88), (36.75, -3.88), (36.75, -3.52), (36.84, -2.46), (36.99, -1.89),
         (37.40, -1.58), (37.57, -1.25), (37.60, -0.99), (37.98, -0.68), (38.79, 0.17), (38.84, 0.11),
         (38.97, -0.18), (39.16, -0.25), (39.98, 0.02), (40.36, 0.40), (40.47, 0.47), (41.08, 1.13),
         (41.24, 1.81), (41.54, 2.44), (41.67, 2.79), (41.85, 3.13), (42.29, 3.28), (42.43, 3.16),
         (43.34, -1.79), (43.28, -2.17), (43.35, -3.01), (43.41, -3.41), (43.46, -3.80), (43.42, -4.75),
         (43.54, -5.66), (43.54, -6.53), (43.54, -7.04), (43.66, -7.59), (43.37, -8.40), (43.32, -8.81),
         (42.91, -9.26), (42.78, -9.06), (42.23, -8.72), (42.12, -8.85), (41.90, -8.87)]

fails = 0


def check(ok, what):
    global fails
    if not ok:
        fails += 1
        print("FAIL", what)


def _ns(src):
    ns = {}
    exec(src, ns)                                             # noqa: S102  (our own text)
    return {k: v for k, v in ns.items() if not k.startswith("__")}


def renamed_names():
    """migrate_config.py rewrites every old name, and neither that nor leaving the old one makes a built track stale."""
    check(set(R.ALIASES.values()) <= set(R.NAMES) and not set(R.ALIASES) & set(R.NAMES), "an alias points nowhere")
    for old, new in R.ALIASES.items():
        for src in (f'BUILDING_STYLE = "{old}"\n', f'BUILDING_STYLE = dict(base="{old}", parapet=0.4)\n'):
            got = migrate_config.migrate(src)[0]
            check(got == src.replace(f'"{old}"', f'"{new}"'), f"migrate {src.strip()} -> {got.strip()}")
            if old in R.RENAMED:
                before, after = netinputs.world_fingerprint(_ns(src)), netinputs.world_fingerprint(_ns(got))
                # what a build of the previous version stored: the hash of the old name as written
                stored = netinputs._hash({k: netinputs._value(v) for k, v in _ns(src).items()})
                check(before == stored == after, f"{old}: the map would show as out of date")
    a, b = netinputs.world_fingerprint(_ns('BUILDING_STYLE = "spain_castile"')), netinputs.world_fingerprint(_ns('BUILDING_STYLE = "auto"'))
    check(a != b, "another style does not make the build out of date")
    print(f"old names: {len(R.ALIASES)} migrate, and the {len(R.RENAMED)} renamed ones keep the build up to date")


def main():
    n = 0
    for style, places in PLACES.items():
        for name, (la, lo) in places.items():
            got = R.style_at(la, lo)
            check(got == style, f"{name}: {got}, expected {style}")
            n += 1
    for mid, (la, lo) in MAPS.items():
        got = R.style_at(la, lo)
        check(got == MAP_STYLES[mid], f"map {mid}: {got}, expected {MAP_STYLES[mid]}")
    print(f"places: {n} and the centres of {len(MAPS)} maps")

    # no gaps inside Spain
    lon, lat = np.meshgrid(np.arange(-9.3, 3.3, 0.02), np.arange(36.0, 43.8, 0.02))
    inside = R._inside(lon.ravel(), lat.ravel(), SPAIN)
    lon, lat = lon.ravel()[inside], lat.ravel()[inside]
    holes = R.style_at(lat, lon) == R.GENERIC
    check(not holes.any(), f"{holes.sum()} points of Spain are generic, e.g. " +
          ", ".join(f"({a:.2f}, {o:.2f})" for a, o in list(zip(lat[holes], lon[holes]))[::max(holes.sum() // 8, 1)][:8]))
    print(f"no gaps: {len(lat)} points of mainland Spain")

    # the sea, France and Portugal never get into the mix
    for la, lo in COAST:
        rng = np.random.default_rng(int((la * 100 + lo * 100) % 2 ** 31))
        d = rng.uniform(-0.004, 0.004, (60, 2))               # some 400 m round the town
        lats, lons = la + d[:, 0], lo + d[:, 1]
        own = R.style_at(lats, lons)
        got = R.pick(lats, lons, list(range(60)))
        check(R.style_at(la, lo) != R.GENERIC, f"coast ({la}, {lo}) is generic")
        check(not any(g == R.GENERIC and o != R.GENERIC for g, o in zip(got, own)), f"coast ({la}, {lo}) mixes with generic")
    for name, (la, lo) in dict(Tui=(42.05, -8.64), Verin=(41.94, -7.44), Badajoz=(38.88, -6.97), Ayamonte=(37.22, -7.38),
                               Irun=(43.34, -1.79), Puigcerda=(42.43, 1.93)).items():
        k = 200
        rng = np.random.default_rng(3)
        d = rng.uniform(-0.01, 0.01, (k, 2))
        lats, lons = la + d[:, 0], lo + d[:, 1]
        own, got = R.style_at(lats, lons), R.pick(lats, lons, list(range(k)))
        check(all((g == R.GENERIC) == (o == R.GENERIC) for g, o in zip(got, own)), f"{name}: the border mixes with generic")
    print(f"coast and borders: {len(COAST)} towns and 6 border towns keep generic out of the mix")

    # the mix between two regions: half at the border, none from BAND km in
    border_lon, border_lat = -1.2, 38.9                       # La Mancha | the Mediterranean fill (a meridian)
    for km, lo_, hi in ((0.05, 0.40, 0.60), (1.0, 0.68, 0.82), (2.5, 1.0, 1.0)):
        k = 4000
        lats = np.full(k, border_lat) + np.linspace(-0.01, 0.01, k)
        lons = np.full(k, border_lon - km / (111.32 * np.cos(np.radians(border_lat))))
        own = R.style_at(lats, lons)
        got = R.pick(lats, lons, list(range(k)))
        share = np.mean(np.array(got) == own)
        check(set(own) == {"spain_manchego"}, f"border test: {set(own)}")
        check(lo_ <= share <= hi, f"{km} km from the border: {share:.2f} keep their style, expected {lo_}-{hi}")
        print(f"mix at {km} km: {share:.2f} keep their own style")
    # round a city the band is 1 km
    lats = np.full(500, 40.42 + 11.3 / 111.32)
    lons = -3.70 + np.linspace(-0.001, 0.001, 500)
    check(set(R.pick(lats, lons, list(range(500)))) == {str(R.style_at(lats[0], lons[0]))}, "1.3 km out of a city: still mixed")
    # the same house, whatever the order and the rest
    rng = np.random.default_rng(1)
    lats, lons = rng.uniform(40.0, 41.0, 3000), rng.uniform(-4.5, -3.2, 3000)
    keys = [f"{a:.6f},{b:.6f}" for a, b in zip(lats, lons)]
    a = R.pick(lats, lons, keys)
    order = rng.permutation(3000)[:1700]
    b = R.pick(lats[order], lons[order], [keys[i] for i in order])
    check(b == [a[i] for i in order], "the choice of a house depends on the order or on the others")

    renamed_names()

    print("OK" if not fails else f"{fails} FAIL(S)")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
