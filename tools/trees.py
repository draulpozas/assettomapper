"""Trees: sprite atlas (Blender renders) + placement from the orthophoto and the relief.

Usage:  .venv\\Scripts\\python.exe tools\\trees.py [--preview]
Output: maps/<id>/build/trees/atlas.dds, build/trees/instances.npz (x, y, z, height, yaw, cell, shadow, band)
        maps/<id>/out/trees_map.png (density map)
Used by tools/build_track.py to create the meshes.
Crops (CROPS, CROP_ZONES; tools/crops.py): in the orchards, one tree of the crop on each crown of the photo instead of
the trees scattered over the canopy.
--preview: only placement and species (no atlas, no shadows, nothing written in build/) -> out/trees_preview.png.
Species and weights: tree_weights() of the config if it has one; otherwise the biome TREE_BIOME and the zones
TREE_ZONES (tools/biomes.py). Next to rivers, streams and lakes, riverside species on top of either (TREE_RIVERS,
tools/riverside.py).
"""
from __future__ import annotations

import inspect
import json
import zlib
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import binary_dilation, distance_transform_edt, gaussian_filter, map_coordinates, uniform_filter
from scipy.spatial import cKDTree

import biomes
import crops
import dds
import lush
import canopy as chm_                     # measured heights (trees.canopy() is the cover of the photo)
import ramps
import riverside
import seasons
import snow
import tree_sizes
import trunks
import widthmap

import mapcfg as _M

ROOT = Path(__file__).resolve().parents[1]
SPR = _M.SPRITES
OUT = _M.BUILD / "trees"
PNOA = _M.PNOA
NET = _M.network()
WIN = NET["window"]
SEASON = seasons.get(_M.C)         # checked: a misspelt value is an error, not autumn
HW = {"primary": 4.25, "secondary": 3.0, "tertiary": 2.9}

# cells of the atlases: each sprite at its real proportion within CELL_W x CELL_H (bushes, CELL_W x CELL_SHRUB_H),
# the views from above within CELL_TOP x CELL_TOP
CELL_W, CELL_H, CELL_SHRUB_H, CELL_TOP = 512, 512, 256, 256
ATLAS_W, ATLAS_H, SCRUB_W = 4096, 2048, 2048
NEAR, FAR = 150.0, 500.0        # density bands (m from the road centreline)
# optional far forest (config TREES_FAR = dict(dist=m, dens=trees per m² of canopy)): beyond FAR, up to dist m from
# the roads, scattered trees with that density, so that the slopes seen from the passes are not left bare
_TF = getattr(_M.C, "TREES_FAR", None) or {}
FAR_EXT = float(_TF.get("dist", 0.0)); FAR_EXT_DENS = float(_TF.get("dens", 1 / 1000.0))

# species -> (model, multiplicative RGB tint, saturation, mean height m): TREE_SPECIES of maps/<id>/config.py
# with tree_weights(); otherwise the biome's species for SEASON, TREE_SPECIES on top, and the zones' species
CUSTOM = biomes.is_custom(_M.C)
_lon, _lat = _M.to_lonlat().transform(WIN["x0"] + WIN["w"] / 2, WIN["y0"] + WIN["h"] / 2)
SNOW = snow.settings(_M.C, _lat, _lon) if SEASON == "winter" else None   # (line, full) in m, or None
_PLACE = biomes.biome_id(_M.C, (_lat, _lon))      # with tree_weights(), only for the riverside species
BIOME = None if CUSTOM else _PLACE
SPECIES = biomes.tree_species(_M.C, BIOME)
WEIGHTS = biomes.weight_function(_M.C, BIOME)


def smoothstep(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


# ------------------------------------------------------------------------------ atlas
def tint(img, mul, sat):
    """Tint (RGB mul) and saturation of the species. With a leaf mask (5th channel, from the *_leaf.png of
    blender_sprites.py --leaf-mask) only the canopy is tinted: trunk and branches keep their colour, with the mean
    brightness of the tint (an autumn chestnut does not have an orange trunk)."""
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


def paint(img, rgb, second, rows=True):
    """Autumn colour of the crown: the leaves go to their luminosity and take the colour rgb (multiplying a green by
    an orange always gives the same brown); inside the crown and below, where the leaves stay greener, they take the
    second colour. Trunk and branches keep theirs. img needs the leaf mask (5th channel)."""
    a = img[..., 3:4]
    rgb0 = img[..., :3]
    w = img[..., 4:5]
    lum = rgb0 @ np.array([0.299, 0.587, 0.114])
    wl = (w[..., 0] * a[..., 0]) > 0.5
    ref = float(lum[wl].mean()) if wl.any() else float(lum.mean()) + 1e-6
    rel = np.clip(lum / max(ref, 1e-3), 0.3, 2.2)[..., None]
    green = np.clip(0.30 * smoothstep((1.0 - rel) / 0.6), 0, 1)
    if rows:
        top = (np.arange(img.shape[0]) / max(img.shape[0] - 1, 1))[:, None, None]
        green = np.clip(green + 0.30 * top ** 2, 0, 0.55)
    base = np.asarray(rgb, float) * (1 - green) + np.asarray(second, float) * green
    leaf = np.clip(base * rel ** 0.95, 0, 1)
    out = rgb0 * (1 - w) + leaf * w
    return np.concatenate([np.clip(out, 0, 1), a], -1)


SNOWY = 10                           # tone of the evergreens with snow on the crown (winter, SNOW): after the plain tones
FLOWER = 11                          # tone of the bushes in flower (spring)
SPRING_TINT = (np.array([1.05, 1.09, 0.97]), 1.06)   # evergreens in spring: lighter, yellower new growth


def flowering(img, rgb, rows=True, cover=0.45):
    """Bush in flower: blotches of the flower colour over the leaves (and a few specks everywhere), more of them on
    top. The leaf mask (5th channel), if there is, keeps the stems as they are."""
    a = img[..., 3]
    rgb0 = img[..., :3]
    h, w = a.shape
    lum = rgb0 @ np.array([0.299, 0.587, 0.114])
    vis = a > 0.5
    ref = float(lum[vis].mean()) + 1e-6 if vis.any() else 1.0
    rel = np.clip(lum / ref, 0.5, 1.5)
    rng = np.random.default_rng(h * 104729 + w)
    blot = gaussian_filter(rng.random((h, w)), 2.2) + 0.35 * gaussian_filter(rng.random((h, w)), 0.8)
    blot = (blot - blot.mean()) / (blot.std() + 1e-6)
    top = (1.0 - 0.4 * (np.arange(h) / max(h - 1, 1)))[:, None] if rows else 1.0
    sc = blot * top
    k = np.clip((sc - np.quantile(sc[vis], 1 - cover)) * 3.0, 0, 1) * 0.92 if vis.any() and cover > 0 else 0 * sc
    if img.shape[-1] > 4:
        k = k * img[..., 4]
    k = k[..., None]
    fl = np.clip(np.asarray(rgb, float) * (0.8 + 0.25 * rel)[..., None], 0, 1)
    return np.concatenate([rgb0 * (1 - k) + fl * k, img[..., 3:]], -1)


def snowy(img, rows=True):
    """Crown with snow: white on the upper part and on the lit side, in blotches, less towards the bottom of the crown.
    rows=False (overhead view): all of it faces up."""
    a = img[..., 3]
    rgb0 = img[..., :3]
    h, w = a.shape
    lum = rgb0 @ np.array([0.299, 0.587, 0.114])
    vis = a > 0.5
    ref = float(lum[vis].mean()) + 1e-6 if vis.any() else 1.0
    rel = np.clip(lum / ref, 0.4, 1.6)
    rr = np.flatnonzero(vis.any(1))
    t = np.zeros(h)
    if rows and len(rr) > 1:
        t = np.clip((np.arange(h) - rr[0]) / (rr[-1] - rr[0]), 0, 1)
    k = (0.12 + 0.88 * (1.0 - t) ** 1.7)[:, None] * np.clip(0.45 + 0.7 * (rel - 0.6), 0.2, 1.1)
    blot = gaussian_filter(np.random.default_rng(h * 7919 + w).random((h, w)), 1.6)
    blot = np.clip((blot - blot.mean()) / (blot.std() + 1e-6) * 0.45 + 0.7, 0.1, 1.2)
    k = np.clip(k * blot, 0, 0.93)[..., None]
    white = np.array(snow.SNOW_RGB) * np.clip(0.85 + 0.15 * rel, 0.8, 1.05)[..., None]
    out = rgb0 * (1 - k) + np.clip(white, 0, snow.TOP_CAP) * k
    return np.concatenate([out, img[..., 3:]], -1)


def bleed(img, it=12):
    """Extends the colour of the leaves (and the leaf mask) into the transparent pixels, up to `it` pixels (avoids dark
    halos in the mipmaps). Done once per sprite view, before the tones are made: the tint and the autumn paint work
    pixel by pixel, so they give the same colour there as bleeding each tone would, at a fraction of the cost."""
    vis = img[..., 3] > 0.1
    if vis.all() or not vis.any():
        return img
    d, (iy, ix) = distance_transform_edt(~vis, return_indices=True)
    take = (~vis) & (d <= it)
    out = img.copy()
    for c in range(img.shape[-1]):
        if c != 3:
            out[..., c][take] = img[iy[take], ix[take], c]
    return out


# per-tree variation (config TREE_VARIATION; None = the usual look): several tones of each sprite in the atlas
# (tints, with brightness ±bright and hue shift ±hue), the model's two real views in the two planes (paired), canopy
# seen from above (top: horizontal plane with the overhead render), width ±wh per tree and mirroring (mirror), and at
# most max_variants variants of each model; if the atlas does not fit in 4096 x atlas_h, smaller cells. Per species,
# an optional 5th element of TREE_SPECIES with the same keys (e.g. dict(hue=0.12) for an unevenly autumnal Pyrenean oak).
_TV = getattr(_M.C, "TREE_VARIATION", None)
VARY = dict(tints=1, bright=0.0, hue=0.0, wh=0.0, mirror=False, top=False, paired=False, max_variants=99)
if _TV is not None:
    VARY.update(tints=3, bright=0.12, hue=0.05, wh=0.15, mirror=True, top=True, paired=True, max_variants=4,
                atlas_h=8192)
    VARY.update(_TV)


def _explicit_limit(sp):
    """The config says itself how many variants of this species it wants."""
    own = SPECIES[sp][4] if len(SPECIES[sp]) > 4 and isinstance(SPECIES[sp][4], dict) else {}
    return "max_variants" in own or "max_variants" in (_TV or {})


def species_vary(sp):
    v = dict(VARY)
    if len(SPECIES[sp]) > 4 and isinstance(SPECIES[sp][4], dict):
        v.update(SPECIES[sp][4])
    return v


# forms of the sprites that say theirs (tools/proc_trees.py) used in the atlas, in the order the variants are taken;
# "edge" (leaves to the ground) waits for the forest edges, which are placed on their own
FORMS = ("open", "forest", "young", "old")
# size classes, spacing by crown and lone trees (tools/tree_sizes.py); None = the old random heights
SIZES = tree_sizes.settings(getattr(_M.C, "TREE_SIZES", {}))
LONE = []                       # (x, y, crown diameter m) of the lone canopy patches of the photo (filled by place())
# leafy road edges and the clearance of the crowns over the road (tools/lush.py); None = the edges as before
LUSH = lush.settings(getattr(_M.C, "TREE_LUSH", {}))
# riverside species next to fresh water (tools/riverside.py); None = those of the biome everywhere
RIVERS = riverside.settings(getattr(_M.C, "TREE_RIVERS", {}))
RIVERSIDE = []                  # (x, y) of the trees that riverside_trees() changed
HEIGHTS = getattr(_M.C, "TREE_HEIGHTS", {})     # measured heights (tools/canopy.py, Spain); None: off
# more places where nothing of the leafy edges goes: functions (x, y) local -> bool. The power lines (improvement 7),
# the sidewalks (8) and the fences and walls (9) add theirs here when their branches are merged
FREE_HOOKS = []


def pick_variants(info, limit):
    """Indices of the variants of a sprite that go into the atlas. With forms, one of each form in turn (FORMS) until
    limit; without them (the Poly Haven sprites) the tallest ones, the most "tree-like"."""
    vis = [i for i, var in enumerate(info) if var["height"] >= 0.5]
    if not any("form" in info[i] for i in vis):
        if len(vis) > limit:
            vis = sorted(vis, key=lambda i: -info[i]["height"])[:int(limit)]
        return vis
    groups = [[i for i in vis if info[i].get("form") == f] for f in FORMS]
    turns = [g[k] for k in range(max(map(len, groups), default=0)) for g in groups if k < len(g)]
    return turns[:int(limit)]


def form_heights(info, chosen):
    """form -> mean height of its variants in the atlas, relative to the open ones: a young tree is really lower."""
    ref = np.mean([v["height"] for v in info if v.get("form", "open") == "open"] or [info[i]["height"] for i in chosen])
    forms = {info[i].get("form", "open") for i in chosen}
    return {f: float(np.mean([info[i]["height"] for i in chosen if info[i].get("form", "open") == f]) / ref)
            for f in forms}


def _load_sprite(f, crop=True, foot=False, like=None):
    """RGBA (+ 5th channel: leaf mask, 1 = leaf, if <sprite>_leaf.png of the same size exists). foot: the foot of the
    trunk is at the centre of the image ("foot" in the JSON), and stays there after cropping."""
    im = np.asarray(Image.open(f).convert("RGBA")).astype(np.float32) / 255
    fm = f.with_name(f.stem + "_leaf.png")
    if fm.exists():
        mk = np.asarray(Image.open(fm).convert("RGBA")).astype(np.float32) / 255
        if mk.shape[:2] == im.shape[:2]:
            # where the mask has no data (alpha ~0 from render noise) it counts as leaf
            leaf = mk[..., 0] * mk[..., 3] + (1 - mk[..., 3])
            im = np.dstack([im, gaussian_filter(leaf, 0.6)])
    if crop:
        if like is not None:                  # the same frame as another render (the bare tree as the leafy one)
            ys, xs = np.where(np.asarray(Image.open(like).convert("RGBA"))[..., 3] > 13)
        else:
            ys, xs = np.where(im[..., 3] > 0.05)
        if len(xs) == 0:
            return None
        x0, x1 = xs.min(), xs.max() + 1
        if foot:
            x0 = min(x0, im.shape[1] - x1); x1 = im.shape[1] - x0
        im = im[ys.min():ys.max() + 1, x0:x1]
    return im


def _fit(im, cw, ch):
    """Scales the image to fit in cw x ch (lanczos)."""
    h, w = im.shape[:2]
    sc = min(ch / h, cw / w)
    nh, nw = max(4, int(h * sc)), max(4, int(w * sc))
    rs = lambda a, mode: np.asarray(Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8), mode).resize(
        (nw, nh), Image.LANCZOS)).astype(np.float32) / 255
    out = rs(im[..., :4], "RGBA")
    if im.shape[-1] > 4:                                   # leaf mask
        out = np.dstack([out, rs(im[..., 4], "L")])
    return out


