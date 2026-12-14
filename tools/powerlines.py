"""Overhead power lines: the supports (lattice towers and concrete, wood and steel poles), their cables and textures.

Geometry only: no map and no config are read here. Local frame of a support: x across the line, y along it, z up, with
its foot at z = 0. A part is (material, positions (n, 3), uv (n, 2), triangles (m, 3)); v = 0 is the bottom row of the
textures' images turned upside down (row 0 = top, as in dds.encode_bc), so v grows downwards in the image.
"""
from __future__ import annotations

import numpy as np

SINK = 1.5              # m every support goes into the ground, so that it does not float on a slope
CABLE_HV = 45.0         # kV from which a line counts as high voltage (sag, width and height of the poles)
TILE = 1.0              # lattice texture repeats once per panel
MATERIALS = ("pw_lattice", "pw_steel", "pw_concrete", "pw_holes", "pw_wood", "pw_insulator", "pw_cable")
ALPHA = ("pw_lattice", "pw_insulator")          # alpha tested

# lattice towers by voltage: height, half-width of the body at (z), crossarm levels as (z, length from the axis),
# depth of a crossarm and length of the insulator strings
TOWERS = {
    220: dict(h=45.0, body=((0, 4.2), (27.5, 1.45), (40, 1.05), (45, 0.08)), arms=((28.0, 7.2), (34.0, 8.0), (40.0, 6.6)),
              arm_h=1.8, ins=2.4, leg=0.13),
    110: dict(h=30.0, body=((0, 2.7), (18.5, 1.0), (26.5, 0.75), (30, 0.06)), arms=((19.0, 4.2), (23.0, 4.8), (27.0, 3.9)),
              arm_h=1.2, ins=1.4, leg=0.09),
    45: dict(h=20.0, body=((0, 1.6), (12.5, 0.62), (17.7, 0.48), (20, 0.05)), arms=((13.0, 2.3), (15.5, 2.7), (18.0, 2.1)),
             arm_h=0.8, ins=0.8, leg=0.065),
    0: dict(h=13.0, body=((0, 0.55), (13, 0.24)), arms=((12.2, 1.5),), arm_h=0.45, ins=0.35, leg=0.045),
}
POLE_H = dict(concrete=(11.0, 16.0), wood=(10.0, 16.0), steel=(11.0, 16.0))     # below / from CABLE_HV


def tower_class(kv) -> int:
    kv = kv or 0.0
    return 220 if kv >= 220 else 110 if kv >= 110 else 45 if kv >= CABLE_HV else 0


# ------------------------------------------------------------------------------------------------ primitives
def _part(mat, P, U, T):
    return (mat, np.asarray(P, float), np.asarray(U, float), np.asarray(T, np.int64))


def _double(mat, P, U, T):
    """Both sides, each with its own vertices (shared ones would cancel the normals)."""
    P, U, T = np.asarray(P, float), np.asarray(U, float), np.asarray(T, np.int64)
    return (mat, np.vstack([P, P]), np.vstack([U, U]), np.vstack([T, T[:, [0, 2, 1]] + len(P)]))


def rings(mat, centres, radii, sides=4, turn=np.pi / 4, v_scale=1.0, cap=False):
    """Tube through `centres` with a radius per ring. sides = 4 and turn = pi/4 give a square section whose faces
    look along x and y (radius = half the side x sqrt 2)."""
    C = np.asarray(centres, float); R = np.asarray(radii, float)
    axis = np.gradient(C, axis=0)
    axis /= np.linalg.norm(axis, axis=1, keepdims=True)
    ref = np.where(np.abs(axis[:, 2:3]) > 0.9, [[1.0, 0, 0]], [[0, 0, 1.0]])
    a = ref - axis * (ref * axis).sum(1, keepdims=True)
    a /= np.linalg.norm(a, axis=1, keepdims=True)
    b = np.cross(axis, a)
    ang = turn + np.arange(sides + 1) * 2 * np.pi / sides
    P = C[:, None] + R[:, None, None] * (np.cos(ang)[None, :, None] * a[:, None] + np.sin(ang)[None, :, None] * b[:, None])
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(C, axis=0), axis=1))] / v_scale
    U = np.stack(np.broadcast_arrays(np.arange(sides + 1)[None, :] / sides, -s[:, None]), -1)
    n, m = len(C), sides + 1
    T = []
    for i in range(n - 1):
        for j in range(sides):
            p, q = i * m + j, (i + 1) * m + j
            T += [(p, p + 1, q + 1), (p, q + 1, q)]
    P, U = P.reshape(-1, 3), U.reshape(-1, 2)
    if cap:
        base, k = len(P), (n - 1) * m
        P = np.vstack([P, C[-1]]); U = np.vstack([U, [0.5, 0]])
        T += [(k + j, k + j + 1, base) for j in range(sides)]
    return _part(mat, P, U, T)


