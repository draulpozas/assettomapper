"""Estilos de edificio por mapa (config BUILDING_STYLE) para tools/villages.py: acabados de fachada y de cubierta con su
paleta (un color por casa), tipos de edificio según las etiquetas de OSM / el uso del Catastro, y las texturas
generadas por código (sobre el grano de las texturas CC0 de assets/cc0).

BUILDING_STYLE = "castilian" | "rioja" | "sierra" | "mediterranean" | "alpine", o un dict con base = uno de ellos y
claves que lo cambian (p. ej. dict(base="castilian", roofs=dict(teja=dict(colors=[...])), kinds=dict(house=dict(...)))).
Sin BUILDING_STYLE (None) villages.py hace lo de siempre (5 texturas, un solo estilo).

Un acabado de fachada (walls) o de cubierta (roofs) es dict(gen, colors, ...): cada color es una textura y un material
del KN5 («w_<acabado>_<i>», «roof_<acabado>_<i>»). Un tipo (kinds) dice, para casa, chalé, pisos, nave, garaje,
cobertizo, comercio e iglesia: plantas, acabados con su peso, zócalo (base) y forma de cubierta (shapes) con su
pendiente (pitch, grados).
"""
from __future__ import annotations

import copy
import sys

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter

import mapcfg as _M

CC0 = _M.CC0
FACADE = 6.0               # m que cubre la textura de fachada (2 plantas, ventanas cada 3 m)
ROOF_TEX = 2.0             # m por repetición de la cubierta

# ------------------------------------------------------------------------------ estilos
_SHUT_ES = [(0.20, 0.28, 0.20), (0.30, 0.20, 0.12), (0.42, 0.16, 0.12), (0.22, 0.24, 0.30), (0.50, 0.42, 0.30)]
_SHUT_SIERRA = [(0.30, 0.20, 0.12), (0.22, 0.15, 0.10), (0.36, 0.26, 0.16), (0.20, 0.24, 0.20)]
_GRANITE_FRAME = dict(col=(0.72, 0.71, 0.68), w=0.17)
_BASE_KINDS = dict(
    house=dict(levels=([1, 2, 3], [0.2, 0.6, 0.2]), walls=dict(stone=0.45, plaster=0.55), base=dict(none=1.0),
               shapes=dict(gable=0.65, hipped=0.35), pitch=(18, 24), roofs=dict(teja=1.0)),
    detached=dict(levels=([1, 2], [0.45, 0.55]), walls=dict(plaster=0.8, brick=0.2), base=dict(none=1.0),
                  shapes=dict(hipped=0.6, gable=0.4), pitch=(20, 26), roofs=dict(teja=1.0)),
    apartments=dict(levels=([3, 4, 5], [0.4, 0.4, 0.2]), walls=dict(flats=0.7, brick_flats=0.3), base=dict(none=1.0),
                    shapes=dict(gable=0.3, hipped=0.4, flat=0.3), pitch=(16, 22), roofs=dict(teja=1.0)),
    commercial=dict(levels=([1, 2], [0.6, 0.4]), walls=dict(shop=1.0), base=dict(none=1.0),
                    shapes=dict(flat=0.7, gable=0.3), pitch=(10, 16), roofs=dict(chapa=0.5, teja=0.5)),
    industrial=dict(levels=([2], [1.0]), height=(6.0, 8.5), walls=dict(metal=0.6, block=0.4), base=dict(none=1.0),
                    shapes=dict(gable=0.85, flat=0.15), pitch=(8, 12), roofs=dict(chapa=1.0)),
    farm=dict(levels=([1], [1.0]), height=(4.0, 6.0), walls=dict(stone_plain=0.5, block=0.3, plaster_plain=0.2), base=dict(none=1.0),
              shapes=dict(gable=1.0), pitch=(14, 20), roofs=dict(teja=0.6, chapa=0.4)),
    garage=dict(levels=([1], [1.0]), height=(2.6, 3.2), walls=dict(plaster_plain=0.6, block=0.4), base=dict(none=1.0),
                shapes=dict(skillion=0.6, flat=0.4), pitch=(8, 12), roofs=dict(teja=0.5, chapa=0.5)),
    shed=dict(levels=([1], [1.0]), height=(2.6, 3.4), walls=dict(stone_plain=0.5, plaster_plain=0.5), base=dict(none=1.0),
              shapes=dict(gable=0.5, skillion=0.5), pitch=(14, 20), roofs=dict(teja=1.0)),
    church=dict(levels=([3], [1.0]), height=(10.0, 13.0), walls=dict(stone_plain=1.0), base=dict(none=1.0),
                shapes=dict(gable=1.0), pitch=(22, 24), roofs=dict(teja=1.0), tower="stone_plain"),
)

