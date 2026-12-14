"""Areas of OSM as rings: a closed way, or a relation (type=multipolygon) whose member ways are joined end to end.

A relation only has its outline if the query ended in `out geom;` (`out geom tags;` leaves the members out). No mapcfg here.
"""
from __future__ import annotations


def join(segs):
    """(closed rings [(points, ids of the pieces)], number of rings that do not close) of the pieces [(points, id)], in any
    order and direction. The points are compared as they are: two ways that meet share a node."""
    segs = [(list(p), [i]) for p, i in segs if len(p) > 1]
    rings, still_open = [], 0
    while segs:
        r, ids = segs.pop(0)
        while r[0] != r[-1]:
            k = next((k for k, (s, _) in enumerate(segs) if r[-1] in (s[0], s[-1])), None)
            if k is None:
                break
            s, j = segs.pop(k)
            r = r + (s[1:] if s[0] == r[-1] else s[::-1][1:]); ids = ids + j
        if r[0] != r[-1]:
            still_open += 1
        elif len(r) >= 4:
            rings.append((r, ids))
    return rings, still_open


def members(e):
    """Rings of a relation: dict(outer=[(points (lon, lat), way ids)], inner=[...], open=rings that do not close)."""
    out = dict(open=0)
    for role in ("outer", "inner"):
        out[role], n = join([([(q["lon"], q["lat"]) for q in m["geometry"] if q], m.get("ref")) for m in e.get("members", [])
                             if (m.get("role") or "outer") == role and m.get("geometry")])
        out["open"] += n
    return out


def rings(e):
    """(outer rings, inner rings) of a way or a relation, as lists of (lon, lat)."""
    if "geometry" in e:
        return [[(q["lon"], q["lat"]) for q in e["geometry"] if q]], []
    m = members(e)
    return [r for r, _ in m["outer"]], [r for r, _ in m["inner"]]
