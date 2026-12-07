"""F4 · Viñedo en 3D: hileras de cepas otoñales junto a las carreteras.

Parcelas: detectadas en la ortofoto PNOA por la periodicidad de las hileras (FFT local en ventanas de 31 m)
y agrupadas por orientación; para cada parcela, FFT de toda la parcela -> dirección, marco y fase, de modo que
las cepas 3D caen sobre las hileras de la foto. Las parcelas landuse=vineyard de OSM sin hileras visibles se
completan con el eje largo de la parcela.

Uso:  .venv\\Scripts\\python.exe tools\\vineyards.py
Salida: maps/<id>/build/vines/rows.npz (hileras), maps/<id>/build/vines/vines.dds (+ preview), maps/<id>/build/vines/mask.npz
        (máscara de viñedo para no poner árboles dentro), maps/<id>/out/vines_map.png
Lo usa tools/build_track.py (vine_groups, in_vineyard).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from pyproj import Transformer
from scipy.ndimage import binary_erosion, map_coordinates
from scipy.spatial import cKDTree

import dds
import widthmap
from trees import load_dem

import mapcfg as _M

ROOT = Path(__file__).resolve().parents[1]
OUT = _M.BUILD / "vines"
PNOA = _M.PNOA
OSM = _M.OSM
NET = _M.network()
WIN = NET["window"]
HW = {"primary": 4.25, "secondary": 3.0, "tertiary": 2.9}

BAND = (7.0, 130.0)       # m desde el borde de la calzada en los que se ponen cepas 3D
STEP = 3.0                # m entre vértices a lo largo de la hilera
HEADLAND = 2.0            # cabecera libre dentro de la parcela (m)
PX = 1000.0 / 2048        # m por píxel de la ortofoto
VINE_H = 1.25             # altura de la cepa con hoja (m)
TEX_LEN = 4.8             # m de hilera que cubre la textura (4 cepas cada 1,2 m)
# límites del viñedo del mapa (maps/<id>/config.py, VINEYARDS): cota máxima y línea al sur de la cual hay viña
_VY = getattr(_M.C, "VINEYARDS", None) or {}
VINE_MAX_Z = _VY.get("max_z", 1e9)
CREST_UTM = _VY.get("south_of")
NBX = int(-(-WIN["w"] // 1000)); NBY = int(-(-WIN["h"] // 1000))


def south_of_crest(x, y):
    """x, y locales de la ventana -> True al sur de la cresta de la sierra."""
    if not CREST_UTM:
        return np.ones(np.shape(x), bool)
    cx = np.array([c[0] for c in CREST_UTM]) - WIN["x0"]; cy = np.array([c[1] for c in CREST_UTM]) - WIN["y0"]
    return np.asarray(y) < np.interp(np.asarray(x), cx, cy)
HALF_W = 0.18             # media anchura de la cepa: dos cintas paralelas
MAX_VERTS = 60000
TILE = 250.0


# ------------------------------------------------------------------------------ parcelas
def parcels():
    tr = _M.to_utm()
    out = []
    for e in json.loads(OSM.read_text(encoding="utf-8"))["elements"]:
        if e.get("tags", {}).get("landuse") != "vineyard" or "geometry" not in e:
            continue
        lon = [g["lon"] for g in e["geometry"]]; lat = [g["lat"] for g in e["geometry"]]
        x, y = tr.transform(lon, lat)
        p = np.column_stack([np.array(x) - WIN["x0"], np.array(y) - WIN["y0"]])
        if len(p) >= 4:
            out.append((int(e["id"]), p))
    return out


_BLK = {}


def ortho(x0, y0, x1, y1):
    """Luminancia de la ortofoto (0,49 m/px) para el rectángulo local dado (fila 0 = norte)."""
    c0, c1 = int(np.floor(x0 / PX)), int(np.ceil(x1 / PX))
    r0, r1 = int(np.floor(-y1 / PX)), int(np.ceil(-y0 / PX))       # filas crecen hacia el sur
    img = np.full((r1 - r0, c1 - c0), np.nan, np.float32)
    for by in range(int(np.floor(y0 / 1000)), int(np.floor(y1 / 1000)) + 1):
        for bx in range(int(np.floor(x0 / 1000)), int(np.floor(x1 / 1000)) + 1):
            a = _load_blk(bx, by)
            if a is None:
                continue
            # píxel global (columna, fila) del bloque
            gc0 = bx * 2048; gr0 = -(by + 1) * 2048
            cs0, cs1 = max(c0, gc0), min(c1, gc0 + 2048); rs0, rs1 = max(r0, gr0), min(r1, gr0 + 2048)
            if cs0 < cs1 and rs0 < rs1:
                img[rs0 - r0:rs1 - r0, cs0 - c0:cs1 - c0] = a[rs0 - gr0:rs1 - gr0, cs0 - gc0:cs1 - gc0]
    return img, c0 * PX, -r0 * PX        # imagen, x del borde oeste, y del borde norte


def poly_mask(poly, x_w, y_n, shape):
    im = Image.new("L", (shape[1], shape[0]), 0)
    pts = [((x - x_w) / PX, (y_n - y) / PX) for x, y in poly]
    ImageDraw.Draw(im).polygon(pts, fill=1)
    return np.asarray(im).astype(bool)


def row_direction(poly):
    """(dirección unitaria de las hileras, separación m, confianza) a partir de la ortofoto."""
    x0, y0 = poly.min(0); x1, y1 = poly.max(0)
    img, x_w, y_n = ortho(x0, y0, x1, y1)
    m = poly_mask(poly, x_w, y_n, img.shape) & np.isfinite(img)
    m = binary_erosion(m, iterations=6)
    # eje largo de la parcela como alternativa
    c = poly - poly.mean(0)
    w, v = np.linalg.eigh(c.T @ c)
    axis = v[:, 1]
    if m.sum() < 400:
        return axis, 2.7, 0.0
    lum = np.where(m, img - img[m].mean(), 0.0)
    n = int(2 ** np.ceil(np.log2(max(lum.shape) + 1)))
    n = max(n, 128)
    F = np.abs(np.fft.fftshift(np.fft.fft2(lum, (n, n)))) ** 2
    f = np.fft.fftshift(np.fft.fftfreq(n, PX))           # ciclos por metro
    FX, FY = np.meshgrid(f, f)
    R = np.hypot(FX, FY)
    ring = (R > 1 / 3.8) & (R < 1 / 1.9)
    if not ring.any():
        return axis, 2.7, 0.0
    vals = np.where(ring, F, 0)
    k = np.unravel_index(np.argmax(vals), vals.shape)
    conf = vals[k] / (F[ring].mean() + 1e-9)
    kx, ky = FX[k], -FY[k]                               # fila hacia el sur -> norte positivo
    kn = np.hypot(kx, ky)
    if conf < 8:
        return axis, 2.7, float(conf)
    d = np.array([-ky, kx]) / kn                         # hileras perpendiculares al vector de onda
    return d, float(np.clip(1 / kn, 2.2, 3.4)), float(conf)


# ------------------------------------------------------------------------------ hileras
def rows_for(poly, d, spacing, road_tree, road_hw, rng):
    """Segmentos de hilera (polilíneas cada STEP m) dentro de la parcela y de la banda junto a la carretera."""
    x0, y0 = poly.min(0) - 2; x1, y1 = poly.max(0) + 2
    res = 0.5
    W = int((x1 - x0) / res) + 1; H = int((y1 - y0) / res) + 1
    im = Image.new("L", (W, H), 0)
    ImageDraw.Draw(im).polygon([((x - x0) / res, (y1 - y) / res) for x, y in poly], fill=1)
    inside = binary_erosion(np.asarray(im).astype(bool), iterations=int(HEADLAND / res))
    if not inside.any():
        return []
    nrm = np.array([-d[1], d[0]])
    c = poly.mean(0)
    proj_n = (poly - c) @ nrm; proj_d = (poly - c) @ d
    offs = np.arange(proj_n.min() + spacing * rng.random(), proj_n.max(), spacing)
    ts = np.arange(proj_d.min(), proj_d.max() + STEP, STEP)
    out = []
    for o in offs:
        P = c + o * nrm + ts[:, None] * d
        ci = ((P[:, 0] - x0) / res).astype(int); ri = ((y1 - P[:, 1]) / res).astype(int)
        ok = (ci >= 0) & (ci < W) & (ri >= 0) & (ri < H)
        ok[ok] = inside[ri[ok], ci[ok]]
        if not ok.any():
            continue
        dist, ii = road_tree.query(P, distance_upper_bound=BAND[1] + 10)
        clear = dist - road_hw[np.minimum(ii, len(road_hw) - 1)]
        ok &= np.isfinite(dist) & (clear > BAND[0]) & (clear < BAND[1])
        idx = np.flatnonzero(ok)
        if len(idx) < 2:
            continue
        for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
            if len(r) >= 2:
                out.append(P[r])
    return out


# ------------------------------------------------------------------------------ textura
def tex_vines(seed=5):
    """Dos franjas de 1024x256 (4,8 m x 1,25 m): tempranillo rojizo y uva blanca dorada, cordón en espaldera."""
    rng = np.random.default_rng(seed)
    w, h = 1024, 256
    out = np.zeros((2 * h, w, 4), np.float32)
    palettes = [
        [((0.52, 0.10, 0.07), 3), ((0.66, 0.18, 0.08), 3), ((0.74, 0.36, 0.10), 2), ((0.80, 0.56, 0.16), 1.2),
         ((0.42, 0.40, 0.14), 0.8)],
        [((0.84, 0.66, 0.20), 3), ((0.76, 0.52, 0.14), 2.5), ((0.62, 0.50, 0.16), 1.5), ((0.68, 0.26, 0.09), 0.6),
         ((0.46, 0.44, 0.15), 1.0)],
    ]
    yy, xx = np.mgrid[0:h, 0:w]
    for s, pal in enumerate(palettes):
        rgb = np.zeros((h, w, 3), np.float32); a = np.zeros((h, w), np.float32)
        cols = np.array([p[0] for p in pal]); wts = np.array([p[1] for p in pal]); wts /= wts.sum()
        # tronco y cordón
        for k in range(4):
            xc = 128 + 256 * k + rng.normal(0, 10)
            for y in range(150, h):
                xo = xc + 4 * np.sin(y / 17 + k) + rng.normal(0, 0.6)
                wdt = 6 + 3 * (y - 150) / 106
                sel = np.abs(np.arange(w) - xo) < wdt
                rgb[y, sel] = np.array((0.26, 0.21, 0.17)) * (0.8 + 0.4 * rng.random())
                a[y, sel] = 1
            for side in (-1, 1):
                for x in range(0, 120):
                    xi = int(xc + side * x) % w
                    yi = int(150 - 6 * np.sin(x / 40) + rng.normal(0, 0.4))
                    rgb[yi - 3:yi + 3, xi] = (0.28, 0.22, 0.17); a[yi - 3:yi + 3, xi] = 1
        # hojas: discos con borde oscuro, más densos alrededor del cordón
        # densidad variable a lo largo de la hilera (cepas más o menos deshojadas) y copa redondeada
        dens = 0.55 + 0.45 * np.sin(np.linspace(0, 2 * np.pi * 3, w, endpoint=False) + rng.uniform(0, 6)) ** 2
        for _ in range(2100):
            xc = rng.uniform(0, w)
            if rng.random() > dens[int(xc)]:
                continue
            r = rng.uniform(6, 13)
            top = 22 + 16 * np.cos((xc % 256) / 256 * 2 * np.pi) ** 2      # copa más alta sobre cada cepa
            yc = np.clip(rng.normal(100, 34), top + r, 178)
            base = cols[rng.choice(len(cols), p=wts)] * (0.72 + 0.45 * rng.random())
            base = base.mean() + (base - base.mean()) * 0.85
            light = 0.75 + 0.45 * (1 - yc / 180)
            x0i, x1i = int(xc - r - 1), int(xc + r + 2); y0i, y1i = int(max(yc - r - 1, 0)), int(min(yc + r + 2, h))
            xs = np.arange(x0i, x1i); xw = xs % w
            dy = (np.arange(y0i, y1i)[:, None] - yc); dx = (xs[None, :] - xc)
            dd = np.hypot(dx, dy * 1.1) / r
            lobe = 1 + 0.18 * np.cos(5 * np.arctan2(dy, dx))       # silueta lobulada de hoja de vid
            m = dd < lobe * 0.95
            shade = np.clip(light * (1.05 - 0.35 * dd), 0, 1.3)[..., None] * base
            sub = rgb[y0i:y1i][:, xw]; suba = a[y0i:y1i][:, xw]
            sub[m] = shade[m]; suba[m] = 1
            rgb[y0i:y1i, xw] = sub; a[y0i:y1i, xw] = suba
        # sangrado de color bajo la parte transparente
        mean = (rgb * a[..., None]).sum((0, 1)) / max(a.sum(), 1)
        rgb = np.where(a[..., None] > 0, rgb, mean)
        out[s * h:(s + 1) * h, :, :3] = np.clip(rgb, 0, 1); out[s * h:(s + 1) * h, :, 3] = a
    return (out * 255).astype(np.uint8)


# ------------------------------------------------------------------------------ detección en la ortofoto
WN, CSTP = 64, 16          # ventana FFT (px, 31 m) y paso de celda (px, 7,8 m)
NCELL = 2048 // CSTP       # celdas por bloque de 1 km
SC_MIN, FR_MIN = 40.0, 0.45   # pico/media en el anillo de 1,6-3,8 m y fracción de energía en ese anillo
ANG_TOL = np.radians(12)   # celdas vecinas de la misma parcela: orientación parecida


def _block_padded(bx, by, pad=32):
    a = _load_blk(bx, by)
    if a is None:
        return None
    out = np.pad(a, pad, mode="reflect")
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            nb = _load_blk(bx + dx, by + dy)
            if nb is None:
                continue
            # filas: by+1 está al norte (arriba)
            rs = slice(0, pad) if dy == 1 else slice(pad + 2048, 2 * pad + 2048) if dy == -1 else slice(pad, pad + 2048)
            cs = slice(0, pad) if dx == -1 else slice(pad + 2048, 2 * pad + 2048) if dx == 1 else slice(pad, pad + 2048)
            nr = slice(2048 - pad, 2048) if dy == 1 else slice(0, pad) if dy == -1 else slice(0, 2048)
            nc = slice(2048 - pad, 2048) if dx == -1 else slice(0, pad) if dx == 1 else slice(0, 2048)
            out[rs, cs] = nb[nr, nc]
    return out


def _load_blk(bx, by):
    if (bx, by) not in _BLK:
        f = PNOA / f"blk_{bx}_{by}.jpg"
        a = np.asarray(Image.open(f).convert("L")).astype(np.float32) / 255 if f.exists() else None
        _BLK[(bx, by)] = a if a is not None and a.shape[0] == 2048 else None
    return _BLK[(bx, by)]


def detect_block(args):
    """Celdas de 7,8 m del bloque: (es viñedo, ángulo del vector de onda mod pi) solo donde `want`."""
    bx, by, want = args
    from numpy.lib.stride_tricks import sliding_window_view
    _BLK.clear()                                  # cada proceso solo guarda los bloques del trabajo actual
    a = _block_padded(bx, by)
    vine = np.zeros((NCELL, NCELL), bool); ang = np.zeros((NCELL, NCELL), np.float32)
    if a is None or not want.any():
        return bx, by, vine, ang
    win = sliding_window_view(a, (WN, WN))[8::CSTP, 8::CSTP][:NCELL, :NCELL]
    han = np.outer(np.hanning(WN), np.hanning(WN)).astype(np.float32)
    f = np.fft.fftfreq(WN)
    FX, FY = np.meshgrid(f, f)
    R = np.hypot(FX, FY)
    ring = (R > PX / 3.8) & (R < PX / 1.6)
    outer = R > 0.02
    angs = np.arctan2(-FY[ring], FX[ring]) % np.pi          # fila hacia el sur -> norte positivo
    idx = np.argwhere(want)
    for c0 in range(0, len(idx), 1000):
        ii = idx[c0:c0 + 1000]
        w = win[ii[:, 0], ii[:, 1]]
        w = (w - w.mean((1, 2), keepdims=True)) * han
        F = (np.abs(np.fft.fft2(w)) ** 2).astype(np.float32)
        Fr = F[:, ring]
        k = Fr.argmax(1)
        sc = Fr[np.arange(len(k)), k] / (Fr.mean(1) + 1e-9)
        fr = Fr.sum(1) / (F[:, outer].sum(1) + 1e-9)
        vine[ii[:, 0], ii[:, 1]] = (sc > SC_MIN) & (fr > FR_MIN)
        ang[ii[:, 0], ii[:, 1]] = angs[k]
    return bx, by, vine, ang


def detect(road, hw, dem):
    """Rejilla global de celdas (filas desde el norte de la ventana, columnas desde el oeste)."""
    from concurrent.futures import ProcessPoolExecutor
    V = np.zeros((NBY * NCELL, NBX * NCELL), bool); A = np.zeros((NBY * NCELL, NBX * NCELL), np.float32)
    jobs = []
    cs = (np.arange(NCELL) * CSTP + 8) * PX               # centro de celda (m) dentro del bloque
    for by in range(NBY):
        for bx in range(NBX):
            X = bx * 1000 + cs[None, :] * np.ones((NCELL, 1)); Y = by * 1000 + 1000 - cs[:, None] * np.ones((1, NCELL))
            d, i = road.query(np.column_stack([X.ravel(), Y.ravel()]), distance_upper_bound=BAND[1] + 40)
            clear = d - hw[np.minimum(i, len(hw) - 1)]
            want = (np.isfinite(d) & (clear < BAND[1] + 25)).reshape(NCELL, NCELL)
            want &= (dem(X, Y) < VINE_MAX_Z) & south_of_crest(X, Y)
            if want.any():
                jobs.append((bx, by, want))
    with ProcessPoolExecutor(6) as ex:
        for bx, by, v, a in ex.map(detect_block, jobs):
            r0 = (NBY - 1 - by) * NCELL; c0 = bx * NCELL
            V[r0:r0 + NCELL, c0:c0 + NCELL] = v; A[r0:r0 + NCELL, c0:c0 + NCELL] = a
    return V, A


def fields(V, A, min_cells=6):
    """Parcelas: componentes conexas de celdas de viñedo con orientación parecida."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    ny, nx = V.shape
    ids = np.arange(ny * nx).reshape(ny, nx)
    rows, cols = [], []
    for (a, b) in (((slice(None), slice(0, -1)), (slice(None), slice(1, None))),
                   ((slice(0, -1), slice(None)), (slice(1, None), slice(None)))):
        da = np.abs(A[a] - A[b]); da = np.minimum(da, np.pi - da)
        ok = V[a] & V[b] & (da < ANG_TOL)
        rows.append(ids[a][ok]); cols.append(ids[b][ok])
    r = np.concatenate(rows); c = np.concatenate(cols)
    g = coo_matrix((np.ones(len(r)), (r, c)), shape=(ny * nx, ny * nx))
    _, lab = connected_components(g, directed=False)
    lab = lab.reshape(ny, nx)
    lab = np.where(V, lab, -1)
    uniq, cnt = np.unique(lab[lab >= 0], return_counts=True)
    good = uniq[cnt >= min_cells]
    out = []
    flat = lab.ravel()
    order = np.argsort(flat, kind="stable")
    sf = flat[order]
    for u in good:
        a_, b_ = np.searchsorted(sf, u), np.searchsorted(sf, u, side="right")
        cells = np.column_stack(np.unravel_index(order[a_:b_], (ny, nx)))
        out.append(cells)
    return out


