"""Road surface irregularities: undulations, ruts, sunken edges, chop and potholes, by bumpiness level (0-6).

All are vertical displacements (m) on the theoretical cross-section of the carriageway, in road coordinates
(s along, o lateral, + to the left). They fade out near junctions and map ends (FADE_*), where several surfaces
meet and must match to the millimetre.

The level of each point comes from the road class and its width (DEFAULT_LEVELS) or from SURFACE_OVERRIDES of the config,
and goes from one to the next over LEVEL_TAPER m. Everything (mesh, verges, markings and decals) reads it from st.surf_lv.
The speed humps and transverse rumble strips (calming.py) are added to it at their full height, also near a junction.
No mapcfg at import: the GUI uses LEVELS and resolve_levels() too.
"""
from __future__ import annotations

import bisect

import numpy as np

import calming

# Absolute values per level: wave = RMS of the undulation (m), roll = side-to-side warp relative to it, rut and edge = depth of
# the ruts and of the sunken edge (m), chop = RMS of the short waves of 3-6 m (m), holes = potholes per km, hole_min / hole_max
# = their depth (m), hole_size = their radius relative to a normal one; patch, gator, edge_crack and tar = decals per km, wear
# and scab = washed-out and peeled areas of asphalt per km (decals.py).
LEVELS = (
    dict(wave=0.000, roll=0.0, rut=0.000, edge=0.000, chop=0.000, holes=0.0, hole_min=0.000, hole_max=0.000, hole_size=1,
         patch=0, gator=0, edge_crack=0, tar=0, wear=0, scab=0),
    dict(wave=0.004, roll=0.4, rut=0.004, edge=0.000, chop=0.000, holes=0.4, hole_min=0.012, hole_max=0.032, hole_size=1,
         patch=5, gator=3, edge_crack=0, tar=12, wear=0, scab=0),
    dict(wave=0.007, roll=0.6, rut=0.007, edge=0.012, chop=0.000, holes=2.5, hole_min=0.012, hole_max=0.032, hole_size=1,
         patch=14, gator=10, edge_crack=15, tar=8, wear=0, scab=0),
    dict(wave=0.010, roll=0.8, rut=0.005, edge=0.025, chop=0.000, holes=7.0, hole_min=0.012, hole_max=0.032, hole_size=1,
         patch=24, gator=18, edge_crack=30, tar=2, wear=0, scab=0),
    dict(wave=0.015, roll=0.9, rut=0.009, edge=0.035, chop=0.002, holes=14.0, hole_min=0.015, hole_max=0.040, hole_size=1,
         patch=36, gator=30, edge_crack=45, tar=2, wear=0, scab=0),
    dict(wave=0.024, roll=1.0, rut=0.016, edge=0.050, chop=0.006, holes=40.0, hole_min=0.025, hole_max=0.065, hole_size=1.2,
         patch=60, gator=80, edge_crack=80, tar=1, wear=230, scab=30),
    dict(wave=0.034, roll=1.0, rut=0.024, edge=0.080, chop=0.012, holes=130.0, hole_min=0.035, hole_max=0.095, hole_size=1.45,
         patch=80, gator=130, edge_crack=110, tar=0, wear=340, scab=260),
)
LEVEL_NAMES = ("perfectly smooth", "good", "normal", "worn", "bad", "very bad", "barely drivable")
MAX_LEVEL = len(LEVELS) - 1
# level of a road without an override, by class and carriageway width: < 5.5, 5.5-6.5, 6.5-8 and >= 8 m
WIDTH_BANDS = (5.5, 6.5, 8.0)
DEFAULT_LEVELS = {"primary": (2, 1, 1, 0), "secondary": (3, 2, 2, 1), "tertiary": (3, 3, 2, 2)}
BROKEN = 4.0                       # above this level, potholes are broken craters: rows of their own in the mesh, other decals
LEVEL_TAPER = 30.0                 # m of transition between two stretches of different level
LEVEL_SNAP = 100.0                 # m: an override with a point further than this from every road is ignored
FADE_IN, FADE_LEN = 45.0, 30.0     # no deformation closer than 45 m to a junction or end; full at 75 m
WHEEL = 0.8                         # half track: ruts at ±0.8 m from the lane centre
RUT_SIGMA = 0.3


