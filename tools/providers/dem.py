"""Elevation (DEM) sources. Each one returns the grid of the box (x0, y0, x1, y1) in the map CRS at RES m.

DEM_SOURCE in config.py picks the entry of SOURCES (default "ign"):
  "ign"             IGN MDT05 (WCS ElevacionEPSG_5, bare ground, 5 m; EPSG 25830). The WCS gives 0.0 both at sea
                    and outside Spain: ign_sea() tells them apart by the height of the shore, and the sea gets the
                    same generated floor as below.
  "tinitaly"        TINITALY 1.1 by INGV (Italy, 10 m, WCS in EPSG:32632, CC BY 4.0), resampled to 5 m with a cubic
                    spline. The sea has no data: those pixels become sea floor (SEA_DEPTH in the config: depth at
                    the coast, slope and maximum) instead of being filled with the neighbour.
  "swiss+tinitaly"  swissALTI3D by swisstopo (2 m, STAC, cache in data/dem/swissalti3d) in Switzerland and TINITALY
                    in Italy, blended over 200 m along the border; leaves data/dem/swiss_mask.npy (Switzerland =
                    True) for the orthophoto by zone (ORTHO with where="swiss").
Interface: SOURCES[name](x0, y0, x1, y1) -> (grid, sea, label); grid float32 with row 0 = north, sea = bool mask
(row 0 = north) or None, label = description stored as "source" in mdt05_meta.json.
To add a source: write a function with that signature and add it to SOURCES.
"""
import io
import json
import time
import urllib.request

import numpy as np
import tifffile

import mapcfg as _M

COVERAGE = "Elevacion" + _M.CRS.split(":")[1] + "_5"
URL = ("https://servicios.idee.es/wcs-inspire/mdt?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage"
       "&COVERAGEID={cov}&SUBSET=x({x0},{x1})&SUBSET=y({y0},{y1})&FORMAT=image/tiff")
TIN_URL = ("https://tinitaly.pi.ingv.it/TINItaly_1_1/wcs?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage"
           "&COVERAGEID=TINItaly_1_1__tinitaly_dem&SUBSET=E({x0},{x1})&SUBSET=N({y0},{y1})&FORMAT=image/tiff")
RES, TILE = 5.0, 5000.0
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


def ign(x0, y0, x1, y1):
    """IGN MDT05 (row 0 = north); gaps are filled with the neighbour."""
    nx, ny = int((x1 - x0) / RES), int((y1 - y0) / RES)
    out = np.zeros((ny, nx), np.float32)
    for ty in np.arange(y0, y1, TILE):
        for tx in np.arange(x0, x1, TILE):
            tx1, ty1 = min(tx + TILE, x1), min(ty + TILE, y1)
            a = get(URL.format(cov=COVERAGE, x0=tx, x1=tx1, y0=ty, y1=ty1))
            r0 = int((y1 - ty1) / RES); c0 = int((tx - x0) / RES)
            out[r0:r0 + a.shape[0], c0:c0 + a.shape[1]] = a
            print(f"  {tx:.0f},{ty:.0f}: {a.shape}", flush=True)
    bad = out < -100
    if bad.any():
        print(f"  {bad.sum()} pixels without data: filled with the neighbour")
        from scipy.ndimage import distance_transform_edt
        idx = distance_transform_edt(bad, return_distances=False, return_indices=True)
        out = out[tuple(idx)]
    return out


