"""F4 · Árboles: atlas de sprites (renders de Blender) + colocación según la ortofoto y el relieve.

Uso:  .venv\\Scripts\\python.exe tools\\trees.py
Salida: maps/<id>/build/trees/atlas.dds, build/trees/instances.npz (x, y, z, altura, giro, celda, sombra, banda)
        maps/<id>/out/trees_map.png (mapa de densidad)
Lo usa tools/build_track.py para crear las mallas.
"""
from __future__ import annotations

import inspect
import json
import zlib
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import binary_dilation, distance_transform_edt, gaussian_filter, map_coordinates
from scipy.spatial import cKDTree

import dds
import widthmap

import mapcfg as _M

ROOT = Path(__file__).resolve().parents[1]
SPR = _M.SPRITES
OUT = _M.BUILD / "trees"
PNOA = _M.PNOA
NET = _M.network()
WIN = NET["window"]
HW = {"primary": 4.25, "secondary": 3.0, "tertiary": 2.9}

CELL_W, CELL_H = 256, 512
ATLAS_W, ATLAS_H = 4096, 2048
NEAR, FAR = 150.0, 500.0        # bandas de densidad (m desde el eje de la carretera)
# bosque lejano opcional (config TREES_FAR = dict(dist=m, dens=árboles por m² de copa)): más allá de FAR, hasta dist m de
# las vías, árboles sueltos con esa densidad, para que las laderas que se ven desde los puertos no queden peladas
_TF = getattr(_M.C, "TREES_FAR", None) or {}
FAR_EXT = float(_TF.get("dist", 0.0)); FAR_EXT_DENS = float(_TF.get("dens", 1 / 1000.0))

# especie -> (modelo, tinte RGB multiplicativo, saturación, altura media m): maps/<id>/config.py
SPECIES = _M.C.TREE_SPECIES


def smoothstep(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


# ------------------------------------------------------------------------------ atlas
def tint(img, mul, sat):
    """Tinte (mul RGB) y saturación de la especie. Con máscara de hojas (5.º canal, de los *_leaf.png de
    blender_sprites.py --leaf-mask) solo se tiñe la copa: tronco y ramas guardan su color, con el brillo medio del
    tinte (un castaño de otoño no tiene el tronco naranja)."""
    a = img[..., 3:4]
    rgb0 = img[..., :3]
    lum = rgb0 @ np.array([0.299, 0.587, 0.114])
    rgb = lum[..., None] + (rgb0 - lum[..., None]) * sat
    rgb = np.clip(rgb * np.array(mul), 0, 1)
    if img.shape[-1] > 4:
        w = img[..., 4:5]
        bark = np.clip(rgb0 * float(np.clip(np.mean(mul), 0.8, 1.05)), 0, 1)
        rgb = bark * (1 - w) + rgb * w
    return np.concatenate([rgb, a], -1)


def bleed(img, it=12):
    """Extiende el color de las hojas hacia los píxeles transparentes (evita halos oscuros en los mipmaps)."""
    rgb = img[..., :3].copy(); a = img[..., 3] > 0.1
    filled = a.copy()
    for _ in range(it):
        grown = binary_dilation(filled)
        ring = grown & ~filled
        if not ring.any():
            break
        acc = np.zeros_like(rgb); cnt = np.zeros(rgb.shape[:2])
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh = np.roll(np.roll(rgb * filled[..., None], dy, 0), dx, 1)
            sm = np.roll(np.roll(filled, dy, 0), dx, 1)
            acc += sh; cnt += sm
        rgb[ring] = acc[ring] / np.maximum(cnt[ring], 1)[:, None]
        filled = grown
    return np.concatenate([rgb, img[..., 3:4]], -1)


# variación por ejemplar (config TREE_VARIATION; None = el aspecto de siempre): varios tonos de cada sprite en el atlas
# (tints, con brillo ±bright y giro de tono ±hue), las dos vistas reales del modelo en los dos planos (paired), copa
# vista desde arriba (top: plano horizontal con el render cenital), ancho ±wh por ejemplar y espejo (mirror), y como
# mucho max_variants variantes de cada modelo; si el atlas no cabe en 4096 x atlas_h, celdas más pequeñas. Por especie, un 5.º elemento opcional de TREE_SPECIES con las mismas
# claves (p. ej. dict(hue=0.12) en un melojo de otoño desigual).
_TV = getattr(_M.C, "TREE_VARIATION", None)
VARY = dict(tints=1, bright=0.0, hue=0.0, wh=0.0, mirror=False, top=False, paired=False, max_variants=99)
if _TV is not None:
    VARY.update(tints=3, bright=0.12, hue=0.05, wh=0.15, mirror=True, top=True, paired=True, max_variants=4,
                atlas_h=8192)
    VARY.update(_TV)


def species_vary(sp):
    v = dict(VARY)
    if len(SPECIES[sp]) > 4 and isinstance(SPECIES[sp][4], dict):
        v.update(SPECIES[sp][4])
    return v


def _load_sprite(f, crop=True):
    """RGBA (+ 5.º canal: máscara de hojas, 1 = hoja, si existe <sprite>_leaf.png del mismo tamaño)."""
    im = np.asarray(Image.open(f).convert("RGBA")).astype(np.float32) / 255
    fm = f.with_name(f.stem + "_leaf.png")
    if fm.exists():
        mk = np.asarray(Image.open(fm).convert("RGBA")).astype(np.float32) / 255
        if mk.shape[:2] == im.shape[:2]:
            # donde la máscara no tiene dato (alfa ~0 por el ruido del render) cuenta como hoja
            leaf = mk[..., 0] * mk[..., 3] + (1 - mk[..., 3])
            im = np.dstack([im, gaussian_filter(leaf, 0.6)])
    if crop:
        ys, xs = np.where(im[..., 3] > 0.05)
        if len(xs) == 0:
            return None
        im = im[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return im


def _fit(im, cw, ch):
    """Escala la imagen para que quepa en cw x ch (lanczos)."""
    h, w = im.shape[:2]
    sc = min(ch / h, cw / w)
    nh, nw = max(4, int(h * sc)), max(4, int(w * sc))
    rs = lambda a, mode: np.asarray(Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8), mode).resize(
        (nw, nh), Image.LANCZOS)).astype(np.float32) / 255
    out = rs(im[..., :4], "RGBA")
    if im.shape[-1] > 4:                                   # máscara de hojas
        out = np.dstack([out, rs(im[..., 4], "L")])
    return out


