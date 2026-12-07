"""Mapa de carreteras candidatas a añadir: red actual + propuestas (las pedidas) + resto de vías asfaltadas
con código dentro de la ventana, con su longitud, + vías asfaltadas SIN código (secundarias y terciarias, y las
sin clasificar marcadas como asfaltadas en OSM), que suelen ser los enlaces entre las que tienen código. Las sin
código se agrupan por nombre o, sin nombre, por tramos conectados; se rotulan las de más de 1 km.
CANDIDATES["unnumbered"] = False en la config las quita. Las vías sin ref cuyo nombre es "Strada provinciale N"
(Italia) cuentan como SPN.

Uso:  .venv\\Scripts\\python.exe tools\\candidates_map.py [--map <id>]
Salida: maps/<id>/out/carreteras_candidatas.png
"""
from __future__ import annotations

import json
import re
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LightSource
from pyproj import Transformer

import mapcfg as M

WIN = M.WIN; W, H = WIN["w"], WIN["h"]
TR = M.to_utm()
HALO = [pe.withStroke(linewidth=3, foreground="white")]
# propuestas (lo pedido: ref -> (etiqueta, color)) y refs que no interesan: maps/<id>/config.py (CANDIDATES)
_CAND = getattr(M.C, "CANDIDATES", None) or {}
PROPOSED = _CAND.get("proposed", {})
SKIP = set(_CAND.get("skip", ()))
UNNUMBERED = _CAND.get("unnumbered", True)
PAVED = {"asphalt", "paved", "concrete", "chipseal", "paving_stones", "sett"}
UNPAVED = {"unpaved", "dirt", "gravel", "ground", "compacted", "fine_gravel", "grass", "sand", "earth", "mud"}


def ref_of(t):
    """ref de OSM (o SPN para «Strada provinciale N» sin ref): mapcfg.osm_ref."""
    return M.osm_ref(t)


