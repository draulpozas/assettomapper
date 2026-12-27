"""Traffic calming and rumble strips: speed humps, transverse rumble strips and the rumble edge line.

Humps and transverse strips (TRAFFIC_CALMING) come from data/osm/traffic_calming.json (providers/osm.py traffic_calming():
traffic_calming=bump, hump, table, cushion and rumble_strip) and from its add= list. They are relief of the carriageway itself
(1ROAD), like the bumps of surface.py: AC closes if the AI line crosses anything else. surface.displacement adds relief() and
surface.mesh_rows adds rows(). The relief is 0 at the edge of the asphalt, so verges and terrain do not change, and
build_track.surface_kinks, which looks at the theoretical surface, never takes a hump for a step.
One that falls on a junction moves up to SHIFT m along the road, or is left out.

The rumble edge line (EDGE_RUMBLE) is a mesh of its own over the painted line (1RUMBLE_*, KEY=RUMBLE in surfaces.ini), on
roads with a paved shoulder and outside towns. The AI line must not have it under its rays (ai_cover).

Config (optional):
  TRAFFIC_CALMING = dict(humps=True, strips=True, signs=True, height=1.0, add=[dict(at=(x, y), kind="hump")], remove=[(x, y)])
  EDGE_RUMBLE = dict(roads="auto", min_shoulder=0.6)          # roads: "auto" = the primary ones, or names: "N-1, N-2"
  None turns either of them off.
No mapcfg at import: surface.py imports this module and the app imports surface.py.
"""
from __future__ import annotations

import json

import numpy as np

# height h (m) at the top, flat length at the top and length of each ramp (m)
KINDS = {
    "hump": dict(h=0.06, top=0.0, ramp=2.0),
    "bump": dict(h=0.05, top=0.0, ramp=0.45),
    "table": dict(h=0.10, top=4.0, ramp=2.5),
    "cushion": dict(h=0.065, top=2.0, ramp=0.75),
    "rumble_strip": dict(h=0.010, top=0.40, ramp=0.05),        # each of its bands
}
STRIP = "rumble_strip"
BANDS, BAND_PITCH = 5, 1.5          # bands of a transverse strip and m from one to the next
TAPER = 0.35                        # m at each side where the relief goes down to the edge (a column of surface.columns)
CUSHION_HALF = 0.8                  # m: half-width of the flat top of a cushion, centred on each lane
ROW_STEP = 0.25                     # m between the mesh rows of a ramp
ROW_MIN = 0.02                      # m: no row closer than this to another one

NEAR = 6.0                          # m from the centreline: farther, it is on a street that is not in the map
SAME = 6.0                          # m: two this close are the same one (one node per lane)
NODE_CLEAR = 12.0                   # m between its end and a junction
SHIFT = 25                          # m it can move along the road to leave a junction
REMOVE_NEAR = 15.0                  # m around a point of remove=

ADVANCE, ADVANCE_MIN = 50.0, 20.0   # m from the sign to the hump
SERIES = 150.0                      # m: a hump this close after another one has no sign of its own

STRIP_W = 0.25                      # m: width of the rumble edge line (ribs)
LINE_W = 0.15                       # m: its painted line
RIB, RIB_PITCH = 0.05, 0.25         # m along the road
LIFT = 0.008                        # m over the asphalt
RUN_MIN = 20.0                      # m: shorter pieces are left out
JUNCTION_GAP = 10.0                 # m without it beside a junction
AI_CLEAR = 0.05                     # m from the strip to a ray of the AI line
AI_RAY = 0.95                       # m from the centre of the lane that must be free of it (layouts.RAY_OFF + RAY_MARGIN)


# ------------------------------------------------------------------------------ options
def options():
    """TRAFFIC_CALMING with its defaults, or None if it is off."""
    import mapcfg as M
    v = getattr(M.C, "TRAFFIC_CALMING", {})
    if v is None or v is False:
        return None
    out = {**dict(humps=True, strips=True, signs=True, height=1.0, add=[], remove=[]), **(v if isinstance(v, dict) else {})}
    if isinstance(out["height"], bool) or not isinstance(out["height"], (int, float)) or not 0 < out["height"] <= 2:
        raise SystemExit(f"TRAFFIC_CALMING: height={out['height']!r}: a number over 0 and up to 2")
    for a in out["add"] or []:
        if a.get("kind", "hump") not in KINDS:
            raise SystemExit(f"TRAFFIC_CALMING: kind={a.get('kind')!r}: one of {', '.join(KINDS)}")
    return out