def beam(p0, p1, r, mat="pw_steel", sides=3):
    return rings(mat, [p0, p1], [r, r], sides=sides, turn=0.0)


def lattice_face(corners, n=1):
    """One panel of lattice on the quad (bottom left, bottom right, top right, top left), seen from both sides. A fan
    around the crossing of the diagonals keeps them straight when the quad is a trapezoid."""
    a, b, c, d = (np.asarray(p, float) for p in corners)
    wb, wt = np.linalg.norm(b - a), np.linalg.norm(c - d)
    t = wb / max(wb + wt, 1e-6)
    mid = (a + (c - a) * t + b + (d - b) * t) / 2
    P = [a, b, c, d, mid]
    U = [(0, 1), (n, 1), (n, 0), (0, 0), (n / 2, 0.5)]
    T = [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]
    return _double("pw_lattice", P, U, T)


def insulator(top, length, width):
    """String of discs hanging from `top` (length < 0: standing on it): two crossed quads."""
    x, y, z = top
    out = []
    for dx, dy in ((width / 2, 0), (0, width / 2)):
        P = [(x - dx, y - dy, z - length), (x + dx, y + dy, z - length), (x + dx, y + dy, z), (x - dx, y - dy, z)]
        reps = max(1, round(abs(length) / 0.6))
        out.append(_double("pw_insulator", P, [(0, reps), (1, reps), (1, 0), (0, 0)], [(0, 1, 2), (0, 2, 3)]))
    return out


# ------------------------------------------------------------------------------------------------ lattice towers
def _tower(spec, cables):
    body = np.array(spec["body"], float)
    hw = lambda z: float(np.interp(z, body[:, 0], body[:, 1]))
    parts = []
    corners = ((-1, -1), (1, -1), (1, 1), (-1, 1))
    for sx, sy in corners:                                                       # the four legs: real bars
        pts = [(sx * w, sy * w, z) for z, w in body]
        pts = [(sx * body[0, 1], sy * body[0, 1], -SINK)] + pts
        parts.append(rings("pw_steel", pts, [spec["leg"]] * len(pts), sides=3, turn=0.0))
    # panels about as high as wide, cut at the bends of the body and at the crossarms
    cuts = sorted(set(body[:, 0]) | {z for z, _ in spec["arms"]})
    zs = [0.0]
    for z0, z1 in zip(cuts, cuts[1:]):
        z = z0
        while z1 - z > 1e-6:
            step = max(2.2 * hw(z), spec["h"] / 30)
            step = z1 - z if z1 - z < 1.5 * step else step
            z += step
            zs.append(z)
    for z0, z1 in zip(zs, zs[1:]):
        a, b = hw(z0), hw(z1)
        for k in range(4):                                                       # four faces
            (x0, y0), (x1, y1) = corners[k], corners[(k + 1) % 4]
            parts.append(lattice_face([(x0 * a, y0 * a, z0), (x1 * a, y1 * a, z0), (x1 * b, y1 * b, z1), (x0 * b, y0 * b, z1)]))
    arms = list(spec["arms"])
    if len(arms) == 1 and cables > 3:                                            # narrow tower with two circuits
        arms = [(arms[0][0] - 1.6, arms[0][1]), arms[0]]
    for z, length in arms:
        for side in (-1, 1):
            parts += _arm(side, z, length, hw(z), hw(z + spec["arm_h"]), spec["arm_h"], spec["leg"])
    # where the cables hang
    ins = spec["ins"]
    attach = []

    def hang(x, z):
        parts.extend(insulator((x, 0.0, z), ins, max(0.16, ins * 0.13)))
        attach.append((x, 0.0, z - ins))

    if len(spec["arms"]) == 1:
        for z, length in arms:
            hang(-length, z); hang(length, z)
            if cables <= 3:                                                      # third one in the middle, on top
                top = spec["h"]
                parts.extend(insulator((0.0, 0.0, top + ins), ins, 0.16))
                attach.insert(1, (0.0, 0.0, top + ins))
        earth = None
    else:
        for k, (z, length) in enumerate(arms):
            if cables >= 6:
                hang(-length, z); hang(length, z)
            else:                                                                # one per level, alternate sides
                hang(length if k % 2 else -length, z)
        earth = (0.0, 0.0, spec["h"])
    return parts, np.array(attach), earth


