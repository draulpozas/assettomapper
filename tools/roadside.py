"""Singular elements by the road, described in the map's config:

- FENCES: fences along a stretch of road. Styles "wood_wire" (crooked wooden posts with 4 strands of
  wire, the one of the estates of the Sierra Oeste), "block_mesh" (low block wall with chain-link mesh) and
  those of barriers.STYLES. The meshes of every style, for these and for the barriers placed automatically
  (barriers.py), are made by style_meshes().
  dict(road, frm=UTM, to=UTM, style, sides=(1, -1) | side_point=UTM, offset=(min, max) m from the edge,
       gaps=True (entrances to estates), brush=True (scrub along it, placed by trees.py))
- GATES: housing estate gates. dict(road, at=UTM, toward=UTM (inwards), name, items=[...]) with pieces
  placed in the road's frame at that point: ds (m along, inwards), side (1 left, -1 right
  when entering), off (m from the carriageway edge). Types: pillar, wall, boulder, booth, barrier, board,
  rusty_board, bollards, green_gate.

The meshes come out in local coordinates (x east, y north, z) like those of villages.py: (material, P, uv, tris,
collision). build_track.py puts them in the KN5 (1WALL_ the ones with collision).
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import barriers
import mapcfg as M

FONT = M.FONT
FENCES = getattr(M.C, "FENCES", [])
GATES = getattr(M.C, "GATES", [])
STEP = 2.0


def _loc(utm):
    return np.array(utm, float) - (M.WIN["x0"], M.WIN["y0"])


def _idx(st, utm):
    return int(np.argmin(np.linalg.norm(st.xy - _loc(utm), axis=1)))


def _stroke(strokes, ref):
    return next((st for st in strokes if st.ref == ref), None)


# ------------------------------------------------------------------------------ geometry
def _orient(P, tris, out):
    """Normals (cross(b-a, c-a)) towards `out` (3D vector per triangle or shared), in local coordinates."""
    tris = np.array(tris)
    a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    n = np.cross(b - a, c - a)
    flip = (n * np.broadcast_to(out, n.shape)).sum(1) < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return tris


def box(c, t2, size, z0, uvm=None, region=None, lean=(0.0, 0.0), yaw=0.0):
    """Prism with its base centred on c (x, y), long axis along t2, size = (length, width, height), base at height z0.
    uvm: m per texture repeat (faces with UV in metres) or region=(u0, v0, u1, v1) (each face stretched to
    the region). lean = offset (along, across) of the top (crooked posts)."""
    t2 = np.asarray(t2, float) / np.linalg.norm(t2)
    if yaw:
        ca, sa = np.cos(yaw), np.sin(yaw)
        t2 = np.array([ca * t2[0] - sa * t2[1], sa * t2[0] + ca * t2[1]])
    n2 = np.array([-t2[1], t2[0]])
    lx, ly, h = size
    cen = np.array([c[0], c[1], z0 + h / 2])
    def corner(a, b, top):
        xy = np.asarray(c) + t2 * (a * lx / 2 + (lean[0] if top else 0)) + n2 * (b * ly / 2 + (lean[1] if top else 0))
        return [xy[0], xy[1], z0 + (h if top else 0.0)]
    faces = [((-1, -1), (1, -1), lx), ((1, -1), (1, 1), ly), ((1, 1), (-1, 1), lx), ((-1, 1), (-1, -1), ly)]
    P, U, T = [], [], []
    for (a0, b0), (a1, b1), w in faces:
        q = [corner(a0, b0, 0), corner(a1, b1, 0), corner(a1, b1, 1), corner(a0, b0, 1)]
        base = len(P); P += q
        if region:
            u0, v0, u1, v1 = region
            U += [[u0, v1], [u1, v1], [u1, v0], [u0, v0]]
        else:
            m = uvm or 1.0
            U += [[0, h / m], [w / m, h / m], [w / m, 0], [0, 0]]
        T += [[base, base + 1, base + 2], [base, base + 2, base + 3]]
    for top in (1, 0):
        base = len(P)
        P += [corner(-1, -1, top), corner(1, -1, top), corner(1, 1, top), corner(-1, 1, top)]
        if region:
            u0, v0, u1, v1 = region
            U += [[u0, v0], [u1, v0], [u1, v1], [u0, v1]]
        else:
            m = uvm or 1.0
            U += [[0, 0], [lx / m, 0], [lx / m, ly / m], [0, ly / m]]
        T += [[base, base + 1, base + 2], [base, base + 2, base + 3]]
    P = np.array(P, float); T = np.array(T)
    out = P[T].mean(1) - cen
    return P, np.array(U, float), _orient(P, T, out)


def beam(a, b, w, region):
    """Square-section prism of side w between the 3D points a and b (barrier arms)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    u = (b - a) / np.linalg.norm(b - a)
    v = np.cross(u, [0, 0, 1.0]); v = v / np.linalg.norm(v) if np.linalg.norm(v) > 1e-6 else np.array([1.0, 0, 0])
    wv = np.cross(u, v)
    ring = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    P, U, T = [], [], []
    u0, v0, u1, v1 = region
    for k in range(4):
        (p0, q0), (p1, q1) = ring[k], ring[(k + 1) % 4]
        o0 = v * p0 * w / 2 + wv * q0 * w / 2; o1 = v * p1 * w / 2 + wv * q1 * w / 2
        base = len(P); P += [a + o0, a + o1, b + o1, b + o0]
        U += [[u0, v1], [u0, v0], [u1, v0], [u1, v1]]
        T += [[base, base + 1, base + 2], [base, base + 2, base + 3]]
    P = np.array(P); T = np.array(T)
    c = (a + b) / 2
    out = P[T].mean(1) - c
    out -= np.outer(out @ u, u)                       # radial normal (no component along)
    return P, np.array(U, float), _orient(P, T, out)


