"""Seasons of the vegetation: the accepted values of SEASON and the autumn colours of each species.

Autumn is not one tint per species: each deciduous species has a palette (a list of leaf colours with a weight), the
leaves of its sprites are repainted with each colour (trees.py), and the tone of each tree comes half from a soft patch
of ~60 m and half from chance, so that a hillside is neither of one colour nor confetti. terrain_tex.py paints the crowns
of the photo with the same palettes and the same patches (the position is all they share), so the far slopes match
the trees.

No mapcfg here: the GUI and the self-tests use this module without an active map.
"""
from __future__ import annotations

import zlib

import numpy as np

SEASONS = ("spring", "summer", "autumn", "winter")
DEFAULT = "autumn"

PATCH_M = 60.0                           # size of the soft patches of the same tone
PATCH_SHARE = 0.5                        # how much of the tone comes from the patch (the rest is chance)


def check(season, where: str = "SEASON") -> str:
    """The season, or an error: a misspelt value used to be taken silently as autumn."""
    if season not in SEASONS:
        raise SystemExit(f"{where} = {season!r}: unknown season; use one of {', '.join(SEASONS)}")
    return season


def get(cfg, default: str = DEFAULT) -> str:
    """SEASON of a config (module or dict), checked."""
    v = cfg.get("SEASON", default) if isinstance(cfg, dict) else getattr(cfg, "SEASON", default)
    return check(v)


# crown of a deciduous tree without leaves seen from afar (terrain_tex.py): grey-brown
WINTER_CROWN = (0.30, 0.265, 0.23)


# ------------------------------------------------------------------------------------------- palettes
# leaf colours of the catalogue species in autumn: (name, mean sRGB colour of the leaf, weight). The sprites'
# natural leaf has a mean luminance of ~0.23-0.29, so these are about as bright as the old tints. Minor tones go at
# the ends of each list (the tone of a tree is a position along it, so neighbouring patches are related colours), and
# the tree that stays green goes last: GREEN_SHARE of the species is added with it.
GREEN = ("verde", (0.20, 0.30, 0.10))
GREEN_SHARE = {"haya": 0.22, "frondosa": 0.25, "roble": 0.28, "quejigo": 0.30, "melojo": 0.25, "castano": 0.25,
               "chopo": 0.22, "chopo_lombardo": 0.22, "abedul": 0.20, "alerce": 0.20, "fresno": 0.30,
               "frutal": 0.10, "almendro": 0.15, "aliso": 0.35, "sauce": 0.30, "avellano": 0.25,
               "borde_atlantico": 0.30, "borde_ribera": 0.30}