def edge_options():
    """EDGE_RUMBLE with its defaults (roads: "auto" or a list of names), or None if it is off."""
    import mapcfg as M
    v = getattr(M.C, "EDGE_RUMBLE", {})
    if v is None or v is False:
        return None
    out = {**dict(roads="auto", min_shoulder=0.6), **(v if isinstance(v, dict) else {})}
    if isinstance(out["roads"], str) and out["roads"] != "auto":
        out["roads"] = [r.strip() for r in out["roads"].split(",") if r.strip()]
    return out


# ------------------------------------------------------------------------------ relief
def _length(kind):
    """Half of the length (m) of one of them."""
    k = KINDS[kind]
    half = k["top"] / 2 + k["ramp"]
    return half + (BANDS - 1) * BAND_PITCH / 2 if kind == STRIP else half


def _centres(c):
    """Positions of its pieces along the road: the bands of a strip, or itself."""
    return c["s"] + (np.arange(BANDS) - (BANDS - 1) / 2) * BAND_PITCH if c["kind"] == STRIP else np.array([c["s"]])


def _profile(kind, d):
    """Height (0 to 1) at d m from the centre along the road: flat top and ramps without edges."""
    k = KINDS[kind]
    x = np.clip((k["top"] / 2 + k["ramp"] - np.abs(d)) / k["ramp"], 0, 1)
    return x * x * (3 - 2 * x)


def _across(kind, hw, o):
    """Height (0 to 1) at the lateral position o."""
    f = np.clip((hw - np.abs(o)) / TAPER, 0, 1)
    if kind == "cushion":
        f = f * np.clip((CUSHION_HALF + TAPER - np.abs(np.abs(o) - hw / 2)) / TAPER, 0, 1)
    return f


def relief(st, s, offs):
    """Matrix (len(s), len(offs)) of the heights (m) that the humps and strips of the road add to its surface."""
    s, offs = np.asarray(s, float), np.asarray(offs, float)
    h = np.zeros((len(s), len(offs)))
    for c in getattr(st, "calm", ()):
        near = np.abs(s - c["s"]) < _length(c["kind"])
        if near.any():
            along = _profile(c["kind"], s[near, None] - _centres(c)[None, :]).max(1)
            h[near] += c["h"] * along[:, None] * _across(c["kind"], st.hw, offs)[None, :]
    return h


def rows(st):
    """Positions (m along the road) where the mesh needs a row: the ends of each ramp and, on the long ones, between them."""
    out = []
    for c in getattr(st, "calm", ()):
        k = KINDS[c["kind"]]
        n = max(1, int(round(k["ramp"] / ROW_STEP)))
        if k["ramp"] < ROW_STEP:
            r = np.array([0.0, k["ramp"]])
        else:
            r = np.linspace(0, k["ramp"], max(n, 3) + 1)
        r = k["top"] / 2 + r
        for m in _centres(c):
            out += [m - r, m + r]
    return np.unique(np.concatenate(out).round(6)) if out else np.zeros(0)


# ------------------------------------------------------------------------------ where they are
def _download():
    import mapcfg as M
    if M.OSM_CALMING.exists() or getattr(M.C, "SYNTH_ROADS", None):
        return
    try:
        from providers import osm
        osm.traffic_calming()
    except SystemExit as e:
        print(f"WARNING: {M.OSM_CALMING.name} NOT downloaded, only the humps of the config: {e}")


