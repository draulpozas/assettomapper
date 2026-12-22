"""Local web GUI of AssettoMapper: draw the window, edit config.py, run the checks with the log on screen.

Usage:  tools\\gui.ps1 [-Port 8765] [-NoBrowser]      (or .venv\\Scripts\\python.exe tools\\gui\\server.py)
Only the Python standard library and pyproj; the map is Leaflet, loaded from a CDN by the browser.
The server listens on 127.0.0.1 only. See docs/gui.md.
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
ROOT = TOOLS.parent
sys.path[:0] = [str(HERE), str(TOOLS)]

import biomes  # noqa: E402
import building_regions  # noqa: E402
import candidates  # noqa: E402
import configio  # noqa: E402
import countries  # noqa: E402
import cover  # noqa: E402
import crops  # noqa: E402
import locale_defaults  # noqa: E402
import loop  # noqa: E402
import netinputs  # noqa: E402
import previews  # noqa: E402
import progress  # noqa: E402
import relief  # noqa: E402
import riverside  # noqa: E402
import shape  # noqa: E402
import barriers_view  # noqa: E402
import signs_view  # noqa: E402
import widths_view  # noqa: E402
import schema  # noqa: E402
from configio import ConfigError  # noqa: E402
from workspace import MAPS, WORKSPACE, map_dir  # noqa: E402

TOKEN = secrets.token_urlsafe(16)
ID_RE = re.compile(r"[a-z0-9_]+$")
IMAGES = ["network.png", "structures.png", "junctions.png", "vines_map.png", "trees_preview.png", "trees_map.png",
          "widths.png", "reference_map.png"]
FROM_STEPS = ["osm", "dem", "network", "horizon", "ortho", "buildings", "widths", "profiles", "terrain", "extras", "trees", "vines", "build", "layouts", "refmap"]
PY_ACTIONS = {                  # action -> script and fixed arguments
    "fetch_osm": ["tools/fetch_osm.py"],
    "fetch_dem": ["tools/fetch_dem.py"],
    "fetch_ortho": ["tools/fetch_ortho.py"],
    "network": ["tools/network.py"],
    "check": ["tools/build_track.py", "--check"],
    "profiles": ["tools/build_track.py", "--profiles"],
    "vineyards": ["tools/vineyards.py"],
    "trees_preview": ["tools/trees.py", "--preview"],
    "widths": ["tools/road_widths.py"],
    **{t["act"]: t["cmd"] for t in previews.TOOLS},
}
STEP_HELP = dict(
    osm="download OSM: roads, land use, towns, buildings",
    dem="download the elevation model («full» keeps the one of the same window)",
    horizon="horizon ring of far relief and photo (only with HORIZON)", network="network.json from OSM and the config",
    ortho="download the orthophoto blocks that are missing (only with «full», or a chain from osm, dem, horizon, ortho or buildings)",
    buildings="download the cadastre (only with BUILDINGS_SOURCE = catastro)",
    widths="measure the road widths again: widths.json is rewritten (WIDTH_OVERRIDES stay)",
    profiles="check that the road has no steps (the build would stop on them, later)",
    terrain="terrain textures from the orthophoto",
    extras="download the power lines and the walls and fences, if they are missing (POWER_LINES, BARRIERS)", trees="place the trees", vines="detect the vine rows (only with VINEYARDS)",
    build="the track itself: meshes, signs, starts, AI line",
    layouts="only the starts, the AI line and the traffic of the built track (only when the chain starts here: build does it too)",
    refmap="reference map of the built track")


# ------------------------------------------------------------------------------------------------ geometry
def propose_window(body: dict) -> dict:
    """Window in whole km for a drawn rectangle ('area') or for the points of a stretch ('route'), and what a new map there
    takes. body["country"]: the one the user chose; without it, the one detected. body["map_country"]: COUNTRY of the open
    map when its window is redrawn, so that the CRS stays the one its sources serve."""
    from pyproj import Transformer
    country = body.get("country") or next((c for c, s in countries.new_maps().items()
                                           if s["name"] == body.get("map_country")), "")
    if body["mode"] == "area":
        w, s, e, n = (float(body[k]) for k in ("west", "south", "east", "north"))
        crs = locale_defaults.utm_crs((s + n) / 2, (w + e) / 2, country)
        tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        xs, ys = tr.transform([w, e, e, w], [s, s, n, n])
        x0, x1 = (round(min(xs) / 1000) * 1000, round(max(xs) / 1000) * 1000)
        y0, y1 = (round(min(ys) / 1000) * 1000, round(max(ys) / 1000) * 1000)
        x1, y1 = max(x1, x0 + 1000), max(y1, y0 + 1000)
        extra = {}
    else:
        pts = [(float(a), float(b)) for a, b in body["points"]]            # (lat, lon)
        if len(pts) < 2:
            raise ConfigError("mark at least two points (A and B)")
        crs = locale_defaults.utm_crs(sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts), country)
        tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        margin = float(body.get("margin", 2)) * 1000
        xs, ys = tr.transform([p[1] for p in pts], [p[0] for p in pts])
        x0 = math.floor((min(xs) - margin) / 1000) * 1000
        y0 = math.floor((min(ys) - margin) / 1000) * 1000
        x1 = x0 + math.ceil((max(xs) + margin - x0) / 1000) * 1000
        y1 = y0 + math.ceil((max(ys) + margin - y0) / 1000) * 1000
        extra = dict(margin=margin / 1000)
    inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    poly = [list(reversed(inv.transform(x, y))) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    km2 = (x1 - x0) * (y1 - y0) / 1e6
    note = f"{(x1 - x0) / 1000:.0f} x {(y1 - y0) / 1000:.0f} km ({km2:.0f} km²), {crs}"
    lon_c, lat_c = inv.transform((x0 + x1) / 2, (y0 + y1) / 2)
    place = locale_defaults.propose_window(x0, y0, x1 - x0, y1 - y0, crs, country)
    note += ". " + "; ".join(place["notes"][:1])
    if km2 > 600:
        note += ". Very large: the build will take hours and needs a lot of RAM"
    if body["mode"] == "route" and km2 > 600:
        note += "; corridor mode keeps full detail only near the road"
    return dict(mode=body["mode"], crs=crs, x0=float(x0), y0=float(y0), w=float(x1 - x0), h=float(y1 - y0),
                polygon=poly, note=note, country=country, detected=locale_defaults.country_at(lat_c, lon_c),
                countries=sorted([[c, s["name"]] for c, s in countries.new_maps().items()], key=lambda x: x[1]), **extra)


def window_polygon(cfg: dict) -> list | None:
    from pyproj import Transformer
    try:
        w, crs = cfg["WINDOW"], cfg["CRS"]
        inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        x0, y0, x1, y1 = w["x0"], w["y0"], w["x0"] + w["w"], w["y0"] + w["h"]
        return [list(reversed(inv.transform(x, y))) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    except Exception:           # noqa: BLE001
        return None


# ------------------------------------------------------------------------------------------------- writing
def build_outdated(d: Path, ns: dict | None = None) -> dict:
    """outdated: files of the map changed after its last build: the track does not have what they say. network.json and
    widths.json by their date, against the world KN5 (updating the starts writes the svz_spawn_*.kn5 again); config.py
    by the fingerprints of build/inputs.json, or by its date in a build without them (older mapper).
    starts_only: the only change is in the start options of the config, so rebuild.ps1 -From layouts is enough."""
    last = netinputs.built_time(d, world_only=bool(netinputs.read_built(d)))
    if last is None:
        return dict(outdated=[], starts_only=False)
    out = [n for n in ("network.json", "widths.json") if (d / n).exists() and (d / n).stat().st_mtime > last]
    world, starts = netinputs.config_changes(d, ns if ns is not None else configio.load(d / "config.py")[1])
    if world or starts:
        out.append("config.py")
    return dict(outdated=out, starts_only=out == ["config.py"] and not world)


def network_stale(d: Path, ns: dict) -> bool:
    """network.json is older than the road options of the config. With the fingerprint network.py stores in it, only
    a change of those options counts; a file without it (made by an older mapper) goes by the file dates."""
    f = d / "network.json"
    if not f.exists():
        return False
    made_from = json.loads(f.read_text(encoding="utf-8")).get("inputs")
    if made_from:
        return netinputs.fingerprint(ns) != made_from
    return (d / "config.py").stat().st_mtime > f.stat().st_mtime


def save_cfg(cfg: Path, changes: dict) -> list[str]:
    """configio.save. A network.json that is fresh but has no fingerprint (older mapper) gets the one of the config
    before this save, so that saving anything but a road option does not report it as out of date. Its file date
    stays: widths.json and the build files are compared with it. The same for a build without fingerprints
    (netinputs.adopt_built), so that a change of only the starts is recognised."""
    net = cfg.parent / "network.json"
    before = None
    if net.exists() and cfg.stat().st_mtime <= net.stat().st_mtime:
        before = netinputs.fingerprint(configio.load(cfg)[1])
    if changes:
        netinputs.adopt_built(cfg.parent, configio.load(cfg)[1])
    saved = configio.save(cfg, changes)
    if saved and before is not None:
        data = json.loads(net.read_text(encoding="utf-8"))
        if "inputs" not in data:
            st = net.stat()
            net.write_text(json.dumps(dict(data, inputs=before), ensure_ascii=False), encoding="utf-8")
            os.utime(net, ns=(st.st_atime_ns, st.st_mtime_ns))
    return saved


# ---------------------------------------------------------------------------------------------------- maps
def list_maps() -> list[dict]:
    seen = {}
    for base in (MAPS, ROOT / "maps"):
        for c in sorted(base.glob("*/config.py")):
            mid = c.parent.name
            if mid.startswith("_") or mid in seen:
                continue
            d = c.parent
            seen[mid] = dict(id=mid, path=str(d), osm=(d / "data/osm/osm.json").exists(), dem=(d / "data/dem/mdt05.npy").exists(),
                             network=(d / "network.json").exists(), built=(d / "build/track").exists())
    return list(seen.values())


def need_map(mid: str) -> Path:
    if not ID_RE.match(mid or ""):
        raise ConfigError("bad map id")
    d = map_dir(mid)
    if not (d / "config.py").exists():
        raise ConfigError(f"map {mid} not found")
    return d


def map_payload(mid: str) -> dict:
    d = need_map(mid)
    src, ns = configio.load(d / "config.py")
    stmts = configio.scan(src)
    names = [o["name"] for o in schema.SCHEMA]
    names += [k for k in ns if k.isupper() and k not in schema.BY_NAME and not k.startswith("_")]
    opts = []
    for name in names:
        o = schema.option(name)
        in_file = name in ns
        val = ns[name] if in_file else o["default"]
        if name == "BUILDING_STYLE" and isinstance(val, str):      # an old name shows as the new one; nothing is written
            val = building_regions.ALIASES.get(val, val)
        enc, editable, why = schema.encode(o, val)
        if in_file and (name not in stmts or not stmts[name].plain):
            editable, why = False, "code or has comments inside: edit it in config.py"
        if o.get("locked"):
            editable, why = False, "set by the map" if not why else why
        if not in_file and name not in schema.BY_NAME:
            continue
        opts.append(dict(name=name, group=o["group"], kind=o["kind"], help=o["help"], in_file=in_file, editable=editable,
                         reason=why, value=enc, choices=o.get("choices"), labels=o.get("labels"),
                         nullable=o.get("nullable", False),
                         auto=o.get("auto", False), fields=o.get("fields"), preview=o.get("preview"),
                         locked=bool(o.get("locked")), default=schema.encode(o, o["default"])[0] if o.get("fields") is not None or o["kind"] != "literal" else None))
    funcs = [k for k, v in ns.items() if callable(v) and not k.startswith("_") and k.islower()]
    imgs = [n for n in IMAGES if (d / "out" / n).exists()]
    return dict(id=mid, path=str(d), options=opts, groups=schema.GROUPS, functions=funcs, images=imgs,
                polygon=window_polygon(ns), corridor=bool(ns.get("CORRIDOR")), route=route_info(ns, stmts), layouts_empty=not ns.get("LAYOUTS"), layouts=layouts_info(ns, stmts),
                has_network=(d / "network.json").exists(), has_osm=(d / "data/osm/osm.json").exists(), failed_acts=failed_acts(mid),
                # the step «Map data» is done only with everything fetch_osm.py must get; osm.json alone (what the candidates need) is not
                osm_complete=all((d / "data/osm" / f).exists() for f in ("osm.json", "buildings.json", "boundaries.json")), **data_state(d),
                links=links_info(ns, stmts), roads=roads_info(ns, stmts), horizon=bool(ns.get("HORIZON")),
                veg=veg_info(ns, stmts, d), loop=loop_info(ns, stmts, d),
                building=dict(names=building_regions.NAMES, here=styles_here(ns, d)),
                built=(d / "build/track").exists(), cover=(d / "covers" / cover.MAP_COVER).is_file(), **build_outdated(d, ns), roads_chosen=any(ns.get(k) for k in ROAD_KEYS))


def route_info(ns: dict, stmts: dict) -> dict:
    """The A→B points of ROUTE as lat/lon for the map, and whether they can be edited here (plain literal)."""
    from pyproj import Transformer
    r = ns.get("ROUTE")
    editable, why = True, ""
    if "ROUTE" in ns and ("ROUTE" not in stmts or not stmts["ROUTE"].plain):
        editable, why = False, "ROUTE is code or has comments inside: edit it in config.py"
    elif r is not None and not (isinstance(r, dict) and all(isinstance(p, (tuple, list)) and len(p) == 2 for p in r.get("points", []))):
        editable, why = False, "ROUTE is not dict(points=[(x, y), …]): edit it in config.py"
    pts = [list(p) for p in (r or {}).get("points", [])] if editable else []
    out = dict(editable=editable, reason=why, points=[], inside=[], keys=sorted(k for k in (r or {}) if k != "points"),
               main_roads=editable and bool((r or {}).get("main_roads")),
               exact=editable and bool(r.get("exact") if r and r.get("points") else True))        # on in a new route
    try:
        tr = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
        w = ns["WINDOW"]
        for x, y in pts:
            lon, lat = tr.transform(x, y)
            out["points"].append([lat, lon])
            out["inside"].append(w["x0"] <= x <= w["x0"] + w["w"] and w["y0"] <= y <= w["y0"] + w["h"])
    except Exception:           # noqa: BLE001
        pass
    return out


def _route_value(ns: dict, pts: list, body: dict):
    """ROUTE with the new points (and main_roads and exact, if they come), keeping its other keys. None = nothing left to say."""
    new = dict(ns.get("ROUTE") or {}, points=pts)
    for k in ("main_roads", "exact"):
        if k in body and (body[k] or k in new):
            new[k] = bool(body[k])
    return None if not pts and set(new) <= {"points", "main_roads", "exact"} else new


def save_route(mid: str, body: dict) -> dict:
    """Rewrite ROUTE = dict(points=[...]) keeping its other keys (prefer, pad_end…). No points: ROUTE = None."""
    from pyproj import Transformer
    d = need_map(mid)
    cfg = d / "config.py"
    src, ns = configio.load(cfg)
    stmts = configio.scan(src)
    info = route_info(ns, stmts)
    if not info["editable"]:
        raise ConfigError(info["reason"])
    tr = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
    pts = [tuple(round(v) for v in tr.transform(float(lon), float(lat))) for lat, lon in body["points"]]
    new = _route_value(ns, pts, body)
    saved = save_cfg(cfg, {"ROUTE": new}) if new != ns.get("ROUTE") else []
    return dict(saved=saved, backup=cfg.name + ".bak" if saved else None)


def _snap_window(new: dict, old: dict) -> dict:
    """The new window with its SW corner moved (outwards) to whole km from the old one, so that the 1 km blocks already
    downloaded keep a number."""
    out = {}
    for k, size in (("x0", "w"), ("y0", "h")):
        a = old[k] + math.floor((new[k] - old[k]) / 1000 + 1e-6) * 1000
        out[k], out[size] = float(a), float(new[k] + new[size] - a)      # the far side stays where it was asked
    return {k: out[k] for k in ("x0", "y0", "w", "h")}


def _move_blocks(src: Path, dst: Path, rx, shift, keep) -> int:
    """Moves <prefix><bx>_<by><ext> files into dst with their new numbers (those that keep(old, new) accepts)."""
    n = 0
    for f in sorted(src.rglob("*")) if src.is_dir() else []:
        m = f.is_file() and rx.match(f.name)
        if not m:
            continue
        old = (int(m[2]), int(m[3]))
        new = (old[0] - shift[0], old[1] - shift[1])
        if not keep(old, new):
            continue
        to = dst / f.parent.relative_to(src) / f"{m[1]}{new[0]}_{new[1]}{m[4]}"
        to.parent.mkdir(parents=True, exist_ok=True)
        f.rename(to)
        n += 1
    return n


def _crop_dem(src: Path, dst: Path, old: dict, new: dict) -> bool:
    """The DEM of a window inside the old one is a piece of the old DEM (window + 1 km, rows south to north)."""
    import numpy as np
    meta_f = src / "mdt05_meta.json"
    if not (src / "mdt05.npy").exists() or not meta_f.exists():
        return False
    meta = json.loads(meta_f.read_text(encoding="utf-8"))
    if any(abs(meta["window"][k] - old[k]) > 0.5 for k in ("x0", "y0", "w", "h")):
        return False                                            # downloaded for another window
    res = meta["res"]
    c, r = (new["x0"] - old["x0"]) / res, (new["y0"] - old["y0"]) / res
    if abs(c - round(c)) > 1e-6 or abs(r - round(r)) > 1e-6:
        return False
    c, r = int(round(c)), int(round(r))
    nx, ny = int((new["w"] + 2000) / res), int((new["h"] + 2000) / res)
    arrays = {}
    for name in ("mdt05.npy", "sea.npy", "swiss_mask.npy", "gaps.npy"):
        if (src / name).exists():
            a = np.load(src / name)[r:r + ny, c:c + nx].copy()
            if a.shape != (ny, nx):
                return False
            arrays[name] = a
    dst.mkdir(parents=True, exist_ok=True)
    for name, a in arrays.items():
        np.save(dst / name, a)
    sea = arrays.get("sea.npy")
    meta.update(x0=new["x0"] - 1000 + res / 2, y0=new["y0"] - 1000 + res / 2, shape=[ny, nx], window=new,
                sea=bool(sea is not None and sea.any()))
    (dst / "mdt05_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return True


def _carry_over(old_data: Path, data: Path, old: dict, new: dict) -> list[str]:
    """Takes from the downloads of the old window what is still good for the new one (same CRS)."""
    kept = []
    shift = (int(round((new["x0"] - old["x0"]) / 1000)), int(round((new["y0"] - old["y0"]) / 1000)))
    nbx, nby = math.ceil(new["w"] / 1000), math.ceil(new["h"] / 1000)
    obx, oby = math.ceil(old["w"] / 1000), math.ceil(old["h"] / 1000)
    ring = lambda b: -1 <= b[0] <= nbx and -1 <= b[1] <= nby
    inside = lambda b, w, h: 0 <= b[0] < w and 0 <= b[1] < h
    # a block of the old outer ring has a low resolution: not kept if it is now inside the window
    n = _move_blocks(old_data / "pnoa", data / "pnoa", re.compile(r"^(blk_)(-?\d+)_(-?\d+)(\.jpg)$"), shift,
                     lambda o, m: ring(m) and (inside(o, obx, oby) or not inside(m, nbx, nby)))
    if n:
        kept.append(f"{n} photo blocks")
        if (old_data / "pnoa" / "sources.json").exists():         # which sources they were made with (fetch_ortho.py)
            shutil.copy2(old_data / "pnoa" / "sources.json", data / "pnoa" / "sources.json")
    n = _move_blocks(old_data / "catastro" / "tiles", data / "catastro" / "tiles", re.compile(r"^()(\d+)_(\d+)(\.json)$"),
                     shift, lambda o, m: inside(m, nbx, nby))
    if n:
        kept.append(f"{n} building cells")
    swiss = old_data / "dem" / "swissalti3d"                     # tiles named by their own coordinates
    if swiss.is_dir():
        (data / "dem").mkdir(parents=True, exist_ok=True)
        swiss.rename(data / "dem" / swiss.name)
        kept.append("swissALTI3D tiles")
    if (new["x0"] >= old["x0"] - 0.5 and new["y0"] >= old["y0"] - 0.5 and new["x0"] + new["w"] <= old["x0"] + old["w"] + 0.5
            and new["y0"] + new["h"] <= old["y0"] + old["h"] + 0.5):     # the new window is inside the old one
        if (old_data / "osm").is_dir():
            data.mkdir(exist_ok=True)
            (old_data / "osm").rename(data / "osm")
            kept.append("map data")
        if _crop_dem(old_data / "dem", data / "dem", old, new):
            kept.append("elevation")
    return kept


def save_window(mid: str, body: dict) -> dict:
    """A new WINDOW (and CRS) of an existing map, with the points of ROUTE in one save if they come too. The downloads of
    the old window do not fit the new one (the orthophoto blocks are numbered from its corner, and a file that exists is
    not downloaded again): data/ is moved to _old/data_<date> (ignored by git), nothing is deleted, and what still fits the
    new window is taken back from there (_carry_over)."""
    from pyproj import Transformer
    d = need_map(mid)
    cfg = d / "config.py"
    if any(j["map"] == mid for j in jobs_running()["jobs"]):
        raise ConfigError("a command of this map is running: stop it or wait before changing the window")
    cancel_checks(mid)                      # it reads data/, which is about to move
    NOT_CHECKED.pop(mid, None)
    src, ns = configio.load(cfg)
    stmts = configio.scan(src)
    for name in ("WINDOW", "CRS"):
        if name in ns and not _plain(ns, stmts, name):
            raise ConfigError(f"{name} is code or has comments inside: edit it in config.py")
    w = body["window"]
    changes = {"WINDOW": {k: float(w[k]) for k in ("x0", "y0", "w", "h")}, "CRS": str(w["crs"])}
    old = ns.get("WINDOW") if changes["CRS"] == ns.get("CRS") else None
    if old and ((d / "data/pnoa").is_dir() or (d / "data/catastro").is_dir()):
        changes["WINDOW"] = _snap_window(changes["WINDOW"], old)
    if changes["CRS"] == ns.get("CRS") and changes["WINDOW"] == ns.get("WINDOW"):
        changes = {}
    if body.get("points") is not None:
        info = route_info(ns, stmts)
        if not info["editable"]:
            raise ConfigError(info["reason"])
        tr = Transformer.from_crs("EPSG:4326", str(w["crs"]), always_xy=True)
        pts = [tuple(round(v) for v in tr.transform(float(lon), float(lat))) for lat, lon in body["points"]]
        new = _route_value(ns, pts, body)
        if new != ns.get("ROUTE"):
            changes["ROUTE"] = new
    data, moved = d / "data", None
    if "WINDOW" in changes and data.is_dir():
        moved = d / "_old" / time.strftime("data_%Y%m%d-%H%M%S")
        while moved.exists():
            moved = moved.with_name(moved.name + "b")
        try:
            moved.parent.mkdir(exist_ok=True)
            data.rename(moved)
        except OSError as e:
            raise ConfigError(f"data/ could not be renamed (open in another program?): {e}") from e
    try:
        saved = save_cfg(cfg, changes) if changes else []
    except Exception:
        if moved:
            moved.rename(data)
        raise
    kept = []
    if moved and old:
        try:
            kept = _carry_over(moved, data, old, changes["WINDOW"])
        except Exception as e:          # noqa: BLE001  (what was not taken back is downloaded again)
            print(f"window change of {mid}: could not reuse all of {moved}: {e}", flush=True)
    return dict(saved=saved, backup=cfg.name + ".bak" if saved else None, moved=f"_old/{moved.name}" if moved else None,
                kept=kept)


def network_lines(mid: str) -> dict:
    """strokes of network.json as lat/lon polylines (to show the resulting route over the map)."""
    from pyproj import Transformer
    d = need_map(mid)
    f = d / "network.json"
    if not f.exists():
        raise ConfigError("no network.json yet: run network.py")
    ns = configio.load(d / "config.py")[1]
    data = json.loads(f.read_text(encoding="utf-8"))
    win = data["window"]
    inv = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
    lines = []
    for s in data["strokes"]:
        xs = [p[0] + win["x0"] for p in s["pts"]]
        ys = [p[1] + win["y0"] for p in s["pts"]]
        lon, lat = inv.transform(xs, ys)
        lines.append(dict(ref=s["ref"], km=round(s["length"] / 1000, 2),
                          pts=[[round(a, 6), round(b, 6)] for a, b in zip(lat, lon)]))
    return dict(lines=lines, km=round(sum(s["length"] for s in data["strokes"]) / 1000, 1),
                stale=network_stale(d, ns))


def layouts_info(ns: dict, stmts: dict) -> dict:
    """Starts of LAYOUTS as lat/lon for the map; editable here when LAYOUTS is a plain literal."""
    from pyproj import Transformer
    lay = ns.get("LAYOUTS") or {}
    ok = isinstance(lay, dict) and not ("LAYOUTS" in ns and ("LAYOUTS" not in stmts or not stmts["LAYOUTS"].plain))
    out = []
    try:
        tr = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
        ll = lambda q: list(reversed(tr.transform(q[0], q[1])))      # noqa: E731
        for k, v in lay.items():
            if isinstance(v, dict) and v.get("utm"):
                out.append(dict(id=k, name=v.get("name", k), road=v.get("road", ""), start=ll(v["utm"]),
                                toward=ll(v["toward"]) if v.get("toward") else None,
                                finish=ll(v["finish"]) if v.get("finish") else None, default=k == ns.get("DEFAULT_LAYOUT")))
    except Exception:           # noqa: BLE001
        pass
    return dict(editable=ok, items=out)


def _snap_layout(d: Path, ns: dict, A, B, name: str, desc: str) -> tuple[dict, int]:
    """Layout dict whose start (and finish) sit on the roads of network.json; returns it and the worst snap distance (m)."""
    import numpy as np
    f = d / "network.json"
    if not f.exists():
        raise ConfigError("run network.py first (View route): a start takes the road name and its position from network.json")
    data = json.loads(f.read_text(encoding="utf-8"))
    ox, oy = data["window"]["x0"], data["window"]["y0"]
    strokes = [np.asarray(st["pts"]) + [ox, oy] for st in data["strokes"]]

    def nearest(q):                 # (distance, stroke, vertex) of the road point closest to q
        return min(((float(np.hypot(*(p[i] - q))), k, i) for k, p in enumerate(strokes)
                    for i in [int(np.argmin(np.hypot(p[:, 0] - q[0], p[:, 1] - q[1])))]), key=lambda t: t[0])
    da, ka, ia = nearest(A)
    pa = strokes[ka]
    db, goal = 0.0, None
    if B is not None:
        db, kb, ib = nearest(B)
        goal = strokes[kb][ib]
    else:
        pts = (ns.get("ROUTE") or {}).get("points") or []
        goal = np.asarray(pts[-1], float) if pts else None     # face towards the end of the route

    def walk(step):                 # ~60 m along the stroke of A
        j, run = ia, 0.0
        while 0 <= j + step < len(pa) and run < 60:
            run += float(np.hypot(*(pa[j + step] - pa[j]))); j += step
        return pa[j], run
    (fwd, rf), (back, rb) = walk(1), walk(-1)
    if B is None and min(rf, rb) < 30 <= max(rf, rb):      # free start at a road end: face the way with road ahead
        toward = fwd if rf > rb else back
    else:
        toward = fwd if goal is None or np.hypot(*(fwd - goal)) <= np.hypot(*(back - goal)) else back
    rd = lambda q: (round(float(q[0])), round(float(q[1])))      # noqa: E731
    lay = dict(name=name, utm=rd(pa[ia]), road=data["strokes"][ka]["ref"] or "ruta", toward=rd(toward))
    if B is not None:
        lay["finish"] = rd(goal)
    lay["desc"] = desc
    return lay, round(max(da, db))


def add_layout(mid: str, body: dict) -> dict:
    """Add one start to LAYOUTS: from the first and last ROUTE points ('auto') or from points clicked on the map."""
    from pyproj import Transformer
    d = need_map(mid)
    cfg = d / "config.py"
    src, ns = configio.load(cfg)
    st = configio.scan(src)
    info = layouts_info(ns, st)
    if not info["editable"]:
        raise ConfigError("LAYOUTS is code or has comments inside: edit it in config.py")
    old = dict(ns.get("LAYOUTS") or {})
    if body.get("auto"):
        if old:
            raise ConfigError("LAYOUTS already has entries")
        pts = (ns.get("ROUTE") or {}).get("points") or []
        if len(pts) < 2:
            raise ConfigError("ROUTE needs at least two points (A and B)")
        A, B, name, desc, lid = pts[0], pts[-1], "A to B", "Timed stretch from A to B.", "a_to_b"
    else:
        tr = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
        A = tr.transform(float(body["start"][1]), float(body["start"][0]))
        B = tr.transform(float(body["finish"][1]), float(body["finish"][0])) if body.get("finish") else None
        name = (body.get("name") or "").strip() or ("Start" if B is None else "Timed stretch")
        desc = (body.get("desc") or "").strip() or (f"Start: {name}." if B is None else f"Timed stretch: {name}.")
        lid = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "start"
    base, n = lid, 2
    while lid in old:
        lid, n = f"{base}_{n}", n + 1
    lay, far = _snap_layout(d, ns, A, B, name, desc)
    changes = {"LAYOUTS": dict(old, **{lid: lay})}
    if not ns.get("DEFAULT_LAYOUT") or ns.get("DEFAULT_LAYOUT") not in old:
        changes["DEFAULT_LAYOUT"] = lid
    saved = save_cfg(cfg, changes)
    return dict(saved=saved, id=lid, layout=lay, far=far)


def save_cover(mid: str, body: dict) -> dict:
    """The photo of the map (covers/cover.jpg): body {data: base64 of the file} stores it, {remove: true} deletes it."""
    covers = need_map(mid) / "covers"
    if body.get("remove"):
        return dict(removed=cover.remove(covers))
    try:
        raw = base64.b64decode(body.get("data") or "", validate=True)
        return dict(cover.import_photo(raw, covers), saved=True)
    except (binascii.Error, cover.CoverError) as e:
        raise ConfigError(str(e) if isinstance(e, cover.CoverError) else "the file did not arrive complete: try again")


def set_default_layout(mid: str, lid: str) -> dict:
    """DEFAULT_LAYOUT: the start the track opens with."""
    cfg = need_map(mid) / "config.py"
    ns = configio.load(cfg)[1]
    if lid not in (ns.get("LAYOUTS") or {}):
        raise ConfigError("no such layout")
    return dict(saved=save_cfg(cfg, {"DEFAULT_LAYOUT": lid}))


def delete_layout(mid: str, lid: str) -> dict:
    d = need_map(mid)
    cfg = d / "config.py"
    src, ns = configio.load(cfg)
    if not layouts_info(ns, configio.scan(src))["editable"]:
        raise ConfigError("LAYOUTS is code or has comments inside: edit it in config.py")
    old = dict(ns.get("LAYOUTS") or {})
    if lid not in old:
        raise ConfigError("no such layout")
    del old[lid]
    changes = {"LAYOUTS": old}
    if ns.get("DEFAULT_LAYOUT") == lid:
        changes["DEFAULT_LAYOUT"] = next(iter(old), "")
    return dict(saved=save_cfg(cfg, changes))

# -------------------------------------------------------------------------------------------------- AI loop
def _loop_net(d: Path):
    """(net of network.json, function local polyline → [[lat, lon]], function [lat, lon] → local), or None."""
    from pyproj import Transformer
    f = d / "network.json"
    if not f.exists():
        return None
    data = json.loads(f.read_text(encoding="utf-8"))
    if not data.get("strokes"):
        return None
    net = loop.Net(data)
    ns = configio.load(d / "config.py")[1]
    inv = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
    fwd = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)

    def out(xy):
        lon, lat = inv.transform(xy[:, 0] + net.x0, xy[:, 1] + net.y0)
        return [[round(a, 6), round(b, 6)] for a, b in zip(lat.tolist(), lon.tolist())]

    def local(p):
        x, y = fwd.transform(float(p[1]), float(p[0]))
        return [x - net.x0, y - net.y0]

    return net, out, local


def loop_info(ns: dict, stmts: dict, d: Path) -> dict:
    """LOOP as the GUI shows it: whether it can be written here, the line on the map, or what is wrong with it."""
    editable = not ("LOOP" in ns and ("LOOP" not in stmts or not stmts["LOOP"].plain))
    info = dict(editable=editable, reason="" if editable else "LOOP is code or has comments inside: edit it in config.py",
                exists=bool(ns.get("LOOP")), line=[], km=0.0, problem="")
    net = _loop_net(d) if info["exists"] else None
    if net:
        try:
            runs, m = loop.trace(net[0], ns["LOOP"])
            info.update(line=net[1](loop.line(net[0], runs)), km=round(m / 1000, 1))
        except loop.LoopError as e:
            info["problem"] = str(e)
    return info


def _loop_warnings(ns: dict, net, runs) -> list[str]:
    km = sum(loop._length(net, r) for r in runs) / 1000
    out = [f"{km:.0f} km is more than an AI line can have ({loop.MAX_KM:.0f} km)."] if km > loop.MAX_KM else []
    P = loop.line(net, runs)
    far = []
    for lay in (ns.get("LAYOUTS") or {}).values():
        u = lay.get("utm")
        if u and float(((P - [u[0] - net.x0, u[1] - net.y0]) ** 2).sum(1).min()) > 100.0 ** 2:
            far.append(lay.get("name") or "?")
    if far:
        out.append(f"Starts away from the loop: {', '.join(far)}. The AI only drives the loop: no AI race from them.")
    return out


def loop_preview(mid: str, body: dict) -> dict:
    """The loop through the clicked points (or A to B and back), without writing anything."""
    d = need_map(mid)
    got = _loop_net(d)
    if not got:
        raise ConfigError("there is no network yet: make it first")
    net, out, local = got
    try:
        pts = loop.there_and_back(net) if body.get("auto") else [local(p) for p in body.get("points") or []]
        runs = loop.solve(net, pts)
        entries = loop.to_config(net, runs)
    except loop.LoopError as e:
        raise ConfigError(str(e)) from None
    ns = configio.load(d / "config.py")[1]
    return dict(points=out(np_array(pts)), line=out(loop.line(net, runs)), loop=entries,
                km=round(sum(loop._length(net, r) for r in runs) / 1000, 1),
                roads=[e[0] for e in entries], warnings=_loop_warnings(ns, net, runs))


def np_array(v):
    import numpy as np
    return np.asarray(v, float)


def loop_save(mid: str, body: dict) -> dict:
    """Write LOOP and AI_LINE: the loop through the points, or none of both with `remove`."""
    d = need_map(mid)
    cfg = d / "config.py"
    src, ns = configio.load(cfg)
    if not loop_info(ns, configio.scan(src), d)["editable"]:
        raise ConfigError("LOOP is code or has comments inside: edit it in config.py")
    if body.get("remove"):
        return dict(saved=save_cfg(cfg, {"LOOP": [], "AI_LINE": False}))
    got = loop_preview(mid, body)
    return dict(saved=save_cfg(cfg, {"LOOP": got["loop"], "AI_LINE": True}), km=got["km"])


# ---------------------------------------------------------------------------------------------- the map's folder
def open_folder(mid: str) -> dict:
    """The folder of the map in the file explorer of this PC."""
    d = need_map(mid)
    os.startfile(d)                                     # noqa: S606  (the mapper runs on Windows)
    return dict(path=str(d))


def _recycle(path: Path) -> None:
    """Folder to the Recycle Bin; Windows asks first if it is too big for it and would be erased for good."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCT(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p),
                    ("fFlags", wintypes.WORD), ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wintypes.LPCWSTR)]

    names = ctypes.create_unicode_buffer(str(path) + "\0")      # a list of names: ends with two nulls
    op = SHFILEOPSTRUCT(None, 3, ctypes.addressof(names), None,   # FO_DELETE
                        0x0040 | 0x0010 | 0x0400 | 0x4000,       # to the bin, no questions, no error boxes, warn before erasing
                        False, None, None)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or op.fAnyOperationsAborted or path.exists():
        raise ConfigError(f"the folder could not be deleted (code {code}): close the programs that have it open. {path}")


