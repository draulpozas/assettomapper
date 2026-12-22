"""Warns about the roads next to a place without photo or without relief: the source does not cover it, which happens across a
border and in some corners of a country.

Usage:  .venv\\Scripts\\python.exe tools\\coverage.py [--map <id>]     only reads data/
fetch_ortho.py runs it at the end, and fetch_dem.py the part of the relief. It never stops a build.

  photo     areas of HOLE m² or more, exactly white or black, at less than NEAR m from a road and not at sea. A photo never has a
            square of 25 m at exactly 255 (snow, salt pans and roofs have some texture); the services fill with it what they lack.
            With ORTHO = "auto" the block says itself what no source has (ortho_union.empty_cells)
  relief    RUN m or more of road (not on a bridge) over cells without data (gaps.npy), at exactly 0 m, or taken for sea
"""
from __future__ import annotations

import json
from collections import defaultdict

import numpy as np

import countries
import mapcfg as M
import sources_union

HOLE, NEAR, RUN = 40000.0, 100.0, 100.0
K = 40                                          # cells of 25 m per block
JOIN = 300.0                                    # m: two stretches of a road closer than this are told as one


def _roads():
    """[(name, points every ~10 m (local), is it on a bridge)] of the network."""
    out = []
    for s in M.network()["strokes"]:
        p = np.asarray(s["pts"], float)
        if len(p) < 2:
            continue
        d = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
        t = np.linspace(0, d[-1], max(int(d[-1] / 10), 1) + 1)
        out.append((s.get("ref") or "a road", np.column_stack([np.interp(t, d, p[:, 0]), np.interp(t, d, p[:, 1])]), bool(s.get("bridge_tag"))))
    return out


