"""Mapa de pruebas inventado: genera data/ (MDT, ortofoto por bloques, OSM de vías y edificios) de un mapa pequeño y
llano para probar deprisa la vegetación, los edificios y demás capas visuales sin descargar nada.

Uso:  .venv\\Scripts\\python.exe tools\\synth_map.py --map banco_pruebas
Luego la cadena normal: network.py, terrain_tex.py, trees.py, build_track.py --install (ver CLAUDE.md).

La escena (coordenadas locales, m desde la esquina SO; ventana de 2 x 2 km):
- carretera T-1 en U (300..1700 m, abierta al norte), travesía T-2 (y = 1000) por el pueblo y T-3 hacia el
  norte por encima de una loma de 35 m (vista desde arriba de los árboles);
- pueblo «Villaprueba» a lo largo de la T-2 con edificios de todos los tipos que lee villages.py (casas, pisos,
  adosados, chalés, garajes, iglesia, naves, comercio, cobertizos);
- rodales de cada especie de TREE_SPECIES en los puntos de STANDS de la config (manchas de copa oscura en la foto).
"""
from __future__ import annotations

import json

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter, zoom

import mapcfg as M

WIN = M.WIN
X0, Y0 = WIN["x0"], WIN["y0"]
RNG = np.random.default_rng(3)
BASE_Z = 600.0
HILL = dict(at=(1000.0, 1350.0), h=35.0, sigma=200.0)


# ------------------------------------------------------------------------------ geometría de la escena
def arc(c, r, a0, a1, n):
    a = np.radians(np.linspace(a0, a1, n))
    return np.column_stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a)])


def line(p, q, step=10.0):
    p, q = np.asarray(p, float), np.asarray(q, float)
    n = max(2, int(np.ceil(np.linalg.norm(q - p) / step)) + 1)
    return p + np.linspace(0, 1, n)[:, None] * (q - p)


def u_pts():
    """T-1: U abierta al norte (300,1750) -> sur -> (1700,1750), con vértices exactos en los cruces con la T-2."""
    a, b, r = 300.0, 1700.0, 200.0
    segs = [line((a, 1750), (a, 1000)), line((a, 1000), (a, a + r)), arc((a + r, a + r), r, 180, 270, 12),
            line((a + r, a), (b - r, a)), arc((b - r, a + r), r, -90, 0, 12), line((b, a + r), (b, 1000)),
            line((b, 1000), (b, 1750))]
    return np.vstack([s_[:-1] for s_ in segs[:-1]] + [segs[-1]])


ROADS = {   # ref -> (clase, nombre, puntos locales)
    "T-1": ("secondary", "Carretera de circunvalación", u_pts()),
    "T-2": ("tertiary", "Calle Mayor", np.vstack([line((300, 1000), (1000, 1000))[:-1], line((1000, 1000), (1700, 1000))])),
    "T-3": ("tertiary", "Camino de la Loma", line((1000, 1000), (1000, 1650))),
}
HWS = {"secondary": 3.5, "tertiary": 3.0}


def rect(cx, cy, w, d, ang=0.0):
    c, s = np.cos(ang), np.sin(ang)
    q = np.array([(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)])
    return q @ np.array([[c, s], [-s, c]]) + (cx, cy)


def ell(cx, cy, w, d, cut_w, cut_d, flip):
    """Planta en L: rectángulo w x d con una esquina (cut_w x cut_d) quitada, hacia la calle (flip = -1 al sur)."""
    x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - d / 2, cy + d / 2
    if flip > 0:     # calle al sur: la muesca en la esquina NE
        q = [(x0, y0), (x1, y0), (x1, y1 - cut_d), (x1 - cut_w, y1 - cut_d), (x1 - cut_w, y1), (x0, y1)]
    else:
        q = [(x0, y0), (x1 - cut_w, y0), (x1 - cut_w, y0 + cut_d), (x1, y0 + cut_d), (x1, y1), (x0, y1)]
    return np.array(q, float)