STYLES = {
    # Castilla: arenisca dorada y revocos claros, contraventanas de madera, teja árabe
    "castilian": dict(
        walls=dict(
            stone=dict(gen="stone", colors=[(0.70, 0.58, 0.42), (0.66, 0.57, 0.46), (0.74, 0.62, 0.44)], windows="shutters", shutters=_SHUT_ES),
            stone_plain=dict(gen="stone", colors=[(0.68, 0.57, 0.43), (0.62, 0.55, 0.46)], windows=None),
            plaster=dict(gen="plaster", colors=[(0.86, 0.80, 0.68), (0.93, 0.91, 0.86), (0.88, 0.76, 0.58), (0.84, 0.72, 0.64), (0.90, 0.85, 0.70)],
                         windows="shutters", shutters=_SHUT_ES, band=(0.55, 0.50, 0.44)),
            plaster_plain=dict(gen="plaster", colors=[(0.84, 0.79, 0.68), (0.90, 0.88, 0.83)], windows=None),
            brick=dict(gen="brick", colors=[(0.62, 0.36, 0.24), (0.70, 0.48, 0.32)], windows="blinds"),
            flats=dict(gen="plaster", colors=[(0.90, 0.86, 0.76), (0.86, 0.78, 0.64), (0.92, 0.90, 0.86)], windows="flats"),
            brick_flats=dict(gen="brick", colors=[(0.64, 0.40, 0.27)], windows="flats"),
            shop=dict(gen="plaster", colors=[(0.88, 0.86, 0.80), (0.80, 0.78, 0.74)], windows="shop"),
            metal=dict(gen="metal", colors=[(0.72, 0.73, 0.72), (0.78, 0.74, 0.62), (0.52, 0.58, 0.52)], windows=None),
            block=dict(gen="block", colors=[(0.66, 0.65, 0.62), (0.76, 0.72, 0.64)], windows=None),
            stone_base=dict(gen="stone", colors=[(0.60, 0.52, 0.42)], windows=None),
        ),
        roofs=dict(teja=dict(gen="teja", colors=[(0.66, 0.40, 0.27), (0.58, 0.36, 0.26), (0.70, 0.46, 0.32)]),
                   chapa=dict(gen="chapa", colors=[(0.62, 0.63, 0.63), (0.70, 0.66, 0.58)]),
                   flat=dict(gen="flat", colors=[(0.58, 0.56, 0.52)])),
        kinds=_BASE_KINDS, plinth=1.0, parapet=0.6),    # plinth: alto (m) del zócalo de las bases (base != none)
    # La Rioja / Álava: sillería de arenisca más amarilla, revocos ocres, casas de 3 alturas
    "rioja": dict(base="castilian",
                    walls=dict(stone=dict(colors=[(0.76, 0.63, 0.42), (0.72, 0.60, 0.42), (0.78, 0.66, 0.46)]),
                               plaster=dict(colors=[(0.88, 0.78, 0.60), (0.84, 0.74, 0.58), (0.92, 0.88, 0.80), (0.86, 0.70, 0.54)])),
                    kinds=dict(house=dict(levels=([2, 3], [0.5, 0.5]), walls=dict(stone=0.65, plaster=0.35)))),
    # Sierra de Madrid / Gredos: mampostería de granito gris, revoco blanco, teja árabe oscura
    "sierra": dict(base="castilian",
                   walls=dict(stone=dict(gen="granite", colors=[(0.62, 0.61, 0.58), (0.66, 0.64, 0.60), (0.58, 0.57, 0.55)],
                                         windows="shutters", shutters=_SHUT_SIERRA, frame=_GRANITE_FRAME),
                              stone_plain=dict(gen="granite", colors=[(0.62, 0.61, 0.58), (0.56, 0.55, 0.53)]),
                              stone_base=dict(gen="granite", colors=[(0.62, 0.61, 0.58), (0.66, 0.64, 0.60)], windows="shutters",
                                              shutters=_SHUT_SIERRA, frame=_GRANITE_FRAME),
                              plaster=dict(colors=[(0.93, 0.92, 0.88), (0.90, 0.86, 0.76), (0.88, 0.82, 0.68), (0.92, 0.88, 0.80)],
                                           shutters=_SHUT_SIERRA, band=None),
                              sillar=dict(gen="sillar", colors=[(0.70, 0.69, 0.66)], windows=None)),
                   roofs=dict(teja=dict(colors=[(0.56, 0.36, 0.26), (0.50, 0.34, 0.26), (0.62, 0.40, 0.28)])),
                   kinds=dict(house=dict(walls=dict(plaster=0.55, stone=0.45), base=dict(stone_base=0.6, none=0.4)),
                              detached=dict(walls=dict(plaster=0.85, brick=0.15), base=dict(stone_base=0.7, none=0.3),
                                            shapes=dict(gable=0.5, hipped=0.5)),
                              farm=dict(walls=dict(stone_plain=0.7, block=0.3)),
                              shed=dict(walls=dict(stone_plain=0.8, plaster_plain=0.2)),
                              church=dict(walls=dict(sillar=1.0, stone_plain=0.0), tower="sillar")),
                   plinth=3.0),    # zócalo = toda la planta baja de granito (arriba revoco)
    # Italia (Toscana): revocos de colores, persianas verdes, coppi de pendiente baja, muchas azoteas
    "mediterranean": dict(base="castilian",
                         walls=dict(plaster=dict(colors=[(0.90, 0.74, 0.48), (0.88, 0.62, 0.48), (0.93, 0.86, 0.66), (0.82, 0.52, 0.40),
                                                         (0.94, 0.90, 0.80), (0.86, 0.78, 0.56)],
                                                 windows="persiane", shutters=[(0.24, 0.36, 0.22), (0.30, 0.42, 0.28), (0.36, 0.30, 0.22)]),
                                    flats=dict(colors=[(0.92, 0.82, 0.60), (0.90, 0.70, 0.56), (0.94, 0.90, 0.82)], windows="persiane_flats",
                                               shutters=[(0.24, 0.36, 0.22)]),
                                    stone=dict(colors=[(0.64, 0.60, 0.54), (0.60, 0.55, 0.48)], shutters=[(0.24, 0.36, 0.22), (0.36, 0.30, 0.22)])),
                         roofs=dict(teja=dict(colors=[(0.74, 0.44, 0.28), (0.68, 0.42, 0.30), (0.78, 0.50, 0.34)])),
                         kinds=dict(house=dict(walls=dict(plaster=0.8, stone=0.2), shapes=dict(hipped=0.45, gable=0.35, flat=0.2), pitch=(14, 20)),
                                    detached=dict(walls=dict(plaster=1.0), shapes=dict(hipped=0.6, gable=0.2, flat=0.2), pitch=(14, 20)),
                                    apartments=dict(walls=dict(flats=1.0), shapes=dict(hipped=0.5, flat=0.5), pitch=(14, 18)))),
    # Alpes (Valais / Valle d'Aosta): zócalo de piedra y planta alta de madera, cubiertas de losa de piedra o pizarra
    "alpine": dict(base="castilian",
                   walls=dict(stone=dict(gen="granite", colors=[(0.56, 0.55, 0.53), (0.60, 0.58, 0.55)], windows="shutters",
                                         shutters=[(0.36, 0.22, 0.14), (0.30, 0.20, 0.14), (0.56, 0.18, 0.14)]),
                              wood=dict(gen="wood", colors=[(0.40, 0.26, 0.16), (0.34, 0.22, 0.14), (0.48, 0.32, 0.20)], windows="shutters",
                                        shutters=[(0.82, 0.80, 0.74), (0.56, 0.18, 0.14), (0.30, 0.20, 0.14)]),
                              plaster=dict(colors=[(0.92, 0.91, 0.88), (0.88, 0.86, 0.80)], windows="shutters",
                                           shutters=[(0.36, 0.22, 0.14), (0.56, 0.18, 0.14), (0.26, 0.34, 0.24)]),
                              stone_plain=dict(gen="granite", colors=[(0.56, 0.55, 0.53), (0.50, 0.49, 0.47)]),
                              stone_base=dict(gen="granite", colors=[(0.55, 0.54, 0.52), (0.60, 0.58, 0.55)], windows="shutters",
                                              shutters=[(0.36, 0.22, 0.14), (0.30, 0.20, 0.14)]),
                              wood_plain=dict(gen="wood", colors=[(0.36, 0.24, 0.15), (0.44, 0.30, 0.19)], windows=None)),
                   roofs=dict(teja=dict(gen="losa", colors=[(0.46, 0.45, 0.43), (0.52, 0.50, 0.47), (0.40, 0.40, 0.40)]),
                              pizarra=dict(gen="pizarra", colors=[(0.26, 0.27, 0.29), (0.32, 0.32, 0.33)]),
                              chapa=dict(colors=[(0.40, 0.42, 0.44), (0.52, 0.30, 0.24)])),
                   kinds=dict(house=dict(levels=([2, 3], [0.6, 0.4]), walls=dict(wood=0.45, plaster=0.35, stone=0.2),
                                         base=dict(stone_base=0.9, none=0.1), shapes=dict(gable=0.9, hipped=0.1), pitch=(26, 34),
                                         roofs=dict(teja=0.6, pizarra=0.4)),
                              detached=dict(walls=dict(wood=0.5, plaster=0.5), base=dict(stone_base=0.9, none=0.1),
                                            shapes=dict(gable=0.9, hipped=0.1), pitch=(26, 32), roofs=dict(teja=0.5, pizarra=0.5)),
                              apartments=dict(walls=dict(flats=1.0), shapes=dict(gable=0.7, hipped=0.3), pitch=(24, 30),
                                              roofs=dict(pizarra=0.7, chapa=0.3)),
                              farm=dict(walls=dict(wood_plain=0.6, stone_plain=0.4), base=dict(stone_base=1.0), shapes=dict(gable=1.0),
                                        pitch=(26, 32), roofs=dict(teja=0.7, chapa=0.3)),
                              shed=dict(walls=dict(wood_plain=0.7, stone_plain=0.3), shapes=dict(gable=1.0), pitch=(26, 32),
                                        roofs=dict(teja=0.7, chapa=0.3)),
                              garage=dict(walls=dict(wood_plain=0.5, stone_plain=0.5), roofs=dict(teja=0.5, chapa=0.5)),
                              church=dict(walls=dict(plaster_plain=1.0), roofs=dict(pizarra=1.0), pitch=(30, 34), tower="plaster_plain")),
                   plinth=2.8),
}

