"""Checks the flat areas of the lay-bys and viewpoints (viewpoints.py) on invented roads, without building a track (a few seconds).

Usage:  .venv\\Scripts\\python.exe tools\\selftest_viewpoints.py
  1. between the two arms of a hairpin that climbs: the flat area is cut in two levels, without holes; no triangle joins them
     past the start of the wall; the wall goes from under the lower level to over the upper one, and round the corner of the
     outline; the terrain is under the flat area everywhere, also with a 5 m grid;
  2. a hairpin mirrored, and one that goes down: the same;
  3. a flat hairpin and a straight road: no step, no wall at one.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from scipy.spatial import cKDTree

sys.argv = [sys.argv[0], "--map", "testbed"]          # any map: only its window is read

import viewpoints as V                                # noqa: E402
from build_track import terrain_sampler               # noqa: E402

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def road(pts, grade):
    """Road through the dense points pts, resampled every 2 m, that climbs at grade."""
    pts = np.asarray(pts, float)
    s0 = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    s = np.arange(0, s0[-1], 2.0)
    xy = np.column_stack([np.interp(s, s0, pts[:, 0]), np.interp(s, s0, pts[:, 1])])
    t = np.gradient(xy, axis=0)
    t /= np.linalg.norm(t, axis=1)[:, None]
    n, z = len(s), 100 + grade * s
    return SimpleNamespace(ref="X-1", xy=xy, s=s, t=t, left=np.column_stack([-t[:, 1], t[:, 0]]), z=z, hw=3.5, hwv=np.full(n, 3.5),
                           tree=cKDTree(xy), keep=np.ones(n, bool), free=np.zeros(n, int), no_verge=np.zeros(n, bool),
                           no_rail=np.zeros(n, bool), edge_z=lambda i, side: z[i] - 0.05)


def hairpin(grade, mirror=1):
    a = np.linspace(-np.pi / 2, np.pi / 2, 60)
    p = np.vstack([[(x, 80.0) for x in range(60, 180)], np.column_stack([180 + 20 * np.cos(a), 100 + 20 * np.sin(a)]),
                   [(x, 120.0) for x in range(180, 60, -1)]])
    return road(np.column_stack([p[:, 0], 100 + mirror * (p[:, 1] - 100)]), grade)


def run(st, ring, res):
    V._V = dict(add=[np.asarray(ring, float) + [V.X0, V.Y0]])
    vp = V.Pads([st])
    g = np.linspace(0, 250, int(250 / res) + 1)
    X, Y = np.meshgrid(g, g)
    tiles = [(0.0, 0.0, res, X, Y, np.interp(Y, [80, 120], sorted([st.z[10], st.z[-10]])) + 1.5)]
    pads, walls = vp.meshes(tiles)
    vp.terrain(tiles)
    return vp, pads, walls, terrain_sampler(tiles)


def border(T):
    """Edges of only one triangle (n, 2)."""
    e = np.sort(np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
    u, n = np.unique(e, axis=0, return_counts=True)
    return u[n == 1]


tmp = Path(tempfile.mkdtemp()) / "viewpoints.json"
tmp.write_text('{"elements": []}', encoding="utf-8")
V.FILE = tmp
INSIDE = [(145, 90), (190, 90), (190, 110), (145, 110)]
for name, st in (("climbs", hairpin(0.08)), ("mirrored", hairpin(0.08, -1)), ("goes down", hairpin(-0.08))):
    for res in (2.5, 5.0):
        print(f"hairpin that {name}, terrain every {res} m")
        vp, pads, walls, tz = run(st, INSIDE, res)
        p = vp.pads[0]
        steps = [e for e in p["steps"] if len(e["inner"])]
        check(len(pads) == 1 and len(steps) == 1 and len(vp.step_report()) == 1, "one flat area with one step")
        e, (P, _, T, _) = steps[0], pads[0]
        h = e["hi"] - e["lo"]
        check(4 < h.max() < 12 and np.abs(e["inner"][h > 0.1, 1] - 100).max() < 0.3, f"step of {h.max():.1f} m, halfway between the arms")
        q = P[T]
        c = q.mean(1)
        away = np.linalg.norm(c[:, None, :2] - e["inner"][None, h < 0.02], axis=2).min(1) > V.STEP_EASE
        run_ = np.linalg.norm(q[:, :, :2] - np.roll(q[:, :, :2], 1, 1), axis=2).max(1)
        g = np.ptp(q[:, :, 2], axis=1) / run_
        check(g[away].max() < 0.3 and g.max() < 0.7, f"no triangle joins both levels (steepest {g[away].max():.2f}; at the start {g.max():.2f})")
        b = P[border(T)].mean(1)[:, :2]                    # its open edges: outline, asphalt or the step. Any other is a hole
        hull = np.vstack([np.linspace(u, v, 200) for u, v in zip(p["hull"], np.roll(p["hull"], -1, 0))])
        d = np.min([cKDTree(hull).query(b)[0], st.tree.query(b)[0] - 3.5, cKDTree(e["xy"]).query(b)[0]], axis=0)
        check(d.max() < 0.6, f"no holes (open edge at {d.max():.2f} m at most from the outline, the asphalt or the step)")
        pts = np.vstack([P, c] + [(P[T[:, i]] + P[T[:, j]]) / 2 for i, j in ((0, 1), (1, 2), (2, 0))])
        far = np.linalg.norm(pts[:, None, :2] - e["inner"][None, h < 0.02], axis=2).min(1) > V.STEP_EASE + 2
        far &= st.tree.query(pts[:, :2])[0] > 3.5 + 6.0    # by the asphalt the terrain is build_terrain's, not this invented one
        gap = (pts[:, 2] - tz(pts[:, 0], pts[:, 1]))[far]  # around the start, clamp_under_roads lowers it
        check(gap.min() > 0, f"terrain under the flat area ({gap.min():.2f} m at least)")
        w = [x[2] for x in walls if len(x[2]) and cKDTree(x[2][:, :2]).query(e["inner"][h > 1])[0].max() < 0.6]
        check(len(w) == 1 and w[0][:, 2].min() < e["lo"].min() + 0.1 and abs(w[0][:, 2].max() - e["hi"].max() - V.WALL_H) < 0.05,
              "one wall along the step, from the lower level to 0.6 m over the upper one")
        end = e["inner"][0 if h[0] > h[-1] else -1]
        # outside the upper level, next to the corner, the terrain is low: a wall down to it closes that side
        side = [x[2] for x in walls if not any(x[2] is y for y in w)]
        near = [x for x in side if np.linalg.norm(x[:, :2] - end, axis=1).min() < 0.5 and x[:, 2].min() <= e["lo"].max() + 0.1]
        check(len(near) >= 1, "the wall goes on round the corner, down to the lower level")
        for pts_, n_, z_ in vp.edges():
            check(np.abs(np.diff(z_)).max() < 0.3, "strip of earth without jumps")

print("no step")
for name, st, ring in (("flat hairpin", hairpin(0.0), INSIDE),
                       ("straight road", road([(20, 100), (230, 100)], 0.08), [(100, 106), (130, 106), (130, 120), (100, 120)])):
    vp, pads, walls, tz = run(st, ring, 5.0)
    check(len(pads) == 1 and not vp.pads[0]["steps"] and not vp.step_report() and len(vp.step_points()) == 0, name)

print("ALL OK" if not bad else f"{bad} FAILED")
sys.exit(bool(bad))