def buildings():
    """[(anillo local, etiquetas OSM)] y puntos de culto."""
    out = []
    rng = np.random.default_rng(5)
    # casco: dos hileras a cada lado de la T-2 entre x = 760 y 1240 (casas entre medianeras, pisos, adosados)
    for side in (1, -1):
        for row, (dy0, dd) in enumerate(((9.0, 11.0), (30.0, 10.0))):
            x = 760.0
            while x < 1240:
                if abs(x - 1000) < 14:                     # la T-3 y la plaza
                    x = 1014.0 if x < 1000 else x + 4; continue
                w = rng.uniform(8, 14)
                if side > 0 and row == 0 and 1030 <= x <= 1090:   # solar de la iglesia
                    x = 1094.0; continue
                d = dd + rng.uniform(-2, 3)
                cy = 1000 + side * (dy0 + d / 2)
                r = rng.random()
                if row == 0 and r < 0.18:
                    tg = {"building": "apartments", "building:levels": str(rng.integers(3, 5))}
                    if rng.random() < 0.5:
                        tg["roof:shape"] = "flat"
                elif row == 0 and r < 0.30:
                    tg = {"building": "terrace", "building:levels": "2"}
                elif r < 0.42 and w > 10:
                    poly = ell(x + w / 2, cy, w, d, w * 0.45, d * 0.4, side)
                    out.append((poly, {"building": "house", "building:levels": "2"})); x += w + rng.uniform(0, 1.5); continue
                elif row == 1 and r < 0.55:
                    tg = {"building": rng.choice(["garage", "shed", "barn"])}
                    w = min(w, 8); d = min(d, 7)
                    cy = 1000 + side * (dy0 + d / 2)
                else:
                    tg = {"building": "house"}
                    if rng.random() < 0.5:
                        tg["building:levels"] = str(rng.choice([1, 2, 2, 3]))
                out.append((rect(x + w / 2, cy, w, d), tg))
                x += w + (rng.uniform(0, 1.0) if row == 0 else rng.uniform(1, 4))
    # iglesia en la plaza, al norte de la travesía (con su punto de culto)
    out.append((rect(1062, 1024, 30, 15), {"building": "church", "name": "Iglesia de San Prueba"}))
    worship = [(1062.0, 1024.0)]
    # chalés con jardín en las afueras (oeste y este del casco)
    for x in list(np.arange(660, 750, 24)) + list(np.arange(1270, 1360, 24)):
        for side in (1, -1):
            if rng.random() < 0.15:
                continue
            w, d = rng.uniform(9, 13), rng.uniform(8, 11)
            tg = {"building": rng.choice(["detached", "house", "detached"]), "building:levels": str(rng.choice([1, 2]))}
            if rng.random() < 0.5:
                tg["roof:shape"] = "hipped"
            out.append((rect(x, 1000 + side * rng.uniform(22, 30), w, d, rng.uniform(-0.15, 0.15)), tg))
            if rng.random() < 0.5:                           # garaje o caseta del jardín
                out.append((rect(x + w / 2 + 3, 1000 + side * 42, 4.5, 6), {"building": "garage"}))
    # polígono al sur de la T-2, al este: naves, almacenes, comercio, cobertizo agrícola y marquesina
    ind = [((1450, 940), (40, 22), {"building": "industrial"}), ((1510, 940), (28, 22), {"building": "warehouse"}),
           ((1570, 945), (34, 18), {"building": "commercial", "roof:shape": "flat"}),
           ((1470, 880), (50, 26), {"building": "warehouse"}), ((1550, 885), (36, 30), {"building": "industrial"}),
           ((1400, 950), (18, 14), {"building": "retail", "roof:shape": "flat"}),
           ((1630, 940), (14, 9), {"building": "roof"}),
           ((1440, 820), (30, 14), {"building": "agricultural"}), ((1500, 820), (22, 12), {"building": "barn"}),
           ((1545, 820), (12, 8), {"building": "farm_auxiliary"})]
    for (cx, cy), (w, d), tg in ind:
        out.append((rect(cx, cy, w, d), tg))
    # granja suelta junto a la T-1 (sur): casa de labor, pajar y cobertizos
    for (cx, cy), (w, d), tg in [((800, 335), (14, 10), {"building": "farm"}), ((825, 340), (20, 9), {"building": "barn"}),
                                 ((790, 352), (8, 5), {"building": "shed"})]:
        out.append((rect(cx, cy + 20, w, d), tg))
    return out, worship


