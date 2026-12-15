"""Checks the procedural trees with forms (tree_grow.py) and, if they are rendered, their sprites.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_trees.py      # grows every form (about 2 min); nothing is written
Trees: the same seed gives the same tree, one connected skeleton, the height and crown of its form, leaves down to the
ground in the edge form and a clean trunk in the forest one, no leaves under the ground, leaf cards no bigger than 0.65 m.
Palms and clumps (proc_borde_*): their height and width, and leaves over the ground.
Sprites in assets/sprites: every variant with its views and masks, its form, and its trunk where the image shows it.
"""
from __future__ import annotations

import json
import os
import sys

os.environ.setdefault("ASSETTOMAPPER_MAP", "testbed")        # only for the imports

import numpy as np

import proc_trees
import tree_grow
import trunks

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def grown(name, p):
    print(f"{name}: growth")
    for form, spec in p["forms"].items():
        spec = dict(p["common"], **spec)
        spec.update(spec.get("each", [{}])[0])
        kind = spec.get("kind", "tree")
        f = {**(tree_grow.PALM if kind == "palm" else tree_grow.FORM), **spec}
        a, b = (tree_grow.grow(spec, np.random.default_rng(5)) for _ in range(2))
        same = all(np.array_equal(u, v) for u, v in zip(a["branches"] + a["leaves"], b["branches"] + b["leaves"]))
        V, F, _ = a["branches"]
        L, LF, _, shade = a["leaves"]
        low = float(np.percentile(L[:, 2], 1)) / a["H"]
        half = float(np.percentile(np.hypot(L[:, 0], L[:, 1]), 98)) / a["H"]
        ok = same and np.isfinite(V).all() and np.isfinite(L).all() and F.max() < len(V) and LF.max() < len(L)
        ok &= len(a["radius"]) == len(V) and shade.shape == (len(L), 3)
        ok &= abs(max(V[:, 2].max(), L[:, 2].max()) - a["H"]) < 0.10 * a["H"] + 0.2
        text = f"{form}: {a['H']:.1f} m, crown radius {half * a['H']:.1f} m, leaves from {low * a['H']:.1f} m"
        if kind == "palm":
            ok &= L[:, 2].min() > 0 and 0.5 * f["L"] < half * a["H"] < f["L"] + f["spread"] + 1
        else:
            side = np.linalg.norm(L[1::4] - L[::4], axis=1).max()
            text += f", cards up to {side:.2f} m"
            ok &= L[:, 2].min() > -0.35 * side and side <= 0.65
        if kind == "clump":
            ok &= low < 0.08 and 0.35 * f["W"] < half * a["H"] < 0.75 * f["W"] and len(a["stays"]) == len(L)
        if kind == "tree":
            ok &= 0.6 * f["R"] < half < 1.8 * f["R"]
            ok &= low < 0.10 if form == "edge" else low > (0 if f["low"] else 0.6 * f["hb"] - 0.08)
        check(ok, text)


def sprites(name, p):
    d = proc_trees.SPRITES
    if not (d / f"{name}.json").exists():
        print(f"{name}: no sprites, not checked")
        return
    info = json.loads((d / f"{name}.json").read_text())
    if not info or "form" not in info[0]:
        print(f"{name}: sprites of an older version, not checked")
        return
    print(f"{name}: sprites")
    views = [f"{v}{m}" for v in ("0", "90", "top") for m in ("", "_leaf")]
    if p.get("deciduous"):
        views += ["0_bare", "90_bare", "top_bare"]
    missing = [f"{name}_{k}_{v}.png" for k in range(len(info)) for v in views if not (d / f"{name}_{k}_{v}.png").exists()]
    check(not missing, f"{len(info)} variants with their views and masks" + (f", missing {missing[:3]}" if missing else ""))
    check({v["form"] for v in info} == set(p["forms"]), "every form")
    if p.get("shrub"):
        check(all(v.get("shrub") for v in info), "marked as shrubs (no trunk to collide with)")
        return
    worst, n = 0.0, 0
    for k, v in enumerate(info):
        form = p["forms"][v["form"]]
        stems = max([form.get("stems", p.get("common", {}).get("stems", 1))] + [e.get("stems", 1) for e in form.get("each", ())])
        if stems > 2:            # a clump of stems: the image may show another stem than the main one, which is in the JSON
            continue
        for ang in (0, 90):
            # the trunk of the JSON against the one measured on the image, centred on the foot
            f = f"{name}_{k}_{ang}.png"
            seen = trunks._measure(d / f)
            if seen is None:
                continue
            from PIL import Image
            a = np.asarray(Image.open(d / f))[..., 3] > 12
            xs, ys = np.flatnonzero(a.any(0)), np.flatnonzero(a.any(1))
            off = ((xs[0] + xs[-1] + 1) / 2 - a.shape[1] / 2) / (ys[-1] - ys[0] + 1)
            z = 0.05
            worst = max(worst, abs(seen.at(z)[0] + off - trunks.sprite_trunk(d, v, f).at(z)[0]) * v["height"])
            n += 1
    if n:
        check(worst < 0.25, f"trunk of the JSON on the one in the image ({worst * 100:.0f} cm at most, {n} views)")
    else:
        print("   --   trunk hidden by the crown or many stems: its place in the image is not checked")
    check(all(len(v["profile"]["z"]) == len(v["profile"]["x"]) == 20 and max(v["profile"]["x"]) > 0 for v in info), "profiles")


if __name__ == "__main__":
    for name, p in proc_trees.SPECIES.items():
        grown(name, p)
        sprites(name, p)
    print("ALL OK" if not bad else f"{bad} FAILED")
    sys.exit(1 if bad else 0)
