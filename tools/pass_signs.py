"""Carteles de puerto de montaña («Puerto del Collado Alto / 1.773 m») en la cima, uno por sentido.

De dónde salen: los nodos de OSM con mountain_pass=yes o natural=saddle con nombre a menos de NEAR m de una vía
renderizada. Solo llevan cartel si de verdad son la cima de esa vía:
  - la cima del perfil de la vía (cota más alta a ± TOP_SNAP m del nodo) es el punto más alto en ± TOP_WIN m;
  - la vía sube al menos CLIMB m hasta ella en los CLIMB_RANGE m anteriores por alguno de los dos lados (si no,
    para el conductor no es un puerto aunque OSM lo marque).
Sin nombre no hay cartel. Altitud: la etiqueta ele de OSM (la oficial, normalmente); sin ella, la de la rasante.
Nombre: en estilo español, «name:es / name» si los dos existen y son distintos (zonas bilingües); si no, name.
Dibujo (sign_art.draw_pass): en España, el cartel marrón de elemento geográfico; en Italia marrón y en Suiza azul,
con pictograma de montaña.

Config (opcional): PASS_SIGNS = dict(climb=100, add=[dict(at=(x, y) UTM, name="...", ele=1234)], remove=[(x, y)
UTM]) o PASS_SIGNS = None para no poner ninguno. Un puerto que está en PASSES (vía -> puerto del mapa de referencia,
elegido con el usuario) no necesita la subida mínima. El log lista las cimas con mucha subida que no tienen puerto
en OSM, por si alguna lo merece (añadirla con add).
"""
from __future__ import annotations

import json
import re

import numpy as np

import mapcfg as _M

NEAR = 40.0          # m del nodo de OSM a la vía
TOP_SNAP = 150.0     # m: la cima de la vía se busca a ± esto del nodo
TOP_WIN = 300.0      # m: y tiene que ser lo más alto en ± esto
TOP_TOL = 2.0        # m de tolerancia (rasante casi plana en lo alto)
CLIMB = 100.0        # m de subida mínima hasta la cima por algún lado...
CLIMB_RANGE = 3000.0  # ...en estos m
CAND_WIN = 1500.0    # m: candidatas sin OSM = lo más alto en ± esto, con CLIMB de subida por los dos lados
SIGN_PAST = 6        # muestras (2 m): el cartel, justo pasada la cima en cada sentido
REMOVE_R = 200.0     # m: radio de un remove de la config


def _cfg():
    return getattr(_M.C, "PASS_SIGNS", dict())


def _listed():
    """Nombres de los puertos de PASSES (mapa de referencia): vía -> nombre o (nombre, (x, y))."""
    return {v[0] if isinstance(v, (tuple, list)) else v for v in getattr(_M.C, "PASSES", {}).values()}


def _ele(tag):
    m = re.match(r"\s*(-?\d+(?:[.,]\d+)?)", tag or "")
    return float(m.group(1).replace(",", ".")) if m else None


def osm_passes():
    """[(nombre, name:es, x, y, ele | None)] en coordenadas locales."""
    tr = _M.to_utm()
    W = _M.WIN
    out = []
    for e in json.loads(_M.OSM.read_text(encoding="utf-8"))["elements"]:
        t = e.get("tags") or {}
        if e["type"] != "node" or not t.get("name"):
            continue
        if t.get("mountain_pass") != "yes" and t.get("natural") != "saddle":
            continue
        x, y = tr.transform(e["lon"], e["lat"])
        out.append((t["name"], t.get("name:es"), x - W["x0"], y - W["y0"], _ele(t.get("ele"))))
    return out


def sign_name(name, name_es, style):
    if style == "es" and name_es and name_es != name:
        return f"{name_es} / {name}"
    return name


def _summit(st, j, listed=False):
    """(índice de la cima de la vía cerca de la muestra j, motivo si no vale). listed: sin subida mínima."""
    s, z = st.s, st.z
    near = np.flatnonzero(np.abs(s - s[j]) <= TOP_SNAP)
    i = int(near[np.argmax(z[near])])
    win = np.abs(s - s[i]) <= TOP_WIN
    if z[i] < z[win].max() - TOP_TOL:
        return i, "no es la cima de la vía"
    climbs = []
    for dr in (1, -1):
        rng = (s - s[i]) * dr
        m = (rng > 0) & (rng <= CLIMB_RANGE)
        climbs.append(z[i] - z[m].min() if m.any() else 0.0)
    if not listed and max(climbs) < _cfg().get("climb", CLIMB):
        return i, f"sube solo {max(climbs):.0f} m"
    return i, None


