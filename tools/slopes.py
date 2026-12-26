"""Cut and fill slope faces next to the roads.

The terrain carries the orthophoto projected from above: on a steep face it looks stretched and CSP puts grass on
it. Here the very steep terrain triangles that the road has moved (cut or fill: the final terrain differs from the
natural one by more than `moved` m) and that form a patch next to the carriageway go to a mesh of their own (same
vertices, no gaps) with UV along the road and in height (u = s, v = z: not stretched), a grey cement / rock facing
with the average brightness of the block's orthophoto (it does not stand out like a pasted texture), and out of
GRASS_MATERIALS. Natural steep hillsides keep the orthophoto. The geometry does not change.

Config (optional): SLOPES = dict(slope=1.1, rock=1.6, reach=40, moved=1.0, earth="Ground109", rock_tex="Rock058") or
SLOPES = None to skip it.
"""
from __future__ import annotations

import sys

import numpy as np
from scipy.spatial import cKDTree

import mapcfg as M

_T = getattr(M.C, "SLOPES", {})          # old name TALUD: mapcfg.RENAMED
ON = _T is not None
_T = _T or {}
SLOPE = float(_T.get("slope", 1.1))       # tan: from ~48° the face is a cut/fill slope (before 37°: it showed on normal hillsides)
ROCK = float(_T.get("rock", 1.6))         # tan: from ~58° it is rock
MOVED = float(_T.get("moved", 1.0))       # m the road must have moved the terrain (cut or fill)
SEED = 8.0                                # m from the carriageway edge where a slope patch starts
REACH = float(_T.get("reach", 40.0))      # m from the centreline
TEX_EARTH = _T.get("earth", "Ground109")
TEX_ROCK = _T.get("rock_tex", "Rock058")
TILE = 4.0                                # m per texture repetition
ABOVE_WALL = 25.0                         # m above a retaining wall that are still hillside (not a rock face)
ROCK_TAN = 0.9                            # natural rock: from 42 degrees it goes to its own mesh
ROCK_REACH = 80.0                         # m from the road; further away the photo, with the grain of rock, looks better
ROCK_STEEP, ROCK_PATCH = 1.1, 40.0        # a patch needs this many m2 steeper than that
WALL_GROW = 5                             # rows (10 m) that this hillside extends beyond each end of the wall


def cut_by(pos, uv, tris, v):
    """Cuts the triangles along the line v = 0 (one value per vertex): (vertices, uv, triangles with v > 0, the others).
    The new vertices are on the edges, in the same place for the two triangles of each edge: no gaps."""
    s = v > 0
    k = s[tris].sum(1)
    inn, out = [tris[k == 3]], [tris[k == 0]]
    for want, a, b in ((1, inn, out), (2, out, inn)):      # one vertex apart from the other two
        t = tris[k == want]
        if not len(t):
            continue
        lone = (s[t] if want == 1 else ~s[t]).argmax(1)
        t = np.take_along_axis(t, (lone[:, None] + np.arange(3)) % 3, 1)
        new = []
        for e in (1, 2):
            p, q = np.minimum(t[:, 0], t[:, e]), np.maximum(t[:, 0], t[:, e])
            f = np.clip(v[p] / (v[p] - v[q]), 0.02, 0.98)[:, None]
            new.append(np.arange(len(t)) + len(pos))
            pos, uv = np.vstack([pos, pos[p] * (1 - f) + pos[q] * f]), np.vstack([uv, uv[p] * (1 - f) + uv[q] * f])
        m, n = new
        a.append(np.column_stack([t[:, 0], m, n]))
        b += [np.column_stack([m, t[:, 1], t[:, 2]]), np.column_stack([m, t[:, 2], n])]
    return pos, uv, np.vstack(inn), np.vstack(out)


