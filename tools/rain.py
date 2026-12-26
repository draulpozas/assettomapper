"""Rain of CSP (RainFX): what each material does when it is wet, and where it does not rain. Sections of ext_config.ini.

CSP makes the puddles itself, in the low areas of the relief: here it is only told which materials can have them.
Sources: CSP wiki, "Tracks - RainFX"; the idea of the groups by material comes from RAIN_GROUPS of maptotrack (MIT).

    classify(name)              groups of a material of the track
    rain_fx(names)              [RAIN_FX]
    boxes(strokes)              roofs of tunnels, galleries and covered viaducts: [(name, 4 corners x, y, z)], local m
    save(boxes), load()         in build/dry_boxes.json, for relayout.py
    occluders(boxes, L)         [TRACK_OCCLUDER_BOX_...]
"""
from __future__ import annotations

import json
import re

import numpy as np

import mapcfg as M

# PUDDLES: puddles (their physics too); only for what lies on the road. SOAKING: gets twice as dark. SMOOTH: does not get dark
# and has drops on it. ROUGH: no reflections (without it the grass shines). LINES: slippery paint. LINES_FILTER: the same, but
# only the bright parts of the texture (the edge lines are painted in the texture of the carriageway).
GROUPS = ("PUDDLES", "SOAKING", "SMOOTH", "ROUGH", "LINES", "LINES_FILTER")

# The first one that matches the whole name decides. () = on purpose in none: CSP's default (a little darker, some shine).
RULES = [(re.compile(p), g) for p, g in (
    # inside the tunnels: dry
    (r"svz_road_.*_tun|svz_str_tunnel.*", ()),
    # carriageway and what is painted or stuck on it (the overlays too: otherwise they would show dry over a puddle)
    (r"svz_road_.*_[ew]_a\d+", ("PUDDLES", "SOAKING", "LINES_FILTER")),
    (r"svz_road_.*|svz_asphalt_plain|svz_decals|svz_worn", ("PUDDLES", "SOAKING")),
    (r"svz_center|svz_center_worn|svz_marks|svz_hatch", ("PUDDLES", "LINES")),
    (r"svz_kerb|svz_paving", ("PUDDLES",)),
    # ground: with grass, and bare earth (darker, but matt like the grass around it)
    (r"svz_terrain_.*|svz_horizon_.*", ("ROUGH",)),
    (r"svz_nograss_.*", ("SOAKING", "ROUGH")),
    (r"svz_talud_.*|svz_rock_.*", ("SOAKING",)),
    # vegetation
    (r"svz_trees|svz_scrub|svz_vines|svz_leaves|svz_bar_(hedge|leaves)", ("ROUGH",)),
    # metal, glass and plastic
    (r"svz_guardrail|svz_delineator|svz_studs|svz_signs|svz_region_signs|svz_lamp_.*|svz_pw_(lattice|steel|insulator)|svz_str_panel"
     r"|svz_(rs|bar)_(mesh|gate|paint|wire|bars)", ("SMOOTH",)),
    # concrete, stone and wood
    (r"svz_concrete|svz_str_.*|svz_stone_rail|svz_pw_.*|svz_rs_.*|svz_bar_.*", ("SOAKING",)),
    # houses; the water has its own material of CSP
    (r"svz_bld_.*|svz_water|svz_sea", ()),
)]

# families with one material per 1 km block, all of them in the same groups: one entry with CSP's wildcard
FAMILIES = ("svz_terrain_", "svz_horizon_", "svz_nograss_", "svz_talud_", "svz_rock_")

FILE = "dry_boxes.json"
BOX_LEN = 200.0      # m: longest box over a covered stretch
BOX_SAG = 0.5        # m that the road can leave the straight line of its box, sideways or in height
BOX_OVER = 0.3       # m of the box over the roof
BOX_SIDE = 0.1       # m of the box beyond each wall
BOX_END = 1.0        # m beyond each end: there are 2 m between a tunnel and the gallery that follows it


def classify(name):
    """Groups of a material; None if no rule knows it."""
    return next((g for p, g in RULES if p.fullmatch(name)), None)


def rain_fx(names):
    names = sorted(set(names))
    out = ["", "[RAIN_FX]"]
    for g in GROUPS:
        mats = [n for n in names if g in (classify(n) or ())]
        mats = dict.fromkeys(next((f + "?" for f in FAMILIES if n.startswith(f)), n) for n in mats)
        if mats:
            out.append(f"{g}_MATERIALS = {', '.join(mats)}")
    return "\n".join(out) + "\n"


def _sag(q):
    """Largest distance of the points q (n, 3) to the line between the first and the last: sideways and in height."""
    r = q - q[0]
    d = r[-1]
    n = float(np.hypot(d[0], d[1]))
    if n < 1e-6:
        return float(np.hypot(r[:, 0], r[:, 1]).max()), 0.0
    t = (r[:, :2] @ d[:2]) / n ** 2
    return float(np.abs(r[:, 0] * d[1] - r[:, 1] * d[0]).max() / n), float(np.abs(r[:, 2] - t * d[2]).max())


def boxes(strokes):
    import structures as SX
    out = []
    for st in strokes:
        for s_ in st.structs:
            if s_.kind not in ("tunnel", "gallery", "cbridge"):
                continue
            rows = s_.rows
            top, half = (SX.T_CROWN, 0.0) if s_.kind == "tunnel" else (SX.G_ROOF + SX.G_SLAB, 0.6)
            half += SX.tunnel_width(st) + BOX_SIDE
            q = np.column_stack([st.xy[rows], SX.axis_z(st, rows) + top + BOX_OVER])
            a, last = 0, len(rows) - 1
            while a < last:
                b = a + 1
                while b < last and st.s[rows[b + 1]] - st.s[rows[a]] <= BOX_LEN and max(_sag(q[a:b + 2])) <= BOX_SAG:
                    b += 1
                w = half + _sag(q[a:b + 1])[0]              # wider in a bend, so that the road stays under it
                la, lb = w * st.left[rows[a]], w * st.left[rows[b]]
                pa, pb = q[a, :2] - BOX_END * st.t[rows[a]], q[b, :2] + BOX_END * st.t[rows[b]]
                out.append((f"{s_.kind} {st.ref}", np.array([[*(pa + la), q[a, 2]], [*(pb + lb), q[b, 2]],
                                                             [*(pb - lb), q[b, 2]], [*(pa - la), q[a, 2]]])))
                a = b
    return out


def save(dry):
    (M.BUILD / FILE).write_text(json.dumps([[name, np.round(P, 2).tolist()] for name, P in dry]), encoding="utf-8")


def load():
    """The boxes of the last build; None if it was made before there were any."""
    f = M.BUILD / FILE
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def occluders(dry, L):
    """L(x, y) -> KN5 (X, Z). A box is the plane of the roof: CSP lets no rain through to what is under it."""
    out = []
    for i, (name, P) in enumerate(dry):
        out += ["", f"[TRACK_OCCLUDER_BOX_{i}]", f"DESCRIPTION = {name.encode('ascii', 'ignore').decode()}"]
        for j, (x, y, z) in enumerate(P):
            X, Z = L(x, y)
            out.append(f"POINT_{j} = {X:.2f}, {z:.2f}, {Z:.2f}")
    return "\n".join(out) + "\n" if out else ""
