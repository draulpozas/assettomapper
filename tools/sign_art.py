"""Dibujo de las señales (atlas con PIL): pictogramas comunes a todos los países y piezas que cambian con el estilo
del país (paneles de curva, carteles de entrada y fin de población, hitos kilométricos).

Proporciones sacadas de los dibujos oficiales (Wikimedia Commons, catálogo de señales de España; figuras del
Codice della strada; señalización suiza). Cada señal se dibuja al doble de resolución y se reduce (bordes suaves).
Cada celda del atlas guarda su tamaño real en metros y su reverso (la silueta de la placa en gris de chapa).

Estilos (SIGN_STYLE en la config del mapa; por defecto "auto" = el del país de cada punto, sacado de los límites de
OSM, data/osm/boundaries.json):
  es  España: panel direccional TB-1 azul con chevrones blancos; S-500 blanco con orla negra; fin de poblado (S-510)
      con raya roja de arriba a la izquierda a abajo a la derecha; hitos km blancos con cabeza roja.
  it  Italia: delineatore modulare di curva (módulo cuadrado negro con chevrón blanco); inizio centro abitato blanco
      con marco negro redondeado; fine centro abitato con barra roja de abajo a la izquierda a arriba a la derecha.
  ch  Suiza: cartel de población azul con filete y letras blancos (vía principal); paneles de curva blancos con
      chevrones negros; sin hitos km.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = str(Path(__file__).resolve().parents[1] / "fonts" / "LiberationSans-Bold.ttf")   # SIL OFL 1.1
AW = 4096                               # ancho del atlas (el alto crece por potencias de 2)...
ATLAS_MAXH = 8192                       # ...hasta esto (SIGN_ATLAS_MAXH en la config); si no cabe, se reducen las
ATLAS_HARD = 16384                      # piezas grandes. Tope de DirectX 11: más alto, AC no carga la textura
SS = 2                                  # superresolución de dibujo
RED = (200, 20, 30, 255); WHITE = (245, 245, 240, 255); BLACK = (22, 22, 22, 255)
BLUE = (20, 60, 150, 255); BACK = (150, 152, 150, 255)
CH_BLUE = (26, 103, 187, 255); IT_RED = (212, 0, 0, 255)

STYLES = {
    "es": dict(chev=dict(kind="tb", bg=BLUE, fg=WHITE, size=(1.2, 0.6)),
               town=dict(bg=WHITE, fg=BLACK, frame=BLACK, radius=0.03, bar=RED, end="down"), km=True),
    "it": dict(chev=dict(kind="module", bg=BLACK, fg=WHITE, size=(0.8, 0.8)),
               town=dict(bg=WHITE, fg=BLACK, frame=BLACK, radius=0.07, bar=IT_RED, end="up"), km=True),
    "ch": dict(chev=dict(kind="tb", bg=WHITE, fg=BLACK, size=(1.2, 0.6), outline=BLACK),
               town=dict(bg=CH_BLUE, fg=WHITE, frame=WHITE, radius=0.0, bar=RED, end="up"), km=False),
}
COUNTRY_STYLE = {"ES": "es", "IT": "it", "CH": "ch", "SM": "it", "VA": "it"}

# P-14a (curvas peligrosas, la primera hacia la derecha): contorno de la figura negra del dibujo oficial (dominio
# público), en fracciones del ancho y del alto del triángulo exterior
P14_SHAPE = [(0.5745, 0.3780), (0.5788, 0.3769), (0.5818, 0.3797), (0.6136, 0.4158), (0.6166, 0.4227), (0.6166,
             0.6357), (0.6101, 0.6564), (0.6000, 0.6716), (0.5879, 0.6816), (0.5758, 0.6884), (0.5545, 0.6924),
             (0.5364, 0.6884), (0.4818, 0.6678), (0.4727, 0.6621), (0.4152, 0.6418), (0.4135, 0.8454), (0.4121,
             0.8487), (0.4091, 0.8470), (0.3758, 0.8093), (0.3697, 0.8065), (0.3333, 0.8487), (0.3318, 0.5945),
             (0.3384, 0.5739), (0.3562, 0.5498), (0.3758, 0.5384), (0.4091, 0.5378), (0.5333, 0.5850), (0.5354,
             0.4227), (0.5745, 0.3780)]

# P-13a (curva peligrosa hacia la derecha) y P-1 (intersección con prioridad): contorno de la figura negra de los
# dibujos oficiales de Wikimedia Commons (Spain_traffic_signal_p13a.svg / _p1.svg, revisión BOE 2025, dominio público)
P13_SHAPE = [(0.3496, 0.8546), (0.3497, 0.7427), (0.3538, 0.6990), (0.3603, 0.6683), (0.3702, 0.6377), (0.3848,
             0.6047), (0.3993, 0.5795), (0.4207, 0.5504), (0.4402, 0.5294), (0.4668, 0.5066), (0.4895, 0.4916),
             (0.5159, 0.4781), (0.5462, 0.4675), (0.5761, 0.4612), (0.6082, 0.4589), (0.6504, 0.5066), (0.6082,
             0.5545), (0.5742, 0.5583), (0.5494, 0.5659), (0.5260, 0.5779), (0.5044, 0.5934), (0.4850, 0.6125),
             (0.4734, 0.6269), (0.4586, 0.6508), (0.4505, 0.6679), (0.4413, 0.6950), (0.4347, 0.7330), (0.4339,
             0.8546), (0.3918, 0.8071)]
P1_SHAPE = [(0.5002, 0.3359), (0.4221, 0.4245), (0.4221, 0.5577), (0.3200, 0.5577), (0.3200, 0.6321), (0.4221,
            0.6321), (0.4221, 0.8540), (0.5002, 0.7655), (0.5784, 0.8540), (0.5784, 0.6321), (0.6806, 0.6321),
            (0.6806, 0.5577), (0.5784, 0.5577), (0.5784, 0.4245)]

# tamaño real (m): triángulo de 1,35 m (P-, R-1 en carretera con arcén), discos y STOP de 0,9 m
TRI_W, DISC_W, KM_W = 1.35, 0.9, 0.40
TOWN_CAP, TOWN_PITCH, TOWN_VPAD, TOWN_HPAD = 0.16, 0.30, 0.18, 0.24    # m: letra, interlínea y márgenes
PX_TRI = 512                            # px de ancho de un triángulo en el atlas
PPM_TOWN = 300                          # px por metro de los carteles de población


def _font(sz):
    return ImageFont.truetype(FONT, max(4, int(sz)))


# ------------------------------------------------------------------------------ atlas
class Atlas:
    """Celdas con su uv, su tamaño real (m) y su reverso. img se cierra con close().

    add() solo guarda las piezas; close() las empaqueta (de la más alta a la más baja, en filas de AW px) en un alto
    potencia de 2 de como mucho maxh px (DirectX 11 no carga texturas de más de 16384 px por lado: AC dejaba las
    placas sin textura). Si no caben, las piezas grandes (lado mayor > BIG px: preavisos, flechas, carteles de
    población y de puerto) se reducen todas por igual, de 0,85 en 0,85, hasta que caben; las pequeñas (señales
    normales, hitos, reversos) quedan como están. El tamaño en m de cada celda no cambia."""

    BIG = 256                              # px: piezas que se pueden reducir
    MIN_SCALE = 0.2

    def __init__(self, maxh=None):
        self.items = []                    # (clave de celda, img)
        self.cells, self.size, self.back = {}, {}, {}
        self.maxh = min(int(maxh or ATLAS_MAXH), ATLAS_HARD)
        self.H = None
        self.scale = 1.0
        self.used_h = 0                    # alto ocupado por las piezas (sin la celda del poste)

    def add(self, key, img, size_m, back):
        """img (RGBA, ya a su resolución final), size_m = (ancho, alto) en m, back = clave de la silueta del reverso
        (la primera celda con esa clave la crea, en gris, a partir de su alfa)."""
        if key not in self.size:
            self.items.append((key, img))
        self.size[key] = size_m
        bk = "back:" + back
        if not any(k == bk for k, _ in self.items):
            a = img.getchannel("A")
            s = min(1.0, 160 / max(img.size))
            a = a.resize((max(8, int(img.width * s)), max(8, int(img.height * s))), Image.LANCZOS)
            a = a.transpose(Image.FLIP_LEFT_RIGHT)            # visto por detrás
            bimg = Image.new("RGBA", a.size, BACK); bimg.putalpha(a)
            self.items.append((bk, bimg))
        self.back[key] = bk

    @classmethod
    def _dims(cls, img, s):
        w, h = img.size
        if s >= 1 or max(w, h) <= cls.BIG:
            return w, h
        f = max(s, cls.BIG / max(w, h))                     # no por debajo de BIG px de lado mayor
        return max(1, int(round(w * f))), max(1, int(round(h * f)))

    def _pack(self, s):
        """{clave: (x0, y0, x1, y1)} y alto usado, en filas de la pieza más alta a la más baja."""
        order = sorted(self.items, key=lambda it: -self._dims(it[1], s)[1])
        cells, x = {}, 0
        y = rowh = 0
        for key, img in order:
            w, h = self._dims(img, s)
            if x + w > AW:
                x = 0; y += rowh + 4; rowh = 0
            cells[key] = (x, y, x + w, y + h)
            x += w + 4; rowh = max(rowh, h)
        return cells, y + rowh + 4

    def close(self):
        post = Image.new("RGBA", (64, 64), BACK)              # gris de chapa para los postes (celda maciza)
        self.items.append(("post", post))
        s = 1.0
        while True:
            cells, h = self._pack(s)
            if h <= self.maxh or s <= self.MIN_SCALE:
                break
            s = max(self.MIN_SCALE, s * 0.85)
        if h > self.maxh:
            print(f"AVISO atlas de señales: {h} px de alto aun reduciendo a {s:.2f}; lo de más abajo queda fuera")
        self.scale, self.used_h = s, h
        H = 256
        while H < min(h, self.maxh):
            H *= 2
        self.H = H
        self.img = Image.new("RGBA", (AW, H), (0, 0, 0, 0))
        for key, img in self.items:
            x0, y0, x1, y1 = cells[key]
            im = img if (x1 - x0, y1 - y0) == img.size else img.resize((x1 - x0, y1 - y0), Image.LANCZOS)
            self.img.alpha_composite(im, (x0, y0))
        x0, y0, x1, y1 = cells["post"]
        cells["post"] = (x0 + 4, y0 + 4, x1 - 4, y1 - 4)
        self.cells = cells
        return self

    def uv(self, key):
        x0, y0, x1, y1 = self.cells[key]
        return np.array([x0 / AW, y0 / self.H, x1 / AW, y1 / self.H], float)


# ------------------------------------------------------------------------------ geometría
def _rounded(pts, r, n=12):
    """Polígono convexo con las esquinas redondeadas (radio r, en las unidades de pts)."""
    pts = np.asarray(pts, float)
    out = []
    for k in range(len(pts)):
        v, a, b = pts[k], pts[k - 1], pts[(k + 1) % len(pts)]
        u1 = (a - v) / np.linalg.norm(a - v); u2 = (b - v) / np.linalg.norm(b - v)
        th = np.arccos(np.clip(u1 @ u2, -1, 1)) / 2
        if r <= 0:
            out.append(tuple(v)); continue
        d = r / np.tan(th)
        c = v + (u1 + u2) / np.linalg.norm(u1 + u2) * r / np.sin(th)
        p1, p2 = v + u1 * d, v + u2 * d
        a1, a2 = np.arctan2(*(p1 - c)[::-1]), np.arctan2(*(p2 - c)[::-1])
        da = (a2 - a1 + np.pi) % (2 * np.pi) - np.pi
        for t in np.linspace(0, 1, n):
            out.append(tuple(c + r * np.array([np.cos(a1 + da * t), np.sin(a1 + da * t)])))
    return out


def _inset(pts, b):
    """Polígono convexo tangencial (triángulo, octógono regular) metido b hacia dentro por todos sus lados."""
    pts = np.asarray(pts, float)
    L = np.linalg.norm(np.roll(pts, -1, 0) - pts, axis=1)
    opp = np.array([L[(k + 1) % len(pts)] for k in range(len(pts))])
    if len(pts) == 3:                                         # incentro de un triángulo
        c = (pts * opp[:, None]).sum(0) / opp.sum()
    else:
        c = pts.mean(0)
    e0, e1 = pts[0], pts[1]
    t = (e1 - e0) / np.linalg.norm(e1 - e0)
    inr = abs(t[0] * (c - e0)[1] - t[1] * (c - e0)[0])
    return c + (pts - c) * (1 - b / inr)


def _canvas(w, h):
    im = Image.new("RGBA", (int(w * SS), int(h * SS)), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def _done(im):
    return im.resize((im.width // SS, im.height // SS), Image.LANCZOS)


def _band(d, pts, w, col):
    """Trazo grueso relleno a lo largo de una polilínea (los trazos anchos de PIL dejan rayas en las curvas)."""
    P = np.asarray(pts, float)
    t = np.gradient(P, axis=0); t /= np.linalg.norm(t, axis=1)[:, None] + 1e-9
    n = np.column_stack([-t[:, 1], t[:, 0]]) * w / 2
    d.polygon([tuple(p) for p in np.vstack([P + n, (P - n)[::-1]])], fill=col)
    return P[-1], t[-1]


def _shape(d, shape, W, H, mirror=False, col=BLACK):
    """Figura de un dibujo oficial (contorno en fracciones del triángulo exterior) sobre un triángulo de _triangle."""
    P = np.array(shape, float)
    if mirror:
        P[:, 0] = 1 - P[:, 0]
    d.polygon([(u * W, v * H) for u, v in P], fill=col)


def _head(d, tip, tg, w, col, head=2.3, length=1.4):
    """Punta de flecha en tip (dirección tg) para un trazo de grueso w."""
    nr = np.array([tg[1], -tg[0]]); hw = w * head / 2
    d.polygon([tuple(tip + tg * w * length), tuple(tip + nr * hw), tuple(tip - nr * hw)], fill=col)


def _arrow_arc(d, c, R, a0, a1, w, col, head=2.3):
    """Arco grueso de a0 a a1 (rad, sentido matemático con y hacia arriba) con punta de flecha al final."""
    a = np.linspace(a0, a1, 48)
    end, tg = _band(d, [(c[0] + R * np.cos(t), c[1] - R * np.sin(t)) for t in a], w, col)
    _head(d, end, tg, w, col, head)


# ------------------------------------------------------------------------------ señales comunes
def _triangle(inverted=False):
    """Triángulo P- (o R-1 invertido) con orla roja y esquinas redondeadas: (canvas, draw, geometría)."""
    W = PX_TRI * SS
    r = 0.06 * W; b = 0.085 * W
    S = W + 2 * 0.732 * r                     # lado del triángulo de esquinas vivas cuyo redondeado mide W
    h = 0.866 * S
    H = h - r
    im, d = _canvas(W / SS, H / SS)
    x0 = -0.732 * r
    if not inverted:
        sharp = [(x0 + S / 2, -r), (x0 + S, h - r), (x0, h - r)]
    else:
        sharp = [(x0, 0), (x0 + S, 0), (x0 + S / 2, h)]
    d.polygon(_rounded(sharp, r), fill=RED)
    d.polygon(_rounded(_inset(sharp, b), 0.03 * W), fill=WHITE)
    return im, d, W, H


def draw_common(A):
    W_m = TRI_W
    # P-13a / P-13b curva peligrosa hacia la derecha / izquierda (dibujo oficial y su espejo)
    for key, s in (("curve_r", 1), ("curve_l", -1)):
        im, d, W, H = _triangle()
        _shape(d, P13_SHAPE, W, H, mirror=s < 0)
        A.add(key, _done(im), (W_m, W_m * H / W), "tri")
    # P-14a / P-14b curvas peligrosas, la primera hacia la derecha / izquierda: el contorno del dibujo oficial
    # (P14_SHAPE), y su espejo para la de la izquierda
    for key, s in (("curves_r", 1), ("curves_l", -1)):
        im, d, W, H = _triangle()
        _shape(d, P14_SHAPE, W, H, mirror=s < 0)
        A.add(key, _done(im), (W_m, W_m * H / W), "tri")
    # P-1 intersección con prioridad (dibujo oficial)
    im, d, W, H = _triangle()
    _shape(d, P1_SHAPE, W, H)
    A.add("cross", _done(im), (W_m, W_m * H / W), "tri")
    # P-4 intersección con circulación giratoria: tres flechas en círculo (antihorario)
    im, d, W, H = _triangle()
    c = (W / 2, 0.665 * H); R = 0.15 * W
    for k in range(3):
        a0 = np.radians(100 + 120 * k)
        _arrow_arc(d, c, R, a0, a0 + np.radians(72), 0.065 * W, BLACK)
    A.add("roundabout", _done(im), (W_m, W_m * H / W), "tri")
    # R-1 ceda el paso
    im, d, W, H = _triangle(inverted=True)
    A.add("yield", _done(im), (W_m, W_m * H / W), "yield")
    # R-2 STOP: octógono rojo, filete blanco y letras de 1/3 del alto (estrechadas como las oficiales)
    D = PX_TRI * SS
    im, d = _canvas(D / SS, D / SS)
    c = np.array([D / 2, D / 2]); ang = np.radians(22.5 + 45 * np.arange(8))
    octo = [tuple(c + D / 2 / np.cos(np.radians(22.5)) * np.array([np.cos(a), np.sin(a)])) for a in ang]
    d.polygon(octo, fill=WHITE)
    d.polygon([tuple(p) for p in _inset(octo, 0.035 * D)], fill=RED)
    t = Image.new("L", (D * 3, D), 0); td = ImageDraw.Draw(t)
    td.text((10, 10), "STOP", font=_font(D * 0.6), fill=255)
    t = t.crop(t.getbbox()).resize((int(0.80 * D), int(0.335 * D)), Image.LANCZOS)
    im.paste(Image.new("RGBA", t.size, WHITE), (int(c[0] - t.width / 2), int(c[1] - t.height / 2)), t)
    A.add("stop", _done(im), (DISC_W, DISC_W), "oct")
    # R-402 intersección de sentido giratorio obligatorio: disco azul con filete y tres flechas blancas
    im, d = _canvas(D / SS, D / SS)
    d.ellipse([0, 0, D - 1, D - 1], fill=WHITE)
    d.ellipse([0.035 * D, 0.035 * D, 0.965 * D, 0.965 * D], fill=BLUE)
    for k in range(3):
        a0 = np.radians(100 + 120 * k)
        _arrow_arc(d, (D / 2, D / 2), 0.25 * D, a0, a0 + np.radians(72), 0.09 * D, WHITE)
    A.add("round_ahead", _done(im), (DISC_W, DISC_W), "disc")


# ------------------------------------------------------------------------------ piezas por estilo
def draw_chevrons(A, style):
    cs = STYLES[style]["chev"]
    w_m, h_m = cs["size"]
    for key, sgn in (("chev_l", -1), ("chev_r", 1)):
        if cs["kind"] == "module":                 # Italia: módulo cuadrado con un chevrón de lado a lado
            S = 320 * SS
            im, d = _canvas(S / SS, S / SS)
            d.rectangle([0, 0, S, S], fill=cs["bg"])
            P = np.array([(0, 0), (0.5, 0), (1, 0.5), (0.5, 1), (0, 1), (0.5, 0.5)]) * S
            if sgn < 0:
                P[:, 0] = S - P[:, 0]
            d.polygon([tuple(p) for p in P], fill=cs["fg"])
        else:                                      # panel 2:1 con tres chevrones
            Wp, Hp = 480 * SS, 240 * SS
            im, d = _canvas(Wp / SS, Hp / SS)
            d.rectangle([0, 0, Wp, Hp], fill=cs["bg"])
            if cs.get("outline"):
                d.rectangle([0, 0, Wp - 1, Hp - 1], outline=cs["outline"], width=int(0.02 * Hp))
            for k in range(3):
                cx = Wp * (0.19 + 0.31 * k)
                a, t_ = 0.11 * Wp, 0.085 * Wp     # flecha del chevrón y grueso
                pts = [(cx - sgn * a / 2, Hp * 0.12), (cx + sgn * a / 2, Hp * 0.5), (cx - sgn * a / 2, Hp * 0.88),
                       (cx - sgn * a / 2 + sgn * t_, Hp * 0.88), (cx + sgn * a / 2 + sgn * t_, Hp * 0.5),
                       (cx - sgn * a / 2 + sgn * t_, Hp * 0.12)]
                d.polygon(pts, fill=cs["fg"])
        A.add(f"{key}:{style}", _done(im), (w_m, h_m), f"rect")


def draw_town(A, style, name, end=False):
    """S-500 / S-510 (o el equivalente del estilo): nombre en una o dos líneas ("A / B"), orla y, al final de la
    población, la barra roja en diagonal."""
    ts = STYLES[style]["town"]
    lines = name.split(" / ") if " / " in name else [name]
    k = PPM_TOWN * SS
    f = _font(TOWN_CAP * k / 0.716)                 # altura de mayúscula de Arial Bold = 0,716 em
    probe = ImageDraw.Draw(Image.new("L", (8, 8)))
    tw = max(probe.textlength(l, font=f) for l in lines)
    H = (2 * TOWN_VPAD + TOWN_CAP + (len(lines) - 1) * TOWN_PITCH) * k
    W = max(tw + 2 * TOWN_HPAD * k, H * 1.6)
    im, d = _canvas(W / SS, H / SS)
    rad = ts["radius"] * k
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=max(rad, 1), fill=ts["bg"])
    m, lw = 0.025 * k, 0.022 * k
    d.rounded_rectangle([m, m, W - 1 - m, H - 1 - m], radius=max(rad - m, 1), outline=ts["frame"], width=int(lw))
    for i, l in enumerate(lines):
        y = (TOWN_VPAD + TOWN_CAP / 2 + i * TOWN_PITCH) * k
        d.text((W / 2, y), l, font=f, fill=ts["fg"], anchor="lm" if False else "mm")
    if end:
        e = m + lw
        a, b = ((e, e), (W - e, H - e)) if ts["end"] == "down" else ((e, H - e), (W - e, e))
        d.line([a, b], fill=ts["bar"], width=int(0.075 * k))
    key = f"{'townend' if end else 'town'}:{style}:{name}"
    A.add(key, _done(im), (W / k, H / k), f"town_{style}")


PASS_STYLE = {"es": dict(bg=(138, 60, 12, 255), fg=WHITE, icon=False, wrap=20, ele=1.0),   # S-500 en marrón
              "it": dict(bg=(120, 66, 32, 255), fg=WHITE, icon=True, wrap=0, ele=0.85),
              "ch": dict(bg=CH_BLUE, fg=WHITE, icon=True, wrap=0, ele=0.85)}


def _wrap2(name, n):
    """Nombre de más de n letras en dos líneas, cortado en el espacio más cercano a la mitad."""
    if not n or len(name) <= n or " " not in name:
        return [name]
    cuts = [i for i, c in enumerate(name) if c == " "]
    i = min(cuts, key=lambda c: abs(c - len(name) / 2))
    return [name[:i], name[i + 1:]]


def pass_ele(style, e):
    """Altitud como se escribe en cada país: 1.773 m / 616 m s.l.m. / 2469 m."""
    if style == "es":
        return f"{e:,}".replace(",", ".") + " m"
    return f"{e} m s.l.m." if style == "it" else f"{e} m"


def draw_pass(A, style, name, ele):
    """Cartel de puerto de montaña: nombre en una o dos líneas («A / B», o partido si es largo), y debajo la altitud
    (con un pictograma de montaña donde el estilo lo lleva), letra y orla blancas sobre el fondo del país
    (PASS_STYLE). España: el S-500 (mismas medidas, orla y letra que draw_town) en marrón con letra blanca, como
    los de puentes, ríos y ferrocarriles («Puente de la Constitución de 1812 / 3.095 m»)."""
    ps = PASS_STYLE[style]
    lines = name.split(" / ") if " / " in name else _wrap2(name, ps["wrap"])
    k = PPM_TOWN * SS
    f = _font(TOWN_CAP * k / 0.716)
    fe = _font(TOWN_CAP * ps["ele"] * k / 0.716)
    probe = ImageDraw.Draw(Image.new("L", (8, 8)))
    et = pass_ele(style, ele)
    icon = 0.30 * k if ps["icon"] else -0.08 * k      # ancho del pictograma (sin él, -hueco)
    tw = max(max(probe.textlength(l, font=f) for l in lines), probe.textlength(et, font=fe) + icon + 0.08 * k)
    H = (2 * TOWN_VPAD + TOWN_CAP + len(lines) * TOWN_PITCH) * k
    W = max(tw + 2 * TOWN_HPAD * k, H * 1.4)
    im, d = _canvas(W / SS, H / SS)
    rad = (STYLES["es"]["town"]["radius"] if style == "es" else 0.04) * k
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=rad, fill=ps["bg"])
    m, lw = 0.025 * k, 0.022 * k
    d.rounded_rectangle([m, m, W - 1 - m, H - 1 - m], radius=max(rad - m, 1), outline=ps["fg"], width=int(lw))
    for i, l in enumerate(lines):
        d.text((W / 2, (TOWN_VPAD + TOWN_CAP / 2 + i * TOWN_PITCH) * k), l, font=f, fill=ps["fg"], anchor="mm")
    y = (TOWN_VPAD + TOWN_CAP / 2 + len(lines) * TOWN_PITCH) * k
    ew = probe.textlength(et, font=fe)
    x0 = W / 2 - (icon + 0.08 * k + ew) / 2
    hh = TOWN_CAP * 1.1 * k                           # dos picos, el de la izquierda más alto
    yb = y + hh / 2
    if ps["icon"]:
        d.polygon([(x0, yb), (x0 + icon * 0.42, yb - hh), (x0 + icon * 0.62, yb - hh * 0.55),
                   (x0 + icon * 0.74, yb - hh * 0.75), (x0 + icon, yb)], fill=ps["fg"])
    d.text((x0 + icon + 0.08 * k, y), et, font=fe, fill=ps["fg"], anchor="lm")
    A.add(f"pass:{style}:{name}|{ele}", _done(im), (W / k, H / k), f"pass_{style}")


def draw_km(A, style, ref, km):
    """Hito kilométrico: placa blanca con cabeza roja, carretera y número."""
    Wp, Hp = 160 * SS, 290 * SS
    im, d = _canvas(Wp / SS, Hp / SS)
    rr = 0.33 * Wp
    d.rounded_rectangle([0, 0, Wp - 1, Hp - 1], radius=rr, fill=WHITE)
    d.rounded_rectangle([0, 0, Wp - 1, 0.32 * Hp], radius=rr, fill=RED)
    d.rectangle([0, 0.18 * Hp, Wp - 1, 0.32 * Hp], fill=RED)
    f1 = _font(0.2 * Wp)
    while probe_len(ref, f1) > 0.9 * Wp and f1.size > 8:
        f1 = _font(f1.size * 0.92)
    d.text((Wp / 2, 0.19 * Hp), ref, font=f1, fill=WHITE, anchor="mm")
    f2 = _font(0.42 * Wp if km < 100 else 0.33 * Wp)
    d.text((Wp / 2, 0.57 * Hp), str(km), font=f2, fill=BLACK, anchor="mm")
    A.add(f"km:{style}:{ref}:{km}", _done(im), (KM_W, KM_W * Hp / Wp), "km")


ADV_W = TRI_W                           # m: velocidad aconsejada (S-7), del ancho del triángulo: se apila bajo él
LEN_W, LEN_H = 0.90, 0.30               # m: panel complementario de longitud (S-860)


def draw_advise(A, v):
    """S-7 velocidad máxima aconsejada: cuadrado azul con filete y número blancos."""
    S = 300 * SS
    im, d = _canvas(S / SS, S / SS)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=0.06 * S, fill=WHITE)
    d.rounded_rectangle([0.03 * S, 0.03 * S, 0.97 * S, 0.97 * S], radius=0.05 * S, fill=BLUE)
    f = _font(0.56 * S if v < 100 else 0.44 * S)
    d.text((S / 2, S / 2), str(v), font=f, fill=WHITE, anchor="mm")
    A.add(f"adv:{v}", _done(im), (ADV_W, ADV_W), "sq")


def draw_length(A, text):
    """Panel complementario de longitud (S-860): blanco con orla negra y «1,5 km»."""
    Wp, Hp = int(LEN_W * 400) * SS, int(LEN_H * 400) * SS
    im, d = _canvas(Wp / SS, Hp / SS)
    d.rounded_rectangle([0, 0, Wp - 1, Hp - 1], radius=0.08 * Hp, fill=WHITE)
    d.rounded_rectangle([0.05 * Hp, 0.05 * Hp, Wp - 1 - 0.05 * Hp, Hp - 1 - 0.05 * Hp], radius=0.06 * Hp,
                        outline=BLACK, width=int(0.05 * Hp))
    d.text((Wp / 2, Hp / 2), f"{text} km", font=_font(0.58 * Hp), fill=BLACK, anchor="mm")
    A.add(f"len:{text}", _done(im), (LEN_W, LEN_H), "len")


# ------------------------------------------------------------------------------ carteles de dirección
# Fondo y letra por estilo: España, blanco con letra negra (carretera convencional); Italia, azul (extraurbana);
# Suiza, azul (vía principal). Las piezas se dibujan a partir de SPECS[clave] (los rellena direction_signs.py).
DIR_STYLE = {"es": dict(bg=WHITE, fg=BLACK), "it": dict(bg=(0, 84, 150, 255), fg=WHITE),
             "ch": dict(bg=CH_BLUE, fg=WHITE)}
SPECS = {}
PPM_DIR = 300                            # px por metro de los carteles de dirección
PRE_CAP = 0.17                           # m: altura de mayúscula del preaviso (se lee desde lejos; antes 0,09)
ARR_CAP = 0.17                           # m: lo mismo en las flechas (antes 0,10)
PRE_LW, PRE_LB, PRE_STEM, PRE_RR = 0.14, 0.70, 0.60, 0.28   # m: grueso de las flechas, rama, tallo y radio de la glorieta
ORANGE = (240, 130, 20, 255); GREEN = (0, 120, 70, 255); YELLOW = (250, 200, 0, 255)


def is_code(ref):
    """¿Es la referencia un código de carretera (M-501, SP25, N-403, AV-P-703) y no un nombre?"""
    import re
    return bool(ref) and bool(re.match(r"^[A-Z]{1,4}(-[A-Z]{1,3})?[- ]?\d", ref))


def _ref_colors(style, ref, cls):
    """(fondo, letra) de la cajita del código de vía: en España por red (estatal roja, autonómica naranja / verde /
    amarilla según el nivel, autovía azul); en Italia y Suiza, azul con letra blanca."""
    if style != "es":
        return (0, 84, 150, 255) if style == "it" else CH_BLUE, WHITE
    if ref.startswith(("A-", "AP-")):
        return BLUE, WHITE
    if ref.startswith("N-"):
        return RED, WHITE
    return {"primary": (ORANGE, BLACK), "secondary": (GREEN, WHITE)}.get(cls, (YELLOW, BLACK))


def _ref_box(d, x, yc, ref, colors, cap, k, style):
    """Cajita con el código de vía con el borde izquierdo en x y centrada en yc (px); devuelve su ancho."""
    f = _font(cap * k / 0.716)
    tw = probe_len(ref, f)
    w, h = tw + 0.6 * cap * k, 1.7 * cap * k
    bg, fg = colors
    d.rounded_rectangle([x, yc - h / 2, x + w, yc + h / 2], radius=0.2 * cap * k, fill=bg,
                        outline=WHITE if style != "es" else None, width=max(1, int(0.08 * cap * k)))
    d.text((x + w / 2, yc), ref, font=f, fill=fg, anchor="mm")
    return w


def draw_arrow(A, key, sp):
    """Flecha de dirección: placa en punta hacia el lado del giro con los destinos y sus km (y el código de la vía)."""
    ds = DIR_STYLE[sp["style"]]
    cap = ARR_CAP
    pitch, pad, sep = 2.0 * cap, 0.7 * cap, 0.6 * cap      # interlínea, margen, hueco
    k = PPM_DIR * SS
    f = _font(cap * k / 0.716)
    lines = sp["lines"]
    nw = max(probe_len(n, f) for n, _ in lines) / k
    kw = max(probe_len(str(km), f) for _, km in lines) / k
    code = is_code(sp.get("ref"))
    rw = (probe_len(sp["ref"], f) / k + 0.6 * cap + sep) if code else 0.0
    H = 2 * pad + cap + (len(lines) - 1) * pitch + sep
    tip = 0.45 * H
    W = pad + rw + nw + 1.6 * sep + kw + pad + tip
    im, d = _canvas(W * PPM_DIR, H * PPM_DIR)
    Wp, Hp = W * k, H * k
    tp = tip * k
    poly = [(0, 0), (Wp - tp, 0), (Wp, Hp / 2), (Wp - tp, Hp), (0, Hp)]
    if sp["side"] == "L":
        poly = [(Wp - x, y) for x, y in poly]
    d.polygon(poly, fill=ds["fg"] if sp["style"] == "es" else ds["bg"])
    inner = np.array(poly, float)
    c = inner.mean(0)
    d.polygon([tuple(c + (p_ - c) * np.array([1 - 0.05 * Hp / (Wp / 2), 1 - 0.10])) for p_ in inner],
              fill=ds["bg"] if sp["style"] == "es" else ds["bg"])
    if sp["style"] != "es":                       # filete blanco
        d.line([tuple(p_) for p_ in (c + (inner - c) * np.array([1 - 0.05 * Hp / (Wp / 2), 1 - 0.10]))] +
               [tuple(c + (inner[0] - c) * np.array([1 - 0.05 * Hp / (Wp / 2), 1 - 0.10]))],
               fill=WHITE, width=max(1, int(0.012 * k)))
    x0 = (tp if sp["side"] == "L" else 0) + pad * k
    if code:
        _ref_box(d, x0, Hp / 2, sp["ref"], _ref_colors(sp["style"], sp["ref"], sp.get("cls")), cap * 0.9, k, sp["style"])
        x0 += rw * k
    for j, (n, km) in enumerate(lines):
        y = (pad + sep / 2 + cap / 2 + j * pitch) * k
        d.text((x0, y), n, font=f, fill=ds["fg"], anchor="lm")
        d.text((x0 + (nw + 1.6 * sep + kw) * k, y), str(km), font=f, fill=ds["fg"], anchor="rm")
    A.add(key, _done(im), (W, H), f"arrow_{sp['side']}")


def draw_preavis(A, key, sp):
    """Preaviso de cruce: esquema del cruce (o de la glorieta) visto desde la vía por la que se llega, con flechas
    hacia cada rama en su ángulo real y, junto a cada una, su código y sus destinos."""
    ds = DIR_STYLE[sp["style"]]
    cap, pitch, lw = PRE_CAP, PRE_CAP * 1.75, PRE_LW
    Lb, stem, Rr = PRE_LB, PRE_STEM, PRE_RR
    gap = 0.6 * cap                               # flecha - etiqueta
    k = PPM_DIR * SS
    f = _font(cap * k / 0.716)
    r0 = Rr if sp.get("ring") else 0.0
    items = []                                    # (extremo, caja de la etiqueta x0, y0, x1, y1, rama)
    boxes = [(-lw, -stem - r0, lw, 0.0)]
    for b in sp["branches"]:
        th = np.radians(b["th"])
        u = np.array([np.sin(th), np.cos(th)])
        e = u * (r0 + Lb)
        rows = ([b["ref"]] if is_code(b.get("ref")) else []) + list(b["names"])
        tw = max(probe_len(r, f) for r in rows) / k + (0.6 * cap if is_code(b.get("ref")) else 0)
        th_ = cap + (len(rows) - 1) * pitch
        if u[0] > 0.35:
            bx = (e[0] + gap, e[1] - th_ / 2, e[0] + gap + tw, e[1] + th_ / 2)
        elif u[0] < -0.35:
            bx = (e[0] - gap - tw, e[1] - th_ / 2, e[0] - gap, e[1] + th_ / 2)
        else:
            bx = (e[0] - tw / 2, e[1] + 1.3 * gap, e[0] + tw / 2, e[1] + 1.3 * gap + th_)
        items.append((e, u, bx, rows, b))
        boxes += [bx, (e[0] - lw, e[1] - lw, e[0] + lw, e[1] + lw)]
    B = np.array(boxes)
    pad = 1.4 * cap
    x0, y0 = B[:, 0].min() - pad, B[:, 1].min() - pad
    x1, y1 = B[:, 2].max() + pad, B[:, 3].max() + pad
    W, H = x1 - x0, y1 - y0
    im, d = _canvas(W * PPM_DIR, H * PPM_DIR)
    P = lambda q: ((q[0] - x0) * k, (y1 - q[1]) * k)            # m (y arriba) -> px
    if sp["style"] == "es":
        d.rounded_rectangle([0, 0, W * k - 1, H * k - 1], radius=0.04 * k, fill=ds["fg"])
        m = 0.025 * k
        d.rounded_rectangle([m, m, W * k - 1 - m, H * k - 1 - m], radius=0.03 * k, fill=ds["bg"])
    else:
        d.rounded_rectangle([0, 0, W * k - 1, H * k - 1], radius=0.04 * k, fill=ds["bg"])
        m = 0.03 * k
        d.rounded_rectangle([m, m, W * k - 1 - m, H * k - 1 - m], radius=0.03 * k, outline=WHITE, width=int(0.015 * k))
    _band(d, [P((0, -stem - r0)), P((0, -r0))], lw * k, ds["fg"])
    if r0:
        R_ = r0 * k; c = P((0, 0))
        d.ellipse([c[0] - R_ - lw * k / 2, c[1] - R_ - lw * k / 2, c[0] + R_ + lw * k / 2, c[1] + R_ + lw * k / 2], fill=ds["fg"])
        d.ellipse([c[0] - R_ + lw * k / 2, c[1] - R_ + lw * k / 2, c[0] + R_ - lw * k / 2, c[1] + R_ - lw * k / 2], fill=ds["bg"])
    for e, u, bx, rows, b in items:
        a = u * r0
        tip = e - u * lw * 1.2
        end, tg = _band(d, [P(a), P(tip)], lw * k, ds["fg"])
        _head(d, np.asarray(end), np.asarray(tg), lw * k, ds["fg"], head=2.4, length=1.3)
        for j, r in enumerate(rows):
            yc = bx[3] - cap / 2 - j * pitch
            if j == 0 and is_code(b.get("ref")):
                xb = bx[0] if u[0] > -0.35 else bx[2] - (probe_len(r, f) / k + 0.6 * cap * 0.9)
                if -0.35 <= u[0] <= 0.35:
                    xb = (bx[0] + bx[2]) / 2 - (probe_len(r, f) / k + 0.6 * cap * 0.9) / 2
                _ref_box(d, P((xb, 0))[0], P((0, yc))[1], r, _ref_colors(sp["style"], r, b.get("cls")), cap * 0.9, k,
                         sp["style"])
                continue
            anchor = "lm" if u[0] > 0.35 else "rm" if u[0] < -0.35 else "mm"
            xa = bx[0] if anchor == "lm" else bx[2] if anchor == "rm" else (bx[0] + bx[2]) / 2
            d.text(P((xa, yc)), r, font=f, fill=ds["fg"], anchor=anchor)
    A.add(key, _done(im), (W, H), f"pre_{key}")


def probe_len(text, font):
    return ImageDraw.Draw(Image.new("L", (8, 8))).textlength(text, font=font)


def draw_atlas(keys, maxh=None):
    """Atlas con las señales comunes y las piezas de estilo que piden las claves (town:es:Nombre,
    townend:it:Nombre, km:es:REF:N, chev_l:ch...)."""
    A = Atlas(maxh)
    draw_common(A)
    chev = sorted({k.split(":")[1] for k in keys if k.startswith("chev_")})
    for st in chev:
        draw_chevrons(A, st)
    for k in sorted(keys):
        kind = k.split(":")[0]
        if kind in ("town", "townend"):
            _, st, name = k.split(":", 2)
            draw_town(A, st, name, end=kind == "townend")
        elif kind == "pass":
            _, st, rest = k.split(":", 2)
            name, ele = rest.rsplit("|", 1)
            draw_pass(A, st, name, int(ele))
        elif kind == "km":
            _, st, ref, km = k.split(":", 3)
            draw_km(A, st, ref, int(km))
        elif k in SPECS and SPECS[k][0] == "arrow":
            draw_arrow(A, k, SPECS[k][1])
        elif k in SPECS and SPECS[k][0] == "pre":
            draw_preavis(A, k, SPECS[k][1])
        elif kind == "adv":
            draw_advise(A, int(k.split(":")[1]))
        elif kind == "len":
            draw_length(A, k.split(":", 1)[1])
    return A.close()


if __name__ == "__main__":                      # muestrario de todos los estilos en out/senales_atlas.png
    import sys
    sys.argv += [] if "--map" in sys.argv else ["--map", "banco_pruebas"]
    import mapcfg as M
    keys = set()
    for st in STYLES:
        keys |= {f"chev_l:{st}", f"chev_r:{st}", f"town:{st}:Villarejo del Monte", f"townend:{st}:Villarejo del Monte",
                 f"town:{st}:Villafría / Ibarrondo", f"townend:{st}:Villafría / Ibarrondo"}
        if STYLES[st]["km"]:
            keys |= {f"km:{st}:M-123:23", f"km:{st}:AV-45:7"}
    keys |= {"adv:30", "adv:40", "adv:60", "len:1,5", "len:3"}
    keys |= {"pass:es:Puerto del Collado Alto|1773", "pass:es:Puerto de Peñarrubia / Harrigorriko mendatea|1100",
             "pass:it:Valico di Monte Verde|616", "pass:ch:Col du Mont Clair|2469"}
    for st in STYLES:                              # muestras de carteles de dirección
        SPECS[f"arr:{st}:R"] = ("arrow", dict(style=st, side="R", ref="M-123" if st == "es" else "SP25", cls="primary",
                                             lines=[("Fuentesauce", 12), ("Ciudad del Valle", 45)]))
        SPECS[f"arr:{st}:L"] = ("arrow", dict(style=st, side="L", ref="Belvedere", lines=[("Poggiorosso", 3)]))
        SPECS[f"pre:{st}:t"] = ("pre", dict(style=st, branches=[
            dict(th=-90, ref="M-456", cls="secondary", names=["Navalosa del Campo"]),
            dict(th=0, ref="M-123", cls="primary", names=["Los Pinares", "Ciudad del Valle"]),
            dict(th=80, ref="", names=["Santa María del Arroyo"])]))
        SPECS[f"pre:{st}:r"] = ("pre", dict(style=st, ring=True, branches=[
            dict(th=-100, ref="SP25", cls="primary", names=["La Fonte"]),
            dict(th=10, ref="SP30b", cls="secondary", names=["Poggiorosso", "Porto Chiaro"]),
            dict(th=110, ref="", names=["Marina di Valle"])]))
        keys |= {f"arr:{st}:R", f"arr:{st}:L", f"pre:{st}:t", f"pre:{st}:r"}
    A = draw_atlas(keys)
    bb = A.img.getbbox()
    bg = Image.new("RGBA", A.img.size, (120, 140, 120, 255)); bg.alpha_composite(A.img)
    out = M.OUT / "senales_atlas.png"
    bg.crop((0, 0, bb[2], A.used_h)).convert("RGB").save(out)
    print(out)