def _arm(side, z, length, hw, hw_top, arm_h, leg):
    """Tapered crossarm: three faces of lattice and its chords."""
    tip_y, tip_h = 0.12, 0.12
    r = leg * 0.7
    low = [np.array((side * hw, s * hw, z)) for s in (-1, 1)]
    top = [np.array((side * hw_top, s * hw_top, z + arm_h)) for s in (-1, 1)]
    tl = [np.array((side * length, s * tip_y, z)) for s in (-1, 1)]
    tt = [np.array((side * length, s * tip_y, z + tip_h)) for s in (-1, 1)]
    n = max(2, round((length - hw) / (arm_h * 0.9)))
    parts = []
    for k in (0, 1):
        quad = [low[k], tl[k], tt[k], top[k]]
        for i in range(n):                                                       # panels along the arm
            f0, f1 = i / n, (i + 1) / n
            q = lambda a, b, f: a + (b - a) * f
            parts.append(lattice_face([q(quad[0], quad[1], f0), q(quad[0], quad[1], f1),
                                       q(quad[3], quad[2], f1), q(quad[3], quad[2], f0)]))
        parts.append(beam(low[k], tl[k], r))
        parts.append(beam(top[k], tt[k], r))
    parts.append(lattice_face([low[0], low[1], tl[1], tl[0]], n))
    parts.append(beam(tl[0], tl[1], r))
    return parts


# ------------------------------------------------------------------------------------------------ poles
def _concrete(h, hv):
    """Square tapered pole with rectangular hollows through two opposite faces in its lower two thirds."""
    a0, a1 = (0.62, 0.28) if hv else (0.42, 0.20)
    side = lambda z: a0 + (a1 - a0) * z / h
    zs = [-SINK, h * 2 / 3, h]
    P, U, T = {"pw_concrete": [], "pw_holes": []}, {"pw_concrete": [], "pw_holes": []}, {"pw_concrete": [], "pw_holes": []}

    def quad(mat, pts, uv):
        n = len(P[mat])
        P[mat] += pts; U[mat] += uv; T[mat] += [(n, n + 1, n + 2), (n, n + 2, n + 3)]

    corners = ((-1, -1), (1, -1), (1, 1), (-1, 1))
    for z0, z1 in zip(zs, zs[1:]):
        for k in range(4):
            (x0, y0), (x1, y1) = corners[k], corners[(k + 1) % 4]
            a, b = side(max(z0, 0)) / 2, side(z1) / 2
            mat = "pw_holes" if k in (0, 2) and z0 < 0 else "pw_concrete"
            v0, v1 = -z0 / 0.9, -z1 / 0.9
            quad(mat, [(x0 * a, y0 * a, z0), (x1 * a, y1 * a, z0), (x1 * b, y1 * b, z1), (x0 * b, y0 * b, z1)],
                 [(0, v0), (1, v0), (1, v1), (0, v1)])
    t = a1 / 2
    quad("pw_concrete", [(-t, -t, h), (t, -t, h), (t, t, h), (-t, t, h)], [(0, 0), (1, 0), (1, 0.2), (0, 0.2)])
    return [_part(m, P[m], U[m], T[m]) for m in P]


def _wood(h, rng):
    """Round, slightly crooked and uneven trunk."""
    zs = np.r_[-SINK, np.arange(0, h, 1.4), h]
    r = np.interp(zs, [0, h], [0.17, 0.11]) * rng.uniform(0.93, 1.07, len(zs))
    off = np.cumsum(rng.normal(0, 0.018, (len(zs), 2)), axis=0)
    off -= off[1]
    return [rings("pw_wood", np.column_stack([off, zs]), r, sides=8, turn=0.0, v_scale=2.5, cap=True)], off[-1]


