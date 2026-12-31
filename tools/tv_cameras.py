"""TV cameras beside the road (F3 in the game, and in the replays): data/cameras.ini of each layout.

AC switches from one camera to the next by the position of the car along the AI line (IN_POINT and OUT_POINT, 0 to 1), so they
are made along that line and a map without one (AI_LINE = False) has none: AC would never leave the first camera.
The same line is in every layout, so all of them have the same cameras.

How they are chosen:
  1. candidates every STATION m, on both sides of the road and at several distances from it, over the ground or on a mast; never on
     asphalt, on a house, inside a tree or under a roof. In a tunnel or a gallery, on its walkway;
  2. each one sees the points of the line with nothing in between: terrain, walls, structures, houses and rocks (Solid, a grid
     of the meshes of the built track) and the trees of trees.py;
  3. from the start of the line, the camera that follows the car for longest is taken, up to MAX_LEN m on a straight and less in bends
     (MAX_TURN); then the same from where it ends. The outside of a bend, lay-bys and bridges or slopes with a view count for more.

Config (optional): TV_CAMERAS = False for none.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

import mapcfg as _M

CELL = 2.0             # m: cell of the grids of obstacles
BLOCK = 64             # cells of a block of those grids (only the blocks near the line exist)
REACH = 110.0          # m from the line covered by the grids: the view between two bends does not go farther
STATION = 20.0         # m between candidates along the line
SPOTS = ((3.0, 0.0, 1.0), (6.0, 0.0, 1.0), (10.0, 0.0, 1.0), (4.0, 4.0, 0.9))   # (m from the asphalt, extra height, weight)
OVER_ROAD, OVER_GROUND = 3.0, 2.2     # m: least height over the road and over the ground
MAX_OVER = 14.0        # m over the road: higher than that it is the top of a cut or a cliff, which hides its foot
MAX_DIST = 170.0       # m from the camera to the car
MAX_LEN = 320.0        # m of straight for one camera
MAX_TURN = np.radians(150.0)          # and turn of the road for one camera
MIN_LEN = 40.0         # m: shorter than this only where there is nothing better
CAR = 1.0              # m: height of the point of the car that has to be seen
ROOF = 2.5             # m: something this high over the line covers it
TUNNEL = 32.0          # m: a covered stretch this long has its own cameras; a shorter one (a bridge over the road) is ignored
TUBE_SIDE, TUBE_H = 0.4, 3.0          # camera of a tunnel: m from the asphalt (on the walkway) and over the road
FRAME = 14.0           # m that the picture shows from top to bottom at the distance of the car
FOV = (8.0, 60.0)      # degrees: limits of the field of view
# groups of the built track (first level of its KN5) that hide the car; the rest is thin, flat or far
SOLID = {"TERRAIN", "VERGES", "ROADS", "MISC", "STRUCTURES", "ROCKS", "BANKROCKS", "BARRIERS", "VILLAGES"}


def on() -> bool:
    return bool(getattr(_M.C, "TV_CAMERAS", True))


class Grid:
    """Grid of CELL m over the window that only has the blocks near the points `near`; outside them, `empty`."""

    def __init__(self, near, reach=REACH):
        size = CELL * BLOCK
        lo = near.min(0) - reach - size
        self.origin = np.floor(lo / size) * size
        self.nb = (np.ceil((near.max(0) + reach + size - self.origin) / size)).astype(int)
        gx, gy = np.meshgrid(np.arange(self.nb[0]), np.arange(self.nb[1]), indexing="ij")
        c = self.origin + (np.column_stack([gx.ravel(), gy.ravel()]) + 0.5) * size
        d, _ = cKDTree(near).query(c, distance_upper_bound=reach + size * 0.71)
        self.lut = np.full(len(c), -1, np.int64)
        use = np.isfinite(d)
        self.lut[use] = np.arange(use.sum())
        self.n = int(use.sum()) * BLOCK * BLOCK

    def index(self, p):
        """Flat index of the cell of each point (..., 2); -1 outside the blocks."""
        c = np.floor((np.asarray(p, float) - self.origin) / CELL).astype(np.int64)
        b = c // BLOCK
        ok = ((b >= 0) & (b < self.nb)).all(-1)
        b = np.where(ok[..., None], b, 0)
        k = np.where(ok, self.lut[b[..., 0] * self.nb[1] + b[..., 1]], -1)
        r = c % BLOCK
        return np.where(k >= 0, k * BLOCK * BLOCK + r[..., 0] * BLOCK + r[..., 1], -1)


class Solid:
    """Height of what hides the car, by cells: `top` (terrain, structures, houses…) and `tree`; `taken`: asphalt or a house."""

    def __init__(self, near):
        self.grid = Grid(near)
        self.top = np.full(self.grid.n + 1, -np.inf, np.float32)       # the last one is «outside»: nothing there
        self.tree = self.top.copy()
        self.taken = np.zeros(self.grid.n + 1, bool)

    def add(self, tri, taken=False):
        """Triangles (m, 3, 3) in local coordinates (x, y, height)."""
        near = (self.grid.index(tri[:, :, :2]) >= 0).any(1) | (self.grid.index(tri[:, :, :2].mean(1)) >= 0)
        tri = tri[near]
        if not len(tri):
            return
        side = np.linalg.norm(tri[:, :, :2] - np.roll(tri[:, :, :2], 1, 1), axis=2).max(1)
        n = np.clip(np.ceil(side / (CELL * 0.7)), 1, 128).astype(int)
        for k in np.unique(n):
            i, j = np.meshgrid(np.arange(k + 1), np.arange(k + 1), indexing="ij")
            u, v = i[i + j <= k] / k, j[i + j <= k] / k
            w = np.column_stack([1 - u - v, u, v])
            T = tri[n == k]
            for a in range(0, len(T), max(1, 2_000_000 // len(w))):
                q = np.einsum("wk,mkc->mwc", w, T[a:a + max(1, 2_000_000 // len(w))]).reshape(-1, 3)
                at = self.grid.index(q[:, :2])
                np.maximum.at(self.top, at, q[:, 2])
                if taken:
                    self.taken[at] = True
        self.top[-1] = -np.inf; self.taken[-1] = False

    def add_trees(self, x, y, z, h):
        """Crowns: from the ground to 0.9 of the height, with a radius of a quarter of it (1 to 3.5 m)."""
        r = np.clip(0.25 * h, 1.0, 3.5)
        g = np.arange(-2, 3) * CELL
        for dx in g:
            for dy in g:
                m = np.hypot(dx, dy) <= r
                np.maximum.at(self.tree, self.grid.index(np.column_stack([x[m] + dx, y[m] + dy])), (z + 0.9 * h)[m])
        self.tree[-1] = -np.inf

    def add_nodes(self, nodes, W):
        """nodes: (group, mesh of the KN5); W: KN5 (X, Z) -> local (x, y)."""
        for group, nd in nodes:
            if group not in SOLID or not nd.renderable or not nd.visible or nd.vertices is None or not len(nd.indices):
                continue
            p = nd.vertices["pos"].astype(float)
            x, y = W(p[:, 0], p[:, 2])
            self.add(np.column_stack([x, y, p[:, 1]])[nd.indices.reshape(-1, 3).astype(np.int64)],
                     taken=group == "VILLAGES" or nd.name.startswith("1ROAD"))

    def over(self, p):
        return self.top[self.grid.index(p)]

    def blocked(self, eye, target):
        """Something between eye (n, 3) and target (n, 3)? The first and the last 3 m do not count (its own cell, the car)."""
        d = target - eye
        L = np.linalg.norm(d[:, :2], axis=1)
        out = np.zeros(len(eye), bool)
        for a in range(0, len(eye), 4000):
            s = slice(a, a + 4000)
            m = max(2, int(np.ceil(L[s].max() / CELL)) + 1)
            f = np.linspace(0, 1, m)
            q = eye[s, None] + f[None, :, None] * d[s, None]
            at = self.grid.index(q[..., :2])
            hid = np.maximum(self.top[at], self.tree[at]) > q[..., 2]
            far = f[None] * L[s, None]
            out[s] = (hid & (far > 3.0) & (far < L[s, None] - 3.0)).any(1)
        return out


def runs(mask):
    """[(first, last + 1)] of the stretches of True."""
    e = np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))
    return list(zip(e[::2].tolist(), e[1::2].tolist()))


def _candidates(line, solid, roofed, pads):
    """dict of arrays: pos (n, 3), at (index of the line beside it), w (weight), tube (in a tunnel)."""
    P, z, t, hw, step = line["xy"], line["z"], line["t"], line["hw"], line["step"]
    st = np.arange(0, len(P), max(1, int(round(STATION / step))))
    left = np.column_stack([-t[:, 1], t[:, 0]])
    centre = line["centre"]
    pad = cKDTree(pads) if len(pads) else None
    got = []
    for side in (1, -1):
        for off, up, w in SPOTS:
            i = st[~roofed[st]]
            xy = centre[i] + side * (hw[i] + off)[:, None] * left[i]
            ground = solid.over(xy)
            h = np.maximum(np.where(np.isfinite(ground), ground, -1e9) + OVER_GROUND, z[i] + OVER_ROAD + 0.1 * off) + up
            at = solid.grid.index(xy)
            ok = np.isfinite(ground) & (h - z[i] <= MAX_OVER) & ~solid.taken[at] & (solid.tree[at] < h - 0.5)
            wt = np.full(len(i), w)
            bend = side * line["k"][i]                       # > 0: the inside of the bend
            wt *= np.where(bend < -1 / 300, 1.4, np.where(bend > 1 / 300, 0.75, 1.0))
            low = solid.over(centre[i] + side * (hw[i] + 12.0)[:, None] * left[i])
            wt *= np.where(np.isfinite(low) & (low < z[i] - 5.0), 1.2, 1.0)            # a bridge, or a slope with a view
            if pad is not None:
                wt *= np.where(pad.query(xy)[0] < 15.0, 1.3, 1.0)
            got.append((np.column_stack([xy, h])[ok], i[ok], wt[ok], np.zeros(ok.sum(), bool)))
        i = st[roofed[st]]
        xy = centre[i] + side * (hw[i] + TUBE_SIDE)[:, None] * left[i]
        got.append((np.column_stack([xy, z[i] + TUBE_H]), i, np.ones(len(i)), np.ones(len(i), bool)))
    return dict(zip(("pos", "at", "w", "tube"), (np.concatenate(c) for c in zip(*got))))


def _in_tube(line, tree, eye, target):
    """Does the straight line between both stay over the road? (what a camera sees along a tunnel)."""
    f = np.linspace(0, 1, 24)[None, :, None]
    q = eye[:, None, :2] + f * (target - eye)[:, None, :2]
    d, j = tree.query(q)
    return (d <= line["hw"][j] + TUBE_SIDE + 0.3).all(1)


def _views(line, solid, cand, roofed, ignore):
    """For each candidate, the stretch [a, b) of the line that it sees without a break around the point beside it (a = b if it
    does not see that point), and `sees` (n, 2 w + 1), what it sees point by point from w before it to w after it."""
    P, n = line["xy"], len(line["xy"])
    car = np.column_stack([P, line["z"] + CAR])
    w = int(MAX_DIST * 1.5 / line["step"])
    js = cand["at"][:, None] + np.arange(-w, w + 1)
    inside = (js >= 0) & (js < n)
    j = np.clip(js, 0, n - 1)
    far = np.linalg.norm(P[j] - cand["pos"][:, None, :2], axis=2) > MAX_DIST
    c, m = np.nonzero(inside & ~far)
    sees = np.zeros(js.shape, bool)
    eye, tgt = cand["pos"][c], car[j[c, m]]
    tube = cand["tube"][c]
    ok = np.zeros(len(c), bool)
    ok[~tube] = ~solid.blocked(eye[~tube], tgt[~tube])
    if tube.any():
        ok[tube] = _in_tube(line, cKDTree(line["centre"]), eye[tube], tgt[tube])
    sees[c, m] = ok
    a, b = cand["at"].copy(), cand["at"].copy()
    skip = ignore[j] & inside & ~far
    for r in range(len(sees)):
        row = sees[r] | skip[r]
        for g0, g1 in runs(~row):                            # a trunk or a post: 2 points at most
            if g0 > 0 and g1 < len(row) and g1 - g0 <= 2:
                row[g0:g1] = True
        if row[w]:
            off = np.flatnonzero(~row)
            k = np.searchsorted(off, w)
            a[r] = js[r, off[k - 1] + 1] if k > 0 else js[r, 0]
            b[r] = js[r, off[k]] if k < len(off) else js[r, -1] + 1
    return a, np.minimum(b, n), sees, w


def place(line, solid, pads=()):
    """Cameras in the order of the line: [dict(pos, a, b, seen)], each with the car from the point a to the point b (the start
    of the next one). seen: share of its points that it sees.
    line: dict with xy, z, t (direction), hw (half width of the road), k (curvature), centre (of the road) and step (m)."""
    n, step = len(line["xy"]), line["step"]
    over = solid.over(line["xy"]) > line["z"] + ROOF
    roofed, ignore = np.zeros(n, bool), np.zeros(n, bool)
    for a, b in runs(over):
        (roofed if (b - a) * step >= TUNNEL else ignore)[a:b] = True
    cand = _candidates(line, solid, roofed, np.asarray(pads, float).reshape(-1, 2))
    if not len(cand["at"]):
        return []
    A, B, sees, w = _views(line, solid, cand, roofed, ignore)
    # length that a camera uses up: 1 = MAX_LEN of straight, or MAX_TURN of bend
    use = np.r_[0, np.cumsum(step / MAX_LEN + np.abs(line["k"]) * step / MAX_TURN)]
    least = max(1, int(MIN_LEN / step))
    out, i = [], 0
    while i < n:
        end = int(np.clip(np.searchsorted(use, use[i] + 1.0, "right") - 1, i + least, n))
        if n - end < least:                                  # no crumb of a camera at the end
            end = n
        good = np.flatnonzero((A <= i) & (B >= min(i + least, n)))
        if len(good):
            to = np.minimum(B[good], end)
            c = good[int(np.argmax((to - i) * cand["w"][good]))]
            j = int(min(B[c], end))
        else:                                                # nothing sees the whole stretch: the one that sees most of it
            j = min(i + least, n)
            near = np.flatnonzero(np.abs(cand["at"] - i) < w - least)
            if not len(near):
                near = np.arange(len(cand["at"]))
                near = near[np.argsort(np.abs(cand["at"] - i))[:20]]
            m = np.arange(i, j)[None] - cand["at"][near][:, None] + w
            s = np.where((m >= 0) & (m <= 2 * w), np.take_along_axis(sees[near], np.clip(m, 0, 2 * w), 1), False)
            c = near[int(np.argmax(s.sum(1) - 1e-3 * np.abs(cand["at"][near] - i)))]
        m = np.arange(i, j) - cand["at"][c] + w
        seen = np.where((m >= 0) & (m <= 2 * w), sees[c][np.clip(m, 0, 2 * w)], False) | ignore[i:j]
        out.append(dict(pos=cand["pos"][c], a=i, b=j, seen=float(seen.mean()), tube=bool(cand["tube"][c])))
        i = j
    return out


def _v(v):
    return " ,".join(f"{x:.6g}" for x in v)


def game_length(Q, steps=1000, chunk=400):
    """Length that AC finds from each point of the closed AI line Q (n, 3), in the axes of the KN5, to the next one: `steps` pieces of a
    Catmull-Rom curve in single precision. They are so short that the rounding of the coordinates, larger far from the origin,
    adds length: there a metre counts for more. Everything stays in float32, and the four points are added one after another: another
    order rounds in another way. Formula of https://github.com/Monomas11/real-roads-assetto-corsa (roadkit/circle/prog.py), whose
    authors compared it with positions read in the game; not checked by us."""
    f = np.float32
    Q, n = np.asarray(Q, f), len(Q)
    t = (np.arange(steps + 1) / steps).astype(f)[None, :, None]
    t2 = t * t
    t3 = t2 * t
    weights = (f(-0.5) * t3 + t2 - f(0.5) * t, f(1.5) * t3 - f(2.5) * t2 + f(1),
               f(-1.5) * t3 + f(2) * t2 + f(0.5) * t, f(0.5) * t3 - f(0.5) * t2)
    out = np.zeros(n)
    for a in range(0, n, chunk):
        i = np.arange(a, min(a + chunk, n))
        q = np.zeros((len(i), steps + 1, 3), f)
        for k, w in enumerate(weights):
            q += Q[(i + k - 1) % n][:, None] * w
        out[i] = np.sqrt((np.diff(q, axis=1).astype(float) ** 2).sum(2)).sum(1)
    return out


def ini(cams, line, L):
    """Text of cameras.ini. IN_POINT and OUT_POINT are the share of the length of the AI line, as the game measures it (game_length)."""
    P = np.column_stack([line["xy"], line["z"]])
    X, Z = L(P[:, 0], P[:, 1])
    s = np.r_[0, np.cumsum(game_length(np.column_stack([X, P[:, 2], Z])))]
    s /= s[-1]
    out = ["[HEADER]", "VERSION=3", f"CAMERA_COUNT={len(cams)}", "SET_NAME=TV", ""]
    for i, c in enumerate(cams):
        car = P[c["a"]:c["b"]] + [0, 0, CAR]
        d = np.linalg.norm(car - c["pos"], axis=1)
        lo, hi = (float(np.clip(2 * np.degrees(np.arctan(FRAME / 2 / x)), *FOV)) for x in (d.max(), d.min()))
        look = car[len(car) // 2] - c["pos"]
        f = np.array([look[0], look[2], -look[1]]) / np.linalg.norm(look)
        up = np.array([0.0, 1.0, 0.0]) - f[1] * f
        up /= np.linalg.norm(up)
        X, Z = L(c["pos"][0], c["pos"][1])
        out += [f"[CAMERA_{i}]", f"NAME=TV {i + 1}", f"POSITION={X:.3f} ,{c['pos'][2]:.3f} ,{Z:.3f}", f"FORWARD={_v(f)}", f"UP={_v(up)}",
                f"MIN_FOV={lo:.1f}", f"MAX_FOV={hi:.1f}",
                f"IN_POINT={0 if i == 0 else s[c['a']]:.6f}", f"OUT_POINT={1 if i == len(cams) - 1 else s[c['b']]:.6f}",
                "SHADOW_SPLIT0=50", "SHADOW_SPLIT1=250", "SHADOW_SPLIT2=600", "NEAR_PLANE=0.5", "FAR_PLANE=15000",
                "MIN_EXPOSURE=0.35", "MAX_EXPOSURE=0.55", "DOF_FACTOR=0", "DOF_RANGE=10000", "DOF_FOCUS=0", "DOF_MANUAL=0",
                "SPLINE=", "SPLINE_ROTATION=0", "FOV_GAMMA=1", "SPLINE_ANIMATION_LENGTH=15", "IS_FIXED=0", ""]
    return "\n".join(out)


def plot(cams, line, out):
    """out/cameras.png: the AI line in the colour of the camera that follows the car there, and the camera."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    P = line["xy"]
    size = np.ptp(P, axis=0) + 100
    fig, ax = plt.subplots(figsize=tuple(np.clip(14 * size / size.max(), 4, 14)), dpi=130)
    for i, c in enumerate(cams):
        col = plt.cm.tab10(i % 10)
        q = P[c["a"]:c["b"] + 1]
        ax.plot(q[:, 0], q[:, 1], color=col, lw=1.6)
        m = P[(c["a"] + c["b"]) // 2]
        ax.plot([c["pos"][0], m[0]], [c["pos"][1], m[1]], color=col, lw=0.4)
        ax.plot(*c["pos"][:2], "s" if c["tube"] else "o", color=col, ms=4, mec="red" if c["seen"] < 0.9 else "black", mew=0.6)
        ax.annotate(str(i + 1), c["pos"][:2], fontsize=5, xytext=(2, 2), textcoords="offset points")
    ax.set_aspect("equal"); ax.set_title("TV cameras (red edge: does not see all its stretch)", fontsize=8)
    fig.savefig(out, bbox_inches="tight"); plt.close(fig)


def make(lp, nodes, L, W, log=print):
    """Text of cameras.ini for the AI line lp (layouts.loop_path, fitted to the asphalt), or None without cameras.
    nodes: (group, mesh) of the world KN5."""
    import layouts as lay
    left = np.column_stack([-lp["t"][:, 1], lp["t"][:, 0]])
    line = dict(xy=lp["xy"], z=lp["z"], t=lp["t"], hw=lp["hw"], k=lp["k"], step=lay.STEP,
                centre=lp["xy"] + left * (lp["hw"] * lay.LANE)[:, None])
    solid = Solid(lp["xy"])
    pads = []

    def seen():
        for group, nd in nodes:
            if nd.name.startswith("1ROAD_PAD"):              # lay-by or viewpoint
                p = nd.vertices["pos"].mean(0)
                pads.append(W(float(p[0]), float(p[2])))
            yield group, nd
    solid.add_nodes(seen(), W)
    f = _M.BUILD / "trees" / "instances.npz"
    if f.exists():
        with np.load(f, allow_pickle=True) as t:
            solid.add_trees(t["x"], t["y"], t["z"], t["h"])
        # the crowns over the asphalt are the roof of a leafy road: the car goes under them
        solid.tree[np.r_[solid.taken[:-1], False]] = -np.inf
    cams = place(line, solid, pads)
    if not cams:
        log("TV cameras: none (no place for them beside the AI line)")
        return None
    size = np.array([(c["b"] - c["a"]) * lay.STEP for c in cams])
    blind = [(i, c) for i, c in enumerate(cams) if c["seen"] < 0.9]
    log(f"TV cameras: {len(cams)} along the AI line, one every {np.median(size):.0f} m (from {size.min():.0f} to {size.max():.0f}), "
        f"{sum(c['tube'] for c in cams)} in tunnels; {len(blind)} do not see all their stretch")
    for i, c in sorted(blind, key=lambda b: b[1]["seen"])[:10]:
        x, y = lp["xy"][(c["a"] + c["b"]) // 2] + [_M.WIN["x0"], _M.WIN["y0"]]
        log(f"   camera {i + 1} sees {c['seen']:.0%} of its stretch: UTM ({x:.0f}, {y:.0f})")
    _M.OUT.mkdir(parents=True, exist_ok=True)
    plot(cams, line, _M.OUT / "cameras.png")
    return ini(cams, line, L)
