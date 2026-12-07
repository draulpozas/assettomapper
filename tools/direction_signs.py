"""Carteles de dirección: preaviso antes de un cruce (esquema con los destinos de cada rama) y flechas en el cruce.

Solo en los cruces que sirven de algo en el mapa: nudos de la red renderizada (network.json) donde al menos tres
ramas llevan a algún pueblo; las vías que no se renderizan no cuentan y una rama que no lleva a ningún pueblo (un
muñón, un final de mapa sin pueblos) no lleva cartel. Una rotonda es un solo nudo.

Destinos de cada rama: el pueblo (place town / village / city; una aldea, hamlet, solo si por esa rama no se llega a
ningún pueblo) más cercano por carretera de entre los que se alcanzan antes por esa rama que por cualquier otra, y además las poblaciones importantes del mapa (DIRECTION_TOWNS = ["Ciudad del Valle", ...] en la config;
vacío por defecto) a las que esa rama es el camino más corto. Distancias en km por la red, hasta el punto de la
travesía más cercano al nodo place de OSM; un pueblo (no aldea) sin travesía (nodo place sin polígono residencial) a menos de
NEAR_ANCHOR m de una vía, en el punto de la vía más cercano; una población importante sin travesía en la red se
ancla en el punto de la red más cercano a su nodo place (hasta FAR_ANCHOR m) y suma el resto en línea recta por FAR_FACTOR. Los pueblos son las travesías de signs._town_rows (polígonos
residenciales con nombre).
"""
from __future__ import annotations

import heapq

import numpy as np

import mapcfg as _M
import roundabouts

JOIN = 15.0          # m: extremos y enganches a menos de esto son el mismo nudo


# ------------------------------------------------------------------------------ grafo de la red
class Graph:
    """Nudos (cruces, rotondas enteras, extremos) y aristas (tramos de un trazo entre dos nudos)."""

    def __init__(self, strokes):
        self.strokes = strokes
        pts = []                                   # (x, y, trazo, muestra)
        for k, st in enumerate(strokes):
            n = len(st.xy)
            pts += [(*st.xy[0], k, 0), (*st.xy[-1], k, n - 1)]
            for e in (0, n - 1):                   # extremo de otro trazo enganchado en mitad de este
                for k2, o in enumerate(strokes):
                    if o is st:
                        continue
                    d, j = o.tree.query(st.xy[e])
                    if d < JOIN and 8 < j < len(o.xy) - 9:
                        pts.append((*o.xy[j], k2, int(j)))
        P = np.array([(p[0], p[1]) for p in pts])
        lab = -np.ones(len(pts), int)
        nv = 0
        rings = roundabouts.rings()
        for rb in rings:                           # una rotonda entera es un nudo
            m = np.hypot(*(P - rb["c"]).T) < rb["r"] + JOIN
            if m.any():
                lab[m] = nv; nv += 1
        self.ring_of = {v: rings[v] for v in range(nv)}
        for a in range(len(pts)):
            if lab[a] >= 0:
                continue
            lab[a] = nv
            stack = [a]
            while stack:
                b = stack.pop()
                for c in np.flatnonzero((lab < 0) & (np.hypot(*(P - P[b]).T) < JOIN)):
                    lab[c] = nv; stack.append(c)
            nv += 1
        self.nv = nv
        self.pos = np.array([P[lab == v].mean(0) for v in range(nv)])
        # por trazo: muestras con nudo, en orden; aristas entre consecutivas de nudo distinto
        self.on = {}
        for (x, y, k, i), v in zip(pts, lab):
            self.on.setdefault(k, {})[i] = v
        self.adj = [[] for _ in range(nv)]         # (vecino, longitud, trazo, muestra de salida, sentido)
        self.marks = {}                            # trazo -> [(muestra, nudo)] en orden
        for k, st in enumerate(strokes):
            seq = sorted(self.on[k].items())
            clean = []
            for i, v in seq:                       # dentro de una rotonda: el primer y el último punto del nudo
                if clean and clean[-1][1] == v and len(clean) >= 2 and clean[-2][1] == v:
                    clean[-1] = (i, v)
                else:
                    clean.append((i, v))
            self.marks[k] = clean
            for (ia, va), (ib, vb) in zip(clean[:-1], clean[1:]):
                if va == vb:
                    continue
                L = float(st.s[ib] - st.s[ia])
                self.adj[va].append((vb, L, k, ia, +1))
                self.adj[vb].append((va, L, k, ib, -1))

    def dijkstra(self, src):
        """Distancia y rama de salida (índice en adj[src]) a cada nudo desde src."""
        D = np.full(self.nv, np.inf); B = np.full(self.nv, -1)
        D[src] = 0.0
        h = [(0.0, src, -1)]
        while h:
            d, v, b = heapq.heappop(h)
            if d > D[v]:
                continue
            for e, (w, L, k, i, dr) in enumerate(self.adj[v]):
                bb = e if v == src else b
                if d + L < D[w]:
                    D[w] = d + L; B[w] = bb
                    heapq.heappush(h, (d + L, w, bb))
        return D, B

    def reach(self, src, k, i, D, B):
        """(distancia, rama) desde src hasta la muestra i del trazo k (por el nudo de cada lado del tramo)."""
        seq = self.marks[k]
        best = (np.inf, -1)
        st = self.strokes[k]
        for (ia, va), (ib, vb) in zip(seq[:-1], seq[1:]):
            if not (ia <= i <= ib) or va == vb:
                continue
            for v, s_v, dr in ((va, st.s[ia], +1), (vb, st.s[ib], -1)):
                if not np.isfinite(D[v]):
                    continue
                d = D[v] + abs(st.s[i] - s_v)
                if v == src:                        # el tramo sale del propio cruce: esa es la rama
                    b = next((e for e, (w, L, kk, ii, dd) in enumerate(self.adj[src])
                              if kk == k and ii == (ia if dr == 1 else ib) and dd == dr), -1)
                else:
                    b = B[v]
                if d < best[0]:
                    best = (d, b)
        return best


