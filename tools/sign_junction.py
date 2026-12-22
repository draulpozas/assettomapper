"""Layout of the advance sign of a junction: at which angle each arm is drawn, how long it is and where its label goes, so that
nothing touches anything. Only geometry: no text, no colours and no country. Used by sign_design.py.
"""
from __future__ import annotations

import numpy as np

STRETCH = (1.0, 1.35, 1.7, 2.1, 2.6, 3.2, 4.0)   # times the length of the arms: an arm grows to take its label past another one
# degrees between arms at least, as drawn: closer, the arrowheads merge. Without a ring they start at one point, so they need more
SEP, SEP_RING = 38.0, 28.0
SEP_STEM = 28.0                  # the same from the stem
STRAIGHT = 2.0                   # degrees: an arm turned more than this to one side is not moved to the other
WIDER = (0.0, 10.0, 20.0)        # degrees more between arms, tried in turn if the labels do not fit


def _bbox(e, label, place, gap):
    """Box (x0, y0, x1, y1) of a label next to the arm end e: beside it (l / r; centred on the end, or with its last line on
    it "^" or the first one "v"), or centred above (a) or below (b) it."""
    w, h = label.w, label.h
    if place in ("a", "b"):
        y = e[1] + 1.3 * gap if place == "a" else e[1] - 1.3 * gap - h
        return (e[0] - w / 2, y, e[0] + w / 2, y + h)
    y = e[1] - h / 2 if len(place) == 1 else e[1] - label.last if place[1] == "^" else e[1] + label.first - h
    x = e[0] + gap if place[0] == "r" else e[0] - gap - w
    return (x, y, x + w, y + h)


def _arrow(u, r0, e, w):
    """Convex polygons of the arrow of an arm: its shaft and its head, for a stroke of width w."""
    n = np.array([u[1], -u[0]])
    a, tip = u * r0, e - u * w * 1.2
    return [np.array([a + n * w / 2, tip + n * w / 2, tip - n * w / 2, a - n * w / 2]),
            np.array([tip + u * w * 1.3, tip + n * w * 1.2, tip - n * w * 1.2])]


def _hits(rects, arrows, pad=0.0):
    """bool (A, B): does a rectangle of rects[a] (A, n, 4), grown by pad, overlap a polygon of arrows[b]? arrows:
    [(B, vertices, 2)] convex polygons."""
    r = rects + np.array([-pad, -pad, pad, pad])
    box = r[..., [0, 1, 2, 1, 2, 3, 0, 3]].reshape(*r.shape[:2], 4, 2)
    out = np.zeros((len(rects), len(arrows[0])), bool)
    for q in arrows:                                     # separating axes: x, y and the normals of the polygon
        e = np.roll(q, -1, 1) - q
        nr = np.stack([-e[..., 1], e[..., 0]], -1)
        pq = np.einsum("bvi,bei->bve", q, nr)
        pr = np.einsum("anci,bei->anbec", box, nr)
        apart = ((pr.max(-1) <= pq.min(1)) | (pq.max(1) <= pr.min(-1))).any(-1)
        lo, hi = q.min(1), q.max(1)
        x = r[:, :, None]
        apart |= (x[..., 2] <= lo[:, 0]) | (hi[:, 0] <= x[..., 0]) | (x[..., 3] <= lo[:, 1]) | (hi[:, 1] <= x[..., 1])
        out |= (~apart).any(1)
    return out


def _overlap(a, b, pad=0.0):
    """bool (A, B): does a rectangle of a[i] (A, n, 4) overlap one of b[j] (B, m, 4)?"""
    a, b = a[:, :, None, None], b[None, None]
    return ((a[..., 0] < b[..., 2] + pad) & (b[..., 0] < a[..., 2] + pad)
            & (a[..., 1] < b[..., 3] + pad) & (b[..., 1] < a[..., 3] + pad)).any((1, 3))