class Faces:
    def __init__(self, strokes, natural=None, rock=None, keep_out=None):
        """rock: rocks.Mask (None: no natural walls); keep_out(x, y): True where there can be none (rocks.KeepOut)."""
        self.rock, self.keep_out = rock, keep_out
        self.natural_parts = []                   # (KN5 vertices, triangles, uv of the rock next to the road or None)
        self.natural_area = [0.0, 0.0]            # m2 of terrain, of face next to the road
        self.natural = natural                    # natural DEM in local coordinates (to see what the road has moved)
        keep = [st.keep & (st.free == 0) for st in strokes]
        self.xy = np.vstack([st.xy[k] for st, k in zip(strokes, keep)])
        self.s = np.concatenate([st.s[k] for st, k in zip(strokes, keep)])
        self.t = np.vstack([st.t[k] for st, k in zip(strokes, keep)])
        self.sid = np.concatenate([np.full(int(k.sum()), i) for i, k in enumerate(keep)])
        self.hw = np.concatenate([st.hwv[k] for st, k in zip(strokes, keep)])
        self.left = np.vstack([st.left[k] for st, k in zip(strokes, keep)])
        # retaining walls per side (slopes.detect_walls), extended by WALL_GROW rows: above them, the 1:1 earth slope
        # that rises from the wall is hillside and keeps the terrain texture (before it became CC0 rock / earth and a
        # change to stone showed a few metres above each wall)
        def wall_up(st, side):
            if not hasattr(st, "wall"):
                return np.zeros(len(st.xy), bool)
            m = np.isfinite(st.wall[side]) & st.wall_up[side] & ~st.wall_rock[side]
            return np.convolve(m.astype(int), np.ones(2 * WALL_GROW + 1, int), "same") > 0
        self.wup = {sd: np.concatenate([wall_up(st, sd)[k] for st, k in zip(strokes, keep)]) for sd in (1, -1)}
        self.tree = cKDTree(self.xy)
        self.parts = {}                           # (kind, block) -> pieces
        self.area = {"earth": 0.0, "rock": 0.0}

    def split(self, pos, uv, tris, W, ngrid=None, block=(0, 0), works=True):
        """pos: KN5 vertices (X, Y height, Z south); returns what stays in the terrain (vertices, uv, triangles: the
        outline of the rock adds vertices) and keeps the slope ones (with their own vertices and UV) in self.parts, and
        the natural walls in self.natural_parts. works=False: only these ones."""
        nskirt = len(pos)
        if self.rock is not None and len(tris):
            pos, uv, tris = self._split_rock(pos, uv, tris, W, ngrid)
        if not ON or not works or not len(tris):
            return pos, uv, tris
        x, y = W(pos[:, 0], pos[:, 2])
        P = np.column_stack([x, y, pos[:, 1]])
        a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
        n = np.cross(b - a, c - a)
        nz = np.abs(n[:, 2]) / (np.linalg.norm(n, axis=1) + 1e-12)
        tan = np.sqrt(np.maximum(1 - nz ** 2, 0)) / np.maximum(nz, 1e-6)
        cen = (a + b + c) / 3
        d, j = self.tree.query(cen[:, :2], distance_upper_bound=REACH)
        near = np.isfinite(d)
        j = np.minimum(j, len(self.xy) - 1)
        # outside the carriageway and the verge (that is asphalt / ditch), steep face
        sel = near & (tan > SLOPE) & (d > self.hw[j] + 1.0)
        lat = ((cen[:, :2] - self.xy[j]) * self.left[j]).sum(1)
        behind_wall = np.where(lat >= 0, self.wup[1][j], self.wup[-1][j]) & (d - self.hw[j] < W_UP + ABOVE_WALL)
        sel &= ~behind_wall
        if ngrid is not None:                      # not the skirts of the tile
            sel &= ~((tris >= ngrid) & (tris < nskirt)).any(1)
        if self.natural is not None and sel.any():  # only where the road has moved earth
            moved = np.abs(cen[:, 2] - self.natural(cen[:, 0], cen[:, 1])) > MOVED
            sel &= moved
        if not sel.any():
            return pos, uv, tris
        # only patches next to the carriageway: connected components (by shared vertices) that touch the strip next
        # to the edge; loose ones stay in the terrain
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        ids = np.flatnonzero(sel)
        if len(ids):
            tv = tris[ids]
            A = coo_matrix((np.ones(tv.size), (np.repeat(np.arange(len(ids)), 3), tv.ravel())),
                           shape=(len(ids), len(pos))).tocsr()
            ncomp, lab = connected_components(A @ A.T, directed=False)
            seed = (d[ids] - self.hw[j[ids]]) < SEED
            good = np.zeros(ncomp, bool); good[np.unique(lab[seed])] = True
            sel = np.zeros(len(tris), bool); sel[ids[good[lab]]] = True
        if not sel.any():
            return pos, uv, tris
        # a single stroke for the three vertices (continuous UV)
        dv, jv = self.tree.query(P[:, :2])
        jv = np.minimum(jv, len(self.xy) - 1)
        tv = tris[sel]
        same = (self.sid[jv[tv[:, 0]]] == self.sid[jv[tv[:, 1]]]) & (self.sid[jv[tv[:, 1]]] == self.sid[jv[tv[:, 2]]])
        idx = np.flatnonzero(sel)[same]
        sel = np.zeros(len(tris), bool); sel[idx] = True
        sv = self.s[jv] + ((P[:, :2] - self.xy[jv]) * self.t[jv]).sum(1)     # abscissa along the road
        for kind, m in (("rock", sel & (tan > ROCK)), ("earth", sel & (tan <= ROCK))):
            if not m.any():
                continue
            tk = tris[m]
            used, inv = np.unique(tk.ravel(), return_inverse=True)
            uv_ = np.column_stack([sv[used] / TILE, -pos[used, 1] / TILE])
            self.parts.setdefault((kind, block), []).append((pos[used], uv_, inv.reshape(-1, 3)))
            self.area[kind] += float(0.5 * np.linalg.norm(n[m], axis=1).sum())
        return pos, uv, tris[~sel]

    def _split_rock(self, pos, uv, tris, W, ngrid):
        """Takes out of the terrain the steep triangles that are natural rock."""
        x, y = W(pos[:, 0], pos[:, 2])
        P = np.column_stack([x, y, pos[:, 1]])
        a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
        n = np.cross(b - a, c - a)
        ln = np.linalg.norm(n, axis=1)
        tan = np.hypot(n[:, 0], n[:, 1]) / np.maximum(np.abs(n[:, 2]), 1e-9)
        cen = (a + b + c) / 3
        sel = tan > ROCK_TAN
        if ngrid is not None:
            sel &= tris.max(1) < ngrid
        ids = np.flatnonzero(sel)
        if not len(ids):
            return pos, uv, tris
        q = cen[ids]
        ids = ids[np.maximum(self.rock.face_at(q[:, 0], q[:, 1]), self.rock.rock_at(q[:, 0], q[:, 1])) > 0.5]
        if len(ids):
            q = cen[ids]
            d, j = self.tree.query(q[:, :2], distance_upper_bound=ROCK_REACH)
            ok = np.isfinite(d) & ~(d <= self.hw[np.minimum(j, len(self.hw) - 1)] + 1.0)        # not the ditch
            if self.keep_out is not None:
                ok &= ~self.keep_out(q[:, 0], q[:, 1])
            ids = ids[ok]
        if not len(ids):
            return pos, uv, tris
        # no loose triangles: patches of ROCK_PATCH m2 or more
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        tv = tris[ids]
        A = coo_matrix((np.ones(tv.size), (np.repeat(np.arange(len(ids)), 3), tv.ravel())), shape=(len(ids), len(pos))).tocsr()
        _, lab = connected_components(A @ A.T, directed=False)
        # and with a part that is really steep
        ids = ids[np.bincount(lab, ln[ids] / 2 * (tan[ids] > ROCK_STEEP))[lab] >= ROCK_PATCH]
        if not len(ids):
            return pos, uv, tris
        # the outline of the rock follows the photo, not the triangles: those at its edge are cut
        grid = tris.max(1) < ngrid if ngrid is not None else np.ones(len(tris), bool)
        own = np.zeros(len(tris)); own[ids] = 1
        v = np.bincount(tris[grid].ravel(), np.repeat(own[grid], 3), len(pos)) / np.maximum(np.bincount(tris[grid].ravel(), None, len(pos)), 1)
        share = np.maximum(self.rock.face_at(x, y), self.rock.rock_at(x, y))
        v = v + 0.35 * (share - 0.5) * ((v > 0) & (v < 1)) - 0.45
        d, jv = self.tree.query(P[:, :2], distance_upper_bound=REACH)
        ditch = d <= self.hw[np.minimum(jv, len(self.hw) - 1)] + 1.0
        # next to the road, whole triangles: what is left of a cut one would become a cut slope in front of the rock
        whole = grid & ditch[tris].any(1)
        no = np.zeros(len(pos), bool)
        if self.keep_out is not None:                    # no triangle that touches what is kept clear, not even a piece
            no |= self.keep_out(x, y)
            no[tris[grid][self.keep_out(*cen[grid, :2].T)]] = True
        v[tris[grid][no[tris[grid]].any(1)]] = -0.5
        own = own > 0
        pos, uv, rock, rest = cut_by(pos, uv, tris[grid & ~whole], v)
        rock, rest = np.vstack([rock, tris[whole & own]]), np.vstack([rest, tris[whole & ~own], tris[~grid]])
        if len(rock):
            used, inv = np.unique(rock.ravel(), return_inverse=True)
            self.natural_parts.append((pos[used], inv.reshape(-1, 3), None))
            q = pos[rock]
            self.natural_area[0] += float(np.linalg.norm(np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]), axis=1).sum() / 2)
        return pos, uv, rest

    def natural_meshes(self, W):
        """(colours, {(colour, is it a collision wall): [(KN5 vertices, uv, triangles)]}). The rock is projected from the
        side, along one of 8 directions, the nearest to that of the hillside around: the same on both sides of a tile."""
        import rocks
        items = []
        for pos, tris, wall in self.natural_parts:          # wall: the rock next to the road brings its uv
            x, y = W(pos[:, 0], pos[:, 2])
            cx, cy = x[tris].mean(1), y[tris].mean(1)
            e = 8.0
            gx = self.natural(cx + e, cy) - self.natural(cx - e, cy)
            gy = self.natural(cx, cy + e) - self.natural(cx, cy - e)
            sec = np.round(np.arctan2(gy, gx) / (np.pi / 4)).astype(int) % 8
            items.append((pos, tris, wall, x, y, sec, self.rock.tint_at(cx, cy)))
        cen, lab = rocks.tints(np.vstack([i[6] for i in items]))
        out, k = {}, 0
        for pos, tris, wall, x, y, sec, _ in items:
            col = lab[k:k + len(tris)]; k += len(tris)
            if wall is not None:                         # one piece, one colour: no changes along the road
                out.setdefault((int(np.bincount(col).argmax()), True), []).append((pos, wall, tris))
                q = pos[tris]
                self.natural_area[1] += float(np.linalg.norm(np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]), axis=1).sum() / 2)
                continue
            for s in np.unique(sec):
                a = s * np.pi / 4
                u = (-np.sin(a) * x + np.cos(a) * y) / rocks.GRAIN_M
                for c in np.unique(col[sec == s]):
                    t = tris[(sec == s) & (col == c)]
                    used, inv = np.unique(t.ravel(), return_inverse=True)
                    uv = np.column_stack([u[used], -pos[used, 1] * 1.25 / rocks.GRAIN_M])      # 1.25: they lean
                    uv[:, 0] -= np.floor(uv[:, 0].min())
                    uv[:, 1] -= np.floor(uv[:, 1].min())
                    out.setdefault((int(c), False), []).append((pos[used], uv, inv.reshape(-1, 3)))
        return cen, out

    def natural_summary(self):
        return f"natural rock walls: {self.natural_area[0] / 1e4:.1f} ha of terrain, {self.natural_area[1] / 1e4:.1f} ha next to the road"

    def summary(self):
        return f"slope faces: earth {self.area['earth'] / 1e4:.1f} ha, rock {self.area['rock'] / 1e4:.1f} ha"


