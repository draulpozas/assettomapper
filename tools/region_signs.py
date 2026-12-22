"""Region signs: entry into a country / autonomous community / province / district (and any large panel).

Common catalogue (CATALOG: countries/<ISO>/, read by countries.py; maps/<id>/signs/ takes priority): panels of
countries, communities and provinces by their OSM ISO3166-2 code. With REGION_AUTO (default if the map has no hand-made
REGION_SIGNS) a sign is placed at each crossing of a road with a level 4 (community, canton, region) or 6 (province)
boundary of data/osm/boundaries.json, in both directions, with the panel of what is entered: country if the country
changes (a country without regions with a code is known by its national boundary: border_map.Areas); community (+ its province if it is in the catalogue) if the community changes; province alone if only the
province changes. None is placed if the boundary runs alongside the road (it is crossed again within REGION_MIN_RUN m:
a single sign at the final crossing) nor for what is not in the catalogue (the log says so).
Nor if the image of its coat of arms is missing from maps/<id>/signs/ and countries/ (the log says so).
REGION_SIGNS_REMOVE = [(x, y) UTM] removes the automatic ones within 150 m of those points.

By hand, in maps/<id>/config.py: REGION_PANELS (the map's own panels, e.g. the district; images in
maps/<id>/signs/, and if not there, in countries/) and REGION_SIGNS (placement; panel = key of REGION_PANELS or
of the catalogue). They are drawn with PIL in their own atlas and placed to the driver's right, facing them, on two
posts behind the plate. Used by build_track.py; `python tools/region_signs.py` draws the atlas in
maps/<id>/out/region_signs.png and lists the automatic signs over network.json.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

import countries
import mapcfg as _M
import sign_text

ATLAS = 2048
PPM = 380                      # pixels per metre of panel
SIGNS_DIR = _M.DIR / "signs"
MIN_RUN = getattr(_M.C, "REGION_MIN_RUN", 400.0)     # m: minimum stretch inside what is entered to place a sign

# Common catalogue: ISO3166-2 code (OSM, admin_level 4 / 6) or country code -> panel. "row" = green panel row (coat of
# arms and name), joined with the province's; a full panel (style + size) goes alone. See countries/README.md; a
# panel maps/<id>/signs/<code>.json wins over the common one, or adds an entry for that map.
CATALOG = countries.catalog(_M.DIR)
WHITE = (245, 245, 240, 255)
STYLE = {"green": (18, 104, 66, 255), "red": (200, 16, 40, 255), "brown": (110, 58, 30, 255),
         "eu": (0, 51, 153, 255), "ch": (245, 245, 240, 255)}
STAR = (255, 204, 0, 255)
BACK = (150, 152, 150, 255)
LIFT = 1.4                     # m from the ground to the bottom edge of the panel
GAP = 1.0                      # m free between the carriageway edge and the panel


def _font(sz, country):
    return sign_text.font(sz, country and country.lower())


def _fit_text(d, text, max_w, size, country):
    f = _font(size, country)
    while d.textlength(text, font=f) > max_w and size > 10:
        size *= 0.94; f = _font(size, country)
    return f


def _img(name, country=None):
    """Image of a panel: the map's (maps/<id>/signs/) or the common catalogue's (countries.image)."""
    return countries.image(name, country, _M.DIR) or SIGNS_DIR / name


def _paste_fit(img, name, box, country=None):
    """Pastes the image (with alpha) centred and scaled inside box (x0, y0, x1, y1)."""
    im = Image.open(_img(name, country)).convert("RGBA")
    x0, y0, x1, y1 = box
    s = min((x1 - x0) / im.width, (y1 - y0) / im.height)
    im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
    img.alpha_composite(im, (int((x0 + x1 - im.width) / 2), int((y0 + y1 - im.height) / 2)))


def _plate(d, box, col, r, border):
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, radius=r, fill=col)
    d.rounded_rectangle([x0 + border * 1.6, y0 + border * 1.6, x1 - border * 1.6, y1 - border * 1.6],
                        radius=max(1, r - border * 1.6), outline=WHITE, width=int(border))


def _star(d, cx, cy, r, col):
    pts = []
    for k in range(10):
        a = -np.pi / 2 + k * np.pi / 5
        rr = r if k % 2 == 0 else r * 0.4
        pts.append((cx + rr * np.cos(a), cy + rr * np.sin(a)))
    d.polygon(pts, fill=col)


def draw_panel(img, box, spec):
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = box
    W, H = x1 - x0, y1 - y0
    col = STYLE[spec["style"]]
    b = max(4, int(0.022 * PPM))                       # white border
    if spec["style"] == "green":
        rows = spec["rows"]
        gap = int(0.08 * PPM) if len(rows) > 1 else 0
        rh = (H - gap * (len(rows) - 1)) / len(rows)
        pad0 = rh * 0.14; tw0 = W - (rh - 2 * pad0) - pad0 * 2.6
        fsz = min(_fit_text(d, max(r_["top"], r_["bottom"], key=len), tw0 * 0.98, rh * 0.30, r_.get("country")).size
                  for r_ in rows if not r_.get("big_bottom")) if any(not r_.get("big_bottom") for r_ in rows) else 0
        for k, row in enumerate(rows):
            ry0 = y0 + k * (rh + gap); ry1 = ry0 + rh
            _plate(d, (x0, ry0, x1, ry1), col, int(0.06 * PPM), b)
            pad = rh * 0.14
            sh = rh - 2 * pad                              # coat of arms in a square on the left
            sx0 = x0 + pad * 1.2
            if row.get("shield_bg", True) and not row.get("big_bottom"):
                d.rectangle([sx0, ry0 + pad, sx0 + sh * 0.95, ry1 - pad], fill=WHITE)
            m_ = 0.06 if not row.get("big_bottom") else -0.06    # without white background: slightly larger coat of arms
            _paste_fit(img, row["shield"], (sx0 + sh * m_, ry0 + pad + sh * m_,
                                                         sx0 + sh * (0.95 - m_), ry1 - pad - sh * m_),
                       row.get("country"))
            tx0 = sx0 + sh + pad * 0.4; tx1 = x1 - pad
            tw = tx1 - tx0; cx = (tx0 + tx1) / 2
            if row.get("big_bottom"):                     # "COMUNIDAD DE" / "LA RIOJA" large
                f1 = _fit_text(d, row["top"], tw * 0.98, rh * 0.25, row.get("country"))
                f2 = _fit_text(d, row["bottom"], tw * 0.98, rh * 0.42, row.get("country"))
                d.text((cx, ry0 + rh * 0.30), row["top"], font=f1, fill=WHITE, anchor="mm")
                d.text((cx, ry0 + rh * 0.66), row["bottom"], font=f2, fill=WHITE, anchor="mm")
            else:                                          # bilingual with a rule between the two lines
                f = _font(fsz, row.get("country"))                       # same size in all rows
                d.text((cx, ry0 + rh * 0.32), row["top"], font=f, fill=WHITE, anchor="mm")
                d.text((cx, ry0 + rh * 0.70), row["bottom"], font=f, fill=WHITE, anchor="mm")
                lw = max(d.textlength(row["top"], font=f), d.textlength(row["bottom"], font=f)) * 0.9
                d.rectangle([cx - lw / 2, ry0 + rh * 0.505, cx + lw / 2, ry0 + rh * 0.505 + b * 1.2], fill=WHITE)
    elif spec["style"] == "red":
        d.rectangle(box, fill=col)
        d.rectangle([x0, y0, x1, y0 + H * 0.035], fill=WHITE)            # top white border
        _paste_fit(img, spec["shield"], (x0, y0 + H * 0.08, x1, y0 + H * 0.40), spec.get("country"))
        f1 = _fit_text(d, spec["title"], W * 0.85, H * 0.22, spec.get("country"))
        f2 = _fit_text(d, spec["subtitle"], W * 0.6, H * 0.10, spec.get("country"))
        d.text(((x0 + x1) / 2, y0 + H * 0.58), spec["title"], font=f1, fill=WHITE, anchor="mm")
        d.text(((x0 + x1) / 2, y0 + H * 0.78), spec["subtitle"], font=f2, fill=WHITE, anchor="mm")
    elif spec["style"] == "eu":                           # EU border: circle of 12 stars and the country
        _plate(d, box, col, int(0.05 * PPM), b)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        R = min(W, H) * 0.40
        for k in range(12):
            a = -np.pi / 2 + k * np.pi / 6
            _star(d, cx + R * np.cos(a), cy + R * np.sin(a), R * 0.11, STAR)
        f = _fit_text(d, spec["title"], R * 1.45, R * 0.42, spec.get("country"))
        d.text((cx, cy), spec["title"], font=f, fill=WHITE, anchor="mm")
    elif spec["style"] == "ch":                           # Swiss border: flag and country name
        _plate(d, box, (190, 190, 190, 255), int(0.05 * PPM), b)
        d.rounded_rectangle([x0 + b * 2, y0 + b * 2, x1 - b * 2, y1 - b * 2], radius=int(0.04 * PPM), fill=col)
        fs = H * 0.46                                     # flag: red square with white cross
        fx0, fy0 = x0 + H * 0.12, y0 + (H - fs) / 2
        d.rectangle([fx0, fy0, fx0 + fs, fy0 + fs], fill=(213, 43, 30, 255))
        a_, w_ = fs * 0.20, fs * 0.6
        cxf, cyf = fx0 + fs / 2, fy0 + fs / 2
        d.rectangle([cxf - a_ / 2, cyf - w_ / 2, cxf + a_ / 2, cyf + w_ / 2], fill=(255, 255, 255, 255))
        d.rectangle([cxf - w_ / 2, cyf - a_ / 2, cxf + w_ / 2, cyf + a_ / 2], fill=(255, 255, 255, 255))
        tx0 = fx0 + fs + H * 0.10; tcx = (tx0 + x1 - H * 0.08) / 2; tw = x1 - H * 0.08 - tx0
        f1 = _fit_text(d, spec["title"], tw * 0.95, H * 0.34, spec.get("country"))
        d.text((tcx, y0 + H * 0.40), spec["title"], font=f1, fill=(30, 30, 30, 255), anchor="mm")
        if spec.get("subtitle"):
            f2 = _fit_text(d, spec["subtitle"], tw * 0.95, H * 0.13, spec.get("country"))
            d.text((tcx, y0 + H * 0.70), spec["subtitle"], font=f2, fill=(30, 30, 30, 255), anchor="mm")
    elif spec["style"] == "brown":
        _plate(d, box, col, int(0.07 * PPM), b)
        ix0, iy0, ix1, iy1 = x0 + W * 0.10, y0 + H * 0.08, x1 - W * 0.10, y0 + H * 0.50
        ill = Image.open(_img(spec["image"], spec.get("country"))).convert("RGBA").resize((int(ix1 - ix0), int(iy1 - iy0)), Image.LANCZOS)
        d.rectangle([ix0 - b, iy0 - b, ix1 + b, iy1 + b], fill=WHITE)
        img.alpha_composite(ill, (int(ix0), int(iy0)))
        f = _fit_text(d, max(spec["top"], spec["bottom"], key=len), W * 0.80, H * 0.12, spec.get("country"))
        cx = (x0 + x1) / 2
        d.text((cx, y0 + H * 0.62), spec["top"], font=f, fill=WHITE, anchor="mm")
        d.text((cx, y0 + H * 0.84), spec["bottom"], font=f, fill=WHITE, anchor="mm")
        lw = max(d.textlength(spec["top"], font=f), d.textlength(spec["bottom"], font=f)) * 0.75
        d.rectangle([cx - lw / 2, y0 + H * 0.725, cx + lw / 2, y0 + H * 0.725 + b * 1.2], fill=WHITE)


class Atlas:
    """ATLAS wide; the height grows by powers of 2 up to 4 x ATLAS (close() crops it)."""

    def __init__(self):
        self.img = Image.new("RGBA", (ATLAS, 4 * ATLAS), (0, 0, 0, 0))
        self.cells, self.back = {}, {}
        self.x = self.y = self.rowh = 0
        self.H = ATLAS

    def alloc(self, w, h):
        if self.x + w > ATLAS:
            self.x = 0; self.y += self.rowh + 8; self.rowh = 0
        if self.y + h > 4 * ATLAS - 70:
            raise SystemExit("region_signs: the panels do not fit in the atlas (reduce PPM or the size)")
        r = (self.x, self.y, self.x + w, self.y + h)
        self.x += w + 8; self.rowh = max(self.rowh, h)
        return r

    def close(self):
        while self.H < self.y + self.rowh + 70:
            self.H *= 2
        self.img = self.img.crop((0, 0, ATLAS, self.H))
        ImageDraw.Draw(self.img).rectangle([ATLAS - 64, self.H - 64, ATLAS - 1, self.H - 1], fill=BACK)
        self.cells["post"] = (ATLAS - 60, self.H - 60, ATLAS - 4, self.H - 4)
        return self

    def add_back(self, key):
        """Back: the panel silhouette in sheet-metal grey, small and seen from behind."""
        x0, y0, x1, y1 = self.cells[key]
        a = self.img.crop((x0, y0, x1, y1)).getchannel("A")
        s = 96 / max(a.size)
        a = a.resize((max(8, int(a.width * s)), max(8, int(a.height * s))), Image.LANCZOS).transpose(Image.FLIP_LEFT_RIGHT)
        b = Image.new("RGBA", a.size, BACK); b.putalpha(a)
        r = self.alloc(b.width, b.height)
        self.img.alpha_composite(b, (r[0], r[1]))
        self.cells["back:" + key] = r; self.back[key] = "back:" + key

    def uv(self, key):
        x0, y0, x1, y1 = self.cells[key]
        return np.array([x0 / ATLAS, y0 / self.H, x1 / ATLAS, y1 / self.H], float)


def panels():
    return getattr(_M.C, "REGION_PANELS", None) or {}


def spec_of(key):
    """Panel by its key: the map's REGION_PANELS, the catalogue, or a composite "auto:ES-CL+ES-AV" (rows)."""
    if key in panels():
        return panels()[key]
    parts = key[5:].split("+") if key.startswith("auto:") else [key]
    ents = [CATALOG[p_] for p_ in parts]
    if len(ents) == 1 and "row" not in ents[0]:
        return ents[0]
    rows = [e["row"] for e in ents]
    return dict(style="green", size=(2.6, 1.3 if len(rows) == 1 else 1.15 * len(rows)), rows=rows)


