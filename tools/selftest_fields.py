"""Checks field_crops.py on an invented field and road (no map, no build): the cut of the terrain meshes by crop and the
sections of GrassFX. A few seconds."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np

import crops
import field_crops as F
import kn5
from meshutil import orient_up, strip_tris


def terrain(n=81, step=5.0):
    """A hilly 400 x 400 m mesh whose local coordinates are (X, -Z)."""
    g = np.arange(n) * step
    X, Y = np.meshgrid(g, g)
    H = 750 + 8 * np.sin(X / 40) * np.cos(Y / 55)
    pos = np.column_stack([X.ravel(), H.ravel(), -Y.ravel()])
    return kn5.make_mesh("1GRASS_terrain_0_0_0", pos, np.column_stack([X.ravel(), Y.ravel()]) / 1000, orient_up(pos, strip_tris(n, n)), 3)


def corners(nodes):
    """The triangles of the meshes as sorted rows: position and normal of their three corners."""
    rows = np.vstack([np.hstack([m.vertices[f][m.indices].reshape(-1, 9) for f in ("pos", "normal")]) for m in nodes])
    return rows[np.lexsort(rows.T)]


def main():
    road = np.column_stack([np.full(201, 200.0), np.arange(201) * 2.0])                # north-south, x = 200
    sq = lambda x0, y0, x1, y1: np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], float)
    hole = sq(240, 100, 280, 140)
    f = F.Fields([crops.Parcel("cereal", sq(150, 50, 390, 350), [hole]), crops.Parcel("girasol", sq(20, 50, 140, 350))], road)
    whole = terrain()
    parts = f.split(whole, lambda X, Z: (X, -Z))
    assert {c for c, _ in parts} == {None, "cereal", "girasol"}, parts
    assert np.array_equal(corners([whole]), corners([m for _, m in parts])), "triangles or normals changed"
    for c, m in parts:
        assert m.name.startswith("1GRASS_") and m.indices.max() == len(m.vertices) - 1
        if c:
            q = m.vertices["pos"][m.indices].reshape(-1, 3, 3).mean(1); x, y = q[:, 0], -q[:, 2]
            d = np.abs(x - 200)
            assert (d >= F.ROAD_MARGIN - 0.1).all() and (d <= F.REACH + 0.1).all(), c
            assert not crops.in_poly(hole, x, y).any() and ((y > 50) & (y < 350)).all(), c
    assert f.split(terrain(9), lambda X, Z: (X + 5000, -Z))[0][0] is None                # far from the fields: untouched

    sys.modules["mapcfg"] = SimpleNamespace(C=SimpleNamespace(SEASON="summer"))
    with tempfile.TemporaryDirectory() as t:
        assert F.extension(Path(t), ["svz_terrain_0_0"]) is None
        head, s = F.extension(Path(t), ["svz_terrain_0_0", "svz_terrain_0_0_cereal", "svz_terrain_0_1_cereal", "svz_terrain_0_0_girasol"])
        assert (Path(t) / F.TEXTURE_FILE).exists()
    assert "MATERIALS = svz_terrain_0_0_cereal, svz_terrain_0_1_cereal\nMAP = A\n" in s and "MATERIALS = svz_terrain_0_0_girasol\nMAP = C\n" in s
    assert "CENTER" not in s and s.count("[GRASS_FX_ADJUSTMENT_...]") == 2 and "CONFIGURATION_B" not in s
    print("field crops: OK")


if __name__ == "__main__":
    main()
