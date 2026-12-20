"""Where the ground is bare rock: one mask per map, shared by the textures, the terrain, the loose rocks and the trees.

Two detectors, because neither is enough alone:
  - the slope of the DEM as downloaded (not smoothed): cliffs and gorges. Very steep ground is always rock; from
    FACE_DEG up it is rock unless the photo shows trees on it. It also works in the shadows of the photo.
  - the photo: light ground that is not green, for rocky landscapes that are not steep (Cap de Creus: 0.5 % of the
    ground over 40 degrees, and a third of it rock). Only on uneven and sloping ground, and never on fields: a ploughed
    or harvested field has the same colour.
OpenStreetMap adds its polygons (natural=bare_rock, scree) and lines (natural=cliff), where somebody has drawn them, and
takes out fields, towns, water, roads, tracks and buildings.

Usage:  .venv\\Scripts\\python.exe tools\\rocks.py [--map <id>] [--out <folder>]
Output: maps/<id>/build/rock.npz    rock, face (uint8, 0-255; row 0 = south), res (m), x0, y0 (local, SW corner)
        maps/<id>/out/rock.png      plan: the photo with the rock in red (walls) and orange (rocky ground)
--out writes both files there instead, to look at a map without touching its folder.
"""
from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter, map_coordinates, uniform_filter
from scipy.spatial import cKDTree

import mapcfg as M
import osm_areas
import widthmap

RES = 2.5                        # m per cell of the mask
N = int(1000 / RES)              # cells per 1 km block
FACE_DEG = (36.0, 46.0)          # degrees: from 0 to all rock, where there are no trees on it
CLIFF_DEG = (50.0, 58.0)         # the same, whatever the photo shows
# the photo only counts on sloping (degrees, mean of ROUGH_R m) and uneven ground (m, deviation of the DEM from its
# smoothed self). Measured medians: fields of La Rioja 5 degrees and 0.4 m, rock of Cap de Creus 17 and 1.2, of the Alps 27
# and 1.1. Where the light ground is mixed with scrub (share of other ground in MOSAIC_R m: fields 0.05, Cap de Creus 0.7)
# gentler ground is enough, and over STEEP_DEG no field is possible: smooth scree.
ROUGH_DEG, ROUGH_M = (7.0, 13.0), (0.6, 1.1)
MIXED_DEG, MIXED_M = (5.0, 10.0), (0.4, 0.8)
MOSAIC, MOSAIC_R = (0.3, 0.5), 30.0
STEEP_DEG = (17.0, 24.0)
ROUGH_R = 20.0
AROUND, AROUND_R = (0.06, 0.22), 15.0   # share of clear rock around (gaussian of AROUND_R m) that makes the dull ground rock
AROUND_MAX = 0.8
ROAD_GAP = 1.0                   # m of the asphalt edge where nothing is rock
ROAD_PHOTO = 3.0                 # m of the asphalt edge where the photo does not count (light verges)
CLIFF_HALF = 7.5                 # m to each side of a cliff line of OSM
# light paved or dirt ways that the photo takes for rock: half-width (m)
WAYS = dict(track=2.5, service=3.0, residential=4.0, unclassified=4.0, living_street=4.0, tertiary=5.0, secondary=5.5,
            primary=6.0, trunk=8.0, motorway=12.0)
NOT_ROCK = {"landuse": ("farmland", "vineyard", "orchard", "meadow", "residential"), "natural": ("water",)}


