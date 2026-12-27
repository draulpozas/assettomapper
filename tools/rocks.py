"""Where the ground is bare rock: one mask per map, shared by the textures, the terrain, the loose rocks and the trees.

Two detectors, because neither is enough alone:
  - the slope of the DEM as downloaded (not smoothed): cliffs and gorges. Very steep ground is always rock; from
    FACE_DEG up it is rock unless the photo shows trees on it. It also works in the shadows of the photo.
  - the photo: light ground that is not green, for rocky landscapes that are not steep (Cap de Creus: 0.5 % of the
    ground over 40 degrees, and a third of it rock). Only on uneven and sloping ground, and never on fields: a ploughed
    or harvested field has the same colour.
OpenStreetMap adds its polygons (natural=bare_rock, scree) and lines (natural=cliff), where somebody has drawn them, and
takes out fields, towns, water, roads, tracks, buildings, car parks and viewpoints. What the build puts on the ground
(flat areas of the viewpoints, houses, bridges, tunnels) is kept clear again with its real outline: KeepOut.

Used by terrain_tex.py (large rock grain on the rocky ground), slopes.py (natural walls with their own texture, seen from
the side, in the colour of the lit rock around; rock instead of a masonry wall next to the road) and build_track.py;
relief.py (rugged hillsides) and stones.py (loose rocks) too.
Config: ROCKS = dict(ground=True, faces=True, relief=True, stones=1.0, kind=None); stones = how many loose rocks; kind = "limestone" (None: this one), "schist" or "granite": the
shape of the cracks. ROCKS = None: everything as before.

Usage:  .venv\\Scripts\\python.exe tools\\rocks.py [--map <id>] [--out <folder>]
Output: maps/<id>/build/rock.npz    rock, face (uint8, 0-255; row 0 = south), res (m), x0, y0 (local, SW corner),
                                    stone (chance of loose rocks),
                                    tint (colour of the lit rock around, RGB, TINT_RES m per cell)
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

_C = getattr(M.C, "ROCKS", {})
ON = _C is not None
_C = _C or {}
GROUND, FACES = ON and bool(_C.get("ground", True)), ON and bool(_C.get("faces", True))
KIND = _C.get("kind") or "limestone"
RELIEF, STONES = ON and bool(_C.get("relief", True)), float(_C.get("stones", 1.0) or 0) if ON else 0.0
GRAIN_M = 24.0                   # m per repetition of the rock texture
TINT_RES = 25.0                  # m per cell of the colour of the rock
FACE_LIGHT = 0.95                # brightness of the walls against the rock of the photo
NTINT = 6                        # colours of wall per map (one texture each)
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
STONE_FOOT, STONE_SCRUB, STONE_DEG = 6.0, 20.0, (34.0, 42.0)      # m, m, degrees: where there are loose rocks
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
    sample.dem = lambda x, y: sample(h, np.asarray(x, float), np.asarray(y, float))     # heights, for the tunnels
    return slope, wide, rough, sample


def osm_shapes():
    """OSM shapes in local coordinates: (rock rings, cliff lines, rings that are not rock, ways [(points, half-width)],
    holes of the rock areas)."""
    rock, cliff, no, ways, holes = [], [], [], [], []
    tr = M.to_utm()

    def loc(pts):
        x, y = tr.transform([p[0] for p in pts], [p[1] for p in pts])
        return np.column_stack([np.asarray(x) - M.WIN["x0"], np.asarray(y) - M.WIN["y0"]])

    for f in (M.OSM, M.OSM_BUILDINGS, M.DATA / "osm" / "viewpoints.json", M.OSM_FUEL):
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
                flat = t.get("tourism") == "viewpoint" or t.get("amenity") in ("parking", "fuel") or t.get("highway") == "rest_area"
                if not (is_rock or flat or "building" in t or any(t.get(k) in v for k, v in NOT_ROCK.items())):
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


def road_edges(dem=None):
    """KD-tree of the modelled roads and half-width of each point. With the DEM (local coordinates), without the tunnels
    with a hill above (structures.surface_mask, as terrain_tex does): the mountain over them keeps its rock, and no strip
    of the width of the road is left without it along the tunnel."""
    pts, hws = [], []
    net = M.network()
    surf = None
    if dem is not None:
        import structures
        surf = structures.surface_mask(dem, portal=2)       # the rock reaches the headwall of the portal
    for k, s in enumerate(net["strokes"]):
        p = np.array(s["pts"])[:, :2]
        hw = widthmap.halfwidths(s["ref"], p, net["sections"][s["cls"]]["hw"])
        if surf is not None:
            p, hw = p[surf[k]], hw[surf[k]]
        pts.append(p)
        hws.append(hw)
    return cKDTree(np.vstack(pts)), np.concatenate(hws)


# ------------------------------------------------------------------------------ mask
class Builder:
    def __init__(self):
        self.slope, self.wide, self.rough, self.sample = relief()
        rock, cliff, no, ways, holes = osm_shapes()
        self.rock, self.cliff, self.no, self.ways, self.holes = (Index(v) for v in (rock, cliff, no, ways, holes))
        self.counts = dict(rock=len(rock), cliff=len(cliff))
        self.tree, self.hw = road_edges(self.sample.dem)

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
        # loose rocks: on the rock, at the foot of the walls, and a few in the scrub around; not where they would fall
        foot = 2 * gaussian_filter(face, STONE_FOOT / RES)
        scrub = 0.35 * gaussian_filter(np.maximum(ground, area), STONE_SCRUB / RES) * (rough > ROUGH_M[0])
        stone = np.clip(np.maximum.reduce([ground, foot, scrub]), 0, 1) * free * (1 - ramp(deg, STONE_DEG))
        k = int(TINT_RES / RES)                          # colour of the clear rock: not in the shade, not the weathered one
        w = (bare * np.maximum(gate, face) * free + 1e-6)[..., None]
        cells = lambda a: a.reshape(N // k, k, N // k, k, -1).sum((1, 3))
        return np.maximum(ground * (edge > ROAD_GAP), face), face, rgb, cells(rgb * w), cells(w), stone


def build(log=print):
    """dict(rock, face, res, x0, y0) of the whole window, and the plan (RGB, 5 m per pixel, north up)."""
    b = Builder()
    nx, ny = int(-(-M.WIN["w"] // 1000)), int(-(-M.WIN["h"] // 1000))
    rock, face, stone = (np.zeros((ny * N, nx * N), np.uint8) for _ in range(3))
    nt = int(1000 / TINT_RES)
    tc, tw = np.zeros((ny * nt, nx * nt, 3)), np.zeros((ny * nt, nx * nt, 1))
    plan = np.zeros((ny * N // 2, nx * N // 2, 3), np.uint8)

    def work(k):
        bx, by = k
        out = b.block(bx, by)
        if out is None:
            return
        r, f, rgb, c_, w_, s_ = out
        tc[by * nt:(by + 1) * nt, bx * nt:(bx + 1) * nt] = c_
        tw[by * nt:(by + 1) * nt, bx * nt:(bx + 1) * nt] = w_
        sl = np.s_[by * N:(by + 1) * N, bx * N:(bx + 1) * N]
        rock[sl], face[sl] = (r * 255).astype(np.uint8), (f * 255).astype(np.uint8)
        stone[sl] = (s_ * 255).astype(np.uint8)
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
    return dict(rock=rock, face=face, stone=stone, res=RES, x0=0.0, y0=0.0, tint=spread_tint(tc, tw)), pl


def spread_tint(tc, tw):
    """Mean colour of the lit rock around each cell: the nearest with enough of it, then farther and farther."""
    mean = tc.sum((0, 1)) / max(tw.sum(), 1e-6) if tw.sum() > 5 else np.array([0.55, 0.53, 0.50])
    out = np.broadcast_to(mean, tc.shape).copy()
    for sg in (16, 6, 2):                                # cells: from the widest to the narrowest, where there is enough
        w = gaussian_filter(tw, (sg, sg, 0))
        c = gaussian_filter(tc, (sg, sg, 0)) / np.maximum(w, 1e-9)
        a = np.clip(w / 4.0, 0, 1)
        out = out * (1 - a) + c * a
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


# ------------------------------------------------------------------------------ use by the build
class Mask:
    """The saved mask, to read at local coordinates (0 outside the window)."""

    def __init__(self, data):
        self.rock, self.face, self.stone, self.tint = data["rock"], data["face"], data["stone"], data["tint"]

    def _at(self, a, x, y, res):
        i, j = np.floor(np.asarray(y) / res).astype(int), np.floor(np.asarray(x) / res).astype(int)
        ok = (i >= 0) & (j >= 0) & (i < a.shape[0]) & (j < a.shape[1])
        v = a[np.clip(i, 0, a.shape[0] - 1), np.clip(j, 0, a.shape[1] - 1)]
        return v, ok

    def rock_at(self, x, y):
        v, ok = self._at(self.rock, x, y, RES)
        return np.where(ok, v / 255.0, 0.0)

    def face_at(self, x, y):
        v, ok = self._at(self.face, x, y, RES)
        return np.where(ok, v / 255.0, 0.0)

    def stone_at(self, x, y):
        v, ok = self._at(self.stone, x, y, RES)
        return np.where(ok, v / 255.0, 0.0)

    def tint_at(self, x, y):
        return self._at(self.tint, x, y, TINT_RES)[0] / 255.0

    def inside(self, x, y):
        return self._at(self.rock, x, y, RES)[1]


_MASK = None


def load(log=print, fresh=False):
    """The mask of the map (build/rock.npz), made if it is missing or fresh=True; None with ROCKS = None."""
    global _MASK
    if not ON:
        return None
    if _MASK is None or fresh:
        f = M.BUILD / "rock.npz"
        if fresh or not f.exists():
            data, plan = build(log)
            save(data, plan, f, M.OUT / "rock.png")
        else:
            with np.load(f) as z:
                data = {k: z[k] for k in z.files}
        _MASK = Mask(data)
    return _MASK


def save(data, plan, npz, png):
    for f in (npz, png):
        f.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(npz, **data)
    plan.save(png)


class KeepOut:
    """Where the build has put something on the ground: no natural wall, whatever colour or slope it has there."""
    PAD, HOUSE, DECK = 5.0, 2.5, 8.0      # m around the flat areas, the houses, and bridges and tunnels
    PORTAL, PORTAL_PAD = 4.0, 2.0         # m of a tunnel from each mouth (its portal), and around it; the rest is mountain

    def __init__(self, strokes=(), pads=(), houses=None):
        self.pads, self.houses = [p["path"] for p in pads], houses
        busy = [self.busy(st) for st in strokes]
        # reach of each point: the half-width and DECK on a bridge, PORTAL_PAD at the mouth of a tunnel (the portal is a wall
        # on the hillside; 8 m there left the whole face over it without rock on a steep slope)
        pts = [(st.xy[b], st.hwv[b] + np.where(np.asarray(st.free)[b] == 2, self.PORTAL_PAD, self.DECK))
               for st, b in zip(strokes, busy) if b.any()]
        self.deck = cKDTree(np.vstack([p for p, _ in pts])) if pts else None
        self.deck_hw = np.concatenate([h for _, h in pts]) if pts else None

    @classmethod
    def busy(cls, st):
        """Rows of a road with a structure on the ground: every row of a bridge, and of a tunnel only the PORTAL m from each
        mouth. Over a bored tunnel the hillside is the mountain's own, and it keeps its rock (without this, a strip of the
        width of the road plus DECK on each side had no natural wall over the whole tunnel, and the photo showed stretched)."""
        free = np.asarray(st.free)
        out = free == 1
        tun = np.flatnonzero(free == 2)
        if len(tun):
            s = np.asarray(st.s, float)
            for run in np.split(tun, np.flatnonzero(np.diff(tun) > 1) + 1):
                a, b = s[run[0]], s[run[-1]]
                out[run] = (s[run] - a < cls.PORTAL) | (b - s[run] < cls.PORTAL)
        return out

    def __call__(self, x, y):
        P = np.column_stack([np.ravel(x), np.ravel(y)])
        out = self.houses(P[:, 0], P[:, 1]).copy() if self.houses is not None else np.zeros(len(P), bool)
        for p in self.pads:
            lo, hi = p.vertices.min(0) - self.PAD, p.vertices.max(0) + self.PAD
            k = np.flatnonzero(((P > lo) & (P < hi)).all(1))
            if len(k):                                   # it widens by radius / 2; the sign depends on the outline
                out[k] |= p.contains_points(P[k], radius=2 * self.PAD) | p.contains_points(P[k], radius=-2 * self.PAD)
        if self.deck is not None:
            d, j = self.deck.query(P, distance_upper_bound=40.0)
            out |= np.isfinite(d) & (d < self.deck_hw[np.minimum(j, len(self.deck_hw) - 1)])
        return out.reshape(np.shape(x))


# ------------------------------------------------------------------------------ texture
def _noise(n, beta, seed, aspect=1.0, angle=0.0):
    """Periodic noise n x n (mean 0, deviation 1) with spectrum 1/f^beta, stretched `aspect` times along `angle`."""
    rng = np.random.default_rng(seed)
    from scipy import fft
    FX, FY = np.meshgrid(fft.rfftfreq(n) * n, fft.fftfreq(n) * n)
    a = np.radians(angle)
    u, v = FX * np.cos(a) + FY * np.sin(a), -FX * np.sin(a) + FY * np.cos(a)
    k = np.hypot(u * aspect, v)
    k[0, 0] = 1
    amp = k ** (-beta / 2)
    amp[0, 0] = 0
    z = fft.irfft2(fft.rfft2(rng.normal(size=(n, n)), workers=4) * amp, s=(n, n), workers=4)
    return (z - z.mean()) / z.std()


def _blocks(n, count, seed, warp, aspect=(1, 1)):
    """Periodic broken blocks: (height of the tilted face of each block, distance to its cracks in 0-1 of the size,
    light on its face -1..1)."""
    rng = np.random.default_rng(seed)
    ax, ay = aspect
    P = rng.random((count, 2)) * [ax, ay]
    g = (np.arange(n) + 0.5) / n
    X, Y = np.meshgrid(g, g)
    Q = np.column_stack([((X + warp[0]) % 1).ravel() * ax, ((Y + warp[1]) % 1).ravel() * ay])
    d, j = cKDTree(P, boxsize=[ax, ay]).query(Q, k=2, workers=4)
    size = np.sqrt(ax * ay / count)
    off = Q - P[j[:, 0]]
    off -= np.round(off / [ax, ay]) * [ax, ay]
    tilts = rng.normal(0, 1, (count, 2))
    tilt, lit = tilts[j[:, 0]], np.tanh(tilts @ [0.4, 0.9])[j[:, 0]]
    h = rng.normal(0, 0.5, count)[j[:, 0]] + (off * tilt).sum(1) / size
    return h.reshape(n, n), ((d[:, 1] - d[:, 0]) / size).reshape(n, n), lit.reshape(n, n)


KINDS = dict(limestone=dict(aspect=(1, 1.4), angle=10, grain=1.5, sharp=1.0, blocks=(26, 240, 1700)),
             schist=dict(aspect=(1, 3.2), angle=24, grain=5.0, sharp=1.2, blocks=(32, 320, 2000)),
             granite=dict(aspect=(1, 1), angle=0, grain=1.0, sharp=0.55, blocks=(22, 120, 480)))


def saved_texture(fresh=False):
    """texture() of this map, kept in build/ (it takes some seconds): made by terrain_tex.py, used again by the build."""
    f = M.BUILD / f"rock_{KIND}.npz"
    if not fresh and f.exists():
        with np.load(f) as z:
            return z["grain"].astype(np.float32), z["normals"]
    a, nrm = texture()
    f.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(f, grain=a.astype(np.float16), normals=nrm)
    return a, nrm


def texture(kind=None, n=2048):
    """Broken rock of GRAIN_M x GRAIN_M m without seams: (brightness n x n with mean 1, normal map n x n x 3 uint8)."""
    k = KINDS[kind or KIND]
    w = [0.012 * _noise(n, 3.0, s) + 0.0016 * _noise(n, 1.8, s + 20) for s in (1, 2)]
    h = np.zeros((n, n))
    crack, face = np.ones((n, n)), np.zeros((n, n))
    for i, (c, amp) in enumerate(zip(k["blocks"], (1.0, 0.42, 0.16))):
        b, e, lit = _blocks(n, c, 10 + i, [v / (i + 1) for v in w], k["aspect"])
        h += amp * b * k["sharp"]
        face += (0.17, 0.14, 0.08)[i] * lit * k["sharp"]
        open_ = smoothstep(0.45 + 0.55 * _noise(n, 2.6, 30 + i))      # cracks that open and close
        crack *= 1 - (0.6, 0.5, 0.35)[i] * open_ * np.exp(-(e / (0.028, 0.045, 0.07)[i]) ** 2)
    h += 0.22 * _noise(n, 2.4, 5, k["grain"], k["angle"])
    h = gaussian_filter(h, 0.8, mode="wrap")
    gy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) / 2
    gx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) / 2
    s = n / GRAIN_M / 85.0 * 9.0                        # 85 px per metre
    # light from above and the left, hollows darker, stains
    light = (1 + gaussian_filter(face, 1.0, mode="wrap")) * (1 + 0.30 * np.tanh(s * (gy * 0.9 + gx * 0.4)))
    low = h - gaussian_filter(h, n / 80, mode="wrap")
    a = light * crack * (1 + 0.10 * np.tanh(low * 1.5)) * (1 + 0.07 * _noise(n, 2.2, 8)) * (1 + 0.05 * _noise(n, 0.8, 9))
    a = np.clip(a / a.mean(), 0.2, 1.7)
    nrm = np.dstack([-gx * s, -gy * s, np.ones_like(h)])
    nrm /= np.linalg.norm(nrm, axis=2, keepdims=True)
    return a / a.mean(), ((nrm * 0.5 + 0.5) * 255).round().astype(np.uint8)


def tints(colours, seed=4):
    """(NTINT colours at most, index of each one) that sum up the colours (n x 3) of the walls: k-means."""
    from scipy.cluster.vq import kmeans2
    k = min(NTINT, len(np.unique(colours, axis=0)), 1 + int(np.ptp(colours, axis=0).max() / 0.04))    # none almost the same
    cen, lab = kmeans2(colours.astype(float), k, seed=seed, minit="++")
    return cen, lab


def main():
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else None
    npz, png = (out / "rock.npz", out / "rock.png") if out else (M.BUILD / "rock.npz", M.OUT / "rock.png")
    save(*build(), npz, png)
    print(f"-> {npz}\n-> {png}")


if __name__ == "__main__":
    main()