def _stack(cs):
    """(label rectangles (N, n, 4), arrow polygons [(N, vertices, 2)]) of candidates of one arm."""
    return np.array([c["ink"] for c in cs]), [np.array([c["arrow"][i] for c in cs]) for i in range(2)]


def _clash(a, b, pad=0.0):
    """bool (A, B): do the candidates of two arms (_stack) get in each other's way?"""
    (ia, qa), (ib, qb) = a, b
    return _overlap(ia, ib, pad) | _hits(ia, qb, pad / 2) | _hits(ib, qa, pad / 2).T


def _on_fixed(c, dg, pad=0.0):
    """Is the label of a candidate on its own arrow, on the stem or on the ring?"""
    r0, w = dg["ring"], dg["width"] / 2
    ink = c["ink"] + np.array([-pad, -pad, pad, pad])
    if r0 and (np.hypot(np.clip(0.0, ink[:, 0], ink[:, 2]), np.clip(0.0, ink[:, 1], ink[:, 3])) < r0 + w).any():
        return True
    stem = np.array([[(-w, -dg["stem"] - r0), (w, -dg["stem"] - r0), (w, -r0), (-w, -r0)]])
    return bool(_hits(c["ink"][None], [stem], pad).any()
                or _hits(c["ink"][None], [q[None] for q in c["arrow"]], pad).any())


def _fit(cands, pad):
    """The cheapest candidate of each arm with none in the way of another, or None. cands: per arm, a list of dicts
    (cost, ink, arrow) sorted by cost, each one already clear of its own arrow, the stem and the ring. pad: m between them."""
    if not all(cands):
        return None
    st = [_stack(cs) for cs in cands]
    ok = {}
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            m = ~_clash(st[i], st[j], pad)
            ok[i, j], ok[j, i] = m, m.T
    cost = [np.array([c["cost"] for c in cs]) for cs in cands]
    best = [np.inf, None]
    left = [20000]                                      # nodes of the search: enough for any real junction

    def search(chosen, alive, total):
        left[0] -= 1
        if len(chosen) == len(cands):
            if total < best[0]:
                best[:] = [total, dict(chosen)]
            return
        todo = [i for i in range(len(cands)) if i not in chosen]
        low = sum(cost[i][alive[i]].min() for i in todo)
        if total + low >= best[0] or left[0] < 0:
            return
        i = min(todo, key=lambda t: alive[t].sum())     # the most constrained arm first
        for a in np.flatnonzero(alive[i]):
            nxt = {j: alive[j] & ok[i, j][a] for j in todo if j != i}
            if all(v.any() for v in nxt.values()):
                chosen[i] = a
                search(chosen, {**alive, **nxt}, total + cost[i][a])
                del chosen[i]

    search({}, {i: np.ones(len(cs), bool) for i, cs in enumerate(cands)}, 0.0)
    return None if best[1] is None else [cands[i][best[1][i]] for i in range(len(cands))]


