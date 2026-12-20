"""Checks cover.py (the cover photo of a map) with invented images; no map, no build, a few seconds.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_cover.py
"""
from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path

from PIL import Image

sys.path[:0] = [str(Path(__file__).resolve().parent)]
import cover  # noqa: E402

bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


def img(w, h, fmt="JPEG", exif=None):
    b = io.BytesIO()
    im = Image.new("RGB", (w, h), (200, 80, 40))
    im.paste((20, 20, 220), (w // 2 - 10, 0, w // 2 + 10, h))       # a blue stripe in the middle: the crop must keep it
    kw = {"exif": exif} if exif else {}
    im.save(b, fmt, **kw)
    return b.getvalue()


def refused(data, word, msg):
    with tempfile.TemporaryDirectory() as t:
        try:
            cover.import_photo(data, Path(t) / "covers")
            check(False, msg)
        except cover.CoverError as e:
            check(word in str(e) and not (Path(t) / "covers" / cover.MAP_COVER).exists(), f"{msg}: {e}")


def stored(data):
    with tempfile.TemporaryDirectory() as t:
        c = Path(t) / "covers"
        r = cover.import_photo(data, c)
        im = Image.open(c / cover.MAP_COVER)
        return r, im.size, sorted(p.name for p in c.iterdir()), im.convert("RGB").getpixel((im.width // 2, 5))


r, size, files, mid = stored(img(2400, 1350))
check(size == (1920, 1080) and files == ["cover.jpg"] and not r["cropped"], f"16:9 photo: {size}, no leftovers {files}")
check(mid[2] > 150, "the middle stripe survives the resize")
r, size, _, mid = stored(img(2000, 1500, "PNG"))
check(size == (1920, 1080) and r["cropped"] and mid[2] > 150, f"4:3 PNG cropped around the centre: {size}")
r, size, _, _ = stored(img(1400, 900, "WEBP"))
check(size == (1280, 720), f"small photo is not enlarged to 1920: {size}")
r, size, _, _ = stored(img(3000, 1300))
check(size == (1920, 1080), f"21:9 photo: {size}")
ex = Image.Exif(); ex[274] = 6                                      # orientation: rotate 90 degrees to view it
r, size, _, _ = stored(img(1500, 2400, exif=ex.tobytes()))          # stored sideways, shows as 2400 x 1500
check(size == (1920, 1080) or size == (1280, 720), f"phone photo with orientation is read as landscape: {size}")

refused(img(1000, 560), "too small", "below 1280 x 720")
refused(img(1500, 2400), "portrait", "portrait photo")
refused(img(1800, 1700), "nearly square", "square photo")
refused(img(4000, 1200), "too wide", "panorama")
refused(img(1500, 1000, "BMP"), "not supported", "BMP")
refused(b"not an image at all", "not an image", "garbage")
refused(img(1600, 900)[:3000], "damaged", "truncated file")
refused(b"", "empty", "empty file")
refused(b"\0" * (cover.MAX_BYTES + 1), "limit", "file too big")

with tempfile.TemporaryDirectory() as t:
    c = Path(t)
    check(cover.find(c, "a") is None, "no cover: none")
    (c / "cover.jpg").write_bytes(b"x")
    check(cover.find(c, "a") == c / "cover.jpg", "map cover is the fallback")
    (c / "a.jpg").write_bytes(b"x")
    check(cover.find(c, "a") == c / "a.jpg" and cover.find(c, "b") == c / "cover.jpg", "own cover wins")
    Image.new("RGB", (1000, 1000)).save(c / "sq.jpg"); Image.new("RGB", (3000, 1000)).save(c / "wide.jpg")
    check(cover.fit(c / "sq.jpg", (1280, 720)).size == (1280, 720) and cover.fit(c / "wide.jpg", (1280, 720)).size == (1280, 720),
          "fit gives 16:9 from square and wide images (a wide one used to be squashed)")
    check(cover.remove(c) and not (c / "cover.jpg").exists() and not cover.remove(c), "remove")

print("FAILED" if bad else "all ok")
sys.exit(1 if bad else 0)