def delete_map(mid: str, body: dict) -> dict:
    """The folder of the map to the Recycle Bin. The track installed in Assetto Corsa stays."""
    d = need_map(mid)
    if body.get("confirm") != mid:
        raise ConfigError("the deletion was not confirmed")
    if d.resolve() == (ROOT / "maps" / "testbed").resolve():
        raise ConfigError("testbed is part of the mapper: it is not deleted from here")
    if d.is_symlink() or os.path.isjunction(d):
        raise ConfigError(f"{d} is a link to another folder: delete it by hand")
    if any(j["map"] == mid for j in jobs_running()["jobs"]):
        raise ConfigError("a command of this map is running: stop it or wait before deleting the map")
    cancel_checks(mid)
    NOT_CHECKED.pop(mid, None)
    _recycle(d)
    for jid in [k for k, j in JOBS.items() if j.title.split(" ")[-1] == mid]:     # a new map may take the same id
        del JOBS[jid]
    return dict(deleted=mid)


# ----------------------------------------------------------------------------------- roads, links, shape (phase 2)
def _need_plain(ns: dict, stmts: dict, name: str) -> None:
    if name in ns and (name not in stmts or not stmts[name].plain):
        raise ConfigError(f"{name} is code or has comments inside: edit it by hand in config.py")


