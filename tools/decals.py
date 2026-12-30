"""Road surface decals: broken potholes, repair patches, alligator cracking, edge cracks and crack sealing.
On very bad roads (surface.BROKEN), also craters, washed-out asphalt and areas where its top layer has come off.

They match the physical irregularities (surface.py): each physical pothole gets its decal; the patches and the
alligator cracking go where the surface is worse (env) and the edge cracks where the edge is sunken (e1).
The mesh of each decal is made of the exact vertices of the carriageway (build_track.road_grid) raised 4 mm, so it
follows every deformation without sinking or floating. Visual only (no physics), visible up to 150 m. None goes on a lane with newer
asphalt than its road (surface.renewed): it is left out after its draws, so that the others stay where they were. Those of the very bad
roads have soft edges (a blended texture, draw_worn_atlas) and lie over the road markings, which they dirty and break.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter

import surface

import mapcfg as _M

ROOT = Path(__file__).resolve().parents[1]
ATLAS = 2048
LIFT = 0.004
LIFT_WORN = 0.006                # over the markings (5 mm)
LIFT_CRATER = 0.0065
CRATER = 1.9                     # half side of the cell of a crater, in radii of the pothole: cracks and gravel around it
# densities per km: surface.LEVELS (besides one decal per physical pothole)


# ------------------------------------------------------------------------------ textures
def _grain(size):
    f = next((_M.CC0 / "Asphalt033").glob("*_Color.jpg"))
    a = np.asarray(Image.open(f).convert("L").resize(size, Image.LANCZOS)).astype(np.float32) / 255
    return a / a.mean()


def _blob(h, w, rng, rough=0.18, fill=0.82):
    """Irregular mask (0/1) that covers ~fill of the rectangle."""
    yy, xx = np.mgrid[0:h, 0:w]
    dx = (xx - w / 2) / (w / 2); dy = (yy - h / 2) / (h / 2)
    ang = np.arctan2(dy, dx)
    rad = np.ones_like(ang)
    for k in range(2, 9):
        rad += rough / k * np.cos(k * ang + rng.uniform(0, 6.3))
    n = gaussian_filter(rng.standard_normal((h, w)), 3)
    return (np.hypot(dx, dy) + 0.15 * n / (n.std() + 1e-6) * 0.3) < fill * rad


def _cracks(h, w, rng, n_seeds, width, mask=None):
    """Crack network (Voronoi edges) as a line mask."""
    pts = np.column_stack([rng.uniform(0, w, n_seeds), rng.uniform(0, h, n_seeds)])
    yy, xx = np.mgrid[0:h, 0:w]
    jit = gaussian_filter(rng.standard_normal((h, w)), 2) * 2.5
    d = np.full((h, w), np.inf); d2 = np.full((h, w), np.inf)
    for px, py in pts:
        dist = np.hypot(xx - px + jit, yy - py - jit)
        m = dist < d
        d2 = np.where(m, d, np.minimum(d2, dist)); d = np.where(m, dist, d)
    lines = (d2 - d) < width
    return lines & mask if mask is not None else lines


def _snake(h, w, rng, width, branches=0):
    """Meandering longitudinal line (along the height of the cell) with short branches."""
    img = Image.new("L", (w, h), 0); dr = ImageDraw.Draw(img)
    y = np.linspace(0, h, 60)
    x = w / 2 + np.cumsum(rng.normal(0, w * 0.03, 60)); x = np.clip(x - x.mean() + w / 2, width, w - width)
    dr.line(list(zip(x, y)), fill=255, width=int(width))
    for _ in range(branches):
        i = rng.integers(5, 55); L = rng.uniform(h * 0.03, h * 0.08)
        a = rng.choice([-1, 1]) * rng.uniform(0.4, 1.1)
        bx = [x[i]]; by = [y[i]]
        for t in range(6):
            bx.append(bx[-1] + np.sin(a) * L / 6 + rng.normal(0, 1)); by.append(by[-1] + np.cos(a) * L / 6)
        dr.line(list(zip(bx, by)), fill=255, width=max(1, int(width * 0.6)))
    return np.asarray(img) > 0


class Atlas:
    def __init__(self, size=ATLAS):
        self.size = size
        self.img = np.zeros((size, size, 4), np.float32)
        self.cells = {}
        self.x = self.y = self.rowh = 0

    def put(self, kind, tile):
        h, w = tile.shape[:2]
        if self.x + w > self.size:
            self.x = 0; self.y += self.rowh + 8; self.rowh = 0
        x0, y0 = self.x, self.y
        self.img[y0:y0 + h, x0:x0 + w] = tile
        self.x += w + 8; self.rowh = max(self.rowh, h)
        # half a pixel inwards so that filtering does not pick the neighbouring cell
        self.cells.setdefault(kind, []).append(((x0 + 1) / self.size, (y0 + 1) / self.size, (x0 + w - 1) / self.size, (y0 + h - 1) / self.size))


def draw_atlas(seed=4):
    """Cells with x = transverse and y = longitudinal (v of the mesh along the road)."""
    rng = np.random.default_rng(seed)
    A = Atlas()
    def tile(rgb, alpha):
        t = np.zeros(alpha.shape + (4,), np.float32)
        t[..., :3] = np.clip(rgb, 0, 1); t[..., 3] = alpha
        return t
    # broken potholes (256 x 256)
    for _ in range(4):
        h = w = 256
        m = _blob(h, w, rng, 0.25, 0.8)
        g = _grain((w, h))
        inner = _blob(h, w, rng, 0.3, 0.55) & m
        val = np.where(inner, 0.11, 0.17) * g ** 1.4
        speck = (rng.random((h, w)) < 0.04) & m
        val = np.where(speck, 0.42, val)
        rim = m & ~gaussian_filter(m.astype(float), 2).__gt__(0.9)
        val = np.where(rim, 0.08, val)
        A.put("hole", tile(np.dstack([val, val, val * 0.97]), m.astype(np.float32)))
    # repair patches (256 x 512): new darker asphalt or old lighter one, with black sealing
    for k in range(4):
        h, w = 512, 256
        yy, xx = np.mgrid[0:h, 0:w]
        nrm = lambda n, sig: (lambda a: a / (a.std() + 1e-6))(gaussian_filter(rng.standard_normal(n), sig))
        xl = 10 + 5 * nrm(h, 12); xr = w - 10 - 5 * nrm(h, 12)
        yt = 12 + 6 * nrm(w, 10); yb = h - 12 - 6 * nrm(w, 10)
        m = (xx > xl[:, None]) & (xx < xr[:, None]) & (yy > yt[None, :]) & (yy < yb[None, :])
        bite = _blob(h, w, rng, 0.3, 0.3)                      # some bite in a corner
        m &= ~np.roll(np.roll(bite, int(h * 0.45), 0), int(w * 0.45), 1) if rng.random() < 0.5 else True
        g = _grain((w, h))
        tone = (0.19, 0.22, 0.34, 0.37)[k]
        val = tone * g ** 1.2
        border = m & ~(gaussian_filter(m.astype(float), 2.5) > 0.97)
        val = np.where(border, 0.07, val)
        A.put("patch", tile(np.dstack([val, val, val * 0.98]), m.astype(np.float32)))
    # alligator cracking (128 x 512)
    for _ in range(3):
        h, w = 512, 128
        reg = _blob(h, w, rng, 0.2, 0.9)
        lines = _cracks(h, w, rng, 70, 1.6, reg)
        A.put("gator", tile(np.full((h, w, 3), 0.07), lines.astype(np.float32)))
    # longitudinal edge cracks (64 x 1024 = 0.5 m x 8 m)
    for _ in range(4):
        lines = _snake(1024, 64, rng, 3, branches=10)
        A.put("edge", tile(np.full((1024, 64, 3), 0.07), lines.astype(np.float32)))
    # tar sealing (64 x 1024): shiny black band of ~4 cm
    for _ in range(3):
        lines = _snake(1024, 64, rng, 6, branches=3)
        A.put("tar", tile(np.full((1024, 64, 3), 0.035), lines.astype(np.float32)))
    # colour bleeding under the transparent part
    a = A.img[..., 3:4]
    A.img[..., :3] = np.where(a > 0, A.img[..., :3], 0.2)
    return A


def draw_worn_atlas(seed=11):
    """Blended cells for the very bad roads: wear and scab (3.2 x 8 m areas) and crater. Same axes as draw_atlas."""
    rng = np.random.default_rng(seed)
    A = Atlas()
    norm = lambda a: a / (a.std() + 1e-6)                                                           # noqa: E731
    noise = lambda h, w, sig: norm(gaussian_filter(rng.standard_normal((h, w)), sig, mode="wrap"))  # noqa: E731
    step = lambda x, a, b: surface._smooth01((x - a) / (b - a))                                     # noqa: E731
    over = lambda rgb, al, col, a: (rgb * (1 - a[..., None]) + np.asarray(col) * a[..., None], np.maximum(al, a))  # noqa: E731
    DUST, BASE, SEAL = (0.41, 0.375, 0.325), (0.20, 0.18, 0.155), (0.24, 0.25, 0.265)
    h, w = 1024, 504
    yy, xx = np.mgrid[0:h, 0:w]
    border = np.minimum(np.minimum(xx, w - 1 - xx) / (w * 0.22), np.minimum(yy, h - 1 - yy) / (h * 0.14))
    for kind, n in (("wear", 2), ("scab", 2)):
        for _ in range(n):
            soft = step(border + 0.22 * noise(h, w, 22), 0.15, 0.9)          # ragged soft outline
            m1, m2 = noise(h, w, (60, 26)), noise(h, w, (16, 9))
            g = np.tile(_grain((252, 256)), (4, 2))[:h, :w, None]
            # washed out: dust in the pores, with stains and smears of old sealing
            rgb = np.ones((h, w, 3)) * DUST; al = np.clip(0.42 + 0.16 * m1 + 0.10 * m2, 0.05, 0.75)
            rgb, al = over(rgb, al, SEAL, 0.75 * step(noise(h, w, (48, 20)), 1.0, 1.5))
            rgb, al = over(rgb, al, BASE, 0.65 * step(0.7 * noise(h, w, (14, 10)) + 0.5 * m1, 1.0, 1.5))
            if kind == "scab":                                              # the top layer gone: sharp edge, dark on one side
                f = 0.8 * noise(h, w, (20, 15)) + 0.35 * noise(h, w, 5)
                gone = step(f, 0.86, 0.94)
                rgb, al = over(rgb, al, BASE, 0.88 * gone)
                lip = gone * (1 - step(f, 0.98, 1.22))
                rgb, al = over(rgb, al, (0.085, 0.08, 0.07), 0.8 * lip)
                rgb, al = over(rgb, al, (0.50, 0.47, 0.42), 0.5 * step(f, 0.70, 0.84) * (1 - gone))
            stones = gaussian_filter((rng.random((h, w)) < 0.012).astype(float), 0.8) * 5
            rgb, al = over(rgb, al, (0.56, 0.53, 0.47), np.clip(stones, 0, 1) * 0.6)
            A.put(kind, np.dstack([np.clip(rgb * g ** 0.8, 0, 1), al * soft]).astype(np.float32))
    h = w = 496
    yy, xx = np.mgrid[0:h, 0:w]
    dx, dy = (xx - w / 2) / (w / 2) * CRATER, (yy - h / 2) / (h / 2) * CRATER       # in radii of the pothole
    ang, dist = np.arctan2(dy, dx), np.hypot(dx, dy)
    for _ in range(8):
        edge = 0.90 + sum(0.20 / k ** 0.8 * np.cos(k * ang + rng.uniform(0, 6.3)) for k in range(2, 10))
        q = dist / np.maximum(edge, 0.4) + 0.035 * noise(h, w, 5)                    # 1 = the broken rim
        g = _grain((w, h))[..., None]
        out = 1 - step(dist, 1.35, 1.8)
        rgb = np.ones((h, w, 3)) * DUST; al = 0.55 * (1 - step(q, 1.0, 1.45 + 0.1 * noise(h, w, 18)))      # worn ring
        cr = _cracks(h, w, rng, 60, 2.4).astype(float)
        rgb, al = over(rgb, al, (0.07, 0.07, 0.065), 0.9 * gaussian_filter(cr, 0.6) * (1 - step(q + 0.12 * noise(h, w, 25), 1.2, 1.6)) * out)
        rgb, al = over(rgb, al, (0.52, 0.49, 0.44), 0.7 * (1 - step(np.abs(q - 1.06), 0.02, 0.07)))        # chipped rim
        ins = 1 - step(q, 0.97, 1.01)
        floor = 1.1 * np.asarray(BASE) * (1 + 0.16 * noise(h, w, 12))[..., None]
        dark = 0.5 + 0.5 * np.cos(ang - rng.uniform(0, 6.3))                        # in shadow under the rim, more on one side
        shade = 1 - (0.25 + 0.4 * dark) * step(q, 0.70, 0.98)
        rgb = rgb * (1 - ins[..., None]) + floor * shade[..., None] * ins[..., None]; al = np.maximum(al, ins)
        # loose gravel: inside and thrown around
        st_ = np.zeros((h, w))
        for _k in range(150):
            a, d = rng.uniform(0, 2 * np.pi), 1.35 * np.sqrt(rng.uniform(0, 1))
            x, y = w / 2 * (1 + d * np.cos(a) / CRATER), h / 2 * (1 + d * np.sin(a) / CRATER); rr = rng.uniform(1.0, 3.0)
            if 6 < x < w - 6 and 6 < y < h - 6:
                i0, j0 = int(y), int(x); sl = np.s_[i0 - 5:i0 + 6, j0 - 5:j0 + 6]
                st_[sl] = np.maximum(st_[sl], (np.hypot(yy[sl] - y, xx[sl] - x) < rr) * rng.uniform(0.5, 1))
        rgb, al = over(rgb, al, (0.50, 0.47, 0.42), st_ * 0.65 * out)
        A.put("crater", np.dstack([np.clip(rgb * g ** 1.2, 0, 1), al * out]).astype(np.float32))
    a = A.img[..., 3:4]
    A.img[..., :3] = np.where(a > 0, A.img[..., :3], DUST)
    return A


# ------------------------------------------------------------------------------ placement and mesh
def _rect(grid, s_lo, s_hi, o_lo, o_hi, cell, flip_u=False, exact=False, lift=LIFT):
    """Decal on the carriageway vertices that cover [s_lo, s_hi] x [o_lo, o_hi] (snapped to the grid, or with exact=True at
    its true size and place: for cells with a transparent border)."""
    sf, offs, P, fade = grid
    if s_lo < sf[0] or s_hi > sf[-1]:
        return None
    ia = max(int(np.searchsorted(sf, s_lo, "right")) - 1, 0); ib = min(int(np.searchsorted(sf, s_hi, "left")), len(sf) - 1)
    ja = max(int(np.searchsorted(offs, o_lo, "right")) - 1, 0); jb = min(int(np.searchsorted(offs, o_hi, "left")), len(offs) - 1)
    if ib - ia < 1 or jb - ja < 1 or fade[ia:ib + 1].min() < 0.3:
        return None
    Q = P[ia:ib + 1, ja:jb + 1].copy(); Q[..., 1] += lift
    u0, v0, u1, v1 = cell
    if exact:
        a0, a1, b0, b1 = o_lo, o_hi, s_lo, s_hi
    else:
        a0, a1, b0, b1 = offs[ja], offs[jb], sf[ia], sf[ib]
    uo = np.clip((offs[ja:jb + 1] - a0) / (a1 - a0), 0, 1)
    if flip_u:
        uo = 1 - uo
    vs = np.clip((sf[ia:ib + 1] - b0) / (b1 - b0), 0, 1)
    UV = np.zeros(Q.shape[:2] + (2,))
    UV[..., 0] = u0 + uo[None, :] * (u1 - u0)
    UV[..., 1] = v0 + vs[:, None] * (v1 - v0)
    from meshutil import orient_up, strip_tris
    pos = Q.reshape(-1, 3)
    return pos, UV.reshape(-1, 2), orient_up(pos, strip_tris(Q.shape[0], Q.shape[1]))


def place(st, grids, A, rng, worn=None):
    """Decals of a stroke. grids: output of build_track.road_grid(st). With worn (draw_worn_atlas), returns also the blended
    ones: (decals, blended decals, counts)."""
    hw = st.hw; lane_c = hw / 2
    out, soft, counts = [], [], {}
    def room(s0, half_len, o_lo, o_hi):
        """(o_lo, o_hi) cut at the centreline if the asphalt of the other lane is newer than that of the road, or None if that of
        its own lane is, or if too little is left."""
        lanes = surface.renewed_lanes(st, s0 - half_len - 1.0, s0 + half_len + 1.0)       # 1 m: the vertices it is snapped to
        if not any(lanes):
            return o_lo, o_hi
        left = o_lo + o_hi > 0
        if lanes[0 if left else 1]:
            return None
        lo, hi = (max(o_lo, 0.0), o_hi) if left else (o_lo, min(o_hi, 0.0))
        return (lo, hi) if hi - lo > 0.6 * (o_hi - o_lo) else None
    def add_soft(kind, s0, half_len, oc, half_w, lift):
        cells = worn.cells[kind]
        cell = cells[rng.integers(len(cells))]
        if rng.random() < 0.5:
            cell = (cell[0], cell[3], cell[2], cell[1])
        for g in grids:
            if g[0][0] <= s0 - half_len and s0 + half_len <= g[0][-1]:
                flip, w = rng.random() < 0.5, room(s0, half_len, oc - half_w, oc + half_w)
                r = _rect(g, s0 - half_len, s0 + half_len, *w, cell, flip, True, lift) if w else None
                if r is not None:
                    soft.append(r); counts[kind] = counts.get(kind, 0) + 1
                return
    def add(kind, s0, half_len, o_lo, o_hi, **kw):
        cells = A.cells[kind]
        cell = cells[rng.integers(len(cells))]
        for g in grids:
            if g[0][0] <= s0 - half_len and s0 + half_len <= g[0][-1]:
                w = room(s0, half_len, max(o_lo, -hw), min(o_hi, hw))
                r = _rect(g, s0 - half_len, s0 + half_len, *w, cell, **kw) if w else None
                if r is not None:
                    out.append(r); counts[kind] = counts.get(kind, 0) + 1
                return
    Ltot = st.s[-1]
    def spots(kind, per):
        """Candidate places: per times the density of the level of each place (surface.LEVELS)."""
        top = max(p[kind] for p in surface.LEVELS)
        cand = rng.uniform(0, Ltot, int(top * Ltot / 1000 * per))
        return cand[rng.uniform(0, top, len(cand)) < surface.param(st, cand, kind)]
    if worn is not None:                                  # first: the craters are drawn over them
        for kind in ("wear", "scab"):
            # evenly spread and on alternate sides: at random, clean gaps were left in the worst roads
            top = max(p[kind] for p in surface.LEVELS)
            n = int(top * Ltot / 1000)
            cand = (np.arange(n) + rng.uniform(0, 1, n)) / max(n, 1) * Ltot
            keep = rng.uniform(0, top, n) < surface.param(st, cand, kind)
            for i in np.flatnonzero(keep):
                half_w = rng.uniform(1.2, 2.0)
                oc = (1 if i % 2 else -1) * rng.uniform(0.15, 1) * max(hw - 0.6 * half_w, 0)
                add_soft(kind, cand[i], rng.uniform(2.5, 5.0), oc, half_w, LIFT_WORN)
    # one decal per physical pothole (30 % as sunken patching)
    for s0, o0, r, dep in st.surf_holes_all:
        if worn is not None and surface.broken(st, s0):
            add_soft("crater", s0, CRATER * r, o0, CRATER * r, LIFT_CRATER)
        elif rng.random() < 0.3:
            add("patch", s0, r + rng.uniform(0.4, 1.2), o0 - r - 0.5, o0 + r + 0.5)
        else:
            add("hole", s0, r + 0.15, o0 - r - 0.15, o0 + r + 0.15)
    # patches and alligator cracking where the surface is worse
    for kind, lim in (("patch", 1.0), ("gator", 0.85)):
        cand = spots(kind, 2.5)
        env, _ = surface.condition(st, cand)
        for s0 in cand[(env > lim) & (rng.random(len(cand)) < 0.45)]:
            side = rng.choice([-1, 1])
            if kind == "patch":
                half = rng.uniform(0.8, 2.6); wdt = rng.uniform(0.9, min(2.6, hw))
                oc = side * rng.uniform(wdt / 2, hw - wdt / 2 + 0.01)
                add("patch", s0, half, oc - wdt / 2, oc + wdt / 2)
            else:
                oc = side * (lane_c + rng.choice([-1, 1]) * surface.WHEEL)
                add("gator", s0, rng.uniform(1.0, 2.2), oc - 0.5, oc + 0.5)
    # edge cracks where the edge is sunken
    cand = spots("edge_crack", 2)
    _, e1 = surface.condition(st, cand)
    for s0 in cand[(e1 > 1.0) & (rng.random(len(cand)) < 0.5)]:
        side = rng.choice([-1, 1])
        oc = side * (hw - rng.uniform(0.25, 0.6))
        add("edge", s0, 4.0, oc - 0.25, oc + 0.25)
    # tar sealing: on the centreline or in the lane
    for s0 in spots("tar", 1):
        oc = rng.choice([0.0, -lane_c, lane_c]) + rng.normal(0, 0.3)
        add("tar", s0, 4.0, oc - 0.25, oc + 0.25)
    return out, soft, counts


# ------------------------------------------------------------------------------ fallen leaves (autumn)
LEAF_CLASSES = {"red": (0.55, 0.14, 0.08), "orange": (0.70, 0.32, 0.07), "yellow": (0.72, 0.58, 0.10), "brown": (0.42, 0.27, 0.12)}
LEAF_LIFT = 0.007
LEAF_REACH = 12.0                # m from the edge of the asphalt: the trees farther than this drop no leaf on it


def leaf_class(rgb):
    """Class of the fallen leaves of a tree whose crown has this colour (autumn palettes), or None: a green crown drops
    green leaves, which cannot be told from the road's dirt."""
    r, g, b = (float(v) for v in rgb)
    if g > r * 0.98:
        return None
    if g < 0.35 * r:
        return "red"
    if g < 0.6 * r:
        return "orange"
    return "yellow" if r > 0.5 and g > 0.65 * r else "brown"


