"""Mouths of the culverts: where a stream or river drawn as a ribbon (water.py) meets the embankment of a road, the ribbon stops
on each side (ROAD_GAP). Here each of those ends gets a headwall with the opening of a pipe or of a box, two wing walls, a dark
recess, the earth behind the headwall and the water up to the opening.

- Where: the dry stretch of a ribbon next to a drawn one, if the stream crosses there a carriageway that lies on the ground (not on
  the deck of a bridge nor in a tunnel). A stream that only runs beside a road has none.
- The face stands at the foot of the slope, measured on the finished terrain, at the height of the bed there. The road and its fill
  do not change. If there is less than MIN_H m for the opening under the ground above, there is no mouth.
- Pipe for the narrow streams; box, of one or more cells, for the wide ones and under a bridge that is a culvert in
  structures.py. In stone where that bridge, or BRIDGE_STYLE, is.
- Everything stays ROAD_CLEAR m or more from the asphalt.

Off with WATER = dict(culverts=False). Local coordinates (m, x east, y north) and parts as in structures.py.
"""
from __future__ import annotations

import numpy as np

import structures as SX
import water

ROAD_CLEAR = 3.0       # m from any asphalt edge
REACH_OUT = 9.0        # m of the ribbon, from its end, where the face can stand
REACH_IN = 10.0        # m from its end towards the road
CREST = 8.0            # m behind the face in which the ground has to reach the top of the headwall
FRONT = 2.5            # m in front of the face that have to be free
RECESS = 0.5           # m of the opening before the dark
COVER = 0.35           # m from the opening to the top of the headwall
MIN_H, PIPE_MAX, BOX_MAX = 0.5, 1.5, 2.2       # m: height of the opening
BED_MAX = 0.9          # m: the ground at the face can be this much over the bed of water.py (coarse terrain grid)
PIPE_W = 3.0           # m: narrower streams have a pipe
CELL = 3.0             # m: widest cell of a box
WALL_T = 0.3           # m: thickness of the headwall and the wings
FLARE = np.radians(35)
SLOPE = 0.8            # of the earth beside the headwall, as the banks of Water.carve
SILT = 0.12            # share of a pipe under the bed
STEP = 0.25            # m along the stream