_BASE = {}


def _base(kind):
    """Grey grain (mean 1) of the CC0 texture: only its brightness, with softened contrast."""
    if kind not in _BASE:
        from PIL import Image
        name = TEX_EARTH if kind == "earth" else TEX_ROCK
        f = next((M.CC0 / name).glob("*_Color.jpg"), None) if (M.CC0 / name).exists() else None
        if f is None:
            _BASE[kind] = np.ones((64, 64), np.float32)
        else:
            g = np.asarray(Image.open(f).convert("L").resize((512, 512), Image.LANCZOS)).astype(np.float32)
            g = g / g.mean()
            _BASE[kind] = 1 + (g - 1) * (0.55 if kind == "earth" else 0.7)
    return _BASE[kind]


def block_luminance(bx, by):
    """Average brightness (0-1) of the orthophoto of the 1 km block, or None."""
    from PIL import Image
    f = M.PNOA / f"blk_{bx}_{by}.jpg"
    if not f.exists():
        return None
    return float(np.asarray(Image.open(f).convert("L").resize((64, 64), Image.BOX)).mean() / 255)


def texture(kind, bx, by):
    """Grey facing (cement if earth, rock if very steep) with the brightness of the block's orthophoto: grey, so that
    it reads as civil works, but without standing out from the surroundings. RGB uint8 512 px."""
    lum = block_luminance(bx, by)
    target = float(np.clip((lum if lum is not None else 0.45) * 1.3, 0.36, 0.72))
    if kind == "rock":
        target *= 0.88
    g = np.clip(_base(kind) * target, 0, 1)
    tint = np.array([0.99, 1.0, 1.02])                    # neutral grey, barely cold
    return (np.clip(g[..., None] * tint, 0, 1) * 255).astype(np.uint8)


