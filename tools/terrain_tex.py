"""Terrain textures per 1 km block from the orthophoto.

For each block it generates:
  - colour (txDiffuse): orthophoto with the modelled roads erased and an autumn grading (SEASON = "autumn", the
    default) or almost untouched (SEASON = "summer": the summer photo as it is, with bare ground a bit darker).
  - mask (txMask, RGBA): distribution of the detail grain  R grass · G earth · B rock · A leaf litter. No grass grain (R) in the water.
  - blk_<bx>_<by>_s.png: the earth and the rock of the block (dirt.py): the DIRT surface of the physics, and no GrassFX grass.
And the shared detail textures (almost neutral grain from ambientCG CC0 textures).

Usage:  .venv\\Scripts\\python.exe tools\\terrain_tex.py [--preview]
Output: maps/<id>/build/tex/blk_<bx>_<by>_{d,m}.dds, detail_*.dds, maps/<id>/out/tex_preview.png
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, map_coordinates, zoom
from scipy.spatial import cKDTree

import biomes
import corridor
import dds
import dirt
import ramps
import relief
import rocks
import seasons
import snow
import widthmap

import mapcfg as _M

ROOT = Path(__file__).resolve().parents[1]
PNOA = _M.PNOA
CC0 = _M.CC0
OUT = _M.BUILD / "tex"
NET = _M.network()
WIN = NET["window"]
ERASE = {"primary": 13.0, "secondary": 11.0, "tertiary": 10.0}   # m from the centreline to erase from the photo

# detail grains: (folder, metres per repetition, mix of the original colour)
DETAILS = {"R": ("Grass004", 2.0, 0.30), "G": ("Ground109", 3.0, 0.30),
           "B": ("Rock058", 4.0, 0.30), "A": ("ScatteredLeaves008", 2.5, 0.35)}
# with ROCKS (rocks.py), B is its broken rock, rocks.GRAIN_M m per repetition
GRAIN_MEAN = 0.82
WARM = np.array([1.04, 1.0, 0.94])    # last touch of colour of the ground (also of the rock walls, in build_track.py)
SEASON = seasons.get(_M.C)


SMOOTH = OUT / "dem_smooth.npy"     # smoothed DEM that the worker processes share, only while they run


def dem_sampler(h):
    return relief.sampler(h)


def road_tree(sample=None):
    pts, rad = [], []
    surf = None
    if sample is not None:                            # tunnels: over them the orthophoto stays as it is
        import structures
        surf = structures.surface_mask(sample)
    for k, s in enumerate(NET["strokes"]):
        p = np.array(s["pts"])
        r = np.maximum(ERASE[s["cls"]], widthmap.halfwidths(s["ref"], p, 0.0) + 6.0)   # measured widths
        if surf is not None:
            p, r = p[surf[k]], r[surf[k]]
        pts.append(p); rad.append(r)
    for p, h in ramps.extra_asphalt():                # entry and exit ramps of the split accesses
        pts.append(p); rad.append(h + 6.0)
    return cKDTree(np.vstack(pts)), np.concatenate(rad)


WATER_MARGIN = 1.0       # m from the edge of the water that count as water for the grass


_VETO = []


def veto_areas():
    """The areas of OSM that are never bare earth (dirt.VETO), read once per process."""
    if not _VETO:
        _VETO.append(dirt.veto_polygons(_M.OSM, _M.to_utm(), WIN))
    return _VETO[0]


def water_mask(GX, GY, sample):
    """1 where there is fresh water (water.shore: lakes, wide rivers, rivers and streams of OSM, whatever WATER says), else 0."""
    import water
    d, kind, _, _ = water.shore(GX.ravel(), GY.ravel(), sample)
    return ((d <= WATER_MARGIN) & (kind != "")).reshape(GX.shape).astype(np.float32)


def smoothstep(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def value_noise(shape, cells, seed):
    rng = np.random.default_rng(abs(int(seed)) + 1000)   # blocks of the outer ring have negative indices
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


_MIX = []


def _deciduous():
    """(weight function, its arguments, palette of each species, species) of the map, to paint the crowns in autumn
    with the palettes trees.py uses. None if the map has no deciduous species."""
    if not _MIX:
        import inspect
        lon, lat = _M.to_lonlat().transform(WIN["x0"] + WIN["w"] / 2, WIN["y0"] + WIN["h"] / 2)
        bid = None if biomes.is_custom(_M.C) else biomes.biome_id(_M.C, (lat, lon))
        species = biomes.tree_species(_M.C, bid)
        wfun = biomes.weight_function(_M.C, bid)
        names = list(species)
        keys = [seasons.palette_for(n, species[n], "autumn") for n in names]   # the deciduous ones, whatever the season
        _MIX.append(None if not any(keys) else (wfun, inspect.signature(wfun).parameters, keys, names))
    return _MIX[0]


def deciduous_mix(GX, GY, Z, sample):
    """(weights of the deciduous species (m, m, S) adding 1, share of deciduous trees (m, m), palette key of each
    species) of a block, from the weights of the biome on a coarse grid (the same ones trees.py uses). None where the map
    has no deciduous species. The share also says which crowns of the photo lose their leaves in winter."""
    mix = _deciduous()
    if mix is None:
        return None
    wfun, params, keys, names = mix
    m = GX.shape[0]
    st = max(1, m // 64)
    cx, cy, cz = GX[::st, ::st], GY[::st, ::st], Z[::st, ::st]
    e = 15.0
    north = (sample(cx, cy + e) - sample(cx, cy - e)) / (2 * e)
    shade = smoothstep((-north - 0.05) / 0.25)
    kw = {}
    if "forest" in params:
        one = np.ones_like(cz)
        kw["forest"] = dict(broadleaved=one, needleleaved=0 * one, mixed=0 * one, any=one)
    if "xy" in params:
        kw["xy"] = (cx + WIN["x0"], cy + WIN["y0"])
    w = wfun(cz, shade, smoothstep, **kw)
    W = np.stack([np.clip(np.broadcast_to(w[k], cz.shape), 0, None) if k in w else np.zeros_like(cz) for k in names], -1)
    dmask = np.array([k is not None for k in keys])
    tot = W.sum(-1)
    share = np.where(tot > 1e-9, (W * dmask).sum(-1) / np.maximum(tot, 1e-9), 0.0)
    Wd = W * dmask
    Wd = Wd / np.maximum(Wd.sum(-1, keepdims=True), 1e-9)
    share = np.clip(zoom(share, m / share.shape[0], order=1)[:m, :m], 0, 1)
    return Wd, share, keys


_SNOW = []


def snow_line():
    """(line, full) of the snow of the map in winter, or None (snow.settings)."""
    if not _SNOW:
        if SEASON != "winter":
            _SNOW.append(None)
        else:
            lon, lat = _M.to_lonlat().transform(WIN["x0"] + WIN["w"] / 2, WIN["y0"] + WIN["h"] / 2)
            _SNOW.append(snow.settings(_M.C, lat, lon))
    return _SNOW[0]


def autumn_paint(GX, GY, Z, sample):
    """(colour of the leaves (m, m, 3), share of deciduous trees (m, m)) of the crowns of a block: each point takes a
    deciduous species by the weights of the biome, and a tone of its palette by the same soft patches and chance as
    trees.py. None where the map has no deciduous species."""
    mx = deciduous_mix(GX, GY, Z, sample)
    if mx is None:
        return None
    Wd, share, keys = mx
    m = GX.shape[0]
    Wd = np.clip(zoom(Wd, (m / Wd.shape[0], m / Wd.shape[1], 1), order=1)[:m, :m], 0, None)
    Wd = Wd / np.maximum(Wd.sum(-1, keepdims=True), 1e-9)
    r_sp = seasons.spread(seasons.patch(GX, GY, 12.0, 11))
    pick = np.minimum((np.cumsum(Wd, -1) < r_sp[..., None]).sum(-1), len(keys) - 1)
    pick = np.where(np.take_along_axis(Wd, pick[..., None], -1)[..., 0] > 0, pick, Wd.argmax(-1))   # never a species of weight 0 (an evergreen: no colour, black)
    u = seasons.tone_u(GX, GY, seasons.spread(seasons.patch(GX, GY, 7.0, 19)))
    CT = np.zeros(GX.shape + (3,))
    for i, k in enumerate(keys):
        if k is None:
            continue
        sel = pick == i
        if sel.any():
            CT[sel] = seasons.rgb_at(seasons.season_key(k, SEASON), u[sel])
    return CT, share


def deshadow_gain(lum, bx, by, size_m, sample, g=128):
    """Gain (g x g, row 0 = north) that removes the relief shading from the orthophoto: the sun of the photo is
    estimated in the block (the one that best explains the luminance with the DEM normals), the direct lighting and
    the shadow cast by the mountain (marching towards the sun up to 2 km) are computed and the photo is divided by
    them, normalised to the mean. None if the block has no relief to explain it."""
    px = size_m / g
    cols = bx * 1000 + (np.arange(g) + 0.5) * px
    rows = by * 1000 + size_m - (np.arange(g) + 0.5) * px
    GX, GY = np.meshgrid(cols, rows)
    Z = sample(GX, GY)
    d_row, d_col = np.gradient(Z, px)
    nx, ny = -d_col, d_row                              # -dZ/dx, -dZ/dy (row towards the south)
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
    for d in np.arange(10.0, 2000.0, 10.0):             # cast shadow: the mountain hides the sun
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
    """Returns (colour uint8 n×n×3, mask uint8 512×512×4). Heavy computations at 512 px; final colour at full
    resolution. By default the 1 km block (bx, by) of the orthophoto; with img (path) and size_m, a piece of size_m m
    whose SW corner is (bx, by) km (horizon ring). tree=None: without erasing roads."""
    full = np.asarray(Image.open(img or PNOA / f"blk_{bx}_{by}.jpg").convert("RGB")).astype(np.float32) / 255
    n = full.shape[0]
    if DESHADOW and img is None:                        # relief shadows out of the photo (DESHADOW in the config)
        gn = deshadow_gain(full.mean(-1), bx, by, size_m, sample)
        if gn is not None:
            full = np.clip(full * zoom(gn, n / gn.shape[0], order=1)[:n, :n, None], 0, 1)
    m = min(512, n)
    small = np.asarray(Image.fromarray((full * 255).astype(np.uint8)).resize((m, m), Image.BOX)).astype(np.float32) / 255
    px = size_m / m                                                # m per working pixel
    cols = bx * 1000 + (np.arange(m) + 0.5) * px
    rows = by * 1000 + size_m - (np.arange(m) + 0.5) * px          # row 0 = north
    GX, GY = np.meshgrid(cols, rows)
    Z = sample(GX, GY)
    dzdy, dzdx = np.gradient(Z, px)
    Sf = np.hypot(dzdx, dzdy)
    def up(a):
        if n == m:
            return a
        f = (n / m, n / m) + (1,) * (a.ndim - 2)
        return zoom(a, f, order=1)[:n, :n]

    # 1) erase modelled roads (normalised convolution with the surroundings)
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
        del E

    # 2) classification (at 512 px)
    h, s, v = rgb_to_hsv(small)
    r_, g_ = small[..., 0], small[..., 1]
    veg = smoothstep((g_ - r_ + 0.005) / 0.035) * smoothstep((s - 0.08) / 0.1)
    dark = smoothstep((0.42 - v) / 0.15)
    treem = np.clip(gaussian_filter(veg * dark, 1.5 / px) * 1.6, 0, 1)
    bright_grey = smoothstep((v - 0.55) / 0.15) * smoothstep((0.18 - s) / 0.1)
    rock = np.clip(np.maximum(bright_grey * smoothstep((Z - 750) / 100), smoothstep((Sf - 0.85) / 0.3)), 0, 1)
    mask = rocks.load() if rocks.GROUND and img is None else None      # rocky ground and walls, with what is not rock out
    if mask is not None:
        rock = np.where(mask.inside(GX, GY), mask.rock_at(GX, GY), rock)
    soil = smoothstep((r_ - g_ + 0.01) / 0.04) * smoothstep((v - 0.25) / 0.15) * (1 - rock)
    low = smoothstep((760 - Z) / 60)
    vine = veg * (1 - dark) * low
    grass = veg * (1 - dark) * (1 - low)
    macro = value_noise((m, m), 6, seed=bx * 7 + by * 3 + 1)
    paint = autumn_paint(GX, GY, Z, sample) if SEASON in ("autumn", "spring") else None
    spring = SEASON == "spring"
    winter = SEASON == "winter"
    if winter:                                                     # the crowns of the deciduous species lose their leaves
        mx = deciduous_mix(GX, GY, Z, sample)
        dshare = mx[1] if mx is not None else np.zeros_like(Z)
        autumn_tree = treem * dshare
    elif paint is None and spring:                                 # no deciduous species to repaint: the photo's crowns stay
        autumn_tree = treem * 0
    elif paint is None:
        autumn_tree = treem * smoothstep((macro - 0.35) / 0.4) * (0.45 + 0.4 * smoothstep((Z - 800) / 200))
    else:                                                          # palette: the greens are part of it
        autumn_tree = treem * (0.55 + 0.45 * smoothstep((macro - 0.35) / 0.4)) * paint[1]

    # 3) autumn grading at full resolution (interpolated weights)
    H, S, V = rgb_to_hsv(full)
    del full                               # 32 MB per plane at 2048 px: what is not needed any more goes, in all this part
    VINE, AT, GR = (np.clip(up(a), 0, 1) for a in (vine, autumn_tree, grass))
    if SEASON == "summer":                                         # summer: no shift of leaves or vines
        VINE = VINE * 0; AT = AT * 0; GR = GR * 0
    parcel = value_noise((n, n), 40, seed=bx * 131 + by * 17)
    vine_h = np.where(parcel < 0.35, 0.02, np.where(parcel < 0.7, 0.07, 0.12))
    if winter:                                                     # bare vines: grey-brown canes over dull soil
        H = H * (1 - VINE) + 0.08 * VINE
        S = S * (1 - 0.40 * VINE); V = V * (1 - 0.15 * VINE)
    elif spring:                                                   # short light-green shoots on the vines
        H = H * (1 - VINE) + 0.20 * VINE
        S = S * (1 + 0.15 * VINE); V = V * (1 + 0.12 * VINE)
    else:
        H = H * (1 - VINE) + vine_h * VINE
        S = S * (1 + 0.35 * VINE); V = V * (1 + 0.15 * VINE)
    if winter:                                                     # dull, yellowish-brown grass
        H = H * (1 - 0.6 * GR) + 0.10 * 0.6 * GR
        S = S * (1 - 0.45 * GR); V = V * (1 - 0.10 * GR)
    elif paint is None:
        H = H * (1 - AT) + 0.08 * AT
        S = S * (1 + 0.2 * AT); V = V * (1 + 0.25 * AT)
    if spring:                                                     # fresh, greener grass
        H = H * (1 - 0.6 * GR) + 0.23 * 0.6 * GR
        S = S * (1 + 0.30 * GR); V = V * (1 + 0.04 * GR)
    elif not winter:
        H = H * (1 - 0.5 * GR) + 0.16 * 0.5 * GR
    # bare ground (between vines, stubble, ploughed fields): the summer orthophoto shows it as almost white beige and
    # in AC, with the CSP exposure, it looks like sand. It is turned into brownish autumn clay soil (darker and more
    # saturated), keeping the variation of the photo (contrast between fields)
    bare = (1 - veg) * (1 - treem) * (1 - rock) * smoothstep((v - 0.45) / 0.25)
    BA = np.clip(up(bare), 0, 1)
    if SEASON == "summer":                                         # summer: only less white (so it does not look like sand)
        S = S * (1 + 0.12 * BA); V = V * (1 - 0.12 * BA)
    else:
        H = H * (1 - 0.4 * BA) + 0.075 * 0.4 * BA
        S = S * (1 + 0.30 * BA)
        V = V * (1 - (0.38 if winter else 0.18 if spring else 0.25) * BA)        # winter: darker, damp soil
    del VINE, GR, BA, parcel, vine_h
    H, S, V = (np.clip(a, 0, 1) for a in (H, S, V))
    col = hsv_to_rgb(H, S, V)
    del H, S, V
    col = np.clip(col * WARM, 0, 1)
    if paint is not None:                  # crowns: the luminosity of the photo with the leaf colour of the palette
        lum = col @ np.array([0.299, 0.587, 0.114])
        leaf = np.clip(up(paint[0]) * np.clip(lum / 0.20, 0.45, 1.9)[..., None], 0, 1)
        A = AT[..., None]
        col = col * (1 - A) + leaf * A
    if winter:                             # bare crowns: grey-brown, the photo's luminosity; evergreens a bit duller
        lum = col @ np.array([0.299, 0.587, 0.114])
        bare_c = np.clip(np.array(seasons.WINTER_CROWN) * np.clip(lum / 0.20, 0.6, 1.5)[..., None], 0, 1)
        A = AT[..., None]
        EG = np.clip(up(treem * (1 - dshare)), 0, 1)[..., None]
        col = col * (1 - A) + bare_c * A
        del bare_c
        col = col * (1 - 0.15 * EG) + lum[..., None] * 0.15 * EG
        col = col * (1 - 0.05 * EG)
        del EG, lum
        sl = snow_line()
        if sl is not None:                 # snow: patches whose cover grows with the altitude (snow.py)
            shade = smoothstep((dzdy - 0.05) / 0.25)
            curv = gaussian_filter(Z, 8.0 / px) - Z
            amt = snow.amount(GX, GY, snow.cover(GX, GY, Z, shade, sl[0], sl[1], Sf, curv))
            # crowns hold less of it: the snow of a bare crown falls, an evergreen keeps some
            amt = amt * (1 - treem * (0.55 * dshare + 0.25 * (1 - dshare)))
            g = seasons.spread(seasons.patch(GX, GY, 2.5, seed=47))[..., None]
            white = np.clip(np.array(snow.SNOW_RGB) * (0.94 + 0.06 * g), 0, snow.TOP_CAP)
            SN = np.clip(up(amt), 0, 1)[..., None]
            col = col * (1 - SN) + up(white) * SN

    # 4) grain mask (512 px)
    wet = water_mask(GX, GY, sample) if img is None else np.zeros_like(Z)     # rivers, streams and lakes of OSM
    Wt = np.stack([np.clip(1 - treem - soil - rock, 0, 1), np.clip(soil + 0.5 * vine, 0, 1), rock, treem], -1)
    Wt[..., 0] *= 1 - wet                                          # no grass grain in the water: its bed is mud
    Wt[..., 1] = np.maximum(Wt[..., 1], wet)
    Wt = gaussian_filter(Wt, (2.0 / px, 2.0 / px, 0))
    # grain of the grass not through the stone or the earth either: a little of them in the pixel is enough to take it away,
    # not only when they are most of it. (This is only the grain of the texture: GrassFX does not read this mask, see dirt.py)
    bare = np.maximum(smoothstep((Wt[..., 2] - 0.08) / 0.25), smoothstep((gaussian_filter(soil, 2.0 / px) - 0.15) / 0.3))
    Wt[..., 0] *= 1 - np.maximum(bare, wet)                        # the water again: the blur brought the grass of the bank into it
    Wt /= Wt.sum(-1, keepdims=True) + 1e-6
    # earth for the physics (dirt.py): the soil of the photo with a harder colour than the grain, not trees, rock, water or what OSM vetoes
    hard = smoothstep((r_ - g_ - 0.01) / 0.04) * smoothstep((s - 0.12) / 0.08) * smoothstep((v - 0.28) / 0.15)
    hard = hard * (1 - rock) * (1 - treem) * (1 - wet)
    if img is None:
        hard = hard * ~dirt.veto_mask(veto_areas(), GX, GY)
    earth = gaussian_filter(np.clip(hard, 0, 1), dirt.SMOOTH_M / px)
    stone = gaussian_filter(np.clip(rock * (1 - wet), 0, 1), dirt.SMOOTH_M / px)
    return (col * 255).astype(np.uint8), (Wt * 255).astype(np.uint8), dirt.picture(earth, stone)


PROCESS_GB = 1.1          # most memory of a worker process: a block of 2048 px, in winter with snow
SPARE_GB = 1.0            # left free for the rest of the PC


def free_gb():
    """Memory that can still be used, in GB: the RAM or what Windows can still promise (RAM + page file), the smaller one.
    None if it is not known."""
    if os.name != "nt":
        return None
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (k, ctypes.c_ulonglong) for k in ("ram", "ram_free", "commit", "commit_free", "virt", "virt_free", "ext")]
    st = Status(length=ctypes.sizeof(Status))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return None
    return min(st.ram_free, st.commit_free) / 2 ** 30


def workers(free, most=10):
    """Worker processes that fit in the free memory (GB, None = not known): 1 to most."""
    if free is None:
        return most
    return max(1, min(most, int((free - SPARE_GB) / PROCESS_GB)))


def pool_size():
    free = free_gb()
    n = workers(free)
    print(f"{n} processes" + (f" ({free:.1f} GB of memory free)" if free is not None else ""), flush=True)
    return n


def _init_work(tree, rad, dem):
    """Worker process: the roads to erase are computed once by main(), with the DEM (without the tunnels with
    mountain above them); before, each process redid them without it and erased the centreline of the tunnels
    (blurry strip on the hillside). dem: file of the smoothed DEM, mapped and not read, so that all the processes share
    one copy: each one with its own (590 MB in a 54 x 67 km window, and twice that while smoothing) ran out of memory."""
    global _S, _T, _R
    _S, _T, _R = dem_sampler(np.load(dem, mmap_mode="r")), tree, rad


def _work(args):
    bx, by = args
    col, mask, earth = process_block(bx, by, _S, _T, _R)
    inside = 0 <= bx < -(-WIN["w"] // 1000) and 0 <= by < -(-WIN["h"] // 1000)
    size = corridor.block_px(bx, by, inside)          # 2048 next to the roads, 1024 inside, 512 outside (or corridor)
    if col.shape[0] != size:
        col = np.asarray(Image.fromarray(col).resize((size, size), Image.LANCZOS))
    (OUT / f"blk_{bx}_{by}_d.dds").write_bytes(dds.encode_bc(col, "DXT1"))
    (OUT / f"blk_{bx}_{by}_d0.dds").unlink(missing_ok=True)          # copy without tree shadows (trees.py)
    (OUT / f"blk_{bx}_{by}_m.dds").write_bytes(dds.encode_bc(mask, "DXT5"))
    Image.fromarray(earth).save(OUT / f"blk_{bx}_{by}_s.png")          # earth of the block, for the physics surface (dirt.py)
    if (bx, by) in [(6, 3), (2, 1), (4, 6), (8, 8)]:
        Image.fromarray(col).resize((512, 512)).save(OUT / f"preview_{bx}_{by}_d.png")
        Image.fromarray(mask).save(OUT / f"preview_{bx}_{by}_m.png")
    return bx, by, size


def _work_hz(args):
    """Colour of a piece of the horizon ring (horizon.py): same grading, without erasing roads."""
    bx0, by0 = args
    import horizon
    col, _, _ = process_block(bx0, by0, horizon.sampler(), None, None, img=horizon.PNOA / f"hz_{bx0}_{by0}.jpg",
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
    # compress the contrast so that it does not "dirty" the colour of the photo
    g = GRAIN_MEAN + (g - GRAIN_MEAN) * 0.8
    return (np.clip(g, 0, 1) * 255).astype(np.uint8)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    h = relief.smoothed()
    tree, rad = road_tree(dem_sampler(h))
    np.save(SMOOTH, h)
    del h
    rocks.load(fresh=True)                            # before the worker processes, which read the file
    for key, (folder, tile_m, chroma) in DETAILS.items():
        if key == "B" and rocks.GROUND:
            g = np.clip(rocks.saved_texture(fresh=True)[0][..., None] * GRAIN_MEAN, 0, 1).repeat(3, -1)
            (OUT / "detail_B.dds").write_bytes(dds.encode_bc((g * 255).astype(np.uint8), "DXT1"))
            continue
        (OUT / f"detail_{key}.dds").write_bytes(dds.encode_bc(grain(detail_texture(folder), chroma), "DXT1"))
    flat = np.zeros((16, 16, 3), np.uint8); flat[...] = (128, 128, 255)
    (OUT / "flat_nm.dds").write_bytes(dds.encode_bc(flat, "DXT1"))

    from concurrent.futures import ProcessPoolExecutor
    # the worker processes do no linear algebra, and OpenBLAS reserves about 60 MB in each one for every core of the PC
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    blocks = sorted(PNOA.glob("blk_*.jpg"))
    todo = [b for b in (tuple(map(int, f.stem.split("_")[1:])) for f in blocks) if corridor.kept(*b)]
    if corridor.CUT is not None:                      # the road may have moved since the photo was downloaded
        want = {(bx, by) for by in range(-1, int(-(-WIN["h"] // 1000)) + 1) for bx in range(-1, int(-(-WIN["w"] // 1000)) + 1)
                if corridor.kept(bx, by)}
        if want - set(todo):
            raise SystemExit(f"{len(want - set(todo))} orthophoto blocks of the corridor are missing (the roads or CORRIDOR "
                             "changed): run tools/fetch_ortho.py, and tools/horizon.py")
    sizes = {}
    try:
        with ProcessPoolExecutor(max_workers=pool_size(), initializer=_init_work, initargs=(tree, rad, SMOOTH)) as ex:
            for k, (bx, by, size) in enumerate(ex.map(_work, todo)):
                sizes[size] = sizes.get(size, 0) + 1
                if k % 12 == 0:
                    print(f"{k + 1}/{len(todo)} blocks", flush=True)
    finally:
        SMOOTH.unlink(missing_ok=True)
    import horizon
    if horizon.ON:                                    # horizon ring: one texture per 4 km piece
        used = {(bx0, by0) for bx0, by0, _ in horizon.chunks()}
        hz = [b for b in (tuple(map(int, f.stem.split("_")[1:])) for f in sorted(horizon.PNOA.glob("hz_*.jpg"))) if b in used]
        if len(hz) < len(used):
            raise SystemExit("HORIZON in the config but no orthophoto of the ring: run tools/horizon.py")
        with ProcessPoolExecutor(max_workers=pool_size()) as ex:
            list(ex.map(_work_hz, hz))
        mask = np.zeros((16, 16, 4), np.uint8); mask[..., 0] = 255          # all grass grain (not seen from afar)
        (OUT / "hz_mask.dds").write_bytes(dds.encode_bc(mask, "DXT5"))
        print(f"horizon: {len(hz)} piece textures")
    total = sum(q.stat().st_size for q in OUT.glob("*.dds"))
    print(f"textures: {len(list(OUT.glob('*.dds')))} files, {total / 1e6:.0f} MB; resolutions {sizes}")


if __name__ == "__main__":
    main()
