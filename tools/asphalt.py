"""Asphalt micro-texture: aggregate (stones in a bitumen matrix), as colour and as a normal map from the same heights.

The CC0 grain (Asphalt033) is almost flat, so the rough look is made here, procedurally and seamless (it wraps both ways,
as the road texture repeats every DASH m along the road). The layers of the grain are drawn once (`layers`); the colour of a
road of a given age and the normal map are both made from them, so what is lit and what is bright agree.

age: 0 = new (dark, fine, bitumen-rich), 1 = old (light grey, exposed coarse aggregate), below 0 = just laid (darker still).
roughness: multiplier of the relief and of the stone contrast; 1 = default.

The normal map is the same for every age (and is stored uncompressed: DXT1 cannot hold a two-dimensional noise and draws
4 x 4 squares); the age acts on the colour, where DXT1 is harmless.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter

H, W = 2048, 1024              # texels along the road (DASH m) and across it
# mean grey of the texture at age 0 and 1 (AC lights it with ksAmbient / ksDiffuse ~0.25)
TONE_NEW, TONE_OLD = 0.23, 0.36
TONE_FRESH = 0.17              # just laid (age below 0): the grain of new asphalt, darker
AGE_NORMAL = 0.5               # age whose stone layers make the (shared) normal map
SS = 2                         # the grain is drawn at SS x the texture and averaged down: round, band-limited stones,
                               # not texel-sized specks that show as diamonds when the camera is close to the road
_CACHE = {}


def _norm(a):
    return (a - a.mean()) / (a.std() + 1e-9)


def _blobs(shape, rng, density, sigma, spread=0.5):
    """Random pebbles: impulses of random weight blurred (wrapping); peak ~ weight, roughly 0..1+.
    shape, density (per texel of the final texture) and sigma (texels) are those of the final texture."""
    ss = tuple(n * SS for n in shape)
    imp = (rng.random(ss) < density / SS ** 2) * np.exp(rng.normal(0, spread, ss))
    sg = sigma * SS
    peak = 1.0 / (2 * np.pi * sg ** 2)
    b = gaussian_filter(imp.astype(np.float32), sg, mode="wrap") / peak
    return b.reshape(shape[0], SS, shape[1], SS).mean((1, 3))


def layers(seed, shape=(H, W)):
    """Layers of the grain, seamless, for the colour of any age and for the normal map (cached)."""
    key = (seed, shape)
    if key not in _CACHE:
        rng = np.random.default_rng(seed)
        _CACHE[key] = dict(
            fine=_blobs(shape, rng, 0.040, 0.8, 0.35),   # small stones, in every surface
            mid=_blobs(shape, rng, 0.011, 1.25, 0.45),
            coarse=_blobs(shape, rng, 0.0014, 2.0, 0.4),     # coarse aggregate, exposed with age
            pits=np.clip(_blobs(shape, rng, 0.019, 1.0, 0.4), 0, 1.2),
            grain=_norm(gaussian_filter(rng.standard_normal(shape).astype(np.float32), 0.8, mode="wrap")),
            macro=_norm(gaussian_filter(rng.standard_normal(shape).astype(np.float32), (60, 24), mode="wrap")))
    return _CACHE[key]


def half(L):
    """The layers at half the resolution (colour needs no more: the fine grain is in the normal map)."""
    if "_half" not in L:
        L["_half"] = {k: v.reshape(v.shape[0] // 2, 2, v.shape[1] // 2, 2).mean((1, 3)) for k, v in L.items() if k != "_half"}
    return L["_half"]


def _stones(L, a):
    """Standing stones at age a: more, and coarser, as it ages."""
    s = (0.75 + 0.25 * a) * L["fine"] * 0.7 + L["mid"] * (0.35 + 0.4 * a) + L["coarse"] * 1.2 * a
    return np.clip(s, 0, 1.4)


def normal_map(L, roughness):
    """Normal map (uint8 RGB), made with the stones of AGE_NORMAL."""
    a = AGE_NORMAL
    relief = (_stones(L, a) * (0.7 + 0.5 * a) - 0.9 * L["pits"] + 0.18 * L["grain"]) * float(roughness)
    gy, gx = np.gradient(relief)
    k = 0.9                                             # tilt per unit of height gradient
    n = np.dstack([-gx * k, gy * k, np.ones_like(relief)])      # green: +v is down the image
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    return ((n * 0.5 + 0.5) * 255).astype(np.uint8)


def colour(L, width, age, roughness, tracks=True):
    """Colour (float (h, w, 3), mean ~ the tone of the age) of a road of `width` m."""
    a = float(np.clip(age, 0, 1)); r = float(roughness)
    h, w = L["fine"].shape
    tone = TONE_FRESH if age < 0 else TONE_NEW + (TONE_OLD - TONE_NEW) * a
    contrast = (0.10 + 0.13 * a) * (0.6 + 0.4 * r)
    g = 1.0 + contrast * (0.55 * _stones(L, a) - 0.32 * L["pits"]) + 0.015 * L["grain"]
    g *= 1.0 + 0.07 * L["macro"]
    if tracks:
        u = (np.arange(w) + 0.5) / (w / width) - width / 2
        lane_c = width / 4
        t = np.zeros_like(u)
        for c in (-lane_c - 0.8, -lane_c + 0.8, lane_c - 0.8, lane_c + 0.8):
            t += np.exp(-0.5 * ((u - c) / 0.28) ** 2)
        # new asphalt: tyres polish the tracks darker; old: they wear the bitumen off and go lighter
        g *= (1.0 + (0.10 * a - 0.05 * (1 - a)) * t)[None, :]
    return (tone * np.dstack([g, g * 0.985, g * 0.955])).astype(np.float32)