# names before the English translation (kept for one version; tools/migrate_config.py rewrites them)
ALIASES = {"castellano": "castilian", "riojano": "rioja", "mediterraneo": "mediterranean", "alpino": "alpine"}


def _merge(a, b):
    out = copy.deepcopy(a)
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def style(cfg):
    """Estilo completo a partir de BUILDING_STYLE (nombre o dict con base)."""
    if cfg is None:
        return None
    if isinstance(cfg, str):
        cfg = dict(base=cfg)
    base = cfg.get("base", "castilian")
    if base in ALIASES:
        print(f"note: BUILDING_STYLE \"{base}\" is now \"{ALIASES[base]}\" (the old name will be removed in the next version)",
              file=sys.stderr)
        base = ALIASES[base]
    s = STYLES[base]
    if s.get("base"):
        s = _merge(style(dict(base=s["base"])), {k: v for k, v in s.items() if k != "base"})
    s = _merge(s, {k: v for k, v in cfg.items() if k != "base"})
    # los acabados que hereda una variante (p. ej. stone con otro gen) conservan lo que no cambia
    return s


def kind_of(tg, area, isolated):
    """Tipo de edificio según las etiquetas (OSM o Catastro) y la planta."""
    b = tg.get("building", "yes")
    try:
        lv = float(str(tg.get("building:levels", "0")).split(";")[0])
    except ValueError:
        lv = 0
    if b in ("church", "chapel", "cathedral") or tg.get("amenity") == "place_of_worship":
        return "church"
    if b in ("apartments", "residential", "dormitory", "hotel") or (lv >= 3 and area >= 120):
        return "apartments"
    if b in ("industrial", "warehouse", "manufacture", "factory") or (b in ("yes", "commercial") and area > 700):
        return "industrial"
    if b in ("commercial", "retail", "supermarket", "office", "kiosk", "service", "public", "school", "civic"):
        return "commercial"
    if b in ("garage", "garages", "carport", "roof"):
        return "garage"
    if b in ("shed", "hut", "cabin") or area < 30:
        return "shed"
    if b in ("barn", "farm_auxiliary", "stable", "cowshed", "agricultural", "greenhouse", "winery", "farm"):
        return "farm" if b != "farm" else "house"
    if b in ("detached", "villa", "bungalow") or (b in ("house", "yes") and isolated and area < 220):
        return "detached"
    return "house"


