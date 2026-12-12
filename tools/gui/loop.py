"""The AI loop of a map (LOOP) from points clicked on the roads of network.json.

LOOP is [(road, (x, y) entry, (x, y) exit), …] in UTM: the stretches driven, in order, closing on the first one
(tools/layouts.py). Here the points are joined by the shortest way along the network that a car can drive: no turning
back in the middle of a road or at a junction, only on the turning pad of a map end; big roundabouts one way round.
Coordinates in this module are the local ones of network.json (m from the SW corner of its window).
"""
from __future__ import annotations

import heapq
import math

import numpy as np

JOIN = 6.0          # m: a road passing this close to a junction goes through it
LOOSE = 12.0        # m: an end without a junction this close to another road joins it
REACH = 30.0        # m: the same for the end of a road at a junction
MIN_RUN = 30.0      # m: shorter stretches are left to the join of their neighbours (the build trims 12 m each side)
MAX_TURN = 150.0    # degrees: a sharper change of heading at a junction is not driven
KEEP = 16           # points a stretch keeps when its ends are moved in (the build trims 6 at each)
U_COST = 20.0       # m added for turning round on a pad
MAX_KM = 120.0      # AI line: 30 000 points of 4 m (layouts.MAX_AI_POINTS)


class LoopError(ValueError):
    pass


class Net:
    def __init__(self, data: dict):
        self.x0, self.y0 = data["window"]["x0"], data["window"]["y0"]
        self.ref = [s["ref"] for s in data["strokes"]]
        self.xy = [np.asarray(s["pts"], float) for s in data["strokes"]]
        self.ends = [s["ends"] for s in data["strokes"]]
        self.s = [np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))] for p in self.xy]
        self.one_way = self._rings([bool(s.get("ring")) for s in data["strokes"]])
        self.groups = self._junctions({n["id"]: (n["x"], n["y"]) for n in data["nodes"]})

    def road_of(self, ref: str, p_in, p_out) -> int:
        """The road tools/layouts.py takes for a LOOP stretch (points in UTM): of those with that name, the one nearest
        to both points."""
        q_in, q_out = (np.array([p[0] - self.x0, p[1] - self.y0], float) for p in (p_in, p_out))
        cand = [k for k, r in enumerate(self.ref) if r == ref]
        if not cand:
            raise KeyError(ref)
        return min(cand, key=lambda k: self.near(k, q_in)[1] + self.near(k, q_out)[1])

    def near(self, k: int, q) -> tuple[int, float]:
        d = np.hypot(*(self.xy[k] - q).T)
        i = int(np.argmin(d))
        return i, float(d[i])

    def snap(self, q) -> tuple[int, int, float]:
        best = min(((self.near(k, q), k) for k in range(len(self.xy))), key=lambda e: e[0][1])
        return best[1], best[0][0], best[0][1]

    def _rings(self, ring):
        """+1 / -1: the only direction a big roundabout is driven in (counterclockwise), 0 elsewhere."""
        out = [0] * len(self.xy)
        for ref in {self.ref[k] for k in range(len(ring)) if ring[k]}:
            ks = [k for k in range(len(ring)) if ring[k] and self.ref[k] == ref]
            c = np.vstack([self.xy[k] for k in ks]).mean(0)
            for k in ks:
                p = self.xy[k] - c
                turn = float((p[:-1, 0] * p[1:, 1] - p[:-1, 1] * p[1:, 0]).sum())
                out[k] = 1 if turn > 0 else -1
        return out

    def _junctions(self, nodes):
        """[[(road, point index), …]]: the places where a car changes road."""
        groups = {}
        for nid, q in nodes.items():
            here = []
            for k in range(len(self.xy)):
                ends = [0 if j == 0 else len(self.xy[k]) - 1 for j in (0, 1) if self.ends[k][j] == nid]
                here += [(k, i) for i in ends]
                i, d = self.near(k, q)
                if d < JOIN and all(abs(self.s[k][i] - self.s[k][e]) > 2 * JOIN for e in ends):
                    here.append((k, i))
            if len(here) > 1:
                groups[nid] = here
        out = list(groups.values())
        joined = {p for g in out for p in g}
        for k in range(len(self.xy)):
            for j in (0, 1):
                e = self.ends[k][j]
                i = 0 if j == 0 else len(self.xy[k]) - 1
                if e == "mapend" or (k, i) in joined:
                    continue
                # an end at a junction whose other road passes a little further off, or a loose end next to a road
                near = [(self.near(o, self.xy[k][i]), o) for o in range(len(self.xy)) if o != k]
                if near:
                    (i2, d), o = min(near, key=lambda n: n[0][1])
                    if d < (REACH if isinstance(e, int) else LOOSE):
                        out.append([(k, i), (o, i2)])
        return out

    def heading(self, k: int, i: int, d: int, ahead: bool):
        """Direction of travel on road k around point i, going in direction d: after it (ahead) or before it."""
        step = d if ahead else -d
        j = i
        while 0 <= j + step < len(self.xy[k]) and abs(self.s[k][j] - self.s[k][i]) < 15.0:
            j += step
        v = self.xy[k][j] - self.xy[k][i] if ahead else self.xy[k][i] - self.xy[k][j]
        n = float(np.hypot(*v))
        return v / n if n > 0 else None

    def pad(self, k: int, i: int) -> bool:
        return (i == 0 and self.ends[k][0] == "mapend") or (i == len(self.xy[k]) - 1 and self.ends[k][1] == "mapend")


