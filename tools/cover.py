"""Cover photo of a map: what Content Manager shows (ui/<layout>/preview.png) and what CSP's loading screen shows
(extension/backgrounds/*.jpg).

`maps/<id>/covers/<layout>.jpg` is the cover of one layout; `maps/<id>/covers/cover.jpg` is the cover of the whole map,
used by every layout that has none of its own. The app writes `cover.jpg` from a photo of the user (`import_photo`),
which has to be a picture that survives being shown at 16:9: see the limits below.

No map is loaded here: every function takes the folder, so the app can call it for any map.
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageOps

MAP_COVER = "cover.jpg"          # the cover of the whole map, inside covers/
MAX_BYTES = 25 * 1024 * 1024     # the uploaded file
MAX_PIXELS = 100_000_000         # decoded size: a small file can hold a huge image
MIN_W, MIN_H = 1280, 720         # CM's preview is 1280 x 720 and CSP's background is 1920 x 1080: less looks blurred
MIN_ASPECT, MAX_ASPECT = 4 / 3, 2.4   # outside this range, cropping to 16:9 would cut away most of the photo
FORMATS = {"JPEG", "PNG", "MPO", "WEBP"}   # MPO = what some cameras and phones call a JPEG
OUT_SIZE = (1920, 1080)          # what is stored: the biggest size either consumer uses


class CoverError(ValueError):
    """The photo cannot be used; the text says why (it is shown to the user)."""


def find(covers: Path, layout: str) -> Path | None:
    """The cover of a layout: its own, else the one of the map, else none."""
    for n in (f"{layout}.jpg", MAP_COVER):
        if (covers / n).is_file():
            return covers / n
    return None


def fit(path: Path, size: tuple[int, int]) -> Image.Image:
    """The image as RGB, cropped around its centre to 16:9 (either way: higher or wider) and resized to `size`."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    w, h = im.size
    if w * 9 > h * 16:                               # wider than 16:9: cut the sides
        nw = h * 16 // 9
        im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    elif w * 9 < h * 16:                             # higher: cut top and bottom
        nh = w * 9 // 16
        im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    return im.resize(size, Image.LANCZOS)


def import_photo(data: bytes, covers: Path) -> dict:
    """Checks the photo and stores it as covers/cover.jpg (16:9, at most 1920 x 1080, JPEG, no metadata).
    Raises CoverError with the reason if it does not do."""
    if not data:
        raise CoverError("the file is empty")
    if len(data) > MAX_BYTES:
        raise CoverError(f"the file is {len(data) / 2**20:.0f} MB; the limit is {MAX_BYTES >> 20} MB")
    try:
        im = Image.open(io.BytesIO(data))
        fmt = im.format
        im.verify()                                  # truncated or corrupt files fail here, before decoding
        im = Image.open(io.BytesIO(data))            # verify() leaves the image unusable: open it again
    except Exception:                                # noqa: BLE001 — PIL raises many kinds
        raise CoverError("this is not an image I can read (use JPEG, PNG or WebP)") from None
    if fmt not in FORMATS:
        raise CoverError(f"{fmt} is not supported; use JPEG, PNG or WebP")
    if im.width * im.height > MAX_PIXELS:
        raise CoverError(f"{im.width} x {im.height} px is too large (limit {MAX_PIXELS // 10**6} megapixels): shrink it first")
    try:
        im = ImageOps.exif_transpose(im).convert("RGB")   # decodes it; the orientation of phone photos is in the metadata
    except Exception:                                # noqa: BLE001 — a truncated file only fails here
        raise CoverError("the file is damaged or incomplete: this is not an image I can read") from None
    w, h = im.size
    if w < MIN_W or h < MIN_H:
        raise CoverError(f"{w} x {h} px is too small: at least {MIN_W} x {MIN_H} px, or it looks blurred in the game")
    ratio = w / h
    if ratio < MIN_ASPECT:
        raise CoverError(f"the photo is {'portrait' if ratio < 1 else 'nearly square'} ({w} x {h}): the cover is 16:9 and "
                         "most of it would be cut away. Use a landscape photo (4:3 or wider)")
    if ratio > MAX_ASPECT:
        raise CoverError(f"the photo is too wide ({w} x {h}): the cover is 16:9 and the sides would be cut away. "
                         "Use one no wider than about 21:9")
    covers.mkdir(parents=True, exist_ok=True)
    tmp = covers / (MAP_COVER + ".tmp")
    im.save(tmp, format="JPEG", quality=95)          # orientation applied and metadata gone; fit() then crops it
    cw = min(w, h * 16 // 9)                         # width of the 16:9 crop: never enlarged beyond what the photo has
    try:
        fit(tmp, OUT_SIZE if cw >= OUT_SIZE[0] else (MIN_W, MIN_H)).save(covers / MAP_COVER, format="JPEG", quality=92)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(width=w, height=h, cropped=abs(ratio - 16 / 9) > 0.01)


def remove(covers: Path) -> bool:
    p = covers / MAP_COVER
    if p.exists():
        p.unlink()
        return True
    return False