def draw_leaf_atlas(seed=8, variants=3):
    """Cells of 240 x 240 (about 2.5 m of road) with ~80 small leaves, thinning out towards the edges of the cell, in each class of colour: x = transverse, y = along."""
    rng = np.random.default_rng(seed)
    A = Atlas(1024)
    n = 240                                              # 4 x 3 cells fit in 1024
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    for name, base in LEAF_CLASSES.items():
        for _ in range(variants):
            rgb = np.zeros((n, n, 3), np.float32); alpha = np.zeros((n, n), np.float32)
            for _k in range(80):
                cx, cy = np.clip(rng.normal(n / 2, n * 0.2, 2), 24, n - 24); ang = rng.uniform(0, np.pi); a, b = rng.uniform(6.0, 10.0), rng.uniform(3.2, 5.5)
                dx, dy = xx - cx, yy - cy
                u = dx * np.cos(ang) + dy * np.sin(ang); v = -dx * np.sin(ang) + dy * np.cos(ang)
                m = (u / a) ** 2 + (v / (b * (1 - 0.35 * np.clip(u / a, -1, 1)))) ** 2 < 1      # pointed at one end
                col = np.array(base) * rng.uniform(0.7, 1.25) * (1 + 0.1 * rng.standard_normal(3))
                shade = np.where(np.abs(v) < 0.6, 0.7, 1.0)[..., None]                              # the midrib
                rgb[m] = np.clip(col * shade[m], 0, 1); alpha[m] = 1
            t = np.zeros((n, n, 4), np.float32); t[..., :3] = rgb; t[..., 3] = alpha
            A.put("leaf_" + name, t)
    a = A.img[..., 3:4]
    A.img[..., :3] = np.where(a > 0, A.img[..., :3], 0.3)
    return A


