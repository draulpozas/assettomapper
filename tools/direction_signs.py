"""Direction signs: advance sign before a junction (diagram with the destinations of each branch) and arrows at the junction.

Only at the junctions that are of some use in the map: nodes of the rendered network (network.json) with three or more
distinct arms of which at least two lead to some town. Two arms to the same node side by side (a road that overlaps
itself, or the two carriageways of a split road) count once. A branch that leads to no town gets no arrow and no
advance sign. A roundabout is a single node.

Destinations of each branch: the nearest town by road (place town / village / city; a hamlet only if no town can be
reached along that branch) among those reached sooner along that branch than along any other, plus the map's important
places (DIRECTION_TOWNS = ["Ciudad del Valle", ...] in the config; empty by default) for which that branch is the
shortest way. Distances in km along the network, to the point of the through-town stretch nearest to the OSM place
node; a town (not a hamlet) without a through-town stretch (place node without a residential polygon) within
NEAR_ANCHOR m of a road, at the nearest point of the road.

Towns outside the network: where a road of the network ends and the real road goes on (the edge of the map, or a road
that is not rendered), it is followed over the roads of osm.json (the window + 3 km; no other download), and the towns
reached that way count for the branches that lead to that end, adding the distance beyond it. A town with a much
shorter way to some other point of the same connected network (a side road; EXIT_DETOUR, EXIT_SLACK) is not reached
through an end. An important place with neither goes to the network point nearest to its place node (up to
FAR_ANCHOR m) and adds the rest in a straight line times FAR_FACTOR. The towns are the through-town stretches of
signs._town_rows (named residential polygons).
"""
from __future__ import annotations

import heapq

import numpy as np
from scipy.spatial import cKDTree

import countries
import mapcfg as _M
import roundabouts
import sign_text
from signs import name_along, piece, roads, style_at

JOIN = 15.0          # m: ends and connections closer than this are the same node
SAME_GAP = 20.0      # m: two arms to the same node closer than this along the way are the same road


