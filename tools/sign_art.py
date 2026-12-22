"""Drawing of the signs (atlas with PIL): pictograms common to all countries and pieces that change with the
country (curve panels, town entry and exit signs, kilometre posts, pass and direction signs).

Proportions taken from the official drawings (Wikimedia Commons, Spanish sign catalogue; figures of the
Codice della strada; Swiss signage). Each sign is drawn at twice the resolution and reduced (smooth edges).
Each atlas cell keeps its real size in metres and its back (the plate's silhouette in sheet-metal grey).

What changes with the country (colours, borders, sizes, text) comes from countries.signs(country), that is, from
countries/<ISO>/country.json: this module draws the variants (the "kind" of a chevron, the "border" of a direction sign)
and never asks which country it is. The country of each point: signs.style_at.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

import countries
import sign_text

AW = 4096                               # atlas width (the height grows by powers of 2)...
ATLAS_MAXH = 8192                       # ...up to this (SIGN_ATLAS_MAXH in the config); if it does not fit, the large
ATLAS_HARD = 16384                      # pieces are reduced. DirectX 11 limit: any higher and AC does not load the texture
SS = 2                                  # drawing supersampling
RED = (200, 20, 30, 255); WHITE = (245, 245, 240, 255); BLACK = (22, 22, 22, 255)
BLUE = (20, 60, 150, 255); BACK = (150, 152, 150, 255)

# P-14a (dangerous curves, the first to the right): outline of the black figure of the official drawing (public
# domain), in fractions of the width and height of the outer triangle
P14_SHAPE = [(0.5745, 0.3780), (0.5788, 0.3769), (0.5818, 0.3797), (0.6136, 0.4158), (0.6166, 0.4227), (0.6166,
             0.6357), (0.6101, 0.6564), (0.6000, 0.6716), (0.5879, 0.6816), (0.5758, 0.6884), (0.5545, 0.6924),
             (0.5364, 0.6884), (0.4818, 0.6678), (0.4727, 0.6621), (0.4152, 0.6418), (0.4135, 0.8454), (0.4121,
             0.8487), (0.4091, 0.8470), (0.3758, 0.8093), (0.3697, 0.8065), (0.3333, 0.8487), (0.3318, 0.5945),
             (0.3384, 0.5739), (0.3562, 0.5498), (0.3758, 0.5384), (0.4091, 0.5378), (0.5333, 0.5850), (0.5354,
             0.4227), (0.5745, 0.3780)]

# P-17 narrowing of the carriageway: the right bar of the black figure of the official drawing (Spain_traffic_signal_p17.svg,
# Wikimedia Commons, public domain); the left one is its mirror
P17_BAR = [(0.5839, 0.8546), (0.6563, 0.8546), (0.6563, 0.6269), (0.6079, 0.5221), (0.6079, 0.3901), (0.5358, 0.3901), (0.5358, 0.5541), (0.5839, 0.6587)]

# P-13a (dangerous curve to the right) and P-1 (junction with priority): outline of the black figure of the
# official drawings on Wikimedia Commons (Spain_traffic_signal_p13a.svg / _p1.svg, BOE 2025 revision, public domain)
P13_SHAPE = [(0.3496, 0.8546), (0.3497, 0.7427), (0.3538, 0.6990), (0.3603, 0.6683), (0.3702, 0.6377), (0.3848,
             0.6047), (0.3993, 0.5795), (0.4207, 0.5504), (0.4402, 0.5294), (0.4668, 0.5066), (0.4895, 0.4916),
             (0.5159, 0.4781), (0.5462, 0.4675), (0.5761, 0.4612), (0.6082, 0.4589), (0.6504, 0.5066), (0.6082,
             0.5545), (0.5742, 0.5583), (0.5494, 0.5659), (0.5260, 0.5779), (0.5044, 0.5934), (0.4850, 0.6125),
             (0.4734, 0.6269), (0.4586, 0.6508), (0.4505, 0.6679), (0.4413, 0.6950), (0.4347, 0.7330), (0.4339,
             0.8546), (0.3918, 0.8071)]
P1_SHAPE = [(0.5002, 0.3359), (0.4221, 0.4245), (0.4221, 0.5577), (0.3200, 0.5577), (0.3200, 0.6321), (0.4221,
            0.6321), (0.4221, 0.8540), (0.5002, 0.7655), (0.5784, 0.8540), (0.5784, 0.6321), (0.6806, 0.6321),
            (0.6806, 0.5577), (0.5784, 0.5577), (0.5784, 0.4245)]

# real size (m): 1.35 m triangle (P-, R-1 on a road with a hard shoulder), 0.9 m discs and STOP
TRI_W, DISC_W, KM_W = 1.35, 0.9, 0.40
TOWN_CAP, TOWN_PITCH, TOWN_VPAD, TOWN_HPAD = 0.16, 0.30, 0.18, 0.24    # m: letter, line spacing and margins
PX_TRI = 512                            # px of width of a triangle in the atlas
# Town entry / exit signs: larger letters than the pass signs (legibility from a car)
TOWN_SIGN_CAP, TOWN_SIGN_PITCH, TOWN_SIGN_VPAD, TOWN_SIGN_HPAD = 0.30, 0.54, 0.26, 0.38
PPM_TOWN = 300                          # px per metre of the town signs


# ------------------------------------------------------------------------------ atlas
class Atlas:
    """Cells with their uv, their real size (m) and their back. img is closed with close().

    add() only stores the pieces; close() packs them (from the tallest to the shortest, in rows of AW px) into a
    power-of-2 height of at most maxh px (DirectX 11 does not load textures over 16384 px per side: AC left the
    plates without texture). If they do not fit, the large pieces (longest side > BIG px: advance signs, arrows, town
    and pass signs) are all reduced equally, in steps of 0.85, until they fit; the small ones (normal
    signs, posts, backs) stay as they are. The size in m of each cell does not change."""

    BIG = 256                              # px: pieces that may be reduced
    MIN_SCALE = 0.2

    def __init__(self, maxh=None):
        self.items = []                    # (cell key, img)
        self.cells, self.size, self.back = {}, {}, {}
        self.maxh = min(int(maxh or ATLAS_MAXH), ATLAS_HARD)
        self.H = None
        self.scale = 1.0
        self.used_h = 0                    # height taken by the pieces (without the post cell)

    def add(self, key, img, size_m, back):
        """img (RGBA, already at its final resolution), size_m = (width, height) in m, back = key of the back silhouette
        (the first cell with that key creates it, in grey, from its alpha)."""
        if key not in self.size:
            self.items.append((key, img))
        self.size[key] = size_m
        bk = "back:" + back
        if not any(k == bk for k, _ in self.items):
            a = img.getchannel("A")
            s = min(1.0, 160 / max(img.size))
            a = a.resize((max(8, int(img.width * s)), max(8, int(img.height * s))), Image.LANCZOS)
            a = a.transpose(Image.FLIP_LEFT_RIGHT)            # seen from behind
            bimg = Image.new("RGBA", a.size, BACK); bimg.putalpha(a)
            self.items.append((bk, bimg))
        self.back[key] = bk

    @classmethod
    def _dims(cls, img, s):
        w, h = img.size
        if s >= 1 or max(w, h) <= cls.BIG:
            return w, h
        f = max(s, cls.BIG / max(w, h))                     # not below BIG px of longest side
        return max(1, int(round(w * f))), max(1, int(round(h * f)))

    def _pack(self, s):
        """{key: (x0, y0, x1, y1)} and height used, in rows from the tallest piece to the shortest."""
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
        post = Image.new("RGBA", (64, 64), BACK)              # sheet-metal grey for the posts (solid cell)
        self.items.append(("post", post))
        s = 1.0
        while True:
            cells, h = self._pack(s)
            if h <= self.maxh or s <= self.MIN_SCALE:
                break
            s = max(self.MIN_SCALE, s * 0.85)
        if h > self.maxh:
            print(f"WARNING sign atlas: {h} px high even reducing to {s:.2f}; what is lowest is left out")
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


# ------------------------------------------------------------------------------ geometry
def _rounded(pts, r, n=12):
    """Convex polygon with rounded corners (radius r, in the units of pts)."""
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
    """Tangential convex polygon (triangle, regular octagon) inset by b on all its sides."""
    pts = np.asarray(pts, float)
    L = np.linalg.norm(np.roll(pts, -1, 0) - pts, axis=1)
    opp = np.array([L[(k + 1) % len(pts)] for k in range(len(pts))])
    if len(pts) == 3:                                         # incentre of a triangle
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
    """Thick filled stroke along a polyline (PIL's wide strokes leave streaks in the curves)."""
    P = np.asarray(pts, float)
    t = np.gradient(P, axis=0); t /= np.linalg.norm(t, axis=1)[:, None] + 1e-9
    n = np.column_stack([-t[:, 1], t[:, 0]]) * w / 2
    d.polygon([tuple(p) for p in np.vstack([P + n, (P - n)[::-1]])], fill=col)
    return P[-1], t[-1]


def _shape(d, shape, W, H, mirror=False, col=BLACK):
    """Figure of an official drawing (outline in fractions of the outer triangle) over a triangle from _triangle."""
    P = np.array(shape, float)
    if mirror:
        P[:, 0] = 1 - P[:, 0]
    d.polygon([(u * W, v * H) for u, v in P], fill=col)


def _head(d, tip, tg, w, col, head=2.3, length=1.4):
    """Arrowhead at tip (direction tg) for a stroke of width w."""
    nr = np.array([tg[1], -tg[0]]); hw = w * head / 2
    d.polygon([tuple(tip + tg * w * length), tuple(tip + nr * hw), tuple(tip - nr * hw)], fill=col)


def _arrow_arc(d, c, R, a0, a1, w, col, head=2.3):
    """Thick arc from a0 to a1 (rad, mathematical sense with y up) with an arrowhead at the end."""
    a = np.linspace(a0, a1, 48)
    end, tg = _band(d, [(c[0] + R * np.cos(t), c[1] - R * np.sin(t)) for t in a], w, col)
    _head(d, end, tg, w, col, head)


# ------------------------------------------------------------------------------ common signs
def _triangle(inverted=False):
    """P- triangle (or inverted R-1) with a red border and rounded corners: (canvas, draw, geometry)."""
    W = PX_TRI * SS
    r = 0.06 * W; b = 0.085 * W
    S = W + 2 * 0.732 * r                     # side of the sharp-cornered triangle whose rounded version measures W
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
    # P-13a / P-13b dangerous curve to the right / left (official drawing and its mirror)
    for key, s in (("curve_r", 1), ("curve_l", -1)):
        im, d, W, H = _triangle()
        _shape(d, P13_SHAPE, W, H, mirror=s < 0)
        A.add(key, _done(im), (W_m, W_m * H / W), "tri")
    # P-14a / P-14b dangerous curves, the first to the right / left: the outline of the official drawing
    # (P14_SHAPE), and its mirror for the left one
    for key, s in (("curves_r", 1), ("curves_l", -1)):
        im, d, W, H = _triangle()
        _shape(d, P14_SHAPE, W, H, mirror=s < 0)
        A.add(key, _done(im), (W_m, W_m * H / W), "tri")
    # P-1 junction with priority (official drawing)
    im, d, W, H = _triangle()
    _shape(d, P1_SHAPE, W, H)
    A.add("cross", _done(im), (W_m, W_m * H / W), "tri")
    # P-17 narrowing of the carriageway on both sides (narrow_signs.py)
    im, d, W, H = _triangle()
    _shape(d, P17_BAR, W, H)
    _shape(d, P17_BAR, W, H, mirror=True)
    A.add("narrow", _done(im), (W_m, W_m * H / W), "tri")
    # P-4 roundabout junction: three arrows in a circle (anticlockwise)
    im, d, W, H = _triangle()
    c = (W / 2, 0.665 * H); R = 0.15 * W
    for k in range(3):
        a0 = np.radians(100 + 120 * k)
        _arrow_arc(d, c, R, a0, a0 + np.radians(72), 0.065 * W, BLACK)
    A.add("roundabout", _done(im), (W_m, W_m * H / W), "tri")
    # R-1 give way
    im, d, W, H = _triangle(inverted=True)
    A.add("yield", _done(im), (W_m, W_m * H / W), "yield")
    # R-2 STOP: red octagon, white border and letters 1/3 of the height (narrowed like the official ones)
    D = PX_TRI * SS
    im, d = _canvas(D / SS, D / SS)
    c = np.array([D / 2, D / 2]); ang = np.radians(22.5 + 45 * np.arange(8))
    octo = [tuple(c + D / 2 / np.cos(np.radians(22.5)) * np.array([np.cos(a), np.sin(a)])) for a in ang]
    d.polygon(octo, fill=WHITE)
    d.polygon([tuple(p) for p in _inset(octo, 0.035 * D)], fill=RED)
    t = Image.new("L", (D * 3, D), 0); td = ImageDraw.Draw(t)
    td.text((10, 10), "STOP", font=sign_text.font(D * 0.6), fill=255)
    t = t.crop(t.getbbox()).resize((int(0.80 * D), int(0.335 * D)), Image.LANCZOS)
    im.paste(Image.new("RGBA", t.size, WHITE), (int(c[0] - t.width / 2), int(c[1] - t.height / 2)), t)
    A.add("stop", _done(im), (DISC_W, DISC_W), "oct")
    # R-402 mandatory roundabout: blue disc with border and three white arrows
    im, d = _canvas(D / SS, D / SS)
    d.ellipse([0, 0, D - 1, D - 1], fill=WHITE)
    d.ellipse([0.035 * D, 0.035 * D, 0.965 * D, 0.965 * D], fill=BLUE)
    for k in range(3):
        a0 = np.radians(100 + 120 * k)
        _arrow_arc(d, (D / 2, D / 2), 0.25 * D, a0, a0 + np.radians(72), 0.09 * D, WHITE)
    A.add("round_ahead", _done(im), (DISC_W, DISC_W), "disc")


# ------------------------------------------------------------------------------ pieces by country
def chevron_sizes(country):
    """{end of the key: (width, height) in m} of the curve panels of a country, from the normal one to the narrowest."""
    cs = countries.signs(country)["chevron"]
    return {country: cs["size"]} | {f"{country}:{k + 1}": size for k, size in enumerate(cs["narrow"])}


def draw_chevrons(A, name):
    """The two panels, to the left and to the right, of an end of key of chevron_sizes()."""
    country = name.split(":")[0]
    cs = countries.signs(country)["chevron"]
    w_m, h_m = chevron_sizes(country)[name]
    back = "rect"
    for key, sgn in (("chev_l", -1), ("chev_r", 1)):
        if cs["kind"] == "row":                    # chevrons at 45° from end to end, as wide as the gaps: one per height
            n = max(1, round(w_m / h_m))
            back = f"row{n}"
            Hp = 160 * SS
            Wp = n * Hp
            im, d = _canvas(Wp / SS, Hp / SS)
            box, r = [0, 0, Wp - 1, Hp - 1], 0.1 * Hp
            d.rounded_rectangle(box, radius=r, fill=cs["bg"])
            for k in range(n):
                P = np.array([(0, 0), (0.5, 0), (1, 0.5), (0.5, 1), (0, 1), (0.5, 0.5)]) * Hp + (k * Hp, 0)
                if sgn < 0:
                    P[:, 0] = Wp - P[:, 0]
                d.polygon([tuple(p) for p in P], fill=cs["fg"])
            plate = Image.new("L", im.size, 0)
            ImageDraw.Draw(plate).rounded_rectangle(box, radius=r, fill=255)
            im.putalpha(plate)                     # the chevrons do not stick out of the rounded corners
            if cs["outline"]:
                d.rounded_rectangle(box, radius=r, outline=cs["outline"], width=int(0.02 * Hp))
        elif cs["kind"] == "module":                 # square module with a chevron from side to side
            S = 320 * SS
            im, d = _canvas(S / SS, S / SS)
            d.rectangle([0, 0, S, S], fill=cs["bg"])
            P = np.array([(0, 0), (0.5, 0), (1, 0.5), (0.5, 1), (0, 1), (0.5, 0.5)]) * S
            if sgn < 0:
                P[:, 0] = S - P[:, 0]
            d.polygon([tuple(p) for p in P], fill=cs["fg"])
        else:                                      # 2:1 panel with three chevrons
            Wp, Hp = 480 * SS, 240 * SS
            im, d = _canvas(Wp / SS, Hp / SS)
            d.rectangle([0, 0, Wp, Hp], fill=cs["bg"])
            if cs["outline"]:
                d.rectangle([0, 0, Wp - 1, Hp - 1], outline=cs["outline"], width=int(0.02 * Hp))
            for k in range(3):
                cx = Wp * (0.19 + 0.31 * k)
                a, t_ = 0.11 * Wp, 0.085 * Wp     # chevron arrow and thickness
                pts = [(cx - sgn * a / 2, Hp * 0.12), (cx + sgn * a / 2, Hp * 0.5), (cx - sgn * a / 2, Hp * 0.88),
                       (cx - sgn * a / 2 + sgn * t_, Hp * 0.88), (cx + sgn * a / 2 + sgn * t_, Hp * 0.5),
                       (cx - sgn * a / 2 + sgn * t_, Hp * 0.12)]
                d.polygon(pts, fill=cs["fg"])
        A.add(f"{key}:{name}", _done(im), (w_m, h_m), back)


def draw_town(A, country, name, end=False):
    """S-500 / S-510 (or the country's equivalent): name in one or two lines ("A / B"), border and, at the end of the
    town, the diagonal red bar."""
    ts = countries.signs(country)["town"]
    frame, frame_w = ts["frame"], ts["frame_width"]
    if end:                                           # the exit sign can have a frame of its own
        frame = ts["end_frame"] or frame
        frame_w = frame_w if ts["end_frame_width"] is None else ts["end_frame_width"]
    text = name.upper() if ts["upper"] else name      # the atlas key keeps the original name
    lines = text.split(" / ") if " / " in text else [text]
    k = PPM_TOWN * SS
    f = sign_text.font(TOWN_SIGN_CAP * k / 0.716, country)                 # cap height of Arial Bold = 0.716 em
    probe = ImageDraw.Draw(Image.new("L", (8, 8)))
    tw = max(probe.textlength(l, font=f) for l in lines)
    H = (2 * TOWN_SIGN_VPAD + TOWN_SIGN_CAP + (len(lines) - 1) * TOWN_SIGN_PITCH) * k
    W = max(tw + 2 * TOWN_SIGN_HPAD * k, H * 1.6)
    im, d = _canvas(W / SS, H / SS)
    rad = ts["radius"] * k
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=max(rad, 1), fill=ts["bg"])
    m, lw = 0.025 * k, frame_w * k
    d.rounded_rectangle([m, m, W - 1 - m, H - 1 - m], radius=max(rad - m, 1), outline=frame, width=int(lw))
    for i, l in enumerate(lines):
        y = (TOWN_SIGN_VPAD + TOWN_SIGN_CAP / 2 + i * TOWN_SIGN_PITCH) * k
        d.text((W / 2, y), l, font=f, fill=ts["fg"], anchor="lm" if False else "mm")
    if end:
        e = m + lw
        a, b = ((e, e), (W - e, H - e)) if ts["end"] == "down" else ((e, H - e), (W - e, e))
        d.line([a, b], fill=ts["bar"], width=int(0.075 * k))
    key = f"{'townend' if end else 'town'}:{country}:{name}"
    A.add(key, _done(im), (W / k, H / k), f"town_{country}")