def panel(left, right, z0, z1, normal2, region):
    """Single-sided vertical plane: `left` and `right` seen from the front (readable text), normal towards `normal2`."""
    P = np.array([[left[0], left[1], z0], [right[0], right[1], z0], [right[0], right[1], z1], [left[0], left[1], z1]])
    u0, v0, u1, v1 = region
    U = np.array([[u0, v1], [u1, v1], [u1, v0], [u0, v0]], float)
    T = _orient(P, np.array([[0, 1, 2], [0, 2, 3]]), np.array([normal2[0], normal2[1], 0.0]))
    return P, U, T


def quad2(a, b, z0, z1, region, za=None):
    """Double-sided vertical plane between the points a and b (x, y), from z0 to z1 (base height za=(za_a, za_b))."""
    za = za or (0.0, 0.0)
    P = np.array([[a[0], a[1], za[0] + z0], [b[0], b[1], za[1] + z0], [b[0], b[1], za[1] + z1], [a[0], a[1], za[0] + z1]])
    u0, v0, u1, v1 = region
    U = np.array([[u0, v1], [u1, v1], [u1, v0], [u0, v0]], float)
    P = np.vstack([P, P]); U = np.vstack([U, U])
    T = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6]])
    return P, U, T


def ribbon(q, zb, z0, z1, uvm, double=True):
    """Vertical strip along the polyline q (n, 2) with base zb (n): from zb+z0 to zb+z1, UV in metres."""
    n = len(q)
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
    lo = np.column_stack([q, zb + z0]); hi = np.column_stack([q, zb + z1])
    P = np.vstack([lo, hi])
    U = np.vstack([np.column_stack([s / uvm[0], np.broadcast_to((z1 - z0) / uvm[1], n)]), np.column_stack([s / uvm[0], np.zeros(n)])])
    a = np.arange(n - 1)
    T = np.vstack([np.column_stack([a, a + 1, n + a + 1]), np.column_stack([a, n + a + 1, n + a])])
    if double:
        P = np.vstack([P, P]); U = np.vstack([U, U]); T = np.vstack([T, T[:, [0, 2, 1]] + 2 * n])
    return P, U, T


def wall_strip(q, zb, thick, h, uvm):
    """Solid wall along q: front and back faces, top and ends (closed collision)."""
    q = np.asarray(q, float)
    d = np.gradient(q, axis=0); d /= np.linalg.norm(d, axis=1, keepdims=True)
    nrm = np.column_stack([-d[:, 1], d[:, 0]])
    a, b = q + nrm * thick / 2, q - nrm * thick / 2
    parts = []
    for side, w in ((a, nrm), (b, -nrm)):
        P, U, T = ribbon(side, zb, -0.3, h, uvm, double=False)
        out = np.vstack([np.column_stack([w, np.zeros(len(w))])] * 2)[T[:, 0]]
        parts.append((P, U, _orient(P, T, out)))
    n = len(q)
    top = np.vstack([np.column_stack([a, zb + h]), np.column_stack([b, zb + h])])
    i = np.arange(n - 1)
    Tt = np.vstack([np.column_stack([i, i + 1, n + i + 1]), np.column_stack([i, n + i + 1, n + i])])
    Ut = np.vstack([np.column_stack([np.arange(n) * 0.5, np.zeros(n)]), np.column_stack([np.arange(n) * 0.5, np.full(n, 0.3)])])
    parts.append((top, Ut, _orient(top, Tt, np.array([0, 0, 1.0]))))
    for j, sg in ((0, -1), (n - 1, 1)):
        hj = np.broadcast_to(h, n)[j]
        P = np.array([[*a[j], zb[j] - 0.3], [*b[j], zb[j] - 0.3], [*b[j], zb[j] + hj], [*a[j], zb[j] + hj]])
        T = np.array([[0, 1, 2], [0, 2, 3]])
        parts.append((P, np.array([[0, 1], [0.3, 1], [0.3, 0], [0, 0]], float),
                      _orient(P, T, np.array([*(d[j] * sg), 0.0]))))
    P = np.vstack([p for p, _, _ in parts]); U = np.vstack([u for _, u, _ in parts])
    off = np.cumsum([0] + [len(p) for p, _, _ in parts[:-1]])
    T = np.vstack([t + o for (_, _, t), o in zip(parts, off)])
    return P, U, T