def _crossings(c, strokes):
    """[(position along the rows of c, stroke, row)] where the polyline crosses a carriageway that lies on the ground."""
    out = []
    lo, hi = c.min(0), c.max(0)
    p, d = c[:-1], np.diff(c, axis=0)
    for st in strokes:
        ok = st.keep & (st.free == 0)
        k = np.flatnonzero(ok[:-1] & ok[1:] & np.all((np.maximum(st.xy[:-1], st.xy[1:]) >= lo)
                                                    & (np.minimum(st.xy[:-1], st.xy[1:]) <= hi), axis=1))
        if not len(k):
            continue
        e = (st.xy[k + 1] - st.xy[k])[None]
        r = st.xy[k][None] - p[:, None]
        den = d[:, None, 0] * e[..., 1] - d[:, None, 1] * e[..., 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            u = (r[..., 0] * e[..., 1] - r[..., 1] * e[..., 0]) / den
            v = (r[..., 0] * d[:, None, 1] - r[..., 1] * d[:, None, 0]) / den
        out += [(float(a + u[a, b]), st, int(k[b])) for a, b in zip(*np.nonzero((u >= 0) & (u < 1) & (v >= 0) & (v < 1)))]
    return out


def place(strokes, wat, tz, log=print):
    """[Mouth] of the map. tz: height of the finished terrain mesh at local points. The ribbons then end at the mouths (rv["cut"])."""
    out, done = [], []                                 # done: [(end of a ribbon, its mouth or None)]
    if not water.ON or not water._W.get("culverts", True):
        return out
    for rv in wat.rivers:
        runs = wat.runs(rv)
        cross = _crossings(rv["c"], strokes) if runs else []
        cut = set()
        for e, step, room in [(r[-1], 1, len(r)) for r in runs] + [(r[0], -1, len(r)) for r in runs]:      # (last row, step to the road)
            if not cross or not 0 <= e + step < len(rv["c"]) or not wat.near_road(rv["c"][[e + step]], 1.0, rv["low"])[0]:
                continue
            next_ = [abs(r[0] - e) for r in runs if (r[0] - e) * step > 0]
            here = [x for x in cross if 0 < (x[0] - e) * step < min(next_, default=np.inf)]
            if not here:
                continue
            same = [m for q, m in done if np.linalg.norm(q - rv["c"][e]) < 0.5]        # the same stream can be twice in the data
            _, st, i = min(here, key=lambda x: abs(x[0] - e))
            m = same[0] if same else _fit(rv, e, step, min(REACH_OUT, 3.0 * (room - 6)), wat, tz, _bridge(st, i))
            if not same:
                done.append((rv["c"][e], m))
            if m is not None:
                cut |= {e - step * k for k in range(m.cut)}
        rv["cut"] = np.array(sorted(cut), int)
    out = [m for _, m in done if m is not None]
    low = len(done) - len(out)
    if done:
        log(f"culverts: {len(out)} mouths ({sum(m.pipe for m in out)} pipes, {sum(not m.pipe for m in out)} boxes)"
            + (f"; {low} left out, the road is too low there over the stream" if low else ""))
        for m in out:
            size = f"pipe {m.w:.1f} m" if m.pipe else f"box {m.cells} x {m.w / m.cells:.1f} x {m.h:.1f} m"
            log(f"   {size:20} {m.name[:26]:26} UTM {m.P[0] + water.X0:.0f} {m.P[1] + water.Y0:.0f}")
    return out


def _bridge(st, i):
    """The bridge of OSM that structures.py made a culvert at that row, or None."""
    return next((s_ for s_ in st.structs if s_.kind == "culvert" and s_.i0 - 3 <= i <= s_.i1 + 3), None)


def _to_asphalt(wat, P):
    """m from each point to the nearest edge of the asphalt of a road (negative on it)."""
    d, i = wat.rtree.query(P, k=min(8, len(wat.road)))
    return (d - wat.rhw[i]).reshape(len(P), -1).min(1)


def _fit(rv, e, step, reach, wat, tz, bridge):
    """The mouth at the end e of a ribbon, or None if it does not fit in the ground. reach: m of ribbon where the face can stand."""
    c, w = rv["c"], rv["w"]
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))]
    at = lambda u: np.column_stack([np.interp(s[e] + step * u, s, c[:, k]) for k in (0, 1)])       # u: m towards the road
    exists = lambda u: u[(s[e] + step * u >= s[0]) & (s[e] + step * u <= s[-1])]
    u = exists(np.arange(-np.floor(max(reach, 0) / STEP), REACH_IN / STEP + 1) * STEP)
    deep = int(np.ceil(RECESS / STEP))
    if len(u) < deep + 2:
        return None
    pipe = bridge is None and w < PIPE_W
    half = min(w, PIPE_MAX) / 4 if pipe else w / 4     # the middle half: the banks come into the corners of the opening
    P = at(u)
    out = at(u - 2.0) - at(u + 2.0)                    # away from the road
    out /= np.linalg.norm(out, axis=1, keepdims=True) + 1e-9
    lf = np.column_stack([-out[:, 1], out[:, 0]])
    ground = np.max([tz(*(P + b * lf).T) for b in (-half, 0.0, half)], axis=0)
    zb = np.array([ground[i:i + deep + 1].max() for i in range(len(u))])       # the highest one from the face to the dark
    bed = np.interp(s[e] + step * u, s, rv["z"]) - water.DEPTH[rv["kind"]]
    over = zb - bed
    ahead = int(FRONT / STEP)                          # and how much the bed rises in front of the face: a lump of the coarse terrain grid
    lump = np.array([(ground - bed)[max(0, i - ahead):i + 1].max() for i in range(len(u))]) - over
    cost = over + np.maximum(lump, 0)
    good = np.isfinite(over) & (_to_asphalt(wat, P) > ROAD_CLEAR + 1.5) & (np.arange(len(u)) < len(u) - deep)
    if not good.any() or over[good].min() > BED_MAX:
        return None
    good &= over <= BED_MAX
    i = int(np.flatnonzero(good & (cost <= cost[good].min() + 0.1)).max())     # the foot of the slope
    back = exists(np.arange(u[i], u[i] + CREST, STEP))
    Q = at(back)
    zq = np.where(_to_asphalt(wat, Q) > ROAD_CLEAR, tz(*Q.T), np.nan)
    room = np.nanmax(zq) - zb[i] - COVER
    if room < MIN_H:
        return None
    m = Mouth()
    m.P, m.out, m.lf, m.zb = P[i], out[i], lf[i], float(zb[i])
    m.pipe, m.name = pipe, rv["name"]
    m.stone = (bridge.style if bridge is not None else SX.STYLE) == "stone"
    if pipe:                                           # h: over the bed
        m.h = float(min(room, PIPE_MAX * (1 - SILT)))
        m.w, m.cells = m.h / (1 - SILT), 1
    else:
        m.h = float(min(room, BOX_MAX, max(1.0, 0.6 * w)))
        m.w, m.cells = w, max(1, int(np.ceil(w / CELL - 1e-6)))
    m.crown = m.zb + m.h
    m.top = m.crown + COVER
    m.half = max(m.w / 2 + COVER, min(w / 2 + 0.3, 2.2))
    m.wing = min((m.top - m.zb) / SLOPE * 0.9, 3.0)
    high = np.flatnonzero(zq >= m.top - 0.05)
    m.back = float(max(back[high[0]] - u[i] if len(high) else 0.0, RECESS + 0.4))
    m.cut = 0                                          # rows of the ribbon behind the face, or right in front of it: _inlet goes on from there
    while step * (s[e - step * m.cut] - s[e]) > u[i] - 1.0:
        m.cut += 1
    row = e - step * m.cut
    m.water = _inlet(rv, row, at, step * (s[row] - s[e]), u[i], m, wat, tz)
    return m