PALETTES = {
    "haya": [("rojizo", (0.50, 0.13, 0.07), 1.0), ("cobre", (0.46, 0.21, 0.07), 2.0),
             ("naranja", (0.62, 0.28, 0.05), 3.0), ("ocre", (0.52, 0.34, 0.08), 3.0),
             ("verde amarillento", (0.38, 0.40, 0.09), 2.0)],
    "frondosa": [("cobre", (0.46, 0.21, 0.07), 1.5), ("naranja", (0.62, 0.28, 0.05), 3.0),
                 ("ocre", (0.52, 0.34, 0.08), 3.0), ("verde amarillento", (0.38, 0.40, 0.09), 2.0)],
    "roble": [("rojizo", (0.44, 0.16, 0.08), 1.0), ("marron", (0.36, 0.24, 0.10), 4.0),
              ("ocre", (0.46, 0.32, 0.10), 3.0), ("verde apagado", (0.27, 0.30, 0.14), 2.0)],
    "castano": [("ocre", (0.50, 0.33, 0.08), 3.0), ("amarillo", (0.60, 0.46, 0.07), 4.0),
                ("verde claro", (0.36, 0.42, 0.12), 2.0)],
    "chopo": [("dorado", (0.60, 0.40, 0.05), 2.0), ("amarillo", (0.62, 0.50, 0.06), 4.0),
              ("verde claro", (0.36, 0.43, 0.11), 2.0)],
    "abedul": [("dorado", (0.60, 0.40, 0.05), 2.0), ("amarillo", (0.62, 0.50, 0.06), 4.0),
               ("verde claro", (0.36, 0.43, 0.11), 2.0)],
    "alerce": [("dorado", (0.60, 0.40, 0.05), 2.0), ("amarillo", (0.62, 0.50, 0.06), 4.0),
               ("verde claro", (0.36, 0.43, 0.11), 2.0)],
    "fresno": [("morado", (0.34, 0.20, 0.28), 0.6), ("amarillo", (0.60, 0.50, 0.08), 3.0),
               ("amarillo verdoso", (0.46, 0.46, 0.09), 4.0)],
    "frutal": [("rojo", (0.52, 0.10, 0.07), 3.0), ("naranja", (0.60, 0.27, 0.05), 3.0)],
    "almendro": [("ocre", (0.52, 0.34, 0.08), 3.0), ("amarillo", (0.60, 0.46, 0.07), 3.0)],
    "aliso": [("amarillo verdoso", (0.44, 0.44, 0.10), 2.0), ("verde apagado", (0.27, 0.32, 0.14), 4.0)],
    "sauce": [("amarillo verdoso", (0.46, 0.46, 0.12), 3.0), ("verde apagado", (0.28, 0.33, 0.15), 3.0)],
    "avellano": [("amarillo", (0.60, 0.48, 0.07), 3.0), ("verde claro", (0.36, 0.42, 0.12), 2.0)],
    "borde_atlantico": [("ocre", (0.50, 0.33, 0.08), 2.0), ("amarillo verdoso", (0.42, 0.43, 0.10), 3.0),
                        ("verde claro", (0.34, 0.41, 0.12), 2.0)],
    "borde_ribera": [("amarillo", (0.58, 0.48, 0.08), 2.0), ("amarillo verdoso", (0.42, 0.44, 0.10), 3.0),
                     ("verde claro", (0.34, 0.41, 0.12), 2.0)],
}
PALETTES["quejigo"] = PALETTES["melojo"] = PALETTES["roble"]
PALETTES["chopo_lombardo"] = PALETTES["chopo"]

# names a config may use for the same species (TREE_SPECIES of the maps made before the palettes), and the model of
# the sprite as a last resort
ALIASES = {"castagno": "castano", "faggio": "haya", "quercia": "roble", "roverella": "roble", "pioppo": "chopo",
           "frassino": "fresno", "larice": "alerce", "ontano": "aliso", "salice": "sauce", "betulla": "abedul",
           "nocciolo": "avellano", "cerezo": "frutal", "ciliegio": "frutal", "manzano": "frutal", "peral": "frutal",
           "melo": "frutal", "mandorlo": "almendro", "fagus": "haya", "roble_albar": "roble", "alamo": "chopo",
           "alamo_negro": "chopo", "sauce_llorón": "sauce"}
MODEL_KEY = {"proc_haya": "haya", "proc_melojo": "roble", "proc_castano": "castano", "proc_chopo": "chopo",
             "proc_chopo_lombardo": "chopo", "proc_alerce": "alerce", "proc_abedul": "abedul", "proc_fresno": "fresno",
             "proc_aliso": "aliso", "proc_sauce": "sauce", "proc_avellano": "avellano",
             "proc_borde_atlantico": "borde_atlantico", "proc_borde_ribera": "borde_ribera"}


def palette_key(name: str, model: str | None = None) -> str | None:
    """The catalogue species whose palette this TREE_SPECIES name uses, or None (evergreens, shrubs, unknown names
    with an unknown model)."""
    if name in PALETTES:
        return name
    if name in ALIASES:
        return ALIASES[name]
    return MODEL_KEY.get(model) if model else None


def season_key(key: str | None, season: str) -> str | None:
    """The palette of this season for a species key (the autumn palettes are PALETTES, the spring ones 'spring:<key>')."""
    return f"spring:{key}" if key and season == "spring" else key


