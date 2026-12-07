"""Elementos singulares junto a la carretera, descritos en la config del mapa:

- FENCES: vallados a lo largo de un tramo de vía. Estilos "wood_wire" (postes de madera torcidos con 4 hilos de
  alambre, el de las fincas de la Sierra Oeste) y "block_mesh" (murete de bloque con malla de simple torsión).
  dict(road, frm=UTM, to=UTM, style, sides=(1, -1) | side_point=UTM, offset=(mín, máx) m desde el borde,
       gaps=True (entradas a fincas), brush=True (maleza a lo largo, la pone trees.py))
- GATES: puertas de urbanización. dict(road, at=UTM, toward=UTM (hacia dentro), name, items=[...]) con piezas
  colocadas en el marco de la vía en ese punto: ds (m a lo largo, hacia dentro), side (1 izquierda, -1 derecha
  según se entra), off (m desde el borde de la calzada). Tipos: pillar, wall, boulder, booth, barrier, board,
  rusty_board, bollards, green_gate.

Las mallas salen en coordenadas locales (x este, y norte, z) como las de villages.py: (material, P, uv, tris,
colisión). build_track.py las pasa al KN5 (1WALL_ las que llevan colisión).
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFont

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


# ------------------------------------------------------------------------------ geometría
def _orient(P, tris, out):
    """Normales (cross(b-a, c-a)) hacia `out` (vector 3D por triángulo o común), en coordenadas locales."""
    tris = np.array(tris)
    a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    n = np.cross(b - a, c - a)
    flip = (n * np.broadcast_to(out, n.shape)).sum(1) < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return tris


def box(c, t2, size, z0, uvm=None, region=None, lean=(0.0, 0.0), yaw=0.0):
    """Prisma de base centrada en c (x, y), eje largo según t2, size = (largo, ancho, alto), base a la cota z0.
    uvm: m por repetición de textura (caras con UV en metros) o region=(u0, v0, u1, v1) (cada cara estirada a
    la región). lean = desplazamiento (a lo largo, a lo ancho) de la tapa (postes torcidos)."""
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
    """Prisma de sección cuadrada w entre los puntos 3D a y b (brazos de barrera)."""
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
    out -= np.outer(out @ u, u)                       # normal radial (sin componente a lo largo)
    return P, np.array(U, float), _orient(P, T, out)


def panel(left, right, z0, z1, normal2, region):
    """Plano vertical de una cara: `left` y `right` vistos de frente (texto legible), normal hacia `normal2`."""
    P = np.array([[left[0], left[1], z0], [right[0], right[1], z0], [right[0], right[1], z1], [left[0], left[1], z1]])
    u0, v0, u1, v1 = region
    U = np.array([[u0, v1], [u1, v1], [u1, v0], [u0, v0]], float)
    T = _orient(P, np.array([[0, 1, 2], [0, 2, 3]]), np.array([normal2[0], normal2[1], 0.0]))
    return P, U, T


def quad2(a, b, z0, z1, region, za=None):
    """Plano vertical de doble cara entre los puntos a y b (x, y), de z0 a z1 (cota base za=(za_a, za_b))."""
    za = za or (0.0, 0.0)
    P = np.array([[a[0], a[1], za[0] + z0], [b[0], b[1], za[1] + z0], [b[0], b[1], za[1] + z1], [a[0], a[1], za[0] + z1]])
    u0, v0, u1, v1 = region
    U = np.array([[u0, v1], [u1, v1], [u1, v0], [u0, v0]], float)
    P = np.vstack([P, P]); U = np.vstack([U, U])
    T = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6]])
    return P, U, T


def ribbon(q, zb, z0, z1, uvm, double=True):
    """Tira vertical a lo largo de la polilínea q (n, 2) con base zb (n): de zb+z0 a zb+z1, UV en metros."""
    n = len(q)
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
    lo = np.column_stack([q, zb + z0]); hi = np.column_stack([q, zb + z1])
    P = np.vstack([lo, hi])
    U = np.vstack([np.column_stack([s / uvm[0], np.full(n, (z1 - z0) / uvm[1])]), np.column_stack([s / uvm[0], np.zeros(n)])])
    a = np.arange(n - 1)
    T = np.vstack([np.column_stack([a, a + 1, n + a + 1]), np.column_stack([a, n + a + 1, n + a])])
    if double:
        P = np.vstack([P, P]); U = np.vstack([U, U]); T = np.vstack([T, T[:, [0, 2, 1]] + 2 * n])
    return P, U, T


def wall_strip(q, zb, thick, h, uvm):
    """Muro macizo a lo largo de q: caras delantera y trasera, tapa y testeros (colisión cerrada)."""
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
        P = np.array([[*a[j], zb[j] - 0.3], [*b[j], zb[j] - 0.3], [*b[j], zb[j] + h], [*a[j], zb[j] + h]])
        T = np.array([[0, 1, 2], [0, 2, 3]])
        parts.append((P, np.array([[0, 1], [0.3, 1], [0.3, 0], [0, 0]], float),
                      _orient(P, T, np.array([*(d[j] * sg), 0.0]))))
    P = np.vstack([p for p, _, _ in parts]); U = np.vstack([u for _, u, _ in parts])
    off = np.cumsum([0] + [len(p) for p, _, _ in parts[:-1]])
    T = np.vstack([t + o for (_, _, t), o in zip(parts, off)])
    return P, U, T


# ------------------------------------------------------------------------------ texturas
# atlas de pintura (1024 x 1024): regiones en UV (u0, v0, u1, v1)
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
    """Atlas de pintura de vallados y puertas. name: nombre de la urbanización (config GATE_NAME); notice: las 3 líneas
    del cartel de entrada (config GATE_NOTICE). Vacíos -> paneles sin texto."""
    S = 1024
    img = Image.new("RGB", (S, S), (128, 128, 128)); dr = ImageDraw.Draw(img)
    solid = {"red": (190, 30, 30), "white": (236, 236, 230), "metal": (120, 124, 126), "wire": (70, 70, 72),
             "yellow": (232, 180, 30), "roof": (225, 222, 210), "green": (70, 150, 70), "rust": (130, 70, 40)}
    for k, c in solid.items():
        x0, y0, x1, y1 = _px(k); dr.rectangle([x0 - 4, y0 - 4, x1 + 4, y1 + 4], fill=c)
    # garita: revoco blanco, zócalo y franja amarillos, ventana oscura con marco
    x0, y0, x1, y1 = _px("booth"); w, h = x1 - x0, y1 - y0
    dr.rectangle([x0, y0, x1, y1], fill=(236, 234, 226))
    dr.rectangle([x0, y1 - h * 0.18, x1, y1], fill=(220, 170, 40))
    dr.rectangle([x0, y0, x1, y0 + h * 0.08], fill=(220, 170, 40))
    dr.rectangle([x0 + w * 0.25, y0 + h * 0.22, x0 + w * 0.75, y0 + h * 0.6], fill=(205, 205, 200))
    dr.rectangle([x0 + w * 0.27, y0 + h * 0.25, x0 + w * 0.73, y0 + h * 0.57], fill=(45, 55, 60))
    # panel de normas: fondo amarillo, nombre arriba y señales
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
    # cartel viejo oxidado
    x0, y0, x1, y1 = _px("rusty"); w, h = x1 - x0, y1 - y0
    rng = np.random.default_rng(3)
    base = np.array([150, 85, 45]) + rng.normal(0, 18, (h, w, 3))
    img.paste(Image.fromarray(np.clip(base, 0, 255).astype(np.uint8)), (x0, y0))
    dr.rectangle([x0 + 6, y0 + 6, x1 - 6, y1 - 6], outline=(215, 170, 60), width=10)
    f = _font(h * 0.16)
    for line, yy in ((f"URBANIZACIÓN", 0.22), (name, 0.52)):
        tw = dr.textlength(line, font=f); dr.text((x0 + (w - tw) / 2, y0 + h * yy), line, font=f, fill=(225, 195, 120))
    # cartel blanco de entrada a urbanización: nombre, RECUERDE, 20 y prohibido adelantar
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
        else:                                       # prohibido adelantar: coche rojo y coche negro
            dr.rectangle([cx - r * 0.5, cy - r * 0.15, cx - r * 0.08, cy + r * 0.2], fill=(200, 30, 30))
            dr.rectangle([cx + r * 0.08, cy - r * 0.15, cx + r * 0.5, cy + r * 0.2], fill=(20, 20, 20))
    ctext(notice[1], h * 0.68, w * 0.085, (20, 20, 20)); ctext(notice[2], h * 0.79, w * 0.085, (20, 20, 20))
    # franjas rojiblancas (barrera) y azul-blancas (balizas)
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
    a = a * 0.85 + np.array([150, 148, 140]) * 0.15          # granito gris claro
    return np.clip(a, 0, 255).astype(np.uint8)


def tex_wood():
    rng = np.random.default_rng(5)
    h, w = 512, 64
    g = np.cumsum(rng.normal(0, 1.0, (h, w)), axis=0) * 0.6 + rng.normal(0, 4, (h, w))
    grain = (g - g.min(1, keepdims=True)) / (np.ptp(g, axis=1, keepdims=True) + 1e-6)
    base = np.array([120, 105, 85])[None, None] * (0.75 + 0.35 * grain[..., None])
    return np.clip(base, 0, 255).astype(np.uint8)


def tex_block():
    """Bloque de hormigón gris 40 x 20 cm con juntas: 1 m x 1 m en 256 px."""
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
    """Malla de simple torsión (rombos de 5 cm, alambre galvanizado), RGBA, 1 m x 1 m en 256 px."""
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
    """Cancela verde de barrotes en diagonal con marco, RGBA (4 m x 1,6 m en 512 x 256)."""
    a = np.zeros((256, 512, 4), np.uint8); a[..., :3] = (60, 140, 60)
    yy, xx = np.mgrid[0:256, 0:512]
    bars = (np.abs(((xx + yy) % 48) - 24) < 2) | (np.abs(xx % 128) < 3)
    frame = (xx < 6) | (xx > 505) | (yy < 6) | (yy > 249) | (np.abs(yy - 128) < 3)
    a[..., 3] = np.where(bars | frame, 255, 0)
    return a


def textures():
    """{nombre: (imagen, alfa)}"""
    return {"paint": (tex_paint(getattr(M.C, "GATE_NAME", ""), tuple(getattr(M.C, "GATE_NOTICE", ("", "", "")))), False), "granite": (tex_granite(), False),
            "wood": (tex_wood(), False), "block": (tex_block(), False), "mesh": (tex_mesh(), True),
            "gate": (tex_green_gate(), True)}


# ------------------------------------------------------------------------------ vallados
def _fence_lines(st, f, space, rng):
    """{lado: [(índices, puntos (n, 2))]} tramos continuos del vallado f a lo largo del trazo st."""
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
        # separación al borde que varía despacio (cada finca a su manera)
        noise = np.interp(np.arange(len(idx)), np.arange(0, len(idx) + 30, 30),
                          rng.uniform(0, 1, len(range(0, len(idx) + 30, 30))))
        off = omin + (omax - omin) * noise
        q = st.xy[idx] + (side * (st.hwv[idx] + off))[:, None] * st.left[idx]
        ok = ~space.blocked(st, q, idx) if space is not None else np.ones(len(idx), bool)
        if f.get("gaps", True):                                   # entradas a fincas: huecos de 4-6 m
            s = st.s[idx] - st.s[idx[0]]; nxt = rng.uniform(60, 180)
            while nxt < s[-1]:
                ok &= ~((s > nxt) & (s < nxt + rng.uniform(4, 6)))
                nxt += rng.uniform(60, 200)
        runs = np.split(np.arange(len(idx)), np.flatnonzero(np.diff(ok.astype(int)) != 0) + 1)
        out[side] = [(idx[r], q[r]) for r in runs if len(r) > 2 and ok[r[0]]]
    return out


def fence_meshes(strokes, ground, space=None):
    """Piezas (material, P, uv, tris, colisión) de los vallados FENCES."""
    rng = np.random.default_rng(21)
    parts = []
    block_cover = {}                       # (ref, lado) -> índices con murete: el de madera no se solapa
    order = sorted(FENCES, key=lambda f: f.get("style") != "block_mesh")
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
                    parts.append(("block", *wall_strip(q, zb, 0.2, 0.9, (1.0, 1.0)), True))
                    parts.append(("mesh", *ribbon(q, zb, 0.9, 2.1, (1.0, 1.0)), False))
                    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
                    for p in np.arange(0, s[-1], 3.0):
                        j = int(np.argmin(np.abs(s - p))); d = q[min(j + 1, len(q) - 1)] - q[max(j - 1, 0)]
                        parts.append(("paint", *box(q[j], d, (0.05, 0.05, 2.2), zb[j] + 0.8, region=R["metal"]), False))
                    continue
                # madera y alambre: postes cada ~3 m, torcidos; 4 hilos entre postes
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
                        if rng.random() < 0.06:          # algún hilo roto
                            continue
                        parts.append(("paint", *quad2(a, b, hw_ - 0.006, hw_ + 0.006, R["wire"], za=(za, zb2)), False))
    return parts


# ------------------------------------------------------------------------------ puertas de urbanización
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
                # murete de granito desde off0 hasta off0 + length hacia fuera (o a lo largo si along=True)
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
                # poste rojo en el borde y brazo rojiblanco levantado (abierto: no corta el paso)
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
                # se lee de frente al llegar: cara impresa hacia el tráfico que entra (-t2), trasera de chapa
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
