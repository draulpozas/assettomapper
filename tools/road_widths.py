"""Real asphalt width measured on the orthophoto (PNOA 0.49 m/px): stretches of constant width per road.

Every 10 m of the centreline (network.json, without the 40 m next to junctions) a cross profile is taken. Profiles
are grouped by ~500 m, aligned with each other (the OSM centreline is off by a few metres) and the median of the
group is measured, in which shadows, cars and field entrances average out: the asphalt is the least saturated band
near the centreline and its edges are the strongest jump in brightness + saturation on each side (edge with the
ditch or white edge line).
Then neighbouring groups with similar widths are merged into stretches (the road usually has a stable width; a clear
and sustained change, such as entering a village or housing estate, opens a new stretch).
Where the photo is too coarse to see a road (the satellite one of countries/_world), the width that OpenStreetMap gives, if
any (osm_widths()); where it gives none, that of the class.

Usage:  .venv\\Scripts\\python.exe tools\\road_widths.py [--map <id>]
Output: maps/<id>/widths.json  {road: [[x, y, width_m], ...]} UTM, one point per group of ~500 m with the width of
        its stretch (in git, editable; build_track.py uses it if it exists: each centreline point takes the width of
        the nearest point of widths.json along the road, with a 40 m transition at the changes) and
        maps/<id>/out/widths.png (average section of each group with the measured edges, to check it by eye).
"""
from __future__ import annotations

import json
import re

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates, uniform_filter1d

import mapcfg as M

NET = M.network()
WIN = NET["window"]
SECTIONS = NET["sections"]
HALF = 12.0             # m on each side of the centreline in the measurement
PAD = 4.0               # m more of profile to be able to align
DO = 0.25               # m between samples of the profile
STEP = 10.0             # m between profiles
GROUP = 500.0           # m per measured group
GAP_J = 40.0            # m without profiles next to a junction
MERGE = 2.5             # m: neighbouring groups closer than this are the same stretch
MIN_SEG = 6             # groups (~3 km): no stretch with its own width shorter than this (manual fixes: WIDTH_OVERRIDES)
W_MIN, W_MAX = 3.6, 13.0
EDGE_FRAC = 0.4         # an edge is the innermost jump with at least this fraction of the strongest one of its side
OUT = M.DIR / "widths.json"

_blocks = {}


def _blk(bx, by):
    if (bx, by) not in _blocks:
        f = M.PNOA / f"blk_{bx}_{by}.jpg"
        _blocks[(bx, by)] = np.asarray(Image.open(f).convert("RGB"), np.float32) / 255 if f.exists() else None
    return _blocks[(bx, by)]


def ortho(x, y):
    """RGB (0..1) of the orthophoto at local points (bilinear); NaN outside the downloaded blocks and where the photo is too coarse
    to see a road in it."""
    from providers import ortho as photo
    x = np.asarray(x, float); y = np.asarray(y, float)
    out = np.full(x.shape + (3,), np.nan)
    bx = np.floor(x / 1000).astype(int); by = np.floor(y / 1000).astype(int)
    for kx, ky in set(zip(bx.ravel().tolist(), by.ravel().tolist())):
        im = _blk(kx, ky)
        if im is None:
            continue
        m = (bx == kx) & (by == ky)
        n = im.shape[0]
        c = (x[m] - kx * 1000) / 1000 * n - 0.5; r = (ky * 1000 + 1000 - y[m]) / 1000 * n - 0.5
        out[m] = np.stack([map_coordinates(im[..., k], [r, c], order=1, mode="nearest") for k in range(3)], -1)
    out[~photo.fine(x, y)] = np.nan
    return out


def hsv(rgb):
    mx = rgb.max(-1); mn = rgb.min(-1)
    return (mx - mn) / (mx + 1e-6), mx