def palette_for(name: str, spec, season: str) -> str | None:
    """Palette that repaints a species of TREE_SPECIES (spec = its tuple) in this season, or None: only in autumn and
    spring, and not if its fifth element says dict(palette=False) to keep the hand-written tint."""
    own = spec[4] if len(spec) > 4 and isinstance(spec[4], dict) else {}
    if season not in ("autumn", "spring") or own.get("palette", True) is False:
        return None
    return season_key(palette_key(name, spec[0]), season)


# spring: the young leaves are lighter and yellower than the summer ones (the sprites' leaf is a dark summer green), the
# oaks and beeches start bronze-green, and the almond and the fruit trees are in blossom (their leaves come later)
LEAF = (0.34, 0.46, 0.13)                  # young leaf under the blossom
_SPRING_GREENS = [("verde tierno", (0.36, 0.48, 0.11), 3.0), ("verde claro", (0.32, 0.46, 0.15), 3.0),
                  ("verde amarillento", (0.44, 0.50, 0.12), 2.0)]
SPRING = {
    "haya": _SPRING_GREENS + [("verde bronce", (0.40, 0.40, 0.12), 1.0)],
    "roble": _SPRING_GREENS + [("verde bronce", (0.40, 0.38, 0.12), 2.0)],
    "castano": _SPRING_GREENS,
    "chopo": _SPRING_GREENS, "abedul": _SPRING_GREENS, "alerce": _SPRING_GREENS, "fresno": _SPRING_GREENS,
    "frondosa": _SPRING_GREENS + [("verde bronce", (0.40, 0.40, 0.12), 1.0)],
    "aliso": _SPRING_GREENS, "sauce": _SPRING_GREENS, "avellano": _SPRING_GREENS,
    "borde_atlantico": _SPRING_GREENS, "borde_ribera": _SPRING_GREENS,
    "almendro": [("flor blanca", (0.84, 0.78, 0.76), 2.0), ("blanca y hoja", (0.84, 0.78, 0.76), 2.5),
                 ("poca flor blanca", (0.84, 0.78, 0.76), 1.5), ("flor rosada", (0.80, 0.58, 0.62), 1.5),
                 ("rosada y hoja", (0.80, 0.58, 0.62), 2.0), ("hoja tierna", LEAF, 1.0)],
    "frutal": [("flor blanca", (0.86, 0.84, 0.80), 2.5), ("blanca y hoja", (0.86, 0.84, 0.80), 2.5),
               ("poca flor blanca", (0.86, 0.84, 0.80), 1.5), ("rosada y hoja", (0.82, 0.64, 0.68), 1.5),
               ("hoja tierna", LEAF, 1.5)],
}
# share of the leaf of a tree in blossom that is covered with flowers (the rest is young leaf): blossom is not all
# white or all green. terrain_tex.py paints the mean of the two
BLOSSOM_COVER = {"flor blanca": 0.85, "blanca y hoja": 0.5, "poca flor blanca": 0.2, "flor rosada": 0.85,
                 "rosada y hoja": 0.5, "hoja tierna": 0.0}
SPRING["quejigo"] = SPRING["melojo"] = SPRING["roble"]
SPRING["chopo_lombardo"] = SPRING["chopo"]

# shrubs in flower in spring: species -> flower colour (the species that are not here do not flower). FLOWER_SHARE of
# the bushes of a species flower, by soft patches of ~70 m (trees.py)
FLOWERS = {"matorral": (0.88, 0.74, 0.10), "retama": (0.90, 0.78, 0.10), "jara": (0.93, 0.92, 0.88),
           "brezo": (0.60, 0.26, 0.52), "borde_mediterraneo": (0.88, 0.74, 0.10), "macchia": (0.88, 0.74, 0.10)}
FLOWER_SHARE = 0.25


_TONES = {}


def tones(key: str) -> list:
    """[(name, rgb array, weight)] of a species with the green tone added (autumn); the weights add up to 1. The spring
    palettes ('spring:<key>') have no extra green: they are all green or blossom."""
    if key.startswith("spring:"):
        if key not in _TONES:
            base = SPRING[key[7:]]
            tot = sum(w for _, _, w in base)
            _TONES[key] = [(n, np.array(c, float), w / tot) for n, c, w in base]
        return _TONES[key]
    if key not in _TONES:
        base = PALETTES[key]
        tot = sum(w for _, _, w in base)
        g = GREEN_SHARE.get(key, 0.25)
        out = [(n, np.array(c, float), w / tot * (1 - g)) for n, c, w in base]
        out.append((GREEN[0], np.array(GREEN[1], float), g))
        _TONES[key] = out
    return _TONES[key]