def chains(segs):
    """Agrupa polilíneas que comparten extremos (a 1 m) -> listas de polilíneas."""
    parent = list(range(len(segs)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i
    ends = {}
    for i, g in enumerate(segs):
        for q in (g[0], g[-1]):
            k = (round(q[0]), round(q[1]))
            if k in ends:
                parent[find(i)] = find(ends[k])
            else:
                ends[k] = i
    out = defaultdict(list)
    for i, g in enumerate(segs):
        out[find(i)].append(g)
    return list(out.values())


def chain_ends(ch):
    """Extremos libres (grado 1) de un grupo de polilíneas conectadas."""
    cnt = defaultdict(int); pos = {}
    for g in ch:
        for q in (g[0], g[-1]):
            k = (round(q[0]), round(q[1])); cnt[k] += 1; pos[k] = q
    return [pos[k] for k, c in cnt.items() if c == 1]


def urban_test(osm):
    """-> función(polilíneas) = fracción de su longitud dentro de zonas landuse=residential de OSM."""
    from matplotlib.path import Path as MPath
    polys = []
    for e in osm["elements"]:
        t = e.get("tags", {})
        if e["type"] == "way" and t.get("landuse") == "residential" and "geometry" in e and len(e["geometry"]) > 3:
            x, y = TR.transform([g["lon"] for g in e["geometry"]], [g["lat"] for g in e["geometry"]])
            p = np.column_stack([np.array(x) - WIN["x0"], np.array(y) - WIN["y0"]])
            polys.append((MPath(p), p.min(0), p.max(0)))

    # además, densidad de edificios (OSM a menudo no tiene la zona residencial de los cascos urbanos): punto urbano si
    # hay 8 o más edificios a menos de 60 m
    tree = None
    if M.OSM_BUILDINGS.exists():
        from scipy.spatial import cKDTree
        cs = []
        for e in json.loads(M.OSM_BUILDINGS.read_text(encoding="utf-8"))["elements"]:
            if e["type"] == "way" and "building" in e.get("tags", {}) and "geometry" in e:
                g = e["geometry"]
                cs.append((sum(p["lon"] for p in g) / len(g), sum(p["lat"] for p in g) / len(g)))
        if cs:
            x, y = TR.transform([c[0] for c in cs], [c[1] for c in cs])
            tree = cKDTree(np.column_stack([np.array(x) - WIN["x0"], np.array(y) - WIN["y0"]]))

    def frac(ch):
        pts = []
        for g in ch:
            for a, b in zip(g[:-1], g[1:]):
                n = max(1, int(np.linalg.norm(b - a) / 10))
                pts.append(a + (b - a) * (np.arange(n)[:, None] + 0.5) / n)
        if not pts:
            return 0.0
        pts = np.vstack(pts); hit = np.zeros(len(pts), bool)
        if tree is not None:
            hit |= np.array([len(v) for v in tree.query_ball_point(pts, 60.0)]) >= 8
        for path, lo, hi in polys:
            m = ~hit & np.all(pts >= lo, axis=1) & np.all(pts <= hi, axis=1)
            if m.any():
                hit[np.where(m)[0][path.contains_points(pts[m])]] = True
        return hit.mean()
    return frac


def main():
    # mapa nuevo: aún sin network.json -> no hay nada "ya en el mapa"
    net = M.network() if M.NETWORK.exists() else {"strokes": []}
    # ya en el mapa: un trazo de la red puede juntar varias refs (toma el nombre de una), así que cuentan las refs de
    # INCLUDE y, para las vías sin código, la geometría (a menos de 20 m de la red)
    inc = {s["ref"] for s in net["strokes"]} | SKIP | (set(getattr(M.C, "INCLUDE", {})) if net["strokes"] else set())
    from scipy.spatial import cKDTree
    _np = [np.asarray(s["pts"]) for s in net["strokes"]]
    net_tree = cKDTree(np.vstack(_np)) if _np else None
    osm = json.loads(M.OSM.read_text(encoding="utf-8"))
    # vías sin código pedidas por id (WAY_INCLUDE): se dibujan como propuestas con su nombre
    way_inc = {i: name for name, ids in getattr(M.C, "WAY_INCLUDE", {}).items() for i in ids}
    groups = defaultdict(list); places = []
    plain = defaultdict(list)                          # vías asfaltadas sin código: nombre -> polilíneas
    for e in osm["elements"]:
        t = e.get("tags", {})
        if e["type"] == "node" and t.get("place") in ("village", "town", "hamlet"):
            x, y = TR.transform(e["lon"], e["lat"])
            places.append((t["name"].split(" / ")[0], t["place"], x - WIN["x0"], y - WIN["y0"]))
        if e["type"] != "way" or "geometry" not in e:
            continue
        if e["id"] in way_inc and way_inc[e["id"]] not in inc:
            ref = way_inc[e["id"]]
            PROPOSED.setdefault(ref, (ref, "#0050ff"))
        elif t.get("highway") not in ("primary", "secondary", "tertiary", "unclassified"):
            continue
        else:
            ref = ref_of(t)
        sf = t.get("surface", "")
        if t.get("highway") == "unclassified" and ref not in PROPOSED:
            if not (UNNUMBERED and sf in PAVED and e["id"] not in way_inc):
                continue
            ref = ""
        if ref in inc:
            continue
        if not ref and (not UNNUMBERED or sf in UNPAVED or e["id"] in way_inc
                        or t.get("access") in ("private", "no")):
            continue
        x, y = TR.transform([g["lon"] for g in e["geometry"]], [g["lat"] for g in e["geometry"]])
        g = np.column_stack([np.array(x) - WIN["x0"], np.array(y) - WIN["y0"]])
        if ref:
            groups[ref].append(g)
        else:
            plain[t.get("name", "").strip()].append(g)

    meta = json.loads(M.DEM_META.read_text(encoding="utf-8"))
    h = np.load(M.DEM_NPY)[::5, ::5]; res = meta["res"] * 5
    ext = (meta["x0"] - WIN["x0"], meta["x0"] - WIN["x0"] + h.shape[1] * res, meta["y0"] - WIN["y0"], meta["y0"] - WIN["y0"] + h.shape[0] * res)
    fig = plt.figure(figsize=(27, 14.2), dpi=120)
    ax = fig.add_axes([0.01, 0.05, 0.98, 0.89])
    t_ = np.clip((h - 420) / 930, 0, 1)[..., None]
    base = np.array([0.94, 0.91, 0.80]) * (1 - t_) + np.array([0.80, 0.80, 0.76]) * t_
    ax.imshow(LightSource(315, 38).shade_rgb(base, h, vert_exag=2, dx=res, dy=res, blend_mode="soft"), origin="lower", extent=ext)
    for s in net["strokes"]:
        p = np.array(s["pts"])
        ax.plot(p[:, 0], p[:, 1], color="#444", lw=3.2, solid_capstyle="round", zorder=3)
    # candidatas
    lines = []
    for ref, segs in sorted(groups.items()):
        L = sum(np.linalg.norm(np.diff(g[(g[:, 0] > 0) & (g[:, 0] < W) & (g[:, 1] > 0) & (g[:, 1] < H)], axis=0), axis=1).sum() for g in segs)
        if L < 400:
            continue
        prop = ref in PROPOSED
        col = PROPOSED[ref][1] if prop else "#e08a00"
        for g in segs:
            ax.plot(g[:, 0], g[:, 1], color="white", lw=6 if prop else 4.2, zorder=4)
            ax.plot(g[:, 0], g[:, 1], color=col, lw=4 if prop else 2.4, ls="-" if prop else (0, (4, 2)), zorder=5)
        big = max(segs, key=len); m = big[len(big) // 2]
        if 0 < m[0] < W and 0 < m[1] < H:
            ax.text(m[0], m[1], f"{ref}\n{L / 1000:.1f} km", fontsize=10 if prop else 8.5, weight="bold" if prop else "normal",
                    ha="center", va="center", zorder=8, bbox=dict(boxstyle="round,pad=0.25", fc="white", ec=col, lw=1.6 if prop else 1))
        lines.append((ref, L, prop))
    # sin código: por nombre y tramos conectados. Las calles de pueblo (la mitad o más dentro de landuse=residential de
    # OSM) no se dibujan: no son enlaces entre carreteras
    inside = lambda g: np.linalg.norm(np.diff(g[(g[:, 0] > 0) & (g[:, 0] < W) & (g[:, 1] > 0) & (g[:, 1] < H)], axis=0), axis=1).sum()
    urban = urban_test(osm)
    plain_lines = []; n_urban = 0
    for name, segs in plain.items():
        for ch in chains(segs):
            if net_tree is not None and np.mean(net_tree.query(np.vstack(ch))[0] < 20) > 0.7:
                continue                               # ya en la red (LINKS)
            if urban(ch) >= 0.5:
                n_urban += 1
                continue
            L = sum(inside(g) for g in ch)
            for g in ch:
                ax.plot(g[:, 0], g[:, 1], color="white", lw=3.4, zorder=3.5)
                ax.plot(g[:, 0], g[:, 1], color="#1a8a3a", lw=1.8, zorder=4.5)
            if L >= 1000:
                big = max(ch, key=lambda g: inside(g)); m = big[len(big) // 2]
                if 0 < m[0] < W and 0 < m[1] < H:
                    ax.text(m[0], m[1], (name or "sin nombre") + f"\n{L / 1000:.1f} km", fontsize=7, color="#0d5a24",
                            ha="center", va="center", zorder=7.5,
                            bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="#1a8a3a", lw=0.8, alpha=0.85))
                ends = chain_ends(ch)
                plain_lines.append((name or "sin nombre", L, " ".join(f"({q[0] + WIN['x0']:.0f}, {q[1] + WIN['y0']:.0f})" for q in ends)))
    for name, kind, x, y in places:
        if -200 < x < W + 200 and -200 < y < H + 200:
            ax.plot(x, y, "o", color="#222", ms=4 if kind == "hamlet" else 6, zorder=6)
            ax.text(x + 120, y + 120, name, fontsize=11 if kind != "hamlet" else 8.5, weight="bold" if kind != "hamlet" else "normal",
                    zorder=7, path_effects=HALO)
    ax.add_patch(plt.Rectangle((0, 0), W, H, fill=False, ec="#b00020", lw=2.5, zorder=9))
    ax.set_xlim(-600, W + 1800); ax.set_ylim(-600, H + 600); ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
    from matplotlib.lines import Line2D
    leg = [Line2D([], [], color="#444", lw=4, label="Ya en el mapa")]
    leg += [Line2D([], [], color=c, lw=4, label=f"Propuesta: {lab} ({ref})") for ref, (lab, c) in PROPOSED.items()]
    leg += [Line2D([], [], color="#e08a00", lw=2.4, ls=(0, (4, 2)), label="Otras vías con código, no incluidas")]
    if UNNUMBERED:
        leg += [Line2D([], [], color="#1a8a3a", lw=1.8, label="Vías asfaltadas sin código (enlaces)")]
    leg += [
           Line2D([], [], color="#b00020", lw=2.5, label="Límite del mapa")]
    ax.legend(handles=leg, loc="lower right", fontsize=11, framealpha=0.92)
    fig.suptitle(f"{M.C.TRACK_NAME} — carreteras candidatas a añadir", fontsize=20, weight="bold", y=0.985)
    out = M.OUT / "carreteras_candidatas.png"
    fig.savefig(out, dpi=120)
    for ref, L, prop in sorted(lines, key=lambda r: (not r[2], -r[1])):
        print(f"{'PROPUESTA' if prop else '         '} {ref:8} {L / 1000:4.1f} km")
    if plain_lines:
        print(f"sin código (1 km o más; {n_urban} tramos de calle de pueblo omitidos), con sus extremos UTM:")
        for name, L, ends in sorted(plain_lines, key=lambda r: -r[1]):
            print(f"          {name[:40]:40} {L / 1000:4.1f} km  {ends}")
    print("mapa:", out)


if __name__ == "__main__":
    main()
