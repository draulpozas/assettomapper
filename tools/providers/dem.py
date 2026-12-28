"""Elevation (DEM) sources: one function per type of service. The services themselves (address, layer, CRS, credit...) are
in sources.elevation of countries/<ISO>/country.json (fields: countries/README.md), and DEM_SOURCE in config.py names one
(default "ign") or is a dict with its fields.

Types:
  wcs, wms      GeoTIFF of the bare ground, asked by tiles in the CRS of the service; if its grid is not that of the map,
                resampled with a cubic spline
  swisstopo     the STAC catalogue of swissALTI3D (1 km tiles of 2 m, cache in data/dem/swissalti3d)
  terrarium, cog   the models of the whole world of countries/_world, read in pieces (worlddem.py)
Where the source has no data:
  sea           rule that tells the sea: "nodata", "zero" or "zero or less" (water()). The sea becomes a generated floor
                (SEA_DEPTH in the config: depth at the coast, slope and maximum)
  fallback      another source fills it, blended over 200 m; leaves data/dem/swiss_mask.npy (True = the first source has
                data) for the orthophoto by zone (ORTHO with where="swiss"). In the types terrarium and cog, one after another,
                each moved to the height of the one before (worlddem.chain())
  neither       the neighbour
DEM_SOURCE = "auto": the source of each country on its side of the border, blended along it, and where one has no data, the
other (union(), join(); who serves each cell is in sources_union.py).

fetch(src, x0, y0, x1, y1) -> (grid, sea, label): float32 grid of the box (map CRS) at RES m with row 0 = north; sea =
bool mask or None; label = text stored as "source" in mdt05_meta.json. src: a source of countries.source("elevation", ...).
"""
import io
import json
import time
import urllib.request

import numpy as np
import tifffile

import countries
import mapcfg as _M
from providers import request, worlddem

RES = 5.0
# sea floor where the DEM has no data: depth (m) at the coast, descent per m of distance, maximum
SEA_DEPTH = getattr(_M.C, "SEA_DEPTH", dict(coast=1.0, slope=0.04, max=40.0))


def get(url):
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AssettoMapper-terrain-tool/0.1"})
            data = urllib.request.urlopen(req, timeout=180).read()
            return tifffile.imread(io.BytesIO(data)).astype(np.float32)
        except Exception as e:
            print(f"  retry: {e}", flush=True); time.sleep(5 * (attempt + 1))
    raise SystemExit("could not download the DEM")


def mosaic(src, x0, y0, x1, y1, crs=None):
    """The box, in the CRS of the service and aligned to its grid, asked by tiles: grid at its resolution (row 0 = north),
    NaN = no data. crs: that of request.place(); by default, that of the map."""
    res, crs = src["res"], crs or _M.CRS
    url = (request.coverage(src, crs) if src["type"] == "wcs" else
           request.getmap(src, crs, "image/geotiff", ("{w}", "{h}")))
    out = np.full((int(round((y1 - y0) / res)), int(round((x1 - x0) / res))), np.nan, np.float32)
    for ty in np.arange(y0, y1, src["tile"]):
        for tx in np.arange(x0, x1, src["tile"]):
            tx1, ty1 = min(tx + src["tile"], x1), min(ty + src["tile"], y1)
            a = get(url.format(x0=tx, x1=tx1, y0=ty, y1=ty1, w=int(round((tx1 - tx) / res)), h=int(round((ty1 - ty) / res))))
            r0, c0 = int(round((y1 - ty1) / res)), int(round((tx - x0) / res))
            a = a[:out.shape[0] - r0, :out.shape[1] - c0]
            out[r0:r0 + a.shape[0], c0:c0 + a.shape[1]] = a
            print(f"  {tx:.0f},{ty:.0f}: {a.shape}", flush=True)
    out[~(out > -100)] = np.nan
    return out