# ------------------------------------------------------------------------------ textures
# paint atlas (1024 x 1024): regions in UV (u0, v0, u1, v1)
R = {
    "booth": (0.0, 0.0, 0.5, 0.25), "board": (0.5, 0.0, 0.75, 0.375), "rusty": (0.0, 0.25, 0.5, 0.5),
    "notice": (0.5, 0.375, 0.75, 0.65625),
    "redwhite": (0.75, 0.0, 1.0, 0.03125), "bluewhite": (0.75, 0.0625, 0.8125, 0.1875),
    "red": (0.86, 0.07, 0.87, 0.08), "white": (0.89, 0.07, 0.90, 0.08), "metal": (0.92, 0.07, 0.93, 0.08),
    "wire": (0.95, 0.07, 0.96, 0.08), "yellow": (0.86, 0.10, 0.87, 0.11), "roof": (0.89, 0.10, 0.90, 0.11),
    "green": (0.92, 0.10, 0.93, 0.11), "rust": (0.95, 0.10, 0.96, 0.11),
}


def _px(name, S=1024):
    u0, v0, u1, v1 = R[name]
    return int(u0 * S), int(v0 * S), int(u1 * S), int(v1 * S)


def _font(sz):
    return ImageFont.truetype(FONT, int(sz))


def tex_paint(name="", notice=("", "", "")):
    """Paint atlas of fences and gates. name: name of the housing estate (config GATE_NAME); notice: the 3 lines
    of the entrance sign (config GATE_NOTICE). Empty -> panels without text."""
    S = 1024
    img = Image.new("RGB", (S, S), (128, 128, 128)); dr = ImageDraw.Draw(img)
    solid = {"red": (190, 30, 30), "white": (236, 236, 230), "metal": (120, 124, 126), "wire": (70, 70, 72),
             "yellow": (232, 180, 30), "roof": (225, 222, 210), "green": (70, 150, 70), "rust": (130, 70, 40)}
    for k, c in solid.items():
        x0, y0, x1, y1 = _px(k); dr.rectangle([x0 - 4, y0 - 4, x1 + 4, y1 + 4], fill=c)
    # booth: white render, yellow plinth and stripe, dark window with frame
    x0, y0, x1, y1 = _px("booth"); w, h = x1 - x0, y1 - y0
    dr.rectangle([x0, y0, x1, y1], fill=(236, 234, 226))
    dr.rectangle([x0, y1 - h * 0.18, x1, y1], fill=(220, 170, 40))
    dr.rectangle([x0, y0, x1, y0 + h * 0.08], fill=(220, 170, 40))
    dr.rectangle([x0 + w * 0.25, y0 + h * 0.22, x0 + w * 0.75, y0 + h * 0.6], fill=(205, 205, 200))
    dr.rectangle([x0 + w * 0.27, y0 + h * 0.25, x0 + w * 0.73, y0 + h * 0.57], fill=(45, 55, 60))
    # rules panel: yellow background, name at the top and signs
    x0, y0, x1, y1 = _px("board"); w, h = x1 - x0, y1 - y0
    dr.rectangle([x0, y0, x1, y1], fill=(222, 170, 40)); dr.rectangle([x0 + 4, y0 + 4, x1 - 4, y1 - 4], outline=(60, 60, 40), width=3)
    dr.ellipse([x0 + w * 0.1, y0 + h * 0.03, x0 + w * 0.32, y0 + h * 0.15], fill=(70, 150, 70))
    dr.text((x0 + w * 0.36, y0 + h * 0.05), name.lower(), font=_font(h * 0.07), fill=(40, 100, 60))
    def sign_circle(cx, cy, r, inner=None, text=None):
        dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(200, 30, 30)); dr.ellipse([cx - r * 0.75, cy - r * 0.75, cx + r * 0.75, cy + r * 0.75], fill=inner or (250, 250, 250))
        if text:
            f = _font(r * 0.9); tw = dr.textlength(text, font=f); dr.text((cx - tw / 2, cy - r * 0.5), text, font=f, fill=(0, 0, 0))
    r = w * 0.13
    for row, cy in enumerate((y0 + h * 0.30, y0 + h * 0.52, y0 + h * 0.74)):
        for col, cx in enumerate((x0 + w * 0.3, x0 + w * 0.7)):
            k = row * 2 + col
            if k == 0:
                dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(200, 30, 30)); dr.rectangle([cx - r * 0.65, cy - r * 0.15, cx + r * 0.65, cy + r * 0.15], fill=(250, 250, 250))
            elif k == 1:
                dr.polygon([(cx, cy - r), (cx + r, cy + r * 0.8), (cx - r, cy + r * 0.8)], fill=(200, 30, 30))
                dr.polygon([(cx, cy - r * 0.55), (cx + r * 0.62, cy + r * 0.55), (cx - r * 0.62, cy + r * 0.55)], fill=(250, 250, 250))
            elif k == 2:
                sign_circle(cx, cy, r, text="20")
            elif k == 3:
                dr.rectangle([cx - r, cy - r, cx + r, cy + r], fill=(30, 80, 170)); dr.ellipse([cx - r * 0.3, cy - r * 0.6, cx + r * 0.1, cy - r * 0.2], fill=(250, 250, 250))
                dr.rectangle([cx - r * 0.5, cy, cx + r * 0.6, cy + r * 0.25], fill=(250, 250, 250))
            else:
                dr.rectangle([cx - r * 0.8, cy - r, cx + r * 0.8, cy + r], fill=(250, 250, 250)); dr.rectangle([cx - r * 0.8, cy - r, cx + r * 0.8, cy - r * 0.6], fill=(200, 30, 30))
                dr.text((cx - r * 0.6, cy - r * 0.4), "AVISO", font=_font(r * 0.38), fill=(200, 30, 30))
    # old rusty sign
    x0, y0, x1, y1 = _px("rusty"); w, h = x1 - x0, y1 - y0
    rng = np.random.default_rng(3)
    base = np.array([150, 85, 45]) + rng.normal(0, 18, (h, w, 3))
    img.paste(Image.fromarray(np.clip(base, 0, 255).astype(np.uint8)), (x0, y0))
    dr.rectangle([x0 + 6, y0 + 6, x1 - 6, y1 - 6], outline=(215, 170, 60), width=10)
    f = _font(h * 0.16)
    for line, yy in ((f"URBANIZACIÓN", 0.22), (name, 0.52)):
        tw = dr.textlength(line, font=f); dr.text((x0 + (w - tw) / 2, y0 + h * yy), line, font=f, fill=(225, 195, 120))
    # white housing estate entrance sign: name, RECUERDE, 20 and no overtaking
    x0, y0, x1, y1 = _px("notice"); w, h = x1 - x0, y1 - y0
    dr.rectangle([x0, y0, x1, y1], fill=(242, 242, 238)); dr.rectangle([x0 + 2, y0 + 2, x1 - 2, y1 - 2], outline=(90, 90, 90), width=2)
    def ctext(txt, yy, sz, col):
        f = _font(sz); tw = dr.textlength(txt, font=f); dr.text((x0 + (w - tw) / 2, y0 + yy), txt, font=f, fill=col)
    ctext(notice[0], h * 0.05, w * 0.095, (60, 120, 80)); ctext("RECUERDE", h * 0.16, w * 0.09, (190, 40, 40))
    r = w * 0.15
    for cx, txt in ((x0 + w * 0.3, "20"), (x0 + w * 0.7, None)):
        cy = y0 + h * 0.45
        dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(200, 30, 30)); dr.ellipse([cx - r * 0.75, cy - r * 0.75, cx + r * 0.75, cy + r * 0.75], fill=(250, 250, 250))
        if txt:
            f = _font(r * 0.9); tw = dr.textlength(txt, font=f); dr.text((cx - tw / 2, cy - r * 0.55), txt, font=f, fill=(0, 0, 0))
        else:                                       # no overtaking: red car and black car
            dr.rectangle([cx - r * 0.5, cy - r * 0.15, cx - r * 0.08, cy + r * 0.2], fill=(200, 30, 30))
            dr.rectangle([cx + r * 0.08, cy - r * 0.15, cx + r * 0.5, cy + r * 0.2], fill=(20, 20, 20))
    ctext(notice[1], h * 0.68, w * 0.085, (20, 20, 20)); ctext(notice[2], h * 0.79, w * 0.085, (20, 20, 20))
    # red-white (barrier) and blue-white (bollards) stripes
    x0, y0, x1, y1 = _px("redwhite")
    for i in range(8):
        dr.rectangle([x0 + i * (x1 - x0) / 8, y0, x0 + (i + 1) * (x1 - x0) / 8, y1], fill=(200, 30, 30) if i % 2 else (245, 245, 245))
    x0, y0, x1, y1 = _px("bluewhite")
    for i in range(6):
        dr.rectangle([x0, y0 + i * (y1 - y0) / 6, x1, y0 + (i + 1) * (y1 - y0) / 6], fill=(30, 70, 160) if i % 2 == 0 else (245, 245, 245))
    return np.asarray(img)