def solve(net: Net, points: list) -> list[tuple[int, int, int]]:
    """Points (x, y) → the stretches [(road, from index, to index)] of the shortest drivable closed way through them."""
    if len(points) < 2:
        raise LoopError("put at least two points on the roads")
    way = [net.snap(np.asarray(q, float)) for q in points]
    if any(w[2] > 100 for w in way):
        raise LoopError("a point is more than 100 m from every road")
    way = [(k, i) for k, i, _ in way]
    way = [w for n, w in enumerate(way) if w != way[n - 1]]
    if len(way) < 2:
        raise LoopError("the points fall on the same spot")
    # stops of each road: junctions, waypoints and ends
    stops = [{0, len(p) - 1} for p in net.xy]
    for g in net.groups:
        for k, i in g:
            stops[k].add(i)
    for k, i in way:
        stops[k].add(i)
    stops = [sorted(s) for s in stops]
    at = {}
    for g in net.groups:
        for k, i in g:
            at.setdefault((k, i), set()).update(x for x in g if x != (k, i))

    def moves(k, i, d):
        """(cost, road, index, direction, advanced) from road k, point i, heading d."""
        n = stops[k].index(i) + d
        if 0 <= n < len(stops[k]) and net.one_way[k] in (0, d):
            j = stops[k][n]
            yield abs(float(net.s[k][j] - net.s[k][i])), k, j, d, True
        came = net.heading(k, i, d, ahead=False)
        for k2, i2 in at.get((k, i), ()):
            for d2 in (1, -1):
                if (k2 == k and d2 == -d) or net.one_way[k2] not in (0, d2) or not 0 <= i2 + d2 < len(net.xy[k2]):
                    continue
                go = net.heading(k2, i2, d2, ahead=True)
                if came is not None and go is not None and \
                        math.degrees(math.acos(max(-1.0, min(1.0, float(came @ go))))) > MAX_TURN:
                    continue
                yield 1.0, k2, i2, d2, False
        outwards = 1 if i == len(net.xy[k]) - 1 else -1
        if net.pad(k, i) and d == outwards:
            yield U_COST, k, i, -d, False

    goals = way[1:] + way[:1]                     # reached in this order, ending where it starts

    def search(start):
        k0, i0, d0 = start
        first = (k0, i0, d0, 0)
        dist, back, heap = {first: 0.0}, {}, [(0.0, first)]
        while heap:
            c, v = heapq.heappop(heap)
            if c > dist[v]:
                continue
            k, i, d, done = v
            if done == len(goals):
                if (k, i, d) == start:
                    path = [v]
                    while path[-1] != first:
                        path.append(back[path[-1]])
                    return c, path[::-1]
            for w, k2, i2, d2, _ in moves(k, i, d):
                n = done
                if n < len(goals) and (k2, i2) == goals[n] and not (n == len(goals) - 1 and d2 != d0):
                    n += 1
                u = (k2, i2, d2, n)
                if c + w < dist.get(u, 1e18):
                    dist[u] = c + w
                    back[u] = v
                    heapq.heappush(heap, (c + w, u))
        return None

    k0, i0 = way[0]
    found = [r for r in (search((k0, i0, d)) for d in (1, -1) if net.one_way[k0] in (0, d)) if r]
    if not found:
        raise LoopError("there is no way round these points without turning back in the middle of a road: add a point on "
                        "another road, or end at a map end with a turning pad")
    path = min(found, key=lambda r: r[0])[1]
    runs = []
    for a, b in zip(path, path[1:]):
        if a[0] == b[0] and a[2] == b[2] and a[1] != b[1]:
            if runs and runs[-1][0] == a[0] and runs[-1][2] == a[1] and (runs[-1][2] - runs[-1][1]) * a[2] > 0:
                runs[-1][2] = b[1]
            else:
                runs.append([a[0], a[1], b[1]])
    return _tidy(net, runs)