SUB = 8                    # subparcela de ajuste: 8 x 8 celdas (~62 m); las hileras curvan y las parcelas vecinas giran


def _fit(img, inside, n_min=256):
    """Pico del espectro dentro de la máscara: (u, v) en ciclos/píxel refinados y fase de las cepas, o None."""
    if inside.sum() < 1200:
        return None
    lum = np.where(inside, img - img[inside].mean(), 0.0)
    n = int(min(1024, max(n_min, 2 ** np.ceil(np.log2(2 * max(lum.shape))))))
    F = np.fft.fft2(lum, (n, n)); P = np.abs(F) ** 2
    f = np.fft.fftfreq(n)
    FX, FY = np.meshgrid(f, f)
    R = np.hypot(FX, FY)
    ring = (R > PX / 3.8) & (R < PX / 1.6)
    vals = np.where(ring, P, 0)
    vi, ui = np.unravel_index(np.argmax(vals), vals.shape)
    if vals[vi, ui] / (P[ring].mean() + 1e-9) < 20:
        return None
    def para(lm, l0, lp):
        den = lm - 2 * l0 + lp
        return 0.0 if den >= 0 else float(np.clip(0.5 * (lm - lp) / den, -0.5, 0.5))
    lg = np.log(P + 1e-9)
    du = para(lg[vi, (ui - 1) % n], lg[vi, ui], lg[vi, (ui + 1) % n])
    dv = para(lg[(vi - 1) % n, ui], lg[vi, ui], lg[(vi + 1) % n, ui])
    u = f[ui] + du / n; v = f[vi] + dv / n
    rr, cc = np.nonzero(inside)
    phi = np.angle(np.sum(lum[rr, cc] * np.exp(-2j * np.pi * (u * cc + v * rr))))
    return u, v, phi