def _tube(h, hv):
    r0, r1 = (0.26, 0.14) if hv else (0.17, 0.09)
    return [rings("pw_steel", [(0, 0, -SINK), (0, 0, 0), (0, 0, h)], [r0, r0, r1], sides=10, turn=0.0, v_scale=3.0, cap=True)]


def _pole(kind, h, kv, cables, rng):
    hv = (kv or 0.0) >= CABLE_HV
    top = np.zeros(3)
    if kind == "concrete":
        parts = _concrete(h, hv)
    elif kind == "steel":
        parts = _tube(h, hv)
    else:
        parts, off = _wood(h, rng)
        top[:2] = off
    attach = []
    ox, oy = top[0], top[1]
    if kind == "wood" and kv is not None and kv < 1.0:                           # low voltage: two wires, no crossarm
        for side, z in ((-1, h - 0.15), (1, h - 0.6)):
            x = ox + side * 0.22
            parts.append(beam((ox, oy, z - 0.08), (x, oy, z - 0.08), 0.02))
            parts += insulator((x, oy, z + 0.1), 0.18, 0.11)
            attach.append((x, oy, z + 0.1))
        return parts, np.array(attach), None
    mat = "pw_wood" if kind == "wood" else "pw_steel"
    thick = 0.075 if hv else 0.05
    half = 2.0 if hv else 0.95
    n = 3 if cables >= 6 else 1
    step = 1.9 if hv else 0.8
    for k in range(n):
        z = h - (0.35 if not hv else 0.9) - k * step
        length = half * (1.15 if n == 3 and k == 1 else 1.0)
        parts.append(rings(mat, [(ox - length, oy, z), (ox + length, oy, z)], [thick * 1.3] * 2, sides=4))
        for s in (-1, 1):                                                        # braces
            parts.append(beam((ox + s * length * 0.55, oy, z), (ox, oy, z - length * 0.35), 0.025))
        xs = (-length + 0.08, length - 0.08)
        for x in xs:
            if hv:
                parts += insulator((ox + x, oy, z), 0.8, 0.18)
                attach.append((ox + x, oy, z - 0.8))
            else:
                parts += insulator((ox + x, oy, z + 0.24), 0.2, 0.12)
                attach.append((ox + x, oy, z + 0.24))
    if n == 1:                                                                   # three wires: the third on the top
        ins = 0.8 if hv else 0.22
        parts += insulator((ox, oy, h + ins), ins, 0.18 if hv else 0.12)
        attach.insert(1, (ox, oy, h + ins))
    return parts, np.array(attach), None


def support(kind, kv=None, cables=3, rng=None, height=None):
    """(parts, attach, earth): one support, the points (n, 3) its cables leave from, always in the same order, and the
    point of the earth wire or None. kind: "tower", "concrete", "wood" or "steel"; height: from OSM, if given."""
    rng = rng if rng is not None else np.random.default_rng(0)
    cables = 6 if cables and cables >= 6 else 3
    if kind == "tower":
        spec = TOWERS[tower_class(kv)]
        parts, attach, earth = _tower(spec, cables)
        s = float(np.clip(height / spec["h"], 0.6, 1.6)) if height else 1.0
        if s != 1.0:
            parts = [(m, P * s, U, T) for m, P, U, T in parts]
            attach, earth = attach * s, None if earth is None else tuple(np.array(earth) * s)
        return parts, attach, None if earth is None else np.array(earth)
    h = float(np.clip(height, 6.0, 30.0)) if height else POLE_H[kind][(kv or 0.0) >= CABLE_HV]
    return _pole(kind, h, kv, cables, rng)


def turned(P, at, yaw):
    """Local positions of a support -> map (east, north, height). yaw: direction of the line, from the east."""
    P = np.asarray(P, float)
    d = np.array((np.cos(yaw), np.sin(yaw)))
    x = np.array((d[1], -d[0]))
    xy = P[..., 0:1] * x + P[..., 1:2] * d
    return np.concatenate([xy + at[:2], P[..., 2:3] + at[2]], -1)


# ------------------------------------------------------------------------------------------------ cables
def sag_of(span, kv):
    return span * (0.03 if (kv or 0.0) >= CABLE_HV else 0.015)


def width_of(kv):
    """Wider than the real conductor, or it flickers from far away."""
    return 0.06 if (kv or 0.0) >= CABLE_HV else 0.04


