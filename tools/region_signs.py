"""Carteles de región: entrada a país / comunidad autónoma / provincia / comarca (y cualquier panel grande).

Catálogo común (CATALOG, imágenes en signs/regions/): paneles de países, comunidades y provincias por su código
ISO3166-2 de OSM. Con REGION_AUTO (por defecto, si el mapa no tiene REGION_SIGNS a mano) se pone un cartel en cada
cruce de una vía con un límite de nivel 4 (comunidad, cantón, región) o 6 (provincia) de data/osm/boundaries.json,
en los dos sentidos, con el panel de lo que se entra: país si cambia el país; comunidad (+ su provincia si está en
el catálogo) si cambia la comunidad; provincia sola si solo cambia la provincia. No se pone si el límite va pegado a
la vía (se vuelve a cruzar a menos de REGION_MIN_RUN m: un solo cartel en el cruce definitivo) ni en lo que no está en el catálogo (lo dice el log).
Tampoco si falta la imagen de su escudo en maps/<id>/signs/ y en signs/regions/ (lo dice el log).
REGION_SIGNS_REMOVE = [(x, y) UTM] quita los automáticos a menos de 150 m de esos puntos.

A mano, en maps/<id>/config.py: REGION_PANELS (paneles propios del mapa, p. ej. la comarca; imágenes en
maps/<id>/signs/, y si no está ahí, en signs/regions/) y REGION_SIGNS (colocación; panel = clave de REGION_PANELS o
del catálogo). Se dibujan con PIL en un atlas propio y se colocan a la derecha del conductor, de cara a él, sobre dos
postes detrás de la placa. Lo usa build_track.py; `python tools/region_signs.py` dibuja el atlas en
maps/<id>/out/region_signs.png y lista los carteles automáticos sobre network.json.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import mapcfg as _M

FONT = _M.FONT
ATLAS = 2048
PPM = 380                      # píxeles por metro de panel
SIGNS_DIR = _M.DIR / "signs"
CATALOG_DIR = _M.ROOT / "signs" / "regions"
MIN_RUN = getattr(_M.C, "REGION_MIN_RUN", 400.0)     # m: tramo mínimo dentro de lo que se entra para poner cartel

# Catálogo común: código ISO3166-2 (OSM, admin_level 4 / 6) o de país -> panel. "row" = fila de panel verde (escudo
# y nombre), que se junta con la de la provincia; un panel completo (style + size) va solo.
CATALOG = {
    "ES-MD": dict(row=dict(shield="escudo_madrid.png", top="COMUNIDAD DE", bottom="MADRID", big_bottom=True)),
    "ES-CL": dict(row=dict(shield="escudo_castillayleon.png", top="COMUNIDAD DE", bottom="CASTILLA Y LEÓN",
                           big_bottom=True)),
    "ES-AV": dict(row=dict(shield="escudo_avila.png", top="PROVINCIA DE", bottom="ÁVILA", big_bottom=True)),
    "ES-PV": dict(row=dict(shield="escudo_euskadi.png", top="EUSKADI", bottom="PAÍS VASCO")),
    "ES-VI": dict(row=dict(shield="escudo_alava.png", top="ARABA", bottom="ÁLAVA")),
    "ES-RI": dict(row=dict(shield="escudo_larioja.png", top="COMUNIDAD DE", bottom="LA RIOJA", big_bottom=True)),
    "ES-NC": dict(style="red", size=(1.9, 1.45), shield="escudo_navarra.png", title="NAVARRA",
                  subtitle="Comunidad Foral"),
    # fronteras de país (países de la UE: círculo de estrellas; Suiza: bandera)
    "ES": dict(style="eu", size=(1.5, 1.2), title="ESPAÑA"),
    "PT": dict(style="eu", size=(1.5, 1.2), title="PORTUGAL"),
    "FR": dict(style="eu", size=(1.5, 1.2), title="FRANCE"),
    "IT": dict(style="eu", size=(1.5, 1.2), title="ITALIA"),
    "AT": dict(style="eu", size=(1.5, 1.2), title="ÖSTERREICH"),
    "DE": dict(style="eu", size=(1.5, 1.2), title="DEUTSCHLAND"),
    "SI": dict(style="eu", size=(1.5, 1.2), title="SLOVENIJA"),
    "CH": dict(style="ch", size=(2.0, 1.1), title="SUISSE", subtitle="SCHWEIZ · SVIZZERA · SVIZRA"),
}
WHITE = (245, 245, 240, 255)
STYLE = {"green": (18, 104, 66, 255), "red": (200, 16, 40, 255), "brown": (110, 58, 30, 255),
         "eu": (0, 51, 153, 255), "ch": (245, 245, 240, 255)}
STAR = (255, 204, 0, 255)
BACK = (150, 152, 150, 255)
LIFT = 1.4                     # m del suelo al borde inferior del panel
GAP = 1.0                      # m libres entre el borde de la calzada y el panel


def _font(sz):
    return ImageFont.truetype(FONT, int(sz))


def _fit_text(d, text, max_w, size):
    f = _font(size)
    while d.textlength(text, font=f) > max_w and size > 10:
        size *= 0.94; f = _font(size)
    return f


def _img(name):
    """Imagen de un panel: la del mapa (maps/<id>/signs/) o la del catálogo común (signs/regions/)."""
    return SIGNS_DIR / name if (SIGNS_DIR / name).exists() else CATALOG_DIR / name


def _paste_fit(img, name, box):
    """Pega la imagen (con alfa) centrada y escalada dentro de box (x0, y0, x1, y1)."""
    im = Image.open(_img(name)).convert("RGBA")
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
    b = max(4, int(0.022 * PPM))                       # filete blanco
    if spec["style"] == "green":
        rows = spec["rows"]
        gap = int(0.08 * PPM) if len(rows) > 1 else 0
        rh = (H - gap * (len(rows) - 1)) / len(rows)
        pad0 = rh * 0.14; tw0 = W - (rh - 2 * pad0) - pad0 * 2.6
        fsz = min(_fit_text(d, max(r_["top"], r_["bottom"], key=len), tw0 * 0.98, rh * 0.30).size
                  for r_ in rows if not r_.get("big_bottom")) if any(not r_.get("big_bottom") for r_ in rows) else 0
        for k, row in enumerate(rows):
            ry0 = y0 + k * (rh + gap); ry1 = ry0 + rh
            _plate(d, (x0, ry0, x1, ry1), col, int(0.06 * PPM), b)
            pad = rh * 0.14
            sh = rh - 2 * pad                              # escudo en un cuadrado a la izquierda
            sx0 = x0 + pad * 1.2
            if row.get("shield_bg", True) and not row.get("big_bottom"):
                d.rectangle([sx0, ry0 + pad, sx0 + sh * 0.95, ry1 - pad], fill=WHITE)
            m_ = 0.06 if not row.get("big_bottom") else -0.06    # sin fondo blanco: escudo algo mayor
            _paste_fit(img, row["shield"], (sx0 + sh * m_, ry0 + pad + sh * m_,
                                                         sx0 + sh * (0.95 - m_), ry1 - pad - sh * m_))
            tx0 = sx0 + sh + pad * 0.4; tx1 = x1 - pad
            tw = tx1 - tx0; cx = (tx0 + tx1) / 2
            if row.get("big_bottom"):                     # "COMUNIDAD DE" / "LA RIOJA" grande
                f1 = _fit_text(d, row["top"], tw * 0.98, rh * 0.25)
                f2 = _fit_text(d, row["bottom"], tw * 0.98, rh * 0.42)
                d.text((cx, ry0 + rh * 0.30), row["top"], font=f1, fill=WHITE, anchor="mm")
                d.text((cx, ry0 + rh * 0.66), row["bottom"], font=f2, fill=WHITE, anchor="mm")
            else:                                          # bilingüe con raya entre las dos líneas
                f = _font(fsz)                             # mismo tamaño en todas las filas
                d.text((cx, ry0 + rh * 0.32), row["top"], font=f, fill=WHITE, anchor="mm")
                d.text((cx, ry0 + rh * 0.70), row["bottom"], font=f, fill=WHITE, anchor="mm")
                lw = max(d.textlength(row["top"], font=f), d.textlength(row["bottom"], font=f)) * 0.9
                d.rectangle([cx - lw / 2, ry0 + rh * 0.505, cx + lw / 2, ry0 + rh * 0.505 + b * 1.2], fill=WHITE)
    elif spec["style"] == "red":
        d.rectangle(box, fill=col)
        d.rectangle([x0, y0, x1, y0 + H * 0.035], fill=WHITE)            # filete blanco superior
        _paste_fit(img, spec["shield"], (x0, y0 + H * 0.08, x1, y0 + H * 0.40))
        f1 = _fit_text(d, spec["title"], W * 0.85, H * 0.22)
        f2 = _fit_text(d, spec["subtitle"], W * 0.6, H * 0.10)
        d.text(((x0 + x1) / 2, y0 + H * 0.58), spec["title"], font=f1, fill=WHITE, anchor="mm")
        d.text(((x0 + x1) / 2, y0 + H * 0.78), spec["subtitle"], font=f2, fill=WHITE, anchor="mm")
    elif spec["style"] == "eu":                           # frontera UE: círculo de 12 estrellas y el país
        _plate(d, box, col, int(0.05 * PPM), b)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        R = min(W, H) * 0.40
        for k in range(12):
            a = -np.pi / 2 + k * np.pi / 6
            _star(d, cx + R * np.cos(a), cy + R * np.sin(a), R * 0.11, STAR)
        f = _fit_text(d, spec["title"], R * 1.45, R * 0.42)
        d.text((cx, cy), spec["title"], font=f, fill=WHITE, anchor="mm")
    elif spec["style"] == "ch":                           # frontera suiza: bandera y nombre del país
        _plate(d, box, (190, 190, 190, 255), int(0.05 * PPM), b)
        d.rounded_rectangle([x0 + b * 2, y0 + b * 2, x1 - b * 2, y1 - b * 2], radius=int(0.04 * PPM), fill=col)
        fs = H * 0.46                                     # bandera: cuadrado rojo con cruz blanca
        fx0, fy0 = x0 + H * 0.12, y0 + (H - fs) / 2
        d.rectangle([fx0, fy0, fx0 + fs, fy0 + fs], fill=(213, 43, 30, 255))
        a_, w_ = fs * 0.20, fs * 0.6
        cxf, cyf = fx0 + fs / 2, fy0 + fs / 2
        d.rectangle([cxf - a_ / 2, cyf - w_ / 2, cxf + a_ / 2, cyf + w_ / 2], fill=(255, 255, 255, 255))
        d.rectangle([cxf - w_ / 2, cyf - a_ / 2, cxf + w_ / 2, cyf + a_ / 2], fill=(255, 255, 255, 255))
        tx0 = fx0 + fs + H * 0.10; tcx = (tx0 + x1 - H * 0.08) / 2; tw = x1 - H * 0.08 - tx0
        f1 = _fit_text(d, spec["title"], tw * 0.95, H * 0.34)
        d.text((tcx, y0 + H * 0.40), spec["title"], font=f1, fill=(30, 30, 30, 255), anchor="mm")
        if spec.get("subtitle"):
            f2 = _fit_text(d, spec["subtitle"], tw * 0.95, H * 0.13)
            d.text((tcx, y0 + H * 0.70), spec["subtitle"], font=f2, fill=(30, 30, 30, 255), anchor="mm")
    elif spec["style"] == "brown":
        _plate(d, box, col, int(0.07 * PPM), b)
        ix0, iy0, ix1, iy1 = x0 + W * 0.10, y0 + H * 0.08, x1 - W * 0.10, y0 + H * 0.50
        ill = Image.open(_img(spec["image"])).convert("RGBA").resize((int(ix1 - ix0), int(iy1 - iy0)), Image.LANCZOS)
        d.rectangle([ix0 - b, iy0 - b, ix1 + b, iy1 + b], fill=WHITE)
        img.alpha_composite(ill, (int(ix0), int(iy0)))
        f = _fit_text(d, max(spec["top"], spec["bottom"], key=len), W * 0.80, H * 0.12)
        cx = (x0 + x1) / 2
        d.text((cx, y0 + H * 0.62), spec["top"], font=f, fill=WHITE, anchor="mm")
        d.text((cx, y0 + H * 0.84), spec["bottom"], font=f, fill=WHITE, anchor="mm")
        lw = max(d.textlength(spec["top"], font=f), d.textlength(spec["bottom"], font=f)) * 0.75
        d.rectangle([cx - lw / 2, y0 + H * 0.725, cx + lw / 2, y0 + H * 0.725 + b * 1.2], fill=WHITE)


class Atlas:
    """Ancho ATLAS; el alto crece por potencias de 2 hasta 4 x ATLAS (close() lo recorta)."""

    def __init__(self):
        self.img = Image.new("RGBA", (ATLAS, 4 * ATLAS), (0, 0, 0, 0))
        self.cells, self.back = {}, {}
        self.x = self.y = self.rowh = 0
        self.H = ATLAS

    def alloc(self, w, h):
        if self.x + w > ATLAS:
            self.x = 0; self.y += self.rowh + 8; self.rowh = 0
        if self.y + h > 4 * ATLAS - 70:
            raise SystemExit("region_signs: los paneles no caben en el atlas (reduce PPM o el tamaño)")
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
        """Reverso: la silueta del panel en gris de chapa, pequeña y vista por detrás."""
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
    """Panel por su clave: REGION_PANELS del mapa, el catálogo, o uno compuesto "auto:ES-CL+ES-AV" (filas)."""
    if key in panels():
        return panels()[key]
    parts = key[5:].split("+") if key.startswith("auto:") else [key]
    ents = [CATALOG[p_] for p_ in parts]
    if len(ents) == 1 and "row" not in ents[0]:
        return ents[0]
    rows = [e["row"] for e in ents]
    return dict(style="green", size=(2.6, 1.3 if len(rows) == 1 else 1.15 * len(rows)), rows=rows)


def missing_shields(key):
    """Escudos del panel que no están ni en maps/<id>/signs/ ni en signs/regions/ (el panel no se pone)."""
    spec = spec_of(key)
    rows = spec.get("rows") or ([spec["row"]] if "row" in spec else [])
    names = [r_["shield"] for r_ in rows if r_.get("shield")] + ([spec["shield"]] if spec.get("shield") else [])
    return [n_ for n_ in names if not _img(n_).exists()]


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


# ------------------------------------------------------------------------------ cruces de límites (automáticos)
def _labels(xy, zones):
    lab = np.full(len(xy), "", object)
    for iso, paths in zones:
        ins = np.zeros(len(xy), bool)
        for pth in paths:
            ins ^= pth.contains_points(xy)
        lab[ins & (lab == "")] = iso
    return lab


def _zones():
    """[(nivel, [(iso, [MPath])])] de los límites de nivel 4 y 6 con código ISO3166-2."""
    from matplotlib.path import Path as MPath
    import border_map
    if not (_M.DATA / "osm" / "boundaries.json").exists():
        return None
    z = {4: [], 6: []}
    for name, lvl, rings, tg in border_map.load_regions(tags=True).values():
        iso = tg.get("ISO3166-2")
        if lvl in z and iso:
            z[lvl].append((iso, [MPath(r) for r in rings]))
    return z


def auto_crossings(strokes, log=print):
    """Carteles en los cruces de límites: lista de dict(st, e, dr, panel, iso) (e = muestra antes del cruce en +s,
    dr = sentido en que se entra). strokes: objetos con xy, s y ref (trazos de build_track o de network.json)."""
    z = _zones()
    if z is None:
        return []
    W = _M.WIN
    remove = [np.array(p_, float) - (W["x0"], W["y0"]) for p_ in getattr(_M.C, "REGION_SIGNS_REMOVE", None) or []]
    out, missing = [], set()
    for st in strokes:
        l4, l6 = _labels(st.xy, z[4]), _labels(st.xy, z[6])
        lab = np.array([a + "|" + b for a, b in zip(l4, l6)], object)
        cut = np.flatnonzero(lab[1:] != lab[:-1]) + 1
        runs = [(int(r[0]), int(r[-1])) for r in np.split(np.arange(len(lab)), cut)]
        for dr in (1, -1):
            # histéresis: la región «vigente» solo cambia al entrar en otra y seguir en ella MIN_RUN m; el cartel va
            # en ese último cruce (el definitivo), comparando con la vigente, no con el tramo de al lado: un límite
            # que va pegado a la vía y se cruza varias veces da un solo cartel, y ninguno si se vuelve a la misma
            seq = runs if dr == 1 else runs[::-1]
            cur = None
            for k_, (a_, b_) in enumerate(seq):
                if not l4[a_]:
                    continue
                if cur is None:
                    cur = a_
                    continue
                run = abs(st.s[b_] - st.s[a_])                   # el último tramo sigue en la vía siguiente
                if lab[a_] == lab[cur] or (run < MIN_RUN and k_ < len(seq) - 1):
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
        log("carteles de región: sin panel en el catálogo (region_signs.CATALOG) para " + ", ".join(sorted(missing)))
    return out


def _put(st, i0, dr, after, key, out):
    """Cartel a after m de la muestra i0 en el sentido dr, fuera de cruces y de tramos cubiertos."""
    i = int(np.argmin(np.abs(st.s - (st.s[i0] + dr * after))))
    # fuera de cruces y de tramos cubiertos o en tablero (túnel, galería, puente: structures.py): el cartel va en
    # el primer tramo al aire libre (p. ej. al salir del túnel y de sus galerías)
    cov = getattr(st, "no_verge", np.zeros(len(st.xy), bool))
    while (not st.keep[i] or cov[i]) and 0 < i < len(st.xy) - 1:
        i += dr
    i = int(np.clip(i + dr * 5, 0, len(st.xy) - 1)) if cov[max(0, min(len(st.xy) - 1, i - dr))] else i
    w, h = spec_of(key)["size"]
    side = -dr                                          # derecha del conductor
    p = st.xy[i] + side * (st.hwv[i] + GAP + w / 2) * st.left[i]
    out.append(dict(p=p, face=-st.t[i] * dr, key=key, w=w, h=h, z=float(st.edge_z(i, side)),
                    road=st.ref, s=float(st.s[i])))


def place(strokes, log=print):
    """Lista de dict(p, face, key, w, h, dist): REGION_SIGNS de la config (coordenadas UTM) y, con REGION_AUTO, uno
    en cada cruce de límite del catálogo."""
    W = _M.WIN
    out = []
    manual = getattr(_M.C, "REGION_SIGNS", None) or []
    for sg in manual:
        at = np.array(sg["at"], float) - (W["x0"], W["y0"])
        to = np.array(sg["toward"], float) - (W["x0"], W["y0"])
        cands = [st for st in strokes if st.ref == sg["road"]]
        if not cands:
            raise SystemExit(f"REGION_SIGNS: no hay vía {sg['road']}")
        st = min(cands, key=lambda s_: np.linalg.norm(s_.xy - at, axis=1).min())
        i0 = int(np.argmin(np.linalg.norm(st.xy - at, axis=1)))
        j = int(np.argmin(np.linalg.norm(st.xy - to, axis=1)))
        if j == i0:
            raise SystemExit(f"REGION_SIGNS: 'toward' no da sentido en {sg['road']} {sg['at']}")
        _put(st, i0, 1 if j > i0 else -1, sg.get("after", 25.0), sg["panel"], out)
    if getattr(_M.C, "REGION_AUTO", not manual):
        for c in auto_crossings(strokes, log):
            _put(c["st"], c["e"] + (1 if c["dr"] == 1 else 0), c["dr"], 25.0, c["panel"], out)
    nos = {}
    for x in out:
        for n_ in missing_shields(x["key"]):
            nos.setdefault(n_, set()).add(x["key"])
    if nos:
        log("carteles de región: sin cartel por falta de escudo (ponerlo en maps/<id>/signs/ o signs/regions/): "
            + "; ".join(f"{n_} ({', '.join(sorted(k_))})" for n_, k_ in sorted(nos.items())))
        bad = {k_ for ks in nos.values() for k_ in ks}
        out = [x for x in out if x["key"] not in bad]
    return out


def meshes(signs, A, L, ground=None):
    """(pos KN5, uv, tris) de placas (anverso del atlas, reverso gris) y dos postes por panel.
    ground(x, y) -> cota del terreno (locales) para apoyar los postes; si no, la del borde de la calzada."""
    plates, posts = [], []
    puv = A.uv("post")
    for pn in signs:
        bu0, bv0, bu1, bv1 = A.uv(A.back[pn["key"]])
        p, face, w, h = pn["p"], pn["face"], pn["w"], pn["h"]
        right = np.array([-face[1], face[0]])
        feet = [p + right * sgn * w * 0.35 for sgn in (-1, 1)]
        zg = [float(ground(*f)) if ground else pn["z"] for f in feet]
        base = max(pn["z"], max(zg))                       # el panel no queda por debajo de la calzada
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
            X, Z = L(*(c - face * (0.045 + 0.012)))          # detrás del reverso: no atraviesa la placa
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
    net = _M.network()
    sts = []
    for st in net["strokes"]:
        xy = np.array(st["pts"], float)
        sts.append(SimpleNamespace(xy=xy, ref=st["ref"],
                                   s=np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))])))
    auto = auto_crossings(sts)
    W = _M.WIN
    for c in auto:
        st, e = c["st"], c["e"]
        print(f"{st.ref:14} s={st.s[e]:7.0f} UTM ({st.xy[e][0] + W['x0']:.0f}, {st.xy[e][1] + W['y0']:.0f}) "
              f"sentido {'+' if c['dr'] == 1 else '-'}: {c['panel']}")
    keys = {c["panel"] for c in auto} | set(panels()) | {sg["panel"] for sg in getattr(_M.C, "REGION_SIGNS", None) or []}
    for k_ in sorted(keys):
        if missing_shields(k_):
            print(f"sin escudo {', '.join(missing_shields(k_))}: el panel {k_} no se pone")
    keys = {k_ for k_ in keys if not missing_shields(k_)}
    if keys:
        A = draw_atlas(keys)
        out = _M.OUT / "region_signs.png"
        bg = Image.new("RGBA", A.img.size, (200, 200, 200, 255)); bg.alpha_composite(A.img)
        bg.convert("RGB").save(out)
        print(out)