def _smooth01(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def _waves(s, rng, lam_min, lam_max, n=14):
    """Sum of sines with log-uniform wavelengths and amplitude ~ lambda (road spectrum), RMS 1."""
    lam = np.exp(rng.uniform(np.log(lam_min), np.log(lam_max), n))
    amp = lam / lam.max()
    ph = rng.uniform(0, 2 * np.pi, n)
    h = (amp[None, :] * np.sin(2 * np.pi * s[:, None] / lam[None, :] + ph[None, :])).sum(1)
    return h / (np.sqrt((amp ** 2).sum() / 2) + 1e-9)


def default_levels(cls, hw):
    """Level per point of a road of class cls with half-width hw (m)."""
    return np.array(DEFAULT_LEVELS[cls])[np.digitize(2 * np.asarray(hw, float) + 1e-6, WIDTH_BANDS)]


def check_level(v):
    """Level of an override: a number from 0 to MAX_LEVEL, or None (the default of the road)."""
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= MAX_LEVEL:
        raise ValueError(f"SURFACE_OVERRIDES: level={v!r}: a number from 0 to {MAX_LEVEL}, or None for the default")
    return v


def override_spans(xys, overrides, origin):
    """Per override, (road index, first row, last row), or None if it is on no road. An override belongs to one road: the one
    that passes closest to both of its points (road= is only a hint: names change when roads are merged). Unlike
    WIDTH_OVERRIDES, a short stretch beside a junction does not reach the other roads of it."""
    out = []
    for o in overrides or []:
        best = None
        for k, xy in enumerate(xys):
            ds = [np.linalg.norm(xy - (np.array(o[u], float) - origin), axis=1) for u in ("frm", "to")]
            i, j = sorted(int(np.argmin(d)) for d in ds)
            far = max(float(d.min()) for d in ds)
            if i < j and far <= LEVEL_SNAP and (best is None or far < best[0]):
                best = (far, (k, i, j))
        out.append(best and best[1])
    return out


def resolve_levels(xys, classes, hws, overrides, origin):
    """([(level per point, before the transitions, where it comes from: 0 = default, 1 + i = override i)] per road,
    spans of the overrides). hws: half-width per point, before the transitions of widthmap. xys: local to origin."""
    out = [(default_levels(c, h).astype(float), np.zeros(len(h), int)) for c, h in zip(classes, hws)]
    spans = override_spans(xys, overrides, origin)
    for n, (o, sp) in enumerate(zip(overrides or [], spans)):
        v = check_level(o.get("level"))
        if sp is None:
            continue
        k, i, j = sp
        lv, src = out[k]
        lv[i:j + 1] = default_levels(classes[k], hws[k][i:j + 1]) if v is None else v
        src[i:j + 1] = 1 + n
    return out, spans


def set_levels(strokes, log=None):
    """st.surf_lv: level per row of each stroke, with the transitions."""
    import mapcfg as M
    from scipy.ndimage import uniform_filter1d
    over = list(getattr(M.C, "SURFACE_OVERRIDES", None) or [])
    res, spans = resolve_levels([st.xy for st in strokes], [st.cls for st in strokes], [st.hw_raw for st in strokes], over,
                                np.array([M.WIN["x0"], M.WIN["y0"]], float))
    km = np.zeros(MAX_LEVEL + 1)
    for st, (lv, _) in zip(strokes, res):
        ds = np.gradient(st.s)
        np.add.at(km, np.round(lv).astype(int), ds / 1000)
        step = float(np.median(np.diff(st.s))) or 2.0
        st.surf_lv = uniform_filter1d(lv, max(1, int(round(LEVEL_TAPER / step))), mode="nearest") if np.ptp(lv) else lv
    if log:
        log("bumpiness: " + ", ".join(f"level {i} {v:.1f} km" for i, v in enumerate(km) if v >= 0.05)
            + (f"; SURFACE_OVERRIDES: {sum(s is not None for s in spans)} of {len(over)} applied" if over else ""))
        for o, sp in zip(over, spans):
            if sp is None:
                log(f"   WARNING: SURFACE_OVERRIDES {o.get('road', '?')} {o['frm']} -> {o['to']}: on no road, ignored")


# ------------------------------------------------------------------------------ age of the asphalt
# 0 = new (dark, fine), 1 = old (light, coarse aggregate). Each road gets a random age that does not change along it (the
# same road always gets the same one); ROAD_AGE fixes it for all, AGE_OVERRIDES sets stretches. There are three textures per
# class: new, middle and old (AGE_BIN_AGES), changing where the age crosses AGE_EDGES.
AGE_BIN_AGES = (0.15, 0.50, 0.85)
AGE_EDGES = (1 / 3, 2 / 3)
BAD_MIN_AGE = 0.40                 # a random age is raised to this where the level is 4 or more: bad asphalt is not new


def check_age(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
        raise ValueError(f"age={v!r}: a number from 0 (new) to 1 (old)")
    return float(v)


def random_age(key):
    """Stable age in [0, 1) of a road: from its name and the id of the map, so a rebuild, a larger window or another order of
    the roads keep it. It changes only if the road changes its ref (e.g. two roads merged): fix it then with AGE_OVERRIDES."""
    import zlib
    import mapcfg as M
    return (zlib.crc32(f"{M.MAP_ID}:{key}".encode()) % 100000) / 100000


def set_ages(strokes, log=None):
    """st.age (per row) and st.age_bin (0, 1, 2): after set_levels (it needs st.surf_lv)."""
    import mapcfg as M
    fixed = getattr(M.C, "ROAD_AGE", None)
    over = list(getattr(M.C, "AGE_OVERRIDES", None) or [])
    for o in over:
        check_age(o.get("age"))
    for st in strokes:
        n = len(st.s)
        if fixed is not None:
            st.age = np.full(n, check_age(fixed))
        else:
            a = random_age(st.ref or f"id{st.id}")
            st.age = np.where(st.surf_lv >= BROKEN - 0.5, max(a, BAD_MIN_AGE), a)
    spans = override_spans([st.xy for st in strokes], over, np.array([M.WIN["x0"], M.WIN["y0"]], float))
    for o, sp in zip(over, spans):
        if sp is None:
            if log:
                log(f"   WARNING: AGE_OVERRIDES {o.get('road', '?')} {o['frm']} -> {o['to']}: on no road, ignored")
            continue
        k, i, j = sp
        strokes[k].age[i:j + 1] = float(o["age"])
    km = np.zeros(len(AGE_BIN_AGES))
    for st in strokes:
        st.age_bin = np.digitize(st.age, AGE_EDGES)
        np.add.at(km, st.age_bin, np.gradient(st.s) / 1000)
    if log:
        log("asphalt age: " + ", ".join(f"{n} {v:.1f} km" for n, v in zip(("new", "middle", "old"), km))
            + (f"; ROAD_AGE = {fixed}" if fixed is not None else "")
            + (f"; AGE_OVERRIDES: {sum(s is not None for s in spans)} of {len(over)} applied" if over else ""))


def age_rows(st, b):
    """Rows of the carriageway of age bin b, and the first row of the next stretch so the pieces meet without a gap."""
    m = st.age_bin == b
    return m | np.r_[False, m[:-1]]


def param(st, s, name):
    """Value of LEVELS[...][name] along s, between two levels in the transitions."""
    lv = np.interp(s, st.s, st.surf_lv)
    return np.interp(lv, np.arange(MAX_LEVEL + 1), [p[name] for p in LEVELS])


def prepare(strokes, nodes, log=None):
    """Per stroke: level and attenuation factor per row, and list of potholes (s, o, radius, depth)."""
    set_levels(strokes, log)
    pts = []
    for st in strokes:
        for kk, nd in enumerate(st.ends):
            end_i = 0 if kk == 0 else len(st.xy) - 1
            pts.append(np.array(nodes[nd], float) if isinstance(nd, int) else st.xy[end_i])
    pts = np.array(pts)
    for st in strokes:
        d = np.min(np.linalg.norm(st.xy[:, None, :] - pts[None, :, :], axis=2), axis=1)
        st.surf_fade = _smooth01((d - FADE_IN) / FADE_LEN)
        if st.zover is not None:                       # rows governed by the plane of the main road
            st.surf_fade = np.where(np.isnan(st.zover).all(1), st.surf_fade, 0.0)
        rng = np.random.default_rng(1000 + st.id)
        L = st.s[-1]
        st.surf_rng_seed = 2000 + st.id
        # candidates at the density of the worst level, thinned to that of each place: raising the level of a stretch adds
        # potholes to those it had, and changes nothing outside it
        top = LEVELS[-1]["holes"]
        n = rng.poisson(top * L / 1000)
        s0 = rng.uniform(0, L, n)
        keep = rng.uniform(0, top, n) < param(st, s0, "holes")
        o0 = rng.choice([-1, 1], n) * (st.hw / 2 + rng.choice([-WHEEL, WHEEL], n) + rng.normal(0, 0.25, n))
        r, u = rng.uniform(0.35, 0.8, n), rng.uniform(0, 1, n)
        lo, hi = param(st, s0, "hole_min"), param(st, s0, "hole_max")
        r = r * param(st, s0, "hole_size")
        st.surf_holes = np.column_stack([s0, o0, r, lo + u * (hi - lo)])[keep]


def broken(st, s):
    """True where the potholes are broken craters (level above BROKEN)."""
    return np.interp(s, st.s, st.surf_lv) > BROKEN


PAINTED, WORN, BARE = 0, 1, 2


def paint(st, s):
    """State of the edge and centre lines along s: PAINTED, WORN (level 5) or BARE (level 6, no lines)."""
    return np.digitize(np.interp(s, st.s, st.surf_lv), (4.5, 5.5))


def has_studs(st, s):
    """Cat's eyes along s: not from level 4 on."""
    return np.interp(s, st.s, st.surf_lv) < 3.5


def paint_rows(st, kind):
    """Rows of the carriageway meshes of one state of the lines: each run and the first row of the next one, so that the
    pieces meet without a gap or an overlap."""
    m = paint(st, st.s) == kind
    return m | np.r_[False, m[:-1]]


def mesh_rows(st, s):
    """Rows of the carriageway mesh, as fractional indices of the 2 m samples s: every 1 m, on the ramps of the humps and rumble
    strips and, on bad roads, also across each pothole, which with 1 m rows kept its depth only when a row happened to fall on
    its centre."""
    uu = np.arange(0, len(s) - 1 + 1e-9, 0.5)
    h = st.surf_holes[broken(st, st.surf_holes[:, 0])] if len(st.surf_holes) else st.surf_holes
    humps = calming.rows(st)
    if not len(h) and not len(humps):
        return uu
    # the centres first: the rest only where there is room
    holes = np.concatenate([h[:, 0] + k * h[:, 2] for k in (0, -0.5, 0.5, -1, 1)]) if len(h) else []
    rows = list(np.interp(uu, np.arange(len(s)), s))
    for cand, room in ((humps, calming.ROW_MIN), (holes, 0.12)):
        for c in cand:
            if not s[0] < c < s[-1]:
                continue
            k = bisect.bisect(rows, c)
            if min(c - rows[k - 1], rows[k] - c) > room:
                rows.insert(k, c)
    return np.unique(np.concatenate([uu, np.interp(rows, s, np.arange(len(s)))]).round(9))


def condition(st, s):
    """(surface condition env, edge sinking e1) along s: same series as displacement()."""
    rng = np.random.default_rng(st.surf_rng_seed)
    env = np.clip(0.75 + 0.45 * _waves(s, rng, 250, 900, 6), 0.35, 1.4)
    _waves(s, rng, 7, 45); _waves(s, rng, 5, 30)
    e1 = np.clip(0.8 + 0.6 * _waves(s, rng, 40, 200, 8), 0.0, 1.8)
    return env, e1


def displacement(st, s, offs, fade):
    """Matrix (len(s), len(offs)) of vertical displacements. Between two rows of the stroke (2 m) the very edge goes straight
    from one to the other, like the verge that starts there: with its own waves, gaps of up to 14 mm opened on bad roads."""
    s, offs = np.asarray(s, float), np.asarray(offs, float)
    h = _displacement(st, s, offs)
    edge = np.flatnonzero(np.abs(np.abs(offs) - st.hw) < 1e-9)
    if len(edge) and len(s):
        a = max(int(np.searchsorted(st.s, s.min(), "right")) - 1, 0); b = int(np.searchsorted(st.s, s.max(), "left")) + 1
        he = _displacement(st, st.s[a:b], offs[edge])
        for c, k in enumerate(edge):
            h[:, k] = np.interp(s, st.s[a:b], he[:, c])
    return h * np.asarray(fade)[:, None] + calming.relief(st, s, offs)


def _displacement(st, s, offs):
    wave, roll, rutd, edge, chop = (param(st, s, n)[:, None] for n in ("wave", "roll", "rut", "edge", "chop"))
    rng = np.random.default_rng(st.surf_rng_seed)
    env = np.clip(0.75 + 0.45 * _waves(s, rng, 250, 900, 6), 0.35, 1.4)      # surface condition by stretches
    w1 = _waves(s, rng, 7, 45)                                               # common undulation
    w2 = _waves(s, rng, 5, 30)                                               # warp (side to side)
    e1 = np.clip(0.8 + 0.6 * _waves(s, rng, 40, 200, 8), 0.0, 1.8)           # variable edge sinking
    o = np.asarray(offs)[None, :]
    hw = st.hw
    h = wave * env[:, None] * (w1[:, None] + roll * w2[:, None] * (o / hw))
    # ruts: two per lane, deeper where the surface is worse
    lane_c = hw / 2
    rut = np.zeros_like(h)
    for c in (-lane_c - WHEEL, -lane_c + WHEEL, lane_c - WHEEL, lane_c + WHEEL):
        rut += np.exp(-0.5 * ((o - c) / RUT_SIGMA) ** 2)
    h -= rutd * env[:, None] * rut
    # sunken edges: last 0.7 m
    t = np.clip((np.abs(o) - (hw - 0.7)) / 0.7, 0, 1)
    h -= edge * e1[:, None] * t ** 2
    # chop: short waves, only on bad roads. They fade out towards the edge
    if chop.any():
        h += chop * env[:, None] * _waves(s, np.random.default_rng(st.surf_rng_seed + 500_000), 3, 6)[:, None] * (1 - t)
    # potholes: cosine bowl
    for s0, o0, r, dep in st.surf_holes:
        near = np.abs(s - s0) < r + 1
        if not near.any():
            continue
        d = np.hypot((s[near, None] - s0), (o - o0)) / r
        h[near] -= dep * np.where(d < 1, 0.5 * (1 + np.cos(np.pi * d)), 0.0)
    return h


CENTER_STRIP = 0.15      # half-width of the centre line strip (road markings on the same vertices)


def columns(hw):
    """Lateral positions of the mesh: edges, sunken edge zone, ruts with their shoulders, centreline and the centre
    line strip (±CENTER_STRIP), which are always kept."""
    lane_c = hw / 2
    must = [0.0, -CENTER_STRIP, CENTER_STRIP, -hw, hw]
    opt = []
    for sgn in (-1, 1):
        opt += [sgn * (hw - 0.35), sgn * (hw - 0.7)]
        for w in (-WHEEL, WHEEL):
            for d in (-0.35, 0.0, 0.35):
                opt.append(sgn * (lane_c + w + d))
    keep = list(must)
    for x in sorted(opt, key=abs):
        if abs(x) < hw - 1e-6 and min(abs(x - k) for k in keep) > 0.12:
            keep.append(x)
    return np.array(sorted(keep))


# ------------------------------------------------------------------------------ superelevation
CROWN = 0.02
PMAX = {"primary": 0.07, "secondary": 0.06, "tertiary": 0.05}   # maximum superelevation per class (old roads: a bit less)
R_FULL = 250.0                                                   # radius below which the maximum is reached


def section(e, o):
    """Height relative to the centreline at lateral position o (+ left) for superelevation e (+ left-hand bend).
    e = 0: two-way crown (-CROWN). 0 < |e| < CROWN: the outer side turns from -CROWN to +CROWN.
    |e| >= CROWN: a single plane with slope |e| towards the inside of the bend."""
    e = np.asarray(e, float); o = np.asarray(o, float)
    ae = np.abs(e)
    g_in = -np.maximum(CROWN, ae)
    g_out = np.where(ae < CROWN, -CROWN + 2 * ae, ae)
    inner = (o * np.sign(e)) > 0
    return np.where(inner, g_in, g_out) * np.abs(o)


def superelevation(st):
    """Superelevation along the stroke: by radius and class, with smooth transitions (~50 m) and zero at junctions
    and map ends (where the section is the crowned one the joins use)."""
    from scipy.ndimage import gaussian_filter1d
    k = gaussian_filter1d(st.k, 5, mode="nearest")
    R = 1 / np.maximum(np.abs(k), 1e-5)
    p = PMAX[st.cls] * np.minimum(1.0, R_FULL / R)
    e = gaussian_filter1d(np.sign(k) * p, 8, mode="nearest")
    st.e = e * st.surf_fade
