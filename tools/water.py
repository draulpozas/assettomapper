"""Agua en tierra: lagos y embalses (natural=water de OSM), ríos y torrentes (waterway=river / stream) y presas.

- Lago: lámina plana a la cota del agua (mediana del MDT dentro del contorno: el MDT trae la superficie del agua) que
  sigue el contorno de OSM (1 m por fuera), terreno hundido bajo ella (más hondo hacia el centro) y la franja de orilla
  de fuera un poco por encima del agua, para que la orilla del terreno tape el borde de la lámina. Las teselas de terreno
  de los lagos van a 5 m como mucho (build_terrain) y no hay árboles dentro (drop).
- Río / torrente: cinta de agua por el cauce a una cota que siempre baja aguas abajo, con el terreno hundido debajo
  y en los lados; nada junto a las calzadas (ahí el agua pasa por un caño o bajo un puente, sin cortar el terraplén).
- Presa (waterway=dam): coronación con pretiles y paramento de aguas abajo hasta el terreno.

Datos: data/osm/osm.json (lagos y ríos) y data/osm/dams.json (presas, ríos y torrentes; se descarga si falta).
Config (opcional): WATER = dict(lakes=True, rivers=True, stream_reach=400, min_lake=1500) o WATER = None.
"""
from __future__ import annotations

import json

import numpy as np
from matplotlib.path import Path as MPath
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

import mapcfg as M

_W = getattr(M.C, "WATER", {})
ON = _W is not None
_W = _W or {}
MIN_LAKE = float(_W.get("min_lake", 1500.0))        # m² mínimos de un lago
STREAM_REACH = float(_W.get("stream_reach", 400.0))  # torrentes solo a menos de esto de una vía
WIDTH = {"river": 7.0, "stream": 2.5}
DEPTH = {"river": 0.9, "stream": 0.4}                # m de cauce bajo la lámina
ROAD_GAP = 7.0                                       # m libres de agua y de cauce a cada lado de una calzada
X0, Y0 = float(M.WIN["x0"]), float(M.WIN["y0"])
DAMS = M.DATA / "osm" / "dams.json"


def _ways(d):
    T = M.to_utm()
    for e in d["elements"]:
        if e.get("type") == "way" and "geometry" in e:
            g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [X0, Y0]
            yield e, e.get("tags", {}), g


def _terrain_ext(margin=30.0):
    """Caja (local) que cubre el terreno de la pista (el MDT del mapa), menos un margen: el agua no puede salir de ella
    (fuera, el MDT repite su borde: cotas falsas y láminas flotando sobre el horizonte)."""
    m = json.loads(M.DEM_META.read_text(encoding="utf-8")); r2 = m["res"] / 2
    x0, y0 = m["x0"] - X0 - r2, m["y0"] - Y0 - r2
    return (x0 + margin, y0 + margin, x0 + (m["shape"][1] - 1) * m["res"] + 2 * r2 - margin,
            y0 + (m["shape"][0] - 1) * m["res"] + 2 * r2 - margin)


LAKE_FLAT = 10.0       # m: un lago tiene la superficie plana en el MDT; más diferencia (p5–p95) no es un lago


def _inside(P, ext):
    return (P[:, 0] > ext[0]) & (P[:, 0] < ext[2]) & (P[:, 1] > ext[1]) & (P[:, 1] < ext[3])


def _area(g):
    return 0.5 * abs(np.dot(g[:-1, 0], g[1:, 1]) - np.dot(g[1:, 0], g[:-1, 1]))


