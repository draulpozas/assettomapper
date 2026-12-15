"""Measured vegetation heights (TREE_HEIGHTS): the IGN normalised surface model of the vegetation (WCS coverage
mdsn_v025: height of the vegetation above the ground, 2.5 m, whole metres), Spain only.

  .venv\\Scripts\\python.exe tools\\canopy.py [--map <id>]     download it for the window -> data/canopy/

trees.py reads it (load) and gives each scattered tree the highest point measured in its crown (measure), after
moving the data onto the photo block by block (shifts): the photo and the LiDAR flights do not line up exactly.
Outside Spain, or without the data, the trees keep the heights of TREE_SIZES (with a line in the log).
"""
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

import netsetup  # noqa: F401  (HTTPS roots of certifi; see netsetup.py)

URL = ("https://wcs-mds.idee.es/mds?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage&COVERAGEID=mdsn_v025"
       "&SUBSET=y({y0},{y1})&SUBSET=x({x0},{x1})&FORMAT=image/tiff")
NATIVE = "EPSG:25830"          # the coverage is in EPSG:3042: the same numbers as 25830, axes in the other order
SPAIN = ("EPSG:25829", "EPSG:25830", "EPSG:25831")
RES, TILE = 2.5, 2500.0
MIN_TREE = 2.0                 # m: lower than this the data sees no tree (the photo may: young trees, shrubs)
SHIFT = (-7.5, 7.5)            # m: search of the offset between the data and the photo, in steps of RES
NODATA = -1                    # values below are «no data» (not 0 m: 0 is ground without vegetation)
NODATA_I = -32768              # «no data» in chm.npy


def available(crs):
    return crs in SPAIN


TRIES, WAIT = 5, 5.0           # downloads: attempts, seconds of wait (times the attempt)


def _get(url):
    import tifffile
    for attempt in range(TRIES):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AssettoMapper-terrain-tool/0.1"})
            return tifffile.imread(io.BytesIO(urllib.request.urlopen(req, timeout=180).read()))
        except Exception as e:
            print(f"  retry: {e}", flush=True); time.sleep(WAIT * (attempt + 1))
    raise SystemExit("could not download the vegetation heights")


def fetch(box, folder, get=_get):
    """Tiles of the box (x0, y0, x1, y1 in NATIVE) into folder/tiles (resumable), then folder/chm.npy (int16 m,
    row 0 = north, NODATA_I = no data) and chm.json; the tiles are removed once it is written."""
    folder = Path(folder); (folder / "tiles").mkdir(parents=True, exist_ok=True)
    x0, y0 = np.floor(np.array(box[:2]) / TILE) * TILE
    x1, y1 = np.ceil(np.array(box[2:]) / TILE) * TILE
    nx, ny = int(round((x1 - x0) / TILE)), int(round((y1 - y0) / TILE))
    k = int(round(TILE / RES))
    out = np.full((ny * k, nx * k), NODATA_I, np.int16)
    for j in range(ny):
        for i in range(nx):
            f = folder / "tiles" / f"t_{int(x0 + i * TILE)}_{int(y0 + j * TILE)}.npy"
            if not f.exists():
                a = get(URL.format(x0=x0 + i * TILE, x1=x0 + (i + 1) * TILE, y0=y0 + j * TILE, y1=y0 + (j + 1) * TILE))
                np.save(f, np.asarray(a, np.int16)[:k, :k])
            a = np.load(f)
            a = np.where(a < NODATA + 0.5, NODATA_I, a)
            r = (ny - 1 - j) * k
            out[r:r + a.shape[0], i * k:i * k + a.shape[1]] = a
        print(f"  vegetation heights: row {j + 1}/{ny}", flush=True)
    # chm.json first, chm.npy last and whole (renamed into place): a cut download leaves no chm.npy to be taken as good
    (folder / "chm.json").write_text(json.dumps(dict(crs=NATIVE, x0=float(x0), y1=float(y1), res=RES,
                                                     source="IGN mdsn_v025 (wcs-mds.idee.es)")), encoding="utf-8")
    np.save(folder / "chm_part.npy", out)
    (folder / "chm_part.npy").replace(folder / "chm.npy")
    for f in (folder / "tiles").glob("t_*.npy"):
        f.unlink()
    return out


