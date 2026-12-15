"""Checks the solid trunks (trunks.py and tree_mesh.trunk_prisms).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_collision.py              # invented sprites and trees, no build
        .venv\\Scripts\\python.exe tools\\selftest_collision.py --map <id>   # the KN5 of a built map
Invented data: the trunk is measured on sprites drawn with a known one (or read from their JSON), each prism stands on
the trunk drawn on both planes of its tree, is closed and keeps clear of the asphalt, bushes, small and far trees have
none, moving the planes does not bring the crowns closer to the road, and without TREE_COLLISION the tree meshes do not change.
Built map: each prism stands on a tree (5 cm), is closed, is 1 m or more from the asphalt and fits in its mesh.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

if "--map" not in sys.argv:
    os.environ["ASSETTOMAPPER_MAP"] = "testbed"          # only for the imports: nothing of the map is read or written

import numpy as np
from PIL import Image, ImageDraw

import mapcfg as M
import tree_mesh
import trunks

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def components(pos, tris):
    """(12-vertex rings and faces of) each prism of a collision mesh."""
    for i in range(len(pos) // 12):
        m = (tris >= i * 12).all(1) & (tris < i * 12 + 12).all(1)
        yield pos[i * 12:i * 12 + 12], tris[m] - i * 12


def closed(p, t):
    """Every edge in exactly two faces, in opposite directions, and the faces looking outwards."""
    e = [(int(a), int(b)) for tri in t for a, b in zip(tri, np.roll(tri, -1))]
    pairs = set(e)
    c = p - p.mean(0)
    volume = sum(np.dot(c[a], np.cross(c[b], c[d])) for a, b, d in t) / 6
    return len(t) == 20 and len(pairs) == len(e) and all((b, a) in pairs for a, b in pairs) and volume > 0


# ------------------------------------------------------------------------------------------------ invented data
W_, H_ = 200, 400                  # sprite, px; its model is 10 m tall
PPM = H_ / 10.0


def draw(folder, name, trunk_x, lean=0.0, width=12, hide=False):
    """A sprite with a crown of leaves from 3 m up and a trunk at trunk_x px from the centre (+ lean px per px up)."""
    img = Image.new("RGBA", (W_, H_), (0, 0, 0, 0)); mask = Image.new("RGBA", (W_, H_), (255, 255, 255, 0))
    d, dm = ImageDraw.Draw(img), ImageDraw.Draw(mask)
    top = H_ - int(6 * PPM)
    x0 = W_ / 2 + trunk_x
    quad = [(x0 - width / 2, H_), (x0 + width / 2, H_), (x0 + width / 2 + lean * (H_ - top), top),
            (x0 - width / 2 + lean * (H_ - top), top)]
    d.polygon(quad, fill=(90, 70, 50, 255)); dm.polygon(quad, fill=(0, 0, 0, 255))
    crown = [0, 0, W_ - 1, H_ - int((0.2 if hide else 3) * PPM)]
    d.rectangle(crown, fill=(60, 120, 40, 255)); dm.rectangle(crown, fill=(255, 255, 255, 255))
    img.save(folder / f"{name}.png"); mask.save(folder / f"{name}_leaf.png")


def invented():
    tmp = Path(tempfile.mkdtemp(prefix="collision_"))
    spr, build = tmp / "sprites", tmp / "trees"
    spr.mkdir(); build.mkdir()
    info = [dict(name="t", height=10.0, width=5.0)]
    for model in ("tree", "proc_mata"):
        draw(spr, f"{model}_0_0", 14); draw(spr, f"{model}_0_90", -9, lean=0.03)
        (spr / f"{model}.json").write_text(json.dumps(info))
    draw(spr, "hidden_0_0", 0, hide=True)
    (spr / "hidden.json").write_text(json.dumps(info))

    print("1. the trunk of a sprite")
    t0, t90 = trunks.sprite_trunk(spr, info[0], "tree_0_0.png"), trunks.sprite_trunk(spr, info[0], "tree_0_90.png")
    x0, r0 = t0.at(0.1)
    check(abs(x0 * H_ - 14) <= 1 and abs(r0 * H_ - 6) <= 1, f"offset {x0 * H_:+.1f} px and radius {r0 * H_:.1f} px (14, 6)")
    d = (t90.at(0.3)[0] - t90.at(0.05)[0]) * H_
    check(abs(d - 0.03 * 0.25 * H_) <= 1, f"lean {d:.1f} px between 5 and 30 % of the height ({0.03 * 0.25 * H_:.1f})")
    check(trunks.sprite_trunk(spr, info[0], "hidden_0_0.png") is None, "a trunk hidden by the leaves is not measured")
    js = dict(info[0], trunk=dict(z=[0, 3], r=[0.2, 0.2], x=[0.5, 0.5], y=[-0.3, -0.3]))
    a, b = trunks.sprite_trunk(spr, js, "tree_0_0.png"), trunks.sprite_trunk(spr, js, "tree_0_90.png")
    check(np.allclose([a.at(0.1)[0], a.at(0.1)[1], b.at(0.1)[0]], [0.05, 0.02, -0.03]), "the JSON goes before the image")
    check(trunks.is_shrub("proc_mata", info[0]) and trunks.is_shrub("tree", dict(shrub=True))
          and not trunks.is_shrub("tree", info[0]), "bushes by model and by the JSON")

    # trees beside a road along y = 0, 6 m wide: (y of the tree, height, species, collides)
    kinds = [(8.0, 8.0, "oak", True), (12.9, 8.0, "oak", True), (13.5, 8.0, "oak", False), (4.05, 8.0, "oak", False),
             (8.0, 3.5, "oak", False), (8.0, 8.0, "bush", False), (-6.0, 5.0, "old", True), (-6.0, 12.0, "oak", True)]
    n = len(kinds)
    uv = [0.0, 0.0, 1.0, 1.0]
    entry = lambda model, src: [0, uv, W_ / H_, uv, W_ / H_, None, [0.5, 0.5]] + (
        [[model, 0, f"{model}_0_0.png", f"{model}_0_90.png"]] if src else [])
    (build / "atlas.json").write_text(json.dumps({
        "_vary": {"oak": dict(wh=0.15, mirror=True), "bush": dict(wh=0.0, mirror=False), "old": dict(wh=0.0, mirror=False)},
        "oak": [entry("tree", True)], "bush": [entry("proc_mata", True)], "old": [entry("tree", False)]}))
    rng = np.random.default_rng(3)
    x = 20.0 + 6.0 * np.arange(n)
    names = ["oak", "bush", "old"]
    var = rng.integers(0, 1 << 20, n)
    var[0] |= 1 << 20                                    # one of them mirrored
    np.savez(build / "instances.npz", x=x, y=np.array([k[0] for k in kinds]), z=np.zeros(n),
             h=np.array([k[1] for k in kinds]), yaw=rng.uniform(0, np.pi, n), sp=np.array([names.index(k[2]) for k in kinds]),
             var=var, near=np.ones(n, bool), species=np.array(names))
    tree_mesh.TREES = build
    L = lambda e, north: (e - 100.0, 100.0 - north)
    flat = lambda e, north: np.zeros(len(e))
    road = np.array([[(0, -3), (200, -3), (200, 3)], [(0, -3), (200, 3), (0, 3)]], float)

    print("2. prisms")
    P = tree_mesh.prepare(flat)
    before = list(tree_mesh.tree_groups(L, P=P))
    meshes, stats = tree_mesh.trunk_prisms(P, L, road, 10.0, spr)
    after = list(tree_mesh.tree_groups(L, P=P))
    pr = [c for _, pos, tris in meshes for c in components(pos, tris)]
    want = [i for i, k in enumerate(kinds) if k[3]]
    check(len(pr) == len(want) == stats["trunks"], f"{len(pr)} prisms (expected {len(want)}: near, 4 m or more, not a bush)")
    check(stats["too_close"] == 1 and stats["unmeasured"] == 1, f"{stats['too_close']} too close to the asphalt (1), "
          f"{stats['unmeasured']} without a measured trunk (1)")
    check(all(closed(p, t) for p, t in pr), "closed, 20 triangles, faces outwards")
    check(all(np.isclose(np.ptp(p[:, 1]), 2.5) and np.isclose(p[:, 1].min(), -0.3) for p, _ in pr), "2.5 m, 0.3 m buried")

    feet = {i: min(pr, key=lambda c: np.hypot(*(c[0][:6][:, [0, 2]].mean(0) - L(x[i], kinds[i][0])))) for i in want}
    err_at = [np.hypot(*(axis_at(feet[i][0], 0.0) - L(x[i], kinds[i][0]))) for i in want]
    check(max(err_at) < 0.01, f"the foot of each prism is on its tree ({max(err_at) * 100:.1f} cm)")
    q = np.concatenate([m[1] for m in after])
    quv = np.concatenate([m[2] for m in after])
    worst, drawn = 0.0, 0
    for i in want:
        if kinds[i][2] == "old":
            continue
        foot = np.array(L(x[i], kinds[i][0]))
        k = int(np.argmin([np.hypot(*(q[j:j + 2, [0, 2]].mean(0) - foot)) for j in range(0, len(q), 16)])) * 16
        for o, px in ((0, 14), (8, -9)):                 # plane A and plane B of this tree
            u0, u1 = quv[k + o, 0], quv[k + o + 1, 0]    # exchanged if the plane is mirrored
            c = ((W_ / 2 + px) / W_ - u0) / (u1 - u0)
            pt = q[k + o] + c * (q[k + o + 1] - q[k + o])
            worst = max(worst, float(np.hypot(*(pt[[0, 2]] - foot))))
        drawn += 1
    check(drawn and worst < 0.05, f"the trunk drawn on both planes is on the prism ({worst * 100:.1f} cm, {drawn} trees)")
    hw = 3.0
    clear = min(float((np.abs(100.0 - p[:, 2]) - hw).min()) for p, _ in pr)
    check(clear >= 1.0 - 1e-6, f"nearest prism at {clear:.2f} m of the asphalt")
    check(stats["error"] < 0.1, f"reported error between the two planes: {stats['error'] * 100:.1f} cm")

    print("3. without collision")
    plain = list(tree_mesh.tree_groups(L, flat))
    check(len(plain) == len(before) and all(np.array_equal(a[1], b[1]) and np.array_equal(a[2], b[2])
                                            for a, b in zip(plain, before)), "same tree meshes as before")
    moved = float(max(np.abs(a[1] - b[1]).max() for a, b in zip(after, before)))
    check(0 < moved < 1.0, f"with it, the planes of the colliding trees move at most {moved:.2f} m")
    meshes0, stats0 = tree_mesh.trunk_prisms(tree_mesh.prepare(flat), L, road, 0.0, spr)
    check(not meshes0 and stats0["trunks"] == 0, "TREE_COLLISION = 0: no prisms")

    print("4. an off-centre trunk beside the road")
    draw(spr, "tree_0_0", 60); draw(spr, "tree_0_90", -60)     # 1.5 m at the scale of the model
    trunks._measure.cache_clear()
    over, off_trunk, turned = 0.0, 0.0, 0
    half = W_ / H_ * 8.0 / 2                                     # half the width of the sprite on an 8 m tree
    angles = np.linspace(0, 2 * np.pi, 24, endpoint=False)
    for side in (1, -1):
        m = len(angles)
        np.savez(build / "instances.npz", x=20.0 + 6.0 * np.arange(m), y=np.full(m, side * 7.2), z=np.zeros(m),
                 h=np.full(m, 8.0), yaw=angles, sp=np.zeros(m, int), var=np.arange(m) % 2 << 20, near=np.ones(m, bool),
                 species=np.array(["oak"]))
        P = tree_mesh.prepare(flat)
        P["ws"][:] = 1.0
        flip0 = P["flip"].copy()
        tree_mesh.trunk_prisms(P, L, road, 10.0, spr)
        turned += int((P["flip"] != flip0).sum() + P["flipB"].sum())
        for pos, uv_ in ((g[1], g[2]) for g in tree_mesh.tree_groups(L, P=P)):
            for i in range(m):
                foot = np.array(L(20.0 + 6.0 * i, side * 7.2))
                k = int(np.argmin([np.hypot(*(pos[j:j + 2, [0, 2]].mean(0) - foot)) for j in range(0, len(pos), 16)])) * 16
                for o, px in ((0, 60), (8, -60)):
                    a, b = pos[k + o, [0, 2]], pos[k + o + 1, [0, 2]]
                    c = ((W_ / 2 + px) / W_ - uv_[k + o, 0]) / (uv_[k + o + 1, 0] - uv_[k + o, 0])
                    off_trunk = max(off_trunk, float(np.hypot(*(a + c * (b - a) - foot))))
                    reach_ = max(-side * (100.0 - q_[1]) + side * 7.2 for q_ in (a, b))       # towards the road
                    d_ = (b - a) / np.linalg.norm(b - a)
                    over = max(over, reach_ - half * abs(d_[1]))
    check(turned > 0 and over <= tree_mesh.COLL_TURN + 0.01,
          f"no plane reaches more than {over * 100:.0f} cm closer to the road than without its shift ({turned} mirrored)")
    check(off_trunk < 0.05, f"and the drawn trunk is still on the prism ({off_trunk * 100:.1f} cm)")


def axis_at(p, y):
    """Plan position of the axis of a prism at the height y."""
    a, b = p[:6].mean(0), p[6:].mean(0)
    return (a + (y - a[1]) / (b[1] - a[1]) * (b - a))[[0, 2]]


# ------------------------------------------------------------------------------------------------ built map
def built():
    import kn5
    files = [f for f in M.TRACK_BUILD.glob("*.kn5") if not f.name.startswith("svz_spawn_")]
    prisms, road, sizes = [], [], []
    for f in files:
        for nd in kn5.read(f).root.walk():
            if nd.cls != 2:
                continue
            if nd.name.startswith("1WALL_trees_"):
                pos = nd.vertices["pos"].astype(float)
                sizes.append(len(pos))
                check(not nd.renderable and nd.visible and not nd.cast_shadows, f"{nd.name}: physics only") \
                    if nd.renderable or not nd.visible or nd.cast_shadows else None
                prisms += list(components(pos, nd.indices.reshape(-1, 3).astype(int)))
            elif nd.name.startswith("1ROAD") and not nd.name.startswith("1ROAD_TUN"):
                road.append(nd.vertices["pos"].astype(float)[nd.indices.reshape(-1, 3).astype(int)][:, :, [0, 2]])
    check(bool(prisms), f"{len(prisms)} prisms, {20 * len(prisms)} triangles in {len(sizes)} meshes")
    if not prisms:
        return
    check(max(sizes) < 65535, f"largest mesh: {max(sizes)} vertices")
    check(all(closed(p, t) for p, t in prisms), "closed, 20 triangles, faces outwards")
    meta = M.C.WINDOW
    inst = np.load(M.BUILD / "trees" / "instances.npz", allow_pickle=True)
    from scipy.spatial import cKDTree
    trees = np.column_stack([inst["x"] - meta["w"] / 2, meta["h"] / 2 - inst["y"]])        # KN5 X, Z
    feet = np.array([axis_at(p, p[:, 1].min() + 0.3) for p, _ in prisms])
    d, i = cKDTree(trees).query(feet)
    check(d.max() <= 0.05 and len(set(i.tolist())) == len(i), f"each one on its own tree (worst {d.max() * 100:.1f} cm)")
    h = inst["h"][i]
    check(h.min() >= 4.0, f"smallest tree with a trunk: {h.min():.1f} m")
    verts = np.concatenate([p for p, _ in prisms])[:, [0, 2]]
    clear = tree_mesh.plan_distance(verts, np.concatenate(road), 1.5)
    check(clear.min() >= 1.0 - 0.02, f"nearest prism to the asphalt: {clear.min():.2f} m" if np.isfinite(clear.min())
          else "no prism within 1.5 m of the asphalt")


if __name__ == "__main__":
    built() if "--map" in sys.argv else invented()
    print("ALL OK" if not bad else f"{bad} FAILED")
    raise SystemExit(1 if bad else 0)