def _wrap2(name, n):
    """Name of more than n letters in two lines, cut at the space nearest to the middle."""
    if not n or len(name) <= n or " " not in name:
        return [name]
    cuts = [i for i, c in enumerate(name) if c == " "]
    i = min(cuts, key=lambda c: abs(c - len(name) / 2))
    return [name[:i], name[i + 1:]]


def draw_pass(A, country, name, ele):
    """Mountain pass sign: name in one or two lines ("A / B", or split if long), and below it the altitude
    (with a mountain pictogram where the country has one), with letters and border of one colour. In Spain, the S-500
    (same sizes, border and letters as draw_town) in brown with white letters, like those of bridges, rivers and railways
    ("Puente de la Constitución de 1812 / 3.095 m")."""
    ps = countries.signs(country)["pass"]
    lines = name.split(" / ") if " / " in name else _wrap2(name, ps["wrap"])
    k = PPM_TOWN * SS
    f = sign_text.font(TOWN_CAP * k / 0.716, country)
    fe = sign_text.font(TOWN_CAP * ps["ele_size"] * k / 0.716, country)
    probe = ImageDraw.Draw(Image.new("L", (8, 8)))
    et = sign_text.altitude_text(ele, country)
    icon = 0.30 * k if ps["icon"] else -0.08 * k      # pictogram width (without it, -gap)
    tw = max(max(probe.textlength(l, font=f) for l in lines), probe.textlength(et, font=fe) + icon + 0.08 * k)
    H = (2 * TOWN_VPAD + TOWN_CAP + len(lines) * TOWN_PITCH) * k
    W = max(tw + 2 * TOWN_HPAD * k, H * 1.4)
    im, d = _canvas(W / SS, H / SS)
    rad = ps["radius"] * k
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=rad, fill=ps["bg"])
    m, lw = 0.025 * k, 0.022 * k
    d.rounded_rectangle([m, m, W - 1 - m, H - 1 - m], radius=max(rad - m, 1), outline=ps["fg"], width=int(lw))
    for i, l in enumerate(lines):
        d.text((W / 2, (TOWN_VPAD + TOWN_CAP / 2 + i * TOWN_PITCH) * k), l, font=f, fill=ps["fg"], anchor="mm")
    y = (TOWN_VPAD + TOWN_CAP / 2 + len(lines) * TOWN_PITCH) * k
    ew = probe.textlength(et, font=fe)
    x0 = W / 2 - (icon + 0.08 * k + ew) / 2
    hh = TOWN_CAP * 1.1 * k                           # two peaks, the left one higher
    yb = y + hh / 2
    if ps["icon"]:
        d.polygon([(x0, yb), (x0 + icon * 0.42, yb - hh), (x0 + icon * 0.62, yb - hh * 0.55),
                   (x0 + icon * 0.74, yb - hh * 0.75), (x0 + icon, yb)], fill=ps["fg"])
    d.text((x0 + icon + 0.08 * k, y), et, font=fe, fill=ps["fg"], anchor="lm")
    A.add(f"pass:{country}:{name}|{ele}", _done(im), (W / k, H / k), f"pass_{country}")