def place_leaves(st, grids, A, rng, trees, density=1.0, reach=LEAF_REACH):
    """Fallen leaves on the asphalt of a stroke, under the deciduous trees that stand within `reach` m of its edge and
    whose crowns are of an autumn colour. trees = (KD-tree of their positions, class of the leaves of each, height).
    More of them next to the edge, on the side of the tree. -> list of meshes."""
    from scipy.spatial import cKDTree
    kd, cls, hgt = trees
    hw = st.hw
    near = sorted({j for lst in kd.query_ball_point(st.xy[::2], hw + reach) for j in lst})
    if not near:
        return []
    road = cKDTree(st.xy)
    d, i = road.query(kd.data[near])
    out = []
    for k, j in enumerate(near):
        edge = max(d[k] - hw, 0.0)
        if edge > reach:
            continue
        lam = density * 3.0 * (hgt[j] / 12.0) * (1 - edge / reach) ** 1.5
        n = min(int(rng.poisson(lam)), 8)
        if not n:
            continue
        side = 1.0 if np.dot(kd.data[j] - st.xy[i[k]], st.left[i[k]]) > 0 else -1.0
        cells = A.cells["leaf_" + LEAF_CLASSES_NAMES[cls[j]]]
        for _ in range(n):
            s0 = st.s[i[k]] + rng.normal(0, 4.0)
            half = rng.uniform(0.9, 2.0)
            wid = rng.uniform(1.0, 2.2)
            # Traffic sweeps the wheel tracks (about the middle of each lane) and leaves the leaves along the edges
            # and the centre line: mostly the edge on the side of the tree, then the centre, a few on the far edge.
            u = rng.random()
            if u < 0.5:
                oc = side * (hw - rng.uniform(0.0, 1.2) - wid / 2)
            elif u < 0.85:
                oc = rng.normal(0.0, 0.3)
            else:
                oc = -side * (hw - rng.uniform(0.0, 1.0) - wid / 2)
            cell = cells[rng.integers(len(cells))]
            for g in grids:
                if g[0][0] <= s0 - half and s0 + half <= g[0][-1]:
                    r = _rect(g, s0 - half, s0 + half, max(oc - wid / 2, -hw), min(oc + wid / 2, hw), cell,
                              rng.random() < 0.5, True, LEAF_LIFT)
                    if r is not None:
                        out.append(r)
                    break
    return out


LEAF_CLASSES_NAMES = list(LEAF_CLASSES)


def load_leaf_trees(build_dir):
    """(KD-tree, class index, height) of the trees of build/trees/instances.npz whose crown is of an autumn colour, or None
    (no trees, or built in another season: no tone)."""
    import seasons
    from scipy.spatial import cKDTree
    f = Path(build_dir) / "trees" / "instances.npz"
    if not f.exists():
        return None
    z = np.load(f, allow_pickle=True)
    if "tone" not in z.files:
        return None
    names = [str(n) for n in z["species"]]
    cls = np.full(len(z["x"]), -1, np.int8)
    for k, name in enumerate(names):
        pal = seasons.palette_key(name)
        if pal is None:
            continue
        tones = seasons.tones(pal)
        for t in range(len(tones)):
            c = leaf_class(tones[t][1])
            if c is not None:
                cls[(z["sp"] == k) & (z["tone"] == t)] = LEAF_CLASSES_NAMES.index(c)
    keep = cls >= 0
    if not keep.any():
        return None
    return cKDTree(np.column_stack([z["x"][keep], z["y"][keep]])), cls[keep], z["h"][keep]
