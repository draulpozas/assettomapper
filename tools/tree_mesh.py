"""Tree meshes from build/trees/instances.npz and atlas.json: two crossed vertical planes (double-sided) and, if the
atlas has a top view (TREE_VARIATION with top), a horizontal upward plane at the height of the widest part of the
crown (the crown seen from above: without it, from a pass or on a slope the trees look like crosses).

Near the road, trunk_prisms() makes the invisible solid trunks (TREE_COLLISION) from the same trees."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

import biomes
import mapcfg as _M
import trunks

ROOT = Path(__file__).resolve().parents[1]
TREES = _M.BUILD / "trees"
TILE = 500.0
TOP_MIN = 3.0             # m: no top plane lower than this (bushes, edge clumps)
VERTS_MAX = 64000         # uint16 indices: <= 65 k vertices per mesh (16 or 20 per tree)
SINK = 0.25               # m the foot is buried on flat ground
SINK_SLOPE = 0.35         # + fraction of the drop under half a crown on a slope (the low side of the crown does not hang)
# collision prisms (TREE_COLLISION)
COLL_TILE = 250.0
COLL_MIN_H = 4.0          # m: smaller trees have none
COLL_HEIGHT = 2.5         # m, of which COLL_BURY under the ground
COLL_BURY = 0.3
COLL_R = (0.08, 0.6)      # m, radius
COLL_R_H = 0.02           # radius as a fraction of the height, if the sprite does not show its trunk
COLL_GAP = 1.0            # m: a prism closer than this to the asphalt is left out
COLL_LEAN = 0.8           # m: most a plane's trunk is believed to move over the prism (more = a bad measure)
COLL_TURN = 0.2           # m: a plane that its shift takes closer to the asphalt than this is mirrored
COLL_MAX = 5000           # prisms per mesh (12 vertices each, 16-bit indices)
FORMS = ("open", "forest", "young", "old")          # trees.FORMS (trees.py needs an active map to be imported)


def prepare(zfun=None, drop=None, drop_lush=None):
    """One array per tree (position, height, atlas entry…): what the visible meshes and the collision prisms are made
    from. zfun: height of the real terrain mesh (that of the DEM differs from the 10-40 m mesh and from the cut slopes
    next to the road)."""
    inst = np.load(TREES / "instances.npz", allow_pickle=True)
    cells = json.loads((TREES / "atlas.json").read_text())
    vary = cells.pop("_vary", {})
    cells.pop("_forms", None)
    scrub = set(cells.pop("_scrub", []))                  # species in the second atlas (bushes)
    species = list(inst["species"])
    x, y, z, h, yaw, sp, var, near = (inst[k] for k in ("x", "y", "z", "h", "yaw", "sp", "var", "near"))
    form = inst["form"] if "form" in inst.files else np.zeros(len(x), int)
    keep = np.ones(len(x), bool)
    if drop is not None:                       # e.g. inside the vineyard: the orthophoto mistakes vines for crowns
        keep = ~drop(x, y)
    if drop_lush is not None and "lush" in inst.files and inst["lush"].any():    # leafy edges: e.g. not before a sign
        lu = inst["lush"] > 0
        lu[lu] = drop_lush(x[lu], y[lu])
        n_l = int((keep & lu).sum())
        keep &= ~lu
        if n_l:
            print(f"leafy edges: {n_l} clumps and trees in the view of a sign removed")
    if drop is not None or not keep.all():
        x, y, z, h, yaw, sp, var, near, form = (a[keep] for a in (x, y, z, h, yaw, sp, var, near, form))
    # atlas entry of each tree and its variation (width, mirror) from the bits of var
    n = len(x)
    ent = [cells[s_] for s_ in species]
    pool = [[[e for e in es if len(e) > 8 and e[8] == f] or es for f in FORMS] for es in ent]
    E = [pool[sp[t]][form[t]][var[t] % len(pool[sp[t]][form[t]])] for t in range(n)]
    uvA = np.array([e[1] for e in E], float).reshape(-1, 4); aspA = np.array([e[2] for e in E], float)
    if n and len(E[0]) > 3:
        uvB = np.array([e[3] for e in E], float).reshape(-1, 4); aspB = np.array([e[4] for e in E], float)
        has_top = np.array([e[5] is not None for e in E], bool)
        uvT = np.array([e[5] if e[5] is not None else [0, 0, 0, 0] for e in E], float).reshape(-1, 4)
        crown = np.array([e[6][0] for e in E], float); tsz = np.array([e[6][1] for e in E], float)
    else:                                      # old atlas: the same view on both planes
        uvB, aspB = uvA, aspA
        has_top = np.zeros(n, bool); uvT = np.zeros((n, 4)); crown = np.zeros(n); tsz = np.zeros(n)
    wh = np.array([vary.get(s_, {}).get("wh", 0.0) for s_ in species])[sp] if n else np.zeros(0)
    mir = np.array([vary.get(s_, {}).get("mirror", False) for s_ in species], bool)[sp] if n else np.zeros(0, bool)
    u1 = ((var >> 8) & 1023) / 1023.0
    ws = 1 + wh * (2 * u1 - 1)                                   # width ±wh
    flip = mir & (((var >> 20) & 1) == 1)                       # mirror
    sink = np.full(n, SINK)
    tn = np.tile([0.0, 1.0, 0.0], (n, 1))                     # terrain normal under each tree (KN5: Y up)
    if zfun is not None:
        zm = zfun(x, y)
        e = 1.5
        gx = (zfun(x + e, y) - zfun(x - e, y)) / (2 * e)
        gy = (zfun(x, y + e) - zfun(x, y - e)) / (2 * e)
        slope = np.nan_to_num(np.hypot(gx, gy))
        z = np.where(np.isfinite(zm), zm, z)
        legacy = (uvA == uvB).all(1)                    # without TREE_VARIATION: average look of the species (as always)
        aspM = np.array([np.mean([c[2] for c in cells[s_]]) for s_ in species])[sp]
        sink = SINK + SINK_SLOPE * np.minimum(slope, 1.0) * h * np.where(legacy, aspM, np.maximum(aspA, aspB) * ws) / 2
        # orientation of the slope (at 12 m, without the micro-relief): the crown normals tilt with it and on shady
        # slopes the trees are as dark as the ground (before, normals pointing up: as light as on flat ground)
        E_ = 12.0
        hx = np.nan_to_num((zfun(x + E_, y) - zfun(x - E_, y)) / (2 * E_))
        hy = np.nan_to_num((zfun(x, y + E_) - zfun(x, y - E_)) / (2 * E_))
        tn = np.column_stack([-hx, np.ones(n), hy])               # local (-dz/dx, -dz/dy, 1) -> KN5 (X, Y, Z = -north)
        tn /= np.linalg.norm(tn, axis=1, keepdims=True)
    has_top &= h * crown > TOP_MIN            # near the eye of a driver a top plane is seen edge-on: a flat smear
    P = dict(sgnB=np.where((uvA == uvB).all(1), -1.0, 1.0),x=x, y=y, z=z - sink, h=h, yaw=yaw, uvA=uvA, aspA=aspA, uvB=uvB, aspB=aspB, has_top=has_top, uvT=uvT,
             crown=crown, tsz=tsz, ws=ws, flip=flip, tn=tn)
    # sideways shift of the planes A and B (m), so that the trunk drawn on each stands on the tree's point
    P.update(sink=sink, near=near, shiftA=np.zeros(n), shiftB=np.zeros(n), flipB=np.zeros(n, bool), ent=E,
             name=np.array(species, object)[sp] if n else np.zeros(0, object),
             scrub=np.isin(sp, [k for k, s_ in enumerate(species) if s_ in scrub]))
    return P


def tree_groups(L, zfun=None, drop=None, P=None):
    """Yields (name, pos, uv, tris, normals, near, number of trees) per 500 m tile, band and atlas (the names of the
    meshes of the bushes, in scrub.dds, start with SCRUB_).
    L: function (east, north) -> (X, Z) of the KN5. P: the trees of prepare(zfun, drop), if they are made already."""
    if P is None:
        P = prepare(zfun, drop)
    x, y, near, has_top = P["x"], P["y"], P["near"], P["has_top"]
    scrub = P.get("scrub", np.zeros(len(x), bool))
    key = (np.floor(x / TILE).astype(int) * 1000 + np.floor(y / TILE).astype(int) * 1 + near.astype(int) * 10_000_000
           + scrub.astype(int) * 100_000_000)
    order = np.argsort(key, kind="stable")
    bounds = np.flatnonzero(np.diff(key[order])) + 1
    for grp in np.split(order, bounds):
        if not len(grp):
            continue
        # chunks of <= VERTS_MAX vertices (16 per tree + 4 if it has a top crown)
        vpt = 16 + 4 * has_top[grp]
        cut = np.searchsorted(np.cumsum(vpt), np.arange(VERTS_MAX, int(vpt.sum()) + VERTS_MAX, VERTS_MAX), side="right")
        c0 = 0
        for c1 in cut:
            if c1 > c0:
                idx = grp[c0:c1]
                yield _build(idx, P, L, bool(near[idx[0]]))
            c0 = c1


def _sph_normals(pos, centre, up=np.array([0.0, 1.0, 0.0])):
    """«Spherical» crown normals: outwards from the centre and towards `up` (the terrain normal under the tree)."""
    v = pos - centre
    v = v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-6)
    nn = 0.6 * v + 0.7 * up
    return nn / np.linalg.norm(nn, axis=-1, keepdims=True)


def _build(idx, P, L, is_near):
    n = len(idx)
    X, Z = L(P["x"][idx], P["y"][idx])
    H = P["h"][idx]; ws = P["ws"][idx]; yw = P["yaw"][idx]; flip = P["flip"][idx]
    base = np.column_stack([X, P["z"][idx], Z])                               # (n, 3)
    centre = base + np.column_stack([np.zeros(n), H * 0.55, np.zeros(n)])
    up = np.column_stack([np.zeros(n), H, np.zeros(n)])
    # directions in the KN5 (X east, Z south): plane A along d0 (+x of the model), plane B along e (+y of the
    # model = d0 turned 90° to the left in plan), so that the two views match the top one
    d0 = np.column_stack([np.cos(yw), np.zeros(n), np.sin(yw)])
    e1 = np.column_stack([np.sin(yw), np.zeros(n), -np.cos(yw)])
    eB = e1 * P["sgnB"][idx][:, None]                      # the same view on both planes (no variation): as before
    pos = np.zeros((n, 16, 3)); uv = np.zeros((n, 16, 2))
    for p, (d, uvk, aspk) in enumerate(((d0, "uvA", "aspA"), (eB, "uvB", "aspB"))):
        W2 = (H * P[aspk][idx] * ws / 2)[:, None] * d
        off = P["shiftA" if p == 0 else "shiftB"][idx][:, None] * d
        foot = base + off
        quad = np.stack([foot - W2, foot + W2, foot + W2 + up, foot - W2 + up], 1)       # (n, 4, 3)
        u0, v0, u1, v1 = P[uvk][idx].T
        f = flip if p == 0 else P["flipB"][idx]           # mirror: the x axis of the model (plane A and top); plane B
        u0, u1 = np.where(f, u1, u0), np.where(f, u0, u1)  # only if trunk_prisms() turned it away from the road
        quv = np.stack([np.column_stack([u0, v1]), np.column_stack([u1, v1]), np.column_stack([u1, v0]),
                        np.column_stack([u0, v0])], 1)
        for side in range(2):                             # double-sided with their own vertices
            o = p * 8 + side * 4
            pos[:, o:o + 4] = quad; uv[:, o:o + 4] = quv
    nrm = _sph_normals(pos, centre[:, None, :], P["tn"][idx][:, None, :])
    base_tris = []
    for p in range(2):
        o = p * 8
        base_tris += [[o, o + 1, o + 2], [o, o + 2, o + 3]]              # face A
        base_tris += [[o + 4, o + 6, o + 5], [o + 4, o + 7, o + 6]]      # face B (reverse order)
    base_tris = np.array(base_tris)
    tris = (base_tris[None, :, :] + (np.arange(n) * 16)[:, None, None]).reshape(-1, 3)
    pos = pos.reshape(-1, 3); uv = uv.reshape(-1, 2); nrm = nrm.reshape(-1, 3)
    top = P["has_top"][idx]
    if top.any():
        ti = np.flatnonzero(top); m = len(ti)
        r = (H[ti] * P["tsz"][idx][ti] * ws[ti] / 2)[:, None]
        c = base[ti] + np.column_stack([np.zeros(m), H[ti] * P["crown"][idx][ti], np.zeros(m)])
        a, b = d0[ti] * r, e1[ti] * r
        tq = np.stack([c - a + b, c + a + b, c + a - b, c - a - b], 1)   # (-x,+y) (+x,+y) (+x,-y) (-x,-y)
        u0, v0, u1, v1 = P["uvT"][idx][ti].T
        f = flip[ti]
        u0, u1 = np.where(f, u1, u0), np.where(f, u0, u1)
        tuv = np.stack([np.column_stack([u0, v0]), np.column_stack([u1, v0]), np.column_stack([u1, v1]),
                        np.column_stack([u0, v1])], 1)
        tn = _sph_normals(tq, centre[ti][:, None, :], P["tn"][idx][ti][:, None, :])
        tt = np.array([[0, 1, 2], [0, 2, 3]])
        # upward face: geometric normal = cross(b - a, c - a) with y > 0
        g = np.cross(tq[0, 1] - tq[0, 0], tq[0, 2] - tq[0, 0])
        if g[1] < 0:
            tt = tt[:, [0, 2, 1]]
        off = len(pos)
        tris = np.vstack([tris, (tt[None] + off + (np.arange(m) * 4)[:, None, None]).reshape(-1, 3)])
        pos = np.vstack([pos, tq.reshape(-1, 3)]); uv = np.vstack([uv, tuv.reshape(-1, 2)])
        nrm = np.vstack([nrm, tn.reshape(-1, 3)])
    cx, cy = np.floor(P["x"][idx[0]] / TILE), np.floor(P["y"][idx[0]] / TILE)
    name = f"{'SCRUB' if 'scrub' in P and P['scrub'][idx[0]] else 'TREES'}_{'N' if is_near else 'F'}_{int(cx)}_{int(cy)}_{idx[0]}"
    return name, pos, uv, tris, nrm, is_near, n


# ------------------------------------------------------------------------------ branch tunnel
def roof_groups(L, zfun, drop=None):
    """Yields (name, pos, uv, tris, normals, cards) per 500 m tile: the cards of crown over the road that trees.roof()
    wrote in build/trees/roof.npz (their height is over the asphalt: the highest of the terrain mesh at the probe
    points under each card, which is the road there). drop(x, y) -> bool at the foot of each branch: left out."""
    f = TREES / "roof.npz"
    if not f.exists():
        return
    R = np.load(f)
    quad, uv, br, probe, foot = R["quad"], R["uv"], R["branch"], R["probe"], R["foot"]
    keep = np.ones(len(quad), bool)
    if drop is not None and len(foot):
        keep = ~np.asarray(drop(foot[:, 0], foot[:, 1]), bool)[br]
    quad, uv, br, probe = quad[keep], uv[keep], br[keep], probe[keep]
    if not len(quad):
        return
    zr = zfun(probe[..., 0].ravel(), probe[..., 1].ravel()).reshape(-1, probe.shape[1])
    zr = np.nanmax(np.where(np.isfinite(zr), zr, -1e9), 1)
    k = len(quad)
    X, Z = L(quad[..., 0].ravel(), quad[..., 1].ravel())
    pos = np.stack([np.asarray(X).reshape(k, 4), zr[:, None] + quad[..., 2], np.asarray(Z).reshape(k, 4)], -1)
    # normals: up, leaning a little outwards from the road (lit like the top of a crown)
    out = pos[:, 0] - pos[:, 1]
    out[:, 1] = 0.0
    out /= np.linalg.norm(out, axis=1, keepdims=True) + 1e-9
    nn = 0.35 * out + np.array([0.0, 0.9, 0.0])
    nn /= np.linalg.norm(nn, axis=1, keepdims=True)
    key = np.floor(foot[br, 0] / TILE).astype(int) * 1000 + np.floor(foot[br, 1] / TILE).astype(int)
    order = np.argsort(key, kind="stable")
    bounds = np.flatnonzero(np.diff(key[order])) + 1
    per = VERTS_MAX // 8
    for grp in np.split(order, bounds):
        for c0 in range(0, len(grp), per):
            idx = grp[c0:c0 + per]
            m = len(idx)
            P_ = np.concatenate([pos[idx], pos[idx]], 1).reshape(-1, 3)          # double-sided: own vertices
            U_ = np.concatenate([uv[idx], uv[idx]], 1).reshape(-1, 2)
            N_ = np.repeat(nn[idx], 8, axis=0)
            t1 = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6]])
            tris = (t1[None] + (np.arange(m) * 8)[:, None, None]).reshape(-1, 3)
            cx, cy = np.floor(foot[br[idx[0]]] / TILE).astype(int)
            yield f"ROOF_{cx}_{cy}_{idx[0]}", P_, U_, tris, N_, m


# ------------------------------------------------------------------------------ solid trunks
def plan_distance(points, tris, limit):
    """Distance in plan from each point (n, 2) to the nearest triangle (m, 3, 2); inf beyond `limit`."""
    from scipy.spatial import cKDTree
    out = np.full(len(points), np.inf)
    if not len(points) or not len(tris):
        return out
    kd = cKDTree(points)
    for c0 in range(0, len(tris), 50000):
        T = tris[c0:c0 + 50000]
        c = T.mean(1)
        reach = np.linalg.norm(T - c[:, None, :], axis=2).max(1) + limit
        hits = kd.query_ball_point(c, reach)
        ti = np.repeat(np.arange(len(T)), [len(h) for h in hits])
        if not len(ti):
            continue
        pi = np.concatenate([np.asarray(h, int) for h in hits if len(h)])
        p, t = points[pi], T[ti]
        e = np.roll(t, -1, axis=1) - t                                    # the three sides
        w = p[:, None, :] - t
        u = np.clip((w * e).sum(2) / np.maximum((e * e).sum(2), 1e-12), 0, 1)
        d = np.linalg.norm(w - u[..., None] * e, axis=2).min(1)
        side = e[..., 0] * w[..., 1] - e[..., 1] * w[..., 0]
        area = e[:, 0, 0] * e[:, 1, 1] - e[:, 0, 1] * e[:, 1, 0]
        d[((side >= 0).all(1) | (side <= 0).all(1)) & (np.abs(area) > 1e-9)] = 0.0      # inside
        np.minimum.at(out, pi, d)
    out[out > limit] = np.inf
    return out


def _prisms(base, top, r):
    """Closed six-sided prisms from the rings at base (k, 3) to top (k, 3), KN5 coordinates: (positions, triangles)."""
    k = len(r)
    a = np.arange(6) * np.pi / 3
    ring = np.column_stack([np.cos(a), np.zeros(6), np.sin(a)])[None] * r[:, None, None]
    pos = np.concatenate([base[:, None, :] + ring, top[:, None, :] + ring], 1).reshape(-1, 3)
    t = []
    for i in range(6):
        j = (i + 1) % 6
        t += [[i, i + 6, j + 6], [i, j + 6, j]]                        # sides, outwards
    for i in range(1, 5):
        t += [[6, 6 + i + 1, 6 + i], [0, i, i + 1]]                    # top (up) and bottom (down)
    tris = (np.array(t)[None] + 12 * np.arange(k)[:, None, None]).reshape(-1, 3)
    return pos, tris


def trunk_prisms(P, L, road, reach, sprites=None):
    """Collision prisms of the trunks near the road, for the trees of prepare(). road: asphalt triangles (m, 3, 2) in
    local metres (east, north). reach: m from the edge of the asphalt to the trunk (0 or None = none). Moves the planes of
    those trees in P (shiftA, shiftB) so that the drawn trunk stands on the prism; a plane that would move towards the
    road is mirrored (flip, flipB), and its crown moves away from it instead. Returns ([(name, positions, triangles)] per
    250 m tile, numbers for the log)."""
    sprites = Path(sprites or _M.SPRITES)
    stats = dict(trunks=0, triangles=0, too_close=0, unmeasured=0, no_source=0, error=0.0, error_typical=0.0)
    n = len(P["x"])
    if not reach or not n:
        return [], stats
    xy = np.column_stack([P["x"], P["y"]])
    cand = np.flatnonzero(P["h"] >= COLL_MIN_H)
    dist = plan_distance(xy[cand], road, max(float(reach), COLL_R[1] + COLL_GAP))
    cand, dist = cand[dist <= reach], dist[dist <= reach]
    infos, rows = {}, []                              # (tree, radius, shift A, shift B, lean A, lean B)
    z = np.array([0.0, COLL_HEIGHT - COLL_BURY, (COLL_HEIGHT - COLL_BURY) / 2, 1.0])   # above the ground
    for i in cand:
        e = P["ent"][i]
        src = e[7] if len(e) > 7 else None
        h, ws, mirror = float(P["h"][i]), float(P["ws"][i]), -1.0 if P["flip"][i] else 1.0
        T = [None, None]
        if src:
            model, vi, *views = src
            if model not in infos:
                info = json.loads((sprites / f"{model}.json").read_text())
                infos[model] = info if isinstance(info, list) else [info]
            info = infos[model][vi]
            if trunks.is_shrub(model, info):
                continue
            T = [trunks.sprite_trunk(sprites, info, f) for f in views]
        else:                                              # atlas without its sources: the bushes by their species
            spec = (getattr(_M.C, "TREE_SPECIES", None) or {}).get(P["name"][i])
            if (spec[0] if spec else biomes.SPECIES.get(P["name"][i], {}).get("model")) in trunks.SHRUBS:
                continue
            stats["no_source"] += 1
        shift, lean, rel_mid, radii = [0.0, 0.0], [0.0, 0.0], [0.0, 0.0], []
        for v, t in enumerate(T):
            if t is None:
                continue
            off, r = t.at((P["sink"][i] + z) / h)
            off = off * h * ws * (mirror if v == 0 else 1.0)      # only plane A is mirrored
            shift[v] = -off[0]
            lean[v] = float(np.clip(off[1] - off[0], -COLL_LEAN, COLL_LEAN))
            rel_mid[v] = float(np.clip(off[2] - off[0], -COLL_LEAN, COLL_LEAN))
            radii.append(r[3] * h * ws)
        R = float(np.clip(np.mean(radii) if radii else COLL_R_H * h, *COLL_R))
        rows.append((i, R, shift[0], shift[1], lean[0], lean[1], rel_mid[0], rel_mid[1], not radii))
    if not rows:
        return [], stats
    rows = np.array(rows, float)
    idx = rows[:, 0].astype(int)
    R, sA, sB, lA, lB, mA, mB, unseen = rows[:, 1:].T
    yaw, sgn = P["yaw"][idx], P["sgnB"][idx]
    dA = np.column_stack([np.cos(yaw), -np.sin(yaw)])             # plan directions of the planes, local (east, north)
    dB = np.column_stack([np.sin(yaw), np.cos(yaw)]) * sgn[:, None]
    foot = xy[idx]
    far = float(reach) + float(np.abs([sA, sB]).max())
    d_foot = plan_distance(foot, road, far)
    turn = []
    for s, lean1, mid, d in ((sA, lA, mA, dA), (sB, lB, mB, dB)):
        d_keep = plan_distance(foot + s[:, None] * d, road, far)
        t = (d_keep < d_foot - COLL_TURN) & (plan_distance(foot - s[:, None] * d, road, far) > d_keep)
        for a in (s, lean1, mid):                                 # the mirrored trunk is on the other side
            a[t] *= -1
        turn.append(t)
    tA, tB = turn
    lean = 0.5 * (lA[:, None] * dA + lB[:, None] * dB)            # between what the two planes show
    d0 = plan_distance(foot, road, COLL_R[1] + COLL_GAP)
    d1 = plan_distance(foot + lean, road, COLL_R[1] + COLL_GAP)
    ok = np.minimum(d0, d1) - R >= COLL_GAP
    stats["too_close"] = int((~ok).sum())
    idx, R, sA, sB, lA, lB, mA, mB, unseen, lean, foot, tA, tB = (
        a[ok] for a in (idx, R, sA, sB, lA, lB, mA, mB, unseen, lean, foot, tA, tB))
    if not len(idx):
        return [], stats
    P["shiftA"][idx], P["shiftB"][idx] = sA, sB
    P["flip"][idx] ^= tA
    P["flipB"][idx] ^= tB
    # how far the drawn trunk of either plane is from the axis, halfway up and at the top
    err = np.concatenate([np.hypot(a - 0.5 * f * l, 0.5 * f * o) for f, a, l, o in
                          ((0.5, mA, lA, lB), (0.5, mB, lB, lA), (1.0, lA, lA, lB), (1.0, lB, lB, lA))])
    worst = err.reshape(4, -1).max(0)                                # of each tree
    stats.update(trunks=len(idx), triangles=20 * len(idx), unmeasured=int(unseen.sum()), error=float(worst.max()),
                 error_typical=float(np.median(worst)))
    ground = P["z"][idx] + P["sink"][idx]
    up = COLL_HEIGHT - COLL_BURY
    ends = []
    for h_ in (-COLL_BURY, up):
        q = foot + lean * (h_ / up)
        X, Z = L(q[:, 0], q[:, 1])
        ends.append(np.column_stack([X, ground + h_, Z]))
    cell = np.floor(foot / COLL_TILE).astype(int)
    meshes = []
    for cx, cy in sorted(set(map(tuple, cell.tolist()))):
        sel = np.flatnonzero((cell[:, 0] == cx) & (cell[:, 1] == cy))
        for c, i0 in enumerate(range(0, len(sel), COLL_MAX)):
            s_ = sel[i0:i0 + COLL_MAX]
            pos, tris = _prisms(ends[0][s_], ends[1][s_], R[s_])
            meshes.append((f"1WALL_trees_{cx}_{cy}_{c}", pos, tris))
    return meshes, stats
