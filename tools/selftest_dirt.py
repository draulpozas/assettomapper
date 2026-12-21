"""Checks dirt.py on an invented terrain mesh and block picture (no map, no build): the cut of the terrain by earth,
the names of the meshes and that nothing is lost. A few seconds."""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import dirt
import kn5
from meshutil import orient_up, strip_tris
from selftest_fields import corners, terrain


def main():
    whole = terrain()                                           # 400 x 400 m in the block (0, 0), local (x, y) = (X, -Z)
    to_local = lambda X, Z: (X, -Z)
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        d = dirt.Dirt(t)
        assert d.split(whole, to_local, 0, 0) == [("grass", whole)], "a block with no picture must stay grass"
        n = dirt.PX
        soil = np.zeros((n, n)); soil[:, : n * 3 // 10] = 1.0   # earth in the west: x < 300 m of the 1000 m block
        soil[:, : 5] = 0.0
        stone = np.zeros((n, n)); stone[n // 2:, n * 3 // 10 : n * 38 // 100] = 1.0     # rock: x 300 to 380 m, the south half of the block (where the mesh is)
        Image.fromarray(dirt.picture(soil, stone)).save(t / "blk_0_0_s.png")
        d = dirt.Dirt(t)
        parts = d.split(whole, to_local, 0, 0)
        names = {k: m.name for k, m in parts}
        assert names == {"grass": whole.name, "rock": whole.name + "_rock", "dirt": whole.name.replace("1GRASS_", "1DIRT_", 1)}, names
        assert names["dirt"].startswith("1DIRT_terrain_0_0_0")
        assert all(m.indices.max() == len(m.vertices) - 1 and len(m.indices) % 3 == 0 for _, m in parts)
        assert np.allclose(corners([m for _, m in parts]), corners([whole])), "triangles lost or changed"
        # the earth is the west part (x < 300 m of 400): all the triangles of the dirt mesh are there
        dm = dict(parts)["dirt"]
        X, _ = to_local(dm.vertices["pos"][:, 0].astype(float), dm.vertices["pos"][:, 2].astype(float))
        assert X.max() <= 300 + 10 and X.min() < 50
        assert 0.6 < d.area / d.total < 0.8, d.area / d.total       # 300 of 400 m, minus the 5 columns of the border
        assert 0.15 < d.stone / d.total < 0.25, d.stone / d.total    # 80 m of 400
        none = np.zeros((n, n)); Image.fromarray(dirt.picture(none)).save(t / "blk_1_0_s.png")
        assert d.split(whole, to_local, 1, 0) == [("grass", whole)]
        with tempfile.TemporaryDirectory() as t2:                                                  # a picture of an old build: earth only
            Image.fromarray(dirt.picture(soil)[..., 0]).save(Path(t2) / "blk_0_0_s.png")
            assert {k for k, _ in dirt.Dirt(Path(t2)).split(whole, to_local, 0, 0)} == {"grass", "dirt"}
    # the veto of OSM: inside the outline, not in its hole
    ring = np.array([(100, 100), (300, 100), (300, 300), (100, 300), (100, 100)], float)
    hole = np.array([(180, 180), (220, 180), (220, 220), (180, 220), (180, 180)], float)
    gx, gy = np.meshgrid(np.array([50.0, 150.0, 200.0, 250.0]), np.array([150.0, 200.0]))
    got = dirt.veto_mask([(ring, [hole])], gx, gy)
    assert got.tolist() == [[False, True, True, True], [False, True, False, True]], got        # (200, 200) is in the hole
    # no grass in a vineyard or in water: triangles with the centre or a corner in it, cut with the vertices of the whole mesh
    whole2 = terrain()
    vines = lambda x, y: (x > 100) & (x < 140) & (y > 100) & (y < 140)
    wet = lambda x, y: np.hypot(x - 300, y - 300) < 30
    ng = dirt.NoGrass(vines=vines, wet=wet)
    parts2 = ng.split(whole2, to_local)
    assert {b_ for b_, _ in parts2} == {False, True} and [m.name for b_, m in parts2 if b_] == [whole2.name + "_bare"]
    assert np.allclose(corners([m for _, m in parts2]), corners([whole2])), "triangles lost or changed"
    bare = next(m for b_, m in parts2 if b_)
    bx_, by_ = to_local(bare.vertices["pos"][:, 0].astype(float), bare.vertices["pos"][:, 2].astype(float))
    assert ((bx_ > 90) & (bx_ < 150) & (by_ > 90) & (by_ < 150) | (np.hypot(bx_ - 300, by_ - 300) < 45)).all(), "bare triangles far from both"
    assert 0.01 < ng.area / ng.total < 0.12, ng.area / ng.total
    # a bank: water on x < 200 m. A triangle that only touches it with a corner keeps its grass, the ones in it do not
    ng2 = dirt.NoGrass(wet=lambda x, y: x < 200)
    bare2 = dict(ng2.split(terrain(), to_local))
    gx_, _ = to_local(bare2[False].vertices["pos"][:, 0].astype(float), bare2[False].vertices["pos"][:, 2].astype(float))
    wx_, _ = to_local(bare2[True].vertices["pos"][:, 0].astype(float), bare2[True].vertices["pos"][:, 2].astype(float))
    assert wx_.max() <= 200 + 5 + 1e-6 and gx_.min() >= 200 - 5 - 1e-6 and ng2.area / ng2.total < 0.52, (wx_.max(), gx_.min())
    assert dirt.NoGrass().split(whole2, to_local) == [(False, whole2)]
    print("selftest_dirt: OK -", d.summary())


if __name__ == "__main__":
    main()