def roads_info(ns: dict, stmts: dict) -> dict:
    """Which of the road options can be written by the GUI (plain literals or absent)."""
    ed = {}
    for n in ("INCLUDE", "WAY_INCLUDE", "WAY_EXCLUDE", "LINKS"):
        ed[n] = not (n in ns and (n not in stmts or not stmts[n].plain))
    return dict(editable=ed, include=sorted((ns.get("INCLUDE") or {}).items()) if isinstance(ns.get("INCLUDE"), dict) else [])


def links_info(ns: dict, stmts: dict) -> dict:
    """LINKS as lat/lon polylines for the map."""
    from pyproj import Transformer
    out = []
    lk = ns.get("LINKS") or {}
    try:
        tr = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
        for name, spec in (lk.items() if isinstance(lk, dict) else []):
            spec = spec if isinstance(spec, dict) else dict(points=spec)
            out.append(dict(name=name, pad=bool(spec.get("pad")), pts=[list(reversed(tr.transform(x, y))) for x, y in spec["points"]]))
    except Exception:           # noqa: BLE001
        pass
    return dict(editable=_plain(ns, stmts, "LINKS"), items=out)


def _plain(ns: dict, stmts: dict, name: str) -> bool:
    return not (name in ns and (name not in stmts or not stmts[name].plain))


