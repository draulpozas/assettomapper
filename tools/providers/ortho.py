"""Orthophoto sources (WMS). The mapper asks for 1 km blocks in the map CRS as JPEG.

ORTHO in config.py (default: IGN PNOA):
PNOA del IGN, o ORTHO = dict(url=, layer=, version=) de la config (cualquier WMS que sirva el CRS del mapa
en JPEG; p. ej. el de la Regione Toscana). Con WMS 1.3.0 y CRS proyectado el BBOX va x, y.
Varias fuentes por zonas: ORTHO = [dict(url=, layer=, where=...), dict(url=, layer=, match=True)] -> la primera
dentro de su zona, la otra en el resto, fundidas en ~30 m. where = nombre de un límite de boundaries.json (p. ej.
"Valais/Wallis": la frontera real) o "swiss" (cobertura de swissALTI3D, data/dem/swiss_mask.npy). match=True: el
color de esa fuente se ajusta (media y contraste por canal) al de la otra, medido en bloques de la frontera.
Ejecutar fetch_mdt05 (y fetch_osm) antes.
Interface: block(x0, y0, n) -> JPEG bytes of the 1 km block with SW corner (x0, y0) (map CRS), n x n px; the zones
and the colour match are applied inside. URL / URLS are the GetMap templates ({x0} {y0} {x1} {y1} {n}).
To add a source that is not a WMS, give block() another branch (or a new entry type in ORTHO).
"""
import io
import urllib.request

import mapcfg as _M

_W = _M.WIN
X0, Y0 = int(_W["x0"]), int(_W["y0"])
NBX, NBY = int(-(-_W["w"] // 1000)), int(-(-_W["h"] // 1000))
DEFAULT = dict(url="https://www.ign.es/wms-inspire/pnoa-ma", layer="OI.OrthoimageCoverage", version="1.3.0")
_O = getattr(_M.C, "ORTHO", None) or DEFAULT
_OL = _O if isinstance(_O, (list, tuple)) else [_O]


def _url(o):
    return (o["url"] + ("&" if "?" in o["url"] else "?") + "SERVICE=WMS&VERSION=" + o.get("version", "1.3.0")
            + "&REQUEST=GetMap&LAYERS=" + o["layer"] + "&STYLES=&" + ("CRS=" if o.get("version", "1.3.0") >= "1.3" else "SRS=")
            + o.get("crs", _M.CRS) + "&BBOX={x0},{y0},{x1},{y1}&WIDTH={n}&HEIGHT={n}&FORMAT=image/jpeg")


URLS = [_url(o) for o in _OL]
URL = URLS[0]
_MASK = None


def zone_mask(x0, y0, n):
    """Peso (n, n) de la fuente where="swiss" en el bloque (fila 0 = norte), o None si no hay zonas."""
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
        else:                                                   # límite de OSM rasterizado en la rejilla del MDT
            from PIL import Image, ImageDraw
            import border_map
            reg = [r for r in border_map.load_regions().values() if r[0] == where]
            if not reg:
                raise SystemExit(f"ORTHO where={where!r}: no está en boundaries.json")
            ny, nx = meta["shape"]
            img = Image.new("L", (nx, ny), 0)
            dr = ImageDraw.Draw(img)
            for ring in reg[0][2]:
                c = (ring[:, 0] + _W["x0"] - meta["x0"]) / meta["res"]
                r = (ny - 1) - (ring[:, 1] + _W["y0"] - meta["y0"]) / meta["res"]
                dr.polygon(list(zip(c.tolist(), r.tolist())), fill=255)
            m = (np.asarray(img)[::-1] > 127).astype(np.float32)   # fila 0 = sur
        _MASK = (gaussian_filter(m, 3.0), meta)                 # ~15 m de fundido a cada lado
    import numpy as np
    from scipy.ndimage import map_coordinates
    m, meta = _MASK
    u = x0 + (np.arange(n) + 0.5) * 1000 / n
    v = y0 + 1000 - (np.arange(n) + 0.5) * 1000 / n
    U, V = np.meshgrid(u, v)
    return map_coordinates(m, [(V - meta["y0"]) / meta["res"], (U - meta["x0"]) / meta["res"]], order=1, mode="nearest")


_MATCH = {}


def colour_match():
    """Ganancia y desplazamiento por canal para las fuentes con match=True, medidos en bloques que cruzan la
    frontera (en el lado de esa fuente, donde las dos tienen imagen)."""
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
                ims = [np.asarray(Image.open(io.BytesIO(_get(URLS[j].format(x0=x0, y0=y0, x1=x0 + 1000, y1=y0 + 1000,
                                                                              n=256)))).convert("RGB"), np.float32)
                       for j in (k, ref)]
                ok = mine & (ims[0].min(2) < 245) & (ims[1].min(2) < 245) & (ims[0].max(2) > 8)
                if ok.sum() > 2000:
                    A.append(ims[0][ok]); B.append(ims[1][ok])
        if not A:
            print(f"  color: sin bloques de frontera para ajustar la fuente {k}")
            continue
        a, b = np.vstack(A), np.vstack(B)
        gain = b.std(0) / np.maximum(a.std(0), 1e-3)
        off = b.mean(0) - a.mean(0) * gain
        _MATCH[k] = (gain, off)
        print(f"  color de la fuente {k} ajustado con {len(A)} bloques: ganancia {np.round(gain, 2)}, "
              f"desplazamiento {np.round(off, 1)}")


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "AssettoMapper-terrain-tool/0.1"})
    data = urllib.request.urlopen(req, timeout=120).read()
    if data[:2] != bytes([0xFF, 0xD8]):
        raise ValueError("respuesta no es JPEG")
    return data


def block(x0, y0, n):
    """JPEG del bloque de 1 km con esquina SO (x0, y0) a n x n px: una fuente, o varias fundidas por zonas."""
    zm = zone_mask(x0, y0, n)
    if zm is None:
        return _get(URL.format(x0=x0, y0=y0, x1=x0 + 1000, y1=y0 + 1000, n=n))
    import numpy as np
    from PIL import Image
    ws = [zm if o.get("where") else 1 - zm for o in _OL]
    acc = np.zeros((n, n, 3), np.float32)
    for j, (o, u, w) in enumerate(zip(_OL, URLS, ws)):
        if w.max() < 1e-3:
            continue
        im = Image.open(io.BytesIO(_get(u.format(x0=x0, y0=y0, x1=x0 + 1000, y1=y0 + 1000, n=n))))
        a = np.asarray(im.convert("RGB"), np.float32)
        if j in _MATCH:
            a = a * _MATCH[j][0] + _MATCH[j][1]
        acc += a * w[..., None]
    b = io.BytesIO()
    Image.fromarray(np.clip(acc, 0, 255).astype(np.uint8)).save(b, "JPEG", quality=92)
    return b.getvalue()


def needs_match():
    return any(o.get("match") for o in _OL)