# ------------------------------------------------------------------------------------------- walls
# Retaining wall on the uphill side (the hillside is behind it, with a ditch in front) and supporting wall on the
# downhill side (the platform reaches the wall and behind it drops to the natural terrain). The DEM already has the
# real cut or fill; where it is almost vertical next to the edge (drop > rise m between 1 and 6 m from the edge,
# sustained) a wall is put instead of an earth slope. Config:
#   WALLS = dict(auto=True, rise=3.0, min_len=16, style="stone",             # or WALLS = None: no walls
#                add=[dict(start=(x, y), end=(x, y), side="up" | "down")],    # stretches the DEM does not see
#                remove=[(x, y), ...])                                         # remove the nearest detected wall
#   style: "stone" or "concrete" (old names "piedra" / "hormigon" still work for one version)
_WL = getattr(M.C, "WALLS", {})
WALLS_ON = _WL is not None
_WL = _WL or {}
W_AUTO = bool(_WL.get("auto", True))
W_RISE = float(_WL.get("rise", 3.0))
W_MIN = float(_WL.get("min_len", 20.0))
W_STYLE = _WL.get("style", "stone")
if W_STYLE in ("piedra", "hormigon"):     # names before the English translation (tools/migrate_config.py renames them)
    print(f"note: WALLS style \"{W_STYLE}\" is now \"{dict(piedra='stone', hormigon='concrete')[W_STYLE]}\" "
          "(the old name will be removed in the next version)", file=sys.stderr)
    W_STYLE = dict(piedra="stone", hormigon="concrete")[W_STYLE]