def _inlet(rv, row, at, u0, u1, m, wat, tz):
    """Water from the last row of the ribbon, at u0, to the dark behind the face, at u1: (left edge, heights, right edge, heights)."""
    v = np.linspace(0, 1, int(np.ceil((u1 - u0 + RECESS) / 0.5)) + 1)[1:]
    u = u0 + v * (u1 - u0 + RECESS + 0.1)
    q = at(u)
    t = at(u - 0.5) - at(u + 0.5)
    t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
    n = np.column_stack([-t[:, 1], t[:, 0]])
    L, R, zl, zr = wat.ribbon(rv, np.array([row]), tz)
    if (L[0] - R[0]) @ n[0] < 0:
        n = -n
    inside = u > u1 - 0.3
    hw = np.where(inside, m.w / 2 - 0.02, (1 - v) * (rv["w"] / 2 + 0.5) + v * m.w / 2)[:, None]
    ground = tz(*q.T)                                  # (the banks cover its edges, as those of the ribbon)
    z1 = m.zb + 0.05
    z = lambda z0: np.r_[z0, np.where(inside, z1, np.fmax((1 - v) * z0 + v * z1, np.fmin(ground + 0.04, max(z0, z1) + 0.3)))]
    return np.vstack([L, q + n * hw]), z(zl[0]), np.vstack([R, q - n * hw]), z(zr[0])


