"""The trunk of each tree sprite, for the collision prisms (tree_mesh.trunk_prisms).

sprite_trunk() is the only place that knows where the data comes from: the JSON of the sprite if it has it, otherwise the
image itself (trunk = what is opaque and not leaf in the *_leaf.png mask). Every length is a fraction of the height of
the sprite, so a tree of height h and width factor ws scales them by h (heights) and h * ws (across).

Optional fields of a variant in assets/sprites/<model>.json:
  "trunk": {"z": [...], "r": [...], "x": [...], "y": [...]}   m at the model's scale: heights above the foot, radius,
                  and centre of the trunk from the centre of the framing (x: across view 0, y: across view 90)
  "shrub": true   no collision (bushes, edge thickets)
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import numpy as np
from PIL import Image

# models without a trunk to hit; a sprite can also say it itself with "shrub": true in its JSON
SHRUBS = {"proc_mata", "searsia_burchellii", "shrub_02"}

STEP = 0.004              # sampling of the trunk, in fractions of the height
FOOT = 0.012              # below, the rendered foot is a rounded tip: not measured
TRACK_TOP = 0.6           # never follow the trunk above this fraction
MIN_TOP = 0.07            # a trunk hidden below this height is not measured
R_RANGE = (0.002, 0.08)   # plausible trunk radius, as a fraction of the height


class Trunk(NamedTuple):
    z: np.ndarray         # heights above the foot
    x: np.ndarray         # centre of the trunk from the centre of the view, + towards image right
    r: np.ndarray         # radius

    def at(self, z):
        """(offset, radius) at the heights z, clamped to what was measured."""
        return np.interp(z, self.z, self.x), np.interp(z, self.z, self.r)


def is_shrub(model: str, info: dict) -> bool:
    return model in SHRUBS or bool(info.get("shrub"))


@lru_cache(maxsize=None)
def _measure(path: Path):
    """Trunk drawn in a sprite, from the bottom up to where it branches or the leaves hide it; None if it is not seen."""
    if not path.exists():
        return None
    a = np.asarray(Image.open(path).convert("RGBA")).astype(np.float32)[..., 3] / 255
    ys, xs = np.where(a > 0.05)                       # the same crop as trees._load_sprite: the quad is this box
    if not len(xs):
        return None
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    wood = a > 0.5
    mask = path.with_name(path.stem + "_leaf.png")
    if mask.exists():
        m = np.asarray(Image.open(mask).convert("RGBA")).astype(np.float32) / 255
        if m.shape[:2] == a.shape:
            wood &= m[..., 0] * m[..., 3] + (1 - m[..., 3]) < 0.5
    wood = wood[y0:y1, x0:x1]
    H, W = wood.shape
    zs, cs, ws = [], [], []
    prev = None
    lost = 0
    for z in np.arange(FOOT, TRACK_TOP, STEP):
        row = H - 1 - int(z * H)
        idx = np.flatnonzero(wood[row])
        runs = np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1) if len(idx) else []
        runs = [(float(q[0] + q[-1] + 1) / 2, float(len(q))) for q in runs]
        if prev is None:
            # the foot: the widest run near the middle of the sprite
            near = [q for q in runs if abs(q[0] - W / 2) < 0.2 * H]
            best = max(near, key=lambda q: q[1]) if near else None
        else:
            near = [q for q in runs if abs(q[0] - prev[0]) < max(prev[1], 0.015 * H)]
            best = min(near, key=lambda q: abs(q[0] - prev[0])) if near else None
        if best is not None and len(ws) >= 8 and best[1] > 1.6 * np.median(ws[-12:]):
            best = None                                # branching, or a clump of leaves in front
        if best is None:
            lost += 1
            if lost > 3 and zs:
                break
            continue
        lost = 0
        prev = best
        zs.append(z); cs.append(best[0]); ws.append(best[1])
    if not zs or zs[-1] < MIN_TOP or len(zs) < 0.6 * (zs[-1] - FOOT) / STEP:
        return None
    r = np.array(ws) / 2 / H
    if not R_RANGE[0] <= np.median(r[:40]) <= R_RANGE[1]:
        return None
    k = np.ones(5) / 5                                 # steady values: the bark has ragged edges
    smooth = lambda v: np.convolve(np.pad(v, 2, mode="edge"), k, mode="valid")
    return Trunk(np.array(zs), smooth((np.array(cs) - W / 2) / H), smooth(r))


def sprite_trunk(sprites: Path, info: dict, view_file: str):
    """Trunk of one view of a sprite (`info`: its variant in <model>.json, `view_file`: the PNG of the view), or None
    if neither the JSON nor the image says where it is."""
    t = info.get("trunk")
    if t:
        H = float(info["height"])
        axis = t["y"] if view_file.endswith("_90.png") else t["x"]
        return Trunk(np.array(t["z"], float) / H, np.array(axis, float) / H, np.array(t["r"], float) / H)
    return _measure(Path(sprites) / view_file)
