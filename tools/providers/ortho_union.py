"""ORTHO = "auto": the photo of each country on its side of the border (tools/sources_union.py says which source serves each
place). ortho.py calls it; the interface for the rest of the tools is that of ortho.py.

In each block:
  - the sources that it touches are asked for and blended over ~15 m on each side of the border;
  - where one is blank on its own side (exactly white or black: that is how the services say "nothing here"), the photo of the
    neighbour comes in if it has one;
  - where nobody has one, the colour of the surroundings, and a note in the JPEG (EMPTY) for the warning of coverage.py.
A block with one source and nothing to mend is kept as the service gives it, and so are all with only one source in the map.

The colour of the other photos is brought to that of the reference (the source with the most km of road) with a curve per
channel, measured where both have a photo (match()). In doubt it is left alone: a different tone is what two flights look like,
a colour cast is a fault.

data/pnoa/sources.json: which sources the blocks on disk were made with, their curves, and since when: older blocks are asked for again.
"""
from __future__ import annotations

import io
import json
import threading
import time

import numpy as np

import countries
import mapcfg as M
import sources_union
from providers import ortho

FILE = M.PNOA / "sources.json"
STEP = 5.0                      # m: grid that says whose each place is
BLEND = 15.0                    # m: sigma of the blending at the border
SQUARE = 24.0                   # m: a blank square of this size is a hole (roofs, snow and quarries never fill one with 255)
SMALL = 5000.0                  # m²: a hole smaller than this inside a block is left as it is
CELL = 25                       # m: cells of the note of what nobody has
EMPTY = b"no photo: "           # start of the JPEG comment, followed by the cells as hexadecimal bits, from the north-west


# ------------------------------------------------------------------------------ whose each place is
class Land:
    """The share of an area, with the weights of each source in any square of it."""

    def __init__(self, x0, y0, x1, y1, step):
        pad = 40 * step                                          # so that the blending of the outermost squares has its neighbours
        self.x0, self.y0, self.step = x0 - pad, y0 - pad, step
        self.share = sources_union.share("orthophoto", self.x0, self.y0, step, int((x1 - x0 + 2 * pad) / step), int((y1 - y0 + 2 * pad) / step))
        self.names, self.own = self.share

    def crop(self, x, y, size, pad=0):
        c, r, k = int(round((x - self.x0) / self.step)), int(round((y - self.y0) / self.step)), int(round(size / self.step))
        return self.own[max(r - pad, 0):r + k + pad, max(c - pad, 0):c + k + pad]

    def weights(self, x, y, size, n):
        """{source: weight (n, n), row 0 = north} in the square with its SW corner at x, y (local)."""
        from scipy.ndimage import gaussian_filter, map_coordinates
        sigma = max(BLEND / self.step, 1.0)
        pad = int(np.ceil(4 * sigma)) + 1
        a = self.crop(x, y, size, pad)
        here = np.unique(a)
        if len(here) == 1:
            return {self.names[here[0]]: np.ones((n, n), np.float32)}
        g = pad - 0.5 + (np.arange(n) + 0.5) * size / n / self.step
        at = np.meshgrid(g[::-1], g, indexing="ij")
        out = {self.names[i]: map_coordinates(gaussian_filter((a == i).astype(np.float32), sigma), at, order=1, mode="nearest") for i in here}
        out = {k: np.where(w > 1e-3, w, 0) for k, w in out.items() if w.max() > 1e-3}
        total = sum(out.values())
        return {k: w / total for k, w in out.items()}


_LAND, _LOCK = {}, threading.Lock()


def land(ring=False):
    """The Land of the window (with its margin), or that of the ring of HORIZON."""
    with _LOCK:
        if ring not in _LAND:
            if ring:
                import horizon as h
                _LAND[ring] = Land(h.B0X * 1000, h.B0Y * 1000, (h.B1X + 1 + h.CHUNK) * 1000, (h.B1Y + 1 + h.CHUNK) * 1000, 25.0)
            else:
                _LAND[ring] = Land(-1000, -1000, (ortho.NBX + 1) * 1000, (ortho.NBY + 1) * 1000, STEP)
        return _LAND[ring]


def source(name):
    return countries.source("orthophoto", name)


# ------------------------------------------------------------------------------ holes
def blank(im):
    """Pixels that are exactly white or black: what the services give where they have no photo."""
    return (im.min(-1) == 255) | (im.max(-1) == 0)


