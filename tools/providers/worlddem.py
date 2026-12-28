"""Elevation of the whole world, for the places that no country serves (countries/_world/sources.json): the two types of
service that are not asked for a box, read in pieces so that a map only downloads a few MB.

  terrarium   tiles of a web map with the height in their colours (Mapterhorn). A tile that does not exist is a place without
              data: at its zoom there are only tiles where there is a national model of that detail. Inside a tile, what the
              service filled with another model (`filler`) counts as without data too (copied())
  cog         a GeoTIFF for the whole world, or one for each degree, read by ranges of bytes (GEM-15, GEDTM30, GLO-30)

Where a source has nothing, its `fallback` comes in, and then the fallback of that one: chain(). The second model is moved to
the height of the first along the edge (fill()), so a hole leaves no step in the road.

best_at(points) says which source of the reserve a place takes, and in words what to expect of it, before any download of a map:
from the index of the tiles (`index`), a PMTiles file with the models that each tile of some km has.
"""
from __future__ import annotations

import functools
import gzip
import io
import json
import math
import re
import struct
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import countries
from providers import request

TYPES = ("terrarium", "cog")
AGENT = {"User-Agent": "AssettoMapper-terrain-tool/0.1"}
THREADS = 6
TILE = 512                      # px of a tile
CIRCLE = 2 * math.pi * 6378137.0
PAD = 12                        # px around what is sampled, for the spline
PIECE = 1000                    # cells of the grid of the map that are made at once


# ------------------------------------------------------------------------------ downloads
READ = 0                        # bytes downloaded


def get(url, start=None, size=None, tries=5):
    """The bytes of an address, or a range of them; None if there is no such file."""
    head = AGENT if start is None else AGENT | {"Range": f"bytes={start}-{start + size - 1}"}
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=60) as r:
                data = r.read()
            global READ
            READ += len(data)
            return data
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):                    # 403: what a store without a list of its files says
                return None
            why = e
        except OSError as e:
            why = e
        if attempt < tries - 1:
            print(f"  retry: {why}", flush=True)
            time.sleep(3 * (attempt + 1))
    raise SystemExit(f"could not download {url[:120]}: {why}")


class _File(io.RawIOBase):
    """A file of a server, read by ranges."""
    BLOCK = 1 << 16

    def __init__(self, url):
        head = get(url, 0, self.BLOCK)
        self.found = head is not None
        self.url, self.at, self.blocks = url, 0, {0: head}

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, to, whence=0):
        if whence == 2:
            raise OSError("the size of the file is not known")
        self.at = to + (self.at if whence == 1 else 0)
        return self.at

    def read(self, n=-1):
        a, b = self.at // self.BLOCK, (self.at + n - 1) // self.BLOCK
        lack = [k for k in range(a, b + 1) if k not in self.blocks]
        if lack:                                        # one request for all that is missing
            data = get(self.url, lack[0] * self.BLOCK, (lack[-1] - lack[0] + 1) * self.BLOCK) or b""
            for i, k in enumerate(range(lack[0], lack[-1] + 1)):
                self.blocks[k] = data[i * self.BLOCK:(i + 1) * self.BLOCK]
        whole = b"".join(self.blocks[k] for k in range(a, b + 1))
        out = whole[self.at - a * self.BLOCK:][:n]
        self.at += len(out)
        return out

    def readinto(self, b):
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)