class Grid:
    """The heights, sampled at points of the map's CRS (to_native: transformer to NATIVE, or None)."""

    def __init__(self, folder, to_native=None):
        folder = Path(folder)
        self.a = np.load(folder / "chm.npy", mmap_mode="r")
        m = json.loads((folder / "chm.json").read_text(encoding="utf-8"))
        self.x0, self.y1, self.res = m["x0"], m["y1"], m["res"]
        self.to_native = to_native

    def __call__(self, x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        if self.to_native is not None:
            x, y = self.to_native(x, y)
        c = np.floor((x - self.x0) / self.res).astype(int)
        r = np.floor((self.y1 - y) / self.res).astype(int)
        ok = (r >= 0) & (r < self.a.shape[0]) & (c >= 0) & (c < self.a.shape[1])
        out = np.full(x.shape, np.nan, np.float32)
        v = self.a[r[ok], c[ok]].astype(np.float32)
        v[v <= NODATA_I] = np.nan
        out[ok] = v
        return out


def shift(grid, cover, x0, y0, size, n):
    """Offset (dx, dy) of the data that best matches the canopy of the photo in a block: cover (n x n, row 0 = north)
    of the block whose SW corner is (x0, y0) in the map's CRS. (0, 0) unless it clearly matches better."""
    s = (np.arange(n) + 0.5) * size / n
    X, Y = np.meshgrid(x0 + s, y0 + size - s)
    c = np.asarray(cover, float).ravel()
    best, score0, gain = (0.0, 0.0), None, 0.0
    steps = np.arange(SHIFT[0], SHIFT[1] + 1e-6, RES)
    for dx in steps:
        for dy in steps:
            h = grid(X.ravel() + dx, Y.ravel() + dy)
            ok = np.isfinite(h)
            if ok.sum() < 0.5 * len(h) or c[ok].std() < 1e-3:
                continue
            t = (h[ok] >= MIN_TREE).astype(float)
            if t.std() < 1e-3:
                continue
            sc = float(np.corrcoef(t, c[ok])[0, 1])
            if dx == 0 and dy == 0:
                score0 = sc
            if sc > gain:
                best, gain = (float(dx), float(dy)), sc
    if score0 is None or gain < score0 + 0.02:
        return (0.0, 0.0), score0
    return best, gain


def measure(grid, x, y, r, dxy=None):
    """Highest point of the data within r m of each tree (x, y in the map's CRS), moved by dxy (n, 2). NaN where
    there is no data."""
    x, y, r = (np.asarray(v, float) for v in (x, y, r))
    if dxy is not None:
        x, y = x + dxy[:, 0], y + dxy[:, 1]
    best = grid(x, y)
    for rf in (0.5, 1.0):                                  # rings of 8 points at half and full radius
        for a in np.arange(8) * np.pi / 4:
            v = grid(x + rf * r * np.cos(a), y + rf * r * np.sin(a))
            best = np.where(np.isfinite(v) & ~(v <= best), v, best)
    return best


def try_fetch(box, folder, get=_get):
    """fetch() that never stops the build: (True, "") or (False, why); on failure no chm.npy is left."""
    try:
        fetch(box, folder, get)
        return True, ""
    except BaseException as e:                         # SystemExit after the retries, network, server, disk
        if isinstance(e, KeyboardInterrupt):
            raise
        for f in ("chm_part.npy", "chm.npy"):
            (Path(folder) / f).unlink(missing_ok=True)
        return False, f"{type(e).__name__}: {e}"


def fetch_map(M, safe=False):
    """Download the data of the window of a map (mapcfg module M) into its data/canopy."""
    W = M.C.WINDOW
    xs = np.array([W["x0"], W["x0"] + W["w"]]); ys = np.array([W["y0"], W["y0"] + W["h"]])
    if M.CRS != NATIVE:
        from pyproj import Transformer
        t = Transformer.from_crs(M.CRS, NATIVE, always_xy=True)
        X, Y = np.meshgrid(xs, ys); xs, ys = t.transform(X.ravel(), Y.ravel())
    box = (min(xs) - 50, min(ys) - 50, max(xs) + 50, max(ys) + 50)
    if safe:
        return try_fetch(box, M.DATA / "canopy")
    a = fetch(box, M.DATA / "canopy")
    print(f"vegetation heights: {a.shape[1]} x {a.shape[0]} cells of {RES} m, "
          f"{(a > NODATA_I).mean() * 100:.0f} % with data -> {M.DATA / 'canopy'}")


def main():
    sys.path.insert(0, str(Path(__file__).parent))
    import mapcfg as M
    if not available(M.CRS):
        print(f"vegetation heights: IGN data only for Spain ({', '.join(SPAIN)}); {M.CRS}: nothing to download")
        return
    fetch_map(M)


if __name__ == "__main__":
    main()