def cable(p0, p1, sag, width):
    """Parabola from p0 to p1: two crossed ribbons, seen from both sides."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    span = np.linalg.norm((p1 - p0)[:2])
    n = int(np.clip(round(span / 12), 6, 32))
    t = np.linspace(0, 1, n + 1)[:, None]
    C = p0 + (p1 - p0) * t
    C[:, 2] -= 4 * sag * t[:, 0] * (1 - t[:, 0])
    d = p1 - p0; d[2] = 0; d /= max(np.linalg.norm(d), 1e-9)
    across = np.array((-d[1], d[0], 0.0)) * width / 2
    up = np.array((0.0, 0.0, width / 2))
    out = []
    for off in (across, up):
        P = np.stack([C - off, C + off], 1).reshape(-1, 3)
        U = np.stack([np.repeat(t[:, 0] * span, 2), np.tile((0.0, 1.0), n + 1)], 1)
        T = [q for i in range(n) for q in ((2 * i, 2 * i + 2, 2 * i + 3), (2 * i, 2 * i + 3, 2 * i + 1))]
        out.append(_double("pw_cable", P, U, T))
    return out


# ------------------------------------------------------------------------------------------------ textures
def _noise(rng, h, w, colour, amp, cell=(8, 8)):
    """Flat colour with blotches of `cell` px (tileable) and grain."""
    low = rng.normal(0, 1, (max(1, h // cell[0]), max(1, w // cell[1])))
    low = np.kron(low, np.ones((cell[0], cell[1])))[:h, :w]
    f = 1 + amp * (0.7 * low + 0.5 * rng.normal(0, 1, (h, w)))
    img = np.clip(np.array(colour, float)[None, None] * f[..., None], 0, 255)
    return np.dstack([img, np.full((h, w), 255.0)]).astype(np.uint8)


def textures(rng=None):
    """{material: (h, w, 4) uint8}, row 0 = top."""
    rng = rng if rng is not None else np.random.default_rng(7)
    out = {}
    # one panel of lattice: frame and cross of galvanized angle; transparent in between
    n = 256
    y, x = np.mgrid[0:n, 0:n] + 0.5
    bars = (x < 7) | (x > n - 7) | (y > n - 7) | (y < 5)
    bars |= (np.abs(x - y) < 4.5) | (np.abs(x + y - n) < 4.5)
    img = _noise(rng, n, n, (146, 152, 156), 0.07)
    img[..., 3] = np.where(bars, 255, 0)
    out["pw_lattice"] = img
    out["pw_steel"] = _noise(rng, 64, 64, (146, 152, 156), 0.07)
    out["pw_concrete"] = _noise(rng, 128, 64, (188, 185, 177), 0.05)
    # one repeat (0.9 m) with a hollow: dark inside, the upper edge in shadow and the lower one lit
    img = _noise(rng, 128, 64, (188, 185, 177), 0.05)
    img[18:110, 17:47, :3] = (58, 56, 52)
    img[18:30, 17:47, :3] = (34, 33, 31)
    img[104:110, 17:47, :3] = (128, 125, 118)
    out["pw_holes"] = img
    # weathered grey-brown wood with vertical cracks
    img = _noise(rng, 256, 64, (112, 98, 82), 0.09, cell=(32, 4))
    for _ in range(26):
        cx, cy, ln = rng.integers(0, 63), rng.integers(0, 200), rng.integers(20, 70)
        img[cy:cy + ln, cx:cx + 1, :3] = (img[cy:cy + ln, cx:cx + 1, :3] * 0.55).astype(np.uint8)
    out["pw_wood"] = img
    # glass / porcelain discs on a rod, one repeat = 4 discs
    img = _noise(rng, 128, 64, (74, 98, 92), 0.08)
    y, x = np.mgrid[0:128, 0:64] + 0.5
    k = y % 32
    disc = (k > 6) & (k < 24) & (np.abs(x - 32) < 30 - np.abs(k - 18) * 1.6)
    rod = np.abs(x - 32) < 6
    img[rod & ~disc, :3] = (70, 72, 74)
    img[..., 3] = np.where(disc | rod, 255, 0)
    out["pw_insulator"] = img
    out["pw_cable"] = _noise(rng, 16, 16, (66, 68, 72), 0.03)
    return out