def _lines(region, fit, x_w, y_n, road, hw):
    """Hileras (cepas oscuras: 2*pi*(u c + v r) + phi = pi) dentro de `region` (máscara en píxeles del recorte)."""
    u, v, phi = fit
    hpx, wpx = region.shape
    kx, ky = u / PX, -v / PX                       # x = x_w + (c+0,5)PX ; y = y_n - (r+0,5)PX
    kn = np.hypot(kx, ky)
    if not (2.0 <= 1 / kn <= 3.9):
        return []
    khat = np.array([kx, ky]) / kn
    d = np.array([-khat[1], khat[0]])
    C = (np.pi - phi) / (2 * np.pi) + 0.5 * (u + v) + kx * x_w + ky * y_n
    rr, cc = np.nonzero(region)
    corners = np.column_stack([x_w + np.array([cc.min(), cc.max() + 1]) * PX, y_n - np.array([rr.min(), rr.max() + 1]) * PX])
    corners = np.array([[corners[i, 0], corners[j, 1]] for i in (0, 1) for j in (0, 1)])
    proj = corners @ np.array([kx, ky])
    dproj = corners @ d
    ts = np.arange(dproj.min(), dproj.max() + STEP, STEP)
    out = []
    for mm in np.arange(np.floor(proj.min() - C), np.ceil(proj.max() - C) + 1):
        Pp = (C + mm) / kn * khat + ts[:, None] * d
        ci = np.floor((Pp[:, 0] - x_w) / PX).astype(int); ri = np.floor((y_n - Pp[:, 1]) / PX).astype(int)
        ok = (ci >= 0) & (ci < wpx) & (ri >= 0) & (ri < hpx)
        ok[ok] = region[ri[ok], ci[ok]]
        if ok.sum() < 2:
            continue
        dist, ii = road.query(Pp, distance_upper_bound=BAND[1] + 10)
        clear = dist - hw[np.minimum(ii, len(hw) - 1)]
        ok &= np.isfinite(dist) & (clear > BAND[0]) & (clear < BAND[1])
        idx = np.flatnonzero(ok)
        for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
            if len(r) >= 2:
                seg = Pp[r]
                # alargar medio paso en cada extremo para que las subparcelas vecinas empalmen
                seg = np.vstack([seg[0] - d * STEP / 2, seg, seg[-1] + d * STEP / 2])
                out.append(seg)
    return out