def load():
    """[(x, y, kind)] of OSM in local coordinates."""
    import mapcfg as M
    if not M.OSM_CALMING.exists():
        return []
    T, W, out = M.to_utm(), M.WIN, []
    for e in json.loads(M.OSM_CALMING.read_text(encoding="utf-8")).get("elements", []):
        kind = next((k for k in str((e.get("tags") or {}).get("traffic_calming", "")).split(";") if k.strip() in KINDS), "").strip()
        if not kind:
            continue
        if e["type"] == "node":
            x, y = T.transform(e["lon"], e["lat"])
        elif len(e.get("geometry") or ()) >= 2:             # a raised stretch of street: its middle
            g = np.array([T.transform(p["lon"], p["lat"]) for p in e["geometry"]])
            d = np.r_[0, np.cumsum(np.hypot(*np.diff(g, axis=0).T))]
            x, y = (np.interp(d[-1] / 2, d, g[:, i]) for i in (0, 1))
        else:
            continue
        out.append((x - W["x0"], y - W["y0"], kind))
    return out


def _free(st):
    """Rows of the road with nothing but its own asphalt on both sides."""
    ok = np.array(st.keep, bool)
    for name in ("verge_skip", "verge_sunk"):
        for m in getattr(st, name, {}).values():
            ok &= ~m
    for sp in getattr(st, "splits", {}).values():
        ok &= ~sp["rows"]
    return ok


def place(strokes, items, node_pts, height=1.0):
    """Sets st.calm = [dict(s, kind, h)] of each road from items = [(x, y, kind)]; node_pts: the junctions (n, 2).
    Returns {what happened: how many}."""
    count = dict(placed=0, off=0, junction=0, same=0)
    for st in strokes:
        st.calm = []
    free = {id(st): _free(st) for st in strokes}
    node_pts = np.asarray(node_pts, float).reshape(-1, 2)

    def fits(st, s, half):
        if s - half < 5.0 or s + half > st.s[-1] - 5.0:
            return False
        a, b = np.searchsorted(st.s, (s - half - 2.0, s + half + 2.0))
        if not free[id(st)][max(a - 1, 0):b + 1].all():
            return False
        p = np.array([np.interp(s, st.s, st.xy[:, 0]), np.interp(s, st.s, st.xy[:, 1])])
        if len(node_pts) and np.hypot(*(node_pts - p).T).min() < half + NODE_CLEAR:
            return False
        return all(abs(s - c["s"]) > half + _length(c["kind"]) + 1.0 for c in st.calm)

    for x, y, kind in items:
        best = min(((*st.tree.query((x, y)), st) for st in strokes if not getattr(st, "ring", False)),
                   key=lambda b: b[0], default=None)
        if best is None or best[0] > NEAR:
            count["off"] += 1
            continue
        _, j, st = best
        s = float(np.clip(st.s[j] + (np.array([x, y]) - st.xy[j]) @ st.t[j], 0, st.s[-1]))
        if any(abs(c["osm_s"] - s) < SAME for c in st.calm):
            count["same"] += 1
            continue
        half = _length(kind)
        at = next((s + d for d in sorted(range(-SHIFT, SHIFT + 1), key=abs) if fits(st, s + d, half)), None)
        if at is None:
            count["junction"] += 1
            continue
        st.calm.append(dict(s=at, osm_s=s, kind=kind, h=KINDS[kind]["h"] * (1.0 if kind == STRIP else height)))
        count["placed"] += 1
    for st in strokes:
        st.calm.sort(key=lambda c: c["s"])
    return count


def prepare(strokes, nodes, log, download=True):
    """st.calm of every road of the map. nodes: {id: (x, y)}. download=False: only with the file that is already there."""
    import mapcfg as M
    for st in strokes:
        st.calm = []
    cfg = options()
    if cfg is None or not (cfg["humps"] or cfg["strips"]):
        return
    if download:
        _download()
    o = np.array([M.WIN["x0"], M.WIN["y0"]], float)
    items = load()
    for r in cfg["remove"] or []:
        items = [i for i in items if np.hypot(*(np.array(i[:2]) + o - r)) > REMOVE_NEAR]
    items = [(*(np.array(a["at"], float) - o), a.get("kind", "hump")) for a in cfg["add"] or []] + items      # the config first
    items = [i for i in items if cfg["strips" if i[2] == STRIP else "humps"]]
    used = {n for st in strokes for n in st.ends if isinstance(n, int)}
    n = place(strokes, items, [nodes[i] for i in used if i in nodes], float(cfg["height"]))
    kinds = [c["kind"] for st in strokes for c in st.calm]
    log(f"traffic calming: {n['placed']} of {len(items)}"
        + (" (" + ", ".join(f"{k} {kinds.count(k)}" for k in KINDS if k in kinds) + ")" if kinds else "")
        + "".join(f", {n[k]} {why}" for k, why in (("off", "not on a road of the map"), ("junction", "on a junction"),
                                                  ("same", "repeated")) if n[k]))


