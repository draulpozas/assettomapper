"""Procedural trees for the species that Poly Haven does not have (CC0 by construction: everything comes from this code).

Usage:  .venv\\Scripts\\python.exe tools\\proc_trees.py [species ...] [--variants 3] [--forms open,old] [--no-render]
           ... --quick: only a small view 0 of each variant, in assets/procedural/<species>/quick (while making a model)
Generates assets/procedural/<species>/v<k>.npz (trunk and branches, leaf cards), leaf.png and bark.png, builds
assets/procedural/<species>.blend in Blender (tools/blender_proc_trees.py) and renders its sprites into assets/sprites
(tools/blender_sprites.py) like the Poly Haven models: in TREE_SPECIES they are used by name (e.g. "proc_chopo").

Species with "forms" (tools/tree_grow.py): the crown is made of masses of foliage with gaps, and each species comes out in
several forms: open (alone), forest (tall clean trunk), edge (leaves down to the ground), young and old. Their leaves and
barks are photos (assets/foliage, tools/fetch_assets.py --foliage); the needles are drawn. The sprite's JSON says the
form, the trunk and the profile of each variant (see finish_sprites()). assets/ can be a copy: nothing else is written.

The other species: broadleaves by space colonisation (Runions et al. 2007) inside the crown envelope of each species (spindle, ellipsoid,
dome), with tropism, radii by the pipe model and leaf cards at the tips. Conifers (larch): straight trunk with whorls
of hanging branches, up to the conical envelope.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy.spatial import cKDTree

import tree_grow

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "procedural"
FOLIAGE = ROOT / "assets" / "foliage"
SPRITES = ROOT / "assets" / "sprites"
RENDER_H, SPRITE_H = 1024, 640                  # px: the sprites are rendered at the first height and kept at the second
_SETTINGS = ROOT / "settings.json"              # "blender": Blender 4.2 executable (see settings.example.json)
BLENDER = (json.loads(_SETTINGS.read_text(encoding="utf-8")) if _SETTINGS.exists() else {}).get(
    "blender", r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe")

# height H (m) ±dh, crown base hb (fraction of H), crown radius R (fraction of H), envelope, attraction points,
# step s (m), upward tropism, trunk lean, trunk radius at the base (m), leaf cards: side (m), number per tip,
# leaf (shape, RGB colour, variation), bark (colour, cracks)
SPECIES = {
    "proc_chopo_lombardo": dict(  # Populus nigra 'Italica': narrow column, almost vertical branches
        H=24, dh=4, hb=0.06, R=0.13, env="spindle", npts=4500, s=0.4, up=0.3, lean=0.02, r0=0.32,
        leaf=dict(size=0.9, per=9, depth=3, shape="deltoid", rgb=(0.36, 0.52, 0.16), var=0.10),
        bark=dict(rgb=(0.48, 0.45, 0.38), crack=0.55)),
    "proc_chopo": dict(           # plantation Populus x canadensis: clean bole, tall oval crown
        H=22, dh=4, hb=0.35, R=0.26, env="ellipsoid", npts=2400, s=0.7, up=0.25, lean=0.03, r0=0.30,
        leaf=dict(size=0.8, per=4, shape="deltoid", rgb=(0.38, 0.54, 0.17), var=0.10),
        bark=dict(rgb=(0.55, 0.53, 0.48), crack=0.45)),
    "proc_encina": dict(          # Quercus ilex (holm oak): crown wider than tall, in masses with gaps, thick dark trunk
        leaf=dict(photo=("LeafSet001", "2K"), rgb=(0.345, 0.385, 0.215), var=0.16, n=64, length=0.17),
        bark=dict(photo="Bark001/Bark001_1K-JPG_Color.jpg", rgb=(0.36, 0.335, 0.30)),
        common=dict(env="dome", gnarl=0.35, lean=0.06, size=0.42, flat=0.72, s=0.3, up=0.12),
        forms=dict(
            open=dict(H=8.5, dh=0.8, hb=0.17, R=0.62, masses=13, mass_r=0.40, lead=0.40, r0=0.30, angle=32, cards=26000),
            forest=dict(H=11, dh=1, hb=0.30, R=0.34, masses=14, mass_r=0.40, lead=0.7, r0=0.17, angle=50, cards=17000,
                        env="oval", stems=2, spread=0.09),
            edge=dict(H=7.5, dh=0.8, hb=0.10, R=0.52, masses=22, mass_r=0.40, low=0.33, lead=0.6, r0=0.18, stems=2,
                      spread=0.10, angle=35, cards=26000),
            young=dict(H=3.6, dh=0.4, hb=0.12, R=0.34, masses=16, mass_r=0.45, low=0.2, lead=0.75, r0=0.05, stems=3,
                       spread=0.12, angle=50, s=0.16, size=0.25, cards=9000, env="oval"),
            old=dict(H=13, dh=0.8, hb=0.20, R=0.68, masses=15, mass_r=0.33, flat=0.62, lead=0.30, r0=0.58, angle=28,
                     gnarl=0.6, s=0.4, cards=42000, size=0.45, clumps=8))),
    "proc_pino_silvestre": dict(  # Pinus sylvestris (Scots pine): straight, bare, orange in the upper half, small crown
        leaf=dict(needles=0.15, rgb=(0.43, 0.49, 0.29), var=0.18, shoots=7, n=330),
        bark=dict(photo="pine_bark/pine_bark_diff_1k.jpg", rgb=(0.34, 0.27, 0.22)),
        bark_top=dict(photo="japanese_zelkova_bark/japanese_zelkova_bark_diff_1k.jpg", rgb=(0.66, 0.37, 0.18),
                      z=(0.30, 0.50)),                     # fractions of H: where the orange bark starts and rules
        common=dict(env="oval", gnarl=0.20, lean=0.012, size=0.38, flat=0.36, s=0.32, up=0.10, sprig=True, leafy=2, lead=0.96,
                    clumps=10, clump_r=0.32, fill=1.3),
        forms=dict(
            open=dict(H=18, dh=1.5, hb=0.36, R=0.22, masses=26, mass_r=0.34, r0=0.21, angle=14, cards=12000, stubs=8),
            forest=dict(H=28, dh=2, hb=0.66, R=0.115, masses=19, mass_r=0.40, r0=0.21, angle=20, cards=9000, stubs=16),
            edge=dict(H=16, dh=1.5, hb=0.02, R=0.23, masses=44, mass_r=0.34, r0=0.18, angle=8, cards=21000, env="dome"),
            young=dict(H=7, dh=0.8, hb=0.05, R=0.25, masses=50, mass_r=0.30, env="cone", r0=0.07, angle=28, s=0.2,
                       size=0.26, cards=9000, lean=0.02, clumps=5, clump_r=0.4, flat=0.45),
            old=dict(H=30, dh=2, hb=0.54, R=0.225, masses=20, mass_r=0.34, env="flat", r0=0.37, angle=16, gnarl=0.45,
                     lead=0.86, lean=0.03, cards=20000, stubs=14, flat=0.32))),
    "proc_haya": dict(            # Fagus sylvatica (beech): smooth grey bole, wide oval crown
        H=22, dh=4, hb=0.28, R=0.36, env="ellipsoid", npts=3000, s=0.65, up=0.18, lean=0.03, r0=0.36,
        leaf=dict(size=0.8, per=5, shape="oval_big", rgb=(0.33, 0.48, 0.15), var=0.10),
        bark=dict(rgb=(0.58, 0.58, 0.55), crack=0.1)),
    "proc_castano": dict(         # Castanea sativa (chestnut): thick trunk, round and broad crown
        H=16, dh=3, hb=0.22, R=0.48, env="ellipsoid", npts=3000, s=0.55, up=0.10, lean=0.05, r0=0.48,
        leaf=dict(size=0.8, per=5, shape="lanceolate_big", rgb=(0.30, 0.45, 0.13), var=0.10),
        bark=dict(rgb=(0.36, 0.30, 0.24), crack=0.85)),
    "proc_olivo": dict(           # Olea europaea (olive): twisted trunk that opens low, irregular silver-grey crown
        H=5.5, dh=1.2, hb=0.30, R=0.68, env="dome", npts=1800, s=0.28, up=0.02, lean=0.25, r0=0.28,
        leaf=dict(size=0.5, per=6, shape="lanceolate", rgb=(0.42, 0.46, 0.34), var=0.07),
        bark=dict(rgb=(0.40, 0.38, 0.34), crack=0.9), gnarl=0.5),
    "proc_melojo": dict(          # Quercus pyrenaica (Pyrenean oak): irregular, somewhat sparse crown, lobed leaf
        H=12, dh=3, hb=0.25, R=0.42, env="ellipsoid", npts=2000, s=0.5, up=0.12, lean=0.08, r0=0.30,
        leaf=dict(size=0.7, per=4, shape="lobed", rgb=(0.32, 0.44, 0.16), var=0.12),
        bark=dict(rgb=(0.36, 0.34, 0.30), crack=0.8)),
    "proc_fresno": dict(          # Fraxinus angustifolia (ash): light oval crown, compound leaf
        H=14, dh=3, hb=0.30, R=0.40, env="ellipsoid", npts=2000, s=0.55, up=0.15, lean=0.04, r0=0.28,
        leaf=dict(size=0.75, per=4, shape="pinnate", rgb=(0.34, 0.50, 0.15), var=0.10),
        bark=dict(rgb=(0.50, 0.48, 0.44), crack=0.5)),
    "proc_mata": dict(            # scrub (broom, rockrose, kermes oak, box): low, dense and rounded bush
        H=1.8, dh=0.6, hb=0.04, R=0.75, env="dome", npts=1400, s=0.14, up=0.15, lean=0.05, r0=0.05,
        leaf=dict(size=0.35, per=6, shape="oval", rgb=(0.28, 0.34, 0.16), var=0.12),
        bark=dict(rgb=(0.32, 0.28, 0.24), crack=0.5)),
    "proc_alerce": dict(          # Larix decidua (larch): narrow cone, whorls of hanging branches, sparse foliage
        H=24, dh=4, hb=0.14, R=0.20, env="whorl", s=0.4, lean=0.01, r0=0.30,
        leaf=dict(size=0.75, per=3, depth=99, shape="needles", rgb=(0.42, 0.56, 0.20), var=0.08),
        bark=dict(rgb=(0.40, 0.30, 0.24), crack=0.8)),
}


# ------------------------------------------------------------------------------ crown envelopes
def envelope_points(p, rng):
    """Attraction points inside the crown (m, z up, foot at the origin)."""
    H, hb, R = p["H_"], p["hb"] * p["H_"], p["R"] * p["H_"]
    n = int(p["npts"] * 4)
    q = np.column_stack([rng.uniform(-R, R, n), rng.uniform(-R, R, n), rng.uniform(hb, H, n)])
    t = (q[:, 2] - hb) / (H - hb)
    if p["env"] == "spindle":                  # spindle: maximum width around 35 %, sharp tip
        rad = R * np.clip(np.sin(np.pi * t ** 0.75), 0, 1) ** 0.8
    elif p["env"] == "dome":                   # dome: wide, low belly, rounded top
        rad = R * np.sqrt(np.clip(1 - ((t - 0.35) / 0.68) ** 2, 0, 1))
    else:                                      # ellipsoid
        rad = R * np.sqrt(np.clip(1 - (2 * t - 1) ** 2, 0, 1))
    # irregular lobes: the radius changes with the angle and the height (non-geometric crowns)
    ang = np.arctan2(q[:, 1], q[:, 0])
    k = rng.uniform(0, 2 * np.pi, 3)
    lobes = 1 + 0.16 * np.sin(3 * ang + k[0] + 4 * t) + 0.10 * np.sin(5 * ang + k[1]) + 0.08 * np.sin(2 * ang + k[2] - 3 * t)
    r = np.hypot(q[:, 0], q[:, 1])
    inside = r < rad * lobes
    q = q[inside][: p["npts"]]
    return q


# ------------------------------------------------------------------------------ skeleton
def colonize(p, rng):
    """Skeleton by space colonisation. Returns (positions (n, 3), parent (n,) with -1 at the root)."""
    H, hb, s = p["H_"], p["hb"] * p["H_"], p["s"]
    A = envelope_points(p, rng)
    # trunk up to the crown base (some drift; the olive, twisted)
    lean = rng.normal(0, p["lean"], 2)
    P, par = [np.zeros(3)], [-1]
    z, xy = 0.0, np.zeros(2)
    gn = p.get("gnarl", 0.0)
    while z < hb:
        z += s
        xy = xy + lean * s + rng.normal(0, 0.02 + 0.08 * gn, 2) * s
        P.append(np.array([xy[0], xy[1], min(z, hb)])); par.append(len(P) - 2)
    di, dk = 9 * s, 1.6 * s
    up = np.array([0, 0, 1.0])
    for it in range(400):
        if len(A) == 0:
            break
        Pa = np.array(P)
        d, idx = cKDTree(Pa).query(A, distance_upper_bound=di)
        ok = np.isfinite(d)
        if not ok.any():
            break
        acc = np.zeros_like(Pa); cnt = np.zeros(len(Pa))
        v = A[ok] - Pa[idx[ok]]
        v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
        np.add.at(acc, idx[ok], v); np.add.at(cnt, idx[ok], 1)
        grow = np.flatnonzero(cnt > 0)
        new = []
        for i in grow:
            dvec = acc[i] / cnt[i] + p["up"] * up + rng.normal(0, 0.12 + 0.2 * gn, 3)
            dvec /= np.linalg.norm(dvec) + 1e-9
            q = Pa[i] + s * dvec
            new.append((q, i))
        if not new:
            break
        Q = np.array([q for q, _ in new])
        # do not grow on top of an existing node (oscillations between two attraction points)
        dd, _ = cKDTree(Pa).query(Q)
        added = 0
        for (q, i), dq in zip(new, dd):
            if dq > 0.35 * s:
                P.append(q); par.append(int(i)); added += 1
        if not added:
            break
        dA, _ = cKDTree(np.array(P)[-added:]).query(A)
        A = A[dA > dk]
    return np.array(P), np.array(par)


def whorls(p, rng):
    """Conifer: straight trunk and whorls of 4-6 branches every 0.5-0.8 m, long below and short above, hanging."""
    H, hb, R, s = p["H_"], p["hb"] * p["H_"], p["R"] * p["H_"], p["s"]
    P, par = [np.zeros(3)], [-1]
    lean = rng.normal(0, p["lean"], 2)
    z = 0.0
    trunk = [0]
    while z < H:
        z += s
        P.append(np.array([lean[0] * z, lean[1] * z, z])); par.append(len(P) - 2); trunk.append(len(P) - 1)
    zw = hb
    while zw < H - 0.6:
        j = trunk[int(round(zw / s))]
        t = (zw - hb) / (H - hb)
        L = R * (1 - t) ** 0.9 * rng.uniform(0.75, 1.15) + 0.3
        nb = rng.integers(4, 7)
        a0 = rng.uniform(0, 2 * np.pi)
        for b in range(nb):
            a = a0 + 2 * np.pi * b / nb + rng.normal(0, 0.25)
            d = np.array([np.cos(a), np.sin(a), 0.25 - 0.55 * (1 - t)])      # they hang below, rise above
            cur, pos, Lb = j, P[j].copy(), L * rng.uniform(0.8, 1.1)
            k = 0
            while k * s < Lb:
                droop = np.array([0, 0, -0.08 * k * (1 - t)])
                dd = d / np.linalg.norm(d) + droop + rng.normal(0, 0.06, 3)
                pos = pos + s * dd / np.linalg.norm(dd)
                pos[2] = max(pos[2], 0.8 + 0.3 * k * s)          # low branches do not stick into the ground
                P.append(pos.copy()); par.append(cur); cur = len(P) - 1; k += 1
                if k % 2 == 0 and rng.random() < 0.85:           # side twigs
                    side = np.cross(d, [0, 0, 1.0]); side /= np.linalg.norm(side) + 1e-9
                    sg = rng.choice([-1, 1])
                    q = pos.copy(); c2 = cur
                    for _ in range(int(rng.integers(1, 3))):
                        q = q + s * 0.8 * (sg * side * 0.8 + d * 0.4) + np.array([0, 0, -0.1 * s])
                        P.append(q.copy()); par.append(c2); c2 = len(P) - 1
        zw += rng.uniform(0.5, 0.8)
    p["_trunk"] = trunk
    return np.array(P), np.array(par)


def radii(P, par, r0, rtip=0.012, n=2.4):
    """Pipe model: r^n of the parent = sum of r^n of the children; scaled so that the base measures r0."""
    m = len(P)
    kids = [[] for _ in range(m)]
    for i, j in enumerate(par):
        if j >= 0:
            kids[j].append(i)
    r = np.full(m, rtip)
    depth = np.zeros(m, int)                       # nodes to the nearest tip
    for i in range(m - 1, -1, -1):                 # children always have a higher index than the parent
        if kids[i]:
            r[i] = (sum(r[c] ** n for c in kids[i])) ** (1 / n)
            depth[i] = min(depth[c] for c in kids[i]) + 1
    r *= r0 / r[0]
    return np.maximum(r, 0.006), depth


# ------------------------------------------------------------------------------ meshes
def branch_mesh(P, par, r, sides=6):
    """Conical trunks of each segment (own rings per segment). Returns (v, faces, uv)."""
    seg = np.flatnonzero(par >= 0)
    seg = seg[r[seg] > 0.007]
    a, b = P[par[seg]], P[seg]
    ra, rb = r[par[seg]], r[seg]
    d = b - a; L = np.linalg.norm(d, axis=1, keepdims=True); d /= L + 1e-9
    ref = np.where(np.abs(d[:, 2:3]) < 0.9, np.array([[0, 0, 1.0]]), np.array([[1.0, 0, 0]]))
    u = np.cross(d, ref); u /= np.linalg.norm(u, axis=1, keepdims=True)
    w = np.cross(d, u)
    ang = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    ring = np.cos(ang)[None, :, None] * u[:, None] + np.sin(ang)[None, :, None] * w[:, None]       # (k, s, 3)
    va = a[:, None] + ring * ra[:, None, None]; vb = b[:, None] + ring * rb[:, None, None]
    V = np.concatenate([va, vb], 1).reshape(-1, 3)                                              # 2s per segment
    k = len(seg)
    base = (np.arange(k) * 2 * sides)[:, None]
    i0 = np.arange(sides); i1 = (i0 + 1) % sides
    F = np.concatenate([np.stack([base + i0, base + i1, base + sides + i1], -1),
                        np.stack([base + i0, base + sides + i1, base + sides + i0], -1)], 1).reshape(-1, 3)
    uvx = np.tile(np.r_[ang / (2 * np.pi), ang / (2 * np.pi)], k)
    zz = np.concatenate([np.repeat(a[:, 2:3], sides, 1), np.repeat(b[:, 2:3], sides, 1)], 1).reshape(-1)
    UV = np.column_stack([uvx, zz / 2.0])
    return V, F, UV


def leaf_cards(P, par, depth, p, rng):
    """Leaf cards (squares of side size) at the nodes near the tips, facing out of the crown with some randomness.
    Returns (v, faces, uv)."""
    lf = p["leaf"]
    cand = np.flatnonzero((depth <= lf.get("depth", 2)) & (par >= 0) & (P[:, 2] > p["hb"] * p["H_"] * 0.8))
    cand = cand[~np.isin(cand, p.get("_trunk", []))]          # nothing stuck to the trunk of the conifers
    cen = np.array([0, 0, (p["hb"] + 1) / 2 * p["H_"]])
    quads, uvs = [], []
    for i in cand:
        for _ in range(int(lf["per"] * (1.0 if depth[i] == 0 else 0.6) + rng.random())):
            c = P[i] + rng.normal(0, p["s"] * 0.5, 3)
            out = c - cen; out /= np.linalg.norm(out) + 1e-9
            nrm = out * 0.6 + rng.normal(0, 0.6, 3); nrm /= np.linalg.norm(nrm) + 1e-9
            t1 = np.cross(nrm, rng.normal(0, 1, 3)); t1 /= np.linalg.norm(t1) + 1e-9
            t2 = np.cross(nrm, t1)
            sz = lf["size"] * rng.uniform(0.7, 1.2) / 2
            quads.append([c - t1 * sz - t2 * sz, c + t1 * sz - t2 * sz, c + t1 * sz + t2 * sz, c - t1 * sz + t2 * sz])
            k = rng.integers(0, 4)                 # 4 different clusters in the texture (2 x 2)
            u0, v0 = (k % 2) * 0.5, (k // 2) * 0.5
            uvs.append([(u0, v0), (u0 + 0.5, v0), (u0 + 0.5, v0 + 0.5), (u0, v0 + 0.5)])
    V = np.array(quads).reshape(-1, 3)
    F = (np.array([[0, 1, 2], [0, 2, 3]])[None] + (np.arange(len(quads)) * 4)[:, None, None]).reshape(-1, 3)
    return V, F, np.array(uvs).reshape(-1, 2)


# ------------------------------------------------------------------------------ textures
def _leaf_poly(shape, L, rng):
    """Outline of a leaf of length L (px) with the petiole at the origin, pointing to +y."""
    t = np.linspace(0, 1, 24)
    if shape == "deltoid":
        w = 0.55 * L * np.where(t < 0.3, t / 0.3, (1 - t) / 0.7) ** 0.9
    elif shape in ("lanceolate", "lanceolate_big"):
        w = (0.11 if shape == "lanceolate" else 0.17) * L * np.sin(np.pi * t) ** 0.8
    elif shape == "lobed":
        w = 0.32 * L * np.sin(np.pi * t) ** 0.7 * (0.65 + 0.35 * np.abs(np.sin(5 * np.pi * t)))
    else:                                          # oval, oval_big
        w = 0.32 * L * np.sin(np.pi * t) ** 0.75
    y = t * L
    return np.vstack([np.column_stack([w, y]), np.column_stack([-w[::-1], y[::-1]])])


def leaf_texture(lf, rng, size=512):
    """4 leaf clusters (2 x 2) in an RGBA texture."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    half = size // 2
    base = np.array(lf["rgb"])
    for k in range(4):
        layer = Image.new("RGBA", (half, half), (0, 0, 0, 0))
        dr = ImageDraw.Draw(layer)
        cx, cy = half / 2, half / 2
        if lf["shape"] == "needles":               # tufts of short needles (larch)
            for _ in range(26):
                ox, oy = rng.normal(0, half * 0.18, 2)
                col = tuple(int(255 * c) for c in np.clip(base * rng.uniform(0.8, 1.2), 0, 1)) + (255,)
                for a in np.linspace(0, 2 * np.pi, 14, endpoint=False) + rng.uniform(0, 1):
                    L = rng.uniform(0.05, 0.09) * half
                    dr.line([(cx + ox, cy + oy), (cx + ox + L * np.cos(a), cy + oy + L * np.sin(a))], fill=col, width=2)
        else:
            nleaf = {"pinnate": 9, "oval": 40, "lanceolate": 46}.get(lf["shape"], 26)
            for _ in range(nleaf):
                L = rng.uniform(0.16, 0.24) * half * (1.4 if "big" in lf["shape"] else 1.0)
                if lf["shape"] in ("oval", "lanceolate"):
                    L *= 0.7
                ang = rng.uniform(0, 2 * np.pi)
                r0 = rng.uniform(0, half * 0.30)
                ox, oy = cx + r0 * np.cos(ang), cy + r0 * np.sin(ang)
                rot = ang + rng.normal(0, 0.5) - np.pi / 2
                shade = rng.uniform(1 - lf["var"] * 2, 1 + lf["var"] * 2)
                col = np.clip(base * shade * np.array([1 + rng.normal(0, lf["var"]), 1, 1 + rng.normal(0, lf["var"])]), 0, 1)
                c, s_ = np.cos(rot), np.sin(rot)
                if lf["shape"] == "pinnate":       # compound leaf: rachis with 7-9 leaflets
                    for j in range(-4, 5):
                        yy = (j + 4) / 8 * L * 1.6
                        for sd in (-1, 1) if j < 4 else (0,):
                            poly = _leaf_poly("lanceolate", L * 0.45, rng) @ np.array([[np.cos(sd * 1.1), np.sin(sd * 1.1)], [-np.sin(sd * 1.1), np.cos(sd * 1.1)]])
                            poly = poly + [0, yy]
                            q = poly @ np.array([[c, s_], [-s_, c]]) + [ox, oy]
                            dr.polygon([tuple(v) for v in q], fill=tuple(int(255 * x) for x in col) + (255,))
                    continue
                poly = _leaf_poly(lf["shape"], L, rng) @ np.array([[c, s_], [-s_, c]]) + [ox, oy]
                dr.polygon([tuple(v) for v in poly], fill=tuple(int(255 * x) for x in col) + (255,))
                tip = np.array([0, L]) @ np.array([[c, s_], [-s_, c]]) + [ox, oy]          # midrib
                dr.line([(ox, oy), tuple(tip)], fill=tuple(int(255 * x * 0.75) for x in col) + (255,), width=1)
                if lf["shape"] == "lanceolate":    # silvery underside of the olive: half of the leaves lighter
                    if rng.random() < 0.45:
                        dr.polygon([tuple(v) for v in poly], fill=tuple(int(255 * min(1, x * 1.45 + 0.08)) for x in col) + (255,))
        img.paste(layer, ((k % 2) * half, (k // 2) * half), layer)
    return img


def bark_texture(bk, rng, size=256):
    n = rng.random((size * 2, size))
    from scipy.ndimage import gaussian_filter
    g = gaussian_filter(n, (6, 1.2))                   # vertical grain
    g = (g - g.min()) / (g.max() - g.min())
    crack = (g < 0.18 + 0.25 * bk["crack"]) * bk["crack"]
    col = np.array(bk["rgb"])[None, None] * (0.85 + 0.3 * gaussian_filter(rng.random((size * 2, size)), 2)[..., None])
    col *= (1 - 0.55 * crack)[..., None]
    return Image.fromarray((np.clip(col, 0, 1) * 255).astype(np.uint8))


def _photo(path, rgb):
    """RGB image (0..1) with its mean colour moved to rgb; the detail of the photo stays."""
    f = FOLIAGE / path
    if not f.exists():
        raise SystemExit(f"missing {f}: run tools/fetch_assets.py --foliage")
    a = np.asarray(Image.open(f).convert("RGB")).astype(np.float32) / 255
    return np.clip(a / a.mean((0, 1)) * np.array(rgb), 0, 1)


def _cutouts(lf):
    """The single leaves of an ambientCG LeafSet: RGBA images with the petiole down, recoloured to lf["rgb"]."""
    from scipy.ndimage import label, find_objects
    name, res = lf["photo"]
    stem = FOLIAGE / name / f"{name}_{res}-JPG_"
    if not Path(f"{stem}Color.jpg").exists():
        raise SystemExit(f"missing {stem}Color.jpg: run tools/fetch_assets.py --foliage")
    c = np.asarray(Image.open(f"{stem}Color.jpg").convert("RGB")).astype(np.float32) / 255
    o = np.asarray(Image.open(f"{stem}Opacity.jpg").convert("L")).astype(np.float32) / 255
    lab, n = label(o > 0.5)
    out = []
    for k, box in enumerate(find_objects(lab), 1):
        a = o[box] * (lab[box] == k)
        if (a > 0.5).sum() < 4000:
            continue
        rgb = c[box]
        lum = rgb.mean(-1, keepdims=True) / rgb[a > 0.5].mean()
        rgb = np.clip(np.array(lf["rgb"]) * (1 + 1.2 * (lum - 1)), 0, 1)                  # veins and shading of the photo
        out.append(Image.fromarray((np.dstack([rgb, a]) * 255).astype(np.uint8)))
    return out


def sprig_texture(lf, rng, cell=1024):
    """2 x 2 different twigs, from the bottom of each cell up: leaves of a photo along a branched twig, or shoots of
    needles (lf["needles"]: their length, as a fraction of the card)."""
    img = Image.new("RGBA", (2 * cell, 2 * cell), (0, 0, 0, 0))
    base = np.array(lf["rgb"])
    leaves = _cutouts(lf) if "photo" in lf else None
    wood = (84, 70, 54, 255)
    for k in range(4):
        layer = Image.new("RGBA", (cell, cell), (0, 0, 0, 0)); dr = ImageDraw.Draw(layer)
        at = lambda x, y: (cell * (0.5 + x), cell * (1 - y))                              # card units, y up
        # twigs: an axis and side shoots
        twigs = [((0, 0.02), np.pi / 2, 0.62)]
        ns = lf.get("shoots", 8)
        for j in range(ns):
            y = 0.06 + 0.56 * j / ns
            sd = 1 if j % 2 else -1
            twigs.append(((0, y), np.pi / 2 - sd * rng.uniform(0.6, 1.15), rng.uniform(0.28, 0.46) * (1.1 - 0.4 * y)))
        marks = []
        for (x, y), a, L in twigs:
            b = rng.normal(0, 0.35)
            t = np.linspace(0, 1, 12)
            th = a + b * t
            px = x + np.concatenate([[0], np.cumsum(np.cos(th[1:]) * L / 11)])
            py = y + np.concatenate([[0], np.cumsum(np.sin(th[1:]) * L / 11)])
            dr.line([at(u, v) for u, v in zip(px, py)], fill=wood, width=max(2, cell // 170), joint="curve")
            marks.append((px, py, th, L))
        total = sum(m[3] for m in marks)
        if leaves:
            todo = []
            for px, py, th, L in marks:
                for _ in range(max(2, int(round(lf["n"] * L / total)))):
                    t = rng.uniform(0.12, 1) ** 0.8 * 11
                    todo.append((np.interp(t, range(12), px), np.interp(t, range(12), py), np.interp(t, range(12), th)))
            for i in rng.permutation(len(todo)):
                x, y, th = todo[i]
                a = th + rng.choice([-1, 1]) * rng.uniform(0.3, 1.2)
                lv = leaves[rng.integers(len(leaves))]
                h = max(8, int(lf["length"] * cell * rng.uniform(0.7, 1.15)))
                w = max(4, int(lv.width * h / lv.height * rng.uniform(0.6, 1.0)))          # foreshortened
                sh = rng.uniform(1 - 2 * lf["var"], 1 + 2 * lf["var"])
                q = np.asarray(lv.resize((w, h), Image.LANCZOS)).astype(np.float32)
                q[..., :3] = np.clip(q[..., :3] * sh * [1 + rng.normal(0, lf["var"] * 0.5), 1, 1], 0, 255)
                pad = Image.new("RGBA", (2 * h, 2 * h), (0, 0, 0, 0))                      # petiole at the centre
                pad.paste(Image.fromarray(q.astype(np.uint8)), (h - w // 2, 0))
                pad = pad.rotate(np.degrees(a) - 90, Image.BICUBIC)
                cx, cy = at(x, y)
                _stamp(layer, pad, cx - h, cy - h)
        else:
            for px, py, th, L in marks:
                for _ in range(int(lf["n"] * L)):
                    t = rng.uniform(0.25, 1) * 11
                    x, y, a0 = (np.interp(t, range(12), v) for v in (px, py, th))
                    a = a0 + rng.choice([-1, 1]) * abs(rng.normal(0.55, 0.3))
                    ln = lf["needles"] * rng.uniform(0.7, 1.1)
                    col = np.clip(base * rng.uniform(1 - 2 * lf["var"], 1 + 2 * lf["var"]) *
                                  [1 + rng.normal(0, 0.10), 1, 1 + rng.normal(0, 0.10)], 0, 1)
                    dr.line([at(x, y), at(x + ln * np.cos(a), y + ln * np.sin(a))],
                            fill=tuple(int(255 * v) for v in col) + (255,), width=max(2, cell // 260))
        img.paste(layer, ((k % 2) * cell, (1 - k // 2) * cell))
    return img


def _stamp(layer, im, x, y):
    """Composites im on layer at (x, y), cutting what falls outside."""
    x, y = int(round(x)), int(round(y))
    x0, y0 = max(0, -x), max(0, -y)
    x1, y1 = min(im.width, layer.width - x), min(im.height, layer.height - y)
    if x1 > x0 and y1 > y0:
        layer.alpha_composite(im.crop((x0, y0, x1, y1)), (x + x0, y + y0))


# ------------------------------------------------------------------------------ species with forms
def generate_forms(name, nvar, only=None):
    """assets/procedural/<name>/: textures and v<kk>.npz of every form, and forms.json with what the sprites' JSON says."""
    p = SPECIES[name]
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    for f in d.glob("v*.npz"):
        f.unlink()
    seed = sum(map(ord, name))
    sprig_texture(p["leaf"], np.random.default_rng(seed)).save(d / "leaf.png")
    for part, file in (("bark", "bark.png"), ("bark_top", "bark_top.png")):
        if part in p:
            a = _photo(p[part]["photo"], p[part]["rgb"])
            Image.fromarray((a * 255).astype(np.uint8)).save(d / file)
    info = []
    for fi, (form, spec) in enumerate(p["forms"].items()):
        if only and form not in only:
            continue
        for k in range(nvar):
            f = dict(p["common"], **spec)
            t = tree_grow.grow(f, np.random.default_rng(seed + 1000 * fi + k), sprig=f.get("sprig", False))
            (bv, bf, buv), (lv, lf, luv, shade) = t["branches"], t["leaves"]
            z0, z1 = p["bark_top"]["z"] if "bark_top" in p else (9, 10)
            top = np.clip((bv[:, 2] / t["H"] - z0) / (z1 - z0), 0, 1)
            np.savez_compressed(d / f"v{len(info):02d}.npz", bv=bv.astype(np.float32), bf=bf.astype(np.int32),
                                buv=buv.astype(np.float32), top=top.astype(np.float32), lv=lv.astype(np.float32),
                                lf=lf.astype(np.int32), luv=luv.astype(np.float32), shade=shade.astype(np.float32))
            info.append(dict(species=name, form=form, trunk=t["trunk"], shrub=bool(p.get("shrub")),
                             deciduous=bool(p.get("deciduous"))))
            print(f"{name} v{len(info) - 1} {form}: H {t['H']:.1f} m, {t['nodes']} nodes, {len(bf)} branch faces, "
                  f"{len(lf) // 2} leaf cards", flush=True)
    (d / "forms.json").write_text(json.dumps(info, indent=1))
    return d


def finish_sprites(name, src, dest, height=SPRITE_H):
    """From the renders in src to the sprites in dest: smaller, the masks in grey, and the JSON of the model with, for
    each variant, species, form, trunk (tools/trunks.py), shrub, foot (the foot of the trunk is at the centre of every
    image) and profile: half width of the crown (m) across views 0 and 90 at the heights z (m)."""
    info = json.loads((src / f"{name}.json").read_text())
    extra = json.loads((OUT / name / "forms.json").read_text())
    for f in dest.glob(f"{name}_*.png"):
        if f.stem[len(name) + 1:].split("_")[0].isdigit():
            f.unlink()
    for f in src.glob(f"{name}_*.png"):
        im = Image.open(f).convert("RGBA")
        h = height if "_top" not in f.stem else height * 3 // 5
        w = max(8, round(im.width * h / im.height))
        im = im.resize((w, h), Image.LANCZOS)
        if f.stem.endswith("_leaf"):                       # leaf = white, and white where there is nothing
            a = np.asarray(im).astype(np.float32) / 255
            im = Image.fromarray(((a[..., 0] * a[..., 3] + 1 - a[..., 3]) * 255).astype(np.uint8))
        im.save(dest / f.name, optimize=True)
    for k, (v, e) in enumerate(zip(info, extra)):
        v.update({q: e[q] for q in ("species", "form", "trunk")}, foot=True)
        if e["shrub"]:
            v["shrub"] = True
        z = np.linspace(0.025, 0.975, 20)
        prof = {"z": (z * v["height"]).round(2).tolist()}
        for ang, key in ((0, "x"), (90, "y")):
            a = np.asarray(Image.open(dest / f"{name}_{k}_{ang}.png"))[..., 3] > 127
            ys = np.flatnonzero(a.any(1))
            mpp = v["height"] / (ys[-1] - ys[0] + 1)
            out = []
            for c in z:
                band = a[max(ys[0], int(ys[-1] - (c + 0.025) * (ys[-1] - ys[0]))): int(ys[-1] - (c - 0.025) * (ys[-1] - ys[0])) + 1]
                xs = np.flatnonzero(band.any(0))
                out.append(round(float(np.abs(xs - (a.shape[1] - 1) / 2).max() * mpp), 2) if len(xs) else 0.0)
            prof[key] = out
        v["profile"] = prof
        v["res"] = list(Image.open(dest / f"{name}_{k}_0.png").size)
    (dest / f"{name}.json").write_text(json.dumps(info, indent=1))


# ------------------------------------------------------------------------------ main
def generate(name, nvar):
    p0 = SPECIES[name]
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(abs(hash(name)) % 2 ** 31 if False else sum(map(ord, name)))
    leaf_texture(p0["leaf"], rng).save(d / "leaf.png")
    bark_texture(p0["bark"], rng).save(d / "bark.png")
    for k in range(nvar):
        p = dict(p0); p["H_"] = p0["H"] + rng.uniform(-p0["dh"], p0["dh"])
        rk = np.random.default_rng(1000 * k + sum(map(ord, name)))
        P, par = whorls(p, rk) if p["env"] == "whorl" else colonize(p, rk)
        r, depth = radii(P, par, p["r0"])
        bv, bf, buv = branch_mesh(P, par, r)
        lv, lfc, luv = leaf_cards(P, par, depth, p, rk)
        np.savez_compressed(d / f"v{k}.npz", bv=bv.astype(np.float32), bf=bf.astype(np.int32), buv=buv.astype(np.float32),
                            lv=lv.astype(np.float32), lf=lfc.astype(np.int32), luv=luv.astype(np.float32))
        print(f"{name} v{k}: H {p['H_']:.1f} m, {len(P)} nodes, {len(bf)} branch faces, {len(lfc) // 2} leaf cards",
              flush=True)
    return d


def main():
    nvar = int(sys.argv[sys.argv.index("--variants") + 1]) if "--variants" in sys.argv else 3
    names = [a for a in sys.argv[1:] if not a.startswith("--") and a in SPECIES] or list(SPECIES)
    only = sys.argv[sys.argv.index("--forms") + 1].split(",") if "--forms" in sys.argv else None
    for nm in names:
        forms = "forms" in SPECIES[nm]
        d = generate_forms(nm, nvar if "--variants" in sys.argv else 2, only) if forms else generate(nm, nvar)
        if "--no-render" in sys.argv:
            continue
        blend = OUT / f"{nm}.blend"
        r = subprocess.run([BLENDER, "-b", "--factory-startup", "-P", str(ROOT / "tools" / "blender_proc_trees.py"), "--",
                            str(d), str(blend), nm], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if not blend.exists():
            print(r.stdout[-2000:], r.stderr[-2000:]); raise SystemExit("Blender did not build " + nm)
        if "--quick" in sys.argv:
            q = OUT / nm / "quick"
            q.mkdir(exist_ok=True)
            subprocess.run([BLENDER, "-b", "-P", str(ROOT / "tools" / "blender_sprites.py"), "--", str(blend),
                            str(q / nm), "480", "--quick"], capture_output=True)
            continue
        with tempfile.TemporaryDirectory(prefix="sprites_") as tmp:
            out = Path(tmp) if forms else SPRITES
            for extra in ([], ["--leaf-mask"]) if forms else ([],):
                r = subprocess.run([BLENDER, "-b", "-P", str(ROOT / "tools" / "blender_sprites.py"), "--",
                                    str(blend), str(out / nm), str(RENDER_H), *extra],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
                ok = [ln for ln in r.stdout.splitlines() if ln.startswith(("SPRITE_OK", "GPU"))]
                print("\n".join(ok) or (r.stdout[-2000:] + r.stderr[-2000:]), flush=True)
            if forms:
                finish_sprites(nm, out, SPRITES)


if __name__ == "__main__":
    main()