def pick(rng, weights):
    ks = list(weights); w = np.array([weights[k] for k in ks], float)
    return ks[int(rng.choice(len(ks), p=w / w.sum()))]


# ------------------------------------------------------------------------------ texturas
def _grain(name, size):
    f = next((CC0 / name).glob("*_Color.jpg"))
    a = np.asarray(Image.open(f).convert("L").resize((size, size), Image.LANCZOS)).astype(np.float32) / 255
    return a / a.mean()


def _stain(rng, size, s=40):
    st = gaussian_filter(rng.random((size, size)), s)
    return (st - st.min()) / (st.max() - st.min())


def gen_stone(rng, col, size):
    px = size / FACADE
    img = np.zeros((size, size, 3), np.float32)
    grain = _grain("Rock058", size)
    base = np.array(col)
    y = 0
    while y < size:
        hh = int(rng.uniform(0.33, 0.46) * px)
        x = int(-rng.uniform(0, 0.6) * px)
        while x < size:
            ww = int(rng.uniform(0.45, 0.95) * px)
            c = base * (0.82 + 0.3 * rng.random()) * np.array([1, 0.98 + 0.05 * rng.random(), 0.95 + 0.1 * rng.random()])
            x0, x1 = max(x, 0), min(x + ww, size); y1 = min(y + hh, size)
            if x1 <= x0:                                 # bloque entero fuera por la izquierda (x1 < 0 = toda la fila)
                x += ww; continue
            img[y:y1, x0:x1] = c
            img[y:y1, x0:min(x0 + 3, x1)] *= 0.62
            x += ww
        img[y:min(y + 3, size)] *= 0.62
        y += hh
    img *= grain[..., None] ** 0.45
    return gaussian_filter(img, (0.7, 0.7, 0))


def _noise(rng, size, s):
    n = gaussian_filter(rng.standard_normal((size, size)).astype(np.float32), s, mode="wrap")
    return n / (n.std() + 1e-9)


def _granite_grain(rng, img, size, px, amount=1.0):
    """Grano del granito sobre una imagen: moteado fino, biotita (motas oscuras) y feldespato (motas claras)."""
    fine = rng.random((size, size)).astype(np.float32)
    mot = 1 + 0.035 * amount * _noise(rng, size, 1.0) + 0.04 * _noise(rng, size, px * 0.05)
    img = img * mot[..., None]
    dark = np.clip(gaussian_filter((fine < 0.03).astype(np.float32), 0.45) * 2.0, 0, 1)
    light = np.clip(gaussian_filter((fine > 0.975).astype(np.float32), 0.45) * 2.0, 0, 1)
    return img * (1 - 0.32 * amount * dark)[..., None] + 0.10 * amount * light[..., None]


