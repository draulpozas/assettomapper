"""Geometry of the drawings of the signs, without images or files: paths, rounded corners, thick strokes. Used by countries.py
(to check a drawing) and sign_design.py / sign_art.py (to draw it)."""
from __future__ import annotations

import re

import numpy as np

ARC_HEAD, ARC_LENGTH = 2.3, 1.4         # arrowhead of an arc: width and length, times the width of the stroke
_TOK = re.compile(r"[A-Za-z]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def path(d, n=10):
    """Subpaths (lists of (x, y)) of the SVG path data d: M m L l H h V v C c Z z, curves sampled in n steps."""
    toks = _TOK.findall(d)
    if re.sub(r"[\s,]", "", _TOK.sub("", d)) or not toks or toks[0] not in "Mm":
        raise ValueError("must be the data of an SVG path, starting with M")
    subs, cur = [], []
    x = y = sx = sy = 0.0
    cmd, i = None, 0

    def num():
        nonlocal i
        if i >= len(toks) or toks[i].isalpha():
            raise ValueError(f"a number is missing after {cmd!r}")
        v = float(toks[i]); i += 1
        return v

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]; i += 1
            if cmd in "Zz":
                if cur:
                    subs.append(cur)
                cur, x, y = [], sx, sy
                continue
        rel = cmd.islower()
        c = cmd.lower()
        if c == "m":
            if cur:
                subs.append(cur)
            a, b = num(), num()
            x, y = (x + a, y + b) if rel else (a, b)
            sx, sy = x, y
            cur = [(x, y)]
            cmd = "l" if rel else "L"                      # the pairs that follow are line segments
        elif c == "l":
            a, b = num(), num()
            x, y = (x + a, y + b) if rel else (a, b)
            cur.append((x, y))
        elif c == "h":
            a = num(); x = x + a if rel else a
            cur.append((x, y))
        elif c == "v":
            a = num(); y = y + a if rel else a
            cur.append((x, y))
        elif c == "c":
            p = [num() for _ in range(6)]
            if rel:
                p = [p[0] + x, p[1] + y, p[2] + x, p[3] + y, p[4] + x, p[5] + y]
            for t in np.linspace(0, 1, n + 1)[1:]:
                u = 1 - t
                cur.append((u ** 3 * x + 3 * u * u * t * p[0] + 3 * u * t * t * p[2] + t ** 3 * p[4],
                            u ** 3 * y + 3 * u * u * t * p[1] + 3 * u * t * t * p[3] + t ** 3 * p[5]))
            x, y = p[4], p[5]
        else:
            raise ValueError(f"path command {cmd!r}: only M, L, H, V, C and Z, or in lower case")
    if cur:
        subs.append(cur)
    return [[(float(a), float(b)) for a, b in s] for s in subs]


def rounded(pts, r, n=12):
    """Convex polygon with rounded corners (radius r, in the units of pts)."""
    pts = np.asarray(pts, float)
    out = []
    for k in range(len(pts)):
        v, a, b = pts[k], pts[k - 1], pts[(k + 1) % len(pts)]
        u1 = (a - v) / np.linalg.norm(a - v); u2 = (b - v) / np.linalg.norm(b - v)
        th = np.arccos(np.clip(u1 @ u2, -1, 1)) / 2
        if r <= 0:
            out.append(tuple(v)); continue
        d = r / np.tan(th)
        c = v + (u1 + u2) / np.linalg.norm(u1 + u2) * r / np.sin(th)
        p1, p2 = v + u1 * d, v + u2 * d
        a1, a2 = np.arctan2(*(p1 - c)[::-1]), np.arctan2(*(p2 - c)[::-1])
        da = (a2 - a1 + np.pi) % (2 * np.pi) - np.pi
        for t in np.linspace(0, 1, n):
            out.append(tuple(c + r * np.array([np.cos(a1 + da * t), np.sin(a1 + da * t)])))
    return out


def band(pts, w):
    """(outline, end, direction there) of a stroke of width w along a polyline."""
    P = np.asarray(pts, float)
    t = np.gradient(P, axis=0); t /= np.linalg.norm(t, axis=1)[:, None] + 1e-9
    n = np.column_stack([-t[:, 1], t[:, 0]]) * w / 2
    return [tuple(p) for p in np.vstack([P + n, (P - n)[::-1]])], P[-1], t[-1]


def head(tip, tg, w, wide=ARC_HEAD, length=ARC_LENGTH):
    """Arrowhead at the end `tip` (direction tg) of a stroke of width w."""
    nr = np.array([tg[1], -tg[0]]); hw = w * wide / 2
    return [tuple(tip + tg * w * length), tuple(tip + nr * hw), tuple(tip - nr * hw)]


def arc(cx, cy, r, a0, a1, w):
    """The two polygons, stroke and arrowhead, of an arc from a0 to a1 degrees (0 = to the right, growing anticlockwise)
    with an arrowhead at a1. y grows downwards."""
    a = np.radians(np.linspace(a0, a1, 48))
    line, end, tg = band(np.column_stack([cx + r * np.cos(a), cy - r * np.sin(a)]), w)
    return [line, head(end, tg, w)]
