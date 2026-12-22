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
of the catalogue). The drawing of a panel is the design panel_<style> of countries/. They have their own atlas and are placed
to the driver's right, facing them, on two posts behind the plate. Used by build_track.py; `python tools/region_signs.py` draws the atlas in
maps/<id>/out/region_signs.png and lists the automatic signs over network.json.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import countries
import mapcfg as _M
import sign_design

ATLAS = 2048
PPM = 380                      # pixels per metre of panel
SIGNS_DIR = _M.DIR / "signs"
MIN_RUN = getattr(_M.C, "REGION_MIN_RUN", 400.0)     # m: minimum stretch inside what is entered to place a sign

# Common catalogue: ISO3166-2 code (OSM, admin_level 4 / 6) or country code -> panel. "row" = green panel row (coat of
# arms and name), joined with the province's; a full panel (style + size) goes alone. See countries/README.md; a
# panel maps/<id>/signs/<code>.json wins over the common one, or adds an entry for that map.
CATALOG = countries.catalog(_M.DIR)
BACK = (150, 152, 150, 255)
STACKED, APART = 1.15 / 1.3, 0.08       # rows of one panel: times the height of its design, and m between them
GAP = 1.0                      # m free between the carriageway edge and the panel


def _img(name, country=None):
    """Image of a panel: the map's (maps/<id>/signs/) or the common catalogue's (countries.image)."""
    return countries.image(name, country, _M.DIR) or SIGNS_DIR / name


def _parts(spec):
    """[(design, country, {name: what goes in its place, a text or the path of an image})] of the plates of a panel."""
    out = []
    for r in countries.panel_parts(spec):
        d = countries.panel_design(r["style"], r["country"])
        country = (r["country"] or countries.PRESET).lower()
        out.append((d, country, {n: _img(r[n], r["country"]) if n in ("shield", "image") and r.get(n) else r.get(n) or "" for n in d["texts"]}))
    return out


def images_of(spec):
    """Paths of the images of a panel, whether they are there or not."""
    return [f for *_, values in _parts(spec) for f in values.values() if isinstance(f, Path)]


def size_of(spec):
    """(width, height) in m of a panel: its own, or that of its design; with rows, that of all of them."""
    if spec.get("size"):
        return tuple(spec["size"])
    sizes = [d["size"] for d, *_ in _parts(spec)]
    return max(w for w, _ in sizes), sizes[0][1] if len(sizes) == 1 else STACKED * sum(h for _, h in sizes)


def lift(key):
    """m from the ground to the bottom edge of a panel; 0 or less: on the ground, without posts."""
    return countries.lift(_parts(spec_of(key))[-1][0])


def colour(key):
    """Colour of the plate of a panel, "#rrggbb" (border_map.py)."""
    fill = next((e["fill"] for e in _parts(spec_of(key))[0][0]["draw"] if e["fill"]), (51, 51, 51))
    return "#%02x%02x%02x" % tuple(fill[:3])


def draw_panel(spec):
    """The picture of a panel. Its rows are plates one under another, with letters of the same size."""
    w, h = size_of(spec)
    parts = _parts(spec)
    tall = (h - APART * (len(parts) - 1)) / len(parts)
    small = min(sign_design.fit(d, c, v, (w, tall), PPM) for d, c, v in parts)
    im = Image.new("RGBA", (int(w * PPM), int(h * PPM)))
    for n, (d, c, v) in enumerate(parts):
        im.alpha_composite(sign_design.draw(d, c, v, size=(w, tall), ppm=PPM, fit=small)[0], (0, int(n * (tall + APART) * PPM)))
    return im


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
    return dict(rows=[e["row"] for e in ents])


def missing_shields(key):
    """Images of the panel that are neither in maps/<id>/signs/ nor in countries/ (the panel is not placed)."""
    return [f.name for f in images_of(spec_of(key)) if not f.exists()]


def draw_atlas(keys=None):
    A = Atlas()
    keys = sorted(set(keys) if keys is not None else panels())
    for key in sorted(keys, key=lambda k_: -size_of(spec_of(k_))[1]):
        im = draw_panel(spec_of(key))
        A.cells[key] = A.alloc(*im.size)
        A.img.alpha_composite(im, A.cells[key][:2])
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
    w, h = size_of(spec_of(key))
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
        up = lift(pn["key"])
        yb, yt = base + up, base + up + h
        quad = np.array([[X0, yb, Z0], [X1, yb, Z1], [X1, yt, Z1], [X0, yt, Z0]])
        fx, fz = face[0], -face[1]
        tri = np.array([[0, 1, 2], [0, 2, 3]])
        nrm = np.cross(quad[1] - quad[0], quad[2] - quad[0])
        if nrm[0] * fx + nrm[2] * fz < 0:
            tri = tri[:, [0, 2, 1]]
        plates.append((quad + np.array([fx, 0, fz]) * 0.03, np.array([[u0, v1], [u1, v1], [u1, v0], [u0, v0]]), tri))
        plates.append((quad.copy(), np.array([[bu0, bv1], [bu1, bv1], [bu1, bv0], [bu0, bv0]]), tri[:, [0, 2, 1]]))
        for c, z0 in zip(feet, zg) if up > 0 else ():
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