# ------------------------------------------------------------------------------ paint and signs
def paint(st, grids, rect_world, cells):
    """Pieces (Q, UV) of paint over the humps and strips: teeth up each ramp in the lane that climbs it, bars on the short ones."""
    out = []
    lo, hi = 0.16, st.hw - TAPER                                # from the centre line to where the relief goes down
    for c in getattr(st, "calm", ()):
        k = KINDS[c["kind"]]
        half = k["top"] / 2 + k["ramp"]
        spots = []                                              # (start, length, cell, direction)
        if k["ramp"] >= 0.7:
            spots = [(c["s"] - half, k["ramp"], "teeth", 1), (c["s"] + k["top"] / 2, k["ramp"], "teeth", -1)]
        else:
            spots = [(m - half, 2 * half, "bar" if c["kind"] == STRIP else "bars", dr) for m in _centres(c) for dr in (1, -1)]
        a, b = (max(lo, st.hw / 2 - CUSHION_HALF - TAPER), min(hi, st.hw / 2 + CUSHION_HALF + TAPER)) if c["kind"] == "cushion" else (lo, hi)
        for s0, ln, cell, dr in spots:
            for g in grids:
                if g[0][0] <= s0 and s0 + ln <= g[0][-1]:
                    r = rect_world(g, s0, ln, -b if dr == 1 else a, b - a, cells[cell], dr)
                    if r is not None:
                        out.append(r)
                    break
    return out


def signs(rds, log=print):
    """Signs (kind "tri", key "hump") of the roads of signs.place, on the right, before the first hump of each series."""
    cfg = options()
    if cfg is None or not cfg["signs"]:
        return []
    out, lost = [], 0
    for rd in rds:
        parts = getattr(rd, "parts", None) or [rd]
        first = getattr(rd, "i0", [0])
        at = sorted(float(rd.s[i]) + c["s"] for st, i in zip(parts, first) for c in getattr(st, "calm", ()) if c["kind"] != STRIP)
        for dr in (1, -1):
            last = None
            for s in at[::dr]:
                series = last is not None and abs(s - last) < SERIES
                last = s
                if series:
                    continue
                for adv in np.arange(ADVANCE, ADVANCE_MIN - 1, -5.0):
                    q = s - dr * adv
                    i = int(np.clip(np.searchsorted(rd.s, q), 0, len(rd.s) - 1))
                    if 0 <= q <= rd.s[-1] and rd.keep[i]:
                        out.append(dict(kind="tri", key="hump", st=rd, i=i, dir=dr))
                        break
                else:
                    lost += 1
    if out or lost:
        log(f"humps: {len(out)} signs" + (f", {lost} without room for one" if lost else ""))
    return out


# ------------------------------------------------------------------------------ rumble edge line
def edge_offset(st, sec):
    """Lateral position of the painted edge line in the units of the columns of the mesh (those of st.hw). sec: section of its class."""
    return sec["edge_line"] * st.hw / sec["hw"]


def edge_rows(st, side, sec, town, cfg, painted):
    """Rows of the road with a rumble line on that side. town: name of the town per row; painted: rows with their edge line."""
    if getattr(st, "ring", False) or not (st.cls == "primary" if cfg["roads"] == "auto" else st.ref in cfg["roads"]):
        return np.zeros(len(st.s), bool)
    line = np.asarray(st.hwv) * sec["edge_line"] / sec["hw"]
    shoulder = np.asarray(st.hwv) - line
    ok = (shoulder >= (float(cfg["min_shoulder"]) if cfg["roads"] == "auto" else STRIP_W / 2)) & np.asarray(painted, bool)
    ok &= line - STRIP_W / 2 > np.asarray(st.hwv) / 2 + AI_RAY         # out of the way of the AI line
    ok &= (np.asarray(town) == "") & (np.asarray(st.free) != 2)
    clear = np.array(st.keep, bool) & ~st.verge_skip[side] & ~st.verge_sunk[side]
    for sp in getattr(st, "splits", {}).values():
        clear &= ~sp["rows"]
    if not clear.all():                                                # and JUNCTION_GAP m on each side of what is not clear
        bad = st.s[~clear]
        k = np.clip(np.searchsorted(bad, st.s), 1, len(bad) - 1) if len(bad) > 1 else np.zeros(len(st.s), int)
        ok &= np.minimum(np.abs(st.s - bad[k]), np.abs(st.s - bad[np.maximum(k - 1, 0)])) > JUNCTION_GAP
    return ok