def _stretches(roads, bad):
    """[(name, metres, x, y in the middle)] of the parts of the roads where bad(points) -> bool, the longest first."""
    out = []
    for name, p, _ in roads:
        at = np.nonzero(bad(p))[0]
        if not len(at):
            continue
        step = np.hypot(*(p[1] - p[0]))
        for run in np.split(at, np.nonzero(np.diff(at) * step > JOIN)[0] + 1):
            out.append((name, len(run) * step, *p[run[len(run) // 2]]))
    return sorted(out, key=lambda s: -s[1])


def _by_road(stretches, least=0.0):
    """One line for each road: (name, metres in all, x, y of its longest stretch)."""
    roads = defaultdict(list)
    for s in stretches:
        if s[1] >= least:
            roads[s[0]].append(s)
    return sorted(((n, sum(s[1] for s in some), some[0][2], some[0][3]) for n, some in roads.items()), key=lambda r: -r[1])


def _dem_mask(name):
    f = M.DEM / name
    if not f.exists() or not M.DEM_META.exists():
        return None
    a = np.load(f, mmap_mode="r")
    meta = json.loads(M.DEM_META.read_text(encoding="utf-8"))
    if list(a.shape) != list(meta["shape"]):
        return None

    def at(p):
        c = np.round((p[:, 0] + M.WIN["x0"] - meta["x0"]) / meta["res"]).astype(int)
        r = np.round((p[:, 1] + M.WIN["y0"] - meta["y0"]) / meta["res"]).astype(int)
        ok = (r >= 0) & (c >= 0) & (r < a.shape[0]) & (c < a.shape[1])
        out = np.zeros(len(p), a.dtype)
        out[ok] = a[r[ok], c[ok]]
        return out
    return at


def empty(file):
    """(K, K) cells of a block of the photo without an image (row 0 = SOUTH), or None if there are none."""
    from PIL import Image
    from providers import ortho_union
    with Image.open(file) as im:
        note = ortho_union.empty_cells(im.info.get("comment"))
        im = im.convert("RGB")
        ext = im.getextrema()
        out = np.zeros((K, K), bool) if note is None else note
        if min(b for _, b in ext) == 255 or max(a for a, _ in ext) == 0:
            e = ortho_union.blank(np.asarray(im))
            if e.any():
                cut = np.round(np.arange(K + 1) * len(e) / K).astype(int)
                full = np.add.reduceat(np.add.reduceat(e.astype(np.int32), cut[:-1], 0), cut[:-1], 1)
                out = out | (full >= 0.98 * np.outer(np.diff(cut), np.diff(cut)))
    return out[::-1] if out.any() else None


def _other(kind):
    """What to do: the sources that "auto" would use, or where to look for another one."""
    option = countries.SOURCE_OPTION[kind]
    if not sources_union.is_auto(kind):
        try:
            names = sources_union.window_share(kind).names
        except SystemExit:
            names = []
        if len(names) > 1:
            return f'set {option} = "auto": {" and ".join(sorted(names))}, each on its side of the border'
    return f"another {option} may have it (docs/data-sources.md)"


def photo():
    """[(road, metres, x, y)] next to a place without photo."""
    from scipy.ndimage import distance_transform_edt, label
    roads = _roads()
    nx, ny = int(-(-M.WIN["w"] // 1000)) + 2, int(-(-M.WIN["h"] // 1000)) + 2        # with the margin of 1 km
    pts = np.vstack([p for _, p, _ in roads])
    near = {(int(np.floor(x)), int(np.floor(y))) for dx in (-NEAR, 0, NEAR) for dy in (-NEAR, 0, NEAR)
            for x, y in np.unique(np.floor((pts + (dx, dy)) / 1000), axis=0)}
    g = np.zeros((ny * K, nx * K), bool)
    for bx, by in near:
        f = M.PNOA / f"blk_{bx}_{by}.jpg"
        if -1 <= bx < nx - 1 and -1 <= by < ny - 1 and f.exists():
            e = empty(f)
            if e is not None:
                g[(by + 1) * K:(by + 2) * K, (bx + 1) * K:(bx + 2) * K] = e
    if not g.any():
        return []
    sea = _dem_mask("sea.npy")
    if sea is not None:
        r, c = np.nonzero(g)
        wet = sea(np.column_stack([(c + 0.5) * 25 - 1000, (r + 0.5) * 25 - 1000])).astype(bool)
        g[r[wet], c[wet]] = False
    lab, n = label(g)
    big = np.bincount(lab.ravel(), minlength=n + 1) * 625.0 >= HOLE
    big[0] = False
    g = big[lab]
    if not g.any():
        return []
    d = distance_transform_edt(~g) * 25

    def bad(p):
        c, r = ((p + 1000) / 25).astype(int).T
        ok = (p > -1000).all(1) & (r < g.shape[0]) & (c < g.shape[1])
        out = np.zeros(len(p), bool)
        out[ok] = d[r[ok], c[ok]] < NEAR
        return out
    return _by_road(_stretches(roads, bad))


def relief():
    """[(road, metres, x, y)] over a place without relief."""
    h, gaps, sea = _dem_mask("mdt05.npy"), _dem_mask("gaps.npy"), _dem_mask("sea.npy")
    if h is None:
        return []

    def bad(p):
        out = h(p) == 0
        for more in (gaps, sea):
            if more is not None:
                out |= more(p).astype(bool)
        return out
    return _by_road(_stretches([r for r in _roads() if not r[2]], bad), RUN)


def _say(what, found, kind, meaning):
    many = 6
    todo = _other(kind) if found else ""
    for name, m, x, y in found[:many]:
        print(f"WARNING: no {what} on {m / 1000:.1f} km of {name} (UTM {x + M.WIN['x0']:.0f}, {y + M.WIN['y0']:.0f}): {meaning}; {todo}", flush=True)
    if len(found) > many:
        print(f"WARNING: no {what} on {sum(r[1] for r in found[many:]) / 1000:.1f} km more, of {len(found) - many} other roads", flush=True)


def report_relief():
    _say("relief", relief(), "elevation", "its height there is invented")


def report():
    """The warnings of the photo and of the relief (none before the network: there are no roads to look at)."""
    if not M.NETWORK.exists() or not _roads():
        return
    report_relief()
    _say("photo", photo(), "orthophoto",
         "the ground next to it has the colour of the surroundings" if sources_union.is_auto("orthophoto") else "the ground next to it is white or black")


if __name__ == "__main__":
    report()
