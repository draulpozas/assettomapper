"""Orthophoto sources (WMS). The mapper asks for 1 km blocks in the map CRS as JPEG.

ORTHO in config.py: the name of an orthophoto source of countries/<ISO>/country.json (default: "pnoa", of the IGN of Spain),
or dict(url=, layer=, version=, crs=, credit=) for any other WMS that serves JPEG. crs: the CRS that it serves, or a list of them;
where that of the map is not one of them, the photo is asked in another and reprojected (picture()).
ORTHO = "auto": the source of each country on its side of the border (ortho_union.py).
Several sources by zone, by hand: ORTHO = [dict(source=name, where=...), dict(source=name, match=True)], or with url= and layer=
instead of source= -> the first one
inside its zone, the other one elsewhere, blended over ~30 m. where = name of a boundary in boundaries.json (e.g.
"Valais/Wallis": the real border) or "swiss" (swissALTI3D coverage, data/dem/swiss_mask.npy). match=True: the colour
of that source is matched (mean and contrast per channel) to the other one, measured on blocks along the border.
Run fetch_dem (and fetch_osm) first.
A source with `res` (m a pixel; 10 for the satellite photo of countries/_world) is asked for no finer than that and enlarged, and
where only sources of COARSE m or more serve, a block of COARSE_PX px is enough (most_px()). fine(x, y) says where the photo is
good enough to measure on it (road_widths.py).
Interface: block(x0, y0, n) -> JPEG bytes of the 1 km block with SW corner (x0, y0) (map CRS), n x n px; the zones
and the colour match are applied inside. prepare() goes before the first one, and fresh(file) says if a block on disk is of this ORTHO. URLS are the GetMap templates ({x0} {y0} {x1} {y1} {n}) at the centre of the window.
To add a source that is not a WMS, give block() another branch (or a new entry type in ORTHO).
"""
import io
import json
import time
import urllib.request

import countries
import mapcfg as _M
import sources_union
from providers import request