def missing_shields(key):
    """Coats of arms of the panel that are neither in maps/<id>/signs/ nor in countries/ (the panel is not placed)."""
    spec = spec_of(key)
    rows = spec.get("rows") or ([spec["row"]] if "row" in spec else [])
    names = [(r_["shield"], r_.get("country")) for r_ in rows if r_.get("shield")]
    names += [(spec["shield"], spec.get("country"))] if spec.get("shield") else []
    return [n_ for n_, c_ in names if not _img(n_, c_).exists()]


def draw_atlas(keys=None):
    A = Atlas()
    keys = sorted(set(keys) if keys is not None else panels())
    for key in sorted(keys, key=lambda k_: -spec_of(k_)["size"][1]):
        spec = spec_of(key)
        w, h = spec["size"]
        r = A.alloc(int(w * PPM), int(h * PPM))
        A.cells[key] = r
        draw_panel(A.img, r, spec)
    for key in keys:
        A.add_back(key)
    return A.close()


# ------------------------------------------------------------------------------ boundary crossings (automatic)
def _areas():
    """border_map.Areas of the map, or None without boundaries.json."""
    import border_map
    return border_map.areas()


def auto_crossings(strokes, log=print):
    """Signs at boundary crossings: list of dict(st, e, dr, panel, iso) (e = sample before the crossing in +s,
    dr = direction in which it is entered). strokes: objects with xy, s and ref (build_track strokes or network.json)."""
    z = _areas()
    if z is None:
        return []
    W = _M.WIN
    remove = [np.array(p_, float) - (W["x0"], W["y0"]) for p_ in getattr(_M.C, "REGION_SIGNS_REMOVE", None) or []]
    out, missing = [], set()
    for st in strokes:
        l4, l6 = z.codes(st.xy), z.provinces(st.xy)        # l4: region, or country alone where it has none
        l6[[len(c) == 2 for c in l4]] = ""                  # without regions, only the country counts
        lab = np.array([a + "|" + b for a, b in zip(l4, l6)], object)
        cut = np.flatnonzero(lab[1:] != lab[:-1]) + 1
        runs = [(int(r[0]), int(r[-1])) for r in np.split(np.arange(len(lab)), cut)]
        for dr in (1, -1):
            # hysteresis: the "current" region only changes on entering another and staying in it MIN_RUN m; the sign
            # goes at that last crossing (the final one), compared with the current region, not with the stretch next
            # to it: a boundary that runs alongside the road and is crossed several times gives a single sign, and none
            # if it returns to the same region
            seq = runs if dr == 1 else runs[::-1]
            cur = None
            for k_, (a_, b_) in enumerate(seq):
                if not l4[a_]:
                    continue
                if cur is None:
                    cur = a_
                    continue
                run = abs(st.s[b_] - st.s[a_])                   # the last stretch continues on the next road
                if lab[a_] == lab[cur] or (run < MIN_RUN and k_ < len(seq) - 1):
                    continue
                if l4[a_][:2] == l4[cur][:2] and 2 in (len(l4[a_]), len(l4[cur])):
                    if len(l4[a_]) > 2:                      # the same country, with and without a region: never a sign,
                        cur = a_                             # and the last region stays the current one
                    continue
                new, old = (a_, cur) if dr == 1 else (b_, cur)
                cur = a_
                c4, c6, p4, p6 = l4[new], l6[new], l4[old], l6[old]
                e = new - 1 if dr == 1 else new
                if c4[:2] != p4[:2]:
                    parts = [c4[:2]]
                elif c4 != p4:
                    parts = [c4] + ([c6] if c6 and c6 in CATALOG and "row" in CATALOG[c6] and not missing_shields(c6)
                                    and "row" in CATALOG.get(c4, {}) else [])
                elif c6 and c6 != p6:
                    parts = [c6]
                else:
                    continue
                if parts[0] not in CATALOG:
                    missing.add(parts[0]); continue
                if any(np.linalg.norm(st.xy[e] - q) < 150 for q in remove):
                    continue
                key = parts[0] if len(parts) == 1 and parts[0] in CATALOG and "row" not in CATALOG[parts[0]]                     else "auto:" + "+".join(parts)
                out.append(dict(st=st, e=int(e), dr=dr, panel=key, iso="+".join(parts)))
    if missing:
        log("region signs: no panel in the catalogue (countries/<ISO>/entry.json or countries/<ISO>/regions/<code>.json) "
            "for " + ", ".join(sorted(missing)))
    return out


