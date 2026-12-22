"""Draws the designs of countries/ ("designs" of the signs of a country, countries/README.md) as pictures for the atlas.

A design comes from countries.signs(country)["designs"] with everything solved: its base, its figures and its colours. Here
nothing knows what sign it is, nor of which country: only plates, figures, lines of text and pictures, in metres from the top
left corner. It is drawn at SS times its size and reduced (smooth edges).

The plate of a design has a fixed size, or stretches to its content: texts, figures and other designs in rows and columns
(_piece), and the diagram of a junction (sign_junction.py).
"""
from __future__ import annotations

from typing import NamedTuple

import numpy as np
from PIL import Image, ImageChops, ImageDraw

import sign_junction
import sign_shapes
import sign_text

SS = 2                                  # drawing supersampling
PPM = 300                               # px per metre of the plates that stretch
SMALLEST = 0.2                          # times their size: the smallest letters of a content that has to fit in a box


def canvas(w, h):
    """(image, its ImageDraw) of w x h px of the atlas, at SS times that size."""
    im = Image.new("RGBA", (int(w * SS), int(h * SS)), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def reduced(im):
    return im.resize((im.width // SS, im.height // SS), Image.LANCZOS)


def text_width(text, font):
    return ImageDraw.Draw(Image.new("L", (8, 8))).textlength(text, font=font)


def line(d, x, base, text, cap, wmax, col, country):
    """A line of text centred on x, with its baseline at base and capitals of height cap (px), narrowed to wmax."""
    em = sign_text.cap(country)
    f = sign_text.font(cap / em, country)
    while wmax and text_width(text, f) > wmax and f.size > 8:
        f = sign_text.font(f.size * 0.95, country)
    d.text((x, base - (cap - em * f.size) / 2), text, font=f, fill=col, anchor="ms")


def _stretched(im, box, text, col, country):
    """Letters stretched to fill a box, like the narrow ones of a STOP."""
    w, h = int(box[2] - box[0]), int(box[3] - box[1])
    f = sign_text.font(1.8 * h, country)
    t = Image.new("L", (int(text_width(text, f)) + 40, 3 * h), 0)
    ImageDraw.Draw(t).text((10, 10), text, font=f, fill=255)
    t = t.crop(t.getbbox()).resize((w, h), Image.LANCZOS)
    im.paste(Image.new("RGBA", t.size, col), (int(box[0]), int(box[1])), t)


def _polygons(im, d, polys, col):
    """Fills polygons; where they overlap, a hole (even-odd rule), like those of an SVG path."""
    polys = [[tuple(p) for p in q] for q in polys if len(q) > 2]
    if len(polys) == 1:
        d.polygon(polys[0], fill=col)
        return
    acc = Image.new("1", im.size, 0)
    for q in polys:
        m = Image.new("1", im.size, 0)
        ImageDraw.Draw(m).polygon(q, fill=1)
        acc = ImageChops.logical_xor(acc, m)
    im.paste(Image.new("RGBA", im.size, col), mask=acc.convert("L"))


# ------------------------------------------------------------------------------ content: pieces in rows and columns
class _Env(NamedTuple):
    """What a design is drawn with. values: {name: text, or list of lines}; road: (background, letters) of the code of the road;
    arms: those of an advance sign, [dict(th, values, road)]; k: px per metre; s: times the size of the letters of a content."""
    values: dict
    country: str
    road: tuple | None
    arms: list
    k: float
    s: float = 1.0
    fit: float = 1.0


class Piece:
    """A piece of content of w x h m. items: [(what, kind, x, y, data)], what is painted, from its top left corner; what: the
    part of a junction it belongs to ("stem", "ring", ("arm", n), ("label", n)) or None. first, last: from its top to the
    middle of its first line, and from that of the last one to its bottom."""

    def __init__(self, w, h, items, first=None, last=None):
        self.w, self.h, self.items = w, h, items
        self.first = h / 2 if first is None else first
        self.last = h / 2 if last is None else last

    def moved(self, x, y, what=None):
        return [(w or what, kind, x + a, y + b, data) for w, kind, a, b, data in self.items]


class Label(Piece):
    """Piece with ink: the rectangles that it really covers, one per line."""

    def __init__(self, p, k):
        super().__init__(p.w, p.h, p.items, p.first, p.last)
        self.ink = []
        for _, kind, x, y, data in p.items:
            if kind == "text":
                text, f, anchor, _ = data
                x0, y0, x1, y1 = (v / k for v in f.getbbox(text, anchor=anchor))
            else:
                x0, y0, x1, y1 = 0.0, 0.0, *data[:2]
            self.ink.append((x + x0, y + y0, x + x1, y + y1))


def _lines(text, values):
    """The lines of a text with its values in place of the {names}. One value may be a list: a line for each."""
    many = next((v for name, v in values.items() if isinstance(v, (list, tuple)) and f"{{{name}}}" in text), None)
    out = []
    for n in range(1 if many is None else len(many)):
        t = text
        for name, v in values.items():
            t = t.replace(f"{{{name}}}", str(v[n] if v is many else v))
        out.append(t)
    return out


def _empty(text, values):
    """Has a text places for values, and nothing to write in them?"""
    names = [v for name, v in values.items() if f"{{{name}}}" in text]
    return bool(names) and not any(names)


def _ink(c, env):
    return env.road[("road.bg", "road.fg").index(c)] if isinstance(c, str) else c


def _piece(node, env, align=None):
    """The Piece of a node of content, or None if it has nothing to write. align: that of an advance sign, for its label."""
    p = _natural(node, env, align)
    if p and node["height"]:                               # it takes that much of its row or column, and sticks out evenly
        p = Piece(p.w, node["height"], p.moved(0.0, (node["height"] - p.h) / 2))
    return p


def _natural(node, env, align):
    """The Piece of a node, as high as it is."""
    kind, v = node["kind"], node[node["kind"]]
    align = align or node["align"]
    if kind == "text":
        if _empty(v, env.values):
            return None
        lines, cap, pitch = _lines(v, env.values), node["cap"] * env.s, node["pitch"] or 1.8 * node["cap"]
        f = sign_text.font(cap * env.k / sign_text.cap(env.country), env.country)
        w = max(text_width(t, f) for t in lines) / env.k
        at, anchor = {"left": (0.0, "lm"), "right": (w, "rm")}.get(align, (w / 2, "mm"))
        return Piece(w, cap + (len(lines) - 1) * pitch,
                     [(None, "text", at, cap / 2 + n * pitch, (t, f, anchor, _ink(node["fill"], env))) for n, t in enumerate(lines)],
                     cap / 2, cap / 2)
    if kind == "shape":
        polys = [np.array(q) * node["scale"] for q in v]
        lo, hi = (f([f(q, axis=0) for q in polys], axis=0) for f in (np.min, np.max))
        return Piece(*(hi - lo), [(None, "shape", 0.0, 0.0, (*(hi - lo), [q - lo for q in polys], _ink(node["fill"], env)))])
    if kind == "image":
        return Piece(*node["size"], [(None, "image", 0.0, 0.0, (*node["size"], v))])
    if kind == "rect":
        return Piece(*v, [(None, "rect", 0.0, 0.0, (*v, node["radius"], _ink(node["fill"], env)))])
    if kind == "design":
        laid = _laid(v, env)
        return laid and Piece(*laid[:2], [(None, "design", 0.0, 0.0, (*laid[:2], v, laid[2], env))])
    if kind == "junction":
        return _diagram(node, env)
    # a row or a column. A rectangle can depend on the size of the others
    got = [n if n["kind"] == "rect" else _piece(n, env, align if kind == "column" else None) for n in v]
    some = [p for p in got if isinstance(p, Piece)]
    if not some:
        return None
    wide, high = max(p.w for p in some), max(p.h for p in some)
    got = [_piece(sign_shapes.at(p, wide, high), env) if isinstance(p, dict) else p for p in got if p]
    x = y = 0.0
    items, w, h = [], max(p.w for p in got), max(p.h for p in got)
    for n, p in enumerate(got):
        if kind == "row":
            x += node["gap"] if n else 0.0
            items += p.moved(x, {"top": 0.0, "bottom": h - p.h}.get(align, (h - p.h) / 2))
            x += p.w
        else:
            if n:
                y += node["pitch"] - got[n - 1].last - p.first if node["pitch"] else node["gap"]
            items += p.moved({"left": 0.0, "right": w - p.w}.get(align, (w - p.w) / 2), y)
            y += p.h
    return Piece(x, h, items) if kind == "row" else Piece(w, y, items, got[0].first, got[-1].last)


def _diagram(node, env):
    """The Piece of a junction seen from the road one arrives by: the stem, the ring if it is a roundabout, and an arrow to each
    arm with its label."""
    dg = dict(node["junction"])
    if not env.values.get("ring"):
        dg["ring"] = 0.0
    lw, r0, col = dg["width"], dg["ring"], _ink(node["fill"], env)
    nothing, arms = Piece(0.0, 0.0, []), []
    for a in env.arms:
        mine = env._replace(values=a["values"], road=a["road"])
        arms.append(dict(th=a["th"], label={side: Label(_piece(node["label"], mine, side) or nothing, env.k)
                                            for side in ("left", "center", "right")}))
    got, fits = sign_junction.layout(arms, dg)
    if not fits:
        print("WARNING direction signs: labels overlap on the advance sign to " + ", ".join(str(n) for a in env.arms for n in a["values"]["names"]))
    R = r0 + lw / 2 if r0 else 0.0
    boxes = [(-lw, -dg["stem"] - r0, lw, 0.0), (-R, -R, R, R)]
    for a in got:
        boxes += [a["bx"], (*(a["e"] - lw), *(a["e"] + lw))]
    B = np.array(boxes)
    x0, y0, x1, y1 = *B[:, :2].min(0), *B[:, 2:].max(0)
    down = lambda q: [(x - x0, y1 - y) for x, y in q]                        # y up, from where the arms meet -> the piece
    items = [("stem", "shape", 0.0, 0.0, (0, 0, [down([(-lw / 2, -dg["stem"] - r0), (lw / 2, -dg["stem"] - r0), (lw / 2, -r0), (-lw / 2, -r0)])], col))]
    if r0:
        items.append(("ring", "ring", -x0, y1, (r0, lw, col)))
    for n, a in enumerate(got):
        u, tip = a["u"], a["e"] - a["u"] * lw * 1.2
        side = np.array([u[1], -u[0]]) * lw / 2
        items.append((("arm", n), "shape", 0.0, 0.0, (0, 0, [down([u * r0 + side, tip + side, tip - side, u * r0 - side])], col)))
        items.append((("arm", n), "shape", 0.0, 0.0, (0, 0, [down(sign_shapes.head(tip, u, lw, 2.4, 1.3))], col)))
        items += a["label"].moved(a["bx"][0] - x0, y1 - a["bx"][3], ("label", n))
    return Piece(x1 - x0, y1 - y0, items)


def _laid(design, env):
    """(width, height, (x, y, Piece) of its content or None) of a design, m; None if its content has nothing to write."""
    if design["size"]:
        return (*design["size"], None)
    p = _piece(design["content"], env)
    if p is None:
        return None
    left, top, right, bottom = design["pad"]
    h = p.h + top + bottom
    left, right = (sign_shapes.at(v, 0.0, h) for v in ((right, left) if design["mirrored"] else (left, right)))
    w, h = float(max(p.w + left + right, h * design["ratio"])), float(h)
    return w, h, (left + (w - left - right - p.w) / 2, top, p)


def _sized(design, w, h):
    """The figures of a design for a plate of w x h m."""
    for e in design["draw"]:
        yield {k: _resolved(v, w, h) if k == "content" and v and e["box"] else v if k in ("content", "shape") else sign_shapes.at(v, w, h)
               for k, v in e.items()}


def _resolved(node, w, h):
    """A content that goes in a box, for its plate of w x h m. In a rectangle, w and h are those of its row or column."""
    return {k: [_resolved(n, w, h) for n in v] if k in ("row", "column") and v else v if k in ("rect", "shape", "design")
            else sign_shapes.at(v, w, h) for k, v in node.items()}


def _fitted(e, env):
    """The Piece of a content that goes in a box, with its letters as small as it needs, and their scale."""
    x0, y0, x1, y1 = e["box"]
    s = 1.0
    while True:
        p = _piece(e["content"], env._replace(s=min(s, env.fit)))
        if p is None or (p.w <= x1 - x0 and p.h <= y1 - y0) or s < SMALLEST:
            return p, s
        s *= 0.94


def fit(design, country, values, size, ppm):
    """Scale of the smallest letters of the contents that go in a box, so that several plates can have the same."""
    env = _Env(values, country, None, [], ppm * SS)
    return min((_fitted(e, env)[1] for e in _sized(design, *size) if e["content"] and e["box"]), default=1.0)


def paint(im, items, k, x=0.0, y=0.0):
    """Paints the items of a Piece on a picture of k px per metre, moved by (x, y) m."""
    d = ImageDraw.Draw(im)
    for _, kind, a, b, data in items:
        X, Y = (x + a) * k, (y + b) * k
        if kind == "text":
            text, f, anchor, col = data
            d.text((X, Y), text, font=f, fill=col, anchor=anchor)
        elif kind == "ring":
            r, w, col = (v * k if n < 2 else v for n, v in enumerate(data))
            d.ellipse([X - r - w / 2, Y - r - w / 2, X + r + w / 2, Y + r + w / 2], outline=col, width=int(w + 0.5))
        elif kind == "shape":
            _polygons(im, d, [np.array(q) * k + (X, Y) for q in data[2]], data[3])
        elif kind == "rect":
            w, h, radius, col = data
            d.rounded_rectangle([X, Y, X + w * k, Y + h * k], radius=radius * k, fill=col)
        elif kind == "image":
            _image(im, data[2], [X, Y, X + data[0] * k, Y + data[1] * k])
        else:                                              # another design
            w, h, design, laid, env = data
            im.alpha_composite(_picture(design, env, w, h, laid), (int(X + 0.5), int(Y + 0.5)))


# ------------------------------------------------------------------------------ plates
def _image(im, file, box):
    """A picture as large as it fits in a box, in its middle."""
    x0, y0, x1, y1 = box
    pic = Image.open(file).convert("RGBA")
    f = min((x1 - x0) / pic.width, (y1 - y0) / pic.height)
    pic = pic.resize((max(1, int(pic.width * f + 0.5)), max(1, int(pic.height * f + 0.5))), Image.LANCZOS)
    im.alpha_composite(pic, (int((x0 + x1 - pic.width) / 2 + 0.5), int((y0 + y1 - pic.height) / 2 + 0.5)))


def _picture(design, env, w_m, h_m, laid=None, W=None, H=None):
    """The picture of a design, w_m x h_m m, not yet reduced. laid: where its content goes (_laid); W, H: px, if they are not
    those of the plate."""
    k = env.k
    im, d = canvas((W or w_m * k + 1e-6) / SS, (H or h_m * k + 1e-6) / SS)
    W, H = im.size
    X, Y = (lambda x: min(x * k, W - 1)), (lambda y: min(y * k, H - 1))
    ink = lambda c: _ink(c, env)
    for e in _sized(design, w_m, h_m):
        if e["only"] and not env.values["ref"].startswith(e["only"]):
            continue
        fill = e["fill"] and ink(e["fill"])
        edge = dict(outline=ink(e["outline"]["color"]), width=max(1, int(e["outline"]["width"] * k))) if e["outline"] else {}
        if e["content"]:
            if e["box"]:
                x0, y0, x1, y1 = e["box"]
                p, _ = _fitted(e, env)
                x, y = p and ({"left": x0, "right": x1 - p.w}.get(e["align"], (x0 + x1 - p.w) / 2), (y0 + y1 - p.h) / 2) or (0, 0)
            else:
                x, y, p = laid
            if p:
                im = im.transpose(Image.FLIP_LEFT_RIGHT) if design["mirrored"] and not e["box"] else im
                paint(im, p.items, k, x, y)
                im = im.transpose(Image.FLIP_LEFT_RIGHT) if design["mirrored"] and not e["box"] else im
                d = ImageDraw.Draw(im)
        elif e["text"] is not None:
            if _empty(e["text"], env.values):
                continue
            text = " ".join(_lines(e["text"], env.values))
            if e["box"]:
                _stretched(im, [v * k for v in e["box"]], text, fill, env.country)
            else:
                line(d, e["at"][0] * k, e["at"][1] * k, text, e["cap"] * k, e["max"] and e["max"] * k, fill, env.country)
        elif e["image"]:
            name = str(e["image"])
            _image(im, env.values[name[1:-1]] if name[0] == "{" else name, [v * k for v in e["box"]])
        elif e["circle"]:
            x, y, r = e["circle"]
            d.ellipse([(x - r) * k, (y - r) * k, X(x + r), Y(y + r)], fill=fill, **edge)
        elif e["arc"]:
            for q in sign_shapes.arc(*(v * k for v in e["arc"][:3]), *e["arc"][3:], e["width"] * k):
                d.polygon(q, fill=fill)
        elif e["line"]:
            d.line([(x * k, y * k) for x, y in e["line"]], fill=fill, width=int(e["width"] * k))
        elif e["polygon"]:
            q = sign_shapes.inset(e["polygon"], e["inset"]) if e["inset"] else e["polygon"]
            q = [(X(x), Y(y)) for x, y in (sign_shapes.rounded(q, e["radius"]) if e["radius"] else q)]
            if fill:
                d.polygon(q, fill=fill)
            if edge:
                d.line(q + q[:1], fill=edge["outline"], width=edge["width"], joint="curve")
        elif e["shape"]:
            polys = [np.array(q) * e["scale"] + (e["at"] or (0, 0)) for q in e["shape"]]
            if e["mirror"]:
                polys = [np.column_stack([w_m - q[:, 0], q[:, 1]]) for q in polys]
            step, left = e["every"], min(q[:, 0].min() for q in polys)
            for n in range(int(np.ceil((W / k - left) / step - 1e-6)) if step else 1):
                _polygons(im, d, [(q + (n * (step or 0), 0)) * k for q in polys], fill)
        else:                                          # a rectangle, or the whole plate
            x0, y0, x1, y1 = e["rect"] or (0, 0, w_m, h_m)
            d.rounded_rectangle([x0 * k, y0 * k, X(x1), Y(y1)], radius=max(e["radius"], 0) * k, fill=fill, **edge)
    if design["radius"]:                               # nothing sticks out of the rounded corners of the plate
        plate = Image.new("L", im.size, 0)
        ImageDraw.Draw(plate).rounded_rectangle([0, 0, W - 1, H - 1], radius=design["radius"] * k, fill=255)
        im.putalpha(ImageChops.multiply(im.getchannel("A"), plate))
    return im.transpose(Image.FLIP_LEFT_RIGHT) if design["mirrored"] else im


def laid(design, country, values=None, road=None, arms=()):
    """(width, height, (x, y, Piece)) of a design that stretches, m: its plate, and where its content goes."""
    return _laid(design, _Env(values or {}, country, road, list(arms), PPM * SS))


def draw(design, country, values=None, road=None, width=None, arms=(), size=None, ppm=None, fit=1.0):
    """(picture, (width, height) in m) of a design. values: what is written in place of each {name}, a text or a list of lines;
    road: (background, letters) of the code of the road, for road.bg and road.fg; width: m of a narrower plate, the same
    design cut on the right; arms: those of an advance sign, [dict(th=degrees, values, road)]; size, ppm: another size in m
    for a plate that adapts to it, and its px per metre; fit: at most this scale for the letters that go in a box."""
    env = _Env(values or {}, country, road, list(arms), PPM * SS, fit=fit)
    if not design["size"]:
        w, h, laid = _laid(design, env)
        return reduced(_picture(design, env, w, h, laid)), (w, h)
    if size:
        env = env._replace(k=ppm * SS)
        return reduced(_picture(design, env, *size, W=int(size[0] * ppm) * SS, H=int(size[1] * ppm) * SS)), tuple(size)
    w, h = design["size"]
    px = design["px"]
    im = _picture(design, env._replace(k=px * SS / w), w, h, None, int(round(px * SS * (width or w) / w)), int(px * SS * h / w + 1e-6))
    return reduced(im), (width or w, h)
