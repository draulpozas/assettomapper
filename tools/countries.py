"""Countries (countries/<ISO>/): the only module that knows where their files are (format: countries/README.md).

  countries/<ISO>/entry.json     panel of the entry to the country; its code is the name of the folder
  countries/<ISO>/regions/       panels <ISO>-<...>.json of its regions and provinces, and their images

A map's own signs/ folder (map_dir/signs/) wins over them. The former common folder signs/regions/ is still read for
what AssettoMapper did not ship there (legacy_notes() says what to do with it). This module does not import mapcfg: it
is meant to be used without an active map too.
"""
from __future__ import annotations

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