def _crown_height(im):
    """Height (fraction of the height, from the foot) of the widest canopy row in a cropped side view."""
    a = im[..., 3] > 0.3
    rows = np.array([(np.ptp(np.flatnonzero(r)) + 1) if r.any() else 0 for r in a], float)
    rows = gaussian_filter(rows, max(1, len(rows) / 40))
    k = int(np.argmax(rows))
    return float(1 - (k + 0.5) / len(rows))


def _tint_set(sp, mul, sat, v):
    """Tints (RGB mul, saturation) of the tones of a species: the first is the config's, the others around it."""
    rng = np.random.default_rng(zlib.crc32(sp.encode()))
    out = [(np.array(mul, float), sat)]
    n = int(v["tints"])
    for t in range(1, n):
        b = 1 + v["bright"] * (2 * t / max(n - 1, 1) - 1) * (1 if t % 2 else -1)
        h = rng.uniform(-v["hue"], v["hue"])
        m = np.array(mul, float) * b * np.array([1 + h, 1 + h * 0.3, 1 - h])
        out.append((m, sat * rng.uniform(0.92, 1.08)))
    return out


def _pack(sizes, width):
    """Shelf packing, tallest first, with 4 px between images (cells in multiples of 4 for the DXT blocks).
    sizes: key -> (w, h). Returns (key -> (x, y), height used)."""
    shelves, pos, used = [], {}, 0                 # shelf = [y, height, free x]
    for key, (w, h) in sorted(sizes.items(), key=lambda kv: (-kv[1][1], -kv[1][0])):
        cw, ch = (w + 7) // 4 * 4, (h + 7) // 4 * 4
        sh = next((s for s in shelves if s[1] >= ch and s[2] + cw <= width), None)
        if sh is None:
            sh = [used, ch, 0]; shelves.append(sh); used += ch
        pos[key] = (sh[2] + 2, sh[0] + 2)
        sh[2] += cw
    return pos, used


def _size(im, sc, wmax):
    """(w, h) of the image reduced by sc and, if it is still wider than wmax, to that width."""
    h, w = im.shape[:2]
    sc = min(sc, wmax / w)
    return (w, h) if sc >= 1 else (max(4, int(w * sc)), max(4, int(h * sc)))


def _resized(im, size):
    if size == (im.shape[1], im.shape[0]):
        return im
    return np.asarray(Image.fromarray((np.clip(im, 0, 1) * 255).astype(np.uint8)).resize(
        size, Image.LANCZOS)).astype(np.float32) / 255