class Mouth:
    """P: middle of the face (plan); out, lf: unit vectors away from the road and to the left of it; zb: height of the bed there;
    w, h, cells: the opening; crown, top: heights of the opening and of the headwall; half: half its width; wing: length of the
    wing walls; back: m to the ground as high as the headwall; cut: rows that the ribbon loses; water: _inlet."""

    def xyz(self, a, b, z):
        """Point a m in front of the face, b m to the left, at the height z."""
        return [*(self.P + a * self.out + b * self.lf), z]

    def parts(self):
        """Headwall, opening and wing walls: parts of structures.py ("wall" has collision)."""
        mat = "stone" if self.stone else "concrete"
        o, l_, up = np.array([*self.out, 0.0]), np.array([*self.lf, 0.0]), np.array([0, 0, 1.0])
        q = lambda *abz: [self.xyz(*p) for p in abz]
        zlow, H, T, C = self.zb - 0.8, self.half, self.top, self.crown
        out, dark = [], []
        solid = [(q((0, -H, T), (0, H, T), (-WALL_T, H, T), (-WALL_T, -H, T)), up)]                     # coping
        solid += [(q((0, b, zlow), (0, b, T), (-WALL_T, b, T), (-WALL_T, b, zlow)), np.sign(b) * l_) for b in (-H, H)]
        if self.pipe:
            out += self._pipe(mat, zlow)
            r = self.w / 2 + 0.02
            dark.append((q((-RECESS, -r, zlow), (-RECESS, r, zlow), (-RECESS, r, C + 0.02), (-RECESS, -r, C + 0.02)), o))
        else:
            edges = np.linspace(-self.w / 2, self.w / 2, self.cells + 1)
            pier = 0.15
            solid.append((q((0, -H, C), (0, H, C), (0, H, T), (0, -H, T)), o))
            solid += [(q((0, a, zlow), (0, b, zlow), (0, b, C), (0, a, C)), o)
                      for a, b in ((-H, edges[0]), (edges[-1], H), *((x - pier, x + pier) for x in edges[1:-1]))]
            for k in range(self.cells):
                a, b = edges[k] + pier * (k > 0), edges[k + 1] - pier * (k < self.cells - 1)
                solid += [(q((0, a, zlow), (-RECESS, a, zlow), (-RECESS, a, C), (0, a, C)), l_),
                          (q((0, b, zlow), (-RECESS, b, zlow), (-RECESS, b, C), (0, b, C)), -l_),
                          (q((0, a, C), (0, b, C), (-RECESS, b, C), (-RECESS, a, C)), -up)]
                dark.append((q((-RECESS, a, zlow), (-RECESS, b, zlow), (-RECESS, b, C), (-RECESS, a, C)), o))
        for sg in (1, -1):                             # wing walls: they go down with the bank
            d = np.array([np.cos(FLARE), sg * np.sin(FLARE)]); n = sg * np.array([d[1], -d[0]])      # n: towards the stream
            a0 = np.array([0.0, sg * H]); a1 = a0 + d * self.wing
            b0, b1 = a0 - n * WALL_T, a1 - n * WALL_T
            z0, z1 = zlow - 0.4, T - self.wing * SLOPE
            v3 = lambda v: v[0] * o + v[1] * l_
            solid += [(q((*a0, z0), (*a1, z0), (*a1, z1), (*a0, T)), v3(n)), (q((*b0, z0), (*b1, z0), (*b1, z1), (*b0, T)), -v3(n)),
                      (q((*a1, z0), (*b1, z0), (*b1, z1), (*a1, z1)), v3(d)), (q((*a0, T), (*a1, z1), (*b1, z1), (*b0, T)), up)]
        out.append((mat, "wall", *SX._quads(solid, tex=1.5)))
        out.append(("culvert_dark", "vis", *SX._quads(dark)))
        return out

    def _pipe(self, mat, zlow):
        """Front of the headwall around a round opening, and the inside of the pipe."""
        r, zc = self.w / 2, self.crown - self.w / 2
        H, up, dn = self.half, self.top - zc, zc - zlow
        corners = np.arctan2([up, up, -dn, -dn], [H, -H, -H, H]) % (2 * np.pi)
        a = np.unique(np.round(np.r_[np.linspace(0, 2 * np.pi, 25)[:-1], corners], 6))
        co, si = np.cos(a), np.sin(a)
        k = np.minimum(H / np.maximum(np.abs(co), 1e-9), np.where(si > 0, up, dn) / np.maximum(np.abs(si), 1e-9))
        loop = lambda depth, rr: np.array([self.xyz(depth, x, zc + y) for x, y in zip(rr * co, rr * si)])
        n = len(a); i = np.arange(n); j = (i + 1) % n
        T = np.vstack([np.column_stack([i, j, n + i]), np.column_stack([j, n + j, n + i])])
        o = np.array([*self.out, 0.0])
        face, tube = np.vstack([loop(0, r), loop(0, k)]), np.vstack([loop(0, r), loop(-RECESS, r)])
        uv = np.column_stack([np.r_[r * co, k * co], np.r_[r * si, k * si]]) / 1.5
        uvt = np.column_stack([np.tile(a * r, 2), np.repeat([0.0, RECESS], n)]) / 1.5
        mid = np.array([*self.P, zc]) - tube[T].mean(1)
        return [(mat, "wall", face, uv, SX._orient(face, T, np.tile(o, (len(T), 1)))),
                (mat, "vis", tube, uvt, SX._orient(tube, T, mid - (mid @ o)[:, None] * o))]

    def earth(self, tz, wat, step=0.4):
        """(positions, triangles) of the earth behind the headwall and beside its wings: level with its top, and down at the sides like
        the banks. Only where it is over the terrain; None if it is nowhere."""
        side = (self.top - self.zb) / SLOPE + 1.0      # columns: across the headwall, and beside it from its ends or from the wings
        a = np.r_[-np.arange(0, self.back + 1.5, step)[::-1] - WALL_T / 2, np.arange(step, self.wing + 1.5, step)]
        out = np.arange(0, side, step)
        off = np.r_[-out[::-1], np.zeros(7), out]
        base = np.r_[np.full(len(out), -1.0), np.linspace(-1, 1, 9)[1:-1], np.ones(len(out))]
        A = np.repeat(a[:, None], len(off), 1)
        front = np.maximum(A, 0)
        B = base * self.half + off + np.where(np.abs(base) == 1, base * (front * np.tan(FLARE) + WALL_T / 2 * (A > 0)), 0.0)
        xy = self.P + A.reshape(-1, 1) * self.out + B.reshape(-1, 1) * self.lf
        ground = tz(*xy.T)
        z = self.top - 0.06 - SLOPE * np.hypot(front, np.maximum(np.abs(B) - self.half, 0)).ravel()
        far = np.isfinite(ground) & (_to_asphalt(wat, xy) > ROAD_CLEAR)
        shown = far & (z > np.nan_to_num(ground, nan=np.inf))
        z = np.where(far, z, np.fmin(z, np.nan_to_num(ground, nan=self.zb) - 0.06))        # (under the ground it goes on, straight)
        na, nb = A.shape
        i, j = np.meshgrid(np.arange(na - 1), np.arange(nb - 1), indexing="ij")
        i = (i * nb + j).ravel()
        T = np.vstack([np.column_stack([i, i + 1, i + nb]), np.column_stack([i + 1, i + nb + 1, i + nb])])
        mid = np.tile(np.abs(base) < 1, na)[T].any(1) & (A.ravel()[T] > 0).any(1)          # between the wings: the way of the water
        T = T[shown[T].any(1) & ~mid]
        if not len(T):
            return None
        used, inv = np.unique(T.ravel(), return_inverse=True)
        pos = np.column_stack([xy, z])[used]
        return pos, SX._orient(pos, inv.reshape(-1, 3), np.tile([0, 0, 1.0], (len(T), 1)))


