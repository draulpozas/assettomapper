"""Signs of the atlas (PIL): their keys, what is written on each one and the atlas itself.

What a sign looks like comes from countries.signs(country), that is, from countries/: all of them are designs, drawn by
sign_design.py. This module never asks which country it is. The country of each point: signs.style_at.

Each sign is drawn at twice the resolution and reduced (smooth edges). Each atlas cell keeps its real size in metres and its
back (the plate's silhouette in sheet-metal grey).
"""
from __future__ import annotations

import hashlib

import numpy as np
from PIL import Image

import countries
import sign_design
import sign_text
from sign_design import text_width as probe_len

AW = 4096                               # atlas width (the height grows by powers of 2)...
ATLAS_MAXH = 8192                       # ...up to this (SIGN_ATLAS_MAXH in the config); if it does not fit, the large
ATLAS_HARD = 16384                      # pieces are reduced. DirectX 11 limit: any higher and AC does not load the texture
BACK = (150, 152, 150, 255)             # sheet-metal grey

SPECS = {}                              # {key: (kind, what goes on it)} of the direction signs (filled in by direction_signs.py)


# ------------------------------------------------------------------------------ atlas
class Atlas:
    """Cells with their uv, their real size (m) and their back. img is closed with close(). Two keys with the same picture (the
    signs that two countries share) have one place.

    add() only stores the pieces; close() packs them (from the tallest to the shortest, in rows of AW px) into a
    power-of-2 height of at most maxh px (DirectX 11 does not load textures over 16384 px per side: AC left the
    plates without texture). If they do not fit, the large pieces (longest side > BIG px: advance signs, arrows, town
    and pass signs) are all reduced equally, in steps of 0.85, until they fit; the small ones (normal
    signs, posts, backs) stay as they are. The size in m of each cell does not change."""

    BIG = 256                              # px: pieces that may be reduced
    MIN_SCALE = 0.2

    def __init__(self, maxh=None):
        self.items = []                    # (cell key, img) of the different pictures
        self.first = {}                    # {picture: the first key with it}
        self.same = {}                     # {key: the one whose place it uses}
        self.cells, self.size, self.back = {}, {}, {}
        self.maxh = min(int(maxh or ATLAS_MAXH), ATLAS_HARD)
        self.H = None
        self.scale = 1.0
        self.used_h = 0                    # height taken by the pieces (without the post cell)

    def add(self, key, img, size_m, back=None):
        """img (RGBA, already at its final resolution), size_m = (width, height) in m, back = key of the back silhouette
        (the first cell with that key creates it, in grey, from its alpha); without it, one for each different silhouette."""
        if key not in self.size:
            self.same[key] = self.first.setdefault((img.size, img.tobytes()), key)
            if self.same[key] == key:
                self.items.append((key, img))
        self.size[key] = size_m
        back = back or "plate:" + hashlib.sha256(repr(img.size).encode() + img.getchannel("A").tobytes()).hexdigest()[:12]
        bk = "back:" + back
        if not any(k == bk for k, _ in self.items):
            a = img.getchannel("A")
            s = min(1.0, 160 / max(img.size))
            a = a.resize((max(8, int(img.width * s)), max(8, int(img.height * s))), Image.LANCZOS)
            a = a.transpose(Image.FLIP_LEFT_RIGHT)            # seen from behind
            bimg = Image.new("RGBA", a.size, BACK); bimg.putalpha(a)
            self.items.append((bk, bimg))
        self.back[key] = bk

    def pictures(self):
        """{key: its picture before the packing: full size, wherever it is in the atlas}, also of the backs."""
        got = dict(self.items)
        return got | {key: got[k] for key, k in self.same.items()}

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
        cells |= {key: cells[k] for key, k in self.same.items()}
        self.cells = cells
        return self

    def uv(self, key):
        x0, y0, x1, y1 = self.cells[key]
        return np.array([x0 / AW, y0 / self.H, x1 / AW, y1 / self.H], float)


# ------------------------------------------------------------------------------ keys and designs
def key(kind, country, *rest):
    """Key of a sign in the atlas and in out/signs.json: its kind, the country of the point and what is written on it."""
    return ":".join(map(str, (kind, country, *rest)))


def split(k):
    """(kind, country, rest) of a key; rest = "" if it has none."""
    kind, country, rest = (k.split(":", 2) + ["", ""])[:3]
    return kind, country, rest


def _towns(names, country):
    """Names of towns as the direction signs of the country write them (the keys and SPECS keep the original ones)."""
    return [n.upper() for n in names] if countries.signs(country)["direction"]["upper"] else list(names)


def _direction(kind, sp):
    """The same as design() of a direction sign: its two kinds are "arrow" and "pre" (an advance sign)."""
    c = sp["country"]
    code = lambda b: b["ref"] if is_code(b.get("ref"), c) else ""
    road = lambda b: code(b) and road_colours(c, b["ref"], b.get("cls")) or None
    d = countries.signs(c)["designs"].get("advance" if kind == "pre" else f"arrow_{sp['side'].lower()}")
    if kind == "arrow":
        return d and dict(design=d, road=road(sp), values=dict(
            ref=code(sp), names=_towns([n for n, _ in sp["lines"]], c), distances=[sign_text.distance_text(m, c) for _, m in sp["lines"]]))
    return d and dict(design=d, values=dict(ring=bool(sp.get("ring"))), arms=[
        dict(th=b["th"], road=road(b), values=dict(ref=code(b), names=_towns(b["names"], c))) for b in sp["branches"]])


