"""Junctions of galleries, covered viaducts and tunnels (structures.py).

Each covered road is made on its own, along all its rows. Where another road joins it, its walls, walkways and pillars crossed the
mouth of the other road, and those of the other road went on to the centreline of the first. Here every road near the junction is a
volume (as wide as its walls and as high as its roof, or its carriageway if it is not covered), and only the surface of the union of
the volumes stays: each part is cut where it is inside another road. The corner fills of the junction (build_track.py) are volumes
too, with their own walkway, wall and roof (corner_parts).

Where two roofs or two slabs coincide, one of them has to stay: that of the main road (the one that goes through) over that of the
road that ends on it, and that of any road over that of a corner.

    J = Junctions(strokes, fillets)     # after resolve_junctions
    J.trim(st, parts)                   # parts of one road, cut
    J.hit(st, p)                        # is there another road here? (pillars, lights, portals)
    J.corner_parts(ground)              # walkways, walls and roofs of the corners
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

NODE = 15.0          # m from the end of a road to the road it joins (as in build_track.find_main)
LEVEL = 3.0          # m of height between two roads that meet
ZONE = 3.0           # m between the walls of two roads up to which one can cut the other
OPEN_W = 0.25        # m free beside the carriageway of a road that is not covered
OPEN_H = 4.6         # headroom over it: above, the wall of the gallery it enters stays as a lintel
CORNER_H = 5.0       # flat roof over the corner of a junction between two tunnels
TOL = 0.2            # m: triangles smaller than this are cut in a straight line
SEAM = 0.05          # m a vault goes into the other one, so that no slit is left between them


# ------------------------------------------------------------------------------------------- volumes
class Road:
    """The stretch of a road next to a junction, as a volume."""

    def __init__(self, st, rows, ground=None):
        import structures as SX
        self.st, self.rows = st, rows
        self.tree = cKDTree(st.xy[rows])
        kind = np.zeros(len(st.xy), np.int8)                 # 0 not covered, 1 flat roof, 2 vault
        for s_ in st.structs:
            if s_.kind in ("gallery", "cbridge", "tunnel"):
                kind[s_.i0:s_.i1 + 1] = 2 if s_.kind == "tunnel" else 1
        self.kind = kind
        self.over = np.zeros((2, len(st.xy)))                # m the roof sticks out of the walls, right and left
        for s_ in st.structs:
            if ground is not None and s_.kind in ("gallery", "cbridge"):
                hill = SX.hill_side(s_, ground) if s_.kind == "gallery" and not SX.covered_road(s_) else 0
                for k, side in enumerate((-1, 1)):
                    self.over[k, s_.i0:s_.i1 + 1] = 0.5 if not hill else 0.4 if side == hill else 0.6
        self.wt = SX.tunnel_width(st)
        self.w = np.where(kind > 0, self.wt, st.hwv + OPEN_W)
        self.spring = SX.T_WALL_H + SX.T_KERB                # height where the vault starts
        self.rise = SX.T_CROWN - self.spring
        self.flat = SX.G_ROOF
        self.half = None                                     # (road, side): only on that side of the other road
        lo, hi = st.xy[rows].min(0) - self.wt - 2, st.xy[rows].max(0) + self.wt + 2
        self.box = (*lo, *hi)

    def frame(self, q):
        """(nearest row, distance to the side (+ left), m past the ends of the stretch (negative = between them), height of the centreline, of the
        surface) at the points q (n, 2)."""
        st = self.st
        j = self.rows[self.tree.query(q)[1]]
        al = ((q - st.xy[j]) * st.t[j]).sum(1)
        s = st.s[j] + al
        past = np.maximum(st.s[self.rows[0]] - s, s - st.s[self.rows[-1]])
        j2 = np.clip(j + np.where(al >= 0, 1, -1), 0, len(st.xy) - 1)
        ds = np.abs(st.s[j2] - st.s[j])
        w = np.where(ds > 1e-6, np.clip(np.abs(al) / np.maximum(ds, 1e-6), 0, 1), 0.0)
        # between two rows, as the meshes: straight from one to the other
        c = st.xy[j] * (1 - w)[:, None] + st.xy[j2] * w[:, None]
        lf = st.left[j] * (1 - w)[:, None] + st.left[j2] * w[:, None]
        la = ((q - c) * lf).sum(1) / np.maximum((lf * lf).sum(1), 1e-9)
        lc = np.clip(la, -st.hwv[j], st.hwv[j])
        zc = st.lat_z(j, np.zeros(len(j))) * (1 - w) + st.lat_z(j2, np.zeros(len(j))) * w
        zs = st.lat_z(j, lc) * (1 - w) + st.lat_z(j2, lc) * w
        return j, la, past, zc, zs

    def _side(self, d, q):
        if self.half is not None:
            o, side = self.half
            d = np.minimum(d, side * o.frame(q)[1])
        return d

    def plan(self, q, width="wall"):
        """m inside the road in plan (negative = outside), up to its walls or only its carriageway."""
        j, la, past, _, _ = self.frame(q)
        w = self.w[j] if width == "wall" else self.st.hwv[j]
        return self._side(np.minimum(w - np.abs(la), -past), q)

    def depth(self, P, up=0.0, down=0.25, eaves=None):
        """m inside the volume (n, 3); up: m added to a flat roof; down: m of it under the surface; eaves: points for which the
        width is that of the roof."""
        j, la, past, zc, zs = self.frame(P[:, :2])
        a, h = np.abs(la), P[:, 2] - zc
        if eaves is not None:
            a = a - np.where(eaves, self.over[(la > 0).astype(int), j], 0.0)
        d = np.minimum(self.w[j] - a, np.where(self.kind[j] == 1, self.flat, OPEN_H) + up - h)
        v = self.kind[j] == 2
        if v.any():
            r = np.hypot(a[v] / self.wt, np.maximum(h[v] - self.spring, 0) / self.rise)
            d[v] = np.where(h[v] > self.spring, (1 - r) * min(self.wt, self.rise), self.wt - a[v])
        d = np.minimum(d, P[:, 2] - zs + down)
        return self._side(np.minimum(d, -past), P[:, :2])


class Corner:
    """A corner fill of the junction, as a volume: covered (with a walkway) if the two roads it joins are."""

    def __init__(self, f, covered, roof, roads):
        import structures as SX
        P = np.asarray(f["poly"], float)
        P = P[np.r_[True, np.linalg.norm(np.diff(P, axis=0), axis=1) > 1e-3]]
        if np.linalg.norm(P[0] - P[-1]) < 1e-3:
            P = P[:-1]
        self.f, self.P, self.z, self.covered, self.roof = f, P, f["zfun"], covered, roof
        self.w = SX.T_WALK if covered else OPEN_W
        from matplotlib.path import Path as MPath
        self.path = MPath(np.vstack([P, P[:1]]), closed=True)
        m = SX.T_WALK + 3.0
        self.box = (*(P.min(0) - m), *(P.max(0) + m))
        mid = (P + np.roll(P, -1, axis=0)) / 2
        self.free = np.max([v.plan(mid, "road") for v in roads], axis=0) < -0.01      # sides that are not the edge of a road

    def plan(self, q, width="wall"):
        a, d = self.P, np.roll(self.P, -1, axis=0) - self.P
        u = np.clip(((q[:, None] - a) * d).sum(2) / ((d * d).sum(1) + 1e-12), 0, 1)
        r = np.linalg.norm(q[:, None] - (a + u[..., None] * d), axis=2).min(1)
        r = np.where(self.path.contains_points(q), r, -r)
        return r + self.w if width == "wall" else r

    def beside(self, q, inside):
        """As plan(q, "road") for points beside one of the roads, where its edge is also that of the fill: distance to the free
        edge of the fill only. inside: the points a little further from the road, that say if there is fill there."""
        a, d = self.P[self.free], (np.roll(self.P, -1, axis=0) - self.P)[self.free]
        if not len(a):
            return np.full(len(q), -9.0)
        u = np.clip(((q[:, None] - a) * d).sum(2) / ((d * d).sum(1) + 1e-12), 0, 1)
        r = np.linalg.norm(q[:, None] - (a + u[..., None] * d), axis=2).min(1)
        return np.where(self.path.contains_points(inside), r, -r)

    def depth(self, P, up=0.0, down=0.25):
        h = P[:, 2] - self.z(P[:, :2])
        return np.minimum(np.minimum(self.plan(P[:, :2]), self.roof + up - h), h + down)


# ------------------------------------------------------------------------------------------- cutting
def _halve(P, g):
    """Triangles P (n, 3, k) cut in a straight line where g (n, 3) goes through 0; the part with g > 0 stays."""
    n = (g > 0).sum(1)
    out = [P[n == 3]]
    for cnt in (1, 2):
        m = n == cnt
        if not m.any():
            continue
        p, v = P[m], g[m]
        first = np.argmax(v > 0, axis=1) if cnt == 1 else np.argmin(v > 0, axis=1)     # the vertex alone on its side
        k = (first[:, None] + np.arange(3)) % 3
        i = np.arange(len(p))[:, None]
        p, v = p[i, k], v[i, k]
        cut = lambda a, b: p[:, a] + (v[:, a] / (v[:, a] - v[:, b]))[:, None] * (p[:, b] - p[:, a])
        ab, ac = cut(0, 1), cut(0, 2)
        if cnt == 1:
            out.append(np.stack([p[:, 0], ab, ac], 1))
        else:
            out += [np.stack([ab, p[:, 1], p[:, 2]], 1), np.stack([ab, p[:, 2], ac], 1)]
    return np.concatenate(out)


def cut(P, U, T, depth, box, which=None, keep_in=False):
    """Takes away from a mesh what is inside a volume: depth(points, normals) > 0 (or what is outside, with keep_in). box: (x0, y0,
    x1, y1) around the volume, which: triangles that can be cut. The rest of the triangles stay as they were."""
    T = np.asarray(T)
    tri = P[T]
    lo, hi = tri[:, :, :2].min(1), tri[:, :, :2].max(1)
    near = (hi[:, 0] > box[0]) & (lo[:, 0] < box[2]) & (hi[:, 1] > box[1]) & (lo[:, 1] < box[3])
    if which is not None:
        near &= which
        if keep_in:
            T = T[which]; near = near[which]
    if keep_in and not near.all():
        T = T[near]; near = near[near]
    if not near.any():
        return P, U, T
    work = np.concatenate([P[T[near]], U[T[near]]], axis=2)             # position and uv together
    sign = 1.0 if keep_in else -1.0
    fn = np.cross(work[:, 1, :3] - work[:, 0, :3], work[:, 2, :3] - work[:, 0, :3])
    nrm = fn / (np.linalg.norm(fn, axis=1, keepdims=True) + 1e-12)
    src = np.arange(len(work))                                          # original triangle of each piece
    touched = np.zeros(len(work), bool)
    done, dsrc = [], []
    for _ in range(12):
        if not len(work):
            break
        c = work[:, :, :3].mean(1)
        r = np.linalg.norm(work[:, :, :3] - c[:, None], axis=2).max(1)
        g = sign * depth(c, nrm[src])
        sure = np.abs(g) > 1.25 * r + 0.05
        touched[src[sure & (g < 0)]] = True
        done.append(work[sure & (g > 0)]); dsrc.append(src[sure & (g > 0)])
        leaf = ~sure & (r < TOL)
        if leaf.any():
            w, s_ = work[leaf], src[leaf]
            g3 = sign * depth(w[:, :, :3].reshape(-1, 3), np.repeat(nrm[s_], 3, axis=0)).reshape(-1, 3)
            touched[s_[(g3 <= 0).any(1)]] = True
            whole = (g3 > 0).all(1)
            done.append(w[whole]); dsrc.append(s_[whole])
            part = _halve(w[~whole], g3[~whole])
            done.append(part); dsrc.append(np.full(len(part), -1))
        rest = ~sure & ~leaf
        w, s_ = work[rest], src[rest]
        # along the longest side: the pieces do not get thinner
        e = np.linalg.norm(w[:, [1, 2, 0], :3] - w[:, :, :3], axis=2).argmax(1)
        i = np.arange(len(w))
        a, b, o = w[i, e], w[i, (e + 1) % 3], w[i, (e + 2) % 3]
        mid = (a + b) / 2
        work = np.concatenate([np.stack([a, mid, o], 1), np.stack([mid, b, o], 1)])
        src = np.concatenate([s_, s_])
    if len(work):
        done.append(work); dsrc.append(src)
    if not touched.any():
        return P, U, T
    idx = np.flatnonzero(near)
    stay = np.ones(len(T), bool); stay[idx[touched]] = False
    done, dsrc = np.concatenate(done), np.concatenate(dsrc)
    soup = done[(dsrc < 0) | touched[dsrc]]
    e1, e2 = soup[:, 1, :3] - soup[:, 0, :3], soup[:, 2, :3] - soup[:, 0, :3]
    soup = soup[np.linalg.norm(np.cross(e1, e2), axis=1) > 1e-6]
    old = T[stay]
    used, inv = np.unique(old.ravel(), return_inverse=True)
    vert, vi = np.unique(np.round(soup.reshape(-1, 5), 4), axis=0, return_inverse=True)
    return (np.vstack([P[used], vert[:, :3]]), np.vstack([U[used], vert[:, 3:]]),
            np.vstack([inv.reshape(-1, 3), vi.reshape(-1, 3) + len(used)]).astype(int))


# ------------------------------------------------------------------------------------------- junctions
def _collinear(a, ia, b, ib):
    """Two roads that end at the same point and go on one into the other."""
    ta = a.t[ia] * (1 if ia > len(a.xy) // 2 else -1); tb = b.t[ib] * (1 if ib < len(b.xy) // 2 else -1)
    return float(ta @ tb) > np.cos(np.radians(45))


def _flat(n):
    return np.abs(n[:, 2]) > 0.95


class Junctions:
    def __init__(self, strokes, fillets=(), ground=None):
        import structures as SX
        self.SX, self.ground = SX, ground
        self.cuts = {id(st): [] for st in strokes}            # road -> [(volume, rank)]: "main", "side" or "corner"
        self.corners = []                                     # (Corner, [roads of the junction], [main, side], rows of the side road)
        self.pairs = []
        covered = lambda st, i: any(s_.kind in ("gallery", "cbridge", "tunnel") and s_.i0 <= i <= s_.i1 for s_ in st.structs)
        if not any(s_.kind in ("gallery", "cbridge", "tunnel") for st in strokes for s_ in st.structs):
            return
        seen = set()
        for st in strokes:
            for k, nd in enumerate(st.ends):
                if not isinstance(nd, int):
                    continue
                i = 0 if k == 0 else len(st.xy) - 1
                for o in strokes:
                    if o is st:
                        continue
                    d, j = o.tree.query(st.xy[i])
                    if d > NODE or abs(float(o.z[j] - st.z[i])) > LEVEL:
                        continue
                    ends = not 8 < j < len(o.xy) - 9
                    if ends and _collinear(st, i, o, j):
                        continue
                    if ends and (o.hw, o.s[-1], -o.id) < (st.hw, st.s[-1], -st.id):
                        continue                                # it is the main one: the pair comes from the other
                    if (st.id, k, o.id) in seen:
                        continue
                    seen.add((st.id, k, o.id))
                    self._pair(o, int(j), st, i, ends, covered)
        for f in fillets:
            if "join" in f:
                self._corner(f, strokes)

    def _zone(self, a, ia, b):
        """Rows of a, from ia on, that can touch b."""
        reach = self.SX.tunnel_width(a) + self.SX.tunnel_width(b) + ZONE
        near = b.tree.query(a.xy)[0] < reach
        i0 = i1 = ia
        while i0 > 0 and near[i0 - 1]:
            i0 -= 1
        while i1 < len(near) - 1 and near[i1 + 1]:
            i1 += 1
        return np.arange(i0, i1 + 1)

    def _pair(self, main, jm, side, i, ends, covered):
        rm, rs = self._zone(main, jm, side), self._zone(side, i, main)
        if not (any(covered(main, r) for r in rm) or any(covered(side, r) for r in rs)):
            return
        vm, vs = Road(main, rm, self.ground), Road(side, rs, self.ground)
        if not ends:
            # the side road starts on the centreline of the main one: it opens its wall only on the side it leaves by
            out = rs[-1] if i == rs[0] else rs[0]
            vs.half = (vm, float(np.sign(vm.frame(side.xy[[out]])[1][0])) or 1.0)
        self.cuts[id(main)].append((vs, "side")); self.cuts[id(side)].append((vm, "main"))
        self.pairs.append((main, side, i, vm, vs))

    def _corner(self, f, strokes):
        side, i, main = f["join"]
        pair = next((p for p in self.pairs if {id(p[0]), id(p[1])} == {id(main), id(side)}
                     and np.linalg.norm(p[1].xy[p[2]] - side.xy[i]) < 2 * NODE), None)
        if pair is None:
            return
        _, _, _, va, vb = pair
        P = np.asarray(f["poly"], float)
        kinds = []
        for v in (va, vb):                                    # how each road is where its edge meets the fill
            j = v.frame(P)[0]
            d = np.abs(v.plan(P, "road"))
            kinds.append(v.kind[j[d < 0.3]] if (d < 0.3).any() else v.kind[j[[int(d.argmin())]]])
        covered = all((k > 0).all() for k in kinds)
        roof = OPEN_H if not covered else CORNER_H if all((k == 2).all() for k in kinds) else self.SX.G_ROOF
        c = Corner(f, covered, roof, (va, vb))
        near = [st for st in (va.st, vb.st)]
        for a, b, _, xa, xb in self.pairs:                    # other roads of the same junction
            if (a in near) != (b in near):
                near.append(b if a in near else a)
        near = [st for n_, st in enumerate(near) if st not in near[:n_]]
        for st in near:
            self.cuts[id(st)].append((c, "corner"))
        self.corners.append((c, near, (va, vb), all((k == 2).all() for k in kinds)))

    # ---------------------------------------------------------------- roads
    def trim(self, st, parts):
        """Parts (material, role, pos, uv, tris) of a road without what is inside the others of its junctions."""
        cuts = self.cuts.get(id(st))
        if not cuts:
            return parts
        out = []
        for mat, role, P, U, T in parts:
            for v, rank in cuts:
                if not len(T):
                    break
                if role == "road":
                    P, U, T = self._walk(st, P, U, T, v, rank)
                elif rank == "main":
                    # nothing of the side road stays under the main one's carriageway nor over its flat roof
                    P, U, T = cut(P, U, T, lambda q, n, v=v: self._under(v, q, n), v.box)
                else:
                    # the roof and the bottom of the slab stay: those of the other road stop at this one
                    P, U, T = cut(P, U, T, lambda q, n, v=v: np.where(_flat(n), v.depth(q, up=-0.3), v.depth(q, up=0.05)) - SEAM, v.box)
            if len(T):
                out.append((mat, role, P, U, T))
        return out

    @staticmethod
    def _under(v, q, n):
        """Depth in a road for the parts that give way to it: nothing of them under its carriageway nor over its flat roof."""
        return v.depth(q, up=2.0, down=1.8, eaves=_flat(n) & (q[:, 2] > v.frame(q[:, :2])[3] + 3.0)) - SEAM

    def _walk(self, st, P, U, T, v, rank):
        """The walkway ends at the carriageway of the other road; that of the side road, at the walkway of the main one, and
        only its kerb goes on to the carriageway."""
        tri = P[T]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        kerb = np.abs(n[:, 2]) < 0.5 * np.linalg.norm(n, axis=1)
        own = Road(st, np.arange(len(st.xy)))
        level = lambda q: 1.5 - np.abs(q[:, 2] - (v.frame(q[:, :2])[4] if isinstance(v, Road) else v.z(q[:, :2])))

        def road(q):
            if rank != "corner":
                return v.plan(q[:, :2], "road")
            # the edge of the fill is that of the road: is there fill 5 cm further? And its tip is too thin to be found that way
            j, la, *_ = own.frame(q[:, :2])
            move = np.where(np.abs(la) - st.hwv[j] < 0.05, 0.05, 0.0) * np.sign(la)
            return np.maximum(v.beside(q[:, :2], q[:, :2] + move[:, None] * st.left[j]),
                              0.8 - np.linalg.norm(q[:, :2] - v.f["center"], axis=1))
        P, U, T = cut(P, U, T, lambda q, n_: np.minimum(road(q), level(q)), v.box, which=kerb)
        tri = P[T]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        top = np.abs(n[:, 2]) >= 0.5 * np.linalg.norm(n, axis=1)

        def wide(q):
            d = road(q)
            return np.where(v.kind[v.frame(q[:, :2])[0]] > 0, v.plan(q[:, :2]), d) if rank == "main" else d
        return cut(P, U, T, lambda q, n_: np.minimum(wide(q), level(q)), v.box, which=top)

    def hit(self, st, p, pad=0.35, rank=None):
        """True if the point p (x, y, z) is inside another road (or less than pad m from it)."""
        q = np.asarray(p, float)[None]
        return any(v.box[0] < q[0, 0] < v.box[2] and v.box[1] < q[0, 1] < v.box[3] and v.depth(q)[0] > -pad
                   for v, r in self.cuts.get(id(st), ()) if rank is None or r == rank)

    def mouths(self, st):
        """{side: rows whose wall is open because another road comes in there}."""
        out = {}
        for side in (1, -1):
            m = np.zeros(len(st.xy), bool)
            q = np.column_stack([st.xy + side * self.SX.tunnel_width(st) * st.left, st.z + 1.5])
            for v, _ in self.cuts.get(id(st), ()):
                near = np.flatnonzero((q[:, 0] > v.box[0]) & (q[:, 0] < v.box[2]) & (q[:, 1] > v.box[1]) & (q[:, 1] < v.box[3]))
                if len(near):
                    m[near[v.depth(q[near]) > -1.0]] = True
            out[side] = m
        return out

    def jambs(self, st, s_, sides):
        """Pillars (point, row) at both sides of the opening where a road that is not covered comes in."""
        out = []
        opens = [v for v, _ in self.cuts.get(id(st), ()) if (isinstance(v, Corner) and not v.covered) or
                 (isinstance(v, Road) and (v.kind[v.rows] == 0).any())]
        every = [v for v, _ in self.cuts.get(id(st), ())]
        if not opens:
            return out
        s = np.arange(st.s[s_.i0], st.s[s_.i1], 0.1)
        for side in sides:
            o = side * (self.SX.tunnel_width(st) + 0.15)
            line = st.xy[s_.rows] + o * st.left[s_.rows]
            q = np.column_stack([np.interp(s, st.s[s_.rows], line[:, c]) for c in (0, 1)] + [np.interp(s, st.s[s_.rows], st.z[s_.rows]) + 1.5])
            most = np.full(len(q), -9.0); free = np.zeros(len(q), bool)
            for v in every:
                near = np.flatnonzero((q[:, 0] > v.box[0]) & (q[:, 0] < v.box[2]) & (q[:, 1] > v.box[1]) & (q[:, 1] < v.box[3]))
                if not len(near):
                    continue
                d = v.depth(q[near])
                if v in opens:
                    ok = d > 0
                    if isinstance(v, Road):
                        ok &= v.kind[v.frame(q[near, :2])[0]] == 0
                    free[near[ok]] = True
                most[near] = np.maximum(most[near], d)
            inside = most > -0.3                              # half of the pillar
            for c in np.flatnonzero(np.diff(inside.astype(int))):
                a, b = (c, c + 1) if inside[c + 1] else (c + 1, c)        # a: the one that stays out
                if free[max(0, c - 8):c + 10].any():
                    out.append((q[a, :2], int(np.searchsorted(st.s, s[a]))))
        return out

    # ---------------------------------------------------------------- corners
    def corner_parts(self, ground):
        """Walkway, wall (or parapet and pillars) and roof of each covered corner, and the kerb of those that are not."""
        import contourpy
        SX, out = self.SX, []
        for c, roads, (va, vb), bored in self.corners:
            vols = [v for st in roads for v in self._volumes(st, c)]
            G = np.arange(c.box[0], c.box[2] + 0.2, 0.2), np.arange(c.box[1], c.box[3] + 0.2, 0.2)
            X, Y = np.meshgrid(*G)
            D = c.plan(np.column_stack([X.ravel(), Y.ravel()]), "road").reshape(X.shape)
            gen = contourpy.contour_generator(*G, D)

            def ring(off):
                """Outline of the fill off m outside it, a point every 0.25 m."""
                if off == 0:
                    ls = [np.vstack([c.P, c.P[:1]])]
                else:
                    ls = [np.asarray(l_) for l_ in gen.lines(-off)]
                for l_ in ls:
                    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(l_, axis=0), axis=1))]
                    if s[-1] < 1:
                        continue
                    u = np.linspace(0, s[-1], max(4, int(np.ceil(s[-1] / 0.25))) + 1)
                    yield np.column_stack([np.interp(u, s, l_[:, k]) for k in (0, 1)]), u

            def sheet(off, h0, h1, inwards, tex=3.0):
                """Vertical wall off m outside the fill, between h0 and h1 m over its surface."""
                for L, u in ring(off):
                    z = c.z(L); n = len(L)
                    P = np.vstack([np.column_stack([L, z + h0]), np.column_stack([L, z + h1])])
                    U = np.vstack([np.column_stack([np.full(n, 0.0), u]), np.column_stack([np.full(n, h1 - h0), u])]) / tex
                    i = np.arange(n - 1)
                    T = np.vstack([np.column_stack([i, i + 1, n + i]), np.column_stack([i + 1, n + i + 1, n + i])])
                    t = np.gradient(L, axis=0)
                    o = np.column_stack([t[:, 1], -t[:, 0]]) / (np.linalg.norm(t, axis=1, keepdims=True) + 1e-9)
                    o *= np.where(c.plan(L + 0.05 * o, "road") > c.plan(L - 0.05 * o, "road"), 1.0, -1.0)[:, None]    # inwards
                    m = T[:, 0] % n
                    yield P, U, SX._orient(P, T, np.column_stack([o[m] * (1 if inwards else -1), np.zeros(len(m))]))

            def slab(a, b, h, up, tex=3.0):
                """Flat face h m over the fill, from a to b m outside its edge (a None: also inside)."""
                x, y = np.meshgrid(np.arange(c.box[0], c.box[2] + 1, 1.0), np.arange(c.box[1], c.box[3] + 1, 1.0))
                q = np.column_stack([x.ravel(), y.ravel()]); r, k = x.shape
                i = (np.arange(r - 1)[:, None] * k + np.arange(k - 1)).ravel()
                T = np.vstack([np.column_stack([i, i + 1, i + k + 1]), np.column_stack([i, i + k + 1, i + k])])
                P = np.column_stack([q, c.z(q) + h])
                T = T if up else T[:, ::-1]
                m = cut(P, q / tex, T, lambda p, n: c.plan(p[:, :2], "road") + b, c.box, keep_in=True)
                return m if a is None else cut(*m, lambda p, n: c.plan(p[:, :2], "road") + a, c.box)

            new = []                                         # (material, role, mesh)
            walk = [("tunnel_walk", "road", m) for m in sheet(0.0, -0.1, SX.T_KERB, True)]
            wall_mat = "tunnel" if bored else "gallery"
            if c.covered:
                W = SX.T_WALK
                walk.append(("tunnel_walk", "road", slab(0.0, W, SX.T_KERB, True)))
                # under the asphalt: the fill does not touch the carriageways, and in a tunnel there is no ground behind the slit
                out.append(("tunnel_walk", "vis", *slab(None, W, -0.15, True)))
                solid = self._solid(c, (va, vb), ground)
                if solid:
                    new += [(wall_mat, "wall", m) for m in sheet(W, SX.T_KERB, c.roof, True)]
                    if not bored:
                        new += [("concrete", "wall", m) for m in sheet(W, -SX.G_UNDER, SX.T_KERB, False)]
                else:
                    top = SX.T_KERB + 1.0
                    new += [(wall_mat, "wall", m) for m in sheet(W, SX.T_KERB, top, True)]
                    new += [(wall_mat, "wall", m) for m in sheet(W + 0.3, -SX.G_UNDER, top, False)]
                    new.append((wall_mat, "wall", slab(W, W + 0.3, top - 0.015, True)))     # under the parapets it meets
                if bored:
                    new.append((wall_mat, "wall", slab(None, W, c.roof, False)))
                else:
                    new.append((wall_mat, "wall", slab(None, W + 0.6, c.roof, False)))
                    new.append((wall_mat, "wall", slab(None, W + 0.6, c.roof + SX.G_SLAB, True)))
                    new += [(wall_mat, "wall", m) for m in sheet(W + 0.6, c.roof, c.roof + SX.G_SLAB, False)]
                    new.append(("concrete", "wall", slab(None, W + (0.0 if solid else 0.3), -SX.G_UNDER, False)))
            for mat, role, (P, U, T) in new:
                for v in vols:
                    if len(T):
                        P, U, T = cut(P, U, T, lambda q, n, v=v: self._under(v, q, n), v.box)
                if len(T):
                    out.append((mat, role, P, U, T))
            for mat, role, (P, U, T) in walk:
                if c.covered:
                    top = len(walk) > 1 and (P, U, T) is walk[-1][2]
                    for v in vols:
                        if len(T):
                            P, U, T = cut(P, U, T, lambda q, n, v=v: v.plan(q[:, :2], "wall") - 0.005 if top else v.plan(q[:, :2], "road") + 0.02, v.box)
                    for o in self._others(c):
                        if len(T):
                            P, U, T = cut(P, U, T, lambda q, n, v=o: v.plan(q[:, :2], "road") - 0.005, v.box)
                    if len(T):
                        out.append((mat, role, P, U, T))
                    continue
                # not covered: only the end of the walkway of the gallery that the fill cuts
                for v in vols:
                    q = np.column_stack([P, U])
                    strip = lambda p, n, v=v: np.where(v.kind[v.frame(p[:, :2])[0]] > 0, v.plan(p[:, :2], "wall"), -9.0)
                    P2, U2, T2 = cut(q[:, :3], q[:, 3:], T, strip, v.box, keep_in=True)
                    for o in vols:
                        if len(T2):
                            P2, U2, T2 = cut(P2, U2, T2, lambda p, n, o=o: o.plan(p[:, :2], "road") + 0.02, o.box)
                    if len(T2):
                        out.append((mat, role, P2, U2, T2))
            if c.covered and not self._solid(c, (va, vb), ground):
                out += self._pillars(c, vols, ring)
        return out + self._curtains()

    def _volumes(self, st, c):
        """Whole width of a road next to a corner (without the side limits of trim)."""
        d = np.linalg.norm(st.xy - c.P.mean(0), axis=1)
        rows = np.flatnonzero(d < np.linalg.norm(c.P - c.P.mean(0), axis=1).max() + 12)
        if not len(rows):
            return []
        i = int(d.argmin())
        while len(rows) and (np.diff(rows) > 1).any():      # only the stretch beside the corner
            runs = np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)
            rows = next(r for r in runs if i in r)
        return [Road(st, rows, self.ground)]

    def _others(self, c):
        return [o for o, *_ in self.corners if o is not c and o.box[0] < c.box[2] and o.box[2] > c.box[0]
                and o.box[1] < c.box[3] and o.box[3] > c.box[1]]

    def _solid(self, c, vols, ground):
        """Wall instead of parapet: a tunnel, a side against the hill, or ground over the road behind it."""
        m = c.P.mean(0)[None]
        for v in vols:
            j, la, *_ = v.frame(m)
            s_ = next((q for q in v.st.structs if q.i0 <= j[0] <= q.i1 and q.kind in ("gallery", "cbridge", "tunnel")), None)
            if s_ is None or s_.kind == "tunnel" or (s_.kind == "gallery" and not self.SX.covered_road(s_)
                                                    and np.sign(la[0]) == self.SX.hill_side(s_, ground)):
                return True
        return False

    def _pillars(self, c, vols, ring):
        out = []
        SX = self.SX
        for L, u in ring(SX.T_WALK + 0.15):
            P = np.column_stack([L, c.z(L) + 1.5])
            d = np.max([v.depth(P) for v in vols], axis=0)
            for r in np.split(np.arange(len(L)), np.flatnonzero(np.diff((d < -0.3).astype(int))) + 1):
                if d[r[0]] >= -0.3 or u[r[-1]] - u[r[0]] < 1.0:
                    continue
                n = max(1, int(round((u[r[-1]] - u[r[0]]) / SX.G_PILLAR_EVERY)))
                for k in range(n):
                    i = r[int((k + 0.5) / n * len(r))]
                    t = L[min(i + 1, len(L) - 1)] - L[max(i - 1, 0)]; t /= np.linalg.norm(t) + 1e-9
                    z = float(c.z(L[[i]])[0])
                    out.append(("gallery", "wall", *SX._box(L[i], t, np.array([-t[1], t[0]]), 0.3, 0.25, z + SX.T_KERB + 1.0, z + c.roof)))
        return out

    def _curtains(self):
        """Where a tunnel ends in a gallery, the wall over the roof of the gallery up to the vault."""
        SX, out = self.SX, []
        for main, side, i, vm, vs in self.pairs:
            if vs.half is None or not (vs.kind[vs.rows] == 2).any() or not (vm.kind[vm.rows] == 1).any():
                continue
            sd, r = vs.half[1], vm.rows
            L = main.xy[r] + sd * vm.wt * main.left[r]
            z = main.lat_z(r, 0.0) + SX.G_ROOF
            n = len(r); k = np.arange(n - 1)
            P = np.vstack([np.column_stack([L, z]), np.column_stack([L, z + SX.T_CROWN - SX.G_ROOF + 0.3])])
            T = np.vstack([np.column_stack([k, k + 1, n + k]), np.column_stack([k + 1, n + k + 1, n + k])])
            T = SX._orient(P, T, np.column_stack([np.tile(sd * main.left[r][k], (2, 1)), np.zeros(2 * (n - 1))]))
            U = np.column_stack([np.tile(main.s[r], 2), P[:, 2]]) / 3.0
            P, U, T = cut(P, U, T, lambda q, n_, v=vs: np.where(v.kind[v.frame(q[:, :2])[0]] == 2, v.depth(q), -1.0) + SEAM, vs.box, keep_in=True)
            if len(T):
                out.append(("tunnel", "vis", P, U, T))
        return out
