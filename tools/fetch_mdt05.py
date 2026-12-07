"""Descarga el MDT de la ventana + 1 km de margen, en rejilla de 5 m.

Uso:  .venv\\Scripts\\python.exe tools\\fetch_mdt05.py [--map <id>]
Salida: maps/<id>/data/dem/mdt05.npy (fila 0 = sur) y mdt05_meta.json (x0, y0 = centro del píxel SO);
        con mar, además sea.npy (True = mar, misma rejilla).
Fuente (DEM_SOURCE en la config):
  "ign" (por defecto)  MDT05 del IGN (WCS ElevacionEPSG_5, suelo desnudo, 5 m; EPSG 25829/25830/25831).
  "tinitaly"           TINITALY 1.1 del INGV (Italia, 10 m, WCS en EPSG:32632, CC BY 4.0), remuestreado a 5 m con
                       spline cúbico. El mar no tiene dato: esos píxeles pasan a fondo marino (SEA_DEPTH de la
                       config: profundidad en la costa, pendiente y máximo) en vez de rellenarse con el vecino.
  "swiss+tinitaly"     swissALTI3D de swisstopo (2 m, STAC, caché en data/dem/swissalti3d) en Suiza y TINITALY en
                       Italia, fundidos en 200 m junto a la frontera; deja data/dem/swiss_mask.npy (Suiza = True)
                       para la ortofoto por zonas (ORTHO con where="swiss").
"""
import io
import json
import time
import urllib.request

import numpy as np
import tifffile

import mapcfg as _M

WIN = _M.WIN
SOURCE = getattr(_M.C, "DEM_SOURCE", "ign")
COVERAGE = "Elevacion" + _M.CRS.split(":")[1] + "_5"
URL = ("https://servicios.idee.es/wcs-inspire/mdt?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage"
       "&COVERAGEID={cov}&SUBSET=x({x0},{x1})&SUBSET=y({y0},{y1})&FORMAT=image/tiff")
TIN_URL = ("https://tinitaly.pi.ingv.it/TINItaly_1_1/wcs?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage"
           "&COVERAGEID=TINItaly_1_1__tinitaly_dem&SUBSET=E({x0},{x1})&SUBSET=N({y0},{y1})&FORMAT=image/tiff")
RES, M, TILE = 5.0, 1000.0, 5000.0
# fondo marino donde el MDT no tiene dato: profundidad (m) en la costa, bajada por m de distancia, máximo
SEA_DEPTH = getattr(_M.C, "SEA_DEPTH", dict(coast=1.0, slope=0.04, max=40.0))


def get(url):
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AssettoMapper-terrain-tool/0.1"})
            data = urllib.request.urlopen(req, timeout=180).read()
            return tifffile.imread(io.BytesIO(data)).astype(np.float32)
        except Exception as e:
            print(f"  reintento: {e}", flush=True); time.sleep(5 * (attempt + 1))
    raise SystemExit("no se pudo descargar el MDT")


def ign(x0, y0, x1, y1):
    """MDT05 del IGN (fila 0 = norte); los huecos se rellenan con el vecino."""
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
        print(f"  {bad.sum()} píxeles sin dato: se rellenan con el vecino")
        from scipy.ndimage import distance_transform_edt
        idx = distance_transform_edt(bad, return_distances=False, return_indices=True)
        out = out[tuple(idx)]
    return out


def tinitaly(x0, y0, x1, y1):
    """TINITALY 10 m (EPSG:32632) de la caja (CRS del mapa) -> rejilla de 5 m con centros en x0 + 2.5... (fila 0 =
    norte); NaN = sin dato (mar)."""
    from pyproj import Transformer
    from scipy.ndimage import distance_transform_edt, map_coordinates
    tr = Transformer.from_crs(_M.CRS, "EPSG:32632", always_xy=True)
    cx, cy = [np.array(v) for v in tr.transform([x0, x1, x0, x1], [y0, y0, y1, y1])]
    # caja en 32632 alineada a la rejilla de 10 m, con 30 m de margen para el spline
    ex0, ey0 = np.floor(cx.min() / 10) * 10 - 30, np.floor(cy.min() / 10) * 10 - 30
    ex1, ey1 = np.ceil(cx.max() / 10) * 10 + 30, np.ceil(cy.max() / 10) * 10 + 30
    T = 8000.0
    src = np.full((int(round((ey1 - ey0) / 10)), int(round((ex1 - ex0) / 10))), np.nan, np.float32)  # fila 0 = norte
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
    if sea.any():                                       # relleno solo para el spline: el mar se rehace después
        idx = distance_transform_edt(sea, return_distances=False, return_indices=True)
        filled = src[tuple(idx)]
    nx, ny = int((x1 - x0) / RES), int((y1 - y0) / RES)
    gx = x0 + RES / 2 + np.arange(nx) * RES
    gy = y1 - RES / 2 - np.arange(ny) * RES
    X, Y = np.meshgrid(gx, gy)
    sx, sy = tr.transform(X.ravel(), Y.ravel())
    col = (np.asarray(sx) - (ex0 + 5)) / 10            # centro del píxel (0, 0) de la fuente = (ex0 + 5, ey1 - 5)
    row = ((ey1 - 5) - np.asarray(sy)) / 10
    out = map_coordinates(filled, [row, col], order=3, mode="nearest").reshape(ny, nx).astype(np.float32)
    seam = map_coordinates(sea.astype(np.float32), [row, col], order=1, mode="nearest").reshape(ny, nx) > 0.5
    out[seam] = np.nan
    return out


STAC = "https://data.geo.admin.ch/api/stac/v0.9/collections/ch.swisstopo.swissalti3d/items"