def edges(S, V, offs):
    """Asphalt edges in an average section: centre = the least saturated 3 m stretch closer than 4 m to the
    centreline; on each side, the strongest jump in brightness + saturation between 1.8 and 7 m from the centre.
    (left, right, strength) or None."""
    k3 = int(3.0 / DO)
    sm = uniform_filter1d(S, k3)
    cand = np.flatnonzero(np.abs(offs) <= 4.0)
    c = cand[np.argmin(sm[cand])]
    G = (np.abs(np.gradient(uniform_filter1d(V, 2))) + np.abs(np.gradient(uniform_filter1d(S, 2)))) / DO
    k0, k1 = int(1.8 / DO), int(7.0 / DO)
    left = np.arange(max(1, c - k1), c - k0 + 1); right = np.arange(c + k0, min(len(offs) - 1, c + k1 + 1))
    if len(left) < 4 or len(right) < 4:
        return None
    # edge = the jump closest to the centre that is at least EDGE_FRAC of the strongest one on that side. The strongest
    # one alone is often the outer limit of a pale gravel verge against the vegetation, not the asphalt edge, and
    # narrow roads came out 2-3 m too wide (AV-901 in mijares: 8.1 m measured, ~5.5-6 m real)
    def inner(idx, outward):
        g = G[idx]; thr = EDGE_FRAC * g.max()
        pk = [i for j, i in enumerate(idx) if g[j] >= thr and (j == 0 or g[j] >= g[j - 1])
              and (j == len(idx) - 1 or g[j] >= g[j + 1])]
        return pk[0] if outward else pk[-1]
    lo = inner(left, False); hi = inner(right, True)
    # solid lines (the edge ones; the dashed centre line does not survive the median): narrow brightness peaks with
    # little saturation. If there are two inside the band, the asphalt goes from one to the other (+0.15 m outside
    # each one, as the carriageway texture paints them)
    base = uniform_filter1d(V, int(1.5 / DO))
    pk = np.flatnonzero((V - base > 0.05) & (S < 0.16)
                        & (V >= np.roll(V, 1)) & (V >= np.roll(V, -1)))
    pk = pk[(pk > lo - int(1.0 / DO)) & (pk < hi + int(1.0 / DO))]
    if len(pk) >= 2 and 4.5 <= offs[pk[-1]] - offs[pk[0]] <= 12.0:
        # paved shoulder outside the lines: same grey as between them, up to 2.5 m
        inner = np.arange(pk[0] + 2, pk[-1] - 1)
        ref_s, ref_v = np.median(S[inner]), np.median(V[inner])
        def grow(i, step):
            last, miss, j = i + step * int(0.15 / DO), 0, i + step * 2          # past the line itself
            while 0 < j < len(offs) - 1 and abs(j - i) * DO <= 2.5:
                if abs(V[j] - ref_v) < 0.05 and S[j] < ref_s + 0.03:
                    last, miss = j, 0
                else:
                    miss += 1
                    if miss * DO >= 0.5:
                        break
                j += step
            return last
        return float(offs[grow(pk[0], -1)]), float(offs[grow(pk[-1], 1)]), float(min(G[lo], G[hi])) + 1.0
    return float(offs[lo]), float(offs[hi]), float(min(G[lo], G[hi]))