KM_SINK = 0.10                          # m that a tall km post goes into the ground: the verge is lower than the asphalt
KM_LIFT = 0.70                          # m from the carriageway to the bottom of a km plate on its post (Spanish norm 8.1-IC, 7.25)


def km_key(country, ref, km, cls):
    """Key of the kilometre post of a road; with the class of the road (None: not known) where the colour may depend on it."""
    return f"km:{country}:{ref}:{km}" + (f":{cls}" if cls and countries.signs(country)["km_post"]["head"] == "road" else "")


def km_every(country, km):
    """The one of km_post.every that stands at a km instead of the usual post, or None."""
    return next((e for e in countries.signs(country)["km_post"]["every"] or () if km % e["km"] == 0), None)


def km_shape(country, km):
    """What stands at a km: "post" (on the ground), "plate" (on a post of its own) or "tall" (every so many km, on the ground)."""
    return (km_every(country, km) or countries.signs(country)["km_post"])["kind"]


def _line(d, x, base, text, cap, wmax, col, country):
    """A line of text centred on x, with its baseline at base and capitals of height cap (px), narrowed to wmax."""
    f = sign_text.font(cap / 0.716, country)
    while probe_len(text, f) > wmax and f.size > 8:
        f = sign_text.font(f.size * 0.95, country)
    d.text((x, base - (cap - 0.716 * f.size) / 2), text, font=f, fill=col, anchor="ms")