def map_candidates(mid: str) -> dict:
    d = need_map(mid)
    src, ns = configio.load(d / "config.py")
    osm = d / "data/osm/osm.json"
    if not osm.exists():
        raise ConfigError("no data/osm/osm.json: download OSM first")
    net = None
    if (d / "network.json").exists():
        net = json.loads((d / "network.json").read_text(encoding="utf-8"))
    cc = ns.get("CANDIDATES") if isinstance(ns.get("CANDIDATES"), dict) else {}
    inc = ns.get("INCLUDE") if isinstance(ns.get("INCLUDE"), dict) else {}
    wi = ns.get("WAY_INCLUDE") if isinstance(ns.get("WAY_INCLUDE"), dict) else {}
    r = candidates.candidates(osm, ns["CRS"], ns["WINDOW"], inc, wi, ns.get("WAY_EXCLUDE") or (), net,
                              unnumbered=cc.get("unnumbered", True), skip=cc.get("skip", ()))
    r["editable"] = roads_info(ns, configio.scan(src))["editable"]
    return r


def edit_roads_cfg(cfg: Path, body: dict) -> dict:
    """Write one change of INCLUDE / WAY_INCLUDE / WAY_EXCLUDE (plain values only; code or commented values are refused)."""
    src, ns = configio.load(cfg)
    stmts = configio.scan(src)
    op = body.get("op")
    if op in ("include_ref", "remove_ref"):
        _need_plain(ns, stmts, "INCLUDE")
        inc = dict(ns.get("INCLUDE") or {})
        ref = str(body["ref"])
        if op == "include_ref":
            inc[ref] = (body.get("name") or ref).strip()
        elif ref in inc:
            del inc[ref]
        else:
            raise ConfigError(f"{ref} is not in INCLUDE")
        changes = {"INCLUDE": inc}
    elif op in ("include_ways", "remove_ways"):
        _need_plain(ns, stmts, "WAY_INCLUDE")
        wi = {k: list(v) for k, v in dict(ns.get("WAY_INCLUDE") or {}).items()}
        ids = [int(i) for i in body["ids"]]
        if op == "include_ways":
            name = (body.get("name") or "").strip() or "road"
            have = {it[0] if isinstance(it, (tuple, list)) else it for v in wi.values() for it in v}
            wi.setdefault(name, []).extend(i for i in ids if i not in have)
        else:
            for k in list(wi):
                wi[k] = [it for it in wi[k] if (it[0] if isinstance(it, (tuple, list)) else it) not in ids]
                if not wi[k]:
                    del wi[k]
        changes = {"WAY_INCLUDE": wi}
    elif op in ("exclude_way", "unexclude_way", "exclude_ways", "unexclude_ways"):
        _need_plain(ns, stmts, "WAY_EXCLUDE")
        ids = {int(i) for i in (body["ids"] if op.endswith("_ways") else [body["id"]])}
        if not ids:
            raise ConfigError("no segments given")
        old = ns.get("WAY_EXCLUDE")
        old = () if old is None else old                     # an empty set() stays a set
        cur = set(old) - ids if op.startswith("un") else set(old) | ids
        changes = {"WAY_EXCLUDE": set(cur) if isinstance(old, (set, frozenset)) else tuple(sorted(cur))}
    else:
        raise ConfigError("unknown op")
    return dict(saved=save_cfg(cfg, changes))


def edit_roads(mid: str, body: dict) -> dict:
    return edit_roads_cfg(need_map(mid) / "config.py", body)


def edit_links_cfg(cfg: Path, body: dict) -> dict:
    """LINKS: add or replace one link from lat/lon points ('set'), or delete it ('del')."""
    from pyproj import Transformer
    src, ns = configio.load(cfg)
    stmts = configio.scan(src)
    _need_plain(ns, stmts, "LINKS")
    lk = dict(ns.get("LINKS") or {})
    name = (body.get("name") or "").strip()
    if not name:
        raise ConfigError("give the link a name")
    if body.get("op") == "del":
        if name not in lk:
            raise ConfigError("no such link")
        del lk[name]
    else:
        pts = body.get("points") or []
        if len(pts) < 2:
            raise ConfigError("a link needs at least two points")
        tr = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
        xy = [tuple(round(v) for v in tr.transform(float(lon), float(lat))) for lat, lon in pts]
        lk[name] = dict(points=xy, pad=True) if body.get("pad") else xy
    return dict(saved=save_cfg(cfg, {"LINKS": lk}))