W_UP = 1.5          # m from the carriageway edge to the face of the retaining wall (ditch in front)
W_HMAX = float(_WL.get("height", 2.0))   # height of the retaining wall above the edge; above it, 1:1 slope
W_TAPER = 4         # rows (8 m) over which the wall goes down to the minimum height at each end
W_HMIN = 0.6
W_DOWN = 1.6        # m from the edge to the face of the supporting wall: the guardrail (its back, 0.95 m) and the edge posts fit in front
W_COPING = 0.5      # m wide coping on top of the supporting wall
W_COPING_IN = 0.4   # m that the inner side of the coping goes down, into the verge
W_ROCK_DOWN = 3.3   # m from the edge to the natural rock below the road (rock_faces)
W_TIGHT = 0.6       # supporting wall right at the edge, with a parapet: platform over another, lower road
ROCK_OFFS = (4.0, 6.0, 9.0, 12.0)   # m from the edge where the rock mask is read, to put rock instead of masonry
ROCK_SHARE = 0.35   # mean of the mask there, from which it is rock
STACK_DROP = 1.5    # m the other road next to the edge has to be lower


def _close(mask, gap):
    m = mask.copy()
    idx = np.flatnonzero(m)
    if len(idx) > 1:
        for a, b in zip(idx[:-1], idx[1:]):
            if 1 < b - a <= gap + 1:
                m[a:b] = True
    return m


def _wall_runs(mask, min_rows):
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    return [r for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1) if len(r) >= min_rows]


