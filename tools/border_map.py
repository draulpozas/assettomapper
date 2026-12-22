"""Crossings of the map's roads with national (2), region (4), province (6) and district (7) boundaries, and a map to
choose where to put region signs (REGION_SIGNS in maps/<id>/config.py). Also the region and country of any point
(Areas), for the sign style and the region signs.

Usage:  .venv\\Scripts\\python.exe tools\\border_map.py [--map <id>]
Input: maps/<id>/data/osm/boundaries.json (fetch_osm.py), network.json
Output: list of crossings (road, s, from -> to, UTM) and maps/<id>/out/border_signs.png with the crossings numbered
        and the signs already configured (arrow = direction in which the sign is seen).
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


def _stitch(segs):
    """Closed rings out of the ways of a boundary (lists of points, local coordinates)."""
    rings = []
    while segs:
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
    return rings


def _read():
    return json.loads((M.DATA / "osm" / "boundaries.json").read_text(encoding="utf-8"))


def load_regions(tags=False, data=None):
    """{id: (name, level, [rings in local coordinates])} from boundaries.json (or data, its content); with tags=True,
    (name, level, rings, tags). A national boundary (level 2) also has its inner rings, the enclaves of other countries,
    which the even-odd rule leaves out; regions, provinces and districts only have their outer ones."""
    tr, W = M.to_utm(), M.WIN
    d = _read() if data is None else data
    out = {}
    for rel in d["elements"]:
        t = rel.get("tags", {})
        rings = []
        for roles in (("outer", ""), ("inner",)) if t.get("admin_level") == "2" else (("outer", ""),):
            segs = []
            for m in rel.get("members", []):
                if m["type"] == "way" and m.get("role") in roles and "geometry" in m:
                    g = m["geometry"]
                    x, y = tr.transform([p["lon"] for p in g], [p["lat"] for p in g])
                    segs.append(np.column_stack([np.array(x) - W["x0"], np.array(y) - W["y0"]]))
            rings += _stitch(segs)
        out[rel["id"]] = (t.get("name", str(rel["id"])), int(t.get("admin_level", 0)), rings) + ((t,) if tags else ())
    return out


def inside(rings, p):
    res = np.zeros(len(p), bool)
    for r in rings:
        res ^= MPath(r).contains_points(p)
    return res


# ------------------------------------------------------------------------------ region and country of any point
def _clip(ring, lo, hi):
    """The ring cut to the box lo..hi (Sutherland-Hodgman): the same points of the box are inside it."""
    for axis, bound, sign in ((0, lo[0], 1), (0, hi[0], -1), (1, lo[1], 1), (1, hi[1], -1)):
        if not len(ring):
            break
        nxt = np.roll(ring, -1, axis=0)
        keep = (ring[:, axis] - bound) * sign >= 0
        cross = keep != np.roll(keep, -1)
        step = np.where(cross, nxt[:, axis] - ring[:, axis], 1.0)
        cut = ring + (((bound - ring[:, axis]) / step) * cross)[:, None] * (nxt - ring)
        both = np.stack([ring, cut], axis=1).reshape(-1, 2)
        ring = both[np.stack([keep, cross], axis=1).ravel()]
    return ring


def _in_long(rings, p):
    """inside() for long rings (regions and countries have up to 100 000 points) and many points: each ring is first cut
    to the box of the points."""
    res = np.zeros(len(p), bool)
    if not len(p):
        return res
    lo, hi = p.min(0) - 1.0, p.max(0) + 1.0
    for r in rings:
        if (r.max(0) < lo).any() or (r.min(0) > hi).any():
            continue
        r = _clip(r, lo, hi)
        if len(r) > 2:
            res ^= MPath(r).contains_points(p)
    return res


def _fill(rings, x0, y0, res, nx, ny):
    """Even-odd fill of the rings on a grid: bool (ny, nx), True where the centre of the cell is inside."""
    flips = np.zeros((ny, nx + 1), np.uint8)
    for a in rings:
        b = np.roll(a, -1, axis=0)
        # rows whose centre line is crossed by each edge (its lower end counts, the upper one does not)
        j0, j1 = (np.clip(np.ceil((f(a[:, 1], b[:, 1]) - y0) / res - 0.5), 0, ny).astype(int) for f in (np.minimum, np.maximum))
        n = j1 - j0
        e = np.repeat(np.arange(len(a)), n)
        j = np.arange(len(e)) - np.repeat(np.cumsum(n) - n, n) + j0[e]
        x = a[e, 0] + (y0 + (j + 0.5) * res - a[e, 1]) / (b[e, 1] - a[e, 1]) * (b[e, 0] - a[e, 0])
        np.bitwise_xor.at(flips, (j, np.clip(np.ceil((x - x0) / res - 0.5), 0, nx).astype(int)), 1)
    return np.bitwise_xor.accumulate(flips[:, :nx], axis=1).astype(bool)


class Areas:
    """The region and the country of any point (local coordinates), from the content of boundaries.json.

    A code is the ISO3166-2 one of the level 4 region that holds the point ("ES-CL"). Where no region with a code holds
    it, or it is inside the national boundary of another country (level 2, ISO3166-1: an enclave such as the Vatican, which
    the outer rings of its region take in), it is the code of that country ("PT"). "" where neither is known. The file
    only has the national boundaries that are needed (fetch_osm.py)."""

    def __init__(self, data):
        self.asked = "national" in data              # written by a fetch_osm.py that looks for national boundaries
        self.regions, self.nations = [], []          # [(code, level 4 or 6, rings)], [(code, rings)], in file order
        for _name, level, rings, tg in load_regions(tags=True, data=data).values():
            if level in (4, 6) and tg.get("ISO3166-2"):
                self.regions.append((tg["ISO3166-2"], level, rings))
            elif level == 2 and tg.get("ISO3166-1"):
                self.nations.append((tg["ISO3166-1"], rings))

    def _first(self, level, p, wanted=None):
        lab = np.full(len(p), "", object)
        for code, lvl, rings in self.regions:
            if lvl == level and (wanted is None or wanted(code[:2])):
                lab[_in_long(rings, p) & (lab == "")] = code
        return lab

    def codes(self, xy, wanted=None):
        """Code of each point of xy (n, 2). wanted(country) -> bool leaves out the regions of the other countries."""
        p = np.atleast_2d(np.asarray(xy, float))
        lab = self._first(4, p, wanted)
        if self.nations and len(p):
            country = lab.astype("U2")
            for code, rings in self.nations:
                lab[_in_long(rings, p) & (country != code)] = code
        return lab

    def provinces(self, xy):
        """ISO3166-2 code of the level 6 province of each point, "" where there is none."""
        return self._first(6, np.atleast_2d(np.asarray(xy, float)))

    def countries(self, xy):
        """ISO code of the country of each point ("ES"), "" where it is not known."""
        return np.array([c[:2] for c in self.codes(xy)], object)

    def country_grid(self, x0, y0, res, nx, ny):
        """(countries, grid): the country of each cell of a grid, by its centre, much faster than countries() point by
        point. grid (ny, nx) has indices into the list countries, whose first one is "" (unknown); row 0 is the southern
        one (y0 is the south edge, in local metres)."""
        names, grid = [""], np.zeros((ny, nx), np.uint8)

        def paint(code, rings, over):
            if code not in names:
                names.append(code)
            mask = _fill(rings, x0, y0, res, nx, ny)
            grid[mask if over else mask & (grid == 0)] = names.index(code)

        for code, level, rings in self.regions:
            if level == 4:
                paint(code[:2], rings, False)
        for code, rings in self.nations:
            paint(code, rings, True)
        return names, grid


def areas():
    """Areas of the boundaries of the map, or None without boundaries.json."""
    return Areas(_read()) if (M.DATA / "osm" / "boundaries.json").exists() else None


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
        print(f"{k:3} level {c['level']} {c['ref']:16} s={c['s']:7.0f} {c['a']:>22} -> {c['b']:<22} "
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
    # configured signs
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
    ax.plot([], [], color="#7b1f3a", lw=2, ls=(0, (6, 3)), label="District")
    ax.add_patch(plt.Rectangle((0, 0), W["w"], W["h"], fill=False, ec="#b00020", lw=2, zorder=3))
    ax.set_xlim(-300, W["w"] + 300); ax.set_ylim(-300, W["h"] + 300); ax.set_aspect("equal")
    ax.set_xticks([]); ax.set_yticks([])
    ax.legend(loc="lower left", fontsize=12, framealpha=0.95)
    ax.set_title(f"{M.C.TRACK_NAME}: boundary crossings (numbers) and region signs (arrows)", fontsize=16, weight="bold")
    fig.tight_layout()
    out = M.OUT / "border_signs.png"
    fig.savefig(out); print("map:", out)


if __name__ == "__main__":
    main()