def field_rows(cells, road, hw, tracks, rng):
    """Hileras de una parcela detectada: máscara suavizada (0,49 m/px) y, por subparcelas de ~62 m, FFT para
    dirección, separación y fase (las cepas 3D caen sobre las hileras oscuras de la foto)."""
    from scipy.ndimage import gaussian_filter
    r0, c0 = cells.min(0); r1, c1 = cells.max(0) + 1
    m = 2                                                    # margen en celdas
    pr0, pc0 = (r0 - m) * CSTP, (c0 - m) * CSTP              # píxel global (fila desde el norte de la ventana)
    hpx, wpx = (r1 - r0 + 2 * m) * CSTP, (c1 - c0 + 2 * m) * CSTP
    x_w = pc0 * PX; y_n = NBY * 1000 - pr0 * PX
    img, _, _ = ortho(x_w, y_n - hpx * PX, x_w + wpx * PX, y_n)
    img = img[:hpx, :wpx]
    if img.shape != (hpx, wpx):
        return []
    cm = np.zeros((r1 - r0 + 2 * m, c1 - c0 + 2 * m), np.float32)
    cm[cells[:, 0] - r0 + m, cells[:, 1] - c0 + m] = 1
    fine = gaussian_filter(np.kron(cm, np.ones((CSTP, CSTP), np.float32)), 5) > 0.5
    if tracks:                                               # caminos de OSM fuera (5 m)
        im = Image.new("L", (wpx, hpx), 0); dr = ImageDraw.Draw(im)
        for t in tracks:
            if t[:, 0].max() < x_w or t[:, 0].min() > x_w + wpx * PX or t[:, 1].max() < y_n - hpx * PX or t[:, 1].min() > y_n:
                continue
            dr.line([((x - x_w) / PX, (y_n - y) / PX) for x, y in t], fill=1, width=int(5 / PX))
        fine &= ~np.asarray(im).astype(bool)
    fine &= np.isfinite(img)
    inside = binary_erosion(fine, iterations=int(HEADLAND / PX))
    if inside.sum() < 200:
        return []
    img = np.nan_to_num(img)
    whole = _fit(img, inside)
    out = []
    S = SUB * CSTP
    for a in range(0, hpx, S):
        for b in range(0, wpx, S):
            region = np.zeros_like(inside); region[a:a + S, b:b + S] = inside[a:a + S, b:b + S]
            if region.sum() < 100:
                continue
            # ajuste con un poco de contexto (subparcela + 16 px) dentro de la misma parcela
            ctx = np.zeros_like(inside); ctx[max(a - 16, 0):a + S + 16, max(b - 16, 0):b + S + 16] = 1
            fit = _fit(img, inside & ctx) or whole
            if fit is None:
                continue
            out += _lines(region, fit, x_w, y_n, road, hw)
    return out