def gen_granite(rng, col, size):
    """Mampostería careada de granito (sierra de Madrid, Guadarrama, Gredos): piedras poligonales de cara plana,
    de 20-50 cm, con llagas finas de mortero claro algo hundidas; grises con alguna parda y alguna más oscura."""
    from scipy.spatial import cKDTree
    px = size / FACADE
    # semillas en hiladas irregulares (piedras algo más anchas que altas)
    seeds = []
    y = 0.0
    while y < size + px * 0.5:
        hh = rng.uniform(0.22, 0.48) * px
        x = -rng.uniform(0, 0.4) * px
        while x < size + px * 0.5:
            ww = rng.uniform(0.28, 0.80) * px
            seeds.append((x + ww / 2 + rng.uniform(-0.2, 0.2) * ww, y + hh / 2 + rng.uniform(-0.25, 0.25) * hh))
            x += ww
        y += hh
    seeds = np.array(seeds)
    sx = np.concatenate([seeds[:, 0] - size, seeds[:, 0], seeds[:, 0] + size])     # repetición horizontal
    sy = np.tile(seeds[:, 1], 3)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    wob = _noise(rng, size, px * 0.03) * (0.006 * px)
    d, i = cKDTree(np.column_stack([sx, sy])).query(np.column_stack([xx.ravel(), yy.ravel()]), k=2)
    edge = ((d[:, 1] - d[:, 0]) / 2).reshape(size, size) + wob     # distancia a la llaga
    cid = (i[:, 0] % len(seeds)).reshape(size, size)
    n = len(seeds)
    k = rng.random(n)
    tone = np.where(k < 0.16, 1, np.where(k < 0.30, 2, 0))          # 0 gris, 1 pardo, 2 oscuro
    tint_ = np.array([(1.0, 1.0, 1.0), (1.04, 1.0, 0.93), (0.84, 0.84, 0.85)])[tone]
    sh = rng.uniform(0.86, 1.12, n)[:, None] * tint_
    # cara de cada piedra: plano algo inclinado (facetas), sin abombar
    gxs, gys = rng.normal(0, 0.10, n), rng.normal(0, 0.10, n)
    i0 = i[:, 0].reshape(size, size)                   # semilla de verdad (también las copias de los lados)
    face = 1 + (gxs[cid] * (xx - sx[i0]) + gys[cid] * (yy - sy[i0])) / px
    img = np.array(col, np.float32)[None, None] * sh[cid] * face[..., None]
    img = _granite_grain(rng, img, size, px)
    joint = rng.uniform(0.006, 0.014, n)[cid] * px                   # media llaga 0,6-1,4 cm
    stone = edge > joint
    mortar = np.array((0.74, 0.73, 0.69), np.float32) * (0.92 + 0.06 * _noise(rng, size, 1.2))[..., None]
    img = np.where(stone[..., None], img, mortar)
    # relieve: la llaga hundida (sombra bajo el borde superior, luz en el inferior) y aristas algo redondeadas
    Hh = np.clip((edge - joint) / (0.02 * px), 0, 1) ** 0.5
    Hs = gaussian_filter(Hh, 0.8)
    gy, gx = np.gradient(Hs)
    shade = 1 + np.clip(-(gy * 0.8 + gx * 0.4) * (px / 45), -0.35, 0.25)
    ao = 0.80 + 0.20 * np.clip(gaussian_filter(Hh, 2.0) * 1.3, 0, 1)
    img = img * (shade * ao)[..., None]
    damp = np.clip(1 - (np.arange(size)[::-1] / px) / 1.0, 0, 1)[:, None] * (0.5 + 0.5 * _stain(rng, size, px * 0.3))
    img *= (1 - 0.14 * damp)[..., None]
    img *= (0.95 + 0.07 * _stain(rng, size, px * 0.6))[..., None]
    return np.clip(gaussian_filter(img, (0.4, 0.4, 0)), 0, 1)


def gen_sillar(rng, col, size):
    """Sillería de granito: bloques escuadrados en hiladas (40 cm), juntas finas, cara abujardada."""
    px = size / FACADE
    img = np.zeros((size, size, 3), np.float32); J = np.ones((size, size), np.float32)
    y = 0
    while y < size:
        hh = int(rng.uniform(0.34, 0.46) * px)
        x = int(-rng.uniform(0, 0.7) * px)
        while x < size:
            ww = int(rng.uniform(0.55, 0.95) * px)
            x0, x1, y1 = max(x, 0), min(x + ww, size), min(y + hh, size)
            if x1 <= x0:
                x += ww; continue
            img[y:y1, x0:x1] = np.array(col) * rng.uniform(0.92, 1.07)
            J[y:y1, x0:min(x0 + 2, x1)] = 0.0
            x += ww
        J[y:min(y + 2, size)] = 0.0
        y += hh
    img = _granite_grain(rng, img, size, px, 0.8)
    img = img * (0.62 + 0.38 * gaussian_filter(J, 0.7))[..., None]
    return np.clip(gaussian_filter(img, (0.4, 0.4, 0)), 0, 1)


def gen_plaster(rng, col, size):
    g = _grain("Plaster001", size)
    img = np.ones((size, size, 3), np.float32) * np.array(col) * (g[..., None] ** 1.3)
    img *= (0.88 + 0.16 * _stain(rng, size))[..., None]
    # suciedad que baja del alero y salpicado en la base
    v = np.linspace(0, 1, size)[:, None]
    img *= (1 - 0.06 * np.clip(1 - v * 8, 0, 1))[..., None]
    return img