def tinitaly(x0, y0, x1, y1):
    """TINITALY 10 m (EPSG:32632) of the box (map CRS) -> 5 m grid with centres at x0 + 2.5... (row 0 = north);
    NaN = no data (sea)."""
    from pyproj import Transformer
    from scipy.ndimage import distance_transform_edt, map_coordinates
    tr = Transformer.from_crs(_M.CRS, "EPSG:32632", always_xy=True)
    cx, cy = [np.array(v) for v in tr.transform([x0, x1, x0, x1], [y0, y0, y1, y1])]
    # box in 32632 aligned to the 10 m grid, with a 30 m margin for the spline
    ex0, ey0 = np.floor(cx.min() / 10) * 10 - 30, np.floor(cy.min() / 10) * 10 - 30
    ex1, ey1 = np.ceil(cx.max() / 10) * 10 + 30, np.ceil(cy.max() / 10) * 10 + 30
    T = 8000.0
    src = np.full((int(round((ey1 - ey0) / 10)), int(round((ex1 - ex0) / 10))), np.nan, np.float32)  # row 0 = north
    for ty in np.arange(ey0, ey1, T):
        for tx in np.arange(ex0, ex1, T):
            tx1, ty1 = min(tx + T, ex1), min(ty + T, ey1)
            a = get(TIN_URL.format(x0=tx, x1=tx1, y0=ty, y1=ty1))
            r0 = int(round((ey1 - ty1) / 10)); c0 = int(round((tx - ex0) / 10))
            a = a[:src.shape[0] - r0, :src.shape[1] - c0]
            src[r0:r0 + a.shape[0], c0:c0 + a.shape[1]] = a
            print(f"  TINITALY {tx:.0f},{ty:.0f}: {a.shape}", flush=True)
    src[~(src > -100)] = np.nan
    sea = np.isnan(src)
    filled = src
    if sea.any():                                       # fill only for the spline: the sea is redone afterwards
        idx = distance_transform_edt(sea, return_distances=False, return_indices=True)
        filled = src[tuple(idx)]
    nx, ny = int((x1 - x0) / RES), int((y1 - y0) / RES)
    gx = x0 + RES / 2 + np.arange(nx) * RES
    gy = y1 - RES / 2 - np.arange(ny) * RES
    X, Y = np.meshgrid(gx, gy)
    sx, sy = tr.transform(X.ravel(), Y.ravel())
    col = (np.asarray(sx) - (ex0 + 5)) / 10            # centre of pixel (0, 0) of the source = (ex0 + 5, ey1 - 5)
    row = ((ey1 - 5) - np.asarray(sy)) / 10
    out = map_coordinates(filled, [row, col], order=3, mode="nearest").reshape(ny, nx).astype(np.float32)
    seam = map_coordinates(sea.astype(np.float32), [row, col], order=1, mode="nearest").reshape(ny, nx) > 0.5
    out[seam] = np.nan
    return out


STAC = "https://data.geo.admin.ch/api/stac/v0.9/collections/ch.swisstopo.swissalti3d/items"


def swiss(x0, y0, x1, y1):
    """swissALTI3D by swisstopo (2 m, bare ground, LV95 EPSG:2056, OGD open data) of the box (map CRS), in 1 km
    tiles from the STAC catalogue (the newest version of each; saved in data/dem/swissalti3d so the download is not
    repeated) -> 5 m grid (row 0 = north); NaN outside Switzerland."""
    from pyproj import Transformer
    from scipy.ndimage import gaussian_filter, map_coordinates
    to_ll = Transformer.from_crs(_M.CRS, "EPSG:4326", always_xy=True)
    lon, lat = to_ll.transform([x0, x1, x0, x1], [y0, y0, y1, y1])
    url = f"{STAC}?bbox={min(lon):.5f},{min(lat):.5f},{max(lon):.5f},{max(lat):.5f}&limit=100"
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
    out = map_coordinates(np.nan_to_num(sm, nan=-9999), [row, col], order=1, mode="constant", cval=-9999)
    out = out.reshape(ny, nx).astype(np.float32)
    out[out < -100] = np.nan
    return out


