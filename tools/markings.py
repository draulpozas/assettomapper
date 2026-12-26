"""Road markings: centre line by real visibility, junction markings, return arrows and cat's eyes.

Edge lines: on every road unless MARKINGS says otherwise. Centre line: on roads (stretches) at least CENTER_MIN_WIDTH
wide, and on narrower ones only where OSM has lane_markings=yes; MARKINGS / CENTER_RANGES override both. Where the centre
line is solid is computed from visibility: line of sight between two cars (1.1 m) blocked by the real terrain (cuts)
and by the trees outside the carriageway.
On very bad roads (surface.paint) the lines are worn (level 5) or missing (level 6); no cat's eyes from level 4 on.
All markings are meshes on the exact vertices of the carriageway (build_track.road_grid), raised 5 mm.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter
from scipy.spatial import cKDTree

import surface

import mapcfg as _M

# per road, from the orthophoto (maps/<id>/config.py): (edge lines, centre line); edges by stretches (s in m);
# centre line by stretches (pairs of UTM points)
MARKINGS = _M.C.MARKINGS
EDGE_RANGES = getattr(_M.C, "EDGE_RANGES", {})
CENTER_RANGES = getattr(_M.C, "CENTER_RANGES", {})
# required overtaking sight distance (m), calibrated against the orthophoto: with these values the national road gets
# ~50 % of solid line and regional and local roads almost all dashed, as they are painted
REQ = {"primary": 250.0, "secondary": 120.0, "tertiary": 100.0}
WARN = {"primary": 75.0, "secondary": 60.0, "tertiary": 50.0}      # warning line before the solid one
EYE = 1.1
PERIOD = 25.0                 # m of road covered by the centre line texture (12.5 and 5 fit)
LIFT = 0.005
STEP = 2.0
DASH, WARN_T, CONT = 0, 1, 2
FONT = _M.FONT


def edges(st):
    """Does the road have edge lines on some stretch?"""
    return MARKINGS.get(st.ref, (True, True))[0] or st.ref in EDGE_RANGES


def edges_at(st, s):
    """Edge lines at position s (m along the stroke)."""
    s = np.asarray(s, float)
    if st.ref in EDGE_RANGES:
        out = np.zeros(s.shape, bool)
        for a, b in EDGE_RANGES[st.ref]:
            out |= (s >= a) & (s < b)
        return out
    return np.full(s.shape, MARKINGS.get(st.ref, (True, True))[0])


CENTER_MIN_W = float(getattr(_M.C, "CENTER_MIN_WIDTH", 6.0))   # m: from this carriageway width on, always a centre line
_LANE_TREE = None


def _lane_tags():
    """(KD-tree of the points of the OSM roads, lane_markings tag of each: 'yes', 'no' or '') in local coordinates."""
    global _LANE_TREE
    if _LANE_TREE is None:
        import json
        d = json.loads(_M.OSM.read_text(encoding="utf-8"))
        T = _M.to_utm(); pts, val = [], []
        for e in d["elements"]:
            t = e.get("tags", {})
            if e["type"] != "way" or "highway" not in t or len(e.get("geometry", ())) < 2:
                continue
            g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - (_M.WIN["x0"], _M.WIN["y0"])
            seg = np.linalg.norm(np.diff(g, axis=0), axis=1)
            sd = np.r_[0, np.cumsum(seg)]
            q = np.arange(0, sd[-1] + 1e-6, 5.0)
            xy = np.column_stack([np.interp(q, sd, g[:, 0]), np.interp(q, sd, g[:, 1])])
            pts.append(xy); val += [t.get("lane_markings", "")] * len(xy)
        _LANE_TREE = (cKDTree(np.vstack(pts)), np.array(val)) if pts else (None, np.array([]))
    return _LANE_TREE


def _auto_center(st):
    """Centre line per point of a road not listed in MARKINGS / CENTER_RANGES: always where the carriageway is at least
    CENTER_MIN_W wide; on narrower stretches only where OSM says lane_markings=yes."""
    cache = st.__dict__.setdefault("_center_auto", None)
    if cache is None:
        wide = 2 * np.asarray(st.hwv) >= CENTER_MIN_W - 1e-6
        tree, val = _lane_tags()
        tagged = np.zeros(len(st.xy), bool)
        if tree is not None:
            dist, j = tree.query(st.xy)
            tagged = (dist < 12.0) & (val[j] == "yes")
        cache = st._center_auto = wide | tagged
    return cache


def center(st):
    if st.ref in MARKINGS:
        return MARKINGS[st.ref][1] or st.ref in CENTER_RANGES
    return st.ref in CENTER_RANGES or bool(_auto_center(st).any())


def center_at(st, s):
    """Centre line at position s (m along the stroke)."""
    s = np.asarray(s, float)
    if st.ref not in CENTER_RANGES:
        if st.ref in MARKINGS:
            return np.full(s.shape, center(st))
        return np.interp(s, st.s, _auto_center(st).astype(float)) > 0.5
    win = _M.WIN
    out = np.zeros(s.shape, bool)
    for a, b in CENTER_RANGES[st.ref]:
        sa, sb = (st.s[int(np.argmin(np.linalg.norm(st.xy - (np.array(q) - (win["x0"], win["y0"])), axis=1)))] for q in (a, b))
        out |= (s >= min(sa, sb)) & (s <= max(sa, sb))
    return out


# ------------------------------------------------------------------------------ visibility
def load_trees(root=None):
    z = np.load(_M.BUILD / "trees" / "instances.npz", allow_pickle=True)
    big = z["h"] > 2.5
    xy = np.column_stack([z["x"][big], z["y"][big]])
    return cKDTree(xy), (z["z"][big] + z["h"][big] * 0.9)


def no_passing(st, tz, trees):
    """{+1: bool[n], -1: bool[n]}: no overtaking (visibility < REQ) for each direction of travel."""
    kd, tops = trees if trees is not None else (None, None)
    n = len(st.xy); idx = np.arange(0, n, 4)
    req = REQ[st.cls]; ds = np.arange(25.0, req + 1, 25.0)
    ts = np.linspace(0.05, 0.95, 19)
    out = {}
    for dr in (1, -1):
        o_e, o_t = -dr * st.hw / 2, dr * st.hw / 2
        pe = st.xy[idx] + o_e * st.left[idx]; ze = st.lat_z(idx, o_e) + EYE
        vis = np.full(len(idx), req); done = np.zeros(len(idx), bool)
        for d in ds:
            j = idx + dr * int(d / STEP)
            valid = (j >= 0) & (j < n)
            jc = np.clip(j, 0, n - 1)
            pt = st.xy[jc] + o_t * st.left[jc]; zt = st.lat_z(jc, o_t) + EYE
            P = pe[:, None, :] * (1 - ts[None, :, None]) + pt[:, None, :] * ts[None, :, None]
            Z = ze[:, None] * (1 - ts[None, :]) + zt[:, None] * ts[None, :]
            ter = tz(P[..., 0], P[..., 1])
            blk = np.nan_to_num(ter, nan=-1e9) > Z
            if kd is not None:                          # trees: the calibration with the orthophoto comes out better without them
                flat = P.reshape(-1, 2)
                dd, ii = kd.query(flat, distance_upper_bound=2.0)
                hit = np.isfinite(dd)
                top = np.full(len(dd), -1e9); top[hit] = tops[ii[hit]]
                droad, _ = st.tree.query(flat)
                blk |= (hit & (top > Z.ravel()) & (droad > st.hw + 2.5)).reshape(blk.shape)
            b = blk.any(1) & valid & ~done
            vis[b] = d - 25.0
            done |= b
        f = np.interp(np.arange(n), idx, (vis < req).astype(float)) > 0.5
        out[dr] = f
    return out


def _runs(mask):
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    return [(r[0], r[-1]) for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)]


def line_types(st, forbid, node_pts):
    """Line type per row and direction (DASH/WARN_T/CONT), with marking rules: short gaps closed, solid line next
    to junctions and a warning line before each solid one."""
    n = len(st.xy)
    near_j = np.zeros(n, bool)
    for p in node_pts:
        d = np.linalg.norm(st.xy - p, axis=1)
        if d.min() < 15:
            near_j |= d < 50
    types = {}
    for dr in (1, -1):
        f = forbid[dr] | near_j
        # close allowed stretches of less than 60 m between two forbidden ones
        for a, b in _runs(~f):
            if a > 0 and b < n - 1 and (b - a + 1) * STEP < 60:
                f[a:b + 1] = True
        t = np.where(f, CONT, DASH)
        w = int(WARN[st.cls] / STEP)
        for a, b in _runs(f):
            start = a if dr == 1 else b                     # where the solid line starts for the direction of travel
            if dr == 1:
                lo, hi = max(0, start - w), start
            else:
                lo, hi = start + 1, min(n, start + 1 + w)
            seg = t[lo:hi]
            seg[seg == DASH] = WARN_T
            t[lo:hi] = seg
        types[dr] = t
    return types


# ------------------------------------------------------------------------------ textures
def _paint_noise(shape, rng, scale=6):
    return np.clip(0.8 + 0.35 * gaussian_filter(rng.standard_normal(shape), scale), 0.35, 1)


def worn_paint(shape, rng, px):
    """Mask of the paint left on a worn line: flakes, with stretches almost gone. px: pixels per metre."""
    n = lambda sig: (lambda a: a / (a.std() + 1e-6))(gaussian_filter(rng.standard_normal(shape), sig, mode="wrap"))  # noqa: E731
    return 0.75 * n((1.1 * px, 0.4 * px)) + 0.8 * n(0.035 * px) > 0.25


def center_atlas(rng, worn=False):
    """1024x1024 texture: 9 columns of 64 px (combination of line type for each direction), 25 m of road."""
    H, Wc = 1024, 64
    img = np.zeros((H, 1024, 4), np.float32)
    s = (np.arange(H) + 0.5) / H * PERIOD
    o = (np.arange(Wc) - 2 + 0.5) / (Wc - 4) * 0.30 - 0.15        # 2 px of margin on each side
    def on(t):
        return {DASH: (s % 12.5) < 3.5, WARN_T: (s % 5.0) < 3.5, CONT: np.ones_like(s, bool)}[t]
    for ta in (DASH, WARN_T, CONT):
        for tb in (DASH, WARN_T, CONT):
            c = ta * 3 + tb
            m = np.zeros((H, Wc), bool)
            if ta == tb:
                m |= on(ta)[:, None] & (np.abs(o) < 0.06)[None, :]
            else:
                m |= on(ta)[:, None] & ((o > -0.15) & (o < -0.05))[None, :]
                m |= on(tb)[:, None] & ((o > 0.05) & (o < 0.15))[None, :]
            wear = _paint_noise((H, Wc), rng, 3)
            if worn:
                m &= worn_paint((H, Wc), rng, H / PERIOD); wear = 0.72 * wear
            img[:, c * Wc:(c + 1) * Wc, :3] = (0.86 * wear)[..., None]
            img[:, c * Wc:(c + 1) * Wc, 3] = m
    img[..., :3] = np.where(img[..., 3:4] > 0, img[..., :3], 0.8)
    return img


def marks_atlas(rng):
    """1024x1024 atlas of single markings, drawn 'standing up' (driver at the bottom looking up).
    Cells: stop (3 x 7.5 m), give way (3 x 7.5 m), return arrow (1.5 x 5 m)."""
    A = Image.new("RGBA", (1024, 1024), (204, 204, 204, 0))
    d = ImageDraw.Draw(A)
    cells = {}
    W_ = (255, 255, 255, 255)
    # STOP: 0.4 m stop line at the top and elongated letters
    x0, y0, w, h = 0, 0, 256, 640                    # 3 m x 7.5 m -> 85 px/m
    pm = h / 7.5
    d.rectangle([x0 + 6, y0 + int(0.3 * pm), x0 + w - 6, y0 + int(0.7 * pm)], fill=W_)
    txt = Image.new("L", (300, 90), 0)
    ImageDraw.Draw(txt).text((8, 0), "STOP", font=ImageFont.truetype(FONT, 80), fill=255)
    txt = txt.crop(txt.getbbox()).resize((int(w * 0.8), int(2.6 * pm)))
    A.paste(Image.new("RGBA", txt.size, W_), (x0 + int(w * 0.1), y0 + int(2.0 * pm)), txt)
    cells["stop"] = (x0, y0, w, h)
    # GIVE WAY: transverse dashed line and inverted triangle (vertex towards the driver)
    x0 = 264
    for k in range(6):
        xa = x0 + 6 + k * 44
        d.rectangle([xa, y0 + int(0.3 * pm), xa + 28, y0 + int(0.7 * pm)], fill=W_)
    d.polygon([(x0 + 40, y0 + int(1.6 * pm)), (x0 + w - 40, y0 + int(1.6 * pm)), (x0 + w // 2, y0 + int(5.2 * pm))], fill=W_)
    cells["yield"] = (x0, y0, w, h)
    # return arrow: straight stem that curves to the right
    x0, y0, w, h = 528, 0, 128, 426                  # 1.5 m x 5 m
    pts = [(x0 + 40 + 50 * (1 - np.cos(t * np.pi / 2)), y0 + h - 10 - (h - 120) * np.sin(t * np.pi / 2))
           for t in np.linspace(0, 1, 20)]
    d.line(pts, fill=W_, width=14)
    tip = pts[-1]
    d.polygon([(tip[0] + 22, tip[1] - 70), (tip[0] - 26, tip[1] + 6), (tip[0] + 34, tip[1] + 14)], fill=W_)
    cells["arrow"] = (x0, y0, w, h)
    # speed humps (calming.py), one lane wide: teeth up the ramp, bars of the short ones, band of a transverse strip
    x0, y0, w, h = 0, 656, 384, 256
    for k in range(3):
        xa = x0 + 8 + k * 126
        d.polygon([(xa, y0 + h - 8), (xa + 116, y0 + h - 8), (xa + 58, y0 + 12)], fill=W_)
    cells["teeth"] = (x0, y0, w, h)
    x0, y0, w, h = 400, 656, 384, 128
    for k in range(4):
        d.rectangle([x0 + 24 + k * 96, y0 + 4, x0 + 71 + k * 96, y0 + h - 4], fill=W_)
    cells["bars"] = (x0, y0, w, h)
    x0, y0, w, h = 400, 800, 384, 64
    d.rectangle([x0 + 4, y0 + 4, x0 + w - 4, y0 + h - 4], fill=W_)
    cells["bar"] = (x0, y0, w, h)
    img = np.asarray(A).astype(np.float32) / 255
    wear = _paint_noise(img.shape[:2], rng, 4)
    img[..., :3] = np.where(img[..., 3:4] > 0, 0.86 * wear[..., None], 0.8)
    return img, cells


# ------------------------------------------------------------------------------ meshes
def _col(offs, o):
    return int(np.argmin(np.abs(offs - o)))


def center_meshes(st, grids, types, col_index, state=surface.PAINTED):
    """Centre line strips (±0.15 m) by stretches of constant combination, where the paint is in that state (surface.paint);
    nothing on junction rows."""
    out = []
    if not center(st):
        return out
    for sf, offs, P, fade in grids:
        i2 = np.clip(np.round(np.interp(sf, st.s, np.arange(len(st.s)))).astype(int), 0, len(st.s) - 1)
        combo = types[1][i2] * 3 + types[-1][i2]
        junction = (~np.isnan(st.zover[i2]).all(1)) if st.zover is not None else np.zeros(len(sf), bool)
        combo = np.where(junction | ~center_at(st, sf) | (surface.paint(st, sf) != state), -1, combo)
        ja, jb = _col(offs, -surface.CENTER_STRIP), _col(offs, surface.CENTER_STRIP)
        cols = np.arange(ja, jb + 1)
        brk = np.flatnonzero(np.diff(combo)) + 1
        for a, b in zip(np.r_[0, brk], np.r_[brk, len(sf)]):
            c = combo[a]
            if c < 0 or b - a < 2:
                continue
            o = offs[cols]
            u = (c * 64 + 2 + (o + 0.15) / 0.30 * 60) / 1024
            for a2 in range(a, b, 150):                    # pieces of <= 150 m (AC discards long meshes)
                b2 = min(a2 + 151, b + 1, len(sf))         # sharing the boundary row
                Q = P[a2:b2][:, cols].copy(); Q[..., 1] += LIFT
                v = sf[a2:b2] / PERIOD
                UV = np.zeros(Q.shape[:2] + (2,)); UV[..., 0] = u[None, :]; UV[..., 1] = v[:, None]
                if len(Q) >= 2:
                    out.append((Q, UV))
    return out


def rect_world(grid, S0, Ls, O0, Lo, cell, dr, atlas_px=1024):
    """Marking 'standing up' on the carriageway grid inside [S0, S0+Ls] x [O0, O0+Lo] for a driver travelling in
    direction dr. UV: cell (x, y, w, h) of the atlas."""
    sf, offs, P, fade = grid
    ri = np.flatnonzero((sf >= S0 - 1e-6) & (sf <= S0 + Ls + 1e-6))
    ci = np.flatnonzero((offs >= O0 - 1e-6) & (offs <= O0 + Lo + 1e-6))
    if len(ri) < 2 or len(ci) < 2:
        return None
    Q = P[ri][:, ci].copy(); Q[..., 1] += LIFT
    a = (sf[ri] - S0) / Ls; b = (offs[ci] - O0) / Lo
    if dr == 1:
        vv, uu = 1 - a, 1 - b
    else:
        vv, uu = a, b
    x, y, w, h = cell
    UV = np.zeros(Q.shape[:2] + (2,))
    UV[..., 0] = ((x + uu * w) / atlas_px)[None, :]
    UV[..., 1] = ((y + vv * h) / atlas_px)[:, None]
    return Q, UV


def junction_marks(st, grids, strokes, find_main, cells):
    """STOP or give way painted where each secondary road arrives at a junction."""
    out = []
    kidx = np.flatnonzero(st.keep)
    if not len(kidx) or getattr(st, "ring", False):     # roundabout arc: it has priority, no give way
        return out
    for kk, nd in enumerate(st.ends):
        if not isinstance(nd, int) or kk in getattr(st, "splits", {}):        # split access: ramps.give_way
            continue
        end_i = 0 if kk == 0 else len(st.xy) - 1
        main = find_main(st, strokes, st.xy[end_i])
        if main is None:
            continue
        dr = 1 if kk == 1 else -1
        s_end = st.s[kidx[-1]] if dr == 1 else st.s[kidx[0]]
        if kk in getattr(st, "exit_s", {}):              # where it fully leaves the main road (oblique entry)
            s_end = min(s_end, st.exit_s[kk]) if dr == 1 else max(s_end, st.exit_s[kk])
        key = "stop" if (main.cls == "primary" or st.cls == "tertiary") else "yield"
        S0 = s_end - 7.8 if dr == 1 else s_end + 0.3
        O0, Lo = (-st.hw, st.hw) if dr == 1 else (0.0, st.hw)
        for g in grids:
            if g[0][0] <= S0 and S0 + 7.5 <= g[0][-1]:
                r = rect_world(g, S0, 7.5, O0, Lo, cells[key], dr)
                if r is not None:
                    out.append(r)
                break
    return out


def return_arrows(st, grids, types, cells):
    """Return arrow in the opposite lane ~40 m before each solid line (national and regional roads)."""
    out = []
    if not center(st) or st.cls == "tertiary":
        return out
    for dr in (1, -1):
        t = types[dr]
        for a, b in _runs(t == CONT):
            start = a if dr == 1 else b
            s_arr = st.s[start] - dr * 40.0
            if surface.paint(st, s_arr) == surface.BARE:
                continue
            S0 = s_arr - 5.0 if dr == 1 else s_arr
            lane_c = dr * st.hw / 2                     # overtaking lane of that direction
            for g in grids:
                if g[0][0] <= S0 and S0 + 5.0 <= g[0][-1]:
                    r = rect_world(g, S0, 5.0, lane_c - 0.75, 1.5, cells["arrow"], dr)
                    if r is not None:
                        out.append(r)
                    break
    return out


def studs(st, grids, L, edge_line):
    """Cat's eyes on the edge lines: every 12.5 m in bends (R < 300 m), every 25 m on straights."""
    out = []
    if not edges(st):
        return out
    R = 1 / np.maximum(np.abs(st.k), 1e-4)
    s_list, s = [], 5.0
    while s < st.s[-1] - 5:
        s_list.append(s)
        i = int(np.searchsorted(st.s, s))
        s += 12.5 if R[min(i, len(R) - 1)] < 300 else 25.0
    s_arr = np.array(s_list)
    for sf, offs, P, fade in grids:
        sel = s_arr[(s_arr > sf[0]) & (s_arr < sf[-1])]
        sel = sel[edges_at(st, sel) & surface.has_studs(st, sel)]
        for s0 in sel:
            k = int(np.searchsorted(sf, s0)) - 1; fk = (s0 - sf[k]) / (sf[k + 1] - sf[k])
            if fade[k] < 0.5:
                continue
            for side in (1, -1):
                o = side * edge_line
                j = int(np.searchsorted(offs, o)) - 1; j = min(max(j, 0), len(offs) - 2)
                fj = (o - offs[j]) / (offs[j + 1] - offs[j])
                q = lambda A: (A[k, j] * (1 - fj) + A[k, j + 1] * fj) * (1 - fk) + (A[k + 1, j] * (1 - fj) + A[k + 1, j + 1] * fj) * fk
                c = q(P)
                tv = P[k + 1, j] - P[k, j]; tv[1] = 0; tv /= np.linalg.norm(tv) + 1e-9
                nv = np.array([-tv[2], 0, tv[0]])
                out.append(_box(c + np.array([0, 0.002, 0]), tv, nv, 0.10, 0.10, 0.02))
    return out


def _box(c, t, n, lt, ln, h):
    pts = []
    for dy in (0.0, h):
        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            pts.append(c + t * a * lt / 2 + n * b * ln / 2 + np.array([0, dy, 0]))
    P = np.array(pts)
    quads = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7)]
    V, T = [], []
    cen = P.mean(0)
    for q in quads:
        base = len(V)
        V += [P[i] for i in q]
        tri = np.array([[base, base + 1, base + 2], [base, base + 2, base + 3]])
        a_, b_, c_ = np.array(V[base]), np.array(V[base + 1]), np.array(V[base + 2])
        nn = np.cross(b_ - a_, c_ - a_)
        if np.dot(nn, (a_ + b_ + c_) / 3 - cen) < 0:
            tri = tri[:, [0, 2, 1]]
        T.append(tri)
    V = np.array(V)
    return V, np.full((len(V), 2), 0.5), np.vstack(T)


def grid_mesh(Q, UV):
    from meshutil import orient_up, strip_tris
    pos = Q.reshape(-1, 3)
    return pos, UV.reshape(-1, 2), orient_up(pos, strip_tris(Q.shape[0], Q.shape[1]))