def _spread(th, sep, stem=SEP_STEM):
    """The angles th (degrees, 0 = ahead, positive to the right) as they are drawn: at least sep apart from each other
    and stem from the stem, in the same left to right order, moved as little as possible (least sum of squares). An arm
    to one side does not end up on the other, unless the arms of one side do not fit in it."""
    order = np.argsort(th, kind="stable")
    t = np.array(th, float)[order]
    n = len(t)
    lo, hi = -180.0 + stem, 180.0 - stem
    off = np.arange(n) * min(sep, (hi - lo) / max(n - 1, 1))   # y = x - off only has to be non-decreasing
    for sides in (True, False):
        low = np.where(sides & (t > STRAIGHT), 0.0, lo)
        high = np.where(sides & (t < -STRAIGHT), 0.0, hi)
        low = np.maximum.accumulate(low - off)
        high = np.minimum.accumulate((high - off)[::-1])[::-1]
        if (low <= high + 1e-9).all():
            break
    blocks = []                                          # pool adjacent violators: [sum, count]
    for v in t - off:
        blocks.append([v, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] >= blocks[-1][0] / blocks[-1][1]:
            v2, c2 = blocks.pop()
            blocks[-1][0] += v2
            blocks[-1][1] += c2
    y = np.concatenate([np.full(c, v / c) for v, c in blocks]) if n else t
    x = np.clip(y, low, high) + off
    x = np.where(np.abs(x - t) < 1e-9, t, x)             # an arm that does not move keeps its exact angle
    out = np.empty(n)
    out[order] = x
    return list(out)


def layout(arms, dg):
    """Where everything goes on an advance sign: [dict(th=angle of the arm, u=direction, e=end, bx=label box, place, label)], in
    m from where the arms meet, y up. arms: [dict(th=degrees, label={"left" | "center" | "right": its Label with the lines
    aligned to that side})]. dg: dict(width, arm, stem, ring, gap, clear), m; ring 0: no roundabout. The arms are drawn at
    their real angles, opened where they would merge with each other or with the stem (_spread). Each label goes next to the
    end of its arm, to the side the arm points to. Where that makes labels overlap each other, an arrow, the stem or the
    ring, they move to another side of their arm's end, the arm growing if needed. Returns (arms, whether it could: False if some overlap)."""
    r0 = dg["ring"]
    sep = SEP_RING if r0 else SEP

    def candidate(a, th, stretch, place, cost):
        u = np.array([np.sin(np.radians(th)), np.cos(np.radians(th))])
        e = u * (r0 + dg["arm"] * stretch)
        label = a["label"][{"l": "right", "r": "left"}.get(place[0], "center")]
        bx = _bbox(e, label, place, dg["gap"])
        ink = np.array([(bx[0] + x0, bx[3] - y1, bx[0] + x1, bx[3] - y0) for x0, y0, x1, y1 in label.ink], float).reshape(-1, 4)
        return dict(th=th, u=u, e=e, bx=bx, place=place, cost=cost, label=label, arrow=_arrow(u, r0, e, dg["width"]), ink=ink)

    def natural(th):
        x = np.sin(np.radians(th))
        return "r" if x > 0.35 else "l" if x < -0.35 else "a"

    real = [a["th"] for a in arms]
    plain = [candidate(a, th, 1.0, natural(th), 0.0) for a, th in zip(arms, _spread(real, sep))]
    st = [_stack([p]) for p in plain]
    if not any(_on_fixed(p, dg) for p in plain) and not any(_clash(st[i], st[j]).any() for i in range(len(st)) for j in range(i)):
        return plain, True

    for more in WIDER:
        angles = _spread(real, sep + more)
        cands = []
        for a, th in zip(arms, angles):
            u = np.array([np.sin(np.radians(th)), np.cos(np.radians(th))])
            side = "r" if u[0] >= 0 else "l"
            other = "l" if side == "r" else "r"
            vert = "a" if u[1] >= 0 else "b"
            nat = "r" if u[0] > 0.35 else "l" if u[0] < -0.35 else vert
            places = {nat: 0.0}
            for pl, c in ((vert, 1.0), (side, 1.0), (side + "^", 1.3), (side + "v", 1.3), (other, 2.5),
                          (other + "^", 2.8), (other + "v", 2.8)):
                places.setdefault(pl, c)
            some = len(a["label"]["left"].ink) > 0
            cs = []
            for stretch in (STRETCH if some else (1.0,)):
                for pl, c in (places.items() if some else [(nat, 0.0)]):
                    q = candidate(a, th, stretch, pl, c + 3.0 * (stretch - 1.0))
                    if not _on_fixed(q, dg, dg["clear"] / 2):
                        cs.append(q)
            cands.append(sorted(cs, key=lambda q: q["cost"]))
        best = _fit(cands, dg["clear"])
        if best:
            return best, True
    return plain, False
