"""3D views of each bridge and tunnel of the compiled track (to review without opening AC).

Usage:  .venv\\Scripts\\python.exe tools\\struct_views.py [--map <id>] [--only <n,n,...>]
Reads the KN5 files of maps/<id>/build/track/<TRACK_ID>/ and the profiles of build/profiles.npz; draws the terrain,
the carriageway and the meshes of structures.py around each structure in out/structures_3d/<n>_<kind>.png.
"""
from __future__ import annotations

import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

import build_track as bt
import kn5
import structures as SX

COL = [("1GRASS", (0.55, 0.60, 0.38)), ("1DIRT", (0.60, 0.52, 0.40)), ("1ROAD_TUN", (0.18, 0.18, 0.18)), ("1ROAD_STR", (0.55, 0.55, 0.53)),
       ("1ROAD", (0.25, 0.25, 0.25)), ("1WALL_STR_tunnel", (0.50, 0.50, 0.50)), ("1WALL_STR_portal", (0.78, 0.76, 0.70)),
       ("1WALL_STR", (0.80, 0.80, 0.78)), ("STR", (0.72, 0.72, 0.70)), ("SVZ_TLAMP", (1.0, 0.85, 0.5)), ("WATER", (0.25, 0.45, 0.60))]


def colour(name):
    for p, c in COL:
        if name.startswith(p):
            return np.array(c)
    return None


def load_tris():
    """Triangles (n, 3, 3) in local coordinates (x east, y north, z) and their colour, from the world KN5 files."""
    T, C = [], []
    for f in sorted(bt.BUILD.glob(f"{bt.TRACK_ID}*.kn5")):
        if "spawn" in f.name:
            continue
        k = kn5.read(f)
        for nd in k.root.walk():
            if nd.cls != 2 or not nd.visible:
                continue
            c = colour(nd.name)
            if c is None:
                continue
            p = nd.vertices["pos"].astype(float)
            x, y = bt.W(p[:, 0], p[:, 2])
            P = np.column_stack([x, y, p[:, 1]])
            tri = P[nd.indices.reshape(-1, 3).astype(int)]
            T.append(tri); C.append(np.tile(c, (len(tri), 1)))
    return np.concatenate(T), np.concatenate(C)


def strokes_from_profiles():
    prof = np.load(bt.M.BUILD / "profiles.npz")
    strokes = []
    for d in bt.NET["strokes"]:
        st = bt.Stroke(d)
        xyz = prof[f"s{st.id}"]
        st.z = xyz[:, 2]
        if xyz.shape[1] > 3:
            st.e = xyz[:, 3]
        strokes.append(st)
    return strokes


def main():
    sample, _ = bt.load_dem()
    strokes = strokes_from_profiles()
    SX.detect(strokes)
    SX.classify(strokes, sample, log=lambda *a: None)
    items = [(st, s_) for st in strokes for s_ in st.structs]
    only = None
    if "--only" in sys.argv:
        only = {int(v) for v in sys.argv[sys.argv.index("--only") + 1].split(",")}
    print(f"{len(items)} structures; reading KN5...")
    T, C = load_tris()
    cen = T.mean(1)
    light = np.array([0.4, -0.5, 0.77]); light /= np.linalg.norm(light)
    out = bt.M.OUT / "structures_3d"
    out.mkdir(parents=True, exist_ok=True)
    views = []
    for n, (st, s_) in enumerate(items):
        if s_.length > 300:                              # long structures: both ends
            views += [(n, st, s_, s_.i0 + 20, 70.0, "a"), (n, st, s_, s_.i1 - 20, 70.0, "b")]
        else:
            views.append((n, st, s_, (s_.i0 + s_.i1) // 2, s_.length / 2 + 30, ""))
    for n, st, s_, im, half, tag in views:
        if only is not None and n not in only:
            continue
        p0, t = st.xy[im], st.t[im]
        lf = np.array([-t[1], t[0]])
        a = (cen[:, :2] - p0) @ t; b = (cen[:, :2] - p0) @ lf
        zc = float(st.z[im])
        sel = (np.abs(a) < half) & (np.abs(b) < 30) & (cen[:, 2] > zc - 40) & (cen[:, 2] < zc + 45)
        tri, col = T[sel], C[sel]
        nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
        shade = 0.35 + 0.65 * np.abs(nrm @ light)
        fc = np.clip(col * shade[:, None], 0, 1)
        fig = plt.figure(figsize=(16, 7))
        heading = np.degrees(np.arctan2(t[1], t[0]))
        for k_, (elev, azim, ttl) in enumerate(((18, heading - 90, "side"), (12, heading + 180 - 25, "front"))):
            ax = fig.add_subplot(1, 2, k_ + 1, projection="3d")
            ax.add_collection3d(Poly3DCollection(tri, facecolors=fc, edgecolors="none"))
            lo, hi = tri.reshape(-1, 3).min(0), tri.reshape(-1, 3).max(0)
            ax.set_xlim(lo[0], hi[0]); ax.set_ylim(lo[1], hi[1]); ax.set_zlim(lo[2], hi[2])
            ax.set_box_aspect((hi[0] - lo[0], hi[1] - lo[1], max(hi[2] - lo[2], 1.0)))
            ax.view_init(elev=elev, azim=azim)
            ax.set_axis_off()
            ax.set_title(ttl, fontsize=9)
        x, y = s_.utm()
        fig.suptitle(f"{n}: {s_.kind} {st.ref} {s_.name} · {s_.length:.0f} m · UTM {x:.0f} {y:.0f}", fontsize=11)
        fig.tight_layout()
        f = out / f"{n:02d}{tag}_{s_.kind}.png"
        fig.savefig(f, dpi=80)
        plt.close(fig)
        print(f"  {f.name}: {len(tri)} triangles")


if __name__ == "__main__":
    main()