def _km_plate(ref, km, bg, fg, country):
    """Spanish S-572: plate of the colour of the road with its code, and a white one inside with "km" and the number.
    Proportions of the official drawing (Spain_traffic_signal_S-572.svg, Wikimedia Commons, public domain)."""
    W = 200 * SS
    H = int(1.5 * W)
    im, d = _canvas(W / SS, H / SS)
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=0.10 * W, fill=bg)
    d.rounded_rectangle([0.077 * W, 0.488 * W, 0.922 * W, 1.418 * W], radius=0.025 * W, fill=WHITE)
    _line(d, W / 2, 0.348 * W, ref, 0.218 * W, 0.86 * W, fg, country)
    _line(d, W / 2, 0.798 * W, "km", 0.19 * W, 0.76 * W, BLACK, country)
    _line(d, W / 2, 1.272 * W, str(km), 0.282 * W, 0.76 * W, BLACK, country)
    return im


def _km_tall(ref, km, bg, fg, country, owner):
    """Spanish S-574 (roads of the State, with its coat of arms) and S-575 (the others): tall post with a slanted top, all of
    the colour of the road. Proportions of the official drawing (Spain_traffic_signal_S-574.svg, the same source)."""
    W = 200 * SS
    H = int(4.836 * W)
    im, d = _canvas(W / SS, H / SS)
    d.polygon([(0, 0.27 * W), (W - 1, 0), (W - 1, H - 1), (0, H - 1)], fill=bg)
    _line(d, W / 2, 0.780 * W, ref, 0.216 * W, 0.90 * W, fg, country)
    _line(d, W / 2, 1.316 * W, "km", 0.18 * W, 0.86 * W, fg, country)
    _line(d, W / 2, 1.708 * W, str(km), 0.302 * W, 0.86 * W, fg, country)
    if owner and ref.startswith(owner["prefix"]):
        arms = Image.open(countries.image(owner["image"], country.upper())).convert("RGBA")
        arms = arms.resize((int(0.542 * W), int(0.542 * W * arms.height / arms.width)), Image.LANCZOS)
        im.alpha_composite(arms, (int((W - arms.width) / 2), int(2.236 * W)))
        for k, text in enumerate(owner["text"]):
            _line(d, W / 2, (3.114 + 0.189 * k) * W, text, 0.104 * W, 0.86 * W, fg, country)
    return im


def draw_km(A, country, ref, km, cls=None):
    """Kilometre post, in the shape of km_shape(). The "post": white, with a coloured head, road and number."""
    kp = countries.signs(country)["km_post"]
    head, shape, other = kp["head"], km_shape(country, km), km_every(country, km)
    bg, fg = road_colours(country, ref, cls) if head == "road" else (head["bg"], head["fg"])
    if shape != "post":
        im = _km_plate(ref, km, bg, fg, country) if shape == "plate" else _km_tall(ref, km, bg, fg, country, other["owner"])
        h = other["height"] if shape == "tall" else KM_W * im.height / im.width
        A.add(km_key(country, ref, km, cls), _done(im), (h * im.width / im.height, h), f"km_{shape}")
        return
    Wp, Hp = 160 * SS, 290 * SS
    im, d = _canvas(Wp / SS, Hp / SS)
    rr = 0.33 * Wp
    d.rounded_rectangle([0, 0, Wp - 1, Hp - 1], radius=rr, fill=WHITE)
    d.rounded_rectangle([0, 0, Wp - 1, 0.32 * Hp], radius=rr, fill=bg)
    d.rectangle([0, 0.18 * Hp, Wp - 1, 0.32 * Hp], fill=bg)
    f1 = sign_text.font(0.2 * Wp, country)
    while probe_len(ref, f1) > 0.9 * Wp and f1.size > 8:
        f1 = sign_text.font(f1.size * 0.92, country)
    d.text((Wp / 2, 0.19 * Hp), ref, font=f1, fill=fg, anchor="mm")
    f2 = sign_text.font(0.42 * Wp if km < 100 else 0.33 * Wp, country)
    d.text((Wp / 2, 0.57 * Hp), str(km), font=f2, fill=BLACK, anchor="mm")
    A.add(km_key(country, ref, km, cls), _done(im), (KM_W, KM_W * Hp / Wp), "km")