def edge_meshes(st, grids, side, ok, sec):
    """[(pos, uv, tris)] of the rumble line of one side on the grids of the road (build_track.road_grid), where ok (rows of st)."""
    from meshutil import orient_up, strip_tris
    out = []
    o = side * edge_offset(st, sec)
    for sf, offs, P, _fade in grids:
        on = np.interp(sf, st.s, ok.astype(float)) > 0.999
        idx = np.flatnonzero(on)
        if not len(idx):
            continue
        for r in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
            if sf[r[-1]] - sf[r[0]] < RUN_MIN:
                continue
            for a in range(0, len(r) - 1, 150):                # pieces that share their boundary row
                rr = r[a:a + 151]
                w = STRIP_W / 2 / float(np.interp(sf[rr], st.s, st.q).mean())
                cols = np.r_[o - w, offs[(offs > o - w + 0.01) & (offs < o + w - 0.01)], o + w]
                j = np.clip(np.searchsorted(offs, cols) - 1, 0, len(offs) - 2)
                f = ((cols - offs[j]) / (offs[j + 1] - offs[j]))[None, :, None]
                Q = P[rr][:, j] * (1 - f) + P[rr][:, j + 1] * f
                Q[..., 1] += LIFT
                UV = np.zeros(Q.shape[:2] + (2,))
                UV[..., 0] = ((cols - (o - w)) / (2 * w))[None, :]
                UV[..., 1] = sf[rr][:, None]                   # 1 m of road per repeat of the texture
                pos = Q.reshape(-1, 3)
                out.append((pos, UV.reshape(-1, 2), orient_up(pos, strip_tris(len(rr), len(cols)))))
    return out


def edge_texture(rng):
    """RGBA 512 (along, 1 m) x 128 (across, STRIP_W): white line with ribs that stand out on both sides of it."""
    from scipy.ndimage import gaussian_filter
    h, w = 512, 128
    u = np.abs((np.arange(w) + 0.5) / w - 0.5) * STRIP_W
    v = ((np.arange(h) + 0.5) / h) % RIB_PITCH
    rib = (v < RIB)[:, None] & (u < STRIP_W / 2 - 0.004)[None, :]
    line = np.broadcast_to((u < LINE_W / 2)[None, :], (h, w))
    wear = np.clip(0.85 + 0.25 * gaussian_filter(rng.standard_normal((h, w)), 5, mode="wrap") * 5, 0.6, 1)
    g = 0.80 * wear
    g = np.where(rib, np.minimum(g * 1.12, 1), g)
    g = np.where(((v >= RIB) & (v < RIB + 0.02))[:, None], 0.6 * g, g)       # the shadow of each rib
    return np.dstack([g, g, g, (rib | line).astype(float)])


def ai_cover(road_tri, rumble_tri, blocked=None):
    """layouts.RoadCover of the asphalt where a point with the rumble line over it, or AI_CLEAR m from it, is not road."""
    import layouts as lay

    class Cover(lay.RoadCover):
        over = lay.RoadCover(rumble_tri)

        def height(self, p, zref):
            z = super().height(p, zref)
            if np.isnan(z):
                return z
            for d in ((0, 0), (AI_CLEAR, 0), (-AI_CLEAR, 0), (0, AI_CLEAR), (0, -AI_CLEAR)):
                zr = self.over.height(np.asarray(p, float) + d, z)
                if abs(zr - z) < 0.5:                          # (nan: nothing over it)
                    return np.nan
            return z

    return Cover(road_tri, blocked)
