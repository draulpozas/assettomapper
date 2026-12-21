"""Numbered 3D views of each junction of the compiled track (to review without opening AC and say «number 4 is wrong»).

Usage:  .venv\\Scripts\\python.exe tools\\junction_views.py [--map <id>] [--only <n,n,...>] [--r <m>] [--check]
Reads the KN5 files of maps/<id>/build/track/<TRACK_ID>/ and network.json; every node where some road ends is a
junction, numbered from south to north. Writes:
  out/junctions_index.png    plan of the network with the number of each junction
  out/junctions_3d/<n>.png   shaded plan, oblique view and low view with the relief x3 (steps and bumps)
and lists each junction with its roads and its UTM on screen.
With --check, instead of the views, it measures each junction on the compiled mesh (25 cm grid, 22 m around) and
writes out/junctions_check.txt and out/junctions_check/<n>.png:
  holes       m² without asphalt surrounded by asphalt (slits a wheel can drop into)
  asphalt     max step on the asphalt surface (jump between points 25 cm apart minus the slope next to it)
  ground      max step on the whole drivable surface (asphalt, verges and terrain) closer than 12 m to the junction
  >10cm m     approximate length of steps of more than 10 cm (asphalt or ground)
  void        m² without any surface (holes in the world) closer than 12 m to the junction
With --curves, the same at the apex of each tight bend (radius < 60 m, away from junctions): out/curves_check.txt
and out/curves_check/<n>.png.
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

COL = [("1GRASS", (0.55, 0.60, 0.38)), ("1DIRT", (0.60, 0.52, 0.40)), ("1VERGE", (0.62, 0.58, 0.45)), ("1SHOULDER", (0.62, 0.58, 0.45)),
       ("1ROAD_TUN", (0.18, 0.18, 0.18)), ("1ROAD_STR", (0.55, 0.55, 0.53)), ("1ROAD", (0.25, 0.25, 0.25)),
       ("1KERB", (0.85, 0.85, 0.85)), ("1WALL", (0.80, 0.80, 0.78)), ("STR", (0.72, 0.72, 0.70)),
       ("TALUD", (0.60, 0.52, 0.40)), ("MARK", (0.95, 0.95, 0.95)), ("LINE", (0.95, 0.95, 0.95))]


def colour(name):
    for p, c in COL:
        if name.upper().startswith(p):
            return np.array(c)
    return None


def load_tris():
    """Triangles (n, 3, 3) in local coordinates (x east, y north, z), colour and whether they are carriageway."""
    T, C, R = [], [], []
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
            R.append(np.full(len(tri), nd.name.upper().startswith("1ROAD")))
    return np.concatenate(T), np.concatenate(C), np.concatenate(R)


def load_named():
    """Triangles (n, 3, 3) in local coordinates and the name of their mesh, drivable surfaces only."""
    T, N = [], []
    for f in sorted(bt.BUILD.glob(f"{bt.TRACK_ID}*.kn5")):
        if "spawn" in f.name:
            continue
        for nd in kn5.read(f).root.walk():
            nm = nd.name.upper()
            if nd.cls != 2 or not (nm.startswith(("1ROAD", "1GRASS", "1DIRT"))):
                continue
            p = nd.vertices["pos"].astype(float)
            x, y = bt.W(p[:, 0], p[:, 2])
            tri = np.column_stack([x, y, p[:, 1]])[nd.indices.reshape(-1, 3).astype(int)]
            T.append(tri); N += [nm] * len(tri)
    return np.concatenate(T), np.array(N)


def raster(tri, x, y, r, h=0.25, ids=None):
    """Maximum height of the triangles on a grid of step h around (x, y): (gx, gy, Z, I) with -inf where there is no
    surface and I = ids of the top triangle (-1 without surface)."""
    gx = np.arange(x - r, x + r + 1e-9, h); gy = np.arange(y - r, y + r + 1e-9, h)
    Z = np.full((len(gy), len(gx)), -np.inf); I = np.full(Z.shape, -1)
    ids = np.zeros(len(tri), int) if ids is None else ids
    for t, id_ in zip(tri, ids):
        lo, hi = t[:, :2].min(0), t[:, :2].max(0)
        i0, i1 = np.searchsorted(gx, lo[0]), np.searchsorted(gx, hi[0], "right")
        j0, j1 = np.searchsorted(gy, lo[1]), np.searchsorted(gy, hi[1], "right")
        if i1 <= i0 or j1 <= j0:
            continue
        X, Y = np.meshgrid(gx[i0:i1], gy[j0:j1])
        a, b, c = t
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-9:
            continue                                            # vertical triangle (skirts)
        l1 = ((b[1] - c[1]) * (X - c[0]) + (c[0] - b[0]) * (Y - c[1])) / den
        l2 = ((c[1] - a[1]) * (X - c[0]) + (a[0] - c[0]) * (Y - c[1])) / den
        l3 = 1 - l1 - l2
        ins = (l1 >= -1e-6) & (l2 >= -1e-6) & (l3 >= -1e-6)
        z = l1 * a[2] + l2 * b[2] + l3 * c[2]
        sub = Z[j0:j1, i0:i1]
        up = ins & (z > sub)
        Z[j0:j1, i0:i1] = np.where(up, z, sub)
        I[j0:j1, i0:i1] = np.where(up, id_, I[j0:j1, i0:i1])
    return gx, gy, Z, I


def step2(Z):
    """Step per cell: jump between neighbours h apart that exceeds the slope of those next to them
    (|z1 - z0| - max(|z0 - z-1|, |z2 - z1|)): a slope, the crown or the foot of an embankment do not count."""
    out = np.zeros(Z.shape)
    for ax in (0, 1):
        n = Z.shape[ax]
        a, b, c, d = (np.take(Z, range(k, n - 3 + k), axis=ax) for k in range(4))
        ok = np.isfinite(b) & np.isfinite(c)
        jump = np.abs(c - b)
        side = np.fmax(np.where(np.isfinite(a), np.abs(b - a), np.nan), np.where(np.isfinite(d), np.abs(d - c), np.nan))
        st = np.where(ok, jump - np.nan_to_num(side, nan=0.0), 0.0)
        sl = [slice(None)] * 2; sl[ax] = slice(1, -2)
        out[tuple(sl)] = np.maximum(out[tuple(sl)], st)
    return out


def check(js, r=22.0, h=0.25, name="junctions_check", what_="junction"):
    from scipy.ndimage import binary_closing
    T, N = load_named()
    names, nid = np.unique(N, return_inverse=True)
    cen = T[:, :, :2].mean(1)
    road = np.char.startswith(N, "1ROAD") & ~np.char.startswith(N, "1ROAD_STR") & ~np.char.startswith(N, "1ROAD_TUN")
    x0, y0 = bt.M.WIN["x0"], bt.M.WIN["y0"]
    out = bt.M.OUT / name
    out.mkdir(parents=True, exist_ok=True)
    lines = [f"{'n':>3} {'roads':32s} {'holes m²':>9} {'asphalt cm':>10} {'ground cm':>9} {'>10cm m':>8} {'void m²':>9}   worst step"]
    for n, x, y, refs in js:
        sel = np.hypot(cen[:, 0] - x, cen[:, 1] - y) < r + 6
        gx, gy, ZA, _ = raster(T[sel & road], x, y, r, h)
        _, _, ZG, IG = raster(T[sel], x, y, r, h, nid[sel])
        zc = np.nanmedian(np.where(np.isfinite(ZA), ZA, np.nan)) if np.isfinite(ZA).any() else 0.0
        low = ZG < zc - 25                                          # the lower road at a grade separation
        ZG = np.where(low, -np.inf, ZG); IG = np.where(low, -1, IG)
        asp = np.isfinite(ZA)
        holes = binary_closing(asp, np.ones((5, 5)), border_value=0) & ~asp
        sa = step2(np.where(asp, ZA, np.nan))
        X, Y = np.meshgrid(gx, gy)
        near = np.hypot(X - x, Y - y) < 12
        sg = np.where(near, step2(np.where(np.isfinite(ZG), ZG, np.nan)), 0)
        void = near & ~np.isfinite(ZG)
        k = np.unravel_index(np.argmax(np.maximum(sa, sg)), sa.shape)
        nb = {IG[k]} | {IG[min(k[0] + 1, IG.shape[0] - 1), k[1]], IG[k[0], min(k[1] + 1, IG.shape[1] - 1)]}
        what = " / ".join(sorted(names[i] for i in nb if i >= 0))
        lines.append(f"{n:3d} {' / '.join(refs)[:32]:32s} {holes.sum() * h * h:9.2f} {sa.max() * 100:10.1f} "
                     f"{sg.max() * 100:9.1f} {((sg > 0.10) | (sa > 0.10)).sum() * h:8.1f} {void.sum() * h * h:9.2f}   UTM {gx[k[1]] + x0:.1f} {gy[k[0]] + y0:.1f} {what}")
        print(lines[-1], flush=True)
        fig, axs = plt.subplots(1, 2, figsize=(16, 8))
        for ax, S_, ttl in ((axs[0], np.where(asp, sa, np.nan), "asphalt"), (axs[1], np.where(near, sg, np.nan), "ground")):
            ax.pcolormesh(gx, gy, np.where(np.isfinite(ZG), 0.0, np.nan), cmap="Greys", vmin=-1, vmax=1, shading="nearest")
            ax.contour(gx, gy, asp.astype(float), [0.5], colors="k", linewidths=0.6)
            im = ax.pcolormesh(gx, gy, np.where(S_ > 0.02, S_ * 100, np.nan), cmap="inferno_r", vmin=0, vmax=30, shading="nearest")
            ax.contourf(gx, gy, holes.astype(float), [0.5, 1.5], colors="c")
            ax.set_aspect("equal"); ax.set_title(f"{ttl}: steps > 2 cm (cm), holes in cyan")
        fig.colorbar(im, ax=axs, shrink=0.7)
        fig.suptitle(f"{what_} {n}: {' / '.join(refs)}")
        fig.savefig(out / f"{n:02d}.png", dpi=70); plt.close(fig)
    (bt.M.OUT / f"{name}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def junctions():
    """[(n, x, y, [refs])]: nodes where some road ends, from south to north."""
    net = bt.NET
    pos = {n["id"]: (n["x"], n["y"]) for n in net["nodes"]}
    refs = {}
    for s in net["strokes"]:
        for e in s["ends"]:
            if isinstance(e, int):
                refs.setdefault(e, set()).add(s["ref"])
    # roads that pass through the node (the main road does not end there)
    for e in list(refs):
        p = np.array(pos[e])
        for s in net["strokes"]:
            q = np.array(s["pts"])
            if np.min(np.linalg.norm(q - p, axis=1)) < 12:
                refs[e].add(s["ref"])
    refs = {e: r for e, r in refs.items() if len(r) > 1}           # no joins of roundabout arcs or splices
    ids = sorted(refs, key=lambda e: (round(pos[e][1] / 50), pos[e][0]))
    return [(k + 1, *pos[e], sorted(refs[e])) for k, e in enumerate(ids)]


def curves(js, rmax=60.0, gap=60.0, away=30.0):
    """[(n, x, y, [ref, radius])]: apexes of the tight bends (radius < rmax m) of each road, at least gap m apart and
    more than away m from a junction, from south to north."""
    jp = np.array([(x, y) for _, x, y, _ in js]) if js else np.zeros((0, 2))
    out = []
    for d in bt.NET["strokes"]:
        st = bt.Stroke(d)
        rad = 1 / np.maximum(np.abs(st.k), 1e-6)
        taken = []
        for i in np.argsort(rad):
            if rad[i] >= rmax:
                break
            p = st.xy[i]
            if any(abs(st.s[i] - st.s[j]) < gap for j in taken):
                continue
            if len(jp) and np.min(np.linalg.norm(jp - p, axis=1)) < away:
                continue
            taken.append(i); out.append((float(p[0]), float(p[1]), [st.ref, f"r {rad[i]:.0f} m"]))
    out.sort(key=lambda c: (round(c[1] / 50), c[0]))
    return [(k + 1, x, y, r_) for k, (x, y, r_) in enumerate(out)]


def overview(js):
    fig, ax = plt.subplots(figsize=(12, 12 * bt.M.WIN["h"] / bt.M.WIN["w"]), dpi=110)
    for s in bt.NET["strokes"]:
        p = np.array(s["pts"])
        ax.plot(*p.T, "-", color="#333", lw=1.6)
    for n, x, y, refs in js:
        ax.plot(x, y, "o", ms=13, mfc="#ffd54a", mec="k")
        ax.text(x, y, str(n), ha="center", va="center", fontsize=7, weight="bold")
    ax.set_aspect("equal"); ax.set_xlim(0, bt.M.WIN["w"]); ax.set_ylim(0, bt.M.WIN["h"]); ax.grid(alpha=0.2)
    ax.set_title(f"{bt.M.MAP_ID}: numbered junctions (views in out/junctions_3d/)")
    fig.tight_layout()
    fig.savefig(bt.M.OUT / "junctions_index.png")
    plt.close(fig)


def main():
    r = float(sys.argv[sys.argv.index("--r") + 1]) if "--r" in sys.argv else 45.0
    only = None
    if "--only" in sys.argv:
        only = {int(v) for v in sys.argv[sys.argv.index("--only") + 1].split(",")}
    js = junctions()
    if "--curves" in sys.argv:
        cs = curves(js)
        check([c for c in cs if only is None or c[0] in only], name="curves_check", what_="bend")
        return
    if "--check" in sys.argv:
        check([j for j in js if only is None or j[0] in only])
        return
    overview(js)
    print(f"{len(js)} junctions; reading KN5...")
    T, C, R = load_tris()
    cen = T.mean(1)
    light = np.array([0.4, -0.5, 0.77]); light /= np.linalg.norm(light)
    out = bt.M.OUT / "junctions_3d"
    out.mkdir(parents=True, exist_ok=True)
    x0, y0 = bt.M.WIN["x0"], bt.M.WIN["y0"]
    for n, x, y, refs in js:
        print(f"  {n:2d}: {' / '.join(refs):40s} UTM {x + x0:.0f} {y + y0:.0f}")
        if only is not None and n not in only:
            continue
        d = np.hypot(cen[:, 0] - x, cen[:, 1] - y)
        sel = d < r
        if not sel.any():
            continue
        zr = cen[sel & R, 2] if (sel & R).any() else cen[sel, 2]
        zc = float(np.median(zr))
        sel &= (cen[:, 2] > zc - 30) & (cen[:, 2] < zc + 30)
        tri, col = T[sel], C[sel]
        nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
        shade = 0.35 + 0.65 * np.abs(nrm @ light)
        fc = np.clip(col * shade[:, None], 0, 1)
        fig = plt.figure(figsize=(21, 7))
        for k_, (elev, azim, ex, ttl) in enumerate(((90, -90, 1, "plan"), (35, -60, 1, "oblique"),
                                                    (8, -60, 3, "low, relief x3"))):
            ax = fig.add_subplot(1, 3, k_ + 1, projection="3d")
            tz = tri.copy(); tz[..., 2] = zc + (tz[..., 2] - zc) * ex
            ax.add_collection3d(Poly3DCollection(tz, facecolors=fc, edgecolors="none"))
            lo, hi = tz.reshape(-1, 3).min(0), tz.reshape(-1, 3).max(0)
            ax.set_xlim(lo[0], hi[0]); ax.set_ylim(lo[1], hi[1]); ax.set_zlim(lo[2], hi[2])
            ax.set_box_aspect((hi[0] - lo[0], hi[1] - lo[1], max(hi[2] - lo[2], 1.0)))
            ax.view_init(elev=elev, azim=azim)
            ax.set_axis_off()
            ax.set_title(ttl, fontsize=10)
        fig.suptitle(f"junction {n}: {' / '.join(refs)} · UTM {x + x0:.0f} {y + y0:.0f}", fontsize=12)
        fig.tight_layout()
        fig.savefig(out / f"{n:02d}.png", dpi=70)
        plt.close(fig)


if __name__ == "__main__":
    main()
