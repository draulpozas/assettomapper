"""Checks of tools/canopy.py on invented data (no download, no map): tiles and «no data», the offset between the data
and the photo, the highest point in a crown.  .venv\\Scripts\\python.exe tools\\selftest_canopy.py"""
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import canopy as cnp  # noqa: E402
import countries  # noqa: E402

fails = []
SRC = countries.source("elevation", "ign")["vegetation"]


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


# an invented wood: crowns 18 m tall every 30 m around (1515, 1515), a lone tree of 9 m at (1200, 1800), no data
# in a strip (x 2400..2500); the data is 5 m east and 2.5 m north of the photo
SHIFT = (5.0, 2.5)


def truth(x, y):
    gx, gy = (x - 1500) % 30 - 15, (y - 1500) % 30 - 15      # crowns of 6 m every 30 m within 250 m of the centre
    h = np.where((np.hypot(x - 1500, y - 1500) < 250) & (np.hypot(gx, gy) < 6), 18.0, 0.0)
    h = np.where(np.hypot(x - 1200, y - 1800) < 4, 9.0, h)
    return h


def fake_get(url):
    q = dict(p.split("(") for p in url.split("SUBSET=")[1:] for p in [p.split("&")[0].rstrip(")")])
    y0, y1 = (float(v) for v in q["y"].split(","))
    x0, x1 = (float(v) for v in q["x"].split(","))
    s = (np.arange(int((x1 - x0) / 2.5)) + 0.5) * 2.5
    X, Y = np.meshgrid(x0 + s, y1 - s)
    a = np.round(truth(X - SHIFT[0], Y - SHIFT[1])).astype(np.int16)
    a[(X > 2400) & (X < 2500)] = -32767
    return a


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
    a = cnp.fetch(SRC, (1000, 1000, 3000, 2900), td, fake_get)
    check(a.shape == (2000, 2000) and a.dtype == np.int16, f"tiles assembled ({a.shape}, {a.dtype})")
    g = cnp.Grid(td)
    check(np.isnan(g([2450.0], [1500.0]))[0], "no data is NaN, not 0")
    check(g([2000.0], [2000.0])[0] == 0.0, "ground without vegetation is 0")
    n = 400
    s = (np.arange(n) + 0.5) * 1000 / n
    X, Y = np.meshgrid(1000 + s, 2000 - s)
    cover = (truth(X, Y) > 0).astype(float)
    d, sc = cnp.shift(g, cover, 1000.0, 1000.0, 1000.0, n)
    check(d == SHIFT, f"offset found {d} (score {sc:.2f})")
    hm = cnp.measure(g, np.array([1515.0, 1200.0, 2000.0, 2450.0]), np.array([1515.0, 1800.0, 2000.0, 1500.0]),
                   np.array([3.0, 3.0, 3.0, 3.0]), np.array([SHIFT] * 4))
    check(hm[0] == 18.0 and hm[1] == 9.0, f"heights in the crown {hm[:2]}")
    check(hm[2] == 0.0 and np.isnan(hm[3]), "no tree / no data")
    far = cnp.Grid(td, "EPSG:4326")                        # a map in another CRS
    check(abs(far.to_native(-3.0, 40.0)[0] - 500000.0) < 1e-3 and g.to_native is None, "the CRS of the map and that of the data")
    of = [cnp.source(SimpleNamespace(C=SimpleNamespace(**o))) for o in ({}, dict(DEM_SOURCE="ign"), dict(DEM_SOURCE="tinitaly"))]
    check(of == [SRC, SRC, None], "a map has the heights of its elevation source")
    del far
    del g                                                  # release the memory map before the folder goes

# a download that fails (bad address: no network, server error, time-out) does not stop the build nor leave a chm.npy
BAD = SRC | dict(url="http://invalid.invalid/wcs?{x0}{x1}{y0}{y1}"); cnp.WAIT = 0.0; cnp.TRIES = 2
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
    ok, why = cnp.try_fetch(BAD, (1000, 1000, 3000, 2900), td)
    check(not ok and "SystemExit" in why, f"failed download reported ({why[:60]})")
    check(not (Path(td) / "chm.npy").exists(), "no chm.npy after a failed download")
    ok, _ = cnp.try_fetch(BAD, (1000, 1000, 3000, 2900), td, lambda u: (_ for _ in ()).throw(TimeoutError("time-out")))
    check(not ok and not (Path(td) / "chm.npy").exists(), "time-out: no chm.npy")

print("ALL OK" if not fails else f"{len(fails)} FAILED")