def tex_granite():
    im = Image.open(M.CC0 / "Rock058" / "Rock058_2K-JPG_Color.jpg").convert("RGB").resize((512, 512), Image.LANCZOS)
    a = np.asarray(im).astype(np.float32)
    a = a * 0.85 + np.array([150, 148, 140]) * 0.15          # light grey granite
    return np.clip(a, 0, 255).astype(np.uint8)


def tex_wood():
    rng = np.random.default_rng(5)
    h, w = 512, 64
    g = np.cumsum(rng.normal(0, 1.0, (h, w)), axis=0) * 0.6 + rng.normal(0, 4, (h, w))
    grain = (g - g.min(1, keepdims=True)) / (np.ptp(g, axis=1, keepdims=True) + 1e-6)
    base = np.array([120, 105, 85])[None, None] * (0.75 + 0.35 * grain[..., None])
    return np.clip(base, 0, 255).astype(np.uint8)


def tex_block():
    """Grey 40 x 20 cm concrete block with joints: 1 m x 1 m in 256 px."""
    rng = np.random.default_rng(6)
    a = np.full((256, 256, 3), 168.0) + rng.normal(0, 7, (256, 256, 1))
    for r in range(5):
        y = int(r * 51.2)
        a[y:y + 3] = 120
        off = 0 if r % 2 == 0 else 51
        for c in range(4):
            x = (off + int(c * 102.4)) % 256
            a[y:y + 51, x:x + 3] = 120
    return np.clip(a, 0, 255).astype(np.uint8)


def tex_mesh():
    """Chain-link mesh (5 cm diamonds, galvanised wire), RGBA, 1 m x 1 m in 256 px."""
    a = np.zeros((256, 256, 4), np.uint8)
    yy, xx = np.mgrid[0:256, 0:256]
    p = 12.8
    d1 = np.abs(((xx + yy) % p) - p / 2) < 0.9
    d2 = np.abs(((xx - yy) % p) - p / 2) < 0.9
    m = d1 | d2
    a[m] = (150, 156, 150, 255)
    a[~m] = (150, 156, 150, 0)
    return a


