"""Cruces de las carreteras del mapa con límites de comunidad (4), provincia (6) y comarca (7), y mapa para elegir
dónde poner carteles de región (REGION_SIGNS en maps/<id>/config.py).

Uso:  .venv\\Scripts\\python.exe tools\\border_map.py [--map <id>]
Entrada: maps/<id>/data/osm/boundaries.json (fetch_osm.py), network.json
Salida: lista de cruces (vía, s, de -> a, UTM) y maps/<id>/out/carteles_frontera.png con los cruces numerados y
        los carteles ya configurados (flecha = sentido en el que se ve el cartel).
"""
from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.path import Path as MPath
from matplotlib.patches import Polygon

import mapcfg as M

HALO = [pe.withStroke(linewidth=3, foreground="white")]
FILL = ["#cfe8cf", "#f6e3b4", "#f5c9c9", "#cfdcf0", "#e6d5ef"]
PANEL_COL = {"green": "#1b7a3a", "red": "#c8102e", "brown": "#6e3a1e"}


def load_regions(tags=False):
    """{id: (nombre, nivel, [anillos en locales])} de boundaries.json; con tags=True, (nombre, nivel, anillos, tags)."""
    tr, W = M.to_utm(), M.WIN
    d = json.loads((M.DATA / "osm" / "boundaries.json").read_text(encoding="utf-8"))
    out = {}
    for rel in d["elements"]:
        segs = []
        for m in rel.get("members", []):
            if m["type"] == "way" and m.get("role") in ("outer", "") and "geometry" in m:
                g = m["geometry"]
                x, y = tr.transform([p["lon"] for p in g], [p["lat"] for p in g])
                segs.append(np.column_stack([np.array(x) - W["x0"], np.array(y) - W["y0"]]))
        rings = []
        while segs:                                   # coser los ways en anillos cerrados
            cur = segs.pop(0)
            changed = True
            while changed and np.linalg.norm(cur[0] - cur[-1]) > 1:
                changed = False
                for i, s in enumerate(segs):
                    if np.linalg.norm(s[0] - cur[-1]) < 1:
                        cur = np.vstack([cur, s[1:]]); segs.pop(i); changed = True; break
                    if np.linalg.norm(s[-1] - cur[-1]) < 1:
                        cur = np.vstack([cur, s[::-1][1:]]); segs.pop(i); changed = True; break
            rings.append(cur)
        t = rel.get("tags", {})
        out[rel["id"]] = (t.get("name", str(rel["id"])), int(t.get("admin_level", 0)), rings) + ((t,) if tags else ())
    return out


def inside(rings, p):
    res = np.zeros(len(p), bool)
    for r in rings:
        res ^= MPath(r).contains_points(p)
    return res


def crossings(regions, net):
    out = []
    for st in net["strokes"]:
        p = np.array(st["pts"])
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
        for lvl in sorted({v[1] for v in regions.values()}):
            lab = np.full(len(p), "—", object)
            for name, l_, rings in regions.values():
                if l_ == lvl:
                    lab[inside(rings, p)] = name
            for i in np.flatnonzero(lab[1:] != lab[:-1]):
                out.append(dict(ref=st["ref"], level=lvl, s=float(s[i]), x=float(p[i, 0]), y=float(p[i, 1]),
                                a=str(lab[i]), b=str(lab[i + 1])))
    return out


def main():
    W = M.WIN
    regions = load_regions()
    net = M.network()
    cr = crossings(regions, net)
    for k, c in enumerate(cr, 1):
        print(f"{k:3} nivel {c['level']} {c['ref']:16} s={c['s']:7.0f} {c['a']:>22} -> {c['b']:<22} "
              f"UTM ({c['x'] + W['x0']:.0f}, {c['y'] + W['y0']:.0f})")
    fig, ax = plt.subplots(figsize=(22, 22 * W["h"] / W["w"] + 1.5), dpi=90)
    lv4 = [v for v in regions.values() if v[1] == 4]
    for (name, _, rings), col in zip(lv4, FILL):
        for k, r in enumerate(rings):
            ax.add_patch(Polygon(r, closed=True, fc=col, ec="none", zorder=0, label=name if k == 0 else None))
    for name, lvl, rings in regions.values():
        if lvl == 7:
            for r in rings:
                ax.add_patch(Polygon(r, closed=True, fill=False, ec="#7b1f3a", lw=2, ls=(0, (6, 3)), zorder=1))
    for st in net["strokes"]:
        p = np.array(st["pts"])
        ax.plot(p[:, 0], p[:, 1], color="#555", lw={"primary": 3, "secondary": 2.3}.get(st["cls"], 1.6), zorder=2)
    tr = M.to_utm()
    for e in json.loads(M.OSM.read_text(encoding="utf-8"))["elements"]:
        t = e.get("tags", {})
        if e["type"] == "node" and t.get("place") in ("village", "town"):
            x, y = tr.transform(e["lon"], e["lat"]); x -= W["x0"]; y -= W["y0"]
            if 0 < x < W["w"] and 0 < y < W["h"]:
                ax.plot(x, y, "o", color="#222", ms=4, zorder=5)
                ax.text(x + 120, y + 100, t["name"].split(" / ")[0], fontsize=10, zorder=6, path_effects=HALO)
    for k, c in enumerate(cr, 1):
        ax.plot(c["x"], c["y"], "o", ms=10, mfc="white", mec="#333", mew=1.5, zorder=7)
        ax.text(c["x"], c["y"], str(k), fontsize=7, ha="center", va="center", zorder=8)
    # carteles configurados
    panels = getattr(M.C, "REGION_PANELS", {}) or {}
    strokes = {}
    for st in net["strokes"]:
        strokes.setdefault(st["ref"], []).append(np.array(st["pts"]))
    for sg in getattr(M.C, "REGION_SIGNS", []) or []:
        at = np.array(sg["at"], float) - (W["x0"], W["y0"]); to = np.array(sg["toward"], float) - (W["x0"], W["y0"])
        p = min(strokes[sg["road"]], key=lambda q: np.linalg.norm(q - at, axis=1).min())
        i = int(np.argmin(np.linalg.norm(p - at, axis=1))); j = int(np.argmin(np.linalg.norm(p - to, axis=1)))
        dr = 1 if j > i else -1
        a = p[int(np.clip(i + dr * sg.get("after", 25) / 2 - dr * 40, 0, len(p) - 1))]
        b = p[int(np.clip(i + dr * sg.get("after", 25) / 2, 0, len(p) - 1))]
        col = PANEL_COL.get(panels.get(sg["panel"], {}).get("style"), "#333")
        ax.annotate("", xy=b, xytext=a, arrowprops=dict(arrowstyle="-|>", color=col, lw=2.5, mutation_scale=18), zorder=9)
    ax.plot([], [], color="#7b1f3a", lw=2, ls=(0, (6, 3)), label="Comarca")
    ax.add_patch(plt.Rectangle((0, 0), W["w"], W["h"], fill=False, ec="#b00020", lw=2, zorder=3))
    ax.set_xlim(-300, W["w"] + 300); ax.set_ylim(-300, W["h"] + 300); ax.set_aspect("equal")
    ax.set_xticks([]); ax.set_yticks([])
    ax.legend(loc="lower left", fontsize=12, framealpha=0.95)
    ax.set_title(f"{M.C.TRACK_NAME}: cruces de límites (números) y carteles de región (flechas)", fontsize=16, weight="bold")
    fig.tight_layout()
    out = M.OUT / "carteles_frontera.png"
    fig.savefig(out); print("mapa:", out)


if __name__ == "__main__":
    main()
