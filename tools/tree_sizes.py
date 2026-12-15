"""Tree sizes (config TREE_SIZES): size classes per species, the form that goes with each class, spacing by crown and
the lone trees seen in the photo. No mapcfg here: tools/selftest_sizes.py checks it with invented trees.

A tree's class (young, adult, large, huge) is drawn first, from the shares of TREE_SIZES shifted by the stand
(mature patches and young ones, `stand` 0..1); its height is a fraction of the species' mean height within the
class' range, capped by the species' hmax; the class decides the form of the sprite (young, open / forest, old).
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

# name, height range (fraction of the mean height of the species), default share, form ("" = open or forest)
CLASSES = (("young", 0.30, 0.70, 0.25, "young"),
           ("adult", 0.80, 1.15, 0.45, ""),
           ("large", 1.20, 1.60, 0.23, ""),
           ("huge", 1.60, 2.10, 0.07, "old"))
NAMES = tuple(c[0] for c in CLASSES)
SPACING = 0.6                   # no other trunk within this fraction of the crown radius of a taller tree
SOLO = (20.0, 300.0)            # m²: area of a lone canopy patch of the photo that becomes one tree
SOLO_COVER = 0.3                # cover around the patch (ring of SOLO_RING m) below which it stands alone
SOLO_RING = 8.0
# species whose stands are usually planted (one age): in a dense stand most trees take the stand's class
PLANTED = ("pino", "pinonero", "resinero", "silvestre", "pino_negro", "carrasco", "eucalipto", "chopo",
           "chopo_lombardo")


def settings(cfg_value) -> dict | None:
    """TREE_SIZES of the config -> dict(shares, spacing), or None for the old random heights."""
    if cfg_value is None:
        return None
    v = dict(cfg_value or {})
    shares = np.array([float(v.get(n, c[3])) for n, c in zip(NAMES, CLASSES)])
    if shares.sum() <= 0:
        raise SystemExit("TREE_SIZES: the shares of young, adult, large and huge add up to 0")
    return dict(shares=shares / shares.sum(), spacing=float(v.get("spacing", SPACING)))


def hmax_of(species: str, h: float, table: dict) -> float:
    """Tallest tree of a species: the catalogue's hmax, or 2.1 times its mean height."""
    return float(table.get(species, 2.1 * h))


def draw_classes(rng, n, shares, stand, cover=None, planted=None):
    """Class index of n trees. stand (0..1, smooth over the map): low = young stands, high = mature ones; it moves
    the shares from young to large and huge. cover (0..1, optional): open trees (dehesa) are more often large.
    planted (bool array, optional): in a dense stand of a planted species most trees take the stand's own class."""
    s = np.clip(np.asarray(stand, float), 0, 1)
    k = 2 * s - 1                                   # -1 young stand .. +1 mature stand
    w = np.tile(shares, (n, 1))
    w[:, 0] *= np.exp(-0.9 * k)
    w[:, 2] *= np.exp(0.9 * k)
    w[:, 3] *= np.exp(1.4 * k)
    if cover is not None:                           # lone trees: few young, more large ones
        lone = np.clip(1 - np.asarray(cover, float) / 0.4, 0, 1)
        w[:, 0] *= 1 - 0.6 * lone
        w[:, 2] *= 1 + 0.8 * lone
        w[:, 3] *= 1 + 1.0 * lone
    w /= w.sum(1, keepdims=True)
    c = (rng.random(n)[:, None] > np.cumsum(w, 1)).sum(1)
    c = np.minimum(c, len(CLASSES) - 1)
    if planted is not None and cover is not None:   # plantation: one age, the stand's
        even = np.asarray(planted, bool) & (np.asarray(cover, float) > 0.5) & (rng.random(n) < 0.7)
        own = np.where(s > 0.75, 2, np.where(s < 0.3, 0, 1))
        c = np.where(even, own, c)
    return c