def _put(st, i0, dr, after, key, out):
    """Sign `after` m from sample i0 in direction dr, away from junctions and covered stretches."""
    i = int(np.argmin(np.abs(st.s - (st.s[i0] + dr * after))))
    # away from junctions and from covered stretches or decks (tunnel, gallery, bridge: structures.py): the sign goes
    # on the first open-air stretch (e.g. on leaving the tunnel and its galleries)
    cov = getattr(st, "no_verge", np.zeros(len(st.xy), bool))
    while (not st.keep[i] or cov[i]) and 0 < i < len(st.xy) - 1:
        i += dr
    i = int(np.clip(i + dr * 5, 0, len(st.xy) - 1)) if cov[max(0, min(len(st.xy) - 1, i - dr))] else i
    w, h = spec_of(key)["size"]
    side = -dr                                          # driver's right
    p = st.xy[i] + side * (st.hwv[i] + GAP + w / 2) * st.left[i]
    out.append(dict(p=p, face=-st.t[i] * dr, key=key, w=w, h=h, z=float(st.edge_z(i, side)),
                    road=st.ref, s=float(st.s[i])))


def log_legacy(log=print):
    """What is left in the former signs/regions/ (countries.legacy_notes)."""
    for note in countries.legacy_notes():
        log("region signs: " + note)


