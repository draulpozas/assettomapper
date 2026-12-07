"""Miradores y apartaderos: explanadas junto a la carretera donde en la realidad se puede parar.

Salen de OSM (data/osm/viewpoints.json: tourism=viewpoint, amenity=parking, highway=rest_area; se descarga si falta):
los aparcamientos de 30 a 2500 m² pegados a una vía en superficie. Cada uno es una explanada rodable (la forma de OSM
unida al borde de la calzada) a la cota del borde, con el terreno nivelado debajo y un talud corto alrededor, y un
murete de piedra de 0,6 m en los bordes que no dan a la carretera donde el terreno cae. En esos tramos no hay bionda
ni muro de borde por ese lado, ni árboles dentro.

Config (opcional): VIEWPOINTS = dict(max_dist=25, min_area=30, max_area=2500, add=[[(x, y), ...]], remove=[(x, y)])
o VIEWPOINTS = None. add: polígonos UTM de apartaderos que OSM no tiene.
"""
from __future__ import annotations

import json

import numpy as np
from matplotlib.path import Path as MPath
from scipy.spatial import ConvexHull, cKDTree

import mapcfg as M

_V = getattr(M.C, "VIEWPOINTS", {})
ON = _V is not None
_V = _V or {}
MAX_DIST = float(_V.get("max_dist", 25.0))
MIN_AREA = float(_V.get("min_area", 30.0))
MAX_AREA = float(_V.get("max_area", 2500.0))
FILE = M.DATA / "osm" / "viewpoints.json"
X0, Y0 = float(M.WIN["x0"]), float(M.WIN["y0"])
SLOPE = 8.0          # m de transición del terreno alrededor de la explanada
WALL_H = 0.6


def _area(g):
    return 0.5 * abs(np.dot(g[:-1, 0], g[1:, 1]) - np.dot(g[1:, 0], g[:-1, 1]))