class Water:
    def __init__(self, sample, strokes):
        self.lakes, self.rivers, self.dams = [], [], []
        self.skipped = []
        if not ON:
            return
        self.ext = _terrain_ext()
        self.sample = sample
        road = np.vstack([st.xy[st.keep] for st in strokes]); self.rhw = np.concatenate([st.hwv[st.keep] for st in strokes])
        self.rtree = cKDTree(road)
        if not DAMS.exists():
            import providers.osm as F
            F.fetch('[out:json][timeout:120];(way["waterway"="dam"]({b});way["man_made"="dam"]({b});'
                    'way["waterway"~"^(river|stream)$"]({b}););out geom tags;'.format(b=F.bbox(1000)), DAMS)
        osm = json.loads(M.OSM.read_text(encoding="utf-8"))
        dams = json.loads(DAMS.read_text(encoding="utf-8")) if DAMS.exists() else {"elements": []}
        seen = set()
        for e, t, g in list(_ways(osm)) + list(_ways(dams)):
            if e["id"] in seen:
                continue
            seen.add(e["id"])
            if t.get("natural") == "water" and len(g) > 3 and np.linalg.norm(g[0] - g[-1]) < 1 and _area(g) >= MIN_LAKE:
                self._lake(g, t)
            elif t.get("waterway") in ("river", "stream") and _W.get("rivers", True):
                self._river(g, t)
            elif t.get("waterway") == "dam" or t.get("man_made") == "dam":
                if (len(g) >= 2 and np.linalg.norm(np.diff(g, axis=0), axis=1).sum() > 40
                        and _inside(g, self.ext).all()):
                    self.dams.append((g, t))

    # --------------------------------------------------------------------------------------------- lagos
    def _lake(self, g, t):
        if not _W.get("lakes", True):
            return
        path = MPath(g)
        lo, hi = g.min(0), g.max(0)
        gx, gy = np.meshgrid(np.arange(lo[0], hi[0], 5.0), np.arange(lo[1], hi[1], 5.0))
        P = np.column_stack([gx.ravel(), gy.ravel()])
        inn = path.contains_points(P, radius=-4.0) | path.contains_points(P, radius=4.0)
        inn &= path.contains_points(P)
        if inn.sum() < 10:
            return
        name = t.get("name", "") or "?"
        if not _inside(g, self.ext).all():
            self.skipped.append(f"{name} (sale del terreno)"); return
        zin = self.sample(P[inn, 0], P[inn, 1])
        if np.percentile(zin, 95) - np.percentile(zin, 5) > LAKE_FLAT:
            self.skipped.append(f"{name} (no es plano)"); return
        level = float(np.median(zin))
        # contorno cada 1 m (distancias a la orilla) y sentido (para desplazarlo hacia fuera)
        seg = np.linalg.norm(np.diff(g, axis=0), axis=1)
        sc = np.r_[0, np.cumsum(seg)]
        u = np.arange(0, sc[-1], 1.0)
        ring = np.column_stack([np.interp(u, sc, g[:, 0]), np.interp(u, sc, g[:, 1])])
        ccw = (np.dot(g[:-1, 0], g[1:, 1]) - np.dot(g[1:, 0], g[:-1, 1])) > 0
        self.lakes.append(dict(g=g, path=path, level=level, name=t.get("name", ""), ring=ring, rtree=cKDTree(ring),
                               ccw=ccw, lo=g.min(0), hi=g.max(0)))

    def shore(self):
        """cKDTree de las orillas de los lagos (un punto por metro) o None: build_terrain malla fino solo las teselas
        que tocan la orilla (no toda la caja del lago: un embalse largo en diagonal eran miles de teselas a 5 m)."""
        if not self.lakes:
            return None
        return cKDTree(np.vstack([lk["ring"] for lk in self.lakes]))

    def drop(self, x, y, margin=2.5):
        """True dentro de un lago (o a menos de margin m de su orilla): sin árboles en el agua (la foto del agua oscura
        parece copa)."""
        P = np.column_stack([np.ravel(x), np.ravel(y)])
        out = np.zeros(len(P), bool)
        for lk in self.lakes:
            b = (P[:, 0] > lk["lo"][0] - margin) & (P[:, 0] < lk["hi"][0] + margin) & \
                (P[:, 1] > lk["lo"][1] - margin) & (P[:, 1] < lk["hi"][1] + margin)
            if b.any():
                q = P[b]
                out[np.flatnonzero(b)] |= lk["path"].contains_points(q) | (lk["rtree"].query(q)[0] < margin)
        return out.reshape(np.shape(x))

    # --------------------------------------------------------------------------------------------- ríos
    def _river(self, g, t):
        kind = t.get("waterway")
        seg = np.linalg.norm(np.diff(g, axis=0), axis=1)
        s = np.r_[0, np.cumsum(seg)]
        if s[-1] < 30:
            return
        u = np.arange(0, s[-1], 3.0)
        c = np.column_stack([np.interp(u, s, g[:, 0]), np.interp(u, s, g[:, 1])])
        ins = _inside(c, self.ext)                     # solo dentro del terreno: el tramo interior más largo
        if not ins.all():
            if not ins.any():
                return
            e = np.flatnonzero(np.diff(np.r_[0, ins.astype(int), 0]))
            a, b = max(zip(e[::2], e[1::2]), key=lambda q: q[1] - q[0])
            c = c[a:b]
            if len(c) < 10:
                return
        d, _ = self.rtree.query(c)
        if kind == "stream" and d.min() > STREAM_REACH:
            return
        z = gaussian_filter1d(self.sample(c[:, 0], c[:, 1]), 3, mode="nearest")
        # aguas abajo = hacia la cota más baja; la lámina nunca sube
        if z[0] < z[-1]:
            c, z = c[::-1], z[::-1]
        z = np.minimum.accumulate(z) - 0.25
        w = float(t.get("width", WIDTH[kind])) if str(t.get("width", "")).replace(".", "", 1).isdigit() else WIDTH[kind]
        self.rivers.append(dict(c=c, z=z, w=w, kind=kind, name=t.get("name", "")))

    def near_road(self, P, extra=0.0):
        d, i = self.rtree.query(P)
        return d < self.rhw[i] + ROAD_GAP + extra

    # --------------------------------------------------------------------------------------------- terreno
    def carve(self, tiles):
        """Hunde el terreno bajo los lagos y en los cauces (in situ en las teselas). Antes de clamp_under_roads."""
        n = 0
        for tx, ty, res, X, Y, H in tiles:
            box = (tx - 20, ty - 20, tx + 270, ty + 270)
            P = None
            for lk in self.lakes:
                lo, hi = lk["g"].min(0), lk["g"].max(0)
                if hi[0] < box[0] or lo[0] > box[2] or hi[1] < box[1] or lo[1] > box[3]:
                    continue
                P = np.column_stack([X.ravel(), Y.ravel()]) if P is None else P
                Hf = H.reshape(-1)
                road = self.near_road(P)
                dd = lk["rtree"].query(P)[0]
                inn = lk["path"].contains_points(P) & ~road
                # dentro: bajo el agua, más hondo hacia el centro (desde 0,2 m en la orilla hasta 1,5 m)
                if inn.any():
                    Hf[inn] = np.minimum(Hf[inn], lk["level"] - np.minimum(1.5, 0.2 + 0.35 * dd[inn]))
                    n += int(inn.sum())
                # fuera, en la franja de orilla: un pelo por encima del agua para tapar el borde de la lámina (solo
                # donde el MDT queda poco por debajo: junto a una presa el terreno de aguas abajo sigue a su cota)
                band = ~inn & ~road & (dd < max(3.0, 1.5 * res)) & ~lk["path"].contains_points(P)
                lift = band & (Hf < lk["level"] + 0.1) & (Hf > lk["level"] - 1.0)
                if lift.any():
                    Hf[lift] = lk["level"] + 0.1
                    n += int(lift.sum())
            for rv in self.rivers:
                c = rv["c"]
                lo, hi = c.min(0) - 10, c.max(0) + 10
                if hi[0] < box[0] or lo[0] > box[2] or hi[1] < box[1] or lo[1] > box[3]:
                    continue
                P = np.column_stack([X.ravel(), Y.ravel()]) if P is None else P
                d, j = cKDTree(c).query(P, distance_upper_bound=rv["w"] / 2 + res + 1.0)
                ok = np.isfinite(d)
                if not ok.any():
                    continue
                ok &= ~self.near_road(P)
                jj = np.minimum(j, len(c) - 1)
                bed = rv["z"][jj] - DEPTH[rv["kind"]] + np.clip(d - rv["w"] / 2, 0, None) * 0.8
                Hf = H.reshape(-1)
                Hf[ok] = np.minimum(Hf[ok], bed[ok])
                n += int(ok.sum())
        return n

    # --------------------------------------------------------------------------------------------- mallas
    def meshes(self, tz=None):
        """[(nombre, pos local (n, 3), uv, tris)] de las láminas de agua, con las caras hacia arriba. tz: cota de la malla de
        terreno (los ríos y torrentes se apoyan en ella: el MDT va a otra resolución y los tapaba a trozos)."""
        import structures as SX
        up = lambda P, T: SX._orient(P, np.asarray(T), np.tile([0, 0, 1.0], (len(T), 1)))
        out = []
        from scipy.spatial import Delaunay
        for k, lk in enumerate(self.lakes):
            # lámina que sigue el contorno (1 m por fuera, bajo la orilla levantada por carve): contorno cada 3 m +
            # rejilla de 10 m por dentro, triangulados, y fuera los triángulos que caen fuera del contorno o en una vía
            ring = lk["ring"][::3]
            tg = np.roll(ring, -1, 0) - np.roll(ring, 1, 0)
            tg /= np.linalg.norm(tg, axis=1, keepdims=True) + 1e-9
            out_n = np.column_stack([tg[:, 1], -tg[:, 0]]) * (1 if lk["ccw"] else -1)
            edge = ring + out_n * 1.0
            lo, hi = lk["lo"], lk["hi"]
            X, Y = np.meshgrid(np.arange(lo[0], hi[0], 10.0), np.arange(lo[1], hi[1], 10.0))
            G = np.column_stack([X.ravel(), Y.ravel()])
            G = G[lk["path"].contains_points(G) & (lk["rtree"].query(G)[0] > 4.0)] if len(G) else G.reshape(-1, 2)
            P = np.vstack([edge, G])
            if len(P) < 3:
                continue
            tri = Delaunay(P).simplices
            cen = P[tri].mean(1)
            ok = (MPath(np.vstack([edge, edge[:1]])).contains_points(cen) | lk["path"].contains_points(cen)) & \
                ~self.near_road(cen, -3)
            if not ok.any():
                continue
            used, inv = np.unique(tri[ok].ravel(), return_inverse=True)
            pos = np.column_stack([P[used], np.full(len(used), lk["level"])])
            for part, (pp, uu, tt) in enumerate(_split_grid(pos, inv.reshape(-1, 3))):
                out.append((f"WATER_lake_{k}_{part}", pp, uu, up(pp, tt)))
        for k, rv in enumerate(self.rivers):
            c, z, w = rv["c"], rv["z"], rv["w"]
            t = np.gradient(c, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
            lf = np.column_stack([-t[:, 1], t[:, 0]])
            keep = ~self.near_road(c, 1.0)
            for run in np.split(np.flatnonzero(keep), np.flatnonzero(np.diff(np.flatnonzero(keep)) > 1) + 1):
                if len(run) < 3:
                    continue
                for a in range(0, len(run) - 1, 80):                     # piezas de 240 m
                    rr = run[a:a + 81]
                    if len(rr) < 2:
                        continue
                    L_ = c[rr] + lf[rr] * (w / 2 + 0.5); R_ = c[rr] - lf[rr] * (w / 2 + 0.5)
                    if tz is not None:                         # sobre el terreno ya hecho, cada borde a su cota
                        zl, zr = tz(L_[:, 0], L_[:, 1]), tz(R_[:, 0], R_[:, 1])
                        zc = tz(c[rr, 0], c[rr, 1])
                        zl = np.where(np.isfinite(zl), zl, z[rr]); zr = np.where(np.isfinite(zr), zr, z[rr])
                        zc = np.where(np.isfinite(zc), zc, z[rr])
                        zl = np.minimum(zl, zc) + 0.07; zr = np.minimum(zr, zc) + 0.07
                    else:
                        zl = zr = z[rr]
                    pos = np.vstack([np.column_stack([L_, zl]), np.column_stack([R_, zr])])
                    m = len(rr)
                    tris = []
                    for i in range(m - 1):
                        tris += [[i, m + i, i + 1], [i + 1, m + i, m + i + 1]]
                    out.append((f"WATER_river_{k}_{a}", pos, pos[:, :2] / 8.0, up(pos, tris)))
        return out

    def dam_parts(self):
        """Presas: coronación de 4 m con pretiles y paramento aguas abajo hasta el terreno (partes de structures)."""
        import structures as SX
        out = []
        for g, t in self.dams:
            seg = np.linalg.norm(np.diff(g, axis=0), axis=1)
            s = np.r_[0, np.cumsum(seg)]
            u = np.arange(0, s[-1] + 1e-6, 2.0)
            c = np.column_stack([np.interp(u, s, g[:, 0]), np.interp(u, s, g[:, 1])])
            tg = np.gradient(c, axis=0); tg /= np.linalg.norm(tg, axis=1, keepdims=True) + 1e-9
            lf = np.column_stack([-tg[:, 1], tg[:, 0]])
            # lado del embalse: el del lago más cercano (o el de terreno más alto)
            zl = self.sample(*(c + lf * 15).T); zr = self.sample(*(c - lf * 15).T)
            lake = next((lk for lk in self.lakes if np.min(np.linalg.norm(lk["g"] - c.mean(0), axis=1)) < 150), None)
            if lake is not None:
                up = 1 if lake["path"].contains_point(tuple(c[len(c) // 2] + lf[len(c) // 2] * 20)) else -1
                crest = lake["level"] + 3.0
            else:
                up = 1 if np.mean(zl) > np.mean(zr) else -1
                crest = float(np.max(self.sample(c[:, 0], c[:, 1]))) + 1.0
            crest = max(crest, float(np.percentile(self.sample(c[:, 0], c[:, 1]), 90)))
            down = -up
            n = len(c)
            ground_d = self.sample(*(c + down * lf * 3.0).T)
            # coronación (4 m de ancho) y paramento aguas abajo hasta el terreno
            A = c + up * lf * 2.0; B = c + down * lf * 2.0
            top = np.full(n, crest)
            lfm = lf.mean(0)
            def strip(r0, r1, nrm):
                P = np.vstack([r0, r1])
                t_ = np.array([[i, n + i, i + 1] for i in range(n - 1)] + [[i + 1, n + i, n + i + 1] for i in range(n - 1)])
                return ("concrete", "wall", P, np.column_stack([np.r_[u, u], P[:, 2]]) / 4.0,
                        SX._orient(P, t_, np.tile(nrm, (len(t_), 1))))
            out.append(strip(np.column_stack([A, top]), np.column_stack([B, top]), [0, 0, 1.0]))
            low = np.minimum(ground_d - 1.0, crest - 2.0)
            out.append(strip(np.column_stack([B, top]), np.column_stack([B + down * lf * 0.5, low]), np.r_[down * lfm, 0.0]))
            # aguas arriba: del borde de la coronación hasta 6 m bajo el agua
            out.append(strip(np.column_stack([A, top]), np.column_stack([A + up * lf * 1.5, np.full(n, crest - 9.0)]),
                             np.r_[up * lfm, 0.0]))
            # pretiles de 1 m a los dos lados de la coronación
            for side_xy, sgn in ((A, up), (B, down)):
                for nn in (sgn, -sgn):
                    out.append(strip(np.column_stack([side_xy, top]), np.column_stack([side_xy, top + 1.0]),
                                     np.r_[nn * lfm, 0.0]))
        return out

    def summary(self):
        names = ", ".join("%s %.0f m" % (lk["name"] or "?", lk["level"]) for lk in self.lakes[:6])
        return (f"agua: {len(self.lakes)} lagos ({names}), "
                f"{sum(1 for r in self.rivers if r['kind'] == 'river')} ríos, "
                f"{sum(1 for r in self.rivers if r['kind'] == 'stream')} torrentes, {len(self.dams)} presas"
                + (f"; lagos descartados: {', '.join(self.skipped)}" if self.skipped else ""))


def _split_grid(pos, tris, tile=400.0):
    c = pos[tris].mean(1)[:, :2]
    key = np.floor(c / tile).astype(np.int64)
    kk = key[:, 0] * 1_000_003 + key[:, 1]
    for v in np.unique(kk):
        tk = tris[kk == v]
        used, inv = np.unique(tk.ravel(), return_inverse=True)
        p = pos[used]
        yield p, p[:, :2] / 20.0, inv.reshape(-1, 3)