def detect_walls(strokes, sample, log=print):
    """st.wall[side] = distance from the edge to the face of the wall (nan without a wall), st.wall_up[side] = retaining.
    After resolve_junctions (no walls at junctions) and structures.classify (nor on bridges, culverts or tunnels)."""
    X0_, Y0_ = float(M.WIN["x0"]), float(M.WIN["y0"])
    tot = {True: 0.0, False: 0.0}
    import rocks
    rock = rocks.load(log) if rocks.FACES else None
    nat = 0.0
    for st in strokes:
        n = len(st.xy)
        st.wall = {1: np.full(n, np.nan), -1: np.full(n, np.nan)}
        st.wall_up = {1: np.zeros(n, bool), -1: np.zeros(n, bool)}
        st.wall_h = {1: np.zeros(n), -1: np.zeros(n)}
        st.wall_tight = {1: np.zeros(n, bool), -1: np.zeros(n, bool)}
        st.wall_rock = {1: np.zeros(n, bool), -1: np.zeros(n, bool)}     # natural rock: no masonry (rock_faces)
        if not WALLS_ON:
            continue
        rows_all = np.arange(n)
        ok = st.keep & (st.free == 0) & ~st.no_rail
        for side in (1, -1):
            oks = ok & ~st.verge_skip[side]
            def zat(o):
                p = st.xy + (side * (st.hwv + o))[:, None] * st.left
                return sample(p[:, 0], p[:, 1])
            ze = st.edge_z(rows_all, side)
            z1, z6, z12 = zat(1.0), zat(6.0), zat(12.0)
            masks = {True: np.zeros(n, bool), False: np.zeros(n, bool)}
            added = np.zeros(n, bool)                       # walls asked for in the config: always masonry
            if W_AUTO:
                masks[True] = (z6 - z1 > W_RISE) & (z12 - ze > W_RISE + 1.5)
                masks[False] = (z1 - z6 > W_RISE) & (ze - z12 > W_RISE + 1.5)
            for c in _WL.get("add", []):
                a = np.asarray(c["start"], float) - [X0_, Y0_]; b = np.asarray(c["end"], float) - [X0_, Y0_]
                da, ia = st.tree.query(a); db, ib = st.tree.query(b)
                if max(da, db) > 25:
                    continue
                r = np.arange(min(ia, ib), max(ia, ib) + 1)
                rise = np.median(z6[r] - z1[r])
                if (c.get("side", "up") == "up") == (rise >= 0):
                    masks[c.get("side", "up") == "up"][r] = True
                    added[r] = True
            for is_up, m in masks.items():
                m = _close(m & oks, 8) & oks
                for r in _wall_runs(m, int(W_MIN / 2)):
                    st.wall[side][r] = W_UP if is_up else W_DOWN
                    st.wall_up[side][r] = is_up
                    k = np.arange(len(r))
                    ramp = np.clip(np.minimum(k, len(r) - 1 - k) / W_TAPER, 0, 1)
                    st.wall_h[side][r] = W_HMIN + (W_HMAX - W_HMIN) * ramp
                    tot[is_up] += st.s[r[-1]] - st.s[r[0]]
            if rock is not None and np.isfinite(st.wall[side]).any():
                v = []
                for o in ROCK_OFFS:
                    p = st.xy + (side * (st.hwv + o))[:, None] * st.left
                    v.append(np.maximum(rock.rock_at(p[:, 0], p[:, 1]), rock.face_at(p[:, 0], p[:, 1])))
                v = np.convolve(np.mean(v, 0), np.ones(9), "same") / np.convolve(np.ones(n), np.ones(9), "same")
                is_rock = np.isfinite(st.wall[side]) & (v > ROCK_SHARE) & ~added
                for r in _wall_runs(~is_rock & np.isfinite(st.wall[side]) & ~added, 1):      # no scraps of masonry
                    if len(r) < int(W_MIN / 2) and (is_rock[max(r[0] - 1, 0)] or is_rock[min(r[-1] + 1, n - 1)]):
                        is_rock[r] = True
                for r in _wall_runs(is_rock, 4):
                    st.wall_rock[side][r] = True
                st.wall[side][st.wall_rock[side] & ~st.wall_up[side]] = W_ROCK_DOWN
            # platform that overhangs another, lower road right next to the edge (arms of a hairpin, parallel roads at
            # different levels): no verge, supporting wall at the edge down to the terrain below and a parapet on top
            stack = np.zeros(n, bool)
            for o in strokes:
                if getattr(o, "z", None) is None:
                    continue
                for dd in (1.0, 3.5, 6.0):
                    p = st.xy + (side * (st.hwv + dd))[:, None] * st.left
                    d_, j_ = o.tree.query(p)
                    # (not a road in a tunnel: over one, the hillside was cut down to the edge of the road in a slot)
                    hit = (d_ < o.hwv[j_] + 0.5) & (o.z[j_] < ze - STACK_DROP) & (o.free[j_] != 2)
                    if o is st:
                        hit &= np.abs(st.s[j_] - st.s) > 40
                    stack |= hit
            stack = _close(stack & oks, 3) & oks
            for r in _wall_runs(stack, 3):
                r = np.r_[max(0, r[0] - 2):min(n, r[-1] + 3)]
                st.wall[side][r] = W_TIGHT; st.wall_up[side][r] = False; st.wall_tight[side][r] = True
                st.wall_rock[side][r] = False
                st.wall_h[side][r] = 0.0
                st.no_rail[r] = True                       # the parapet acts as a barrier
                tot[False] += st.s[r[-1]] - st.s[r[0]]
            w = st.wall[side]
            has = np.isfinite(w)
            st.verge_w[side] = np.where(has, np.minimum(st.verge_w[side], np.nan_to_num(w) - 0.2), st.verge_w[side])
    for p in _WL.get("remove", []):
        q = np.asarray(p, float) - [X0_, Y0_]
        best = None
        for st in strokes:
            for side in (1, -1):
                idx = np.flatnonzero(np.isfinite(st.wall[side]))
                if len(idx):
                    d = np.linalg.norm(st.xy[idx] - q, axis=1)
                    if best is None or d.min() < best[0]:
                        best = (d.min(), st, side, idx[np.argmin(d)])
        if best is None or best[0] > 40:
            continue
        _, st, side, i = best
        w = np.isfinite(st.wall[side])
        a = i
        while a > 0 and w[a - 1]:
            a -= 1
        b = i
        while b < len(w) - 1 and w[b + 1]:
            b += 1
        st.wall_rock[side][a:b + 1] = False
        st.wall[side][a:b + 1] = np.nan; st.wall_up[side][a:b + 1] = False; st.wall_h[side][a:b + 1] = 0.0
    nat = sum(float(st.wall_rock[sd].sum()) * 2 for st in strokes for sd in (1, -1)) / 1000
    log(f"walls: retaining {tot[True] / 1000:.2f} km, supporting {tot[False] / 1000:.2f} km"
        + (f"; {nat:.2f} km of them are natural rock" if rock is not None else ""))


SHEET_OUT = 1.3     # m that the rock can recede from the road, at most, from its smooth shape
SHEET_ROW = 1.6     # m of height between rows of points of the rock


def rock_foot(strokes, clear=8.0):
    """Function (x, y) -> True next to a road on the side of the rock of rock_faces: a tree there would come through it."""
    from scipy.spatial import cKDTree
    pts = [(st.xy[m], st.hwv[m], side * st.left[m]) for st in strokes if hasattr(st, "wall_rock") for side in (1, -1)
           for m in [st.wall_rock[side] & np.isfinite(st.wall[side])] if m.any()]
    if not pts:
        return lambda x, y: np.zeros(np.shape(x), bool)
    xy, hw, out = (np.concatenate([p[i] for p in pts]) for i in range(3))
    tree = cKDTree(xy)

    def f(x, y):
        P = np.column_stack([np.ravel(x), np.ravel(y)])
        d, j = tree.query(P, k=2, distance_upper_bound=clear + float(hw.max()))      # 2: one row can have rock on both sides
        j = np.minimum(j, len(hw) - 1)
        hit = np.isfinite(d) & (d < hw[j] + clear) & (((P[:, None] - xy[j]) * out[j]).sum(2) > 0)
        return hit.any(1).reshape(np.shape(x))
    return f