def _length(net, r):
    return abs(float(net.s[r[0]][r[2]] - net.s[r[0]][r[1]]))


def _tidy(net, runs):
    """Short stretches out, the two halves of the stretch the loop starts in joined, and never a single stretch."""
    runs = [r for r in runs if _length(net, r) >= MIN_RUN]

    def joins(a, b):
        return a[0] == b[0] and a[2] == b[1] and (a[2] - a[1]) * (b[2] - b[1]) > 0

    n = 0
    while n < len(runs) - 1:
        if joins(runs[n], runs[n + 1]):
            runs[n][2] = runs[n + 1][2]
            del runs[n + 1]
        else:
            n += 1
    if len(runs) > 1 and joins(runs[-1], runs[0]):
        runs[0][1] = runs.pop()[1]
    if not runs:
        raise LoopError("the loop is too short: put the points further apart")
    if len(runs) == 1:
        k, a, b = runs[0]
        m = (a + b) // 2
        runs = [[k, a, m], [k, m, b]]
    return [tuple(r) for r in runs]


def there_and_back(net: Net) -> list:
    """The two turning pads furthest apart: the A and B of a map along one road."""
    pads = [net.xy[k][i] for k, p in enumerate(net.xy) for i in (0, len(p) - 1) if net.pad(k, i)]
    if len(pads) < 2:
        raise LoopError("there and back needs a turning pad at both ends of the road, and this network has "
                        f"{len(pads)}; on a ROUTE map set pad_start=True / pad_end=True and make the network again")
    a, b = max(((a, b) for a in pads for b in pads), key=lambda e: float(np.hypot(*(e[0] - e[1]))))
    return [a.tolist(), b.tolist()]


def to_config(net: Net, runs) -> list[tuple]:
    utm = lambda k, i: (int(round(net.x0 + net.xy[k][i][0])), int(round(net.y0 + net.xy[k][i][1])))
    out = []
    for k, a, b in runs:
        ref, step = net.ref[k], 1 if b > a else -1
        # roads of the same name with the same two ends (the halves of a roundabout): the points are taken a little
        # way into the road, so that only the one meant passes by both
        for inset in range(max(0, (abs(b - a) - KEEP) // 2) + 1):
            p_in, p_out = utm(k, a + step * inset), utm(k, b - step * inset)
            if net.road_of(ref, p_in, p_out) == k:
                break
        else:
            raise LoopError(f"two roads called {ref or '(no name)'} run too close together to be told apart: go round "
                            "them, or give them different names")
        out.append((ref, p_in, p_out))
    return out


def trace(net: Net, loop: list) -> tuple[list, float]:
    """An existing LOOP as runs of the network and their length in m; LoopError when it does not match."""
    runs = []
    for e in loop:
        try:
            ref, p_in, p_out = e
            k = net.road_of(ref, p_in, p_out)
            q_in = np.array([p_in[0] - net.x0, p_in[1] - net.y0], float)
            q_out = np.array([p_out[0] - net.x0, p_out[1] - net.y0], float)
        except KeyError:
            raise LoopError(f"LOOP names the road {e[0]}, which is not in the network") from None
        except (TypeError, ValueError):
            raise LoopError("LOOP is not a list of (road, entry, exit)") from None
        a, da = net.near(k, q_in)
        b, db = net.near(k, q_out)
        if max(da, db) > 150 or a == b:
            raise LoopError(f"the stretch of {ref} in LOOP does not fall on that road")
        runs.append((k, a, b))
    return runs, sum(_length(net, r) for r in runs)


def line(net: Net, runs) -> np.ndarray:
    """The loop as one polyline, local coordinates."""
    out = [net.xy[k][a:b + 1] if b >= a else net.xy[k][b:a + 1][::-1] for k, a, b in runs]
    return np.vstack(out + [out[0][:1]])
