"""Horizonte: anillo de relieve de baja resolución alrededor del terreno del mapa (montañas de fondo).

El terreno normal acaba 1 km fuera de la ventana; desde un puerto se vería el borde y el vacío detrás. Con HORIZON en
la config se añade un anillo de HORIZON["km"] km más allá, solo visual (sin física ni árboles):
    relieve   MDT25 del IGN (WCS Elevacion<EPSG>_25), mallas a HORIZON["res"] m, faldones hacia abajo
    color     ortofoto (la misma fuente que fetch_pnoa) a HORIZON["px"] px/km en piezas de 4 km, con la misma
              gradación de color que el resto del terreno (terrain_tex.py)

Config (maps/<id>/config.py):
    HORIZON = dict(km=15, res=50.0, px=128)     # None (o ausente) = sin anillo

Uso:  .venv\\Scripts\\python.exe tools\\horizon.py [--map <id>]     descarga MDT25 y ortofoto del anillo
Salida: maps/<id>/data/dem/horizon.npy (fila 0 = sur) + horizon_meta.json, maps/<id>/data/pnoa/horizon/hz_<bx>_<by>.jpg
Después: terrain_tex.py (texturas hz_*_d.dds) y build_track.py (mallas HORIZON_*).
"""
from __future__ import annotations

import io
import json
import time
import urllib.request

import numpy as np

import mapcfg as M

