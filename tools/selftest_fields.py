"""Checks field_crops.py on an invented field and road (no map, no build): the cut of the terrain meshes by crop and the
sections of GrassFX. A few seconds."""
from __future__ import annotations

import json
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
    # a parcel without a crop: the named one wins over it, and so do another use of the land and the vines of the photo
    wood = sq(60, 200, 100, 300)
    g = F.Fields([crops.Parcel("maiz", sq(210, 50, 300, 350)), crops.Parcel("cereal", sq(20, 50, 390, 350), named=False)], road,
                 [crops.Parcel(None, wood)], lambda x, y: np.asarray(y) < 100)
    at = lambda x, y: g.crop_at(np.array([float(x)]), np.array([float(y)]))[0]
    cereal, maiz = list(F.CATALOG).index("cereal"), list(F.CATALOG).index("maiz")
    assert [at(250, 150), at(250, 80), at(150, 150), at(150, 80), at(80, 250)] == [maiz, maiz, cereal, -1, -1]

    assert f.split(terrain(9), lambda X, Z: (X + 5000, -Z))[0][0] is None                # far from the fields: untouched

    # which crop a parcel without one gets
    ring = [dict(lon=a, lat=b) for a, b in sq(0, 0, 9, 9)]
    el = lambda i, **tags: dict(type="way", id=i, tags=tags, geometry=ring)
    assert tuple(F.CATALOG) == crops.FIELDS
    with tempfile.TemporaryDirectory() as t:
        o = Path(t) / "osm.json"
        def got(cfg, *els, zones=()):
            o.write_text(json.dumps(dict(elements=els)), encoding="utf-8")
            ps, others = F.parcels(dict(FIELD_CROPS=cfg, CROP_ZONES=list(zones)), o, SimpleNamespace(transform=lambda a, b: (a, b)), dict(x0=0, y0=0))
            return [(p.osm_id, p.crop) for p in ps], [p.osm_id for p in others]
        bare, sun, vine = el(1, landuse="farmland"), el(2, landuse="farmland", crop="sunflower"), el(3, landuse="vineyard")
        veg = el(4, landuse="farmland", crop="potato")                                   # names a crop that is not ours: left alone
        assert got("auto", bare, vine, veg) == ([(1, "cereal")], [3])
        assert got("auto", bare, sun) == ([(2, "girasol"), (1, "girasol")], [])
        assert got(dict(unknown="maiz"), bare, sun) == ([(2, "girasol"), (1, "maiz")], [])
        assert got(dict(unknown="none"), bare, sun) == ([(2, "girasol")], [])
        assert got(None, bare, sun) == ([], [])
        lav = el(5, landuse="farmland", crop="lavender")
        assert got("auto", bare, lav) == ([(5, "lavanda"), (1, "cereal")], [])                # one field of lavender does not fill the map
        hand = [dict(crop="lavanda", poly=[(0, 0), (9, 0), (9, 9)]), dict(crop="olivo", poly=[(0, 0), (9, 0), (9, 9)])]
        assert got(None, bare, zones=hand) == ([(None, "lavanda")], [None])
        assert got("auto", bare, zones=hand) == ([(None, "lavanda"), (1, "cereal")], [None])

    # the zones drawn by hand win over a named parcel of OSM, and no orchard nor vines grow in the ones of a field crop
    z = lambda c, *b: crops.Parcel(c, sq(*b), zone=dict(crop=c))
    g = F.Fields([z("lavanda", 220, 50, 260, 350), crops.Parcel("maiz", sq(210, 50, 330, 350))], road, [z("olivo", 280, 50, 300, 350)])
    at = lambda x: g.crop_at(np.array([float(x)]), np.array([150.0]))[0]
    assert [at(240), at(270), at(290)] == [list(F.CATALOG).index("lavanda"), maiz, -1]
    ps = crops.parcels(dict(CROP_ZONES=[dict(crop="lavanda", poly=sq(0, 0, 9, 9).tolist()), dict(crop="olivo", poly=sq(20, 0, 29, 9).tolist())]), None, None,
                       dict(x0=0, y0=0), None)
    assert [p.crop for p in ps] == ["none", "olivo"] and crops.in_field_zone(ps, np.array([5, 25]), np.array([5, 5])).tolist() == [True, False]

    sys.modules["mapcfg"] = SimpleNamespace(C=SimpleNamespace(SEASON="summer"))
    with tempfile.TemporaryDirectory() as t:
        assert F.extension(Path(t), ["svz_terrain_0_0"]) is None
        head, s = F.extension(Path(t), ["svz_terrain_0_0", "svz_terrain_0_0_cereal", "svz_terrain_0_1_cereal", "svz_terrain_0_0_girasol"])
        assert (Path(t) / F.TEXTURE_FILE).exists()
    assert "MATERIALS = svz_terrain_0_0_cereal, svz_terrain_0_1_cereal\nMAP = A\n" in s and "MATERIALS = svz_terrain_0_0_girasol\nMAP = B\n" in s
    assert "CENTER" not in s and s.count("[GRASS_FX_ADJUSTMENT_...]") == 2 
    assert "CONFIGURATION_B" in s and "CONFIGURATION_C" not in s and "GROUP_1_CHANCE" in s and "GROUP_2" not in s     # no gaps
    print("field crops: OK")


if __name__ == "__main__":
    main()
