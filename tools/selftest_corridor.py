"""Checks corridor.py (distance, cut, trimming of meshes) and how build_track.py groups rivers and shares the atlases, with an
invented road and no build (a few seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_corridor.py
"""
import sys
import tempfile
from pathlib import Path

if "--map" not in sys.argv:
    sys.argv += ["--map", "testbed"]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
from scipy.spatial import cKDTree

import corridor as cor


def main():
    # a road along y = 500 from x = 0 to 10 km
    road = np.column_stack([np.arange(0, 10001.0, 5.0), np.full(2001, 500.0)])
    cor._TREE = cKDTree(road); cor._BLOCK.clear()
    assert cor.block_dist(3, 0) == 0 and cor.block_dist(3, 1) == 500 and cor.block_dist(3, -1) == 500 and cor.block_dist(3, 4) == 3500
    assert abs(cor.block_dist(11, 1) - np.hypot(1000, 500)) < 1e-6

    # where the cut is
    hz, cfg = dict(km=15), dict(detail=500.0, mid=1500.0)
    f = cor.cut_distance
    assert f(None, hz) is None and f(cfg, None) is None and f(dict(cfg, cut=False), hz) is None
    assert f(cfg, hz) == 1500 and f(dict(cfg, cut=None), hz) == 1500 and f(dict(cfg, cut=4000.0), hz) == 4000
    assert f(dict(cfg, cut=100.0), hz) == 700                                  # never closer than the trees of the road
    assert f(cfg, hz, buildings=3000.0) == 3100 and f(cfg, hz, trees_far=2000.0) == 2050 and f(dict(cfg, wall=1800.0), hz) == 1850

    # nothing is cut without CUT; with it, the blocks from there on
    P = np.array([(x, y, 0.0) for y in np.arange(0, 6001.0, 100.0) for x in (3000.0, 3100.0)])
    n = len(P) // 2
    T = np.array([t for i in range(n - 1) for t in ((2 * i, 2 * i + 1, 2 * i + 2), (2 * i + 1, 2 * i + 3, 2 * i + 2))])
    cor.CUT = None
    assert cor.kept(3, 40) and cor.on_ground(P[:, 0], P[:, 1]).all() and cor.trim(P, P[:, :2], T)[0] is P
    cor.CUT = 1500.0
    assert cor.kept(3, 1) and not cor.kept(3, 2) and cor.kept(3, -1) and not cor.kept(3, -2)
    assert bool(cor.on_ground(3050.0, 1990.0)) and not cor.on_ground(3050.0, 1990.0, 15.0) and not cor.on_ground(3050.0, 2010.0)
    p, u, t = cor.trim(P, P[:, :2], T)
    assert p[:, 1].max() == 2000 and len(t) == 40 and t.max() == len(p) - 1 and np.array_equal(p[:, :2], u)
    assert cor.trim(P + [0, 9000.0, 0], P[:, :2], T) is None
    # every point closer than the cut is on a kept block (the wall, the trees and the houses rely on it)
    q = np.random.default_rng(1).uniform((-3000, -3000), (13000, 5000), (4000, 2))
    near = cor.dist(q[:, 0], q[:, 1]) < cor.CUT - 5
    assert near.any() and cor.on_ground(q[near, 0], q[near, 1]).all()

    # the wall at the edge: closed (each end is shared by two segments), and always 20 m inside the ground
    cor._TREE = cKDTree(np.vstack([road[:801], np.column_stack([np.full(801, 4000.0), np.arange(500, 4501.0, 5.0)])])); cor._BLOCK.clear()
    for ext in ((-1000.0, -1000.0, 11000.0, 7000.0), (-4000.0, -4000.0, 11000.0, 9000.0)):     # cut by the window, and not
        seg = np.array(cor.outline(ext, 20.0))
        ends, times = np.unique(seg.reshape(-1, 2), axis=0, return_counts=True)
        assert len(seg) > 12 and (times == 2).all(), times
        q = np.concatenate([seg[:, 0] + (seg[:, 1] - seg[:, 0]) * f for f in np.linspace(0, 1, 11)])
        assert cor.on_ground(q[:, 0], q[:, 1], 19.0).all()
        assert q.min(0)[0] >= ext[0] + 20 and q.min(0)[1] >= ext[1] + 20 and q.max(0)[0] <= ext[2] - 20 and q.max(0)[1] <= ext[3] - 20
    m = seg.mean(1)                                                         # the middle of each side: exactly 20 m from the edge
    assert not cor.on_ground(m[:, 0], m[:, 1], 21.0).any()
    cor.CUT = None
    assert len(cor.outline((0.0, 0.0, 9000.0, 9000.0), 20.0)) == 4

    # rivers: the same triangles in fewer meshes, the lakes as they were
    import build_track as B
    parts = [("WATER_lake_0_0", P, P[:, :2], T)]
    for i in range(12):
        parts.append((f"WATER_river_{i}_0", P[:8] * [1, 1, 0] + [i * 90.0, 0, i], P[:8, :2], T[:6]))
    got = B.join_rivers(parts)
    area = lambda ps: sorted(tuple(np.round(np.asarray(a)[k].mean(0), 3)) for _, a, _, tt in ps for k in np.asarray(tt))
    assert got[0][0] == "WATER_lake_0_0" and len(got) < len(parts) - 6 and area(got) == area(parts)

    # atlases: one copy, in a KN5 of their own; every mesh once
    k = B.kn5.Kn5(version=6)
    k.textures = [B.kn5.Texture("atlas.dds", b"x" * int(B.SHARED_TEX)), B.kn5.Texture("small.dds", b"y" * 10)]
    for tex in ("atlas.dds", "small.dds"):
        m = B.kn5.Material("m_" + tex)
        m.textures = [("txDiffuse", 0, tex)]
        k.materials.append(m)
    k.root = B.kn5.Node("root")
    tri = np.array([(0, 0, 0), (10, 0, 0), (0, 0, 10)], float)
    for i, x in enumerate((-9000.0, 0.0, 9000.0)):
        for mat in (0, 1):
            k.root.children.append(B.kn5.make_mesh(f"mesh_{i}_{mat}", tri + [x, 0, 0], tri[:, [0, 2]], np.array([[0, 2, 1]]), mat))
    keep = B.WIN["w"], B.OX, B.BUILD
    with tempfile.TemporaryDirectory() as d:
        try:
            B.WIN["w"], B.OX, B.BUILD = 27000.0, 13500.0, Path(d)
            files = [B.kn5.read(Path(d) / f) for f in B.write_sectors(k)]
        finally:
            B.WIN["w"], B.OX, B.BUILD = keep
    names = [sorted(n.name for n in f.root.walk() if n.cls == 2) for f in files]
    assert names == [["mesh_0_1"], ["mesh_1_1"], ["mesh_2_1"], ["mesh_0_0", "mesh_1_0", "mesh_2_0"]], names
    assert [[t.name for t in f.textures] for f in files] == [["small.dds"]] * 3 + [["atlas.dds"]]
    print("selftest_corridor: OK")


if __name__ == "__main__":
    main()