def _crown_height(im):
    """Altura (fracción del alto, desde el pie) de la fila más ancha de la copa en una vista lateral recortada."""
    a = im[..., 3] > 0.3
    rows = np.array([(np.ptp(np.flatnonzero(r)) + 1) if r.any() else 0 for r in a], float)
    rows = gaussian_filter(rows, max(1, len(rows) / 40))
    k = int(np.argmax(rows))
    return float(1 - (k + 0.5) / len(rows))


def _tint_set(sp, mul, sat, v):
    """Tintes (mul RGB, saturación) de los tonos de una especie: el primero el de la config, los demás alrededor."""
    rng = np.random.default_rng(zlib.crc32(sp.encode()))
    out = [(np.array(mul, float), sat)]
    n = int(v["tints"])
    for t in range(1, n):
        b = 1 + v["bright"] * (2 * t / max(n - 1, 1) - 1) * (1 if t % 2 else -1)
        h = rng.uniform(-v["hue"], v["hue"])
        m = np.array(mul, float) * b * np.array([1 + h, 1 + h * 0.3, 1 - h])
        out.append((m, sat * rng.uniform(0.92, 1.08)))
    return out


class _Packer:
    """Estantes de altura fija en un atlas de ancho fijo (celdas laterales de CELL_W x CELL_H y cenitales de
    CELL_W x CELL_W)."""
    def __init__(self, width):
        self.w = width; self.shelves = []          # [y, alto, x libre]
        self.h = 0

    def add(self, cw, ch):
        for sh in self.shelves:
            if sh[1] == ch and sh[2] + cw <= self.w:
                x = sh[2]; sh[2] += cw
                return x, sh[0]
        self.shelves.append([self.h, ch, cw]); self.h += ch
        return 0, self.h - ch


