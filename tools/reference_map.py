"""Reference map of the active map: shaded relief, simplified land cover (vineyard, forest, farmland), rivers,
villages with their buildings, drivable roads with their code, passes, AI loop, layouts and map ends.

Usage:  .venv\\Scripts\\python.exe tools\\reference_map.py
Output: maps/<id>/out/reference_map.png
"""
from __future__ import annotations

import json
import textwrap

import matplotlib

matplotlib.use("Agg")
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.colors import LightSource
from pyproj import Transformer
from scipy.ndimage import gaussian_filter, zoom

import build_track as bt
import layouts as lay
import providers

ROOT = bt.ROOT
WIN = bt.WIN
W, H = WIN["w"], WIN["h"]
OUT = bt.M.OUT / "reference_map.png"
TR = bt.M.to_utm()
HALO = [pe.withStroke(linewidth=3, foreground="white")]


def loc(lon, lat):
    x, y = TR.transform(lon, lat)
    return np.asarray(x) - WIN["x0"], np.asarray(y) - WIN["y0"]


def strokes_with_profiles():
    if not (bt.M.BUILD / "profiles.npz").exists():
        raise SystemExit(f"{bt.M.BUILD / 'profiles.npz'} does not exist: run build_track.py first "
                         "(the reference map is drawn from the profiles it saves)")
    prof = np.load(bt.M.BUILD / "profiles.npz")
    out = []
    for d in bt.NET["strokes"]:
        st = bt.Stroke(d)
        x = prof[f"s{st.id}"]
        st.z = x[:, 2]
        st.e = x[:, 3] if x.shape[1] > 3 else np.zeros(len(st.xy))
        out.append(st)
    bt.resolve_junctions(out)
    return out