def osm_lines(kinds=("track", "service", "unclassified", "residential", "living_street")):
    tr = _M.to_utm()
    out = []
    for e in json.loads(OSM.read_text(encoding="utf-8"))["elements"]:
        if e.get("tags", {}).get("highway") in kinds and "geometry" in e:
            x, y = tr.transform([g["lon"] for g in e["geometry"]], [g["lat"] for g in e["geometry"]])
            out.append(np.column_stack([np.array(x) - WIN["x0"], np.array(y) - WIN["y0"]]))
    return out


# ------------------------------------------------------------------------------ principal
def build():
    OUT.mkdir(parents=True, exist_ok=True)
    pts = np.vstack([np.array(s["pts"]) for s in NET["strokes"]])
    hw = np.concatenate([widthmap.halfwidths(s["ref"], s["pts"], HW[s["cls"]]) for s in NET["strokes"]])
    road = cKDTree(pts)
    rng = np.random.default_rng(21)
    polys = parcels()
    tracks = osm_lines()
    print(f"parcelas de viñedo en OSM: {len(polys)}; caminos OSM: {len(tracks)}")
    V, A = detect(road, hw, load_dem())
    flds = fields(V, A)
    print(f"celdas de viñedo detectadas en la ortofoto: {V.sum()} ({V.sum() * (CSTP * PX) ** 2 / 1e4:.0f} ha); parcelas: {len(flds)}")

    rows, info = [], []
    for cells in flds:
        variant = 0 if rng.random() < 0.75 else 1
        for seg in field_rows(cells, road, hw, tracks, rng):
            rows.append(seg); info.append((variant, rng.random()))
    n_det = len(rows)
    # parcelas OSM sin hileras visibles en la foto (cepas jóvenes, en vaso...): eje largo de la parcela
    def covered(p):
        c = ((p[:, 0]) / (CSTP * PX)).astype(int); r = ((NBY * 1000 - p[:, 1]) / (CSTP * PX)).astype(int)
        ok = (c >= 0) & (c < V.shape[1]) & (r >= 0) & (r < V.shape[0])
        return ok.any() and V[r[ok], c[ok]].mean() > 0.3
    for pid, p in polys:
        dmin, _ = road.query(p.mean(0))
        rad = np.linalg.norm(p - p.mean(0), axis=1).max()
        if dmin - rad > BAND[1] + 10 or covered(p):
            continue
        d, spacing, conf = row_direction(p)
        variant = 0 if rng.random() < 0.75 else 1
        for seg in rows_for(p, d, spacing, road, hw, rng):
            rows.append(seg); info.append((variant, rng.random()))
    if not rows:
        raise SystemExit("sin hileras")
    lens = np.array([len(r) for r in rows])
    total = sum(np.linalg.norm(np.diff(r, axis=0), axis=1).sum() for r in rows)
    print(f"hileras: {len(rows)} ({n_det} de la ortofoto), {total / 1000:.1f} km de cepas")
    np.savez_compressed(OUT / "rows.npz", pts=np.vstack(rows), lens=lens, info=np.array(info))

    # máscara de viñedo a 2 m (detección + OSM) para quitar árboles mal detectados en las hileras
    mres = 2.0; mx0, my1 = -1000.0, WIN["h"] + 1000.0
    mnx, mny = int((WIN["w"] + 2000) / mres), int((WIN["h"] + 2000) / mres)
    mim = Image.new("L", (mnx, mny), 0); dr = ImageDraw.Draw(mim)
    for _, p in polys:
        dr.polygon([((x - mx0) / mres, (my1 - y) / mres) for x, y in p], fill=1)
    mask = np.asarray(mim).astype(bool)
    cs = CSTP * PX
    yy, xx = np.mgrid[0:mny, 0:mnx]
    X = mx0 + (xx + 0.5) * mres; Y = my1 - (yy + 0.5) * mres
    c = np.floor(X / cs).astype(int); r = np.floor((NBY * 1000 - Y) / cs).astype(int)
    ok = (c >= 0) & (c < V.shape[1]) & (r >= 0) & (r < V.shape[0])
    mask[ok] |= V[r[ok], c[ok]]
    np.savez_compressed(OUT / "mask.npz", mask=mask, x0=mx0, y1=my1, res=mres)

    tex = tex_vines()
    (OUT / "vines.dds").write_bytes(dds.encode_bc(tex, "DXT5"))
    Image.fromarray(tex).save(OUT / "vines_preview.png")
    preview(rows, polys)


