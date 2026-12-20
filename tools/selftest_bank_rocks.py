"""Checks bank_rocks.py (round rocks on the banks of the water) on invented banks, without a map or a build. A few seconds.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_bank_rocks.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bank_rocks as B

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def scene():
    """A river along x (y from -3 to 3, bed 0.4 m under the banks), a lake on the right, a road to the north."""
    x = np.arange(0, 600.0, 2.0)
    zero = np.zeros(len(x))
    banks = [dict(P=np.column_stack([x, zero + s * 3.0]), N=np.column_stack([zero, zero + s]), level=None, room=2.5,
                  kind="river") for s in (1, -1)]
    a = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    ring = np.column_stack([800 + 40 * np.cos(a), 40 * np.sin(a)])
    banks.append(dict(P=ring, N=np.column_stack([np.cos(a), np.sin(a)]), level=np.full(400, 5.0), room=6.0, kind="lake"))

    def tz(x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        r = np.hypot(x - 800, y)
        lake = np.where(r < 40, 5.0 - 2.0 * np.clip(1 - r / 40, 0, 1) * 4 / 2, 5.0 + 0.05 * (r - 40))
        river = np.where(np.abs(y) < 3, -0.4, 0.0)
        return np.where(x > 700, lake, river + 0 * x)
    return banks, tz


def main():
    sh = B.shapes()
    check(len(sh) == B.SHAPES, f"{B.SHAPES} shapes")
    for s_, (small, large) in enumerate(sh):
        for P, N, uv, T, (HP, HT) in (small, large):
            ok = (np.isclose(np.ptp(P[:, :2], axis=0).max(), 1.0, atol=1e-6) and np.isclose(P[:, 2].min(), 0, atol=1e-9)
                  and np.allclose(np.linalg.norm(N, axis=1), 1) and T.max() < len(P) and uv.shape == (len(P), 2))
            # the volume is closed: each edge in two triangles, and its normals look out
            e = np.sort(np.vstack([HT[:, [0, 1]], HT[:, [1, 2]], HT[:, [2, 0]]]), axis=1)
            _, c = np.unique(e, axis=0, return_counts=True)
            vol = np.einsum("ij,ij->i", HP[HT[:, 0]], np.cross(HP[HT[:, 1]], HP[HT[:, 2]])).sum() / 6
            if not (ok and (c == 2).all() and vol > 0):
                check(False, f"shape {s_}"); break
    else:
        check(True, "every shape: 1 m across, from z = 0, unit normals, closed volume looking out")
    check(all(len(s[0][0]) < len(s[1][0]) <= 200 for s in sh), "small ones: %d vertices, large: %d" % (len(sh[0][0][0]), len(sh[0][1][0])))
    # round: the normals of neighbours do not differ much
    P, N, _, T, _ = sh[0][1]
    ang = np.degrees(np.arccos(np.clip((N[T[:, 0]] * N[T[:, 1]]).sum(1), -1, 1)))
    check(ang.max() < 70, f"smooth normals (at most {ang.max():.0f} degrees between neighbours)")

    banks, tz = scene()
    road = (cKDTree(np.column_stack([np.arange(0, 600.0, 2.0), np.full(300, -14.0)])), np.full(300, 3.0))
    q = B.place(banks, tz, road=road)
    n = len(q["x"])
    check(n > 300, f"{n} rocks")
    again = B.place(banks, tz, road=road)
    check(all(np.array_equal(q[k], again[k]) for k in q), "always the same")
    check(len(B.place(banks, tz, amount=0)["x"]) == 0 and len(B.place([], tz)["x"]) == 0, "amount 0 or no banks: none")
    check(len(B.place(banks, tz, amount=2.0)["x"]) > 1.5 * n, "amount 2 gives about twice as many")
    riv = q["x"] < 700
    dy = np.abs(q["y"][riv]) - 3.0
    check((q["wet"][riv] == (dy < 0)).mean() > 0.97 and dy[q["wet"][riv]].max() < 0.2, "in the water: inside the banks")
    check(dy.max() < B.OUT_MAX + 3, f"outside: at most {dy.max():.1f} m from the bank")
    check(q["wet"].any() and (~q["wet"]).any(), f"{q['wet'].sum()} in the water, {(~q['wet']).sum()} on the land")
    check(np.isfinite(q["rel"]).sum() > 20 and q["rel"][np.isfinite(q["rel"])].min() > B.ROAD_CLEAR, "none against the road")
    big = (q["size"] > 0.8).sum()
    check(q["size"].min() >= B.SIZE[0] - 1e-9 and q["size"].max() <= B.SIZE[1] + 1e-9 and 0 < big < n * 0.2,
          f"sizes {q['size'].min():.2f}-{q['size'].max():.2f} m, {big} over 0.8 m, median {np.median(q['size']):.2f}")
    lk = q["x"] > 700
    check(lk.any() and (lk & q["wet"]).any() and (q["z"][lk & q["wet"]] < 5.0).all(), "in the lake: base under the water")
    check(((q["z"][lk & ~q["wet"]]) >= 5.0 - 0.05).all(), "on the land of the lake: over the water")
    # a bank without the road and with the road close to it: nothing near the asphalt
    d = B.place(banks, tz, drop=lambda x, y: np.abs(np.asarray(x) - 300) < 50)
    check(not ((np.abs(d["x"] - 300) < 40).any()), "drop(): none where it says")
    # meshes
    tint = lambda x, y: (np.asarray(x) > 700).astype(int)
    drawn, coll = B.meshes(q, tint)
    nv = sum(len(p[0]) for lst in drawn.values() for p in lst)
    check(nv > 0 and {k[1] for k in drawn} == {0, 1}, f"{nv} vertices in {sum(len(v) for v in drawn.values())} pieces, tints {sorted({k[1] for k in drawn})}")
    ok = True
    for lst in drawn.values():
        for P, N, uv, T in lst:
            ok &= len(N) == len(P) == len(uv) and T.max() < len(P) and np.isfinite(P).all() and np.allclose(np.linalg.norm(N, axis=1), 1, atol=1e-6)
    check(ok, "meshes: consistent arrays")
    # a rock sits on the ground: the lowest vertex is under it and the top is above it
    one = {k_: v[:1] for k_, v in q.items()}
    d1, _ = B.meshes(one, tint)
    P = next(iter(d1.values()))[0][0]
    check(P[:, 2].min() < one["z"][0] < P[:, 2].max(), "buried: the ground cuts the rock")
    check(len(coll) > 0 and all(len(P) and T.max() < len(P) for P, T in coll), f"{len(coll)} volumes with collision, none far from the road: "
          f"{sum(1 for k in range(n) if q['size'][k] > B.COLL_SIZE and q['rel'][k] < B.COLL_REACH)}")
    f = B.drop_trees(q)
    check(f is not None and f(q["x"][q["size"] > 0.8][:1], q["y"][q["size"] > 0.8][:1]).all() and not f(np.array([1e5]), np.array([1e5])).any(),
          "no trees on a large rock")
    print("FAILED" if bad else "all ok")
    return bad


if __name__ == "__main__":
    sys.exit(main())