def tex_green_gate():
    """Green gate with diagonal bars and frame, RGBA (4 m x 1.6 m in 512 x 256)."""
    a = np.zeros((256, 512, 4), np.uint8); a[..., :3] = (60, 140, 60)
    yy, xx = np.mgrid[0:256, 0:512]
    bars = (np.abs(((xx + yy) % 48) - 24) < 2) | (np.abs(xx % 128) < 3)
    frame = (xx < 6) | (xx > 505) | (yy < 6) | (yy > 249) | (np.abs(yy - 128) < 3)
    a[..., 3] = np.where(bars | frame, 255, 0)
    return a


def textures():
    """{name: (image, alpha)}"""
    return {"paint": (tex_paint(getattr(M.C, "GATE_NAME", ""), tuple(getattr(M.C, "GATE_NOTICE", ("", "", "")))), False), "granite": (tex_granite(), False),
            "wood": (tex_wood(), False), "block": (tex_block(), False), "mesh": (tex_mesh(), True),
            "gate": (tex_green_gate(), True)}


# ------------------------------------------------------------------------------ fences
def _fence_lines(st, f, space, rng):
    """{side: [(indices, points (n, 2))]} continuous stretches of fence f along stroke st."""
    i0, i1 = sorted((_idx(st, f["frm"]), _idx(st, f["to"])))
    idx = np.arange(i0, i1 + 1)
    if "side_point" in f:
        p = _loc(f["side_point"]); i = _idx(st, f["side_point"])
        sides = (1 if np.dot(p - st.xy[i], st.left[i]) > 0 else -1,)
    else:
        sides = tuple(f.get("sides", (1, -1)))
    omin, omax = f.get("offset", (2.0, 3.5))
    out = {}
    for side in sides:
        # distance to the edge that varies slowly (each estate its own way)
        noise = np.interp(np.arange(len(idx)), np.arange(0, len(idx) + 30, 30),
                          rng.uniform(0, 1, len(range(0, len(idx) + 30, 30))))
        off = omin + (omax - omin) * noise
        q = st.xy[idx] + (side * (st.hwv[idx] + off))[:, None] * st.left[idx]
        ok = ~space.blocked(st, q, idx) if space is not None else np.ones(len(idx), bool)
        if f.get("gaps", True):                                   # entrances to estates: gaps of 4-6 m
            s = st.s[idx] - st.s[idx[0]]; nxt = rng.uniform(60, 180)
            while nxt < s[-1]:
                ok &= ~((s > nxt) & (s < nxt + rng.uniform(4, 6)))
                nxt += rng.uniform(60, 200)
        runs = np.split(np.arange(len(idx)), np.flatnonzero(np.diff(ok.astype(int)) != 0) + 1)
        out[side] = [(idx[r], q[r]) for r in runs if len(r) > 2 and ok[r[0]]]
    return out


def fence_meshes(strokes, ground, space=None):
    """Pieces (material, P, uv, tris, collision) of the FENCES."""
    rng = np.random.default_rng(21)
    parts = []
    block_cover = {}                       # (ref, side) -> indices with a low wall: the wooden one does not overlap
    order = sorted((f for f in FENCES if not barriers.is_new(f)), key=lambda f: f.get("style") != "block_mesh")
    for f in order:
        st = _stroke(strokes, f["road"])
        if st is None:
            continue
        for side, runs in _fence_lines(st, f, space, rng).items():
            for idx, q in runs:
                if f.get("style") == "block_mesh":
                    block_cover.setdefault((st.ref, side), set()).update(idx.tolist())
                else:
                    cov = block_cover.get((st.ref, side), set())
                    keep = np.array([i not in cov for i in idx])
                    if not keep.all():
                        idx, q = idx[keep], q[keep]
                        if len(idx) < 3:
                            continue
                zb = ground(q[:, 0], q[:, 1])
                if not np.isfinite(zb).all():
                    zb = np.where(np.isfinite(zb), zb, np.nanmedian(zb))
                if f.get("style") == "block_mesh":
                    parts += block_mesh(q, zb, 2.1)
                    continue
                # wood and wire: posts every ~3 m, crooked; 4 strands between posts
                s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
                ps = [0.0]
                while ps[-1] + 3.4 < s[-1]:
                    ps.append(ps[-1] + rng.uniform(2.5, 3.5))
                posts = []
                for p in ps:
                    j = int(np.argmin(np.abs(s - p)))
                    d = q[min(j + 1, len(q) - 1)] - q[max(j - 1, 0)]
                    hgt = rng.uniform(1.2, 1.55); lean = rng.normal(0, 0.06, 2)
                    parts.append(("wood", *box(q[j], d, (0.10, 0.10, hgt + 0.3), zb[j] - 0.3, uvm=0.5,
                                               lean=tuple(lean), yaw=rng.uniform(-0.3, 0.3)), False))
                    posts.append((q[j], zb[j], hgt))
                for (a, za, ha), (b, zb2, hb) in zip(posts[:-1], posts[1:]):
                    for hw_ in (0.3, 0.6, 0.9, 1.15):
                        if hw_ > min(ha, hb) - 0.05:
                            continue
                        if rng.random() < 0.06:          # some broken strand
                            continue
                        parts.append(("paint", *quad2(a, b, hw_ - 0.006, hw_ + 0.006, R["wire"], za=(za, zb2)), False))
    return parts


