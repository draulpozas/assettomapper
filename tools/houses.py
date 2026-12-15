"""What stands by each road, in plan view: the carriageways of network.json, the houses that villages.py draws and the
first facade across each side of each road. barriers.py uses it, and pavements would need the same.

Nothing here needs the terrain or a build.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

import building_regions
import mapcfg as M
import ramps
import widthmap

SHED_AREA = 20.0                 # m2: smaller footprints count as sheds, whatever their tags


# ------------------------------------------------------------------------------------------------ roads
@dataclass
class Road:
    """A stroke of network.json with the attributes that roadside.py takes from those of a build (xy, t, left, hwv, s)."""
    ref: str
    cls: str
    xy: np.ndarray
    t: np.ndarray
    left: np.ndarray
    hwv: np.ndarray
    s: np.ndarray
    edge: dict                   # side (+1 left, -1 right) -> m from the centreline to the edge of the asphalt


def roads() -> list[Road]:
    net = M.network()
    out = []
    for st in net["strokes"]:
        xy = np.asarray(st["pts"], float)
        if len(xy) < 2:
            continue
        t = np.gradient(xy, axis=0)
        t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
        hw = np.asarray(widthmap.halfwidths(st["ref"], st["pts"], net["sections"][st["cls"]]["hw"]), float)
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
        out.append(Road(st["ref"], st["cls"], xy, t, np.column_stack([-t[:, 1], t[:, 0]]), hw, s, {1: hw.copy(), -1: hw.copy()}))
    extra = ramps.extra_asphalt()                    # entry and exit apart at the large roundabouts
    if extra and out:
        P = np.vstack([p for p, _ in extra]); H = np.concatenate([h for _, h in extra])
        allxy = np.vstack([r.xy for r in out])
        owner = np.concatenate([np.full(len(r.xy), i) for i, r in enumerate(out)])
        row = np.concatenate([np.arange(len(r.xy)) for r in out])
        d, k = cKDTree(allxy).query(P)
        for p, h, dist, j in zip(P, H, d, k):
            if dist > 40.0:
                continue
            r, i = out[owner[j]], row[j]
            lat = float((p - r.xy[i]) @ r.left[i])
            side = 1 if lat > 0 else -1
            r.edge[side][i] = max(r.edge[side][i], abs(lat) + h)
    return out


class Asphalt:
    """All the carriageways as points with their half-width, to ask how far anything is from the asphalt."""

    def __init__(self, rds):
        P = [r.xy for r in rds]; H = [r.hwv for r in rds]
        rid = [np.full(len(r.xy), i) for i, r in enumerate(rds)]; S = [r.s for r in rds]
        for p, h in ramps.extra_asphalt():
            P.append(p); H.append(h); rid.append(np.full(len(p), -1)); S.append(np.zeros(len(p)))
        self.p, self.hw = np.vstack(P), np.concatenate(H)
        self.road, self.s = np.concatenate(rid), np.concatenate(S)
        self.tree = cKDTree(self.p)
        self.k = min(16, len(self.p))

    def clearance(self, q):
        """Distance (m) from each point to the nearest edge of asphalt, negative on it."""
        q = np.asarray(q, float).reshape(-1, 2)
        d, i = self.tree.query(q, k=self.k)
        d, i = d.reshape(len(q), -1), i.reshape(len(q), -1)
        return (d - self.hw[i]).min(axis=1)


# ------------------------------------------------------------------------------------------------ houses
def load(rds) -> list[dict]:
    """The houses villages.py draws: dict(poly (n, 2), tags, kind (the one it is drawn as), centre, area, look, region).
    look: which textures it has (None = the usual ones, "cfg" = BUILDING_STYLE, or the style of its region with "auto");
    region: the style of building_regions its surroundings are taken from."""
    if not (M.OSM_BUILDINGS.exists() and M.OSM_BUILDINGS.read_bytes()[:1] == b"{"):
        return []
    import villages as V
    blds, worship = V.load_buildings()
    if not blds:
        return []
    xy = np.vstack([r.xy for r in rds]); hw = np.concatenate([r.hwv for r in rds])
    drawn, _ = V.drawn_buildings(blds, worship, V.load_lighthouses(), xy, hw)
    styled = V.STYLE is not None or V.AUTO is not None
    detached = V.detached_test(blds) if styled else None
    sids = V.house_styles(blds) if V.AUTO else None
    cfg = getattr(M.C, "BUILDING_STYLE", None)
    fixed = None
    if V.STYLE is not None:
        fixed = cfg if isinstance(cfg, str) else cfg.get("base", "spain_castile")
        fixed = building_regions.ALIASES.get(fixed, fixed)
    out = []
    for bi, p, tg in drawn:
        area = V.area2(p)
        if styled:
            S = V.AUTO.styles[sids[bi]] if V.AUTO else V.STYLE
            kind = V.styled_kind(tg, area, detached(bi), S)
        else:
            kind = V.kind(tg, area)
        if abs(area) < SHED_AREA:
            kind = "shed"
        look = sids[bi] if V.AUTO else "cfg" if V.STYLE is not None else None
        region = sids[bi] if V.AUTO else fixed
        out.append(dict(poly=p, tags=tg, kind=kind, centre=p.mean(0), area=abs(area), look=look, region=region))
    free = [h for h in out if h["region"] is None]              # the usual textures: the region is only for what goes by
    if free:
        c = np.array([h["centre"] for h in free]) + (M.WIN["x0"], M.WIN["y0"])
        lon, lat = M.to_utm().transform(c[:, 0], c[:, 1], direction="INVERSE")
        for h, sid in zip(free, building_regions.pick(lat, lon, [f"{x:.0f} {y:.0f}" for x, y in c])):
            h["region"] = sid
    return out


# ------------------------------------------------------------------------------------------------ rays
def first_hits(rds, shapes, max_dist, closed=True):
    """For each road, {side: (distance from the edge of the asphalt to the first of `shapes` across it (inf: none within
    max_dist), its index (-1: none))} per row. shapes: rings (closed) or polylines (n, 2)."""
    out = [{s: (np.full(len(r.xy), np.inf), np.full(len(r.xy), -1)) for s in (1, -1)} for r in rds]
    if not shapes or not rds:
        return out
    allxy = np.vstack([r.xy for r in rds])
    owner = np.concatenate([np.full(len(r.xy), i) for i, r in enumerate(rds)])
    row = np.concatenate([np.arange(len(r.xy)) for r in rds])
    tree = cKDTree(allxy)
    reach = max_dist + max(max(r.edge[1].max(), r.edge[-1].max()) for r in rds)
    for si, shape in enumerate(shapes):
        a = np.asarray(shape, float)
        b = np.roll(a, -1, 0) if closed else a[1:]
        a = a if closed else a[:-1]
        if not len(a):
            continue
        e = b - a
        lo, hi = np.minimum(a, b).min(0), np.maximum(a, b).max(0)
        c = (lo + hi) / 2
        near = np.array(tree.query_ball_point(c, np.linalg.norm(hi - lo) / 2 + reach), int)
        if not len(near):
            continue
        for ri in np.unique(owner[near]):
            r, rows = rds[ri], row[near[owner[near] == ri]]
            O = r.xy[rows]
            for side in (1, -1):
                D = side * r.left[rows]
                w = a[None] - O[:, None]                                     # (rows, edges, 2)
                den = D[:, None, 0] * e[None, :, 1] - D[:, None, 1] * e[None, :, 0]
                with np.errstate(divide="ignore", invalid="ignore"):
                    t = (w[..., 0] * e[None, :, 1] - w[..., 1] * e[None, :, 0]) / den
                    u = (w[..., 0] * D[:, None, 1] - w[..., 1] * D[:, None, 0]) / den
                t = np.where((np.abs(den) > 1e-9) & (u >= 0) & (u <= 1) & (t > 0), t, np.inf).min(axis=1)
                gap = t - r.edge[side][rows]
                dist, who = out[ri][side]
                better = (gap > -0.5) & (gap <= max_dist) & (gap < dist[rows])
                dist[rows[better]] = gap[better]
                who[rows[better]] = si
    return out


def frontage(rds, houses, max_dist, asphalt=None):
    """first_hits of the houses, without those seen across another carriageway (they are not by this road)."""
    out = first_hits(rds, [h["poly"] for h in houses], max_dist)
    asphalt = asphalt or Asphalt(rds)
    for ri, r in enumerate(rds):
        for side in (1, -1):
            dist, who = out[ri][side]
            rows = np.flatnonzero(who >= 0)
            if not len(rows):
                continue
            steps = np.arange(1.0, max_dist, 2.0)
            d = r.edge[side][rows][:, None] + steps[None]
            P = r.xy[rows][:, None] + side * d[..., None] * r.left[rows][:, None]
            inside = steps[None] < dist[rows][:, None]
            k = asphalt.tree.query(P.reshape(-1, 2), k=1)[1].reshape(d.shape)
            on = np.linalg.norm(P - asphalt.p[k], axis=2) < asphalt.hw[k]
            other = (asphalt.road[k] != ri) | (np.abs(asphalt.s[k] - r.s[rows][:, None]) > 40.0)
            hidden = rows[(on & other & inside).any(axis=1)]
            dist[hidden] = np.inf; who[hidden] = -1
    return out
