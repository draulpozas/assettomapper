"""Draws the designs of countries/ ("designs" of the signs of a country, countries/README.md) as pictures for the atlas.

A design comes from countries.signs(country)["designs"] with everything solved: its base, its figures and its colours. Here
nothing knows what sign it is, nor of which country: only plates, figures, lines of text and pictures, in metres from the top
left corner. It is drawn at SS times its size and reduced (smooth edges).
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageChops, ImageDraw

import sign_shapes
import sign_text

SS = 2                                  # drawing supersampling
CAP = 0.716                             # height of the capitals of the font, in em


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
    f = sign_text.font(cap / CAP, country)
    while wmax and text_width(text, f) > wmax and f.size > 8:
        f = sign_text.font(f.size * 0.95, country)
    d.text((x, base - (cap - CAP * f.size) / 2), text, font=f, fill=col, anchor="ms")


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


def draw(design, country, values=None, road=None, width=None):
    """The picture of a design. values: what is written in place of each {name}; road: (background, letters) of the code of
    the road, for road.bg and road.fg; width: m of a narrower plate, the same design cut on the right."""
    values = values or {}
    w_m, h_m = design["size"]
    px = design["px"]
    k = px * SS / w_m
    W = int(round(px * SS * (width or w_m) / w_m))
    im, d = canvas(W / SS, int(px * SS * h_m / w_m + 1e-6) / SS)
    H = im.height
    ink = lambda c: road[("road.bg", "road.fg").index(c)] if isinstance(c, str) else c
    X, Y = (lambda x: min(x * k, W - 1)), (lambda y: min(y * k, H - 1))
    for e in design["draw"]:
        if e["only"] and not values["ref"].startswith(e["only"]):
            continue
        fill = e["fill"] and ink(e["fill"])
        edge = dict(outline=ink(e["outline"]["color"]), width=max(1, int(e["outline"]["width"] * k))) if e["outline"] else {}
        if e["text"] is not None:
            text = e["text"]
            for name, v in values.items():
                text = text.replace(f"{{{name}}}", str(v))
            if e["box"]:
                _stretched(im, [v * k for v in e["box"]], text, fill, country)
            else:
                line(d, e["at"][0] * k, e["at"][1] * k, text, e["cap"] * k, e["max"] and e["max"] * k, fill, country)
        elif e["image"]:
            x0, y0, x1, y1 = (v * k for v in e["box"])
            pic = Image.open(e["image"]).convert("RGBA")
            f = min((x1 - x0) / pic.width, (y1 - y0) / pic.height)
            pic = pic.resize((max(1, int(pic.width * f + 0.5)), max(1, int(pic.height * f + 0.5))), Image.LANCZOS)
            im.alpha_composite(pic, (int((x0 + x1 - pic.width) / 2 + 0.5), int((y0 + y1 - pic.height) / 2 + 0.5)))
        elif e["circle"]:
            x, y, r = e["circle"]
            d.ellipse([(x - r) * k, (y - r) * k, X(x + r), Y(y + r)], fill=fill, **edge)
        elif e["arc"]:
            for q in sign_shapes.arc(*(v * k for v in e["arc"][:3]), *e["arc"][3:], e["width"] * k):
                d.polygon(q, fill=fill)
        elif e["polygon"]:
            q = sign_shapes.rounded(e["polygon"], e["radius"]) if e["radius"] else e["polygon"]
            d.polygon([(X(x), Y(y)) for x, y in q], fill=fill)
        elif e["shape"]:
            polys = [np.array(q) * e["scale"] + (e["at"] or (0, 0)) for q in e["shape"]]
            if e["mirror"]:
                polys = [np.column_stack([w_m - q[:, 0], q[:, 1]]) for q in polys]
            step, left = e["every"], min(q[:, 0].min() for q in polys)
            for n in range(int(np.ceil((W / k - left) / step - 1e-6)) if step else 1):
                _polygons(im, d, [(q + (n * (step or 0), 0)) * k for q in polys], fill)
        else:                                          # a rectangle, or the whole plate
            x0, y0, x1, y1 = e["rect"] or (0, 0, w_m, h_m)
            d.rounded_rectangle([x0 * k, y0 * k, X(x1), Y(y1)], radius=e["radius"] * k, fill=fill, **edge)
    if design["radius"]:                               # nothing sticks out of the rounded corners of the plate
        plate = Image.new("L", im.size, 0)
        ImageDraw.Draw(plate).rounded_rectangle([0, 0, W - 1, H - 1], radius=design["radius"] * k, fill=255)
        im.putalpha(ImageChops.multiply(im.getchannel("A"), plate))
    return reduced(im.transpose(Image.FLIP_LEFT_RIGHT) if design["mirrored"] else im)
