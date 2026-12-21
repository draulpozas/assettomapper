"""Bare earth as its own physics surface (KEY=DIRT in surfaces.ini): the terrain triangles that the orthophoto shows as soil.

AC takes the surface of a mesh from its name (1GRASS_*, 1DIRT_*): the terrain is one mesh per half-kilometre, so here the meshes
are cut by triangle, by the centre of each one, like field_crops.py does with the crops. Where the photo is brown or beige
(ploughed fields, stubble, tracks, bare slopes) the car feels earth, not grass.

terrain_tex.py saves with each block a picture of the earth and the rock it found (blk_<bx>_<by>_s.png, 512 px, two channels, row 0 =
north: 255 = all of it, smoothed over a few metres so that a spot of the photo does not flip the surface from one triangle to the next).
The triangles of earth and rock go to a material that is not in GRASS_MATERIALS: GrassFX decides where grass grows by the COLOUR of the
surface (green-ish, not too bright or dark; MASK_RED_THRESHOLD lets yellow and brown pass), not by the txMask of the terrain. A block with
no picture (an old build) stays grass. A triangle with a crop of field_crops.py stays grass: the crop wins.

The colour that counts as earth is harder than the one of the grain of the terrain (terrain_tex.py), and OSM vetoes the areas
that cannot be (VETO): on the orthophotos of real maps the soft colour made a third to a half of the terrain earth.

No mapcfg at import: terrain_tex.py and the tests use SIZE and THRESHOLD without an active map.
"""
from __future__ import annotations

import copy

import numpy as np
from PIL import Image

PX = 512                  # size of the picture of a block
THRESHOLD = 0.5           # share of earth (smoothed) from which a triangle is earth
ROCK_THRESHOLD = 0.5      # share of rock from which a triangle is left without grass
WET_SAMPLES = 5           # of the 7 points of a triangle in the water from which it has no grass
SMOOTH_M = 4.0            # m of blur of the earth before it is saved
NAME = ("1GRASS_", "1DIRT_")


def picture(soil, rock=None):
    """uint8 picture (PX x PX x 2: earth, rock) of a block, from their shares (PX x PX, 0..1)."""
    q = lambda a: np.clip(np.asarray(a) * 255 + 0.5, 0, 255).astype(np.uint8)
    return np.dstack([q(soil), q(np.zeros_like(soil) if rock is None else rock)])


# What OSM says is not bare earth, whatever the colour of the photo (dry grass and pale stubble look the same as soil from above)
VETO = dict(landuse=("meadow", "grass", "village_green", "recreation_ground", "forest", "residential", "commercial", "retail",
                     "industrial", "cemetery"),
            natural=("grassland", "heath", "wood", "scrub", "wetland"),
            leisure=("park", "garden", "golf_course", "pitch"))


def veto_polygons(osm_file, to_utm, win):
    """[(outer ring, [inner rings])] in local coordinates (m from the window's SW corner) of the areas of VETO."""
    import json
    import osm_areas
    o = np.array([win["x0"], win["y0"]], float)
    loc = lambda r: np.column_stack(to_utm.transform([p[0] for p in r], [p[1] for p in r])) - o
    out = []
    for e in json.loads(osm_file.read_text(encoding="utf-8"))["elements"]:
        t = e.get("tags", {})
        if not any(t.get(k) in v for k, v in VETO.items()):
            continue
        outer, inner = osm_areas.rings(e)
        holes = [loc(r) for r in inner if len(r) >= 4]
        out += [(loc(r), holes) for r in outer if len(r) >= 4]
    return out


def veto_mask(polys, GX, GY):
    """True where (GX, GY) (local m) is inside an area of veto_polygons."""
    from matplotlib.path import Path
    P = np.column_stack([GX.ravel(), GY.ravel()])
    lo, hi = P.min(0), P.max(0)
    hit = np.zeros(len(P), bool)
    for ring, holes in polys:
        if (ring.max(0) < lo).any() or (ring.min(0) > hi).any():
            continue
        k = np.flatnonzero(~hit & (P[:, 0] >= ring[:, 0].min()) & (P[:, 0] <= ring[:, 0].max())
                           & (P[:, 1] >= ring[:, 1].min()) & (P[:, 1] <= ring[:, 1].max()))
        if not len(k):
            continue
        ins = Path(ring).contains_points(P[k])
        for h in holes:
            ins &= ~Path(h).contains_points(P[k])
        hit[k[ins]] = True
    return hit.reshape(GX.shape)


def cut(node, flag, rename=None):
    """[(False, mesh), (True, mesh)] (only the ones that have triangles): the mesh cut by the flag of each triangle, the vertices
    and the normals of the whole mesh kept so that the light shows no seam. rename(name) gives the name of the flagged one."""
    tris = node.indices.reshape(-1, 3).astype(np.int64)
    out = []
    for d in (False, True):
        sel = flag == d
        if not sel.any():
            continue
        used, idx = np.unique(tris[sel], return_inverse=True)
        m = copy.copy(node)
        if d and rename:
            m.name = rename(node.name)
        m.vertices, m.indices = node.vertices[used], idx.reshape(-1).astype(np.uint16)
        out.append((d, m))
    return out