# ------------------------------------------------------------------------------ destinos
def _anchors(strokes, town_of, places):
    """{pueblo: [(trazo, muestra)]}: por cada travesía, el punto más cercano a su nodo place."""
    where = {}
    for name, x, y in places:
        where.setdefault(name, np.array([x, y]))
    out = {}
    for k, st in enumerate(strokes):
        lab = town_of[id(st)]
        cut = np.flatnonzero(lab[1:] != lab[:-1]) + 1
        for r in np.split(np.arange(len(lab)), cut):
            name = lab[r[0]]
            if not name:
                continue
            c = where.get(name, st.xy[r].mean(0))
            i = int(r[np.argmin(np.hypot(*(st.xy[r] - c).T))])
            out.setdefault(name, []).append((k, i))
    return out


def _place_kinds():
    """{nombre: (tipo de place, (x, y) locales)} de los nodos place de OSM."""
    import json
    T = _M.to_utm()
    out = {}
    for e in json.loads(_M.OSM.read_text(encoding="utf-8"))["elements"]:
        t = e.get("tags", {})
        if e["type"] == "node" and t.get("place") in ("city", "town", "village", "hamlet") and "name" in t:
            x, y = T.transform(e["lon"], e["lat"])
            out.setdefault(t["name"], (t["place"], np.array([x - _M.WIN["x0"], y - _M.WIN["y0"]])))
    return out


NEAR_ANCHOR = 300.0  # m: pueblo sin travesía (nodo place sin polígono residencial) junto a la red
FAR_ANCHOR = 3000.0  # m: población importante sin travesía en la red: el punto de la red más cercano, hasta esto
FAR_FACTOR = 1.3     # y el resto en línea recta por este factor (la carretera no es recta)
MAX_DESTS = 3        # destinos por rama como mucho: el siguiente y las importantes más cercanas


