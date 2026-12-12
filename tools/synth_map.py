"""Invented test map: generates data/ (DEM, orthophoto in blocks, OSM of roads and buildings) for a small, flat map
to test vegetation, buildings and the other visual layers quickly without downloading anything.

Usage:  .venv\\Scripts\\python.exe tools\\synth_map.py --map testbed
Then the normal chain: network.py, terrain_tex.py, trees.py, build_track.py --install (see docs/quickstart.md).

The scene (local coordinates, m from the SW corner; 2 x 2 km window):
- road T-1 in a U (300..1700 m, open to the north), village crossing T-2 (y = 1000) through the village and T-3
  north over a 35 m hill (view from above the trees);
- village «Villaprueba» along the T-2 with buildings of every type villages.py reads (houses, flats, terraced
  houses, detached houses, garages, church, industrial buildings, shops, sheds);
- stands of each species of TREE_SPECIES at the points of STANDS in the config (dark crown patches in the photo).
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


# ------------------------------------------------------------------------------ geometry of the scene
def arc(c, r, a0, a1, n):
    a = np.radians(np.linspace(a0, a1, n))
    return np.column_stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a)])


def line(p, q, step=10.0):
    p, q = np.asarray(p, float), np.asarray(q, float)
    n = max(2, int(np.ceil(np.linalg.norm(q - p) / step)) + 1)
    return p + np.linspace(0, 1, n)[:, None] * (q - p)


def u_pts():
    """T-1: U open to the north (300,1750) -> south -> (1700,1750), with exact vertices at the junctions with the T-2."""
    a, b, r = 300.0, 1700.0, 200.0
    segs = [line((a, 1750), (a, 1000)), line((a, 1000), (a, a + r)), arc((a + r, a + r), r, 180, 270, 12),
            line((a + r, a), (b - r, a)), arc((b - r, a + r), r, -90, 0, 12), line((b, a + r), (b, 1000)),
            line((b, 1000), (b, 1750))]
    return np.vstack([s_[:-1] for s_ in segs[:-1]] + [segs[-1]])


ROADS = {   # ref -> (class, name, local points)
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
    """L-shaped plan: rectangle w x d with one corner (cut_w x cut_d) removed, towards the street (flip = -1 to the south)."""
    x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - d / 2, cy + d / 2
    if flip > 0:     # street to the south: the notch in the NE corner
        q = [(x0, y0), (x1, y0), (x1, y1 - cut_d), (x1 - cut_w, y1 - cut_d), (x1 - cut_w, y1), (x0, y1)]
    else:
        q = [(x0, y0), (x1 - cut_w, y0), (x1 - cut_w, y0 + cut_d), (x1, y0 + cut_d), (x1, y1), (x0, y1)]
    return np.array(q, float)


def buildings():
    """[(local ring, OSM tags)] and places of worship."""
    out = []
    rng = np.random.default_rng(5)
    # old town: two rows on each side of the T-2 between x = 760 and 1240 (terraced houses, flats, row houses)
    for side in (1, -1):
        for row, (dy0, dd) in enumerate(((9.0, 11.0), (30.0, 10.0))):
            x = 760.0
            while x < 1240:
                if abs(x - 1000) < 14:                     # the T-3 and the square
                    x = 1014.0 if x < 1000 else x + 4; continue
                w = rng.uniform(8, 14)
                if side > 0 and row == 0 and 1030 <= x <= 1090:   # church plot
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
    # church on the square, north of the village crossing (with its place of worship)
    out.append((rect(1062, 1024, 30, 15), {"building": "church", "name": "Iglesia de San Prueba"}))
    worship = [(1062.0, 1024.0)]
    # detached houses with a garden on the outskirts (west and east of the old town)
    for x in list(np.arange(660, 750, 24)) + list(np.arange(1270, 1360, 24)):
        for side in (1, -1):
            if rng.random() < 0.15:
                continue
            w, d = rng.uniform(9, 13), rng.uniform(8, 11)
            tg = {"building": rng.choice(["detached", "house", "detached"]), "building:levels": str(rng.choice([1, 2]))}
            if rng.random() < 0.5:
                tg["roof:shape"] = "hipped"
            out.append((rect(x, 1000 + side * rng.uniform(22, 30), w, d, rng.uniform(-0.15, 0.15)), tg))
            if rng.random() < 0.5:                           # garage or garden shed
                out.append((rect(x + w / 2 + 3, 1000 + side * 42, 4.5, 6), {"building": "garage"}))
    # industrial estate south of the T-2, to the east: industrial buildings, warehouses, shops, farm shed and canopy
    ind = [((1450, 940), (40, 22), {"building": "industrial"}), ((1510, 940), (28, 22), {"building": "warehouse"}),
           ((1570, 945), (34, 18), {"building": "commercial", "roof:shape": "flat"}),
           ((1470, 880), (50, 26), {"building": "warehouse"}), ((1550, 885), (36, 30), {"building": "industrial"}),
           ((1400, 950), (18, 14), {"building": "retail", "roof:shape": "flat"}),
           ((1630, 940), (14, 9), {"building": "roof"}),
           ((1440, 820), (30, 14), {"building": "agricultural"}), ((1500, 820), (22, 12), {"building": "barn"}),
           ((1545, 820), (12, 8), {"building": "farm_auxiliary"})]
    for (cx, cy), (w, d), tg in ind:
        out.append((rect(cx, cy, w, d), tg))
    # isolated farm next to the T-1 (south): farmhouse, barn and sheds
    for (cx, cy), (w, d), tg in [((800, 335), (14, 10), {"building": "farm"}), ((825, 340), (20, 9), {"building": "barn"}),
                                 ((790, 352), (8, 5), {"building": "shed"})]:
        out.append((rect(cx, cy + 20, w, d), tg))
    return out, worship


def fields():
    """Crop parcels of the config (FIELDS): [(OSM tags, local ring, spacing, angle)]."""
    return [(t, np.array(list(p) + [p[0]], float), s, a) for t, p, s, a in getattr(M.C, "FIELDS", [])]


def field_marks(ring, spacing, angle):
    """What is seen of a parcel in the photo: crown centres (two spacings) or row segments (one)."""
    from matplotlib.path import Path
    a = np.radians(angle)
    u, v = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    c = ring[:-1].mean(0); R = np.hypot(*(ring.max(0) - ring.min(0)))
    along = spacing[1] if len(spacing) > 1 else 1.0
    I, J = np.meshgrid(np.arange(-int(R / along), int(R / along) + 1), np.arange(-int(R / spacing[0]), int(R / spacing[0]) + 1))
    P = c + I.ravel()[:, None] * along * u + J.ravel()[:, None] * spacing[0] * v
    return P[Path(ring).contains_points(P, radius=0) & (np.abs(P - c) < np.ptp(ring, axis=0) / 2 - 2).all(1)], u


# ------------------------------------------------------------------------------ DEM
def make_dem():
    res = 5.0
    nx, ny = int((WIN["w"] + 2000) / res), int((WIN["h"] + 2000) / res)
    xs = -1000 + (np.arange(nx) + 0.5) * res
    ys = -1000 + (np.arange(ny) + 0.5) * res
    X, Y = np.meshgrid(xs, ys)                                   # row 0 = south
    hx, hy = HILL["at"]
    z = BASE_Z + HILL["h"] * np.exp(-((X - hx) ** 2 + (Y - hy) ** 2) / (2 * HILL["sigma"] ** 2))
    z += 2.0 * gaussian_filter(RNG.standard_normal(X.shape), 30)    # gentle undulation of a few m
    z += 0.015 * (X - 1000) + 0.006 * (Y - 1000)                    # very slight general slope
    M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(M.DEM_NPY, z.astype(np.float32))
    M.DEM_META.write_text(json.dumps(dict(crs=M.CRS, x0=X0 - 1000 + res / 2, y0=Y0 - 1000 + res / 2, res=res,
                                          shape=[ny, nx], window=WIN, sea=False, source="invented (synth_map.py)"),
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
    # OSM forests with their leaf type (tree_weights(forest=...)) in the stands
    for sp, (ux, uy), r in getattr(M.C, "STANDS", []):
        leaf = "needleleaved" if sp in ("pino", "abeto", "alerce", "enebro") else "broadleaved"
        ring = arc((ux - X0, uy - Y0), r, 0, 360, 24)
        els.append(dict(type="way", id=nid, tags=dict(landuse="forest", leaf_type=leaf), geometry=geom(ring))); nid += 1
    for tags, ring, _, _ in fields():
        els.append(dict(type="way", id=nid, tags=tags, geometry=geom(ring))); nid += 1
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
    for f in ("dams.json", "viewpoints.json"):                   # no dams, rivers or car parks
        (M.DATA / "osm" / f).write_text('{"elements": []}', encoding="utf-8")


# ------------------------------------------------------------------------------ orthophoto
def make_ortho(blds):
    M.PNOA.mkdir(parents=True, exist_ok=True)
    stands = [((ux - X0, uy - Y0), r) for _, (ux, uy), r in getattr(M.C, "STANDS", [])]
    # patchwork of fields (crop, stubble, meadow, fallow) on a 10 m grid for the whole map + 1 km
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
    field = pcol[owner].reshape(n, n, 3)                         # row 0 = south
    # crowns: forest patches in the stands (high density in the centre with clearings) and loose trees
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
            # piece of the 10 m grid of this block (row 0 = south) -> image (row 0 = north)
            i0, j0 = int((by * 1000 + 1000) / g), int((bx * 1000 + 1000) / g)
            sub = field[i0:i0 + 100, j0:j0 + 100][::-1]
            sc = cov[i0:i0 + 100, j0:j0 + 100][::-1]
            img = zoom(sub, (px / 100, px / 100, 1), order=0)
            c = zoom(sc, px / 100, order=1)
            tex = gaussian_filter(RNG.standard_normal((px, px)), px / 1024) * 0.04
            img = img * (1 + tex[..., None])
            # crowns: dark green with crown grain (~3 m)
            grain = gaussian_filter(RNG.random((px, px)), px / 1000 * 1.2)
            grain = (grain - grain.min()) / (grain.max() - grain.min())
            canopy = (c * 1.2 - 0.25 + 0.5 * (grain - 0.5)) > 0.35
            img[canopy] = np.array((0.16, 0.22, 0.11)) * (0.75 + 0.5 * grain[canopy])[:, None]
            im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
            dr = ImageDraw.Draw(im)
            s = px / 1000.0
            def P(q):
                return [((x - bx * 1000) * s, (by * 1000 + 1000 - y) * s) for x, y in q]
            rnd = np.random.default_rng(9)
            for _, ring, sp, ang in fields():                    # crops: bare soil with dark crowns or rows
                dr.polygon(P(ring), fill=(168, 142, 108))
                marks, u = field_marks(ring, sp, ang)
                for q in marks:
                    if len(sp) > 1:
                        q = q + rnd.normal(0, 0.2, 2); r = min(sp) * rnd.uniform(0.30, 0.38)
                        dr.ellipse(P([(q[0] - r, q[1] + r), (q[0] + r, q[1] - r)]), fill=(62, 68, 44))
                    else:
                        dr.line(P([q - 0.5 * u, q + 0.5 * u]), fill=(84, 88, 60), width=max(1, int(0.3 * sp[0] * s)))
            for cls, _, p in ROADS.values():                     # asphalt
                dr.line(P(p), fill=(78, 78, 76), width=max(1, int(2 * HWS[cls] * s)))
            for poly, _ in blds:                                 # plots (the photo is not seen under the houses)
                dr.polygon(P(poly), fill=(120, 112, 96))
            im.save(M.PNOA / f"blk_{bx}_{by}.jpg", quality=90)


def main():
    blds, worship = buildings()
    make_dem()
    make_osm(blds, worship)
    make_ortho(blds)
    print(f"invented map {M.MAP_ID}: {len(blds)} buildings, {len(getattr(M.C, 'STANDS', []))} stands -> {M.DATA}")


if __name__ == "__main__":
    main()