def edit_links(mid: str, body: dict) -> dict:
    return edit_links_cfg(need_map(mid) / "config.py", body)


# ------------------------------------------------------------------------------------------------ house styles
_HERE: dict = {}                                        # footprints file -> (date, lat, lon)


def _footprints(f: Path, crs: str | None):
    """(lat, lon) arrays of one point of each building of a download: OSM's buildings.json, or (with crs) the
    Catastro's, in map coordinates."""
    import numpy as np
    stamp = f.stat().st_mtime
    if _HERE.get(f, (None,))[0] != stamp:
        data = json.loads(f.read_text(encoding="utf-8"))
        if crs:
            from pyproj import Transformer
            xy = np.array([p["rings"][0][0] for p in data if p.get("rings")], float).reshape(-1, 2)
            lon, lat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(xy[:, 0], xy[:, 1])
        else:
            g = [e["geometry"][0] for e in data["elements"] if e.get("geometry")]
            lat, lon = np.array([q["lat"] for q in g]), np.array([q["lon"] for q in g])
        _HERE[f] = (stamp, np.asarray(lat), np.asarray(lon))
    return _HERE[f][1:]


def styles_here(ns: dict, d: Path) -> list[str]:
    """What "Automatic" would give in this map, the commonest first: by its buildings if they are downloaded, else by
    the area of the window."""
    import numpy as np
    try:
        lat = lon = np.zeros(0)
        cat = ns.get("BUILDINGS_SOURCE") == "catastro"
        f = d / "data" / ("catastro" if cat else "osm") / "buildings.json"
        if f.exists():
            lat, lon = _footprints(f, ns["CRS"] if cat else None)
        if not len(lat):
            from pyproj import Transformer
            w = ns["WINDOW"]
            x, y = np.meshgrid(w["x0"] + w["w"] * np.linspace(0, 1, 21), w["y0"] + w["h"] * np.linspace(0, 1, 21))
            lon, lat = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True).transform(x.ravel(), y.ravel())
        got, n = np.unique(building_regions.style_at(lat, lon), return_counts=True)
        order = np.argsort(-n)
        return [str(got[i]) for i in order if n[i] >= 0.02 * n.sum()]
    except Exception:           # noqa: BLE001  (no window, an unreadable download: no hint)
        return []


# ------------------------------------------------------------------------------------------- vegetation (phase 3)
def dem_median(d: Path) -> float | None:
    """Median altitude of the downloaded DEM (window + 1 km), or None."""
    f = d / "data" / "dem" / "mdt05.npy"
    if not f.exists():
        return None
    import numpy as np
    a = np.load(f, mmap_mode="r")
    step = max(1, int(max(a.shape) // 400))
    v = np.asarray(a[::step, ::step], float)
    v = v[np.isfinite(v) & (v > -100)]
    return float(np.median(v)) if v.size else None


def data_state(d: Path) -> dict:
    """Which downloads a map has (DEM, orthophoto blocks)."""
    return dict(has_dem=(d / "data/dem/mdt05.npy").exists(), has_widths=(d / "widths.json").exists(), has_ortho=_has_ortho(d))


def _has_ortho(d: Path) -> bool:
    """All the blocks fetch_ortho.py asks for (the window + 1 km) are there."""
    p = d / "data" / "pnoa"
    if not p.is_dir():
        return False
    try:
        ns = configio.load(d / "config.py")[1]
        w = ns["WINDOW"]
        nbx, nby = math.ceil(w["w"] / 1000), math.ceil(w["h"] / 1000)
    except Exception:           # noqa: BLE001  (a config without a plain WINDOW: any block counts)
        return any(p.glob("blk_*.jpg"))
    names = {f.name for f in p.glob("blk_*.jpg")}
    cut = shape.config_cut(ns)
    if cut is not None:                          # corridor with the horizon ring: only the blocks near the roads
        try:
            net = json.loads((d / "network.json").read_text(encoding="utf-8"))
            off = [net["window"]["x0"] - w["x0"], net["window"]["y0"] - w["y0"]]
            xy = [[x + off[0], y + off[1]] for s in net["strokes"] for x, y in s["pts"]]
            return bool(xy) and all(f"blk_{bx}_{by}.jpg" in names
                                    for bx, by, _, _ in shape.blocks(xy, w["w"], w["h"], shape.corridor_cfg(ns["CORRIDOR"]), cut))
        except (OSError, KeyError, ValueError):
            pass
    return all(f"blk_{bx}_{by}.jpg" in names for bx in range(-1, nbx + 1) for by in range(-1, nby + 1))


def preview_missing(d: Path) -> list[str]:
    """What trees.py --preview needs and the map does not have yet, each with the step that makes it."""
    st = data_state(d)
    out = []
    if not (d / "data/osm/osm.json").exists():
        out.append("OSM (Download OSM)")
    if not st["has_dem"]:
        out.append("the DEM (Download DEM)")
    if not (d / "network.json").exists():
        out.append("network.json (network.py)")
    if not st["has_ortho"]:
        out.append("the orthophoto (Download ortho)")
    return out


def crop_zones(ns: dict) -> tuple[list, str | None]:
    """CROP_ZONES in lat/lon for the map, and the reason if it cannot be read."""
    from pyproj import Transformer
    out = []
    try:
        tr = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
        for i, z in enumerate(ns.get("CROP_ZONES") or []):
            s = z.get("spacing")
            out.append(dict(i=i, name=z.get("name") or "", crop=z["crop"], angle=z.get("angle"),
                            spacing=list(s) if isinstance(s, (tuple, list)) else [s] if s else [],
                            ll=[list(reversed(tr.transform(x, y))) for x, y in z["poly"]]))
    except Exception as e:      # noqa: BLE001
        return [], f"CROP_ZONES could not be read: {e}"
    return out, None


def veg_info(ns: dict, stmts: dict, d: Path) -> dict:
    """Biome of the map, the proposed one, the zones (lat/lon) and whether tree_weights() rules."""
    from pyproj import Transformer
    lat = lon = None
    try:
        w = ns["WINDOW"]
        lon, lat = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True).transform(w["x0"] + w["w"] / 2, w["y0"] + w["h"] / 2)
    except Exception:           # noqa: BLE001
        pass
    med = dem_median(d)
    prop, why = biomes.propose(lat, lon, med) if lat is not None else (biomes.DEFAULT, "no window")
    zones, err = [], None
    try:
        tr = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
        for i, zn in enumerate(biomes.zones(ns)):
            zones.append(dict(i=i, name=zn.get("name") or "", species=zn.get("species"), weight=zn.get("weight", 1.0),
                              z=list(zn["z"]) if zn.get("z") else None, aspect=zn.get("aspect", 0.0), edge=zn.get("edge", 150.0),
                              ll=[list(reversed(tr.transform(x, y))) for x, y in zn.get("poly") or []]))
    except Exception as e:      # noqa: BLE001
        err = f"TREE_ZONES could not be read: {e}"
    own = ns.get("TREE_SPECIES") if isinstance(ns.get("TREE_SPECIES"), dict) else {}
    cz, cz_err = crop_zones(ns)
    cur_b = ns.get("TREE_BIOME")
    return dict(custom=biomes.is_custom(ns), biome=cur_b, effective=cur_b if cur_b in biomes.BIOMES else prop,
                proposed=prop, why=why, median_z=None if med is None else round(med), season=ns.get("SEASON", "autumn"),
                biomes=[dict(id=k, name=b["name"], source=b["source"], species=b["species"], suggest=b.get("suggest", {}),
                             riverside=riverside.names(k) if riverside.settings(ns.get("TREE_RIVERS", {})) else [])
                        for k, b in biomes.BIOMES.items()],
                species=list(dict.fromkeys(list(own) + list(biomes.SPECIES))), zones=zones, zones_error=err,
                zones_editable=_plain(ns, stmts, "TREE_ZONES"), crops=[*crops.NAMES, crops.NONE],
                crops_on=ns.get("CROPS") not in (None, False), crop_zones=cz, crop_zones_error=cz_err,
                crop_zones_editable=_plain(ns, stmts, "CROP_ZONES"))


def edit_zones_cfg(cfg: Path, body: dict) -> dict:
    """TREE_ZONES: add or replace a zone from lat/lon points ('set', i = index or None) or delete one ('del')."""
    from pyproj import Transformer
    src, ns = configio.load(cfg)
    stmts = configio.scan(src)
    _need_plain(ns, stmts, "TREE_ZONES")
    zs = [dict(z) for z in (ns.get("TREE_ZONES") or [])]
    i = body.get("i")
    if i is not None and not (0 <= int(i) < len(zs)):
        raise ConfigError("no such zone")
    if body.get("op") == "del":
        del zs[int(i)]
        return dict(saved=save_cfg(cfg, {"TREE_ZONES": zs}))
    pts = body.get("points") or []
    if len(pts) < 3:
        raise ConfigError("a zone needs at least three points")
    sp = (body.get("species") or "").strip()
    own = ns.get("TREE_SPECIES") if isinstance(ns.get("TREE_SPECIES"), dict) else {}
    if sp not in biomes.SPECIES and sp not in own:
        raise ConfigError(f"unknown species {sp!r}: use one of the list (or add it to TREE_SPECIES first)")
    tr = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
    zn = dict(name=(body.get("name") or "").strip() or sp, species=sp, weight=float(body.get("weight") or 1.0),
              poly=[tuple(round(v) for v in tr.transform(float(lon), float(lat))) for lat, lon in pts])
    lo, hi = body.get("zmin"), body.get("zmax")
    lo = None if lo in (None, "") else float(lo)
    hi = None if hi in (None, "") else float(hi)
    if lo is not None or hi is not None:
        zn["z"] = (lo, hi)
    a = float(body.get("aspect") or 0.0)
    if a:
        zn["aspect"] = a
    e = body.get("edge")
    if e not in (None, "") and float(e) != 150.0:
        zn["edge"] = float(e)
    if i is None:
        zs.append(zn)
    else:
        zs[int(i)] = zn
    return dict(saved=save_cfg(cfg, {"TREE_ZONES": zs}))


def edit_crop_zones_cfg(cfg: Path, body: dict) -> dict:
    """CROP_ZONES: add or replace a parcel from lat/lon points ('set', i = index or None) or delete one ('del')."""
    from pyproj import Transformer
    src, ns = configio.load(cfg)
    stmts = configio.scan(src)
    _need_plain(ns, stmts, "CROP_ZONES")
    zs = [dict(z) for z in (ns.get("CROP_ZONES") or [])]
    i = body.get("i")
    if i is not None and not (0 <= int(i) < len(zs)):
        raise ConfigError("no such parcel")
    if body.get("op") == "del":
        if i is None:
            raise ConfigError("no such parcel")
        del zs[int(i)]
        return dict(saved=save_cfg(cfg, {"CROP_ZONES": zs}))
    pts = body.get("points") or []
    if len(pts) < 3:
        raise ConfigError("a parcel needs at least three points")
    crop = body.get("crop")
    if crop not in (*crops.NAMES, crops.NONE):
        raise ConfigError(f"unknown crop {crop!r}")

    def num(v, what, lo, hi):
        try:
            v = float(str(v).replace(",", "."))
        except ValueError:
            raise ConfigError(f"{what}: not a number") from None
        if not lo <= v <= hi:
            raise ConfigError(f"{what}: between {lo} and {hi}")
        return v
    tr = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
    z = dict(name=(body.get("name") or "").strip() or crop, crop=crop,
             poly=[tuple(round(v) for v in tr.transform(float(lon), float(lat))) for lat, lon in pts])
    sp = [num(v, "spacing", 1, 30) for v in (body.get("spacing") or []) if v not in (None, "")]
    rows = crop in crops.TREES                       # the field crops and "none" have no rows
    if sp and rows:
        z["spacing"] = tuple((sp * 2)[:2])
    if body.get("angle") not in (None, "") and rows:
        z["angle"] = num(body["angle"], "angle", -180, 180)
    if i is None:
        zs.append(z)
    else:
        zs[int(i)] = z
    return dict(saved=save_cfg(cfg, {"CROP_ZONES": zs}))


def edit_crop_zones(mid: str, body: dict) -> dict:
    return edit_crop_zones_cfg(need_map(mid) / "config.py", body)


def edit_zones(mid: str, body: dict) -> dict:
    return edit_zones_cfg(need_map(mid) / "config.py", body)


def flip_layout(mid: str, lid: str) -> dict:
    """Reverse a start: free start -> look the other way along the road; timed stretch -> swap start and finish."""
    import numpy as np
    d = need_map(mid)
    cfg = d / "config.py"
    src, ns = configio.load(cfg)
    if not layouts_info(ns, configio.scan(src))["editable"]:
        raise ConfigError("LAYOUTS is code or has comments inside: edit it in config.py")
    old = dict(ns.get("LAYOUTS") or {})
    lay = old.get(lid)
    if not lay:
        raise ConfigError("no such layout")
    if lay.get("via") or lay.get("finish_toward"):
        raise ConfigError("this start has via / finish_toward: reverse it by hand in config.py")
    A = np.asarray(lay["utm"], float)
    if lay.get("finish"):
        new, _ = _snap_layout(d, ns, np.asarray(lay["finish"], float), A, lay.get("name", lid), lay.get("desc", ""))
    else:
        f = d / "network.json"
        if not f.exists():
            raise ConfigError("run network.py first (View route)")
        data = json.loads(f.read_text(encoding="utf-8"))
        ox, oy = data["window"]["x0"], data["window"]["y0"]
        strokes = [np.asarray(st["pts"]) + [ox, oy] for st in data["strokes"]]
        k, i = min(((k, int(np.argmin(np.hypot(p[:, 0] - A[0], p[:, 1] - A[1])))) for k, p in enumerate(strokes)),
                   key=lambda t: float(np.hypot(*(strokes[t[0]][t[1]] - A))))
        pa = strokes[k]

        def walk(step):
            j, run = i, 0.0
            while 0 <= j + step < len(pa) and run < 60:
                run += float(np.hypot(*(pa[j + step] - pa[j])))
                j += step
            return pa[j], run
        (fwd, rf), (back, rb) = walk(1), walk(-1)
        cur = np.asarray(lay["toward"], float)
        far = back if np.hypot(*(fwd - cur)) < np.hypot(*(back - cur)) else fwd
        if min(rf, rb) < 1:
            raise ConfigError("the start is at the end of the road: there is no other way to face")
        new = dict(lay, toward=(round(float(far[0])), round(float(far[1]))))
    old[lid] = dict(lay, **{k: v for k, v in new.items() if k in ("utm", "toward", "finish", "road")})
    return dict(saved=save_cfg(cfg, {"LAYOUTS": old}), layout=old[lid])


def map_shape(mid: str, body: dict) -> dict:
    """The real shape of the map (what the build generates) from network.json + CORRIDOR / HORIZON, without building.
    Without network.json (or with unsaved route points in body['route']) it is the approximation along the ROUTE."""
    import numpy as np
    from pyproj import Transformer
    d = need_map(mid)
    ns = configio.load(d / "config.py")[1]
    W, H, ox, oy = ns["WINDOW"]["w"], ns["WINDOW"]["h"], ns["WINDOW"]["x0"], ns["WINDOW"]["y0"]
    corridor = body["CORRIDOR"] if "CORRIDOR" in body else ns.get("CORRIDOR")
    horizon = body["HORIZON"] if "HORIZON" in body else ns.get("HORIZON")
    fwd = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
    inv = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
    f = d / "network.json"
    approx, xy = True, np.zeros((0, 2))
    if f.exists() and not body.get("route"):
        data = json.loads(f.read_text(encoding="utf-8"))
        nx, ny = data["window"]["x0"], data["window"]["y0"]
        if data["strokes"]:
            xy = np.vstack([np.asarray(s["pts"]) + [nx - ox, ny - oy] for s in data["strokes"]])
            approx = False
    if approx:
        if body.get("route"):
            pts = [fwd.transform(lon, lat) for lat, lon in body["route"]]
        else:
            pts = [tuple(p) for p in (ns.get("ROUTE") or {}).get("points", [])]
        if len(pts) > 1:
            xy = shape.sample_route(np.array(pts, float) - [ox, oy])
    r = shape.compute(xy, W, H, corridor if isinstance(corridor, dict) else None, horizon if isinstance(horizon, dict) else None,
                      shape.config_cut(ns, corridor, horizon))

    def ll(q):
        lon, lat = inv.transform(np.asarray(q)[..., 0] + ox, np.asarray(q)[..., 1] + oy)
        return [round(float(a), 5) for a in lat], [round(float(b), 5) for b in lon]

    def rect(b):
        x0, y0, x1, y1 = b
        la, lo = ll(np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], float))
        return [[a, o] for a, o in zip(la, lo)]
    out = dict(corridor=r["corridor"], approx=approx and len(xy) > 0, has_roads=len(xy) > 0, counts=r.get("counts", {}),
               window=rect(r["window"]), ring=rect(r["ring"]), horizon=rect(r["horizon"]) if "horizon" in r else None, cfg=r.get("cfg"),
               runs=[], wall=[])
    for lvl, by, b0, b1 in r["runs"]:
        out["runs"].append(dict(level=lvl, poly=rect((b0 * 1000, by * 1000, (b1 + 1) * 1000, (by + 1) * 1000))))
    for w in r["wall"]:
        la, lo = ll(w)
        out["wall"].append([[a, o] for a, o in zip(la, lo)])
    if r["corridor"]:
        c = r["counts"]
        out["note"] = (f"{c.get('detail', 0)} km² full detail, {c.get('mid', 0)} km² medium, {c.get('far', 0)} km² background (blocks of 1 km)"
                       + (f"; {c['cut']} km² of the window left to the distant mountains" if c.get("cut") else "")
                       + (" — approximate: straight line between ROUTE points, run network.py for the real one" if out["approx"] else "")
                       + ("" if len(xy) else " — no roads yet"))
    else:
        out["note"] = "area map: the window and 1 km around it are the generated terrain"
    return out