_W = _M.WIN
X0, Y0 = int(_W["x0"]), int(_W["y0"])
NBX, NBY = int(-(-_W["w"] // 1000)), int(-(-_W["h"] // 1000))
DEFAULT = "pnoa"
COARSE, COARSE_PX = 3.0, 512            # m a pixel from which a photo only gives colour, and the side of its blocks


def _source(o):
    """An entry of ORTHO (a name, dict(source=name, ...) or dict(url=, layer=, ...)) with the fields of its source."""
    if isinstance(o, dict) and "source" not in o:
        return o
    name, own = (o["source"], o) if isinstance(o, dict) else (o, {})
    return countries.source("orthophoto", name) | {k: v for k, v in own.items() if k != "source"}


_O = getattr(_M.C, "ORTHO", None) or DEFAULT
AUTO = _O == sources_union.AUTO
_OL = [] if AUTO else [_source(o) for o in (_O if isinstance(_O, (list, tuple)) else [_O])]
URLS = [request.getmap(*request.place(o, _M.CRS, _W["x0"] + _W["w"] / 2, _W["y0"] + _W["h"] / 2)) for o in _OL]


def credit():
    """Attribution of the orthophoto source(s): credit= of each ORTHO entry, or the WMS host if it has none."""
    import urllib.parse
    used = _OL
    if AUTO:
        from providers import ortho_union
        used = [countries.source("orthophoto", n) for n in ortho_union.names()]
    return " and ".join(dict.fromkeys(o.get("credit") or f"Orthophoto © {urllib.parse.urlparse(o['url']).netloc}" for o in used))


_MASK = None


def zone_mask(x0, y0, n):
    """Weight (n, n) of the source where="swiss" in the block (row 0 = north), or None if there are no zones."""
    global _MASK
    if len(_OL) < 2:
        return None
    if _MASK is None:
        import json
        import numpy as np
        from scipy.ndimage import gaussian_filter
        meta = json.loads(_M.DEM_META.read_text(encoding="utf-8"))
        where = next(o["where"] for o in _OL if o.get("where"))
        if where == "swiss":
            m = np.load(_M.DEM / "swiss_mask.npy").astype(np.float32)
        else:                                                   # OSM boundary rasterised on the DEM grid
            from PIL import Image, ImageDraw
            import border_map
            reg = [r for r in border_map.load_regions().values() if r[0] == where]
            if not reg:
                raise SystemExit(f"ORTHO where={where!r}: not in boundaries.json")
            ny, nx = meta["shape"]
            img = Image.new("L", (nx, ny), 0)
            dr = ImageDraw.Draw(img)
            for ring in reg[0][2]:
                c = (ring[:, 0] + _W["x0"] - meta["x0"]) / meta["res"]
                r = (ny - 1) - (ring[:, 1] + _W["y0"] - meta["y0"]) / meta["res"]
                dr.polygon(list(zip(c.tolist(), r.tolist())), fill=255)
            m = (np.asarray(img)[::-1] > 127).astype(np.float32)   # row 0 = south
        _MASK = (gaussian_filter(m, 3.0), meta)                 # ~15 m of blending on each side
    import numpy as np
    from scipy.ndimage import map_coordinates
    m, meta = _MASK
    u = x0 + (np.arange(n) + 0.5) * 1000 / n
    v = y0 + 1000 - (np.arange(n) + 0.5) * 1000 / n
    U, V = np.meshgrid(u, v)
    return map_coordinates(m, [(V - meta["y0"]) / meta["res"], (U - meta["x0"]) / meta["res"]], order=1, mode="nearest")


_MATCH = {}


def colour_match():
    """Gain and offset per channel for the sources with match=True, measured on blocks that cross the border (on
    that source's side, where both have an image)."""
    import io
    import numpy as np
    from PIL import Image
    for k, o in enumerate(_OL):
        if not o.get("match"):
            continue
        ref = next(j for j, oo in enumerate(_OL) if j != k)
        A, B = [], []
        for by in range(-1, NBY + 1):
            for bx in range(-1, NBX + 1):
                x0, y0 = X0 + bx * 1000, Y0 + by * 1000
                zm = zone_mask(x0, y0, 256)
                mine = zm < 0.3 if _OL[ref].get("where") else zm > 0.7
                if not (0.15 < mine.mean() < 0.85) or len(A) >= 8:
                    continue
                ims = [np.asarray(Image.open(io.BytesIO(picture(_OL[j], x0, y0, 256))).convert("RGB"), np.float32) for j in (k, ref)]
                ok = mine & (ims[0].min(2) < 245) & (ims[1].min(2) < 245) & (ims[0].max(2) > 8)
                if ok.sum() > 2000:
                    A.append(ims[0][ok]); B.append(ims[1][ok])
        if not A:
            print(f"  colour: no border blocks to match source {k}")
            continue
        a, b = np.vstack(A), np.vstack(B)
        gain = b.std(0) / np.maximum(a.std(0), 1e-3)
        off = b.mean(0) - a.mean(0) * gain
        _MATCH[k] = (gain, off)
        print(f"  colour of source {k} matched with {len(A)} blocks: gain {np.round(gain, 2)}, "
              f"offset {np.round(off, 1)}")


def _coarse(o):
    return (o.get("res") or 0) >= COARSE


def fine(x, y):
    """Is the photo at local points (arrays) of a source with the detail to measure on it?"""
    import numpy as np
    x, y = np.asarray(x, float), np.asarray(y, float)
    if not AUTO:
        return np.full(x.shape, not any(_coarse(o) for o in _OL))
    from providers import ortho_union
    L = ortho_union.land()
    good = np.array([not _coarse(ortho_union.source(n)) for n in L.names])
    if good.all():
        return np.ones(x.shape, bool)
    c = np.clip(((x - L.x0) / L.step).astype(int), 0, L.own.shape[1] - 1)
    r = np.clip(((y - L.y0) / L.step).astype(int), 0, L.own.shape[0] - 1)
    return good[L.own[r, c]]


def most_px(bx, by, n):
    """n px for the 1 km block bx, by, or fewer if no source there has more detail."""
    if n <= COARSE_PX:
        return n
    import numpy as np
    at = np.meshgrid(bx * 1000 + np.arange(2.5, 1000, 5), by * 1000 + np.arange(2.5, 1000, 5))
    return n if fine(*at).any() else COARSE_PX


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "AssettoMapper-terrain-tool/0.1"})
    data = urllib.request.urlopen(req, timeout=120).read()
    if data[:2] != bytes([0xFF, 0xD8]):
        raise ValueError("response is not JPEG")
    return data