def _wrap2(name, n):
    """Name of more than n letters in two lines, cut at the space nearest to the middle."""
    if not n or len(name) <= n or " " not in name:
        return [name]
    cuts = [i for i, c in enumerate(name) if c == " "]
    i = min(cuts, key=lambda c: abs(c - len(name) / 2))
    return [name[:i], name[i + 1:]]


def _named(name, wrap=0):
    """What is written of a name: "A / B" goes in two lines, and so does one of more than wrap letters."""
    two = name.split(" / ")
    return dict(name=two if len(two) > 1 else _wrap2(name, wrap), first=two[0], others=two[1:])


def design(k):
    """What sign_design.draw() needs to draw the sign of a key: dict(design, values, road, ...), or None if the country does not
    have that sign."""
    kind, country, rest = split(k)
    if k in SPECS:
        return _direction(*SPECS[k])
    if not country:
        return None
    sg = countries.signs(country)
    if kind in ("town", "townend"):                     # the key keeps the original name
        d = sg["designs"].get(kind)
        return d and dict(design=d, values=_named(rest.upper() if sg["town"]["upper"] else rest))
    if kind == "pass":
        d, (name, ele) = sg["designs"].get("pass"), rest.rsplit("|", 1)
        return d and dict(design=d, values=_named(name, sg["pass"]["wrap"]) | dict(altitude=sign_text.altitude_text(int(ele), country)))
    if kind == "km":
        ref, km, *cls = rest.split(":")
        d = sg["designs"][km_kind(country, int(km))]
        return dict(design=d, values=dict(ref=ref, km=km), road=road_colours(country, ref, *cls))
    if kind in ("chev_l", "chev_r"):                    # the panel to the right, and its mirror
        cs = sg["chevron"]
        d = cs and sg["designs"][cs["kind"]]
        if not d:
            return None
        w, h = chevron_sizes(country)[f"{country}:{rest}" if rest else country]
        return dict(design=dict(d, mirrored=d["mirrored"] != (kind == "chev_l")), size=(w, h),
                    width=w * d["size"][0] / (cs["size"] or d["size"])[0])
    d = sg["designs"].get(kind) if kind in countries.FIXED else None
    return d and dict(design=d, values=dict.fromkeys(countries.FIXED[kind], rest))


def lift(k):
    """m from the carriageway to the bottom edge of the plate of a sign; 0 or less: on the ground, without post."""
    return countries.lift(design(k)["design"])


def picture(k):
    """(picture, (width, height) in m) of the sign of a key."""
    d = dict(design(k))
    size = d.pop("size", None)                          # a curve panel of another size than its drawing
    im, own = sign_design.draw(d.pop("design"), SPECS[k][1]["country"] if k in SPECS else split(k)[1], **d)
    return im, size or own


def size(k):
    """(width, height) in m of the plate of a key, without drawing it."""
    d = design(k)
    return d.get("size") or sign_design.laid(d["design"], SPECS[k][1]["country"] if k in SPECS else split(k)[1],
                                             d.get("values"), d.get("road"), d.get("arms", ()))[:2]


def _back(k):
    """The signs of a kind that stretch share a back in the atlas: they are nearly the same shape."""
    if k in SPECS:
        return f"arrow_{SPECS[k][1]['side']}" if SPECS[k][0] == "arrow" else None
    kind, country, _ = split(k)
    return {"town": "town_", "townend": "town_", "pass": "pass_"}[kind] + country if kind in ("town", "townend", "pass") else None


def chevron_sizes(country):
    """{end of the key: (width, height) in m} of the curve panels of a country, from the normal one to the narrowest; empty if
    it has none."""
    sg = countries.signs(country)
    cs = sg["chevron"]
    if not cs:
        return {}
    w, h = cs["size"] or sg["designs"][cs["kind"]]["size"]
    return {country: (w, h)} | {f"{country}:{n + 1}": (x, h) for n, x in enumerate(cs["narrow"] or ())}


def km_kind(country, km):
    """The design that stands at a km: the first of km_post.every that fits it, or the usual one."""
    kp = countries.signs(country)["km_post"]
    return next((e["kind"] for e in kp["every"] or () if km % e["km"] == 0), kp["kind"])


def km_key(country, ref, km, cls):
    """Key of the kilometre post of a road; with the class of the road (None: not known) where the colour may depend on it."""
    road = countries.signs(country)["designs"][km_kind(country, km)]["road"]
    return key("km", country, ref, km, *([cls] if cls and road else []))


def is_code(ref, country):
    """Is the reference a road code (M-501, SP25, N-403, AV-P-703) and not a name?"""
    return bool(ref) and bool(countries.signs(country)["road_codes"]["pattern"].match(ref))


def road_colours(country, ref, cls=None):
    """(background, letters) of the code of a road: those of the first rule of road_codes.colors that fits it. Without the
    class of the road, the rules by class are skipped."""
    rule = next(r for r in countries.signs(country)["road_codes"]["colors"]
                if (not r["prefix"] or ref.startswith(r["prefix"])) and (not r["class"] or r["class"] == cls))
    return rule["bg"], rule["fg"]


def draw_atlas(keys, maxh=None):
    """Atlas with the signs of the keys (town:es:Name, km:es:REF:N:class, chev_l:es:1, yield:it, adv:fr:60, those of SPECS...)."""
    A = Atlas(maxh)
    for k in sorted(set(keys)):
        if not design(k):
            raise ValueError(f"sign atlas: {k!r}: the country does not have that sign")
        A.add(k, *picture(k), _back(k))
    return A.close()