class Pads:
    def __init__(self, strokes):
        self.pads = []
        self.strokes = strokes
        if not ON:
            return
        if not FILE.exists():
            import providers.osm as F
            F.fetch('[out:json][timeout:120];(node["tourism"="viewpoint"]({b});way["tourism"="viewpoint"]({b});'
                    'node["amenity"="parking"]({b});way["amenity"="parking"]({b});way["highway"="rest_area"]({b});'
                    'node["highway"="rest_area"]({b}););out geom tags;'.format(b=F.bbox(200)), FILE)
        polys = []
        if FILE.exists():
            T = M.to_utm()
            for e in json.loads(FILE.read_text(encoding="utf-8"))["elements"]:
                if e.get("type") != "way" or "geometry" not in e:
                    continue
                g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [X0, Y0]
                if len(g) >= 4 and MIN_AREA <= _area(g) <= MAX_AREA:
                    polys.append((g, e.get("tags", {})))
        for ring in _V.get("add", []):
            g = np.asarray(ring, float) - [X0, Y0]
            polys.append((np.vstack([g, g[:1]]), {"name": "mirador"}))
        rm = [np.asarray(p, float) - [X0, Y0] for p in _V.get("remove", [])]
        # solo filas en superficie y fuera de estructuras
        for g, tags in polys:
            c = g.mean(0)
            if any(np.linalg.norm(c - q) < 30 for q in rm):
                continue
            best = None
            for st in strokes:
                ok = st.keep & (st.free == 0) & ~st.no_verge
                if not ok.any():
                    continue
                d, i = st.tree.query(c)
                dist = np.min(np.linalg.norm(g[:, None, :] - st.xy[None, ok, :], axis=2), axis=1).min() - st.hw
                if dist < MAX_DIST and ok[i] and (best is None or dist < best[0]):
                    best = (dist, st, int(i))
            if best is None:
                continue
            _, st, i = best
            side = 1 if np.dot(c - st.xy[i], st.left[i]) >= 0 else -1
            # filas de la vía frente a la explanada (proyección del polígono) con 3 m de margen
            _, js = st.tree.query(g)
            r0, r1 = max(0, js.min() - 2), min(len(st.xy) - 1, js.max() + 2)
            rows = np.arange(r0, r1 + 1)
            if (st.free[rows] != 0).any() or st.no_verge[rows].any() or not st.keep[rows].all():
                continue
            edge = st.xy[rows] + (side * (st.hwv[rows] + 0.05))[:, None] * st.left[rows]   # justo fuera del asfalto
            pts = np.vstack([g[:-1], edge])
            try:
                hull = pts[ConvexHull(pts).vertices]
            except Exception:
                continue
            self.pads.append(dict(st=st, side=side, rows=rows, hull=hull, path=MPath(np.vstack([hull, hull[:1]])),
                                  name=tags.get("name", ""), surface=tags.get("surface", "asphalt")))
        self._merge()
        self._flags()

    def _merge(self):
        """Explanadas que se tocan en el mismo lado de la misma vía: una sola (casco de las dos), sin solapes que
        parpadeen."""
        changed = True
        while changed:
            changed = False
            for a in range(len(self.pads)):
                for b in range(a + 1, len(self.pads)):
                    p, q = self.pads[a], self.pads[b]
                    if p["st"] is not q["st"] or p["side"] != q["side"]:
                        continue
                    touch = p["path"].contains_points(q["hull"], radius=3.0).any() or                         q["path"].contains_points(p["hull"], radius=3.0).any() or                         p["path"].contains_points(q["hull"], radius=-3.0).any() or                         q["path"].contains_points(p["hull"], radius=-3.0).any()
                    if not touch:
                        continue
                    pts = np.vstack([p["hull"], q["hull"]])
                    hull = pts[ConvexHull(pts).vertices]
                    rows = np.arange(min(p["rows"][0], q["rows"][0]), max(p["rows"][-1], q["rows"][-1]) + 1)
                    p.update(hull=hull, path=MPath(np.vstack([hull, hull[:1]])), rows=rows,
                             name=p["name"] or q["name"])
                    del self.pads[b]
                    changed = True
                    break
                if changed:
                    break

    def _flags(self):
        for p in self.pads:
            st, side, r = p["st"], p["side"], p["rows"]
            st.no_rail[r] = True
            if hasattr(st, "wall"):
                st.wall[side][r] = np.nan
                st.wall_up[side][r] = False
                if hasattr(st, "wall_tight"):
                    st.wall_tight[side][r] = False

    def z_at(self, p, P):
        """Cota de la explanada en los puntos P (n, 2): la del borde de la calzada de la fila más cercana."""
        st, side = p["st"], p["side"]
        if "tree" not in p:                               # solo las filas frente a la explanada (en una horquilla
            p["tree"] = cKDTree(st.xy[p["rows"]])         # la más cercana puede ser la del otro brazo)
        _, k = p["tree"].query(P)
        rows = p["rows"]
        i = rows[k]
        sp = st.s[i] + ((P - st.xy[i]) * st.t[i]).sum(1)  # abscisa continua (sin escalones de fila en fila)
        # 10 cm bajo el borde: nunca asoma sobre el asfalto (el borde lleva su hundimiento e irregularidades)
        return np.interp(sp, st.s[rows], st.edge_z(rows, side)) - 0.10

    def terrain(self, tiles):
        """Nivela el terreno bajo cada explanada (en las teselas, in situ) con un talud corto alrededor."""
        n = 0
        for p in self.pads:
            lo, hi = p["hull"].min(0) - SLOPE - 5, p["hull"].max(0) + SLOPE + 5
            for tx, ty, res, X, Y, H in tiles:
                if tx + 250 < lo[0] or tx > hi[0] or ty + 250 < lo[1] or ty > hi[1]:
                    continue
                P = np.column_stack([X.ravel(), Y.ravel()])
                near = (P[:, 0] > lo[0]) & (P[:, 0] < hi[0]) & (P[:, 1] > lo[1]) & (P[:, 1] < hi[1])
                if not near.any():
                    continue
                Q = P[near]
                inside = p["path"].contains_points(Q, radius=res + 0.5) | p["path"].contains_points(Q, radius=-(res + 0.5))
                # distancia al contorno (por los vértices densificados del casco)
                hull = np.vstack([p["hull"], p["hull"][:1]])
                seg = []
                for a, b in zip(hull[:-1], hull[1:]):
                    k = max(2, int(np.linalg.norm(b - a) / 1.0))
                    seg.append(np.linspace(a, b, k))
                d, _ = cKDTree(np.vstack(seg)).query(Q)
                d = np.where(inside, 0.0, d)
                zp = self.z_at(p, Q) - 0.15
                Hf = H.reshape(-1)
                h0 = Hf[near]
                w = np.clip(1 - d / SLOPE, 0, 1)
                w = w * w * (3 - 2 * w)
                Hf[near] = np.where(w > 0, w * zp + (1 - w) * h0, h0)
                n += int((w > 0).sum())
        return n

    def meshes(self):
        """(explanadas rodables [(pos local, uv, tris, superficie)], muretes [partes de structures])."""
        import structures as SX
        pads, walls = [], []
        for p in self.pads:
            lo, hi = p["hull"].min(0), p["hull"].max(0)
            xs = np.arange(lo[0] - 1, hi[0] + 2, 1.5); ys = np.arange(lo[1] - 1, hi[1] + 2, 1.5)
            X, Y = np.meshgrid(xs, ys)
            P = np.column_stack([X.ravel(), Y.ravel()])
            inn = p["path"].contains_points(P, radius=0.8) | p["path"].contains_points(P, radius=-0.8)
            for o in self.strokes:                         # nada sobre ninguna calzada
                d_, j_ = o.tree.query(P)
                inn &= d_ > o.hwv[j_] + 0.05
            ny, nx = X.shape
            tris = []
            for i in range(ny - 1):
                for j in range(nx - 1):
                    a = i * nx + j; b = a + 1; c = a + nx; d = c + 1
                    if inn[a] and inn[b] and inn[c] and inn[d]:
                        tris += [[a, c, b], [b, c, d]]
            if not tris:
                continue
            tris = np.array(tris)
            used, inv = np.unique(tris.ravel(), return_inverse=True)
            Q = P[used]
            pos = np.column_stack([Q, self.z_at(p, Q)])
            t = inv.reshape(-1, 3)
            t = SX._orient(pos, t, np.tile([0, 0, 1.0], (len(t), 1)))
            pads.append((pos, Q / 4.0, t, p["surface"]))
            # muretes: bordes del casco lejos de la calzada donde el terreno de fuera cae
            st, side = p["st"], p["side"]
            hull = np.vstack([p["hull"], p["hull"][:1]])
            for a, b in zip(hull[:-1], hull[1:]):
                L = np.linalg.norm(b - a)
                if L < 1.0:
                    continue
                k = max(2, int(L / 1.0) + 1)
                e = np.linspace(a, b, k)
                d, i = st.tree.query(e)
                if (d - st.hwv[i]).min() < 2.5:
                    continue                               # lado de la carretera: abierto
                tg = (b - a) / L
                nrm = np.array([tg[1], -tg[0]])            # hacia fuera del casco (casco en sentido antihorario)
                if p["path"].contains_point(tuple((a + b) / 2 + nrm * 0.5)):
                    nrm = -nrm
                zin = self.z_at(p, e)
                pos_in = e - nrm * 0.0; pos_out = e + nrm * 0.4
                ztop = zin + WALL_H
                zbot = zin - 1.2
                quads = []
                P_ = np.vstack([np.column_stack([pos_out, zbot]), np.column_stack([pos_out, ztop]),
                                np.column_stack([pos_in, ztop]), np.column_stack([pos_in, zin - 0.2])])
                kk = len(e)
                tr = []
                for row in range(3):
                    for m in range(kk - 1):
                        a_ = row * kk + m; b_ = a_ + 1; c_ = a_ + kk; d_ = c_ + 1
                        tr += [[a_, c_, b_], [b_, c_, d_]]
                tr = np.array(tr)
                # normal: fuera (cara exterior), arriba (coronación), dentro (cara interior)
                nn = np.vstack([np.tile(np.r_[nrm, 0.0], (2 * (kk - 1), 1)), np.tile([0, 0, 1.0], (2 * (kk - 1), 1)),
                                np.tile(np.r_[-nrm, 0.0], (2 * (kk - 1), 1))])
                walls.append(("stone", "wall", P_, np.column_stack([np.tile(np.linspace(0, L, kk), 4) / 2.0,
                                                                     P_[:, 2] / 2.0]), SX._orient(P_, tr, nn)))
        return pads, walls

    def drop(self, x, y):
        """True donde no debe haber árboles (dentro de una explanada, con 2 m de margen)."""
        P = np.column_stack([np.ravel(x), np.ravel(y)])
        out = np.zeros(len(P), bool)
        for p in self.pads:
            out |= p["path"].contains_points(P, radius=2.0) | p["path"].contains_points(P, radius=-2.0)
        return out.reshape(np.shape(x))

    def summary(self):
        return f"miradores: {len(self.pads)} explanadas" + (
            " (" + ", ".join(p["name"] for p in self.pads if p["name"])[:120] + ")" if any(p["name"] for p in self.pads) else "")