# ------------------------------------------------------------------------------ the styles of barriers.py
def _arc(q):
    return np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])


def _posts(q, zb, every, size, top, mat="paint", region="metal", base=-0.2):
    """Posts every `every` m along q, from zb + base to zb + top, and one at the far end."""
    s = _arc(q)
    out = []
    at = np.arange(0, s[-1], every)
    if s[-1] - at[-1] > 0.5:
        at = np.r_[at, s[-1]]
    for p in at:
        x, y = np.interp(p, s, q[:, 0]), np.interp(p, s, q[:, 1])
        j = min(int(np.searchsorted(s, p, "right")) - 1, len(q) - 2)
        z = float(np.interp(p, s, zb))
        out.append((mat, *box((x, y), q[j + 1] - q[j], (size, size, top - base), z + base, region=R[region]), False))
    return out


def block_mesh(q, zb, h):
    """Block wall of 0.9 m with chain-link mesh up to h."""
    parts = [("block", *wall_strip(q, zb, 0.2, 0.9, (1.0, 1.0)), True),
             ("mesh", *ribbon(q, zb, 0.9, h, (1.0, 1.0)), False)]
    s = _arc(q)
    for p in np.arange(0, s[-1], 3.0):
        j = int(np.argmin(np.abs(s - p))); d = q[min(j + 1, len(q) - 1)] - q[max(j - 1, 0)]
        parts.append(("paint", *box(q[j], d, (0.05, 0.05, h - 0.8), zb[j] + 0.8, region=R["metal"]), False))
    return parts


def _dense(q, zb, step=2.0):
    s = _arc(q)
    u = np.unique(np.r_[np.linspace(0, s[-1], max(2, int(np.ceil(s[-1] / step)) + 1)), s])
    u = u[np.r_[True, np.diff(u) > 0.05]]
    return np.column_stack([np.interp(u, s, q[:, 0]), np.interp(u, s, q[:, 1])]), np.interp(u, s, zb)


def style_meshes(style, q, zb, h, rng, look=None):
    """Pieces (material, P, uv, tris, collision) of one stretch q (n, 2) of a barrier with its ground zb (n), h m high.
    look: which textures the houses beside it have (houses.py)."""
    q, zb = np.asarray(q, float), np.asarray(zb, float)
    if style == "block_mesh":
        return block_mesh(q, zb, h)
    q, zb = _dense(q, zb, 0.8 if style in ("stone_low", "hedge") else 2.0)
    n = len(q)
    if style == "wood_wire":
        parts = []
        s = _arc(q)
        ps = [0.0]
        while ps[-1] + 3.4 < s[-1]:
            ps.append(ps[-1] + rng.uniform(2.5, 3.5))
        ps.append(s[-1])
        for p in ps:
            j = int(np.argmin(np.abs(s - p)))
            d = q[min(j + 1, n - 1)] - q[max(j - 1, 0)]
            parts.append(("wood", *box(q[j], d, (0.10, 0.10, h * rng.uniform(0.9, 1.1) + 0.3), zb[j] - 0.3, uvm=0.5,
                                       lean=tuple(rng.normal(0, 0.05, 2)), yaw=rng.uniform(-0.3, 0.3)), False))
        parts.append(("wire", *ribbon(q, zb, 0.0, h, (2.0, h)), False))
        return parts
    if style == "stone_low":
        crown = h + np.convolve(np.pad(rng.uniform(-0.12, 0.12, n), 1, "edge"), [0.25, 0.5, 0.25], "valid")
        mat = f"stone:{look}"
        return [(mat, *wall_strip(q, zb, 0.45, crown, (6.0, 6.0)), True)]
    if style == "plaster_wall":
        parts = [(f"plaster:{look}", *wall_strip(q, zb, 0.22, h - 0.08, (6.0, 6.0)), True)]
        parts.append(("cap", *wall_strip(q, zb + h - 0.08 + 0.3, 0.34, -0.22, (1.0, 1.0)), False))
        return parts
    if style == "concrete_wall":
        return [("concrete_w", *wall_strip(q, zb, 0.25, h, (4.0, 2.0)), True)]
    if style == "chain_link":
        parts = [("mesh", *ribbon(q, zb, 0.05, h, (1.0, 1.0)), False)]
        parts.append(("paint", *ribbon(q, zb, h - 0.04, h, (1.0, 1.0)), False))
        parts[-1] = ("paint", parts[-1][1], np.tile([R["metal"][0], R["metal"][1]], (len(parts[-1][1]), 1)), parts[-1][3], False)
        return parts + _posts(q, zb, 2.5, 0.06, h + 0.05)
    if style == "railing":
        parts = [(f"plaster:{look}", *wall_strip(q, zb, 0.25, 0.45, (6.0, 6.0)), True),
                 ("cap", *wall_strip(q, zb + 0.45 + 0.3, 0.32, -0.23, (1.0, 1.0)), False),
                 ("bars", *ribbon(q, zb, 0.5, h, (1.0, h - 0.5)), False)]
        return parts + _posts(q, zb, 2.5, 0.07, h + 0.05, region="wire", base=0.4)
    if style == "hedge":
        top = h - 0.12 + np.convolve(np.pad(rng.uniform(-0.09, 0.09, n), 2, "edge"), np.ones(5) / 5, "valid")
        parts = [("hedge", *wall_strip(q, zb, 0.6, top, (1.5, 1.5)), False)]
        d = np.gradient(q, axis=0); d /= np.linalg.norm(d, axis=1, keepdims=True)
        nrm = np.column_stack([-d[:, 1], d[:, 0]])
        for off in (-0.24, 0.0, 0.24):              # ragged leaves over the clipped top
            parts.append(("leaves", *ribbon(q + nrm * off, zb + top - 0.1, 0.0, 0.26, (1.3, 0.26)), False))
        return parts
    raise ValueError(f"unknown barrier style {style!r}")


