"""Checks the procedural trees with forms (tree_grow.py) and, if they are rendered, their sprites.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_trees.py      # grows every form (about 20 s); nothing is written
Trees: the same seed gives the same tree, one connected skeleton, the height and crown of its form, leaves down to the
ground in the edge form and a clean trunk in the forest one, no leaves under the ground, leaf cards no bigger than 0.6 m.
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
        f = {**tree_grow.FORM, **p["common"], **spec}
        a, b = (tree_grow.grow(dict(p["common"], **spec), np.random.default_rng(5), f.get("sprig", False)) for _ in range(2))
        same = all(np.array_equal(u, v) for u, v in zip(a["branches"] + a["leaves"], b["branches"] + b["leaves"]))
        V, F, _ = a["branches"]
        L = a["leaves"][0]
        low = float(np.percentile(L[:, 2], 1)) / a["H"]
        half = float(np.percentile(np.hypot(L[:, 0], L[:, 1]), 98)) / a["H"]
        side = np.linalg.norm(L[1::4] - L[::4], axis=1).max()
        ok = same and np.isfinite(V).all() and F.max() < len(V) and L[:, 2].min() > -0.35 * side and side <= 0.6
        ok &= abs(max(V[:, 2].max(), L[:, 2].max()) / a["H"] - 1) < 0.12 and 0.6 * f["R"] < half < 1.5 * f["R"]
        ok &= low < 0.08 if form == "edge" else low > 0.6 * f["hb"] - 0.05
        check(ok, f"{form}: {a['H']:.1f} m, crown radius {half * a['H']:.1f} m, leaves from {low * a['H']:.1f} m, "
                  f"cards up to {side:.2f} m")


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
    missing = [f"{name}_{k}_{v}.png" for k in range(len(info)) for v in views if not (d / f"{name}_{k}_{v}.png").exists()]
    check(not missing, f"{len(info)} variants with their views and masks" + (f", missing {missing[:3]}" if missing else ""))
    check({v["form"] for v in info} == set(p["forms"]), "every form")
    worst, n = 0.0, 0
    for k, v in enumerate(info):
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
    check(n > 0 and worst < 0.25, f"trunk of the JSON on the one in the image ({worst * 100:.0f} cm at most, {n} views)")
    check(all(len(v["profile"]["z"]) == len(v["profile"]["x"]) == 20 and max(v["profile"]["x"]) > 0 for v in info), "profiles")


if __name__ == "__main__":
    for name, p in proc_trees.SPECIES.items():
        if "forms" in p:
            grown(name, p)
            sprites(name, p)
    print("ALL OK" if not bad else f"{bad} FAILED")
    sys.exit(1 if bad else 0)
