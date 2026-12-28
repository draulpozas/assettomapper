"""Horizon: low-resolution relief ring around the map terrain (background mountains).

The normal terrain ends 1 km outside the window (in corridor mode, where corridor.py cuts it: then network.py has to be
run first); from a pass you would see the edge and the void behind it. With
HORIZON in the config a ring of HORIZON["km"] km further out is added, visual only (no physics or trees):
    relief    a coarse DEM, that of `horizon` in the elevation source of the map (DEM_SOURCE; countries/<ISO>/country.json):
              the MDT25 of the IGN for Spain; with "auto", that of each country. Meshes at HORIZON["res"] m, skirts going down
    colour    orthophoto (the same source as fetch_ortho) at HORIZON["px"] px/km in 4 km pieces, with the same
              colour grading as the rest of the terrain (terrain_tex.py)

Config (maps/<id>/config.py):
    HORIZON = dict(km=15, res=50.0, px=128)     # None (or absent) = no ring

Usage:  .venv\\Scripts\\python.exe tools\\horizon.py [--map <id>]     downloads the relief and the orthophoto of the ring
Output: maps/<id>/data/dem/horizon.npy (row 0 = south) + horizon_meta.json, maps/<id>/data/pnoa/horizon/hz_<bx>_<by>.jpg
Then: terrain_tex.py (textures hz_*_d.dds) and build_track.py (meshes HORIZON_*).
"""
from __future__ import annotations

import io
import json
import time
import urllib.request

import numpy as np

import corridor
import countries
import mapcfg as M