ADV_W = TRI_W                           # m: advisory speed (S-7), the width of the triangle: stacked under it
LEN_W, LEN_H = 0.90, 0.30               # m: complementary length panel (S-860)


def draw_advise(A, text):
    """S-7 maximum advisory speed: blue square with white border and number."""
    S = 300 * SS
    im, d = _canvas(S / SS, S / SS)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=0.06 * S, fill=WHITE)
    d.rounded_rectangle([0.03 * S, 0.03 * S, 0.97 * S, 0.97 * S], radius=0.05 * S, fill=BLUE)
    f = sign_text.font(0.56 * S if len(text) < 3 else 0.44 * S)
    d.text((S / 2, S / 2), text, font=f, fill=WHITE, anchor="mm")
    A.add(f"adv:{text}", _done(im), (ADV_W, ADV_W), "sq")


def draw_length(A, text):
    """Complementary length panel (S-860): white with a black border and "1,5 km"."""
    Wp, Hp = int(LEN_W * 400) * SS, int(LEN_H * 400) * SS
    im, d = _canvas(Wp / SS, Hp / SS)
    d.rounded_rectangle([0, 0, Wp - 1, Hp - 1], radius=0.08 * Hp, fill=WHITE)
    d.rounded_rectangle([0.05 * Hp, 0.05 * Hp, Wp - 1 - 0.05 * Hp, Hp - 1 - 0.05 * Hp], radius=0.06 * Hp,
                        outline=BLACK, width=int(0.05 * Hp))
    d.text((Wp / 2, Hp / 2), text, font=sign_text.font(0.58 * Hp), fill=BLACK, anchor="mm")
    A.add(f"len:{text}", _done(im), (LEN_W, LEN_H), "len")


# ------------------------------------------------------------------------------ direction signs
# Background, letters and border by country. The pieces are drawn from SPECS[key] (filled in by direction_signs.py).
SPECS = {}
PPM_DIR = 300                            # px per metre of the direction signs
PRE_CAP = 0.17                           # m: cap height of the advance sign (read from afar; formerly 0.09)
ARR_CAP = 0.17                           # m: the same on the arrows (formerly 0.10)
PRE_LW, PRE_LB, PRE_STEM, PRE_RR = 0.14, 0.70, 0.60, 0.28   # m: arrow width, branch, stem and roundabout radius


def is_code(ref, country):
    """Is the reference a road code (M-501, SP25, N-403, AV-P-703) and not a name?"""
    return bool(ref) and bool(countries.signs(country)["road_codes"]["pattern"].match(ref))


def road_colours(country, ref, cls=None):
    """(background, letters) of the code of a road: those of the first rule of road_codes.colors that fits it. Without the
    class of the road, the rules by class are skipped."""
    rule = next(r for r in countries.signs(country)["road_codes"]["colors"]
                if (not r["prefix"] or ref.startswith(r["prefix"])) and (not r["class"] or r["class"] == cls))
    return rule["bg"], rule["fg"]


def _written(name, country):
    """The name of a town as the direction signs of the country write it (the keys and SPECS keep the original one)."""
    return name.upper() if countries.signs(country)["direction"]["upper"] else name


def _ref_box(d, x, yc, ref, cls, cap, k, country):
    """Box with the road code, left edge at x and centred on yc (px); returns its width."""
    f = sign_text.font(cap * k / 0.716, country)
    tw = probe_len(ref, f)
    w, h = tw + 0.6 * cap * k, 1.7 * cap * k
    bg, fg = road_colours(country, ref, cls)
    d.rounded_rectangle([x, yc - h / 2, x + w, yc + h / 2], radius=0.2 * cap * k, fill=bg,
                        outline=countries.signs(country)["road_codes"]["outline"], width=max(1, int(0.08 * cap * k)))
    d.text((x + w / 2, yc), ref, font=f, fill=fg, anchor="mm")
    return w


def draw_arrow(A, key, sp):
    """Direction arrow: plate pointing to the side of the turn with the destinations and their km (and the road code)."""
    country = sp["country"]
    ds = countries.signs(country)["direction"]
    cap = ARR_CAP
    pitch, pad, sep = 2.0 * cap, 0.7 * cap, 0.6 * cap      # line spacing, margin, gap
    k = PPM_DIR * SS
    f = sign_text.font(cap * k / 0.716, country)
    lines = [(_written(n, country), sign_text.distance_text(m, country)) for n, m in sp["lines"]]
    nw = max(probe_len(n, f) for n, _ in lines) / k
    kw = max(probe_len(km, f) for _, km in lines) / k
    code = is_code(sp.get("ref"), country)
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
    d.polygon(poly, fill=ds["fg"] if ds["border"] == "edge" else ds["bg"])
    inner = np.array(poly, float)
    c = inner.mean(0)
    inner = [tuple(p_) for p_ in c + (inner - c) * np.array([1 - 0.05 * Hp / (Wp / 2), 1 - 0.10])]
    d.polygon(inner, fill=ds["bg"])
    if ds["border"] == "line":
        d.line(inner + inner[:1], fill=ds["fg"], width=max(1, int(0.012 * k)))
    x0 = (tp if sp["side"] == "L" else 0) + pad * k
    if code:
        _ref_box(d, x0, Hp / 2, sp["ref"], sp.get("cls"), cap * 0.9, k, country)
        x0 += rw * k
    for j, (n, km) in enumerate(lines):
        y = (pad + sep / 2 + cap / 2 + j * pitch) * k
        d.text((x0, y), n, font=f, fill=ds["fg"], anchor="lm")
        d.text((x0 + (nw + 1.6 * sep + kw) * k, y), km, font=f, fill=ds["fg"], anchor="rm")
    A.add(key, _done(im), (W, H), f"arrow_{sp['side']}")


PRE_STRETCH = (1.0, 1.35, 1.7, 2.1, 2.6, 3.2, 4.0)   # times PRE_LB: an arm grows to take its label past another one
PRE_SEP, PRE_SEP_RING = 38.0, 28.0   # degrees between arms at least, as drawn: closer, the arrowheads merge. Without a
PRE_SEP_STEM = 28.0                  # ring they start at one point, so they need more; and this much from the stem
PRE_STRAIGHT = 2.0                   # degrees: an arm turned more than this to one side is not moved to the other
PRE_WIDER = (0.0, 10.0, 20.0)        # degrees more between arms, tried in turn if the labels do not fit
PRE_CLEAR = 0.3                  # x PRE_CAP: space left around a label that had to be moved