def save_map(mid: str, changes: dict) -> dict:
    d = need_map(mid)
    cfg = d / "config.py"
    src, ns = configio.load(cfg)
    stmts = configio.scan(src)
    final = {}
    for name, raw in changes.items():
        o = schema.option(name)
        if o.get("locked") and name not in ("WINDOW", "CRS"):
            raise ConfigError(f"{name} cannot be changed here")
        if name in ns and (name not in stmts or not stmts[name].plain):
            raise ConfigError(f"{name} is code or has comments inside: edit it in config.py")
        cur = ns.get(name, o["default"])
        new = schema.decode(o, raw, cur)
        if name in ns and (new == cur or repr(new) == repr(cur)):
            continue
        if name not in ns and (new == o["default"]):
            continue
        final[name] = new
    saved = save_cfg(cfg, final)
    return dict(saved=saved, backup=str(cfg.name + ".bak") if saved else None)


def new_map(body: dict) -> dict:
    mid, name = body.get("id", ""), body.get("name") or ""
    if not ID_RE.match(mid):
        raise ConfigError("the id can only have lower-case letters, digits and _")
    if (MAPS / mid / "config.py").exists() or (ROOT / "maps" / mid).exists():
        raise ConfigError(f"map {mid} already exists")
    win = body["window"]
    cmd = [sys.executable, str(TOOLS / "new_map.py"), mid, "--crs", win["crs"]]
    if name:
        cmd += ["--name", name]
    if win.get("country"):
        cmd += ["--country", win["country"]]
    if win["mode"] == "route":
        cmd += ["--route"] + [str(v) for p in body["points"] for v in p] + ["--margin", str(win.get("margin", 2))]
    else:
        from pyproj import Transformer
        inv = Transformer.from_crs(win["crs"], "EPSG:4326", always_xy=True)
        lon, lat = inv.transform(win["x0"] + win["w"] / 2, win["y0"] + win["h"] / 2)
        cmd += ["--center", str(lat), str(lon), "--size", str(win["w"] / 1000), str(win["h"] / 1000)]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    if r.returncode:
        raise ConfigError((r.stdout + r.stderr).strip() or "new_map.py failed")
    if win["mode"] == "area":      # new_map.py centres the window; use exactly the drawn one
        save_map(mid, {"WINDOW": dict(x0=win["x0"], y0=win["y0"], w=win["w"], h=win["h"]), "CRS": win["crs"]})
    else:                          # corridor map: the A→B points are the ROUTE (new_map.py only used them for the window)
        from pyproj import Transformer
        tr = Transformer.from_crs("EPSG:4326", win["crs"], always_xy=True)
        xy = [tr.transform(lon, lat) for lat, lon in body["points"]]
        save_cfg(need_map(mid) / "config.py", {"ROUTE": dict(points=[(round(x), round(y)) for x, y in xy], main_roads=True, exact=True)})
    return dict(id=mid, log=r.stdout.strip())


# ------------------------------------------------------------------------------------------------- jobs
class Job:
    def __init__(self, jid, title, cmd, cwd):
        self.id, self.title, self.lines, self.code = jid, title, [], None
        self.started = time.time()
        self.ended, self.stopped = None, False
        self.lock = threading.Lock()
        self.proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"),
                                     creationflags=0x4000 | 0x08000000 if os.name == "nt" else 0)      # BelowNormal, no window
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for raw in iter(self.proc.stdout.readline, b""):
            with self.lock:
                self.lines.append(raw.decode("utf-8", "replace").rstrip("\r\n"))
        code = self.proc.wait()
        with self.lock:
            self.lines.append(f"[exit code {code}]")
            self.ended, self.code = time.time(), code


JOBS: dict[str, Job] = {}
JOBS_LOCK = threading.Lock()
STEP_ACTS = ("fetch_osm", "fetch_dem", "network", "fetch_ortho", "generate")      # the steps of the bar that run a command