def build_atlas():
    """Atlas de sprites. atlas.json: especie -> [(celda, uv vista A, aspecto A, uv vista B, aspecto B, uv cenital o
    None, (altura de la copa más ancha, lado de la cenital) en fracciones del alto)]; uv = (u0, v0, u1, v1); y
    "_vary" -> especie -> dict(wh, mirror). Sin TREE_VARIATION, la vista B es la misma que la A y cada vista del
    modelo es una entrada (el aspecto de siempre)."""
    items = []          # (especie, imagen A, imagen B, imagen cenital, (copa, escala de la cenital))
    for sp, spec in SPECIES.items():
        model, mul, sat = spec[0], spec[1], spec[2]
        v = species_vary(sp)
        info = json.loads((SPR / f"{model}.json").read_text())
        if isinstance(info, dict):                 # sprites de una sola variante y una vista (p. ej. shrub_02)
            info = [info]
        vis = [vi for vi, var in enumerate(info) if var["height"] >= 0.5]
        if len(vis) > v["max_variants"]:           # las de más altura (las más «de árbol») primero, repartidas
            vis = sorted(vis, key=lambda i: -info[i]["height"])[:int(v["max_variants"])]
        for vi in vis:
            views = []
            for ang in (0, 90):
                f = SPR / f"{model}_{vi}_{ang}.png"
                if not f.exists():
                    f = SPR / f"{model}_{vi}.png"      # una sola vista: se usa en los dos planos cruzados
                if f.exists():
                    im = _load_sprite(f)
                    if im is not None:
                        views.append(_fit(im, CELL_W, CELL_H))
            if not views:
                continue
            ft = SPR / f"{model}_{vi}_top.png"
            top = _fit(_load_sprite(ft, crop=False), CELL_W, CELL_W) if v["top"] and ft.exists() else None
            # altura de la copa más ancha y tamaño de la cenital (encuadre = anchura del modelo x 1,02) respecto al alto
            crown = (float(np.mean([_crown_height(im) for im in views])), 1.02 * info[vi]["width"] / info[vi]["height"])
            for mul_t, sat_t in _tint_set(sp, mul, sat, v):
                tv = [bleed(tint(im, mul_t, sat_t)) for im in views]
                tt = bleed(tint(top, mul_t, sat_t)) if top is not None else None
                if v["paired"]:
                    items.append((sp, tv[0], tv[-1], tt, crown))
                    if len(tv) > 1:
                        items.append((sp, tv[1], tv[0], tt, crown))
                else:
                    for im in tv:
                        items.append((sp, im, im, tt, crown))
    # empaquetar: cada imagen distinta una vez (ids por identidad de objeto). Con variación, si no cabe en
    # atlas_h px de alto, se reducen todas las celdas (escala sc) hasta que quepa.
    def pack(sc):
        pk = _Packer(ATLAS_W)
        slots, cells, k = {}, {}, 0
        cw_, ch_ = (int(CELL_W * sc) + 3) // 4 * 4, (int(CELL_H * sc) + 3) // 4 * 4     # >= la imagen reducida
        def place(im, cw, ch):
            if id(im) in slots:
                return slots[id(im)]
            im2 = im
            if sc < 1:
                h0, w0 = im.shape[:2]
                im2 = np.asarray(Image.fromarray((np.clip(im, 0, 1) * 255).astype(np.uint8)).resize(
                    (max(4, int(w0 * sc)), max(4, int(h0 * sc))), Image.LANCZOS)).astype(np.float32) / 255
            nh, nw = im2.shape[:2]
            if _TV is not None:                    # con variación: celdas al ancho real (+4 px), múltiplo de 4 (DXT)
                cw = min(cw, (nw + 7) // 4 * 4)
            x, y = pk.add(cw, ch)
            ox = x + (cw - nw) // 2; oy = y + ch - nh if ch == ch_ else y + (ch - nh) // 2   # pie del árbol abajo
            slots[id(im)] = (ox, oy, nw, nh, im2)
            return slots[id(im)]
        for sp, A, B, T, crown in items:
            ra = place(A, cw_, ch_); rb = place(B, cw_, ch_)
            rt = place(T, cw_, cw_) if T is not None else None
            cells.setdefault(sp, []).append([k, ra, rb, rt, crown]); k += 1
        return pk, slots, cells, k
    sc = 1.0
    pk, slots, cells, k = pack(sc)
    hmax = int(VARY.get("atlas_h", 8192))
    while _TV is not None and pk.h > hmax and sc > 0.3:
        sc *= 0.9
        pk, slots, cells, k = pack(sc)
    if sc < 1:
        print(f"atlas: celdas al {sc * 100:.0f} % para caber en {ATLAS_W} x {hmax}")
    H = max(ATLAS_H, int(2 ** np.ceil(np.log2(max(pk.h, 1)))))
    if H > 8192:
        print(f"AVISO: atlas de {ATLAS_W} x {H}: demasiadas especies/variantes/tonos (bajar tints o max_variants)")
    atlas = np.zeros((H, ATLAS_W, 4), np.float32)
    for ox, oy, nw, nh, im2 in slots.values():
        atlas[oy:oy + nh, ox:ox + nw] = im2
    def uv(r):
        ox, oy, nw, nh, _ = r
        return [ox / ATLAS_W, oy / H, (ox + nw) / ATLAS_W, (oy + nh) / H]
    out = {"_vary": {sp: dict(wh=species_vary(sp)["wh"], mirror=bool(species_vary(sp)["mirror"])) for sp in SPECIES}}
    for sp, lst in cells.items():
        out[sp] = [(c, uv(ra), ra[2] / ra[3], uv(rb), rb[2] / rb[3], uv(rt) if rt else None, crown)
                   for c, ra, rb, rt, crown in lst]
    # sangrado: los píxeles que no se ven (alfa < 0,5) toman el color del visible más cercano. Algunos casi
    # transparentes traen colores basura (rojo puro con alfa 1/255) que el compresor DXT tomaba como extremo del
    # bloque y pintaba los 4 x 4 píxeles de rojo, amarillo o morado; así además los mipmaps no se oscurecen.
    vis = atlas[..., 3] >= 0.5
    if vis.any():
        _, (iy, ix) = distance_transform_edt(~vis, return_indices=True)
        atlas[..., :3] = np.where(vis[..., None], atlas[..., :3], atlas[iy, ix, :3])
        del iy, ix
    OUT.mkdir(parents=True, exist_ok=True)
    # alfa nítido (por defecto): sin bordes semitransparentes ni copas que se aclaran de lejos; "soft" = el de antes
    sharp = None if getattr(_M.C, "TREE_ALPHA", "sharp") == "soft" else 0.5
    (OUT / "atlas.dds").write_bytes(dds.encode_bc((np.clip(atlas, 0, 1) * 255).astype(np.uint8), "DXT5",
                                                  sharp_alpha=sharp))
    Image.fromarray((np.clip(atlas, 0, 1) * 255).astype(np.uint8)).resize((1024, 1024 * H // ATLAS_W)).save(OUT / "atlas_preview.png")
    json.dump(out, open(OUT / "atlas.json", "w"), indent=1)
    print(f"atlas {ATLAS_W} x {H}: {len(slots)} imágenes, {k} entradas")
    return out


# ------------------------------------------------------------------------------ colocación
def load_dem():
    meta = json.loads(_M.DEM_META.read_text(encoding="utf-8"))
    h = gaussian_filter(np.load(_M.DEM_NPY), 1.2)
    def sample(lx, ly):
        x = np.asarray(lx) + WIN["x0"]; y = np.asarray(ly) + WIN["y0"]
        return map_coordinates(h, [(y - meta["y0"]) / meta["res"], (x - meta["x0"]) / meta["res"]], order=1, mode="nearest")
    return sample


def canopy(bx, by, m=500):
    """Probabilidad de copa por píxel (2 m) a partir de la ortofoto del bloque."""
    im = np.asarray(Image.open(PNOA / f"blk_{bx}_{by}.jpg").convert("RGB").resize((m, m), Image.BOX)).astype(np.float32) / 255
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    v = im.max(-1); s = (v - im.min(-1)) / (v + 1e-6)
    veg = smoothstep((g - r + 0.005) / 0.035) * smoothstep((s - 0.08) / 0.1)
    dark = smoothstep((0.42 - v) / 0.15)
    return np.clip(veg * dark * 1.6, 0, 1)


def place(sample):
    import structures                                 # sobre los túneles el monte tiene árboles
    surf = structures.surface_mask(sample)
    pts = np.vstack([np.array(s["pts"])[m] for s, m in zip(NET["strokes"], surf)])
    hw = np.concatenate([widthmap.halfwidths(s["ref"], s["pts"], HW[s["cls"]])[m] for s, m in zip(NET["strokes"], surf)])
    tree = cKDTree(pts)
    rng = np.random.default_rng(11)
    out = []
    px = 2.0
    nbx, nby = int(-(-WIN["w"] // 1000)), int(-(-WIN["h"] // 1000))
    for by in range(-1, nby + 1):
        for bx in range(-1, nbx + 1):
            # bloques lejos de cualquier carretera: nada
            d0, _ = tree.query([bx * 1000 + 500, by * 1000 + 500])
            if d0 > max(FAR + 150, FAR_EXT) + 720:
                continue
            cov = canopy(bx, by)
            n = cov.shape[0]
            xs = bx * 1000 + (np.arange(n) + 0.5) * px
            ys = by * 1000 + 1000 - (np.arange(n) + 0.5) * px
            X, Y = np.meshgrid(xs, ys)
            d, i = tree.query(np.column_stack([X.ravel(), Y.ravel()]), distance_upper_bound=max(FAR + 150, FAR_EXT))
            d = d.reshape(X.shape); i = np.minimum(i.reshape(X.shape), len(hw) - 1)
            clear = d - hw[i]
            band_near = clear < NEAR
            # densidad: una copa por ~30 m² de cobertura junto a la carretera, decreciendo de forma gradual
            # hasta 1/250 a FAR+150 m (sin borde duro entre árboles 3D y ortofoto)
            fall = np.clip((clear - NEAR) / (FAR + 150 - NEAR), 0, 1)
            dens = np.where(np.isfinite(d), np.exp(np.log(1 / 40.0) * (1 - fall) + np.log(1 / 500.0) * fall), 0.0)
            dens = np.where(np.isfinite(d) & (clear > FAR + 140), 0.0, dens)
            if FAR_EXT > FAR + 150:                   # bosque lejano: solo copa clara de la foto (cov > 0,5)
                ext = np.isfinite(d) & (clear > FAR + 140) & (clear < FAR_EXT)
                dens = np.where(ext, FAR_EXT_DENS * smoothstep((cov - 0.5) / 0.2), dens)
            p = cov * dens * px * px
            p = np.where(clear < 4.0, 0.0, p)                     # nada en la cuneta / calzada
            p = np.where(clear < 9.0, p * 0.4, p)                 # pocos pegados al arcén
            sel = rng.random(p.shape) < p
            if not sel.any():
                continue
            jx = (rng.random(sel.sum()) - 0.5) * px; jy = (rng.random(sel.sum()) - 0.5) * px
            tx, ty = X[sel] + jx, Y[sel] + jy
            near = band_near[sel]
            out.append(np.column_stack([tx, ty, near.astype(float)]))
    P = np.vstack(out)
    meta = json.loads(_M.DEM_META.read_text(encoding="utf-8"))
    # el terreno de la pista acaba en el borde del MDT (teselas de 250 m, como build_track): árboles a >= 8 m de ese
    # borde para que el sprite no asome fuera (build_track no escribe el KN5 si algo sale del terreno)
    r2 = meta["res"] / 2
    ex0 = np.ceil((meta["x0"] - r2 - WIN["x0"]) / 250) * 250
    ey0 = np.ceil((meta["y0"] - r2 - WIN["y0"]) / 250) * 250
    ex1 = np.floor((meta["x0"] + (meta["shape"][1] - 1) * meta["res"] + r2 - WIN["x0"]) / 250) * 250
    ey1 = np.floor((meta["y0"] + (meta["shape"][0] - 1) * meta["res"] + r2 - WIN["y0"]) / 250) * 250
    inside = (P[:, 0] > ex0 + 8) & (P[:, 0] < ex1 - 8) & (P[:, 1] > ey0 + 8) & (P[:, 1] < ey1 - 8)
    P = P[inside]
    z = sample(P[:, 0], P[:, 1])
    if meta.get("sea"):                                    # mapas con mar: el agua turquesa de la foto no son copas
        keep = z > 1.0
        P, z = P[keep], z[keep]
    return P, z


_NOISE = {}


def stand_noise(key, x, y, scale=160.0):
    """Ruido suave (manchas de ~scale m) propio de cada especie, coherente en todo el mapa."""
    if key not in _NOISE:
        rng = np.random.default_rng(zlib.crc32(key.encode()))      # hash() cambia en cada proceso
        g = gaussian_filter(rng.standard_normal((int((WIN["h"] + 2000) / 20), int((WIN["w"] + 2000) / 20))),
                            scale / 20.0, mode="wrap")
        _NOISE[key] = (g - g.min()) / (g.max() - g.min())
    g = _NOISE[key]
    return map_coordinates(g, [(np.asarray(y) + 1000) / 20.0, (np.asarray(x) + 1000) / 20.0], order=1, mode="wrap")


_FOREST = {}


def forest_masks(x, y, cell=20.0, blur=60.0):
    """Manchas de bosque de OSM (landuse=forest / natural=wood) por tipo de hoja: 'broadleaved', 'needleleaved',
    'mixed' y 'any', de 0 a 1 en los puntos (x, y) locales, suavizadas ~blur m. Para tree_weights(..., forest=)."""
    if not _FOREST:
        from matplotlib.path import Path as MPath
        T = _M.to_utm()
        nx, ny = int((WIN["w"] + 2000) / cell), int((WIN["h"] + 2000) / cell)
        gx, gy = np.meshgrid((np.arange(nx) + 0.5) * cell - 1000, (np.arange(ny) + 0.5) * cell - 1000)
        grid = np.column_stack([gx.ravel(), gy.ravel()])
        masks = {k: np.zeros(gx.shape, bool) for k in ("broadleaved", "needleleaved", "mixed", "any")}
        osm = json.loads(_M.OSM.read_text(encoding="utf-8"))
        for e in osm["elements"]:
            t = e.get("tags", {})
            if t.get("landuse") != "forest" and t.get("natural") != "wood":
                continue
            rings = [e["geometry"]] if "geometry" in e else                 [m["geometry"] for m in e.get("members", []) if m.get("role") == "outer" and "geometry" in m]
            for g in rings:
                if len(g) < 3:
                    continue
                px, py = T.transform([q["lon"] for q in g], [q["lat"] for q in g])
                poly = np.column_stack([np.array(px) - WIN["x0"], np.array(py) - WIN["y0"]])
                inside = MPath(poly).contains_points(grid).reshape(gx.shape)
                masks["any"] |= inside
                if t.get("leaf_type") in masks:
                    masks[t["leaf_type"]] |= inside
        for k, m in masks.items():
            _FOREST[k] = gaussian_filter(m.astype(np.float32), blur / cell)
        _FOREST["_cell"] = cell
    c = _FOREST["_cell"]
    return {k: map_coordinates(v, [(np.asarray(y) + 1000) / c - 0.5, (np.asarray(x) + 1000) / c - 0.5], order=1,
                               mode="nearest") for k, v in _FOREST.items() if k != "_cell"}


def species_for(x, y, z, rng, sample):
    """Especie según altitud y orientación reales (umbría/solana) con manchas naturales por especie."""
    e = 15.0
    north = (sample(x, y + e) - sample(x, y - e)) / (2 * e)            # >0: la ladera sube hacia el norte (solana)
    umbria = smoothstep((-north - 0.05) / 0.25)                        # ladera mirando al norte
    # pesos por especie: maps/<id>/config.py; argumentos opcionales si la función los declara
    params = inspect.signature(_M.C.tree_weights).parameters
    kw = {}
    if "forest" in params:
        kw["forest"] = forest_masks(x, y)              # manchas de bosque de OSM por tipo de hoja
    if "xy" in params:
        kw["xy"] = (np.asarray(x) + WIN["x0"], np.asarray(y) + WIN["y0"])   # coordenadas UTM
    w = _M.C.tree_weights(z, umbria, smoothstep, **kw)
    names = list(w)
    W = np.stack([np.clip(w[k], 0, None) * (0.15 + 2.0 * stand_noise(k, x, y) ** 2) for k in names], 1)
    W = W / W.sum(1, keepdims=True)
    r = rng.random(len(x))[:, None]
    pick = (np.cumsum(W, 1) < r).sum(1)
    return np.array(names, object)[np.minimum(pick, len(names) - 1)]


def hedge_points(rng):
    """Maleza a lo largo de los vallados de madera de FENCES (brush=True): matorral y algún arbolillo entre 1 y
    5,5 m del borde de la calzada, a ambos lados del alambre. Devuelve (puntos (n, 3) con near=1, especies)."""
    from scipy.spatial import cKDTree
    fences = [f for f in getattr(_M.C, "FENCES", []) if f.get("style", "wood_wire") == "wood_wire" and f.get("brush", True)]
    if not fences or "matorral" not in SPECIES:
        return np.zeros((0, 3)), np.array([], object)
    allp = np.vstack([np.array(s["pts"]) for s in NET["strokes"]])
    allhw = np.concatenate([widthmap.halfwidths(s["ref"], s["pts"], HW[s["cls"]]) for s in NET["strokes"]])
    road = cKDTree(allp)
    small = [s_ for s_ in ("fresno", "melojo", "encina") if s_ in SPECIES]
    pts, sps = [], []
    for f in fences:
        st = next((s for s in NET["strokes"] if s["ref"] == f["road"]), None)
        if st is None:
            continue
        p = np.array(st["pts"]); hwp = widthmap.halfwidths(st["ref"], p, HW[st["cls"]])
        ij = sorted(int(np.argmin(np.linalg.norm(p - (np.array(u) - (WIN["x0"], WIN["y0"])), axis=1))) for u in (f["frm"], f["to"]))
        q = p[ij[0]:ij[1] + 1]; hq = hwp[ij[0]:ij[1] + 1]
        t = np.gradient(q, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True)
        left = np.column_stack([-t[:, 1], t[:, 0]])
        for side in f.get("sides", (1, -1)):
            for _ in range(2):                                   # dos pasadas: ~1 mata por metro de vallado
                sel = rng.random(len(q)) < 0.55
                off = hq[sel] + rng.uniform(1.0, 5.5, sel.sum())
                c = q[sel] + side * off[:, None] * left[sel] + t[sel] * rng.uniform(-1, 1, (sel.sum(), 1))
                d, i = road.query(c)
                ok = d - allhw[i] > 0.9                          # nunca sobre la calzada de otra vía
                pts.append(c[ok])
                sps += ["matorral" if rng.random() < 0.72 or not small else small[rng.integers(len(small))]
                        for _ in range(int(ok.sum()))]
    P = np.vstack(pts)
    return np.column_stack([P, np.ones(len(P))]), np.array(sps, object)


def row_points(rng):
    """Arbolado de alineación (TREE_ROWS de la config): un árbol cada `every` m a `offset` m del borde de la
    calzada, en el lado de `side_point`, entre frm y to (UTM). Devuelve (puntos (n, 3) con near=1, especies,
    factor de altura)."""
    rows = getattr(_M.C, "TREE_ROWS", [])
    pts, sps, hs = [], [], []
    for r in rows:
        st = next((s for s in NET["strokes"] if s["ref"] == r["road"]), None)
        if st is None or r["species"] not in SPECIES:
            continue
        p = np.array(st["pts"]); hwp = widthmap.halfwidths(st["ref"], p, HW[st["cls"]])
        def loc(u):
            return np.array(u, float) - (WIN["x0"], WIN["y0"])
        ij = sorted(int(np.argmin(np.linalg.norm(p - loc(u), axis=1))) for u in (r["frm"], r["to"]))
        q = p[ij[0]:ij[1] + 1]; hq = hwp[ij[0]:ij[1] + 1]
        t = np.gradient(q, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True)
        left = np.column_stack([-t[:, 1], t[:, 0]])
        k = int(np.argmin(np.linalg.norm(q - loc(r["side_point"]), axis=1)))
        side = 1 if np.dot(loc(r["side_point"]) - q[k], left[k]) > 0 else -1
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
        for a in np.arange(rng.uniform(0, 3), s[-1], r.get("every", 9.0)):
            if rng.random() < r.get("missing", 0.1):            # alguno que falta o se secó
                continue
            j = int(np.argmin(np.abs(s - a)))
            pts.append(q[j] + side * (hq[j] + r.get("offset", 3.0)) * left[j])
            sps.append(r["species"]); hs.append(r.get("height", 1.0))
    P = np.array(pts).reshape(-1, 2)
    return np.column_stack([P, np.ones(len(P))]), np.array(sps, object), np.array(hs, float)


# sombra en la base (config TREE_SHADOW = dict(strength=0.35, size=0.8); None = nada): oscurece la textura del terreno
# (build/tex/blk_*_d.dds) bajo cada árbol, una mancha suave del tamaño de la copa (horneado: no cuesta FPS). La textura
# original queda en blk_*_d0.dds (terrain_tex.py la borra al regenerar), así que trees.py se puede repetir.
TREE_SHADOW = getattr(_M.C, "TREE_SHADOW", None)


def bake_shadows(x, y, r):
    """x, y locales (m) y radio de la mancha r (m) de cada árbol."""
    from concurrent.futures import ThreadPoolExecutor
    TEX = _M.BUILD / "tex"
    k = float(TREE_SHADOW.get("strength", 0.35))
    drops = []
    try:
        import vineyards
        drops.append(vineyards.in_vineyard())
    except Exception:
        pass
    if _M.OSM_BUILDINGS.exists():
        import villages
        drops.append(villages.footprint_mask())
    drops = [d for d in drops if d is not None]
    if drops:
        keep = ~np.logical_or.reduce([d(x, y) for d in drops])
        x, y, r = x[keep], y[keep], r[keep]
    bxs, bys = np.floor(x / 1000).astype(int), np.floor(y / 1000).astype(int)

    def one(bxy):
        bx, by = bxy
        f = TEX / f"blk_{bx}_{by}_d.dds"; f0 = TEX / f"blk_{bx}_{by}_d0.dds"
        if not f.exists():
            return 0
        if not f0.exists():
            f0.write_bytes(f.read_bytes())
        col = np.asarray(Image.open(f0).convert("RGB")).astype(np.float32)
        n = col.shape[0]; px = 1000.0 / n
        m = (np.abs(x - (bx * 1000 + 500)) < 520) & (np.abs(y - (by * 1000 + 500)) < 520)
        # rejilla de trabajo de 0,5 m (o la de la textura si es más basta): manchas por clase de radio
        g = max(px, 0.5); ng = int(round(1000 / g))
        acc = np.zeros((ng + 80, ng + 80), np.float32)
        for lo, hi in ((0, 1.5), (1.5, 3.0), (3.0, 99)):
            sel = m & (r >= lo) & (r < hi)
            if not sel.any():
                continue
            c = ((x[sel] - bx * 1000) / g).astype(int) + 40
            rr = ((by * 1000 + 1000 - y[sel]) / g).astype(int) + 40                 # fila 0 = norte
            ok = (c >= 0) & (c < ng + 80) & (rr >= 0) & (rr < ng + 80)
            layer = np.zeros_like(acc)
            np.add.at(layer, (rr[ok], c[ok]), 1.0)
            sig = np.median(r[sel]) / g * 0.6
            acc += gaussian_filter(layer, sig) * (2 * np.pi * sig ** 2)            # pico ~1 por árbol aislado
        sh = 1 - k * np.clip(acc[40:40 + ng, 40:40 + ng], 0, 1.2)       # varias copas juntas: algo más oscuro
        if ng != n:
            sh = np.asarray(Image.fromarray(sh).resize((n, n), Image.BILINEAR))
        out = np.clip(col * sh[..., None], 0, 255).astype(np.uint8)
        f.write_bytes(dds.encode_bc(out, "DXT1"))
        return int(m.sum())

    blocks = sorted(set(zip(bxs.tolist(), bys.tolist())))
    with ThreadPoolExecutor(max_workers=6) as ex:
        tot = sum(ex.map(one, blocks))
    print(f"sombra en la base: {tot} árboles en {len(blocks)} bloques de textura")


def main():
    cells = build_atlas()
    print("atlas:", {k: len(v) for k, v in cells.items()})
    sample = load_dem()
    P, z = place(sample)
    rng = np.random.default_rng(5)
    sp = species_for(P[:, 0], P[:, 1], z, rng, sample)
    Hp, Hs = hedge_points(rng)
    Rp, Rs, Rh = row_points(rng)
    import roundabouts
    Ip = roundabouts.island_points(rng, [np.array(s["pts"]) for s in NET["strokes"]])
    if len(Ip) and "matorral" in SPECIES:            # matorral y algún arbolillo en las isletas de las rotondas
        Rp = np.vstack([Rp, np.column_stack([Ip, np.ones(len(Ip))])])
        small = [s_ for s_ in ("encina", "enebro") if s_ in SPECIES]
        Rs = np.concatenate([Rs, np.array(["matorral" if rng.random() < 0.8 or not small else small[0]
                                           for _ in range(len(Ip))], object)])
        Rh = np.concatenate([Rh, np.full(len(Ip), 0.5)])
        print(f"isletas de rotonda: {len(Ip)} matas")
    if len(Rp):
        print(f"árboles de alineación: {len(Rp)}")
    Hh = np.concatenate([np.where(Hs == "matorral", 1.0, 0.45), Rh])        # factor de altura de lo añadido
    Hp, Hs = np.vstack([Hp, Rp]), np.concatenate([Hs, Rs])
    if len(Hp):
        P = np.vstack([P, Hp]); z = np.concatenate([z, sample(Hp[:, 0], Hp[:, 1])]); sp = np.concatenate([sp, Hs])
        print(f"maleza de los vallados y alineaciones: {len(Hp)}")
    order = list(SPECIES)
    sp_id = np.array([order.index(s) for s in sp])
    base_h = np.array([SPECIES[s][3] for s in sp])
    far = P[:, 2] < 0.5
    height = base_h * rng.uniform(0.7, 1.25, len(P)) * np.where(far, 1.15, 1.0)
    if len(Hp):                                   # arbolillos de la maleza jóvenes; alineaciones con su altura
        height[-len(Hp):] = base_h[-len(Hp):] * Hh * rng.uniform(0.85, 1.15, len(Hp))
        # el matorral tiene hojas hasta el suelo y su sprite es muy ancho (~2,6 x alto): que la mitad del ancho no
        # llegue al asfalto (0,4 m de margen); más pegado a la calzada, matas más bajas, y fuera las que no caben
        from scipy.spatial import cKDTree
        allp = np.vstack([np.array(s["pts"]) for s in NET["strokes"]])
        allhw = np.concatenate([widthmap.halfwidths(s["ref"], s["pts"], HW[s["cls"]]) for s in NET["strokes"]])
        d, i = cKDTree(allp).query(P[-len(Hp):, :2])
        clear = d - allhw[i]
        asp = np.array([max(c[2] for c in cells[s_]) * (1 + cells["_vary"][s_]["wh"]) for s_ in sp[-len(Hp):]])
        low = sp[-len(Hp):] == "matorral"
        cap = 2 * (clear - 0.4) / asp
        h_add = height[-len(Hp):]
        h_add[low] = np.minimum(h_add[low], cap[low])
        height[-len(Hp):] = h_add
        keep = np.ones(len(P), bool); keep[-len(Hp):] = ~(low & (h_add < 0.5))
        print(f"matorral: {int((low & (h_add < 0.5)).sum())} matas demasiado pegadas al asfalto quitadas, "
              f"{int((low & (cap < base_h[-len(Hp):] * 1.15)).sum())} rebajadas")
        P, z, sp, sp_id, height = P[keep], z[keep], sp[keep], sp_id[keep], height[keep]
    yaw = rng.uniform(0, np.pi, len(P))
    var = rng.integers(0, 1 << 30, len(P))
    np.savez_compressed(OUT / "instances.npz", x=P[:, 0], y=P[:, 1], z=z, h=height, yaw=yaw, sp=sp_id, var=var,
                        near=P[:, 2].astype(bool), species=np.array(order))
    if TREE_SHADOW:
        asp = np.array([np.mean([c[2] for c in cells[s_]]) for s_ in order])[sp_id]
        bake_shadows(P[:, 0], P[:, 1], height * asp * 0.5 * float(TREE_SHADOW.get("size", 0.8)))
    else:                                          # sin sombra: el terreno vuelve a su copia limpia, si la hay
        for f0 in (_M.BUILD / "tex").glob("blk_*_d0.dds"):
            f0.replace(f0.with_name(f0.name.replace("_d0.dds", "_d.dds")))
    from collections import Counter
    print(f"árboles: {len(P)} (cerca {int(P[:, 2].sum())}, lejos {int((~P[:, 2].astype(bool)).sum())})",
          dict(Counter(sp)))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 10), dpi=110)
    cols = getattr(_M.C, "TREE_COLORS", None) or {s_: plt.get_cmap("tab10")(i) for i, s_ in enumerate(SPECIES)}
    for s_, c in cols.items():
        m = sp == s_
        ax.scatter(P[m, 0], P[m, 1], s=0.05, c=c, label=s_)
    for s in NET["strokes"]:
        p = np.array(s["pts"]); ax.plot(p[:, 0], p[:, 1], color="black", lw=0.6)
    ax.set_xlim(0, WIN["w"]); ax.set_ylim(0, WIN["h"]); ax.set_aspect("equal"); ax.legend(markerscale=60)
    ax.set_title(f"{len(P)} árboles")
    fig.savefig(_M.OUT / "trees_map.png"); plt.close(fig)


if __name__ == "__main__":
    main()