def _pre_bbox(e, th_, tw, place):
    """Box (x0, y0, x1, y1) of a label of size tw x th_ next to the arm end e: beside it (l / r; centred on the end,
    or standing on it "^" or hanging from it "v"), or centred above (a) or below (b) it."""
    gap = 0.6 * PRE_CAP
    if place in ("a", "b"):
        y = e[1] + 1.3 * gap if place == "a" else e[1] - 1.3 * gap - th_
        return (e[0] - tw / 2, y, e[0] + tw / 2, y + th_)
    y = e[1] - th_ / 2 if len(place) == 1 else e[1] - PRE_CAP / 2 - (th_ - PRE_CAP if place[1] == "v" else 0.0)
    x = e[0] + gap if place[0] == "r" else e[0] - gap - tw
    return (x, y, x + tw, y + th_)


def _pre_text(bx, place, rows, code, f):
    """What is written in a label: [(row, x, yc, anchor, is the road code box)]; x of the box: its left edge (m)."""
    anchor = {"r": "lm", "l": "rm"}.get(place[0], "mm")
    out = []
    for j, r in enumerate(rows):
        yc = bx[3] - PRE_CAP / 2 - j * PRE_CAP * 1.75
        if j == 0 and code:
            w = probe_len(r, f) / (PPM_DIR * SS) + 0.6 * PRE_CAP * 0.9
            x = bx[0] if anchor == "lm" else bx[2] - w if anchor == "rm" else (bx[0] + bx[2]) / 2 - w / 2
            out.append((r, x, yc, anchor, True))
        else:
            x = bx[0] if anchor == "lm" else bx[2] if anchor == "rm" else (bx[0] + bx[2]) / 2
            out.append((r, x, yc, anchor, False))
    return out


def _pre_ink(text, f, country):
    """Rectangles (m) that a label really covers, one per row."""
    k = PPM_DIR * SS
    out = []
    for r, x, yc, anchor, box in text:
        if box:
            cap = PRE_CAP * 0.9
            w = probe_len(r, sign_text.font(cap * k / 0.716, country)) / k + 0.6 * cap
            out.append((x, yc - 0.85 * cap, x + w, yc + 0.85 * cap))
        else:
            x0, y0, x1, y1 = f.getbbox(r, anchor=anchor)
            out.append((x + x0 / k, yc - y1 / k, x + x1 / k, yc - y0 / k))
    return np.array(out, float).reshape(-1, 4)


def _pre_arrow(u, r0, e):
    """Convex polygons of the arrow of an arm (as _band and _head draw it)."""
    w = PRE_LW
    n = np.array([u[1], -u[0]])
    a, tip = u * r0, e - u * w * 1.2
    return [np.array([a + n * w / 2, tip + n * w / 2, tip - n * w / 2, a - n * w / 2]),
            np.array([tip + u * w * 1.3, tip + n * w * 1.2, tip - n * w * 1.2])]


def _pre_hits(rects, arrows, pad=0.0):
    """bool (A, B): does a rectangle of rects[a] (A, n, 4), grown by pad, overlap a polygon of arrows[b]? arrows:
    [(B, vertices, 2)] convex polygons."""
    r = rects + np.array([-pad, -pad, pad, pad])
    box = r[..., [0, 1, 2, 1, 2, 3, 0, 3]].reshape(*r.shape[:2], 4, 2)
    out = np.zeros((len(rects), len(arrows[0])), bool)
    for q in arrows:                                     # separating axes: x, y and the normals of the polygon
        e = np.roll(q, -1, 1) - q
        nr = np.stack([-e[..., 1], e[..., 0]], -1)
        pq = np.einsum("bvi,bei->bve", q, nr)
        pr = np.einsum("anci,bei->anbec", box, nr)
        apart = ((pr.max(-1) <= pq.min(1)) | (pq.max(1) <= pr.min(-1))).any(-1)
        lo, hi = q.min(1), q.max(1)
        x = r[:, :, None]
        apart |= (x[..., 2] <= lo[:, 0]) | (hi[:, 0] <= x[..., 0]) | (x[..., 3] <= lo[:, 1]) | (hi[:, 1] <= x[..., 1])
        out |= (~apart).any(1)
    return out


def _pre_overlap(a, b, pad=0.0):
    """bool (A, B): does a rectangle of a[i] (A, n, 4) overlap one of b[j] (B, m, 4)?"""
    a, b = a[:, :, None, None], b[None, None]
    return ((a[..., 0] < b[..., 2] + pad) & (b[..., 0] < a[..., 2] + pad)
            & (a[..., 1] < b[..., 3] + pad) & (b[..., 1] < a[..., 3] + pad)).any((1, 3))


def _pre_stack(cs):
    """(label rectangles (N, n, 4), arrow polygons [(N, vertices, 2)]) of candidates of one arm."""
    return np.array([c["ink"] for c in cs]), [np.array([c["arrow"][i] for c in cs]) for i in range(2)]


def _pre_clash(a, b, pad=0.0):
    """bool (A, B): do the candidates of two arms (_pre_stack) get in each other's way?"""
    (ia, qa), (ib, qb) = a, b
    return _pre_overlap(ia, ib, pad) | _pre_hits(ia, qb, pad / 2) | _pre_hits(ib, qa, pad / 2).T


def _pre_on_fixed(c, r0, pad=0.0):
    """Is the label of a candidate on its own arrow, on the stem or on the ring of radius r0?"""
    ink = c["ink"] + np.array([-pad, -pad, pad, pad])
    if r0 and (np.hypot(np.clip(0.0, ink[:, 0], ink[:, 2]), np.clip(0.0, ink[:, 1], ink[:, 3])) < r0 + PRE_LW / 2).any():
        return True
    w = PRE_LW / 2
    stem = np.array([[(-w, -PRE_STEM - r0), (w, -PRE_STEM - r0), (w, -r0), (-w, -r0)]])
    return bool(_pre_hits(c["ink"][None], [stem], pad).any()
                or _pre_hits(c["ink"][None], [q[None] for q in c["arrow"]], pad).any())


def _pre_fit(cands):
    """The cheapest candidate of each arm with none in the way of another, or None. cands: per arm, a list of dicts
    (cost, ink, arrow) sorted by cost, each one already clear of its own arrow, the stem and the ring."""
    pad = PRE_CLEAR * PRE_CAP
    if not all(cands):
        return None
    st = [_pre_stack(cs) for cs in cands]
    ok = {}
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            m = ~_pre_clash(st[i], st[j], pad)
            ok[i, j], ok[j, i] = m, m.T
    cost = [np.array([c["cost"] for c in cs]) for cs in cands]
    best = [np.inf, None]
    left = [20000]                                      # nodes of the search: enough for any real junction

    def search(chosen, alive, total):
        left[0] -= 1
        if len(chosen) == len(cands):
            if total < best[0]:
                best[:] = [total, dict(chosen)]
            return
        todo = [i for i in range(len(cands)) if i not in chosen]
        low = sum(cost[i][alive[i]].min() for i in todo)
        if total + low >= best[0] or left[0] < 0:
            return
        i = min(todo, key=lambda t: alive[t].sum())     # the most constrained arm first
        for a in np.flatnonzero(alive[i]):
            nxt = {j: alive[j] & ok[i, j][a] for j in todo if j != i}
            if all(v.any() for v in nxt.values()):
                chosen[i] = a
                search(chosen, {**alive, **nxt}, total + cost[i][a])
                del chosen[i]

    search({}, {i: np.ones(len(cs), bool) for i, cs in enumerate(cands)}, 0.0)
    return None if best[1] is None else [cands[i][best[1][i]] for i in range(len(cands))]