def smoothstep(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def ramp(x, lo_hi):
    return smoothstep((x - lo_hi[0]) / (lo_hi[1] - lo_hi[0]))


def photo_rock(rgb):
    """(light bare ground 0-1, green 0-1, dull ground 0-1) of an RGB photo (0-1). Dull: darker or browner than clear rock, but
    not green: weathered rock with lichen and low scrub. It only counts near clear rock."""
    r, g = rgb[..., 0], rgb[..., 1]
    mx, mn = rgb.max(-1), rgb.min(-1)
    s = (mx - mn) / (mx + 1e-6)
    green = smoothstep((g - r + 0.005) / 0.035) * smoothstep((s - 0.08) / 0.1)
    # beige schist has a saturation of about 0.2 and limestone less; dry grass and ploughed earth, 0.3 or more
    bare = smoothstep((mx - 0.45) / 0.2) * smoothstep((0.32 - s) / 0.12) * (1 - green)
    dull = smoothstep((mx - 0.24) / 0.14) * smoothstep((0.42 - s) / 0.12) * (1 - green)
    return bare, np.maximum(green, smoothstep((0.36 - mx) / 0.12) * smoothstep((g - r + 0.03) / 0.04)), dull


# ------------------------------------------------------------------------------ data of the map
def relief():
    """(slope in degrees, roughness in m) of the DEM as downloaded, and its sampler to local coordinates."""
    meta = json.loads(M.DEM_META.read_text(encoding="utf-8"))
    h = np.load(M.DEM_NPY).astype(np.float32)
    gy, gx = np.gradient(h, meta["res"])
    slope = np.degrees(np.arctan(np.hypot(gx, gy))).astype(np.float32)
    dev = h - gaussian_filter(h, 2.5)
    rough = np.sqrt(gaussian_filter(dev * dev, 3.0))
    wide = gaussian_filter(slope, ROUGH_R / meta["res"])

    def sample(a, x, y):
        return map_coordinates(a, [(y + M.WIN["y0"] - meta["y0"]) / meta["res"],
                                   (x + M.WIN["x0"] - meta["x0"]) / meta["res"]], order=1, mode="nearest")
    return slope, wide, rough, sample


def osm_shapes():
    """OSM shapes in local coordinates: (rock rings, cliff lines, rings that are not rock, ways [(points, half-width)],
    holes of the rock areas)."""
    rock, cliff, no, ways, holes = [], [], [], [], []
    tr = M.to_utm()

    def loc(pts):
        x, y = tr.transform([p[0] for p in pts], [p[1] for p in pts])
        return np.column_stack([np.asarray(x) - M.WIN["x0"], np.asarray(y) - M.WIN["y0"]])

    for f in (M.OSM, M.OSM_BUILDINGS):
        if not f.exists():
            continue
        for e in json.loads(f.read_text(encoding="utf-8"))["elements"]:
            t = e.get("tags") or {}
            if e.get("type") not in ("way", "relation") or not ("geometry" in e or "members" in e):
                continue
            nat = t.get("natural")
            if nat == "cliff" and "geometry" in e:
                cliff.append(loc(osm_areas.rings(e)[0][0]))
            elif t.get("highway") in WAYS and "geometry" in e and t.get("tunnel") != "yes":
                ways.append((loc(osm_areas.rings(e)[0][0]), WAYS[t["highway"]]))
            else:
                is_rock = nat in ("bare_rock", "scree")
                if not (is_rock or "building" in t or any(t.get(k) in v for k, v in NOT_ROCK.items())):
                    continue
                out, inn = osm_areas.rings(e)
                (rock if is_rock else no).extend(loc(r) for r in out if len(r) > 3)
                if is_rock:
                    holes.extend(loc(r) for r in inn if len(r) > 3)
    return rock, cliff, no, ways, holes


class Index:
    """Shapes by the 1 km blocks that they touch."""

    def __init__(self, shapes, margin=15.0):
        self.by = {}
        for s in shapes:
            p = s[0] if isinstance(s, tuple) else s
            a, b = np.floor((p.min(0) - margin) / 1000).astype(int), np.floor((p.max(0) + margin) / 1000).astype(int)
            for bx in range(a[0], b[0] + 1):
                for by in range(a[1], b[1] + 1):
                    self.by.setdefault((bx, by), []).append(s)

    def draw(self, bx, by, line=None):
        """Bool mask of the block (row 0 = south): polygons, or lines of half-width `line` (None: each its own)."""
        lst = self.by.get((bx, by))
        if not lst:
            return np.zeros((N, N), bool)
        im = Image.new("L", (N, N))
        dr = ImageDraw.Draw(im)
        for s in lst:
            p, hw = s if isinstance(s, tuple) else (s, line)
            q = [tuple(v) for v in (p - [bx * 1000, by * 1000]) / RES - 0.5]
            if hw:
                dr.line(q, fill=1, width=max(1, int(round(2 * hw / RES))), joint="curve")
            else:
                dr.polygon(q, fill=1)
        return np.asarray(im) > 0


def road_edges():
    """KD-tree of the modelled roads and half-width of each point."""
    pts, hws = [], []
    net = M.network()
    for s in net["strokes"]:
        p = np.array(s["pts"])[:, :2]
        pts.append(p)
        hws.append(widthmap.halfwidths(s["ref"], p, net["sections"][s["cls"]]["hw"]))
    return cKDTree(np.vstack(pts)), np.concatenate(hws)


# ------------------------------------------------------------------------------ mask
class Builder:
    def __init__(self):
        self.slope, self.wide, self.rough, self.sample = relief()
        rock, cliff, no, ways, holes = osm_shapes()
        self.rock, self.cliff, self.no, self.ways, self.holes = (Index(v) for v in (rock, cliff, no, ways, holes))
        self.counts = dict(rock=len(rock), cliff=len(cliff))
        self.tree, self.hw = road_edges()

    def block(self, bx, by):
        """(rock, face, photo at RES m) of a 1 km block, row 0 = south; None without a photo."""
        f = M.PNOA / f"blk_{bx}_{by}.jpg"
        if not f.exists():
            return None
        im = Image.open(f)
        im.draft("RGB", (N, N))
        rgb = np.asarray(im.convert("RGB").resize((N, N), Image.BOX)).astype(np.float32)[::-1] / 255
        c = (np.arange(N) + 0.5) * RES
        X, Y = np.meshgrid(bx * 1000 + c, by * 1000 + c)
        bare, green, dull = photo_rock(rgb)
        bare, green = gaussian_filter(bare, 0.6), gaussian_filter(green, 1.0)
        deg = self.sample(self.slope, X, Y)
        face = np.maximum(ramp(deg, CLIFF_DEG), ramp(deg, FACE_DEG) * (1 - 0.8 * green))
        wide, rough = self.sample(self.wide, X, Y), self.sample(self.rough, X, Y)
        mosaic = ramp(uniform_filter((bare < 0.3).astype(np.float32), int(2 * MOSAIC_R / RES) + 1), MOSAIC)
        gate = np.maximum.reduce([ramp(wide, ROUGH_DEG) * ramp(rough, ROUGH_M), ramp(wide, STEEP_DEG),
                                  ramp(wide, MIXED_DEG) * ramp(rough, MIXED_M) * mosaic])
        no, ways = self.no.draw(bx, by), self.ways.draw(bx, by)
        d, j = self.tree.query(np.column_stack([X.ravel(), Y.ravel()]), distance_upper_bound=40.0)
        edge = np.where(np.isfinite(d), d - self.hw[np.minimum(j, len(self.hw) - 1)], 99.0).reshape(X.shape)
        free = ~(no | ways | (edge < ROAD_PHOTO))
        ground = bare * gate * free
        # rocky scrub: around clear rock the rest of the ground is rock too, with bushes on it (less under the green ones)
        near = ramp(gaussian_filter(ground, AROUND_R / RES), AROUND) * ramp(rough, ROUGH_M)
        ground = np.maximum(ground, near * np.maximum(dull, 0.35 * (1 - green)) * AROUND_MAX * free)
        area = self.rock.draw(bx, by) & ~self.holes.draw(bx, by)
        ground = np.maximum(ground, area * (1 - 0.7 * green))
        face = np.maximum(face, gaussian_filter(self.cliff.draw(bx, by, CLIFF_HALF).astype(np.float32), 0.8))
        face = face * ~(no | (ways & (deg < CLIFF_DEG[0]))) * (edge > ROAD_GAP)
        return np.maximum(ground * (edge > ROAD_GAP), face), face, rgb


def build(log=print):
    """dict(rock, face, res, x0, y0) of the whole window, and the plan (RGB, 5 m per pixel, north up)."""
    b = Builder()
    nx, ny = int(-(-M.WIN["w"] // 1000)), int(-(-M.WIN["h"] // 1000))
    rock, face = (np.zeros((ny * N, nx * N), np.uint8) for _ in range(2))
    plan = np.zeros((ny * N // 2, nx * N // 2, 3), np.uint8)

    def work(k):
        bx, by = k
        out = b.block(bx, by)
        if out is None:
            return
        r, f, rgb = out
        sl = np.s_[by * N:(by + 1) * N, bx * N:(bx + 1) * N]
        rock[sl], face[sl] = (r * 255).astype(np.uint8), (f * 255).astype(np.uint8)
        ground = np.clip(r - f, 0, 1)[..., None]
        img = rgb * (1 - 0.65 * r[..., None]) + 0.65 * (ground * [1.0, 0.6, 0.0] + (r[..., None] - ground) * [0.9, 0.0, 0.1])
        half = img.reshape(N // 2, 2, N // 2, 2, 3).mean((1, 3))
        plan[by * N // 2:(by + 1) * N // 2, bx * N // 2:(bx + 1) * N // 2] = (np.clip(half, 0, 1) * 255).astype(np.uint8)

    with ThreadPoolExecutor(min(6, os.cpu_count() or 2)) as ex:
        list(ex.map(work, [(bx, by) for by in range(ny) for bx in range(nx)]))
    # what matters is what is seen from the road
    c = (np.arange(0, 1000, 10.0) + 5)
    gx, gy = np.meshgrid((np.arange(nx)[:, None] * 1000 + c).ravel(), (np.arange(ny)[:, None] * 1000 + c).ravel())
    d = b.tree.query(np.column_stack([gx.ravel(), gy.ravel()]), distance_upper_bound=300.0)[0].reshape(gx.shape)
    near = np.isfinite(d)
    k = int(10 / RES)
    ha = near.sum() / 100.0
    share = {n: 100 * float((a[k // 2::k, k // 2::k][near] > 127).mean()) if near.any() else 0.0
             for n, a in (("rock", rock), ("face", face))}
    log(f"rock: {share['rock']:.1f} % of the {ha:.0f} ha at less than 300 m from a road ({share['face']:.1f} % walls); "
        f"OSM: {b.counts['rock']} rock areas, {b.counts['cliff']} cliffs")
    pl = Image.fromarray(plan[::-1])
    dr = ImageDraw.Draw(pl)
    for s in M.network()["strokes"]:
        dr.line([(p[0] / (2 * RES), plan.shape[0] - p[1] / (2 * RES)) for p in s["pts"]], fill=(255, 255, 0), width=1)
    return dict(rock=rock, face=face, res=RES, x0=0.0, y0=0.0), pl


def main():
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else None
    npz, png = (out / "rock.npz", out / "rock.png") if out else (M.BUILD / "rock.npz", M.OUT / "rock.png")
    for f in (npz, png):
        f.parent.mkdir(parents=True, exist_ok=True)
    data, plan = build()
    np.savez_compressed(npz, **data)
    plan.save(png)
    print(f"-> {npz}\n-> {png}")


if __name__ == "__main__":
    main()