def gen_brick(rng, col, size):
    px = size / FACADE
    bh, bw, j = 0.075 * px, 0.26 * px, max(1, int(0.012 * px))
    img = np.zeros((size, size, 3), np.float32)
    rows = int(size / bh) + 1
    for r in range(rows):
        y0 = int(r * bh); y1 = min(int((r + 1) * bh), size)
        off = (bw / 2) * (r % 2)
        x = -off
        while x < size:
            x0, x1 = int(max(x, 0)), int(min(x + bw, size))
            img[y0:y1, x0:x1] = np.array(col) * rng.uniform(0.8, 1.15) * np.array([1, rng.uniform(0.92, 1.05), rng.uniform(0.9, 1.05)])
            img[y0:y1, x0:min(x0 + j, x1)] = (0.70, 0.67, 0.60)
            x += bw
        img[y0:min(y0 + j, size)] = (0.70, 0.67, 0.60)
    img *= _grain("Plaster001", size)[..., None] ** 0.6
    return gaussian_filter(img, (0.5, 0.5, 0))


def gen_wood(rng, col, size):
    """Tablas verticales de alerce envejecido (0,18-0,26 m) con veta."""
    px = size / FACADE
    img = np.zeros((size, size, 3), np.float32)
    x = 0
    while x < size:
        w = int(rng.uniform(0.18, 0.26) * px)
        c = np.array(col) * rng.uniform(0.8, 1.2)
        img[:, x:x + w] = c
        img[:, x:min(x + 2, size)] *= 0.45
        x += w
    vein = gaussian_filter(rng.standard_normal((size, size)), (18, 0.8))
    img *= (1 + 0.5 * vein / (np.abs(vein).max() + 1e-6))[..., None]
    img *= (0.85 + 0.2 * _stain(rng, size, 25))[..., None]
    return np.clip(img, 0, 1)


def gen_metal(rng, col, size):
    """Chapa grecada vertical (nave): nervios cada 0,25 m, banda de lucernario alta, algo de óxido abajo."""
    px = size / FACADE
    xx = np.arange(size) / px
    rib = 0.5 + 0.5 * np.cos(2 * np.pi * xx / 0.25)
    img = np.array(col)[None, None] * (0.78 + 0.28 * rib)[None, :, None] * np.ones((size, 1, 1))
    v = np.linspace(0, 1, size)[:, None, None]                 # 0 = arriba de la imagen
    img = np.where((v > 0.08) & (v < 0.14), np.array((0.80, 0.84, 0.86)) * (0.9 + 0.1 * rib)[None, :, None], img)
    img *= (1 - 0.18 * np.clip((v - 0.85) / 0.15, 0, 1) * _stain(rng, size, 12)[..., None])
    return img


def gen_block(rng, col, size):
    """Bloque de hormigón (0,40 x 0,20 m) con llagas finas."""
    px = size / FACADE
    img = np.ones((size, size, 3), np.float32) * np.array(col)
    bh, bw = 0.2 * px, 0.4 * px
    for r in range(int(size / bh) + 1):
        y = int(r * bh); img[y:y + 2] *= 0.78
        off = (bw / 2) * (r % 2)
        for c in range(-1, int(size / bw) + 2):
            x = int(c * bw + off)
            if 0 <= x < size:
                img[y:min(int(y + bh), size), x:x + 2] *= 0.78
    img *= _grain("Plaster001", size)[..., None] ** 0.9
    img *= (0.9 + 0.14 * _stain(rng, size, 30))[..., None]
    return img


def _rect(img, px, x0, y0, w, h, col):
    """Rectángulo en metros (x desde la izquierda, y desde abajo) sobre una imagen con la fila 0 arriba."""
    size = img.shape[0]
    r1 = int(size - y0 * px); r0 = int(size - (y0 + h) * px)
    c0, c1 = int(x0 * px), int((x0 + w) * px)
    img[max(r0, 0):max(r1, 0), max(c0, 0):max(c1, 0)] = col
    return r0, r1, c0, c1


def _rect_tex(img, px, x0, y0, w, h, tex):
    """Como _rect pero copiando ese trozo de otra textura (recercados de sillería)."""
    size = img.shape[0]
    r1 = int(size - y0 * px); r0 = int(size - (y0 + h) * px)
    c0, c1 = int(x0 * px), int((x0 + w) * px)
    img[max(r0, 0):max(r1, 0), max(c0, 0):max(c1, 0)] = tex[max(r0, 0):max(r1, 0), max(c0, 0):max(c1, 0)]


