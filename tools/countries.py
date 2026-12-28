"""Countries (countries/<ISO>/): the only module that knows where their files are (format: countries/README.md).

  countries/<ISO>/country.json   name of the country, what its signs look like (signs(), with inheritance), the services
                                 its data is downloaded from (source()) and what a new map there takes (new_maps())
  countries/<ISO>/entry.json     panel of the entry to the country; its code is the name of the folder
  countries/<ISO>/regions/       panels <ISO>-<...>.json of its regions and provinces, and their images
  countries/_<name>/signs.json   preset: what the signs of several countries share, with the same fields as "signs"
  countries/_world/sources.json  the reserve: the sources of the places that no country serves (world()), with the same
                                 fields as "sources"

A map's own signs/ folder (map_dir/signs/) wins over them. The former common folder signs/regions/ is still read for
what AssettoMapper did not ship there (legacy_notes() says what to do with it). This module does not import mapcfg: it
is meant to be used without an active map too.
"""
from __future__ import annotations

import functools
import hashlib
import json
import re
from pathlib import Path
from typing import NamedTuple

import sign_shapes

ROOT = Path(__file__).resolve().parents[1]
COUNTRIES_DIR = ROOT / "countries"
LEGACY_DIR = ROOT / "signs" / "regions"
_COUNTRY = re.compile(r"^[A-Z]{2}$")
_PRESET = re.compile(r"^_[a-z]+$")
_CODE = re.compile(r"^[A-Z]{2}(-[A-Z0-9]{1,3})?$")
_IMAGES = (".png", ".jpg", ".jpeg")
# SHA-256 of what was shipped in signs/regions/; delete together with the reading of that folder.
_SHIPPED = {
    "AT.json": "10c9b8572df43f8f68e73f827e9b95c32a9a87c5bc19fcd7c620ee892674052e",
    "CH.json": "88d9a02fe87867cc9f8cd1ba1081c30a409c4226dd1ecc40a7263036f4472b52",
    "DE.json": "2f56fb69cf0e1aa27e54f90fffaa1f914e012a87ee3d9c92df1453e1154c58b7",
    "ES-AV.json": "b6463ea18f81fa5364abcc14888ceb98cd73a3806e5a4b6b616642b1427abc97",
    "ES-CL.json": "b316350de84673d75be2a0d3c07d30938bb4556b6f036597b2605678ec17cb04",
    "ES-MD.json": "d6bc63e9610d561ad2843457050cb8a00cfecd7bd72cc8f9b7f9d3ba46590f28",
    "ES-NC.json": "6208ae314891a0753536b89cd0373e5fd52f9b92757267dc4b4a072d7597b2eb",
    "ES-PV.json": "d53e868a5045434a1ce99fafcf73d9c4c2d6cffe14217c92bc8a35c09c11a10d",
    "ES-RI.json": "dda08a26d17ce55aac878b7da0d80cf587c998bba12a5c236ab954679711bb34",
    "ES-VI.json": "c5311647fc31a36a0e4b36119040532085f1ec7a23452aded082a2f5d334f95f",
    "ES.json": "6e43a8d414ab4bc735e2a9b8e506d430a22c7ed10240c8b1cd57e74e9ff70d0d",
    "FR.json": "bf187afe4d681c631f8073fa3b5b0ee77f4fec0529ffd698718a18bab90ac81d",
    "IT.json": "b5f151558e246b6e591ad03f6ccd6971314ae795943aa831b00d82807bf62fa6",
    "PT.json": "75c72e7218cff96e308fd7acc7d32c4397dce1553370083f0ba47d180ca3ce68",
    "SI.json": "21d24dd44aca431f35990ccc778da33d91996929a7e9404163b35433d57ef76b",
    "escudo_alava.png": "fcaa68f6a077c85e9af5547f11b9fcc6a647c3aa4ec96a8db1b673ba690276ac",
    "escudo_avila.png": "59b71d0997431daef2e9897b6fc9ee24f7b63f326bd5b9e6114114d666cefdca",
}


def _read(path):
    try:
        spec = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as e:
        raise SystemExit(f"{path}: not valid JSON ({e})")
    if not isinstance(spec, dict):
        raise SystemExit(f"{path}: not valid: it must be a JSON object {{...}}")
    return spec


# ------------------------------------------------------------------------------ country.json
# In the code a country is its ISO code in lower case (es), as in the options of a map and the keys of the signs.
WORLD = "_world"                        # the folder of the sources of the whole world
PRESET = "_europe"                      # what the signs of a country without "inherit" start from, and those of a place whose
                                        # country is not known or has no folder