def water_meshes(mouths):
    """The water from the end of each ribbon into its mouth, like the meshes of water.py ("WATER_river_": build_track joins them)."""
    out = []
    for k, m in enumerate(mouths):
        L, zl, R, zr = m.water
        n = len(L)
        pos = np.vstack([np.column_stack([L, zl]), np.column_stack([R, zr])])
        i = np.arange(n - 1)
        T = np.vstack([np.column_stack([i, n + i, i + 1]), np.column_stack([i + 1, n + i, n + i + 1])])
        out.append((f"WATER_river_culvert_{k}", pos, pos[:, :2] / 8.0, SX._orient(pos, T, np.tile([0, 0, 1.0], (len(T), 1)))))
    return out


def drop(mouths, margin=1.0):
    """f(x, y): True on a mouth and in front of it (no trees, rocks nor fences there)."""
    def f(x, y):
        p = np.column_stack([np.ravel(x), np.ravel(y)])
        hit = np.zeros(len(p), bool)
        for m in mouths:
            a, b = (p - m.P) @ m.out, np.abs((p - m.P) @ m.lf)
            hit |= (a > -m.back - margin) & (a < m.wing + 3.0) & (b < m.half + np.clip(a, 0, m.wing) * np.tan(FLARE) + margin)
        return hit.reshape(np.shape(x))
    return f