def neighbour(out):
    """The grid with its NaN filled with the nearest pixel that has data."""
    from scipy.ndimage import distance_transform_edt
    bad = np.isnan(out)
    if not bad.any() or bad.all():
        return out
    return out[tuple(distance_transform_edt(bad, return_distances=False, return_indices=True))]


def _filled(out):
    if np.isnan(out).any():
        print(f"  {np.isnan(out).sum()} pixels without data: filled with the neighbour")
    return neighbour(out)


# a shore pixel (land touching the water) higher than SHORE_MAX m, with no lower one within SHORE_REACH m, is not a coast
SHORE_MAX, SHORE_REACH = 20.0, 100.0


def coast(h, water, res=RES):
    """The part of the mask `water` that is sea. A service gives the same value at sea and outside its country (0.0, or no
    data). At a coast the land next to those pixels is low (about 1 m; only single pixels on cliffs are higher); at a land
    border it is as high as the terrain. A pixel is sea if its nearest shore is a coast and its area reaches the edge of
    the grid (a 0 m patch inland stays land)."""
    from scipy.ndimage import binary_dilation, distance_transform_edt, label
    if not water.any():
        return water
    water = water.copy()
    shore = ~water & binary_dilation(water)
    if shore.any():
        border = shore
        low = shore & (h <= SHORE_MAX)
        if low.any():
            border = shore & (distance_transform_edt(~low) * res > SHORE_REACH)
        if border.any():                                # drop the pixels whose nearest shore is a land border
            idx = distance_transform_edt(~shore, return_distances=False, return_indices=True)
            water &= ~border[tuple(idx)]
    lab, _ = label(water)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    return np.isin(lab, edge[edge > 0])


def open_sea(water):
    """The part of the mask `water` that is sea where the source has the whole world: no country ends there, so all of it that
    reaches the edge of the grid is, at the foot of a cliff too."""
    from scipy.ndimage import label
    lab, _ = label(water)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    return np.isin(lab, edge[edge > 0])


def void(raw, rule):
    """Pixels where a source with that rule for the sea has no height: at sea, outside its country, or missing."""
    if rule == "zero":
        return np.isnan(raw) | (raw == 0.0)
    return ~(raw > 0) if rule == "zero or less" else np.isnan(raw)


def water(out, rule, res=RES):
    """The grid of a service with NaN only at sea, by its rule (field sea); the other pixels without data take the height of
    the neighbour.
      nodata         every pixel without data is sea (TINITALY)
      zero           the 0.0 pixels, where there is a coast (the IGN, that gives 0.0 at sea and outside Spain)
      zero or less   the pixels at 0 or below and those without data, where there is a coast (a service with a flat strip
                     of sea along the shore and nothing further out, as the French one)"""
    if rule == "nodata":
        return out
    if rule == "zero":
        out = _filled(out)
        sea = coast(out, out == 0.0, res)
    else:
        sea = coast(out, ~(out > 0), res)
        out = _filled(out)
    out[sea] = np.nan
    return out