def log_no_nations(strokes, log=print):
    """A boundaries.json downloaded before the national boundaries were asked for: how to get them, if a road goes where it
    knows no region (a country without regions with a code in OSM)."""
    z = _areas()
    if z is not None and not z.asked and any((z.codes(st.xy) == "").any() for st in strokes):
        log(f"region signs: some roads are in no region with a code and data/osm/boundaries.json is from before the national "
            f"boundaries: a country without regions in OSM (Portugal, Slovenia, San Marino...) gets no entry sign nor its own "
            f"signs there. To get them, delete maps/{_M.MAP_ID}/data/osm/boundaries.json and download the map data again "
            f'(tools\\fetch_osm.py, or the step "Map data" of the app)')


def place(strokes, log=print):
    """List of dict(p, face, key, w, h, dist): the config's REGION_SIGNS (UTM coordinates) and, with REGION_AUTO, one
    at each boundary crossing in the catalogue."""
    log_legacy(log)
    log_no_nations(strokes, log)
    W = _M.WIN
    out = []
    manual = getattr(_M.C, "REGION_SIGNS", None) or []
    for sg in manual:
        at = np.array(sg["at"], float) - (W["x0"], W["y0"])
        to = np.array(sg["toward"], float) - (W["x0"], W["y0"])
        cands = [st for st in strokes if st.ref == sg["road"]]
        if not cands:
            raise SystemExit(f"REGION_SIGNS: there is no road {sg['road']}")
        st = min(cands, key=lambda s_: np.linalg.norm(s_.xy - at, axis=1).min())
        i0 = int(np.argmin(np.linalg.norm(st.xy - at, axis=1)))
        j = int(np.argmin(np.linalg.norm(st.xy - to, axis=1)))
        if j == i0:
            raise SystemExit(f"REGION_SIGNS: 'toward' gives no direction at {sg['road']} {sg['at']}")
        _put(st, i0, 1 if j > i0 else -1, sg.get("after", 25.0), sg["panel"], out)
    if getattr(_M.C, "REGION_AUTO", not manual):
        for c in auto_crossings(strokes, log):
            _put(c["st"], c["e"] + (1 if c["dr"] == 1 else 0), c["dr"], 25.0, c["panel"], out)
    nos = {}
    for x in out:
        for n_ in missing_shields(x["key"]):
            nos.setdefault(n_, set()).add(x["key"])
    if nos:
        log("region signs: no sign for lack of a coat of arms (put it in maps/<id>/signs/ or countries/<ISO>/regions/): "
            + "; ".join(f"{n_} ({', '.join(sorted(k_))})" for n_, k_ in sorted(nos.items())))
        bad = {k_ for ks in nos.values() for k_ in ks}
        out = [x for x in out if x["key"] not in bad]
    return out