def _write_atlas(name, items, width, min_h, hmax):
    """One atlas of the items (species, image A, image B, overhead or None, crown, source, form) -> <name>.dds, and
    their entries per species. If they do not fit in width x hmax, first the wide ones are narrowed (down to the width
    of a tall tree, which keeps its resolution) and then all of them are reduced together."""
    images = list({id(im): im for it in items for im in it[1:4] if im is not None}.values())
    sc, wmax = 1.0, CELL_W
    while True:
        sizes = {id(im): _size(im, sc, wmax) for im in images}
        pos, used = _pack(sizes, width)
        if used <= hmax or sc <= 0.3:
            break
        if wmax > CELL_W // 2:
            wmax -= 64
        else:
            sc *= 0.9
    small = {id(im): _resized(im, sizes[id(im)]) for im in images}
    H = max(min_h, int(2 ** np.ceil(np.log2(max(used, 1)))))
    if H > 8192:
        print(f"WARNING: {name} atlas of {width} x {H}: too many species/variants/tones (lower tints or max_variants)")
    atlas = np.zeros((H, width, 4), np.float32)
    area = 0
    for key, im in small.items():
        x, y = pos[key]; h, w = im.shape[:2]
        atlas[y:y + h, x:x + w] = im
        area += w * h

    def uv(im):
        x, y = pos[id(im)]; h, w = small[id(im)].shape[:2]
        return [x / width, y / H, (x + w) / width, (y + h) / H], w / h
    cells = {}
    for k, (sp, A, B, T, crown, src, form, tone) in enumerate(items):
        (ua, aa), (ub, ab) = uv(A), uv(B)
        cells.setdefault(sp, []).append((k, ua, aa, ub, ab, uv(T)[0] if T is not None else None, crown, src, form, tone))
    # bleeding: the pixels that are not seen (alpha < 0.5) take the colour of the nearest visible one. Some almost
    # transparent ones carry garbage colours (pure red with alpha 1/255) that the DXT compressor took as the end of
    # the block, painting the 4 x 4 pixels red, yellow or purple; this way the mipmaps also do not darken.
    vis = atlas[..., 3] >= 0.5
    if vis.any():
        _, (iy, ix) = distance_transform_edt(~vis, return_indices=True)
        atlas[..., :3] = np.where(vis[..., None], atlas[..., :3], atlas[iy, ix, :3])
        del iy, ix
    # sharp alpha (default): no semi-transparent edges nor canopies that fade at a distance; "soft" = the old one
    sharp = None if getattr(_M.C, "TREE_ALPHA", "sharp") == "soft" else 0.5
    data = dds.encode_bc((np.clip(atlas, 0, 1) * 255).astype(np.uint8), "DXT5", sharp_alpha=sharp)
    (OUT / f"{name}.dds").write_bytes(data)
    Image.fromarray((np.clip(atlas, 0, 1) * 255).astype(np.uint8)).resize((1024, 1024 * H // width)).save(
        OUT / f"{name}_preview.png")
    print(f"{name}.dds: {width} x {H} DXT5 ({len(data) / 2 ** 20:.1f} MiB with mipmaps), {100 * area / (width * H):.0f} % "
          f"used, {len(small)} images, {len(items)} entries"
          + (f", to fit in {width} x {hmax}: cells at most {wmax} px wide" if wmax < CELL_W else "")
          + (f" and at {sc * 100:.0f} %" if sc < 1 else ""))
    return cells


TONE_DROP = 1                       # autumn palettes: tones each variant of a species lacks (1: all but one; 3 of 6: half the images)
WINTER_TINT = (0.93, 0.88)          # evergreens in winter: tint factor and saturation factor (duller)


def bare_model(files):
    """The sprite has a leafless render (a deciduous model)."""
    return bool(files) and (SPR / files[0].replace(".png", "_bare.png")).exists()


def palette_of(sp, spec):
    """Palette (species of seasons.PALETTES) that repaints the leaves of this species, or None (seasons.palette_for)."""
    return seasons.palette_for(sp, spec, SEASON)


def build_atlas():
    """Sprite atlases: atlas.dds (trees) and scrub.dds (bushes), with their entries in atlas.json: species ->
    [(cell, uv view A, aspect A, uv view B, aspect B, overhead uv or None, (height of the widest canopy, side of the
    overhead view) as fractions of the height, [model, variant, sprite of view A, of view B], form)]; uv = (u0, v0, u1,
    v1); "_vary" -> species -> dict(wh, mirror); "_forms" -> species -> form -> height relative to the open form;
    "_scrub" -> the species that are in scrub.dds. Without TREE_VARIATION, view B is the same as A and each view of
    the model is one entry (the usual look)."""
    items = {False: [], True: []}             # by atlas: is it a bush?
    forms, scrub = {}, []
    for sp, spec in SPECIES.items():
        model, mul, sat = spec[0], spec[1], spec[2]
        v = species_vary(sp)
        if not (SPR / f"{model}.json").exists() and model in biomes.FALLBACK:
            print(f"WARNING: no sprite {model} for {sp} (older sprite pack?): using {biomes.FALLBACK[model]}; "
                  "update the pack with tools/fetch_assets.py")
            model = biomes.FALLBACK[model]
            v.pop("variants", None)
        info = json.loads((SPR / f"{model}.json").read_text())
        if isinstance(info, dict):                 # sprites with a single variant and one view (e.g. shrub_02)
            info = [info]
        limit = v["max_variants"]
        if limit == 4 and not _explicit_limit(sp) and any("form" in var for var in info):
            limit = 5                              # two open ones and one of each other form
        usable = list(info)                        # the ones left out get height 0, so that the indices stay
        if sp in crops.TREES:                      # an orchard is of one age: only the open form
            usable = [var if var.get("form", "open") == "open" else dict(var, height=0) for var in usable]
        if "variants" in v:                        # a species that is part of a model (brezo and jara)
            usable = [var if i in v["variants"] else dict(var, height=0) for i, var in enumerate(usable)]
        vis = pick_variants(usable, limit)
        shrub = trunks.is_shrub(model, info[0])
        if shrub:
            scrub.append(sp)
        forms[sp] = form_heights(info, vis)
        for vi in vis:
            views, files = [], []
            for ang in (0, 90):
                f = SPR / f"{model}_{vi}_{ang}.png"
                if not f.exists():
                    f = SPR / f"{model}_{vi}.png"      # a single view: used in both crossed planes
                if f.exists():
                    fb = f.with_name(f.stem + "_bare.png")     # winter: the same tree without leaves (deciduous models)
                    bare = SEASON == "winter" and fb.exists()
                    im = _load_sprite(fb if bare else f, foot=info[vi].get("foot", False), like=f if bare else None)
                    if im is not None:
                        views.append(bleed(_fit(im, CELL_W, CELL_SHRUB_H if shrub else CELL_H)))
                        files.append(f.name)
            if not views:
                continue
            ft = SPR / f"{model}_{vi}_top.png"
            if SEASON == "winter" and ft.with_name(ft.stem + "_bare.png").exists():
                ft = ft.with_name(ft.stem + "_bare.png")
            top = bleed(_fit(_load_sprite(ft, crop=False), CELL_TOP, CELL_TOP)) if v["top"] and ft.exists() else None
            # height of the widest canopy and size of the overhead view (framing = model width x 1.02) relative to the height
            crown = (float(np.mean([_crown_height(im) for im in views])), 1.02 * info[vi]["width"] / info[vi]["height"])
            form = info[vi].get("form", "open")
            out = items[shrub]
            pal = palette_of(sp, spec) if views[0].shape[-1] > 4 else None
            if pal:                                # autumn: one repainted copy of the sprite per tone of the palette
                tone_list = [(k, (lambda im, rows=True, c=c: paint(im, c, seasons.second_color(c), rows)) if nm not in seasons.BLOSSOM_COVER
                              or not pal.startswith("spring:") else                       # blossom: flowers and young leaf together
                              (lambda im, rows=True, c=c, cv=seasons.BLOSSOM_COVER[nm]: flowering(
                                  paint(im, seasons.LEAF, seasons.second_color(seasons.LEAF), rows), c, rows, cv)))
                             for k, (nm, c, _) in enumerate(seasons.tones(pal))]
            else:
                tone_list = [(k, lambda im, rows=True, m_=m_, s_=s_: tint(im, m_, s_))
                             for k, (m_, s_) in enumerate(_tint_set(sp, mul, sat, v))]
                if SEASON == "winter":
                    if files and (SPR / files[0].replace(".png", "_bare.png")).exists():
                        tone_list = [(0, lambda im, rows=True: im)]          # leafless: the render as it is, one tone
                    else:                                                    # evergreens and shrubs: a bit duller
                        tone_list = [(k, lambda im, rows=True, m_=m_, s_=s_: tint(im, m_ * WINTER_TINT[0], s_ * WINTER_TINT[1]))
                                     for k, (m_, s_) in enumerate(_tint_set(sp, mul, sat, v))]
                        if SNOW is not None:
                            m0, s0 = _tint_set(sp, mul, sat, v)[0]           # with snow on the crown: one more tone
                            tone_list.append((SNOWY, lambda im, rows=True, m_=m0, s_=s0: snowy(
                                tint(im, m_ * WINTER_TINT[0], s_ * WINTER_TINT[1]), rows)))
                elif SEASON == "spring":                                     # evergreens and shrubs: new growth
                    tone_list = [(k, lambda im, rows=True, m_=m_, s_=s_: tint(im, m_ * SPRING_TINT[0], s_ * SPRING_TINT[1]))
                                 for k, (m_, s_) in enumerate(_tint_set(sp, mul, sat, v))]
                    if sp in seasons.FLOWERS and not bare_model(files):  # some of the bushes in flower: one more tone
                        m0, s0 = _tint_set(sp, mul, sat, v)[0]
                        tone_list.append((FLOWER, lambda im, rows=True, m_=m0, s_=s0, c=seasons.FLOWERS[sp]: flowering(
                            tint(im, m_ * SPRING_TINT[0], s_ * SPRING_TINT[1]), c, rows)))
            if pal and len(vis) >= 3 and len(tone_list) >= 3:   # tones x variants overflow the atlas: each variant lacks one
                nt = len(tone_list)                              # tone, a different one for each variant (all of them are seen)
                tone_list = [t_ for t_ in tone_list if (t_[0] - vis.index(vi)) % nt >= TONE_DROP]
            for tone, fn_t in tone_list:
                tv = [fn_t(im) for im in views]
                tt = fn_t(top, False) if top is not None else None
                if v["paired"]:
                    out.append((sp, tv[0], tv[-1], tt, crown, [model, vi, files[0], files[-1]], form, tone))
                    if len(tv) > 1:
                        out.append((sp, tv[1], tv[0], tt, crown, [model, vi, files[1], files[0]], form, tone))
                else:
                    for im, fn in zip(tv, files):
                        out.append((sp, im, im, tt, crown, [model, vi, fn, fn], form, tone))
    OUT.mkdir(parents=True, exist_ok=True)
    out = {"_vary": {sp: dict(wh=species_vary(sp)["wh"], mirror=bool(species_vary(sp)["mirror"])) for sp in SPECIES},
           "_forms": forms, "_scrub": scrub}
    hmax = int(VARY.get("atlas_h", 8192))
    out.update(_write_atlas("atlas", items[False], ATLAS_W, ATLAS_H, hmax))
    if items[True]:
        out.update(_write_atlas("scrub", items[True], SCRUB_W, 512, hmax))
    else:
        (OUT / "scrub.dds").unlink(missing_ok=True)
    json.dump(out, open(OUT / "atlas.json", "w"), indent=1)
    return out


# ------------------------------------------------------------------------------ placement
def load_dem():
    if not _M.DEM_NPY.exists() or not _M.DEM_META.exists():
        raise SystemExit(f"no DEM in {_M.DEM}: run tools/fetch_dem.py --map {_M.MAP_ID} (GUI: Download DEM)")
    meta = json.loads(_M.DEM_META.read_text(encoding="utf-8"))
    h = gaussian_filter(np.load(_M.DEM_NPY), 1.2)
    def sample(lx, ly):
        x = np.asarray(lx) + WIN["x0"]; y = np.asarray(ly) + WIN["y0"]
        return map_coordinates(h, [(y - meta["y0"]) / meta["res"], (x - meta["x0"]) / meta["res"]], order=1, mode="nearest")
    return sample


def canopy(bx, by, m=500, fast=False):
    """Canopy probability per pixel (1000/m m) from the block's orthophoto. fast: the JPEG is decoded at a reduced
    scale (preview only)."""
    f = PNOA / f"blk_{bx}_{by}.jpg"
    if not f.exists():
        what = "no orthophoto" if not any(PNOA.glob("blk_*.jpg")) else f"orthophoto block {f.name} missing"
        raise SystemExit(f"{what} in {PNOA}: run tools/fetch_ortho.py --map {_M.MAP_ID} (GUI: Download ortho)")
    src = Image.open(f)
    if fast:
        src.draft("RGB", (2 * m, 2 * m))
    src = src.convert("RGB")
    im = np.asarray(src.resize((m, m), Image.BOX)).astype(np.float32) / 255
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    v = im.max(-1); s = (v - im.min(-1)) / (v + 1e-6)
    veg = smoothstep((g - r + 0.005) / 0.035) * smoothstep((s - 0.08) / 0.1)
    dark = smoothstep((0.42 - v) / 0.15)
    green = np.clip(veg * dark * 1.6, 0, 1)
    if CANOPY != "dry":
        return green
    return np.maximum(green, canopy_dry(src, m))


# canopy detector for dry summer photos (config CANOPY = "dry"): olives, cork oaks, pines and maquis that the photo
# shows dark olive-brown (green < red), where the green test above finds almost nothing. A crown is a pixel that is
# dark in absolute terms (dense canopy) or a dark blob against its ~12 m surroundings (single crowns: a grey closing,
# so a bright road or track next to darker ground does not make that ground a crown); of any hue except blue
# (water: by hue, or bluish and smooth) and neutral grey (asphalt, shadows on pavement); and at least ~3 m across
# (thin cracks and shadow lines out). The default green test is kept on top (max), so "dry" never finds less.
CANOPY = getattr(_M.C, "CANOPY", "green")
if CANOPY not in ("green", "dry"):
    raise SystemExit(f'CANOPY = {CANOPY!r}: use "green" (default) or "dry"')


def _disk(r):
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    return x * x + y * y <= r * r


def canopy_dry(src, m=500):
    """Dry-photo canopy probability (m x m, block of 1 km) from the block's photo src (PIL), worked at <= 1 m/px."""
    from scipy.ndimage import binary_opening, grey_closing, uniform_filter
    n = min(src.size[0], 1000)
    px = 1000.0 / n                                                    # m per pixel
    im = np.asarray(src.resize((n, n), Image.BOX)).astype(np.float32) / 255
    im = gaussian_filter(im, (0.8 / px, 0.8 / px, 0))                 # JPEG noise
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    L = im.mean(-1)
    blue = (2 * b - r - g) / (L + 0.05)
    w = max(3, int(round(5 / px)) | 1)
    mu = uniform_filter(L, w)
    smooth = smoothstep((0.022 - np.sqrt(np.maximum(uniform_filter(L * L, w) - mu * mu, 0))) / 0.012)
    water = np.maximum(smoothstep((blue - 0.65) / 0.15), smoothstep((blue - 0.15) / 0.2) * smooth)
    chroma = np.maximum(np.maximum(r - b, g - r), g - b) / (L + 0.05)
    col = np.maximum(smoothstep((chroma - 0.05) / 0.10), smoothstep((0.13 - L) / 0.04))   # near black: hue unreliable
    col = col * (1 - water) * smoothstep((0.5 - (r - g) / (L + 0.05)) / 0.15)            # not water, not red roofs
    dense = smoothstep((0.31 - L) / 0.08)
    clo = grey_closing(L, footprint=_disk(max(1, int(round(6 / px)))))
    blob = smoothstep(((clo - L) / (clo + 1e-3) - 0.25) / 0.15) * smoothstep((0.40 - L) / 0.08)
    cov = np.maximum(dense, blob) * col
    if px <= 1.0:                                                      # size: patches at least ~3 m across
        core = binary_opening(cov > 0.4, structure=_disk(1))
        cov = cov * binary_dilation(core, structure=_disk(1))
    out = Image.fromarray(cov.astype(np.float32)).resize((m, m), Image.BOX if n >= m else Image.BILINEAR)
    return np.asarray(out, np.float32)


COVER_M = 15.0                  # m: window of the canopy cover around a tree
_COVER = {}                     # block (bx, by) -> canopy cover 0..1 (filled by place())
_PIX = {}                       # block (bx, by) -> canopy of the photo per pixel 0..1, not averaged (filled by place())


def canopy_cover(x, y, src=None):
    """Canopy cover (0..1) of the COVER_M square around each local point; 0 outside the blocks place() looked at.
    src=_PIX: the canopy of the photo at the point itself."""
    out = np.zeros(len(x))
    bx, by = np.floor(x / 1000).astype(int), np.floor(y / 1000).astype(int)
    for key, g in (_COVER if src is None else src).items():
        m = (bx == key[0]) & (by == key[1])
        if m.any():
            n = g.shape[0]
            col = np.clip(((x[m] - key[0] * 1000) * n / 1000).astype(int), 0, n - 1)
            row = np.clip(((key[1] * 1000 + 1000 - y[m]) * n / 1000).astype(int), 0, n - 1)      # row 0 = north
            out[m] = g[row, col]
    return out


def assign_tree_forms(x, y, species, forms):
    """Form (index of FORMS) of each scattered tree, from the canopy around it: forest where it is dense, open where
    the tree stands alone, a tenth young and a few of the open ones old. Only the forms the species has in the atlas.
    A simple, provisional rule: the forest edges with their own forms are still to come."""
    rng = np.random.default_rng(17)
    n = len(x)
    forest = rng.random(n) < smoothstep((canopy_cover(x, y) - 0.25) / 0.35)
    f = np.where(forest, FORMS.index("forest"), FORMS.index("open"))
    young = rng.random(n) < 0.10
    old = ~forest & (rng.random(n) < 0.05)
    f[old] = FORMS.index("old")
    f[young] = FORMS.index("young")
    for sp in set(species.tolist()):
        missing = [i for i, name in enumerate(FORMS) if name not in forms.get(sp, {})]
        f[(species == sp) & np.isin(f, missing)] = FORMS.index("open")
    return f


def place(sample, m=500):
    """Tree points (x, y, near) and their altitude. m = pixels per 1 km block (500 = 2 m, the build); the preview
    uses fewer (coarser, faster, fewer trees next to the road where the density saturates)."""
    import structures                                 # over tunnels the hillside has trees
    surf = structures.surface_mask(sample)
    pts = np.vstack([np.array(s["pts"])[m] for s, m in zip(NET["strokes"], surf)])
    hw = np.concatenate([widthmap.halfwidths(s["ref"], s["pts"], HW[s["cls"]])[m] for s, m in zip(NET["strokes"], surf)])
    for p_, h_ in ramps.extra_asphalt():               # entry and exit ramps of the split accesses
        pts, hw = np.vstack([pts, p_]), np.r_[hw, h_]
    tree = cKDTree(pts)
    rng = np.random.default_rng(11)
    out = []
    px = 1000.0 / m
    nbx, nby = int(-(-WIN["w"] // 1000)), int(-(-WIN["h"] // 1000))
    for by in range(-1, nby + 1):
        for bx in range(-1, nbx + 1):
            # blocks far from any road: nothing
            d0, _ = tree.query([bx * 1000 + 500, by * 1000 + 500])
            if d0 > max(FAR + 150, FAR_EXT) + 720:
                continue
            cov = canopy(bx, by, m, fast=m != 500)
            n = cov.shape[0]
            _COVER[bx, by] = uniform_filter(cov, max(3, int(COVER_M / px))).astype(np.float16)
            _PIX[bx, by] = cov.astype(np.float16)
            xs = bx * 1000 + (np.arange(n) + 0.5) * px
            ys = by * 1000 + 1000 - (np.arange(n) + 0.5) * px
            X, Y = np.meshgrid(xs, ys)
            d, i = tree.query(np.column_stack([X.ravel(), Y.ravel()]), distance_upper_bound=max(FAR + 150, FAR_EXT))
            d = d.reshape(X.shape); i = np.minimum(i.reshape(X.shape), len(hw) - 1)
            clear = d - hw[i]
            band_near = clear < NEAR
            # density: one canopy per ~30 m² of cover next to the road, decreasing gradually
            # to 1/250 at FAR+150 m (no hard edge between 3D trees and orthophoto)
            fall = np.clip((clear - NEAR) / (FAR + 150 - NEAR), 0, 1)
            dens = np.where(np.isfinite(d), np.exp(np.log(1 / 40.0) * (1 - fall) + np.log(1 / 500.0) * fall), 0.0)
            dens = np.where(np.isfinite(d) & (clear > FAR + 140), 0.0, dens)
            if FAR_EXT > FAR + 150:                   # far forest: only clear canopy in the photo (cov > 0.5)
                ext = np.isfinite(d) & (clear > FAR + 140) & (clear < FAR_EXT)
                dens = np.where(ext, FAR_EXT_DENS * smoothstep((cov - 0.5) / 0.2), dens)
            p = cov * dens * px * px
            p = np.where(clear < 4.0, 0.0, p)                     # nothing in the ditch / carriageway
            p = np.where(clear < 9.0, p * 0.4, p)                 # few right next to the verge
            if LUSH is not None:                      # general density; half inside the wood far from the road
                p = p * LUSH["density"]
                p = np.where((clear > 60.0) & (_COVER[bx, by] > 0.6), p * 0.5, p)
            if SIZES is not None:                     # a lone patch of canopy in the photo is one tree, in its centre
                ok = np.isfinite(d) & (clear >= 4.0) & (clear < FAR + 140)
                lab, cen, dia = tree_sizes.lone_patches(cov, px, ok)
                p = np.where(lab > 0, 0.0, p)
                if len(cen):
                    lx = bx * 1000 + (cen[:, 1] + 0.5) * px; ly = by * 1000 + 1000 - (cen[:, 0] + 0.5) * px
                    r_, c_ = np.clip(np.round(cen).astype(int), 0, n - 1).T
                    out.append(np.column_stack([lx, ly, band_near[r_, c_].astype(float)]))
                    LONE.append(np.column_stack([lx, ly, dia]))
            sel = rng.random(p.shape) < p
            if not sel.any():
                continue
            jx = (rng.random(sel.sum()) - 0.5) * px; jy = (rng.random(sel.sum()) - 0.5) * px
            tx, ty = X[sel] + jx, Y[sel] + jy
            near = band_near[sel]
            out.append(np.column_stack([tx, ty, near.astype(float)]))
    P = np.vstack(out)
    P = P[on_terrain(P[:, 0], P[:, 1])]
    z = sample(P[:, 0], P[:, 1])
    if json.loads(_M.DEM_META.read_text(encoding="utf-8")).get("sea"):   # maps with sea: the turquoise water of the photo is not canopy
        keep = z > 1.0
        P, z = P[keep], z[keep]
    return P, z


def on_terrain(x, y):
    """Points where the track will have terrain, with a margin."""
    meta = json.loads(_M.DEM_META.read_text(encoding="utf-8"))
    # the track's terrain ends at the DEM edge (250 m tiles, like build_track): trees >= 8 m from that
    # edge so the sprite does not stick out (build_track does not write the KN5 if something leaves the terrain)
    r2 = meta["res"] / 2
    ex0 = np.ceil((meta["x0"] - r2 - WIN["x0"]) / 250) * 250
    ey0 = np.ceil((meta["y0"] - r2 - WIN["y0"]) / 250) * 250
    ex1 = np.floor((meta["x0"] + (meta["shape"][1] - 1) * meta["res"] + r2 - WIN["x0"]) / 250) * 250
    ey1 = np.floor((meta["y0"] + (meta["shape"][0] - 1) * meta["res"] + r2 - WIN["y0"]) / 250) * 250
    return (x > ex0 + 8) & (x < ex1 - 8) & (y > ey0 + 8) & (y < ey1 - 8)


_NOISE = {}


def stand_noise(key, x, y, scale=160.0):
    """Smooth noise (patches of ~scale m) specific to each species, consistent over the whole map."""
    if key not in _NOISE:
        rng = np.random.default_rng(zlib.crc32(key.encode()))      # hash() changes in each process
        g = gaussian_filter(rng.standard_normal((int((WIN["h"] + 2000) / 20), int((WIN["w"] + 2000) / 20))),
                            scale / 20.0, mode="wrap")
        _NOISE[key] = (g - g.min()) / (g.max() - g.min())
    g = _NOISE[key]
    return map_coordinates(g, [(np.asarray(y) + 1000) / 20.0, (np.asarray(x) + 1000) / 20.0], order=1, mode="wrap")


_FOREST = {}


def forest_masks(x, y, cell=20.0, blur=60.0):
    """OSM forest patches (landuse=forest / natural=wood) by leaf type: 'broadleaved', 'needleleaved',
    'mixed' and 'any', from 0 to 1 at the local points (x, y), smoothed ~blur m. For tree_weights(..., forest=)."""
    if not _FOREST:
        from matplotlib.path import Path as MPath
        T = _M.to_utm()
        nx, ny = int((WIN["w"] + 2000) / cell), int((WIN["h"] + 2000) / cell)
        gx, gy = np.meshgrid((np.arange(nx) + 0.5) * cell - 1000, (np.arange(ny) + 0.5) * cell - 1000)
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
                # only the grid cells of the polygon's bounding box (+1 cell): the same result, much faster on big
                # windows with many patches than testing the whole grid for each one
                i0 = max(0, int(np.floor((poly[:, 0].min() + 1000) / cell - 0.5)) - 1)
                i1 = min(nx, int(np.ceil((poly[:, 0].max() + 1000) / cell - 0.5)) + 2)
                j0 = max(0, int(np.floor((poly[:, 1].min() + 1000) / cell - 0.5)) - 1)
                j1 = min(ny, int(np.ceil((poly[:, 1].max() + 1000) / cell - 0.5)) + 2)
                if i0 >= i1 or j0 >= j1:
                    continue
                sub = np.column_stack([gx[j0:j1, i0:i1].ravel(), gy[j0:j1, i0:i1].ravel()])
                inside = MPath(poly).contains_points(sub).reshape(j1 - j0, i1 - i0)
                masks["any"][j0:j1, i0:i1] |= inside
                if t.get("leaf_type") in masks:
                    masks[t["leaf_type"]][j0:j1, i0:i1] |= inside
        for k, m in masks.items():
            _FOREST[k] = gaussian_filter(m.astype(np.float32), blur / cell)
        _FOREST["_cell"] = cell
    c = _FOREST["_cell"]
    return {k: map_coordinates(v, [(np.asarray(y) + 1000) / c - 0.5, (np.asarray(x) + 1000) / c - 0.5], order=1,
                               mode="nearest") for k, v in _FOREST.items() if k != "_cell"}


def species_for(x, y, z, rng, sample):
    """Species from the real altitude and aspect (shady/sunny slope) with natural patches per species."""
    e = 15.0
    north = (sample(x, y + e) - sample(x, y - e)) / (2 * e)            # >0: the slope rises to the north (sunny side)
    shade = smoothstep((-north - 0.05) / 0.25)                         # north-facing slope (shady side)
    # weights per species: tree_weights() of the config or biome + zones; optional arguments if the function declares them
    params = inspect.signature(WEIGHTS).parameters
    kw = {}
    if "forest" in params:
        kw["forest"] = forest_masks(x, y)              # OSM forest patches by leaf type
    if "xy" in params:
        kw["xy"] = (np.asarray(x) + WIN["x0"], np.asarray(y) + WIN["y0"])   # UTM coordinates
    w = WEIGHTS(z, shade, smoothstep, **kw)
    names = list(w)
    W = np.stack([np.clip(w[k], 0, None) * (0.15 + 2.0 * stand_noise(k, x, y) ** 2) for k in names], 1)
    W = W / W.sum(1, keepdims=True)
    r = rng.random(len(x))[:, None]
    pick = (np.cumsum(W, 1) < r).sum(1)
    sp = np.array(names, object)[np.minimum(pick, len(names) - 1)]
    riverside_trees(x, y, z, sp, sample)
    return sp


def riverside_trees(x, y, z, sp, sample):
    """TREE_RIVERS: some of the trees next to fresh water take a riverside species (sp, in place), with a random generator
    of their own: the others stay as they were."""
    if RIVERS is None or not len(x):
        return
    import water
    d, kind, level, f = water.shore(x, y, sample, RIVERS["reach"])
    f = f * (np.nan_to_num(z - level, nan=np.inf) < riverside.ABOVE)
    if f.any() and json.loads(_M.DEM_META.read_text(encoding="utf-8")).get("sea"):
        f = f * (sea_distance(x, y) > riverside.COAST)
    rng = np.random.default_rng(29)
    take = rng.random(len(x)) < f
    riverside.mix(_PLACE, d, sp, take, rng, lambda s_, i: stand_noise(s_, x[i], y[i]))
    RIVERSIDE.append(np.column_stack([x[take], y[take], kind[take]]))


def add_riverside_species(sp):
    """The riverside species that were planted, into SPECIES; and the log, by kind of water."""
    for s_ in sorted(set(sp.tolist()) - set(SPECIES)):
        if s_ in biomes.SPECIES:
            SPECIES[s_] = biomes.species_entry(s_, SEASON)
    if RIVERS is None:
        return
    k = RIVERSIDE[-1][:, 2].tolist() if RIVERSIDE else []
    by = ", ".join(f"{n_.replace('_', ' ')} {k.count(n_)}" for n_ in riverside.BANDS if n_ in k)
    print(f"riverside trees: {len(k)} of {len(sp)}" + (f" ({by})" if k else ""))


CROP_BAND = 300.0               # m from the carriageway: closer, every tree of an orchard; beyond, the usual density


def use_crops():
    """Orchards near the roads, or None. Adds the species of the crops to SPECIES (a species of the map keeps its model
    and tint; the height is the crop's)."""
    if not crops.active(_M.C):
        return None
    ps, orch = crops.map_layout()
    for line in crops.describe(orch):
        print(line)
    for c in crops.TREES:
        if c not in SPECIES and any(ps_[k].crop == c for ps_, k, _ in orch.cells):
            SPECIES[c] = biomes.species_entry(c, SEASON)
    return ps, orch


def plant_crops(found, P, z, sp, sample):
    """Replaces the scattered trees inside the orchards: up to CROP_BAND m from the road by one tree per crown, beyond by
    the same points with the species of the crop. Returns (P, z, species,
    number of crop trees, at the end of the arrays)."""
    _, orch = found
    x, y = P[:, 0], P[:, 1]
    at = orch.crop_at(x, y)
    inside = at != ""
    out = np.zeros(len(P), bool)
    if inside.any():
        allp = np.vstack([np.array(s["pts"]) for s in NET["strokes"]])
        allhw = np.concatenate([widthmap.halfwidths(s["ref"], s["pts"], HW[s["cls"]]) for s in NET["strokes"]])
        d, i = cKDTree(allp).query(P[inside, :2])
        out[np.flatnonzero(inside)[d - allhw[i] < CROP_BAND]] = True
    sp = np.where(inside, at, sp)
    new = orch.xy
    keep = ~out
    nz = sample(new[:, 0], new[:, 1]) if len(new) else np.zeros(0)
    ok = nz > 1.0 if json.loads(_M.DEM_META.read_text(encoding="utf-8")).get("sea") else np.ones(len(new), bool)
    ok &= on_terrain(new[:, 0], new[:, 1])
    new, nz, ns = new[ok], nz[ok], orch.crop[ok]
    print(f"orchards: {int(out.sum())} scattered trees replaced by {len(new)} of the crops")
    if len(new):
        allp = np.vstack([np.array(s["pts"]) for s in NET["strokes"]])
        near = cKDTree(allp).query(new)[0] < NEAR
        N = np.column_stack([new, near.astype(float)])
    else:
        N = np.zeros((0, 3))
    return np.vstack([P[keep], N]), np.concatenate([z[keep], nz]), np.concatenate([sp[keep], ns]), len(new)


# ------------------------------------------------------------------------------ palms
PALM_HOUSE = 40.0                 # m: a palm stands this close to a building
PALM_COAST = (2000.0, 8000.0, 200.0)   # m from the sea: full share, none; and the altitude limit
PALM_INLAND_Z = 300.0             # m: altitude limit of the palms away from the sea (biomes.PALMS "inland")


def sea_distance(x, y):
    """Distance (m) from the local points to the sea of the DEM (data/dem/sea.npy); inf without one. A sea outside the
    window of the DEM is not known and counts as inland."""
    f = _M.DEM / "sea.npy"
    sea = np.load(f) if f.exists() else np.zeros(0, bool)
    if not sea.any():
        return np.full(len(x), np.inf)
    meta = json.loads(_M.DEM_META.read_text(encoding="utf-8"))
    d = distance_transform_edt(~sea).astype(np.float32) * meta["res"]
    return map_coordinates(d, [(np.asarray(y) + WIN["y0"] - meta["y0"]) / meta["res"],
                               (np.asarray(x) + WIN["x0"] - meta["x0"]) / meta["res"]], order=1, mode="nearest")


def near_house(x, y, reach=PALM_HOUSE):
    """True for the local points within reach m of a building."""
    if not _M.OSM_BUILDINGS.exists():
        return np.zeros(len(x), bool)
    import villages
    walls = []
    for poly, _ in villages.load_buildings()[0]:
        for a, b in zip(poly, np.roll(poly, -1, axis=0)):          # points every ~8 m along the walls
            n = max(1, int(np.linalg.norm(b - a) // 8.0))
            walls.append(a + (b - a) * (np.arange(n) / n)[:, None])
    if not walls:
        return np.zeros(len(x), bool)
    d, _ = cKDTree(np.vstack(walls)).query(np.column_stack([x, y]), distance_upper_bound=reach)
    return np.isfinite(d)


def plant_palms(x, y, z, sp):
    """Some of the scattered trees near houses, and near the sea or (dry south-east) low inland, become palms: only in
    the maps of a biome with them (biomes.PALMS). Changes sp in place and adds the palms to SPECIES."""
    rule = None if CUSTOM else biomes.PALMS.get(BIOME)
    if not rule or not len(x):
        return
    kinds = [k for k in biomes.PALM_KINDS if (SPR / f"{biomes.SPECIES[k]['model']}.json").exists()]
    if not kinds:
        print("WARNING: no palm sprites (older sprite pack?): no palms; update it with tools/fetch_assets.py")
        return
    full, none, zmax = PALM_COAST
    share = rule.get("coast", 0.0) * np.clip((none - sea_distance(x, y)) / (none - full), 0, 1) * (z < zmax)
    share = np.maximum(share, rule.get("inland", 0.0) * (z < PALM_INLAND_Z))
    share = share * near_house(x, y)
    rng = np.random.default_rng(23)
    palm = np.flatnonzero(rng.random(len(x)) < share)
    if not len(palm):
        return
    w = np.array([biomes.PALM_KINDS[k] for k in kinds])
    pick = rng.choice(len(kinds), len(palm), p=w / w.sum())
    for i, k in enumerate(kinds):
        sp[palm[pick == i]] = k
        if k not in SPECIES and (pick == i).any():
            SPECIES[k] = biomes.species_entry(k, SEASON)
    print(f"palms: {len(palm)} of {int((share > 0).sum())} trees near houses and the coast")


def add_row_species():
    """The species of TREE_ROWS that are only in the catalogue (a promenade of palms, a row of cypresses)."""
    for r in getattr(_M.C, "TREE_ROWS", []):
        if r["species"] not in SPECIES and r["species"] in biomes.SPECIES:
            SPECIES[r["species"]] = biomes.species_entry(r["species"], SEASON)


def hedge_points(rng):
    """Scrub along the wooden FENCES (brush=True): bushes and some small tree between 1 and
    5.5 m from the carriageway edge, on both sides of the wire. Returns (points (n, 3) with near=1, species)."""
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
            for _ in range(2):                                   # two passes: ~1 bush per metre of fence
                sel = rng.random(len(q)) < 0.55
                off = hq[sel] + rng.uniform(1.0, 5.5, sel.sum())
                c = q[sel] + side * off[:, None] * left[sel] + t[sel] * rng.uniform(-1, 1, (sel.sum(), 1))
                d, i = road.query(c)
                ok = d - allhw[i] > 0.9                          # never on the carriageway of another road
                pts.append(c[ok])
                sps += ["matorral" if rng.random() < 0.72 or not small else small[rng.integers(len(small))]
                        for _ in range(int(ok.sum()))]
    P = np.vstack(pts)
    return np.column_stack([P, np.ones(len(P))]), np.array(sps, object)


def row_points(rng):
    """Tree lines (TREE_ROWS in the config): one tree every `every` m at `offset` m from the carriageway
    edge, on the side of `side_point`, between frm and to (UTM). Returns (points (n, 3) with near=1, species,
    height factor)."""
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
            if rng.random() < r.get("missing", 0.1):            # some missing or dead
                continue
            j = int(np.argmin(np.abs(s - a)))
            pts.append(q[j] + side * (hq[j] + r.get("offset", 3.0)) * left[j])
            sps.append(r["species"]); hs.append(r.get("height", 1.0))
    P = np.array(pts).reshape(-1, 2)
    return np.column_stack([P, np.ones(len(P))]), np.array(sps, object), np.array(hs, float)


# shadow at the base (config TREE_SHADOW = dict(strength=0.35, size=0.8); None = nothing): darkens the terrain texture
# (build/tex/blk_*_d.dds) under each tree, a soft patch the size of the canopy (baked: costs no FPS). The original
# texture stays in blk_*_d0.dds (terrain_tex.py deletes it when regenerating), so trees.py can be repeated.
TREE_SHADOW = getattr(_M.C, "TREE_SHADOW", None)


def bake_shadows(x, y, r):
    """Local x, y (m) and radius r (m) of the patch of each tree."""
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
        # 0.5 m working grid (or the texture's if coarser): patches by radius class
        g = max(px, 0.5); ng = int(round(1000 / g))
        acc = np.zeros((ng + 80, ng + 80), np.float32)
        for lo, hi in ((0, 1.5), (1.5, 3.0), (3.0, 99)):
            sel = m & (r >= lo) & (r < hi)
            if not sel.any():
                continue
            c = ((x[sel] - bx * 1000) / g).astype(int) + 40
            rr = ((by * 1000 + 1000 - y[sel]) / g).astype(int) + 40                 # row 0 = north
            ok = (c >= 0) & (c < ng + 80) & (rr >= 0) & (rr < ng + 80)
            layer = np.zeros_like(acc)
            np.add.at(layer, (rr[ok], c[ok]), 1.0)
            sig = np.median(r[sel]) / g * 0.6
            acc += gaussian_filter(layer, sig) * (2 * np.pi * sig ** 2)            # peak ~1 per isolated tree
        sh = 1 - k * np.clip(acc[40:40 + ng, 40:40 + ng], 0, 1.2)       # several canopies together: somewhat darker
        if ng != n:
            sh = np.asarray(Image.fromarray(sh).resize((n, n), Image.BILINEAR))
        out = np.clip(col * sh[..., None], 0, 255).astype(np.uint8)
        f.write_bytes(dds.encode_bc(out, "DXT1"))
        return int(m.sum())

    blocks = sorted(set(zip(bxs.tolist(), bys.tolist())))
    with ThreadPoolExecutor(max_workers=6) as ex:
        tot = sum(ex.map(one, blocks))
    print(f"shadow at the base: {tot} trees in {len(blocks)} texture blocks")


def lush_roads():
    """The roads for tools/lush.py: [(points, half widths, usable)] per stroke (usable: not on a bridge nor in a tunnel,
    nor 2 points around them), a lush.Road of all the asphalt, and free(x, y): where nothing of the leafy edges goes
    (junction corners, tunnel mouths, FREE_HOOKS)."""
    import structures
    sts = [structures._Light(d) for d in NET["strokes"]]
    structures.detect(sts)
    roads, mouths = [], []
    for s_, st in zip(NET["strokes"], sts):
        hw = widthmap.halfwidths(s_["ref"], s_["pts"], HW[s_["cls"]])
        ok = np.ones(len(st.xy), bool)
        for k in st.structs:
            ok[max(0, k.i0 - 2):k.i1 + 3] = False
            if k.osm_kind == "tunnel":
                mouths += [st.xy[k.i0], st.xy[k.i1]]
        roads.append((st.xy, hw, ok))
    road = lush.Road(np.vstack([r[0] for r in roads]), np.concatenate([r[1] for r in roads]))
    nodes = {n_["id"]: (n_["x"], n_["y"]) for n_ in NET["nodes"]}
    jn = np.array([nodes[e] for s_ in NET["strokes"] for e in s_["ends"] if not isinstance(e, str) and e in nodes]
                  ).reshape(-1, 2)
    mouths = np.array(mouths).reshape(-1, 2)
    hw_max = max(float(r[1].max()) for r in roads)

    def free(x, y):
        q = np.column_stack([x, y])
        out = np.zeros(len(q), bool)
        if len(jn):
            out |= cKDTree(jn).query(q)[0] < lush.JUNCTION + hw_max
        if len(mouths):
            out |= cKDTree(mouths).query(q)[0] < lush.PORTAL
        for f in FREE_HOOKS:
            out |= np.asarray(f(x, y), bool)
        return out
    return roads, road, free


def lush_points(sample):
    """Leafy sides of the roads and what goes on them: (edge trees xy, dict of the curtain and understorey: xy, z, h,
    yaw, species), the lush.Road and the number of leafy metres per side."""
    roads, road, free = lush_roads()
    S = lush.stretches(roads, canopy_cover)
    rng = np.random.default_rng(31)
    sea = json.loads(_M.DEM_META.read_text(encoding="utf-8")).get("sea")

    def ok(xy):
        m = ~free(xy[:, 0], xy[:, 1]) & on_terrain(xy[:, 0], xy[:, 1])
        if sea and m.any():
            m[m] = sample(xy[m, 0], xy[m, 1]) > 1.0
        return m
    et = lush.edge_trees(S, rng, LUSH["edge"])
    R = roof_sides(roads, free) if LUSH["over"] is not None and LUSH["roof"] > 0 else None
    if R is not None and len(R["x"]):                # under the roof, the edge trees closer together
        et = np.vstack([et.reshape(-1, 2), lush.roof_trees(R, rng, LUSH["edge"])])
    et = et[ok(et)] if len(et) else et
    cxy, ch, cyaw, crow = lush.curtain(S, rng, LUSH["edge"])
    uxy, uh = lush.understorey(S, rng, LUSH["edge"])
    xy = np.vstack([cxy, uxy]); h = np.concatenate([ch, uh])
    yaw = np.concatenate([cyaw, np.full(len(uxy), np.nan)])   # understorey: turned to the road in main() (lush.facing)
    k = ok(xy) if len(xy) else np.zeros(0, bool)
    xy, h, yaw = xy[k], h[k], yaw[k]
    z = sample(xy[:, 0], xy[:, 1]) if len(xy) else np.zeros(0)
    wood = species_for(xy[:, 0], xy[:, 1], z, np.random.default_rng(37), sample) if len(xy) else np.zeros(0, object)
    kind = [lush.edge_kind(w) for w in wood]
    mix = rng.random(len(kind)) < lush.EDGE_MIX         # some of the neighbouring kind: less uniform
    spc = np.array(["borde_" + (lush.EDGE_PARTNER.get(k_, k_) if m_ else k_) for k_, m_ in zip(kind, mix)], object)
    for s_ in sorted(set(spc.tolist())):              # the clumps used, into the atlas
        if s_ not in SPECIES:
            SPECIES[s_] = biomes.species_entry(s_, SEASON)
    side_m = len(S["x"]) * S["step"]
    print(f"leafy road sides: {side_m / 1000:.2f} km; {len(et)} edge trees, {int(k[:len(cxy)].sum())} curtain clumps, "
          f"{int(k[len(cxy):].sum())} understorey clumps")
    return et, dict(xy=xy, z=z, h=h, yaw=yaw, sp=spc), road, R


def roof_sides(roads, free):
    """lush.roof_sides for the roads of the map: with the measured heights moved onto the road (lush.align), or from
    the photo only without them."""
    g = heights_grid()
    W = _M.C.WINDOW
    height = shifts = None
    if g is not None:
        def height(x, y):
            return g(np.asarray(x) + W["x0"], np.asarray(y) + W["y0"])
        lines = [(r_[0], r_[3], r_[2]) for r_ in (lush.resample(p_, h_) for p_, h_, _ in roads)]  # as roof_sides
        steps = np.arange(chm_.SHIFT[0], chm_.SHIFT[1] + 1e-6, chm_.RES / 2)          # across the road only: finer
        shifts, nst, moved, ds = lush.align(lines, height, block_shift, steps)
        mag = np.hypot(*np.vstack([d_ for d_ in shifts if len(d_)] or [np.zeros((1, 2))]).T)
        print(f"roof: measured heights moved onto the road in {moved} of {nst} stretches of {lush.ROAD_RUN:.0f} m "
              f"(offset mean {mag.mean():.1f} m, max {mag.max():.1f} m)")
    R, data_m = lush.roof_sides(roads, canopy_cover, lambda x, y: canopy_cover(x, y, _PIX), LUSH["over"], height,
                                shifts, free)
    m_data = float((R["src"] == 1).sum() * R["step"]); m_photo = float((R["src"] == 2).sum() * R["step"])
    both = float((R["both"]).sum() * R["step"] / 2)
    msg = f"roof: covered road sides {m_data / 1000:.2f} km from the measured heights"
    if g is not None:
        msg += f" (the data has {data_m / 1000:.2f} km of centreline under {LUSH['over']:.0f} m or more)"
    print(msg + f", {m_photo / 1000:.2f} km from the photo only; closed over the whole road {both / 1000:.2f} km")
    return R


ROOF_SKIP = 0.02                # fraction of the height: the crown cut out of a sprite starts this much above its base
ROOF_CUT = 0.2                  # ... where its profile is this fraction of its widest: low, so that few leaves are cut


def crown_base(entry):
    """Fraction of the height (from the foot) where the crown of an atlas entry starts: the lowest point where its
    profile is ROOF_CUT of its widest (0.35 without a profile)."""
    model, vi = entry[7][0], int(entry[7][1])
    v = json.loads((SPR / f"{model}.json").read_text(encoding="utf-8"))[vi]
    pr = v.get("profile")
    if pr is None:
        return 0.35
    z, w = np.asarray(pr["z"], float), np.asarray(pr["x"], float)
    i = int(np.argmax(w >= ROOF_CUT * w.max()))
    return float(np.clip(z[i] / max(v["height"], 1e-6) + ROOF_SKIP, 0.1, 0.7))


ROOF_CONIFERS = ("pino", "pinonero", "resinero", "abeto", "alerce", "enebro", "cipres", "sabina", "pinsapo", "palmera")
ROOF_REACH = (0.3, 7.0, 3.5)    # m: a branch hangs from a tree 0.3-7 m out from the edge, within 3.5 m along the road
ROOF_WOOD = (12.0, 10.0, 3)     # closed wood: 3 trees of `over` m or more within 12 m out and 10 m along on that side


def roof_anchor(T, sample, over):
    """anchor() for lush.roof_cards from the trees planted (T: P, z, h, sp names, form): the tallest broadleaf tree
    (not young, not a bush, not a conifer: their crowns are tiers on a bare trunk) next to each branch, on its side of
    the road, in a closed wood there. cap = top of its crown over the asphalt at the edge, minus 0.5 m."""
    from scipy.spatial import cKDTree
    P, z, h, sp, form = T["P"], T["z"], T["h"], T["sp"], T["form"]
    scrub = set(T.get("scrub", ()))
    broad = np.array([not (s_ in scrub or s_.startswith("pino") or s_ in ROOF_CONIFERS) for s_ in sp], bool) \
        & (form != FORMS.index("young"))
    tall = h >= over
    kd = cKDTree(P) if len(P) else None

    def anchor(e, nv, t):
        k = len(e)
        ok = np.zeros(k, bool); d = np.zeros(k); cap = np.zeros(k); tree = np.full(k, -1)
        if kd is None or not k:
            return ok, d, cap, tree
        ze = sample(e[:, 0], e[:, 1])
        for j, c in enumerate(kd.query_ball_point(e, float(np.hypot(ROOF_WOOD[0], ROOF_WOOD[1])))):
            c = np.asarray(c, int)
            if not len(c):
                continue
            v = P[c] - e[j]
            dn, da = v @ nv[j], np.abs(v @ t[j])
            if ((dn > 0) & (dn <= ROOF_WOOD[0]) & (da <= ROOF_WOOD[1]) & tall[c]).sum() < ROOF_WOOD[2]:
                continue
            m = (dn >= ROOF_REACH[0]) & (dn <= ROOF_REACH[1]) & (da <= ROOF_REACH[2]) & broad[c] & tall[c]
            if not m.any():
                continue
            cc = c[m]
            top = z[cc] + h[cc] - ze[j] - 0.5
            i = int(np.argmax(top))
            ok[j], d[j], cap[j], tree[j] = True, (P[cc[i]] - e[j]) @ nv[j], top[i], cc[i]
        return ok, d, cap, tree
    return anchor


def roof(R, cells, sample, T):
    """The cards of the roof (lush.roof_cards), each hanging from a real broadleaf tree of the edge (roof_anchor): the
    crown of that tree's species (no trunk) on the vertical card, its top view on the flat one. -> build/trees/roof.npz
    (tree_mesh.roof_groups)."""
    f = OUT / "roof.npz"
    f.unlink(missing_ok=True)
    if R is None or not len(R["x"]):
        return
    rng = np.random.default_rng(41)
    T = dict(T, scrub=cells.get("_scrub", []))
    C = lush.roof_cards(R, rng, LUSH["over"], LUSH["roof"], anchor=roof_anchor(T, sample, LUSH["over"]))
    k = len(C["foot"])
    if not k:
        print("roof: no broadleaf tree of the edge tall enough to hold a branch over the road")
        return
    base = {}
    uv = np.zeros((2 * k, 4, 2)); ok = np.ones(2 * k, bool)
    names = []
    for b in range(k):
        s_ = str(T["sp"][C["tree"][b]])
        es = [e for e in cells.get(s_, []) if len(e) > 8 and e[8] in ("open", "forest", "old")] or cells.get(s_, [])
        if not es:
            ok[b] = ok[k + b] = False
            continue
        e = es[int(rng.integers(len(es)))]
        key = (e[7][0], int(e[7][1]))
        if key not in base:
            base[key] = crown_base(e)
        u0, v0, u1, v1 = e[1]
        vb = v0 + (v1 - v0) * (1.0 - base[key])         # the crown only: from the top of the sprite to the crown base
        if rng.random() < 0.5:
            u0, u1 = u1, u0
        # vertical card corners: bottom outer, bottom inner, top inner, top outer
        uv[b] = [(u0, vb), (u1, vb), (u1, v0), (u0, v0)]
        if e[5] is not None:
            a0, b0, a1, b1 = e[5]
            uv[k + b] = [(a0, b0), (a1, b0), (a1, b1), (a0, b1)]
        else:
            ok[k + b] = False
        names.append(s_)
    # cards: k vertical ones, then the flat ones of the branches that keep one (roof_cards drops those that go low)
    kc = np.asarray(C["kind"]); brc = np.asarray(C["branch"])
    use = np.where(kc == 0, ok[brc], ok[k + brc])
    uvc = np.where((kc == 0)[:, None, None], uv[brc], uv[k + brc])
    if not use.any():
        return
    np.savez_compressed(f, quad=C["quad"][use], uv=uvc[use], kind=kc[use], branch=brc[use],
                        probe=C["probe"][use], foot=C["foot"])
    from collections import Counter
    print(f"roof: {k} branches over the road, each from a tree of the edge ({int(use.sum())} cards, "
          f"{int(use.sum()) * 8} vertices; {dict(Counter(names))}), lowest leaf "
          f"{LUSH['over'] + lush.ROOF_MARGIN:.1f} m over the asphalt, none above its tree")


def _profiles(cells, order, sp_id, form, var):
    """Per tree: (zA, wA, zB, wB) of the atlas entry tree_mesh will draw, the model height, and the width scale."""
    js = {}
    pool = [[[e for e in cells[s_] if len(e) > 8 and e[8] == f_] or cells[s_] for f_ in FORMS] for s_ in order]
    prof, mh, ws = [], np.zeros(len(sp_id)), np.ones(len(sp_id))
    for t in range(len(sp_id)):
        p_ = pool[sp_id[t]][form[t]]
        e = p_[var[t] % len(p_)]
        model, vi, fa = e[7][0], int(e[7][1]), e[7][2]
        if model not in js:
            js[model] = json.loads((SPR / f"{model}.json").read_text(encoding="utf-8"))
        v = js[model][vi]
        pr = v.get("profile")
        if pr is None:                                 # no profile (Poly Haven sprites): a box of the sprite's width
            w = v["width"] / 2
            pr = dict(z=[0.0, v["height"]], x=[w, w], y=[w, w])
        a90 = str(fa).endswith("_90.png")
        prof.append((pr["z"], pr["y"] if a90 else pr["x"], pr["z"], pr["x"] if a90 else pr["y"]))
        mh[t] = v["height"]
        wh = cells["_vary"].get(order[sp_id[t]], {}).get("wh", 0.0)
        ws[t] = 1 + wh * (2 * (((int(var[t]) >> 8) & 1023) / 1023.0) - 1)
    return prof, mh, ws


def _shade(sample, x, y, e=15.0):
    """0..1, 1 on a north-facing (shady) slope: the same measure the weights of the biomes use."""
    north = (sample(x, y + e) - sample(x, y - e)) / (2 * e)
    return smoothstep((-north - 0.05) / 0.25)


def assign_tones(P, z, sample, sp_id, form, var, order, cells, rng):
    """The tone of each tree of a species with a palette: half from the soft patch of its position (seasons.patch, the
    same one terrain_tex.py uses) and half from chance. A tree draws the atlas entry var % len(pool) (tree_mesh.py), so the
    tone is set by choosing, among the entries of its form that have that tone, the one var already pointed at; the
    low digits of var change and nothing else does. -> (var, tone per tree, -1 where the species has no palette)."""
    tone = np.full(len(sp_id), -1, np.int16)
    var = var.copy()
    for k, name in enumerate(order):
        es = cells.get(name, [])
        spec = SPECIES[name]
        pal = palette_of(name, spec)
        extra = next((t_ for t_ in (SNOWY, FLOWER) if es and len(es[0]) >= 10 and any(e[9] == t_ for e in es)), None)
        if extra is not None:
            for f, fname in enumerate(FORMS):   # winter: the evergreens on white ground carry snow; spring: bushes in flower
                pool = [e for e in es if e[8] == fname] or es
                plain = np.array([i for i, e in enumerate(pool) if e[9] != extra], int)
                white = np.array([i for i, e in enumerate(pool) if e[9] == extra], int)
                sel = np.flatnonzero((sp_id == k) & (form == f))
                if not len(sel) or not len(plain) or not len(white):
                    continue
                L = len(pool)
                if extra == SNOWY:
                    flag = snow.tree_snowy(P[sel, 0], P[sel, 1], z[sel], _shade(sample, P[sel, 0], P[sel, 1]),
                                           SNOW[0], SNOW[1], rng.random(len(sel)))
                else:                                 # soft patches of ~70 m, the same share of every species
                    flag = seasons.tone_u(P[sel, 0] + 1000.0 * k, P[sel, 1], rng.random(len(sel))) < seasons.FLOWER_SHARE
                tone[sel] = np.where(flag, extra, 0)
                for idx, m_ in ((plain, ~flag), (white, flag)):
                    s_t = sel[m_]
                    var[s_t] = (var[s_t] // L) * L + idx[(var[s_t] // L) % len(idx)]
            continue
        if not pal or not es or len(es[0]) < 10:
            continue
        n_t = len(seasons.tones(pal))
        for f, fname in enumerate(FORMS):
            pool = [e for e in es if e[8] == fname] or es
            by_tone = [[i for i, e in enumerate(pool) if e[9] == t] for t in range(n_t)]
            have = [t for t in range(n_t) if by_tone[t]]
            sel = np.flatnonzero((sp_id == k) & (form == f))
            if not len(sel) or not have:
                continue
            for t in range(n_t):                   # a form that lacks a tone (each tone has half of the variants): the nearest
                if not by_tone[t]:
                    by_tone[t] = by_tone[min(have, key=lambda h_: abs(h_ - t))]
            u = seasons.tone_u(P[sel, 0], P[sel, 1], rng.random(len(sel)))
            ti = seasons.tone_index(pal, u)
            tone[sel] = ti
            L = len(pool)
            for t in range(n_t):
                s_t = sel[ti == t]
                if not len(s_t):
                    continue
                idx = np.array(by_tone[t])
                j = idx[(var[s_t] // L) % len(idx)]
                var[s_t] = (var[s_t] // L) * L + j
    return var, tone


def fit_crowns(P, sp_id, form, var, h, yaw, cells, road, cand, turn):
    """lush.fit_clearance for the candidate trees within 40 m of the asphalt: (h, yaw, keep)."""
    order = list(SPECIES)
    clear, n = road.near(P[:, 0], P[:, 1])
    idx = np.flatnonzero(cand & (clear < 40.0))
    keep = np.ones(len(P), bool)
    if not len(idx):
        return h, yaw, keep
    prof, mh, ws = _profiles(cells, order, sp_id[idx], form[idx], var[idx])
    h2, y2, ok = h.copy(), yaw.copy(), keep.copy()
    hh, yy, kk = lush.fit_clearance(clear[idx], n[idx], h[idx], yaw[idx], prof, mh, ws, LUSH["over"],
                                    turn=turn[idx])
    h2[idx], y2[idx], ok[idx] = hh, yy, kk
    print(f"clearance ({lush.CLEAR} m below {LUSH['over']} m): {len(idx)} crowns near the road, "
          f"{int((hh < h[idx] - 1e-9).sum())} lowered, {int((np.abs(yy - yaw[idx]) > 1e-9).sum())} turned, "
          f"{int((~kk).sum())} removed")
    return h2, y2, ok


def aspect_table(cells, order):
    """[species, form] -> mean width / height of the atlas entries of that form (all the species' entries if none)."""
    return np.array([[np.mean([c[2] for c in cells[s_] if c[8] == f_] or [c[2] for c in cells[s_]])
                      for f_ in FORMS] for s_ in order])


def canopy_grid():
    """The measured heights of the window (chm_.Grid), or None with a line in the log saying why."""
    if not chm_.available(_M.CRS):
        print(f"measured heights: the IGN data covers Spain only ({_M.CRS}): heights of TREE_SIZES")
        return None
    folder = _M.DATA / "canopy"
    if not (folder / "chm.npy").exists():
        print("measured heights: downloading the IGN vegetation heights of the window (tools/canopy.py)", flush=True)
        ok, why = chm_.fetch_map(_M, safe=True)
        if not ok:
            print(f"measured heights: the download failed ({why}); the heights of TREE_SIZES, and it is tried "
                  "again at the next build")
            return None
    to = None
    if _M.CRS != chm_.NATIVE:
        from pyproj import Transformer
        to = Transformer.from_crs(_M.CRS, chm_.NATIVE, always_xy=True).transform
    return chm_.Grid(folder, to)


_GRID = []                      # the measured heights (chm_.Grid), once
_SHIFTS = {}                    # block (bx, by) -> offset of the measured heights onto the photo


def heights_grid():
    """canopy_grid(), once per run (None: no data)."""
    if HEIGHTS is None:
        return None
    if not _GRID:
        _GRID.append(canopy_grid())
    return _GRID[0]


def block_shift(x, y):
    """Offset (n, 2) of the measured heights onto the photo at local points: that of their 1 km block (chm_.shift
    with the canopy of the photo); (0, 0) where place() looked at no photo."""
    g = heights_grid()
    W = _M.C.WINDOW
    bx, by = np.floor(x / 1000).astype(int), np.floor(y / 1000).astype(int)
    out = np.zeros((len(x), 2))
    for key in set(zip(bx.tolist(), by.tolist())):
        if key not in _COVER or g is None:
            continue
        if key not in _SHIFTS:
            cov = np.asarray(_COVER[key], float)
            k = max(1, cov.shape[0] // 250)                 # about 4 m: finer than a crown
            _SHIFTS[key] = chm_.shift(g, cov[::k, ::k], W["x0"] + key[0] * 1000, W["y0"] + key[1] * 1000, 1000.0,
                                      cov[::k, ::k].shape[0])[0]
        out[(bx == key[0]) & (by == key[1])] = _SHIFTS[key]
    return out


def measured_heights(x, y, h, cls, h_mean, hmax, wide):
    """TREE_HEIGHTS: the height of each scattered tree from the data (the highest point within half its crown), the
    data moved onto the photo block by block; where the data sees no tree, or has none, the height stays."""
    g = heights_grid()
    if g is None or not len(x):
        return h, cls
    W = _M.C.WINDOW
    dxy = block_shift(x, y)
    keys = {k_ for k_ in zip(np.floor(x / 1000).astype(int).tolist(), np.floor(y / 1000).astype(int).tolist())}
    blocks = sum(k_ in _SHIFTS for k_ in keys); moved = sum(_SHIFTS.get(k_, (0.0, 0.0)) != (0.0, 0.0) for k_ in keys)
    hm = chm_.measure(g, x + W["x0"], y + W["y0"], np.maximum(0.25 * h * wide, 1.5), dxy)
    none = ~np.isfinite(hm)
    ok = ~none & (hm >= chm_.MIN_TREE)
    h0 = h.copy()
    h = h.copy(); cls = cls.copy()
    h[ok] = np.clip(hm[ok], 0.3 * h_mean[ok], hmax[ok])
    cls[ok] = tree_sizes.class_of_height(h[ok], h_mean[ok])
    capped = ok & (hm > hmax)
    print(f"measured heights (IGN): {int(ok.sum())} trees from the data (mean {h0[ok].mean() if ok.any() else 0:.1f} "
          f"-> {h[ok].mean() if ok.any() else 0:.1f} m, {int(capped.sum())} at the cap of their species), "
          f"{int((~none & ~ok).sum())} where it sees no tree and {int(none.sum())} without data (heights of TREE_SIZES); "
          f"data moved onto the photo in {moved} of {blocks} blocks")
    return h, cls


def sized_trees(P, sp, h_mean, far, cells):
    """TREE_SIZES for the scattered trees: (height, form, keep). The class (tree_sizes.CLASSES) is drawn from the
    shares shifted by the stand and the cover around; a lone canopy patch of the photo gets the height that gives its
    width; the class decides the form; then no trunk within SPACING x the crown radius of a taller tree."""
    n = len(P)
    order = list(SPECIES)
    x, y = P[:, 0], P[:, 1]
    rng = np.random.default_rng(23)
    cover = canopy_cover(x, y)
    stand = stand_noise("_age", x, y, scale=220.0)
    river = [q[:, :2].astype(float) for q in RIVERSIDE if len(q)]
    if river and n:                                  # riverside trees have water: mature stands
        stand = np.where(cKDTree(np.vstack(river)).query(P[:, :2])[0] < 1e-6, 0.7 + 0.3 * stand, stand)
    cls = tree_sizes.draw_classes(rng, n, SIZES["shares"], stand, cover, np.isin(sp, tree_sizes.PLANTED))
    scrub = set(cells.get("_scrub", []))
    cap_of = {s_: (1.4 * SPECIES[s_][3] if s_ in scrub else tree_sizes.hmax_of(s_, SPECIES[s_][3], biomes.HMAX))
              for s_ in set(sp.tolist())}
    hmax = np.array([cap_of[s_] for s_ in sp]) if n else np.zeros(0)
    h = tree_sizes.heights(rng, cls, h_mean, hmax)
    h = np.minimum(h * np.where(far, 1.15, 1.0), hmax)       # far trees a little taller, as before
    sid = np.array([order.index(s_) for s_ in sp], int)
    asp = aspect_table(cells, order)
    # lone patches of the photo: one tree as wide as the patch (the class follows from the height)
    lone = np.zeros(n, bool)
    if LONE and n:
        L = np.vstack(LONE)
        d, i = cKDTree(L[:, :2]).query(P[:, :2])
        lone = d < 1e-6
        if lone.any():
            wide = asp[sid[lone], FORMS.index("open")]
            hl = L[i[lone], 2] / np.maximum(wide, 0.3) * rng.uniform(0.9, 1.1, int(lone.sum()))
            hl = np.clip(hl, 0.5 * h_mean[lone], hmax[lone])
            h[lone] = hl
            cls[lone] = tree_sizes.class_of_height(hl, h_mean[lone])
    if heights_grid() is not None:
        h, cls = measured_heights(x, y, h, cls, h_mean, hmax, asp[sid, FORMS.index("open")])
    forest = rng.random(n) < smoothstep((cover - 0.25) / 0.35)
    form = tree_sizes.forms(cls, forest & ~lone, FORMS)
    for s_ in set(sp.tolist()):                      # forms the species does not have in the atlas: open
        missing = [i for i, name in enumerate(FORMS) if name not in cells["_forms"].get(s_, {})]
        form[(sp == s_) & np.isin(form, missing)] = FORMS.index("open")
    radius = 0.5 * h * asp[sid, form] if n else np.zeros(0)
    keep = tree_sizes.spacing(x, y, h, radius, cls == 0, SIZES["spacing"])
    # log: classes per species, tallest, lone trees, what the spacing removed
    names = tree_sizes.NAMES
    print(f"sizes: {n} scattered trees, {int(lone.sum())} lone ones from the photo, "
          f"{int((~keep).sum())} removed by the spacing by crown ({SIZES['spacing']:.2f} x radius)")
    for s_ in sorted(set(sp[keep].tolist()), key=lambda s_: -int((sp[keep] == s_).sum())):
        m_ = keep & (sp == s_)
        cnt = ", ".join(f"{names[k]} {int((cls[m_] == k).sum())}" for k in range(len(names)))
        print(f"  {s_}: {int(m_.sum())} ({cnt}); tallest {h[m_].max():.1f} m (mean {SPECIES[s_][3]:.1f}, "
              f"cap {cap_of[s_]:.1f})")
    return h, form, keep


def main():
    print(vegetation_source())
    found = use_crops()                              # before the atlas: it adds the species of the crops
    add_row_species()
    sample = load_dem()
    P, z = place(sample)
    L_et, L_cl, L_road, L_roof = (None, None, None, None)
    if LUSH is not None and LUSH["edge"] > 0:         # leafy road sides: trees from 2.5 m of the asphalt, and clumps
        L_et, L_cl, L_road, L_roof = lush_points(sample)
        if len(L_et):
            P = np.vstack([P, np.column_stack([L_et, np.ones(len(L_et))])])
            z = np.concatenate([z, sample(L_et[:, 0], L_et[:, 1])])
    elif LUSH is not None:
        L_road = lush_roads()[1]
    rng = np.random.default_rng(5)
    sp = species_for(P[:, 0], P[:, 1], z, rng, sample)
    add_riverside_species(sp)
    n_crop = 0
    if found:
        P, z, sp, n_crop = plant_crops(found, P, z, sp, sample)
    i_crop = np.arange(len(P) - n_crop, len(P))
    plant_palms(P[:len(P) - n_crop, 0], P[:len(P) - n_crop, 1], z[:len(P) - n_crop], sp[:len(P) - n_crop])
    cells = build_atlas()                            # after the palms: it only has them if some were planted
    print("atlas entries:", {k: len(v) for k, v in cells.items() if not k.startswith("_")})
    Hp, Hs = hedge_points(rng)
    Rp, Rs, Rh = row_points(rng)
    import roundabouts
    Ip = roundabouts.island_points(rng, [np.array(s["pts"]) for s in NET["strokes"]])
    if len(Ip) and "matorral" in SPECIES:            # bushes and some small tree on the roundabout islands
        Rp = np.vstack([Rp, np.column_stack([Ip, np.ones(len(Ip))])])
        small = [s_ for s_ in ("encina", "enebro") if s_ in SPECIES]
        Rs = np.concatenate([Rs, np.array(["matorral" if rng.random() < 0.8 or not small else small[0]
                                           for _ in range(len(Ip))], object)])
        Rh = np.concatenate([Rh, np.full(len(Ip), 0.5)])
        print(f"roundabout islands: {len(Ip)} bushes")
    if len(Rp):
        print(f"tree lines: {len(Rp)}")
    n_hedge, n_scatter = len(Hp), len(P) - n_crop
    Hh = np.concatenate([np.where(Hs == "matorral", 1.0, 0.45), Rh])        # height factor of what was added
    Hp, Hs = np.vstack([Hp, Rp]), np.concatenate([Hs, Rs])
    if len(Hp):
        P = np.vstack([P, Hp]); z = np.concatenate([z, sample(Hp[:, 0], Hp[:, 1])]); sp = np.concatenate([sp, Hs])
        print(f"fence scrub and tree lines: {len(Hp)}")
    order = list(SPECIES)
    keep = np.zeros(0, bool)
    sp_id = np.array([order.index(s) for s in sp])
    base_h = np.array([SPECIES[s][3] for s in sp])
    far = P[:, 2] < 0.5
    height = base_h * rng.uniform(0.7, 1.25, len(P)) * np.where(far, 1.15, 1.0)
    if n_crop:                                    # an orchard is of one age and pruned: the crop's height, little variation
        height[i_crop] = np.array([crops.TREES[s]["h"] for s in sp[i_crop]]) * rng.uniform(0.85, 1.15, n_crop)
    if len(Hp):                                   # small scrub trees young; tree lines with their height
        height[-len(Hp):] = base_h[-len(Hp):] * Hh * rng.uniform(0.85, 1.15, len(Hp))
        # the scrub has leaves down to the ground and its sprite is very wide (~2.6 x height): half the width must not
        # reach the asphalt (0.4 m margin); closer to the carriageway, lower bushes, and out the ones that do not fit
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
        print(f"scrub: {int((low & (h_add < 0.5)).sum())} bushes too close to the asphalt removed, "
              f"{int((low & (cap < base_h[-len(Hp):] * 1.15)).sum())} lowered")
        P, z, sp, sp_id, height = P[keep], z[keep], sp[keep], sp_id[keep], height[keep]
    # forms: the scattered trees by the canopy around them (and lower or taller with the form), the small trees of the
    # fence scrub young, the rest (orchards, tree lines) open
    form = np.full(len(P), FORMS.index("open"))
    if n_hedge:
        small = np.zeros(len(keep), bool)            # the indices are those from before the scrub was removed
        small[n_scatter + n_crop:n_scatter + n_crop + n_hedge] = True
        small = small[keep]
        for s_ in order:
            if "young" in cells["_forms"][s_]:
                form[small & (sp == s_)] = FORMS.index("young")
    if SIZES is None:
        form[:n_scatter] = assign_tree_forms(P[:n_scatter, 0], P[:n_scatter, 1], sp[:n_scatter], cells["_forms"])
        for s_ in order:
            for i, f_ in enumerate(FORMS):
                m_ = (sp[:n_scatter] == s_) & (form[:n_scatter] == i)
                if m_.any():
                    height[:n_scatter][m_] *= cells["_forms"][s_].get(f_, 1.0)
    else:                                         # size classes, their forms, and the spacing by crown
        h_s, f_s, keep_s = sized_trees(P[:n_scatter], sp[:n_scatter], base_h[:n_scatter], far[:n_scatter], cells)
        height[:n_scatter], form[:n_scatter] = h_s, f_s
        k_ = np.concatenate([keep_s, np.ones(len(P) - n_scatter, bool)])
        P, z, sp, sp_id, height, form = P[k_], z[k_], sp[k_], sp_id[k_], height[k_], form[k_]
        n_scatter = int(keep_s.sum())
    # leafy edges: the clumps at the end, with their own yaw (along the road); lush 1 = clump, 2 = edge tree
    ex = dict(fyaw=np.full(len(P), np.nan), lush=np.zeros(len(P), np.int8), cand=np.zeros(len(P), bool))
    ex["cand"][:n_scatter] = True                    # scattered trees: their crowns keep clear of the road
    if L_et is not None and len(L_et) and n_scatter:
        ex["lush"][:n_scatter][cKDTree(L_et).query(P[:n_scatter, :2])[0] < 1e-6] = 2
    if L_cl is not None and len(L_cl["xy"]):
        k_ = len(L_cl["xy"])
        P = np.vstack([P, np.column_stack([L_cl["xy"], np.ones(k_)])]); z = np.concatenate([z, L_cl["z"]])
        sp = np.concatenate([sp, L_cl["sp"]]); sp_id = np.concatenate([sp_id, [order.index(s_) for s_ in L_cl["sp"]]])
        height = np.concatenate([height, L_cl["h"]]); form = np.concatenate([form, np.full(k_, FORMS.index("open"))])
        ex = dict(fyaw=np.concatenate([ex["fyaw"], L_cl["yaw"]]), lush=np.concatenate([ex["lush"], np.ones(k_, np.int8)]),
                  cand=np.concatenate([ex["cand"], np.ones(k_, bool)]))
    used = {FORMS[i]: int((form == i).sum()) for i in range(len(FORMS))}
    print("forms:", ", ".join(f"{k} {v}" for k, v in used.items() if v))
    import water
    mid = water.mid_river(P[:, 0], P[:, 1])          # wide rivers: only near the banks
    if mid.any():
        print(f"rivers: {int(mid.sum())} trees farther than {water.TREE_MARGIN:.0f} m from a bank removed")
        P, z, sp, sp_id, height, form = P[~mid], z[~mid], sp[~mid], sp_id[~mid], height[~mid], form[~mid]
        ex = {k_: v_[~mid] for k_, v_ in ex.items()}
    import powerlines                                # no trees at the supports nor under the high voltage lines
    keep = powerlines.tree_mask(P[:, 0], P[:, 1], np.isin(sp, list(crops.TREES)), sample)
    P, z, sp, sp_id, height, form = P[keep], z[keep], sp[keep], sp_id[keep], height[keep], form[keep]
    ex = {k_: v_[keep] for k_, v_ in ex.items()}
    yaw = rng.uniform(0, np.pi, len(P))
    var = rng.integers(0, 1 << 30, len(P))
    var, tone = assign_tones(P, z, sample, sp_id, form, var, order, cells, np.random.default_rng(23))
    extra = {}
    if LUSH is not None:                             # no leaf within the clearance of the road below LUSH["over"]
        clear_, n_ = L_road.near(P[:, 0], P[:, 1]) if len(P) else (np.zeros(0), np.zeros((0, 2)))
        yaw = np.where(clear_ < lush.FACING_NEAR, lush.facing(n_, rng), yaw)
        yaw = np.where(np.isfinite(ex["fyaw"]), ex["fyaw"], yaw)
        height, yaw, k_ = fit_crowns(P, sp_id, form, var, height, yaw, cells, L_road, ex["cand"], ex["lush"] != 1)
        P, z, sp, sp_id, height, form, yaw, var, tone = (a_[k_] for a_ in (P, z, sp, sp_id, height, form, yaw, var, tone))
        ex = {k2: v_[k_] for k2, v_ in ex.items()}
        extra = dict(lush=ex["lush"])
        top = np.array([any(c[5] is not None for c in cells[s_]) for s_ in order])[sp_id] if len(P) else np.zeros(0)
        print(f"vegetation: {len(P)} sprites, ~{int(16 * len(P) + 4 * top.sum())} vertices "
              f"({int((ex['lush'] == 1).sum())} edge clumps, {int((ex['lush'] == 2).sum())} edge trees)")
    np.savez_compressed(OUT / "instances.npz", x=P[:, 0], y=P[:, 1], z=z, h=height, yaw=yaw, sp=sp_id, var=var,
                        near=P[:, 2].astype(bool), species=np.array(order), form=form, tone=tone, **extra)
    # branch tunnel: crowns over the road where the wood closes, each from a tree planted at the edge
    roof(L_roof, cells, sample, dict(P=P[:, :2], z=z, h=height, sp=np.array(order)[sp_id] if len(P) else
                                     np.zeros(0, str), form=form))
    if TREE_SHADOW:
        asp = np.array([[np.mean([c[2] for c in cells[s_] if c[8] == f_] or [c[2] for c in cells[s_]])
                         for f_ in FORMS] for s_ in order])[sp_id, form]
        bake_shadows(P[:, 0], P[:, 1], height * asp * 0.5 * float(TREE_SHADOW.get("size", 0.8)))
    else:                                          # no shadow: the terrain returns to its clean copy, if there is one
        for f0 in (_M.BUILD / "tex").glob("blk_*_d0.dds"):
            f0.replace(f0.with_name(f0.name.replace("_d0.dds", "_d.dds")))
    from collections import Counter
    print(f"trees: {len(P)} (near {int(P[:, 2].sum())}, far {int((~P[:, 2].astype(bool)).sum())})",
          dict(Counter(sp)))
    species_map(P, sp, _M.OUT / "trees_map.png", f"{len(P)} trees")


def vegetation_source() -> str:
    if CUSTOM:
        return "custom vegetation: tree_weights() of config.py (TREE_BIOME and TREE_ZONES are ignored)"
    zs = biomes.zones(_M.C)
    how = ("TREE_BIOME" if getattr(_M.C, "TREE_BIOME", None) else
           "no TREE_BIOME: proposed for the place, and 0.3.0 has new biomes; set TREE_BIOME to keep one")
    return (f"biome {BIOME} ({how}), season {getattr(_M.C, 'SEASON', 'autumn')}"
            + (f", {len(zs)} zone(s): " + ", ".join(z_.get("name") or z_["species"] for z_ in zs) if zs else ""))


def species_map(P, sp, path, title):
    """Map of the trees coloured by species (and the zones of TREE_ZONES, dashed)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 10), dpi=110)
    cols = biomes.tree_colors(_M.C, SPECIES) or {s_: plt.get_cmap("tab10")(i) for i, s_ in enumerate(SPECIES)}
    cols = dict(cols, **{s_: biomes.SPECIES[s_]["color"] for s_ in SPECIES
                         if s_ not in cols and s_ in biomes.SPECIES and (s_ in crops.TREES or s_ in riverside.names(_PLACE))})
    for s_, c in cols.items():
        m = sp == s_
        ax.scatter(P[m, 0], P[m, 1], s=0.05, color=c, label=s_)
    for s in NET["strokes"]:
        p = np.array(s["pts"]); ax.plot(p[:, 0], p[:, 1], color="black", lw=0.6)
    if crops.active(_M.C):                                    # parcels
        for q in crops.map_layout()[0]:
            ax.plot(*np.vstack([q.poly, q.poly[:1]]).T, color="#b06a00" if q.zone is None else "red", lw=0.5)
    if not CUSTOM:
        for z_ in biomes.zones(_M.C):
            q = np.array(list(z_["poly"]) + [z_["poly"][0]], float)
            ax.plot(q[:, 0] - WIN["x0"], q[:, 1] - WIN["y0"], "--", color="red", lw=0.8)
    ax.set_xlim(0, WIN["w"]); ax.set_ylim(0, WIN["h"]); ax.set_aspect("equal"); ax.legend(markerscale=60)
    ax.set_title(title)
    fig.savefig(path); plt.close(fig)


PREVIEW_PX = 125                 # px per km block in the preview (8 m): ~16 times fewer points than the build


def preview():
    """Placement and species only: nothing is written in build/ (out/trees_preview.png)."""
    import time
    t0 = time.time()
    print(vegetation_source())
    if not _M.OSM.exists():
        raise SystemExit(f"no {_M.OSM.name} in {_M.OSM.parent}: run tools/fetch_osm.py --map {_M.MAP_ID} (GUI: Download OSM)")
    found = use_crops()
    sample = load_dem()
    P, z = place(sample, m=PREVIEW_PX)
    sp = species_for(P[:, 0], P[:, 1], z, np.random.default_rng(5), sample)
    add_riverside_species(sp)
    n_crop = 0
    if found:
        P, z, sp, n_crop = plant_crops(found, P, z, sp, sample)
    m = len(P) - n_crop
    plant_palms(P[:m, 0], P[:m, 1], z[:m], sp[:m])
    from collections import Counter
    n = Counter(sp.tolist())
    print(f"trees: {len(P)}", ", ".join(f"{k} {v} ({100 * v / max(len(P), 1):.0f}%)" for k, v in n.most_common()))
    _M.OUT.mkdir(parents=True, exist_ok=True)
    species_map(P, sp, _M.OUT / "trees_preview.png", f"{len(P)} trees (preview) - " + (
        "tree_weights()" if CUSTOM else f"biome {BIOME}, {getattr(_M.C, 'SEASON', 'autumn')}"))
    print(f"out/trees_preview.png written ({time.time() - t0:.0f} s); without fence scrub, tree lines and roundabouts")


if __name__ == "__main__":
    import sys
    preview() if "--preview" in sys.argv else main()
