"""Stone guardrails: rows of old granite blocks instead of the metal rail on the narrow, worn roads of mountain passes, where
the ground is so steep that nobody has replaced them in decades.

They stand only where road_props.guardrail_sides already asks for a guardrail, on each side by itself, where all of this is true:
  - the carriageway is narrower than `width` m (the measured one, without the transitions: st.hw_raw);
  - the bumpiness level of the asphalt (surface.py, SURFACE_OVERRIDES) is `level` or more: not a road in perfect condition;
  - the natural terrain (DEM) gets more than `drop` m below the edge of the road within `reach` m of it;
  - the stretch is `min_len` m or longer, joining gaps of up to GAP m (width or drop around the limit).
The age of the asphalt does not count: it is random for each road.

Config (optional): STONE_GUARDRAILS = dict(width=6.5, level=2, drop=30, reach=60, min_len=200), or None for metal everywhere.
Checked without a build by tools/selftest_stone_rails.py.
"""
from __future__ import annotations

import zlib

import numpy as np

import mapcfg as _M
import road_props as rp

DEFAULTS = dict(width=6.5, level=2.0, drop=30.0, reach=60.0, min_len=200.0)
GAP = 60.0             # m: shorter gaps between two stretches of stone are stone too (where there is a guardrail)
PIECE = 40.0           # m: a piece of stone or metal shorter than this takes the kind of the one next to it
PROBE = 10.0           # m between the points where the drop is measured
FRONT = rp.GR_OFFSET - 0.05   # m from the edge of the carriageway to the road face (the collision of the metal one starts here too)
DEPTH, HEIGHT = 0.45, 0.58    # m of a block
FOOT = 0.9             # m the blocks go below the edge of the road: the ground falls away behind them
BLOCK = (0.9, 1.7)     # m: length of a block
JOINT = (0.12, 0.4)    # m between two blocks
GROUP = (3, 8)         # blocks in a row (min, max + 1) before a wider opening
OPENING = (0.6, 1.0)   # m: the wider openings; no car fits, and the collision goes on along them
# how far each block has moved from its place: m sideways at each end, m up or down (deviation, and at each end), m the top
# leans per m of height
SHIFT, SINK, TILT, LEAN = 0.04, 0.035, 0.03, 0.06
TILE = 2.0             # m covered by the texture


def options():
    """STONE_GUARDRAILS of the config with its defaults, or None if the map has them off."""
    v = getattr(_M.C, "STONE_GUARDRAILS", {})
    if v is None or v is False:
        return None
    v = {} if v is True else dict(v)
    extra = set(v) - set(DEFAULTS)
    if extra:
        raise ValueError(f"STONE_GUARDRAILS: unknown {', '.join(sorted(extra))} (known: {', '.join(DEFAULTS)})")
    return {**DEFAULTS, **v}


def drop_beyond(st, side, natural, reach):
    """m per row that the natural terrain gets below the edge of the road, at most, within reach m of it."""
    z = st.edge_z(np.arange(len(st.xy)), side)
    out = np.full(len(st.xy), -np.inf)
    for off in np.unique(np.r_[np.arange(PROBE, reach, PROBE), reach]):
        p = st.xy + (side * (st.hwv + off))[:, None] * st.left
        out = np.fmax(out, z - natural(p[:, 0], p[:, 1]))
    return out


def _pieces(v):
    """[(first, last + 1)] of the stretches of equal value of v."""
    cut = np.flatnonzero(np.diff(v.astype(int))) + 1
    return list(zip(np.r_[0, cut], np.r_[cut, len(v)]))