def failed_acts(mid: str) -> list[str]:
    """Steps whose last command of this server ended with an exit code other than 0 (a command that the user stopped does
    not count). Their files may be there, but half done: the step is not done until a run ends with 0."""
    last = {}
    for j in list(JOBS.values()):                                    # in the order they were started
        act, _, m = j.title.partition(" ")
        if act in STEP_ACTS and m == mid and j.code is not None and not j.stopped:
            last[act] = j.code
    return [a for a, c in last.items() if c != 0]

# The check of slopes and junctions (build_track.py --profiles), which the page starts after Network. It is the only job
# that does not count as a command running: it blocks nothing, and any command cancels it
CHECK = "profiles"
KINK_EXIT = 3                                   # build_track.KINK_EXIT: the check ran and the build would stop
NOT_CHECKED: dict[str, str] = {}                # map -> why its network has no result


def is_check(j: Job) -> bool:
    return j.title.split(" ")[0] == CHECK


def cancel_checks(mid: str | None = None) -> None:
    """Stops the checks this server started (of one map, or of all); a build from a terminal is not ours to stop."""
    for j in list(JOBS.values()):
        m = j.title.split(" ")[-1]
        if is_check(j) and j.code is None and mid in (None, m):
            stop_job(j.id)
            try:
                j.proc.wait(timeout=10)             # so that it holds no file of the map any more
            except subprocess.TimeoutExpired:
                pass
            NOT_CHECKED[m] = "another command cancelled the check"


def network_stamp(d: Path) -> list:
    """What a check was made from: a result for another network.json or widths.json is dropped."""
    out = []
    for name in ("network.json", "widths.json"):
        f = d / name
        out.append((f.stat().st_mtime_ns, f.stat().st_size) if f.exists() else None)
    return out


def start_check(mid: str) -> dict:
    d = need_map(mid)
    with JOBS_LOCK:
        if any(j.code is None and not is_check(j) for j in JOBS.values()):
            raise ConfigError("another command is still running")
        cancel_checks()
        NOT_CHECKED.pop(mid, None)
        if progress.state(d)["run"] == "running":                        # from a terminal: its step profiles does it
            why = "the map is being built, and the build checks it"
        elif not (d / "data/dem/mdt05.npy").exists():
            why = "download the elevation first"
        elif not (d / "network.json").exists():
            why = "there is no network yet"
        else:
            why = ""
        if why:
            NOT_CHECKED[mid] = why
            return {}
        stamp = network_stamp(d)
        jid = secrets.token_hex(4)
        s = PY_ACTIONS[CHECK]
        JOBS[jid] = Job(jid, f"{CHECK} {mid}", [sys.executable, "-u", str(ROOT / s[0]), *s[1:], "--map", mid], ROOT)
        JOBS[jid].stamp = stamp
    return dict(job=jid)


def check_state(d: Path, mid: str) -> tuple[dict | None, Job | None]:
    """(state of the check for map_issues, its job if it ran to the end)."""
    if mid in NOT_CHECKED:
        return dict(state="not_checked", text=NOT_CHECKED[mid]), None
    j = next((j for j in reversed(list(JOBS.values())) if j.title == f"{CHECK} {mid}"), None)
    if j is None or j.stopped or j.stamp != network_stamp(d):
        return None, None
    widths = (d / "widths.json").exists()
    if j.code is None:
        return dict(state="running"), None
    if j.code in (0, KINK_EXIT):
        return dict(state="errors" if j.code else "ok", widths=widths), j
    last = next((x for x in reversed(j.lines) if x.strip() and not x.startswith("[exit code")), "")
    return dict(state="failed", text=last.strip() or f"exit code {j.code}"), None


ROAD_KEYS = ("ROUTE", "INCLUDE", "WAY_INCLUDE", "LINKS", "SYNTH_ROADS")


def has_roads(mid: str) -> bool:
    ns = configio.load(need_map(mid) / "config.py")[1]
    return any(ns.get(k) for k in ROAD_KEYS)


def rebuild_cmd(mid: str, body: dict, dry: bool) -> list[str]:
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "rebuild.ps1"), mid]
    frm = body.get("from")
    if frm:
        if frm not in FROM_STEPS:
            raise ConfigError("bad step")
        cmd += ["-From", frm]
    if body.get("full"):
        cmd.append("-Full")
    if body.get("no_install"):
        cmd.append("-NoInstall")
    if dry:
        cmd.append("-DryRun")
    return cmd


def plan(mid: str, body: dict) -> dict:
    """What rebuild.ps1 would run with these options (-DryRun), and its warnings."""
    need_map(mid)
    r = subprocess.run(rebuild_cmd(mid, body, True), cwd=ROOT, capture_output=True, timeout=120,
                       creationflags=0x08000000 if os.name == "nt" else 0, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    lines = (r.stdout + r.stderr).decode("utf-8", "replace").splitlines()
    steps = next((x[7:].split("  (")[0].split("  +")[0] for x in lines if x.startswith("Steps: ")), "")
    stop = next((x[14:] for x in lines if x.startswith("Cannot build: ")), "")      # rebuild.ps1 would not start
    return dict(steps=[s.strip() for s in steps.split("->") if s.strip()], lines=lines, ok=r.returncode == 0, stop=stop,
                help=STEP_HELP, missing=missing_data(mid))


def missing_data(mid: str) -> list[dict]:
    """Downloads the config needs and are not on disk, with the step that makes each one: the page warns when the
    chain does not run it. Nothing for invented data (tools/synth_map.py): no chain downloads them."""
    d = need_map(mid)
    ns = configio.load(d / "config.py")[1]
    try:
        source = str(json.loads((d / "data/dem/mdt05_meta.json").read_text(encoding="utf-8")).get("source"))
    except (OSError, ValueError):
        source = ""
    if "synth_map.py" in source:
        return []
    need = [(ns.get("HORIZON") is not None, "horizon", "data/dem/horizon.npy", "the distant mountains (HORIZON)"),
            (ns.get("BUILDINGS_SOURCE") == "catastro", "buildings", "data/catastro/buildings.json", "the cadastre buildings")]
    return [dict(step=step, what=what) for used, step, file, what in need if used and not (d / file).exists()]


def jobs_running() -> dict:
    return dict(jobs=[dict(job=j.id, title=j.title, action=j.title.split(" ")[0], map=j.title.split(" ")[-1])
                      for j in JOBS.values() if j.code is None and not is_check(j)])


def map_progress(mid: str) -> dict:
    d = need_map(mid)
    job = next((j for j in reversed(list(JOBS.values())) if j.title == f"generate {mid}"), None)
    live = job is not None and job.code is None
    st = progress.state(d, since=job.started if live else None, starting=live)
    return dict(st, **progress.layers(d, st), job=job.id if live else None)


def map_scene(mid: str, body: dict) -> dict:
    d = need_map(mid)
    return progress.scene(d, configio.load(d / "config.py")[1], [str(w) for w in body.get("want", [])])


def map_widths(mid: str) -> dict:
    d = need_map(mid)
    src, ns = configio.load(d / "config.py")
    return widths_view.info(d, ns, configio.scan(src))


def map_relief(mid: str) -> dict:
    d = need_map(mid)
    return relief.make(d, configio.load(d / "config.py")[1])


def map_previews(mid: str) -> dict:
    d = need_map(mid)
    return previews.listing(d, configio.load(d / "config.py")[1])


def start_job(mid: str, body: dict) -> dict:
    need_map(mid)
    action = body.get("action")
    if action == CHECK:
        return start_check(mid)
    with JOBS_LOCK:
        if any(j.code is None and not is_check(j) for j in JOBS.values()):
            raise ConfigError("another command is still running")
        if action == "trees_preview" and (miss := preview_missing(need_map(mid))):
            raise ConfigError("the species preview needs " + ", ".join(miss) + ": run those first (buttons below the map)")
        if action in PY_ACTIONS:
            s = PY_ACTIONS[action]
            cmd = [sys.executable, "-u", str(ROOT / s[0]), *s[1:], "--map", mid]
        elif action in ("dryrun", "generate"):
            cmd = rebuild_cmd(mid, body, action == "dryrun")
        else:
            raise ConfigError("unknown action")
        cancel_checks()
        # a new Network brings its own check, a build checks by itself and a new elevation makes the note out of date
        if action in ("network", "generate", "fetch_dem"):
            NOT_CHECKED.pop(mid, None)
        jid = secrets.token_hex(4)
        title = f"{action} {mid}"
        JOBS[jid] = Job(jid, title, cmd, ROOT)
        if action in ("network", "check", "dryrun", "generate") and not has_roads(mid):
            JOBS[jid].lines.append("WARNING: this config selects no roads (ROUTE, INCLUDE, WAY_INCLUDE, LINKS and SYNTH_ROADS are "
                                   "all empty): network.py will stop. Add them in the form (INCLUDE / ROUTE).")
        if action in ("check", "dryrun", "generate") and not configio.load(need_map(mid) / "config.py")[1].get("LAYOUTS"):
            JOBS[jid].lines.append("WARNING: LAYOUTS is empty: the build will not start (the track would have no models.ini, "
                                   "data/ or ui/). Define a start (LAYOUTS in the form; for a corridor map, «Create A→B layout»).")
        if action == "network" and (need_map(mid) / "network.json").exists():
            JOBS[jid].lines.append("NOTE: network.py rewrites network.json (hand edits are lost). If the roads change, widths, terrain and "
                                   "build must be redone too (rebuild.ps1 -Full); nothing else is cached by network.py.")
        JOBS[jid].lines.append("> " + " ".join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd)))
    return dict(job=jid)


def job_state(jid: str, since: int) -> dict:
    j = JOBS.get(jid)
    if not j:
        raise ConfigError("no such job")
    with j.lock:
        out = dict(lines=j.lines[since:], next=len(j.lines), running=j.code is None, code=j.code, title=j.title)
    at = [(i, p) for i, ln in enumerate(out["lines"]) if (p := progress.position(ln))]
    out["pos"] = []
    try:                                     # the lines that name a point can be clicked
        if at:
            ll = to_latlon(configio.load(need_map(j.title.split(" ")[-1]) / "config.py")[1], [p for _, p in at])
            out["pos"] = [[i, *q] for (i, _), q in zip(at, ll)]
    except Exception:           # noqa: BLE001
        pass
    return out


def to_latlon(ns: dict, pts: list) -> list[list[float]]:
    from pyproj import Transformer
    if not pts:
        return []
    inv = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
    lon, lat = inv.transform([p[0] for p in pts], [p[1] for p in pts])
    return [[round(a, 6), round(b, 6)] for a, b in zip(lat, lon)]


DATA_WARNS = ("fetch_dem", "fetch_ortho")      # their warnings go on the map; that they failed is said where they were started