def windows(img, kind, rng, shutter, frame_cfg=None):
    """Huecos de la fachada (2 plantas de 3 m, 2 huecos por planta): shutters (contraventanas de madera), blinds
    (persiana enrollable), persiane (persianas de lamas a la italiana), flats (pisos: balcones con barandilla),
    shop (escaparates en la planta baja)."""
    size = img.shape[0]; px = size / FACADE
    glass = np.array((0.06, 0.07, 0.08)); frame = np.array((0.80, 0.76, 0.68))
    sh = np.array(shutter)
    ftex, fw = None, 0.08
    if frame_cfg:                                     # recercado de sillería (dintel, jambas y alféizar de granito)
        frame = np.array(frame_cfg["col"]); fw = float(frame_cfg.get("w", 0.16))
        ftex = gen_sillar(np.random.default_rng(int(rng.integers(1 << 30))), frame_cfg["col"], size)
    for storey in range(2):
        for k in range(2):
            cx = k * 3.0 + 1.5
            door = storey == 0 and k == 0 and kind not in ("flats", "persiane_flats")
            if kind == "shop" and storey == 0:
                _rect(img, px, cx - 1.25, 0.0, 2.5, 2.6, frame * 0.5)
                _rect(img, px, cx - 1.15, 0.08, 2.3, 2.45, glass * 1.8 + 0.06)
                _rect(img, px, cx - 1.3, 2.75, 2.6, 0.35, np.array((0.55, 0.20, 0.16)) if k == 0 else np.array((0.20, 0.30, 0.45)))
                continue
            if door:
                if ftex is not None:
                    _rect_tex(img, px, cx - 0.5 - fw, 0.0, 1.0 + 2 * fw, 2.2 + fw * 1.4, ftex)
                else:
                    _rect(img, px, cx - 0.6, 0.0, 1.2, 2.3, frame)
                _rect(img, px, cx - 0.5, 0.0, 1.0, 2.2, sh * 0.8)
                continue
            if kind in ("flats", "persiane_flats") and storey >= 0:
                y0 = storey * 3.0 + 0.3
                _rect(img, px, cx - 0.7, y0, 1.4, 2.2, frame)                     # balconera
                _rect(img, px, cx - 0.6, y0 + 0.05, 1.2, 2.05, glass)
                if kind == "persiane_flats":
                    _rect(img, px, cx - 0.6, y0 + 0.05, 1.2, 2.05, sh)
                    for j in range(18):
                        _rect(img, px, cx - 0.6, y0 + 0.05 + j * 0.114, 1.2, 0.03, sh * 0.7)
                else:
                    _rect(img, px, cx - 0.6, y0 + 1.3, 1.2, 0.75, np.array((0.42, 0.38, 0.32)))   # persiana medio bajada
                _rect(img, px, cx - 1.0, y0 - 0.15, 2.0, 0.15, frame * 0.85)       # losa del balcón
                for j in range(13):                                               # barandilla
                    _rect(img, px, cx - 0.95 + j * 0.155, y0, 0.03, 1.0, np.array((0.12, 0.12, 0.12)))
                _rect(img, px, cx - 1.0, y0 + 0.95, 2.0, 0.05, np.array((0.12, 0.12, 0.12)))
                continue
            w, h, y0 = 0.9, 1.25, storey * 3.0 + 1.0
            if ftex is not None:
                _rect_tex(img, px, cx - w / 2 - fw, y0 - fw, w + 2 * fw, h + fw * 2.4, ftex)
            else:
                _rect(img, px, cx - w / 2 - 0.08, y0 - 0.08, w + 0.16, h + 0.16, frame)
            r0, r1, c0, c1 = _rect(img, px, cx - w / 2, y0, w, h, glass)
            if kind == "blinds":
                _rect(img, px, cx - w / 2, y0 + h * 0.45, w, h * 0.55, np.array((0.78, 0.76, 0.70)))
                for j in range(8):
                    _rect(img, px, cx - w / 2, y0 + h * 0.45 + j * h * 0.07, w, 0.012, np.array((0.6, 0.58, 0.54)))
            elif kind in ("shutters", "persiane"):
                for sgn in (-1, 1):
                    x0 = cx + (w / 2 + 0.02 if sgn > 0 else -w / 2 - 0.47)
                    _rect(img, px, x0, y0, 0.45, h, sh)
                    if kind == "persiane":
                        for j in range(12):
                            _rect(img, px, x0, y0 + j * h / 12, 0.45, 0.02, sh * 0.65)
                    else:
                        _rect(img, px, x0 + 0.21, y0, 0.03, h, sh * 0.75)
            if ftex is not None:
                _rect_tex(img, px, cx - w / 2 - fw - 0.06, y0 - fw - 0.02, w + 2 * fw + 0.12, 0.10, ftex * 0.92)
            else:
                _rect(img, px, cx - w / 2 - 0.12, y0 - 0.12, w + 0.24, 0.08, frame * 0.9)      # alféizar


def gen_teja(rng, col, size):
    """Teja curva (canal y cobija, hiladas de 0,4 m) del color dado (el de villages.tex_roof con otro tono)."""
    px = size / ROOF_TEX
    x = np.arange(size) / px; y = np.arange(size) / px
    X, Y = np.meshgrid(x, y)
    col_w = 0.2
    ci = np.floor(X / col_w).astype(int); fx = (X / col_w) % 1
    cover = ci % 2 == 0
    prof = np.where(cover, np.sin(np.pi * fx), 0.55 + 0.3 * (1 - np.sin(np.pi * fx)))
    off = np.where(cover, 0.0, 0.2)
    ry = ((Y + off) / 0.4) % 1; rid = np.floor((Y + off) / 0.4).astype(int)
    lap = np.clip(1 - ry / 0.12, 0, 1) * 0.35
    rnd = rng.random(1000)[(ci * 131 + rid * 17) % 997]
    c = np.array(col)
    base = np.stack([c[0] - 0.12 * rnd, c[1] - 0.08 * rnd, c[2] - 0.06 * rnd], -1)
    lichen = gaussian_filter(rng.random((size, size)), 6) > 0.53
    base = np.where(lichen[..., None], base * 0.7 + np.array((0.55, 0.52, 0.38)) * 0.3, base)
    return base * ((0.62 + 0.45 * prof) * (1 - lap))[..., None] * _grain("Plaster001", size)[..., None] ** 0.5


