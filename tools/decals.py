"""Calcos del firme: baches rotos, parches de reparación, piel de cocodrilo, grietas de borde y sellados.

Coinciden con las irregularidades físicas (surface.py): cada bache físico lleva su calco; los parches y la piel
de cocodrilo van donde el firme está peor (env) y las grietas de borde donde el borde está hundido (e1).
La malla de cada calco son los vértices exactos de la calzada (build_track.road_grid) elevados 4 mm, así que
sigue cada deformación sin hundirse ni flotar. Solo visuales (sin física), visibles hasta 150 m.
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
# densidades por km (además de un calco por bache físico)
DENS = {
    "primary":   dict(patch=5, gator=3, edge=0, tar=12),
    "secondary": dict(patch=14, gator=10, edge=15, tar=8),
    "tertiary":  dict(patch=24, gator=18, edge=30, tar=2),
}


# ------------------------------------------------------------------------------ texturas
def _grain(size):
    f = next((_M.CC0 / "Asphalt033").glob("*_Color.jpg"))
    a = np.asarray(Image.open(f).convert("L").resize(size, Image.LANCZOS)).astype(np.float32) / 255
    return a / a.mean()


def _blob(h, w, rng, rough=0.18, fill=0.82):
    """Máscara irregular (0/1) que ocupa ~fill del rectángulo."""
    yy, xx = np.mgrid[0:h, 0:w]
    dx = (xx - w / 2) / (w / 2); dy = (yy - h / 2) / (h / 2)
    ang = np.arctan2(dy, dx)
    rad = np.ones_like(ang)
    for k in range(2, 9):
        rad += rough / k * np.cos(k * ang + rng.uniform(0, 6.3))
    n = gaussian_filter(rng.standard_normal((h, w)), 3)
    return (np.hypot(dx, dy) + 0.15 * n / (n.std() + 1e-6) * 0.3) < fill * rad


def _cracks(h, w, rng, n_seeds, width, mask=None):
    """Red de grietas (bordes de Voronoi) como máscara de líneas."""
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
    """Línea longitudinal serpenteante (a lo largo de la altura de la celda) con ramas cortas."""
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
    def __init__(self):
        self.img = np.zeros((ATLAS, ATLAS, 4), np.float32)
        self.cells = {}
        self.x = self.y = self.rowh = 0

    def put(self, kind, tile):
        h, w = tile.shape[:2]
        if self.x + w > ATLAS:
            self.x = 0; self.y += self.rowh + 8; self.rowh = 0
        x0, y0 = self.x, self.y
        self.img[y0:y0 + h, x0:x0 + w] = tile
        self.x += w + 8; self.rowh = max(self.rowh, h)
        # medio píxel hacia dentro para que el filtrado no coja la celda vecina
        self.cells.setdefault(kind, []).append(((x0 + 1) / ATLAS, (y0 + 1) / ATLAS, (x0 + w - 1) / ATLAS, (y0 + h - 1) / ATLAS))


def draw_atlas(seed=4):
    """Celdas con x = transversal y y = longitudinal (v de la malla a lo largo de la vía)."""
    rng = np.random.default_rng(seed)
    A = Atlas()
    def tile(rgb, alpha):
        t = np.zeros(alpha.shape + (4,), np.float32)
        t[..., :3] = np.clip(rgb, 0, 1); t[..., 3] = alpha
        return t
    # baches rotos (256 x 256)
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
    # parches de reparación (256 x 512): asfalto nuevo más oscuro o viejo más claro, con sellado negro
    for k in range(4):
        h, w = 512, 256
        yy, xx = np.mgrid[0:h, 0:w]
        nrm = lambda n, sig: (lambda a: a / (a.std() + 1e-6))(gaussian_filter(rng.standard_normal(n), sig))
        xl = 10 + 5 * nrm(h, 12); xr = w - 10 - 5 * nrm(h, 12)
        yt = 12 + 6 * nrm(w, 10); yb = h - 12 - 6 * nrm(w, 10)
        m = (xx > xl[:, None]) & (xx < xr[:, None]) & (yy > yt[None, :]) & (yy < yb[None, :])
        bite = _blob(h, w, rng, 0.3, 0.3)                      # algún mordisco en una esquina
        m &= ~np.roll(np.roll(bite, int(h * 0.45), 0), int(w * 0.45), 1) if rng.random() < 0.5 else True
        g = _grain((w, h))
        tone = (0.19, 0.22, 0.34, 0.37)[k]
        val = tone * g ** 1.2
        border = m & ~(gaussian_filter(m.astype(float), 2.5) > 0.97)
        val = np.where(border, 0.07, val)
        A.put("patch", tile(np.dstack([val, val, val * 0.98]), m.astype(np.float32)))
    # piel de cocodrilo (128 x 512)
    for _ in range(3):
        h, w = 512, 128
        reg = _blob(h, w, rng, 0.2, 0.9)
        lines = _cracks(h, w, rng, 70, 1.6, reg)
        A.put("gator", tile(np.full((h, w, 3), 0.07), lines.astype(np.float32)))
    # grietas longitudinales de borde (64 x 1024 = 0,5 m x 8 m)
    for _ in range(4):
        lines = _snake(1024, 64, rng, 3, branches=10)
        A.put("edge", tile(np.full((1024, 64, 3), 0.07), lines.astype(np.float32)))
    # sellados de alquitrán (64 x 1024): banda negra brillante de ~4 cm
    for _ in range(3):
        lines = _snake(1024, 64, rng, 6, branches=3)
        A.put("tar", tile(np.full((1024, 64, 3), 0.035), lines.astype(np.float32)))
    # sangrado de color bajo lo transparente
    a = A.img[..., 3:4]
    A.img[..., :3] = np.where(a > 0, A.img[..., :3], 0.2)
    return A


# ------------------------------------------------------------------------------ colocación y malla
def _rect(grid, s_lo, s_hi, o_lo, o_hi, cell, flip_u=False):
    """Calco sobre los vértices de la calzada que cubren [s_lo, s_hi] x [o_lo, o_hi] (ajustado a la rejilla)."""
    sf, offs, P, fade = grid
    if s_lo < sf[0] or s_hi > sf[-1]:
        return None
    ia = max(int(np.searchsorted(sf, s_lo, "right")) - 1, 0); ib = min(int(np.searchsorted(sf, s_hi, "left")), len(sf) - 1)
    ja = max(int(np.searchsorted(offs, o_lo, "right")) - 1, 0); jb = min(int(np.searchsorted(offs, o_hi, "left")), len(offs) - 1)
    if ib - ia < 1 or jb - ja < 1 or fade[ia:ib + 1].min() < 0.3:
        return None
    Q = P[ia:ib + 1, ja:jb + 1].copy(); Q[..., 1] += LIFT
    u0, v0, u1, v1 = cell
    uo = (offs[ja:jb + 1] - offs[ja]) / (offs[jb] - offs[ja])
    if flip_u:
        uo = 1 - uo
    vs = (sf[ia:ib + 1] - sf[ia]) / (sf[ib] - sf[ia])
    UV = np.zeros(Q.shape[:2] + (2,))
    UV[..., 0] = u0 + uo[None, :] * (u1 - u0)
    UV[..., 1] = v0 + vs[:, None] * (v1 - v0)
    from meshutil import orient_up, strip_tris
    pos = Q.reshape(-1, 3)
    return pos, UV.reshape(-1, 2), orient_up(pos, strip_tris(Q.shape[0], Q.shape[1]))


def place(st, grids, A, rng):
    """Calcos de un trazo. grids: salida de build_track.road_grid(st)."""
    D = DENS[st.cls]
    hw = st.hw; lane_c = hw / 2
    out, counts = [], {}
    def add(kind, s0, half_len, o_lo, o_hi, **kw):
        cells = A.cells[kind]
        cell = cells[rng.integers(len(cells))]
        for g in grids:
            if g[0][0] <= s0 - half_len and s0 + half_len <= g[0][-1]:
                r = _rect(g, s0 - half_len, s0 + half_len, max(o_lo, -hw), min(o_hi, hw), cell, **kw)
                if r is not None:
                    out.append(r); counts[kind] = counts.get(kind, 0) + 1
                return
    # un calco por bache físico (30 % como bacheo hundido)
    for s0, o0, r, dep in st.surf_holes:
        if rng.random() < 0.3:
            add("patch", s0, r + rng.uniform(0.4, 1.2), o0 - r - 0.5, o0 + r + 0.5)
        else:
            add("hole", s0, r + 0.15, o0 - r - 0.15, o0 + r + 0.15)
    Ltot = st.s[-1]
    # parches y piel de cocodrilo donde el firme está peor
    for kind, n_km, lim in (("patch", D["patch"], 1.0), ("gator", D["gator"], 0.85)):
        cand = rng.uniform(0, Ltot, int(n_km * Ltot / 1000 * 2.5))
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
    # grietas de borde donde el borde está hundido
    if D["edge"]:
        cand = rng.uniform(0, Ltot, int(D["edge"] * Ltot / 1000 * 2))
        _, e1 = surface.condition(st, cand)
        for s0 in cand[(e1 > 1.0) & (rng.random(len(cand)) < 0.5)]:
            side = rng.choice([-1, 1])
            oc = side * (hw - rng.uniform(0.25, 0.6))
            add("edge", s0, 4.0, oc - 0.25, oc + 0.25)
    # sellados de alquitrán: sobre el eje o en el carril
    cand = rng.uniform(0, Ltot, int(D["tar"] * Ltot / 1000))
    for s0 in cand:
        oc = rng.choice([0.0, -lane_c, lane_c]) + rng.normal(0, 0.3)
        add("tar", s0, 4.0, oc - 0.25, oc + 0.25)
    return out, counts