def map_issues(mid: str) -> dict:
    """What went wrong, placed on the map. Two sources, each replaced only by its own next result: the last build (its
    log, so it also follows a build from a terminal and survives a restart of this server) and the last Network, Check
    and check of slopes and junctions started here (kept in memory)."""
    d = need_map(mid)
    ns = configio.load(d / "config.py")[1]
    net = d / "network.json"
    roads = {s["ref"] for s in json.loads(net.read_text(encoding="utf-8"))["strokes"] if s["ref"]} if net.exists() else set()
    sources = []
    if f := progress.verdict_log(d):
        sources.append(("build", f.read_text(encoding="utf-8", errors="replace").splitlines(), f.stat().st_mtime))
    for act in ("network", "check", *DATA_WARNS):
        done = [j for j in list(JOBS.values()) if j.title == f"{act} {mid}" and j.code is not None and not j.stopped]
        if done:
            sources.append((act, list(done[-1].lines), done[-1].ended))
    check, job = check_state(d, mid)
    if job:
        sources.append((CHECK, list(job.lines), job.ended))
    stale = network_stale(d, ns)
    marks, failed, seen = [], [], set()
    for source, lines, when in sorted(sources, key=lambda s: -s[2]):
        # the network made again, or its road options changed, after that run (not before: a failed Network leaves it stale)
        old = (net.exists() and net.stat().st_mtime > when + 1) or (stale and (d / "config.py").stat().st_mtime > when + 1)
        items = progress.issues(lines, roads, "" if source == "build" else source)
        found, nopos = progress.marks(items)
        if source == CHECK:                                              # its notice is that of `check`, not of `failed`
            steps = [i for i in items if i["level"] == "error" and i.get("v") and i["x"] is not None]
            if steps:                                                    # the report lists the worst first
                check.update(places=len(progress.marks(steps)[0]), v=steps[0]["v"], road=(steps[0]["roads"] or [""])[0],
                             joins=steps[0].get("joins"), ll=to_latlon(ns, [(steps[0]["x"], steps[0]["y"])])[0],
                             old=bool(stale and (d / "config.py").stat().st_mtime > when + 1))
        errors = 0
        for m in found:
            key = (m["level"], m["x"], m["y"], tuple(i["text"] for i in m["lines"]))
            if key in seen:                  # the same line from a newer run
                continue
            seen.add(key)
            errors += m["level"] == "error"
            slim = lambda items: [dict(text=i["text"], why=i["why"], step=i["step"]) for i in items]      # noqa: E731
            marks.append(dict(level=m["level"], x=m["x"], y=m["y"], lines=slim(m["lines"]), related=slim(m["related"]),
                              near=m["near"], source=source, old=old))
        if (errors or nopos) and source != CHECK and source not in DATA_WARNS:
            failed.append(dict(source=source, old=old, errors=errors,
                               nopos=[dict(text=i["text"], step=i["step"]) for i in nopos]))
    for m, ll in zip(marks, to_latlon(ns, [(m.pop("x"), m.pop("y")) for m in marks])):
        m["ll"] = ll
    return dict(marks=marks, failed=failed, check=check)


def stop_job(jid: str) -> dict:
    j = JOBS.get(jid)
    if j and j.code is None:
        j.stopped = True                     # its output says nothing about the map
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(j.proc.pid), "/T", "/F"], capture_output=True)
        else:
            j.proc.kill()
    return {}


# requests that write config.py, widths.json or data/: refused while the map is being built (rebuild.ps1 reads the
# config again at each step, so a change in the middle would give a build that matches neither)
WRITES = {"barriers", "save", "window", "route", "layout", "layout_del", "layout_flip", "roads", "links", "zones", "crop_zones", "widths", "loop_save", "delete", "cover"}


def refuse_while_building(mid: str) -> None:
    """Also a build started from a terminal or from another GUI (its log is held open)."""
    mine = any(j.code is None and j.title == f"generate {mid}" for j in list(JOBS.values()))
    if mine or progress.state(need_map(mid))["run"] == "running":
        raise ConfigError(f"{mid} is being built: nothing can be saved until the build ends (or you press Stop)")


# ------------------------------------------------------------------------------------------------- HTTP
MAX_BODY = 40 * 1024 * 1024        # the biggest is a photo of 25 MB in base64


class Handler(BaseHTTPRequestHandler):
    server_version = "AssettoMapperGUI"

    def log_message(self, *a):          # quiet
        pass

    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _host_ok(self):
        h = (self.headers.get("Host") or "").split(":")[0]
        return h in ("127.0.0.1", "localhost")

    def _route(self, method):
        if not self._host_ok():
            return self._send(403, b"bad host", "text/plain")
        u = urlparse(self.path)
        p = u.path
        if method == "GET" and p == "/":
            html = (HERE / "static" / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if method == "GET" and p.startswith("/static/"):
            f = (HERE / "static" / p[8:]).resolve()
            if HERE / "static" not in f.parents or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            ct = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
                  ".ico": "image/x-icon"}.get(f.suffix, "application/octet-stream")
            return self._send(200, f.read_bytes(), ct)
        tok = self.headers.get("X-GUI-Token") or parse_qs(u.query).get("tok", [""])[0]      # <img> cannot send headers
        if not p.startswith("/api/") or not secrets.compare_digest(tok, TOKEN):
            return self._send(403, b"forbidden", "text/plain")
        body = {}
        if method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._json(dict(error=f"request too large (limit {MAX_BODY >> 20} MB)"), 413)
            body = json.loads(self.rfile.read(n) or b"{}")
        parts = p.strip("/").split("/")[1:]
        try:
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] in WRITES:
                refuse_while_building(parts[1])
            if method == "GET" and parts == ["maps"]:
                return self._json(dict(maps=list_maps(), workspace=str(WORKSPACE), notices=countries.problems()))
            if method == "GET" and len(parts) == 2 and parts[0] == "map":
                return self._json(map_payload(parts[1]))
            if method == "GET" and len(parts) == 4 and parts[0] == "map" and parts[2] == "img":
                d = need_map(parts[1])
                if parts[3] not in IMAGES or not (d / "out" / parts[3]).exists():
                    return self._send(404, b"no image", "text/plain")
                return self._send(200, (d / "out" / parts[3]).read_bytes(), "image/png")
            if method == "GET" and len(parts) == 3 and parts[0] == "map" and parts[2] == "cover":
                f = need_map(parts[1]) / "covers" / cover.MAP_COVER
                if not f.is_file():
                    return self._send(404, b"no cover", "text/plain")
                return self._send(200, f.read_bytes(), "image/jpeg")
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "cover":
                return self._json(save_cover(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "window":
                return self._json(save_window(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "layout":
                return self._json(set_default_layout(parts[1], body["default"]) if "default" in body else
                                  add_layout(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "open":
                return self._json(open_folder(parts[1]))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "delete":
                return self._json(delete_map(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "loop":
                return self._json(loop_preview(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "loop_save":
                return self._json(loop_save(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "layout_del":
                return self._json(delete_layout(parts[1], body["id"]))
            if method == "GET" and len(parts) == 3 and parts[0] == "map" and parts[2] == "candidates":
                return self._json(map_candidates(parts[1]))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "roads":
                return self._json(edit_roads(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "links":
                return self._json(edit_links(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "zones":
                return self._json(edit_zones(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "crop_zones":
                return self._json(edit_crop_zones(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "layout_flip":
                return self._json(flip_layout(parts[1], body["id"]))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "shape":
                return self._json(map_shape(parts[1], body))
            if method == "GET" and len(parts) == 3 and parts[0] == "map" and parts[2] == "issues":
                return self._json(map_issues(parts[1]))
            if method == "GET" and len(parts) == 3 and parts[0] == "map" and parts[2] == "network":
                return self._json(network_lines(parts[1]))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "route":
                return self._json(save_route(parts[1], body))
            if method == "GET" and parts == ["jobs"]:
                return self._json(jobs_running())
            if method == "GET" and len(parts) == 3 and parts[0] == "map" and parts[2] == "widths":
                return self._json(map_widths(parts[1]))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "widths":
                return self._json(widths_view.edit(need_map(parts[1]), body, save_cfg))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "signs":
                return self._json(signs_view.info(need_map(parts[1]), parts[1], body))
            if method == "GET" and len(parts) == 3 and parts[0] == "map" and parts[2] == "barriers":
                return self._json(barriers_view.info(need_map(parts[1]), parts[1]))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "barriers":
                return self._json(barriers_view.edit(need_map(parts[1]), body, save_cfg))
            if method == "GET" and len(parts) == 3 and parts[0] == "map" and parts[2] == "relief":
                return self._json(map_relief(parts[1]))
            if method == "GET" and len(parts) == 3 and parts[0] == "map" and parts[2] == "previews":
                return self._json(map_previews(parts[1]))
            if method == "GET" and len(parts) in (4, 5) and parts[0] == "map" and parts[2] == "file":
                f = previews.file_path(need_map(parts[1]), parts[3:])
                if f is None:
                    return self._send(404, b"no such file", "text/plain")
                return self._send(200, f.read_bytes(), "image/png" if f.suffix == ".png" else "text/plain; charset=utf-8")
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "plan":
                return self._json(plan(parts[1], body))
            if method == "GET" and len(parts) == 3 and parts[0] == "map" and parts[2] == "progress":
                return self._json(map_progress(parts[1]))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "scene":
                return self._json(map_scene(parts[1], body))
            if method == "GET" and len(parts) == 2 and parts[0] == "job":
                return self._json(job_state(parts[1], int(parse_qs(u.query).get("since", ["0"])[0])))
            if method == "POST" and parts == ["window"]:
                return self._json(propose_window(body))
            if method == "POST" and parts == ["new"]:
                return self._json(new_map(body))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "save":
                return self._json(save_map(parts[1], body.get("changes", {})))
            if method == "POST" and len(parts) == 3 and parts[0] == "map" and parts[2] == "run":
                return self._json(start_job(parts[1], body))
            if method == "POST" and len(parts) == 3 and parts[0] == "job" and parts[2] == "stop":
                return self._json(stop_job(parts[1]))
            return self._json(dict(error="unknown request"), 404)
        except (ConfigError, KeyError, ValueError, TypeError) as e:
            return self._json(dict(error=str(e) or type(e).__name__), 400)
        except Exception as e:          # noqa: BLE001
            return self._json(dict(error=f"{type(e).__name__}: {e}"), 500)

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")


def main():
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8765
    url = f"http://127.0.0.1:{port}/"
    # Windows lets a second server take a port in use: the one already there is opened instead
    with socket.socket() as probe:
        probe.settimeout(0.5)
        busy = probe.connect_ex(("127.0.0.1", port)) == 0
    if busy:
        print(f"Something is already running at {url} (a GUI started before?): opening it. Close its window to start "
              "another one, or use -Port.", flush=True)
        if "--no-browser" not in sys.argv:
            webbrowser.open(url)
        return
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"AssettoMapper GUI at {url}  (workspace {WORKSPACE})  — Ctrl+C to stop", flush=True)
    if "--no-browser" not in sys.argv:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for j in JOBS.values():
            if j.code is None:
                stop_job(j.id)


if __name__ == "__main__":
    main()