def meshes(signs, A, L, ground=None):
    """(KN5 pos, uv, tris) of plates (front from the atlas, grey back) and two posts per panel.
    ground(x, y) -> terrain height (local) to rest the posts on; otherwise, that of the carriageway edge."""
    plates, posts = [], []
    puv = A.uv("post")
    for pn in signs:
        bu0, bv0, bu1, bv1 = A.uv(A.back[pn["key"]])
        p, face, w, h = pn["p"], pn["face"], pn["w"], pn["h"]
        right = np.array([-face[1], face[0]])
        feet = [p + right * sgn * w * 0.35 for sgn in (-1, 1)]
        zg = [float(ground(*f)) if ground else pn["z"] for f in feet]
        base = max(pn["z"], max(zg))                       # the panel does not end up below the carriageway
        u0, v0, u1, v1 = A.uv(pn["key"])
        X0, Z0 = L(*(p - right * w / 2)); X1, Z1 = L(*(p + right * w / 2))
        yb, yt = base + LIFT, base + LIFT + h
        quad = np.array([[X0, yb, Z0], [X1, yb, Z1], [X1, yt, Z1], [X0, yt, Z0]])
        fx, fz = face[0], -face[1]
        tri = np.array([[0, 1, 2], [0, 2, 3]])
        nrm = np.cross(quad[1] - quad[0], quad[2] - quad[0])
        if nrm[0] * fx + nrm[2] * fz < 0:
            tri = tri[:, [0, 2, 1]]
        plates.append((quad + np.array([fx, 0, fz]) * 0.03, np.array([[u0, v1], [u1, v1], [u1, v0], [u0, v0]]), tri))
        plates.append((quad.copy(), np.array([[bu0, bv1], [bu1, bv1], [bu1, bv0], [bu0, bv0]]), tri[:, [0, 2, 1]]))
        for c, z0 in zip(feet, zg):
            X, Z = L(*(c - face * (0.045 + 0.012)))          # behind the back: does not go through the plate
            q = []
            for dy in (z0 - 0.5, yt - 0.05):
                for a_, b_ in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    q.append([X + 0.045 * a_, dy, Z + 0.045 * b_])
            q = np.array(q)
            t = []
            for qa in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
                t += [[qa[0], qa[1], qa[2]], [qa[0], qa[2], qa[3]]]
            t = np.array(t)
            a, b, cc = q[t[:, 0]], q[t[:, 1]], q[t[:, 2]]
            nn = np.cross(b - a, cc - a); mid = (a + b + cc) / 3 - q.mean(0)
            flip = (nn * mid).sum(1) < 0
            t[flip] = t[flip][:, [0, 2, 1]]
            posts.append((q, np.tile([[puv[0], puv[1]]], (8, 1)) + 0.001, t))
    return plates, posts


