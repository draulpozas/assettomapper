"""Checks tools/tree_sizes.py with invented trees and canopy (no map, a few seconds).

  .venv\\Scripts\\python.exe tools\\selftest_sizes.py
"""
from __future__ import annotations

import sys

import numpy as np

sys.path.insert(0, __file__.rsplit("\\", 1)[0].rsplit("/", 1)[0])
import tree_sizes as T  # noqa: E402

FORMS = ("open", "forest", "young", "old")
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


rng = np.random.default_rng(1)
S = T.settings({})
check(np.isclose(S["shares"].sum(), 1) and T.settings(None) is None, "settings: default shares, None = off")

# shares: a neutral stand keeps them roughly; mature stands have more large and huge, young stands more young
n = 40000
c = T.draw_classes(rng, n, S["shares"], np.full(n, 0.5))
got = np.bincount(c, minlength=4) / n
check(np.allclose(got, S["shares"], atol=0.02), f"neutral stand: shares {np.round(got, 3)}")
old = np.bincount(T.draw_classes(rng, n, S["shares"], np.full(n, 0.95)), minlength=4) / n
yng = np.bincount(T.draw_classes(rng, n, S["shares"], np.full(n, 0.05)), minlength=4) / n
check(old[3] > 2 * got[3] and yng[0] > 1.5 * got[0], f"mature {np.round(old, 2)}, young stand {np.round(yng, 2)}")
lone = np.bincount(T.draw_classes(rng, n, S["shares"], np.full(n, 0.5), cover=np.zeros(n)), minlength=4) / n
check(lone[2] + lone[3] > got[2] + got[3] + 0.1, f"lone trees larger: {np.round(lone, 2)}")
pl = T.draw_classes(rng, n, S["shares"], np.full(n, 0.5), cover=np.ones(n), planted=np.ones(n, bool))
check((pl == 1).mean() > 0.75, f"planted stand mostly one class ({(pl == 1).mean():.2f})")

# heights: inside the class' range, never above hmax; the class of a height gives the class back
cls = rng.integers(0, 4, n)
h = T.heights(rng, cls, np.full(n, 10.0), np.full(n, 18.0))
lo = np.array([k[1] for k in T.CLASSES])[cls] * 10 - 1e-9
hi = np.array([k[2] for k in T.CLASSES])[cls] * 10 + 1e-9
check(np.all(h <= 18.0) and np.all((h >= lo) | (h >= 16.2)) and np.all(h <= hi), "heights in their class, capped")
mid = np.array([(k[1] + k[2]) / 2 for k in T.CLASSES]) * 10
check(list(T.class_of_height(mid, 10.0)) == [0, 1, 2, 3], "class_of_height")
check(T.hmax_of("encina", 8, {"encina": 14}) == 14 and T.hmax_of("x", 10, {}) == 21, "hmax_of")

# forms from the class
f = T.forms(np.array([0, 1, 2, 3, 1]), np.array([False, False, True, False, True]), FORMS)
check([FORMS[i] for i in f] == ["young", "open", "forest", "old", "forest"], "forms from the class")

# spacing: a big tree removes the medium ones under its crown, not the young ones nor those outside
x = np.array([0.0, 2.0, 3.0, 9.0, 1.0, 30.0, 31.0])
y = np.zeros(7)
h = np.array([20.0, 8.0, 7.0, 8.0, 3.0, 6.0, 6.0])
r = np.array([10.0, 3.0, 3.0, 3.0, 1.0, 3.0, 3.0])
small = np.array([False, False, False, False, True, False, False])
k = T.spacing(x, y, h, r, small)
check(list(k) == [True, False, False, True, True, True, False], f"spacing keeps {k.astype(int)}")

# lone patches: an isolated blob of ~100 m² is one tree; a blob in a forest or a tiny one is not
px = 2.0
cov = np.zeros((200, 200))
yy, xx = np.mgrid[:200, :200]
cov[(yy - 50) ** 2 + (xx - 50) ** 2 < 6 ** 2] = 1          # r 12 m: 452 m² -> too large
cov[(yy - 50) ** 2 + (xx - 150) ** 2 < 3 ** 2] = 1         # r 6 m: ~113 m² alone
cov[120:200, 100:200] = 0.8                                # forest
cov[150, 50] = 1                                           # 4 m²: too small
cov[(yy - 110) ** 2 + (xx - 150) ** 2 < 3 ** 2] = 1        # blob touching the forest's ring
lab, cen, dia = T.lone_patches(cov, px)
check(len(cen) == 1 and np.allclose(cen[0], (50, 150), atol=0.6), f"lone patches: {len(cen)} at {np.round(cen, 1)}")
check(len(dia) == 1 and 10 < dia[0] < 14, f"diameter {np.round(dia, 1)} m")
ok = np.ones_like(cov, bool)
ok[:, 140:] = False
check(len(T.lone_patches(cov, px, ok)[1]) == 0, "lone patch where no tree may stand: none")

print("ALL OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
