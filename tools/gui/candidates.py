"""Candidate roads for the GUI map: what `tools/candidates_map.py` draws, as data (no matplotlib, no mapcfg).

`candidates(osm_json, crs, window, include, way_include, way_exclude, network)` returns the paved roads of OSM inside the
window: numbered ones grouped by ref (every way kept, so one can be excluded) and unnumbered ones grouped by name and by
connected stretches (village streets, half or more inside `landuse=residential`, are left out). Each one says whether it
is already in the config (`included`) or in `network.json` (`in_network`). Geometry is lat/lon for Leaflet.
It does not import `mapcfg`, so the server can serve several maps. Keep the rules in step with `candidates_map.py` and
`network.load_ways` (classes, `osm_ref`, paved / unpaved surfaces).
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

CLASSES = ("primary", "secondary", "tertiary", "unclassified")
RANK = {c: i for i, c in enumerate(reversed(CLASSES))}          # primary = 3 … unclassified = 0
PAVED = {"asphalt", "paved", "concrete", "chipseal", "paving_stones", "sett"}
UNPAVED = {"unpaved", "dirt", "gravel", "ground", "compacted", "fine_gravel", "grass", "sand", "earth", "mud"}
_SP_NAME = re.compile(r"^strada provinciale\s+(\d+\s*[a-z]*)$", re.I)
_CACHE: dict = {}


def osm_ref(tags: dict) -> str:
    """Same rule as mapcfg.osm_ref (first ref; Italian «Strada provinciale N» without ref -> SPN)."""
    ref = tags.get("ref", "").split(";")[0].strip()
    if not ref and tags.get("name"):
        m = _SP_NAME.match(tags["name"].strip())
        if m:
            ref = "SP" + m.group(1).replace(" ", "")
    return ref


def load_osm(path: Path) -> dict:
    """Highway ways, residential areas and places of osm.json (cached by file time: the file is big)."""
    path = Path(path)
    key = (str(path), path.stat().st_mtime_ns)
    if _CACHE.get("key") == key:
        return _CACHE["val"]
    d = json.loads(path.read_text(encoding="utf-8"))
    ways, res, places = [], [], []
    for e in d["elements"]:
        t = e.get("tags", {})
        if e["type"] == "node" and t.get("place") in ("village", "town", "hamlet") and t.get("name"):
            places.append(dict(name=t["name"].split(" / ")[0], kind=t["place"], ll=[e["lat"], e["lon"]]))
        if e["type"] != "way" or "geometry" not in e:
            continue
        g = [(p["lon"], p["lat"]) for p in e["geometry"]]
        if t.get("landuse") == "residential" and len(g) > 3:
            res.append(np.array(g))
        if t.get("highway") in CLASSES and len(g) > 1:
            ways.append(dict(id=e["id"], hw=t["highway"], ref=osm_ref(t), name=t.get("name", "").strip(),
                             surf=t.get("surface", ""), access=t.get("access", ""), oneway=t.get("oneway", ""),
                             pts=g))
    val = dict(ways=ways, residential=res, places=places)
    _CACHE.clear()
    _CACHE.update(key=key, val=val)
    return val


def way_ids(way_include: dict) -> set:
    """Ids in WAY_INCLUDE (an item is an id or (id, (x, y), (x, y)))."""
    out = set()
    for ids in (way_include or {}).values():
        for it in ids:
            out.add(it[0] if isinstance(it, (tuple, list)) else it)
    return out


def _chains(ws: list[dict], tr) -> list[list[dict]]:
    """Group ways that share an end (within 1 m)."""
    parent = list(range(len(ws)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    ends = {}
    for i, w in enumerate(ws):
        for q in (w["xy"][0], w["xy"][-1]):
            k = (round(float(q[0])), round(float(q[1])))
            if k in ends:
                parent[find(i)] = find(ends[k])
            else:
                ends[k] = i
    out = defaultdict(list)
    for i, w in enumerate(ws):
        out[find(i)].append(w)
    return list(out.values())


def _length(xy: np.ndarray, box) -> float:
    m = (xy[:, 0] >= box[0]) & (xy[:, 0] <= box[2]) & (xy[:, 1] >= box[1]) & (xy[:, 1] <= box[3])
    xy = xy[m]
    return float(np.linalg.norm(np.diff(xy, axis=0), axis=1).sum()) if len(xy) > 1 else 0.0


def _urban(ch: list[dict], residential: list[np.ndarray]) -> float:
    """Fraction of the stretch (sampled every ~10 m) inside OSM landuse=residential areas (lon/lat test)."""
    if not residential:
        return 0.0
    from matplotlib.path import Path as MPath
    pts = []
    for w in ch:
        p = np.array(w["pts"])
        for a, b in zip(p[:-1], p[1:]):
            n = max(1, int(np.hypot(*(b - a)) * 90000 / 10))
            pts.append(a + (b - a) * (np.arange(n)[:, None] + 0.5) / n)
    if not pts:
        return 0.0
    pts = np.vstack(pts)
    hit = np.zeros(len(pts), bool)
    for poly in residential:
        lo, hi = poly.min(0), poly.max(0)
        m = ~hit & np.all(pts >= lo, axis=1) & np.all(pts <= hi, axis=1)
        if m.any():
            hit[np.where(m)[0][MPath(poly).contains_points(pts[m])]] = True
    return float(hit.mean())


def candidates(osm_json: Path, crs: str, window: dict, include: dict, way_include: dict, way_exclude, network: dict | None,
               unnumbered: bool = True, skip=()) -> dict:
    from pyproj import Transformer
    data = load_osm(osm_json)
    tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x0, y0 = window["x0"], window["y0"]
    box = (x0, y0, x0 + window["w"], y0 + window["h"])
    inc_ids, excl = way_ids(way_include), set(way_exclude or ())
    net_refs, net_tree = set(), None
    if network and network.get("strokes"):
        from scipy.spatial import cKDTree
        net_refs = {s["ref"] for s in network["strokes"]}
        ox, oy = network["window"]["x0"], network["window"]["y0"]
        net_tree = cKDTree(np.vstack([np.asarray(s["pts"]) + [ox, oy] for s in network["strokes"]]))
    groups, plain = defaultdict(list), defaultdict(list)
    for w in data["ways"]:
        xs, ys = tr.transform([p[0] for p in w["pts"]], [p[1] for p in w["pts"]])
        xy = np.column_stack([xs, ys])
        if not np.any((xy[:, 0] >= box[0]) & (xy[:, 0] <= box[2]) & (xy[:, 1] >= box[1]) & (xy[:, 1] <= box[3])):
            continue
        w["xy"] = xy
        ref, sf = w["ref"], w["surf"]
        if w["id"] in inc_ids:
            plain[w["name"]].append(w)
            continue
        if w["hw"] == "unclassified" and not ref:
            if not (sf in PAVED):
                continue
        if ref:
            groups[ref].append(w)
        elif unnumbered and sf not in UNPAVED and w["access"] not in ("private", "no"):
            plain[w["name"]].append(w)
    ll = lambda p: [round(p[1], 5), round(p[0], 5)]          # noqa: E731  (lon, lat) -> [lat, lon]
    out_refs = []
    for ref, ws in sorted(groups.items()):
        km = sum(_length(w["xy"], box) for w in ws) / 1000
        if km * 1000 < 400 and ref not in include:
            continue
        out_refs.append(dict(ref=ref, km=round(km, 2), cls=max((w["hw"] for w in ws), key=lambda c: RANK[c]),
                             included=ref in include, name=include.get(ref), skipped=ref in skip,
                             in_network=ref in net_refs or (include.get(ref) in net_refs),
                             ways=[dict(id=w["id"], hw=w["hw"], excluded=w["id"] in excl, oneway=w["oneway"] in ("yes", "-1"),
                                        pts=[ll(p) for p in w["pts"]]) for w in ws]))
    out_plain, n_urban = [], 0
    for name, ws in plain.items():
        for ch in _chains(ws, tr):
            ids = [w["id"] for w in ch]
            inc = all(i in inc_ids for i in ids)
            if not inc and any(i in inc_ids for i in ids):
                inc = True
            in_net = False
            if net_tree is not None and not inc:
                allp = np.vstack([w["xy"] - [network["window"]["x0"], network["window"]["y0"]] for w in ch])
                in_net = bool(np.mean(net_tree.query(allp)[0] < 20) > 0.7)
            if not inc and _urban(ch, data["residential"]) >= 0.5:
                n_urban += 1
                continue
            km = sum(_length(w["xy"], box) for w in ch) / 1000
            if km < 0.15 and not inc:
                continue
            out_plain.append(dict(name=name, km=round(km, 2), included=inc, in_network=in_net, ids=ids,
                                  ways=[dict(id=w["id"], hw=w["hw"], excluded=w["id"] in excl, oneway=w["oneway"] in ("yes", "-1"),
                                             included=w["id"] in inc_ids,      # a stretch may be only partly in WAY_INCLUDE
                                             pts=[ll(p) for p in w["pts"]]) for w in ch]))
    return dict(refs=out_refs, plain=out_plain, places=data["places"], urban_left_out=n_urban)