CFG = getattr(M.C, "HORIZON", None) or None
ON = CFG is not None
KM = int((CFG or {}).get("km", 15))
RES = float((CFG or {}).get("res", 50.0))
PX = int((CFG or {}).get("px", 128))
CHUNK = 4                                   # km per orthophoto piece / material
DEM_NPY = M.DEM / "horizon.npy"
DEM_META = M.DEM / "horizon_meta.json"
PNOA = M.PNOA / "horizon"
WIN = M.WIN
NBX, NBY = int(-(-WIN["w"] // 1000)), int(-(-WIN["h"] // 1000))
# 1 km blocks (local indices) of the window + 1 km: the normal terrain, except what a corridor cuts (inner)
INNER = (-1, -1, NBX, NBY)                  # bx0, by0, bx1, by1 (inclusive)
B0X, B0Y = -1 - KM, -1 - KM                 # SW corner of the ring (blocks)
B1X, B1Y = NBX + KM, NBY + KM               # NE corner (inclusive)


def inner(bx, by):
    return INNER[0] <= bx <= INNER[2] and INNER[1] <= by <= INNER[3] and corridor.kept(bx, by)


def chunks():
    """Pieces of CHUNK×CHUNK km of the ring: [(bx0, by0, [(bx, by) 1 km blocks outside the normal terrain])]."""
    out = []
    for by0 in range(B0Y, B1Y + 1, CHUNK):
        for bx0 in range(B0X, B1X + 1, CHUNK):
            blks = [(bx, by) for by in range(by0, min(by0 + CHUNK, B1Y + 1))
                    for bx in range(bx0, min(bx0 + CHUNK, B1X + 1)) if not inner(bx, by)]
            if blks:
                out.append((bx0, by0, blks))
    return out


# ------------------------------------------------------------------------------ relief
_S = None


def sampler():
    """DEM height of the ring at local coordinates (m from the SW corner of the window), bilinear and smoothed."""
    global _S
    if _S is None:
        from scipy.ndimage import gaussian_filter, map_coordinates
        meta = json.loads(DEM_META.read_text(encoding="utf-8"))
        h = gaussian_filter(np.load(DEM_NPY), 0.8)

        def sample(lx, ly):
            x = np.asarray(lx, float) + WIN["x0"]; y = np.asarray(ly, float) + WIN["y0"]
            return map_coordinates(h, [(y - meta["y0"]) / meta["res"], (x - meta["x0"]) / meta["res"]], order=1,
                                   mode="nearest")
        _S = sample
    return _S


def get(url, tries=6, fatal=True):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AssettoMapper-terrain-tool/0.1"})
            data = urllib.request.urlopen(req, timeout=180).read()
            if data[:2] != bytes([0xFF, 0xD8]):
                raise ValueError("response is not JPEG")
            return data
        except Exception as e:
            print(f"  retry: {e}", flush=True); time.sleep(5 * (attempt + 1))
    if not fatal:
        return None
    raise SystemExit("could not download " + url[:120])


def _box():
    return WIN["x0"] + B0X * 1000, WIN["y0"] + B0Y * 1000, WIN["x0"] + (B1X + 1) * 1000, WIN["y0"] + (B1Y + 1) * 1000


def _ring(src):
    """A source of elevation with the fields of its ring DEM."""
    return src | {k: v for k, v in src["horizon"].items() if v is not None} | {"sea": None}


def _save_dem(out, r, label, **more):
    x0, y0, _, _ = _box()
    out = out[::-1].copy()                                 # row 0 = south
    DEM_NPY.parent.mkdir(parents=True, exist_ok=True)
    np.save(DEM_NPY, out)
    DEM_META.write_text(json.dumps(dict(crs=M.CRS, x0=x0 + r / 2, y0=y0 + r / 2, res=r, shape=list(out.shape), source=label, **more),
                                   indent=1), encoding="utf-8")
    print(f"ring DEM: {out.shape}, {out.min():.0f}-{out.max():.0f} m")


NO_RING = 0.10            # DEM_SOURCE = "auto": the part of the ring that may be in countries whose source has no ring DEM


def _fetch_dem_auto():
    """The ring with the coarse model of each country. Where a country has none, the neighbour's if it reaches there."""
    import sources_union
    from providers import dem
    have = {n: s for n, s in countries.sources("elevation").items() if s["horizon"]}
    x0, y0, x1, y1 = _box()
    sources_union.borders(download=True)
    r = min((s["horizon"]["res"] for s in have.values()), default=25.0)
    size = x0 - WIN["x0"], y0 - WIN["y0"], r, int((x1 - x0) / r), int((y1 - y0) / r)
    all_ = sources_union.share("elevation", *size)
    names = [n for n in all_.names if n in have]
    if len(all_.names) == 1 and names:
        return _fetch_dem_one(names[0], sources=names)
    if DEM_NPY.exists() and json.loads(DEM_META.read_text(encoding="utf-8")).get("sources") == names:
        print(f"{DEM_NPY.name}: already there"); return
    if not names:
        raise SystemExit(f"HORIZON: the elevation sources of this map ({', '.join(all_.names)}) have no ring DEM (horizon in their "
                         f"fields); with one: {', '.join(have)}")
    s = sources_union.share("elevation", *size, has=lambda n: n in have)
    raw = [dem.grid(_ring(have[n]) | dict(sea=have[n]["sea"]), x0, y0, x1, y1, step=r, voids=True) for n in s.names]
    out, nobody = dem.join(raw, s.own[::-1], r)
    whole = dem.neighbour(out)
    sea = dem.coast(whole, nobody, r)
    whole[sea] = 0
    nobody &= ~sea
    missing = np.isin(all_.own[::-1], [i for i, n in enumerate(all_.names) if n not in have]) & nobody
    if missing.mean() > NO_RING:
        raise SystemExit(f"HORIZON: {missing.mean() * 100:.0f} % of the ring is in the area of {', '.join(n for n in all_.names if n not in have)}, "
                         f"that has no ring DEM (horizon in its fields); with one: {', '.join(have)}. A smaller HORIZON km, or no HORIZON")
    if nobody.any():
        print(f"  {nobody.sum()} pixels without data: filled with the neighbour")
    _save_dem(whole, r, " + ".join(dem.label_of(_ring(have[n]), x0, y0, x1, y1) for n in s.names), sources=names)


def fetch_dem():
    import sources_union
    if sources_union.is_auto("elevation"):
        return _fetch_dem_auto()
    _fetch_dem_one(getattr(M.C, "DEM_SOURCE", "ign"))


def _fetch_dem_one(name, **more):
    """The ring with the coarse model of one source."""
    if DEM_NPY.exists() and json.loads(DEM_META.read_text(encoding="utf-8")).get("sources") == more.get("sources"):
        print(f"{DEM_NPY.name}: already there"); return
    from providers import dem
    src = countries.source("elevation", name)
    if not src["horizon"]:
        have = [n for n, s in countries.sources("elevation").items() if s["horizon"]]
        raise SystemExit(f"HORIZON: the elevation source of this map ({name if isinstance(name, str) else src['label']}) has no "
                         f"ring DEM (horizon in its fields); with one: {', '.join(have)}")
    src = _ring(src)
    r = src["res"]
    x0, y0, x1, y1 = _box()
    out = dem.grid(src, x0, y0, x1, y1, step=r)
    if np.isnan(out).any():                                # no data (outside the country, sea): the neighbour
        nobody = np.isnan(out)
        print(f"  {nobody.sum()} pixels without data: filled with the neighbour")
        out = dem.neighbour(out)
        if src["type"] in dem.worlddem.TYPES:              # these have the whole world: it is the sea
            out[dem.open_sea(nobody)] = 0
    _save_dem(out, r, dem.label_of(src, x0, y0, x1, y1), **more)


def fetch_ortho():
    from providers import ortho
    from concurrent.futures import ThreadPoolExecutor
    ortho.prepare(match=False)
    PNOA.mkdir(parents=True, exist_ok=True)
    n = PX * CHUNK

    def whole_or_parts(url, x0, y0, n, size):
        data = get(url.format(x0=x0, y0=y0, x1=x0 + size, y1=y0 + size, n=n), fatal=False)
        if data is None:                  # the IGN WMS gives 502 with big pieces: in 2×2 parts that are joined
            from PIL import Image
            h = size // 2; m = n // 2
            img = Image.new("RGB", (2 * m, 2 * m))
            for j in range(2):
                for i in range(2):
                    sx, sy = x0 + i * h, y0 + j * h
                    part = get(url.format(x0=sx, y0=sy, x1=sx + h, y1=sy + h, n=m), tries=10)
                    img.paste(Image.open(io.BytesIO(part)).convert("RGB"), (i * m, (1 - j) * m))   # row 0 = north
            b = io.BytesIO()
            (img if 2 * m == n else img.resize((n, n), Image.LANCZOS)).save(b, "JPEG", quality=90)
            data = b.getvalue()
        return data

    def one(c):
        bx0, by0, _ = c
        f = PNOA / f"hz_{bx0}_{by0}.jpg"
        if f.exists() and f.stat().st_size > 2000 and ortho.fresh(f):
            return "present"
        x0, y0 = WIN["x0"] + bx0 * 1000, WIN["y0"] + by0 * 1000
        if ortho.AUTO:
            from providers import ortho_union
            data = ortho_union.square(x0, y0, n, CHUNK * 1000, whole_or_parts, ring=True)
        else:
            data = ortho.picture(ortho._OL[0], x0, y0, n, CHUNK * 1000, whole_or_parts)
        tmp = f.with_suffix(".part"); tmp.write_bytes(data); tmp.replace(f)
        return "new"
    res = {}
    cs = chunks()
    with ThreadPoolExecutor(4) as ex:
        for i, r in enumerate(ex.map(one, cs)):
            res[r] = res.get(r, 0) + 1
            if i % 20 == 0:
                print(f"  ring orthophoto {i + 1}/{len(cs)} {res}", flush=True)
    print(f"ring orthophoto: {len(cs)} pieces of {CHUNK} km at {PX} px/km {res}")


# ------------------------------------------------------------------------------ meshes (build_track)
def meshes(L):
    """Meshes of the ring: [(name, KN5 pos, uv of the piece, tris, (bx0, by0) of the piece)]. L = local -> KN5 (X, Z).
    One mesh per 1 km block outside the normal terrain (AC discards meshes of more than ~800 m radius; if the height
    range of the block exceeds that, 4 of 500 m), with the UV of its 4 km piece (one material per piece) and a
    vertical skirt on the sides that face the normal terrain (it covers the crack between the two DEMs)."""
    import math
    from meshutil import orient_up, strip_tris
    sample = sampler()

    def grid(bx0, by0, bx, by, xa, ya, s):
        n = int(round(s / RES)) + 1
        g = np.linspace(0, s, n)
        X, Y = np.meshgrid(xa + g, ya + g)
        H = sample(X, Y) - 1.0              # a bit below: at the seam the normal terrain rules
        Xk, Zk = L(X.ravel(), Y.ravel())
        pos = np.column_stack([Xk, H.ravel(), Zk])
        uv = np.column_stack([(X.ravel() - bx0 * 1000) / (CHUNK * 1000),
                              ((by0 + CHUNK) * 1000 - Y.ravel()) / (CHUNK * 1000)])
        tris = orient_up(pos, strip_tris(n, n))
        fl = lambda v: math.floor(v / 1000)
        sides = [((bx, fl(ya - 0.5)), np.arange(n)), ((fl(xa + s + 0.5), by), np.arange(n) * n + n - 1),
                 ((bx, fl(ya + s + 0.5)), (n - 1) * n + np.arange(n)), ((fl(xa - 0.5), by), np.arange(n) * n)]
        P, U, T = [pos], [uv], [tris]
        cnt = len(pos)
        for nb, e in sides:
            if not inner(*nb):
                continue
            top = pos[e]; bot = top.copy(); bot[:, 1] -= 40.0
            m = len(e); t = []
            for i in range(m - 1):
                a, b, c, d = cnt + i, cnt + i + 1, cnt + m + i, cnt + m + i + 1
                t += [[a, b, c], [b, d, c], [a, c, b], [b, c, d]]      # two faces
            P.append(np.vstack([top, bot])); U.append(np.vstack([uv[e], uv[e]])); T.append(np.array(t))
            cnt += 2 * m
        pos = np.vstack(P)
        return pos, np.clip(np.vstack(U), 0, 1), np.vstack(T)

    def radius(pos):
        c = (pos.min(0) + pos.max(0)) / 2
        return np.sqrt(((pos - c) ** 2).sum(1)).max()

    out = []
    for bx0, by0, blks in chunks():
        for bx, by in blks:
            m = grid(bx0, by0, bx, by, bx * 1000.0, by * 1000.0, 1000.0)
            if radius(m[0]) < 780:
                out.append((f"HORIZON_{bx}_{by}", *m, (bx0, by0)))
                continue
            for j in range(2):
                for i in range(2):
                    m = grid(bx0, by0, bx, by, bx * 1000.0 + i * 500, by * 1000.0 + j * 500, 500.0)
                    out.append((f"HORIZON_{bx}_{by}_{i}{j}", *m, (bx0, by0)))
    return out


def main():
    if not ON:
        raise SystemExit("this map has no HORIZON in the config")
    cs = chunks()
    area = sum(len(b) for _, _, b in cs)
    print(f"ring of {KM} km: {len(cs)} pieces of {CHUNK} km, {area} km², relief at {RES:.0f} m, photo at {PX} px/km")
    fetch_dem()
    fetch_ortho()


if __name__ == "__main__":
    main()