def second_color(rgb) -> np.ndarray:
    """Colour of the part of the crown that stays greener (inside and below): a green close to the tone's own."""
    rgb = np.asarray(rgb, float)
    if rgb[1] > rgb[0] * 1.2 and rgb[1] > rgb[2] * 1.6:          # already green: a bit yellower
        return np.array([rgb[0] * 1.25, rgb[1] * 1.05, rgb[2] * 0.9])
    return np.array(GREEN[1], float) * 1.05


# ----------------------------------------------------------------------------------------------- patches
def _lattice(ix, iy, seed):
    h = (ix * 374761393 + iy * 668265263 + seed * 2246822519) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    h = h ^ (h >> 16)
    return (h & 0xFFFF) / 65535.0


def patch(x, y, scale: float = PATCH_M, seed: int = 7):
    """Soft noise 0..1 of patches of ~scale m, a function of the position only (local metres): trees.py and
    terrain_tex.py get the same value at the same point."""
    x = np.asarray(x, float); y = np.asarray(y, float)
    out = np.zeros(np.broadcast(x, y).shape); tot = 0.0
    for k, (s, w) in enumerate(((scale, 1.0), (scale / 2.3, 0.45))):
        u, v = x / s, y / s
        i, j = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
        fu, fv = u - i, v - j
        fu, fv = fu * fu * (3 - 2 * fu), fv * fv * (3 - 2 * fv)
        a = _lattice(i, j, seed + k); b = _lattice(i + 1, j, seed + k)
        c = _lattice(i, j + 1, seed + k); d = _lattice(i + 1, j + 1, seed + k)
        out += w * ((a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv)
        tot += w
    return out / tot


def spread(p):
    """A patch value stretched to fill 0..1 (value noise stays near the middle)."""
    return np.clip((np.asarray(p, float) - 0.5) * 2.2 + 0.5, 0, 1)


_Q = []


def _calibrated(u):
    """u (patch and chance mixed, which piles up in the middle) -> uniform 0..1, so that the weights of a palette
    are the share of trees of each tone."""
    if not _Q:
        rng = np.random.default_rng(5)
        xs, ys = rng.uniform(0, 8000, (2, 120000))
        s = np.sort(PATCH_SHARE * spread(patch(xs, ys)) + (1 - PATCH_SHARE) * rng.random(len(xs)))
        _Q.append(s[np.linspace(0, len(s) - 1, 513).astype(int)])
    return np.interp(u, _Q[0], np.linspace(0, 1, 513))


def tone_u(x, y, r):
    """Position 0..1 along the palette of the tree at (x, y), r = chance 0..1 (uniform)."""
    return _calibrated(PATCH_SHARE * spread(patch(x, y)) + (1 - PATCH_SHARE) * np.asarray(r, float))


def tone_index(key: str, u) -> np.ndarray:
    """Tone of the palette of `key` at the position u along it."""
    cum = np.cumsum([w for _, _, w in tones(key)])
    return np.minimum(np.searchsorted(cum, np.asarray(u, float), side="right"), len(cum) - 1)


def rgb_at(key: str, u) -> np.ndarray:
    """Mean colour (…, 3) of the crown of the palette of `key` at the position u along it (a tree in blossom: the
    flowers and the leaf mixed)."""
    t = tones(key)
    cov = np.array([BLOSSOM_COVER.get(n, 1.0) if key.startswith("spring:") and key[7:] in ("almendro", "frutal") else 1.0 for n, _, _ in t])
    rgb = np.array([c * k + np.array(LEAF) * (1 - k) for (_, c, _), k in zip(t, cov)])
    return rgb[tone_index(key, u)]


def stable_seed(name: str) -> int:
    return zlib.crc32(name.encode()) & 0xFFFF