# ------------------------------------------------------------------------------ MDT
def make_dem():
    res = 5.0
    nx, ny = int((WIN["w"] + 2000) / res), int((WIN["h"] + 2000) / res)
    xs = -1000 + (np.arange(nx) + 0.5) * res
    ys = -1000 + (np.arange(ny) + 0.5) * res
    X, Y = np.meshgrid(xs, ys)                                   # fila 0 = sur
    hx, hy = HILL["at"]
    z = BASE_Z + HILL["h"] * np.exp(-((X - hx) ** 2 + (Y - hy) ** 2) / (2 * HILL["sigma"] ** 2))
    z += 2.0 * gaussian_filter(RNG.standard_normal(X.shape), 30)    # ondulación suave de pocos m
    z += 0.015 * (X - 1000) + 0.006 * (Y - 1000)                    # pendiente general muy ligera
    M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(M.DEM_NPY, z.astype(np.float32))
    M.DEM_META.write_text(json.dumps(dict(crs=M.CRS, x0=X0 - 1000 + res / 2, y0=Y0 - 1000 + res / 2, res=res,
                                          shape=[ny, nx], window=WIN, sea=False, source="inventado (synth_map.py)"),
                                     indent=1), encoding="utf-8")


# ------------------------------------------------------------------------------ OSM
def make_osm(blds, worship):
    T = M.to_lonlat()
    def geom(p):
        lon, lat = T.transform(p[:, 0] + X0, p[:, 1] + Y0)
        return [{"lat": float(a), "lon": float(o)} for o, a in zip(lon, lat)]
    els, nid = [], 1
    for ref, (cls, name, p) in ROADS.items():
        els.append(dict(type="way", id=nid, tags=dict(highway=cls, ref=ref, name=name, surface="asphalt"), geometry=geom(p)))
        nid += 1
    # bosques de OSM con su tipo de hoja (tree_weights(forest=...)) en los rodales
    for sp, (ux, uy), r in getattr(M.C, "STANDS", []):
        leaf = "needleleaved" if sp in ("pino", "abeto", "alerce", "enebro") else "broadleaved"
        ring = arc((ux - X0, uy - Y0), r, 0, 360, 24)
        els.append(dict(type="way", id=nid, tags=dict(landuse="forest", leaf_type=leaf), geometry=geom(ring))); nid += 1
    lon, lat = T.transform(1000 + X0, 1000 + Y0)
    els.append(dict(type="node", id=nid, lat=lat, lon=lon, tags=dict(place="village", name="Villaprueba"))); nid += 1
    res_ring = np.array([(640, 940), (1370, 940), (1370, 1060), (640, 1060), (640, 940)], float)
    els.append(dict(type="way", id=nid, tags=dict(landuse="residential"), geometry=geom(res_ring))); nid += 1
    (M.DATA / "osm").mkdir(parents=True, exist_ok=True)
    M.OSM.write_text(json.dumps({"elements": els}), encoding="utf-8")
    bels = []
    for poly, tg in blds:
        bels.append(dict(type="way", id=nid, tags=tg, geometry=geom(np.vstack([poly, poly[:1]])))); nid += 1
    for x, y in worship:
        lon, lat = T.transform(x + X0, y + Y0)
        bels.append(dict(type="node", id=nid, lat=lat, lon=lon, tags=dict(amenity="place_of_worship", religion="christian")))
        nid += 1
    M.OSM_BUILDINGS.write_text(json.dumps({"elements": bels}), encoding="utf-8")
    for f in ("dams.json", "viewpoints.json"):                   # sin presas, ríos ni aparcamientos
        (M.DATA / "osm" / f).write_text('{"elements": []}', encoding="utf-8")


