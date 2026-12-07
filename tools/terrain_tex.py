"""F3 · Texturas del terreno por bloque de 1 km a partir de la ortofoto PNOA.

Para cada bloque genera:
  - color (txDiffuse): ortofoto con las carreteras modeladas borradas y gradación otoñal (SEASON = "autumn", por
    defecto) o casi sin tocar (SEASON = "summer": la foto de verano tal cual, con el suelo desnudo algo oscurecido).
  - máscara (txMask, RGBA): reparto del grano de detalle  R hierba · G tierra · B roca · A hojarasca.
Y las texturas de detalle comunes (grano casi neutro a partir de CC0 de ambientCG).

Uso:  .venv\\Scripts\\python.exe tools\\terrain_tex.py [--preview]
Salida: maps/<id>/build/tex/blk_<bx>_<by>_{d,m}.dds, detail_*.dds, maps/<id>/out/tex_preview.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, map_coordinates, zoom
from scipy.spatial import cKDTree

import corridor
import dds
import widthmap

import mapcfg as _M

ROOT = Path(__file__).resolve().parents[1]
PNOA = _M.PNOA
CC0 = _M.CC0
OUT = _M.BUILD / "tex"
NET = _M.network()
WIN = NET["window"]
ERASE = {"primary": 13.0, "secondary": 11.0, "tertiary": 10.0}   # m desde el eje a borrar de la foto

# granos de detalle: (carpeta, metros por repetición, mezcla de color original)
DETAILS = {"R": ("Grass004", 2.0, 0.30), "G": ("Ground109", 3.0, 0.30),
           "B": ("Rock058", 4.0, 0.30), "A": ("ScatteredLeaves008", 2.5, 0.35)}
GRAIN_MEAN = 0.82
SEASON = getattr(_M.C, "SEASON", "autumn")


def load_dem():
    meta = json.loads(_M.DEM_META.read_text(encoding="utf-8"))
    h = gaussian_filter(np.load(_M.DEM_NPY), 1.2)
    def sample(lx, ly):
        x = np.asarray(lx) + WIN["x0"]; y = np.asarray(ly) + WIN["y0"]
        return map_coordinates(h, [(y - meta["y0"]) / meta["res"], (x - meta["x0"]) / meta["res"]], order=1, mode="nearest")
    return sample


def road_tree(sample=None):
    pts, rad = [], []
    surf = None
    if sample is not None:                            # túneles: sobre ellos la ortofoto se queda como está
        import structures
        surf = structures.surface_mask(sample)
    for k, s in enumerate(NET["strokes"]):
        p = np.array(s["pts"])
        r = np.maximum(ERASE[s["cls"]], widthmap.halfwidths(s["ref"], p, 0.0) + 6.0)   # anchos medidos
        if surf is not None:
            p, r = p[surf[k]], r[surf[k]]
        pts.append(p); rad.append(r)
    return cKDTree(np.vstack(pts)), np.concatenate(rad)


def smoothstep(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def value_noise(shape, cells, seed):
    rng = np.random.default_rng(abs(int(seed)) + 1000)   # bloques del anillo exterior tienen índices negativos
    g = rng.random((cells + 1, cells + 1))
    return np.clip(zoom(g, (shape[0] / (cells + 1), shape[1] / (cells + 1)), order=3), 0, 1)[: shape[0], : shape[1]]


def rgb_to_hsv(c):
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    mx, mn = c.max(-1), c.min(-1)
    d = mx - mn + 1e-6
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) / 6
    return h, d / (mx + 1e-6), mx


def hsv_to_rgb(h, s, v):
    i = np.floor(h * 6).astype(int) % 6
    f = h * 6 - np.floor(h * 6)
    p, q, t = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
    out = np.zeros(h.shape + (3,))
    for k, (r, g, b) in enumerate([(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)]):
        m = i == k
        out[m, 0], out[m, 1], out[m, 2] = r[m], g[m], b[m]
    return out


DESHADOW = bool(getattr(_M.C, "DESHADOW", False))


def deshadow_gain(lum, bx, by, size_m, sample, g=128):
    """Ganancia (g x g, fila 0 = norte) que quita de la ortofoto el sombreado del relieve: el sol de la foto se estima
    en el bloque (el que mejor explica la luminancia con las normales del MDT), se calcula la iluminación directa y
    la sombra arrojada por el monte (marcha hacia el sol hasta 2 km) y se divide por ella, normalizada a la media.
    None si el bloque no tiene relieve que lo explique."""
    px = size_m / g
    cols = bx * 1000 + (np.arange(g) + 0.5) * px
    rows = by * 1000 + size_m - (np.arange(g) + 0.5) * px
    GX, GY = np.meshgrid(cols, rows)
    Z = sample(GX, GY)
    d_row, d_col = np.gradient(Z, px)
    nx, ny = -d_col, d_row                              # -dZ/dx, -dZ/dy (fila hacia el sur)
    nn = np.sqrt(nx ** 2 + ny ** 2 + 1)
    Y = np.asarray(Image.fromarray((np.clip(lum, 0, 1) * 255).astype(np.uint8)).resize((g, g), Image.BOX)) / 255.0
    if Y.std() < 0.03:
        return None
    best = None
    for el in (25, 35, 45, 55, 65):
        for az in range(0, 360, 15):
            a, e = np.radians(az), np.radians(el)
            s = np.array([np.sin(a) * np.cos(e), np.cos(a) * np.cos(e), np.sin(e)])
            sh = np.clip((nx * s[0] + ny * s[1] + s[2]) / nn, 0, 1)
            c = np.corrcoef(sh.ravel(), Y.ravel())[0, 1]
            if np.isfinite(c) and (best is None or c > best[0]):
                best = (c, az, el, sh)
    if best is None or best[0] < 0.3:
        return None
    c, az, el, sh = best
    a, e = np.radians(az), np.radians(el)
    lit = np.ones_like(Z, bool)
    for d in np.arange(10.0, 2000.0, 10.0):             # sombra arrojada: el monte tapa el sol
        zt = sample(GX + d * np.sin(a), GY + d * np.cos(a))
        lit &= zt < Z + d * np.tan(e)
    L = sh * lit
    A = np.column_stack([np.ones(L.size), L.ravel()])
    (k0, k1), *_ = np.linalg.lstsq(A, Y.ravel(), rcond=None)
    if k1 <= 0.02:
        return None
    k0 = max(k0, 0.04)
    ref = float(np.median(L[lit])) if lit.any() else 0.7
    gain = np.clip((k0 + k1 * ref) / (k0 + k1 * L), 0.75, 2.2)
    return gaussian_filter(gain, 1.0)


def process_block(bx, by, sample, tree, rad, img=None, size_m=1000.0):
    """Devuelve (color uint8 n×n×3, máscara uint8 512×512×4). Cálculos pesados a 512 px; color final a resolución completa.
    Por defecto el bloque de 1 km (bx, by) de la ortofoto; con img (ruta) y size_m, una pieza de size_m m cuya esquina
    SO es (bx, by) km (anillo del horizonte). tree=None: sin borrar carreteras."""
    full = np.asarray(Image.open(img or PNOA / f"blk_{bx}_{by}.jpg").convert("RGB")).astype(np.float32) / 255
    n = full.shape[0]
    if DESHADOW and img is None:                        # sombras del relieve fuera de la foto (DESHADOW en la config)
        gn = deshadow_gain(full.mean(-1), bx, by, size_m, sample)
        if gn is not None:
            full = np.clip(full * zoom(gn, n / gn.shape[0], order=1)[:n, :n, None], 0, 1)
    m = min(512, n)
    small = np.asarray(Image.fromarray((full * 255).astype(np.uint8)).resize((m, m), Image.BOX)).astype(np.float32) / 255
    px = size_m / m                                                # m por píxel de trabajo
    cols = bx * 1000 + (np.arange(m) + 0.5) * px
    rows = by * 1000 + size_m - (np.arange(m) + 0.5) * px          # fila 0 = norte
    GX, GY = np.meshgrid(cols, rows)
    Z = sample(GX, GY)
    dzdy, dzdx = np.gradient(Z, px)
    Sf = np.hypot(dzdx, dzdy)
    def up(a):
        if n == m:
            return a
        f = (n / m, n / m) + (1,) * (a.ndim - 2)
        return zoom(a, f, order=1)[:n, :n]

    # 1) borrar carreteras modeladas (convolución normalizada con el entorno)
    erase = np.zeros(GX.size)
    if tree is not None:
        d, i = tree.query(np.column_stack([GX.ravel(), GY.ravel()]), distance_upper_bound=40)
        ok = np.isfinite(d)
        erase[ok] = 1 - smoothstep((d[ok] - rad[np.minimum(i[ok], len(rad) - 1)]) / 4.0)
    erase = erase.reshape(GX.shape)
    fill = small.copy()
    if erase.max() > 0:
        keep = 1 - erase
        done = np.zeros(erase.shape, bool)
        for sg in (6, 18, 50, 150):
            sp = sg / px
            num = gaussian_filter(small * keep[..., None], (sp, sp, 0))
            den = gaussian_filter(keep, sp)
            est = num / np.maximum(den, 1e-4)[..., None]
            new = (den > 0.1) & ~done
            fill[new] = est[new]; done |= new
        small = small * keep[..., None] + fill * erase[..., None]
        E = np.clip(up(erase), 0, 1)[..., None]
        full = full * (1 - E) + np.clip(up(fill), 0, 1) * E

    # 2) clasificación (a 512 px)
    h, s, v = rgb_to_hsv(small)
    r_, g_ = small[..., 0], small[..., 1]
    veg = smoothstep((g_ - r_ + 0.005) / 0.035) * smoothstep((s - 0.08) / 0.1)
    dark = smoothstep((0.42 - v) / 0.15)
    treem = np.clip(gaussian_filter(veg * dark, 1.5 / px) * 1.6, 0, 1)
    bright_grey = smoothstep((v - 0.55) / 0.15) * smoothstep((0.18 - s) / 0.1)
    rock = np.clip(np.maximum(bright_grey * smoothstep((Z - 750) / 100), smoothstep((Sf - 0.85) / 0.3)), 0, 1)
    soil = smoothstep((r_ - g_ + 0.01) / 0.04) * smoothstep((v - 0.25) / 0.15) * (1 - rock)
    low = smoothstep((760 - Z) / 60)
    vine = veg * (1 - dark) * low
    grass = veg * (1 - dark) * (1 - low)
    macro = value_noise((m, m), 6, seed=bx * 7 + by * 3 + 1)
    autumn_tree = treem * smoothstep((macro - 0.35) / 0.4) * (0.45 + 0.4 * smoothstep((Z - 800) / 200))

    # 3) gradación otoñal a resolución completa (pesos interpolados)
    H, S, V = rgb_to_hsv(full)
    VINE, AT, GR = (np.clip(up(a), 0, 1) for a in (vine, autumn_tree, grass))
    if SEASON == "summer":                                         # verano: sin viraje de hojas ni de viña
        VINE = VINE * 0; AT = AT * 0; GR = GR * 0
    parcel = value_noise((n, n), 40, seed=bx * 131 + by * 17)
    vine_h = np.where(parcel < 0.35, 0.02, np.where(parcel < 0.7, 0.07, 0.12))
    H = H * (1 - VINE) + vine_h * VINE
    S = S * (1 + 0.35 * VINE); V = V * (1 + 0.15 * VINE)
    H = H * (1 - AT) + 0.08 * AT
    S = S * (1 + 0.2 * AT); V = V * (1 + 0.25 * AT)
    H = H * (1 - 0.5 * GR) + 0.16 * 0.5 * GR
    # suelo desnudo (entre cepas, rastrojos, labrados): la ortofoto de verano lo da beige casi blanco y en AC,
    # con la exposición de CSP, parece arena. Se lleva a tierra arcillosa parda de otoño (más oscura y saturada),
    # conservando la variación de la foto (contraste entre parcelas)
    bare = (1 - veg) * (1 - treem) * (1 - rock) * smoothstep((v - 0.45) / 0.25)
    BA = np.clip(up(bare), 0, 1)
    if SEASON == "summer":                                         # verano: solo menos blanco (no parezca arena)
        S = S * (1 + 0.12 * BA); V = V * (1 - 0.12 * BA)
    else:
        H = H * (1 - 0.4 * BA) + 0.075 * 0.4 * BA
        S = S * (1 + 0.30 * BA)
        V = V * (1 - 0.25 * BA)
    col = hsv_to_rgb(np.clip(H, 0, 1), np.clip(S, 0, 1), np.clip(V, 0, 1))
    col = np.clip(col * np.array([1.04, 1.0, 0.94]), 0, 1)

    # 4) máscara de grano (512 px)
    Wt = np.stack([np.clip(1 - treem - soil - rock, 0, 1), np.clip(soil + 0.5 * vine, 0, 1), rock, treem], -1)
    Wt = gaussian_filter(Wt, (2.0 / px, 2.0 / px, 0))
    Wt /= Wt.sum(-1, keepdims=True) + 1e-6
    return (col * 255).astype(np.uint8), (Wt * 255).astype(np.uint8)


def _init_work(tree, rad):
    """Proceso de trabajo: las vías a borrar las calcula main() una vez, con el MDT (sin los túneles con monte
    encima); antes cada proceso las rehacía sin él y borraba el eje de los túneles (franja borrosa en la ladera)."""
    global _T, _R
    _T, _R = tree, rad


def _work(args):
    bx, by = args
    global _S, _T, _R
    if "_S" not in globals():
        _S = load_dem()
    if "_T" not in globals():
        _T, _R = road_tree(_S)
    col, mask = process_block(bx, by, _S, _T, _R)
    inside = 0 <= bx < -(-WIN["w"] // 1000) and 0 <= by < -(-WIN["h"] // 1000)
    size = corridor.block_px(bx, by, inside)          # 2048 junto a las vías, 1024 dentro, 512 fuera (o pasillo)
    if col.shape[0] != size:
        col = np.asarray(Image.fromarray(col).resize((size, size), Image.LANCZOS))
    (OUT / f"blk_{bx}_{by}_d.dds").write_bytes(dds.encode_bc(col, "DXT1"))
    (OUT / f"blk_{bx}_{by}_d0.dds").unlink(missing_ok=True)          # copia sin sombras de árboles (trees.py)
    (OUT / f"blk_{bx}_{by}_m.dds").write_bytes(dds.encode_bc(mask, "DXT5"))
    if (bx, by) in [(6, 3), (2, 1), (4, 6), (8, 8)]:
        Image.fromarray(col).resize((512, 512)).save(OUT / f"preview_{bx}_{by}_d.png")
        Image.fromarray(mask).save(OUT / f"preview_{bx}_{by}_m.png")
    return bx, by, size


def _work_hz(args):
    """Color de una pieza del anillo del horizonte (horizon.py): misma gradación, sin borrar carreteras."""
    bx0, by0 = args
    import horizon
    col, _ = process_block(bx0, by0, horizon.sampler(), None, None, img=horizon.PNOA / f"hz_{bx0}_{by0}.jpg",
                           size_m=horizon.CHUNK * 1000.0)
    (OUT / f"hz_{bx0}_{by0}_d.dds").write_bytes(dds.encode_bc(col, "DXT1"))
    return bx0, by0


def detail_texture(folder):
    f = next((CC0 / folder).glob("*_Color.jpg"))
    a = np.asarray(Image.open(f).convert("RGB").resize((1024, 1024), Image.LANCZOS)).astype(np.float32) / 255
    return a


def grain(a, chroma):
    lum = a @ np.array([0.299, 0.587, 0.114])
    g = lum[..., None] * (1 - chroma) + a * chroma
    g = g / (g.mean() + 1e-6) * GRAIN_MEAN
    # comprimir el contraste para que no "ensucie" el color de la foto
    g = GRAIN_MEAN + (g - GRAIN_MEAN) * 0.8
    return (np.clip(g, 0, 1) * 255).astype(np.uint8)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sample = load_dem()
    tree, rad = road_tree(sample)
    for key, (folder, tile_m, chroma) in DETAILS.items():
        (OUT / f"detail_{key}.dds").write_bytes(dds.encode_bc(grain(detail_texture(folder), chroma), "DXT1"))
    flat = np.zeros((16, 16, 3), np.uint8); flat[...] = (128, 128, 255)
    (OUT / "flat_nm.dds").write_bytes(dds.encode_bc(flat, "DXT1"))

    from concurrent.futures import ProcessPoolExecutor
    blocks = sorted(PNOA.glob("blk_*.jpg"))
    todo = [tuple(map(int, f.stem.split("_")[1:])) for f in blocks]
    sizes = {}
    with ProcessPoolExecutor(max_workers=10, initializer=_init_work, initargs=(tree, rad)) as ex:
        for k, (bx, by, size) in enumerate(ex.map(_work, todo)):
            sizes[size] = sizes.get(size, 0) + 1
            if k % 12 == 0:
                print(f"{k + 1}/{len(todo)} bloques", flush=True)
    import horizon
    if horizon.ON:                                    # anillo del horizonte: una textura por pieza de 4 km
        hz = [tuple(map(int, f.stem.split("_")[1:])) for f in sorted(horizon.PNOA.glob("hz_*.jpg"))]
        if not hz:
            raise SystemExit("HORIZON en la config pero sin ortofoto del anillo: ejecutar tools/horizon.py")
        with ProcessPoolExecutor(max_workers=10) as ex:
            list(ex.map(_work_hz, hz))
        mask = np.zeros((16, 16, 4), np.uint8); mask[..., 0] = 255          # todo grano de hierba (no se ve de lejos)
        (OUT / "hz_mask.dds").write_bytes(dds.encode_bc(mask, "DXT5"))
        print(f"horizonte: {len(hz)} texturas de pieza")
    total = sum(q.stat().st_size for q in OUT.glob("*.dds"))
    print(f"texturas: {len(list(OUT.glob('*.dds')))} archivos, {total / 1e6:.0f} MB; resoluciones {sizes}")


if __name__ == "__main__":
    main()