def rock_faces(strokes, tz, res=2.5):
    """Natural rock next to the road, in place of a wall: [(local vertices, triangles, uv)]. It covers the step of the terrain
    between the platform and the hillside: above the road, from the ditch up to the hillside; below, from the edge of the
    platform down. Its bumps go away from the road, never towards it, and its ends sink in the terrain."""
    import rocks
    import structures as SX
    rng = np.random.default_rng(12)
    trees = [(st.tree, st.hwv, st.keep & (st.free != 2)) for st in strokes]
    out = []
    for st in strokes:
        if not hasattr(st, "wall_rock"):
            continue
        n = len(st.xy)
        for side in (1, -1):
            for up in (True, False):
                m = st.wall_rock[side] & np.isfinite(st.wall[side]) & (st.wall_up[side] == up)
                for r in _wall_runs(m, 3):
                    r = np.r_[max(0, r[0] - 1), r, min(n - 1, r[-1] + 1)]
                    r = np.unique(r)
                    o0 = W_UP if up else W_ROCK_DOWN
                    o1 = o0 + (2 if up else 1.6) * res + 0.3
                    ze = st.edge_z(r, side)
                    at = lambda o: st.xy[r] + (side * (st.hwv[r] + o))[:, None] * st.left[r]
                    g = lambda o: tz(*at(o).T)
                    end = np.arange(len(r)); end = np.minimum(end, len(r) - 1 - end)
                    end = np.clip(end / W_TAPER, 0, 1)                         # 0 at both ends of the run
                    o1 = o0 + (o1 - o0) * (0.3 + 0.7 * end)                    # narrower there
                    z1 = g(o1)
                    z1 = np.where(np.isfinite(z1), z1, ze)
                    k = int(np.clip(np.percentile(np.abs(z1 - ze), 80) / SHEET_ROW, 3, 9))
                    f = np.linspace(0, 1, k + 1)
                    # bumps: smooth along the road and from row to row, none at the foot nor where it meets the hillside
                    bump = rng.random((k + 1, len(r) + 8))
                    bump = np.apply_along_axis(lambda a: np.convolve(a, [0.15, 0.7, 0.15], "same"), 1, bump)[:, 4:-4]
                    bump = (bump - bump.min()) / max(np.ptp(bump), 1e-6) * SHEET_OUT * np.sin(np.pi * np.clip(f, 0, 1))[:, None] ** 0.5
                    rows = []
                    if not up:                                                # ledge over the platform
                        rows += [(np.full(len(r), 0.8), ze - 0.06), (np.full(len(r), 2.2), ze - 0.10)]
                    for i, fi in enumerate(f):
                        lean = fi ** 3.0                                      # steep at the foot
                        o = o0 + (o1 - o0) * lean + bump[i] * end
                        z = (ze - 0.7) + (z1 - 0.15 - (ze - 0.7)) * fi if up else (ze - 0.15) + (z1 - 0.5 - (ze - 0.15)) * fi
                        rows.append((o, z))
                    P = []
                    for i, (o, z) in enumerate(rows):
                        q = at(o)
                        t = tz(q[:, 0], q[:, 1])
                        t = np.where(np.isfinite(t), t, ze)
                        last = i == len(rows) - 1 or (up and i == 0)
                        z = z if last else np.maximum(z, t + 0.12)            # over the terrain
                        z = np.where(end > 0, z * end + (t - 0.25) * (1 - end), t - 0.25)
                        for tr, hw, kp in trees:                              # never on a carriageway (hairpins)
                            d, j = tr.query(q, distance_upper_bound=20.0)
                            j = np.minimum(j, len(hw) - 1)
                            z = np.where(np.isfinite(d) & kp[j] & (d < hw[j] + 0.6), np.minimum(z, t - 0.4), z)
                        P.append(np.column_stack([q, z]))
                    nr, nc = len(P), len(r)
                    P = np.array(P)                                           # u along the road, v along the rock
                    v = np.vstack([np.zeros(nc), np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=2), axis=0)]).mean(1)
                    uv = np.column_stack([np.tile(st.s[r] - st.s[r[0]], nr), -np.repeat(v, nc)]) / rocks.GRAIN_M
                    P = P.reshape(-1, 3)
                    a = (np.arange(nr - 1)[:, None] * nc + np.arange(nc - 1)).ravel()
                    T = np.vstack([np.column_stack([a, a + nc, a + 1]), np.column_stack([a + 1, a + nc, a + nc + 1])])
                    away = np.repeat((side * st.left[r])[:-1][None], nr - 1, 0).reshape(-1, 2)     # from the road outwards
                    nn = np.column_stack([away * (-1 if up else 1), np.full(len(away), 0.6)])
                    out.append((P, SX._orient(P, T, np.vstack([nn, nn])), uv))
    return out