def holes(im, metres):
    """Mask of the areas without photo of a square image (n, n, 3) of so many metres, or None: blank areas with room for a square of
    SQUARE m, of SMALL m² or more (or that go on beyond the image)."""
    from scipy.ndimage import binary_dilation, label
    e = blank(im)
    n = len(e)
    mpp = metres / n
    if e.sum() * mpp * mpp < SQUARE ** 2:
        return None
    k = max(int(round(SQUARE / mpp)), 3)
    m = n // k
    full = e[:m * k, :m * k].reshape(m, k, m, k).mean((1, 3)) >= 0.98
    if not full.any():
        return None
    lab, count = label(e)
    seeds = np.zeros(count + 1, bool)
    j, i = np.nonzero(full)
    seeds[lab[j * k + k // 2, i * k + k // 2]] = True
    big = np.bincount(lab.ravel(), minlength=count + 1) * mpp * mpp >= SMALL
    big[np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])] = True
    seeds &= big
    seeds[0] = False
    out = seeds[lab]
    if not out.any():
        return None
    return binary_dilation(out, iterations=8 if n >= 1024 else 3)         # the JPEG leaves a dirty edge


def ramp(d):
    t = np.clip(d, 0, 1)
    return (t * t * (3 - 2 * t)).astype(np.float32)


def surroundings(im, missing, mean, metres):
    """Colour for the pixels nobody has (missing, a weight): that of what is around, and with the distance the average of the map."""
    from PIL import Image
    from scipy.ndimage import distance_transform_edt, gaussian_filter
    n, k = len(im), 64
    f = n // k
    w = 1 - missing
    small = lambda a: a[:k * f, :k * f].reshape(k, f, k, f, -1).mean((1, 3))
    c, cw = small(im * w[..., None]), small(w)
    out, seen = np.zeros((k, k, 3)), np.zeros((k, k, 1))
    for s in (0.7, 2, 5, 12, 30):                              # from what is next to it to what is far
        g = gaussian_filter(cw, (s, s, 0))
        with np.errstate(invalid="ignore", divide="ignore"):
            v = np.where(g > 0.02, gaussian_filter(c, (s, s, 0)) / np.maximum(g, 1e-6), 0)
        new = (seen == 0) & (g > 0.02)
        out, seen = np.where(new, v, out), seen + new
    near = np.exp(-distance_transform_edt(cw[..., 0] < 0.5) * metres / k / 250)[..., None] * (seen > 0)
    out = gaussian_filter(out * near + np.asarray(mean) * (1 - near), (1, 1, 0))
    up = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).resize((n, n), Image.BICUBIC)
    return np.asarray(up, np.float32)


# ------------------------------------------------------------------------------ colour
KNOTS = [5, 25, 50, 75, 95]             # quantiles that the curve goes through
GAIN, SLOPE = (0.6, 1.7), (0.5, 1.8)    # limits of a curve: what it multiplies by, and how much it stretches the contrast
CAST = 8.0                              # levels that a channel may move apart from the other two
ENOUGH = 250                            # squares of 32 m needed on each count
BRIGHT, SNOWY = 190, 0.10               # a square this light in every channel is snow, ice or rock; with more than this part of them, no curve
ALIKE = 4.0                             # levels: photos closer than this are left alone
NEAR_GAIN, FAR_GAIN = 0.85, 0.95        # the difference left at the border and away from it, at most, for a curve to be used


STRIP = 300.0                           # m: the photos are compared where both countries are this near


def curve(a, b):
    """Table (256, 3) that takes the colours a to those of b (n, 3 each), through their quantiles and within the limits; 0 and 255
    stay."""
    A, B = np.percentile(a, KNOTS, axis=0), np.percentile(b, KNOTS, axis=0)
    move = B - A
    grey = move.mean(1, keepdims=True)
    B = A + grey + np.clip(move - grey, -CAST, CAST)
    B = np.clip(B, A * GAIN[0], A * GAIN[1])
    out = np.zeros((256, 3), np.float32)
    for c in range(3):
        xa, ya = [0.0], [0.0]
        for x, y in [*zip(A[:, c], B[:, c]), (255.0, 255.0)]:
            if x - xa[-1] < 3 and x < 255:
                continue
            y = float(np.clip(y, ya[-1] + SLOPE[0] * (x - xa[-1]), ya[-1] + SLOPE[1] * (x - xa[-1])))
            xa.append(float(x)); ya.append(y)
        ya[-1] = 255.0
        out[:, c] = np.interp(np.arange(256), xa, ya)
    return out