def _join(s, want, rail, min_len):
    """want with the gaps of up to GAP m joined and the stretches under min_len m removed, where there is a guardrail."""
    idx = np.flatnonzero(want & rail)
    out = np.zeros(len(s), bool)
    if not len(idx):
        return out
    for r in np.split(idx, np.flatnonzero(np.diff(s[idx]) > GAP) + 1):
        if s[r[-1]] - s[r[0]] >= min_len:
            out[r[0]:r[-1] + 1] = True
    out &= rail
    # within each guardrail, no scraps: guardrail_meshes leaves out the pieces under 20 m, and there would be a hole
    for a, b in _pieces(rail):
        if not rail[a]:
            continue
        while True:
            ps = _pieces(out[a:b])
            size = [s[a + q - 1] - s[a + p] for p, q in ps]
            k = int(np.argmin(size))
            if len(ps) < 2 or size[k] >= PIECE:
                break
            p, q = ps[k]
            out[a + p:a + q] = ~out[a + p]
    return out


def choose(st, sides, natural, o):
    """Masks per side of the rows of the guardrails (sides, of road_props.guardrail_sides) that are of stone."""
    none = {side: np.zeros(len(st.xy), bool) for side in sides}
    if o is None:
        return none
    road = (2 * st.hw_raw < o["width"] - 1e-6) & (st.surf_lv >= o["level"] - 0.01)
    if not road.any():
        return none
    return {side: _join(st.s, road & (drop_beyond(st, side, natural, o["reach"]) > o["drop"]), m, o["min_len"])
            for side, m in sides.items()}


def metal(sides, stone):
    """The rest of the guardrails, up to the first row of the stone ones so that there is no hole between them."""
    out = {}
    for side, m in sides.items():
        q = m & ~stone[side]
        near = np.r_[q[1:], False] | np.r_[False, q[:-1]]
        out[side] = q | (near & stone[side])
    return out


def _layout(length, rng):
    """[(from, to)] in m of the blocks of a wall of that length: groups with a narrow opening between them."""
    out, at, left = [], 0.0, int(rng.integers(*GROUP))
    while length - at >= BLOCK[0] / 2:
        ln = rng.uniform(*BLOCK)
        if length - at - ln < BLOCK[0] + OPENING[1]:     # the last one, or the last two
            ln = length - at if length - at <= BLOCK[1] else max((length - at - JOINT[1]) / 2, BLOCK[0])
        out.append((at, at + ln))
        left -= 1
        at += ln + (rng.uniform(*(OPENING if left == 0 else JOINT)))
        if left == 0:
            left = int(rng.integers(*GROUP))
    return out


def _block(A, B, ends, h, lean, uv0):
    """A block between the sections A and B: (pos, uv, tris). A, B: (front, back) points at the height of the road; h: height of
    the block at each end; ends: unit vector from A to B (KN5 axes); lean: m the block leans backwards per m of height."""
    c = 0.05                                             # worn upper edges
    def section(P, hh):
        f, b = P
        back = (b - f) / np.linalg.norm(b - f)
        w = lambda t, y: f + (b - f) * t + back * lean * y + np.array([0.0, y, 0.0])
        u = c / DEPTH
        return np.array([w(0, -FOOT), w(0.3 * u, hh - c), w(u, hh), w(1 - u, hh), w(1 - 0.3 * u, hh - c), w(1, -FOOT)])
    SA, SB = section(A, h[0]), section(B, h[1])
    ln = float(np.linalg.norm(SB[2] - SA[2]))
    arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(SA, axis=0), axis=1))]
    mid = (SA.mean(0) + SB.mean(0)) / 2
    P, U, T = [], [], []
    def face(q, uv, tri, want):
        base = sum(len(x) for x in P)
        P.append(q); U.append(np.asarray(uv) / TILE + uv0)
        T.append(rp._orient(q, tri, want) + base)
    for i in range(5):                                   # road face, worn edge, top, worn edge, back
        q = np.array([SA[i], SB[i], SB[i + 1], SA[i + 1]])
        face(q, [(0, -arc[i]), (ln, -arc[i]), (ln, -arc[i + 1]), (0, -arc[i + 1])], [[0, 1, 2], [0, 2, 3]], q.mean(0) - mid)
    fan = [[0, i, i + 1] for i in range(1, 5)]
    for S, want in ((SA, -ends), (SB, ends)):
        d = np.linalg.norm(S[:, [0, 2]] - S[0, [0, 2]], axis=1)
        face(S, np.column_stack([d, -(S[:, 1] - S[0, 1])]), fan, want)
    return np.vstack(P), np.vstack(U), np.vstack(T)