# ------------------------------------------------------------------------------ rasters in blocks
class _Raster:
    """What a service has at one resolution: shape (or None: endless), px (x, y) of a pixel, x0, y0 (the centre of the pixel 0, 0),
    crs, and block(i, j) -> its heights or None. window() joins the blocks."""
    size = (TILE, TILE)
    KEEP = 160

    def __init__(self):
        self.kept, self.lock = OrderedDict(), threading.Lock()

    def _block(self, ij):
        with self.lock:
            if ij in self.kept:
                self.kept.move_to_end(ij)
                return self.kept[ij]
        a = self.block(*ij)
        with self.lock:
            self.kept[ij] = a
            while len(self.kept) > self.KEEP:
                self.kept.popitem(last=False)
        return a

    def window(self, r0, r1, c0, c1):
        """Heights of the rows r0..r1 and columns c0..c1 (without the last ones); NaN where there is nothing."""
        out = np.full((r1 - r0, c1 - c0), np.nan, np.float32)
        H, W = self.shape
        h, w = self.size
        a0, a1, b0, b1 = max(r0, 0), min(r1, H), max(c0, 0), min(c1, W)
        if a0 >= a1 or b0 >= b1:
            return out
        todo = [(i, j) for i in range(a0 // h, (a1 - 1) // h + 1) for j in range(b0 // w, (b1 - 1) // w + 1)]
        with ThreadPoolExecutor(THREADS) as ex:
            for (i, j), a in zip(todo, ex.map(self._block, todo)):
                if a is None:
                    continue
                p0, p1 = max(a0, i * h), min(a1, i * h + a.shape[0])
                q0, q1 = max(b0, j * w), min(b1, j * w + a.shape[1])
                if p0 < p1 and q0 < q1:
                    out[p0 - r0:p1 - r0, q0 - c0:q1 - c0] = a[p0 - i * h:p1 - i * h, q0 - j * w:q1 - j * w]
        return out


class _Tiles(_Raster):
    """The tiles of a zoom of a `terrarium` source."""

    def __init__(self, src, zoom):
        super().__init__()
        n = TILE * 2 ** zoom
        self.url, self.zoom, self.crs, self.shape = src["url"], zoom, "EPSG:3857", (n, n)
        p = CIRCLE / n
        self.px, self.x0, self.y0 = (p, p), (p - CIRCLE) / 2, (CIRCLE - p) / 2

    def block(self, i, j):
        data = get(self.url.format(z=self.zoom, x=j, y=i))
        return None if not data else heights(data)


def heights(image):
    """The heights in the colours of a Terrarium tile."""
    from PIL import Image
    a = np.asarray(Image.open(io.BytesIO(image)).convert("RGB"), np.float32)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


_OPENING = threading.Lock()


class _Tiff(_Raster):
    """A GeoTIFF on a server, at its coarsest overview that is not coarser than step m."""

    def __init__(self, file, step, sea=None):
        super().__init__()
        import logging

        import tifffile
        logging.getLogger("tifffile").setLevel(logging.CRITICAL)          # it says that it does not know a value of "no data"
        self.file, self.sea = file, sea
        file.seek(0)                                                      # it may have been opened at another step
        tif = tifffile.TiffFile(file, size=1 << 60)                       # without asking where the file ends
        top = tif.pages.first
        geo, tie, px = top.geotiff_tags, top.tags["ModelTiepointTag"].value, top.tags["ModelPixelScaleTag"].value[:2]
        code = geo.get("ProjectedCSTypeGeoKey")
        self.crs = f"EPSG:{int(code or geo.get('GeographicTypeGeoKey') or 4326)}"
        metres = 1 if code else CIRCLE / 360
        page, k = top, 1
        while px[0] * metres * 1.5 * top.shape[1] / page.shape[1] < step:
            try:
                more = tif.pages[k]
            except IndexError:
                break
            if top.shape[1] / more.shape[1] * px[0] * metres > step * 1.01:
                break
            page, k = more, k + 1
        f = round(top.shape[1] / page.shape[1])
        self.px = px[0] * f, px[1] * f
        half = 0.0 if int(geo.get("GTRasterTypeGeoKey") or 1) == 2 and f == 1 else 0.5
        self.x0, self.y0 = tie[3] + half * self.px[0], tie[4] - half * self.px[1]
        self.page, self.shape = page, page.shape[:2]
        self.size = page.tilelength, page.tilewidth
        self.across = -(-self.shape[1] // self.size[1])
        self.where = [page.tags[t] for t in ("TileOffsets", "TileByteCounts")]
        self.KEEP = max(4, int(self.KEEP * TILE ** 2 / (self.size[0] * self.size[1])))

    def _entry(self, tag, k):
        """The k-th value of a tag, without reading the rest: there are 167 000 in a file of the whole world."""
        code = {3: "H", 4: "I", 16: "Q"}[int(tag.dtype)]
        n = struct.calcsize(code)
        if tag.count == 1:
            return int(np.ravel(tag.value)[0])
        with _OPENING:
            self.file.seek(tag.valueoffset + n * k)
            return struct.unpack(self.page.parent.byteorder + code, self.file.read(n))[0]

    def block(self, i, j):
        k = i * self.across + j
        start, size = (self._entry(t, k) for t in self.where)
        if not size:
            return None
        a = np.squeeze(self.page.decode(get(self.file.url, start, size), k)[0]).astype(np.float32)
        a[~(np.abs(a) < 12000)] = np.nan                # what they write for "no data", and NaN
        if self.sea:                                    # here, before the spline turns the 0 into something else
            a[(a == 0) if self.sea == "zero" else (a <= 0)] = np.nan
        return a


@functools.lru_cache(maxsize=64)
def _file(url):
    f = _File(url)
    return f if f.found else None


@functools.lru_cache(maxsize=16)
def _tiff(url, step, sea):
    f = _file(url)
    return None if f is None else _Tiff(f, step, sea)


def cell_url(url, lat, lon):
    """The address of the file of the degree with its SW corner at lat, lon (whole numbers)."""
    sign = lambda v, plus: ("m" if v < 0 else plus) + str(abs(v))
    return url.format(lat=sign(lat, ""), lon=sign(lon, ""), lat10=sign(lat // 10 * 10, "p"), lon10=sign(lon // 10 * 10, "p"),
                      N=("S" if lat < 0 else "N") + f"{abs(lat):02d}", E=("W" if lon < 0 else "E") + f"{abs(lon):03d}")


def _degrees(crs, x0, y0, x1, y1):
    """[(lat, lon)] of the SW corners of the degrees that a box touches."""
    t = np.linspace(0, 1, 9)
    X, Y = np.meshgrid(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
    lon, lat = request.transformer(crs, "EPSG:4326").transform(X.ravel(), Y.ravel())
    return [(a, (b + 180) % 360 - 180) for a in range(math.floor(min(lat)), math.floor(max(lat)) + 1)
            for b in range(math.floor(min(lon)), math.floor(max(lon)) + 1)]


def zoom_of(src, step, lat):
    """The zoom of the tiles for a grid of step m: the first one with pixels no larger than that, up to that of the source."""
    return max(0, min(src["zoom"], math.ceil(math.log2(CIRCLE / TILE * math.cos(math.radians(lat)) / step))))


def _rasters(src, crs, x0, y0, x1, y1, step):
    if src["type"] == "terrarium":
        lat = request.transformer(crs, "EPSG:4326").transform((x0 + x1) / 2, (y0 + y1) / 2)[1]
        # at the resolution of a map only the zoom of the source tells where it has a model of its own; the ring takes any
        return [_Tiles(src, src["zoom"] if step <= (src["best"] or step) else zoom_of(src, step, lat))]
    sea = src["sea"] if src["sea"] in ("zero", "zero or less") else None
    urls = dict.fromkeys(cell_url(src["url"], *c) for c in _degrees(crs, x0, y0, x1, y1))
    return [r for r in (_tiff(u, step, sea) for u in urls) if r is not None]


def _sample(raster, crs, x0, y1, nx, ny, step, order):
    """Heights of a raster at the centres of a grid of the map (row 0 = north, NW corner at x0, y1)."""
    from scipy.ndimage import gaussian_filter, map_coordinates
    out = np.full((ny, nx), np.nan, np.float32)
    tr = request.transformer(crs, raster.crs)
    for r in range(0, ny, PIECE):
        for c in range(0, nx, PIECE):
            h, w = min(PIECE, ny - r), min(PIECE, nx - c)
            X, Y = np.meshgrid(x0 + (c + 0.5 + np.arange(w)) * step, y1 - (r + 0.5 + np.arange(h)) * step)
            sx, sy = tr.transform(X.ravel(), Y.ravel())
            col, row = (np.asarray(sx) - raster.x0) / raster.px[0], (raster.y0 - np.asarray(sy)) / raster.px[1]
            r0, c0 = math.floor(row.min()) - PAD, math.floor(col.min()) - PAD
            raw = raster.window(r0, math.ceil(row.max()) + PAD + 1, c0, math.ceil(col.max()) + PAD + 1)
            gap = np.isnan(raw)
            if gap.all():
                continue
            finer = w / max(np.ptp(col), 1e-9)                          # cells of the map in a pixel of the source
            full = _near(raw)
            if finer < 0.8:                                             # smoothed before it is thinned out
                full = gaussian_filter(full, 0.5 * math.sqrt(1 / finer ** 2 - 1))
            at = [row - r0, col - c0]
            v = map_coordinates(full, at, order=order, mode="nearest").astype(np.float32)
            if gap.any():
                v[map_coordinates(gap.astype(np.float32), at, order=1, mode="nearest") > 0.5] = np.nan
            out[r:r + h, c:c + w] = v.reshape(h, w)
    return out


def _near(a):
    from scipy.ndimage import distance_transform_edt
    bad = np.isnan(a)
    if not bad.any() or bad.all():
        return a
    return a[tuple(distance_transform_edt(bad, return_distances=False, return_indices=True))]


def read(src, crs, x0, y0, x1, y1, step, order=3):
    """What a source has in a box of the map, on a grid of step m (row 0 = north), without its fallback; NaN = nothing."""
    nx, ny = int(round((x1 - x0) / step)), int(round((y1 - y0) / step))
    out = np.full((ny, nx), np.nan, np.float32)
    rasters = _rasters(src, crs, x0, y0, x1, y1, step)
    for r in rasters:
        a = _sample(r, crs, x0, y1, nx, ny, step, order)
        lack = np.isnan(out)
        out[lack] = a[lack]
    if len(rasters) > 1 and np.isnan(out).any():         # a slit between the files of two degrees is not a hole
        from scipy.ndimage import binary_closing
        k = max(1, math.ceil(1.5 * src["res"] / step))
        has = np.pad(np.isfinite(out), k)
        slit = binary_closing(has, np.ones((3, 3), bool), iterations=k)[k:-k, k:-k] & np.isnan(out)
        out[slit] = _near(out)[slit]
    if src["filler"] and step <= (src["best"] or step) and np.isfinite(out).any():
        other = read(countries.source("elevation", src["filler"]), crs, x0, y0, x1, y1, step, order=1)
        same = copied(out, other, step)
        if same.any():
            print(f"  {same.mean() * 100:.0f} % of the box is a copy of {src['filler']} there: not used", flush=True)
            out[same] = np.nan
    return out


# copied(): the same model twice is less than SAME m apart (plus SLOPE for each m/m, from bringing it to another grid), two
# different ones more; looked at in squares of ACROSS m, and only in areas of LEAST m2 or more
SAME, SLOPE, ACROSS, LEAST = 0.5, 1.0, 300.0, 1e6


def copied(a, b, step):
    """Where the grid a is the coarser model b, brought to its grid (bilinear)."""
    from scipy.ndimage import binary_dilation, label, uniform_filter
    ok = np.isfinite(a) & np.isfinite(b)
    if not ok.any():
        return ok
    k = max(3, int(ACROSS / step))
    share = uniform_filter(ok.astype(np.float32), k, mode="constant")
    mean = lambda v: uniform_filter(np.where(ok, v, 0).astype(np.float32), k, mode="constant") / np.maximum(share, 1e-6)
    gy, gx = np.gradient(np.where(ok, b, np.nanmean(b[ok])), step)
    d = np.where(ok, a, 0) - np.where(ok, b, 0)
    same = ok & (share > 0.2) & (np.sqrt(mean(d * d)) < SAME + SLOPE * mean(np.hypot(gx, gy)))
    lab, n = label(same)
    big = np.bincount(lab.ravel(), minlength=n + 1) * step ** 2 >= LEAST
    big[0] = False
    core = big[lab]
    # the squares on the edge have some of both models: back to it
    return ok & binary_dilation(core, iterations=k // 2) & (core | (np.abs(d) < 2 * SAME + SLOPE * np.hypot(gx, gy))) if core.any() else core


# ------------------------------------------------------------------------------ one source where the other ends
EVEN, STRIP = 40.0, 90.0        # m: sigma that evens out the difference of two models (it jumps from pixel to pixel), and strip
#                                 inside the first one where one becomes the other
FADE = 1000.0                   # m from the edge where the second model is back at its own height
RIM = 2.0                       # pixels of the source next to a hole that are not trusted: they are noise more often than not
ISLE = 12                       # pixels: a piece of the first model this small inside a hole is noise too


def _spread(d, rounds=30):
    """The values of d carried into its NaN, smoothly: exact where they are known (a membrane, from coarse to fine)."""
    known = np.isfinite(d)
    if known.all() or not known.any():
        return np.nan_to_num(d)
    if min(d.shape) <= 2:
        return np.where(known, d, np.nanmean(d))
    H, W = d.shape
    e = np.pad(d, ((0, H % 2), (0, W % 2)), constant_values=np.nan)
    n = np.isfinite(e).reshape(e.shape[0] // 2, 2, e.shape[1] // 2, 2).sum((1, 3))
    t = np.nan_to_num(e).reshape(e.shape[0] // 2, 2, e.shape[1] // 2, 2).sum((1, 3))
    half = _spread(np.where(n > 0, t / np.maximum(n, 1), np.nan).astype(np.float32), rounds)
    from scipy.ndimage import map_coordinates, uniform_filter
    up = map_coordinates(half, np.meshgrid((np.arange(H) - 0.5) / 2, (np.arange(W) - 0.5) / 2, indexing="ij"), order=1, mode="nearest")
    out = np.where(known, d, up).astype(np.float32)
    for _ in range(rounds):
        out = np.where(known, out, uniform_filter(out, 3, mode="nearest"))
    return out


def fill(first, second, step, res=None):
    """The first grid (made from pixels of res m) with its holes filled by the second, moved to the height that the first one has
    around: whole in a small hole, and less and less up to FADE m away in a large one."""
    from scipy.ndimage import distance_transform_edt, gaussian_filter, label
    px = max(res or step, step) / step                          # cells of the grid in a pixel of the first
    has = np.isfinite(first)
    if has.all() or not np.isfinite(second).any():
        return first
    inside = distance_transform_edt(has) - RIM * px
    lab, n = label(inside > 0)
    big = np.bincount(lab.ravel(), minlength=n + 1) > ISLE * px ** 2
    big[0] = False
    keep = big[lab]
    both = keep & np.isfinite(second)
    if not both.any():
        return np.where(has, first, second)
    sigma = EVEN / step
    share = gaussian_filter(both.astype(np.float32), sigma)
    d = gaussian_filter(np.where(both, first - second, 0).astype(np.float32), sigma) / np.maximum(share, 1e-6)
    move = _spread(np.where(both, d, np.nan).astype(np.float32))
    t = np.clip(1 - distance_transform_edt(~keep) * step / FADE, 0, 1)
    move *= t * t * (3 - 2 * t)
    low = 0.8 * np.abs(np.nan_to_num(second))                    # next to the sea, neither below it nor a wall
    other = second + np.clip(move, -low, low)
    # over the strip, from the second to the first
    w = np.clip(np.where(keep, distance_transform_edt(keep) * step / STRIP, 0), 0, 1)
    w = w * w * (3 - 2 * w)
    out = np.where(np.isnan(other), first, np.where(has, w * np.nan_to_num(first) + (1 - w) * np.nan_to_num(other), other))
    return out.astype(np.float32)


class Part:
    """What a source gave to a grid."""

    def __init__(self, name, src, mask):
        self.name, self.src, self.mask = name, src, mask


def name_of(src):
    return next((n for n, s in countries.sources("elevation").items() if s is src), src["label"])


def chain(src, crs, x0, y0, x1, y1, step):
    """(grid, [Part]) of a source with its fallbacks, one after another, while there are holes. NaN: none has anything there (at
    sea, the 0 of a source with that rule)."""
    out, parts, at = None, [], src
    while at is not None:
        a = read(at, crs, x0, y0, x1, y1, step)
        new = np.isfinite(a) if out is None else np.isnan(out) & np.isfinite(a)
        if new.any():
            parts.append(Part(name_of(at), at, new))
        if out is None or np.isnan(out).all():
            out = a
        else:
            if new.any():
                both = np.isfinite(out) & np.isfinite(a)
                if both.any():
                    print(f"  {parts[-1].name}: {new.mean() * 100:.1f} % of the box; {np.median(np.abs(out - a)[both]):.1f} m from the "
                          "one before (median), moved to its height at the edge", flush=True)
            out = fill(out, a, step, parts[0].src["res"] if parts else None)
        if np.isfinite(out).all():
            break
        at = countries.source("elevation", at["fallback"]) if at["fallback"] else None
    return out, parts


# ------------------------------------------------------------------------------ which one, before any download
CACHE = Path(__file__).resolve().parents[2] / "assets" / "world"
DAYS = 30.0                     # an index older than this is asked for again


def _varint(d, p):
    r = s = 0
    while True:
        c = d[p]
        p += 1
        r |= (c & 127) << s
        s += 7
        if c < 128:
            return r, p


class Index:
    """A PMTiles file (version 3) whose tiles are JSON: {model: dict(name, license, producer, producer_short, resolution)}."""

    def __init__(self, data):
        if data[:7] != b"PMTiles":
            raise ValueError("not a PMTiles file")
        self.data, self.head = data, struct.unpack("<8Q", data[8:72])
        self.packed, self.zoom = data[97] == 2, data[101]
        self.leaf = functools.lru_cache(maxsize=64)(self._entries)

    def _entries(self, start, size):
        d = self.data[start:start + size]
        d = gzip.decompress(d) if self.packed else d
        n, p = _varint(d, 0)
        cols = []
        for _ in range(4):
            col = []
            for _ in range(n):
                v, p = _varint(d, p)
                col.append(v)
            cols.append(col)
        ids = np.cumsum(cols[0]).tolist()
        where = []
        for i, v in enumerate(cols[3]):
            where.append(where[-1] + cols[2][i - 1] if v == 0 and i else v - 1)
        return ids, cols[1], cols[2], where

    def tile(self, z, x, y):
        import bisect
        n, d, s = (4 ** z - 1) // 3, 0, 2 ** z // 2                     # its number along the Hilbert curve
        while s:
            rx, ry = int(bool(x & s)), int(bool(y & s))
            d += s * s * ((3 * rx) ^ ry)
            if not ry:
                if rx:
                    x, y = s - 1 - x, s - 1 - y
                x, y = y, x
            s //= 2
        n += d
        at = self.head[0], self.head[1]
        for _ in range(4):
            ids, runs, sizes, where = self.leaf(*at)
            i = bisect.bisect_right(ids, n) - 1
            if i < 0:
                return {}
            if runs[i] == 0:
                at = self.head[4] + where[i], sizes[i]
                continue
            if n >= ids[i] + runs[i]:
                return {}
            t = self.data[self.head[6] + where[i]:][:sizes[i]]
            return json.loads(gzip.decompress(t) if t[:2] == b"\x1f\x8b" else t)
        return {}

    def at(self, points):
        """{model: its data} of the tiles of some places [(lat, lon)]."""
        out, seen = {}, set()
        for lat, lon in points:
            if abs(lat) > 85:
                continue
            t = _tile_of(lat, lon, self.zoom)
            if t not in seen:
                seen.add(t)
                out |= self.tile(self.zoom, *t)
        return out


@functools.lru_cache(maxsize=4)
def index(url):
    """The Index at an address, kept on disk for all the maps; None without internet (and none on disk)."""
    f = CACHE / re.sub(r"[^\w.]+", "_", url.split("://")[-1])
    if not f.exists() or time.time() - f.stat().st_mtime > DAYS * 86400:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=20) as r:
                data = r.read()
            Index(data)
            CACHE.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(f)
        except (OSError, ValueError):
            pass
    try:
        return Index(f.read_bytes())
    except (OSError, ValueError):
        return None


def _tile_of(lat, lon, zoom):
    n = 2 ** zoom
    return int((lon + 180) / 360 * n) % n, int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)


def models(src, points):
    """[data] of the national models of a source with an index at some places, the finest first; None if the index cannot be read."""
    ix = index(src["index"]) if src["index"] else None
    if ix is None:
        return None
    good = [m for m in ix.at(points).values() if m.get("resolution", 1e9) <= (src["best"] or 1e9)]
    return sorted(good, key=lambda m: m["resolution"])


@functools.lru_cache(maxsize=256)
def _exists(url, unknown=True):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT, method="HEAD"), timeout=10):
            return True
    except urllib.error.HTTPError as e:
        return e.code not in (403, 404)
    except OSError:
        return unknown                                  # without internet: the download will tell


def best_at(points):
    """(name of the elevation source of the reserve for some places [(lat, lon)], [its national models]), or (None, []). The first
    one of the chain that has something there."""
    name, unknown = countries.world("elevation"), False
    while name:
        src = countries.source("elevation", name)
        after = src["fallback"]
        if src["index"]:
            found = models(src, points)
            if found:
                return name, found
            # the index is older than the tiles, or could not be read: is there a tile in the middle?
            lat, lon = points[len(points) // 2]
            x, y = _tile_of(lat, lon, src["zoom"])
            if found is None and not after or _exists(src["url"].format(z=src["zoom"], x=x, y=y), False):
                return name, []
        elif not after or src["type"] != "cog" or any(
                _exists(cell_url(src["url"], *c)) for c in {(math.floor(a), math.floor(b)) for a, b in points}):
            return name, []
        name = after
    return None, []


def free(licence):
    """Is it one of the usual open licences, which only ask for the name of the author (or nothing)?"""
    if re.search(r"\bN[CD]\b|non.?commercial|no.?deriv", licence, re.I):
        return False
    return bool(re.search(r"CC.?BY|CC.?0|CC ?Zero|Creative Commons|Licence Ouverte|Open Government|Public Domain|"
                          r"Datenlizenz Deutschland|dl-de|Open Licen[cs]e|open data", licence, re.I))


def expect(name, found):
    """What to expect of the relief of a place, in words, for the app and new_map.py."""
    src = countries.source("elevation", name)
    if found:
        res = f"{found[0]['resolution']:g} m"
        who = ", ".join(dict.fromkeys(m.get("producer_short") or m["producer"] for m in found[:3]))
        odd = [m for m in found if not free(m["license"])]
        return (f"relief {name}, with the national model of {res} ({who}): as good as in the countries with sources of their own"
                + (f". Its licence is not one of the usual open ones: read it before you share the map ({odd[0].get('website') or odd[0]['license']})"
                   if odd else ""))
    if src["index"]:
        return f"relief {name}, with a national model of {src['best']:g} m or better: as good as in the countries with sources of their own"
    return (f"relief {name}, {src['res']:.0f} m (no national model of 5 m or better was found): the terrain next to the road can be "
            "some metres off, with larger cuts, banks and walls, and short dips and crests of the road are lost")


def credit_of(src, crs, x0, y0, x1, y1):
    """The attribution of a source in a box: with an index, that of each model that it is made of there."""
    if not src["index"]:
        return src["credit"]
    t = np.linspace(0, 1, 13)
    X, Y = np.meshgrid(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
    lon, lat = request.transformer(crs, "EPSG:4326").transform(X.ravel(), Y.ravel())
    found = models(src, list(zip(lat, lon)))
    if not found:
        return src["credit"]
    who = dict.fromkeys(f"{(m.get('producer_short') or m['producer']).lstrip('© ')} ({m['license']})" for m in found)
    return f"{src['credit']}: © " + ", © ".join(who)