def gen_losa(rng, col, size):
    """Losas de piedra (lose alpinas): placas irregulares solapadas en hiladas de 0,35-0,5 m."""
    px = size / ROOF_TEX
    img = np.zeros((size, size, 3), np.float32)
    y = 0
    while y < size:
        hh = int(rng.uniform(0.35, 0.5) * px)
        x = int(-rng.uniform(0, 0.5) * px)
        while x < size:
            ww = int(rng.uniform(0.4, 0.8) * px)
            c = np.array(col) * rng.uniform(0.75, 1.2)
            x0, x1 = max(x, 0), min(x + ww, size)
            sl = img[y:min(y + hh, size), x0:x1]
            grad = np.linspace(0.75, 1.05, sl.shape[0])[:, None, None]      # sombra del solape arriba
            sl[:] = c * grad
            img[y:min(y + hh, size), x0:min(x0 + 3, x1)] *= 0.5
            x += ww
        y += hh
    img *= _grain("Rock058", size)[..., None] ** 0.7
    lichen = gaussian_filter(rng.random((size, size)), 5) > 0.55
    img = np.where(lichen[..., None], img * 0.75 + np.array((0.55, 0.55, 0.40)) * 0.25, img)
    return img


def gen_pizarra(rng, col, size):
    """Pizarra: placas rectangulares de 0,25 x 0,35 m al tresbolillo."""
    px = size / ROOF_TEX
    img = np.zeros((size, size, 3), np.float32)
    bh, bw = 0.18 * px, 0.25 * px
    for r in range(int(size / bh) + 1):
        y0 = int(r * bh); y1 = min(int((r + 1) * bh), size)
        off = bw / 2 * (r % 2)
        for c in range(-1, int(size / bw) + 2):
            x0 = int(c * bw + off); x1 = int(x0 + bw)
            sl = img[y0:y1, max(x0, 0):max(min(x1, size), 0)]
            if sl.size:
                sl[:] = np.array(col) * rng.uniform(0.82, 1.18) * np.linspace(0.8, 1.05, sl.shape[0])[:, None, None]
                img[y0:y1, max(x0, 0):max(min(x0 + 2, size), 0)] *= 0.55
    img *= _grain("Rock058", size)[..., None] ** 0.35
    return img


def gen_chapa(rng, col, size):
    """Chapa grecada a lo largo de la pendiente (v) con algo de óxido y suciedad."""
    px = size / ROOF_TEX
    xx = np.arange(size) / px
    rib = 0.5 + 0.5 * np.cos(2 * np.pi * xx / 0.2)
    img = np.array(col)[None, None] * (0.75 + 0.3 * rib)[None, :, None] * np.ones((size, 1, 1))
    img *= (0.85 + 0.2 * _stain(rng, size, 30))[..., None]
    return img


def gen_flat(rng, col, size):
    """Azotea: grava / tela asfáltica con manchas."""
    g = gaussian_filter(rng.random((size, size)), 1.0)
    img = np.array(col)[None, None] * (0.8 + 0.4 * g[..., None])
    img *= (0.85 + 0.2 * _stain(rng, size, 30))[..., None]
    return img


GEN = dict(stone=gen_stone, granite=gen_granite, plaster=gen_plaster, brick=gen_brick, wood=gen_wood, metal=gen_metal,
           block=gen_block, sillar=gen_sillar, teja=gen_teja, losa=gen_losa, pizarra=gen_pizarra, chapa=gen_chapa, flat=gen_flat)


def textures(S, used=None):
    """dict nombre de material -> imagen uint8 RGB (fila 0 = arriba; v = 0 abajo en la malla). used: solo esos."""
    out = {}
    for fam, prefix, size in (("walls", "w_", 1024), ("roofs", "roof_", 512)):
        for name, f in S[fam].items():
            for i, col in enumerate(f["colors"]):
                key = f"{prefix}{name}_{i}"
                if used is not None and key not in used:
                    continue
                rng = np.random.default_rng(abs(hash((name, i))) % 2 ** 31 if False else sum(map(ord, key)) * 7 + i)
                img = GEN[f.get("gen", "plaster")](rng, col, size)
                img = img.copy()
                if fam == "walls" and f.get("band") and i % 2 == 1:      # zócalo pintado de 0,9 m (la mitad de los colores)
                    img[-int(0.9 * size / FACADE):] = np.array(f["band"]) * (0.9 + 0.15 * _stain(rng, size, 8)[-int(0.9 * size / FACADE):, :, None])
                if fam == "walls" and f.get("windows"):
                    shut = f.get("shutters") or _SHUT_ES
                    windows(img, f["windows"], rng, shut[i % len(shut)], f.get("frame"))
                out[key] = (np.clip(np.flipud(img), 0, 1) * 255).astype(np.uint8)
    return out
