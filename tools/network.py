"""Red vial de la ventana B2 a partir de OSM: tramos, cruces, continuidad y finales de mapa.

Uso:  .venv\\Scripts\\python.exe tools\\network.py
Salida: maps/<id>/network.json (editable) y maps/<id>/out/network.png
Coordenadas locales: metros desde la esquina SO de la ventana B2 (x = este, y = norte).
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.ndimage import gaussian_filter1d

import mapcfg as M

OSM = M.OSM
OUT_JSON = M.NETWORK
OUT_PNG = M.OUT / "network.png"

# ventana jugable (esquina SO en el CRS del mapa y tamaño): maps/<id>/config.py
WIN_X0, WIN_Y0, WIN_W, WIN_H = M.WIN["x0"], M.WIN["y0"], M.WIN["w"], M.WIN["h"]
CLIP = 60.0                # las carreteras terminan a 60 m del borde de la ventana
STEP = 2.0
JUNCTION_MERGE = 22.0      # nudos a menos de esta distancia se fusionan en un cruce

INCLUDE = M.C.INCLUDE                          # ref de OSM -> nombre del trazo
WAY_INCLUDE = getattr(M.C, "WAY_INCLUDE", {})  # vías sin código por id de OSM (nombre -> ids de way)
X_CUT = getattr(M.C, "X_CUT", {})              # ref -> x local máxima (cortar antes del borde)
# ref -> dict(x0=, x1=, y0=, y1=) en m locales: caja a la que se recorta la vía (claves opcionales)
WAY_EXCLUDE = set(getattr(M.C, "WAY_EXCLUDE", ()))  # ids de way que no entran (p. ej. un sentido de un tramo desdoblado)
CUT = {r: dict(x1=v) for r, v in X_CUT.items()} | getattr(M.C, "CUT", {})
# tramo de una vía (modo pasillo): nombre del trazo -> [(x, y) UTM inicio, (puntos de paso...), (x, y) UTM fin]. La vía
# se corta en el inicio y el fin (finales de mapa con explanada de giro; no se corta si el punto cae en un cruce o en
# el final de la vía) y solo queda el camino más corto que pasa por los puntos de paso en orden
SEGMENT = getattr(M.C, "SEGMENT", {})
SEG_ENDS = []              # puntos de corte de SEGMENT (locales): no son muñones ni se unen a otras vías
# ruta por puntos de paso (mapas lineales): dict(points=[(x, y) UTM, ...], prefer=[refs]). network.py busca en OSM el
# camino más corto que pasa por los puntos en orden, respetando los sentidos únicos (rotondas y calzadas de autovía en
# su sentido), prefiriendo las vías de 'prefer' y las calles de los pueblos a otras carreteras. Cada trozo toma el
# nombre de su ref (o el de la vía anterior si no tiene: travesías, enlaces). Se suma a INCLUDE / WAY_INCLUDE.
ROUTE = getattr(M.C, "ROUTE", None)
SPLIT_REFS = bool((ROUTE or {}).get("split_refs", False))
# enlaces sin código en mapas de área: nombre -> [(x, y) UTM, ...] o dict(points=[...], pad=True). network.py busca en
# OSM el camino más corto por los puntos (prefiere carreteras a calles y pistas de servicio) y lo añade con ese nombre;
# los trozos que ya son vías de INCLUDE se quedan con su ref. pad=True: el último punto es un final de vía (ramal a una
# playa...) con explanada de giro. Sin ids de way en la config.
LINKS = getattr(M.C, "LINKS", {})
RING_TAGS = ("roundabout", "circular")   # junction=* de los anillos de rotonda
# rotondas grandes enteras (radio >= ROUNDABOUT_MIN_R): sus arcos no se funden como triángulo y el anillo cerrado se
# parte en dos lejos de las salidas. Sin la opción (mapas anteriores) se funden como cualquier triángulo pequeño
KEEP_ROUNDABOUTS = bool(getattr(M.C, "KEEP_ROUNDABOUTS", False))
RING_MIN_R = float(getattr(M.C, "ROUNDABOUT_MIN_R", 18.0))


def _ring(t, g):
    """Arco de una rotonda grande que se conserva (ver KEEP_ROUNDABOUTS): radio del círculo ajustado a sus puntos."""
    if not KEEP_ROUNDABOUTS or t.get("junction") not in RING_TAGS or len(g) < 3:
        return False
    x, y = g[:, 0] - g[:, 0].mean(), g[:, 1] - g[:, 1].mean()
    A = np.column_stack([x, y, np.ones(len(g))])
    (a, b, c), *_ = np.linalg.lstsq(A, x * x + y * y, rcond=None)
    r = float(np.sqrt(max(c + (a * a + b * b) / 4, 0.0)))
    return r >= RING_MIN_R
CLASS_RANK = {"primary": 3, "secondary": 2, "tertiary": 1, "unclassified": 0}
# sección transversal por clase: semiancho de asfalto, posición de la línea de borde, línea central
SECTIONS = {
    "primary":   dict(hw=4.25, edge_line=3.50, center="dashed"),
    "secondary": dict(hw=3.00, edge_line=2.85, center="dashed"),
    "tertiary":  dict(hw=2.90, edge_line=2.75, center="dashed"),
}


def load_ways():
    T = M.to_utm()
    d = json.loads(OSM.read_text(encoding="utf-8"))
    ways = []
    # WAY_INCLUDE admite el id del way o (id, (x, y), (x, y)) UTM: solo el tramo del way entre esos dos puntos
    # (calles de OSM que son un solo way largo y de las que la ruta usa un trozo)
    own_of, part_of = {}, {}
    for r, ids in WAY_INCLUDE.items():
        for it in ids:
            if isinstance(it, tuple):
                own_of[it[0]] = r; part_of[it[0]] = (np.array(it[1]) - [WIN_X0, WIN_Y0], np.array(it[2]) - [WIN_X0, WIN_Y0])
            else:
                own_of[it] = r
    for e in d["elements"]:
        t = e.get("tags", {})
        if e.get("id") in WAY_EXCLUDE:
            continue
        own = own_of.get(e.get("id")) if e["type"] == "way" else None
        if own and "geometry" in e:
            g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [WIN_X0, WIN_Y0]
            if e["id"] in part_of:
                i0, i1 = sorted(int(np.argmin(np.linalg.norm(g - q, axis=1))) for q in part_of[e["id"]])
                g = g[i0:i1 + 1]
            ways.append(dict(ref=own, cls="tertiary", name=t.get("name", ""), bridge=t.get("bridge") == "yes", pts=g,
                             ring=_ring(t, g)))
            continue
        ref = M.osm_ref(t)
        if e["type"] != "way" or ref not in INCLUDE or t.get("highway") not in CLASS_RANK:
            continue
        g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [WIN_X0, WIN_Y0]
        ways.append(dict(ref=INCLUDE[ref], cls=t["highway"], name=t.get("name", ""),
                         bridge=t.get("bridge") == "yes", pts=g, ring=_ring(t, g)))
    if ROUTE:
        ways += route_ways(d, T)
    for name, spec in LINKS.items():
        spec = spec if isinstance(spec, dict) else dict(points=spec)
        ways += path_ways(d, T, spec["points"], name=name, pad=spec.get("pad", False))
    return ways


DRIVABLE = {"motorway": 1, "trunk": 1, "primary": 1, "secondary": 1, "tertiary": 1, "unclassified": 2,
            "residential": 2, "living_street": 2, "service": 6, "motorway_link": 1.5, "trunk_link": 1.5,
            "primary_link": 1.5, "secondary_link": 1.5, "tertiary_link": 1.5}


def route_ways(d, T):
    """Trozos de way de la ruta ROUTE (camino más corto por los puntos de paso, con sentidos únicos)."""
    # pad_end=False: el final no es explanada sino un cruce con la propia ruta (recorrido que cierra un bucle)
    out = path_ways(d, T, ROUTE["points"], prefer=set(ROUTE.get("prefer", ())), pad=ROUTE.get("pad_end", True))
    # el principio también es final (explanada) con ROUTE['pad_start']. Sin él, puede empalmar con la vía de la que sale
    if ROUTE.get("pad_start"):
        SEG_ENDS.append(np.array(out[0]["pts"][0]))
    return out


_LINK_USED = set()          # (id de way, índice de segmento) ya usados por un enlace de LINKS


def path_ways(d, T, points, prefer=(), name=None, pad=False):
    """Camino más corto en OSM por los puntos de paso (UTM), con sentidos únicos -> trozos de way.
    name=None (ROUTE): cada trozo toma su ref si está en prefer, o el nombre del anterior; se prefieren las vías de
    'prefer' y las travesías de pueblo. name (LINKS): se prefieren carreteras a calles; los trozos de vías de
    INCLUDE se descartan (ya están) y el resto se llama name. pad: el último punto es un final con explanada."""
    import heapq
    prefer = set(prefer)
    geo, adj = {}, defaultdict(list)
    for e in d["elements"]:
        t = e.get("tags", {})
        if e["type"] != "way" or t.get("highway") not in DRIVABLE or "geometry" not in e or e["id"] in WAY_EXCLUDE:
            continue
        g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [WIN_X0, WIN_Y0]
        geo[e["id"]] = (g, t)
        ow = t.get("oneway")
        fwd_only = ow in ("yes", "true", "1") or t.get("junction") in ("roundabout", "circular") \
            or (t["highway"] in ("motorway", "motorway_link") and ow != "no")
        rev_only = ow == "-1"
        if name is not None and t.get("junction") not in ("roundabout", "circular"):
            fwd_only = rev_only = False                 # enlaces: en el juego la vía es de doble sentido
        if name is None:
            f = 0.8 if t.get("ref") in prefer else DRIVABLE[t["highway"]] * (1.0 if t["highway"] in (
                "residential", "living_street", "unclassified", "service") or "_link" in t["highway"] else 3.0)
        else:
            f = DRIVABLE[t["highway"]] * (3.0 if t.get("surface") in ("unpaved", "dirt", "gravel", "ground", "compacted")
                                          or t.get("access") in ("private", "no") else 1.0)
        ks = [key(q) for q in g]
        for i in range(len(g) - 1):
            w = float(np.linalg.norm(g[i + 1] - g[i])) * f
            if not rev_only:
                adj[ks[i]].append((ks[i + 1], w, e["id"], i, i + 1))
            if not fwd_only:
                adj[ks[i + 1]].append((ks[i], w, e["id"], i + 1, i))
    keys = list(adj); P = np.array(keys)
    pref_keys = np.array([k for k in keys if any(geo[wid][1].get("ref") in prefer for _, _, wid, _, _ in adj[k])])

    def snap(u):
        q = np.array(u, float) - [WIN_X0, WIN_Y0]
        for cand in (pref_keys, P):
            if len(cand):
                j = int(np.argmin(np.hypot(*(cand - q).T)))
                if np.hypot(*(cand[j] - q)) < 150 or cand is P:
                    return tuple(cand[j])
    pts = [snap(u) for u in points]
    steps = []
    for a, b in zip(pts[:-1], pts[1:]):
        dist, prev, h, n_ = {a: 0.0}, {}, [(0.0, 0, a)], 0
        while h:
            dd, _, v = heapq.heappop(h)
            if v == b:
                break
            if dd > dist[v]:
                continue
            for u, w, wid, i, j in adj[v]:
                if dd + w < dist.get(u, 1e18):
                    dist[u] = dd + w; prev[u] = (v, wid, i, j); n_ += 1
                    heapq.heappush(h, (dd + w, n_, u))
        if b not in prev:
            raise SystemExit(f"{name or 'ROUTE'}: sin camino entre ({a[0] + WIN_X0:.0f}, {a[1] + WIN_Y0:.0f}) y "
                             f"({b[0] + WIN_X0:.0f}, {b[1] + WIN_Y0:.0f})")
        leg, v = [], b
        while v != a:
            v, wid, i, j = prev[v]; leg.append((wid, i, j))
        steps += leg[::-1]
    # tramos contiguos por way -> trozos con nombre (ref, o el del trozo anterior)
    runs = []
    for wid, i, j in steps:
        if runs and runs[-1][0] == wid and runs[-1][2] == i:
            runs[-1][2] = j
        else:
            runs.append([wid, i, j])
    # enlaces: los tramos de way que ya usó otro enlace no se repiten (dos lazos que comparten un trozo)
    if name is not None:
        split = []
        for wid, i, j in runs:
            a_, b_ = sorted((i, j)); cur = None
            for k in range(a_, b_):
                if (wid, k) in _LINK_USED:
                    cur = None
                    continue
                _LINK_USED.add((wid, k))
                if cur is None:
                    cur = [wid, k, k + 1]; split.append(cur)
                else:
                    cur[2] = k + 1
        runs = split
    out, last, km = [], None, defaultdict(float)
    for wid, i, j in runs:
        g, t = geo[wid]
        a_, b_ = sorted((i, j))
        q = g[a_:b_ + 1]
        if name is not None:
            r_ = M.osm_ref(t)
            if r_ in INCLUDE:
                # ya está como vía de INCLUDE... salvo que su recorte CUT la deje fuera aquí (p. ej. una vía por el
                # centro de un pueblo, del que el enlace usa un trozo): entonces el trozo es del enlace
                bx = _box(INCLUDE[r_]); m_ = q[len(q) // 2]
                if bx[0] <= m_[0] <= bx[1] and bx[2] <= m_[1] <= bx[3]:
                    continue
            nm = name
        else:
            nm = t.get("ref") if t.get("ref") in prefer else None
            nm = nm or last or t.get("ref") or "ruta"
            last = nm
        cls = t["highway"].replace("_link", "") if t["highway"].replace("_link", "") in CLASS_RANK else "tertiary"
        if t["highway"] in ("motorway", "trunk", "motorway_link", "trunk_link"):
            cls = "primary"
        out.append(dict(ref=nm, cls=cls, name=t.get("name", ""), bridge=t.get("bridge") == "yes",
                        route=name is None, pts=q, ring=_ring(t, q)))
        km[nm] += float(np.linalg.norm(np.diff(q, axis=0), axis=1).sum())
    # final (explanada de giro, sin uniones con otras vías)
    if pad and out:
        SEG_ENDS.append(np.array(out[-1]["pts"][-1]))
    print(f"  {'enlace' if name else 'ruta'}: " + ", ".join(f"{r} {v / 1000:.1f} km" for r, v in km.items())
          + f"; {len(runs)} trozos de {len({r[0] for r in runs})} ways")
    return out


def key(p):
    return (round(float(p[0]), 2), round(float(p[1]), 2))


def build_graph(ways):
    """Parte las vías en aristas entre vértices de grado != 2."""
    deg = defaultdict(int)
    for w in ways:
        for i, p in enumerate(w["pts"]):
            k = key(p)
            deg[k] += 1 if 0 < i < len(w["pts"]) - 1 else 1
            if 0 < i < len(w["pts"]) - 1:
                deg[k] += 1
    # deg cuenta incidencias de aristas: interior = 2, extremo = 1
    edges = []
    for w in ways:
        cur = [w["pts"][0]]
        for p in w["pts"][1:]:
            cur.append(p)
            if deg[key(p)] != 2 and len(cur) > 1:
                edges.append(dict(ref=w["ref"], cls=w["cls"], bridge=w["bridge"], route=w.get("route", False),
                                  ring=w.get("ring", False), pts=np.array(cur)))
                cur = [p]
        if len(cur) > 1:
            edges.append(dict(ref=w["ref"], cls=w["cls"], bridge=w["bridge"], route=w.get("route", False),
                              ring=w.get("ring", False), pts=np.array(cur)))
    return edges


def _box(ref):
    """Caja (x0, x1, y0, y1) en la que se queda la vía: ventana menos CLIP, recortada con CUT."""
    c = CUT.get(ref, {})
    return (max(CLIP, c.get("x0", -1e9)), min(WIN_W - CLIP, c.get("x1", 1e9)),
            max(CLIP, c.get("y0", -1e9)), min(WIN_H - CLIP, c.get("y1", 1e9)))


def clip_edges(edges):
    out = []
    for e in edges:
        p = e["pts"]
        box = _box(e["ref"])
        x0, x1, y0, y1 = box
        ins = (p[:, 0] > x0) & (p[:, 0] < x1) & (p[:, 1] > y0) & (p[:, 1] < y1)
        if ins.all():
            out.append(dict(e, ends=["?", "?"])); continue
        # trozos interiores; el punto de corte con el borde se añade como final de mapa
        cur, start_cut = [], False
        for i in range(len(p)):
            if ins[i]:
                if not cur and i > 0:
                    cur.append(_cross(p[i - 1], p[i], box)); start_cut = True
                cur.append(p[i])
            elif cur:
                cur.append(_cross(p[i - 1], p[i], box))
                out.append(dict(e, pts=np.array(cur), ends=["mapend" if start_cut else "?", "mapend"]))
                cur, start_cut = [], False
        if cur:
            out.append(dict(e, pts=np.array(cur), ends=["mapend" if start_cut else "?", "?"]))
    return [e for e in out if len(e["pts"]) > 1]


def _seg_end(q, tol=5.0):
    return any(np.hypot(q[0] - c[0], q[1] - c[1]) < tol for c in SEG_ENDS)


def _plen(p):
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) if len(p) > 1 else 0.0


def _locate(edges, ref, q):
    """Punto de las aristas de ref más cercano a q: (distancia, índice de arista, segmento, punto)."""
    best = None
    for ei, e in enumerate(edges):
        if e["ref"] != ref:
            continue
        a, b = e["pts"][:-1], e["pts"][1:]; ab = b - a
        t = np.clip(((q - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-9), 0, 1)
        c = a + t[:, None] * ab
        d = np.linalg.norm(c - q, axis=1); j = int(np.argmin(d))
        if best is None or d[j] < best[0]:
            best = (float(d[j]), ei, j, c[j])
    if best is None or best[0] > 150:
        raise SystemExit(f"SEGMENT: {ref} no pasa cerca de ({q[0] + WIN_X0:.0f}, {q[1] + WIN_Y0:.0f})"
                         + (f" (a {best[0]:.0f} m)" if best else ""))
    return best


def _split_at(edges, ref, q, end=True, snap=3.0):
    """Parte la arista de ref más cercana a q por su proyección. end=True: los dos trozos acaban en 'mapend' (corte
    del tramo); end=False: quedan unidos (punto de paso). Si la proyección cae a menos de snap m de un extremo de la
    arista (un cruce o el final de la vía), no se corta. Devuelve el punto (local) del vértice resultante."""
    _, ei, j, c = _locate(edges, ref, q)
    e = edges[ei]
    for k in (0, -1):
        if np.hypot(*(c - e["pts"][k])) < snap:
            return e["pts"][k].copy(), False
    edges.pop(ei)
    p = e["pts"]
    p1 = np.vstack([p[:j + 1], c]); p2 = np.vstack([c, p[j + 1:]])
    tag = "mapend" if end else "?"
    for pp, ends in ((p1, [e["ends"][0], tag]), (p2, [tag, e["ends"][1]])):
        pp = pp[np.r_[True, np.linalg.norm(np.diff(pp, axis=0), axis=1) > 1e-3]]
        if len(pp) > 1:
            edges.append(dict(e, pts=pp, ends=list(ends)))
    return c, True


def apply_segments(edges):
    """SEGMENT: ref -> [inicio, (puntos de paso...), fin] en UTM. Corta la vía en el inicio y el fin (salvo que caigan
    en un cruce o en el final de la vía) y se queda con las aristas del camino más corto que pasa por los puntos de
    paso en orden; el resto de aristas de esa vía se quitan."""
    import heapq
    for ref, pts in SEGMENT.items():
        loc = [np.array(u, float) - [WIN_X0, WIN_Y0] for u in pts]
        if len(loc) < 2:
            raise SystemExit(f"SEGMENT: {ref} necesita al menos inicio y fin")
        verts = []
        for k, q in enumerate(loc):
            last = k in (0, len(loc) - 1)
            c, cut = _split_at(edges, ref, q, end=last)
            verts.append(c)
            if cut and last:
                SEG_ENDS.append(c)

        def vid(q):
            for k, c in enumerate(verts):
                if np.hypot(*(q - c)) < 1e-3:
                    return ("P", k)
            return key(q)
        mine = [i for i, e in enumerate(edges) if e["ref"] == ref and not e.get("route")]   # ROUTE aparte
        adj = defaultdict(list)
        for i in mine:
            a, b = vid(edges[i]["pts"][0]), vid(edges[i]["pts"][-1])
            w = _plen(edges[i]["pts"])
            adj[a].append((b, i, w)); adj[b].append((a, i, w))
        keep, total = set(), 0.0
        for k in range(len(verts) - 1):
            src, dst = ("P", k), ("P", k + 1)
            dist, prev, heap, n_ = {src: 0.0}, {}, [(0.0, 0, src)], 0
            while heap:
                d, _, v = heapq.heappop(heap)
                if v == dst:
                    break
                if d > dist.get(v, 1e18):
                    continue
                for u, i, w in adj[v]:
                    if i in keep:
                        continue                       # no volver por lo ya recorrido
                    if d + w < dist.get(u, 1e18):
                        dist[u] = d + w; prev[u] = (v, i); n_ += 1
                        heapq.heappush(heap, (d + w, n_, u))
            if dst not in prev:
                raise SystemExit(f"SEGMENT: no hay camino por {ref} entre los puntos {k} y {k + 1}")
            v = dst
            while v != src:
                v, i = prev[v]; keep.add(i)
            total += dist[dst]
        drop = set(mine) - keep
        edges[:] = [e for i, e in enumerate(edges) if i not in drop]
        print(f"  tramo {ref}: {total / 1000:.2f} km por {len(loc)} puntos ({len(keep)} aristas, {len(drop)} fuera)")
    return edges


def _cross(a, b, box):
    x0, x1, y0, y1 = box
    best = 1.0
    for dim, lims in ((0, (x0, x1)), (1, (y0, y1))):
        for lim in lims:
            if (a[dim] - lim) * (b[dim] - lim) < 0:
                best = min(best, (lim - a[dim]) / (b[dim] - a[dim]))
    return a + best * (b - a)


STUB_MAX = 150.0       # m: muñón sin salida que cuelga de un cruce (resto de calle de pueblo): se quita
BRIDGE_MAX = 120.0     # m: hueco máximo entre un extremo suelto y otra vía que se cierra en recto (calles de pueblo)


def prune_stubs(edges):
    """Quita las aristas sin salida (extremo de grado 1, no en el borde) de menos de STUB_MAX que cuelgan de un
    cruce. Una sola pasada. Sin esto la vía sigue recta por el muñón, el giro real queda como trazo corto que se
    descarta y bridge_gaps une después los dos extremos sueltos en recto a través de las casas (Viñaspre)."""
    deg = defaultdict(int)
    for e in edges:
        for n in e["ends"]:
            if isinstance(n, int):
                deg[n] += 1
    out = []
    for e in edges:
        a, b = e["ends"]
        L = float(np.linalg.norm(np.diff(e["pts"], axis=0), axis=1).sum())
        dead = [n for n in (a, b) if isinstance(n, int) and deg[n] == 1]
        # final creado por un recorte CUT dentro del mapa (no en el borde de la ventana): también es muñón
        for side, n in ((0, a), (1, b)) if PRUNE_CUT_STUBS else ():
            q = e["pts"][0 if side == 0 else -1]
            if n == "mapend" and min(q[0], q[1], WIN_W - q[0], WIN_H - q[1]) > CLIP + 5 and not _seg_end(q):
                dead.append(n)
        hub = [n for n in (a, b) if isinstance(n, int) and deg[n] >= 3]
        if len(dead) == 1 and hub and L < STUB_MAX:
            print(f"  muñón quitado: {e['ref']} ({L:.0f} m)")
            continue
        out.append(e)
    return prune_way_spurs(out) if PRUNE_WAY_SPURS else out


def prune_way_spurs(edges):
    """Vías de WAY_INCLUDE (sin código, armadas con calles sueltas de OSM): se incluyen los ways enteros, así que
    las calles de urbanización dejan ramales sin salida más largos que STUB_MAX. Se quita, de cualquier
    longitud, la arista sin salida de esas vías que cuelga de un cruce donde la misma vía sigue por otro lado.
    Se repite hasta que no queda ninguna (un ramal puede tener varios tramos)."""
    own = set(WAY_INCLUDE) - set(INCLUDE.values())
    while True:
        deg, refs = defaultdict(int), defaultdict(list)
        for e in edges:
            for n in e["ends"]:
                if isinstance(n, int):
                    deg[n] += 1; refs[n].append(e["ref"])
        drop = None
        for i, e in enumerate(edges):
            if e["ref"] not in own:
                continue
            a, b = e["ends"]
            dead = [n for n in (a, b) if isinstance(n, int) and deg[n] == 1]
            hub = [n for n in (a, b) if isinstance(n, int) and deg[n] >= 3 and refs[n].count(e["ref"]) >= 3]
            if len(dead) == 1 and hub:
                drop = i; break
        if drop is None:
            return edges
        e = edges.pop(drop)
        print(f"  ramal sin salida quitado: {e['ref']} ({np.linalg.norm(np.diff(e['pts'], axis=0), axis=1).sum():.0f} m)")


def bridge_gaps(strokes, nodes):
    """Extremos sueltos dentro del mapa (no en el borde) a menos de BRIDGE_MAX de otra vía: se prolongan en recto
    hasta ella y quedan como cruce. Son calles de pueblo que OSM parte de forma rara."""
    for st_ in strokes:
        for k in (0, 1):
            if st_["ends"][k] != "mapend":
                continue
            q = st_["pts"][0 if k == 0 else -1]
            if min(q[0], q[1], WIN_W - q[0], WIN_H - q[1]) < 150 or _seg_end(q):
                continue
            best = None
            for o in strokes:
                if o is st_:
                    continue
                d = np.linalg.norm(o["pts"] - q, axis=1); j = int(np.argmin(d))
                if d[j] < BRIDGE_MAX and (best is None or d[j] < best[0]):
                    best = (float(d[j]), o, j)
            if best is None:
                continue
            dd, o, j = best
            # si cae cerca de un extremo suelto de la otra vía, se unen los dos extremos (un solo enlace)
            if j < 45 and o["ends"][0] == "mapend":
                j = 0
            elif j > len(o["pts"]) - 46 and o["ends"][1] == "mapend":
                j = len(o["pts"]) - 1
            tgt = o["pts"][j].copy(); dd = float(np.linalg.norm(tgt - q))
            end_j = 0 if j == 0 else (1 if j == len(o["pts"]) - 1 else None)
            if end_j is not None and isinstance(o["ends"][end_j], int):
                nid = o["ends"][end_j]                          # cruce ya existente
            else:
                nodes.append(tgt); nid = len(nodes) - 1
                if end_j is not None:
                    o["ends"][end_j] = nid                      # dos extremos sueltos que se encuentran
            m = max(2, int(dd / 2.0))
            link = q + (tgt - q) * np.linspace(0, 1, m + 1)[1:, None]
            st_["pts"] = np.vstack([link[::-1], st_["pts"]]) if k == 0 else np.vstack([st_["pts"], link])
            st_["length"] = float(np.linalg.norm(np.diff(st_["pts"], axis=0), axis=1).sum())
            st_["ends"][k] = nid
            print(f"  unión en pueblo: {st_['ref']} -> {o['ref']} ({dd:.0f} m)")


def _passes(st, n, strokes, nodes):
    """¿Pasa otra vía (de paso, no por su extremo) por el nudo n?"""
    p = np.asarray(nodes[n])
    for o in strokes:
        if o is st:
            continue
        if np.min(np.linalg.norm(o["pts"] - p, axis=1)) < 25:
            return True
    return False


# Opciones de limpieza (config del mapa; por defecto apagadas para no cambiar redes ya construidas):
TRIANGLE_MAX = getattr(M.C, "TRIANGLE_MAX", 0.0)          # m: arista entre dos cruces más corta = un solo nudo
PRUNE_WAY_SPURS = getattr(M.C, "PRUNE_WAY_SPURS", False)  # quitar ramales sin salida de las vías de WAY_INCLUDE
PRUNE_CUT_STUBS = getattr(M.C, "PRUNE_CUT_STUBS", False)  # el final de un recorte CUT cuenta como muñón


def _collapse_triangles(edges, ends, label):
    """Cruces en triángulo (ramales de giro de OSM) o con dos nudos muy juntos: la arista corta que une dos cruces
    (grado >= 3 los dos) se funde y sus dos nudos pasan a ser uno. Sin esto quedan 2-3 nudos a 30-90 m sin unir
    entre sí (las aristas cortas no llegan a trazo) y las vías no se conectan."""
    lab = label.copy()
    while TRIANGLE_MAX > 0:
        deg = defaultdict(int); emap = defaultdict(dict)
        for (ei, side, _), n in zip(ends, lab):
            deg[n] += 1; emap[ei][side] = n
        merge = None
        for ei, sides in emap.items():
            if len(sides) < 2 or sides[0] == sides[1]:
                continue
            a, b = sides[0], sides[1]
            L = float(np.linalg.norm(np.diff(edges[ei]["pts"], axis=0), axis=1).sum())
            # los arcos de una rotonda no son triángulos: fundirlos convertía la rotonda entera en un nudo
            if L < TRIANGLE_MAX and deg[a] >= 3 and deg[b] >= 3 and not edges[ei].get("ring"):
                merge = (a, b); break
        if merge is None:
            break
        lab[lab == merge[1]] = merge[0]
    # renumerar 0..n-1
    _, lab = np.unique(lab, return_inverse=True)
    return lab


def cluster_nodes(edges):
    """Fusiona extremos cercanos en cruces; elimina aristas diminutas y duplicadas."""
    ends = []
    for ei, e in enumerate(edges):
        for side in (0, 1):
            if e["ends"][side] != "mapend":
                ends.append((ei, side, e["pts"][0 if side == 0 else -1]))
    pts = np.array([p for *_, p in ends])
    label = -np.ones(len(ends), int)
    nid = 0
    for i in range(len(ends)):
        if label[i] >= 0:
            continue
        stack = [i]; label[i] = nid
        while stack:
            j = stack.pop()
            near = np.where((np.linalg.norm(pts - pts[j], axis=1) < JUNCTION_MERGE) & (label < 0))[0]
            label[near] = nid; stack.extend(near.tolist())
        nid += 1
    label = _collapse_triangles(edges, ends, label)
    nid = int(label.max()) + 1
    nodes = [pts[label == n].mean(0) for n in range(nid)]
    for (ei, side, _), n in zip(ends, label):
        edges[ei]["ends"][side] = int(n)
    # quitar aristas internas de un cruce y duplicadas
    keep, seen = [], {}
    for e in edges:
        a, b = e["ends"]
        L = np.linalg.norm(np.diff(e["pts"], axis=0), axis=1).sum()
        if a == b and isinstance(a, int) and L < max(4 * JUNCTION_MERGE, 2 * TRIANGLE_MAX):
            continue
        pair = tuple(sorted(map(str, (a, b)))) if "mapend" not in (a, b) else None
        if pair and pair in seen:
            other = seen[pair]
            if CLASS_RANK[e["cls"]] > CLASS_RANK[other["cls"]]:
                keep = [k for k in keep if k is not other] + [e]; seen[pair] = e   # por identidad: los dict llevan arrays
            continue
        if pair:
            seen[pair] = e
        keep.append(e)
    # anclar extremos al centro del cruce
    for e in keep:
        for side in (0, 1):
            n = e["ends"][side]
            if isinstance(n, int):
                e["pts"][0 if side == 0 else -1] = nodes[n]
    return nodes, keep


# ------------------------------------------------------------------------------ paso de una vía A a otra B (regla A→B)
# Nudo con solo dos vías en el mapa (A llega, B sigue) donde en OSM hay más ramas (un cruce real del que el mapa solo
# usa el giro de A a B: ROUTE, SEGMENT, LINKS o dos refs encadenadas). Antes quedaba un codo con la esquina de OSM, o
# con split_refs dos trazos punta con punta que build_track trataba como cruce raro. Ahora, por cruce:
#   "stub"  la rama de OSM que sigue recta (A que continúa, o B que viene de más atrás) entra como muñón de
#           TRANSITION_STUB m con final (explanada y barrera): el cruce queda como una T o Y normal;
#   "merge" A y B se funden en una curva continua (acuerdo de radio MERGE_R según la clase) y el resto se queda fuera.
# Automático: giro < 45° -> merge; giro mayor y una rama de OSM que sigue recta (±35°) a A o a B -> stub; si no, merge.
# A mano en la config: TRANSITIONS = [dict(at=(x, y) UTM, mode="stub" | "merge" | "none", len=m, radius=m)].
TRANSITION_AUTO = getattr(M.C, "TRANSITION_AUTO", False)   # mapas nuevos: True en la plantilla
TRANSITIONS = list(getattr(M.C, "TRANSITIONS", []))
TRANSITION_STUB = float(getattr(M.C, "TRANSITION_STUB", 40.0))
MERGE_R = {"primary": 60.0, "secondary": 45.0, "tertiary": 30.0, "unclassified": 20.0}
MERGE_ANGLE = 45.0         # grados de giro por debajo de los cuales se funden siempre
STRAIGHT_TOL = 35.0        # grados: una rama de OSM "sigue recta" a A o a B
BRANCH_HW = ("motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
             "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link")
TRANSITION_LOG = []        # (UTM, A, B, giro, modo) para el informe


def _osm_lines():
    T = M.to_utm()
    d = json.loads(OSM.read_text(encoding="utf-8"))
    out = []
    for e in d["elements"]:
        t = e.get("tags", {})
        if e["type"] != "way" or t.get("highway") not in BRANCH_HW or "geometry" not in e or e["id"] in WAY_EXCLUDE:
            continue
        if t.get("access") in ("private", "no") or t.get("area") == "yes":
            continue
        g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [WIN_X0, WIN_Y0]
        out.append((g, t, g.min(0) - 10, g.max(0) + 10))
    return out


def _unit(v):
    return v / (np.linalg.norm(v) + 1e-12)


def _dir_from(p, reach=20.0):
    """Dirección de salida de la polilínea p desde su primer punto (a 'reach' m)."""
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    r = min(reach, s[-1])
    return _unit(np.array([np.interp(r, s, p[:, 0]), np.interp(r, s, p[:, 1])]) - p[0])


def _cut_len(p, L):
    """Primeros L m de la polilínea p."""
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    if s[-1] <= L:
        return p
    k = int(np.searchsorted(s, L))
    return np.vstack([p[:k], [np.interp(L, s, p[:, 0]), np.interp(L, s, p[:, 1])]])


def _branches(P, lines, own_dirs):
    """Ramas de OSM que salen del punto P (sin las de A y B): [(dirección, polilínea desde P, etiquetas)]."""
    out = []
    for g, t, lo, hi in lines:
        if not (lo[0] <= P[0] <= hi[0] and lo[1] <= P[1] <= hi[1]):
            continue
        a, b = g[:-1], g[1:]; ab = b - a
        tt = np.clip(((P - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
        c = a + tt[:, None] * ab
        dd = np.linalg.norm(c - P, axis=1); j = int(np.argmin(dd))
        if dd[j] > 8.0:
            continue
        for q in (np.vstack([c[j], g[j + 1:]]), np.vstack([c[j], g[:j + 1][::-1]])):
            if _plen(q) < 15:
                continue
            v = _dir_from(q)
            if any(np.degrees(np.arccos(np.clip(np.dot(v, u), -1, 1))) < 25 for u in own_dirs):
                continue
            if any(np.degrees(np.arccos(np.clip(np.dot(v, w), -1, 1))) < 20 for w, _, _ in out):
                continue                                   # calzadas separadas o ways solapados: una sola rama
            out.append((v, q, t))
    return out


def _major(t):
    """Rama de OSM que es una carretera (con código o de clase terciaria o mayor), no una calle."""
    hw = t.get("highway", "").replace("_link", "")
    return bool(t.get("ref")) or hw in ("motorway", "trunk", "primary", "secondary", "tertiary")


def _ang(u, v):
    return float(np.degrees(np.arccos(np.clip(np.dot(u, v), -1, 1))))


def _bezier_fillet(e_a, side_a, e_b, side_b, P, R):
    """Funde el codo en P: acuerdo (Bézier cuadrática con control en P) entre A y B. Devuelve el nuevo punto del
    nudo (mitad del acuerdo) o None si no cabe."""
    pa = e_a["pts"] if side_a == 0 else e_a["pts"][::-1]          # desde P hacia fuera
    pb = e_b["pts"] if side_b == 0 else e_b["pts"][::-1]
    th = np.radians(180.0 - _ang(_dir_from(pa), _dir_from(pb)))
    if th < np.radians(8):
        return None
    half = min(R * np.tan(th / 2), 0.45 * min(_plen(pa), _plen(pb)), 80.0)
    if half < 3:
        return None

    def at(p, L):
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
        k = int(np.searchsorted(s, L))
        return np.array([np.interp(L, s, p[:, 0]), np.interp(L, s, p[:, 1])]), p[k:]
    a, rest_a = at(pa, half)
    b, rest_b = at(pb, half)
    n = max(6, int(2 * half / 2.0))
    t = np.linspace(0, 1, n)[:, None]
    curve = (1 - t) ** 2 * a + 2 * (1 - t) * t * P + t ** 2 * b         # de A a B
    m = n // 2
    mid = curve[m].copy()
    new_a = np.vstack([curve[:m + 1][::-1], rest_a])               # desde el nudo nuevo hacia fuera por A
    new_b = np.vstack([curve[m:], rest_b])
    e_a["pts"] = new_a if side_a == 0 else new_a[::-1]
    e_b["pts"] = new_b if side_b == 0 else new_b[::-1]
    return mid


def transitions(nodes, edges):
    """Regla A→B en los nudos con solo dos vías del mapa que en OSM son un cruce (ver arriba)."""
    if not TRANSITION_AUTO and not TRANSITIONS:
        return edges
    lines = _osm_lines()
    inc = defaultdict(list)
    for ei, e in enumerate(edges):
        for side in (0, 1):
            if isinstance(e["ends"][side], int):
                inc[e["ends"][side]].append((ei, side))
    for n, lst in sorted(inc.items()):
        if len(lst) != 2 or lst[0][0] == lst[1][0]:
            continue
        (ea, sa), (eb, sb) = lst
        A, B = edges[ea], edges[eb]
        if A.get("ring") or B.get("ring"):
            continue
        P = np.asarray(nodes[n], float)
        if _seg_end(P):
            continue
        pa = A["pts"] if sa == 0 else A["pts"][::-1]
        pb = B["pts"] if sb == 0 else B["pts"][::-1]
        da, db = _dir_from(pa), _dir_from(pb)
        turn = 180.0 - _ang(da, db)                                 # 0 = sigue recto
        over = None
        for o in TRANSITIONS:
            q = np.array(o["at"], float) - [WIN_X0, WIN_Y0]
            if np.linalg.norm(q - P) < 40 and (over is None or np.linalg.norm(q - P) < over[0]):
                over = (float(np.linalg.norm(q - P)), o)
        over = over[1] if over else None
        br = _branches(P, lines, (da, db))
        if over is None and A["ref"] == B["ref"] and turn < 20:
            continue                                                # la misma vía sigue casi recta: nada que hacer
        if over is None and (not TRANSITION_AUTO or not br):
            continue                                                # codo sin cruce en OSM: como antes
        mode = over.get("mode") if over else None
        best = None                                                 # rama que sigue recta a A (-da) o a B (-db)
        for v, q, t in br:
            for who, u in (("A", -da), ("B", -db)):
                g = _ang(v, u)
                if g < STRAIGHT_TOL and (best is None or g < best[0]):
                    best = (g, who, q, t)
        if mode is None:
            mode = "merge" if turn < MERGE_ANGLE or best is None else "stub"
            if mode == "stub" and not _major(best[3]):
                continue                    # esquina de calles (sigue recta una calle sin código): se deja como está
        if mode == "stub" and best is None and br:
            # forzado a muñón sin rama recta: la rama más alineada con A o B
            best = min(((min(_ang(v, -da), _ang(v, -db)), "A" if _ang(v, -da) < _ang(v, -db) else "B", q, t)
                        for v, q, t in br), key=lambda x: x[0])
        utm = (P[0] + WIN_X0, P[1] + WIN_Y0)
        if mode == "stub" and best is not None:
            _, who, q, t = best
            L = float((over or {}).get("len", TRANSITION_STUB))
            q = _cut_len(q, L)
            own = A if who == "A" else B
            hw = t.get("highway", "").replace("_link", "")
            cls = hw if hw in CLASS_RANK else ("primary" if hw in ("motorway", "trunk") else own["cls"])
            edges.append(dict(ref=own["ref"], cls=own["cls"] if CLASS_RANK.get(cls, 0) < CLASS_RANK[own["cls"]] else cls,
                              bridge=False, route=False, ring=False, stub=True, pts=q.copy(), ends=[n, "mapend"]))
            SEG_ENDS.append(q[-1].copy())                           # final con explanada, sin uniones
            print(f"  paso {A['ref']} -> {B['ref']} (UTM {utm[0]:.0f} {utm[1]:.0f}): giro {turn:.0f}°, "
                  f"muñón de {_plen(q):.0f} m de {own['ref']} ({'sigue A' if who == 'A' else 'B viene de atrás'})")
            TRANSITION_LOG.append((utm, A["ref"], B["ref"], turn, "stub"))
        elif mode == "merge":
            R = float((over or {}).get("radius", MERGE_R[min(A["cls"], B["cls"], key=lambda c: CLASS_RANK[c])]))
            mid = _bezier_fillet(A, sa, B, sb, P, R)
            if mid is not None:
                nodes[n] = mid
            print(f"  paso {A['ref']} -> {B['ref']} (UTM {utm[0]:.0f} {utm[1]:.0f}): giro {turn:.0f}°, "
                  f"fundidas en una curva (R {R:.0f} m){'' if mid is not None else ' (ya era recta)'}")
            TRANSITION_LOG.append((utm, A["ref"], B["ref"], turn, "merge"))
    return edges


def _split_ring(edges, chain, sides, start, nodes):
    pp, at = None, [(0.0, start)]
    for c, s_ in zip(chain, sides):
        q = edges[c]["pts"] if s_ == 0 else edges[c]["pts"][::-1]
        pp = q if pp is None else np.vstack([pp, q[1:]])
        at.append((_plen(pp), edges[c]["ends"][1 - s_]))
    L = _plen(pp)
    sn = sorted({round(a_, 3) for a_, _ in at[:-1]})                 # posición de cada salida a lo largo del anillo
    gaps = [(b_ - a_, a_) for a_, b_ in zip(sn, sn[1:] + [sn[0] + L])]
    g, a0 = max(gaps)
    s1 = (a0 + g / 2) % L
    s2 = (s1 + L / 2) % L
    for g_, a_ in gaps:                                               # el segundo corte, también lejos de las salidas
        if (s2 - a_) % L < g_ and min((s2 - a_) % L, g_ - (s2 - a_) % L) < 15:
            s2 = (a_ + g_ / 2) % L
    sc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pp, axis=0), axis=1))])
    pt = lambda v: np.array([np.interp(v, sc, pp[:, 0]), np.interp(v, sc, pp[:, 1])])
    ids = []
    for v in (s1, s2):
        nodes.append(pt(v)); ids.append(len(nodes) - 1)
    out = []
    for (u0, u1), (n0, n1) in (((s1, s2), (ids[0], ids[1])), ((s2, s1), (ids[1], ids[0]))):
        u1 = u1 if u1 > u0 else u1 + L
        ss = np.arange(u0, u1, 2.0).tolist() + [u1]
        q = np.array([pt(v % L) for v in ss])
        out.append(dict(ref=edges[chain[0]]["ref"], cls=edges[chain[0]]["cls"], pts=q, ends=[n0, n1], bridge=False, ring=True))
    return out


def snap_ends(strokes):
    """Extremo de trazo en un cruce que no cae sobre el eje de la vía que pasa por él (nudo fundido, unión a un vértice
    cercano): build_track no podía meter su calzada en la principal y quedaba un hueco entre los rellenos de esquina
    (entre 3 y 7,5 m en varios casos). Se desplaza el final del trazo
    con una transición suave (>= 30 m, 4 veces el desvío) hasta el punto más cercano del eje de la principal."""
    for st in strokes:
        for k, n in enumerate(st["ends"]):
            if not isinstance(n, int):
                continue
            P = np.asarray(st["pts"], float)
            q = P[0] if k == 0 else P[-1]
            best = None
            for o in strokes:
                if o is st:
                    continue
                Q = np.asarray(o["pts"], float)
                if len(Q) < 12:
                    continue
                a, b = Q[:-1], Q[1:]; ab = b - a
                t = np.clip(((q - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
                c = a + t[:, None] * ab
                d = np.linalg.norm(c - q, axis=1); j = int(np.argmin(d))
                s_o = np.r_[0, np.cumsum(np.linalg.norm(ab, axis=1))]
                along = s_o[j] + t[j] * np.linalg.norm(ab[j])
                if d[j] > 15 or along < 15 or along > s_o[-1] - 15:      # solo vías que pasan de largo por el cruce
                    continue
                key = (CLASS_RANK.get(o["cls"], 0), -d[j])
                if best is None or key > best[0]:
                    best = (key, c[j], float(d[j]))
            if best is None or best[2] < 0.5:
                continue
            delta = best[1] - q
            ss = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
            dist = ss if k == 0 else ss[-1] - ss
            L = min(max(30.0, 4 * best[2]), 0.5 * ss[-1])
            w = np.clip(1 - dist / L, 0, 1); w = w * w * (3 - 2 * w)
            st["pts"] = P + w[:, None] * delta[None, :]
            print(f"  extremo de {st['ref']} llevado al eje de la vía del cruce ({best[2]:.1f} m, en {L:.0f} m)")


def strokes_from(nodes, edges):
    """Une aristas en trazos continuos: en cada cruce sigue de paso el par con la misma ref
    (o la clase más alta y más recta); las demás aristas terminan en ese cruce."""
    inc = defaultdict(list)
    for ei, e in enumerate(edges):
        for side in (0, 1):
            n = e["ends"][side]
            if isinstance(n, int):
                inc[n].append((ei, side))

    def out_dir(ei, side):
        p = edges[ei]["pts"]
        p = p if side == 0 else p[::-1]
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
        q = np.array([np.interp(min(25, s[-1]), s, p[:, 0]), np.interp(min(25, s[-1]), s, p[:, 1])])
        v = q - p[0]
        return v / (np.linalg.norm(v) + 1e-9)

    through = {}   # (nodo, ei, side) -> (ej, side_j)
    for n, lst in inc.items():
        if len(lst) < 2:
            continue
        if len(lst) == 2:                       # codo: solo dos aristas en el nudo, siempre siguen
            # ROUTE['split_refs']: un trazo por carretera (cambio de ref = unión de extremo a extremo). Hace falta en
            # una ruta que cierra un bucle sobre sí misma: un trazo no puede acabar en un cruce consigo mismo
            if SPLIT_REFS and edges[lst[0][0]]["ref"] != edges[lst[1][0]]["ref"]:
                continue
            through[(n, *lst[0])] = lst[1]; through[(n, *lst[1])] = lst[0]
            continue
        best, bscore = None, -1e9
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                (ei, si), (ej, sj) = lst[i], lst[j]
                if edges[ei].get("stub") or edges[ej].get("stub"):
                    continue                    # el muñón de la regla A->B acaba en el cruce, nunca sigue de paso
                ang = np.degrees(np.arccos(np.clip(-np.dot(out_dir(ei, si), out_dir(ej, sj)), -1, 1)))
                same = edges[ei]["ref"] == edges[ej]["ref"]
                rank = CLASS_RANK[edges[ei]["cls"]] + CLASS_RANK[edges[ej]["cls"]]
                score = (100 if same else 0) + 10 * rank - ang * 0.3
                if (same or ang < 60) and score > bscore:
                    best, bscore = (lst[i], lst[j]), score
        if best:
            through[(n, *best[0])] = best[1]
            through[(n, *best[1])] = best[0]

    used = set()
    strokes = []
    for ei in range(len(edges)):
        if ei in used:
            continue
        # retroceder hasta el inicio del trazo
        cur, side = ei, 0
        guard = 0
        while guard < 5000:
            guard += 1
            n = edges[cur]["ends"][side]
            nxt = through.get((n, cur, side)) if isinstance(n, int) else None
            if not nxt or nxt[0] == ei or nxt[0] in used:
                break
            cur, side = nxt[0], 1 - nxt[1]
        # avanzar desde (cur, side) que es el extremo inicial
        chain, pts = [], None
        start_end = edges[cur]["ends"][side]
        sides = []
        guard = 0
        while guard < 5000:
            guard += 1
            used.add(cur); chain.append(cur); sides.append(side)
            p = edges[cur]["pts"] if side == 0 else edges[cur]["pts"][::-1]
            pts = p if pts is None else np.vstack([pts, p[1:]])
            far = 1 - side
            n = edges[cur]["ends"][far]
            nxt = through.get((n, cur, far)) if isinstance(n, int) else None
            if not nxt or nxt[0] in used:
                end_end = n
                break
            cur, side = nxt[0], nxt[1]
        # trazo que acaba en un nudo por el que ya pasa (anillo alrededor de un monte, lazo de
        # LINKS): un trazo no puede acabar en un cruce consigo mismo (sus extremos quedaban como finales de mapa). Se
        # parte en el nudo intermedio más cercano a la mitad de su longitud: dos trazos unidos extremo con extremo
        passed = [edges[c]["ends"][1 - s_] for c, s_ in zip(chain[:-1], sides[:-1])]   # nudos interiores
        loops = (isinstance(end_end, int) and end_end in passed) or (isinstance(start_end, int) and start_end in passed)             or (isinstance(start_end, int) and start_end == end_end)             # anillo cerrado (rotonda entera)
        if isinstance(start_end, int) and start_end == end_end and all(edges[c].get("ring") for c in chain):
            # rotonda entera: se parte en dos trazos por dos puntos lejos de las salidas (nudos nuevos de paso), para
            # que todas las ramas desemboquen en mitad de un trazo del anillo y no en su extremo
            strokes += _split_ring(edges, chain, sides, start_end, nodes)
            continue
        if loops and len(chain) >= 2:
            L = np.cumsum([float(np.linalg.norm(np.diff(edges[c]["pts"], axis=0), axis=1).sum()) for c in chain])
            k = int(np.argmin(np.abs(L[:-1] - L[-1] / 2))) + 1          # la primera mitad son chain[:k]
            parts = [(chain[:k], sides[:k], start_end, passed[k - 1]), (chain[k:], sides[k:], passed[k - 1], end_end)]
        else:
            parts = [(chain, sides, start_end, end_end)]
        for ch, sd, a_, b_ in parts:
            pp = None
            for c, s_ in zip(ch, sd):
                q = edges[c]["pts"] if s_ == 0 else edges[c]["pts"][::-1]
                pp = q if pp is None else np.vstack([pp, q[1:]])
            lens = defaultdict(float)                     # nombre: la ref con más longitud en el trazo
            for c in ch:
                lens[edges[c]["ref"]] += float(np.linalg.norm(np.diff(edges[c]["pts"], axis=0), axis=1).sum())
            cls = max((edges[c]["cls"] for c in ch), key=lambda c: CLASS_RANK[c])
            strokes.append(dict(ref=max(lens, key=lens.get), cls=cls, pts=pp, ends=[a_, b_],
                                bridge=any(edges[c]["bridge"] for c in ch),
                                ring=all(edges[c].get("ring") for c in ch)))
    return strokes


def dehook(p, reach=40.0):
    """Quita los retrocesos junto a los extremos (aparecen al llevar el extremo al centro del cruce)."""
    for _ in range(2):
        d0 = np.linalg.norm(p - p[0], axis=1)
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
        near = np.where(s < reach)[0]
        dec = [i for i in near[1:] if d0[i] < d0[i - 1] - 0.05]
        if dec:
            p = np.vstack([p[:1], p[max(dec) + 1:]])
        p = p[::-1]
    return p


def smooth_stroke(p):
    p = dehook(p)
    d = np.linalg.norm(np.diff(p, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(d)])
    si = np.linspace(0, s[-1], max(3, int(s[-1] / STEP) + 1))
    xy = np.column_stack([np.interp(si, s, p[:, 0]), np.interp(si, s, p[:, 1])])
    sm = gaussian_filter1d(xy, 3, axis=0, mode="nearest")
    w = np.clip(np.minimum(si, si[-1] - si) / 20.0, 0, 1)[:, None]   # extremos fijos (cruces)
    xy = xy * (1 - w) + sm * w
    return min_radius(xy, w[:, 0]) if MIN_RADIUS > 0 else xy


MIN_RADIUS = float(getattr(M.C, "MIN_RADIUS", 0.0))   # m: codos más cerrados (esquinas de calle) se suavizan; 0 = no


def _radius(xy):
    t = np.gradient(xy, axis=0)
    h = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
    ds = np.maximum(np.linalg.norm(t, axis=1), 1e-6)
    return 1 / np.maximum(np.abs(gaussian_filter1d(np.gradient(h) / ds, 1)), 1e-6)


def min_radius(xy, wend, it=30):
    """Suaviza solo alrededor de los codos con radio < MIN_RADIUS (esquinas de calle de OSM: con una calzada de 8 m
    la malla se pliega por dentro y el terreno asoma), sin mover los extremos."""
    for _ in range(it):
        R = _radius(xy)
        bad = R < MIN_RADIUS
        if not bad.any():
            break
        zone = gaussian_filter1d(bad.astype(float), 6) > 0.02
        sm = gaussian_filter1d(xy, 4, axis=0, mode="nearest")
        a = (zone * wend)[:, None]
        xy = xy * (1 - a) + sm * a
    return xy


def self_overlaps(st, near=15.0, gap=60):
    """Tramos donde un trazo vuelve a pasar a menos de 'near' m de sí mismo (bucles por calles de sentido único)."""
    from scipy.spatial import cKDTree
    p = np.asarray(st["pts"])
    out = []
    for i, js in enumerate(cKDTree(p).query_ball_point(p[::5], near)):
        if any(abs(j - i * 5) > gap for j in js):
            out.append(i * 5)
    return out


def main():
    import synth_roads
    synth_roads.terrain()                 # relieve inventado (SYNTH_TERRAIN), si lo hay
    synth_roads.build()                   # vías inventadas de la config (SYNTH_ROADS), si las hay
    ways = load_ways()
    edges = clip_edges(build_graph(ways))
    if SEGMENT:
        edges = apply_segments(edges)
    nodes, edges = cluster_nodes(edges)
    edges = prune_stubs(edges)
    edges = transitions(nodes, edges)
    strokes = strokes_from(nodes, edges)
    # nodos en uso
    for st in strokes:
        st["pts"] = smooth_stroke(st["pts"])
        st["length"] = float(np.linalg.norm(np.diff(st["pts"], axis=0), axis=1).sum())
    strokes = [s for s in strokes if s["length"] > 30]
    # fragmentos sueltos que entran y salen por el borde sin conectar con nada
    strokes = [s for s in strokes if not (s["ends"] == ["mapend", "mapend"] and s["length"] < 1500
                                          and not (_seg_end(s["pts"][0]) or _seg_end(s["pts"][-1])))]
    # restos de glorietas o calzadas duplicadas (los arcos de una rotonda entera con varias salidas se quedan)
    strokes = [s for s in strokes if s["length"] >= 120 or (s.get("ring") and isinstance(s["ends"][0], int)
                                                             and isinstance(s["ends"][1], int))]
    # extremos en un cruce con una vía no incluida (nada continúa): se tratan como final de mapa (explanada + barrera)
    touch = defaultdict(int)
    for st_ in strokes:
        for n_ in st_["ends"]:
            if isinstance(n_, int):
                touch[n_] += 1
    for st_ in strokes:
        st_["ends"] = ["mapend" if isinstance(n_, int) and touch[n_] < 2 and not _passes(st_, n_, strokes, nodes) else n_
                       for n_ in st_["ends"]]
    bridge_gaps(strokes, nodes)
    snap_ends(strokes)
    # sin puntos repetidos (una unión de 0 m los añadía): tangente nula -> vértices NaN en las mallas
    for st_ in strokes:
        p_ = np.asarray(st_["pts"])
        st_["pts"] = p_[np.r_[True, np.linalg.norm(np.diff(p_, axis=0), axis=1) > 0.05]]
    # clasificar extremos: cruce donde el trazo continúa de paso vs termina
    node_strokes = defaultdict(list)
    for i, st in enumerate(strokes):
        for k, n in enumerate(st["ends"]):
            if isinstance(n, int):
                node_strokes[n].append((i, k))
    data = dict(
        _doc="Red vial B2 (bucle + comarcales). Coordenadas locales en m desde la esquina SO de la ventana "
             "(UTM 30N, ver 'window'). 'ends': id de cruce, 'mapend' (borde) o null (fin de vía real).",
        window=dict(x0=WIN_X0, y0=WIN_Y0, w=WIN_W, h=WIN_H),
        sections=SECTIONS,
        nodes=[dict(id=i, x=round(float(p[0]), 2), y=round(float(p[1]), 2)) for i, p in enumerate(nodes)],
        strokes=[dict(id=i, ref=s["ref"], cls=s["cls"] if s["cls"] in SECTIONS else "tertiary", length=round(s["length"], 1),
                      ends=[n if isinstance(n, (int, str)) and n != "?" else None for n in s["ends"]],
                      bridge_tag=s["bridge"], **({"ring": True} if s.get("ring") else {}),
                      pts=np.round(s["pts"], 2).tolist()) for i, s in enumerate(strokes)],
    )
    OUT_JSON.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    fig, ax = plt.subplots(figsize=(12 * WIN_W / WIN_H, 12), dpi=110)
    cmap = plt.get_cmap("tab20")
    for i, s in enumerate(strokes):
        p = s["pts"]
        ax.plot(p[:, 0], p[:, 1], color=cmap(i % 20), lw={"primary": 4, "secondary": 3, "tertiary": 2}.get(s["cls"], 1))
        m = p[len(p) // 2]
        ax.text(m[0], m[1], f"{i}:{s['ref']}", fontsize=7, bbox=dict(fc="white", alpha=0.7, lw=0))
        for k, n in enumerate(s["ends"]):
            q = p[0] if k == 0 else p[-1]
            if n == "mapend":
                ax.plot(*q, "s", color="red", ms=6)
    for i, p in enumerate(nodes):
        used = node_strokes.get(i)
        if used:
            ax.plot(*p, "o", color="black", ms=5)
    ax.set_xlim(0, WIN_W); ax.set_ylim(0, WIN_H); ax.set_aspect("equal"); ax.grid(alpha=0.3)
    total = sum(s["length"] for s in strokes)
    ax.set_title(f"Red B2: {len(strokes)} trazos, {total / 1000:.1f} km · ● cruce · ■ fin de mapa")
    fig.savefig(OUT_PNG); plt.close(fig)
    for i, s in enumerate(strokes):
        print(f"{i:3} {s['ref']:8} {s['cls']:10} {s['length']:8.0f} m  ends={s['ends']}")
    print(f"total {total / 1000:.1f} km, {len(nodes)} nodos")
    for s_ in strokes:
        lo = self_overlaps(s_)
        if lo:
            q = np.asarray(s_["pts"])[lo[0]] + [WIN_X0, WIN_Y0]
            print(f"  AVISO: {s_['ref']} vuelve a pasar por donde ya pasó ({len(lo)} puntos, p. ej. UTM {q[0]:.0f}, "
                  f"{q[1]:.0f}): ¿un punto de paso de ROUTE que obliga a dar una vuelta?")


if __name__ == "__main__":
    main()