def meshes(st, stone, L):
    """(blocks, walls): the blocks, and the collision prism of each stretch (without the openings), as [(pos, uv, tris)]."""
    blocks, walls = [], []
    for side, mask in stone.items():
        for r in rp._runs(mask, 20.0):
            rng = np.random.default_rng(zlib.crc32(np.round(st.xy[r[0]]).astype(np.int64).tobytes()) + side)
            zb = st.edge_z(r, side) - 0.05
            line = []
            for off in (FRONT, FRONT + DEPTH):
                q = st.xy[r] + (side * (st.hwv[r] + off))[:, None] * st.left[r]
                X, Z = L(q[:, 0], q[:, 1])
                line.append(np.column_stack([X, zb, Z]))
            # along the wall, not along the road: in a tight bend the blocks would be longer on the outside
            s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(line[0][:, [0, 2]], axis=0), axis=1))]
            at = lambda P, d: np.array([np.interp(d, s, P[:, k]) for k in range(3)])
            for a, b in _layout(float(s[-1]), rng):
                A, B = [np.array([at(line[0], d), at(line[1], d)]) for d in (a, b)]
                across = (A[1] - A[0]) / (np.linalg.norm(A[1] - A[0]) + 1e-9)
                # decades of frost and knocks: no longer in line, level nor upright
                A, B = A + across * rng.uniform(-SHIFT, SHIFT), B + across * rng.uniform(-SHIFT, SHIFT)
                h = np.clip(HEIGHT + rng.normal(0, SINK) + rng.uniform(-TILT, TILT, 2), 0.42, 0.68)
                d = B[0] - A[0]
                blocks.append(_block(A, B, d / (np.linalg.norm(d) + 1e-9), h, rng.uniform(-LEAN / 2, LEAN), rng.random(2)))
            for i in range(0, len(r) - 1, 150):
                k = slice(i, i + 151)
                if len(r[k]) > 1:
                    walls.append(rp._wall_block(st, r[k], side, zb[k], L, front=FRONT, depth=DEPTH))
    return blocks, walls


def texture(n=1024):
    """Weathered granite with lichen, TILE x TILE m, seamless."""
    rng = np.random.default_rng(17)
    f = np.hypot(np.fft.fftfreq(n)[:, None], np.fft.rfftfreq(n)[None, :]) * n        # cycles per tile

    def noise(lo, hi, beta=1.0):
        """Periodic noise with lo to hi cycles per tile, mean 0 and deviation 1."""
        amp = np.where((f >= lo) & (f <= hi), 1 / np.maximum(f, 1) ** beta, 0)
        a = np.fft.irfft2(np.fft.rfft2(rng.normal(size=(n, n))) * amp, s=(n, n))
        return (a - a.mean()) / a.std()

    def spots(a, t, soft=0.25):
        return np.clip((a - t) / soft, 0, 1)[..., None]
    img = np.array([0.50, 0.465, 0.40]) * (1 + 0.10 * noise(1, 12) + 0.07 * noise(12, 90, 0.6) + 0.09 * noise(90, 500, 0.3))[..., None]
    img = img * (1 - 0.42 * spots(noise(60, 320, 0.4), 1.5))                          # pits and dark mica
    img = img * (1 - 0.30 * spots(noise(2, 30, 1.2), 0.9, 0.8))                        # damp stains
    pale, ochre = spots(noise(8, 120, 0.9), 1.35, 0.3), spots(noise(8, 120, 0.9), 2.0, 0.3)
    img = img * (1 - 0.55 * pale) + 0.55 * pale * np.array([0.68, 0.67, 0.58])          # lichen
    img = img * (1 - 0.5 * ochre) + 0.5 * ochre * np.array([0.60, 0.46, 0.20])
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)