def _squares(name, x, y, table=None):
    """The photo of a source in the block at x, y (local) averaged in squares of 32 m: (colours, good), row 0 = north."""
    from PIL import Image
    im = np.asarray(Image.open(io.BytesIO(ortho.picture(source(name), M.WIN["x0"] + x, M.WIN["y0"] + y, 256))).convert("RGB"))
    k = 8
    mean = lambda a: a.reshape(256 // k, k, 256 // k, k, -1).mean((1, 3))
    good = mean(blank(im)[..., None].astype(np.float32))[..., 0] < 0.02
    return mean(im.astype(np.float32) if table is None else table_of(im, table)), good


def table_of(im, table):
    return np.stack([table[:, c][im[..., c]] for c in range(3)], -1)


def _apart(a, b, good):
    """Local difference of colour (levels) between two photos in squares of 32 m: without the detail, over some 120 m."""
    from scipy.ndimage import gaussian_filter
    w = np.maximum(gaussian_filter(good.astype(float), 4), 0.05)[..., None]
    low = lambda v: gaussian_filter(np.where(good[..., None], v, 0), (4, 4, 0)) / w
    return np.abs(low(a) - low(b)).mean(-1)


def match(L, name, ref, table):
    """(table or None, what to say) to bring the photo of a source to that of ref, which has the table it uses itself or None.
    It is measured on blocks at their border and tested on others, and away from it too."""
    from scipy.ndimage import distance_transform_edt, zoom
    k, r = L.names.index(name), L.names.index(ref)
    pad = int(STRIP / L.step)
    blocks = [(bx, by) for by in range(-1, ortho.NBY + 1) for bx in range(-1, ortho.NBX + 1)]
    part = {b: tuple((L.crop(b[0] * 1000, b[1] * 1000, 1000) == i).mean() for i in (k, r)) for b in blocks}
    around = {b: L.crop(b[0] * 1000, b[1] * 1000, 1000, pad - 1) for b in blocks}
    line = [b for b in blocks if min((around[b] == i).mean() for i in (k, r)) > 0.05]
    spare = not any(part[b][0] for b in blocks)                 # it only fills the holes of the others: compared everywhere
    if spare:
        line = blocks
    if not line:
        return None, f"colour of {name}: it has no border with {ref}: left as it is"
    rng = np.random.default_rng(1)
    pick = lambda some, n: [some[i] for i in sorted(rng.permutation(len(some))[:n])]
    away = lambda b: min(max(abs(b[0] - c[0]), abs(b[1] - c[1])) for c in line)
    # away from the border: where the curve will be used first, the side of name
    far = [[], []] if spare else [pick([b for b in blocks if part[b][i] > 0.97 and 1 <= away(b) <= 4], 6) for i in (0, 1)]
    A, B, half, bright = [], [], [], []
    tests = dict(near=[], far=[])
    for j, b in enumerate(pick(line, 12) + far[0] + far[1]):
        x, y = b[0] * 1000, b[1] * 1000
        ca, ga = _squares(name, x, y)
        cb, gb = _squares(ref, x, y, table)
        good = ga & gb
        if j < min(len(line), 12) or part[b][0] > 0.5:
            bright += [(ca[ga].min(-1) >= BRIGHT)]
        good &= (ca.min(-1) < 235) & (cb.min(-1) < 235)
        if good.sum() < 20:
            continue
        strip = np.zeros_like(good)
        if spare:
            strip = good
        elif b in line:                                         # the squares with both countries within STRIP
            own = around[b]
            d = np.maximum(distance_transform_edt(own != k), distance_transform_edt(own != r))[::-1] * L.step
            p = [(n - int(1000 / L.step)) // 2 for n in own.shape]
            d = d[p[0]:own.shape[0] - p[0], p[1]:own.shape[1] - p[1]].astype(np.float32)
            strip = good & (zoom(d, [32 / n for n in d.shape], order=0) < STRIP)
        even = j % 2 == 0
        if strip.any() and even:
            A.append(ca[strip]); B.append(cb[strip])
        tests["near" if strip.any() else "far"].append((ca, cb, good, strip if strip.any() else good, even))
    left = f"colour of {name} left as it is, only blended with {ref} at the border: "
    if bright and np.concatenate(bright).size and np.concatenate(bright).mean() > SNOWY:
        return None, left + f"{np.concatenate(bright).mean() * 100:.0f} % of it is snow, ice or bare rock"
    if sum(map(len, A)) < ENOUGH:
        return None, left + "too little ground with both photos to compare them"
    t = curve(np.vstack(A), np.vstack(B))
    turned = lambda v: np.stack([np.interp(v[..., c], np.arange(256), t[:, c]) for c in range(3)], -1)
    res = {}
    for what, some in (dict(near=tests["near"]) if spare else tests).items():
        old, new = [], []
        for ca, cb, good, where, even in some:
            if what == "near" and even and len(some) > 1:       # the curve was made with these
                continue
            old.append(_apart(ca, cb, good)[where]); new.append(_apart(turned(ca), cb, good)[where])
        if sum(map(len, old)) < ENOUGH / 2:
            return None, left + ("too little ground with both photos to test it" if what == "near" else "nowhere to test it away from the border")
        res[what] = np.concatenate(old).mean(), np.concatenate(new).mean()
    (n0, n1), (f0, f1) = res["near"], res.get("far", res["near"])
    said = f"{n0:.0f} -> {n1:.0f} levels apart" + ("" if spare else f" at the border, {f0:.0f} -> {f1:.0f} away from it")
    if n0 < ALIKE:
        return None, f"colour of {name}: already like that of {ref} ({n0:.1f} levels apart)"
    if n1 > n0 * NEAR_GAIN or f1 > f0 * FAR_GAIN:
        return None, left + f"a curve does not improve it enough ({said})"
    return t, f"colour of {name} brought to that of {ref}: {said}"


# ------------------------------------------------------------------------------ state of the download
_STATE = {}


def _signature(names):
    return dict(ortho="auto", sources=sorted(names), border=sources_union.border_kind())


def _reference(L):
    """The source with the most km of road, or the one with the largest area if there is no network yet."""
    if not M.NETWORK.exists():
        return L.names[0]
    km = np.zeros(len(L.names))
    for s in M.network()["strokes"]:
        p = np.array(s["pts"], float)
        if len(p) < 2:
            continue
        mid, d = (p[1:] + p[:-1]) / 2, np.hypot(*np.diff(p, axis=0).T)
        c, r = (((mid - (L.x0, L.y0)) / L.step).astype(int)).T
        ok = (c >= 0) & (r >= 0) & (c < L.own.shape[1]) & (r < L.own.shape[0])
        km += np.bincount(L.own[r[ok], c[ok]], d[ok], len(km))
    return L.names[int(km.argmax())] if km.any() else L.names[0]


def prepare():
    """Before the first block: the sources of the map, the curves of their colours and what is on disk that is still good."""
    if _STATE:
        return
    sources_union.borders(download=True)
    L = land()
    n = np.bincount(L.own.ravel(), minlength=len(L.names)) / L.own.size
    said = f"photo by country: {', '.join(f'{a} {p * 100:.0f} %' for a, p in zip(L.names, n))}"
    print(said + ("" if len(L.names) == 1 else {"osm": " (border of OpenStreetMap)", "rough": " (ROUGH border)"}[sources_union.border_kind()]), flush=True)
    sign = _signature(L.names)
    old = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}
    if {k: old.get(k) for k in sign} == sign:
        _STATE.update(old, tables={k: np.array(v, np.float32) for k, v in old["curves"].items()})
        return
    since = time.time()
    tables, ref, mean = {}, L.names[0], [100.0, 105.0, 85.0]
    if len(L.names) > 1:
        ref = _reference(L)
        print(f"  colour of reference: {ref}", flush=True)
        done, todo = [ref], [a for a in L.names if a != ref]
        while todo:                                             # each one to a neighbour that is already done
            name, by = next(((a, d) for d in done for a in todo if _touch(L, a, d)), (todo[0], ref))
            t, why = match(L, name, by, tables.get(by))
            print(f"  {why}", flush=True)
            if t is not None:
                tables[name] = t
            done.append(name); todo.remove(name)
        i = L.names.index(ref)
        inside = [(bx, by) for by in range(ortho.NBY) for bx in range(ortho.NBX) if (L.crop(bx * 1000, by * 1000, 1000) == i).mean() > 0.6]
        some = [c[g] for c, g in (_squares(ref, bx * 1000, by * 1000) for bx, by in inside[::max(len(inside) // 5, 1)][:5]) if g.any()]
        if some:
            mean = np.median(np.vstack(some), 0).round(1).tolist()
    new = sign | dict(since=since, reference=ref, mean=mean, curves={k: np.round(v, 2).tolist() for k, v in tables.items()})
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(new), encoding="utf-8")
    _STATE.update(new, tables=tables)


def _touch(L, a, b):
    from scipy.ndimage import binary_dilation
    s = L.own[::4, ::4]
    return bool((binary_dilation(s == L.names.index(a), iterations=2) & (s == L.names.index(b))).any())


# ------------------------------------------------------------------------------ a block
def square(x0, y0, n, size=1000, get=None, ring=False):
    """JPEG of the square of size m with SW corner (x0, y0) (map CRS) at n x n px."""
    from PIL import Image
    from scipy.ndimage import distance_transform_edt
    prepare()
    get = get or ortho._get_block
    L = land(ring)
    x, y = x0 - M.WIN["x0"], y0 - M.WIN["y0"]
    if len(L.names) == 1:
        return ortho.picture(source(L.names[0]), x0, y0, n, size, get)
    weights = L.weights(x, y, size, n)
    tables = _STATE["tables"]
    acc, left = np.zeros((n, n, 3), np.float32), np.zeros((n, n), np.float32)

    def photo(name):
        """(bytes, colours, how good each pixel is or None where all are)"""
        data = ortho.picture(source(name), x0, y0, n, size, get)
        im = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))
        h = holes(im, size)
        good = None if h is None else ramp(distance_transform_edt(~h) * size / n / BLEND)
        return data, im, good

    def put(name, im, w):
        t = tables.get(name)
        acc[...] += (im if t is None else table_of(im, t)) * w[..., None]

    for name, w in weights.items():
        data, im, good = photo(name)
        if len(weights) == 1 and good is None and name not in tables:
            return data                                         # as it came
        if good is not None:
            left += w * (1 - good)
            w = w * good
        put(name, im, w)
    note = {}
    if left.max() > 0.01:
        # the hole of one: whoever has a photo there, the nearest first
        a = L.own[::4, ::4]
        r, c = np.indices(a.shape)
        cr, cc = (y + size / 2 - L.y0) / L.step / 4, (x + size / 2 - L.x0) / L.step / 4
        far = {nm: np.hypot(r - cr, c - cc)[a == i].min() if (a == i).any() else 1e9 + i for i, nm in enumerate(L.names)}
        for name in sorted(far, key=far.get):
            if left.max() <= 0.01 or (list(weights) == [name]):
                continue
            _, im, good = photo(name)
            w = left if good is None else left * good
            put(name, im, w)
            left = left - w
        if left.max() > 0.01:
            whole = acc / np.maximum(1 - left, 1e-3)[..., None]
            acc += surroundings(whole, left, _STATE["mean"], size) * left[..., None]
            if size == 1000:
                note = empty_note(left)
    b = io.BytesIO()
    Image.fromarray(np.clip(acc + 0.5, 0, 255).astype(np.uint8)).save(b, "JPEG", quality=92, **note)
    return b.getvalue()


def empty_note(left):
    """The comment of the JPEG that says which cells of CELL m have no photo (left: weight without one)."""
    k = 1000 // CELL
    at = ((np.arange(k) + 0.5) * len(left) / k).astype(int)
    cells = left[np.ix_(at, at)] > 0.5
    return dict(comment=EMPTY + np.packbits(cells).tobytes().hex().encode()) if cells.any() else {}


def empty_cells(comment):
    """The mask (row 0 = north) of a comment of empty_note(), or None if it is not one."""
    if not isinstance(comment, bytes) or not comment.startswith(EMPTY):
        return None
    k = 1000 // CELL
    return np.unpackbits(np.frombuffer(bytes.fromhex(comment[len(EMPTY):].decode()), np.uint8))[:k * k].reshape(k, k).astype(bool)


def names():
    """The sources of the photo of the map, for its credits: those of the blocks on disk, or the ones that it would take."""
    if FILE.exists():
        d = json.loads(FILE.read_text(encoding="utf-8"))
        if d.get("ortho") == "auto":
            return d["sources"]
    return sources_union.window_share("orthophoto").names