def stroke_groups(st):
    """Measurements per group of a road: (s, p, list of dict(s, w, off, strength, strip))."""
    p = np.array(st["pts"], float)
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1); s = np.r_[0, np.cumsum(seg)]
    t = np.gradient(p, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-12
    left = np.column_stack([-t[:, 1], t[:, 0]])
    nodes = np.array([(n["x"], n["y"]) for n in NET["nodes"]]).reshape(-1, 2)
    offs = np.arange(-HALF - PAD, HALF + PAD + 1e-6, DO)
    core = np.abs(offs) <= HALF + 1e-6
    S_all, V_all, C_all, at = [], [], [], []
    for sv in np.arange(5.0, s[-1] - 5.0, STEP):
        i = min(int(np.searchsorted(s, sv)), len(p) - 1)
        if len(nodes) and np.min(np.hypot(*(nodes - p[i]).T)) < GAP_J:
            continue                                       # junctions (passing or at the ends)
        rgb = ortho(p[i][0] + offs * left[i][0], p[i][1] + offs * left[i][1])
        if np.isnan(rgb).any():
            continue
        sat, val = hsv(rgb)
        S_all.append(sat); V_all.append(val); C_all.append(rgb); at.append(sv)
    out = []
    if len(at) < 10:
        return s, p, out
    S_all, V_all, C_all, at = np.array(S_all), np.array(V_all), np.array(C_all), np.array(at)
    ng = max(1, int(round((at[-1] - at[0]) / GROUP)))
    for g in np.array_split(np.arange(len(at)), ng):
        if len(g) < 10:
            continue
        shift = np.zeros(len(g), int)
        rng_ = range(-int(PAD / DO), int(PAD / DO) + 1)
        for _ in range(2):                                 # align each profile with the median of the group
            tmpl = np.median([np.roll(S_all[j], -sh) for j, sh in zip(g, shift)], 0)[core]
            for q, j in enumerate(g):
                errs = [np.abs(np.roll(S_all[j], -sh)[core] - tmpl).mean() for sh in rng_]
                shift[q] = list(rng_)[int(np.argmin(errs))]
        Sm = np.median([np.roll(S_all[j], -sh) for j, sh in zip(g, shift)], 0)[core]
        Vm = np.median([np.roll(V_all[j], -sh) for j, sh in zip(g, shift)], 0)[core]
        Cm = np.median([np.roll(C_all[j], -sh, axis=0) for j, sh in zip(g, shift)], 0)[core]
        r = edges(Sm, Vm, offs[core])
        if r is None or not (W_MIN <= r[1] - r[0] <= W_MAX) or r[2] < 0.08:
            out.append(dict(s=float(at[g].mean()), w=None, strip=Cm, r=r))
            continue
        out.append(dict(s=float(at[g].mean()), w=r[1] - r[0], off=float(np.median(shift)) * DO + 0.5 * (r[0] + r[1]),
                        strength=r[2], strip=Cm, r=r))
    return s, p, out


EVERY = 100.0           # m between the points of a road whose widths are those of OSM
OSM_MIN, OSM_MAX = 2.5, 16.0


def _osm_ways():
    """(points of the OSM roads that say their width, one per metre or so, local; their widths)."""
    pts, ws = [np.empty((0, 2))], [np.empty(0)]
    if M.OSM.exists():
        T = M.to_utm()
        for e in json.loads(M.OSM.read_text(encoding="utf-8"))["elements"]:
            t = e.get("tags") or {}
            m = re.match(r"\s*(\d+(?:[.,]\d+)?)\s*(m\b|$)", t.get("width") or t.get("est_width") or "")
            if e.get("type") != "way" or "highway" not in t or not m or len(e.get("geometry") or ()) < 2:
                continue
            w = float(m[1].replace(",", "."))
            if not OSM_MIN <= w <= OSM_MAX:
                continue
            g = np.column_stack(T.transform([q["lon"] for q in e["geometry"]], [q["lat"] for q in e["geometry"]])) - [WIN["x0"], WIN["y0"]]
            s = np.r_[0, np.cumsum(np.hypot(*np.diff(g, axis=0).T))]
            at = np.linspace(0, s[-1], max(int(s[-1]), 2))
            pts.append(np.column_stack([np.interp(at, s, g[:, 0]), np.interp(at, s, g[:, 1])]))
            ws.append(np.full(len(at), w))
    return np.vstack(pts), np.concatenate(ws)


_OSM = None


def osm_widths(st, default):
    """[(s, width)] every EVERY m of the parts of a road where the photo cannot be measured, with the width of OSM or, where it has
    none, that of the class; empty if OSM has no width there."""
    from providers import ortho as photo
    from scipy.spatial import cKDTree
    global _OSM
    p = np.array(st["pts"], float)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    at = np.arange(min(EVERY, s[-1]) / 2, s[-1], EVERY)
    q = np.column_stack([np.interp(at, s, p[:, 0]), np.interp(at, s, p[:, 1])])
    coarse = ~photo.fine(q[:, 0], q[:, 1])
    if not coarse.any():
        return []
    if _OSM is None:
        pts, ws = _osm_ways()
        _OSM = cKDTree(pts) if len(pts) else None, ws
    if _OSM[0] is None:
        return []
    d, j = _OSM[0].query(q[coarse])
    if d.min() > 4.0:
        return []
    return [(float(a), float(_OSM[1][k]) if e <= 4.0 else default) for a, e, k in zip(at[coarse], d, j)]


def segments(groups, default):
    """Merges neighbouring groups of similar width into stretches of constant width (median of their measurements).
    Returns the list of widths per group (groups without a measurement take that of the neighbouring stretch)."""
    vals = [g["w"] for g in groups]
    idx = [i for i, v in enumerate(vals) if v is not None]
    if len(idx) < 2:
        return [default] * len(groups)
    segs = [[i] for i in idx]
    def med(sg):
        return float(np.median([vals[i] for i in sg]))
    while len(segs) > 1:
        d = [abs(med(a) - med(b)) for a, b in zip(segs[:-1], segs[1:])]
        k = int(np.argmin(d))
        if d[k] >= MERGE:
            break
        segs[k] = segs[k] + segs.pop(k + 1)
    if all(len(sg) == 1 for sg in segs):                # all scattered, no clear stretches: one width, the median
        return [float(np.median([vals[i] for i in idx]))] * len(groups)
    # short stretches (fewer than MIN_SEG groups: a junction, a short village crossing, noisy measurements): the
    # shortest joins its most similar neighbour, until all have the minimum length (one width every several km)
    val = [med(sg) for sg in segs]
    while len(segs) > 1:
        short = [k for k in range(len(segs)) if len(segs[k]) < MIN_SEG]
        if not short:
            break
        k = min(short, key=lambda q: len(segs[q]))
        nb = [q for q in (k - 1, k + 1) if 0 <= q < len(segs)]
        tgt = min(nb, key=lambda q: abs(val[q] - val[k]))
        segs[tgt] = sorted(segs[tgt] + segs[k])
        val[tgt] = med(segs[tgt]) if len(segs[k]) >= len(segs[tgt]) else val[tgt]
        del segs[k]; del val[k]
    # neighbouring stretches that became similar once the loose ones were removed: a single one
    k = 0
    while k < len(segs) - 1:
        if abs(val[k] - val[k + 1]) < MERGE:
            segs[k] = segs[k] + segs[k + 1]
            core = [i for i in segs[k] if i in idx]
            val[k] = float(np.median([val[k]] * len(segs[k]) if not core else [vals[i] for i in core]))
            del segs[k + 1]; del val[k + 1]
        else:
            k += 1
    val = [med(sg) for sg in segs]                   # width of each stretch: median of all its measurements
    w_of = {}
    for sg, v in zip(segs, val):
        for i in sg:
            w_of[i] = v
    out = []
    for i in range(len(groups)):
        j = min(w_of, key=lambda q: abs(q - i))
        out.append(w_of[j])
    return out


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    out, diag = {}, []
    for st in NET["strokes"]:
        default = 2 * SECTIONS[st["cls"]]["hw"]
        s, p, groups = stroke_groups(st)
        said = osm_widths(st, default)
        for at, w in said:
            out.setdefault(st["ref"], []).append([round(float(np.interp(at, s, p[:, 0]) + WIN["x0"]), 1),
                                                  round(float(np.interp(at, s, p[:, 1]) + WIN["y0"]), 1), round(w, 2)])
        if said:
            ws = sorted({w for _, w in said})
            print(f"{st['ref']:16} {s[-1] / 1000:5.2f} km  photo too coarse to measure: width of OpenStreetMap or of the class, "
                  + ", ".join(f"{w:.1f} m" for w in ws))
        if not groups and not said:
            print(f"{st['ref']:16} {s[-1] / 1000:5.2f} km  no profiles: default width {default:.1f} m")
        if not groups:
            continue
        ws = segments(groups, default)
        pts = out.setdefault(st["ref"], [])
        for g, w in zip(groups, ws):
            x = np.interp(g["s"], s, p[:, 0]); y = np.interp(g["s"], s, p[:, 1])
            pts.append([round(float(x + WIN["x0"]), 1), round(float(y + WIN["y0"]), 1), round(w, 2)])
            diag.append((st["ref"], g, w))
        meas = " ".join(f"{g['w']:.1f}" if g["w"] else "·" for g in groups)
        tr = []
        for w in ws:
            if not tr or abs(tr[-1][0] - w) > 1e-6:
                tr.append([w, 0])
            tr[-1][1] += 1
        print(f"{st['ref']:16} {s[-1] / 1000:5.2f} km  measurements every ~{GROUP:.0f} m: {meas}")
        print(f"{'':16} stretches: " + ", ".join(f"{w:.1f} m ×{n}" for w, n in tr) + f"  (default {default:.1f} m)")
    text = json.dumps(dict(_doc="Asphalt width (m) measured on the orthophoto by tools/road_widths.py: "
                                        "road -> [[x, y, width], ...] UTM, one point per ~500 m with the width of its "
                                        "stretch. Rewritten by every run: lasting corrections go in WIDTH_OVERRIDES "
                                        "(config.py).", widths=out), ensure_ascii=False)
    if OUT.exists() and OUT.read_text(encoding="utf-8") != text:     # it may hold hand edits
        bak = OUT.with_name(OUT.name + ".bak")
        bak.write_bytes(OUT.read_bytes())
        print(f"previous widths kept in {bak}")
    OUT.write_text(text, encoding="utf-8")
    print(f"written {OUT}")
    if not diag:
        print("nothing measured on the photo: the widths are those of OpenStreetMap or of the class of each road")
        return
    nc = 6; nr = int(np.ceil(len(diag) / nc))
    fig, axs = plt.subplots(nr, nc, figsize=(18, 2.6 * nr), squeeze=False)
    for ax in axs.ravel():
        ax.axis("off")
    o = np.arange(-HALF, HALF + 1e-6, DO)
    for ax, (ref, g, w) in zip(axs.ravel(), diag):
        ax.imshow(np.repeat(np.clip(g["strip"], 0, 1)[:, None, :], 60, 1), extent=(0, 15, o[0], o[-1]),
                  origin="lower", aspect="auto")
        if g["r"] is not None:
            for e in g["r"][:2]:
                ax.axhline(e, color="red" if g["w"] else "orange", lw=1.2)
        ax.set_title(f"{ref} km {g['s'] / 1000:.1f}: " + (f"{g['w']:.1f} m" if g["w"] else "no measurement")
                     + f" → {w:.1f}", fontsize=8)
    fig.tight_layout()
    fig.savefig(M.OUT / "widths.png", dpi=75)
    print(f"diagnostic: {M.OUT / 'widths.png'} (average section of each group with the measured edges)")


if __name__ == "__main__":
    main()