def main():
    strokes = strokes_with_profiles()
    aspect = W / H
    if aspect >= 1.4:
        fig = plt.figure(figsize=(27, 14.6), dpi=130)
        ax = fig.add_axes([0.01, 0.06, 0.98, 0.88])
        legend_out = False
    else:                                          # narrow window: map on the left, legend on the right
        fh = 18.0
        aw = fh * 0.88 * aspect
        fw = aw + 7.5
        fig = plt.figure(figsize=(fw, fh), dpi=130)
        ax = fig.add_axes([0.6 / fw, 0.05, aw / fw, 0.88])
        legend_out = True
    # structures (structures.py): dashed tunnels, bridges with an outline, dotted galleries
    import structures as SX
    sample_, _ = bt.load_dem()
    SX.detect(strokes)
    for st in strokes:
        SX.trim_tunnels(st, sample_(st.xy[:, 0], st.xy[:, 1]))
    SX.classify(strokes, sample_, log=lambda *a: None)

    # ---------------------------------------------------------------- relief and land cover
    meta = json.loads(bt.M.DEM_META.read_text(encoding="utf-8"))
    h = np.load(bt.M.DEM_NPY)[::4, ::4]            # 20 m
    res = meta["res"] * 4
    ext = (meta["x0"] - WIN["x0"], meta["x0"] - WIN["x0"] + h.shape[1] * res,
           meta["y0"] - WIN["y0"], meta["y0"] - WIN["y0"] + h.shape[0] * res)
    # sea (island/coast maps): mask from fetch_dem
    sea = None
    if meta.get("sea") and (bt.M.DEM / "sea.npy").exists():
        sea = np.load(bt.M.DEM / "sea.npy")[::4, ::4][: h.shape[0], : h.shape[1]]
    land = h[~sea] if sea is not None else h
    zlo, zhi = float(np.percentile(land, 2)), float(land.max())
    # tint by altitude: golden cereal valley -> brown hills -> grey summits
    t = np.clip((h - zlo) / max(zhi - zlo, 1.0), 0, 1)[..., None]
    low, mid, top = np.array([0.93, 0.88, 0.72]), np.array([0.80, 0.78, 0.66]), np.array([0.86, 0.85, 0.83])
    base = np.where(t < 0.5, low + (mid - low) * (t / 0.5), mid + (top - mid) * ((t - 0.5) / 0.5))
    # forest: density of 3D trees (and their continuation) at 50 m
    trees = np.load(bt.M.BUILD / "trees" / "instances.npz", allow_pickle=True)
    hb, ye, xe = np.histogram2d(trees["y"], trees["x"], bins=[int(H / 50), int(W / 50)], range=[[0, H], [0, W]])
    forest = np.clip(gaussian_filter(hb, 1.2) / 6.0, 0, 1)
    forest = zoom(forest, (h.shape[0] * (H / (ext[3] - ext[2])) / forest.shape[0],
                           h.shape[1] * (W / (ext[1] - ext[0])) / forest.shape[1]), order=1)
    fz = np.zeros(h.shape[:2])
    r0 = int((0 - ext[2]) / res); c0 = int((0 - ext[0]) / res)
    fz[r0:r0 + forest.shape[0], c0:c0 + forest.shape[1]] = forest[: h.shape[0] - r0, : h.shape[1] - c0]
    base = base * (1 - 0.55 * fz[..., None]) + np.array([0.45, 0.58, 0.36]) * 0.55 * fz[..., None]
    # detected vineyard (2 m mask) at 20 m, if the map has vineyards
    has_vines = (bt.M.BUILD / "vines" / "mask.npz").exists() and getattr(bt.M.C, "VINEYARDS", None)
    vm = np.load(bt.M.BUILD / "vines" / "mask.npz") if has_vines else None
    if vm is not None:
        mask = vm["mask"][::-1].astype(np.float32)                                # row 0 = south
        mres = float(vm["res"])
        mz = zoom(gaussian_filter(mask, 3), mres / res, order=1)
        vz = np.zeros(h.shape[:2])
        r1 = int((-1000.0 - ext[2]) / res); c1 = int((float(vm["x0"]) - ext[0]) / res)
        rr = slice(max(r1, 0), min(r1 + mz.shape[0], h.shape[0])); cc = slice(max(c1, 0), min(c1 + mz.shape[1], h.shape[1]))
        vz[rr, cc] = mz[rr.start - r1:rr.stop - r1, cc.start - c1:cc.stop - c1]
        vz = np.clip(vz * 1.4, 0, 1)
        base = base * (1 - 0.5 * vz[..., None]) + np.array([0.72, 0.42, 0.40]) * 0.5 * vz[..., None]
    ls = LightSource(azdeg=315, altdeg=38)
    shaded = ls.shade_rgb(np.clip(base, 0, 1), np.maximum(h, 0), vert_exag=2.2, dx=res, dy=res, blend_mode="soft")
    if sea is not None:                                    # sea: blue, darker with depth
        deep = np.clip(-h / 40.0, 0, 1)[..., None]
        water = np.array([0.66, 0.82, 0.92]) * (1 - deep) + np.array([0.45, 0.66, 0.82]) * deep
        shaded = np.where(sea[..., None], water, shaded)
    ax.imshow(shaded, origin="lower", extent=ext, zorder=0, interpolation="bilinear")
    xs = np.linspace(ext[0], ext[1], h.shape[1]); ys = np.linspace(ext[2], ext[3], h.shape[0])
    hs = gaussian_filter(h, 1.0)
    step = 100 if zhi - zlo > 500 else 50
    big = 500 if zhi - zlo > 900 else 200
    lo_c = max(np.ceil(zlo / step) * step, step)
    ax.contour(xs, ys, hs, levels=np.arange(lo_c, zhi, step), colors="#6b5a45", linewidths=0.25, alpha=0.35, zorder=1)
    cs = ax.contour(xs, ys, hs, levels=np.arange(max(np.ceil(zlo / big) * big, big), zhi, big), colors="#6b5a45",
                    linewidths=0.6, alpha=0.5, zorder=1)
    ax.clabel(cs, fmt="%d m", fontsize=7, colors="#6b5a45")

    # ---------------------------------------------------------------- rivers, villages and buildings
    osm = json.loads(bt.M.OSM.read_text(encoding="utf-8"))
    rivers, resid, places, peaks, lakes = [], [], [], [], []
    for e in osm["elements"]:
        tg = e.get("tags", {})
        if e["type"] == "node":
            x, y = loc(e["lon"], e["lat"])
            if tg.get("place") in ("village", "town", "hamlet") and "name" in tg:
                places.append((tg["name"], tg["place"], float(x), float(y)))
            elif tg.get("natural") == "peak" and tg.get("name") and tg.get("ele"):
                try:
                    peaks.append((tg["name"], float(tg["ele"]), float(x), float(y)))
                except ValueError:
                    pass
            continue
        if "geometry" not in e:
            continue
        g = np.column_stack(loc([p["lon"] for p in e["geometry"]], [p["lat"] for p in e["geometry"]]))
        if tg.get("waterway") in ("river", "stream"):
            rivers.append((tg["waterway"], g))
        elif tg.get("natural") == "water" and len(g) >= 3:
            lakes.append(g)
        elif tg.get("landuse") == "residential" and len(g) >= 3:
            resid.append(g)
    import osm_areas
    import providers.osm as po
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MPath
    areas = json.loads(po.WATER_AREAS.read_text(encoding="utf-8"))["elements"] if po.WATER_AREAS.exists() else []
    for e in areas:                                        # lakes and wide rivers of a relation, with their islands
        outer, inner = osm_areas.rings(e) if e.get("tags", {}).get("type") == "multipolygon" else ([], [])
        rs = []
        for r, way_round in [(r, 1) for r in outer] + [(r, -1) for r in inner]:     # an island turns the other way: a hole
            q = np.column_stack(loc(*np.array(r).T))
            turn = np.dot(q[:-1, 0], q[1:, 1]) - np.dot(q[1:, 0], q[:-1, 1])
            rs.append(MPath(q[::-1] if turn * way_round < 0 else q, closed=True))
        if outer:
            ax.add_patch(PathPatch(MPath.make_compound_path(*rs), facecolor="#9fcbe6", edgecolor="#4a86c5", linewidth=0.6, zorder=2))
    ax.add_collection(PolyCollection(resid, facecolors="#d8cfc4", edgecolors="#b8aa98", linewidths=0.4, zorder=2))
    ax.add_collection(PolyCollection(lakes, facecolors="#9fcbe6", edgecolors="#4a86c5", linewidths=0.6, zorder=2))
    for kind, g in rivers:
        ax.plot(g[:, 0], g[:, 1], color="#4a86c5", lw=1.6 if kind == "river" else 0.6, alpha=0.8, zorder=2)
    bld = json.loads(bt.M.OSM_BUILDINGS.read_text(encoding="utf-8"))
    polys = []
    for e in bld["elements"]:
        if e["type"] == "way" and "building" in e.get("tags", {}) and "geometry" in e:
            polys.append(np.column_stack(loc([p["lon"] for p in e["geometry"]], [p["lat"] for p in e["geometry"]])))
    ax.add_collection(PolyCollection(polys, facecolors="#7a5c48", edgecolors="none", zorder=3))

    # ---------------------------------------------------------------- roads
    nodes = {n["id"]: (n["x"], n["y"]) for n in bt.NET["nodes"]}
    lp = lay.loop_path(strokes, nodes) if getattr(bt.M.C, "AI_LINE", True) and getattr(bt.M.C, "LOOP", None) else None
    if lp is not None:
        ax.plot(lp["xy"][:, 0], lp["xy"][:, 1], color="#7b3fb5", lw=11, alpha=0.28, solid_capstyle="round", zorder=4)
    style = {"primary": ("#c62828", 4.2), "secondary": ("#ef7d00", 3.4), "tertiary": ("#f2c230", 2.6)}
    def masked(st, m):
        x, y = st.xy[:, 0].copy(), st.xy[:, 1].copy()
        m2 = m | np.r_[m[1:], False] | np.r_[False, m[:-1]]         # one row of overlap: no gaps
        x[~m2] = np.nan; y[~m2] = np.nan
        return x, y
    for st in sorted(strokes, key=lambda s_: bt.RANK[s_.cls]):
        col, lw = style[st.cls]
        kind = np.full(len(st.xy), "", dtype=object)
        for s_ in st.structs:
            kind[s_.i0:s_.i1 + 1] = s_.kind
        tun = kind == "tunnel"
        brg = np.isin(kind, ["bridge", "viaduct", "cbridge"])
        gal = kind == "gallery"
        x, y = masked(st, ~tun)
        ax.plot(x, y, color="#3a2a1a", lw=lw + 1.8, solid_capstyle="round", zorder=5)
        ax.plot(x, y, color=col, lw=lw, solid_capstyle="round", zorder=6)
        if tun.any():
            x, y = masked(st, tun)
            ax.plot(x, y, color="white", lw=lw + 1.0, alpha=0.7, zorder=5)
            ax.plot(x, y, color=col, lw=lw * 0.7, ls=(0, (2.5, 2)), zorder=6)
        if brg.any():
            x, y = masked(st, brg)
            ax.plot(x, y, color="black", lw=lw + 4.0, solid_capstyle="butt", zorder=4.9)
        if gal.any():
            x, y = masked(st, gal)
            ax.plot(x, y, color="#555", lw=lw * 0.45, ls=(0, (1, 1.5)), zorder=6.5)
        # road code every ~4 km, rotated with the road
        for s0 in np.arange(1200, st.s[-1] - 600, 4000):
            i = int(np.argmin(np.abs(st.s - s0)))
            ang = np.degrees(np.arctan2(st.t[i, 1], st.t[i, 0]))
            ang = ang - 180 if ang > 90 else ang + 180 if ang < -90 else ang
            ax.text(st.xy[i, 0], st.xy[i, 1], st.ref, rotation=ang, rotation_mode="anchor", ha="center", va="center",
                    fontsize=8, weight="bold", color="#222", zorder=9,
                    bbox=dict(boxstyle="round,pad=0.2", fc="white", ec=col, lw=1.2))
        for kk, n in enumerate(st.ends):
            if n == "mapend":
                p = st.xy[0 if kk == 0 else -1]
                ax.plot(*p, marker="s", color="#b00020", ms=7, mec="white", zorder=8)
    # passes: highest point of each mountain road
    # PASSES: road -> name (the pass is the highest point of the road) or road -> (name, (x, y) UTM of the saddle)
    for ref, name in getattr(bt.M.C, "PASSES", {}).items():
        st = next((s_ for s_ in strokes if s_.ref == ref), None)
        if st is None:
            continue
        if isinstance(name, tuple):
            name, at = name
            i = int(np.argmin(np.linalg.norm(st.xy - (np.array(at) - (WIN["x0"], WIN["y0"])), axis=1)))
        else:
            i = int(np.argmax(st.z))
        ax.plot(*st.xy[i], marker="^", color="#333", ms=10, mec="white", zorder=9)
        ax.text(st.xy[i, 0] + 150, st.xy[i, 1] + 150, f"{name}\n{st.z[i]:.0f} m", fontsize=10, weight="bold",
                color="#222", zorder=10, path_effects=HALO)

    # ---------------------------------------------------------------- villages, peaks and layouts
    for name, kind, x, y in places:
        if not (-300 < x < W + 300 and -300 < y < H + 300):
            continue
        big = kind in ("town", "village")
        ha = "left" if x < 1500 else "right" if x > W - 1500 else "center"
        ax.text(max(x, 80) if ha == "left" else x, y + 120, name.split(" / ")[0], fontsize=12 if big else 9,
                weight="bold" if big else "normal", style="normal" if big else "italic", color="#1d1d1d", ha=ha,
                va="bottom", zorder=10, path_effects=HALO)
    for name, ele, x, y in sorted(peaks, key=lambda p: -p[1])[:12]:
        if 0 < x < W and 0 < y < H and ele > zlo + 0.6 * (zhi - zlo):
            ax.plot(x, y, marker="^", color="#5b4636", ms=6, zorder=9)
            ax.text(x, y - 160, f"{name} {ele:.0f}", fontsize=7, color="#5b4636", ha="center", va="top", zorder=9, path_effects=HALO)
    import kn5
    starts = []
    for key, d in lay.LAYOUTS.items():
        _, p, tdir = lay.spawn_on_road(strokes, key, bt.L, kn5)
        name = d["name"] + (" (default)" if key == lay.DEFAULT_LAYOUT else "")
        for grp in starts:
            if np.linalg.norm(grp[0] - p) < 150:
                grp[2].append(name); break
        else:
            starts.append([p, tdir, [name]])
    for p, tdir, names in starts:
        ax.annotate("", xy=p + tdir * 450, xytext=p, zorder=12,
                    arrowprops=dict(arrowstyle="-|>", color="#0b6e4f", lw=3, mutation_scale=20))
        ax.plot(*p, marker="o", color="#0b6e4f", ms=13, mec="white", mew=2, zorder=12)
        ha = "left" if (legend_out or p[0] < W / 2) else "right"
        # several at the same point: only the short name (without the parenthesis of the route)
        short = [n.split(" (")[0] + (" (default)" if n.endswith("(default)") else "") for n in names]
        txt = ("Layout " + names[0]) if len(names) == 1 else "Layouts:\n" + "\n".join("· " + n for n in short)
        ax.text(p[0] + (250 if ha == "left" else -250), p[1] - 330, txt, fontsize=10, weight="bold", color="#0b6e4f",
                ha=ha, va="top", zorder=12, path_effects=HALO)

    # ---------------------------------------------------------------- frame, scale, legend
    ax.set_xlim(0, W); ax.set_ylim(0, H); ax.set_aspect("equal")
    ax.set_xticks(np.arange(0, W + 1, 1000)); ax.set_yticks(np.arange(0, H + 1, 1000))
    ax.set_xticklabels([f"{(WIN['x0'] + v) / 1000:.0f}" for v in np.arange(0, W + 1, 1000)], fontsize=7)
    ax.set_yticklabels([f"{(WIN['y0'] + v) / 1000:.0f}" for v in np.arange(0, H + 1, 1000)], fontsize=7)
    ax.grid(color="white", alpha=0.25, lw=0.5)
    x0, y0 = 600, 450
    for k in range(5):
        ax.add_patch(plt.Rectangle((x0 + k * 1000, y0), 1000, 120, fc="black" if k % 2 == 0 else "white", ec="black", zorder=13))
    ax.text(x0, y0 + 200, "0", fontsize=9, zorder=13, path_effects=HALO)
    ax.text(x0 + 5000, y0 + 200, "5 km", fontsize=9, zorder=13, path_effects=HALO)
    ax.annotate("N", xy=(W - 500, H - 400), xytext=(W - 500, H - 1300), ha="center", fontsize=16, weight="bold", zorder=13,
                arrowprops=dict(arrowstyle="-|>", color="black", lw=2.5), path_effects=HALO)
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    total = sum(s_.s[-1] for s_ in strokes) / 1000
    classes = {s_.cls for s_ in strokes}
    leg = [Line2D([], [], color=style[c][0], lw=w, label=lab) for c, w, lab in
           (("primary", 5, "National / main"), ("secondary", 4, "Regional / provincial"), ("tertiary", 3, "Local"))
           if c in classes]
    if lp is not None:
        leg += [Line2D([], [], color="#7b3fb5", lw=10, alpha=0.35,
                       label=f"AI loop{' / traffic' if bt.TRAFFIC else ''} ({lp['s'][-1] / 1000:.1f} km)")]
    leg += [
           Line2D([], [], color="#0b6e4f", marker="o", lw=0, ms=10, label="Layout start (arrow: direction)"),
           Line2D([], [], color="#b00020", marker="s", lw=0, ms=8, label="Map end (turning area)"),
           Line2D([], [], color="#333", marker="^", lw=0, ms=9, label="Pass")]
    if vm is not None:
        leg += [Patch(fc="#b86b66", alpha=0.6, label="Vineyard")]
    leg += [Patch(fc="#73945c", alpha=0.7, label="Forest"), Patch(fc="#eee0b8", label="Farmland / scrub"),
            Patch(fc="#7a5c48", label="Buildings")]
    if sea is not None:
        leg += [Patch(fc="#9fcbe6", label="Sea")]
    kinds = {s_.kind for st in strokes for s_ in st.structs}
    if lakes:
        leg += [Patch(fc="#9fcbe6", ec="#4a86c5", label="Lake / reservoir")]
    if "tunnel" in kinds:
        leg += [Line2D([], [], color="#c62828", lw=3, ls=(0, (2.5, 2)), label="Tunnel")]
    if kinds & {"bridge", "viaduct", "cbridge"}:
        leg += [Line2D([], [], color="#c62828", lw=3, path_effects=[pe.withStroke(linewidth=7, foreground="black")],
                       label="Bridge / viaduct")]
    if "gallery" in kinds:
        leg += [Line2D([], [], color="#555", lw=2, ls=(0, (1, 1.5)), label="Covered gallery")]
    # legend in the corner with the least land (on islands, over the sea)
    corners = {"upper left": (slice(-h.shape[0] // 3, None), slice(0, h.shape[1] // 3)),
               "upper right": (slice(-h.shape[0] // 3, None), slice(-h.shape[1] // 3, None)),
               "lower left": (slice(0, h.shape[0] // 3), slice(0, h.shape[1] // 3)),
               "lower right": (slice(0, h.shape[0] // 3), slice(-h.shape[1] // 3, None))}
    where = min(corners, key=lambda k: (h[corners[k]] > 0).mean()) if sea is not None else "lower right"
    if legend_out:
        ax.legend(handles=leg, loc="upper left", bbox_to_anchor=(1.10, 1.0), fontsize=11, framealpha=0.95, ncol=1)
    else:
        ax.legend(handles=leg, loc=where, fontsize=10, framealpha=0.9, ncol=2)
    fig.suptitle(f"{bt.TRACK_NAME} — drivable roads ({total:.0f} km)", fontsize=20, weight="bold", y=0.985)
    code = bt.M.CRS.split(":")[1]
    zone = code[-2:] + ("S" if code.startswith("327") else "N")
    foot = textwrap.fill(f"{providers.credits(' · ')} · UTM coordinates {zone} (km)", int(fig.get_figwidth() / 0.075))      # 9 pt letters
    fig.text(0.5, 0.008, foot, ha="center", va="bottom", fontsize=9, color="#555")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=130)
    print("map:", OUT)


if __name__ == "__main__":
    main()