def junctions(strokes, town_of, places, log=print):
    """Cruces con carteles: [dict(v, pos, ring, branches=[dict(k, i, dr, ref, cls, dests=[(nombre, km)])])]. k, i, dr:
    trazo, muestra en el cruce y sentido en que la rama sale de él."""
    G = Graph(strokes)
    anchors = {n: [(k, i, 0.0) for k, i in lst] for n, lst in _anchors(strokes, town_of, places).items()}
    important = list(getattr(_M.C, "DIRECTION_TOWNS", None) or [])
    kinds = _place_kinds()
    for n, (kind, c) in kinds.items():              # pueblo sin travesía a menos de NEAR_ANCHOR m de una vía
        if n in anchors or kind == "hamlet":        # (las aldeas, solo con travesía)
            continue
        d, k, i = min((float(np.hypot(*(st.xy[j] - c))), k, j) for k, st in enumerate(strokes)
                      for j in [int(st.tree.query(c)[1])])
        if d <= NEAR_ANCHOR:
            anchors[n] = [(k, i, d)]
    for n in important:                             # importante sin travesía en la red: hacia donde queda
        if n in anchors or n not in kinds:
            if n not in kinds:
                log(f"carteles de dirección: {n} (DIRECTION_TOWNS) no está en los place de OSM")
            continue
        c = kinds[n][1]
        d, k, i = min((float(np.hypot(*(st.xy[j] - c))), k, j) for k, st in enumerate(strokes)
                      for j in [int(st.tree.query(c)[1])])
        if d <= FAR_ANCHOR:
            anchors[n] = [(k, i, d * FAR_FACTOR)]
        else:
            log(f"carteles de dirección: {n} (DIRECTION_TOWNS) a {d:.0f} m de la red: sin cartel")
    out = []
    for v in range(G.nv):
        if len(G.adj[v]) < 3:
            continue
        D, B = G.dijkstra(v)
        best = {}                                   # pueblo -> (distancia, rama)
        for name, lst in anchors.items():
            r = min(((lambda t, x: (t[0] + x, t[1]))(G.reach(v, k, i, D, B), extra) for k, i, extra in lst),
                    key=lambda t: t[0])
            if np.isfinite(r[0]) and r[1] >= 0 and r[0] > 60:
                best[name] = r
        branches = []
        for e, (w, L, k, i, dr) in enumerate(G.adj[v]):
            mine = sorted((d, n) for n, (d, b) in best.items() if b == e)
            towns_ = [(d, n) for d, n in mine if kinds.get(n, ("village",))[0] != "hamlet"]
            first = (towns_ or mine)[:1]              # el pueblo siguiente; una aldea solo si no hay pueblo
            if not first:
                continue
            dests = [first[0][::-1]]
            dests += [(n, d) for d, n in mine if n in important and n != first[0][1]][:MAX_DESTS - 1]
            st = strokes[k]
            branches.append(dict(k=k, i=i, dr=dr, L=L, ref=st.ref, cls=st.cls,
                                 dests=[(n, max(1, int(round(d / 1000.0)))) for n, d in dests]))
        if len(branches) >= 3:
            out.append(dict(v=v, pos=G.pos[v], ring=G.ring_of.get(v), branches=branches,
                            arms=[(k, i, dr) for (w, L, k, i, dr) in G.adj[v]]))
    return out


# ------------------------------------------------------------------------------ colocación
PRE_TOWN = 60.0      # m de preaviso en travesía
PRE_FACTOR = 1.6     # preaviso a 1,6 veces el preaviso de la clase (antes que la P-1 del cruce, que no lo tape)


def _ang(u, w):
    """Ángulo de u a w en grados, positivo a la derecha (horario)."""
    return float(np.degrees(np.arctan2(-(u[0] * w[1] - u[1] * w[0]), u[0] * w[0] + u[1] * w[1])))


def _out_dir(st, i, dr, d=20.0):
    j = int(np.clip(i + dr * int(d / 2), 0, len(st.xy) - 1))
    v = st.xy[j] - st.xy[i]
    return v / (np.linalg.norm(v) + 1e-9)


def place(strokes, town_of, clear=None, log=print):
    """(preavisos, flechas). Preavisos: señales como las de signs.place (kind "pre", st, i, dir) que coloca y malla
    signs.meshes. Flechas: dict(p, face, z, keys) ya colocadas (con clear, sin pisar asfalto ni otra señal)."""
    import sign_art as art
    import signs as sg
    from signs import ADVANCE, style_at
    places, _ = sg.towns()
    js = junctions(strokes, town_of, places, log)
    pre, arrows = [], []
    for jn in js:
        sty = style_at(jn["pos"])[0]
        J, ring = jn["pos"], jn["ring"]
        for ai, a in enumerate(jn["branches"]):
            sa = strokes[a["k"]]
            h_in = -_out_dir(sa, a["i"], a["dr"])                    # sentido de llegada al cruce
            u = (ring["c"] - sa.xy[a["i"]]) if ring else h_in
            u = u / (np.linalg.norm(u) + 1e-9)
            others = []
            for b in jn["branches"]:
                if b is a:
                    continue
                sb = strokes[b["k"]]
                w = (sb.xy[b["i"]] - ring["c"]) if ring else _out_dir(sb, b["i"], b["dr"])
                others.append((_ang(u, w / (np.linalg.norm(w) + 1e-9)), b))
            others.sort(key=lambda t: t[0])
            # preaviso en la vía por la que se llega
            key = f"pre:{sty}:{jn['v']}:{ai}"
            art.SPECS[key] = ("pre", dict(style=sty, ring=bool(ring), branches=[
                dict(th=th, ref=b["ref"], cls=b["cls"], names=[n for n, _ in b["dests"]]) for th, b in others]))
            D = PRE_TOWN if town_of[id(sa)][a["i"]] else PRE_FACTOR * ADVANCE.get(sa.cls, 100.0)
            D = min(D, 0.5 * a["L"])
            if D >= 40:
                ip = int(np.clip(a["i"] + a["dr"] * int(D / 2), 0, len(sa.xy) - 1))
                if sa.keep[ip]:
                    pre.append(dict(kind="pre", key=key, st=sa, i=ip, dir=-a["dr"]))
        if not ring:                                                # rotondas: solo preaviso
            arrows += _arrow_layout(jn, strokes, sty, clear)
    nc = len({(id(a_["jn"]), a_["corner"]) for a_ in arrows})
    bad = sum(a_["bad"] for a_ in arrows)
    log(f"carteles de dirección: {len(js)} cruces, {len(pre)} preavisos, {len(arrows)} flechas en {nc} esquinas"
        + (f" ({bad} flechas que algún conductor no ve bien)" if bad else ""))
    return pre, arrows