def _look_finish(S, gens, fallback):
    """(name, finish without windows) of the walls of the houses of style S made with one of the generators `gens`."""
    weights = {}
    for kind in ("house", "detached"):
        for name, w in S["kinds"][kind]["walls"].items():
            if w > 0 and S["walls"][name].get("gen", "plaster") in gens:
                weights[name] = weights.get(name, 0.0) + w
    name = max(sorted(weights), key=weights.get) if weights else fallback
    f = S["walls"][name]
    return name, dict(gen=f.get("gen", "plaster"), colors=f["colors"])


def look_texture(kind, look):
    """Stone or render of the houses of that place, without windows. kind: "stone" or "plaster"."""
    import villages as V
    if look in (None, "None"):                          # the usual textures of villages.py
        a = V.tex_stone(False, seed=4) if kind == "stone" else V.tex_plaster(False, seed=5)
        return (np.clip(a, 0, 1) * 255).astype(np.uint8)
    import building_styles as B
    S = V.STYLE if look == "cfg" else V.AUTO.styles[look]
    if kind == "stone":
        name, f = _look_finish(S, ("stone", "granite", "sillar"), "stone_plain")
    else:
        name, f = _look_finish(S, ("plaster",), "plaster_plain")
    return B._texture("walls", 1024, name, 0, f)