def _get_block(tmpl, x0, y0, n, size=1000):
    """JPEG of a square of size m from the URL template. The IGN WMS (MapServer) fails for some blocks at one exact size ("Failed to draw
    layer pnoa30n", an XML answer, every time) and works at the neighbouring ones: then it is asked for n + 1, n - 1 and 2 n px
    and scaled to n."""
    url = tmpl.format(x0=x0, y0=y0, x1=x0 + size, y1=y0 + size, n="{n}")
    try:
        return _get(url.format(n=n))
    except ValueError:
        err = None
        for m in (n + 1, n - 1, 2 * n):
            try:
                from PIL import Image
                im = Image.open(io.BytesIO(_get(url.format(n=m)))).convert("RGB").resize((n, n), Image.LANCZOS)
                b = io.BytesIO(); im.save(b, "JPEG", quality=92)
                return b.getvalue()
            except ValueError as e:
                err = e
        raise err


def picture(o, x0, y0, n, size=1000, get=_get_block):
    """JPEG of the square of size m with SW corner (x0, y0) (map CRS) at n x n px of one source: as the service gives it in the CRS
    of the map, or asked in the CRS that it has there and reprojected. get(template, x0, y0, n, size) downloads it."""
    src, crs = request.place(o, _M.CRS, x0 + size / 2, y0 + size / 2)
    import math
    from PIL import Image
    m = max(size / n, o.get("res") or 0)
    if crs == _M.CRS:
        k = math.ceil(size / m)
        data = get(request.getmap(src, crs), x0, y0, k, size)
        if k == n:
            return data
        out = io.BytesIO()
        Image.open(io.BytesIO(data)).convert("RGB").resize((n, n), Image.BICUBIC).save(out, "JPEG", quality=92)
        return out.getvalue()
    # corners NW, SW, SE, NE; in 5 km, the straight lines between them are 4 cm off at most
    U, V = request.transformer(_M.CRS, crs).transform([x0, x0, x0 + size, x0 + size], [y0 + size, y0, y0, y0 + size])
    a, b = math.floor(min(U) - 3 * m), math.floor(min(V) - 3 * m)
    side = math.ceil(max(max(U) - a, max(V) - b) + 3 * m)
    k = math.ceil(side / m)
    im = Image.open(io.BytesIO(get(request.getmap(src, crs), a, b, k, side))).convert("RGB")
    f = k / side
    quad = [c for u, v in zip(U, V) for c in ((u - a) * f, (b + side - v) * f)]
    out = io.BytesIO()
    im.transform((n, n), Image.QUAD, quad, Image.BICUBIC).save(out, "JPEG", quality=92)
    return out.getvalue()


def block(x0, y0, n):
    """JPEG of the 1 km block with SW corner (x0, y0) at n x n px: one source, or several blended by zone."""
    if AUTO:
        from providers import ortho_union
        return ortho_union.square(x0, y0, n)
    zm = zone_mask(x0, y0, n)
    if zm is None:
        return picture(_OL[0], x0, y0, n)
    import numpy as np
    from PIL import Image
    ws = [zm if o.get("where") else 1 - zm for o in _OL]
    acc = np.zeros((n, n, 3), np.float32)
    for j, (o, w) in enumerate(zip(_OL, ws)):
        if w.max() < 1e-3:
            continue
        im = Image.open(io.BytesIO(picture(o, x0, y0, n)))
        a = np.asarray(im.convert("RGB"), np.float32)
        if j in _MATCH:
            a = a * _MATCH[j][0] + _MATCH[j][1]
        acc += a * w[..., None]
    b = io.BytesIO()
    Image.fromarray(np.clip(acc, 0, 255).astype(np.uint8)).save(b, "JPEG", quality=92)
    return b.getvalue()


def prepare(match=True):
    """What goes before the first block: the colours (match: also those of match=True), and the note of the ORTHO that the blocks on disk are of. A map without
    data/pnoa/sources.json (one that never had "auto") keeps what it has."""
    if AUTO:
        from providers import ortho_union
        return ortho_union.prepare()
    f = _M.PNOA / "sources.json"
    if f.exists() and json.loads(f.read_text(encoding="utf-8")).get("ortho") != repr(_O):
        f.write_text(json.dumps(dict(ortho=repr(_O), since=time.time())), encoding="utf-8")
    if match and needs_match():
        colour_match()


def fresh(file):
    """Is this photo on disk of the ORTHO of the config? (After prepare().)"""
    f = _M.PNOA / "sources.json"
    return not f.exists() or file.stat().st_mtime >= json.loads(f.read_text(encoding="utf-8"))["since"]


def needs_match():
    return any(o.get("match") for o in _OL)