def swiss(x0, y0, x1, y1):
    """swissALTI3D de swisstopo (2 m, suelo desnudo, LV95 EPSG:2056, datos abiertos OGD) de la caja (CRS del mapa),
    en teselas de 1 km por el catálogo STAC (la versión más reciente de cada una; guardadas en data/dem/swissalti3d
    para no repetir la descarga) -> rejilla de 5 m (fila 0 = norte); NaN fuera de Suiza."""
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
    print(f"  swissALTI3D: {len(best)} teselas de 1 km", flush=True)
    cache = _M.DEM / "swissalti3d"
    cache.mkdir(parents=True, exist_ok=True)
    ex = [int(t.split("-")[0]) for t in best]; ny_ = [int(t.split("-")[1]) for t in best]
    if not best:
        return None
    E0, E1, N0, N1 = min(ex) * 1000, (max(ex) + 1) * 1000, min(ny_) * 1000, (max(ny_) + 1) * 1000
    mos = np.full(((N1 - N0) // 2, (E1 - E0) // 2), np.nan, np.float32)     # 2 m, fila 0 = norte
    for i, (tile, (year, href)) in enumerate(sorted(best.items())):
        f = cache / href.rsplit("/", 1)[1]
        if not f.exists():
            for attempt in range(5):
                try:
                    req = urllib.request.Request(href, headers={"User-Agent": "AssettoMapper-terrain-tool/0.1"})
                    f.write_bytes(urllib.request.urlopen(req, timeout=180).read())
                    break
                except Exception as e:
                    print(f"  reintento {tile}: {e}", flush=True); time.sleep(5 * (attempt + 1))
        a = tifffile.imread(f).astype(np.float32)
        a[~(a > -100)] = np.nan
        e, n = (int(v) * 1000 for v in tile.split("-"))          # esquina SO de la tesela (km LV95)
        r0, c0 = (N1 - (n + 1000)) // 2, (e - E0) // 2
        mos[r0:r0 + a.shape[0], c0:c0 + a.shape[1]] = a[:500, :500]
        if i % 20 == 0:
            print(f"  swissALTI3D {i + 1}/{len(best)}", flush=True)
    valid = np.isfinite(mos)
    # de 2 m a 5 m: suavizado antes de muestrear (sin mezclar con los huecos)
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
    """Suiza con swissALTI3D, Italia con TINITALY; en una franja de `feather` m dentro de Suiza se funden."""
    from scipy.ndimage import distance_transform_edt
    sw = swiss(x0, y0, x1, y1)
    it = tinitaly(x0, y0, x1, y1)
    if sw is None:
        return it
    ok = np.isfinite(sw)
    _M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(_M.DEM / "swiss_mask.npy", ok[::-1].copy())        # misma rejilla que mdt05.npy (fila 0 = sur): ortofoto
    w = np.clip(distance_transform_edt(ok) * RES / feather, 0, 1)
    out = np.where(ok, sw, it)
    both = ok & np.isfinite(it)
    out[both] = (w * sw + (1 - w) * it)[both]
    print(f"  Suiza {ok.mean() * 100:.0f} % de la caja; diferencia en la junta: "
          f"{np.nanmedian(np.abs(sw - it)[both & (w < 0.2)]):.1f} m (mediana)", flush=True)
    if np.isnan(out).any():                                    # fuera de las dos fuentes: el vecino
        idx = distance_transform_edt(np.isnan(out), return_distances=False, return_indices=True)
        out = out[tuple(idx)]
    return out


def sea_floor(out):
    """Píxeles NaN (mar) -> fondo que baja desde la costa (SEA_DEPTH). Devuelve la máscara de mar."""
    from scipy.ndimage import distance_transform_edt
    sea = np.isnan(out)
    if sea.any():
        d = distance_transform_edt(sea) * RES
        out[sea] = -np.minimum(SEA_DEPTH["coast"] + d[sea] * SEA_DEPTH["slope"], SEA_DEPTH["max"])
        out[~sea] = np.maximum(out[~sea], 0.3)          # la tierra nunca bajo el nivel del mar
    return sea


def main():
    x0, y0 = WIN["x0"] - M, WIN["y0"] - M
    x1, y1 = WIN["x0"] + WIN["w"] + M, WIN["y0"] + WIN["h"] + M
    sea = None
    if SOURCE == "tinitaly":
        out = tinitaly(x0, y0, x1, y1)
        sea = sea_floor(out)[::-1].copy()
        source = "TINITALY 1.1 (INGV, CC BY 4.0), 10 m remuestreado a 5 m; mar = fondo generado"
    elif SOURCE == "swiss+tinitaly":
        out = swiss_tinitaly(x0, y0, x1, y1)
        source = "swissALTI3D (swisstopo, OGD) 2 m + TINITALY 1.1 (INGV, CC BY 4.0) 10 m, remuestreados a 5 m"
    elif SOURCE == "ign":
        out = ign(x0, y0, x1, y1)
        source = f"IGN MDT05 (WCS {COVERAGE}), suelo desnudo"
    else:
        raise SystemExit(f"DEM_SOURCE desconocido: {SOURCE}")
    out = out[::-1].copy()                              # fila 0 = sur
    _M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(_M.DEM_NPY, out)
    has_sea = bool(sea is not None and sea.any())
    if has_sea:
        np.save(_M.DEM / "sea.npy", sea)
    _M.DEM_META.write_text(json.dumps(dict(
        crs=_M.CRS, x0=x0 + RES / 2, y0=y0 + RES / 2, res=RES, shape=list(out.shape), window=WIN,
        sea=has_sea, source=source), indent=1), encoding="utf-8")
    print(f"MDT: {out.shape}, {out.min():.0f}-{out.max():.0f} m" + (f", mar {sea.mean() * 100:.0f} %" if has_sea else ""))


if __name__ == "__main__":
    main()