class NoGrass:
    """The terrain triangles with no grass (GrassFX, crops): where a vineyard or fresh water is. They are cut from the mesh
    and get a material of their own that is not in GRASS_MATERIALS. A triangle of vineyard goes if its centre or any corner is in
    one. A triangle of water goes if WET_SAMPLES of its 7 points (centre, corners, middle of the sides) are in the water: the
    grass overlaps the water a little at the bank, but it is not cut away over a whole triangle (up to 25 m) for a corner that
    touches it. vines, wet: functions (x, y) in local m -> bool array, or None."""
    def __init__(self, vines=None, wet=None):
        self.vines, self.wet = vines, wet
        self.area = self.total = 0.0

    def split(self, node, to_local):
        """[(is_bare, mesh)] like Dirt.split; to_local(X, Z) of the KN5 -> local (x, y)."""
        if self.vines is None and self.wet is None:
            return [(False, node)]
        tris = node.indices.reshape(-1, 3).astype(np.int64)
        x, y = to_local(node.vertices["pos"][:, 0].astype(float), node.vertices["pos"][:, 2].astype(float))
        tx, ty = x[tris], y[tris]
        n = len(tris)
        mid = lambda a, b: (a + b) / 2
        px = np.concatenate([tx.mean(1), tx[:, 0], tx[:, 1], tx[:, 2], mid(tx[:, 0], tx[:, 1]), mid(tx[:, 1], tx[:, 2]), mid(tx[:, 2], tx[:, 0])])
        py = np.concatenate([ty.mean(1), ty[:, 0], ty[:, 1], ty[:, 2], mid(ty[:, 0], ty[:, 1]), mid(ty[:, 1], ty[:, 2]), mid(ty[:, 2], ty[:, 0])])
        bad = np.zeros(n, bool)
        if self.vines is not None:
            bad |= np.asarray(self.vines(px[:4 * n], py[:4 * n]), bool).reshape(4, n).any(0)
        if self.wet is not None:
            bad |= np.asarray(self.wet(px, py), bool).reshape(7, n).sum(0) >= WET_SAMPLES
        area = np.abs((tx[:, 1] - tx[:, 0]) * (ty[:, 2] - ty[:, 0]) - (tx[:, 2] - tx[:, 0]) * (ty[:, 1] - ty[:, 0])) / 2
        self.total += float(area.sum()); self.area += float(area[bad].sum())
        if not bad.any():
            return [(False, node)]
        return cut(node, bad, lambda s: s + "_bare")

    def summary(self):
        return f"no grass (vineyards, water): {self.area / 1e4:.1f} ha of {self.total / 1e4:.0f} ha of terrain"


class Dirt:
    """The earth of the blocks of the active map (build/tex), and what split() found."""
    def __init__(self, tex_dir):
        self.tex = tex_dir
        self.area, self.stone, self.total = 0.0, 0.0, 0.0     # m2 of earth, of rock without grass and of terrain looked at
        self._cache = {}

    def block(self, bx, by):
        k = (bx, by)
        if k not in self._cache:
            f = self.tex / f"blk_{bx}_{by}_s.png"
            if not f.exists():
                self._cache[k] = None
            else:                                  # (earth, rock) rows x cols x 2; a picture of an old build has only the earth
                a = np.asarray(Image.open(f), np.float32) / 255
                self._cache[k] = a if a.ndim == 3 else np.dstack([a, np.zeros_like(a)])
        return self._cache[k]

    def split(self, node, to_local, bx, by):
        """[(kind, mesh)] with kind "grass", "rock" (no GrassFX grass: the rock of the photo) or "dirt" (no grass either, and the
        surface of the earth): the terrain mesh cut by the earth and the rock of its block. to_local(X, Z) of the KN5 ->
        local (x, y), as in field_crops.Fields.split."""
        pic = self.block(bx, by)
        if pic is None:
            return [("grass", node)]
        soil, rock = pic[..., 0], pic[..., 1]
        tris = node.indices.reshape(-1, 3).astype(np.int64)
        x, y = to_local(node.vertices["pos"][:, 0].astype(float), node.vertices["pos"][:, 2].astype(float))
        tx, ty = x[tris], y[tris]
        n = soil.shape[0]
        col = np.clip(((tx.mean(1) - bx * 1000.0) / 1000.0 * n).astype(int), 0, n - 1)
        row = np.clip((((by + 1) * 1000.0 - ty.mean(1)) / 1000.0 * n).astype(int), 0, n - 1)
        dirt = soil[row, col] >= THRESHOLD
        stone = ~dirt & (rock[row, col] >= ROCK_THRESHOLD)
        area = np.abs((tx[:, 1] - tx[:, 0]) * (ty[:, 2] - ty[:, 0]) - (tx[:, 2] - tx[:, 0]) * (ty[:, 1] - ty[:, 0])) / 2
        self.total += float(area.sum()); self.area += float(area[dirt].sum()); self.stone += float(area[stone].sum())
        if not (dirt | stone).any():
            return [("grass", node)]
        kind = np.where(dirt, 2, np.where(stone, 1, 0))
        out = []
        for c, name in enumerate(("grass", "rock", "dirt")):
            rename = (None, lambda s: s + "_rock", lambda s: s.replace(NAME[0], NAME[1], 1))[c]
            parts = cut(node, kind == c, rename)
            out += [(name, m) for flag, m in parts if flag]
        return out

    def summary(self):
        return (f"earth surface (DIRT, no grass): {self.area / 1e4:.1f} ha of {self.total / 1e4:.0f} ha of terrain "
                f"({100 * self.area / max(self.total, 1):.1f} %); rock without grass: {self.stone / 1e4:.1f} ha")
