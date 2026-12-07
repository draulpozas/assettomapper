"""Road surface irregularities: undulations, ruts, sunken edges and potholes, by road class.

All are vertical displacements (m) on the theoretical cross-section of the carriageway, in road coordinates
(s along, o lateral, + to the left). They fade out near junctions and map ends (FADE_*), where several surfaces
meet and must match to the millimetre.
"""
from __future__ import annotations

import numpy as np

# per class: RMS of the undulation, ruts, edge sinking, potholes per km
PARAMS = {
    "primary":   dict(wave=0.004, roll=0.4, rut=0.004, edge=0.000, holes=0.4),
    "secondary": dict(wave=0.007, roll=0.6, rut=0.007, edge=0.012, holes=2.5),
    "tertiary":  dict(wave=0.010, roll=0.8, rut=0.005, edge=0.025, holes=7.0),
}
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


def prepare(strokes, nodes):
    """Per stroke: attenuation factor per row and list of potholes (s, o, radius, depth)."""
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
        P = PARAMS[st.cls]
        rng = np.random.default_rng(1000 + st.id)
        L = st.s[-1]
        st.surf_rng_seed = 2000 + st.id
        nh = rng.poisson(P["holes"] * L / 1000)
        lane_c = st.hw / 2
        holes = []
        for _ in range(nh):
            s0 = rng.uniform(0, L)
            side = rng.choice([-1, 1])
            o0 = side * (lane_c + rng.choice([-WHEEL, WHEEL]) + rng.normal(0, 0.25))
            holes.append((s0, o0, rng.uniform(0.35, 0.8), rng.uniform(0.012, 0.032)))
        st.surf_holes = np.array(holes).reshape(-1, 4)
        # stretches more or less battered (hundreds of metres)
        st.surf_env = None


def condition(st, s):
    """(surface condition env, edge sinking e1) along s: same series as displacement()."""
    rng = np.random.default_rng(st.surf_rng_seed)
    env = np.clip(0.75 + 0.45 * _waves(s, rng, 250, 900, 6), 0.35, 1.4)
    _waves(s, rng, 7, 45); _waves(s, rng, 5, 30)
    e1 = np.clip(0.8 + 0.6 * _waves(s, rng, 40, 200, 8), 0.0, 1.8)
    return env, e1


def displacement(st, s, offs, fade):
    """Matrix (len(s), len(offs)) of vertical displacements."""
    P = PARAMS[st.cls]
    rng = np.random.default_rng(st.surf_rng_seed)
    env = np.clip(0.75 + 0.45 * _waves(s, rng, 250, 900, 6), 0.35, 1.4)      # surface condition by stretches
    w1 = _waves(s, rng, 7, 45)                                               # common undulation
    w2 = _waves(s, rng, 5, 30)                                               # warp (side to side)
    e1 = np.clip(0.8 + 0.6 * _waves(s, rng, 40, 200, 8), 0.0, 1.8)           # variable edge sinking
    o = np.asarray(offs)[None, :]
    hw = st.hw
    h = P["wave"] * env[:, None] * (w1[:, None] + P["roll"] * w2[:, None] * (o / hw))
    # ruts: two per lane, deeper where the surface is worse
    lane_c = hw / 2
    rut = np.zeros_like(h)
    for c in (-lane_c - WHEEL, -lane_c + WHEEL, lane_c - WHEEL, lane_c + WHEEL):
        rut += np.exp(-0.5 * ((o - c) / RUT_SIGMA) ** 2)
    h -= P["rut"] * env[:, None] * rut
    # sunken edges: last 0.7 m
    if P["edge"] > 0:
        t = np.clip((np.abs(o) - (hw - 0.7)) / 0.7, 0, 1)
        h -= P["edge"] * e1[:, None] * t ** 2
    # potholes: cosine bowl
    for s0, o0, r, dep in st.surf_holes:
        near = np.abs(s - s0) < r + 1
        if not near.any():
            continue
        d = np.hypot((s[near, None] - s0), (o - o0)) / r
        h[near] -= dep * np.where(d < 1, 0.5 * (1 + np.cos(np.pi * d)), 0.0)
    return h * np.asarray(fade)[:, None]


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