def _pre_spread(th, sep, stem=PRE_SEP_STEM):
    """The angles th (degrees, 0 = ahead, positive to the right) as they are drawn: at least sep apart from each other
    and stem from the stem, in the same left to right order, moved as little as possible (least sum of squares). An arm
    to one side does not end up on the other, unless the arms of one side do not fit in it."""
    order = np.argsort(th, kind="stable")
    t = np.array(th, float)[order]
    n = len(t)
    lo, hi = -180.0 + stem, 180.0 - stem
    off = np.arange(n) * min(sep, (hi - lo) / max(n - 1, 1))   # y = x - off only has to be non-decreasing
    for sides in (True, False):
        low = np.where(sides & (t > PRE_STRAIGHT), 0.0, lo)
        high = np.where(sides & (t < -PRE_STRAIGHT), 0.0, hi)
        low = np.maximum.accumulate(low - off)
        high = np.minimum.accumulate((high - off)[::-1])[::-1]
        if (low <= high + 1e-9).all():
            break
    blocks = []                                          # pool adjacent violators: [sum, count]
    for v in t - off:
        blocks.append([v, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] >= blocks[-1][0] / blocks[-1][1]:
            v2, c2 = blocks.pop()
            blocks[-1][0] += v2
            blocks[-1][1] += c2
    y = np.concatenate([np.full(c, v / c) for v, c in blocks]) if n else t
    x = np.clip(y, low, high) + off
    x = np.where(np.abs(x - t) < 1e-9, t, x)             # an arm that does not move keeps its exact angle
    out = np.empty(n)
    out[order] = x
    return list(out)


def preavis_layout(sp, f):
    """Arms of an advance sign: [dict(u=direction, e=end, bx=label box, place, rows, b=branch)]. The arms are drawn at
    their real angles, opened where they would merge with each other or with the stem (_pre_spread). Each label goes next
    to the end of its arm, to the side the arm points to. Where that makes labels overlap each other, an arrow, the stem
    or the ring, they move to another side of their arm's end, the arm growing if needed."""
    r0 = PRE_RR if sp.get("ring") else 0.0
    sep = PRE_SEP_RING if sp.get("ring") else PRE_SEP
    arms = []
    for b in sp["branches"]:
        code = is_code(b.get("ref"), sp["country"])
        rows = ([b["ref"]] if code else []) + [_written(n, sp["country"]) for n in b["names"]]
        tw = max((probe_len(r, f) for r in rows), default=0) / (PPM_DIR * SS) + (
            0.6 * PRE_CAP if code else 0)
        th_ = PRE_CAP + (len(rows) - 1) * PRE_CAP * 1.75 if rows else 0.0   # no rows: no destinations nor code
        arms.append(dict(b=b, rows=rows, tw=tw, th_=th_, code=code))

    def candidate(a, th, stretch, place, cost):
        u = np.array([np.sin(np.radians(th)), np.cos(np.radians(th))])
        e = u * (r0 + PRE_LB * stretch)
        bx = _pre_bbox(e, a["th_"], a["tw"], place)
        return dict(a, u=u, e=e, bx=bx, place=place, cost=cost, arrow=_pre_arrow(u, r0, e),
                    ink=_pre_ink(_pre_text(bx, place, a["rows"], a["code"], f), f, sp["country"]))

    def natural(th):
        x = np.sin(np.radians(th))
        return "r" if x > 0.35 else "l" if x < -0.35 else "a"

    real = [a["b"]["th"] for a in arms]
    plain = [candidate(a, th, 1.0, natural(th), 0.0) for a, th in zip(arms, _pre_spread(real, sep))]
    st = [_pre_stack([p]) for p in plain]
    if not any(_pre_on_fixed(p, r0) for p in plain) and not any(
            _pre_clash(st[i], st[j]).any() for i in range(len(st)) for j in range(i)):
        return plain

    for more in PRE_WIDER:
        angles = _pre_spread(real, sep + more)
        cands = []
        for a, th in zip(arms, angles):
            u = np.array([np.sin(np.radians(th)), np.cos(np.radians(th))])
            side = "r" if u[0] >= 0 else "l"
            other = "l" if side == "r" else "r"
            vert = "a" if u[1] >= 0 else "b"
            nat = "r" if u[0] > 0.35 else "l" if u[0] < -0.35 else vert
            places = {nat: 0.0}
            for pl, c in ((vert, 1.0), (side, 1.0), (side + "^", 1.3), (side + "v", 1.3), (other, 2.5),
                          (other + "^", 2.8), (other + "v", 2.8)):
                places.setdefault(pl, c)
            cs = []
            for stretch in (PRE_STRETCH if a["rows"] else (1.0,)):
                for pl, c in (places.items() if a["rows"] else [(nat, 0.0)]):
                    q = candidate(a, th, stretch, pl, c + 3.0 * (stretch - 1.0))
                    if not _pre_on_fixed(q, r0, PRE_CLEAR * PRE_CAP / 2):
                        cs.append(q)
            cands.append(sorted(cs, key=lambda q: q["cost"]))
        best = _pre_fit(cands)
        if best:
            return best
    print("WARNING direction signs: labels overlap on the advance sign to "
          + ", ".join(n for a in arms for n in a["b"]["names"]))
    return plain


def draw_preavis(A, key, sp):
    """Junction advance sign: diagram of the junction (or roundabout) seen from the road one arrives by, with arrows
    to each branch at its angle (preavis_layout) and, next to each one, its code and its destinations."""
    country = sp["country"]
    ds = countries.signs(country)["direction"]
    cap, lw = PRE_CAP, PRE_LW
    stem, Rr = PRE_STEM, PRE_RR
    k = PPM_DIR * SS
    f = sign_text.font(cap * k / 0.716, country)
    r0 = Rr if sp.get("ring") else 0.0
    items = preavis_layout(sp, f)
    boxes = [(-lw, -stem - r0, lw, 0.0)]
    for a in items:
        e = a["e"]
        boxes += [a["bx"], (e[0] - lw, e[1] - lw, e[0] + lw, e[1] + lw)]
    B = np.array(boxes)
    pad = 1.4 * cap
    x0, y0 = B[:, 0].min() - pad, B[:, 1].min() - pad
    x1, y1 = B[:, 2].max() + pad, B[:, 3].max() + pad
    if r0:                                       # every arm to one side or back: the ring would reach over the border
        R = r0 + lw / 2
        x0 = -R - pad if x0 > -R - 0.3 * cap else x0
        x1 = R + pad if x1 < R + 0.3 * cap else x1
        y1 = R + pad if y1 < R + 0.3 * cap else y1
    W, H = x1 - x0, y1 - y0
    im, d = _canvas(W * PPM_DIR, H * PPM_DIR)
    P = lambda q: ((q[0] - x0) * k, (y1 - q[1]) * k)            # m (y up) -> px
    if ds["border"] == "edge":
        d.rounded_rectangle([0, 0, W * k - 1, H * k - 1], radius=0.04 * k, fill=ds["fg"])
        m = 0.025 * k
        d.rounded_rectangle([m, m, W * k - 1 - m, H * k - 1 - m], radius=0.03 * k, fill=ds["bg"])
    else:
        d.rounded_rectangle([0, 0, W * k - 1, H * k - 1], radius=0.04 * k, fill=ds["bg"])
        m = 0.03 * k
        d.rounded_rectangle([m, m, W * k - 1 - m, H * k - 1 - m], radius=0.03 * k, outline=ds["fg"], width=int(0.015 * k))
    _band(d, [P((0, -stem - r0)), P((0, -r0))], lw * k, ds["fg"])
    if r0:
        R_ = r0 * k; c = P((0, 0))
        d.ellipse([c[0] - R_ - lw * k / 2, c[1] - R_ - lw * k / 2, c[0] + R_ + lw * k / 2, c[1] + R_ + lw * k / 2], fill=ds["fg"])
        d.ellipse([c[0] - R_ + lw * k / 2, c[1] - R_ + lw * k / 2, c[0] + R_ - lw * k / 2, c[1] + R_ - lw * k / 2], fill=ds["bg"])
    for a in items:
        u, e, b = a["u"], a["e"], a["b"]
        tip = e - u * lw * 1.2
        end, tg = _band(d, [P(u * r0), P(tip)], lw * k, ds["fg"])
        _head(d, np.asarray(end), np.asarray(tg), lw * k, ds["fg"], head=2.4, length=1.3)
        for r, x, yc, anchor, box in _pre_text(a["bx"], a["place"], a["rows"], a["code"], f):
            if box:
                _ref_box(d, P((x, 0))[0], P((0, yc))[1], r, b.get("cls"), cap * 0.9, k, country)
            else:
                d.text(P((x, yc)), r, font=f, fill=ds["fg"], anchor=anchor)
    A.add(key, _done(im), (W, H), f"pre_{key}")


def probe_len(text, font):
    return ImageDraw.Draw(Image.new("L", (8, 8))).textlength(text, font=font)


def draw_atlas(keys, maxh=None):
    """Atlas with the common signs and the pieces of each country asked for by the keys (town:es:Name,
    townend:it:Name, km:it:REF:N, km:es:REF:N:class, chev_l:ch, chev_l:es:1...)."""
    A = Atlas(maxh)
    draw_common(A)
    for name in sorted({k.split(":", 1)[1] for k in keys if k.startswith("chev_")}):
        draw_chevrons(A, name)
    for k in sorted(keys):
        kind = k.split(":")[0]
        if kind in ("town", "townend"):
            _, c, name = k.split(":", 2)
            draw_town(A, c, name, end=kind == "townend")
        elif kind == "pass":
            _, c, rest = k.split(":", 2)
            name, ele = rest.rsplit("|", 1)
            draw_pass(A, c, name, int(ele))
        elif kind == "km":
            _, c, ref, km, *cls = k.split(":")
            draw_km(A, c, ref, int(km), *cls)
        elif k in SPECS and SPECS[k][0] == "arrow":
            draw_arrow(A, k, SPECS[k][1])
        elif k in SPECS and SPECS[k][0] == "pre":
            draw_preavis(A, k, SPECS[k][1])
        elif kind == "radar":                       # speed camera ahead (S-991d with R-301), sign_radar.py
            import sign_radar
            sign_radar.draw_fixed(A, k.split(":", 1)[1])
        elif k == "radar_tramo":                    # average-speed section (S-991a)
            import sign_radar
            sign_radar.draw_section(A)
        elif kind == "dist":                        # complementary distance panel (S-810)
            import sign_radar
            sign_radar.draw_dist(A, k.split(":", 1)[1])
        elif kind == "adv":
            draw_advise(A, k.split(":", 1)[1])
        elif kind == "len":
            draw_length(A, k.split(":", 1)[1])
    return A.close()


if __name__ == "__main__":                      # sample of the signs of all the countries in out/signs_atlas.png
    import sys
    sys.argv += [] if "--map" in sys.argv else ["--map", "testbed"]
    import mapcfg as M
    keys = {"adv:30", "adv:40", "adv:60", "len:1,5 km", "len:3 km"}
    for c in countries.with_signs():
        keys |= {f"chev_l:{c}", f"chev_r:{c}", f"town:{c}:Villarejo del Monte", f"townend:{c}:Villarejo del Monte",
                 f"town:{c}:Villafría / Ibarrondo", f"townend:{c}:Villafría / Ibarrondo", f"pass:{c}:Puerto del Collado Alto|1773",
                 f"pass:{c}:Puerto de Peñarrubia / Harrigorriko mendatea|616"}
        if countries.signs(c)["km_post"]:
            keys |= {km_key(c, ref, km, cls) for km in (7, 123, 510) for ref, cls in
                     (("N-123", "primary"), ("M-501", "primary"), ("AV-P-703", "secondary"), ("D 45", "tertiary"))}
        for name in chevron_sizes(c):
            keys |= {f"chev_l:{name}", f"chev_r:{name}"}
        SPECS[f"arr:{c}:R"] = ("arrow", dict(country=c, side="R", ref="N-123", cls="primary",
                                             lines=[("Fuentesauce", 12000), ("Ciudad del Valle", 45000)]))
        SPECS[f"arr:{c}:L"] = ("arrow", dict(country=c, side="L", ref="Belvedere", lines=[("Poggiorosso", 3000)]))
        SPECS[f"pre:{c}:t"] = ("pre", dict(country=c, branches=[
            dict(th=-90, ref="M-456", cls="secondary", names=["Navalosa del Campo"]),
            dict(th=0, ref="M-123", cls="primary", names=["Los Pinares", "Ciudad del Valle"]),
            dict(th=80, ref="", names=["Santa María del Arroyo"])]))
        SPECS[f"pre:{c}:r"] = ("pre", dict(country=c, ring=True, branches=[
            dict(th=-100, ref="SP25", cls="primary", names=["La Fonte"]),
            dict(th=10, ref="SP30b", cls="secondary", names=["Poggiorosso", "Porto Chiaro"]),
            dict(th=110, ref="", names=["Marina di Valle"])]))
        keys |= {f"arr:{c}:R", f"arr:{c}:L", f"pre:{c}:t", f"pre:{c}:r"}
    A = draw_atlas(keys)
    bb = A.img.getbbox()
    bg = Image.new("RGBA", A.img.size, (120, 140, 120, 255)); bg.alpha_composite(A.img)
    out = M.OUT / "signs_atlas.png"
    bg.crop((0, 0, bb[2], A.used_h)).convert("RGB").save(out)
    print(out)