ARR_PHI = 30.0       # grados: cada flecha, girada respecto a su rama hacia dentro de la esquina (se lee también de frente)
ARR_MARGIN = 2.5     # m del borde de la calzada al poste de la esquina
ARR_LIFT = 1.4       # m del suelo al borde inferior de la flecha de abajo
ARR_GAP = 0.12       # m entre flechas apiladas
ARR_VIEW = 40.0      # m: conductor que llega, para comprobar que ve las flechas
ARR_COS = 0.3        # |cos| mínimo entre la normal de la flecha y la visual (≈ 72°: no de canto)


def _seg_x(p1, p2, q1, q2):
    """¿Se cortan los segmentos p1-p2 y q1-q2?"""
    def cr(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    d1, d2, d3, d4 = cr(q1, q2, p1), cr(q1, q2, p2), cr(p1, p2, q1), cr(p1, p2, q2)
    return (d1 * d2 < 0) and (d3 * d4 < 0)


def _rot(u, deg):
    a = np.radians(deg)
    return np.array([u[0] * np.cos(a) - u[1] * np.sin(a), u[0] * np.sin(a) + u[1] * np.cos(a)])


def _arrow_layout(jn, strokes, sty, clear):
    """Flechas de un cruce: una por rama con destinos (dest. y km), de doble cara, en postes de esquina (en el
    hueco entre dos brazos del cruce), cada una a lo largo de su rama y girada ARR_PHI hacia dentro de la esquina:
    se lee por las dos caras desde los brazos de los lados y en oblicuo desde el de enfrente. Se prueban todas las
    formas de repartir las ramas entre las esquinas contiguas y se queda la que menos falla (cada conductor que
    llega ve todas las flechas menos la de su propio brazo: no de canto ni tapadas por otra) y, a igualdad, la que
    usa menos esquinas (en un cruce de 4 brazos, dos esquinas opuestas; en una T, el lado de enfrente de la
    llegada por el pie y una esquina)."""
    import itertools
    import sign_art as art
    J = jn["pos"]
    arms = []
    for (k, i, dr) in jn["arms"]:
        st = strokes[k]
        u = _out_dir(st, i, dr, 30.0)
        hw = float(st.hwv[i]) if hasattr(st, "hwv") else float(getattr(st, "hw", 3.0))
        br = next((b for b in jn["branches"] if (b["k"], b["i"], b["dr"]) == (k, i, dr)), None)
        arms.append(dict(u=u, ang=float(np.arctan2(u[1], u[0])), hw=hw, br=br, k=k, i=i))
    arms.sort(key=lambda a_: a_["ang"])
    n = len(arms)
    corners = []
    for c in range(n):                               # esquina c: de arms[c] a arms[c+1] en sentido antihorario
        a1, a2 = arms[c], arms[(c + 1) % n]
        th = (a2["ang"] - a1["ang"]) % (2 * np.pi) or 2 * np.pi
        bis = _rot(a1["u"], np.degrees(th / 2))
        r0 = (max(a1["hw"], a2["hw"]) + ARR_MARGIN) / np.sin(min(th / 2, np.pi / 2))
        C = None
        for f_ in (1.0, 1.25, 1.5, 1.8, 2.2):
            q = J + bis * min(r0 * f_, 30.0)
            if clear is None or clear.free(q, margin=0.6)[0]:
                C = q
                break
        corners.append(dict(C=C, th=float(np.degrees(th)), bis=bis))
    # tamaño de cada flecha (las dos caras: hacia la izquierda y hacia la derecha)
    tmp = art.Atlas()
    for a_ in arms:
        b = a_["br"]
        if b is None:
            continue
        a_["keys"] = {}
        for side in ("L", "R"):
            key = f"arr:{sty}:{side}:{b['ref']}:" + "|".join(f"{nm}/{km}" for nm, km in b["dests"])
            art.SPECS[key] = ("arrow", dict(style=sty, side=side, ref=b["ref"], cls=b["cls"], lines=b["dests"]))
            a_["keys"][side] = key
        art.draw_arrow(tmp, a_["keys"]["R"], art.SPECS[a_["keys"]["R"]][1])
        a_["wh"] = tmp.size[a_["keys"]["R"]]
    dest = [j for j, a_ in enumerate(arms) if a_["br"] is not None]

    def plates_for(assign):
        out = []
        for c in sorted(set(assign.values())):
            mine = sorted((j for j, cc in assign.items() if cc == c), key=lambda j: arms[j]["ang"])
            C = corners[c]["C"]
            phi = min(ARR_PHI, 0.35 * corners[c]["th"])
            y = ARR_LIFT
            for j in mine:
                ccw = c == j                         # la esquina c sale de arms[j] en sentido antihorario
                ax = _rot(arms[j]["u"], phi if ccw else -phi)
                w, h = arms[j]["wh"]
                e0, e1 = C + ax * 0.15, C + ax * (0.15 + w)
                out.append(dict(j=j, corner=c, C=C, ax=ax, w=w, h=h, y=y, e0=e0, e1=e1, mid=(e0 + e1) / 2))
                y += h + ARR_GAP
        return out

    def faults(pl):
        bad = {id(p_): 0 for p_ in pl}
        for p_ in pl:
            if clear is not None and not clear.free(np.array([p_["e0"], p_["mid"], p_["e1"]]), margin=0.3).all():
                bad[id(p_)] += 10                    # vuela sobre el asfalto de otra vía
        for a_ in arms:
            hd = -a_["u"]
            V = J + a_["u"] * ARR_VIEW + np.array([hd[1], -hd[0]]) * a_["hw"] / 2
            for p_ in pl:
                if arms[p_["j"]] is a_:
                    continue                         # la de su propio brazo no le hace falta
                nrm = np.array([-p_["ax"][1], p_["ax"][0]])
                v = p_["mid"] - V
                v = v / (np.linalg.norm(v) + 1e-9)
                if abs(float(np.dot(nrm, v))) < ARR_COS:
                    bad[id(p_)] += 1                 # de canto
                for q in pl:
                    if q is p_ or q["y"] > p_["y"] + p_["h"] or p_["y"] > q["y"] + q["h"]:
                        continue
                    if _seg_x(V, p_["mid"], q["e0"], q["e1"]):
                        bad[id(p_)] += 1             # tapada por otra
        return bad

    if not dest:
        return []
    best = None
    for choice in itertools.product(*[[(j - 1) % n, j] for j in dest]):
        if any(corners[c]["C"] is None for c in choice):
            continue
        assign = dict(zip(dest, choice))
        pl = plates_for(assign)
        bad = faults(pl)
        score = (sum(bad.values()), len(set(choice)), -sum(corners[c]["th"] for c in set(choice)))
        if best is None or score < best[0]:
            best = (score, pl, bad)
    if best is None:
        return []
    out = []
    for p_ in best[1]:
        a_ = arms[p_["j"]]
        nrm = np.array([-p_["ax"][1], p_["ax"][0]])      # cara de delante; la de detrás, -nrm
        right = np.array([-nrm[1], nrm[0]])              # derecha de quien mira esa cara (como en signs._plate)
        front = a_["keys"]["R" if np.dot(p_["ax"], right) > 0 else "L"]
        back = a_["keys"]["L" if front == a_["keys"]["R"] else "R"]
        so = strokes[a_["k"]]
        jj = int(so.tree.query(p_["C"])[1])
        side = 1.0 if np.dot(p_["C"] - so.xy[jj], so.left[jj]) > 0 else -1.0
        z = float(so.edge_z(jj, side)) if hasattr(so, "edge_z") else 0.0
        out.append(dict(p=p_["mid"], face=nrm, z=z, key=front, back=back, keys=[front, back], corner=p_["corner"],
                        C=p_["C"], ax=p_["ax"], y=p_["y"], jn=jn, bad=int(best[2][id(p_)] > 0)))
        if clear is not None:
            for q in (p_["e0"], p_["mid"], p_["e1"]):
                clear.take(q, 0.6)
    return out


def meshes(arrows, A, L):
    """Flechas de doble cara (cada cara con el texto al derecho y la punta hacia su rama) en un poste por esquina,
    apiladas (la de abajo a ARR_LIFT m); las de más de 1,6 m, con otro poste bajo la punta hasta su borde inferior."""
    from signs import _plate, _post, POST
    plates, posts = [], []
    puv = A.uv("post")
    top = {}
    for ar in arrows:
        w, h = A.size[ar["key"]]
        yb = ar["z"] + ar["y"]
        plates += _plate(A, ar["key"], ar["p"], ar["face"], w, h, yb, L)[:1]
        plates += _plate(A, ar["back"], ar["p"], -ar["face"], w, h, yb, L)[:1]
        ck = (id(ar["jn"]), ar["corner"])
        top[ck] = (ar["C"], ar["z"], max(top.get(ck, (None, None, 0.0))[2], yb + h))
        if w > 1.6:                                       # apoyo bajo la parte de la punta
            X, Z = L(*(ar["C"] + ar["ax"] * (0.15 + 0.75 * w)))
            posts.append(_post(X, Z, ar["z"] - 0.4, yb, POST, puv))
    for C, z, ytop in top.values():                       # poste de la esquina, junto a la cola de las flechas
        X, Z = L(*C)
        posts.append(_post(X, Z, z - 0.4, ytop + 0.05, POST * 1.3, puv))
    return plates, posts


if __name__ == "__main__":     # lista los cruces con carteles sobre network.json (--candidates: candidatas a importantes)
    import sys
    from types import SimpleNamespace
    from scipy.spatial import cKDTree
    import signs as sg
    net = _M.network()
    sts = []
    for d in net["strokes"]:
        p = np.array(d["pts"], float)
        s0 = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        s = np.arange(0, s0[-1], 2.0)
        xy = np.column_stack([np.interp(s, s0, p[:, 0]), np.interp(s, s0, p[:, 1])])
        sts.append(SimpleNamespace(xy=xy, s=s, ref=d["ref"], cls=d["cls"], ends=d["ends"], tree=cKDTree(xy),
                                   keep=np.ones(len(s), bool)))
    town_of = sg._town_rows(sts)
    places, _ = sg.towns()
    W = _M.WIN
    if "--candidates" in sys.argv:                 # candidatas a DIRECTION_TOWNS, para elegir con el usuario
        import json
        pop = {}
        for e in json.loads(_M.OSM.read_text(encoding="utf-8"))["elements"]:
            t = e.get("tags", {})
            if e["type"] == "node" and "name" in t and t.get("place") in ("city", "town", "village"):
                try:
                    pop.setdefault(t["name"], int(str(t.get("population", "0")).replace(".", "").split(";")[0] or 0))
                except ValueError:
                    pop.setdefault(t["name"], 0)
        kinds = _place_kinds()
        on_net = set(_anchors(sts, town_of, places))
        _M.C.DIRECTION_TOWNS = list(pop)
        MAX_DESTS = 99
        js = junctions(sts, town_of, places, log=lambda *a: None)
        n_br = {n: 0 for n in pop}
        for j in js:
            for b in j["branches"]:
                for n, _ in b["dests"][1:]:
                    n_br[n] = n_br.get(n, 0) + 1
        print(f"{len(js)} cruces con carteles. Candidatas (población de OSM; ramas = en cuántas saldría como importante):")
        for n in sorted(pop, key=lambda n: -pop[n]):
            c = kinds[n][1]
            d = min(float(np.hypot(*(st.xy[int(st.tree.query(c)[1])] - c))) for st in sts)
            where = "en la red" if n in on_net else f"a {d:.0f} m de la red" + ("" if d <= FAR_ANCHOR else " (sin cartel)")
            print(f"  {kinds[n][0]:8} {n:28} {pop[n]:>7}  {where:28} ramas {n_br.get(n, 0)}")
        sys.exit()
    for j in junctions(sts, town_of, places):
        x, y = j["pos"] + (W["x0"], W["y0"])
        print(f"cruce UTM ({x:.0f}, {y:.0f})" + (" rotonda" if j["ring"] else ""))
        for b in j["branches"]:
            print(f"    {b['ref']:12} -> " + ", ".join(f"{n} {km}" for n, km in b["dests"]))
