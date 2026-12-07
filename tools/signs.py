"""F4 · Señalización vertical: peligro por curva, intersección, STOP / ceda el paso, entrada a población e
hitos kilométricos. Atlas dibujado con PIL; colocación a partir de los trazos resueltos de build_track.

En España se circula por la derecha: el sentido +s lleva las señales a su derecha (-left) mirando hacia -t.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pyproj import Transformer
from scipy.ndimage import gaussian_filter1d

import mapcfg as _M
import roundabouts
import sign_art as art

ROOT = Path(__file__).resolve().parents[1]
OSM = _M.OSM
ADVANCE = {"primary": 150.0, "secondary": 100.0, "tertiary": 80.0}   # m: preaviso mínimo por clase de vía

# curvas peligrosas: perfil de velocidades legales (ver curves())
VMAX = {"es": 90.0, "it": 90.0, "ch": 80.0}       # km/h: máxima legal en carretera convencional por estilo de país
VMAX_TOWN = 50.0                                  # km/h: en una travesía (polígonos residenciales de un pueblo)
CURVE_RMAX = 250.0          # m: tramo con radio menor que esto = curva (si gira al menos CURVE_DEFL)
CURVE_DEFL = 20.0           # grados de giro mínimo de una curva
CURVE_SMOOTH = 4.5          # muestras (2 m) de suavizado extra de la curvatura (≈ 10 m con el de build_track)
MU = 0.20                   # rozamiento + peralte: v_curva = √(g·R·μ) ≈ 5·√R km/h (30 m → 28; 100 m → 50)
ACC, DEC, T_REACT = 0.8, 2.5, 2.0    # m/s² al salir de una curva, m/s² frenando, s de reacción
DV_SIGN = 20.0              # km/h: llegada − curva a partir de la que va señal de curva
DV_HIDDEN = 10.0            # km/h: lo mismo si la curva no se ve desde donde hay que empezar a frenar
HIDDEN_EXTRA = 50.0         # m: preaviso de más para una curva escondida (cambio de rasante, ladera)
DV_SERIES = 15.0            # km/h: una curva cuenta en una sucesión si es así de lenta respecto a la llegada al tramo
SERIES_GAP = 500.0          # m entre curvas de una sucesión
SERIES_MIN = 3              # curvas mínimas de una sucesión
DV_SERIES_SINGLE = 10.0     # km/h: dentro de una sucesión, P-13 solo si la curva es así de más lenta que la mediana
SERIES_REPEAT = 5000.0      # m: se repite la señal de sucesión (con lo que queda) en las muy largas
ADVISE_MAX = 60.0           # km/h: velocidad aconsejada (S-7) bajo la señal de curva si la curva es más lenta
CURVE_ADV_MIN = 60.0        # m: preaviso mínimo de una señal de curva (40 en travesía); si no, la distancia de frenado


# ------------------------------------------------------------------------------ estilo por país
_ZONES = None


def style_at(xy):
    """Estilo de señales (sign_art.STYLES) de cada punto (locales). SIGN_STYLE de la config lo fija para todo el mapa;
    "auto" (por defecto) usa el país del límite de nivel 4 de OSM que contiene el punto (ISO3166-2 "ES-MD" -> es),
    y donde no hay límite, el del primer punto con país (o "es")."""
    global _ZONES
    xy = np.atleast_2d(np.asarray(xy, float))
    forced = getattr(_M.C, "SIGN_STYLE", "auto")
    if forced != "auto":
        return np.full(len(xy), forced, object)
    if _ZONES is None:
        _ZONES = []
        if (_M.DATA / "osm" / "boundaries.json").exists():
            import border_map
            from matplotlib.path import Path as MPath
            for name, lvl, rings, tg in border_map.load_regions(tags=True).values():
                st = art.COUNTRY_STYLE.get(tg.get("ISO3166-2", "")[:2])
                if lvl == 4 and st:
                    _ZONES.append((st, [MPath(r) for r in rings]))
    out = np.full(len(xy), None, object)
    for st, paths in _ZONES:
        ins = np.zeros(len(xy), bool)
        for pth in paths:
            ins ^= pth.contains_points(xy)
        out[ins & (out == None)] = st                                   # noqa: E711
    known = [v for v in out if v is not None]
    out[out == None] = known[0] if known else (_ZONES[0][0] if _ZONES else "es")    # noqa: E711
    return out


def draw_atlas(keys):
    """Atlas de las señales (sign_art.py) con las piezas de estilo que piden las claves."""
    return art.draw_atlas(set(keys), getattr(_M.C, "SIGN_ATLAS_MAXH", None))


# ------------------------------------------------------------------------------ colocación
def towns():
    """(nombre, x, y) de los pueblos y aldeas y polígonos landuse=residential (para el inicio del casco)."""
    tr = _M.to_utm()
    net = _M.network()
    win = net["window"]
    places, res = [], []
    for e in json.loads(OSM.read_text(encoding="utf-8"))["elements"]:
        tg = e.get("tags", {})
        if e["type"] == "node" and tg.get("place") in ("village", "town", "hamlet") and "name" in tg:
            x, y = tr.transform(e["lon"], e["lat"])
            places.append((tg["name"], x - win["x0"], y - win["y0"]))
        elif tg.get("landuse") == "residential" and "geometry" in e:
            x, y = tr.transform([g["lon"] for g in e["geometry"]], [g["lat"] for g in e["geometry"]])
            res.append(np.column_stack([np.array(x) - win["x0"], np.array(y) - win["y0"]]))
    return places, res


TOWN_GAP = 500.0     # m: hueco entre polígonos residenciales del mismo pueblo que no corta la travesía
TOWN_MIN = 100.0     # m: travesía más corta que esto, sin carteles (un polígono que la vía solo roza)


def _runs(lab):
    cut = np.flatnonzero(lab[1:] != lab[:-1]) + 1
    return [(int(r[0]), int(r[-1])) for r in np.split(np.arange(len(lab)), cut)]


def _town_labels(lab, s, gap=None, min_len=None):
    """Nombre del pueblo por muestra de una vía, limpio (en sitio): los huecos de menos de gap m entre zonas
    urbanas se rellenan; en un tramo urbano seguido con varios nombres, si alguno vuelve a salir (polígonos de dos
    pueblos vecinos intercalados) todo el tramo lleva el nombre que más ocupa; si no (A y luego B), los trozos de
    menos de min_len m pasan al vecino."""
    gap = TOWN_GAP if gap is None else gap
    min_len = TOWN_MIN if min_len is None else min_len
    rs = _runs(lab)
    for k in range(1, len(rs) - 1):                       # huecos cortos: el nombre de antes (luego se reparte)
        a, b = rs[k]
        if lab[a] == "" and lab[rs[k - 1][0]] and lab[rs[k + 1][0]] and s[b + 1] - s[a - 1] < gap:
            lab[a:b + 1] = lab[rs[k - 1][0]] if lab[rs[k - 1][0]] == lab[rs[k + 1][0]] else "*"
    urb = lab != ""
    for a, b in _runs(urb):
        if not urb[a]:
            continue
        seg = lab[a:b + 1]
        for j in range(1, len(seg)):                      # huecos entre nombres distintos: al de antes
            if seg[j] == "*":
                seg[j] = seg[j - 1]
        blocks = [[seg[x], x, y] for x, y in _runs(seg)]
        names = [n for n, _, _ in blocks]
        if len(set(names)) < len(names):                  # un nombre vuelve: el que más ocupa
            tot = {}
            for n, x, y in blocks:
                tot[n] = tot.get(n, 0) + s[a + y] - s[a + x]
            seg[:] = max(tot, key=tot.get)
        else:
            while len(blocks) > 1:
                ln = [s[a + y] - s[a + x] for _, x, y in blocks]
                k = int(np.argmin(ln))
                if ln[k] >= min_len:
                    break
                nb = k - 1 if k == len(blocks) - 1 or (k > 0 and ln[k - 1] > ln[k + 1]) else k + 1
                seg[blocks[k][1]:blocks[k][2] + 1] = blocks[nb][0]
                blocks = [[seg[x], x, y] for x, y in _runs(seg)]
        lab[a:b + 1] = seg
    return lab


def _town_rows(strokes):
    """{id(trazo): nombre del pueblo por muestra ("" fuera)}: polígonos residenciales con el place más cercano
    (< 900 m), limpios con _town_labels."""
    from matplotlib.path import Path as MPath
    places, res = towns()
    named = []
    for poly in res:
        if not places:
            break
        c = poly.mean(0)
        dn = [np.hypot(x - c[0], y - c[1]) for _, x, y in places]
        k = int(np.argmin(dn))
        if dn[k] <= 900:
            named.append((places[k][0], MPath(poly), poly.min(0), poly.max(0)))
    out = {}
    for st in strokes:
        lo, hi = st.xy.min(0), st.xy.max(0)
        town = np.full(len(st.xy), "", object)
        for name, path, pmin, pmax in named:
            if (pmax < lo).any() or (pmin > hi).any():
                continue
            inside = path.contains_points(st.xy) & (town == "")
            town[inside] = name
        out[id(st)] = _town_labels(town, st.s)
    return out


# ------------------------------------------------------------------------------ curvas peligrosas
def curves(st):
    """Curvas de una vía: lista de dict(a, b, R, turn, ring) (muestras de inicio y fin en +s, radio mínimo en m, +1
    izquierda / -1 derecha en +s, ring = paso por rotonda). Una curva es un tramo seguido con R < CURVE_RMAX que gira
    al menos CURVE_DEFL grados (curvatura suavizada ~10 m: un vértice anguloso de OSM no es una curva); las de un
    mismo sentido a menos de 20 m son una sola."""
    k = gaussian_filter1d(st.k, CURVE_SMOOTH)
    m = (np.abs(k) > 1.0 / CURVE_RMAX) & st.keep
    lab = np.where(m, np.sign(k), 0)
    out = []
    for a, b in _runs(lab):
        if lab[a] == 0:
            continue
        ds = np.gradient(st.s)[a:b + 1]
        defl = abs(float((k[a:b + 1] * ds).sum()))
        c = dict(a=a, b=b, R=1.0 / float(np.abs(k[a:b + 1]).max()), turn=int(lab[a]), defl=defl)
        if out and out[-1]["turn"] == c["turn"] and st.s[a] - st.s[out[-1]["b"]] < 20.0:
            o = out[-1]
            o.update(b=b, R=min(o["R"], c["R"]), defl=o["defl"] + defl)
        else:
            out.append(c)
    out = [c for c in out if np.degrees(c["defl"]) >= CURVE_DEFL]
    for c in out:
        c["ring"] = roundabouts.near_ring(st, c["a"], 10) or roundabouts.near_ring(st, c["b"], 10)
    return out


def v_curve(R):
    """km/h a los que se toma una curva de radio R con rozamiento + peralte MU."""
    return 3.6 * np.sqrt(9.81 * R * MU)


def brake_dist(va, vc):
    """m para pasar de va a vc km/h: reacción T_REACT más frenada a DEC."""
    va, vc = va / 3.6, vc / 3.6
    return va * T_REACT + max(0.0, va * va - vc * vc) / (2 * DEC)


def _hidden(st, tz, je, dr, d):
    """¿No se ve el principio de la curva (je) desde d m antes, a 1,1 m de altura sobre el carril (cambio de rasante,
    ladera)? El objeto, a 0,5 m sobre el carril."""
    if tz is None:
        return False
    i0 = int(np.clip(np.searchsorted(st.s, st.s[je] - dr * d), 0, len(st.xy) - 1))
    if abs(st.s[je] - st.s[i0]) < 30:
        return False
    o = -dr * st.hw / 2
    p0 = st.xy[i0] + o * st.left[i0]; p1 = st.xy[je] + o * st.left[je]
    z0 = float(st.lat_z(np.array([i0]), o)[0]) + 1.1; z1 = float(st.lat_z(np.array([je]), o)[0]) + 0.5
    t = np.linspace(0.05, 0.95, 19)
    P = p0[None] * (1 - t[:, None]) + p1[None] * t[:, None]
    ter = tz(P[:, 0], P[:, 1])
    return bool((np.nan_to_num(ter, nan=-1e9) > z0 * (1 - t) + z1 * t + 0.2).any())


def _len_text(m):
    km = max(0.5, round(m / 500.0) * 0.5)
    return (f"{km:.1f}".rstrip("0").rstrip(".")).replace(".", ",")


def curve_signs(st, strokes, find_main, town, tz, stats):
    """Señales de curva de una vía, por sentido. Perfil de velocidades legales: velocidad de llegada a una curva =
    la que se alcanza acelerando a ACC desde la curva anterior (o desde el extremo de la vía: 30 km/h si llega a un
    cruce como secundaria), con tope en la máxima legal (VMAX del país, VMAX_TOWN en travesía); velocidad de la curva
    = v_curve(R). Sucesión (curves_r / curves_l, P-14): desde una curva SERIES_MIN o más seguidas a menos de
    SERIES_GAP m entre sí, todas al menos DV_SERIES más lentas que la llegada al tramo (no a cada una) y alguna DV_SIGN;
    la señal va antes de la primera, del lado de la primera, con panel de la longitud del tramo (len:1,5) y se repite
    cada SERIES_REPEAT m. Curva suelta (P-13) donde llegada − curva >= DV_SIGN (DV_HIDDEN si no se ve desde donde hay
    que frenar; una curva escondida lleva la señal HIDDEN_EXTRA m antes); dentro de una sucesión, con la llegada desde la curva anterior
    y solo si además es DV_SERIES_SINGLE más lenta que la mediana de las del grupo (una sucesión de horquillas no
    lleva una P-13 en cada una). Con
    velocidad aconsejada (adv:N, S-7) si la curva es de ADVISE_MAX o menos. Preaviso: brake_dist, con CURVE_ADV_MIN
    de mínimo (40 m en travesía; antes ADVANCE de la clase, 150 m en una primary, y quedaban lejos) y 250 de máximo."""
    cs = curves(st)
    if not cs:
        return []
    n = len(st.xy)
    sty = style_at(st.xy[(cs[0]["a"] + cs[0]["b"]) // 2])[0]
    vmax_road = (getattr(_M.C, "SIGN_VMAX", None) or {}).get(sty, VMAX.get(sty, 90.0))
    out = []

    def vmax(i):
        return VMAX_TOWN if town[i] else vmax_road

    for dr in (1, -1):
        seq = cs if dr == 1 else cs[::-1]
        ent = [c["a"] if dr == 1 else c["b"] for c in seq]
        ext = [c["b"] if dr == 1 else c["a"] for c in seq]
        # arranque: extremo de la vía por el que se llega
        e0 = 0 if dr == 1 else n - 1
        end = st.ends[0 if dr == 1 else 1]
        v0 = 30.0 if isinstance(end, int) and find_main(st, strokes, st.xy[e0]) is not None else vmax(e0)
        prev_s, prev_v = st.s[e0], v0
        va, vc = [], []
        for c, je, jx in zip(seq, ent, ext):
            L = abs(st.s[je] - prev_s)
            v_a = min(vmax(je), 3.6 * np.sqrt((prev_v / 3.6) ** 2 + 2 * ACC * L))
            v_c = 30.0 if c["ring"] else min(vmax(je), float(v_curve(c["R"])))
            va.append(v_a); vc.append(v_c)
            prev_s, prev_v = st.s[jx], v_c

        def put(k, key, v_from, sub=(), extra=0.0):
            je = ent[k]
            d = brake_dist(v_from, vc[k]) + extra
            d = float(np.clip(d, 40.0 if town[je] else CURVE_ADV_MIN, 250.0 + extra))
            i = int(np.clip(np.searchsorted(st.s, st.s[je] - dr * d), 0, n - 1))
            if abs(st.s[je] - st.s[i]) < 30:
                return
            i = int(np.clip(i, 3, n - 4))
            if not st.keep[i]:
                return
            out.append(dict(kind="tri", key=key, st=st, i=i, dir=dr, sub=list(sub)))

        def single(k, v_from, v_typ=None):
            if seq[k]["ring"]:
                return
            if v_typ is not None and vc[k] > v_typ - DV_SERIES_SINGLE:
                return                                    # en una sucesión, solo las más lentas que el resto
            dv = v_from - vc[k]
            hid = DV_HIDDEN <= dv and _hidden(st, tz, ent[k], dr, brake_dist(v_from, vc[k]))
            if dv < DV_SIGN and not hid:
                return
            left = seq[k]["turn"] * dr > 0
            sub = [f"adv:{int(max(20, round(vc[k] / 10) * 10))}"] if vc[k] <= ADVISE_MAX and vc[k] < vmax(ent[k]) - 10 else []
            put(k, "curve_l" if left else "curve_r", v_from, sub, HIDDEN_EXTRA if hid else 0.0)
            stats["curve"] += 1; stats["advise"] += bool(sub); stats["hidden"] += bool(hid)

        k = 0
        while k < len(seq):
            if seq[k]["ring"]:
                k += 1; continue
            arr = va[k]
            j = k + 1
            if arr - vc[k] >= DV_SERIES:
                while (j < len(seq) and not seq[j]["ring"] and abs(st.s[ent[j]] - st.s[ext[j - 1]]) < SERIES_GAP
                       and vc[j] <= arr - DV_SERIES):
                    j += 1
            mem = list(range(k, j))
            if len(mem) >= SERIES_MIN and max(arr - vc[m] for m in mem) >= DV_SIGN:
                s_end = st.s[ext[j - 1]]
                v_typ = float(np.median([vc[m] for m in mem]))
                rep, first = st.s[ent[k]], True
                for m in mem:
                    if first or abs(st.s[ent[m]] - rep) >= SERIES_REPEAT:
                        left = seq[m]["turn"] * dr > 0
                        put(m, "curves_l" if left else "curves_r", arr if first else va[m],
                            [f"len:{_len_text(abs(s_end - st.s[ent[m]]))}"])
                        stats["series"] += 1
                        rep, first = st.s[ent[m]], False
                    else:
                        single(m, va[m], v_typ)   # dentro: llegada desde la anterior y más lenta que el grupo
                k = j
            else:
                single(k, va[k])
                k += 1
    return out


def place(strokes, find_main, tz=None):
    """Lista de señales: dict(kind, key, stroke, i, dir[, sub]) con i índice de muestra, dir = +1 / -1 (sentido) y sub
    = claves de los paneles complementarios bajo la placa (adv:40, len:1,5). Las claves de las piezas que dependen
    del país llevan el estilo (town:es:Nombre, townend:it:Nombre, km:es:REF:N). tz = terreno (visibilidad de las
    curvas); place.stats cuenta las señales de curva."""
    from matplotlib.path import Path as MPath
    out = []
    town_of = _town_rows(strokes)
    place.town_of = town_of                                 # para direction_signs
    # curvas: sucesiones (P-14) y curvas sueltas (P-13) por perfil de velocidades legales (curves())
    stats = dict(curve=0, series=0, advise=0, hidden=0)
    for st in strokes:
        out += curve_signs(st, strokes, find_main, town_of[id(st)], tz, stats)
    place.stats = stats
    # rotondas grandes por las que pasa la vía (roundabouts.py): P-4 antes, ceda y R-402 a la entrada
    for st in strokes:
        out += roundabouts.signs([st], ADVANCE[st.cls])
    # cruces: aviso en la principal y STOP / ceda en la secundaria
    for st in strokes:
        for kk, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            end_i = 0 if kk == 0 else len(st.xy) - 1
            mm = find_main(st, strokes, st.xy[end_i])
            if mm is None:
                continue
            main = mm[0] if isinstance(mm, tuple) else mm
            # en la secundaria, al llegar al cruce (sentido hacia el extremo)
            dr = 1 if kk == 1 else -1
            keep_idx = np.flatnonzero(st.keep)
            if not len(keep_idx):
                continue
            last = keep_idx[-1] if kk == 1 else keep_idx[0]
            i = last - dr * 4
            if 0 <= i < len(st.xy):
                key = "stop" if main.cls == "primary" or st.cls == "tertiary" else "yield"
                out.append(dict(kind="round" if key == "stop" else "tri", key=key, st=st, i=int(i), dir=dr))
            _, j = main.tree.query(st.xy[end_i])
            adv = int(ADVANCE[main.cls] / 2)
            for dr2 in (1, -1):
                i2 = j - dr2 * adv
                if 0 <= i2 < len(main.xy) and main.keep[i2]:
                    out.append(dict(kind="tri", key="cross", st=main, i=int(i2), dir=dr2))
    # entrada y fin de población: donde la carretera entra en un casco (landuse=residential) con nombre cercano; el
    # de fin de población (raya roja) en el mismo sitio para el que sale, a su derecha. Un pueblo suele ser muchos
    # polígonos residenciales (urbanizaciones, barrios) con huecos entre ellos, a veces intercalados con los de un
    # pueblo vecino: por vía, _town_labels une los de cada travesía (huecos de menos de TOWN_GAP m) y solo lleva
    # carteles si dura más de TOWN_MIN m (antes, un par de carteles en cada borde de cada polígono)
    for st in strokes:
        town = town_of[id(st)]
        cut = np.flatnonzero(town[1:] != town[:-1]) + 1
        for r in np.split(np.arange(len(town)), cut):
            a_, b_ = int(r[0]), int(r[-1])
            name = town[a_]
            if not name or st.s[b_] - st.s[a_] < TOWN_MIN:
                continue
            for e, entering_dir in ((a_ - 1, 1), (b_, -1)):          # muestra antes del límite en +s
                if e < 0 or e >= len(st.xy) - 1:
                    continue                                         # la vía empieza / acaba dentro del pueblo
                i = e - 10 if entering_dir == 1 else e + 11          # 20 m antes del límite
                if 0 <= i < len(st.xy) and st.keep[i]:
                    sty = style_at(st.xy[i])[0]
                    out.append(dict(kind="town", key=f"town:{sty}:{name}", st=st, i=int(i), dir=entering_dir))
                    out.append(dict(kind="town", key=f"townend:{sty}:{name}", st=st, i=int(i), dir=-entering_dir))
    # hitos kilométricos cada 1 km, en la margen derecha del sentido creciente (no en los estilos sin hitos)
    rng = np.random.default_rng(5)
    for st in strokes:
        base = int(rng.integers(2, 40))
        for km in range(1, int(st.s[-1] // 1000) + 1):
            i = int(np.argmin(np.abs(st.s - km * 1000)))
            sty = style_at(st.xy[i])[0]
            if st.keep[i] and art.STYLES[sty]["km"]:
                out.append(dict(kind="km", key=f"km:{sty}:{st.ref}:{base + km}", st=st, i=i, dir=1))
    return out


# ------------------------------------------------------------------------------ sitio libre
SIGN_CLEAR = 0.9     # m libres entre un poste y el borde de cualquier calzada o relleno de cruce
PLATE_CLEAR = 0.4    # m libres entre el extremo de una placa y el borde
SIGN_SHIFT = 10      # filas (2 m) que se puede mover una señal a lo largo de la vía para no pisar asfalto


class Clearance:
    """Asfalto de todas las vías (filas conservadas, con su semiancho) y de los rellenos de los cruces, para no plantar
    postes sobre la calzada. Una señal va a semiancho + 1,5 m del eje por la derecha: por dentro de una curva más
    cerrada que eso caía al otro lado del eje, en mitad de la calzada (y en una horquilla, en la otra rama)."""

    def __init__(self, strokes, fillets=()):
        from scipy.spatial import cKDTree
        from matplotlib.path import Path as MPath
        self.p = np.vstack([st.xy[st.keep] for st in strokes])
        self.hw = np.concatenate([st.hwv[st.keep] for st in strokes])
        self.kd = cKDTree(self.p)
        self.rmax = float(self.hw.max()) + SIGN_CLEAR
        self.fil = [(MPath(f["poly"]), np.asarray(f["poly"]).mean(0)) for f in fillets]
        self.taken = []                                   # (punto, radio) de placas ya puestas

    def take(self, p, r):
        """Sitio ocupado por una placa (centro p, radio r): ninguna otra se pone encima."""
        self.taken.append((np.asarray(p, float), float(r)))

    def free(self, q, margin=SIGN_CLEAR, r=0.0):
        """¿Están los puntos q libres de asfalto (a margin m del borde) y a más de r + radio de las placas puestas?"""
        q = np.atleast_2d(np.asarray(q, float))
        ok = np.ones(len(q), bool)
        for c, rr in self.taken:
            ok &= np.linalg.norm(q - c, axis=1) > r + rr
        if margin < 0:                                    # solo las placas puestas (señales en estructuras)
            return ok
        for k, nb in enumerate(self.kd.query_ball_point(q, self.rmax)):
            if nb:
                nb = np.array(nb)
                ok[k] &= not (np.linalg.norm(self.p[nb] - q[k], axis=1) < self.hw[nb] + margin).any()
        for pth, c in self.fil:
            m = ok & (np.linalg.norm(q - c, axis=1) < 60)
            if m.any():
                ok[m] &= ~pth.contains_points(q[m], radius=2 * margin) & ~pth.contains_points(q[m], radius=-2 * margin)
        return ok


def _covered(st):
    """Filas sin sitio para un poste: túnel, galería, puente o viaducto (structures.py, st.no_verge), y 2 filas más."""
    cov = np.asarray(getattr(st, "no_verge", np.zeros(len(st.xy), bool)), bool)
    if cov.any():
        cov = np.convolve(cov.astype(int), np.ones(5, int), "same") > 0
    return cov


def _struct_rows(st):
    """Estructura (structures.Struct) de cada fila de la vía o None: túnel, galería, viaducto cubierto, puente."""
    k = np.full(len(st.xy), None, object)
    for s_ in getattr(st, "structs", []) or []:
        if s_.kind in ("tunnel", "gallery", "cbridge", "bridge", "viaduct"):
            k[s_.i0:s_.i1 + 1] = s_
    return k


def _spot_struct(st, i, dr, side, w, kind, clear):
    """Sitio de una señal dentro de una estructura: (fila, punto, montaje). Túnel y pared de galería: colgada del
    hastial, sobre la acera ("wall"); lado abierto de una galería (valle) o de un viaducto cubierto: colgada del
    pilar más cercano (los pilares van cada G_PILLAR_EVERY m); puente y viaducto: poste corto sobre la imposta
    ("deck")."""
    import structures as S_
    ks = _struct_rows(st)
    s0 = ks[i]
    rows = [j for k in range(SIGN_SHIFT + 1) for j in ((i - dr * k, i + dr * k) if k else (i,))]
    open_side = s0.kind == "cbridge" or (s0.kind == "gallery" and np.sign(side) != getattr(s0, "hill", np.sign(side)))
    if open_side:                                        # filas de los pilares, de la más cercana a la más lejana
        pil = [int(np.clip(np.searchsorted(st.s, sk), s0.i0, s0.i1))
               for sk in np.arange(st.s[s0.i0] + 1.0, st.s[s0.i1] - 0.5, S_.G_PILLAR_EVERY)]
        rows = sorted(pil, key=lambda j: abs(j - i))[:3]
    for j in rows:
        if not (0 <= j < len(st.xy)) or ks[j] is not s0:
            continue
        if kind in ("tunnel", "gallery", "cbridge"):
            wall = S_.tunnel_width(st); off, mount = wall - 0.15 - w / 2, ("wall", wall)
        else:
            off, mount = st.hwv[j] + S_.CORNICE[kind] - 0.12, ("deck", None)
        p = st.xy[j] + side * off * st.left[j]
        if clear is None or clear.free(p, margin=-10.0, r=w / 2 + 1.5)[0]:
            if clear is not None:
                clear.take(p, w / 2)
            return j, p, mount
    return None


def _spot_tight(st, i, dr, side, w, clear):
    """Último recurso cuando no cabe ni la pequeña con su placa libre de asfalto (muro pegado a la calzada, vía
    estrecha): (fila, punto, montaje). Muro de contención: colgada de su cara ("wall", con ménsula); muro de
    sostenimiento: poste sobre su coronación; sin muro: poste a 0,5 m del borde. La placa va alta (LIFT_TIGHT) y puede
    volar sobre el borde de la calzada; el poste no pisa asfalto ni otra señal."""
    wl = getattr(st, "wall", None)
    cov = _covered(st)
    for k in range(SIGN_SHIFT + 1):
        for j in ((i - dr * k, i + dr * k) if k else (i,)):
            if not (0 <= j < len(st.xy)) or not st.keep[j] or cov[j]:
                continue
            o = wl[int(np.sign(side))][j] if wl is not None else np.nan
            if np.isfinite(o) and getattr(st, "wall_up")[int(np.sign(side))][j]:
                face_o = st.hwv[j] + o
                off, mount = face_o - 0.15 - w / 2, ("wall", face_o)
            elif np.isfinite(o):
                off, mount = st.hwv[j] + o - 0.2, ("tight", None)
            else:
                off, mount = st.hwv[j] + 0.5, ("tight", None)
            p = st.xy[j] + side * off * st.left[j]
            post_ok = mount[0] == "wall" or clear is None or clear.free(p, margin=0.3)[0]   # colgada: sin poste
            if post_ok and (clear is None or clear.free(p, margin=-10.0, r=w / 2 + 1.5)[0]):
                if clear is not None:
                    clear.take(p, w / 2)
                return j, p, mount
    return None


def _spot(st, i, dr, side, extra, clear, w=0.0):
    """(fila, punto) para un poste a la derecha del conductor (side) cerca de la fila i, con su placa de ancho w
    (perpendicular a la vía): la propia fila si el poste y los extremos de la placa están libres de asfalto; si no, la
    más cercana antes (hacia el conductor que llega) o después, hasta SIGN_SHIFT filas; None si no hay sitio."""
    extra = max(extra, w / 2 + PLATE_CLEAR + 0.3)        # placa ancha (paneles de población): sin volar sobre la calzada
    def at(j):
        off = _clear_of_wall(st, j, side, st.hwv[j] + extra, w)
        return st.xy[j] + side * off * st.left[j]
    cov = _covered(st)
    if clear is None:
        return (i, at(i)) if not cov[i] else None
    why = set()
    for k in range(SIGN_SHIFT + 1):
        for j in ((i - dr * k, i + dr * k) if k else (i,)):
            if not (0 <= j < len(st.xy)) or not st.keep[j]:
                why.add("cruce"); continue
            if cov[j]:
                why.add("túnel/puente"); continue
            p = at(j)
            face = -st.t[j] * dr; right = np.array([-face[1], face[0]])
            if not (clear.free(p)[0] and clear.free([p - right * w / 2, p + right * w / 2], PLATE_CLEAR).all()):
                why.add("asfalto o muro"); continue
            if not clear.free(p, r=w / 2 + 1.5)[0]:
                why.add("otra señal"); continue
            clear.take(p, w / 2)
            return j, p
    _spot.why = why
    return None


# ------------------------------------------------------------------------------ mallas
LIFT = {"tri": 1.5, "round": 1.5, "town": 1.6, "km": 0.0, "pre": 1.5, "pass": 1.6}     # m del borde de la calzada al borde inferior de la placa
POST = 0.035                                                   # m: semiancho del poste
SMALL = 0.9 / 1.35                                             # señal pequeña donde no cabe la grande (vía sin arcén)
SUB_GAP = 0.05                                                 # m entre la placa y sus paneles complementarios
LIFT_TIGHT = 2.0                                               # m: placa colgada de un muro o que vuela sobre el borde
PLATE = 0.02                                                   # m: separación entre anverso y reverso


def _post(X, Z, y0, y1, a, uv):
    """Poste de sección cuadrada de semiancho a entre las cotas y0 e y1, caras hacia fuera."""
    q = np.array([[X + a * a_, dy, Z + a * b_] for dy in (y0, y1) for a_, b_ in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    t = []
    for qa in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        t += [[qa[0], qa[1], qa[2]], [qa[0], qa[2], qa[3]]]
    t = np.array(t)
    a_, b_, c_ = q[t[:, 0]], q[t[:, 1]], q[t[:, 2]]
    nn = np.cross(b_ - a_, c_ - a_); mid = (a_ + b_ + c_) / 3 - q.mean(0)
    flip = (nn * mid).sum(1) < 0
    t[flip] = t[flip][:, [0, 2, 1]]
    return q, np.tile([[uv[0], uv[1]]], (8, 1)) + 0.001, t


def _beam(p0, p1, a, uv):
    """Barra de sección cuadrada de semiancho a entre dos puntos (coordenadas del KN5), caras hacia fuera."""
    d = p1 - p0; d /= np.linalg.norm(d) + 1e-9
    u = np.array([0.0, 1.0, 0.0]) if abs(d[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    s_ = np.cross(d, u); s_ /= np.linalg.norm(s_); u = np.cross(s_, d)
    q = np.array([p + a * (a_ * s_ + b_ * u) for p in (p0, p1) for a_, b_ in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    t = []
    for qa in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        t += [[qa[0], qa[1], qa[2]], [qa[0], qa[2], qa[3]]]
    t = np.array(t)
    a_, b_, c_ = q[t[:, 0]], q[t[:, 1]], q[t[:, 2]]
    nn = np.cross(b_ - a_, c_ - a_); mid = (a_ + b_ + c_) / 3 - q.mean(0)
    flip = (nn * mid).sum(1) < 0
    t[flip] = t[flip][:, [0, 2, 1]]
    return q, np.tile([[uv[0], uv[1]]], (8, 1)) + 0.001, t


def _plate(A, key, c, face, w, h, yb, L):
    """Anverso (celda del atlas) y reverso (silueta gris) de una placa de w x h m centrada en c, de cara a face."""
    right = np.array([-face[1], face[0]])                  # derecha del conductor, que mira hacia -face
    X0, Z0 = L(*(c - right * w / 2)); X1, Z1 = L(*(c + right * w / 2))
    quad = np.array([[X0, yb, Z0], [X1, yb, Z1], [X1, yb + h, Z1], [X0, yb + h, Z0]])
    fx, fz = face[0], -face[1]                             # dirección de la cara en X/Z del KN5
    tri = np.array([[0, 1, 2], [0, 2, 3]])
    nrm = np.cross(quad[1] - quad[0], quad[2] - quad[0])
    if nrm[0] * fx + nrm[2] * fz < 0:
        tri = tri[:, [0, 2, 1]]
    u0, v0, u1, v1 = A.uv(key)
    bu0, bv0, bu1, bv1 = A.uv(A.back[key])
    return [(quad + np.array([fx, 0, fz]) * PLATE, np.array([[u0, v1], [u1, v1], [u1, v0], [u0, v0]]), tri),
            (quad.copy(), np.array([[bu0, bv1], [bu1, bv1], [bu1, bv0], [bu0, bv0]]), tri[:, [0, 2, 1]])]


def meshes(signs, A, L, clear=None):
    """(pos KN5, uv, tris) de placas (anverso del atlas y reverso con la silueta en gris) y postes, detrás de la
    placa. Con clear (Clearance), ninguna sobre el asfalto: se mueven a lo largo de la vía o se quitan
    (sg["moved"] / sg["dropped"])."""
    plates, posts = [], []
    puv = A.uv("post")
    for sg in signs:
        st, i, dr = sg["st"], sg["i"], sg["dir"]
        side = -dr                                         # derecha del conductor
        w, h = A.size[sg["key"]]
        lift = LIFT[sg["kind"]]
        s_here = _struct_rows(st)[i] if sg["kind"] in ("tri", "round", "km") else None
        kind_here = s_here.kind if s_here is not None else ""
        mount = None
        if kind_here:                                      # dentro de un túnel, galería o puente: pequeña y montada en él
            if sg["kind"] != "km":
                w, h = w * SMALL, h * SMALL
                sg["small"] = True
            sp = _spot_struct(st, i, dr, side, w, kind_here, clear)
            if sp is not None:
                sp, mount = sp[:2], sp[2]
        else:
            sp = _spot(st, i, dr, side, 1.5 if sg["kind"] != "km" else 1.2, clear, w)
            if sp is None and sg["kind"] in ("tri", "round"):     # sin sitio (vía estrecha, muro): la de 90 / 60 cm
                w, h = w * SMALL, h * SMALL
                sp = _spot(st, i, dr, side, 1.5, clear, w)
                if sp is None:                                 # ni así: colgada del muro o volando sobre el borde
                    sp = _spot_tight(st, i, dr, side, w, clear)
                    if sp is not None:
                        sp, mount = sp[:2], sp[2]
                sg["small"] = sp is not None
        if sp is None:
            sg["dropped"] = True
            sg["why"] = ("otra señal en el túnel / puente" if kind_here
                         else "/".join(sorted(getattr(_spot, "why", set()))) or "?")
            continue
        sg["moved"] = sp[0] != i
        i, p = sp
        z = float(st.edge_z(i, side))
        face = -st.t[i] * dr                               # hacia el conductor que llega
        sg.update(p=p, face=face, z=z, mount=mount and mount[0])
        scale = w / A.size[sg["key"]][0]
        subs = [(k_, *(np.array(A.size[k_]) * scale)) for k_ in sg.get("sub", [])]   # paneles bajo la placa
        sub_h = sum(sh + SUB_GAP for _, _, sh in subs)

        def under(ytop):                                   # paneles complementarios, de arriba abajo
            res = []
            for k_, sw, sh in subs:
                ytop -= SUB_GAP + sh
                res += _plate(A, k_, p, face, sw, sh, ytop, L)
            return res

        if mount and mount[0] == "wall":                   # colgada del hastial (sobre la acera) o de un muro
            import structures as S_
            kerb = S_.T_KERB if kind_here else 0.0
            yb = z + kerb + (0.0 if sg["kind"] == "km" else LIFT_TIGHT)
            plates += _plate(A, sg["key"], p, face, w, h, yb, L) + under(yb)
            if sg["kind"] != "km":                         # ménsula: de la pared al centro de la placa, por detrás
                q0 = st.xy[i] + side * (mount[1] + 0.05) * st.left[i] - face * (POST + 0.012)
                q1 = p - face * (POST + 0.012)
                ym = yb + h * 0.5
                X0, Z0 = L(*q0); X1, Z1 = L(*q1)
                posts.append(_beam(np.array([X0, ym, Z0]), np.array([X1, ym, Z1]), 0.03, puv))
            continue
        base = z - 0.4
        if mount and mount[0] == "tight":                  # placa alta: puede volar sobre el borde de la calzada
            lift = LIFT_TIGHT
        if mount and mount[0] == "deck":                   # poste corto sobre la imposta del puente
            import structures as S_
            base = z + S_.KERB
            if sg["kind"] == "km":
                lift = S_.KERB
        if subs:                                           # el panel de abajo, a lift − 0,3 m
            lift += sub_h - 0.3
        plates += _plate(A, sg["key"], p, face, w, h, z + lift, L) + under(z + lift)
        if sg["kind"] != "km":                             # el hito es la propia placa sobre el suelo
            right = np.array([-face[1], face[0]])
            a_ = POST * (1.6 if w > 1.6 else 1.0)          # paneles anchos (preaviso, puerto): dos postes gruesos
            for sgn in ((-1, 1) if w > 1.6 else (0,)):
                # detrás del reverso: el poste no gira con la placa, a 45° su esquina sale a a·√2 del centro
                X, Z = L(*(p + right * sgn * w * 0.3 - face * (a_ * 1.42 + 0.012)))
                posts.append(_post(X, Z, base, z + lift + h * 0.8, a_, puv))
    return plates, posts


def _clear_of_wall(st, i, side, off, w=0.0):
    """Separación del borde para un poste con placa de ancho w: la placa entera delante de la cara de un muro de
    contención (slopes.py), en la cuneta."""
    wl = getattr(st, "wall", None)
    if wl is None:
        return off
    o = wl[int(np.sign(side))][i]
    if np.isfinite(o):                                  # contención: en la cuneta; sostenimiento: sobre la plataforma
        return min(off, st.hwv[i] + o - (0.35 if getattr(st, "wall_up")[int(np.sign(side))][i] else 0.45) - w / 2)
    return off


# ------------------------------------------------------------------------------ paneles direccionales
CHEV_R = 90.0        # radio por debajo del cual hay panel en el exterior de la curva
CHEV_SPACING, CHEV_MIN, CHEV_MAX, CHEV_N = 0.25, 5.0, 20.0, 6     # separación = 0,25·R (5-20 m), hasta 6 por sentido
CHEV_GAP = 15        # muestras (30 m) de tramo no cerrado que no parten una curva (si sigue girando al mismo lado)


def chevron_panels(strokes, clear=None):
    """Paneles en el exterior de las curvas cerradas (R < CHEV_R), orientados hacia el conductor que llega, con los
    chevrones apuntando hacia donde gira la vía, a lo largo de todo el tramo cerrado y tanto más juntos cuanto más
    cerrada es la curva: cada CHEV_SPACING·R m (entre CHEV_MIN y CHEV_MAX), hasta CHEV_N por sentido; si no caben,
    más separados (una horquilla de 30 m lleva 6 a ~9 m; una curva de 80 m, 2-3 a 20 m). Cada curva es un tramo
    cerrado que gira siempre al mismo lado: en una S, cada curva lleva los suyos en su exterior (antes, dos curvas
    seguidas eran un grupo con el lado y la flecha de la más cerrada, y la otra los llevaba por dentro o al revés).
    Con clear, ninguno sobre el asfalto (otra rama de una horquilla, otra vía, un relleno): se quitan."""
    out = []
    for st in strokes:
        R = 1 / np.maximum(np.abs(st.k), 1e-4)
        sharp = (R < CHEV_R) & st.keep
        if not sharp.any():
            continue
        cov = _covered(st)
        ks = gaussian_filter1d(st.k, CURVE_SMOOTH)
        lab = np.where(sharp, np.sign(st.k), 0)
        groups = []                                            # tramos cerrados de un mismo sentido de giro
        for a, b in _runs(lab):
            if lab[a] == 0:
                continue
            if groups and groups[-1][2] == lab[a] and a - groups[-1][1] <= CHEV_GAP                     and not (lab[groups[-1][1]:a] == -lab[a]).any():
                groups[-1][1] = b
            else:
                groups.append([a, b, lab[a]])
        for a, b, sgn in groups:
            g = np.arange(a, b + 1)
            g = g[sharp[g] & (np.sign(st.k[g]) == sgn)]
            if len(g) < 3:
                continue
            apex = g[np.argmax(np.abs(st.k[g]))]
            outer = -np.sign(st.k[apex])                       # lado exterior (+1 izquierda)
            r_s = 1.0 / max(float(np.abs(ks[g]).max()), 1e-4)  # radio con la curvatura suavizada (no la de un vértice)
            s0, s1 = st.s[g[0]], st.s[g[-1]]
            sp = float(np.clip(max(CHEV_SPACING * r_s, (s1 - s0) / (CHEV_N - 1)), CHEV_MIN, CHEV_MAX))
            n_p = int(np.clip((s1 - s0) // sp + 1, 1, CHEV_N))
            pos = (s0 + s1) / 2 + (np.arange(n_p) - (n_p - 1) / 2) * sp
            for dr in (1, -1):
                turn_left = st.k[apex] * dr > 0
                for sk in pos:
                    i = int(np.clip(np.searchsorted(st.s, sk), 0, len(st.xy) - 1))
                    if not st.keep[i] or cov[i]:
                        continue
                    # los dos sentidos, uno junto al otro a lo largo de la vía (no espalda con espalda: los postes de
                    # uno asomaban por delante del otro)
                    p = st.xy[i] + outer * _clear_of_wall(st, i, outer, st.hwv[i] + 1.6, 1.2) * st.left[i] - dr * 0.8 * st.t[i]
                    if clear is not None and not clear.free(p)[0]:
                        continue
                    if clear is not None:
                        clear.take(p, 0.7)
                    j = int(np.clip(i - dr * 25, 0, len(st.xy) - 1))                       # conductor a 50 m
                    drv = st.xy[j] - dr * 0.0
                    face = drv - p; face /= np.linalg.norm(face) + 1e-9
                    sty = style_at(p)[0]
                    out.append(dict(p=p, z=float(st.edge_z(i, outer)), face=face,
                                    key=f"chev_l:{sty}" if turn_left else f"chev_r:{sty}"))
    return out


def panel_meshes(panels, A, L, lift=1.0):
    """Placa (anverso del atlas, reverso con la silueta en gris) sobre dos postes, detrás de la placa; tamaño de la
    celda (sign_art.STYLES[...]["chev"]["size"])."""
    plates, posts = [], []
    puv = A.uv("post")
    for pn in panels:
        p, z, face = pn["p"], pn["z"], pn["face"]
        w, h = A.size[pn["key"]]
        right = np.array([-face[1], face[0]])
        plates += _plate(A, pn["key"], p, face, w, h, z + lift, L)
        for sgn in ((-1, 1) if w > 0.9 else (0,)):
            X, Z = L(*(p + right * sgn * w * 0.35 - face * (0.03 + 0.012)))
            posts.append(_post(X, Z, z - 0.4, z + lift + h - 0.05, 0.03, puv))
    return plates, posts


def dump(signs, panels, path):
    """Lista de señales colocadas (clave, UTM, cara) en un json, para revisarlas (tools/sign_views.py)."""
    W = _M.WIN
    rows = [dict(key=x["key"], x=float(x["p"][0] + W["x0"]), y=float(x["p"][1] + W["y0"]), z=float(x["z"]),
                 fx=float(x["face"][0]), fy=float(x["face"][1]), w=float(x.get("w", 0)), mount=x.get("mount"), sub=x.get("sub") or None) for x in list(signs) + list(panels) if "p" in x]
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding="utf-8")