CFG = getattr(M.C, "HORIZON", None) or None
ON = CFG is not None
KM = int((CFG or {}).get("km", 15))
RES = float((CFG or {}).get("res", 50.0))
PX = int((CFG or {}).get("px", 128))
CHUNK = 4                                   # km por pieza de ortofoto / material
DEM_NPY = M.DEM / "horizon.npy"
DEM_META = M.DEM / "horizon_meta.json"
PNOA = M.PNOA / "horizon"
WIN = M.WIN
NBX, NBY = int(-(-WIN["w"] // 1000)), int(-(-WIN["h"] // 1000))
# bloques de 1 km (índices locales) que ya cubre el terreno normal: la ventana + 1 km
INNER = (-1, -1, NBX, NBY)                  # bx0, by0, bx1, by1 (inclusivos)
B0X, B0Y = -1 - KM, -1 - KM                 # esquina SO del anillo (bloques)
B1X, B1Y = NBX + KM, NBY + KM               # esquina NE (inclusiva)


def inner(bx, by):
    return INNER[0] <= bx <= INNER[2] and INNER[1] <= by <= INNER[3]


def chunks():
    """Piezas de CHUNK×CHUNK km del anillo: [(bx0, by0, [(bx, by) bloques de 1 km fuera del terreno normal])]."""
    out = []
    for by0 in range(B0Y, B1Y + 1, CHUNK):
        for bx0 in range(B0X, B1X + 1, CHUNK):
            blks = [(bx, by) for by in range(by0, min(by0 + CHUNK, B1Y + 1))
                    for bx in range(bx0, min(bx0 + CHUNK, B1X + 1)) if not inner(bx, by)]
            if blks:
                out.append((bx0, by0, blks))
    return out


# ------------------------------------------------------------------------------ relieve
_S = None


def sampler():
    """Cota del MDT del anillo en coordenadas locales (m desde la esquina SO de la ventana), bilineal y suavizada."""
    global _S
    if _S is None:
        from scipy.ndimage import gaussian_filter, map_coordinates
        meta = json.loads(DEM_META.read_text(encoding="utf-8"))
        h = gaussian_filter(np.load(DEM_NPY), 0.8)

        def sample(lx, ly):
            x = np.asarray(lx, float) + WIN["x0"]; y = np.asarray(ly, float) + WIN["y0"]
            return map_coordinates(h, [(y - meta["y0"]) / meta["res"], (x - meta["x0"]) / meta["res"]], order=1,
                                   mode="nearest")
        _S = sample
    return _S


def get(url, tiff=True, tries=6, fatal=True):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AssettoMapper-terrain-tool/0.1"})
            data = urllib.request.urlopen(req, timeout=180).read()
            if tiff:
                import tifffile
                return tifffile.imread(io.BytesIO(data)).astype(np.float32)
            if data[:2] != bytes([0xFF, 0xD8]):
                raise ValueError("respuesta no es JPEG")
            return data
        except Exception as e:
            print(f"  reintento: {e}", flush=True); time.sleep(5 * (attempt + 1))
    if not fatal:
        return None
    raise SystemExit("no se pudo descargar " + url[:120])


def fetch_dem():
    if DEM_NPY.exists():
        print(f"{DEM_NPY.name}: ya está"); return
    src = getattr(M.C, "DEM_SOURCE", "ign")
    if src != "ign":
        raise SystemExit(f"HORIZON: solo hay MDT de anillo para DEM_SOURCE='ign' (este mapa: {src})")
    r, T = 25.0, 10000.0
    url = ("https://servicios.idee.es/wcs-inspire/mdt?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage"
           "&COVERAGEID=Elevacion" + M.CRS.split(":")[1] + "_25&SUBSET=x({x0},{x1})&SUBSET=y({y0},{y1})&FORMAT=image/tiff")
    x0, y0 = WIN["x0"] + B0X * 1000, WIN["y0"] + B0Y * 1000
    x1, y1 = WIN["x0"] + (B1X + 1) * 1000, WIN["y0"] + (B1Y + 1) * 1000
    nx, ny = int((x1 - x0) / r), int((y1 - y0) / r)
    out = np.full((ny, nx), np.nan, np.float32)            # fila 0 = norte
    for ty in np.arange(y0, y1, T):
        for tx in np.arange(x0, x1, T):
            tx1, ty1 = min(tx + T, x1), min(ty + T, y1)
            a = get(url.format(x0=tx, x1=tx1, y0=ty, y1=ty1))
            r0 = int(round((y1 - ty1) / r)); c0 = int(round((tx - x0) / r))
            a = a[:ny - r0, :nx - c0]
            out[r0:r0 + a.shape[0], c0:c0 + a.shape[1]] = a
            print(f"  MDT25 {tx:.0f},{ty:.0f}: {a.shape}", flush=True)
    bad = ~(out > -100)
    if bad.any():                                          # sin dato (fuera de España, mar): el vecino
        from scipy.ndimage import distance_transform_edt
        print(f"  {bad.sum()} píxeles sin dato: se rellenan con el vecino")
        out = out[tuple(distance_transform_edt(bad, return_distances=False, return_indices=True))]
    out = out[::-1].copy()                                 # fila 0 = sur
    DEM_NPY.parent.mkdir(parents=True, exist_ok=True)
    np.save(DEM_NPY, out)
    DEM_META.write_text(json.dumps(dict(crs=M.CRS, x0=x0 + r / 2, y0=y0 + r / 2, res=r, shape=list(out.shape),
                                        source="IGN MDT25 (WCS)"), indent=1), encoding="utf-8")
    print(f"MDT del anillo: {out.shape}, {out.min():.0f}-{out.max():.0f} m")


def fetch_ortho():
    from providers import ortho
    from concurrent.futures import ThreadPoolExecutor
    PNOA.mkdir(parents=True, exist_ok=True)
    n = PX * CHUNK

    def one(c):
        bx0, by0, _ = c
        f = PNOA / f"hz_{bx0}_{by0}.jpg"
        if f.exists() and f.stat().st_size > 2000:
            return "ya"
        x0, y0 = WIN["x0"] + bx0 * 1000, WIN["y0"] + by0 * 1000
        data = get(ortho.URL.format(x0=x0, y0=y0, x1=x0 + CHUNK * 1000, y1=y0 + CHUNK * 1000, n=n), tiff=False,
                   fatal=False)
        if data is None:                  # el WMS del IGN da 502 con las piezas grandes: en 2×2 trozos y se juntan
            from PIL import Image
            h = CHUNK * 500; m = n // 2
            img = Image.new("RGB", (n, n))
            for j in range(2):
                for i in range(2):
                    sx, sy = x0 + i * h, y0 + j * h
                    part = get(ortho.URL.format(x0=sx, y0=sy, x1=sx + h, y1=sy + h, n=m), tiff=False, tries=10)
                    img.paste(Image.open(io.BytesIO(part)).convert("RGB"), (i * m, (1 - j) * m))   # fila 0 = norte
            img.save(f.with_suffix(".part"), "JPEG", quality=90); f.with_suffix(".part").replace(f)
            return "nuevo (2×2)"
        tmp = f.with_suffix(".part"); tmp.write_bytes(data); tmp.replace(f)
        return "nuevo"
    res = {}
    cs = chunks()
    with ThreadPoolExecutor(4) as ex:
        for i, r in enumerate(ex.map(one, cs)):
            res[r] = res.get(r, 0) + 1
            if i % 20 == 0:
                print(f"  ortofoto del anillo {i + 1}/{len(cs)} {res}", flush=True)
    print(f"ortofoto del anillo: {len(cs)} piezas de {CHUNK} km a {PX} px/km {res}")


# ------------------------------------------------------------------------------ mallas (build_track)
def meshes(L):
    """Mallas del anillo: [(nombre, pos KN5, uv de la pieza, tris, (bx0, by0) de la pieza)]. L = local -> KN5 (X, Z).
    Una malla por bloque de 1 km fuera del terreno normal (AC descarta las mallas de más de ~800 m de radio; si el
    desnivel del bloque lo supera, en 4 de 500 m), con la UV de su pieza de 4 km (un material por pieza) y un faldón
    vertical en los lados que dan al terreno normal (tapa la grieta entre el MDT05 y el MDT25)."""
    import math
    from meshutil import orient_up, strip_tris
    sample = sampler()

    def grid(bx0, by0, bx, by, xa, ya, s):
        n = int(round(s / RES)) + 1
        g = np.linspace(0, s, n)
        X, Y = np.meshgrid(xa + g, ya + g)
        H = sample(X, Y) - 1.0              # un poco por debajo: en la junta manda el terreno normal
        Xk, Zk = L(X.ravel(), Y.ravel())
        pos = np.column_stack([Xk, H.ravel(), Zk])
        uv = np.column_stack([(X.ravel() - bx0 * 1000) / (CHUNK * 1000),
                              ((by0 + CHUNK) * 1000 - Y.ravel()) / (CHUNK * 1000)])
        tris = orient_up(pos, strip_tris(n, n))
        fl = lambda v: math.floor(v / 1000)
        sides = [((bx, fl(ya - 0.5)), np.arange(n)), ((fl(xa + s + 0.5), by), np.arange(n) * n + n - 1),
                 ((bx, fl(ya + s + 0.5)), (n - 1) * n + np.arange(n)), ((fl(xa - 0.5), by), np.arange(n) * n)]
        P, U, T = [pos], [uv], [tris]
        cnt = len(pos)
        for nb, e in sides:
            if not inner(*nb):
                continue
            top = pos[e]; bot = top.copy(); bot[:, 1] -= 40.0
            m = len(e); t = []
            for i in range(m - 1):
                a, b, c, d = cnt + i, cnt + i + 1, cnt + m + i, cnt + m + i + 1
                t += [[a, b, c], [b, d, c], [a, c, b], [b, c, d]]      # dos caras
            P.append(np.vstack([top, bot])); U.append(np.vstack([uv[e], uv[e]])); T.append(np.array(t))
            cnt += 2 * m
        pos = np.vstack(P)
        return pos, np.clip(np.vstack(U), 0, 1), np.vstack(T)

    def radius(pos):
        c = (pos.min(0) + pos.max(0)) / 2
        return np.sqrt(((pos - c) ** 2).sum(1)).max()

    out = []
    for bx0, by0, blks in chunks():
        for bx, by in blks:
            m = grid(bx0, by0, bx, by, bx * 1000.0, by * 1000.0, 1000.0)
            if radius(m[0]) < 780:
                out.append((f"HORIZON_{bx}_{by}", *m, (bx0, by0)))
                continue
            for j in range(2):
                for i in range(2):
                    m = grid(bx0, by0, bx, by, bx * 1000.0 + i * 500, by * 1000.0 + j * 500, 500.0)
                    out.append((f"HORIZON_{bx}_{by}_{i}{j}", *m, (bx0, by0)))
    return out


def main():
    if not ON:
        raise SystemExit("este mapa no tiene HORIZON en la config")
    cs = chunks()
    area = sum(len(b) for _, _, b in cs)
    print(f"anillo de {KM} km: {len(cs)} piezas de {CHUNK} km, {area} km², relieve a {RES:.0f} m, foto a {PX} px/km")
    fetch_dem()
    fetch_ortho()


if __name__ == "__main__":
    main()