def _noise_tex(seed, size, colour, amp, grain):
    rng = np.random.default_rng(seed)
    small = rng.normal(0, 1.0, (size // grain, size // grain))
    n = np.asarray(Image.fromarray(small.astype(np.float32), "F").resize((size, size), Image.BICUBIC))
    a = np.array(colour, float)[None, None] * (1 + amp * n[..., None])
    return np.clip(a, 0, 255).astype(np.uint8)


def tex_concrete():
    """4 x 2 m of precast concrete with its joints."""
    a = _noise_tex(11, 512, (160, 158, 152), 0.05, 4).copy()
    a[:, :3] = a[:, 253:256] = (120, 118, 112)
    a[:8] = (175, 173, 168)
    return a


def tex_hedge():
    a = _noise_tex(12, 256, (52, 78, 36), 0.28, 3).astype(float)
    a *= 1 + 0.18 * (_noise_tex(13, 256, (128, 128, 128), 0.3, 16)[..., :1].astype(float) / 128 - 1)
    return np.clip(a, 0, 255).astype(np.uint8)


def tex_leaves():
    """Loose leaves against nothing, thicker at the bottom."""
    rng = np.random.default_rng(14)
    w, h = 640, 128
    img = Image.new("RGBA", (w, h), (52, 78, 36, 0)); dr = ImageDraw.Draw(img)
    for _ in range(1500):
        y = h - h * rng.beta(1.0, 2.2)
        x = rng.uniform(0, w)
        k = rng.uniform(0.75, 1.3)
        for dx in (-w, 0, w):
            dr.ellipse([x + dx - 7, y - 4, x + dx + 7, y + 4], fill=(int(56 * k), int(86 * k), int(38 * k), 255))
    return np.asarray(img.resize((512, 128), Image.LANCZOS))


def tex_wire():
    """Four strands over 2 m (1.0 of the height of the fence), drawn thick enough not to vanish."""
    a = np.zeros((256, 512, 4), np.uint8); a[..., :3] = (84, 80, 74)
    yy, xx = np.mgrid[0:256, 0:512]
    for f in (0.22, 0.45, 0.68, 0.9):
        y = (1 - f) * 256 + 1.5 * np.sin(xx * 2 * np.pi / 512)
        a[np.abs(yy - y) < 1.6, 3] = 255
        a[(np.abs(yy - y) < 4.5) & ((xx % 40) < 3), 3] = 255          # knots and barbs
    return a


def tex_bars():
    """1 m of a railing: flat bars every 12.5 cm between two rails."""
    a = np.zeros((256, 256, 4), np.uint8); a[..., :3] = (44, 46, 48)
    yy, xx = np.mgrid[0:256, 0:256]
    solid = ((xx % 32) < 6) | (yy < 14) | ((yy > 232) & (yy < 244))
    a[..., 3] = np.where(solid, 255, 0)
    return a


def barrier_textures(used):
    """{material: (image, alpha)} of the materials in `used` that are not among textures()."""
    made = {"concrete_w": lambda: (tex_concrete(), False), "cap": lambda: (_noise_tex(15, 256, (176, 166, 150), 0.07, 3), False),
            "hedge": lambda: (tex_hedge(), False), "leaves": lambda: (tex_leaves(), True),
            "wire": lambda: (tex_wire(), True), "bars": lambda: (tex_bars(), True)}
    out = {}
    for m in sorted(used):
        if m in made:
            out[m] = made[m]()
        elif ":" in m:
            out[m] = (look_texture(*m.split(":", 1)), False)
    return out


# ------------------------------------------------------------------------------ housing estate gates
def gate_meshes(strokes, ground):
    parts = []
    rng = np.random.default_rng(31)
    for g in GATES:
        st = _stroke(strokes, g["road"])
        if st is None:
            continue
        i = _idx(st, g["at"]); d = 1 if _idx(st, g["toward"]) > i else -1
        for it in g["items"]:
            kind = it["type"]
            j = int(np.clip(i + d * round(it.get("ds", 0.0) / STEP), 0, len(st.xy) - 1))
            t2 = st.t[j] * d; left = st.left[j] * d
            side = it.get("side", 1)
            def at(off, ds_extra=0.0):
                return st.xy[j] + t2 * ds_extra + left * side * (st.hwv[j] + off)
            def gz(p):
                z = float(ground(np.array([p[0]]), np.array([p[1]]))[0])
                return z if np.isfinite(z) else float(st.z[j])
            if kind == "pillar":
                p = at(it.get("off", 0.8)); z = gz(p)
                parts.append(("granite", *box(p, t2, (0.8, 0.8, 3.0), z - 0.3, uvm=1.2), True))
                parts.append(("granite", *box(p, t2, (1.0, 1.0, 0.22), z + 2.7, uvm=1.2), True))
            elif kind == "wall":
                # granite low wall from off0 to off0 + length outwards (or along if along=True)
                o0, ln = it.get("off", 1.3), it.get("length", 6.0)
                if it.get("along"):
                    q = np.array([at(o0, e) for e in np.linspace(0, ln, max(2, int(ln / 1.0)))])
                else:
                    q = np.array([at(o0 + e) for e in np.linspace(0, ln, max(2, int(ln / 1.0)))])
                zb = np.array([gz(p) for p in q])
                parts.append(("granite", *wall_strip(q, zb, 0.5, it.get("h", 1.1), (1.2, 1.2)), True))
            elif kind == "boulder":
                p = at(it.get("off", 0.8)); z = gz(p)
                parts.append(("granite", *box(p, t2, (1.7, 1.0, 0.9), z - 0.2, uvm=1.2, yaw=rng.uniform(-0.3, 0.3)), True))
            elif kind == "booth":
                p = at(it.get("off", 1.5) + 1.0); z = gz(p)
                parts.append(("paint", *box(p, t2, (2.6, 2.0, 2.5), z - 0.2, region=R["booth"]), True))
                parts.append(("paint", *box(p, t2, (3.0, 2.4, 0.18), z + 2.3, region=R["yellow"]), False))
            elif kind == "barrier":
                # red post at the edge and red-white arm raised (open: does not block the way)
                p = at(it.get("off", 0.3)); z = gz(p)
                parts.append(("paint", *box(p, t2, (0.3, 0.3, 1.0), z - 0.1, region=R["red"]), True))
                lane = st.hwv[j] * 1.0
                ang = np.radians(it.get("angle", 80.0))
                base = np.array([p[0], p[1], z + 0.95])
                tip = base + np.array([*(-left * side * lane * np.cos(ang)), lane * np.sin(ang)])
                parts.append(("paint", *beam(base, tip, 0.08, R["redwhite"]), False))
            elif kind in ("board", "rusty_board", "notice"):
                w, h, b0 = {"board": (1.2, 1.8, 0.6), "rusty_board": (2.4, 1.4, 1.2), "notice": (1.7, 1.9, 0.9)}[kind]
                p = at(it.get("off", 0.8)); z = gz(p)
                # read from the front on arrival: printed face towards incoming traffic (-t2), sheet-metal back
                face = t2 if it.get("face", "out") == "out" else -t2
                n2 = np.array([-face[1], face[0]])
                a_, b_ = p - n2 * w / 2, p + n2 * w / 2
                parts.append(("paint", *panel(b_, a_, z + b0, z + b0 + h, -face,
                                              R[{"board": "board", "rusty_board": "rusty", "notice": "notice"}[kind]]), False))
                back = face * 0.02
                parts.append(("paint", *panel(a_ + back, b_ + back, z + b0, z + b0 + h, face, R["metal"]), False))
                for e in (a_ + n2 * 0.1, b_ - n2 * 0.1):
                    parts.append(("paint", *box(e, face, (0.06, 0.06, b0 + h), z - 0.2, region=R["metal"]), True))
            elif kind == "bollards":
                for e in np.arange(it.get("ds0", 0.0), it.get("ds1", 10.0), 1.6):
                    jj = int(np.clip(i + d * round(e / STEP), 0, len(st.xy) - 1))
                    p = st.xy[jj]
                    parts.append(("paint", *box(p, st.t[jj], (0.14, 0.14, 0.85), float(st.z[jj]) - 0.02,
                                                region=R["bluewhite"]), False))
            elif kind == "green_gate":
                o0, ln = it.get("off", 1.3), it.get("length", 4.0)
                a_, b_ = at(o0), at(o0 + ln)
                P, U, T = quad2(a_, b_, 0.0, 1.6, (0, 0, 1, 1), za=(gz(a_), gz(b_)))
                parts.append(("gate", P, U, T, False))
    return parts