def grid(src, x0, y0, x1, y1, step=RES, voids=False):
    """A WCS or WMS source over the box (map CRS), at step m with centres at x0 + step / 2... (row 0 = north). NaN = sea (by its
    rule) or, for a source without a rule, no data. voids: NaN wherever void() says, without telling the sea apart. One of the
    world comes with its fallbacks, and its NaN are always as with voids."""
    if src["type"] in worlddem.TYPES:
        out, parts = worlddem.chain(src, _M.CRS, x0, y0, x1, y1, step)
        PARTS.extend(parts)
        return out
    src, ask = request.place(src, _M.CRS, (x0 + x1) / 2, (y0 + y1) / 2)
    rule, crs, r = src["sea"], request.crs_of(src, ask), src["res"]
    if r == step and request.same_grid(_M.CRS, crs, x0, y0):
        out = mosaic(src, x0, y0, x1, y1, ask)
        if voids:
            out[void(out, rule)] = np.nan
            return out
        return water(out, rule, r) if rule else out
    from scipy.ndimage import map_coordinates
    tr = request.transformer(_M.CRS, crs)
    cx, cy = [np.array(v) for v in tr.transform([x0, x1, x0, x1], [y0, y0, y1, y1])]
    # box in the CRS of the service, aligned to its grid, with a margin of 3 pixels for the spline
    ex0, ey0 = np.floor(cx.min() / r) * r - 3 * r, np.floor(cy.min() / r) * r - 3 * r
    ex1, ey1 = np.ceil(cx.max() / r) * r + 3 * r, np.ceil(cy.max() / r) * r + 3 * r
    raw = mosaic(src, ex0, ey0, ex1, ey1, ask)
    if voids:
        raw[void(raw, rule)] = np.nan
    elif rule:
        raw = water(raw, rule, r)
    gap = np.isnan(raw)
    nx, ny = int((x1 - x0) / step), int((y1 - y0) / step)
    gx = x0 + step / 2 + np.arange(nx) * step
    gy = y1 - step / 2 - np.arange(ny) * step
    X, Y = np.meshgrid(gx, gy)
    sx, sy = tr.transform(X.ravel(), Y.ravel())
    col = (np.asarray(sx) - (ex0 + r / 2)) / r         # centre of pixel (0, 0) of the source = (ex0 + r / 2, ey1 - r / 2)
    row = ((ey1 - r / 2) - np.asarray(sy)) / r
    # filled with the neighbour only for the spline: the gaps are opened again afterwards
    out = map_coordinates(neighbour(raw), [row, col], order=3, mode="nearest").reshape(ny, nx).astype(np.float32)
    seam = map_coordinates(gap.astype(np.float32), [row, col], order=1, mode="nearest").reshape(ny, nx) > 0.5
    out[seam] = np.nan
    return out