def preview(rows, polys):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(12, 12), dpi=110)
    for _, p in polys:
        ax.fill(p[:, 0], p[:, 1], color="#e8d3b0", lw=0)
    for s in NET["strokes"]:
        q = np.array(s["pts"]); ax.plot(q[:, 0], q[:, 1], color="#333", lw=1)
    for r in rows:
        ax.plot(r[:, 0], r[:, 1], color="#8a1c10", lw=0.25)
    ax.set_xlim(0, WIN["w"]); ax.set_ylim(0, WIN["h"]); ax.set_aspect("equal")
    ax.set_title("Viñedo 3D (hileras) sobre parcelas OSM")
    fig.savefig(_M.OUT / "vines_map.png", bbox_inches="tight"); plt.close(fig)


# ------------------------------------------------------------------------------ para build_track
def in_vineyard():
    f = OUT / "mask.npz"
    if not f.exists():
        return None
    z = np.load(f)
    mask, x0, y1, res = z["mask"], float(z["x0"]), float(z["y1"]), float(z["res"])
    def f_(x, y):
        c = ((np.asarray(x) - x0) / res).astype(int); r = ((y1 - np.asarray(y)) / res).astype(int)
        ok = (c >= 0) & (c < mask.shape[1]) & (r >= 0) & (r < mask.shape[0])
        out = np.zeros(np.shape(x), bool)
        out[ok] = mask[r[ok], c[ok]]
        return out
    return f_