# Types of the fields: each takes the value of the JSON and returns the one the code uses, or raises ValueError with
# what it should be.
def _number(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1000:
        raise ValueError("must be a number from 0 to 1000")
    return v


def _flag(v):
    if not isinstance(v, bool):
        raise ValueError("must be true or false")
    return v


def _text(v):
    if not isinstance(v, str):
        raise ValueError("must be a text")
    return v


def _words(v):
    if not isinstance(v, list) or not v or not all(isinstance(x, str) and x for x in v):
        raise ValueError('must be a list of texts, like ["a", "b"]')
    return tuple(v)


def _one_of(*names):
    def check(v):
        if v not in names:
            raise ValueError("must be " + " or ".join(f'"{n}"' for n in names))
        return v
    return check


_NAME = re.compile(r"[a-z][a-z0-9_]*")


ROAD = ("road.bg", "road.fg")           # names of the colours of the code of the road (road_codes.colors), for kilometre posts


class _Names(NamedTuple):
    """What has a name in the signs of a country: its colours and its measures. In a file read by itself there are none (None):
    a name stays as it is."""
    colours: dict                       # {name: (r, g, b, a) or one of ROAD}
    measures: dict                      # {name: number or sign_shapes.Of}


def _with_names(f):
    """A type of field that takes names: it is called with the _Names, or None."""
    f.names = True
    return f


@_with_names
def _colour(v, names=None):
    if isinstance(v, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
        return (*bytes.fromhex(v[1:]), 255)
    if not isinstance(v, str) or not _NAME.fullmatch(v):
        raise ValueError('must be a colour, like "#C8141E", or the name of one of "colors"')
    if names is None:
        return v
    if v not in names.colours:
        raise ValueError(f"unknown colour {v!r} (known: {', '.join(sorted(names.colours)) or 'none'})")
    if names.colours[v] in ROAD:
        raise ValueError(f"{v!r} is {names.colours[v]}, which is only for the drawing of a sign with the code of a road")
    return names.colours[v]


@_with_names
def _ink(v, names=None):
    """A colour of a drawing: it can also be one of ROAD, which stays as it is."""
    if v in ROAD:
        return v
    return names.colours[v] if names and isinstance(names.colours.get(v), str) else _colour(v, names)


@_with_names
def _measure(v, names=None):
    """A measure of a drawing, in metres: a number, or a sum with w and h (the plate) and the names of "measures"."""
    if isinstance(v, str):
        return sign_shapes.measure(v, names and names.measures)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError('must be a number of metres, or a sum like "w-0.05" or "h/2", with w and h for the plate')
    return float(v)


@_with_names
def _length(v, names=None):
    """A measure that cannot be below 0."""
    v = _measure(v, names)
    if isinstance(v, float) and v < 0 and names:
        return 0.0                                      # "margin-0.025" with a small margin
    return v


def _table(what, check):
    """Type of "colors" and "measures": {name: value, or another name}."""
    def table(v):
        if not isinstance(v, dict) or not all(_NAME.fullmatch(k) and k not in ("w", "h") for k in v):
            raise ValueError(f"must be an object {{name: {what}}}, with names in lower case, digits and _ (not w nor h)")
        for k, x in v.items():
            try:
                check(x)
            except ValueError as e:
                raise ValueError(f"{k}: {e}")
        return v
    return table


def _palette(colours):
    """({name: (r, g, b, a) or one of ROAD}, [what is wrong]) of the "colors" of a country with all it inherits: one may
    name another."""
    out, bad = {}, []
    for name in colours:
        seen, v = [name], colours[name]
        while v in colours and v not in seen:
            seen.append(v)
            v = colours[v]
        if v in seen:
            bad.append(f"{name}: goes round in a circle ({' -> '.join([*seen, v])})")
        elif v in ROAD:
            out[name] = v
        elif not v.startswith("#"):
            bad.append(f"{name}: unknown colour {v!r}")
        else:
            out[name] = _colour(v)
    return out, bad


def _rule(measures):
    """The same of the "measures"."""
    out, bad, left = {}, [], dict(measures)
    while left:
        known = {}
        for name, v in left.items():
            try:
                known[name] = _measure(v, _Names({}, out))
            except ValueError as e:
                why = e
        if not known:                                   # each of those left needs another one, or is wrong
            bad += [f"{name}: {why if len(left) == 1 else 'unknown measure, or they go round in a circle'}" for name in left]
            break
        out |= known
        left = {k: v for k, v in left.items() if k not in known}
    return out, bad


def _size(v):
    if not isinstance(v, list) or len(v) != 2 or not all(_number(x) for x in v):
        raise ValueError("must be [width, height] in metres")
    return tuple(v)


def _widths(v):
    if not isinstance(v, list) or not v or not all(_number(x) for x in v) or sorted(v, reverse=True) != v:
        raise ValueError("must be a list of widths in metres, from the widest to the narrowest")
    return tuple(v)


def _whole(most):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= most:
            raise ValueError(f"must be a whole number from 1 to {most}")
        return v
    return check


def _named(v):
    if not isinstance(v, str) or not _NAME.fullmatch(v):
        raise ValueError("must be a name in lower case, digits and _")
    return v


def _numbers(n, what):
    @_with_names
    def check(v, names=None):
        if not isinstance(v, list) or len(v) != n:
            raise ValueError(f"must be {what}")
        return tuple(_measure(x, names) for x in v)
    return check


_point = _numbers(2, "[x, y] in metres")


def _points_from(least):
    @_with_names
    def points(v, names=None):
        if not isinstance(v, list) or len(v) < least:
            raise ValueError(f"must be a list of {least} points [x, y] or more")
        return [_point(p, names) for p in v]
    return points


_points = _points_from(3)


@_with_names
def _pads(v, names=None):
    """The margins of a content: [sides, top and bottom] or [left, top, right, bottom]."""
    if not isinstance(v, list) or len(v) not in (2, 4):
        raise ValueError("must be [sides, top and bottom] or [left, top, right, bottom], in metres")
    v = [_length(x, names) for x in v]
    if any(isinstance(x, sign_shapes.Of) and (x.w or n % 2) for n, x in enumerate(v)):
        raise ValueError("only the sides can depend on h, and none on w")
    return tuple(v * 2 if len(v) == 2 else v)


def _pattern(v):
    try:
        return re.compile(_text(v))
    except re.error as e:
        raise ValueError(f"is not a valid regular expression ({e})")


def _ele_text(v):
    if _text(v).count("{}") != 1 or re.search("[{}]", v.replace("{}", "")):
        raise ValueError('must be a text with one {} for the number, like "{} m"')
    return v


REQUIRED = object()                     # the field has no default: it must be in the file or be inherited
PLATE = dict(bg=(_colour, REQUIRED), fg=(_colour, REQUIRED))
RULE = PLATE | {"prefix": (_words, None), "class": (_one_of("primary", "secondary", "tertiary"), None)}


def _list_of(v, spec, what, bad, names=None):
    """The objects of a list, each with the fields of spec."""
    if not isinstance(v, list) or not v or not all(isinstance(r, dict) for r in v):
        raise ValueError(f"must be a list of {what}s {{...}}")
    return [_fields(r, spec, f"{what} {k + 1}: ", bad, names=names) for k, r in enumerate(v)]


@_with_names
def _rules(v, names=None):
    bad = []
    out = _list_of(v, RULE, "rule", bad, names)
    plain = [not (r.keys() & {"prefix", "class"}) for r in v]
    if any(plain[:-1]) or not plain[-1]:
        bad.append("the last rule, and only that one, has neither prefix nor class")
    if bad:
        raise ValueError("; ".join(bad))
    return out


def _every(v):
    bad = []
    out = _list_of(v, {"km": (_whole(1000), REQUIRED), "kind": (_named, REQUIRED)}, "post", bad)
    if bad:
        raise ValueError("; ".join(bad))
    return out


# ---- designs: the drawings of the signs (sign_design.py)
# The signs whose drawing is that of the design with their name, and what can be written on each one between {}. The code puts
# them where they are needed; a country without one of them does not have that sign.
FIXED = {**dict.fromkeys(("curve_r", "curve_l", "curves_r", "curves_l", "cross", "narrow", "roundabout", "yield", "stop",
                          "round_ahead", "radar_tramo"), ()),
         "adv": ("speed",), "len": ("length",), "dist": ("length",), "radar": ("speed",)}
TEXTS = {**dict.fromkeys(("town", "townend"), ("name", "first", "others")), "pass": ("name", "first", "others", "altitude"),
         **dict.fromkeys(("arrow_r", "arrow_l"), ("ref", "names", "distances")), "advance": ("ref", "names")}
KM_TEXT = ("ref", "km")
PANEL = "panel_"                        # the designs of the region signs: panel_<style>, with any text that the panel has
OUTLINE = {"color": (_ink, REQUIRED), "width": (_length, REQUIRED)}
_BOX = _numbers(4, "[x0, y0, x1, y1] in metres")


def _kinds(v, spec, goes_with, what):
    """What is wrong in an object that is one of the kinds of goes_with: {its field: "others that it can have | that it needs"}."""
    kind = [f for f in goes_with if f in v]
    if len(kind) > 1:
        return [f"{what}{kind[0]} and {kind[1]} in the same one"]
    if not kind and None not in goes_with:
        return [f"{what}must be one of {', '.join(goes_with)}"]
    kind = kind[0] if kind else None
    free, needs = (x.split() for x in goes_with[kind].split("|"))
    return ([f"{what}{f}: does not go with {kind or 'the whole plate'}" for f in v if f in spec and f not in (kind, *free, *needs)]
            + [f"{what}{f}: missing" for f in needs if f not in v])


@_with_names
def _node(v, names=None):
    """A piece of the content of a design: one of the kinds of _GOES. It has all the fields of NODE and its kind."""
    if not isinstance(v, dict):
        raise ValueError("must be an object {...}")
    bad = []
    out = _fields(v, NODE, "", bad, names=names)
    bad += _kinds(v, NODE, _GOES, "")
    if "gap" in v and "pitch" in v:
        bad.append("gap and pitch in the same one")
    if bad:
        raise ValueError("; ".join(bad))
    return out | {"kind": next(k for k in _GOES if k in v)}


@_with_names
def _nodes(v, names=None):
    if not isinstance(v, list) or not v:
        raise ValueError("must be a list of pieces {...}")
    bad, out = [], []
    for k, x in enumerate(v):
        try:
            out.append(_node(x, names))
        except ValueError as e:
            bad.append(f"piece {k + 1}: {e}")
    if bad:
        raise ValueError("; ".join(bad))
    return out


NODE = {"text": (_text, None), "shape": (_named, None), "image": (_text, None), "design": (_named, None),
        "rect": (_numbers(2, "[width, height] in metres"), None), "row": (_nodes, None), "column": (_nodes, None),
        "junction": ({"width": (_length, REQUIRED), "arm": (_length, REQUIRED), "stem": (_length, REQUIRED), "ring": (_length, REQUIRED),
                      "gap": (_length, REQUIRED), "clear": (_length, REQUIRED)}, None),
        "label": (_node, None), "cap": (_length, None), "pitch": (_length, None), "fill": (_ink, None), "scale": (_length, 1.0),
        "size": (_numbers(2, "[width, height] in metres"), None), "radius": (_length, 0.0), "gap": (_length, 0.0), "height": (_length, None),
        "align": (_one_of("left", "center", "right", "top", "middle", "bottom"), None)}
_GOES = {"text": "pitch align | cap fill", "shape": "scale height | fill", "image": "height | size", "design": "height |", "rect": "radius | fill",
         "row": "gap align |", "column": "gap pitch align |", "junction": "| label fill"}

ELEMENT = {"rect": (_BOX, None), "circle": (_numbers(3, "[x, y, radius] in metres"), None),
           "polygon": (_points, None), "arc": (_numbers(5, "[x, y, radius, from, to], in metres and degrees"), None),
           "line": (_points_from(2), None), "shape": (_named, None), "text": (_text, None), "image": (_text, None), "content": (_node, None),
           "fill": (_ink, None), "outline": (OUTLINE, None),
           "radius": (_length, 0.0), "inset": (_length, 0.0), "width": (_length, None), "at": (_point, None), "cap": (_length, None),
           "max": (_length, None), "box": (_BOX, None), "every": (_length, None), "mirror": (_flag, False), "scale": (_length, 1.0),
           "align": (_one_of("left", "center", "right"), None), "only": (_words, None)}
# what goes with each figure (None: the whole plate); what it needs is after the bar
_WITH = {k: "only " + v for k, v in {
    "rect": "outline radius fill |", "circle": "outline fill |", "polygon": "radius inset outline fill |", "arc": "| width fill",
    "line": "| width fill", "shape": "at scale every mirror | fill", "text": "at cap max box | fill", "image": "| box",
    "content": "align | box", None: "outline radius fill |"}.items()}


@_with_names
def _elements(v, names=None):
    if v == []:
        return []
    bad = []
    out = _list_of(v, ELEMENT, "element", bad, names)
    for k, r in enumerate(v):
        mine = _kinds(r, ELEMENT, _WITH, f"element {k + 1}: ")
        if "text" in r and ("box" in r) == ("at" in r and "cap" in r):
            mine.append(f"element {k + 1}: a text needs at and cap, or box")
        if not r.keys() & {"fill", "outline", "image", "content"} and not mine:
            mine.append(f"element {k + 1}: needs fill or outline")
        bad += mine
    if bad:
        raise ValueError("; ".join(bad))
    return out


DESIGN = {"base": (_named, None), "mirror": (_named, None), "size": (_size, None), "content": (_node, None), "pad": (_pads, None),
          "ratio": (_number, 0.0), "px": (_whole(2048), None), "radius": (_length, 0.0),
          "mount": ({"on": (_one_of("post", "ground"), REQUIRED), "height": (_number, None), "sink": (_number, None)}, None),
          "draw": (_elements, [])}


@_with_names
def _designs(v, names=None):
    if not isinstance(v, dict) or not all(_NAME.fullmatch(k) for k in v):
        raise ValueError("must be an object {name: design}, with names in lower case, digits and _")
    bad, out = [], {}
    for name, d in v.items():
        if d is None:                                   # the country does not have that sign
            out[name] = None
            continue
        if not isinstance(d, dict):
            bad.append(f"{name}: must be an object {{...}}, or null")
            continue
        d, mine = {k: v for k, v in d.items() if v is not None}, []
        out[name] = got = _fields(d, DESIGN, f"{name}: ", mine, names=names)
        other = d.keys() & {"size", "px", "radius", "pad", "ratio"}
        if "mirror" in d and len(d) > 1:
            mine.append(f"{name}: mirror goes alone")
        elif "base" in d and other:
            mine.append(f"{name}: {min(other)}: it has that of its base")
        elif "size" in d and (wrong := d.keys() & {"content", "pad", "ratio"}):
            mine.append(f"{name}: {min(wrong)}: not together with size")
        elif "content" in d and "px" in d:
            mine.append(f"{name}: px: not together with content")
        elif not d.keys() & {"base", "mirror"}:
            mine += [f"{name}: {f}: missing" for f in ("size" if "content" not in d else "pad", "draw") if f not in d]
        if not mine and got["mount"]:
            wrong = "sink" if got["mount"]["on"] == "post" else "height"
            if got["mount"][wrong] is not None:
                mine.append(f"{name}: mount.{wrong}: does not go with {got['mount']['on']!r}")
            if wrong == "sink" and not got["mount"]["height"]:
                mine.append(f"{name}: mount.height: missing")
        bad += mine
    if bad:
        raise ValueError("; ".join(bad))
    return out


def _shapes(v):
    if not isinstance(v, dict) or not all(_NAME.fullmatch(k) for k in v):
        raise ValueError("must be an object {name: shape}, with names in lower case, digits and _")
    out = {}
    for name, x in v.items():
        try:
            out[name] = sign_shapes.path(x) if isinstance(x, str) else [_points(x)]
            if any(isinstance(a, sign_shapes.Of) for q in out[name] for p in q for a in p):
                raise ValueError("only numbers: a shape is not of a plate")
        except ValueError as e:
            raise ValueError(f"{name}: {e}")
    return out


def _outside(e, w, h):
    """Does an element of a drawing stick out of its plate (w x h m)? The arrowhead of an arc is not looked at."""
    e = {k: v if k in ("content", "shape") else sign_shapes.at(v, w, h) for k, v in e.items()}
    if e["polygon"]:
        q = sign_shapes.rounded(e["polygon"], e["radius"]) if e["radius"] else e["polygon"]
    elif e["line"]:
        q = e["line"]
    elif e["shape"]:
        x, y = e["at"] or (0, 0)
        q = [(a * e["scale"] + x, b * e["scale"] + y) for s in e["shape"] for a, b in s]
    elif e["circle"] or e["arc"]:
        x, y, r = (e["circle"] or e["arc"])[:3]
        q = [(x - r, y - r), (x + r, y + r)]
    else:
        box = e["rect"] or e["box"] or (e["at"] or (0, 0)) * 2
        q = [box[:2], box[2:]]
        if q[0][0] > q[1][0] or q[0][1] > q[1][1]:
            return True
    return any(not (-0.001 <= x <= w + 0.001 and -0.001 <= y <= h + 0.001) for x, y in q)


class _Kit(NamedTuple):
    """What the designs of a country are made of."""
    designs: dict
    shapes: dict
    find: object                        # find(image) -> path or None
    used: set                           # names of the designs that some sign uses, also as a base or inside another
    panel: bool = False                 # an image can be one of the panel: "{shield}"


def _solve_picture(e, kit):
    """The shape and the image of an element or a node, solved."""
    if e["shape"]:
        if e["shape"] not in kit.shapes:
            raise ValueError(f"there is no shape {e['shape']!r}")
        e["shape"] = kit.shapes[e["shape"]]
    if e["image"] and not (kit.panel and re.fullmatch(r"\{\w+\}", e["image"])):
        pic = kit.find(e["image"])
        if not pic:
            raise ValueError(f"there is no image {e['image']!r} in the folder of the country")
        e["image"] = pic


def _solve_node(node, kit, seen):
    node = dict(node)
    _solve_picture(node, kit)
    for kind in ("row", "column"):
        if node[kind]:
            node[kind] = [_solve_node(n, kit, seen) for n in node[kind]]
    if node["label"]:
        node["label"] = _solve_node(node["label"], kit, seen)
    if node["design"]:
        node["design"] = _solve_design(node["design"], kit, seen)
        if node["design"] is None:
            raise ValueError("a design inside another cannot be null")
    return node


def _solve_design(name, kit, seen=()):
    """A design with that of its base under it, its shapes, its images and the designs inside it, or None (it does not have
    it). It has size, content, pad, ratio, px, radius, mount, draw and mirrored. ValueError with what is wrong."""
    kit.used.add(name)
    if name in seen:
        raise ValueError(f"goes round in a circle ({' -> '.join([*seen, name])})")
    if name not in kit.designs:
        raise ValueError(f"there is no design {name!r}")
    d, seen = kit.designs[name], (*seen, name)
    if d is None:
        return None
    if d["mirror"] or d["base"]:
        under = _solve_design(d["mirror"] or d["base"], kit, seen)
        if under is None or d["mirror"]:
            return under and dict(under, mirrored=not under["mirrored"])
    else:
        under = dict(size=d["size"], content=None, pad=d["pad"], ratio=d["ratio"], px=d["px"] or d["size"] and round(400 * d["size"][0]),
                     radius=d["radius"], mount=None, draw=[], mirrored=False)
    if d["base"] and d["content"] and under["size"]:
        raise ValueError(f"content: its base, {d['base']!r}, has a size")
    draw = []
    for k, e in enumerate(d["draw"]):
        e = dict(e)
        try:
            _solve_picture(e, kit)
            e["content"] = e["content"] and _solve_node(e["content"], kit, seen)
            if under["size"] and _outside(e, *under["size"]):
                raise ValueError("sticks out of the plate")
        except ValueError as x:
            raise ValueError(f"element {k + 1}: {x}")
        draw.append(e)
    content = _solve_node(d["content"], kit, seen) if d["content"] else under["content"]
    if d["content"] and not under["content"]:              # it goes after the figures of the plate, and under those that a
        draw.append({k: v for k, (_, v) in ELEMENT.items()} | {"content": True})          # design with this one as its base adds
    return dict(under, content=content, draw=under["draw"] + draw, mount=d["mount"] or under["mount"])


def _inside(node):
    """A node and all those inside it."""
    yield node
    for n in [*(node["row"] or ()), *(node["column"] or ()), *([node["label"]] if node["label"] else ())]:
        yield from _inside(n)


def _used(d):
    """What a solved design needs: (names between {} in its texts, has it the colours of the road?, has it parts "only" for
    some roads?, has it a junction?)."""
    nodes = [n for c in (d["content"], *(e["content"] for e in d["draw"])) if isinstance(c, dict) for n in _inside(c)]
    names = {n for e in (*d["draw"], *nodes) for t in (e["text"], e["image"]) if isinstance(t, str) for n in re.findall(r"\{(.*?)\}", t)}
    inks = {c for e in d["draw"] for c in (e["fill"], e["outline"] and e["outline"]["color"])} | {n["fill"] for n in nodes}
    got = [names, bool(inks & set(ROAD)), any(e["only"] for e in d["draw"]), any(n["junction"] for n in nodes)]
    for n in nodes:
        if n["design"]:
            names, *more = _used(n["design"])
            got = [got[0] | names, *(a or b for a, b in zip(got[1:], more))]
    return got


def _solve_signs(got, own, find):
    """The designs that the signs of a country use, solved, in got["designs"], and what is wrong. own: the names of those
    written in its file: each one must be of some use."""
    designs, bad, out = got["designs"], [], {}
    used = set()
    kinds = {}                                          # {design: (field that names it, what can be written)}
    km, chevron = got["km_post"], got["chevron"]
    for n, k in enumerate((km["every"] or []) if km else []):
        kinds[k["kind"]] = (f"km_post.every: post {n + 1}: kind", KM_TEXT)
    if km:
        kinds[km["kind"]] = ("km_post.kind", KM_TEXT)
    if chevron:
        kinds[chevron["kind"]] = ("chevron.kind", ())
    signs_ = {n: (f"designs.{n}", t) for n, t in (FIXED | TEXTS).items() if n in designs}
    signs_ |= {n: (f"designs.{n}", None) for n in designs if n.startswith(PANEL)}
    for name, (field, text) in (signs_ | kinds).items():
        try:
            d = _solve_design(name, _Kit(designs, got["shapes"], find, used, text is None))
            if d is None and name in kinds:
                raise ValueError(f"there is no design {name!r}")
            if d:
                names, road, only, junction = _used(d)
                if text is not None and names - set(text):
                    raise ValueError(f"{{{min(names - set(text))}}}: what can be written there is "
                                     + (", ".join(f"{{{t}}}" for t in text) or "only fixed text"))
                if not d["mount"]:
                    raise ValueError("mount: missing")
                if not d["size"] and name not in TEXTS:
                    raise ValueError("size: missing: only the signs of towns, passes and directions stretch")
                if only and text != KM_TEXT:
                    raise ValueError("only: just for kilometre posts")
                if road and "ref" not in (text or ()):
                    raise ValueError("road.bg and road.fg: just for the signs with the code of a road")
                if junction != (name == "advance"):
                    raise ValueError("junction: missing" if name == "advance" else "junction: just for the design advance")
                d["road"], d["texts"] = road, names
            out[name] = d
        except ValueError as e:
            bad.append(f"{field}: {e}")
    if not bad:
        bad += [f"designs.{n}: nothing uses it (the signs: {', '.join(FIXED | TEXTS)}, {PANEL}...; or name it in km_post.kind, "
                "chevron.kind, base, mirror or inside another design)" for n in own if n not in used and n not in FIXED | TEXTS]
    got["designs"] = out
    return bad


# Fields of "signs": name -> (type, default). A type that is a dict is a group of fields; (word, group) admits also the
# word alone. They are explained in countries/README.md.
# What nearly every country has is in the preset countries/_europe, not here.
SIGNS = {
    "colors": (_table("colour", _ink), {}),
    "measures": (_table("metres", _measure), {}),
    "shapes": (_shapes, {}),
    "designs": (_designs, {}),
    "font": (_text, None),
    "decimal": (_text, REQUIRED),
    "thousands": (_text, REQUIRED),
    "km_post": ({"kind": (_named, REQUIRED), "every": (_every, None)}, None),
    "chevron": ({"kind": (_named, REQUIRED), "size": (_size, None), "narrow": (_widths, None), "apart": (_number, None)}, None),
    "town": ({"upper": (_flag, REQUIRED)}, REQUIRED),
    "pass": ({"wrap": (_number, REQUIRED), "ele_text": (_ele_text, REQUIRED), "names": (_words, REQUIRED)}, REQUIRED),
    "direction": ({"upper": (_flag, REQUIRED), "distance": (_ele_text, REQUIRED)}, REQUIRED),
    "road_codes": ({"pattern": (_pattern, REQUIRED), "colors": (_rules, REQUIRED)}, REQUIRED),
}


# ---- sources: the services the data of a map is downloaded from (tools/providers/, tools/horizon.py, tools/canopy.py)
def _metres(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 100000:
        raise ValueError("must be a number of metres above 0")
    return float(v)


def _below(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("must be a number")
    return v


BOX = ("x0", "y0", "x1", "y1")


def _address_with(*names):
    """Type of an address that is that of the service, or a whole request with the BOX; names: what else it can have in {}."""
    def check(v):
        if not re.match(r"https?://\S+$", _text(v)):
            raise ValueError('must be an address, like "https://..."')
        used = set(re.findall(r"\{(\w+)\}", v))
        if used - {*BOX, *names} or re.search("[{}]", re.sub(r"\{\w+\}", "", v)):
            raise ValueError(f"between {{}} it can only have {', '.join((*BOX, *names))}")
        if used & set(BOX) and not used >= set(BOX):
            raise ValueError("a whole request must have {x0}, {y0}, {x1} and {y1}")
        return v
    return check


_address = _address_with("w", "h", "epsg", "zone")
TILE = ("z", "x", "y")                                  # what the address of a tile has, and what that of a GeoTIFF for each
CELL = ("lat", "lon", "lat10", "lon10", "N", "E")       # degree can have (providers/worlddem.py)


def _source_crs(v):
    if not re.fullmatch(r"EPSG:(\d{4,6}|326\{zone\}|258\{zone\})", _text(v)):
        raise ValueError('must be a code like "EPSG:32632", or "EPSG:326{zone}"')
    return v


def _served_crs(v):
    """The CRS of a service, or the list of those it serves."""
    if isinstance(v, list) and v:
        return tuple(_source_crs(c) for c in v)
    return _source_crs(v)


def _request(v):
    if "{x0}" not in _address_with()(v):
        raise ValueError("must be a whole request, with {x0}, {y0}, {x1} and {y1}")
    return v


VEGETATION = {"url": (_request, REQUIRED), "crs": (_source_crs, REQUIRED), "res": (_metres, REQUIRED),
              "tile": (_metres, 5000.0), "nodata": (_below, REQUIRED), "label": (_text, REQUIRED)}
HORIZON = {"layer": (_text, None), "res": (_metres, REQUIRED), "tile": (_metres, None), "label": (_text, REQUIRED)}
SOURCES = {
    "elevation": {
        "type": (_one_of("wcs", "wms", "swisstopo", "terrarium", "cog"), REQUIRED),
        "url": (_address_with("w", "h", "epsg", "zone", *TILE, *CELL), REQUIRED), "layer": (_text, None),
        "crs": (_served_crs, None), "res": (_metres, 5.0), "tile": (_metres, 5000.0),
        "sea": (_one_of("nodata", "zero", "zero or less"), None), "fallback": (_text, None),
        "zoom": (_whole(20), None), "index": (_address_with(), None), "best": (_metres, None), "filler": (_text, None),
        "smooth": (_number, 1),
        "label": (_text, REQUIRED), "credit": (_text, REQUIRED),
        "horizon": (HORIZON, None), "vegetation": (VEGETATION, None)},
    "orthophoto": {
        "url": (_address, REQUIRED), "layer": (_text, None), "version": (_text, "1.3.0"), "crs": (_served_crs, None),
        "res": (_metres, None),
        "credit": (_text, REQUIRED)},
    "buildings": {
        "type": (_one_of("inspire", "dgc", "araba"), REQUIRED), "url": (_address_with("layer", "epsg"), REQUIRED),
        "layer": (_text, "BU:Building"),
        "pause": (_number, 0.5), "label": (_text, REQUIRED), "credit": (_text, REQUIRED)},
}
# the option of config.py that chooses each kind of source
SOURCE_OPTION = {"elevation": "DEM_SOURCE", "orthophoto": "ORTHO", "buildings": "CATASTRO_SOURCE"}


def _source_problems(s, where):
    """What the fields of a source say against each other."""
    kind, used = s.get("type"), set(re.findall(r"\{(\w+)\}", s["url"]))
    if kind not in ("swisstopo", "terrarium", "cog") and "{x0}" not in s["url"] and not s["layer"]:
        yield f"{where}layer: missing (or write the whole request in url)"
    if kind == "terrarium" and used != set(TILE):
        yield f"{where}url: the address of the tiles must have {{z}}, {{x}} and {{y}}, and nothing else"
    elif kind == "terrarium" and not s["zoom"]:
        yield f"{where}zoom: missing"
    elif kind == "cog" and used - set(CELL):
        yield f"{where}url: between {{}} the address of a GeoTIFF can only have {', '.join(CELL)}"
    elif kind not in ("terrarium", "cog") and used & {*TILE, *CELL}:
        yield f"{where}url: {{{min(used & {*TILE, *CELL})}}} is only for the types terrarium and cog"
    if kind != "terrarium":
        for f in ("zoom", "index", "best", "filler"):
            if s.get(f):
                yield f"{where}{f}: only for the type terrarium"
    if s.get("sea") and (s["fallback"] or s["type"] == "swisstopo"):
        yield f"{where}sea: not together with fallback or with the type swisstopo"


def _sources(raw, where, bad):
    """{kind: {name: source}} of the sources block of a file."""
    bad += [f"{where}{k}: unknown kind of source (known: {', '.join(SOURCES)})" for k in raw if k not in SOURCES]
    out = {k: {} for k in SOURCES}
    for kind in raw.keys() & SOURCES.keys():
        if not isinstance(raw[kind], dict):
            bad.append(f"{where}{kind}: must be an object {{name: source}}")
            continue
        for name, spec in raw[kind].items():
            at = f"{where}{kind}.{name}"
            if not isinstance(spec, dict):
                bad.append(f"{at}: must be an object {{...}}")
                continue
            mine = []
            got = _fields(spec, SOURCES[kind], at + ".", mine)
            if not mine:
                mine += _source_problems(got, at + ".")
            bad += mine
            out[kind][name] = got
    return out


def _unknown_names(sources_, new_maps_, known):
    """(country, message) for each name of a source, in another source or in new_map, that no country has."""
    for c, kinds in sources_.items():
        for name, s in kinds["elevation"].items():
            for field in ("fallback", "filler"):
                if s[field] and s[field] not in known["elevation"]:
                    yield c, f"sources.elevation.{name}.{field}: unknown source {s[field]!r}"
    for c, spec in new_maps_.items():
        places = [("new_map.options", spec["options"])]
        places += [(f"new_map.zones: zone {k + 1}: options", z["options"]) for k, z in enumerate(spec["zones"] or ())]
        for where, options in places:
            for kind, option in SOURCE_OPTION.items():
                if options and option in options and options[option] not in known[kind]:
                    yield c, f"{where}: {option}: unknown source {options[option]!r} (known: {', '.join(sorted(known[kind]))})"


# ---- new_map: what a new map takes from the country of the place (tools/locale_defaults.py)
# the options of config.py that a country may set: the name of a source, or of a country
OPTIONS = (*SOURCE_OPTION.values(), "SIGN_STYLE_DEFAULT")


def _options(v):
    if not isinstance(v, dict):
        raise ValueError("must be an object {...}")
    for k, x in v.items():
        if k not in OPTIONS:
            raise ValueError(f"{k}: unknown option (known: {', '.join(OPTIONS)})")
        if not isinstance(x, str):
            raise ValueError(f"{k}: must be a name" + (", one of those in sources" if k in SOURCE_OPTION.values() else ""))
    return v                            # as it is: its order is that of the lines of config.py


def _lonlat(q):
    return (isinstance(q, list) and len(q) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in q)
            and -180 <= q[0] <= 180 and -90 <= q[1] <= 90)


def _area(v):
    if not (isinstance(v, list) and v
            and all(isinstance(p, list) and len(p) >= 3 and all(_lonlat(q) for q in p) for p in v)):
        raise ValueError("must be a list of polygons [[[longitude, latitude], ...], ...], each with 3 points or more")
    return [[tuple(q) for q in p] for p in v]


def _crs(v):
    if not re.fullmatch(r"EPSG:\d{4,6}", _text(v)):
        raise ValueError('must be a code like "EPSG:25830"')
    return v


ZONE = {"name": (_text, REQUIRED), "area": (_area, REQUIRED), "options": (_options, {}), "notes": (_words, None)}


def _zones(v):
    if not isinstance(v, list) or not all(isinstance(z, dict) for z in v):
        raise ValueError("must be a list of zones {...}")
    bad = []
    out = [_fields(z, ZONE, f"zone {k + 1}: ", bad) for k, z in enumerate(v)]
    if bad:
        raise ValueError("; ".join(bad))
    return out


NEW_MAP = {"area": (_area, REQUIRED), "priority": (_number, 0), "crs": (_crs, None), "options": (_options, {}),
           "notes": (_words, None), "zones": (_zones, ())}


def _fields(raw, spec, where, bad, whole=True, names=None):
    """The fields of an object of the JSON, converted and with the defaults of the ones left out. What is wrong goes to the
    list bad, with `where` before the name of the field. whole=False: a file that inherits, where any field may be missing.
    names: the colours and measures with a name."""
    bad += [f"{where}{k}: unknown field (known: {', '.join(spec)})" for k in raw if k not in spec]
    out = {}
    for k, (kind, default) in spec.items():
        v = raw.get(k)
        if v is None:
            if k in raw and default is not None:
                bad.append(f"{where}{k}: cannot be null")
            elif default is REQUIRED and whole:
                bad.append(f"{where}{k}: missing")
            out[k] = default
            continue
        word, group = kind if isinstance(kind, tuple) else (None, kind)
        if v == word:
            out[k] = v
        elif isinstance(group, dict):
            if isinstance(v, dict):
                out[k] = _fields(v, group, f"{where}{k}.", bad, whole, names)
            else:
                bad.append(f"{where}{k}: must be an object {{...}}" + (f' or "{word}"' if word else ""))
        else:
            try:
                out[k] = group(v, names) if getattr(group, "names", False) else group(v)
            except ValueError as e:
                bad.append(f"{where}{k}: {e}")
    return out


def _merge(base, over, deep=True):
    """The object `over` of a JSON on top of `base`: objects field by field, anything else replaced. A design is replaced whole."""
    return base | {k: _merge(base[k], v, k != "designs") if deep and isinstance(v, dict) and isinstance(base.get(k), dict) else v
                   for k, v in over.items()}


class _Loaded(NamedTuple):
    signs: dict                         # {country: its signs}
    lineage: dict                       # {country: [itself, the one it inherits from, ...]}
    problems: list                      # what is wrong
    own: dict                           # {country: name} of those with signs of their own, not only inherited
    new_maps: dict                      # {country: its new_map block, with its name}
    sources: dict                       # {kind: {name: source}} of all the countries
    by_country: dict                    # {country: {kind: {name: source}}}
    world: dict                         # {option of config.py: source} of the places that no country serves


@functools.lru_cache(maxsize=None)
def _load(folder):
    """What the country.json of the folder say. A country with an error is left out; so are the signs of one that inherits
    from it."""
    raw, names, new, from_, bad, wrong = {}, {}, {}, {}, [], set()
    known = {kind: {} for kind in SOURCES}              # {name: country} of the sources
    where = lambda c: f"countries/{c}/{'sources' if c == WORLD else 'country'}.json: "
    at = lambda c: f"countries/{c}/signs.json: " if _PRESET.match(c) else where(c) + "signs."
    presets = sorted(d.name for d in folder.glob("_*") if _PRESET.match(d.name) and (d / "signs.json").is_file())
    for p in presets:
        mine = []
        try:
            raw[p] = _read(folder / p / "signs.json")
            _fields({k: v for k, v in raw[p].items() if k != "inherit"}, SIGNS, at(p), mine, whole=False)
        except SystemExit as e:
            mine.append(str(e))
        if mine:
            bad += mine
            wrong.add(p)
    for c in codes():
        f = folder / c / "country.json"
        if not f.is_file():
            continue
        try:
            spec = _read(f)
        except SystemExit as e:
            bad.append(str(e))
            wrong.add(c)
            continue
        mine = [f"{where(c)}{k}: unknown field (known: name, signs, sources, new_map)" for k in spec
                if k not in ("name", "signs", "sources", "new_map")]
        if not isinstance(spec.get("name"), str) or not spec["name"]:
            mine.append(f"{where(c)}name: must be the name of the country, in English")
        names[c] = spec.get("name")
        if PRESET in presets:                           # also a country that says nothing of its signs
            raw[c] = {"inherit": PRESET}
        if isinstance(spec.get("sources"), dict):
            from_[c] = _sources(spec["sources"], where(c) + "sources.", mine)
            for kind, some in from_[c].items():
                mine += [f"{where(c)}sources.{kind}.{n}: countries/{known[kind][n]} has a source with that name"
                         for n in some if n in known[kind]]
                known[kind] |= {n: known[kind].get(n, c) for n in some}
        elif "sources" in spec:
            mine.append(f"{where(c)}sources: must be an object {{...}}")
        if isinstance(spec.get("new_map"), dict):
            new[c] = _fields(spec["new_map"], NEW_MAP, where(c) + "new_map.", mine)
        elif "new_map" in spec:
            mine.append(f"{where(c)}new_map: must be an object {{...}}")
        if isinstance(spec.get("signs"), dict):
            _fields({k: v for k, v in spec["signs"].items() if k != "inherit"}, SIGNS, where(c) + "signs.", mine, whole=False)
            raw[c] = raw.get(c, {}) | spec["signs"]
        elif "signs" in spec:
            mine.append(f"{where(c)}signs: must be an object {{...}}")
        if mine:
            bad += mine
            wrong.add(c)
    reserve = {}
    if (folder / WORLD / "sources.json").is_file():
        mine, at_world = [], where(WORLD)
        try:
            spec = _read(folder / WORLD / "sources.json")
        except SystemExit as e:
            spec = {"sources": {}}
            mine.append(str(e))
        mine += [f"{at_world}{k}: unknown field (known: options, sources)" for k in spec if k not in ("options", "sources")]
        if isinstance(spec.get("sources"), dict):
            from_[WORLD] = _sources(spec["sources"], at_world + "sources.", mine)
            for kind, some in from_[WORLD].items():
                mine += [f"{at_world}sources.{kind}.{n}: countries/{known[kind][n]} has a source with that name"
                         for n in some if n in known[kind]]
                known[kind] |= {n: known[kind].get(n, WORLD) for n in some}
        else:
            mine.append(f"{at_world}sources: must be an object {{...}}")
        try:
            reserve = _options(spec.get("options", {}))
            mine += [f"{at_world}options: {o}: unknown source {n!r}" for kind, o in SOURCE_OPTION.items()
                     if (n := reserve.get(o)) and n not in known[kind]]
        except ValueError as e:
            mine.append(f"{at_world}options: {e}")
        if mine:
            bad += mine
            wrong.add(WORLD)
            reserve = {}
    ok = {c: spec for c, spec in from_.items() if c not in wrong}
    for c, msg in list(_unknown_names(ok, {c: spec for c, spec in new.items() if c not in wrong}, known)):
        bad.append(where(c) + msg)
        wrong.add(c)
    sources_ = {kind: {n: s for c, kinds in from_.items() if c not in wrong for n, s in kinds[kind].items()} for kind in SOURCES}
    for c, s in raw.items():
        up = s.get("inherit")
        if "inherit" in s and (not isinstance(up, str) or up not in raw.keys() | wrong):
            bad.append(f'{at(c)}inherit: must be the folder of a country with signs, like "IT", or of a preset, like "{PRESET}"')
            wrong.add(c)
    signs_, line, chains = {}, {}, {}
    for c in raw.keys() - wrong:
        chain = [c]
        while (up := raw.get(chain[-1], {}).get("inherit")) and up not in wrong and up not in chain:
            chain.append(up)
        if up == c:
            bad.append(f"{at(c)}inherit: goes round in a circle ({' -> '.join([*chain, c])})")
        if not up:                                      # else, a circle, or an error in one of the others: said there
            chains[c] = chain
    for c, chain in sorted(chains.items(), key=lambda kv: len(kv[1])):          # the ones inherited from, first
        if wrong & set(chain):
            continue
        merged, mine = {}, []
        for x in reversed(chain):
            merged = _merge(merged, {k: v for k, v in raw[x].items() if k != "inherit"})
        palette, unclear = _palette(merged.get("colors", {}))
        rule, unsure = _rule(merged.get("measures", {}))
        mine += [f"{at(c)}colors.{m}" for m in unclear] + [f"{at(c)}measures.{m}" for m in unsure]
        got = {} if mine else _fields(merged, SIGNS, at(c), mine, whole=c not in presets, names=_Names(palette, rule))
        if not mine:
            find = lambda name: next((f for x in chain if (f := folder / x / name).is_file()), None)
            if got["font"]:
                got["font"], name = find(got["font"]), got["font"]
                mine += [] if got["font"] else [f"{at(c)}font: there is no file {name!r} in the folder of the country"]
            mine += [at(c) + m for m in _solve_signs(got, raw[c].get("designs", {}) if c not in presets else (), find)]
        if mine:
            bad += mine
            wrong.add(c)
        else:
            del got["colors"], got["measures"], got["shapes"]            # already in each field
            signs_[c.lower()], line[c.lower()] = got, [x.lower() for x in chain if x not in presets]
    own = {c.lower(): names[c] for c, s in raw.items() if c in names and c.lower() in signs_ and s.keys() - {"inherit"}}
    new_maps_ = {c.lower(): dict(name=names[c], **new[c]) for c in new if c not in wrong}
    by_country = {c.lower(): kinds for c, kinds in from_.items() if c not in wrong}
    return _Loaded(signs_, line, sorted(bad), own, new_maps_, sources_, by_country, reserve)


def problems():
    """What is wrong in the country.json files, one line each with the file and the field. It reads them again, and does not
    stop: the app shows it. A country with an error counts as one without signs and without new_map."""
    _load.cache_clear()
    return _load(COUNTRIES_DIR).problems or _panel_problems()


def check():
    """Stops if there is something wrong in a country.json."""
    bad = _load(COUNTRIES_DIR).problems
    if bad:
        raise SystemExit("\n".join(bad))


def with_signs():
    """Countries with a country.json, sorted: all of them have signs, their own, those of another or those of the preset."""
    return sorted(c for c in _load(COUNTRIES_DIR).signs if c[0] != "_")


def own_signs():
    """{country: name} of those with signs of their own, not only those of another, by name."""
    return dict(sorted(_load(COUNTRIES_DIR).own.items(), key=lambda kv: kv[1]))


def new_maps():
    """{country: dict(name, area, priority, crs, options, notes, zones)} of those with a new_map block, alphabetical. An
    area is a list of polygons [(longitude, latitude)]. Do not change it: it is shared."""
    return _load(COUNTRIES_DIR).new_maps


def sources(kind):
    """{name: source} of a kind ("elevation", "orthophoto", "buildings") of all the countries, by name. Do not change them:
    they are shared."""
    return dict(sorted(_load(COUNTRIES_DIR).sources[kind].items()))


def sources_of(code, kind):
    """Names of the sources of a kind in the file of a country (code "es")."""
    return sorted(_load(COUNTRIES_DIR).by_country.get(code, {}).get(kind, {}))


def world(kind):
    """Name of the source of a kind for a place that no country serves (countries/_world), or None."""
    return _load(COUNTRIES_DIR).world.get(SOURCE_OPTION[kind])


def source(kind, value):
    """The source that an option of config.py says (SOURCE_OPTION): the name of one of a country, or, for the elevation, a
    dict with the fields of one. It stops if there is none, or something wrong in it or in a country.json."""
    check()
    option = SOURCE_OPTION[kind]
    known = sources(kind)
    if isinstance(value, str) and value in known:
        return known[value]
    if not isinstance(value, dict):
        raise SystemExit(f"{option}: unknown source {value!r} (known: {', '.join(known)}; or a dict of your own, "
                         "docs/data-sources.md)")
    bad = []
    host = re.sub(r"^\w+://|[/?].*", "", str(value.get("url")))
    got = _fields(dict(label=host, credit=f"Relief © {host}") | value, SOURCES[kind], option + ": ", bad)
    bad += [] if bad else _source_problems(got, option + ": ")
    for field in ("fallback", "filler"):
        if not bad and got.get(field) and got[field] not in known:
            bad.append(f"{option}: {field}: unknown source {got[field]!r} (known: {', '.join(known)})")
    if bad:
        raise SystemExit("\n".join(bad))
    return got


def signs(country):
    """Fields of the signs of a country (SIGNS) with all it inherits; colours as (r, g, b, a). "designs": {name: what
    sign_design.draw() takes, or None}, only those it uses. A country without a folder, or PRESET (place not known), has
    those of the preset. Do not change it: it is shared."""
    check()
    known = _load(COUNTRIES_DIR).signs
    return known[country if country in known else PRESET]


def lineage(country):
    """The country and those it inherits its signs from, the nearest first."""
    return _load(COUNTRIES_DIR).lineage.get(country, [country])


# ------------------------------------------------------------------------------ panels and images
def _panel(spec, code):
    """A panel as the drawing code wants it, with the country of its code (to look for its images)."""
    country = code[:2]
    spec["country"] = country
    if "size" in spec:
        spec["size"] = tuple(spec["size"])
    if "row" in spec:
        spec["row"].setdefault("shield", code + ".png")
        spec["row"]["country"] = country
    return spec


def lift(design):
    """m from the ground to the bottom edge of the plate of a design; 0 or less: on the ground, without post."""
    m = design["mount"]
    return -(m["sink"] or 0.0) if m["on"] == "ground" else m["height"]


def panel_parts(spec):
    """The plates that a panel is made of, from the top down: itself, or its rows. Each with its style, country and texts."""
    rows = spec.get("rows") or ([spec["row"]] if "row" in spec else [spec])
    out = []
    for r in rows:
        style = r.get("style") or spec.get("style") or "green"      # the only style of the rows, before they could have another
        if r.get("big_bottom") and not style.endswith("_big"):      # its name before the styles were designs
            style += "_big"
        out.append(dict(r, style=style, country=r.get("country") or spec.get("country")))
    return out


def panel_design(style, country=None):
    """The design panel_<style> of a panel: that of its country, or of the preset, or of any other country with it (a panel of
    a map does not say of which country it is). It stops if there is none."""
    check()
    known, name = _load(COUNTRIES_DIR).signs, PANEL + style
    for c in ((country or PRESET).lower(), PRESET, *known):
        if known.get(c) and known[c]["designs"].get(name):
            return known[c]["designs"][name]
    styles = sorted({n[len(PANEL):] for sg in known.values() for n in sg["designs"] if n.startswith(PANEL)})
    raise SystemExit(f"region signs: there is no style {style!r} for a panel (known: {', '.join(styles)}); a new one is a design "
                     f"{name!r} in the country.json of its country")


def _panel_problems():
    """What is wrong in the panels of countries/: a style or an image that does not exist, or a text that its design does not write."""
    bad = []
    for code, f in _files().items():
        where = f.relative_to(COUNTRIES_DIR.parent).as_posix()
        for part in panel_parts(_panel(_read(f), code)):
            try:
                texts = panel_design(part["style"], part["country"])["texts"]
            except SystemExit as e:
                bad.append(f"{where}: {e}")
                continue
            bad += [f"{where}: {k}: the design {PANEL}{part['style']} does not write it (it has: {', '.join(sorted(texts))})"
                    for k, v in part.items() if isinstance(v, str) and k not in ("style", "country") and k not in texts]
    return bad


def _json_files(folder):
    """{code: file} of the panels named after their code in a folder."""
    return {f.stem: f for f in sorted(folder.glob("*.json")) if _CODE.match(f.stem)} if folder.is_dir() else {}


def codes():
    """Codes of the countries with a folder, sorted."""
    if not COUNTRIES_DIR.is_dir():
        return []
    return sorted(d.name for d in COUNTRIES_DIR.iterdir() if d.is_dir() and _COUNTRY.match(d.name))


def _files():
    """{code: file} of the panels of countries/."""
    out = {}
    for c in codes():
        entry = COUNTRIES_DIR / c / "entry.json"
        if entry.is_file():
            out[c] = entry
        out |= {k: f for k, f in _json_files(COUNTRIES_DIR / c / "regions").items() if k.startswith(c + "-")}
    return out


def _home(code):
    """Where the panel of a code goes in countries/."""
    return f"countries/{code[:2]}/" + ("entry.json" if len(code) == 2 else f"regions/{code}.json")


def _shipped(path):
    """Is it a file of signs/regions/ as AssettoMapper shipped it? (JSON: same content, whatever its layout.)"""
    data = (json.dumps(_read(path), sort_keys=True, ensure_ascii=False).encode() if path.suffix == ".json"
            else path.read_bytes())
    return _SHIPPED.get(path.name) == hashlib.sha256(data).hexdigest()


def _common():
    """(catalogue of countries/ and of what is the user's own in signs/regions/, {code: file of countries/})."""
    files = _files()
    cat = {code: _panel(_read(f), code) for code, f in files.items()}
    for code, f in _json_files(LEGACY_DIR).items():
        if code not in cat and not _shipped(f):
            cat[code] = _panel(_read(f), code)
    return cat, files


def catalog(map_dir=None):
    """{code: panel} of every panel; those of map_dir/signs/ win."""
    cat = _common()[0]
    if map_dir:
        cat |= {code: _panel(_read(f), code) for code, f in _json_files(Path(map_dir) / "signs").items()}
    return cat


def panel(code, map_dir=None):
    """The panel of a code, or None."""
    return catalog(map_dir).get(code)


def _image_dirs(country):
    """Folders of countries/ with images: those of `country` first."""
    all_ = codes()
    order = ([country] if country in all_ else []) + [c for c in all_ if c != country]
    return [d for c in order for d in (COUNTRIES_DIR / c / "regions", COUNTRIES_DIR / c)]


def image(name, country=None, map_dir=None):
    """Path of the image `name` of a panel of `country`, or None. Looked for in map_dir/signs/, the folder of the
    country, those of the others and signs/regions/."""
    dirs = ([Path(map_dir) / "signs"] if map_dir else []) + _image_dirs(country) + [LEGACY_DIR]
    return next((d / name for d in dirs if (d / name).is_file()), None)


def legacy_notes():
    """One line for each file of signs/regions/ that AssettoMapper did not ship: what to do with it."""
    if not LEGACY_DIR.is_dir():
        return []
    cat, files = _common()
    panels = _json_files(LEGACY_DIR)
    images = [f for f in sorted(LEGACY_DIR.iterdir()) if f.suffix.lower() in _IMAGES]
    notes = []
    for f in [*panels.values(), *images]:
        if _shipped(f):
            continue
        old = f"signs/regions/{f.name}"
        if f.suffix == ".json":
            new = files.get(f.stem)
            move = _home(f.stem)
        else:
            new = next((d / f.name for d in _image_dirs(None) if (d / f.name).is_file()), None)
            users = sorted(p["country"] for p in cat.values()
                           if f.name in (p.get("shield"), p.get("image"), p.get("row", {}).get("shield")))
            move = f"countries/{users[0]}/regions/" if users else "maps/<id>/signs/"
        if new:
            notes.append(f"{old} is no longer used ({new.relative_to(COUNTRIES_DIR.parent).as_posix()} wins): "
                         "to keep yours, put it in maps/<id>/signs/")
        else:
            notes.append(f"{old} is still read, for now: move it to {move}")
    return notes
