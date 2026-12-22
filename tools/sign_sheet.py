"""Picture with all the signs of a country, and its region signs, at the same scale and with their names, without building any map: to see a sign while
you write it in countries/ (countries/README.md).

Usage:  .venv\\Scripts\\python.exe tools\\sign_sheet.py ES [FR ...] [--out <folder>]
Writes signs_<country>.png in the folder (default: maps/<active map>/out). A country without a folder has the signs of the
preset, and so has "_europe". What is wrong in the files of countries/ is said instead.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

import countries
import region_signs
import sign_art as art
import sign_text

PX = 150                                # px per metre
WIDE, GAP, TEXT = 1900, 26, 15          # px: width of the picture, between signs, letters under them
TOWNS = "Villarejo del Monte", "Villafría / Ibarrondo"
ROADS = [("A-1", "primary"), ("N-123", "primary"), ("M-501", "primary"), ("AV-P-703", "secondary"), ("D 45", "tertiary"), ("SP25", "tertiary")]


def keys(c):
    """The keys of a sample of all the signs of a country, by groups."""
    sg = countries.signs(c)
    speed, away = (lambda v: sign_text.speed_text(v, c)), (lambda m: sign_text.length_text(m, c))
    rest = dict(adv=[speed(40), speed(100)], len=[away(1500)], dist=[sign_text.section_text(16000, c)], radar=[speed(70), speed(100)])
    fixed = [art.key(k, c, *([r] if r else [])) for k in countries.FIXED if sg["designs"].get(k) for r in rest.get(k, [""])]
    km = []
    if sg["km_post"]:
        kms = [7] + [e["km"] for e in sg["km_post"]["every"] or ()] + [1240]
        km = list(dict.fromkeys(art.km_key(c, ref, n, cls) for ref, cls in ROADS for n in kms))
    panels = [art.key(k, name) for name in art.chevron_sizes(c) for k in ("chev_l", "chev_r")]
    places = [art.key(k, c, t) for t in TOWNS for k in ("town", "townend")]
    places += [f"pass:{c}:Puerto del Collado Alto|1773", f"pass:{c}:Puerto de Peñarrubia / Harrigorriko mendatea|616"]
    art.SPECS[f"arr:{c}:R"] = ("arrow", dict(country=c, side="R", ref="N-123", cls="primary",
                                             lines=[("Fuentesauce", 12000), ("Ciudad del Valle", 45000)]))
    art.SPECS[f"arr:{c}:L"] = ("arrow", dict(country=c, side="L", ref="Belvedere", lines=[("Poggiorosso", 3000)]))
    art.SPECS[f"pre:{c}:t"] = ("pre", dict(country=c, branches=[
        dict(th=-90, ref="M-456", cls="secondary", names=["Navalosa del Campo"]),
        dict(th=0, ref="M-123", cls="primary", names=["Los Pinares", "Ciudad del Valle"]),
        dict(th=80, ref="", names=["Santa María del Arroyo"])]))
    art.SPECS[f"pre:{c}:r"] = ("pre", dict(country=c, ring=True, branches=[
        dict(th=-100, ref="SP25", cls="primary", names=["La Fonte"]),
        dict(th=10, ref="SP30b", cls="secondary", names=["Poggiorosso", "Porto Chiaro"]),
        dict(th=110, ref="", names=["Marina di Valle"])]))
    return [g for g in (fixed, panels, km, places, [f"arr:{c}:R", f"arr:{c}:L", f"pre:{c}:t", f"pre:{c}:r"]) if g]


def sheet(c):
    """The picture (RGB) of the signs of a country."""
    groups = keys(c)
    A = art.draw_atlas([k for g in groups for k in g])
    pics, sizes = A.pictures(), dict(A.size)
    panels = [k for k in region_signs.CATALOG if k[:2].lower() == c]
    for k in panels:
        spec = region_signs.spec_of(f"auto:{k}" if "row" in region_signs.CATALOG[k] else k)
        lost = [n for n in region_signs.images_of(spec) if not n.exists()]
        if lost:                                           # it is not placed either
            print(f"{k}: left out, there is no image {', '.join(n.name for n in lost)}")
            continue
        pics[k], sizes[k] = region_signs.draw_panel(spec), region_signs.size_of(spec)
    groups += [g for g in [[k for k in panels if k in pics]] if g]
    font = sign_text.font(TEXT, c)
    placed, y = [], GAP
    for g in groups:                                       # rows from left to right, on the same ground
        rows, x = [[]], GAP
        for k in g:
            w, h = (max(1, round(v * PX)) for v in sizes[k])
            label = k.replace(f":{c}", "", 1).split(":", 1)[-1] if k.startswith("km") else k.replace(f":{c}", "", 1)
            wide = max(w, int(art.probe_len(label, font)))
            if x + wide > WIDE - GAP and rows[-1]:
                rows.append([]); x = GAP
            rows[-1].append((k, label, x, w, h)); x += wide + GAP
        for row in rows:
            y += max(h for *_, h in row)
            placed += [(k, label, x, y - h, w, h) for k, label, x, w, h in row]
            y += TEXT + GAP
    im = Image.new("RGB", (WIDE, y), (120, 140, 120))
    d = ImageDraw.Draw(im)
    for k, label, x, top, w, h in placed:
        pic = pics[k].resize((w, h), Image.LANCZOS)
        im.paste(pic, (x, top), pic)
        d.text((x, top + h + 4), label, font=font, fill=(255, 255, 255))
    return im


def main():
    args = sys.argv[1:]
    out = Path(args.pop(args.index("--out") + 1)) if "--out" in args else None
    names = [a.lower() for a in args if not a.startswith("--")]
    if not names:
        raise SystemExit(__doc__)
    countries.check()
    if out is None:
        import mapcfg as M
        out = M.OUT
    out.mkdir(parents=True, exist_ok=True)
    for c in names:
        f = out / f"signs_{c.strip('_')}.png"
        sheet(c).save(f)
        print(f)


if __name__ == "__main__":
    main()