def vine_groups(L, zfun):
    """(nombre, pos, uv, tris, normales) por tesela de 250 m. Cada cepa: dos cintas verticales paralelas,
    doble cara con vértices propios, normales inclinadas hacia arriba (luz de follaje)."""
    z_ = np.load(OUT / "rows.npz")
    pts, lens, info = z_["pts"], z_["lens"], z_["info"]
    starts = np.r_[0, np.cumsum(lens)[:-1]]
    rows = [(pts[a:a + n], info[i]) for i, (a, n) in enumerate(zip(starts, lens))]
    buckets = {}
    for r, inf in rows:
        c = r.mean(0)
        buckets.setdefault((int(np.floor(c[0] / TILE)), int(np.floor(c[1] / TILE))), []).append((r, inf))
    for key in sorted(buckets):
        acc, cnt, part = [], 0, 0
        for r, (variant, phase) in buckets[key]:
            parts = _row_mesh(r, int(variant), float(phase), L, zfun)
            nv = sum(len(p[0]) for p in parts)
            if cnt + nv > MAX_VERTS and acc:
                yield _merge(f"VINES_{key[0]}_{key[1]}_{part}", acc); part += 1; acc, cnt = [], 0
            acc += parts; cnt += nv
        if acc:
            yield _merge(f"VINES_{key[0]}_{key[1]}_{part}", acc)


