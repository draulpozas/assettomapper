"""Creates a new map in maps/<id>/ from maps/_template/config.py.

Usage:  .venv\\Scripts\\python.exe tools\\new_map.py <id> --center <lat> <lon> --size <width_km> <height_km>
                                                [--name "Name"] [--country <ISO>] [--crs EPSG:<UTM zone>] [--activate]
  <id>      folder and AC track name (lower case, no spaces: e.g. picos_europa)
  --center  centre of the window in degrees (as Google Maps gives it: lat, lon)
  --size    size of the window in km (e.g. 27 x 13); rounded to whole km, and the window starts on a whole km
            (the build needs that)
  --crs     by default the UTM zone that matches the longitude (ETRS89 in Europe, EPSG:25828 to 25838; WGS 84 in the rest
            of the world, EPSG:326xx, or 327xx in the southern hemisphere), except in a country
            whose elevation service only serves one (crs in its countries/<ISO>/country.json): in Spain EPSG:25830,
            the only one of the IGN (DEM_SOURCE "ign"). Eastern or western parts of Spain then get a slightly rotated
            and scaled grid (a few tenths of a percent), which is fine
  --country  the country of the map (ES, IT, FR... : those with new_map in countries/<ISO>/country.json), if the one
            detected at the centre is not the right one (near a border): sources, signs, COUNTRY and CRS are its own.
            --crs still wins over its CRS
  --activate  makes it the active map in maps/active.txt
  --biome   vegetation biome (TREE_BIOME, tools/biomes.py); by default the one proposed for the centre of the window

Linear map (corridor mode, one specific road):
       new_map.py <id> --route <lat> <lon> <lat> <lon> [<lat> <lon> ...] [--margin <km>] [--name "..."] [--activate]
  --route   points of the stretch (at least start and finish; add intermediate points if the road makes big
            bends): the window is the rectangle that encloses them plus --margin km (2 by default), in whole km,
            and the config comes with CORRIDOR enabled
Then: fetch_osm, fetch_dem, fetch_ortho, candidates_map (choose roads), network... (see docs/new-map.md).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
# the map is created in <workspace>/maps/ (ASSETTOMAPPER_WORKSPACE or settings.json, as in mapcfg.py); the
# template is this repo's
from workspace import MAPS  # noqa: E402


def arg(name, n):
    if name not in sys.argv:
        return None
    i = sys.argv.index(name)
    vals = sys.argv[i + 1:i + 1 + n]
    if len(vals) < n:
        raise SystemExit(f"{name} needs {n} values")
    return vals


def main():
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        raise SystemExit(__doc__)
    mid = sys.argv[1]
    if not re.fullmatch(r"[a-z0-9_]+", mid):
        raise SystemExit("the id can only have lower-case letters, digits and _")
    d = MAPS / mid
    if (d / "config.py").exists():
        raise SystemExit(f"{d} already exists")
    route = None
    if "--route" in sys.argv:
        i = sys.argv.index("--route") + 1
        vals = []
        while i < len(sys.argv) and re.fullmatch(r"-?\d+(\.\d+)?", sys.argv[i]):
            vals.append(float(sys.argv[i])); i += 1
        if len(vals) < 4 or len(vals) % 2:
            raise SystemExit("--route needs at least two points: <lat> <lon> <lat> <lon> ...")
        route = np.array(vals).reshape(-1, 2)          # (lat, lon)
        lat, lon = route[:, 0].mean(), route[:, 1].mean()
    else:
        c, s = arg("--center", 2), arg("--size", 2)
        if not c or not s:
            raise SystemExit("missing --center <lat> <lon> and --size <width_km> <height_km> (or --route)")
        lat, lon = float(c[0]), float(c[1])
        w, h = float(s[0]) * 1000, float(s[1]) * 1000
    crs = (arg("--crs", 1) or [None])[0]
    country = (arg("--country", 1) or [None])[0]             # None: the one detected
    import countries
    import locale_defaults
    countries.check()                                       # a mistake in a country.json: stop, as a build does
    try:
        fixed = locale_defaults.country_crs(lat, lon, country)          # (country, the CRS it fixes) or None
        if crs is None:
            crs = locale_defaults.utm_crs(lat, lon, country)
            zone = locale_defaults.utm_of(lat, lon)
            if fixed and crs != zone:
                print(f"{fixed[0]}: using {crs} instead of {zone}, the only zone its elevation service serves")
            fixed = None
    except ValueError as e:
        raise SystemExit(str(e))
    if fixed and crs != fixed[1]:
        print(f"{fixed[0]}: its elevation service only serves {fixed[1]}; with {crs} the relief is resampled")
    from pyproj import Transformer
    tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    if route is not None:
        margin = float((arg("--margin", 1) or [2.0])[0]) * 1000
        xs, ys = tr.transform(route[:, 1], route[:, 0])
        x0 = float(np.floor((min(xs) - margin) / 1000) * 1000)           # whole km: the build needs it
        y0 = float(np.floor((min(ys) - margin) / 1000) * 1000)
        w = float(np.ceil((max(xs) + margin - x0) / 1000) * 1000)
        h = float(np.ceil((max(ys) + margin - y0) / 1000) * 1000)
    else:
        x, y = tr.transform(lon, lat)
        w, h = max(1000.0, round(w / 1000) * 1000), max(1000.0, round(h / 1000) * 1000)
        x0, y0 = float(round((x - w / 2) / 1000) * 1000), float(round((y - h / 2) / 1000) * 1000)
    name = (arg("--name", 1) or [mid.replace("_", " ").title()])[0]
    import biomes
    biome = (arg("--biome", 1) or [None])[0]
    lon_c, lat_c = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(x0 + w / 2, y0 + h / 2)
    place = locale_defaults.propose_window(x0, y0, w, h, crs, country)
    for note in place["notes"]:
        print(f"place: {note}")
    if biome is None:
        biome, why = biomes.propose(lat_c, lon_c)
        print(f"vegetation: biome {biome} ({why}); change TREE_BIOME in config.py (list: tools\\biomes.py)")
    elif biome not in biomes.BIOMES:
        raise SystemExit(f"--biome {biome}: unknown; use one of {', '.join(biomes.BIOMES)}")
    t = (ROOT / "maps" / "_template" / "config.py").read_text(encoding="utf-8")
    for k, v in {"ID": mid, "NAME": name, "CRS": crs, "X0": f"{x0:.1f}", "Y0": f"{y0:.1f}",
                 "W": f"{w:.1f}", "H": f"{h:.1f}", "BIOME": biome,
                 "CORRIDOR": "dict(detail=500.0, mid=1500.0, far_px=256, wall=None)" if route is not None else "None",
                 "COUNTRY": place["country"],
                 "TAGS": repr(["freeroam", "mountain", "open world"] + ([place["tag"]] if place["tag"] else []) + ["traffic"])}.items():
        t = t.replace("{{" + k + "}}", v)
    if place["options"]:         # sources of the place, right after the window; plain values, editable from the app
        line = next(l for l in t.splitlines() if l.startswith("WINDOW = "))
        t = t.replace(line, line + "\n# sources and style proposed from the place (tools/locale_defaults.py); check them\n"
                      + locale_defaults.render(place["options"]), 1)
    for sub in ("covers", "data", "build", "out"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    (d / "config.py").write_text(t, encoding="utf-8")
    if "--activate" in sys.argv:
        (MAPS / "active.txt").write_text(mid + "\n", encoding="utf-8")
    if route is not None:
        print("corridor mode; points of the stretch in UTM (for SEGMENT / LAYOUTS): "
              + ", ".join(f"({x:.0f}, {y:.0f})" for x, y in zip(xs, ys)))
    print(f"created {d} ({crs}, SW corner {x0:.0f}, {y0:.0f}, {w / 1000:.1f} x {h / 1000:.1f} km)"
          + (" — active map" if "--activate" in sys.argv else f" — use --map {mid}"))


if __name__ == "__main__":
    main()
