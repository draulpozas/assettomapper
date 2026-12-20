"""Heights of the DEM for the whole build: the smoothed ones of the roads, and the rugged ones of the rocky hillsides.

smoothed() is what everything was built on before: the DEM without its noise. It also rounds the cliffs, so away from the
roads (NEAR m from the asphalt on, whole at FAR m) Rugged gives the heights as downloaded back to the steep ground (DEG
degrees, measured before smoothing) and adds bumps to the bare rock of rocks.py (BUMP m, up to REACH m from a road). The
roads, their junctions, walls and structures only read the smoothed one, so they are the same with and without it.
Config: ROCKS = dict(relief=True).
"""
from __future__ import annotations

import json

import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates
from scipy.spatial import cKDTree

import mapcfg as M

SMOOTH = 1.2                     # cells of the DEM
DEG = (30.0, 40.0)               # degrees: from the smoothed heights to the downloaded ones
NEAR, FAR = 12.0, 30.0           # m from the asphalt: nothing changes up to NEAR
WATER = (6.0, 20.0)              # the same, m from the shores
BUMP, BUMP_MAX = 1.0, 2.2        # m: typical and largest height of the bumps of the rock
REACH = (250.0, 350.0)           # m from a road where the bumps fade out
FINE_M, FINE_RES = 300.0, 5.0    # rock nearer than this to a road gets a mesh of FINE_RES m...
FINE_MAX = 0.15                  # ...while the terrain does not grow more than this
NOISE_N, NOISE_CELL = 512, 2.5   # the bumps repeat every 1280 m


def ramp(x, lo_hi):
    x = np.clip((np.asarray(x) - lo_hi[0]) / (lo_hi[1] - lo_hi[0]), 0, 1)
    return x * x * (3 - 2 * x)


def smoothed():
    return gaussian_filter(np.load(M.DEM_NPY), SMOOTH)


def meta():
    return json.loads(M.DEM_META.read_text(encoding="utf-8"))


def sampler(h, m=None):
    """Function (x, y) in local coordinates -> value of the grid h (one value per cell of the DEM)."""
    m = m or meta()

    def sample(lx, ly):
        x = np.asarray(lx) + M.WIN["x0"]; y = np.asarray(ly) + M.WIN["y0"]
        return map_coordinates(h, [(y - m["y0"]) / m["res"], (x - m["x0"]) / m["res"]], order=1, mode="nearest")
    return sample


def extent(m=None):
    # extent covered by the DEM: the pixel edges (meta x0/y0 are centres), not the centres; otherwise the
    # 250 m tiles (ceil/floor) stopped 750 m outside the window instead of 1 km (gap with the horizon)
    m = m or meta()
    r2 = m["res"] / 2
    return (m["x0"] - M.WIN["x0"] - r2, m["y0"] - M.WIN["y0"] - r2,
            m["x0"] - M.WIN["x0"] + (m["shape"][1] - 1) * m["res"] + r2,
            m["y0"] - M.WIN["y0"] + (m["shape"][0] - 1) * m["res"] + r2)


class Rugged:
    """Function (x, y) -> height of the hillside. xy, hw: points of the roads and their half-widths; mask: rocks.Mask;
    shore: cKDTree of the shores or None; raw, m: the DEM and its data (None: those of the map)."""

    def __init__(self, sample, xy, hw, mask, shore=None, raw=None, m=None):
        import rocks
        m = m or meta()
        raw = (np.load(M.DEM_NPY) if raw is None else raw).astype(np.float32)
        gy, gx = np.gradient(raw, m["res"])
        steep = ramp(np.degrees(np.arctan(np.hypot(gx, gy))), DEG).astype(np.float32)
        del gx, gy
        self.sample, self.raw, self.steep = sample, sampler(raw, m), sampler(gaussian_filter(steep, 0.8), m)
        self.tree, self.hw, self.mask, self.shore = cKDTree(xy), hw, mask, shore
        # ledges and gullies: wide bumps and narrower ones over them
        n = 0.8 * rocks._noise(NOISE_N, 3.2, 31, 1.6, 25.0) + 0.6 * rocks._noise(NOISE_N, 1.8, 32)
        self.noise = np.clip(n * BUMP, -BUMP_MAX, BUMP_MAX).astype(np.float32)

    def away(self, x, y):
        """(0 next to the roads and the water, 1 from FAR m on; distance to the asphalt, up to REACH)."""
        P = np.column_stack([np.ravel(x), np.ravel(y)])
        d, j = self.tree.query(P, distance_upper_bound=REACH[1] + 20)
        d = np.where(np.isfinite(d), d - self.hw[np.minimum(j, len(self.hw) - 1)], 1e4)
        w = ramp(d, (NEAR, FAR))
        if self.shore is not None:
            w = w * ramp(self.shore.query(P, distance_upper_bound=WATER[1] + 1)[0], WATER)
        return w.reshape(np.shape(x)), d.reshape(np.shape(x))

    def __call__(self, x, y):
        z = self.sample(x, y)
        w, d = self.away(x, y)
        if not (w > 0).any():
            return z
        z = z + w * self.steep(x, y) * (self.raw(x, y) - z)
        r = np.maximum(self.mask.rock_at(x, y), self.mask.face_at(x, y)) * w * (1 - ramp(d, REACH))
        if (r > 0).any():
            q = [np.asarray(y) / NOISE_CELL, np.asarray(x) / NOISE_CELL]
            z = z + r * map_coordinates(self.noise, q, order=1, mode="grid-wrap")
        return z

    def fine(self, tiles):
        """Which 250 m tiles get the fine mesh: [(tx, ty, res)] -> {(tx, ty)}; those with rock near a road, the nearest
        first, while the vertices do not grow more than FINE_MAX."""
        def verts(res):
            return (int(250 / res) + 1) ** 2
        room = FINE_MAX * sum(verts(r) for _, _, r in tiles)
        c = np.arange(12.5, 250, 25.0)
        gx, gy = (a.ravel() for a in np.meshgrid(c, c))
        cand = []
        for tx, ty, res in tiles:
            if res <= FINE_RES:
                continue
            x, y = tx + gx, ty + gy
            r = np.maximum(self.mask.rock_at(x, y), self.mask.face_at(x, y)) > 0.5
            if r.mean() < 0.05:
                continue
            d = self.tree.query(np.column_stack([x[r], y[r]]), distance_upper_bound=FINE_M)[0].min()
            if np.isfinite(d):
                cand.append((d, tx, ty, res))
        out = set()
        for d, tx, ty, res in sorted(cand):
            room -= verts(FINE_RES) - verts(res)
            if room < 0:
                break
            out.add((tx, ty))
        return out