# ------------------------------------------------------------------------------ ortofoto
def make_ortho(blds):
    M.PNOA.mkdir(parents=True, exist_ok=True)
    stands = [((ux - X0, uy - Y0), r) for _, (ux, uy), r in getattr(M.C, "STANDS", [])]
    # mosaico de parcelas (cultivo, rastrojo, prado, barbecho) en una rejilla de 10 m para todo el mapa + 1 km
    g = 10.0
    n = int((WIN["w"] + 2000) / g)
    seeds = RNG.uniform(-1000, WIN["w"] + 1000, (260, 2))
    cols = np.array([(0.62, 0.55, 0.38), (0.55, 0.52, 0.33), (0.48, 0.50, 0.30), (0.66, 0.58, 0.44),
                     (0.52, 0.45, 0.33), (0.44, 0.47, 0.28)])
    pcol = cols[RNG.integers(0, len(cols), len(seeds))] * RNG.uniform(0.92, 1.08, (len(seeds), 1))
    gx = -1000 + (np.arange(n) + 0.5) * g
    GX, GY = np.meshgrid(gx, gx)
    from scipy.spatial import cKDTree
    _, owner = cKDTree(seeds).query(np.column_stack([GX.ravel(), GY.ravel()]))
    field = pcol[owner].reshape(n, n, 3)                         # fila 0 = sur
    # copa: manchas de bosque en los rodales (densidad alta en el centro con claros) y árboles sueltos
    cov = np.zeros((n, n))
    for (cx, cy), r in stands:
        d = np.hypot(GX - cx, GY - cy) / r
        cov = np.maximum(cov, np.clip(1.25 - d, 0, 1))
    blob = gaussian_filter(RNG.random((n, n)), 1.5)
    blob = (blob - blob.min()) / (blob.max() - blob.min())
    cov = np.clip(cov * (0.55 + 0.9 * blob), 0, 1)
    for by in range(-1, int(WIN["h"] // 1000) + 1):
        for bx in range(-1, int(WIN["w"] // 1000) + 1):
            inside = 0 <= bx < WIN["w"] // 1000 and 0 <= by < WIN["h"] // 1000
            px = 2048 if inside else 512
            # trozo de la rejilla de 10 m de este bloque (fila 0 = sur) -> imagen (fila 0 = norte)
            i0, j0 = int((by * 1000 + 1000) / g), int((bx * 1000 + 1000) / g)
            sub = field[i0:i0 + 100, j0:j0 + 100][::-1]
            sc = cov[i0:i0 + 100, j0:j0 + 100][::-1]
            img = zoom(sub, (px / 100, px / 100, 1), order=0)
            c = zoom(sc, px / 100, order=1)
            tex = gaussian_filter(RNG.standard_normal((px, px)), px / 1024) * 0.04
            img = img * (1 + tex[..., None])
            # copas: verde oscuro con grano de copa (~3 m)
            grain = gaussian_filter(RNG.random((px, px)), px / 1000 * 1.2)
            grain = (grain - grain.min()) / (grain.max() - grain.min())
            canopy = (c * 1.2 - 0.25 + 0.5 * (grain - 0.5)) > 0.35
            img[canopy] = np.array((0.16, 0.22, 0.11)) * (0.75 + 0.5 * grain[canopy])[:, None]
            im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
            dr = ImageDraw.Draw(im)
            s = px / 1000.0
            def P(q):
                return [((x - bx * 1000) * s, (by * 1000 + 1000 - y) * s) for x, y in q]
            for cls, _, p in ROADS.values():                     # asfalto
                dr.line(P(p), fill=(78, 78, 76), width=max(1, int(2 * HWS[cls] * s)))
            for poly, _ in blds:                                 # solares (la foto no se ve bajo las casas)
                dr.polygon(P(poly), fill=(120, 112, 96))
            im.save(M.PNOA / f"blk_{bx}_{by}.jpg", quality=90)


def main():
    blds, worship = buildings()
    make_dem()
    make_osm(blds, worship)
    make_ortho(blds)
    print(f"mapa inventado {M.MAP_ID}: {len(blds)} edificios, {len(getattr(M.C, 'STANDS', []))} rodales -> {M.DATA}")


if __name__ == "__main__":
    main()