def swisstopo(src, x0, y0, x1, y1):
    """swissALTI3D by swisstopo (2 m, bare ground, LV95 EPSG:2056, OGD open data) of the box (map CRS), in 1 km
    tiles from the STAC catalogue src["url"] (the newest version of each; saved in data/dem/swissalti3d so the download is not
    repeated) -> 5 m grid (row 0 = north); NaN outside Switzerland, None if it has nothing there."""
    from pyproj import Transformer
    from scipy.ndimage import gaussian_filter, map_coordinates
    to_ll = Transformer.from_crs(_M.CRS, "EPSG:4326", always_xy=True)
    lon, lat = to_ll.transform([x0, x1, x0, x1], [y0, y0, y1, y1])
    url = f"{src['url']}?bbox={min(lon):.5f},{min(lat):.5f},{max(lon):.5f},{max(lat):.5f}&limit=100"
    best = {}
    while url:
        req = urllib.request.Request(url, headers={"User-Agent": "AssettoMapper-terrain-tool/0.1"})
        d = json.loads(urllib.request.urlopen(req, timeout=120).read())
        for f in d["features"]:
            _, year, tile = f["id"].split("_")
            href = next((a["href"] for k, a in f["assets"].items() if k.endswith("_2_2056_5728.tif")), None)
            if href and (tile not in best or year > best[tile][0]):
                best[tile] = (year, href)
        url = next((l["href"] for l in d.get("links", []) if l.get("rel") == "next"), None)
    print(f"  swissALTI3D: {len(best)} tiles of 1 km", flush=True)
    cache = _M.DEM / "swissalti3d"
    cache.mkdir(parents=True, exist_ok=True)
    ex = [int(t.split("-")[0]) for t in best]; ny_ = [int(t.split("-")[1]) for t in best]
    if not best:
        return None
    E0, E1, N0, N1 = min(ex) * 1000, (max(ex) + 1) * 1000, min(ny_) * 1000, (max(ny_) + 1) * 1000
    mos = np.full(((N1 - N0) // 2, (E1 - E0) // 2), np.nan, np.float32)     # 2 m, row 0 = north
    for i, (tile, (year, href)) in enumerate(sorted(best.items())):
        f = cache / href.rsplit("/", 1)[1]
        if not f.exists():
            for attempt in range(5):
                try:
                    req = urllib.request.Request(href, headers={"User-Agent": "AssettoMapper-terrain-tool/0.1"})
                    f.write_bytes(urllib.request.urlopen(req, timeout=180).read())
                    break
                except Exception as e:
                    print(f"  retry {tile}: {e}", flush=True); time.sleep(5 * (attempt + 1))
        a = tifffile.imread(f).astype(np.float32)
        a[~(a > -100)] = np.nan
        e, n = (int(v) * 1000 for v in tile.split("-"))          # SW corner of the tile (km LV95)
        r0, c0 = (N1 - (n + 1000)) // 2, (e - E0) // 2
        mos[r0:r0 + a.shape[0], c0:c0 + a.shape[1]] = a[:500, :500]
        if i % 20 == 0:
            print(f"  swissALTI3D {i + 1}/{len(best)}", flush=True)
    valid = np.isfinite(mos)
    # from 2 m to 5 m: smoothing before sampling (without mixing in the gaps)
    num = gaussian_filter(np.where(valid, mos, 0), 1.0); den = gaussian_filter(valid.astype(np.float32), 1.0)
    sm = np.where(den > 0.5, num / np.maximum(den, 1e-6), np.nan)
    nx, ny = int((x1 - x0) / RES), int((y1 - y0) / RES)
    gx = x0 + RES / 2 + np.arange(nx) * RES
    gy = y1 - RES / 2 - np.arange(ny) * RES
    X, Y = np.meshgrid(gx, gy)
    sx, sy = Transformer.from_crs(_M.CRS, "EPSG:2056", always_xy=True).transform(X.ravel(), Y.ravel())
    col = (np.asarray(sx) - (E0 + 1)) / 2; row = ((N1 - 1) - np.asarray(sy)) / 2
    out = map_coordinates(np.nan_to_num(sm), [row, col], order=1, mode="nearest").astype(np.float32)
    # a point next to a gap has no height: part of it would come from the pixels without data
    out[map_coordinates(np.isnan(sm).astype(np.float32), [row, col], order=1, mode="constant", cval=1) > 1e-6] = np.nan
    return out.reshape(ny, nx)


def _own(src, x0, y0, x1, y1, **kw):
    """What the source itself has in the box (NaN = nothing), without its fallback (one of the world, with it); None if it has no
    tile there."""
    return swisstopo(src, x0, y0, x1, y1) if src["type"] == "swisstopo" else grid(src, x0, y0, x1, y1, **kw)


def blended(src, x0, y0, x1, y1, feather=200.0):
    """The source where it has data and its fallback elsewhere, blended over a strip of `feather` m inside the first."""
    from scipy.ndimage import distance_transform_edt
    first = _own(src, x0, y0, x1, y1)
    second = _own(countries.source("elevation", src["fallback"]), x0, y0, x1, y1)
    if first is None:
        return second
    ok = np.isfinite(first)
    _M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(_M.DEM / "swiss_mask.npy", ok[::-1].copy())        # same grid as mdt05.npy (row 0 = south): orthophoto
    w = np.clip(distance_transform_edt(ok) * RES / feather, 0, 1)
    out = np.where(ok, first, second)
    both = ok & np.isfinite(second)
    out[both] = (w * first + (1 - w) * second)[both]
    print(f"  {ok.mean() * 100:.0f} % of the box from the source, the rest from {src['fallback']}; difference at the seam: "
          f"{np.nanmedian(np.abs(first - second)[both & (w < 0.2)]):.1f} m (median)", flush=True)
    return neighbour(out)                                      # outside both sources


# join(): the step between two models is spread over this at the border (m, sigma) and next to the end of the data of one (m)
SIGMA, FEATHER = 100.0, 200.0
EDGE = 2                  # pixels next to a void that are not trusted: some services mix the last ones with it


def join(grids, own, step=RES):
    """One grid of several over the same box (row 0 = north; NaN = no data). own: index of the one that each cell belongs to.
    Where that one has nothing, the nearest that has: they are blended along the border and along those edges, so that the
    step between two models becomes a slope. Returns (grid, mask of the cells that nobody has: NaN)."""
    from scipy.ndimage import binary_dilation, distance_transform_edt, gaussian_filter
    has = [np.isfinite(g) for g in grids]
    nobody = ~np.any(has, axis=0)
    good = []
    for k, h in enumerate(has):
        others = np.any([o for j, o in enumerate(has) if j != k], axis=0)
        good.append(h & ~(binary_dilation(~h, iterations=EDGE) & others))
    # who serves each cell: its own source, or the nearest one with data
    who = np.where(np.choose(own, good), own, 255).astype(np.uint8)
    if (who == 255).any():
        far = np.stack([np.where(g, distance_transform_edt(own != k) if (own == k).any() else 1e9, np.inf) for k, g in enumerate(good)])
        lost = (who == 255) & np.isfinite(far.min(0))
        who[lost] = far.argmin(0)[lost]
    top, low = np.zeros(own.shape), np.zeros(own.shape)
    count, one = np.zeros(own.shape, np.uint8), np.full(own.shape, np.nan, np.float32)
    for k, g in enumerate(grids):
        mine = who == k
        if not mine.any():
            continue
        w = np.maximum(gaussian_filter(mine.astype(np.float32), SIGMA / step), mine * 1e-6)
        w[w < 1e-4 * ~mine] = 0
        if not good[k].all():
            t = np.clip(distance_transform_edt(good[k]) * step / FEATHER, 0, 1)
            w = w * np.maximum(t * t * (3 - 2 * t), 1e-6) * good[k]
        used = w > 0
        top += np.where(used, w * np.where(used, g, 0), 0)
        low += w
        one[used & (count == 0)] = g[used & (count == 0)]
        count += used
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.where(count == 1, one, top / low).astype(np.float32)      # with only one, exactly its height
    for g, h in zip(grids, has):                                    # next to a void in every one that has it
        rest = np.isnan(out) & h
        out[rest] = g[rest]
    return out, nobody


def union(x0, y0, x1, y1):
    """(grid, sea, label, names, gaps) with the source of each country on its side (DEM_SOURCE = "auto", sources_union.py).
    With only one source in the box, the same as with its name."""
    import sources_union
    W = _M.WIN
    nx, ny = int((x1 - x0) / RES), int((y1 - y0) / RES)
    sources_union.borders(download=True)
    s = sources_union.share("elevation", x0 - W["x0"], y0 - W["y0"], RES, nx, ny)
    if len(s.names) == 1:
        return (*fetch(countries.source("elevation", s.names[0]), x0, y0, x1, y1), s.names, GAPS)
    PARTS.clear()
    own, srcs, raw = s.own[::-1], [countries.source("elevation", n) for n in s.names], []
    for i, (n, src) in enumerate(zip(s.names, srcs)):
        print(f"  {n}: {(own == i).mean() * 100:.0f} % of the box", flush=True)
        before = len(PARTS)
        g = _own(src, x0, y0, x1, y1, **({} if src["type"] == "swisstopo" else dict(voids=True)))
        raw.append(np.full((ny, nx), np.nan, np.float32) if g is None else g)
        for p in PARTS[before:]:                               # what is seen of it: its side of the border
            p.mask = p.mask & (own == i)
        if src["type"] == "swisstopo":
            _M.DEM.mkdir(parents=True, exist_ok=True)
            np.save(_M.DEM / "swiss_mask.npy", np.isfinite(raw[-1])[::-1].copy())
    out, nobody = join(raw, own)
    if nobody.all():
        raise SystemExit(f"{', '.join(s.names)}: no data in this window")
    seam_report(raw, own, s.names)
    whole = neighbour(out)
    sea = coast(whole, nobody) if any(tells_sea(src) for src in srcs) else np.zeros_like(nobody)
    label = " + ".join(label_of(src, x0, y0, x1, y1) for src in srcs)
    gaps = nobody & ~sea
    if gaps.any():
        print(f"  {gaps.sum()} pixels that no source has: filled with the neighbour")
    if not sea.any():
        return whole, None, label, s.names, gaps
    whole[sea] = np.nan
    return whole, sea_floor(whole), label + "; sea = generated floor", s.names, gaps


def seam_report(raw, own, names):
    """Says how far apart the models are at the border of each two."""
    from scipy.ndimage import binary_dilation
    for a in range(len(raw)):
        for b in range(a + 1, len(raw)):
            line = binary_dilation(own == a) & binary_dilation(own == b)
            d = np.abs(raw[a] - raw[b])[line]
            d = d[np.isfinite(d)]
            if len(d):
                print(f"  {names[a]} and {names[b]}: {np.median(d):.1f} m apart at the border (median; 95 %: {np.percentile(d, 95):.1f} m), "
                      f"blended over about {2 * SIGMA:.0f} m", flush=True)


def sea_floor(out):
    """NaN pixels (sea) -> floor that descends from the coast (SEA_DEPTH). Returns the sea mask."""
    from scipy.ndimage import distance_transform_edt
    sea = np.isnan(out)
    if sea.any():
        d = distance_transform_edt(sea) * RES
        out[sea] = -np.minimum(SEA_DEPTH["coast"] + d[sea] * SEA_DEPTH["slope"], SEA_DEPTH["max"])
        out[~sea] = np.maximum(out[~sea], 0.3)          # land never below sea level
    return sea


def label_of(src, x0, y0, x1, y1):
    """Name of the model for mdt05_meta.json."""
    return request.fill(src["label"], request.place(src, _M.CRS, (x0 + x1) / 2, (y0 + y1) / 2)[1])


def tells_sea(src):
    """Does a source, or for one of the world one of its fallbacks, say what is sea?"""
    return bool(src["sea"] or (src["type"] in worlddem.TYPES and src["fallback"]
                               and tells_sea(countries.source("elevation", src["fallback"]))))


GAPS = None               # of the last fetch(): cells without data that took the height of the neighbour, or None
PARTS = []                # of the last fetch() or union(): what each source of the world gave (worlddem.Part, row 0 = north)


def fetch(src, x0, y0, x1, y1):
    """(grid, sea mask or None, label) of the box: see above."""
    global GAPS
    GAPS = None
    PARTS.clear()
    label = label_of(src, x0, y0, x1, y1)
    if src["type"] in worlddem.TYPES:
        out = grid(src, x0, y0, x1, y1)
        nobody = np.isnan(out)
        if nobody.all():
            raise SystemExit(f"{label}: no data in this window")
        label = " + ".join(p.src["label"] for p in PARTS)
        out = neighbour(out)
        sea = open_sea(nobody) if tells_sea(src) else np.zeros_like(nobody)
        GAPS = nobody & ~sea
        if not sea.any():
            return out, None, label
        out[sea] = np.nan
        return out, sea_floor(out), label + "; sea = generated floor"
    if src["fallback"]:
        return blended(src, x0, y0, x1, y1), None, label
    out = _own(src, x0, y0, x1, y1)
    if out is None or (src["sea"] is None and np.isnan(out).all()):
        raise SystemExit(f"{label}: no data in this window")
    if src["sea"] is None:
        GAPS = np.isnan(out)
        return _filled(out), None, label
    sea = sea_floor(out)
    if src["sea"] != "nodata" and not sea.any():
        return out, None, label
    return out, sea, label + "; sea = generated floor"