# ------------------------------------------------------------------------------ network graph
class Graph:
    """Nodes (junctions, whole roundabouts, ends) and edges (stretches of a stroke between two nodes)."""

    def __init__(self, strokes):
        self.strokes = strokes
        pts = []                                   # (x, y, stroke, sample)
        for k, st in enumerate(strokes):
            n = len(st.xy)
            pts += [(*st.xy[0], k, 0), (*st.xy[-1], k, n - 1)]
            for e in (0, n - 1):                   # end of another stroke attached in the middle of this one
                for k2, o in enumerate(strokes):
                    if o is st:
                        continue
                    d, j = o.tree.query(st.xy[e])
                    if d < JOIN and 8 < j < len(o.xy) - 9:
                        pts.append((*o.xy[j], k2, int(j)))
                if hasattr(st, "i0"):                  # (the route, joined, can end on itself)
                    far = np.abs(st.s - st.s[e]) > 4 * JOIN
                    j = int(np.argmin(np.where(far, np.hypot(*(st.xy - st.xy[e]).T), np.inf)))
                    if np.hypot(*(st.xy[j] - st.xy[e])) < JOIN and 8 < j < n - 9:
                        pts.append((*st.xy[j], k, j))
        P = np.array([(p[0], p[1]) for p in pts])
        lab = -np.ones(len(pts), int)
        nv = 0
        self.ring_of = {}                          # node -> roundabout (only the nodes that are one)
        for rb in roundabouts.rings():             # a whole roundabout is one node
            m = np.hypot(*(P - rb["c"]).T) < rb["r"] + JOIN
            if m.any():
                self.ring_of[nv] = rb
                lab[m] = nv; nv += 1
        for a in range(len(pts)):
            if lab[a] >= 0:
                continue
            lab[a] = nv
            stack = [a]
            while stack:
                b = stack.pop()
                for c in np.flatnonzero((lab < 0) & (np.hypot(*(P - P[b]).T) < JOIN)):
                    lab[c] = nv; stack.append(c)
            nv += 1
        self.nv = nv
        self.pos = np.array([P[lab == v].mean(0) for v in range(nv)])
        # per stroke: samples with a node, in order; edges between consecutive ones with different nodes
        self.on = {}
        for (x, y, k, i), v in zip(pts, lab):
            self.on.setdefault(k, {})[i] = v
        self.adj = [[] for _ in range(nv)]         # (neighbour, length, stroke, exit sample, direction)
        self.marks = {}                            # stroke -> [(sample, node)] in order
        for k, st in enumerate(strokes):
            seq = sorted(self.on[k].items())
            clean = []
            for i, v in seq:                       # inside a roundabout: the first and last point of the node
                if clean and clean[-1][1] == v and len(clean) >= 2 and clean[-2][1] == v:
                    clean[-1] = (i, v)
                else:
                    clean.append((i, v))
            for n in range(len(clean) - 1, 0, -1):     # a loop of the route: it has two arms, that meet where it is cut
                (ia, va), (ib, vb) = clean[n - 1], clean[n]
                cuts = [int(i) for i in getattr(st, "i0", ()) if ia < i < ib and min(i - ia, ib - i) * 2 > 2 * JOIN]
                if va == vb and cuts:
                    clean.insert(n, (cuts[len(cuts) // 2], self.nv))
                    self.pos = np.vstack([self.pos, st.xy[clean[n][0]]]); self.adj.append([]); self.nv += 1
            self.marks[k] = clean
            for (ia, va), (ib, vb) in zip(clean[:-1], clean[1:]):
                if va == vb:
                    continue
                L = float(st.s[ib] - st.s[ia])
                self.adj[va].append((vb, L, k, ia, +1))
                self.adj[vb].append((va, L, k, ib, -1))

    def dijkstra(self, src):
        """Distance and exit branch (index in adj[src]) to each node from src."""
        D = np.full(self.nv, np.inf); B = np.full(self.nv, -1)
        D[src] = 0.0
        h = [(0.0, src, -1)]
        while h:
            d, v, b = heapq.heappop(h)
            if d > D[v]:
                continue
            for e, (w, L, k, i, dr) in enumerate(self.adj[v]):
                bb = e if v == src else b
                if d + L < D[w]:
                    D[w] = d + L; B[w] = bb
                    heapq.heappush(h, (d + L, w, bb))
        return D, B

    def point(self, arm, t):
        """Point t m along an arm (an entry of adj) from its node."""
        _, _, k, i, dr = arm
        st = self.strokes[k]
        s = st.s[i] + dr * t
        return np.array([np.interp(s, st.s, st.xy[:, 0]), np.interp(s, st.s, st.xy[:, 1])])

    def distinct(self, v):
        """For each arm of node v, the index of the first arm that is the same road (itself if none): two arms to the
        same node, of about the same length and side by side (a road that runs over itself, or the two carriageways of
        a split road)."""
        rep = []
        for e, a in enumerate(self.adj[v]):
            for f in range(e):
                b = self.adj[v][f]
                if (rep[f] == f and a[0] == b[0] and abs(a[1] - b[1]) <= 0.15 * max(a[1], b[1])
                        and all(np.hypot(*(self.point(a, q * a[1]) - self.point(b, q * b[1]))) < SAME_GAP
                                for q in (0.25, 0.5, 0.75))):
                    rep.append(f)
                    break
            else:
                rep.append(e)
        return rep

    def components(self):
        """Component of the network of each node."""
        comp = np.full(self.nv, -1)
        for v in range(self.nv):
            if comp[v] >= 0:
                continue
            stack = [v]; comp[v] = v
            while stack:
                for w, *_ in self.adj[stack.pop()]:
                    if comp[w] < 0:
                        comp[w] = v; stack.append(w)
        return comp

    def reach(self, src, k, i, D, B):
        """(distance, branch) from src to sample i of stroke k (through the node on each side of the stretch)."""
        seq = self.marks[k]
        best = (np.inf, -1)
        st = self.strokes[k]
        for (ia, va), (ib, vb) in zip(seq[:-1], seq[1:]):
            if not (ia <= i <= ib) or va == vb:
                continue
            for v, s_v, dr in ((va, st.s[ia], +1), (vb, st.s[ib], -1)):
                if not np.isfinite(D[v]):
                    continue
                d = D[v] + abs(st.s[i] - s_v)
                if v == src:                        # the stretch leaves the junction itself: that is the branch
                    b = next((e for e, (w, L, kk, ii, dd) in enumerate(self.adj[src])
                              if kk == k and ii == (ia if dr == 1 else ib) and dd == dr), -1)
                else:
                    b = B[v]
                if d < best[0]:
                    best = (d, b)
        return best


# ------------------------------------------------------------------------------ destinations
def _anchors(strokes, town_of, places):
    """{town: [(stroke, sample)]}: for each through-town stretch, the point nearest to its place node."""
    where = {}
    for name, x, y in places:
        where.setdefault(name, np.array([x, y]))
    out = {}
    for k, st in enumerate(strokes):
        lab = town_of[id(st)]
        cut = np.flatnonzero(lab[1:] != lab[:-1]) + 1
        for r in np.split(np.arange(len(lab)), cut):
            name = lab[r[0]]
            if not name:
                continue
            c = where.get(name, st.xy[r].mean(0))
            i = int(r[np.argmin(np.hypot(*(st.xy[r] - c).T))])
            out.setdefault(name, []).append((k, i))
    return out


# ------------------------------------------------------------------------------ beyond the ends of the network
EXIT_CLASSES = {c + s for c in ("motorway", "trunk", "primary", "secondary", "tertiary") for s in ("", "_link")} | {
    "unclassified", "residential", "living_street"}
ON_NET = 12.0        # m: an OSM point this close to a road of the network is part of the network
NEAR_END = 30.0      # m around an end of the network where that does not stop the way out
EXIT_SNAP = 20.0     # m: from the end of the network to the OSM road it goes on along
EXIT_MIN = 100.0     # m: the real road goes on if it gets at least this far from the end
PLACE_REACH = 500.0  # m: from the place node to the road that reaches the town
EXIT_DETOUR = 1.5    # a town is not reached through an end if the way is longer than this times its shortest way
EXIT_SLACK = 1000.0  # to the network (by any side road) plus this many m


def _osm_roads():
    """(points, adjacency [(neighbour, length)]) of the OSM roads in local coordinates. Ways share a node where they
    have a point with the same coordinates."""
    import json
    T = _M.to_utm()
    ids, pts, adj = {}, [], []
    for e in json.loads(_M.OSM.read_text(encoding="utf-8"))["elements"]:
        if e["type"] != "way" or e.get("tags", {}).get("highway") not in EXIT_CLASSES or "geometry" not in e:
            continue
        x, y = T.transform([g["lon"] for g in e["geometry"]], [g["lat"] for g in e["geometry"]])
        prev = None
        for p in zip(np.asarray(x) - _M.WIN["x0"], np.asarray(y) - _M.WIN["y0"]):
            key = (round(float(p[0]), 1), round(float(p[1]), 1))
            n = ids.get(key)
            if n is None:
                n = ids[key] = len(pts)
                pts.append(key); adj.append([])
            if prev is not None and prev != n:
                L = float(np.hypot(*np.subtract(pts[n], pts[prev])))
                adj[n].append((prev, L)); adj[prev].append((n, L))
            prev = n
    return np.array(pts, float).reshape(-1, 2), adj


def _walk(adj, sources, blocked=None):
    """Dijkstra over the OSM roads from [(distance, node)], not entering blocked nodes: {node: distance}."""
    D = {}
    h = list(sources)
    heapq.heapify(h)
    while h:
        d, v = heapq.heappop(h)
        if v in D:
            continue
        D[v] = d
        for w, L in adj[v]:
            if w not in D and (blocked is None or not blocked(w)):
                heapq.heappush(h, (d + L, w))
    return D


def _project(p, a, b):
    ab = b - a
    return a + ab * np.clip(np.dot(p - a, ab) / (np.dot(ab, ab) + 1e-9), 0.0, 1.0)


def _exit_anchors(G, wanted, anchors, log):
    """{town: [(stroke, sample, m beyond it)]} for the towns of wanted ({name: (x, y)}) reached by going on, over the
    OSM roads, from an end of the network. An end of a part of the network where the town is already anchored
    (anchors: {name: [(stroke, sample, m)]}) does not count for it."""
    P, adj = _osm_roads()
    if not len(P) or not wanted:
        return {}
    comp = G.components()
    scomp = np.concatenate([np.full(len(st.xy), comp[G.marks[k][0][1]]) for k, st in enumerate(G.strokes)])
    dist, j = cKDTree(np.vstack([st.xy for st in G.strokes])).query(P)
    on_net = dist < ON_NET
    net_of = scomp[j]                               # component of the nearest road of the network
    ptree = cKDTree(P)
    segs = np.array([(a, b) for a in range(len(P)) for b, _ in adj[a] if a < b])
    mids = cKDTree((P[segs[:, 0]] + P[segs[:, 1]]) / 2)
    half = float(np.hypot(*(P[segs[:, 0]] - P[segs[:, 1]]).T).max()) / 2
    inside = {n: {comp[G.marks[k][0][1]] for k, _, _ in lst} for n, lst in anchors.items()}
    near = {}                                       # town -> [(node, m from the place node)]
    contact = {}                                    # (town, component) -> m of its shortest way to it
    for n, c in wanted.items():
        near[n] = [(j, float(np.hypot(*(P[j] - c)))) for j in ptree.query_ball_point(c, PLACE_REACH)]
        for w, d in _walk(adj, [(d, j) for j, d in near[n]]).items():
            if on_net[w]:
                key = (n, net_of[w])
                contact[key] = min(d, contact.get(key, np.inf))
    out = {}
    for v in range(G.nv):
        if len(G.adj[v]) != 1:
            continue
        _, _, k, i, _ = G.adj[v][0]
        c = comp[v]
        end = G.strokes[k].xy[i]
        best = (EXIT_SNAP, None, None)              # the OSM segment the end lies on
        for s in mids.query_ball_point(end, half + EXIT_SNAP):
            a, b = segs[s]
            q = _project(end, P[a], P[b])
            d = float(np.hypot(*(q - end)))
            if d < best[0]:
                best = (d, segs[s], q)
        if best[1] is None:
            continue

        def blocked(w, end=end):
            return on_net[w] and np.hypot(*(P[w] - end)) > NEAR_END

        D = _walk(adj, [(float(np.hypot(*(P[w] - best[2]))), int(w)) for w in best[1] if not blocked(w)], blocked)
        if not D or max(np.hypot(*(P[list(D)] - end).T)) < EXIT_MIN:
            continue                                # dead end: the real road ends here too
        found = []
        for n, lst in near.items():
            if c in inside.get(n, ()):
                continue
            d = min((D[j] + off for j, off in lst if j in D), default=np.inf)
            if np.isfinite(d) and d <= EXIT_DETOUR * contact.get((n, c), np.inf) + EXIT_SLACK:
                out.setdefault(n, []).append((k, i, d))
                found.append((d, n))
        x, y = end + (_M.WIN["x0"], _M.WIN["y0"])
        what = ", ".join(f"{n} {d / 1000:.1f} km" for d, n in sorted(found)) or "no town off the network in the OSM data"
        log(f"direction signs: {piece(G.strokes[k], i)[0].ref} goes on at UTM ({x:.0f}, {y:.0f}): {what}")
    return out


def _place_kinds():
    """{name: (place type, (x, y) local)} of the OSM place nodes."""
    import json
    T = _M.to_utm()
    out = {}
    for e in json.loads(_M.OSM.read_text(encoding="utf-8"))["elements"]:
        t = e.get("tags", {})
        if e["type"] == "node" and t.get("place") in ("city", "town", "village", "hamlet") and "name" in t:
            x, y = T.transform(e["lon"], e["lat"])
            out.setdefault(t["name"], (t["place"], np.array([x - _M.WIN["x0"], y - _M.WIN["y0"]])))
    return out


NEAR_ANCHOR = 300.0  # m: town without a through-town stretch (place node without residential polygon) next to the network
FAR_ANCHOR = 3000.0  # m: important place without a through-town stretch in the network: the nearest network point, up to this
FAR_FACTOR = 1.3     # and the rest in a straight line times this factor (the road is not straight)
MAX_DESTS = 3        # destinations per branch at most: the next one and the nearest important ones


def junctions(strokes, town_of, places, log=print, beyond=None):
    """Junctions with signs: [dict(v, pos, ring, branches=[dict(k, i, dr, ref, cls, dests=[(name, m)])], arms)]. k, i,
    dr: stroke, sample at the junction and direction in which the branch leaves it; arms: (k, i, dr, length) of every
    distinct arm, with or without destinations. beyond (a set) receives the towns reached past an end of the network.
    k is an index of signs.roads(strokes)."""
    strokes, town_of = roads(strokes, town_of)
    G = Graph(strokes)
    anchors = {n: [(k, i, 0.0) for k, i in lst] for n, lst in _anchors(strokes, town_of, places).items()}
    important = list(getattr(_M.C, "DIRECTION_TOWNS", None) or [])
    kinds = _place_kinds()
    for n, (kind, c) in kinds.items():              # town without a through-town stretch within NEAR_ANCHOR m of a road
        if n in anchors or kind == "hamlet":        # (hamlets, only with a through-town stretch)
            continue
        d, k, i = min((float(np.hypot(*(st.xy[j] - c))), k, j) for k, st in enumerate(strokes)
                      for j in [int(st.tree.query(c)[1])])
        if d <= NEAR_ANCHOR:
            anchors[n] = [(k, i, d)]
    wanted = {n: c for n, (kind, c) in kinds.items() if kind != "hamlet" or n in important}
    on_network = set(anchors)
    exits = _exit_anchors(G, wanted, anchors, log)  # towns past the ends of the network
    for n, lst in exits.items():
        anchors[n] = anchors.get(n, []) + lst
    if beyond is not None:
        beyond.update(exits)
    comp = G.components()
    for n in important:                             # important one without a through-town stretch in the network: towards where it lies
        if n in on_network or n not in kinds:
            if n not in kinds:
                log(f"direction signs: {n} (DIRECTION_TOWNS) is not among the OSM places")
            continue
        c = kinds[n][1]
        d, k, i = min((float(np.hypot(*(st.xy[j] - c))), k, j) for k, st in enumerate(strokes)
                      for j in [int(st.tree.query(c)[1])])
        if any(comp[G.marks[j][0][1]] == comp[G.marks[k][0][1]] for j, _, _ in exits.get(n, ())):
            continue                                # reached by road past an end of that part of the network
        if d <= FAR_ANCHOR:
            anchors[n] = anchors.get(n, []) + [(k, i, d * FAR_FACTOR)]
        elif n not in exits:
            log(f"direction signs: {n} (DIRECTION_TOWNS) {d:.0f} m from the network: no sign")
    out = []
    for v in range(G.nv):
        if len(G.adj[v]) < 3:
            continue
        rep = G.distinct(v)
        if len(set(rep)) < 3:
            continue
        D, B = G.dijkstra(v)
        best = {}                                   # town -> (distance, branch)
        for name, lst in anchors.items():
            r = min(((lambda t, x: (t[0] + x, t[1]))(G.reach(v, k, i, D, B), extra) for k, i, extra in lst),
                    key=lambda t: t[0])
            if np.isfinite(r[0]) and r[1] >= 0 and r[0] > 60:
                best[name] = (r[0], rep[r[1]])
        branches = []
        for e, (w, L, k, i, dr) in enumerate(G.adj[v]):
            mine = sorted((d, n) for n, (d, b) in best.items() if b == e)
            towns_ = [(d, n) for d, n in mine if kinds.get(n, ("village",))[0] != "hamlet"]
            first = (towns_ or mine)[:1]              # the next town; a hamlet only if there is no town
            if not first:
                continue
            dests = [first[0][::-1]]
            dests += [(n, d) for d, n in mine if n in important and n != first[0][1]][:MAX_DESTS - 1]
            st = strokes[k]
            ref, cls = name_along(st, i, dr, L)
            branches.append(dict(k=k, i=i, dr=dr, L=L, ref=ref, cls=cls,
                                 dests=dests))
        if len(branches) >= 2:
            out.append(dict(v=v, pos=G.pos[v], ring=G.ring_of.get(v), branches=branches,
                            arms=[(k, i, dr, L) for e, (w, L, k, i, dr) in enumerate(G.adj[v]) if rep[e] == e]))
    return out


# ------------------------------------------------------------------------------ placement
PRE_TOWN = 60.0      # m of advance sign in a through-town stretch
PRE_FACTOR = 1.6     # advance sign at 1.6 times the class's advance distance (before the junction's P-1, so it does not hide it)


def _ang(u, w):
    """Angle from u to w in degrees, positive to the right (clockwise)."""
    return float(np.degrees(np.arctan2(-(u[0] * w[1] - u[1] * w[0]), u[0] * w[0] + u[1] * w[1])))


def _out_dir(st, i, dr, d=20.0):
    j = int(np.clip(i + dr * int(d / 2), 0, len(st.xy) - 1))
    v = st.xy[j] - st.xy[i]
    return v / (np.linalg.norm(v) + 1e-9)


SAME_START = 5.0     # m: arms of a roundabout that start closer than this do not tell its sides apart


def _ring_dirs(ring, strokes, arms):
    """{(k, i, dr): direction} in which each arm (k, i, dr, length) leaves a roundabout, for the diagram of its advance
    sign. With the arms starting around the ring, where each one starts, seen from the centre. Where the network goes
    through the roundabout as a plain junction, they all start at the same point of one side of the ring, which says
    nothing: then, the way out of each arm, measured beyond the ring."""
    P = np.array([strokes[k].xy[i] for k, i, _, _ in arms])
    apart = np.hypot(*np.moveaxis(P[:, None] - P[None], 2, 0))[np.triu_indices(len(P), 1)]
    out = {}
    for (k, i, dr, L), p in zip(arms, P):
        st = strokes[k]
        if apart.min() >= SAME_START:
            v = p - ring["c"]
        else:
            s = st.s[i] + dr * min(2.0 * ring["r"] + 10.0, L)
            v = np.array([np.interp(s, st.s, st.xy[:, 0]), np.interp(s, st.s, st.xy[:, 1])]) - p
        out[k, i, dr] = v / (np.linalg.norm(v) + 1e-9)
    return out


def place(strokes, town_of, clear=None, log=print):
    """(advance signs, arrows). Advance signs: signs like those of signs.place (kind "pre", st, i, dir), placed and
    meshed by signs.meshes. Arrows: dict(p, face, z, keys) already placed (with clear, not on asphalt or another sign)."""
    import sign_art as art
    import signs as sg
    from signs import ADVANCE
    places, _ = sg.towns()
    strokes, town_of = roads(strokes, town_of)
    js = junctions(strokes, town_of, places, log)
    pre, arrows = [], []
    for jn in js:
        country = style_at(jn["pos"])[0]
        J, ring = jn["pos"], jn["ring"]
        around = _ring_dirs(ring, strokes, jn["arms"]) if ring else {}
        for ai, a in enumerate(jn["branches"]):
            sa = strokes[a["k"]]
            h_in = -_out_dir(sa, a["i"], a["dr"])                    # direction of arrival at the junction
            u = -around[a["k"], a["i"], a["dr"]] if ring else h_in
            shown = list(jn["branches"])
            if len(shown) == 2:                 # draw the other arms too: with one branch it would not look like a junction
                used = {(b["k"], b["i"], b["dr"]) for b in shown}
                shown += [dict(k=k, i=i, dr=dr, dests=[], **dict(zip(("ref", "cls"), name_along(strokes[k], i, dr, L))))
                          for k, i, dr, L in jn["arms"] if (k, i, dr) not in used]
            others = []
            for b in shown:
                if b is a:
                    continue
                sb = strokes[b["k"]]
                w = around[b["k"], b["i"], b["dr"]] if ring else _out_dir(sb, b["i"], b["dr"])
                others.append((_ang(u, w), b))
            others.sort(key=lambda t: t[0])
            # advance sign on the road one arrives by
            key = f"pre:{country}:{jn['v']}:{ai}"
            art.SPECS[key] = ("pre", dict(country=country, ring=bool(ring), branches=[
                dict(th=th, ref=b["ref"], cls=b["cls"], names=[n for n, _ in b["dests"]]) for th, b in others]))
            D = PRE_TOWN if town_of[id(sa)][a["i"]] else PRE_FACTOR * ADVANCE.get(a["cls"], 100.0)
            D = min(D, 0.5 * a["L"])
            if D >= 40:
                ip = int(np.clip(a["i"] + a["dr"] * int(D / 2), 0, len(sa.xy) - 1))
                if sa.keep[ip] and art.design(key):
                    st, ip = piece(sa, ip)
                    pre.append(dict(kind="pre", key=key, st=st, i=ip, dir=-a["dr"]))
        if not ring:                                                # roundabouts: advance sign only
            arrows += _arrow_layout(jn, strokes, country, clear)
    nc = len({(id(a_["jn"]), a_["corner"]) for a_ in arrows})
    bad = sum(a_["bad"] for a_ in arrows)
    log(f"direction signs: {len(js)} junctions, {len(pre)} advance signs, {len(arrows)} arrows at {nc} corners"
        + (f" ({bad} arrows that some driver does not see well)" if bad else ""))
    return pre, arrows


ARR_PHI = 30.0       # degrees: each arrow, turned from its branch towards the inside of the corner (also readable head-on)
ARR_MARGIN = 2.5     # m from the carriageway edge to the corner post
ARR_GAP = 0.12       # m between stacked arrows
ARR_VIEW = 40.0      # m: arriving driver, to check that they see the arrows
ARR_COS = 0.3        # minimum |cos| between the arrow's normal and the line of sight (≈ 72°: not edge-on)


def _seg_x(p1, p2, q1, q2):
    """Do the segments p1-p2 and q1-q2 intersect?"""
    def cr(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    d1, d2, d3, d4 = cr(q1, q2, p1), cr(q1, q2, p2), cr(p1, p2, q1), cr(p1, p2, q2)
    return (d1 * d2 < 0) and (d3 * d4 < 0)


def _rot(u, deg):
    a = np.radians(deg)
    return np.array([u[0] * np.cos(a) - u[1] * np.sin(a), u[0] * np.sin(a) + u[1] * np.cos(a)])


def _arrow_layout(jn, strokes, country, clear):
    """Arrows of a junction: one per branch with destinations (dest. and km), double-sided, on corner posts (in the
    gap between two arms of the junction), each along its branch and turned ARR_PHI towards the inside of the corner:
    both faces are read from the side arms and obliquely from the opposite one. Every way of sharing the branches among
    adjacent corners is tried, and the one that fails least is kept (each arriving driver sees all arrows except the one
    of their own arm: not edge-on nor hidden by another) and, if equal, the one that uses fewer corners (at a 4-arm
    junction, two opposite corners; at a T, the side opposite the stem and one corner)."""
    import itertools
    import sign_art as art
    J = jn["pos"]
    arms = []
    for (k, i, dr, _) in jn["arms"]:
        st = strokes[k]
        u = _out_dir(st, i, dr, 30.0)
        hw = float(st.hwv[i]) if hasattr(st, "hwv") else float(getattr(st, "hw", 3.0))
        br = next((b for b in jn["branches"] if (b["k"], b["i"], b["dr"]) == (k, i, dr)), None)
        arms.append(dict(u=u, ang=float(np.arctan2(u[1], u[0])), hw=hw, br=br, k=k, i=i))
    arms.sort(key=lambda a_: a_["ang"])
    n = len(arms)
    corners = []
    for c in range(n):                               # corner c: from arms[c] to arms[c+1] anticlockwise
        a1, a2 = arms[c], arms[(c + 1) % n]
        th = (a2["ang"] - a1["ang"]) % (2 * np.pi) or 2 * np.pi
        bis = _rot(a1["u"], np.degrees(th / 2))
        r0 = (max(a1["hw"], a2["hw"]) + ARR_MARGIN) / np.sin(min(th / 2, np.pi / 2))
        C = None
        for f_ in (1.0, 1.25, 1.5, 1.8, 2.2):
            q = J + bis * min(r0 * f_, 30.0)
            if clear is None or clear.free(q, margin=0.6)[0]:
                C = q
                break
        corners.append(dict(C=C, th=float(np.degrees(th)), bis=bis))
    # size of each arrow (both faces: pointing left and pointing right)
    if not all(countries.signs(country)["designs"].get(f"arrow_{side}") for side in "rl"):
        return []                                    # that country has no arrows
    for a_ in arms:
        b = a_["br"]
        if b is None:
            continue
        a_["keys"] = {}
        for side in ("L", "R"):
            key = f"arr:{country}:{side}:{b['ref']}:" + "|".join(f"{nm}/{sign_text.distance_text(m, country)}" for nm, m in b["dests"])
            art.SPECS[key] = ("arrow", dict(country=country, side=side, ref=b["ref"], cls=b["cls"], lines=b["dests"]))
            a_["keys"][side] = key
        a_["wh"] = art.size(a_["keys"]["R"])
        lift = art.lift(a_["keys"]["R"])
    dest = [j for j, a_ in enumerate(arms) if a_["br"] is not None]

    def plates_for(assign):
        out = []
        for c in sorted(set(assign.values())):
            mine = sorted((j for j, cc in assign.items() if cc == c), key=lambda j: arms[j]["ang"])
            C = corners[c]["C"]
            phi = min(ARR_PHI, 0.35 * corners[c]["th"])
            y = lift
            for j in mine:
                ccw = c == j                         # corner c leaves arms[j] anticlockwise
                ax = _rot(arms[j]["u"], phi if ccw else -phi)
                w, h = arms[j]["wh"]
                e0, e1 = C + ax * 0.15, C + ax * (0.15 + w)
                out.append(dict(j=j, corner=c, C=C, ax=ax, w=w, h=h, y=y, e0=e0, e1=e1, mid=(e0 + e1) / 2))
                y += h + ARR_GAP
        return out

    def faults(pl):
        bad = {id(p_): 0 for p_ in pl}
        for p_ in pl:
            if clear is not None and not clear.free(np.array([p_["e0"], p_["mid"], p_["e1"]]), margin=0.3).all():
                bad[id(p_)] += 10                    # hangs over the asphalt of another road
        for a_ in arms:
            hd = -a_["u"]
            V = J + a_["u"] * ARR_VIEW + np.array([hd[1], -hd[0]]) * a_["hw"] / 2
            for p_ in pl:
                if arms[p_["j"]] is a_:
                    continue                         # the one of their own arm is not needed
                nrm = np.array([-p_["ax"][1], p_["ax"][0]])
                v = p_["mid"] - V
                v = v / (np.linalg.norm(v) + 1e-9)
                if abs(float(np.dot(nrm, v))) < ARR_COS:
                    bad[id(p_)] += 1                 # edge-on
                for q in pl:
                    if q is p_ or q["y"] > p_["y"] + p_["h"] or p_["y"] > q["y"] + q["h"]:
                        continue
                    if _seg_x(V, p_["mid"], q["e0"], q["e1"]):
                        bad[id(p_)] += 1             # hidden by another
        return bad

    if not dest:
        return []
    best = None
    for choice in itertools.product(*[[(j - 1) % n, j] for j in dest]):
        if any(corners[c]["C"] is None for c in choice):
            continue
        assign = dict(zip(dest, choice))
        pl = plates_for(assign)
        bad = faults(pl)
        score = (sum(bad.values()), len(set(choice)), -sum(corners[c]["th"] for c in set(choice)))
        if best is None or score < best[0]:
            best = (score, pl, bad)
    if best is None:
        return []
    out = []
    for p_ in best[1]:
        a_ = arms[p_["j"]]
        nrm = np.array([-p_["ax"][1], p_["ax"][0]])      # front face; the back one, -nrm
        right = np.array([-nrm[1], nrm[0]])              # right of whoever looks at that face (as in signs._plate)
        front = a_["keys"]["R" if np.dot(p_["ax"], right) > 0 else "L"]
        back = a_["keys"]["L" if front == a_["keys"]["R"] else "R"]
        so = strokes[a_["k"]]
        jj = int(so.tree.query(p_["C"])[1])
        side = 1.0 if np.dot(p_["C"] - so.xy[jj], so.left[jj]) > 0 else -1.0
        z = float(so.edge_z(jj, side)) if hasattr(so, "edge_z") else 0.0
        out.append(dict(p=p_["mid"], face=nrm, z=z, key=front, back=back, keys=[front, back], corner=p_["corner"],
                        C=p_["C"], ax=p_["ax"], y=p_["y"], jn=jn, bad=int(best[2][id(p_)] > 0)))
        if clear is not None:
            for q in (p_["e0"], p_["mid"], p_["e1"]):
                clear.take(q, 0.6)
    return out


def meshes(arrows, A, L):
    """Double-sided arrows (each face with the text the right way round and the tip towards its branch) on one post per
    corner, stacked (the lowest at the height of its design); those over 1.6 m, with another post under the tip down to its bottom edge."""
    from signs import _plate, _post, POST
    plates, posts = [], []
    puv = A.uv("post")
    top = {}
    for ar in arrows:
        w, h = A.size[ar["key"]]
        yb = ar["z"] + ar["y"]
        plates += _plate(A, ar["key"], ar["p"], ar["face"], w, h, yb, L)[:1]
        plates += _plate(A, ar["back"], ar["p"], -ar["face"], w, h, yb, L)[:1]
        ck = (id(ar["jn"]), ar["corner"])
        top[ck] = (ar["C"], ar["z"], max(top.get(ck, (None, None, 0.0))[2], yb + h))
        if w > 1.6:                                       # support under the tip part
            X, Z = L(*(ar["C"] + ar["ax"] * (0.15 + 0.75 * w)))
            posts.append(_post(X, Z, ar["z"] - 0.4, yb, POST, puv))
    for C, z, ytop in top.values():                       # corner post, next to the tail of the arrows
        X, Z = L(*C)
        posts.append(_post(X, Z, z - 0.4, ytop + 0.05, POST * 1.3, puv))
    return plates, posts


# ------------------------------------------------------------------------------ command line (and the GUI)
def _strokes_of_network():
    """network.json as the strokes junctions() takes (no profiles: no build needed), and the towns of each."""
    from types import SimpleNamespace
    import signs as sg
    net = _M.network()
    sts = []
    for d in net["strokes"]:
        p = np.array(d["pts"], float)
        s0 = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        s = np.arange(0, s0[-1], 2.0)
        xy = np.column_stack([np.interp(s, s0, p[:, 0]), np.interp(s, s0, p[:, 1])])
        sts.append(SimpleNamespace(xy=xy, s=s, ref=d["ref"], cls=d["cls"], ends=d["ends"], tree=cKDTree(xy),
                                   route=d.get("route", False),
                                   keep=np.ones(len(s), bool)))
    town_of = sg._town_rows(sts)
    places, _ = sg.towns()
    return sts, town_of, places


def candidates(sts, town_of, places):
    """(number of junctions with signs, rows) of the towns that could go in DIRECTION_TOWNS, biggest first. Row:
    name, kind, population, c (local), on (on the network), d (m from it), beyond (past a road end), branches."""
    global MAX_DESTS
    import json
    pop = {}
    for e in json.loads(_M.OSM.read_text(encoding="utf-8"))["elements"]:
        t = e.get("tags", {})
        if e["type"] == "node" and "name" in t and t.get("place") in ("city", "town", "village"):
            try:
                pop.setdefault(t["name"], int(str(t.get("population", "0")).replace(".", "").split(";")[0] or 0))
            except ValueError:
                pop.setdefault(t["name"], 0)
    kinds = _place_kinds()
    on_net = set(_anchors(sts, town_of, places))
    had, saved = getattr(_M.C, "DIRECTION_TOWNS", None), MAX_DESTS
    _M.C.DIRECTION_TOWNS, MAX_DESTS = list(pop), 99
    beyond = set()
    try:
        js = junctions(sts, town_of, places, log=lambda *a: None, beyond=beyond)
    finally:
        _M.C.DIRECTION_TOWNS, MAX_DESTS = had, saved
    n_br = {n: 0 for n in pop}
    for j in js:
        for b in j["branches"]:
            for n, _ in b["dests"][1:]:
                n_br[n] = n_br.get(n, 0) + 1
    rows = []
    for n in sorted(pop, key=lambda n: -pop[n]):
        c = kinds[n][1]
        d = min(float(np.hypot(*(st.xy[int(st.tree.query(c)[1])] - c))) for st in sts)
        rows.append(dict(name=n, kind=kinds[n][0], population=pop[n], c=c, on=n in on_net, d=d, beyond=n in beyond,
                         branches=n_br.get(n, 0)))
    return len(js), rows


def _where(r):
    return "on the network" if r["on"] else f"{r['d']:.0f} m from the network" + (
        " (past a road end)" if r["beyond"] else "" if r["d"] <= FAR_ANCHOR else " (no sign)")


def main(argv):
    """Lists the junctions with signs over network.json. --candidates: candidates for important places. --towns: a JSON
    list used instead of DIRECTION_TOWNS. --json: the result as one JSON line (the last one), for the GUI."""
    import json
    W = _M.WIN
    as_json = "--json" in argv
    if "--towns" in argv:
        _M.C.DIRECTION_TOWNS = list(json.loads(argv[argv.index("--towns") + 1]))
    sts, town_of, places = _strokes_of_network()
    utm = lambda p: [round(float(p[0] + W["x0"]), 1), round(float(p[1] + W["y0"]), 1)]     # noqa: E731
    if "--candidates" in argv:                     # candidates for DIRECTION_TOWNS, to choose with the user
        n, rows = candidates(sts, town_of, places)
        if as_json:
            print(json.dumps(dict(junctions=n, towns=[dict(name=r["name"], kind=r["kind"], population=r["population"],
                                                           where=_where(r), utm=utm(r["c"]), branches=r["branches"])
                                                      for r in rows])))
            return
        print(f"{n} junctions with signs. Candidates (OSM population; branches = in how many it would appear as important):")
        for r in rows:
            print(f"  {r['kind']:8} {r['name']:28} {r['population']:>7}  {_where(r):28} branches {r['branches']}")
        return
    written = lambda j, b: [(n, sign_text.distance_text(m, style_at(j["pos"])[0])) for n, m in b["dests"]]     # noqa: E731
    notes = []
    js = junctions(sts, town_of, places, log=notes.append if as_json else print)
    sts = roads(sts)
    if as_json:
        out = []
        for j in js:
            br = []
            for b in j["branches"]:
                st = sts[b["k"]]                    # ~150 m of the branch, to draw where it goes
                i1 = int(np.clip(b["i"] + b["dr"] * 75, 0, len(st.xy) - 1))
                step = max(1, abs(i1 - b["i"]) // 15)
                way = [utm(st.xy[i]) for i in range(b["i"], i1, b["dr"] * step)] + [utm(st.xy[i1])]
                br.append(dict(ref=b["ref"], dests=written(j, b), way=way))
            out.append(dict(utm=utm(j["pos"]), ring=bool(j["ring"]), branches=br))
        print(json.dumps(dict(junctions=out, log=notes)))
        return
    for j in js:
        x, y = j["pos"] + (W["x0"], W["y0"])
        print(f"junction UTM ({x:.0f}, {y:.0f})" + (" roundabout" if j["ring"] else ""))
        for b in j["branches"]:
            print(f"    {b['ref']:12} -> " + ", ".join(f"{n} {km}" for n, km in written(j, b)))


if __name__ == "__main__":
    import sys
    main(sys.argv[1:])