if __name__ == "__main__":
    from types import SimpleNamespace
    log_legacy()
    net = _M.network()
    sts = []
    for st in net["strokes"]:
        xy = np.array(st["pts"], float)
        sts.append(SimpleNamespace(xy=xy, ref=st["ref"],
                                   s=np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))])))
    log_no_nations(sts)
    auto = auto_crossings(sts)
    W = _M.WIN
    for c in auto:
        st, e = c["st"], c["e"]
        print(f"{st.ref:14} s={st.s[e]:7.0f} UTM ({st.xy[e][0] + W['x0']:.0f}, {st.xy[e][1] + W['y0']:.0f}) "
              f"direction {'+' if c['dr'] == 1 else '-'}: {c['panel']}")
    keys = {c["panel"] for c in auto} | set(panels()) | {sg["panel"] for sg in getattr(_M.C, "REGION_SIGNS", None) or []}
    for k_ in sorted(keys):
        if missing_shields(k_):
            print(f"no coat of arms {', '.join(missing_shields(k_))}: panel {k_} is not placed")
    keys = {k_ for k_ in keys if not missing_shields(k_)}
    if keys:
        A = draw_atlas(keys)
        out = _M.OUT / "region_signs.png"
        bg = Image.new("RGBA", A.img.size, (200, 200, 200, 255)); bg.alpha_composite(A.img)
        bg.convert("RGB").save(out)
        print(out)