def _merge(name, parts):
    P, U, T, N, off = [], [], [], [], 0
    for p, u, t, n in parts:
        P.append(p); U.append(u); T.append(t + off); N.append(n); off += len(p)
    return name, np.vstack(P), np.vstack(U), np.vstack(T), np.vstack(N)


def _row_mesh(r, variant, phase, L, zfun):
    n = len(r)
    t = np.gradient(r, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True)
    left = np.column_stack([-t[:, 1], t[:, 0]])
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(r, axis=0), axis=1))]
    z = zfun(r[:, 0], r[:, 1])
    z = np.where(np.isfinite(z), z, np.nanmean(z) if np.isfinite(z).any() else 0) - 0.08
    v0, v1 = (0.5 * variant, 0.5 * variant + 0.5)
    out = []
    a = np.arange(n - 1)
    base_tris = np.vstack([np.column_stack([a * 2, a * 2 + 2, a * 2 + 1]), np.column_stack([a * 2 + 1, a * 2 + 2, a * 2 + 3])])
    for k, off in enumerate((-HALF_W, HALF_W)):
        q = r + off * left
        X, Z = L(q[:, 0], q[:, 1])
        pos = np.zeros((n, 2, 3)); uv = np.zeros((n, 2, 2))
        pos[:, 0] = np.column_stack([X, z, Z]); pos[:, 1] = np.column_stack([X, z + VINE_H, Z])
        u = s / TEX_LEN + phase + 0.5 * k
        uv[:, 0] = np.column_stack([u, np.full(n, v1 - 0.002)]); uv[:, 1] = np.column_stack([u, np.full(n, v0 + 0.002)])
        pos = pos.reshape(-1, 3); uv = uv.reshape(-1, 2)
        for face in (1, -1):
            tri = base_tris if face == 1 else base_tris[:, [0, 2, 1]]
            # normal coherente con el sentido de giro (cara frontal = cross(b-a, c-a)), inclinada hacia arriba
            g = np.cross(pos[tri[0, 1]] - pos[tri[0, 0]], pos[tri[0, 2]] - pos[tri[0, 0]])
            lk = np.repeat(np.column_stack([left[:, 0], -left[:, 1]]), 2, axis=0)   # 'left' en X/Z del KN5
            sgn = 1.0 if g[0] * lk[0, 0] + g[2] * lk[0, 1] >= 0 else -1.0
            nrm = np.column_stack([lk[:, 0] * sgn * 0.55, np.full(len(lk), 0.8), lk[:, 1] * sgn * 0.55])
            nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
            out.append((pos.copy(), uv.copy(), tri, nrm))
    return out


if __name__ == "__main__":
    build()
