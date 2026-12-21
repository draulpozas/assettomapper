"""Countries (countries/<ISO>/): the only module that knows where their files are (format: countries/README.md).

  countries/<ISO>/country.json   name of the country and what its signs look like (signs(), with inheritance)
  countries/<ISO>/entry.json     panel of the entry to the country; its code is the name of the folder
  countries/<ISO>/regions/       panels <ISO>-<...>.json of its regions and provinces, and their images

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

ROOT = Path(__file__).resolve().parents[1]
COUNTRIES_DIR = ROOT / "countries"
LEGACY_DIR = ROOT / "signs" / "regions"
_COUNTRY = re.compile(r"^[A-Z]{2}$")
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
DEFAULT = "es"                          # signs of a place whose country is not known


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
        raise ValueError('must be a list of texts, like ["A-", "AP-"]')
    return tuple(v)


def _one_of(*names):
    def check(v):
        if v not in names:
            raise ValueError("must be " + " or ".join(f'"{n}"' for n in names))
        return v
    return check


def _colour(v):
    if not isinstance(v, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
        raise ValueError('must be a colour, like "#C8141E"')
    return (*bytes.fromhex(v[1:]), 255)


def _size(v):
    if not isinstance(v, list) or len(v) != 2 or not all(_number(x) for x in v):
        raise ValueError("must be [width, height] in metres")
    return tuple(v)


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


def _rules(v):
    if not isinstance(v, list) or not v or not all(isinstance(r, dict) for r in v):
        raise ValueError("must be a list of rules {...}")
    bad = []
    out = [_fields(r, RULE, f"rule {k + 1}: ", bad) for k, r in enumerate(v)]
    plain = [not (r.keys() & {"prefix", "class"}) for r in v]
    if any(plain[:-1]) or not plain[-1]:
        bad.append("the last rule, and only that one, has neither prefix nor class")
    if bad:
        raise ValueError("; ".join(bad))
    return out


# Fields of "signs": name -> (type, default). A type that is a dict is a group of fields; (word, group) admits also the
# word alone. They are explained in countries/README.md.
SIGNS = {
    "vmax": (_number, REQUIRED),
    "vmax_town": (_number, 50),
    "decimal": (_text, ","),
    "thousands": (_text, ""),
    "speed_camera_signs": (_flag, False),
    "km_post": ({"head": (("road", PLATE), REQUIRED)}, None),
    "chevron": (PLATE | {"kind": (_one_of("tb", "module"), REQUIRED), "size": (_size, REQUIRED), "outline": (_colour, None)},
                REQUIRED),
    "town": (PLATE | {"frame": (_colour, REQUIRED), "frame_width": (_number, 0.022), "radius": (_number, 0.03),
                      "upper": (_flag, False), "bar": (_colour, REQUIRED), "end": (_one_of("down", "up"), REQUIRED)}, REQUIRED),
    "pass": (PLATE | {"icon": (_flag, True), "radius": (_number, 0.04), "wrap": (_number, 0), "ele_size": (_number, 0.85),
                      "ele_text": (_ele_text, "{} m"), "names": (_words, ("name",))}, REQUIRED),
    "direction": (PLATE | {"border": (_one_of("edge", "line"), REQUIRED)}, REQUIRED),
    "road_codes": ({"pattern": (_pattern, re.compile(r"[A-Z]{1,4}(-[A-Z]{1,3})?[- ]?\d")), "outline": (_colour, None),
                    "colors": (_rules, REQUIRED)}, REQUIRED),
}


def _fields(raw, spec, where, bad, whole=True):
    """The fields of an object of the JSON, converted and with the defaults of the ones left out. What is wrong goes to the
    list bad, with `where` before the name of the field. whole=False: a file that inherits, where any field may be missing."""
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
                out[k] = _fields(v, group, f"{where}{k}.", bad, whole)
            else:
                bad.append(f"{where}{k}: must be an object {{...}}" + (f' or "{word}"' if word else ""))
        else:
            try:
                out[k] = group(v)
            except ValueError as e:
                bad.append(f"{where}{k}: {e}")
    return out


def _merge(base, over):
    """The object `over` of a JSON on top of `base`: objects field by field, anything else replaced."""
    return base | {k: _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
                   for k, v in over.items()}


@functools.lru_cache(maxsize=None)
def _load(folder):
    """({country: its signs}, {country: [itself, the one it inherits from, ...]}, [what is wrong]). A country with an error,
    or that inherits from one, is left out."""
    raw, bad, wrong = {}, [], set()
    where = "countries/{}/country.json: ".format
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
        mine = [f"{where(c)}{k}: unknown field (known: name, signs)" for k in spec if k not in ("name", "signs")]
        if not isinstance(spec.get("name"), str) or not spec["name"]:
            mine.append(f"{where(c)}name: must be the name of the country, in English")
        if isinstance(spec.get("signs"), dict):
            raw[c] = spec["signs"]
            _fields({k: v for k, v in raw[c].items() if k != "inherit"}, SIGNS, where(c) + "signs.", mine, whole=False)
        elif "signs" in spec:
            mine.append(f"{where(c)}signs: must be an object {{...}}")
        if mine:
            bad += mine
            wrong.add(c)
    for c, s in raw.items():
        up = s.get("inherit")
        if "inherit" in s and (not isinstance(up, str) or up not in raw.keys() | wrong):
            bad.append(f'{where(c)}signs.inherit: must be the folder of a country with signs, like "IT"')
            wrong.add(c)
    signs_, line = {}, {}
    for c in raw.keys() - wrong:
        chain = [c]
        while (up := raw.get(chain[-1], {}).get("inherit")) and up not in wrong and up not in chain:
            chain.append(up)
        if up == c:
            bad.append(f"{where(c)}signs.inherit: goes round in a circle ({' -> '.join([*chain, c])})")
        if up:                                          # a circle, or an error in one of the others: said there
            continue
        merged, mine = {}, []
        for x in reversed(chain):
            merged = _merge(merged, {k: v for k, v in raw[x].items() if k != "inherit"})
        got = _fields(merged, SIGNS, where(c) + "signs.", mine)
        bad += mine
        if not mine:
            signs_[c.lower()], line[c.lower()] = got, [x.lower() for x in chain]
    return signs_, line, sorted(bad)


def problems():
    """What is wrong in the country.json files, one line each with the file and the field. It reads them again, and does not
    stop: the app shows it. A country with an error counts as one without signs."""
    _load.cache_clear()
    return _load(COUNTRIES_DIR)[2]


def check():
    """Stops if there is something wrong in a country.json."""
    bad = _load(COUNTRIES_DIR)[2]
    if bad:
        raise SystemExit("\n".join(bad))


def with_signs():
    """Countries that have signs, their own or inherited, sorted."""
    return sorted(_load(COUNTRIES_DIR)[0])


def signs(country):
    """Fields of the signs of a country (SIGNS) with its inheritance and defaults; colours as (r, g, b, a). Do not change
    it: it is shared."""
    check()
    return _load(COUNTRIES_DIR)[0][country]


def lineage(country):
    """The country and those it inherits its signs from, the nearest first."""
    return _load(COUNTRIES_DIR)[1][country]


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