def find(strokes, log=print):
    """[(trazo, índice de la cima, nombre, name:es, ele)] y la lista de descartes [(nombre, motivo)]."""
    cfg = _cfg()
    W = _M.WIN
    rem = [np.array(p, float) - (W["x0"], W["y0"]) for p in cfg.get("remove", [])]
    cands = [(n, ne, x, y, ele) for n, ne, x, y, ele in osm_passes()]
    for a in cfg.get("add", []):
        x, y = np.array(a["at"], float) - (W["x0"], W["y0"])
        cands.append((a["name"], a.get("name_es"), x, y, a.get("ele")))
    found, skipped = [], []
    listed = _listed()
    for name, name_es, x, y, ele in cands:
        if any(np.hypot(x - r[0], y - r[1]) < REMOVE_R for r in rem):
            skipped.append((name, "quitado en la config"))
            continue
        hit = False
        for st in strokes:
            d, j = st.tree.query((x, y))
            if d > NEAR:
                continue
            hit = True
            i, why = _summit(st, int(j), name in listed or (name_es or "") in listed)
            if why:
                skipped.append((name, why))
                continue
            if any(f[0] is st and abs(st.s[f[1]] - st.s[i]) < 2 * TOP_WIN for f in found):
                continue                                   # el mismo puerto (collado y puerto en dos nodos)
            found.append((st, i, name, name_es, ele))
        if not hit and cfg.get("add") and any(a["name"] == name for a in cfg["add"]):
            skipped.append((name, f"a más de {NEAR:.0f} m de las vías"))
    return found, skipped


def candidates(strokes, found):
    """Cimas de la red con CLIMB de subida por los dos lados que no tienen puerto: [(x, y UTM, cota)]."""
    W = _M.WIN
    out = []
    from scipy.ndimage import maximum_filter1d
    for st in strokes:
        s, z = st.s, st.z
        step = max(float(np.median(np.diff(s))), 0.5)
        peak = z >= maximum_filter1d(z, size=2 * int(CAND_WIN / step) + 1, mode="nearest")
        last = -1e9
        for i in np.flatnonzero(peak):
            if s[i] - last < CAND_WIN:                     # rellano en lo alto: una sola
                continue
            ok = True
            for dr in (1, -1):
                rng = (s - s[i]) * dr
                m = (rng > 0) & (rng <= CLIMB_RANGE)
                ok &= bool(m.any()) and z[i] - z[m].min() >= CLIMB
            if ok and not any(f[0] is st and abs(s[f[1]] - s[i]) < CAND_WIN for f in found):
                out.append((st.xy[i][0] + W["x0"], st.xy[i][1] + W["y0"], float(z[i])))
                last = s[i]
    return out


AVOID = 35.0         # m a lo largo de la vía entre el cartel de puerto y uno de región del mismo sentido


def place(strokes, log=print, avoid=()):
    """Señales (kind "pass", como las de signs.place) en la cima de cada puerto, una por sentido. avoid = carteles
    de región (region_signs.place): si uno cae en la cima (un puerto en la frontera), el de puerto va AVOID m
    después de él."""
    if _cfg() is None:
        return []
    from signs import style_at
    found, skipped = find(strokes, log)
    out, names = [], []
    for st, i, name, name_es, ele in found:
        sty = style_at(st.xy[i])[0]
        e = int(round(ele if ele is not None else float(st.z[i])))
        key = f"pass:{sty}:{sign_name(name, name_es, sty)}|{e}"
        for dr in (1, -1):
            k = i + dr * SIGN_PAST
            for r in avoid:
                ds = (r["s"] - st.s[min(max(k, 0), len(st.s) - 1)]) * dr
                if r.get("road") == st.ref and abs(ds) < AVOID and np.dot(r["face"], -st.t[i] * dr) > 0.5:
                    k = int(np.argmin(np.abs(st.s - (r["s"] + dr * AVOID))))
            if 0 <= k < len(st.xy) and st.keep[k]:
                out.append(dict(kind="pass", key=key, st=st, i=int(k), dir=dr))
        names.append(f"{name} {e} m")
    log(f"puertos: {len(names)} con cartel" + (f" ({', '.join(names)})" if names else "")
        + (f"; descartados: " + ", ".join(f"{n} ({w})" for n, w in skipped) if skipped else ""))
    cand = candidates(strokes, found)
    if cand:
        log("puertos: cimas sin puerto en OSM (añadir con PASSES add si lo merecen): "
            + ", ".join(f"({x:.0f}, {y:.0f}) {z:.0f} m" for x, y, z in cand[:12]))
    return out


if __name__ == "__main__":                       # comprobación rápida sin build: rasante = MDT suavizado
    from scipy.ndimage import gaussian_filter, gaussian_filter1d, map_coordinates
    from scipy.spatial import cKDTree

    meta = json.loads(_M.DEM_META.read_text(encoding="utf-8"))
    h = gaussian_filter(np.load(_M.DEM_NPY), 1.2)
    W = _M.WIN

    class S:
        pass

    sts = []
    for d in _M.network()["strokes"]:
        p = np.array(d["pts"], float)
        sg = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
        s = np.arange(0, sg[-1], 2.0)
        if len(s) < 3:
            continue
        st = S()
        st.xy = np.column_stack([np.interp(s, sg, p[:, 0]), np.interp(s, sg, p[:, 1])])
        st.s = s
        x, y = st.xy[:, 0] + W["x0"], st.xy[:, 1] + W["y0"]
        z = map_coordinates(h, [(y - meta["y0"]) / meta["res"], (x - meta["x0"]) / meta["res"]], order=1,
                            mode="nearest")
        st.z = gaussian_filter1d(z, 10)
        st.tree = cKDTree(st.xy)
        st.keep = np.ones(len(s), bool)
        sts.append(st)
    import signs
    signs.style_at = lambda xy: ("es",)
    for r in place(sts):
        print(r["key"], r["dir"])