def wall_verge(strokes):
    """Function (x, y) of points of the edge of the carriageway -> True next to a supporting wall of masonry. The verge there goes
    from the asphalt to the coping, at its own height: the terrain already falls under it (its step takes a cell of the grid)."""
    pts = [st.edge_xy(side)[m] for st in strokes if hasattr(st, "wall") for side in (1, -1)
           for m in [np.isfinite(st.wall[side]) & ~st.wall_up[side] & ~st.wall_rock[side] & ~st.wall_tight[side]] if m.any()]
    if not pts:
        return lambda x, y: np.zeros(np.shape(x), bool)
    tree = cKDTree(np.vstack(pts))
    return lambda x, y: tree.query(np.column_stack([x, y]))[0] < 1.05      # half a row, for those densify_verge adds


def wall_parts(strokes, tz, res=2.5):
    """Meshes of the walls over the finished terrain (tz = height of the terrain mesh). Parts like those of
    structures.meshes: (material, "wall", pos, uv, tris) in local coordinates."""
    import structures as SX
    out = []
    mat = "stone" if W_STYLE == "stone" else "concrete"
    for st in strokes:
        if not hasattr(st, "wall"):
            continue
        for side in (1, -1):
            w = st.wall[side]
            for r in _wall_runs(np.isfinite(w) & ~st.wall_rock[side], 2):
                r = np.r_[max(0, r[0] - 1), r, min(len(st.xy) - 1, r[-1] + 1)]
                up = bool(st.wall_up[side][r[len(r) // 2]])
                o = float(np.nanmedian(w[r]))
                ze = st.edge_z(r, side)
                def zat(off):
                    p = st.xy[r] + (side * (st.hwv[r] + off))[:, None] * st.left[r]
                    return tz(p[:, 0], p[:, 1])
                if up:
                    top = ze + np.maximum(st.wall_h[side][r], W_HMIN)
                    foot = ze - 0.7
                    prof = [("h", o + 0.6, top, "z"), ("h", o, top, "z"), ("h", o, foot, "z")]
                    # ends: the wall is a block, not a sheet
                    for i, sgn in ((r[0], -1), (r[-1], 1)):
                        t = st.t[i] * sgn
                        p0 = st.xy[i] + side * (st.hwv[i] + o) * st.left[i]
                        p1 = st.xy[i] + side * (st.hwv[i] + o + 0.6) * st.left[i]
                        zt = float(st.edge_z(np.array([i]), side)[0] + max(st.wall_h[side][i], W_HMIN))
                        zf = float(st.edge_z(np.array([i]), side)[0] - 0.7)
                        q = [[*p0, zf], [*p1, zf], [*p1, zt], [*p0, zt]]
                        out.append((mat, "wall", *SX._quads([(q, [t[0], t[1], 0.0])], tex=3.5)))
                else:
                    below = np.nanmin(np.stack([zat(o + d) for d in (0.6, res, 2 * res)]), axis=0)
                    bot = np.minimum(np.nan_to_num(below, nan=ze - 3.0), ze - 1.0) - 0.6
                    bot = np.minimum.reduce([np.r_[bot[1:], bot[-1]], bot, np.r_[bot[0], bot[:-1]]])
                    top = ze + 0.05
                    if bool(st.wall_tight[side][r[len(r) // 2]]):   # right at the edge: 0.9 m parapet
                        prof = [("h", o, bot, "z"), ("h", o, top + 0.9, "z"), ("h", o - 0.4, top + 0.9, "z"),
                                ("h", o - 0.4, top - 0.1, "z")]
                    else:
                        inner = o - W_COPING
                        prof = [("h", o, bot, "z"), ("h", o, top, "z"), ("h", inner, top, "z"), ("h", inner, top - W_COPING_IN, "z")]
                        for k, sgn in ((0, -1), (-1, 1)):           # ends: closed, like those of the retaining wall
                            i = r[k]
                            t = st.t[i] * sgn
                            p0, p1 = (st.xy[i] + side * (st.hwv[i] + q) * st.left[i] for q in (o, inner))
                            q = [[*p0, bot[k]], [*p1, bot[k]], [*p1, top[k]], [*p0, top[k]]]
                            out.append((mat, "wall", *SX._quads([(q, [t[0], t[1], 0.0])], tex=3.5)))
                out.append((mat, "wall", *SX._sweep(st, r, prof, side, tex=3.5)))
    return out
