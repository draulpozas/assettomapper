"""Road network of the map window from OSM: stretches, junctions, continuity and map ends.

Usage:  .venv\\Scripts\\python.exe tools\\network.py
Output: maps/<id>/network.json (editable) and maps/<id>/out/network.png
Local coordinates: metres from the SW corner of the window (x = east, y = north).
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.ndimage import gaussian_filter1d, minimum_filter1d
from scipy.spatial import cKDTree

import curves
import mapcfg as M
import netinputs
import ramps

OSM = M.OSM
OUT_JSON = M.NETWORK
OUT_PNG = M.OUT / "network.png"

# playable window (SW corner in the map's CRS and size): maps/<id>/config.py
WIN_X0, WIN_Y0, WIN_W, WIN_H = M.WIN["x0"], M.WIN["y0"], M.WIN["w"], M.WIN["h"]
CLIP = 60.0                # roads end 60 m from the window edge
STEP = 2.0
JUNCTION_MERGE = 22.0      # nodes closer than this are merged into one junction

INCLUDE = dict(M.C.INCLUDE)                    # OSM ref -> stroke name
WAY_INCLUDE = dict(getattr(M.C, "WAY_INCLUDE", {}))  # roads without a code by OSM id (name -> way ids)
X_CUT = getattr(M.C, "X_CUT", {})              # ref -> maximum local x (cut before the edge)
# ref -> dict(x0=, x1=, y0=, y1=) in local m: box the road is trimmed to (optional keys)
WAY_EXCLUDE = set(getattr(M.C, "WAY_EXCLUDE", ()))  # way ids left out (e.g. one direction of a dual stretch)
CUT = {r: dict(x1=v) for r, v in X_CUT.items()} | getattr(M.C, "CUT", {})
# stretch of a road (corridor mode): stroke name -> [(x, y) UTM start, (waypoints...), (x, y) UTM end]. The road
# is cut at the start and the end (map ends with a turning pad; it is not cut if the point falls on a junction or at
# the end of the road) and only the shortest path through the waypoints in order remains
SEGMENT = getattr(M.C, "SEGMENT", {})
SEG_ENDS = []              # SEGMENT cut points (local): they are not stubs and do not join other roads
# route through waypoints (linear maps): dict(points=[(x, y) UTM, ...], prefer=[refs]). network.py searches OSM for the
# shortest path through the points in order, respecting one-way streets (roundabouts and motorway carriageways in
# their direction), preferring the roads in 'prefer' and the town streets over other roads (main_roads=True: main roads
# are not penalised, so the path does not leave them for a parallel street). Each piece takes the
# name of its ref (or that of the previous road if it has none: through-town streets, links). Added to INCLUDE / WAY_INCLUDE.
ROUTE = getattr(M.C, "ROUTE", None)
SPLIT_REFS = bool((ROUTE or {}).get("split_refs", False))
# ROUTE['exact']: the junctions do not move the route. It stays on its OSM line and the other roads come to it (see
# "exact route" below). Without it, a junction goes to the mean of the ends that meet there
EXACT = bool((ROUTE or {}).get("exact", False))
# links without a code in area maps: name -> [(x, y) UTM, ...] or dict(points=[...], pad=True). network.py searches
# OSM for the shortest path through the points (prefers roads to streets and service tracks) and adds it with that name;
# the pieces that are already INCLUDE roads keep their ref. pad=True: the last point is a road end (a branch to a
# beach...) with a turning pad. No way ids in the config.
LINKS = getattr(M.C, "LINKS", {})
RING_TAGS = ("roundabout", "circular")   # junction=* of roundabout rings
# whole large roundabouts (radius >= ROUNDABOUT_MIN_R): the ring stays on its OSM line, with one access per road
# (join_ramps), each a junction of its own that is not merged with any other, and it is split in two away from them.
# Without the option (older maps) they are merged like any small triangle
KEEP_ROUNDABOUTS = bool(getattr(M.C, "KEEP_ROUNDABOUTS", False))
RING_MIN_R = float(getattr(M.C, "ROUNDABOUT_MIN_R", 18.0))
RAMP_MAX = 200.0           # m: longest entry or exit ramp (tip of the splitter island -> ring) joined into a single access
RING_OF = {}               # OSM way id -> id of the large roundabout it is part of
RING_XY = {}               # id -> closed centreline in OSM (local), or None if its ways do not close
RING_NODES = {}            # junction (node id) on a large roundabout -> id of the roundabout
SPLIT_ON = ramps.ON
SPLITS = []                # ROUNDABOUT_ISLANDS: the two ramps of each access made by _join_pair (tools/ramps.py)


def find_rings(d, T):
    """Large roundabouts of the OSM data (see KEEP_ROUNDABOUTS): the ways that share a vertex are one roundabout, and the
    circle fitted to all of them gives its radius (a short arc of two points has none of its own)."""
    if not KEEP_ROUNDABOUTS:
        return
    for ks, mine, _, r in _ring_groups(d, T):
        if r < RING_MIN_R:
            continue
        rid = len(RING_XY)
        RING_OF.update({wid: rid for wid, _ in mine})
        left = [p for _, p in mine]; line = left.pop(0)          # chain of the ways, in their direction
        while left and key(line[0]) != key(line[-1]):
            i = next((i for i, p in enumerate(left) if key(p[0]) == key(line[-1])), None)
            if i is None:
                break
            line = np.vstack([line, left.pop(i)[1:]])
        RING_XY[rid] = line if key(line[0]) == key(line[-1]) else None


def _ring_groups(d, T):
    """Roundabouts of the OSM data: [(vertices, [(way id, points)], centre, radius)]."""
    ways = [(e["id"], np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [WIN_X0, WIN_Y0])
            for e in d["elements"] if e["type"] == "way" and e.get("tags", {}).get("junction") in RING_TAGS
            and "highway" in e["tags"] and len(e.get("geometry", ())) > 1 and e["id"] not in WAY_EXCLUDE]
    groups = []                                    # [(vertices, [(id, points)])]
    for wid, g in ways:
        ks, mine = {key(p) for p in g}, [(wid, g)]
        for o in [o for o in groups if o[0] & ks]:
            groups.remove(o); ks |= o[0]; mine = o[1] + mine
        groups.append((ks, mine))
    out = []
    for ks, mine in groups:
        if len(ks) < 3:
            continue
        g = np.array(sorted(ks)); o = g.mean(0); x, y = (g - o).T
        (a, b, c), *_ = np.linalg.lstsq(np.column_stack([x, y, np.ones(len(g))]), x * x + y * y, rcond=None)
        out.append((ks, mine, o + [a / 2, b / 2], float(np.sqrt(max(c + (a * a + b * b) / 4, 0.0)))))
    return out


CLASS_RANK = {"primary": 3, "secondary": 2, "tertiary": 1, "unclassified": 0}
# cross-section by class: asphalt half-width, edge line position, centre line
SECTIONS = {
    "primary":   dict(hw=4.25, edge_line=3.50, center="dashed"),
    "secondary": dict(hw=3.00, edge_line=2.85, center="dashed"),
    "tertiary":  dict(hw=2.90, edge_line=2.75, center="dashed"),
}


def _oneway(t):
    """+1 / -1: one-way road in the direction of its points or against it; 0: two-way."""
    return {"yes": 1, "true": 1, "1": 1, "-1": -1}.get(t.get("oneway"), 1 if t.get("junction") in RING_TAGS else 0)


def drawn_roads(elements):
    """A test map drawn in an .osm (SCENE): every road in it is in the map, also those that INCLUDE and WAY_INCLUDE do not
    name, so that drawing one is enough. By its ref, or else by its name or its id. Tracks and service roads only if named."""
    named = {it[0] if isinstance(it, tuple) else it for ids in WAY_INCLUDE.values() for it in ids} | WAY_EXCLUDE
    new = {}
    for e in elements:
        t = e.get("tags", {})
        cls, ref = t.get("highway"), M.osm_ref(t)
        if e["type"] != "way" or e["id"] in named or ref in INCLUDE or cls not in (*CLASS_RANK, "residential", "living_street"):
            continue
        if ref and cls in CLASS_RANK:
            INCLUDE[ref] = ref
            new[ref] = 1
        else:
            name = ref or t.get("name") or f"way {e['id']}"
            WAY_INCLUDE.setdefault(name, []).append(e["id"])
            new[name] = 1
    if new:
        print(f"roads drawn in {M.SCENE_OSM.name} that the config does not name: {', '.join(new)}")


def load_ways():
    T = M.to_utm()
    d = json.loads(OSM.read_text(encoding="utf-8"))
    if M.SCENE_OSM:
        drawn_roads(d["elements"])
    find_rings(d, T)
    ways = []
    # WAY_INCLUDE accepts the way id or (id, (x, y), (x, y)) UTM: only the stretch of the way between those two points
    # (OSM streets that are a single long way of which the route uses a piece)
    own_of, part_of = {}, {}
    for r, ids in WAY_INCLUDE.items():
        for it in ids:
            if isinstance(it, tuple):
                own_of[it[0]] = r; part_of[it[0]] = (np.array(it[1]) - [WIN_X0, WIN_Y0], np.array(it[2]) - [WIN_X0, WIN_Y0])
            else:
                own_of[it] = r
    for e in d["elements"]:
        t = e.get("tags", {})
        if e.get("id") in WAY_EXCLUDE:
            continue
        own = own_of.get(e.get("id")) if e["type"] == "way" else None
        if own and "geometry" in e:
            g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [WIN_X0, WIN_Y0]
            if e["id"] in part_of:
                i0, i1 = sorted(int(np.argmin(np.linalg.norm(g - q, axis=1))) for q in part_of[e["id"]])
                g = g[i0:i1 + 1]
            ways.append(dict(ref=own, cls="tertiary", name=t.get("name", ""), bridge=t.get("bridge") == "yes", pts=g,
                             ring=e["id"] in RING_OF, oneway=_oneway(t), id=e["id"], src="WAY_INCLUDE"))
            continue
        ref = M.osm_ref(t)
        if e["type"] != "way" or ref not in INCLUDE or t.get("highway") not in CLASS_RANK:
            continue
        g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [WIN_X0, WIN_Y0]
        ways.append(dict(ref=INCLUDE[ref], cls=t["highway"], name=t.get("name", ""),
                         bridge=t.get("bridge") == "yes", pts=g, ring=e["id"] in RING_OF, oneway=_oneway(t),
                         id=e["id"], src="INCLUDE"))
    if ROUTE:
        ways += route_ways(d, T)
    for name, spec in LINKS.items():
        spec = spec if isinstance(spec, dict) else dict(points=spec)
        ways += path_ways(d, T, spec["points"], name=name, pad=spec.get("pad", False))
    ways = drop_repeats(ways)
    if EXACT:
        ways = trim_route(ways)
        n = len(ROUTE_LINE["now"])
        ways = through_small_rings(ways, d, T)
        if len(ROUTE_LINE["now"]) != n:            # the route may come back to the centre of a roundabout
            ways = trim_route(ways)
    return ways


CUT_KEYS = set()           # vertices where a road is cut only for SEGMENT (see drop_repeats); rejoin() joins them again


def drop_repeats(ways):
    """The same stretch of road may come from INCLUDE / WAY_INCLUDE, from ROUTE and from LINKS. Each segment (pair of
    vertices, in either direction) stays only once: repeated, every vertex looked like a junction to build_graph, and
    merging those false junctions dragged the road away from OSM.
    The first copy stays (INCLUDE, WAY_INCLUDE, ROUTE, LINKS), with its name and class, unless its CUT trim leaves it
    out there and another copy is not trimmed. If any copy is of the route, the one that stays is marked route=True, so
    that SEGMENT does not remove it; the way is cut where that mark changes."""
    copies = defaultdict(list)                     # segment -> [(way, index of the segment in it)]
    keys = [[key(p) for p in w["pts"]] for w in ways]
    for wi, ks in enumerate(keys):
        for i, (a, b) in enumerate(zip(ks[:-1], ks[1:])):
            if a != b:
                copies[(a, b) if a < b else (b, a)].append((wi, i))
    mark = [[bool(w.get("route"))] * (len(w["pts"]) - 1) for w in ways]          # None = repeated, left out
    boxes = [_box(w["ref"]) for w in ways]
    touched, count = set(), defaultdict(set)
    for seg, cs in copies.items():
        if len(cs) < 2:
            continue
        inside = [sum(x0 < x < x1 and y0 < y < y1 for x, y in seg) for x0, x1, y0, y1 in (boxes[wi] for wi, _ in cs)]
        wk, ik = cs[int(np.argmax(inside))]        # on a tie, the first
        route = any(ways[wi].get("route") for wi, _ in cs)
        for wi, i in cs:
            touched.add(wi)
            if (wi, i) == (wk, ik):
                continue
            mark[wi][i] = None
            count[(ways[wi]["src"], ways[wk]["src"])].add(seg)
        mark[wk][ik] = route
    if not count:
        return ways
    for (src, kept), segs in count.items():
        print(f"  {src}: {len(segs)} segments " + (f"already in {kept}, counted once" if src != kept else "repeated, counted once"))
    out = []
    for wi, w in enumerate(ways):
        if wi not in touched:
            out.append(w); continue
        mk, ks, i = mark[wi], keys[wi], 0
        for k in range(1, len(mk)):                # two equal vertices in a row: no segment, it goes with the previous
            if ks[k] == ks[k + 1]:
                mk[k] = mk[k - 1]
        while i < len(mk):
            j = i + 1
            while j < len(mk) and mk[j] == mk[i]:
                j += 1
            if mk[i] is not None:
                # shared: it is also a road of INCLUDE or WAY_INCLUDE, that SEGMENT can follow
                out.append(dict(w, pts=w["pts"][i:j + 1], route=mk[i], shared=mk[i] and not w.get("route"), way=wi))
                if j < len(mk) and mk[j] is not None:
                    CUT_KEYS.add(ks[j])
            i = j
    return out


def rejoin(edges):
    """Joins again the pieces of a same way cut only to tell the route from the rest (CUT_KEYS), if nothing else
    reaches that vertex: a node there could be merged with a nearby junction and would move it."""
    for k in sorted(CUT_KEYS):
        at = [(ei, side) for ei, e in enumerate(edges) for side in (0, 1) if key(e["pts"][-side]) == k]
        if len(at) != 2 or at[0][0] == at[1][0] or at[0][1] == at[1][1]:
            continue
        (b, _), (a, _) = sorted(at, key=lambda x: x[1])              # a ends at k, b starts at k
        A, B = edges[a], edges[b]
        if A.get("way") is None or A.get("way") != B.get("way") or (A["ends"][1], B["ends"][0]) != ("?", "?"):
            continue
        edges[min(a, b)] = dict(A, pts=np.vstack([A["pts"], B["pts"][1:]]), ends=[A["ends"][0], B["ends"][1]],
                                route=A["route"] or B["route"])
        edges.pop(max(a, b))
    return edges


DRIVABLE = {"motorway": 1, "trunk": 1, "primary": 1, "secondary": 1, "tertiary": 1, "unclassified": 2,
            "residential": 2, "living_street": 2, "service": 6, "motorway_link": 1.5, "trunk_link": 1.5,
            "primary_link": 1.5, "secondary_link": 1.5, "tertiary_link": 1.5}


def route_ways(d, T):
    """Way pieces of the ROUTE (shortest path through the waypoints, with one-way streets)."""
    # pad_end=False: the end is not a pad but a junction with the route itself (a route that closes a loop)
    out = path_ways(d, T, ROUTE["points"], prefer=set(ROUTE.get("prefer", ())), pad=ROUTE.get("pad_end", True),
                    main_roads=ROUTE.get("main_roads", False))
    # the start is also an end (pad) with ROUTE['pad_start']. Without it, it may join the road it leaves from
    if ROUTE.get("pad_start"):
        SEG_ENDS.append(np.array(out[0]["pts"][0]))
    if EXACT:
        line = np.vstack([w["pts"][::-1] if w["back"] else w["pts"] for w in out])
        ROUTE_LINE["osm"] = ROUTE_LINE["now"] = line[np.r_[True, np.linalg.norm(np.diff(line, axis=0), axis=1) > 0.005]]
    return out


_LINK_USED = set()          # (way id, segment index) already used by a LINKS link


def path_ways(d, T, points, prefer=(), name=None, pad=False, main_roads=False):
    """Shortest path in OSM through the waypoints (UTM), with one-way streets -> way pieces.
    name=None (ROUTE): each piece takes its ref if it is in prefer, or the name of the previous one; the roads in
    'prefer' and the through-town streets are preferred. name (LINKS): roads are preferred to streets; the pieces of
    INCLUDE roads are discarded (they are already there) and the rest are called name. pad: the last point is an end with a pad.
    main_roads (ROUTE): a metre of main road costs its class in DRIVABLE, without the factor that favours streets."""
    import heapq
    prefer = set(prefer)
    geo, adj = {}, defaultdict(list)
    for e in d["elements"]:
        t = e.get("tags", {})
        if e["type"] != "way" or t.get("highway") not in DRIVABLE or "geometry" not in e or e["id"] in WAY_EXCLUDE:
            continue
        g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [WIN_X0, WIN_Y0]
        geo[e["id"]] = (g, t)
        ow = t.get("oneway")
        fwd_only = ow in ("yes", "true", "1") or t.get("junction") in ("roundabout", "circular") \
            or (t["highway"] in ("motorway", "motorway_link") and ow != "no")
        rev_only = ow == "-1"
        if name is not None and t.get("junction") not in ("roundabout", "circular"):
            fwd_only = rev_only = False                 # links: in the game the road is two-way
        if name is None:
            f = 0.8 if t.get("ref") in prefer else DRIVABLE[t["highway"]] * (1.0 if t["highway"] in (
                "residential", "living_street", "unclassified", "service") or "_link" in t["highway"] or main_roads else 3.0)
        else:
            f = DRIVABLE[t["highway"]] * (3.0 if t.get("surface") in ("unpaved", "dirt", "gravel", "ground", "compacted")
                                          or t.get("access") in ("private", "no") else 1.0)
        ks = [key(q) for q in g]
        for i in range(len(g) - 1):
            w = float(np.linalg.norm(g[i + 1] - g[i])) * f
            if not rev_only:
                adj[ks[i]].append((ks[i + 1], w, e["id"], i, i + 1))
            if not fwd_only:
                adj[ks[i + 1]].append((ks[i], w, e["id"], i + 1, i))
    keys = list(adj); P = np.array(keys)
    if not keys:
        raise SystemExit(f"{name or 'ROUTE'}: no drivable roads in {OSM.name}: run fetch_osm.py first, or the window has none")
    pref_keys = np.array([k for k in keys if any(geo[wid][1].get("ref") in prefer for _, _, wid, _, _ in adj[k])])

    def snap(u):
        q = np.array(u, float) - [WIN_X0, WIN_Y0]
        for cand in (pref_keys, P):
            if len(cand):
                j = int(np.argmin(np.hypot(*(cand - q).T)))
                if np.hypot(*(cand[j] - q)) < 150 or cand is P:
                    return tuple(cand[j])
    pts = [snap(u) for u in points]
    steps = []
    for a, b in zip(pts[:-1], pts[1:]):
        dist, prev, h, n_ = {a: 0.0}, {}, [(0.0, 0, a)], 0
        while h:
            dd, _, v = heapq.heappop(h)
            if v == b:
                break
            if dd > dist[v]:
                continue
            for u, w, wid, i, j in adj[v]:
                if dd + w < dist.get(u, 1e18):
                    dist[u] = dd + w; prev[u] = (v, wid, i, j); n_ += 1
                    heapq.heappush(h, (dd + w, n_, u))
        if b not in prev:
            raise SystemExit(f"{name or 'ROUTE'}: no path between ({a[0] + WIN_X0:.0f}, {a[1] + WIN_Y0:.0f}) and "
                             f"({b[0] + WIN_X0:.0f}, {b[1] + WIN_Y0:.0f})")
        leg, v = [], b
        while v != a:
            v, wid, i, j = prev[v]; leg.append((wid, i, j))
        steps += leg[::-1]
    # contiguous stretches per way -> named pieces (ref, or that of the previous piece)
    runs = []
    for wid, i, j in steps:
        if runs and runs[-1][0] == wid and runs[-1][2] == i:
            runs[-1][2] = j
        else:
            runs.append([wid, i, j])
    # links: the way stretches already used by another link are not repeated (two loops sharing a piece)
    if name is not None:
        split = []
        for wid, i, j in runs:
            a_, b_ = sorted((i, j)); cur = None
            for k in range(a_, b_):
                if (wid, k) in _LINK_USED:
                    cur = None
                    continue
                _LINK_USED.add((wid, k))
                if cur is None:
                    cur = [wid, k, k + 1]; split.append(cur)
                else:
                    cur[2] = k + 1
        runs = split
    out, last, km = [], None, defaultdict(float)
    for wid, i, j in runs:
        g, t = geo[wid]
        a_, b_ = sorted((i, j))
        q = g[a_:b_ + 1]
        if name is not None:
            r_ = M.osm_ref(t)
            if r_ in INCLUDE:
                # already there as an INCLUDE road... unless its CUT trim leaves it out here (e.g. a road through the
                # centre of a town, of which the link uses a piece): then the piece belongs to the link
                bx = _box(INCLUDE[r_]); m_ = q[len(q) // 2]
                if bx[0] <= m_[0] <= bx[1] and bx[2] <= m_[1] <= bx[3]:
                    continue
            nm = name
        else:
            nm = t.get("ref") if t.get("ref") in prefer else None
            nm = nm or last or t.get("ref") or "ruta"
            last = nm
        cls = t["highway"].replace("_link", "") if t["highway"].replace("_link", "") in CLASS_RANK else "tertiary"
        if t["highway"] in ("motorway", "trunk", "motorway_link", "trunk_link"):
            cls = "primary"
        out.append(dict(ref=nm, cls=cls, name=t.get("name", ""), bridge=t.get("bridge") == "yes",
                        route=name is None, pts=q, ring=wid in RING_OF, oneway=_oneway(t), id=wid,
                        src=f"link {name}" if name else "route", back=i > j))
        km[nm] += float(np.linalg.norm(np.diff(q, axis=0), axis=1).sum())
    # end (turning pad, no joins with other roads)
    if pad and out:
        SEG_ENDS.append(np.array(out[-1]["pts"][-1]))
    print(f"  {'link' if name else 'route'}: " + ", ".join(f"{r} {v / 1000:.1f} km" for r, v in km.items())
          + f"; {len(runs)} pieces of {len({r[0] for r in runs})} ways")
    return out


def key(p):
    return (round(float(p[0]), 2), round(float(p[1]), 2))


def build_graph(ways):
    """Splits the roads into edges between vertices of degree != 2."""
    deg = defaultdict(int)
    for w in ways:
        for i, p in enumerate(w["pts"]):
            k = key(p)
            deg[k] += 1 if 0 < i < len(w["pts"]) - 1 else 1
            if 0 < i < len(w["pts"]) - 1:
                deg[k] += 1
    # deg counts edge incidences: interior = 2, end = 1
    edges = []
    for w in ways:
        base = dict(ref=w["ref"], cls=w["cls"], bridge=w["bridge"], route=w.get("route", False),
                    ring=w.get("ring", False), rid=RING_OF.get(w["id"]), oneway=w.get("oneway", 0),
                    shared=w.get("shared", False), way=w.get("way"))
        cur = [w["pts"][0]]
        for p in w["pts"][1:]:
            cur.append(p)
            if deg[key(p)] != 2 and len(cur) > 1:
                edges.append(dict(base, pts=np.array(cur)))
                cur = [p]
        if len(cur) > 1:
            edges.append(dict(base, pts=np.array(cur)))
    return edges


def _box(ref):
    """Box (x0, x1, y0, y1) the road stays in: window minus CLIP, trimmed with CUT."""
    c = CUT.get(ref, {})
    return (max(CLIP, c.get("x0", -1e9)), min(WIN_W - CLIP, c.get("x1", 1e9)),
            max(CLIP, c.get("y0", -1e9)), min(WIN_H - CLIP, c.get("y1", 1e9)))


def clip_edges(edges):
    out = []
    for e in edges:
        p = e["pts"]
        box = _box(e["ref"])
        x0, x1, y0, y1 = box
        ins = (p[:, 0] > x0) & (p[:, 0] < x1) & (p[:, 1] > y0) & (p[:, 1] < y1)
        if ins.all():
            out.append(dict(e, ends=["?", "?"])); continue
        # inner pieces; the cut point with the edge is added as a map end
        cur, start_cut = [], False
        for i in range(len(p)):
            if ins[i]:
                if not cur and i > 0:
                    cur.append(_cross(p[i - 1], p[i], box)); start_cut = True
                cur.append(p[i])
            elif cur:
                cur.append(_cross(p[i - 1], p[i], box))
                out.append(dict(e, pts=np.array(cur), ends=["mapend" if start_cut else "?", "mapend"]))
                cur, start_cut = [], False
        if cur:
            out.append(dict(e, pts=np.array(cur), ends=["mapend" if start_cut else "?", "?"]))
    return [e for e in out if len(e["pts"]) > 1]


def _seg_end(q, tol=5.0):
    return any(np.hypot(q[0] - c[0], q[1] - c[1]) < tol for c in SEG_ENDS)


def _plen(p):
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) if len(p) > 1 else 0.0


def _locate(edges, ref, q):
    """Point of the edges of ref nearest to q: (distance, edge index, segment, point)."""
    best = None
    for ei, e in enumerate(edges):
        if e["ref"] != ref:
            continue
        a, b = e["pts"][:-1], e["pts"][1:]; ab = b - a
        t = np.clip(((q - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-9), 0, 1)
        c = a + t[:, None] * ab
        d = np.linalg.norm(c - q, axis=1); j = int(np.argmin(d))
        if best is None or d[j] < best[0]:
            best = (float(d[j]), ei, j, c[j])
    if best is None or best[0] > 150:
        raise SystemExit(f"SEGMENT: {ref} does not pass near ({q[0] + WIN_X0:.0f}, {q[1] + WIN_Y0:.0f})"
                         + (f" ({best[0]:.0f} m away)" if best else ""))
    return best


def _split_at(edges, ref, q, end=True, snap=3.0):
    """Splits the edge of ref nearest to q at its projection. end=True: both pieces end in 'mapend' (cut of the
    stretch); end=False: they stay joined (waypoint). If the projection falls within snap m of an end of the
    edge (a junction or the end of the road), it is not cut. An edge of the ROUTE always stays joined: the route goes on
    there. Returns the point (local) of the resulting vertex and whether it is a new end."""
    _, ei, j, c = _locate(edges, ref, q)
    e = edges[ei]
    for k in (0, -1):
        if np.hypot(*(c - e["pts"][k])) < snap:
            return e["pts"][k].copy(), False
    p = e["pts"]
    p1 = np.vstack([p[:j + 1], c]); p2 = np.vstack([c, p[j + 1:]])
    end = end and not e.get("route")
    tag = "mapend" if end else "?"
    new = []
    for pp, ends in ((p1, [e["ends"][0], tag]), (p2, [tag, e["ends"][1]])):
        pp = pp[np.r_[True, np.linalg.norm(np.diff(pp, axis=0), axis=1) > 1e-3]]
        if len(pp) > 1:
            new.append(dict(e, pts=pp, ends=list(ends)))
    if e.get("route"):
        edges[ei:ei + 1] = new
        CUT_KEYS.add(key(c))                       # rejoin() removes this vertex afterwards
    else:
        edges.pop(ei); edges += new
    return c, end


def apply_segments(edges):
    """SEGMENT: ref -> [start, (waypoints...), end] in UTM. Cuts the road at the start and the end (unless they fall
    on a junction or at the end of the road) and keeps the edges of the shortest path through the waypoints in
    order; the other edges of that road are removed, except those of the ROUTE, which can be part of the path."""
    import heapq
    for ref, pts in SEGMENT.items():
        loc = [np.array(u, float) - [WIN_X0, WIN_Y0] for u in pts]
        if len(loc) < 2:
            raise SystemExit(f"SEGMENT: {ref} needs at least a start and an end")
        verts = []
        for k, q in enumerate(loc):
            last = k in (0, len(loc) - 1)
            c, cut = _split_at(edges, ref, q, end=last)
            verts.append(c)
            if cut and last:
                SEG_ENDS.append(c)

        def vid(q):
            for k, c in enumerate(verts):
                if np.hypot(*(q - c)) < 1e-3:
                    return ("P", k)
            return key(q)
        mine = [i for i, e in enumerate(edges) if e["ref"] == ref and (not e.get("route") or e.get("shared"))]
        adj = defaultdict(list)
        for i in mine:
            a, b = vid(edges[i]["pts"][0]), vid(edges[i]["pts"][-1])
            w = _plen(edges[i]["pts"])
            adj[a].append((b, i, w)); adj[b].append((a, i, w))
        keep, total = set(), 0.0
        for k in range(len(verts) - 1):
            src, dst = ("P", k), ("P", k + 1)
            dist, prev, heap, n_ = {src: 0.0}, {}, [(0.0, 0, src)], 0
            while heap:
                d, _, v = heapq.heappop(heap)
                if v == dst:
                    break
                if d > dist.get(v, 1e18):
                    continue
                for u, i, w in adj[v]:
                    if i in keep:
                        continue                       # do not go back over what was already covered
                    if d + w < dist.get(u, 1e18):
                        dist[u] = d + w; prev[u] = (v, i); n_ += 1
                        heapq.heappush(heap, (d + w, n_, u))
            if dst not in prev:
                raise SystemExit(f"SEGMENT: no path along {ref} between points {k} and {k + 1}")
            v = dst
            while v != src:
                v, i = prev[v]; keep.add(i)
            total += dist[dst]
        # a large roundabout the stretch goes through stays whole (the other roads may end on the rest of the ring),
        # unless the stretch starts or ends on it
        for rid in {edges[i].get("rid") for i in keep if edges[i].get("ring")}:
            arcs = [i for i in mine if edges[i].get("ring") and edges[i].get("rid") == rid]
            if all("mapend" not in edges[i]["ends"] for i in arcs):
                keep.update(arcs)
        drop = {i for i in mine if not edges[i].get("route")} - keep               # ROUTE apart
        edges[:] = [e for i, e in enumerate(edges) if i not in drop]
        print(f"  stretch {ref}: {total / 1000:.2f} km through {len(loc)} points ({len(keep)} edges, {len(drop)} out)")
    return edges


def _cross(a, b, box):
    x0, x1, y0, y1 = box
    best = 1.0
    for dim, lims in ((0, (x0, x1)), (1, (y0, y1))):
        for lim in lims:
            if (a[dim] - lim) * (b[dim] - lim) < 0:
                best = min(best, (lim - a[dim]) / (b[dim] - a[dim]))
    return a + best * (b - a)


STUB_MAX = 150.0       # m: dead-end stub hanging from a junction (remains of a town street): removed
BRIDGE_MAX = 120.0     # m: maximum gap between a loose end and another road that is closed in a straight line (town streets)


def prune_stubs(edges):
    """Removes the dead-end edges (degree-1 end, not at the edge) shorter than STUB_MAX that hang from a
    junction. A single pass. Without this the road goes straight on along the stub, the real turn stays as a short
    stroke that is discarded, and bridge_gaps then joins the two loose ends straight through the houses (Viñaspre)."""
    deg = defaultdict(int)
    for e in edges:
        for n in e["ends"]:
            if isinstance(n, int):
                deg[n] += 1
    out = []
    for e in edges:
        a, b = e["ends"]
        L = float(np.linalg.norm(np.diff(e["pts"], axis=0), axis=1).sum())
        dead = [n for n in (a, b) if isinstance(n, int) and deg[n] == 1]
        # end created by a CUT trim inside the map (not at the window edge): also a stub
        for side, n in ((0, a), (1, b)) if PRUNE_CUT_STUBS else ():
            q = e["pts"][0 if side == 0 else -1]
            if n == "mapend" and min(q[0], q[1], WIN_W - q[0], WIN_H - q[1]) > CLIP + 5 and not _seg_end(q):
                dead.append(n)
        hub = [n for n in (a, b) if isinstance(n, int) and deg[n] >= 3]
        if len(dead) == 1 and hub and L < STUB_MAX and not (EXACT and e.get("route")):
            print(f"  stub removed: {e['ref']} ({L:.0f} m)")
            continue
        out.append(e)
    return prune_way_spurs(out) if PRUNE_WAY_SPURS else out


def prune_way_spurs(edges):
    """WAY_INCLUDE roads (without a code, made of loose OSM streets): the whole ways are included, so
    housing estate streets leave dead-end branches longer than STUB_MAX. The dead-end edge of those roads, of any
    length, that hangs from a junction where the same road continues another way is removed.
    Repeated until there are none left (a branch may have several stretches)."""
    own = set(WAY_INCLUDE) - set(INCLUDE.values())
    while True:
        deg, refs = defaultdict(int), defaultdict(list)
        for e in edges:
            for n in e["ends"]:
                if isinstance(n, int):
                    deg[n] += 1; refs[n].append(e["ref"])
        drop = None
        for i, e in enumerate(edges):
            if e["ref"] not in own or (EXACT and e.get("route")):
                continue
            a, b = e["ends"]
            dead = [n for n in (a, b) if isinstance(n, int) and deg[n] == 1]
            hub = [n for n in (a, b) if isinstance(n, int) and deg[n] >= 3 and refs[n].count(e["ref"]) >= 3]
            if len(dead) == 1 and hub:
                drop = i; break
        if drop is None:
            return edges
        e = edges.pop(drop)
        print(f"  dead-end branch removed: {e['ref']} ({np.linalg.norm(np.diff(e['pts'], axis=0), axis=1).sum():.0f} m)")


def bridge_gaps(strokes, nodes):
    """Loose ends inside the map (not at the edge) within BRIDGE_MAX of another road: extended in a straight line
    to it and left as a junction. They are town streets that OSM splits oddly."""
    for st_ in strokes:
        for k in (0, 1):
            if st_["ends"][k] != "mapend":
                continue
            q = st_["pts"][0 if k == 0 else -1]
            if min(q[0], q[1], WIN_W - q[0], WIN_H - q[1]) < 150 or _seg_end(q):
                continue
            best = None
            for o in strokes:
                if o is st_:
                    continue
                d = np.linalg.norm(o["pts"] - q, axis=1); j = int(np.argmin(d))
                if d[j] < BRIDGE_MAX and (best is None or d[j] < best[0]):
                    best = (float(d[j]), o, j)
            if best is None:
                continue
            dd, o, j = best
            # if it falls near a loose end of the other road, the two ends are joined (a single link)
            if j < 45 and o["ends"][0] == "mapend":
                j = 0
            elif j > len(o["pts"]) - 46 and o["ends"][1] == "mapend":
                j = len(o["pts"]) - 1
            tgt = o["pts"][j].copy(); dd = float(np.linalg.norm(tgt - q))
            end_j = 0 if j == 0 else (1 if j == len(o["pts"]) - 1 else None)
            if end_j is not None and isinstance(o["ends"][end_j], int):
                nid = o["ends"][end_j]                          # existing junction
            else:
                nodes.append(tgt); nid = len(nodes) - 1
                if end_j is not None:
                    o["ends"][end_j] = nid                      # two loose ends that meet
            m = max(2, int(dd / 2.0))
            link = q + (tgt - q) * np.linspace(0, 1, m + 1)[1:, None]
            st_["pts"] = np.vstack([link[::-1], st_["pts"]]) if k == 0 else np.vstack([st_["pts"], link])
            st_["length"] = float(np.linalg.norm(np.diff(st_["pts"], axis=0), axis=1).sum())
            st_["ends"][k] = nid
            print(f"  join in town: {st_['ref']} -> {o['ref']} ({dd:.0f} m)")


def _passes(st, n, strokes, nodes):
    """Does another road pass (through, not by its end) through node n?"""
    p = np.asarray(nodes[n])
    for o in strokes:
        if o is st:
            continue
        if np.min(np.linalg.norm(o["pts"] - p, axis=1)) < 25:
            return True
    return False


# Clean-up options (map config; off by default so as not to change networks already built):
TRIANGLE_MAX = getattr(M.C, "TRIANGLE_MAX", 0.0)          # m: shorter edge between two junctions = a single node
PRUNE_WAY_SPURS = getattr(M.C, "PRUNE_WAY_SPURS", False)  # remove dead-end branches of the WAY_INCLUDE roads
PRUNE_CUT_STUBS = getattr(M.C, "PRUNE_CUT_STUBS", False)  # the end of a CUT trim counts as a stub


def _collapse_triangles(edges, ends, label, fixed=()):
    """Triangle junctions (OSM turning slips) or with two nodes very close together: the short edge joining two
    junctions (both of degree >= 3) is merged and its two nodes become one. Without this 2-3 nodes are left 30-90 m
    apart without joining (the short edges do not become strokes) and the roads do not connect.
    fixed: junctions on the ring of a large roundabout, which are not merged with any other (they would leave the ring)."""
    lab = label.copy()
    while TRIANGLE_MAX > 0:
        deg = defaultdict(int); emap = defaultdict(dict)
        for (ei, side, _), n in zip(ends, lab):
            deg[n] += 1; emap[ei][side] = n
        merge = None
        for ei, sides in emap.items():
            if len(sides) < 2 or sides[0] == sides[1]:
                continue
            a, b = sides[0], sides[1]
            L = float(np.linalg.norm(np.diff(edges[ei]["pts"], axis=0), axis=1).sum())
            # the arcs of a roundabout are not triangles: merging them turned the whole roundabout into a node
            if L < TRIANGLE_MAX and deg[a] >= 3 and deg[b] >= 3 and not edges[ei].get("ring") \
                    and a not in fixed and b not in fixed:
                merge = (a, b); break
        if merge is None:
            break
        lab[lab == merge[1]] = merge[0]
    # renumber 0..n-1
    _, lab = np.unique(lab, return_inverse=True)
    return lab


def _at_len(p, u):
    """Points of the polyline p at the fractions u of its length."""
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    return np.column_stack([np.interp(np.asarray(u) * s[-1], s, p[:, k]) for k in (0, 1)])


def _incidence(edges):
    inc = defaultdict(list)
    for ei, e in enumerate(edges):
        for side in (0, 1):
            if e["ends"][side] != "mapend":
                inc[key(e["pts"][-side])].append((ei, side))
    return inc


def _ramps(edges, inc, rid):
    """Roads leaving the roundabout rid, each followed to the first vertex where another road joins: [dict(v=vertex of the
    ring, tip=vertex where it ends or None, pts=polyline from the ring, L=, es=edges, way=+1 one-way exit, -1 one-way
    entry, 0 neither, back=it comes back to the same ring)]."""
    on = {key(e["pts"][-side]) for e in edges if e.get("ring") and e.get("rid") == rid for side in (0, 1)}
    out = []
    for v in sorted(on):
        for ei, side in inc[v]:
            if edges[ei].get("ring"):
                continue
            es, pts, ways, tip = [], None, set(), None
            while True:
                e = edges[ei]
                p = e["pts"] if side == 0 else e["pts"][::-1]
                es.append(ei); ways.add(e.get("oneway", 0) * (1 if side == 0 else -1))
                pts = p if pts is None else np.vstack([pts, p[1:]])
                if e["ends"][1 - side] == "mapend" or _plen(pts) > 2 * RAMP_MAX:
                    break
                tip = key(pts[-1])
                nxt = [x for x in inc[tip] if x != (ei, 1 - side)]
                if tip in on or _seg_end(pts[-1]) or len(nxt) != 1 or nxt[0][0] in es:
                    break
                tip, (ei, side) = None, nxt[0]
            out.append(dict(v=v, tip=tip, pts=pts, L=_plen(pts), es=es, way=ways.pop() if len(ways) == 1 else 0,
                            back=tip in on))
    return out


def _dissolve(edges, k):
    """Joins the two arcs of a ring that meet at vertex k, if no road reaches it any more."""
    at = _incidence(edges)[k]
    if len(at) != 2 or at[0][0] == at[1][0] or not all(edges[ei].get("ring") for ei, _ in at):
        return
    (a, sa), (b, sb) = at
    A, B = edges[a], edges[b]
    if A["ref"] != B["ref"]:
        return
    if sa == 0 and sb == 1:
        (a, sa), (b, sb), A, B = (b, sb), (a, sa), B, A
    pa, pb = A["pts"] if sa == 1 else A["pts"][::-1], B["pts"] if sb == 0 else B["pts"][::-1]
    edges[a] = dict(A, pts=np.vstack([pa, pb[1:]]), ends=[A["ends"][1 - sa], B["ends"][1 - sb]],
                    route=A["route"] or B["route"])
    edges.pop(b)


def _ring_arc(edges, rid, va, vb):
    """Shorter arc of the roundabout between two of its vertices, as edges: [(edge, side it is entered by)] from va. If the
    network does not have it (a ROUTE that uses only the other side of the ring), it is added from OSM. None if it cannot."""
    inc = _incidence(edges)
    best = None
    for start in [x for x in inc[va] if edges[x[0]].get("ring") and edges[x[0]].get("rid") == rid]:
        (ei, side), path, L = start, [], 0.0
        while True:
            path.append((ei, side)); L += _plen(edges[ei]["pts"])
            k = key(edges[ei]["pts"][-1 if side == 0 else 0])
            if k == vb:
                if best is None or L < best[0]:
                    best = (L, path)
                break
            nxt = [x for x in inc[k] if x != (ei, 1 - side) and edges[x[0]].get("ring") and edges[x[0]].get("rid") == rid]
            if len(nxt) != 1 or nxt[0][0] in [q for q, _ in path]:
                break
            ei, side = nxt[0]
    ring = RING_XY.get(rid)
    if ring is None:
        return best and best[1]
    if best and best[0] <= 0.5 * _plen(ring) + 1:
        return best[1]
    ks = [key(p) for p in ring[:-1]]
    if va not in ks or vb not in ks:
        return best and best[1]
    r = np.roll(ring[:-1], -ks.index(va), axis=0); r = np.vstack([r, r[:1]])
    j = [key(p) for p in r].index(vb)
    arc = min((r[:j + 1], r[j:][::-1]), key=_plen)                   # from va to vb, either way round
    there = {key(p) for e in edges if e.get("ring") and e.get("rid") == rid for p in e["pts"]}
    if any(key(p) in there for p in arc[1:-1]):                      # a part of it is already in the network
        return best and best[1]
    near = edges[next(ei for ei, _ in inc[va] if edges[ei].get("ring"))]
    edges.append(dict(near, pts=arc.copy(), ends=["?", "?"], way=None))
    return [(len(edges) - 1, 0)]


def join_ramps(edges):
    """One access per road at the large roundabouts that are kept. OSM draws the entry and the exit of a road as two
    one-way ramps that part at the tip of the splitter island: the two that leave the same point and reach the same ring
    become a single road, halfway between them, that ends on the ring between the two old points. They are told by that
    shape, not by distance: two different roads that arrive close together stay apart. A pair of ramps with nothing
    beyond the tip (the road goes on in a way that is not in the map) is removed."""
    for rid in sorted({e["rid"] for e in edges if e.get("ring")}):
        while True:
            inc = _incidence(edges)
            ramps = _ramps(edges, inc, rid)
            loop = next((r for r in ramps if r["back"] and r["way"] and r["L"] < 2 * RAMP_MAX and _hairpin(r["pts"])), None)
            if loop:
                print(f"  roundabout: ramps of {edges[loop['es'][0]]['ref']} removed, the road does not go on ({loop['L']:.0f} m)")
                edges = [e for i, e in enumerate(edges) if i not in loop["es"]]
                for k in {loop["v"], loop["tip"]}:
                    _dissolve(edges, k)
                continue
            pairs = []
            for i, a in enumerate(ramps):
                for b in ramps[i + 1:]:
                    if a["tip"] is None or a["tip"] != b["tip"] or a["back"] or max(a["L"], b["L"]) > RAMP_MAX \
                            or set(a["es"]) & set(b["es"]):
                        continue
                    # an entry and an exit; without one-way tags, two pieces of the same road
                    if a["way"] * b["way"] < 0 or (a["way"] == b["way"] == 0 and edges[a["es"][0]]["ref"] == edges[b["es"][0]]["ref"]):
                        pairs.append((float(np.hypot(*np.subtract(a["v"], b["v"]))), i, a, b))
            done = False
            for _, _, a, b in sorted(pairs, key=lambda x: x[:2]):
                if _join_pair(edges, inc, rid, a, b):
                    done = True
                    break
            if not done:
                break
        for r in ramps if SPLIT_ON else ():
            # the road uses one of its two one-way ramps and goes on in both directions: the other one is not in the network
            e = [edges[i].get("oneway", 0) for i in r["es"]]
            if e[0] and 0 in e and sum(_plen(edges[i]["pts"]) for i in r["es"][:e.index(0)]) < RAMP_MAX:
                print(f"  roundabout: {edges[r['es'][0]]['ref']} keeps a single access at UTM {r['pts'][0][0] + WIN_X0:.0f} "
                      f"{r['pts'][0][1] + WIN_Y0:.0f}: only one of its two ramps is in the network")
    return edges


def _hairpin(p):
    """Does the polyline turn back on itself (more than 100° at a vertex)?"""
    v = np.diff(p, axis=0); v = v[np.linalg.norm(v, axis=1) > 0.01]
    v /= np.linalg.norm(v, axis=1)[:, None]
    return len(v) > 1 and float((v[:-1] * v[1:]).sum(1).min()) < np.cos(np.radians(100))


def _join_pair(edges, inc, rid, a, b):
    """The two ramps a and b (see _ramps) become one, on the list edges itself. False if the ring does not allow it."""
    if a["v"] != b["v"]:
        arc = _ring_arc(edges, rid, a["v"], b["v"])
        if not arc:
            return False
        # new vertex on the ring, halfway between the two
        half = sum(_plen(edges[ei]["pts"]) for ei, _ in arc) / 2
        for ei, side in arc:
            L = _plen(edges[ei]["pts"])
            if half <= L:
                break
            half -= L
        e = edges[ei]
        p = e["pts"] if side == 0 else e["pts"][::-1]
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
        near = int(np.argmin(np.abs(s - half)))
        if abs(s[near] - half) < 1.0:              # an OSM vertex is already there
            half = s[near]
        m = np.array([np.interp(half, s, p[:, 0]), np.interp(half, s, p[:, 1])])
        if 0 < half < L:
            p1 = np.vstack([p[s < half - 1e-6], m]); p2 = np.vstack([m, p[s > half + 1e-6]])
            edges[ei] = dict(e, pts=p1, ends=["?", "?"])
            edges.append(dict(e, pts=p2, ends=["?", "?"]))
    else:
        m = np.array(a["v"])
    # halfway line from the tip to the ring; its end is taken to the new vertex little by little
    u = np.linspace(0, 1, max(8, int(max(a["L"], b["L"]) / 4)))
    q = (_at_len(a["pts"][::-1], u) + _at_len(b["pts"][::-1], u)) / 2
    q += (u ** 2)[:, None] * (m - q[-1])
    q[0], q[-1] = a["pts"][-1], m
    used = set(a["es"]) | set(b["es"])
    route = any(edges[i].get("route") for i in used)
    rest = [x for x in inc[a["tip"]] if x[0] not in used]
    print(f"  roundabout: entry and exit of {edges[a['es'][0]]['ref']} joined into one access at UTM {m[0] + WIN_X0:.0f} "
          f"{m[1] + WIN_Y0:.0f} (ramps of {a['L']:.0f} and {b['L']:.0f} m)")
    if len(rest) == 1 and not edges[rest[0][0]].get("ring") and not _seg_end(q[0]):     # the road goes on: no junction at the tip
        ei, side = rest[0]
        e = edges[ei]
        pts = np.vstack([q[::-1], e["pts"][1:]]) if side == 0 else np.vstack([e["pts"], q[1:]])
        edges[ei] = dict(e, pts=pts, route=e.get("route") or route)
    else:
        e = edges[max(used, key=lambda i: CLASS_RANK[edges[i]["cls"]])]
        edges.append(dict(e, pts=q, ends=["?", "?"], route=route, oneway=0, way=None))
    if EXACT and route:
        MOVED.append((m, max(a["L"], b["L"]) + 10.0, "single access of a large roundabout"))
    if ramps.ON:
        # without one-way tags, the traffic goes round anticlockwise: the entry is the ramp to the right of the new access
        way = a["way"] or -b["way"] or (1 if np.linalg.det([m - q[0], a["pts"][0] - q[0]]) > 0 else -1)
        en, ex = (a, b) if way < 0 else (b, a)
        SPLITS.append(dict(rid=rid, ref=edges[a["es"][0]]["ref"], m=m.copy(), entry=en["pts"][::-1].copy(), exit=ex["pts"][::-1].copy()))
    edges[:] = [e for i, e in enumerate(edges) if i not in used]
    for k in {a["v"], b["v"]}:
        _dissolve(edges, k)
    return True


def cluster_nodes(edges):
    """Merges nearby ends into junctions; removes tiny and duplicate edges."""
    ends = []
    for ei, e in enumerate(edges):
        for side in (0, 1):
            if e["ends"][side] != "mapend":
                ends.append((ei, side, e["pts"][0 if side == 0 else -1]))
    if not ends:                                   # every road crosses the window from edge to edge
        return [], edges
    pts = np.array([p for *_, p in ends])
    # vertices of a large roundabout: each one is a junction of its own, on the ring. Nothing joins two of them, neither
    # their distance nor a chain of other ends between them
    on_ring = {key(e["pts"][-side]): e.get("rid") for e in edges if e.get("ring") for side in (0, 1)
               if e["ends"][side] != "mapend"}
    group = list(range(len(ends)))                 # end -> its group (the first end of it)
    members = {i: [i] for i in group}
    at_ring = {i: key(p) for i, p in enumerate(pts) if key(p) in on_ring}       # group -> its vertex on a ring
    if EXACT:                                      # the points where the route meets another road do not move either
        at_ring.update(_route_contacts(edges, ends, group, members, at_ring))
    near = cKDTree(pts).query_pairs(JUNCTION_MERGE, output_type="ndarray")
    dist = np.linalg.norm(pts[near[:, 0]] - pts[near[:, 1]], axis=1)
    for k in np.lexsort((near[:, 1], near[:, 0], dist)):
        if dist[k] >= JUNCTION_MERGE:
            break
        a, b = sorted((group[near[k, 0]], group[near[k, 1]]))
        if a == b or (a in at_ring and b in at_ring and at_ring[a] != at_ring[b]):
            continue
        if EXACT and not _may_join(pts, members, at_ring, a, b):
            continue
        for i in members[b]:
            group[i] = a
        members[a] += members.pop(b)
        if b in at_ring:
            at_ring[a] = at_ring.pop(b)
    _, label = np.unique(group, return_inverse=True)
    label = _collapse_triangles(edges, ends, label, {int(label[i]) for i in at_ring})
    nid = int(label.max()) + 1
    nodes = [pts[label == n].mean(0) for n in range(nid)]
    for i, p in enumerate(pts):
        if key(p) in on_ring:
            nodes[label[i]] = p.copy()
            RING_NODES[int(label[i])] = on_ring[key(p)]
    if EXACT:
        for i, k in at_ring.items():
            if k not in on_ring:
                nodes[label[i]] = np.array(k); ROUTE_NODES.add(int(label[i]))
            elif any(edges[ends[m][0]].get("route") and not edges[ends[m][0]].get("ring") for m in members[i]):
                ROUTE_NODES.add(int(label[i]))
    for (ei, side, _), n in zip(ends, label):
        edges[ei]["ends"][side] = int(n)
    # remove edges inside a junction and duplicates
    keep, seen = [], {}
    reached = {n for e in edges if not e.get("ring") for n in e["ends"]}
    if EXACT:                                      # the route goes first and stays, whatever the others are
        route = [e for e in edges if e.get("route") and not e.get("ring")]
        keep += _drop_twins(route)
    for e in edges:
        if EXACT and e.get("route") and not e.get("ring"):
            continue
        a, b = e["ends"]
        # arcs of a large roundabout: with a single access they start and end at the same junction, and with two they
        # join the same pair
        if e.get("ring") and (a != b or a in reached):
            keep.append(e)
            continue
        L = np.linalg.norm(np.diff(e["pts"], axis=0), axis=1).sum()
        if a == b and isinstance(a, int) and L < max(4 * JUNCTION_MERGE, 2 * TRIANGLE_MAX):
            continue
        if EXACT and a in ROUTE_NODES and b in ROUTE_NODES and L < max(4 * JUNCTION_MERGE, 2 * TRIANGLE_MAX) \
                and _line_gap(nodes[a], nodes[b])[0] < max(4 * JUNCTION_MERGE, 2 * TRIANGLE_MAX):
            continue
        pair = tuple(sorted(map(str, (a, b)))) if "mapend" not in (a, b) else None
        if pair and pair in seen:
            other = seen[pair]
            if CLASS_RANK[e["cls"]] > CLASS_RANK[other["cls"]]:
                keep = [k for k in keep if k is not other] + [e]; seen[pair] = e   # by identity: the dicts carry arrays
            continue
        if pair:
            seen[pair] = e
        keep.append(e)
    # anchor ends to the junction centre
    for e in keep:
        for side in (0, 1):
            n = e["ends"][side]
            if isinstance(n, int) and not (EXACT and key(e["pts"][-side]) in ROUTE_KEYS):
                e["pts"][0 if side == 0 else -1] = nodes[n]
    return nodes, keep


# ------------------------------------------------------------------------------ exact route (ROUTE['exact'])
# The route stays on its OSM line and the other roads come to it:
#   - each one ends where it really meets the route, and those less than ROUTE_JOIN m apart along it share the junction (on
#     the test map the corner fills of two roads 16 m apart on the same side hardly touch);
#   - a junction of other roads next to the route is taken to it if it is less than JUNCTION_MERGE m from there, and stays
#     where it is if it is further away (on the test map, left at 18 m it had a step of 16 cm, and at 21 m or more, of 7 cm);
#   - triangles and Ys: a single branch reaches the route (tidy_laterals);
#   - the route always goes through, whatever the class and the name of the others (strokes_from), and its grade line
#     is solved before theirs (build_track.solve_profiles).
# The route still moves at small roundabouts (through their centre), at the accesses of the large ones (join_ramps) and at
# the curves of TRANSITIONS. route_report() lists them.
ROUTE_JOIN = 15.0          # m
ROUTE_LINE = {}            # "osm": the route in OSM, in order (local). "now": the same, through the centre of small roundabouts
ROUTE_KEYS = set()         # vertices of the route where an edge ends
ROUTE_NODES = set()        # junctions on the route
ROUTE_MEET = []            # places where something could move it: other roads reach it there, or it is cut in two strokes
MOVED = []                 # (centre, radius, reason): places where the route is moved on purpose


def trim_route(ways):
    """Takes out of the route its short detours: a waypoint off the road, where it goes in and comes back, and a turn round an
    island that comes back to the same point. What they used counts as any other road."""
    line = ROUTE_LINE["now"]
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))]
    ks = [key(p) for p in line]
    path, at = [], {}                              # indices of line that stay; vertex -> its place in path
    for i, k in enumerate(ks):
        j = at.get(k)
        if j is not None:
            loop = path[j:]
            back = [ks[x] for x in range(loop[0], i + 1)]
            if s[i] - s[loop[0]] < (2 * STUB_MAX if back == back[::-1] else STUB_MAX):
                if s[i] - s[loop[0]] > 0.5:
                    print(f"  route: detour of {s[i] - s[loop[0]]:.0f} m left out at UTM {line[i][0] + WIN_X0:.0f} {line[i][1] + WIN_Y0:.0f}")
                for x in loop[1:]:
                    at.pop(ks[x], None)
                path = path[:j] + [i]; at[k] = j
                continue
        at[k] = len(path); path.append(i)
    if len(path) == len(ks):
        return ways
    if ROUTE_LINE["osm"] is line:
        ROUTE_LINE["osm"] = line[path]
        ROUTE_LINE["now"] = ROUTE_LINE["osm"]
    else:
        ROUTE_LINE["now"] = line[path]
    segs = {frozenset((ks[a], ks[b])) for a, b in zip(path[:-1], path[1:])}
    out = []
    for w in ways:
        if not w.get("route"):
            out.append(w)
            continue
        mk = [frozenset((key(a), key(b))) in segs or key(a) == key(b) for a, b in zip(w["pts"][:-1], w["pts"][1:])]
        i = 0
        while i < len(mk):
            j = i + 1
            while j < len(mk) and mk[j] == mk[i]:
                j += 1
            out.append(dict(w, pts=w["pts"][i:j + 1], route=mk[i]))
            i = j
    return out


def through_small_rings(ways, d, T):
    """Small roundabouts (those that are not kept whole) on the route: the route goes through their centre, and the roads
    that reach them end there. Following the ring would leave half a turn round nothing."""
    out, line = ways, [tuple(p) for p in ROUTE_LINE["now"]]
    for ks, mine, c, r in _ring_groups(d, T):
        ids = {wid for wid, _ in mine}
        if ids & set(RING_OF) or not any(key(p) in ks for p in line):
            continue

        def centre(pts):
            q = [c if key(p) in ks else np.asarray(p) for p in pts]
            return np.array([p for i, p in enumerate(q) if i == 0 or np.hypot(*(p - q[i - 1])) > 0.005])
        line = [tuple(p) for p in centre(line)]
        new = []
        for w in out:
            if w["id"] in ids:
                continue
            if any(key(p) in ks for p in w["pts"]):
                w = dict(w, pts=centre(w["pts"]))
                if len(w["pts"]) < 2:
                    continue
            new.append(w)
        out = new
        for i, q in enumerate(SEG_ENDS):
            if key(q) in ks:
                SEG_ENDS[i] = c.copy()
        MOVED.append((c, r + 40.0, "small roundabout, crossed through its centre"))
    ROUTE_LINE["now"] = np.array(line)
    return out


def _line_pos(q):
    """Positions (m along the route) where the route passes through the point q."""
    p = ROUTE_LINE["now"]
    if "s" not in ROUTE_LINE or len(ROUTE_LINE["s"]) != len(p):
        ROUTE_LINE["s"] = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    a, ab = p[:-1], np.diff(p, axis=0); L = np.maximum((ab * ab).sum(1), 1e-12)
    t = np.clip(((q - a) * ab).sum(1) / L, 0, 1)
    dd = np.linalg.norm(a + t[:, None] * ab - q, axis=1)
    j = np.flatnonzero(dd < dd.min() + 0.05)
    return ROUTE_LINE["s"][j] + t[j] * np.sqrt(L[j])


def _line_gap(a, b):
    """(m along the route between two of its points by the shortest of its passes, position of the first, of the second)."""
    sa, sb = _line_pos(np.asarray(a)), _line_pos(np.asarray(b))
    i, j = np.unravel_index(int(np.argmin(np.abs(sa[:, None] - sb[None]))), (len(sa), len(sb)))
    return abs(float(sa[i] - sb[j])), float(sa[i]), float(sb[j])


def _on_route(edges):
    return {key(e["pts"][-side]) for e in edges if e.get("route") and not e.get("ring") for side in (0, 1)
            if e["ends"][side] != "mapend"}


def _repeats_route(p, short):
    """Is p, a road that leaves the route and comes back to it, a turning slip, a remain of a junction or the other carriageway?"""
    gap = _line_gap(p[0], p[-1])[0]
    if max(_plen(p), gap) < short:
        return True
    q = _at_len(p, np.linspace(0, 1, max(3, int(_plen(p) / 10))))
    return gap < 2 * _plen(p) and cKDTree(_at_step(ROUTE_LINE["now"], 2.0)).query(q)[0].max() < 25


def _at_step(p, step):
    return _at_len(p, np.linspace(0, 1, max(2, int(_plen(p) / step) + 1)))


def tidy_laterals(edges):
    """The other roads next to the route, before making the junctions: the ones that only leave it and come back are removed,
    and the two legs of a triangle become one."""
    short, leg = max(4 * JUNCTION_MERGE, 2 * TRIANGLE_MAX), max(JUNCTION_MERGE, TRIANGLE_MAX)
    real = set()                                   # pairs of legs that are two different junctions
    while True:
        inc, on = _incidence(edges), _on_route(edges)
        legs = defaultdict(list)
        drop = None
        for v in sorted(on):
            for ei, side in inc[v]:
                if edges[ei].get("route") or edges[ei].get("ring"):
                    continue
                es, pts, ways, tip = [], None, set(), None
                while True:
                    e = edges[ei]
                    p = e["pts"] if side == 0 else e["pts"][::-1]
                    es.append(ei); ways.add(e.get("oneway", 0) * (1 if side == 0 else -1))
                    pts = p if pts is None else np.vstack([pts, p[1:]])
                    if e["ends"][1 - side] == "mapend":
                        break
                    tip = key(pts[-1])
                    nxt = [x for x in inc[tip] if x != (ei, 1 - side)]
                    if tip in on or _seg_end(pts[-1]) or len(nxt) != 1 or nxt[0][0] in es or edges[nxt[0][0]].get("ring"):
                        break
                    tip, (ei, side) = None, nxt[0]
                if tip in on:
                    if _repeats_route(pts, short):
                        drop = es; break
                elif tip is not None and _plen(pts) < leg and not any(edges[i].get("ring") for i, _ in inc[tip]):
                    legs[tip].append(dict(v=v, es=es, pts=pts, way=ways.pop() if len(ways) == 1 else 0))
            if drop:
                break
        if drop:
            edges = [e for i, e in enumerate(edges) if i not in drop]
            continue
        pairs = sorted((_line_gap(a["v"], b["v"])[0], tip, i, j) for tip, ls in legs.items() for i, a in enumerate(ls)
                       for j, b in enumerate(ls) if i < j and not set(a["es"]) & set(b["es"]) and (tip, a["v"], b["v"]) not in real)
        if not pairs:
            return edges
        gap, tip, i, j = pairs[0]
        if gap > short:
            real |= {(t, legs[t][i_]["v"], legs[t][j_]["v"]) for _, t, i_, j_ in pairs}
            continue
        edges = _join_legs(edges, inc, tip, legs[tip][i], legs[tip][j])


def _join_legs(edges, inc, tip, a, b):
    """Triangle between the route and the vertex tip of another road: of its two legs, the one that goes straight on from
    that road stays; if neither does, or they are an entry and an exit, a road halfway between them."""
    used = set(a["es"]) | set(b["es"])
    rest = [x for x in inc[tip] if x[0] not in used]
    if rest and not a["way"] * b["way"] < 0:
        ei, side = max(rest, key=lambda x: (CLASS_RANK[edges[x[0]]["cls"]], _plen(edges[x[0]]["pts"])))
        out = _dir_from(edges[ei]["pts"] if side == 0 else edges[ei]["pts"][::-1])
        turn = [180.0 - _ang(_dir_from(q["pts"][::-1]), out) for q in (a, b)]
        if min(turn) < 20 and max(turn) > min(turn) + 25:
            out = (b if turn[0] < turn[1] else a)["es"]
            return [e for i, e in enumerate(edges) if i not in out]
    _, sa, sb = _line_gap(a["v"], b["v"])
    line, s = ROUTE_LINE["now"], ROUTE_LINE["s"]
    m = np.array([np.interp((sa + sb) / 2, s, line[:, k]) for k in (0, 1)])
    # the route is split there (at its own vertex if there is one next to it)
    best = None
    for ei, e in enumerate(edges):
        if not e.get("route") or e.get("ring"):
            continue
        p, q = e["pts"][:-1], np.diff(e["pts"], axis=0)
        t = np.clip(((m - p) * q).sum(1) / np.maximum((q * q).sum(1), 1e-12), 0, 1)
        dd = np.linalg.norm(p + t[:, None] * q - m, axis=1); j = int(np.argmin(dd))
        if best is None or dd[j] < best[0]:
            best = (float(dd[j]), ei, j)
    _, ei, j = best
    e = edges[ei]; p = e["pts"]
    near = np.linalg.norm(p - m, axis=1); k = int(np.argmin(near))
    if near[k] < 1.0:
        m = p[k].copy(); p1, p2 = p[:k + 1], p[k:]
    else:
        p1, p2 = np.vstack([p[:j + 1], m]), np.vstack([m, p[j + 1:]])
    if len(p1) > 1 and len(p2) > 1:
        edges[ei] = dict(e, pts=p1.copy(), ends=[e["ends"][0], "?"])
        edges.append(dict(e, pts=p2.copy(), ends=["?", e["ends"][1]]))
    u = np.linspace(0, 1, max(8, int(max(_plen(a["pts"]), _plen(b["pts"])) / 4)))
    q = (_at_len(a["pts"][::-1], u) + _at_len(b["pts"][::-1], u)) / 2
    q += (u ** 2)[:, None] * (m - q[-1])
    q[0], q[-1] = a["pts"][-1], m
    if len(rest) == 1 and not _seg_end(q[0]):
        ei, side = rest[0]; e = edges[ei]
        edges[ei] = dict(e, pts=np.vstack([q[::-1], e["pts"][1:]]) if side == 0 else np.vstack([e["pts"], q[1:]]))
    else:
        e = edges[max(used, key=lambda i: CLASS_RANK[edges[i]["cls"]])]
        edges.append(dict(e, pts=q, ends=["?", "?"], oneway=0, way=None))
    return [e for i, e in enumerate(edges) if i not in used]


def _route_contacts(edges, ends, group, members, fixed):
    """cluster_nodes: one group per place where the route meets other roads, {group: vertex of the route}. The contacts less
    than ROUTE_JOIN m apart along the route are the same place."""
    at, other = defaultdict(list), set()
    for i, (ei, side, p) in enumerate(ends):
        at[key(p)].append(i)
        if not edges[ei].get("route"):
            other.add(key(p))
    other |= {k for k, ix in at.items() if len(ix) > 2}            # the route meets itself
    on = sorted(_on_route(edges))
    ROUTE_KEYS.update(on)
    ROUTE_MEET.extend(k for k in on if k in other)
    on = [k for k in on if not any(i in fixed for i in at[k])]
    places = [[(float(_line_pos(np.array(k))[0]), k)] for k in on]
    meet = sorted((p for p in places if p[0][1] in other), key=lambda p: p[0][0])
    while len(meet) > 1:
        span = [b[-1][0] - a[0][0] for a, b in zip(meet[:-1], meet[1:])]
        i = int(np.argmin(span))
        if span[i] > ROUTE_JOIN:
            break
        meet[i:i + 2] = [meet[i] + meet[i + 1]]
    out = {}
    for place in meet + [p for p in places if p[0][1] not in other]:
        ms = [i for _, k in place for i in at[k]]
        g = min(ms)
        for i in ms:
            group[i] = g
            if i != g:
                members.pop(i, None)
        members[g] = ms
        mid = np.mean([s for s, _ in place])
        out[g] = min(place, key=lambda x: abs(x[0] - mid))[1]
    return out


def _may_join(pts, members, fixed, a, b):
    """cluster_nodes: an end off the route only joins a junction of the route if it is less than JUNCTION_MERGE m from its
    vertex, not through a chain of other ends."""
    for g, o in ((a, b), (b, a)):
        if g in fixed and fixed[g] in ROUTE_KEYS and np.linalg.norm(pts[members[o]] - fixed[g], axis=1).max() > JUNCTION_MERGE:
            return False
    return True


def _drop_twins(route):
    """The route may use both ramps of a junction, to go and to come back: they leave the same point and reach the same one."""
    out, seen = [], set()
    for e in route:
        k = tuple(sorted((key(e["pts"][0]), key(e["pts"][-1]))))
        if _plen(e["pts"]) < 4 * JUNCTION_MERGE:
            if k in seen:
                continue
            seen.add(k)
        out.append(e)
    return out


def _route_through(inc, edges):
    """strokes_from: the edges of the route that follow each other at each node go through, in the order of the route (it may
    pass twice through the same point). Returns that and the nodes where the route does not pass, for the general rule."""
    line = ROUTE_LINE["now"]
    at = defaultdict(list)
    for i in range(1, len(line) - 1):
        at[key(line[i])].append(i)
    through, rest = {}, {}
    for n, lst in inc.items():
        if n in RING_NODES and sum(bool(edges[ei].get("ring")) for ei, _ in lst) == 2:
            rest[n] = lst
            continue
        here = defaultdict(list)
        for x in lst:
            if edges[x[0]].get("route"):
                here[key(edges[x[0]]["pts"][-x[1]])].append(x)
        passes = False
        for v, xs in here.items():
            free, pairs = list(xs), []
            way_out = {x: _dir_from(edges[x[0]]["pts"] if x[1] == 0 else edges[x[0]]["pts"][::-1], 0.5) for x in xs}
            for i in at.get(v, ()) if len(xs) > 2 else ():
                pair = []
                for q in (line[i - 1], line[i + 1]):
                    u = _unit(q - line[i])
                    x = max((x for x in free if x not in pair), key=lambda x: np.dot(way_out[x], u), default=None)
                    if x is not None and np.dot(way_out[x], u) > 0.5:
                        pair.append(x)
                if len(pair) == 2:
                    pairs.append(pair); free = [x for x in free if x not in pair]
            if len(free) == 2 and not pairs:
                pairs.append(free)
            for a, b in pairs:
                through[(n, *a)] = b; through[(n, *b)] = a
                passes = True
        if not passes:
            rest[n] = lst
    return through, rest


def _calm_place(pp, S, busy, lo, hi, target):
    """Place to cut the route in two strokes, between lo and hi m along pp: straight, away from the junctions (busy) and near
    target. None if there is no room."""
    s = np.r_[np.arange(lo, hi, 5.0), S[(S >= lo) & (S <= hi)]]
    if not len(s):
        return None
    xy = lambda v: np.column_stack([np.interp(v, S, pp[:, k]) for k in (0, 1)])
    a, b, c = xy(s - 20), xy(s), xy(s + 20)
    u, v = b - a, c - b
    turn = np.degrees(np.abs(np.arctan2(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0], (u * v).sum(1))))
    # between two vertices of a bend the curve does not pass through the straight line that joins them
    t = np.abs(curves._turns(pp)); j = np.clip(np.searchsorted(S, s, "right") - 1, 0, len(S) - 2)
    at_vertex = np.abs(S[np.clip(np.searchsorted(S, s), 0, len(S) - 1)] - s) < 1e-6
    sag = np.where(at_vertex, 0, (S[j + 1] - S[j]) * np.minimum(t[j], t[j + 1]) / 8)
    clear = np.min([np.abs(s - x) for x in busy], axis=0) if len(busy) else np.full(len(s), 1e3)
    score = turn + 10 * sag + 0.02 * np.abs(s - target) + 5 * np.maximum(40 - clear, 0)
    i = int(np.argmin(score))
    return float(s[i]) if clear[i] >= 20 else None


def _route_strokes(edges, chain, sides, nodes):
    """The strokes of a chain of edges of the route. It is only cut where the name changes (ROUTE['split_refs']) and where it
    would end or pass twice at one of its own junctions; and, so that no junction has two ends facing each other, on a calm
    place next to it."""
    pp, S, via = None, [0.0], [edges[chain[0]]["ends"][sides[0]]]
    for c, s_ in zip(chain, sides):
        q = edges[c]["pts"] if s_ == 0 else edges[c]["pts"][::-1]
        pp = q if pp is None else np.vstack([pp, q[1:]])
        S.append(_plen(pp)); via.append(edges[c]["ends"][1 - s_])
    keep = np.r_[True, np.linalg.norm(np.diff(pp, axis=0), axis=1) > 1e-6]; pp = pp[keep]
    sp = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pp, axis=0), axis=1))]
    L = S[-1]
    met = {n for e in edges if not e.get("route") for n in e["ends"] if isinstance(n, int)}
    count = defaultdict(int)
    spot = lambda i: key([np.interp(S[i], sp, pp[:, k]) for k in (0, 1)])
    for i in range(len(S)):
        count[spot(i)] += 1
    busy = [S[i] for i, n in enumerate(via) if n in met or count[spot(i)] > 1]
    cuts = {}                                      # m along pp -> node
    if SPLIT_REFS:
        for k in range(1, len(chain)):
            A, B = edges[chain[k - 1]]["ref"], edges[chain[k]]["ref"]
            if A == B:
                continue
            x = lambda v: np.array([np.interp(np.clip(v, 0, L), sp, pp[:, i]) for i in (0, 1)])
            turn = _ang(_unit(x(S[k]) - x(S[k] - 25)), _unit(x(S[k] + 25) - x(S[k])))
            if turn <= STRAIGHT_ON and not any(abs(S[k] - b) < 20 for b in busy):
                at = S[k]
            else:
                at = None
                for lo, hi, t in ((S[k] + 40, min(S[k] + 120, L - 60), S[k] + 50), (max(S[k] - 120, 60), S[k] - 40, S[k] - 50)):
                    at = at or _calm_place(pp, sp, busy, lo, hi, t)
            if at is None or min([at, L - at] + [abs(at - c) for c in cuts]) < 60:
                print(f"  route: {A} and {B} stay one road at UTM {x(S[k])[0] + WIN_X0:.0f} {x(S[k])[1] + WIN_Y0:.0f} (no room to part them)")
                continue
            cuts[at] = via[k] if at == S[k] else None
    # a second pass through the same point ends there, on the first one, like any other crossroads
    first = set()
    for i in range(len(S)):
        if spot(i) in first and 0 < i < len(S) - 1:
            cuts[S[i]] = via[i]
        first.add(spot(i))
    while True:                                    # a stroke cannot end at a junction with itself
        marks = [0.0] + sorted(cuts) + [L]
        for a, b in zip(marks[:-1], marks[1:]):
            na, nb = (via[0] if a == 0 else cuts[a]), (via[-1] if b == L else cuts[b])
            # (two vertices of the same junction next to each other are not a second pass)
            inside = [(S[i], via[i]) for i in range(len(S)) if a + 2 * ROUTE_JOIN < S[i] < b - 2 * ROUTE_JOIN]
            lo = max((s for s, n in inside if n == nb), default=a if na == nb else None) if isinstance(nb, int) else None
            hi = b if lo is not None else None
            if lo is None and isinstance(na, int) and any(n == na for _, n in inside):
                lo, hi = a, min(s for s, n in inside if n == na)
            if lo is not None:
                at = _calm_place(pp, sp, busy, lo + 30, hi - 30, (lo + hi) / 2)
                if at is not None:
                    cuts[at] = None
                    break
        else:
            break
    marks = [0.0] + sorted(cuts) + [L]
    for s in cuts:
        if cuts[s] is None:
            nodes.append(np.array([np.interp(s, sp, pp[:, k]) for k in (0, 1)])); cuts[s] = len(nodes) - 1
            ROUTE_MEET.append(tuple(nodes[-1]))
    out = []
    for a, b in zip(marks[:-1], marks[1:]):
        pt = lambda v: [np.interp(v, sp, pp[:, k]) for k in (0, 1)]
        q = np.vstack([pt(a), pp[(sp > a + 1e-6) & (sp < b - 1e-6)], pt(b)])
        part = [(edges[c], min(b, S[i + 1]) - max(a, S[i])) for i, c in enumerate(chain) if S[i + 1] > a and S[i] < b]
        lens, by_cls = defaultdict(float), defaultdict(float)
        for e, l in part:
            lens[e["ref"]] += l; by_cls[e["cls"]] += l
        big = [c for c, l in by_cls.items() if l > 130 or not SPLIT_REFS] or [max(by_cls, key=by_cls.get)]
        ends = [via[0] if a == 0 else cuts[a], via[-1] if b == L else cuts[b]]
        out.append(dict(ref=max(lens, key=lens.get), cls=max(big, key=lambda c: CLASS_RANK[c]), pts=q, ends=ends,
                        bridge=any(e["bridge"] for e, _ in part), ring=False, rid=None, route=True,
                        via=[ends[0]] + [via[i] for i in range(len(S)) if a + 1e-6 < S[i] < b - 1e-6] + [ends[1]]))
    return out


def route_links(strokes):
    """The filters of main() for the remains of junctions leave in the route, and the short roads that are the only thing that
    joins a junction of other roads to the route."""
    ends = defaultdict(int)
    for s in strokes:
        for n in set(s["via"]):
            ends[n] += 1
    pairs = lambda s: {frozenset(p) for p in zip(s["via"][:-1], s["via"][1:]) if all(isinstance(n, int) for n in p)}
    joined = set().union(*[pairs(s) for s in strokes if s["length"] >= 120])
    for s in strokes:
        if s.get("route"):
            s["link"] = True
        elif s["length"] < 120 and not s.get("ring") and all(isinstance(n, int) and ends[n] >= 2 for n in s["ends"]) \
                and sum(n in ROUTE_NODES for n in s["ends"]) == 1 and not pairs(s) <= joined:
            s["link"] = True; joined |= pairs(s)


def route_report(strokes):
    """Where the route is more than 1 m from its OSM line, and why. The measure is that line smoothed on its own (curves.py),
    like any other road: street corners and long bends leave the straight lines between the OSM points on purpose, and are
    only counted."""
    line = ROUTE_LINE["osm"]
    if len(line) < 3:
        return
    utm = lambda q: f"{q[0] + WIN_X0:.0f} {q[1] + WIN_Y0:.0f}"
    net = cKDTree(np.vstack([_at_step(np.asarray(s["pts"]), 0.5) for s in strokes if s.get("route") or s.get("ring")]
                            or [np.full((1, 2), 1e9)]))
    inside = lambda x: (x > CLIP + 1).all(1) & (x[:, 0] < WIN_W - CLIP - 1) & (x[:, 1] < WIN_H - CLIP - 1)
    x = _at_step(line, STEP)
    d = np.where(inside(x), net.query(x)[0], 0)
    bad = np.flatnonzero(d > 1.0)
    runs = np.split(bad, np.flatnonzero(np.diff(bad) > 15) + 1) if len(bad) else []
    meet = cKDTree(np.array(ROUTE_MEET + [tuple(line[0]), tuple(line[-1])]))
    far, soft = [], []
    for r in runs:
        q, v = x[r[np.argmax(d[r])]], float(d[r].max())
        why = next((w for c, rad, w in MOVED if np.hypot(*(q - c)) < rad), None)
        if why is None and MIN_RADIUS <= 0 and meet.query(x[r])[0].min() > 60:
            soft.append((v, q))                    # nothing there but the road itself
            continue
        if why is None:
            a, b = max(r[0] - 75, 0), r[-1] + 75                     # 150 m more on each side
            s0 = np.r_[0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))]
            step = s0[-1] / (len(x) - 1)
            part = np.vstack([x[a], line[(s0 > a * step + 0.1) & (s0 < min(b, len(x) - 1) * step - 0.1)], x[min(b, len(x) - 1)]])
            y = curves.smooth(part, straight=(True, True), step=STEP)[0]
            y = y[(cKDTree(x[r]).query(y)[0] < v + 4) & inside(y)]
            w = net.query(y)[0] if len(y) else np.zeros(1)
            if w.max() <= 1.0:
                soft.append((v, q))
                continue
            q, v, why = y[np.argmax(w)], float(w.max()), "junction or tight corner"
        far.append((v, q, why))
    by = lambda lst: sorted(lst, key=lambda f: -f[0])
    print(f"  exact route: {_plen(line) / 1000:.1f} km on its OSM line" + (f", except {len(far)} places over 1 m from it" if far else ""))
    for v, q, why in by(far):
        print(f"    {v:.1f} m at UTM {utm(q)}: {why}")
    if soft:
        print(f"    {len(soft)} corners and long bends over 1 m from the straight lines between OSM points, smoothed like in any "
              "road: " + ", ".join(f"{v:.1f} m at UTM {utm(q)}" for v, q in by(soft)[:3]) + (", ..." if len(soft) > 3 else ""))


# ------------------------------------------------------------------------------ passing from a road A to another B (A→B rule)
# Node with only two roads in the map (A arrives, B continues) where OSM has more branches (a real junction of which the
# map only uses the turn from A to B: ROUTE, SEGMENT, LINKS or two chained refs). It used to stay as an elbow with the OSM
# corner or, with split_refs, two strokes end to end that build_track treated as an odd junction. Now, per junction:
#   "stub"  the OSM branch that continues straight (A going on, or B coming from further back) goes in as a stub of
#           TRANSITION_STUB m with an end (pad and barrier): the junction stays as a normal T or Y;
#   "merge" A and B are merged into a continuous curve (curve of radius MERGE_R by class) and the rest is left out.
# Automatic: turn < 45° -> merge; larger turn and an OSM branch continuing straight (±35°) from A or B -> stub; otherwise merge.
# By hand in the config: TRANSITIONS = [dict(at=(x, y) UTM, mode="stub" | "merge" | "none", len=m, radius=m)].
TRANSITION_AUTO = getattr(M.C, "TRANSITION_AUTO", False)   # new maps: True in the template
TRANSITIONS = list(getattr(M.C, "TRANSITIONS", []))
TRANSITION_STUB = float(getattr(M.C, "TRANSITION_STUB", 40.0))
MERGE_R = {"primary": 60.0, "secondary": 45.0, "tertiary": 30.0, "unclassified": 20.0}
MERGE_ANGLE = 45.0         # degrees of turn below which they are always merged
STRAIGHT_TOL = 35.0        # degrees: an OSM branch "continues straight" from A or B
BRANCH_HW = ("motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
             "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link")
TRANSITION_LOG = []        # (UTM, A, B, turn, mode) for the report


def _osm_lines():
    T = M.to_utm()
    d = json.loads(OSM.read_text(encoding="utf-8"))
    out = []
    for e in d["elements"]:
        t = e.get("tags", {})
        if e["type"] != "way" or t.get("highway") not in BRANCH_HW or "geometry" not in e or e["id"] in WAY_EXCLUDE:
            continue
        if t.get("access") in ("private", "no") or t.get("area") == "yes":
            continue
        g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]]) - [WIN_X0, WIN_Y0]
        out.append((g, t, g.min(0) - 10, g.max(0) + 10))
    return out


def _unit(v):
    return v / (np.linalg.norm(v) + 1e-12)


def _dir_from(p, reach=20.0):
    """Exit direction of the polyline p from its first point (at 'reach' m)."""
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    r = min(reach, s[-1])
    return _unit(np.array([np.interp(r, s, p[:, 0]), np.interp(r, s, p[:, 1])]) - p[0])


def _cut_len(p, L):
    """First L m of the polyline p."""
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    if s[-1] <= L:
        return p
    k = int(np.searchsorted(s, L))
    return np.vstack([p[:k], [np.interp(L, s, p[:, 0]), np.interp(L, s, p[:, 1])]])


def _branches(P, lines, own_dirs):
    """OSM branches leaving point P (without those of A and B): [(direction, polyline from P, tags)]."""
    out = []
    for g, t, lo, hi in lines:
        if not (lo[0] <= P[0] <= hi[0] and lo[1] <= P[1] <= hi[1]):
            continue
        a, b = g[:-1], g[1:]; ab = b - a
        tt = np.clip(((P - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
        c = a + tt[:, None] * ab
        dd = np.linalg.norm(c - P, axis=1); j = int(np.argmin(dd))
        if dd[j] > 8.0:
            continue
        for q in (np.vstack([c[j], g[j + 1:]]), np.vstack([c[j], g[:j + 1][::-1]])):
            if _plen(q) < 15:
                continue
            v = _dir_from(q)
            if any(np.degrees(np.arccos(np.clip(np.dot(v, u), -1, 1))) < 25 for u in own_dirs):
                continue
            if any(np.degrees(np.arccos(np.clip(np.dot(v, w), -1, 1))) < 20 for w, _, _ in out):
                continue                                   # separate carriageways or overlapping ways: a single branch
            out.append((v, q, t))
    return out


def _major(t):
    """OSM branch that is a road (with a code or of tertiary class or higher), not a street."""
    hw = t.get("highway", "").replace("_link", "")
    return bool(t.get("ref")) or hw in ("motorway", "trunk", "primary", "secondary", "tertiary")


def _ang(u, v):
    return float(np.degrees(np.arccos(np.clip(np.dot(u, v), -1, 1))))


def _bezier_fillet(e_a, side_a, e_b, side_b, P, R):
    """Merges the elbow at P: curve (quadratic Bézier with its control at P) between A and B. Returns the new point of
    the node (middle of the curve) or None if it does not fit."""
    pa = e_a["pts"] if side_a == 0 else e_a["pts"][::-1]          # from P outwards
    pb = e_b["pts"] if side_b == 0 else e_b["pts"][::-1]
    th = np.radians(180.0 - _ang(_dir_from(pa), _dir_from(pb)))
    if th < np.radians(8):
        return None
    half = min(R * np.tan(th / 2), 0.45 * min(_plen(pa), _plen(pb)), 80.0)
    if half < 3:
        return None

    def at(p, L):
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
        k = int(np.searchsorted(s, L))
        return np.array([np.interp(L, s, p[:, 0]), np.interp(L, s, p[:, 1])]), p[k:]
    a, rest_a = at(pa, half)
    b, rest_b = at(pb, half)
    n = max(6, int(2 * half / 2.0))
    t = np.linspace(0, 1, n)[:, None]
    curve = (1 - t) ** 2 * a + 2 * (1 - t) * t * P + t ** 2 * b         # from A to B
    m = n // 2
    mid = curve[m].copy()
    new_a = np.vstack([curve[:m + 1][::-1], rest_a])               # from the new node outwards along A
    new_b = np.vstack([curve[m:], rest_b])
    e_a["pts"] = new_a if side_a == 0 else new_a[::-1]
    e_b["pts"] = new_b if side_b == 0 else new_b[::-1]
    return mid


def transitions(nodes, edges):
    """A→B rule at the nodes with only two roads of the map that are a junction in OSM (see above)."""
    if not TRANSITION_AUTO and not TRANSITIONS:
        return edges
    lines = _osm_lines()
    inc = defaultdict(list)
    for ei, e in enumerate(edges):
        for side in (0, 1):
            if isinstance(e["ends"][side], int):
                inc[e["ends"][side]].append((ei, side))
    for n, lst in sorted(inc.items()):
        if len(lst) != 2 or lst[0][0] == lst[1][0]:
            continue
        (ea, sa), (eb, sb) = lst
        A, B = edges[ea], edges[eb]
        if A.get("ring") or B.get("ring"):
            continue
        P = np.asarray(nodes[n], float)
        if _seg_end(P):
            continue
        pa = A["pts"] if sa == 0 else A["pts"][::-1]
        pb = B["pts"] if sb == 0 else B["pts"][::-1]
        da, db = _dir_from(pa), _dir_from(pb)
        turn = 180.0 - _ang(da, db)                                 # 0 = straight on
        over = None
        for o in TRANSITIONS:
            q = np.array(o["at"], float) - [WIN_X0, WIN_Y0]
            if np.linalg.norm(q - P) < 40 and (over is None or np.linalg.norm(q - P) < over[0]):
                over = (float(np.linalg.norm(q - P)), o)
        over = over[1] if over else None
        br = _branches(P, lines, (da, db))
        if over is None and A["ref"] == B["ref"] and turn < 20:
            continue                                                # the same road continues almost straight: nothing to do
        if EXACT and any(np.hypot(*(np.subtract(u, P) - [WIN_X0, WIN_Y0])) < JUNCTION_MERGE for u, *_, m in TRANSITION_LOG if m == "stub"):
            continue                                                # two ends of OSM ways of the route at one junction
        if over is None and (not TRANSITION_AUTO or not br):
            continue                                                # elbow without a junction in OSM: as before
        mode = over.get("mode") if over else None
        own_route = EXACT and A.get("route") and B.get("route")     # it keeps its OSM turn, unless a curve is asked for by hand
        best = None                                                 # branch continuing straight from A (-da) or B (-db)
        for v, q, t in br:
            for who, u in (("A", -da), ("B", -db)):
                g = _ang(v, u)
                if g < STRAIGHT_TOL and (best is None or g < best[0]):
                    best = (g, who, q, t)
        if mode is None:
            mode = "merge" if turn < MERGE_ANGLE or best is None else "stub"
            if mode == "merge" and own_route:
                continue
            if mode == "stub" and not _major(best[3]):
                continue                    # street corner (a street without a code continues straight): left as it is
        if mode == "stub" and best is None and br:
            # forced to a stub with no straight branch: the branch most aligned with A or B
            best = min(((min(_ang(v, -da), _ang(v, -db)), "A" if _ang(v, -da) < _ang(v, -db) else "B", q, t)
                        for v, q, t in br), key=lambda x: x[0])
        utm = (P[0] + WIN_X0, P[1] + WIN_Y0)
        if mode == "stub" and best is not None:
            _, who, q, t = best
            L = float((over or {}).get("len", TRANSITION_STUB))
            q = _cut_len(q, L)
            own = A if who == "A" else B
            hw = t.get("highway", "").replace("_link", "")
            cls = hw if hw in CLASS_RANK else ("primary" if hw in ("motorway", "trunk") else own["cls"])
            edges.append(dict(ref=own["ref"], cls=own["cls"] if CLASS_RANK.get(cls, 0) < CLASS_RANK[own["cls"]] else cls,
                              bridge=False, route=False, ring=False, stub=True, pts=q.copy(), ends=[n, "mapend"]))
            SEG_ENDS.append(q[-1].copy())                           # end with a pad, no joins
            print(f"  transition {A['ref']} -> {B['ref']} (UTM {utm[0]:.0f} {utm[1]:.0f}): turn {turn:.0f}°, "
                  f"stub of {_plen(q):.0f} m of {own['ref']} ({'A continues' if who == 'A' else 'B comes from behind'})")
            TRANSITION_LOG.append((utm, A["ref"], B["ref"], turn, "stub"))
        elif mode == "merge":
            R = float((over or {}).get("radius", MERGE_R[min(A["cls"], B["cls"], key=lambda c: CLASS_RANK[c])]))
            mid = _bezier_fillet(A, sa, B, sb, P, R)
            if mid is not None:
                nodes[n] = mid
                if own_route:
                    MOVED.append((P, 85.0, "curve of TRANSITIONS"))
            print(f"  transition {A['ref']} -> {B['ref']} (UTM {utm[0]:.0f} {utm[1]:.0f}): turn {turn:.0f}°, "
                  f"merged into a curve (R {R:.0f} m){'' if mid is not None else ' (already straight)'}")
            TRANSITION_LOG.append((utm, A["ref"], B["ref"], turn, "merge"))
    return edges


def _ring_cuts(L, exits, s1, s2):
    """The two cuts of a closed ring of length L: s1 and s2, unless one is less than 15 m from an exit or they are
    together (a single exit, or exits close to each other); then the best place, away from the exits and far apart."""
    clear = lambda v: np.min([np.minimum((v - a) % L, (a - v) % L) for a in exits], axis=0)
    apart = lambda a, b: np.minimum((a - b) % L, (b - a) % L)
    if min(clear(s1), clear(s2)) >= 15 and apart(s1, s2) >= 40:
        return s1, s2
    u = np.arange(0.0, L, 1.0)
    c = np.minimum(clear(u), 20.0)
    score = np.minimum(c[:, None], c[None, :]) + 0.15 * apart(u[:, None], u[None, :])
    i, j = np.unravel_index(int(np.argmax(np.where(apart(u[:, None], u[None, :]) >= 40, score, -1.0))), score.shape)
    return float(u[i]), float(u[j])


def _split_ring(edges, chain, sides, start, nodes):
    pp, at = None, [(0.0, start)]
    for c, s_ in zip(chain, sides):
        q = edges[c]["pts"] if s_ == 0 else edges[c]["pts"][::-1]
        pp = q if pp is None else np.vstack([pp, q[1:]])
        at.append((_plen(pp), edges[c]["ends"][1 - s_]))
    L = _plen(pp)
    sn = sorted({round(a_, 3) for a_, _ in at[:-1]})                 # position of each exit along the ring
    gaps = [(b_ - a_, a_) for a_, b_ in zip(sn, sn[1:] + [sn[0] + L])]
    g, a0 = max(gaps)
    s1 = (a0 + g / 2) % L
    s2 = (s1 + L / 2) % L
    for g_, a_ in gaps:                                               # the second cut, also away from the exits
        if (s2 - a_) % L < g_ and min((s2 - a_) % L, g_ - (s2 - a_) % L) < 15:
            s2 = (a_ + g_ / 2) % L
            break
    roads = {n for e in edges if not e.get("ring") for n in e["ends"]}
    exits = [a_ for a_, n in at[:-1] if n in roads]
    if exits:
        s1, s2 = _ring_cuts(L, exits, s1, s2)
    sc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pp, axis=0), axis=1))])
    pt = lambda v: np.array([np.interp(v, sc, pp[:, 0]), np.interp(v, sc, pp[:, 1])])
    ids = []
    for v in (s1, s2):
        nodes.append(pt(v)); ids.append(len(nodes) - 1)
    out = []
    for (u0, u1), (n0, n1) in (((s1, s2), (ids[0], ids[1])), ((s2, s1), (ids[1], ids[0]))):
        u1 = u1 if u1 > u0 else u1 + L
        ss = np.arange(u0, u1, 2.0).tolist() + [u1]
        q = np.array([pt(v % L) for v in ss])
        out.append(dict(ref=edges[chain[0]]["ref"], cls=edges[chain[0]]["cls"], pts=q, ends=[n0, n1], bridge=False, ring=True,
                        rid=edges[chain[0]].get("rid"), via=[n0, n1]))
    return out


def snap_ends(strokes):
    """End of a stroke at a junction that does not fall on the centreline of the road passing through it (merged node,
    join to a nearby vertex): build_track could not fit its carriageway into the main road and a gap was left between
    the corner fills (between 3 and 7.5 m in several cases). The end of the stroke is moved
    with a smooth transition (>= 30 m, 4 times the offset) to the nearest point of the main road's centreline."""
    whole = {o["rid"]: True for o in strokes if o.get("ring") and o.get("rid") is not None}
    for st in strokes:
        for k, n in enumerate(st["ends"]):
            if not isinstance(n, int):
                continue
            P = np.asarray(st["pts"], float)
            q = P[0] if k == 0 else P[-1]
            best = None
            rid = RING_NODES.get(n)
            if st.get("ring") and rid is None:     # cut of a whole roundabout: no other road moves it
                continue
            if EXACT and st.get("route") and any(o is not st and o.get("route") and n in o["ends"] for o in strokes) \
                    and not any(o.get("route") and n in o["via"][1:-1] for o in strokes):
                continue                           # the route goes on in another stroke
            for o in strokes:
                # an access of a large roundabout ends on the ring, not on another road passing next to it
                if o is st or (rid is not None and not st.get("ring") and whole.get(rid) and o.get("rid") != rid):
                    continue
                Q = np.asarray(o["pts"], float)
                if len(Q) < 12:
                    continue
                a, b = Q[:-1], Q[1:]; ab = b - a
                t = np.clip(((q - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
                c = a + t[:, None] * ab
                d = np.linalg.norm(c - q, axis=1); j = int(np.argmin(d))
                s_o = np.r_[0, np.cumsum(np.linalg.norm(ab, axis=1))]
                along = s_o[j] + t[j] * np.linalg.norm(ab[j])
                if d[j] > 15 or along < 15 or along > s_o[-1] - 15:      # only roads passing through the junction
                    continue
                key = (EXACT and bool(o.get("route")) and n in ROUTE_NODES, CLASS_RANK.get(o["cls"], 0), -d[j])
                if best is None or key > best[0]:
                    best = (key, c[j], float(d[j]))
            if best is None or best[2] < 0.02:
                continue
            delta = best[1] - q
            ss = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
            dist = ss if k == 0 else ss[-1] - ss
            L = min(max(30.0, 4 * best[2]), 0.5 * ss[-1])
            w = np.clip(1 - dist / L, 0, 1); w = w * w * (3 - 2 * w)
            st["pts"] = P + w[:, None] * delta[None, :]
            if best[2] >= 0.5:
                print(f"  end of {st['ref']} moved to the centreline of the junction's road ({best[2]:.1f} m, over {L:.0f} m)")


def strokes_from(nodes, edges):
    """Joins edges into continuous strokes: at each junction the pair with the same ref goes through
    (or the highest and straightest class); the other edges end at that junction."""
    inc = defaultdict(list)
    for ei, e in enumerate(edges):
        for side in (0, 1):
            n = e["ends"][side]
            if isinstance(n, int):
                inc[n].append((ei, side))

    def out_dir(ei, side):
        p = edges[ei]["pts"]
        p = p if side == 0 else p[::-1]
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
        q = np.array([np.interp(min(25, s[-1]), s, p[:, 0]), np.interp(min(25, s[-1]), s, p[:, 1])])
        v = q - p[0]
        return v / (np.linalg.norm(v) + 1e-9)

    through = {}   # (nodo, ei, side) -> (ej, side_j)
    if EXACT:
        through, inc = _route_through(inc, edges)
    for n, lst in inc.items():
        if len(lst) < 2:
            continue
        # the ring of a large roundabout goes on round, whatever the names of its arcs and of the roads that reach it
        arcs = [x for x in lst if edges[x[0]].get("ring")] if n in RING_NODES else []
        if len(arcs) == 2:
            through[(n, *arcs[0])] = arcs[1]; through[(n, *arcs[1])] = arcs[0]
            continue
        if len(lst) == 2:                       # elbow: only two edges at the node, they always continue
            # ROUTE['split_refs']: one stroke per road (change of ref = end-to-end join). Needed in
            # a route that closes a loop on itself: a stroke cannot end at a junction with itself
            if SPLIT_REFS and edges[lst[0][0]]["ref"] != edges[lst[1][0]]["ref"]:
                continue
            through[(n, *lst[0])] = lst[1]; through[(n, *lst[1])] = lst[0]
            continue
        best, bscore = None, -1e9
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                (ei, si), (ej, sj) = lst[i], lst[j]
                if edges[ei].get("stub") or edges[ej].get("stub"):
                    continue                    # the stub of the A->B rule ends at the junction, never goes through
                ang = np.degrees(np.arccos(np.clip(-np.dot(out_dir(ei, si), out_dir(ej, sj)), -1, 1)))
                same = edges[ei]["ref"] == edges[ej]["ref"]
                rank = CLASS_RANK[edges[ei]["cls"]] + CLASS_RANK[edges[ej]["cls"]]
                score = (100 if same else 0) + 10 * rank - ang * 0.3
                if (same or ang < 60) and score > bscore:
                    best, bscore = (lst[i], lst[j]), score
        if best:
            through[(n, *best[0])] = best[1]
            through[(n, *best[1])] = best[0]

    used = set()
    strokes = []
    for ei in range(len(edges)):
        if ei in used:
            continue
        # go back to the start of the stroke
        cur, side = ei, 0
        guard = 0
        while guard < 5000:
            guard += 1
            n = edges[cur]["ends"][side]
            nxt = through.get((n, cur, side)) if isinstance(n, int) else None
            if not nxt or nxt[0] == ei or nxt[0] in used:
                break
            cur, side = nxt[0], 1 - nxt[1]
        # go forward from (cur, side), which is the starting end
        chain, pts = [], None
        start_end = edges[cur]["ends"][side]
        sides = []
        guard = 0
        while guard < 5000:
            guard += 1
            used.add(cur); chain.append(cur); sides.append(side)
            p = edges[cur]["pts"] if side == 0 else edges[cur]["pts"][::-1]
            pts = p if pts is None else np.vstack([pts, p[1:]])
            far = 1 - side
            n = edges[cur]["ends"][far]
            nxt = through.get((n, cur, far)) if isinstance(n, int) else None
            if not nxt or nxt[0] in used:
                end_end = n
                break
            cur, side = nxt[0], nxt[1]
        # stroke ending at a node it already passes through (ring around a hill, LINKS
        # loop): a stroke cannot end at a junction with itself (its ends were left as map ends). It is
        # split at the intermediate node nearest to the middle of its length: two strokes joined end to end
        passed = [edges[c]["ends"][1 - s_] for c, s_ in zip(chain[:-1], sides[:-1])]   # nudos interiores
        loops = (isinstance(end_end, int) and end_end in passed) or (isinstance(start_end, int) and start_end in passed)             or (isinstance(start_end, int) and start_end == end_end)             # anillo cerrado (rotonda entera)
        if isinstance(start_end, int) and start_end == end_end and all(edges[c].get("ring") for c in chain):
            # whole roundabout: split into two strokes at two points away from the exits (new through nodes), so
            # that all branches end in the middle of a ring stroke and not at its end
            strokes += _split_ring(edges, chain, sides, start_end, nodes)
            continue
        if loops and len(chain) >= 2:
            L = np.cumsum([float(np.linalg.norm(np.diff(edges[c]["pts"], axis=0), axis=1).sum()) for c in chain])
            k = int(np.argmin(np.abs(L[:-1] - L[-1] / 2))) + 1          # the first half is chain[:k]
            parts = [(chain[:k], sides[:k], start_end, passed[k - 1]), (chain[k:], sides[k:], passed[k - 1], end_end)]
        else:
            parts = [(chain, sides, start_end, end_end)]
        if EXACT and any(edges[c].get("route") for c in chain):
            strokes += _route_strokes(edges, chain, sides, nodes)
            continue
        for ch, sd, a_, b_ in parts:
            pp = None
            for c, s_ in zip(ch, sd):
                q = edges[c]["pts"] if s_ == 0 else edges[c]["pts"][::-1]
                pp = q if pp is None else np.vstack([pp, q[1:]])
            lens = defaultdict(float)                     # name: the ref with the most length in the stroke
            for c in ch:
                lens[edges[c]["ref"]] += float(np.linalg.norm(np.diff(edges[c]["pts"], axis=0), axis=1).sum())
            cls = max((edges[c]["cls"] for c in ch), key=lambda c: CLASS_RANK[c])
            strokes.append(dict(ref=max(lens, key=lens.get), cls=cls, pts=pp, ends=[a_, b_],
                                bridge=any(edges[c]["bridge"] for c in ch),
                                ring=all(edges[c].get("ring") for c in ch),
                                rid=edges[ch[0]].get("rid") if all(edges[c].get("ring") for c in ch) else None,
                                via=[a_] + [edges[c]["ends"][1 - s_] for c, s_ in zip(ch, sd)]))
    return strokes


def dehook(p, reach=40.0):
    """Removes the backtracks next to the ends (they appear when the end is moved to the junction centre)."""
    for _ in range(2):
        d0 = np.linalg.norm(p - p[0], axis=1)
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
        near = np.where(s < reach)[0]
        dec = [i for i in near[1:] if d0[i] < d0[i - 1] - 0.05]
        if dec:
            p = np.vstack([p[:1], p[max(dec) + 1:]])
        p = p[::-1]
    return p


CONTEXT = 300.0            # m of the next piece of road that count for the curve of a stroke
STRAIGHT_ON = 30.0         # degrees: two strokes that end at the same junction with less turn than this are one road


def smooth_ring(p):
    """Arc of a large roundabout: its points are already every 2 m, and only the corners of the polygon are rounded."""
    p = dehook(p)
    d = np.linalg.norm(np.diff(p, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(d)])
    si = np.linspace(0, s[-1], max(3, int(s[-1] / STEP) + 1))
    xy = np.column_stack([np.interp(si, s, p[:, 0]), np.interp(si, s, p[:, 1])])
    sm = gaussian_filter1d(xy, 3, axis=0, mode="nearest")
    w = np.clip(np.minimum(si, si[-1] - si) / 20.0, 0, 1)[:, None]   # fixed ends (junctions)
    xy = xy * (1 - w) + sm * w
    return min_radius(xy, w[:, 0]) if MIN_RADIUS > 0 else xy


def goes_on(strokes):
    """Pairs of stroke ends at the same junction that are one road going on (a road cut at a junction, or a crossroads):
    {(stroke, end): (stroke, end)}, end 0 or 1."""
    at = defaultdict(list)
    for i, st in enumerate(strokes):
        for k, n in enumerate(st["ends"]):
            if isinstance(n, int) and not st.get("ring") and _plen(st["pts"]) > 10:
                p = st["pts"] if k == 0 else st["pts"][::-1]
                at[n].append(((i, k), _dir_from(p, 25.0)))
    out = {}
    for lst in at.values():
        turns = sorted((180.0 - _ang(u, v), a, b) for i, (a, u) in enumerate(lst) for b, v in lst[i + 1:] if a[0] != b[0])
        for turn, a, b in turns:
            if turn < STRAIGHT_ON and a not in out and b not in out:
                out[a], out[b] = b, a
    return out


def smooth_strokes(strokes):
    """Centreline of each stroke (curves.py) from its OSM points, every STEP m, with both ends where they are. A road that
    goes on beyond an end is smoothed with the next piece, so that there is no corner at the junction."""
    for st in strokes:
        st["pts"] = np.array(st["pts"], float)
        if not st.get("ring"):
            st["pts"] = dehook(st["pts"])
    nxt = goes_on(strokes)
    out = []
    for i, st in enumerate(strokes):
        if st.get("ring"):
            out.append(smooth_ring(st["pts"])); continue
        p = st["pts"]
        before, after = p[:0], p[:0]
        for k in (0, 1):
            if (i, k) in nxt:
                j, kj = nxt[(i, k)]
                q = strokes[j]["pts"]
                q = _cut_len(q if kj == 0 else q[::-1], CONTEXT)[1:]        # from the junction outwards
                before, after = (q[::-1], after) if k == 0 else (before, q)
        full = np.vstack([before, p, after])
        a, b = len(before), len(before) + len(p) - 1
        xy, (u0, u1) = curves.smooth(full, pinned=(a, b), straight=(not len(before), not len(after)), step=STEP)
        out.append(curves.stretch(xy, u0, u1, STEP))
    for st, xy in zip(strokes, out):
        if MIN_RADIUS > 0 and not st.get("ring"):
            s = np.linspace(0, _plen(xy), len(xy))
            xy = min_radius(xy, np.clip(np.minimum(s, s[-1] - s) / 20.0, 0, 1))
        st["pts"] = xy


MIN_RADIUS = float(getattr(M.C, "MIN_RADIUS", 0.0))   # m: tighter elbows (street corners) are smoothed; 0 = no


def _radius(xy):
    t = np.gradient(xy, axis=0)
    h = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
    ds = np.maximum(np.linalg.norm(t, axis=1), 1e-6)
    return 1 / np.maximum(np.abs(gaussian_filter1d(np.gradient(h) / ds, 1)), 1e-6)


def min_radius(xy, wend, it=30):
    """Smooths only around the elbows with radius < MIN_RADIUS (OSM street corners: with an 8 m carriageway
    the mesh folds on the inside and the terrain shows through), without moving the ends. Not in a hairpin (more than 120°
    in 4 times MIN_RADIUS): there the smoothing pulls the bend in, and it left up to 30 m of it out and a radius of 3 m."""
    t = np.gradient(xy, axis=0)
    h = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
    m = max(1, int(2 * MIN_RADIUS / STEP)); i = np.arange(len(xy))
    hairpin = np.abs(h[np.minimum(i + m, len(xy) - 1)] - h[np.maximum(i - m, 0)]) > np.radians(120)
    hairpin &= minimum_filter1d(_radius(xy), 2 * m + 1) > MIN_RADIUS / 2            # tighter: a corner of the data
    wend = wend * (gaussian_filter1d(hairpin.astype(float), 6) < 0.02)
    for _ in range(it):
        R = _radius(xy)
        bad = (R < MIN_RADIUS) & (wend > 0)
        if not bad.any():
            break
        zone = gaussian_filter1d(bad.astype(float), 6) > 0.02
        sm = gaussian_filter1d(xy, 4, axis=0, mode="nearest")
        a = (zone * wend)[:, None]
        xy = xy * (1 - a) + sm * a
    return xy


def self_overlaps(st, near=15.0, gap=60):
    """Stretches where a stroke passes again within 'near' m of itself (loops through one-way streets)."""
    p = np.asarray(st["pts"])
    out = []
    for i, js in enumerate(cKDTree(p).query_ball_point(p[::5], near)):
        if any(abs(j - i * 5) > gap for j in js):
            out.append(i * 5)
    return out


def ring_links(strokes):
    """Short roads (under 120 m) between a large roundabout and a junction next to it, the only thing that joins the two:
    the filters that remove the remains of small roundabouts leave them in. Marked with link=True."""
    pairs = lambda s: {(RING_NODES[a], b) for u, v in zip(s["via"][:-1], s["via"][1:]) for a, b in ((u, v), (v, u))
                       if a in RING_NODES and isinstance(b, int) and RING_NODES.get(b) != RING_NODES[a]}
    if not RING_NODES:
        return
    ends = defaultdict(int)
    for s in strokes:
        for n in set(s["via"]):
            ends[n] += 1
    joined = set().union(*[pairs(s) for s in strokes if s["length"] >= 120 and not s.get("ring")])
    for s in strokes:
        new = pairs(s) - joined if s["length"] < 120 and not s.get("ring") and len(s["via"]) == 2 else ()
        if new and all(isinstance(n, int) and (n in RING_NODES or ends[n] >= 2) for n in s["ends"]):
            s["link"] = True; joined |= pairs(s)


def ring_report(strokes):
    """One line per large roundabout in the network: centre, radius and roads that reach it."""
    for rid in sorted({s["rid"] for s in strokes if s.get("ring") and s.get("rid") is not None}):
        arcs = [s for s in strokes if s.get("ring") and s.get("rid") == rid]
        p = np.vstack([s["pts"] for s in arcs]); c = (p.min(0) + p.max(0)) / 2
        roads = [s["ref"] for s in strokes if not s.get("ring") for q in (s["pts"][0], s["pts"][-1])
                 if np.linalg.norm(p - q, axis=1).min() < 3]
        closed = len(arcs) == 2 and set(arcs[0]["ends"]) == set(arcs[1]["ends"])
        print(f"  roundabout at UTM {c[0] + WIN_X0:.0f} {c[1] + WIN_Y0:.0f}: radius "
              f"{np.median(np.linalg.norm(p - c, axis=1)):.0f} m, {'whole ring' if closed else 'part of the ring'}, "
              f"{len(roads)} access{'' if len(roads) == 1 else 'es'}" + (f" ({', '.join(roads)})" if roads else ""))


def main():
    import synth_roads
    synth_roads.terrain()                 # invented relief (SYNTH_TERRAIN), if any
    synth_roads.build()                   # invented roads from the config (SYNTH_ROADS), if any
    ways = load_ways()
    edges = clip_edges(build_graph(ways))
    if SEGMENT:
        edges = apply_segments(edges)
    edges = rejoin(edges)
    if not edges:
        raise SystemExit("no roads left in the window: " + (
            "none are selected. Set ROUTE, INCLUDE, WAY_INCLUDE, LINKS or SYNTH_ROADS in config.py "
            "(choose them with candidates_map.py; the GUI's road selection comes later)"
            if not (ROUTE or INCLUDE or WAY_INCLUDE or LINKS) else
            "the selected roads are not in osm.json, or are outside the window or were cut away "
            "(check the refs of INCLUDE, SEGMENT, CUT, X_CUT; run fetch_osm.py if osm.json is missing roads)"))
    edges = join_ramps(edges)
    if EXACT:
        edges = tidy_laterals(edges)
    nodes, edges = cluster_nodes(edges)
    edges = prune_stubs(edges)
    edges = transitions(nodes, edges)
    strokes = strokes_from(nodes, edges)
    # nodes in use
    smooth_strokes(strokes)
    for st in strokes:
        st["length"] = float(np.linalg.norm(np.diff(st["pts"], axis=0), axis=1).sum())
    ring_links(strokes)
    if EXACT:
        route_links(strokes)
    strokes = [s for s in strokes if s["length"] > 30 or s.get("link")]
    # loose fragments entering and leaving through the edge without connecting to anything
    strokes = [s for s in strokes if not (s["ends"] == ["mapend", "mapend"] and s["length"] < 1500
                                          and not (_seg_end(s["pts"][0]) or _seg_end(s["pts"][-1])))]
    # remains of small roundabouts or duplicated carriageways (the arcs of a whole roundabout with several exits stay)
    strokes = [s for s in strokes if s["length"] >= 120 or s.get("link") or (s.get("ring") and isinstance(s["ends"][0], int)
                                                             and isinstance(s["ends"][1], int))]
    # ends at a junction with a road not included (nothing continues): treated as a map end (pad + barrier)
    touch = defaultdict(int)
    for st_ in strokes:
        for n_ in st_["ends"]:
            if isinstance(n_, int):
                touch[n_] += 1
    for st_ in strokes:
        st_["ends"] = ["mapend" if isinstance(n_, int) and touch[n_] < 2 and not _passes(st_, n_, strokes, nodes) else n_
                       for n_ in st_["ends"]]
    bridge_gaps(strokes, nodes)
    snap_ends(strokes)
    # no repeated points (a 0 m join added them): null tangent -> NaN vertices in the meshes
    for st_ in strokes:
        p_ = np.asarray(st_["pts"])
        st_["pts"] = p_[np.r_[True, np.linalg.norm(np.diff(p_, axis=0), axis=1) > 0.05]]
    ring_report(strokes)
    if EXACT:
        route_report(strokes)
    accesses = ramps.attach(SPLITS, strokes, RING_NODES, nodes, (WIN_X0, WIN_Y0)) if ramps.ON else None
    # classify ends: junction where the stroke goes through vs ends
    node_strokes = defaultdict(list)
    for i, st in enumerate(strokes):
        for k, n in enumerate(st["ends"]):
            if isinstance(n, int):
                node_strokes[n].append((i, k))
    data = dict(
        _doc="Road network. Local coordinates in m from the SW corner of the window "
             "(map CRS, see 'window'). 'ends': junction id, 'mapend' (edge) or null (real end of the road).",
        inputs=netinputs.fingerprint(M.C),     # options of config.py this network was made from
        window=dict(x0=WIN_X0, y0=WIN_Y0, w=WIN_W, h=WIN_H),
        sections=SECTIONS,
        nodes=[dict(id=i, x=round(float(p[0]), 2), y=round(float(p[1]), 2)) for i, p in enumerate(nodes)],
        strokes=[dict(id=i, ref=s["ref"], cls=s["cls"] if s["cls"] in SECTIONS else "tertiary", length=round(s["length"], 1),
                      ends=[n if isinstance(n, (int, str)) and n != "?" else None for n in s["ends"]],
                      bridge_tag=s["bridge"], **({"ring": True} if s.get("ring") else {}),
                      **({"route": True} if EXACT and s.get("route") else {}),
                      pts=np.round(s["pts"], 4).tolist()) for i, s in enumerate(strokes)],
        **({"accesses": accesses} if accesses is not None else {}),
    )
    OUT_JSON.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    fig, ax = plt.subplots(figsize=(12 * WIN_W / WIN_H, 12), dpi=110)
    cmap = plt.get_cmap("tab20")
    for i, s in enumerate(strokes):
        p = s["pts"]
        ax.plot(p[:, 0], p[:, 1], color=cmap(i % 20), lw={"primary": 4, "secondary": 3, "tertiary": 2}.get(s["cls"], 1))
        m = p[len(p) // 2]
        ax.text(m[0], m[1], f"{i}:{s['ref']}", fontsize=7, bbox=dict(fc="white", alpha=0.7, lw=0))
        for k, n in enumerate(s["ends"]):
            q = p[0] if k == 0 else p[-1]
            if n == "mapend":
                ax.plot(*q, "s", color="red", ms=6)
    for i, p in enumerate(nodes):
        used = node_strokes.get(i)
        if used:
            ax.plot(*p, "o", color="black", ms=5)
    ax.set_xlim(0, WIN_W); ax.set_ylim(0, WIN_H); ax.set_aspect("equal"); ax.grid(alpha=0.3)
    total = sum(s["length"] for s in strokes)
    ax.set_title(f"Network: {len(strokes)} strokes, {total / 1000:.1f} km · ● junction · ■ map end")
    fig.savefig(OUT_PNG); plt.close(fig)
    for i, s in enumerate(strokes):
        print(f"{i:3} {s['ref']:8} {s['cls']:10} {s['length']:8.0f} m  ends={s['ends']}")
    print(f"total {total / 1000:.1f} km, {len(nodes)} nodes")
    for s_ in strokes:
        lo = self_overlaps(s_)
        if lo:
            q = np.asarray(s_["pts"])[lo[0]] + [WIN_X0, WIN_Y0]
            print(f"  WARNING: {s_['ref']} passes again where it already went ({len(lo)} points, e.g. UTM {q[0]:.0f}, "
                  f"{q[1]:.0f}): a ROUTE waypoint that forces a detour?")


if __name__ == "__main__":
    main()