def heights(rng, cls, h_mean, h_max):
    """Height of each tree: a fraction of its species' mean height within the range of its class, capped by hmax
    (with a little spread below the cap, so that the tallest ones are not all equal)."""
    lo = np.array([c[1] for c in CLASSES])[cls]
    hi = np.array([c[2] for c in CLASSES])[cls]
    h = h_mean * (lo + (hi - lo) * rng.random(len(cls)))
    cap = h_max * rng.uniform(0.9, 1.0, len(cls))
    return np.minimum(h, cap)


def class_of_height(h, h_mean):
    """Class index of a height (for measured heights: the class follows the height, not the other way round)."""
    r = np.asarray(h, float) / np.asarray(h_mean, float)
    edges = [(CLASSES[i][2] + CLASSES[i + 1][1]) / 2 for i in range(len(CLASSES) - 1)]
    return np.searchsorted(edges, r)


def forms(cls, forest, form_names):
    """Form index (in form_names) of each tree from its class; adult and large ones forest or open (bool forest)."""
    f = np.where(forest, form_names.index("forest"), form_names.index("open"))
    for i, c in enumerate(CLASSES):
        if c[4]:
            f = np.where(cls == i, form_names.index(c[4]), f)
    return f


def spacing(x, y, h, radius, small, frac=SPACING):
    """Keep mask: from the tallest down, no trunk within frac x the crown radius of a taller kept tree. The small
    ones (young) fit under a crown and are never removed, nor do they remove others."""
    n = len(x)
    keep = np.ones(n, bool)
    if n == 0:
        return keep
    big = ~np.asarray(small, bool)
    idx = np.flatnonzero(big)
    if len(idx) == 0:
        return keep
    xy = np.column_stack([x[idx], y[idx]])
    order = np.argsort(-h[idx], kind="stable")
    tree = cKDTree(xy)
    near = tree.query_ball_point(xy, r=frac * radius[idx])
    hh = h[idx]
    alive = np.ones(len(idx), bool)
    for a in order:
        if not alive[a]:
            continue
        for b in near[a]:
            if b != a and alive[b] and (hh[b] < hh[a] or (hh[b] == hh[a] and b > a)):
                alive[b] = False
    keep[idx] = alive
    return keep


def lone_patches(cov, px, ok=None):
    """Lone canopy patches of a cover image (0..1, row 0 = north, px m per pixel): label image of the patches that
    become one tree each (0 = none), their centres (row, col) and the diameter of a circle of the same area, in m.
    ok (bool image, optional): where a tree may stand."""
    mask = cov > 0.5
    lab, n = ndimage.label(mask)
    if n == 0:
        return np.zeros_like(lab), np.zeros((0, 2)), np.zeros(0)
    idx = np.arange(1, n + 1)
    area = ndimage.sum(mask, lab, idx) * px * px
    ring = max(1, int(round(SOLO_RING / px)))
    grown = ndimage.grey_dilation(lab, size=(2 * ring + 1, 2 * ring + 1))
    around = (grown > 0) & ~mask                    # the ring of each patch (first label wins where two meet)
    with np.errstate(invalid="ignore", divide="ignore"):         # a patch with no ring (window edge): NaN -> 0
        ring_cov = ndimage.mean(cov, np.where(around, grown, 0), idx)
    ring_cov = np.nan_to_num(ring_cov)
    # two patches whose rings meet are not alone
    wide, _ = ndimage.label(ndimage.binary_dilation(mask, iterations=ring))
    group = ndimage.maximum(wide, lab, idx).astype(int)
    alone = np.bincount(group, minlength=wide.max() + 1)[group] == 1
    good = (area >= SOLO[0]) & (area <= SOLO[1]) & (ring_cov < SOLO_COVER) & alone
    cen = np.array(ndimage.center_of_mass(mask, lab, idx)).reshape(-1, 2)
    if ok is not None:
        r_, c_ = np.clip(np.round(cen).astype(int), 0, np.array(cov.shape) - 1).T
        good &= ok[r_, c_]
    keep_l = np.zeros(n + 1, int)
    keep_l[idx[good]] = np.arange(1, good.sum() + 1)
    return keep_l[lab], cen[good], 2 * np.sqrt(area[good] / np.pi)

