"""Procedural trees for the species that Poly Haven does not have (CC0 by construction: everything comes from this code).

Usage:  .venv\\Scripts\\python.exe tools\\proc_trees.py [species ...] [--variants 3] [--no-render]
Generates assets/procedural/<species>/v<k>.npz (trunk and branches, leaf cards), leaf.png and bark.png, builds
assets/procedural/<species>.blend in Blender (tools/blender_proc_trees.py) and renders its sprites into assets/sprites
(tools/blender_sprites.py) like the Poly Haven models: in TREE_SPECIES they are used by name (e.g. "proc_chopo").

Broadleaves: space colonisation (Runions et al. 2007) inside the crown envelope of each species (spindle, ellipsoid,
dome), with tropism, radii by the pipe model and leaf cards at the tips. Conifers (larch): straight trunk with whorls
of hanging branches, up to the conical envelope.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "procedural"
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
    "proc_encina": dict(          # Quercus ilex (holm oak): short trunk, wide and very dense dome, dark green
        H=8.5, dh=2, hb=0.22, R=0.62, env="dome", npts=2600, s=0.35, up=0.05, lean=0.06, r0=0.24,
        leaf=dict(size=0.55, per=7, shape="oval", rgb=(0.20, 0.27, 0.12), var=0.08),
        bark=dict(rgb=(0.30, 0.28, 0.26), crack=0.8)),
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
    for nm in names:
        d = generate(nm, nvar)
        if "--no-render" in sys.argv:
            continue
        blend = OUT / f"{nm}.blend"
        r = subprocess.run([BLENDER, "-b", "--factory-startup", "-P", str(ROOT / "tools" / "blender_proc_trees.py"), "--",
                            str(d), str(blend), nm], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if not blend.exists():
            print(r.stdout[-2000:], r.stderr[-2000:]); raise SystemExit("Blender did not build " + nm)
        r = subprocess.run([BLENDER, "-b", "-P", str(ROOT / "tools" / "blender_sprites.py"), "--",
                            str(blend), str(ROOT / "assets" / "sprites" / nm), "1024"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        ok = [ln for ln in r.stdout.splitlines() if ln.startswith(("SPRITE_OK", "GPU"))]
        print("\n".join(ok) or (r.stdout[-2000:] + r.stderr[-2000:]), flush=True)


if __name__ == "__main__":
    main()