def swiss_tinitaly(x0, y0, x1, y1, feather=200.0):
    """Switzerland with swissALTI3D, Italy with TINITALY; they are blended over a strip of `feather` m inside Switzerland."""
    from scipy.ndimage import distance_transform_edt
    sw = swiss(x0, y0, x1, y1)
    it = tinitaly(x0, y0, x1, y1)
    if sw is None:
        return it
    ok = np.isfinite(sw)
    _M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(_M.DEM / "swiss_mask.npy", ok[::-1].copy())        # same grid as mdt05.npy (row 0 = south): orthophoto
    w = np.clip(distance_transform_edt(ok) * RES / feather, 0, 1)
    out = np.where(ok, sw, it)
    both = ok & np.isfinite(it)
    out[both] = (w * sw + (1 - w) * it)[both]
    print(f"  Switzerland {ok.mean() * 100:.0f} % of the box; difference at the seam: "
          f"{np.nanmedian(np.abs(sw - it)[both & (w < 0.2)]):.1f} m (median)", flush=True)
    if np.isnan(out).any():                                    # outside both sources: the neighbour
        idx = distance_transform_edt(np.isnan(out), return_distances=False, return_indices=True)
        out = out[tuple(idx)]
    return out


def sea_floor(out):
    """NaN pixels (sea) -> floor that descends from the coast (SEA_DEPTH). Returns the sea mask."""
    from scipy.ndimage import distance_transform_edt
    sea = np.isnan(out)
    if sea.any():
        d = distance_transform_edt(sea) * RES
        out[sea] = -np.minimum(SEA_DEPTH["coast"] + d[sea] * SEA_DEPTH["slope"], SEA_DEPTH["max"])
        out[~sea] = np.maximum(out[~sea], 0.3)          # land never below sea level
    return sea


# a shore pixel (land touching 0.0) higher than SHORE_MAX m, with no lower one within SHORE_REACH m, is not a coast
SHORE_MAX, SHORE_REACH = 20.0, 100.0


def ign_sea(h):
    """Sea mask of an IGN grid. The WCS gives exactly 0.0 at sea, but also outside Spain (no nodata value). At a
    coast the land next to those pixels is low (about 1 m; only single pixels on cliffs are higher); at a land border
    it is as high as the terrain. A 0.0 pixel is sea if its nearest shore is a coast and its area reaches the edge of
    the grid (a 0 m patch inland stays land)."""
    from scipy.ndimage import binary_dilation, distance_transform_edt, label
    zero = h == 0.0
    if not zero.any():
        return zero
    shore = ~zero & binary_dilation(zero)
    if shore.any():
        border = shore
        low = shore & (h <= SHORE_MAX)
        if low.any():
            border = shore & (distance_transform_edt(~low) * RES > SHORE_REACH)
        if border.any():                                # drop the 0.0 pixels whose nearest shore is a land border
            idx = distance_transform_edt(~shore, return_distances=False, return_indices=True)
            zero &= ~border[tuple(idx)]
    lab, _ = label(zero)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    return np.isin(lab, edge[edge > 0])


def src_ign(x0, y0, x1, y1):
    out = ign(x0, y0, x1, y1)
    source = f"IGN MDT05 (WCS {COVERAGE}), bare ground"
    sea = ign_sea(out)
    if not sea.any():
        return out, None, source
    out[sea] = np.nan
    sea_floor(out)
    return out, sea, source + "; sea = generated floor"


def src_tinitaly(x0, y0, x1, y1):
    out = tinitaly(x0, y0, x1, y1)
    sea = sea_floor(out)
    return out, sea, "TINITALY 1.1 (INGV, CC BY 4.0), 10 m resampled to 5 m; sea = generated floor"


def src_swiss_tinitaly(x0, y0, x1, y1):
    return (swiss_tinitaly(x0, y0, x1, y1), None,
            "swissALTI3D (swisstopo, OGD) 2 m + TINITALY 1.1 (INGV, CC BY 4.0) 10 m, resampled to 5 m")


SOURCES = {"ign": src_ign, "tinitaly": src_tinitaly, "swiss+tinitaly": src_swiss_tinitaly}
# attribution of each source (track description and reference map; providers.credits)
CREDIT = {"ign": "Relief MDT05 © Instituto Geográfico Nacional (CC BY 4.0)",
          "tinitaly": "Relief TINITALY/01 © INGV (CC BY 4.0)",
          "swiss+tinitaly": "Relief swissALTI3D © swisstopo and TINITALY/01 © INGV (CC BY 4.0)"}
