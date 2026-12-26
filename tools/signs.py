"""Vertical signage: curve danger, junction, STOP / give way, town entry and
kilometre posts. Atlas drawn with PIL; placement from build_track's solved strokes.

Traffic drives on the right: direction +s has its signs on its right (-left) facing -t.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pyproj import Transformer
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

import countries
import mapcfg as _M
import ramps
import roundabouts
import sign_art as art
import sign_text

ROOT = Path(__file__).resolve().parents[1]
OSM = _M.OSM
ADVANCE = {"primary": 150.0, "secondary": 100.0, "tertiary": 80.0}   # m: minimum advance distance by road class

# dangerous curves: legal speed profile (see curve_signs())
VMAX = 90.0                 # km/h: legal maximum on a conventional road, the same in every country (config: SIGN_VMAX)
VMAX_TOWN = 50.0            # km/h: in a through-town stretch (a town's residential polygons)
CURVE_RMAX = 250.0          # m: stretch with a radius below this = curve (if it turns at least CURVE_DEFL)
CURVE_DEFL = 20.0           # minimum turn of a curve in degrees
CURVE_SMOOTH = 4.5          # samples (2 m) of extra curvature smoothing (≈ 10 m with build_track's)
MU = 0.20                   # friction + superelevation: v_curve = √(g·R·μ) ≈ 5·√R km/h (30 m → 28; 100 m → 50)
ACC, DEC, T_REACT = 0.8, 2.5, 2.0    # m/s² leaving a curve, m/s² braking, s of reaction
DV_SIGN = 20.0              # km/h: arrival − curve from which a curve sign goes
DV_HIDDEN = 10.0            # km/h: the same if the curve cannot be seen from where braking must start
HIDDEN_EXTRA = 50.0         # m: extra advance distance for a hidden curve (crest, hillside)
DV_SERIES = 15.0            # km/h: a curve counts in a series if it is this much slower than the arrival at the stretch
SERIES_GAP = 500.0          # m between curves of a series
SERIES_MIN = 3              # minimum curves of a series
DV_SERIES_SINGLE = 10.0     # km/h: inside a series, P-13 only if the curve is this much slower than the median
SERIES_REPEAT = 5000.0      # m: the series sign is repeated (with what remains) on very long ones
ADVISE_MAX = 60.0           # km/h: advisory speed (S-7) under the curve sign if the curve is slower
CURVE_ADV_MIN = 60.0        # m: minimum advance distance of a curve sign (40 in towns); otherwise the braking distance


# ------------------------------------------------------------------------------ country of each point
_ZONES = None


def _option(name, default):
    """A country with signs given by an option of the config (SIGN_STYLE, SIGN_STYLE_DEFAULT)."""
    c = getattr(_M.C, name, None)
    countries.check()
    if not c:
        return default
    if c not in countries.with_signs():
        raise SystemExit(f"{name} = {c!r}: not a country with signs (known: {', '.join(countries.with_signs())})")
    return c


def style_at(xy):
    """Country whose signs each point (local) has. The config's SIGN_STYLE fixes it for the whole map; "auto" (default) uses
    the country of the point in the OSM boundaries (border_map.Areas: the level 4 region, "ES-MD" -> es, or the national
    boundary where the country has no regions); a country without a folder in countries/ has the signs of the preset
    (countries.signs). Where it is not known, SIGN_STYLE_DEFAULT if the config sets it; if not, that of the first point with
    a country, or else of the first one of the boundaries, or the preset."""
    global _ZONES
    xy = np.atleast_2d(np.asarray(xy, float))
    if getattr(_M.C, "SIGN_STYLE", "auto") != "auto":
        return np.full(len(xy), _option("SIGN_STYLE", None), object)
    if _ZONES is None:
        countries.check()
        areas, present = None, []                       # present: countries in the boundaries of the map
        if (_M.DATA / "osm" / "boundaries.json").exists():
            import border_map
            areas = border_map.areas()
            codes = [c for c, lvl, _ in areas.regions if lvl == 4] + [c for c, _ in areas.nations]
            present = [c[:2].lower() for c in codes]
        _ZONES = (areas, present)
        if not present:
            print(f'sign style: no country boundary found, using {_option("SIGN_STYLE_DEFAULT", "the generic signs")}')
    areas, present = _ZONES
    out = np.full(len(xy), None, object)
    if present:
        for i, c in enumerate(areas.countries(xy)):
            if c:
                out[i] = c.lower()
    known = [v for v in out if v is not None] + present + [countries.PRESET]
    out[out == None] = _option("SIGN_STYLE_DEFAULT", known[0])          # noqa: E711
    return out


def legal_speed(country):
    """Legal maximum on a conventional road (km/h): that of the config's SIGN_VMAX for the country or, if it is not there, for
    the one it inherits its signs from; otherwise, VMAX."""
    own = getattr(_M.C, "SIGN_VMAX", None) or {}
    return next((own[c] for c in countries.lineage(country) if c in own), VMAX)


def draw_atlas(keys):
    """Sign atlas (sign_art.py) with the pieces of each country asked for by the keys."""
    return art.draw_atlas(set(keys), getattr(_M.C, "SIGN_ATLAS_MAXH", None))


# ------------------------------------------------------------------------------ placement
def towns():
    """(name, x, y) of the towns and hamlets and landuse=residential polygons (for the start of the town)."""
    tr = _M.to_utm()
    net = _M.network()
    win = net["window"]
    places, res = [], []
    for e in json.loads(OSM.read_text(encoding="utf-8"))["elements"]:
        tg = e.get("tags", {})
        if e["type"] == "node" and tg.get("place") in ("village", "town", "hamlet") and "name" in tg:
            x, y = tr.transform(e["lon"], e["lat"])
            places.append((tg["name"], x - win["x0"], y - win["y0"]))
        elif tg.get("landuse") == "residential" and "geometry" in e:
            x, y = tr.transform([g["lon"] for g in e["geometry"]], [g["lat"] for g in e["geometry"]])
            res.append(np.column_stack([np.array(x) - win["x0"], np.array(y) - win["y0"]]))
    return places, res


TOWN_GAP = 500.0     # m: gap between residential polygons of the same town that does not break the through-town stretch
TOWN_MIN = 100.0     # m: through-town stretch shorter than this, no signs (a polygon the road only brushes)


def _runs(lab):
    cut = np.flatnonzero(lab[1:] != lab[:-1]) + 1
    return [(int(r[0]), int(r[-1])) for r in np.split(np.arange(len(lab)), cut)]


def _town_labels(lab, s, gap=None, min_len=None):
    """Name of the town per sample of a road, cleaned (in place): gaps of less than gap m between urban areas
    are filled; in a continuous urban stretch with several names, if one appears again (polygons of two
    neighbouring towns interleaved) the whole stretch takes the name that covers most; if not (A then B), the pieces
    shorter than min_len m go to the neighbour."""
    gap = TOWN_GAP if gap is None else gap
    min_len = TOWN_MIN if min_len is None else min_len
    rs = _runs(lab)
    for k in range(1, len(rs) - 1):                       # short gaps: the name before (shared out later)
        a, b = rs[k]
        if lab[a] == "" and lab[rs[k - 1][0]] and lab[rs[k + 1][0]] and s[b + 1] - s[a - 1] < gap:
            lab[a:b + 1] = lab[rs[k - 1][0]] if lab[rs[k - 1][0]] == lab[rs[k + 1][0]] else "*"
    urb = lab != ""
    for a, b in _runs(urb):
        if not urb[a]:
            continue
        seg = lab[a:b + 1]
        for j in range(1, len(seg)):                      # gaps between different names: to the one before
            if seg[j] == "*":
                seg[j] = seg[j - 1]
        blocks = [[seg[x], x, y] for x, y in _runs(seg)]
        names = [n for n, _, _ in blocks]
        if len(set(names)) < len(names):                  # a name comes back: the one that covers most
            tot = {}
            for n, x, y in blocks:
                tot[n] = tot.get(n, 0) + s[a + y] - s[a + x]
            seg[:] = max(tot, key=tot.get)
        else:
            while len(blocks) > 1:
                ln = [s[a + y] - s[a + x] for _, x, y in blocks]
                k = int(np.argmin(ln))
                if ln[k] >= min_len:
                    break
                nb = k - 1 if k == len(blocks) - 1 or (k > 0 and ln[k - 1] > ln[k + 1]) else k + 1
                seg[blocks[k][1]:blocks[k][2] + 1] = blocks[nb][0]
                blocks = [[seg[x], x, y] for x, y in _runs(seg)]
        lab[a:b + 1] = seg
    return lab


def _town_rows(strokes):
    """{id(stroke): town name per sample ("" outside)}: residential polygons with the nearest place
    (< 900 m), cleaned with _town_labels."""
    from matplotlib.path import Path as MPath
    places, res = towns()
    named = []
    for poly in res:
        if not places:
            break
        c = poly.mean(0)
        dn = [np.hypot(x - c[0], y - c[1]) for _, x, y in places]
        k = int(np.argmin(dn))
        if dn[k] <= 900:
            named.append((places[k][0], MPath(poly), poly.min(0), poly.max(0)))
    out = {}
    for st in strokes:
        lo, hi = st.xy.min(0), st.xy.max(0)
        town = np.full(len(st.xy), "", object)
        for name, path, pmin, pmax in named:
            if (pmax < lo).any() or (pmin > hi).any():
                continue
            inside = path.contains_points(st.xy) & (town == "")
            town[inside] = name
        out[id(st)] = _town_labels(town, st.s)
    return out


# ------------------------------------------------------------------------------ dangerous curves
def curves(st):
    """Curves of a road: list of dict(a, b, R, turn, ring) (start and end samples in +s, minimum radius in m, +1
    left / -1 right in +s, ring = through a roundabout). A curve is a continuous stretch with R < CURVE_RMAX that turns
    at least CURVE_DEFL degrees (curvature smoothed ~10 m: an angular OSM vertex is not a curve); those turning the
    same way within 20 m are a single one."""
    k = gaussian_filter1d(st.k, CURVE_SMOOTH)
    m = (np.abs(k) > 1.0 / CURVE_RMAX) & st.keep
    lab = np.where(m, np.sign(k), 0)
    out = []
    for a, b in _runs(lab):
        if lab[a] == 0:
            continue
        ds = np.gradient(st.s)[a:b + 1]
        defl = abs(float((k[a:b + 1] * ds).sum()))
        c = dict(a=a, b=b, R=1.0 / float(np.abs(k[a:b + 1]).max()), turn=int(lab[a]), defl=defl)
        if out and out[-1]["turn"] == c["turn"] and st.s[a] - st.s[out[-1]["b"]] < 20.0:
            o = out[-1]
            o.update(b=b, R=min(o["R"], c["R"]), defl=o["defl"] + defl)
        else:
            out.append(c)
    out = [c for c in out if np.degrees(c["defl"]) >= CURVE_DEFL]
    for c in out:
        c["ring"] = roundabouts.near_ring(st, c["a"], 10) or roundabouts.near_ring(st, c["b"], 10)
    return out


def v_curve(R):
    """km/h at which a curve of radius R is taken with friction + superelevation MU."""
    return 3.6 * np.sqrt(9.81 * R * MU)


def brake_dist(va, vc):
    """m to go from va to vc km/h: reaction T_REACT plus braking at DEC."""
    va, vc = va / 3.6, vc / 3.6
    return va * T_REACT + max(0.0, va * va - vc * vc) / (2 * DEC)


def _hidden(st, tz, je, dr, d):
    """Is the start of the curve (je) not visible from d m before, at 1.1 m above the lane (crest,
    hillside)? The object, at 0.5 m above the lane."""
    if tz is None:
        return False
    i0 = int(np.clip(np.searchsorted(st.s, st.s[je] - dr * d), 0, len(st.xy) - 1))
    if abs(st.s[je] - st.s[i0]) < 30:
        return False
    o = -dr * st.hw / 2
    p0 = st.xy[i0] + o * st.left[i0]; p1 = st.xy[je] + o * st.left[je]
    z0 = float(st.lat_z(np.array([i0]), o)[0]) + 1.1; z1 = float(st.lat_z(np.array([je]), o)[0]) + 0.5
    t = np.linspace(0.05, 0.95, 19)
    P = p0[None] * (1 - t[:, None]) + p1[None] * t[:, None]
    ter = tz(P[:, 0], P[:, 1])
    return bool((np.nan_to_num(ter, nan=-1e9) > z0 * (1 - t) + z1 * t + 0.2).any())


def curve_signs(st, strokes, find_main, town, tz, stats):
    """Curve signs of a road, per direction. Legal speed profile: arrival speed at a curve =
    the one reached accelerating at ACC from the previous curve (or from the end of the road: 30 km/h if it arrives at a
    junction as the secondary road), capped at the legal maximum (legal_speed, VMAX_TOWN in towns); curve speed
    = v_curve(R). Series (curves_r / curves_l, P-14): from SERIES_MIN or more consecutive curves less than
    SERIES_GAP m apart, all at least DV_SERIES slower than the arrival at the stretch (not at each one) and some DV_SIGN;
    the sign goes before the first, on the side of the first, with a panel giving the length of the stretch (len:1,5 km),
    and is repeated every SERIES_REPEAT m. Single curve (P-13) where arrival − curve >= DV_SIGN (DV_HIDDEN if it cannot
    be seen from where braking must start; a hidden curve gets its sign HIDDEN_EXTRA m earlier); inside a series, with
    the arrival from the previous curve and only if it is also DV_SERIES_SINGLE slower than the median of the group (a
    series of hairpins does not get a P-13 on each one). With advisory speed (adv:N, S-7) if the curve is ADVISE_MAX or
    less. Advance distance: brake_dist, with CURVE_ADV_MIN as minimum (40 m in towns; formerly the class's ADVANCE,
    150 m on a primary, and they ended up far away) and 250 as maximum."""
    cs = curves(st)
    if not cs:
        return []
    n = len(st.xy)
    country = style_at(st.xy[(cs[0]["a"] + cs[0]["b"]) // 2])[0]
    vmax_road = legal_speed(country)
    out = []

    def vmax(i):
        return VMAX_TOWN if town[i] else vmax_road

    for dr in (1, -1):
        seq = cs if dr == 1 else cs[::-1]
        ent = [c["a"] if dr == 1 else c["b"] for c in seq]
        ext = [c["b"] if dr == 1 else c["a"] for c in seq]
        # start: end of the road one arrives by
        e0 = 0 if dr == 1 else n - 1
        end = st.ends[0 if dr == 1 else 1]
        v0 = 30.0 if isinstance(end, int) and find_main(piece(st, e0)[0], strokes, st.xy[e0]) is not None else vmax(e0)
        prev_s, prev_v = st.s[e0], v0
        va, vc = [], []
        for c, je, jx in zip(seq, ent, ext):
            L = abs(st.s[je] - prev_s)
            v_a = min(vmax(je), 3.6 * np.sqrt((prev_v / 3.6) ** 2 + 2 * ACC * L))
            v_c = 30.0 if c["ring"] else min(vmax(je), float(v_curve(c["R"])))
            va.append(v_a); vc.append(v_c)
            prev_s, prev_v = st.s[jx], v_c

        def put(k, key, v_from, sub=(), extra=0.0):
            je = ent[k]
            d = brake_dist(v_from, vc[k]) + extra
            d = float(np.clip(d, 40.0 if town[je] else CURVE_ADV_MIN, 250.0 + extra))
            i = int(np.clip(np.searchsorted(st.s, st.s[je] - dr * d), 0, n - 1))
            if abs(st.s[je] - st.s[i]) < 30:
                return
            i = int(np.clip(i, 3, n - 4))
            if not st.keep[i]:
                return
            out.append(dict(kind="tri", key=key, st=st, i=i, dir=dr, sub=list(sub)))

        def single(k, v_from, v_typ=None):
            if seq[k]["ring"]:
                return
            if v_typ is not None and vc[k] > v_typ - DV_SERIES_SINGLE:
                return                                    # in a series, only those slower than the rest
            dv = v_from - vc[k]
            hid = DV_HIDDEN <= dv and _hidden(st, tz, ent[k], dr, brake_dist(v_from, vc[k]))
            if dv < DV_SIGN and not hid:
                return
            left = seq[k]["turn"] * dr > 0
            sub = [f"adv:{sign_text.speed_text(max(20, vc[k]), country)}"] if vc[k] <= ADVISE_MAX and vc[k] < vmax(ent[k]) - 10 else []
            put(k, "curve_l" if left else "curve_r", v_from, sub, HIDDEN_EXTRA if hid else 0.0)
            stats["curve"] += 1; stats["advise"] += bool(sub); stats["hidden"] += bool(hid)

        k = 0
        while k < len(seq):
            if seq[k]["ring"]:
                k += 1; continue
            arr = va[k]
            j = k + 1
            if arr - vc[k] >= DV_SERIES:
                while (j < len(seq) and not seq[j]["ring"] and abs(st.s[ent[j]] - st.s[ext[j - 1]]) < SERIES_GAP
                       and vc[j] <= arr - DV_SERIES):
                    j += 1
            mem = list(range(k, j))
            if len(mem) >= SERIES_MIN and max(arr - vc[m] for m in mem) >= DV_SIGN:
                s_end = st.s[ext[j - 1]]
                v_typ = float(np.median([vc[m] for m in mem]))
                rep, first = st.s[ent[k]], True
                for m in mem:
                    if first or abs(st.s[ent[m]] - rep) >= SERIES_REPEAT:
                        left = seq[m]["turn"] * dr > 0
                        put(m, "curves_l" if left else "curves_r", arr if first else va[m],
                            [f"len:{sign_text.length_text(abs(s_end - st.s[ent[m]]), country)}"])
                        stats["series"] += 1
                        rep, first = st.s[ent[m]], False
                    else:
                        single(m, va[m], v_typ)   # inside: arrival from the previous one and slower than the group
                k = j
            else:
                single(k, va[k])
                k += 1
    return out


class Road:
    """Strokes of the route (ROUTE['exact']) that go on from one another, as one road: network.py cuts the route on a straight,
    away from the junction where its name changes, and a driver sees no end there. It has what the placement of signs reads of a
    stroke; piece() says which stroke a sample is in."""

    def __init__(self, parts):
        self.parts = parts
        self.i0 = np.cumsum([0] + [len(st.xy) - 1 for st in parts[:-1]])     # the sample of a cut is in both strokes
        self.xy = self.join([st.xy for st in parts])
        s0 = np.cumsum([0.0] + [float(st.s[-1]) for st in parts[:-1]])
        self.s = self.join([st.s + a for st, a in zip(parts, s0)])
        for name in ("keep", "k", "left", "hwv"):
            if all(hasattr(st, name) for st in parts):
                setattr(self, name, self.join([getattr(st, name) for st in parts]))
        self.ends = [parts[0].ends[0], parts[-1].ends[1]]
        self.ref, self.cls, self.ring = parts[0].ref, parts[0].cls, False
        self.hw = getattr(parts[0], "hw", 3.0)
        self.tree = cKDTree(self.xy)

    @staticmethod
    def join(arrays):
        return np.concatenate([arrays[0]] + [a[1:] for a in arrays[1:]])

    def piece(self, i):
        n = int(np.searchsorted(self.i0, i, "right")) - 1
        return self.parts[n], int(i - self.i0[n])

    def lat_z(self, i, o):
        return np.concatenate([st.lat_z(np.array([j]), o) for st, j in map(self.piece, np.atleast_1d(i))])

    def edge_z(self, i, side):
        st, j = self.piece(i)
        return st.edge_z(j, side)


def piece(st, i):
    """(stroke, sample) of a sample of a stroke or of a Road."""
    return st.piece(i) if isinstance(st, Road) else (st, i)


NAME_CUT = 130.0     # m: network.py changes the name of the route at most this far from the junction where OSM does


def name_along(st, i, dr, L):
    """(ref, class) of the road that leaves a junction from sample i in the direction dr, with L m to the next one. The name of
    the route changes a little after the junction: what counts there is the road it becomes."""
    here, j = piece(st, i)
    if isinstance(st, Road):
        n = st.parts.index(here)
        if dr < 0 and j == 0 and n:                        # the sample of a cut, backwards
            n -= 1; here = st.parts[n]; j = len(here.xy) - 1
        cut = here.s[-1] - here.s[j] if dr > 0 else here.s[j]
        if cut < min(L - 1.0, NAME_CUT) and 0 <= n + dr < len(st.parts):
            here = st.parts[n + dr]
    return here.ref, here.cls


def roads(strokes, rows=None):
    """The strokes, with those of the route that go on from one another as one Road (the same list if there are none). With rows
    ({id(stroke): one value per sample}): (roads, rows of the roads)."""
    route = [st for st in strokes if getattr(st, "route", False)]
    meet, after = {}, {}
    for st in strokes if route else []:
        for n in st.ends:
            meet.setdefault(n, []).append(st)
    for a in route:
        n = a.ends[1]
        b = next((b for b in route if b is not a and b.ends[0] == n), None)
        if isinstance(n, int) and b is not None and len(meet[n]) == 2 and np.hypot(*(a.xy[-1] - b.xy[0])) < 1.0:
            after[id(a)] = b
    if not after:
        return (strokes, rows) if rows is not None else strokes
    follows = {id(b) for b in after.values()}
    out, used = [], set()
    # (what is left after the chains with a start is a closed loop: it starts at its first stroke)
    for st in [st for st in strokes if id(st) not in follows] + [st for st in strokes if id(st) in follows]:
        chain = []
        while st is not None and id(st) not in used:
            used.add(id(st)); chain.append(st); st = after.get(id(st))
        if chain:
            out.append(Road(chain) if len(chain) > 1 else chain[0])
    if rows is None:
        return out
    return out, {id(r): Road.join([rows[id(st)] for st in r.parts]) if isinstance(r, Road) else rows[id(r)] for r in out}


def of_country(out):
    """The fixed signs (countries.FIXED), which are asked for by their kind ("yield", "adv:40"), with the country of their point
    in their key and in those of their panels ("yield:es", "adv:es:40"); without those that the country does not have."""
    def full(k, country):
        kind, _, rest = k.partition(":")
        if kind not in countries.FIXED:
            return k if art.design(k) else None
        return art.key(kind, country, *([rest] if rest else [])) if countries.signs(country)["designs"].get(kind) else None

    land = style_at([x["st"].xy[x["i"]] for x in out]) if out else []
    got = [dict(x, key=full(x["key"], c)) | ({"sub": [f for k in x["sub"] if (f := full(k, c))]} if x.get("sub") else {})
           for x, c in zip(out, land)]
    return [x for x in got if x["key"]]


def place(strokes, find_main, tz=None):
    """List of signs: dict(kind, key, stroke, i, dir[, sub]) with i the sample index, dir = +1 / -1 (direction) and sub
    = keys of the complementary panels under the plate. Every key carries the country of its point (sign_art.key: yield:es,
    adv:fr:40, town:es:Name, km:es:REF:N). tz = terrain (visibility of the curves); place.stats counts the curve signs."""
    from matplotlib.path import Path as MPath
    out = []
    rds = roads(strokes)
    town_of = _town_rows(rds)
    place.town_of = dict(town_of)                           # for direction_signs, by stroke
    road_of = {id(st): (st, 0) for st in strokes}           # stroke -> (its road, its first sample there)
    for rd in rds:
        if isinstance(rd, Road):
            for st, i0 in zip(rd.parts, rd.i0):
                road_of[id(st)] = (rd, int(i0))
                place.town_of[id(st)] = town_of[id(rd)][i0:i0 + len(st.xy)]
    # curves: series (P-14) and single curves (P-13) by legal speed profile (curves())
    stats = dict(curve=0, series=0, advise=0, hidden=0)
    for st in rds:
        out += curve_signs(st, strokes, find_main, town_of[id(st)], tz, stats)
    place.stats = stats
    # large roundabouts the road goes through (roundabouts.py): P-4 before, give way and R-402 at the entry
    for st in strokes:
        out += roundabouts.signs([st], ADVANCE[st.cls])
    # junctions: warning on the main road and STOP / give way on the secondary one
    for st in strokes:
        for kk, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            end_i = 0 if kk == 0 else len(st.xy) - 1
            mm = find_main(st, strokes, st.xy[end_i])
            if mm is None:
                continue
            main = mm[0] if isinstance(mm, tuple) else mm
            if kk in getattr(st, "splits", {}):                # roundabout with its entry apart (ROUNDABOUT_ISLANDS)
                out += ramps.signs(st, kk, ADVANCE[st.cls])
                continue
            # on the secondary road, on arriving at the junction (direction towards the end)
            dr = 1 if kk == 1 else -1
            keep_idx = np.flatnonzero(st.keep)
            if not len(keep_idx):
                continue
            last = keep_idx[-1] if kk == 1 else keep_idx[0]
            i = last - dr * 4
            if 0 <= i < len(st.xy):
                key = "stop" if main.cls == "primary" or st.cls == "tertiary" else "yield"
                out.append(dict(kind="round" if key == "stop" else "tri", key=key, st=st, i=int(i), dir=dr))
            _, j = main.tree.query(st.xy[end_i])
            adv = int(ADVANCE[main.cls] / 2)
            main, i0 = road_of[id(main)]
            j += i0
            for dr2 in (1, -1):
                i2 = j - dr2 * adv
                if 0 <= i2 < len(main.xy) and main.keep[i2]:
                    out.append(dict(kind="tri", key="cross", st=main, i=int(i2), dir=dr2))
    # town entry and exit: where the road enters a built-up area (landuse=residential) with a nearby name; the
    # end-of-town sign (red stripe) at the same place for those leaving, on their right. A town is usually many
    # residential polygons (housing estates, districts) with gaps between them, sometimes interleaved with those of a
    # neighbouring town: per road, _town_labels joins those of each through-town stretch (gaps under TOWN_GAP m) and
    # only gets signs if it lasts more than TOWN_MIN m (formerly, a pair of signs at each edge of each polygon)
    for st in rds:
        town = town_of[id(st)]
        cut = np.flatnonzero(town[1:] != town[:-1]) + 1
        for r in np.split(np.arange(len(town)), cut):
            a_, b_ = int(r[0]), int(r[-1])
            name = town[a_]
            if not name or st.s[b_] - st.s[a_] < TOWN_MIN:
                continue
            for e, entering_dir in ((a_ - 1, 1), (b_, -1)):          # sample before the boundary in +s
                if e < 0 or e >= len(st.xy) - 1:
                    continue                                         # the road starts / ends inside the town
                i = e - 10 if entering_dir == 1 else e + 11          # 20 m before the boundary
                if 0 <= i < len(st.xy) and st.keep[i]:
                    country = style_at(st.xy[i])[0]
                    out.append(dict(kind="town", key=f"town:{country}:{name}", st=st, i=int(i), dir=entering_dir))
                    out.append(dict(kind="town", key=f"townend:{country}:{name}", st=st, i=int(i), dir=-entering_dir))
    # speed camera warnings (speed_cameras.py): S-991 with the limit or the section length, 1 km before, outside towns
    import speed_cameras
    out += speed_cameras.signs(rds, town_of, style_at)
    # P-17 before the places where the carriageway gets narrower (narrow_signs.py)
    import narrow_signs
    out += narrow_signs.signs(rds, town_of)
    out = of_country(out)
    for x in out:
        x["st"], x["i"] = piece(x["st"], x["i"])
    # one kilometre post for each direction, on the right of its driver: those of km_posts() and, facing them, the others
    km = km_posts(strokes)
    return out + km + [dict(x, dir=-x["dir"]) for x in km]


REF_NEAR = 15.0      # m from a road to the OSM way that gives its code
REF_ANGLE = 30.0     # degrees between both
REF_ROUND = 50.0     # m of road on each side of a kilometre post that decide its code (not a road that crosses there)


def _osm_codes():
    """(tree, directions, codes, classes) of points every 5 m or less along the roads of OSM that have a code, or None."""
    if not OSM.exists():
        return None
    tr, W = _M.to_utm(), _M.WIN
    P, T, R, C = [], [], [], []
    for e in json.loads(OSM.read_text(encoding="utf-8"))["elements"]:
        tg = e.get("tags", {})
        code = _M.osm_ref(tg) if e["type"] == "way" and "highway" in tg and "geometry" in e else ""
        if not code:
            continue
        cls = tg["highway"].replace("_link", "")               # as in network.json
        cls = "primary" if cls in ("motorway", "trunk") else cls if cls in ("primary", "secondary") else "tertiary"
        x, y = tr.transform([g["lon"] for g in e["geometry"]], [g["lat"] for g in e["geometry"]])
        p = np.column_stack([np.array(x) - W["x0"], np.array(y) - W["y0"]])
        for a, b in zip(p[:-1], p[1:]):
            L = float(np.hypot(*(b - a)))
            if L > 0:
                f = np.arange(0.0, L, 5.0)[:, None] / L
                P.append(a + f * (b - a)); T.append(np.repeat([(b - a) / L], len(f), axis=0)); R += [code] * len(f); C += [cls] * len(f)
    return (cKDTree(np.vstack(P)), np.vstack(T), np.array(R, object), np.array(C, object)) if P else None


CLS_MIN = 13         # samples (130 m) of a class for it to count as that of the road in a country (the limit of network.py)


def across_borders(st, areas, osm):
    """(codes, classes) of a stroke that crosses a border, which has a single name and class (ROUTE without split_refs joins
    the roads it follows under the first one, with the highest class). codes: {sample: code}, every 10 m or so, in the
    countries where its road has another code. classes: {country: the highest class of the road there}. Both empty if
    it stays in one country, or if its name is not a code of OSM (given in the config)."""
    land = areas.countries(st.xy)
    if len(set(land) - {""}) < 2:
        return {}, {}
    idx = np.arange(0, len(st.xy), max(1, int(round(10.0 / max(float(np.median(np.diff(st.s))), 0.1)))))
    t = np.gradient(st.xy, axis=0)[idx]
    t /= np.linalg.norm(t, axis=1)[:, None] + 1e-9
    tree, along, code, cls = osm
    d, j = tree.query(st.xy[idx], k=min(8, tree.n), distance_upper_bound=REF_NEAR)
    d, j = d.reshape(len(idx), -1), j.reshape(len(idx), -1)
    lab, kind = np.full(len(idx), "", object), np.full(len(idx), "", object)
    for n in range(len(idx)):
        for q in j[n][np.isfinite(d[n])]:                   # the nearest one that goes the same way
            if abs(along[q] @ t[n]) > np.cos(np.radians(REF_ANGLE)):
                lab[n], kind[n] = code[q], cls[q]
                break
    own = land[idx][lab == _M.osm_ref(dict(ref=st.ref))]
    if not len(own):
        return {}, {}
    home = max(sorted(set(own)), key=list(own).count)
    classes = {}
    for w in set(land[idx]) - {""}:
        have = [k for k in kind[land[idx] == w] if k]
        if have:
            long = [k for k in ("primary", "secondary", "tertiary") if have.count(k) >= CLS_MIN]
            classes[w] = long[0] if long else max(sorted(set(have)), key=have.count)
    return {int(i): c for i, c, w in zip(idx, lab, land[idx]) if c and w and w != home}, classes


def km_posts(strokes):
    """Kilometre posts every 1 km, on the right side of the increasing direction (not in the countries without posts), with
    the name of the stroke; where it crosses a border, with the code and the class that the road has on each side."""
    import border_map
    areas, osm = _ZONES[0] if _ZONES else border_map.areas(), None
    if areas is not None and len({c[:2] for c, lvl, _ in areas.regions if lvl == 4} | {c for c, _ in areas.nations}) > 1:
        osm = _osm_codes()
    out = []
    rng = np.random.default_rng(5)
    for st in strokes:
        base = int(rng.integers(2, 40))
        if st.s[-1] < 1000:
            continue
        abroad, classes = across_borders(st, areas, osm) if osm else ({}, {})
        land = areas.countries(st.xy) if abroad or classes else None
        for km in range(1, int(st.s[-1] // 1000) + 1):
            i = int(np.argmin(np.abs(st.s - km * 1000)))
            country = style_at(st.xy[i])[0]
            if st.keep[i] and countries.signs(country)["km_post"]:
                ref, cls = st.ref, classes.get(land[i], st.cls) if classes else st.cls
                here = [k for k in abroad if land[k] == land[i]]
                if here:
                    near = [abroad[k] for k in here if abs(st.s[k] - st.s[i]) <= REF_ROUND]
                    ref = max(sorted(set(near)), key=near.count) if near else abroad[min(here, key=lambda k: abs(st.s[k] - st.s[i]))]
                out.append(dict(kind="km", key=art.km_key(country, ref, base + km, cls), st=st, i=i, dir=1))
    return out


# ------------------------------------------------------------------------------ free space
SIGN_CLEAR = 0.9     # m free between a post and the edge of any carriageway or junction fill
BEHIND_RAIL = 1.3    # m from the edge to a post on the coping of a supporting wall (the back of the guardrail is at 0.95)
PLATE_CLEAR = 0.4    # m free between the end of a plate and the edge
SIGN_SHIFT = 10      # rows (2 m) a sign may be moved along the road so as not to stand on asphalt


class Clearance:
    """Asphalt of all the roads (kept rows, with their half-width) and of the junction fills, so as not to plant
    posts on the carriageway. A sign goes at half-width + 1.5 m from the centreline on the right: on the inside of a
    curve tighter than that it fell on the other side of the centreline, in the middle of the carriageway (and at a hairpin, on the other branch)."""

    def __init__(self, strokes, fillets=()):
        from scipy.spatial import cKDTree
        from matplotlib.path import Path as MPath
        # (not the roads in a tunnel: a post stands on the hill over them)
        on = [st.keep & (st.free != 2) if hasattr(st, "free") else st.keep for st in strokes]
        self.p = np.vstack([st.xy[k] for st, k in zip(strokes, on)])
        self.hw = np.concatenate([st.hwv[k] for st, k in zip(strokes, on)])
        self.kd = cKDTree(self.p)
        self.rmax = float(self.hw.max()) + SIGN_CLEAR
        self.fil = [(MPath(f["poly"]), np.asarray(f["poly"]).mean(0), max(60, 2 * f.get("reach", 0))) for f in fillets]
        self.taken = []                                   # (point, radius) of plates already placed

    def take(self, p, r):
        """Space taken by a plate (centre p, radius r): no other one is placed on top."""
        self.taken.append((np.asarray(p, float), float(r)))

    def free(self, q, margin=SIGN_CLEAR, r=0.0):
        """Are the points q free of asphalt (margin m from the edge) and more than r + radius away from the placed plates?"""
        q = np.atleast_2d(np.asarray(q, float))
        ok = np.ones(len(q), bool)
        for c, rr in self.taken:
            ok &= np.linalg.norm(q - c, axis=1) > r + rr
        if margin < 0:                                    # only the placed plates (signs on structures)
            return ok
        for k, nb in enumerate(self.kd.query_ball_point(q, self.rmax)):
            if nb:
                nb = np.array(nb)
                ok[k] &= not (np.linalg.norm(self.p[nb] - q[k], axis=1) < self.hw[nb] + margin).any()
        for pth, c, reach in self.fil:
            m = ok & (np.linalg.norm(q - c, axis=1) < reach)
            if m.any():
                ok[m] &= ~pth.contains_points(q[m], radius=2 * margin) & ~pth.contains_points(q[m], radius=-2 * margin)
        return ok


def _covered(st):
    """Rows without room for a post: tunnel, gallery, bridge or viaduct (structures.py, st.no_verge), and 2 more rows."""
    cov = np.asarray(getattr(st, "no_verge", np.zeros(len(st.xy), bool)), bool)
    if cov.any():
        cov = np.convolve(cov.astype(int), np.ones(5, int), "same") > 0
    return cov


def _struct_rows(st):
    """Structure (structures.Struct) of each row of the road or None: tunnel, gallery, covered viaduct, bridge."""
    k = np.full(len(st.xy), None, object)
    for s_ in getattr(st, "structs", []) or []:
        if s_.kind in ("tunnel", "gallery", "cbridge", "bridge", "viaduct"):
            k[s_.i0:s_.i1 + 1] = s_
    return k


def _spot_struct(st, i, dr, side, w, kind, clear):
    """Spot for a sign inside a structure: (row, point, mount). Tunnel and gallery wall: hung from the
    side wall, over the walkway ("wall"); open side of a gallery (valley) or of a covered viaduct: hung from the
    nearest pillar (the pillars go every G_PILLAR_EVERY m); bridge and viaduct: short post on the parapet base
    ("deck")."""
    import structures as S_
    ks = _struct_rows(st)
    s0 = ks[i]
    rows = [j for k in range(SIGN_SHIFT + 1) for j in ((i - dr * k, i + dr * k) if k else (i,))]
    open_side = s0.kind == "cbridge" or (s0.kind == "gallery" and np.sign(side) != getattr(s0, "hill", np.sign(side)))
    if open_side:                                        # pillar rows, from the nearest to the farthest
        pil = [int(np.clip(np.searchsorted(st.s, sk), s0.i0, s0.i1))
               for sk in np.arange(st.s[s0.i0] + 1.0, st.s[s0.i1] - 0.5, S_.G_PILLAR_EVERY)]
        rows = sorted(pil, key=lambda j: abs(j - i))[:3]
    for j in rows:
        if not (0 <= j < len(st.xy)) or ks[j] is not s0:
            continue
        if j < len(getattr(st, "mouths", {}).get(int(np.sign(side)), ())) and st.mouths[int(np.sign(side))][j]:
            continue                                     # another road comes in there: there is no wall (covered.py)
        if kind in ("tunnel", "gallery", "cbridge"):
            wall = S_.tunnel_width(st); off, mount = wall - 0.15 - w / 2, ("wall", wall)
        else:
            off, mount = st.hwv[j] + S_.CORNICE[kind] - 0.12, ("deck", None)
        p = st.xy[j] + side * off * st.left[j]
        if clear is None or clear.free(p, margin=-10.0, r=w / 2 + 1.5)[0]:
            if clear is not None:
                clear.take(p, w / 2)
            return j, p, mount
    return None


def _spot_tight(st, i, dr, side, w, clear):
    """Last resort when not even the small one fits with its plate clear of asphalt (wall right by the carriageway,
    narrow road): (row, point, mount). Retaining wall: hung from its face ("wall", with a bracket); supporting
    wall: post on its crest; no wall: post 0.5 m from the edge. The plate goes high (LIFT_TIGHT) and may
    hang over the carriageway edge; the post does not stand on asphalt or another sign."""
    wl = getattr(st, "wall", None)
    cov = _covered(st)
    for k in range(SIGN_SHIFT + 1):
        for j in ((i - dr * k, i + dr * k) if k else (i,)):
            if not (0 <= j < len(st.xy)) or not st.keep[j] or cov[j]:
                continue
            o = wl[int(np.sign(side))][j] if wl is not None else np.nan
            if np.isfinite(o) and getattr(st, "wall_up")[int(np.sign(side))][j]:
                face_o = st.hwv[j] + o
                off, mount = face_o - 0.15 - w / 2, ("wall", face_o)
            elif np.isfinite(o):
                off, mount = st.hwv[j] + o - 0.2, ("tight", None)
            else:
                off, mount = st.hwv[j] + 0.5, ("tight", None)
            p = st.xy[j] + side * off * st.left[j]
            post_ok = mount[0] == "wall" or clear is None or clear.free(p, margin=0.3)[0]   # hung: no post
            if post_ok and (clear is None or clear.free(p, margin=-10.0, r=w / 2 + 1.5)[0]):
                if clear is not None:
                    clear.take(p, w / 2)
                return j, p, mount
    return None


def _spot(st, i, dr, side, extra, clear, w=0.0):
    """(row, point) for a post on the driver's right (side) near row i, with its plate of width w
    (perpendicular to the road): the row itself if the post and the ends of the plate are clear of asphalt; otherwise
    the nearest one before (towards the arriving driver) or after, up to SIGN_SHIFT rows; None if there is no room."""
    extra = max(extra, w / 2 + PLATE_CLEAR + 0.3)        # wide plate (town panels): not hanging over the carriageway
    def at(j):
        off = _clear_of_wall(st, j, side, st.hwv[j] + extra, w)
        return st.xy[j] + side * off * st.left[j]
    cov = _covered(st)
    if clear is None:
        return (i, at(i)) if not cov[i] else None
    why = set()
    for k in range(SIGN_SHIFT + 1):
        for j in ((i - dr * k, i + dr * k) if k else (i,)):
            if not (0 <= j < len(st.xy)) or not st.keep[j]:
                why.add("junction"); continue
            if cov[j]:
                why.add("tunnel/bridge"); continue
            p = at(j)
            face = -st.t[j] * dr; right = np.array([-face[1], face[0]])
            if not (clear.free(p)[0] and clear.free([p - right * w / 2, p + right * w / 2], PLATE_CLEAR).all()):
                why.add("asphalt or wall"); continue
            if not clear.free(p, r=w / 2 + 1.5)[0]:
                why.add("another sign"); continue
            clear.take(p, w / 2)
            return j, p
    _spot.why = why
    return None


# ------------------------------------------------------------------------------ meshes
POST = 0.035                                                   # m: half-width of the post
SMALL = 0.9 / 1.35                                             # small sign where the large one does not fit (road without hard shoulder)
SUB_GAP = 0.05                                                 # m between the plate and its complementary panels
LIFT_TIGHT = 2.0                                               # m: plate hung from a wall or hanging over the edge
PLATE = 0.02                                                   # m: gap between front and back


def _post(X, Z, y0, y1, a, uv):
    """Square-section post of half-width a between heights y0 and y1, faces outwards."""
    q = np.array([[X + a * a_, dy, Z + a * b_] for dy in (y0, y1) for a_, b_ in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    t = []
    for qa in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        t += [[qa[0], qa[1], qa[2]], [qa[0], qa[2], qa[3]]]
    t = np.array(t)
    a_, b_, c_ = q[t[:, 0]], q[t[:, 1]], q[t[:, 2]]
    nn = np.cross(b_ - a_, c_ - a_); mid = (a_ + b_ + c_) / 3 - q.mean(0)
    flip = (nn * mid).sum(1) < 0
    t[flip] = t[flip][:, [0, 2, 1]]
    return q, np.tile([[uv[0], uv[1]]], (8, 1)) + 0.001, t


def _beam(p0, p1, a, uv):
    """Square-section bar of half-width a between two points (KN5 coordinates), faces outwards."""
    d = p1 - p0; d /= np.linalg.norm(d) + 1e-9
    u = np.array([0.0, 1.0, 0.0]) if abs(d[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    s_ = np.cross(d, u); s_ /= np.linalg.norm(s_); u = np.cross(s_, d)
    q = np.array([p + a * (a_ * s_ + b_ * u) for p in (p0, p1) for a_, b_ in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    t = []
    for qa in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        t += [[qa[0], qa[1], qa[2]], [qa[0], qa[2], qa[3]]]
    t = np.array(t)
    a_, b_, c_ = q[t[:, 0]], q[t[:, 1]], q[t[:, 2]]
    nn = np.cross(b_ - a_, c_ - a_); mid = (a_ + b_ + c_) / 3 - q.mean(0)
    flip = (nn * mid).sum(1) < 0
    t[flip] = t[flip][:, [0, 2, 1]]
    return q, np.tile([[uv[0], uv[1]]], (8, 1)) + 0.001, t


def _plate(A, key, c, face, w, h, yb, L):
    """Front (atlas cell) and back (grey silhouette) of a w x h m plate centred on c, facing face."""
    right = np.array([-face[1], face[0]])                  # right of the driver, who looks towards -face
    X0, Z0 = L(*(c - right * w / 2)); X1, Z1 = L(*(c + right * w / 2))
    quad = np.array([[X0, yb, Z0], [X1, yb, Z1], [X1, yb + h, Z1], [X0, yb + h, Z0]])
    fx, fz = face[0], -face[1]                             # direction of the face in KN5 X/Z
    tri = np.array([[0, 1, 2], [0, 2, 3]])
    nrm = np.cross(quad[1] - quad[0], quad[2] - quad[0])
    if nrm[0] * fx + nrm[2] * fz < 0:
        tri = tri[:, [0, 2, 1]]
    u0, v0, u1, v1 = A.uv(key)
    bu0, bv0, bu1, bv1 = A.uv(A.back[key])
    return [(quad + np.array([fx, 0, fz]) * PLATE, np.array([[u0, v1], [u1, v1], [u1, v0], [u0, v0]]), tri),
            (quad.copy(), np.array([[bu0, bv1], [bu1, bv1], [bu1, bv0], [bu0, bv0]]), tri[:, [0, 2, 1]])]


def meshes(signs, A, L, clear=None):
    """(KN5 pos, uv, tris) of plates (front from the atlas and back with the grey silhouette) and posts, behind the
    plate. With clear (Clearance), none on the asphalt: they are moved along the road or removed
    (sg["moved"] / sg["dropped"])."""
    plates, posts = [], []
    puv = A.uv("post")
    for sg in sorted(signs, key=lambda x: x["kind"] == "km"):   # the km posts last: they give way to the other signs
        st, i, dr = sg["st"], sg["i"], sg["dir"]
        side = -dr                                         # driver's right
        w, h = A.size[sg["key"]]
        lift = art.lift(sg["key"])
        ground = lift <= 0                                 # the plate itself on the ground, without post
        s_here = _struct_rows(st)[i] if sg["kind"] in ("tri", "round", "km") else None
        kind_here = s_here.kind if s_here is not None else ""
        mount = None
        if kind_here:                                      # inside a tunnel, gallery or bridge: small and mounted on it
            if sg["kind"] != "km":
                w, h = w * SMALL, h * SMALL
                sg["small"] = True
            sp = _spot_struct(st, i, dr, side, w, kind_here, clear)
            if sp is not None:
                sp, mount = sp[:2], sp[2]
        else:
            sp = _spot(st, i, dr, side, 1.5 if sg["kind"] != "km" else 1.2, clear, w)
            if sp is None and sg["kind"] in ("tri", "round"):     # no room (narrow road, wall): the 90 / 60 cm one
                w, h = w * SMALL, h * SMALL
                sp = _spot(st, i, dr, side, 1.5, clear, w)
                if sp is None:                                 # not even then: hung from the wall or over the edge
                    sp = _spot_tight(st, i, dr, side, w, clear)
                    if sp is not None:
                        sp, mount = sp[:2], sp[2]
                sg["small"] = sp is not None
        if sp is None:
            sg["dropped"] = True
            sg["why"] = ("another sign in the tunnel / bridge" if kind_here
                         else "/".join(sorted(getattr(_spot, "why", set()))) or "?")
            continue
        sg["moved"] = sp[0] != i
        i, p = sp
        z = float(st.edge_z(i, side))
        face = -st.t[i] * dr                               # towards the arriving driver
        sg.update(p=p, face=face, z=z, mount=mount and mount[0])
        scale = w / A.size[sg["key"]][0]
        subs = [(k_, *(np.array(A.size[k_]) * scale)) for k_ in sg.get("sub", [])]   # panels under the plate
        sub_h = sum(sh + SUB_GAP for _, _, sh in subs)

        def under(ytop):                                   # complementary panels, from top to bottom
            res = []
            for k_, sw, sh in subs:
                ytop -= SUB_GAP + sh
                res += _plate(A, k_, p, face, sw, sh, ytop, L)
            return res

        if mount and mount[0] == "wall":                   # hung from the side wall (over the walkway) or from a wall
            import structures as S_
            kerb = S_.T_KERB if kind_here else 0.0
            yb = z + kerb + (max(lift, 0.0) if sg["kind"] == "km" else LIFT_TIGHT)
            plates += _plate(A, sg["key"], p, face, w, h, yb, L) + under(yb)
            if not ground:                                 # bracket: from the wall to the centre of the plate, behind
                q0 = st.xy[i] + side * (mount[1] + 0.05) * st.left[i] - face * (POST + 0.012)
                q1 = p - face * (POST + 0.012)
                ym = yb + h * 0.5
                X0, Z0 = L(*q0); X1, Z1 = L(*q1)
                posts.append(_beam(np.array([X0, ym, Z0]), np.array([X1, ym, Z1]), 0.03, puv))
            continue
        base = z - 0.4
        if mount and mount[0] == "tight":                  # high plate: may hang over the carriageway edge
            lift = LIFT_TIGHT
        if mount and mount[0] == "deck":                   # short post on the bridge's parapet base
            import structures as S_
            base = z + S_.KERB
            if ground:
                lift = S_.KERB
        if subs:                                           # the lower panel, at lift − 0.3 m
            lift += sub_h - 0.3
        plates += _plate(A, sg["key"], p, face, w, h, z + lift, L) + under(z + lift)
        if not ground:
            right = np.array([-face[1], face[0]])
            a_ = POST * (1.6 if w > 1.6 else 1.0)          # wide panels (advance sign, pass): two thick posts
            for sgn in ((-1, 1) if w > 1.6 else (0,)):
                # behind the back: the post does not turn with the plate, at 45° its corner sticks out a·√2 from the centre
                X, Z = L(*(p + right * sgn * w * 0.3 - face * (a_ * 1.42 + 0.012)))
                posts.append(_post(X, Z, base, z + lift + h * 0.8, a_, puv))
    return plates, posts


def _clear_of_wall(st, i, side, off, w=0.0):
    """Distance from the edge for a post with a plate of width w: the whole plate in front of the face of a retaining
    wall (slopes.py), in the ditch; on a supporting wall, behind the guardrail, and the plate may stick out over the drop."""
    wl = getattr(st, "wall", None)
    if wl is None:
        return off
    o = wl[int(np.sign(side))][i]
    if np.isfinite(o):
        if getattr(st, "wall_up")[int(np.sign(side))][i]:
            return min(off, st.hwv[i] + o - 0.35 - w / 2)
        return min(off, st.hwv[i] + max(o - 0.45 - w / 2, min(o - 0.25, BEHIND_RAIL)))
    return off


# ------------------------------------------------------------------------------ chevron panels
CHEV_R = 90.0        # radius below which there is a panel on the outside of the curve
CHEV_SPACING, CHEV_MIN, CHEV_MAX, CHEV_N = 0.25, 5.0, 20.0, 6     # spacing = 0.25·R (5-20 m), up to 6 per direction
CHEV_LONG_MIN = 6.0  # m: CHEV_MIN of the panels with chevron.apart (Spanish norm 8.1-IC, 8.5)
CHEV_GAP = 15        # samples (30 m) of non-tight stretch that do not split a curve (if it keeps turning the same way)


def _panel_spots(st, rows, outer, w, clear, radius=None, apart=0.0):
    """[(row, direction, point, face)] of the panels of width w that fit at those rows of a curve. radius: that of the curve,
    for the long panels (chevron.apart). They go `apart` m from the one of the other direction and from those of other
    curves, with their ends clear of the asphalt too, and look at the driver who sees them along the tangent (Spanish norm
    8.1-IC, 8.5: each driver sees only their own); the others look at the driver 50 m before, wherever the road is there."""
    out = []
    half_gap, back = 0.8, 25
    if radius is not None:
        half_gap = (w + apart) / 2
    for dr in (1, -1):
        for i in rows:
            # both directions, one next to the other along the road (not back to back: the posts of
            # one stuck out in front of the other)
            off = _clear_of_wall(st, i, outer, st.hwv[i] + 1.6, w)
            p = st.xy[i] + outer * off * st.left[i] - dr * half_gap * st.t[i]
            if radius is not None:                                                 # arc from the panel to the tangent
                back = int(np.clip((radius * np.arccos(radius / (radius + off)) + half_gap) / 2.0, 3, 25))
            j = int(np.clip(i - dr * back, 0, len(st.xy) - 1))                     # the driver
            face = st.xy[j] - p; face /= np.linalg.norm(face) + 1e-9
            if clear is not None and not clear.free(p, r=0.0 if radius is None else (w + apart) / 2)[0]:
                continue
            half = np.array([-face[1], face[0]]) * w / 2
            if radius is not None and clear is not None and not clear.free([p - half, p + half], PLATE_CLEAR).all():
                continue
            out.append((i, dr, p, face))
    return out


def chevron_panels(strokes, clear=None):
    """Panels on the outside of tight curves (R < CHEV_R), facing the arriving driver, with the
    chevrons pointing where the road turns, along the whole tight stretch and the closer together the tighter
    the curve: every CHEV_SPACING·R m (between CHEV_MIN and CHEV_MAX), up to CHEV_N per direction; if they do not fit,
    further apart (a 30 m hairpin gets 6 at ~9 m; an 80 m curve, 2-3 at 20 m). Each curve is a tight stretch
    that always turns the same way: in an S, each curve has its own on its outside (formerly, two consecutive curves
    were one group with the side and arrow of the tightest, and the other had them on the inside or backwards).
    With clear, none on the asphalt (another branch of a hairpin, another road, a fill): they are removed. In a country
    with narrower panels (chevron.narrow), a curve without room for the normal ones gets those."""
    out = []
    for st in strokes:
        R = 1 / np.maximum(np.abs(st.k), 1e-4)
        sharp = (R < CHEV_R) & st.keep
        if not sharp.any():
            continue
        cov = _covered(st)
        ks = gaussian_filter1d(st.k, CURVE_SMOOTH)
        lab = np.where(sharp, np.sign(st.k), 0)
        groups = []                                            # tight stretches turning the same way
        for a, b in _runs(lab):
            if lab[a] == 0:
                continue
            if groups and groups[-1][2] == lab[a] and a - groups[-1][1] <= CHEV_GAP                     and not (lab[groups[-1][1]:a] == -lab[a]).any():
                groups[-1][1] = b
            else:
                groups.append([a, b, lab[a]])
        for a, b, sgn in groups:
            g = np.arange(a, b + 1)
            g = g[sharp[g] & (np.sign(st.k[g]) == sgn)]
            if len(g) < 3:
                continue
            apex = g[np.argmax(np.abs(st.k[g]))]
            outer = -np.sign(st.k[apex])                       # outer side (+1 left)
            r_s = 1.0 / max(float(np.abs(ks[g]).max()), 1e-4)  # radius from the smoothed curvature (not that of a vertex)
            s0, s1 = st.s[g[0]], st.s[g[-1]]
            country = style_at(st.xy[apex])[0]
            sizes = art.chevron_sizes(country)
            if not sizes:
                continue
            apart = countries.signs(country)["chevron"]["apart"]
            least = CHEV_LONG_MIN if apart else CHEV_MIN
            sp = float(np.clip(max(CHEV_SPACING * r_s, (s1 - s0) / (CHEV_N - 1)), least, CHEV_MAX))
            n_p = int(np.clip((s1 - s0) // sp + 1, 1, CHEV_N))
            pos = (s0 + s1) / 2 + (np.arange(n_p) - (n_p - 1) / 2) * sp
            rows = [int(np.clip(np.searchsorted(st.s, sk), 0, len(st.xy) - 1)) for sk in pos]
            rows = [i for i in dict.fromkeys(rows) if st.keep[i] and not cov[i]]
            # one size for the whole curve: the one of which most panels fit and, of those, the widest
            size, room = 0, 0.7
            if not apart:
                spots = _panel_spots(st, rows, outer, 1.2, clear)
            else:
                fits = [_panel_spots(st, rows, outer, w, clear, r_s, apart) for w, _ in sizes.values()]
                size = max(range(len(fits)), key=lambda k: len(fits[k]))
                spots = fits[size]
                room = (list(sizes.values())[size][0] + apart) / 2
            for i, dr, p, face in spots:
                names = list(art.chevron_sizes(style_at(p)[0]))          # on a border, the country of each panel
                if not names:
                    continue
                if clear is not None:
                    clear.take(p, room)
                out.append(dict(p=p, z=float(st.edge_z(i, outer)), face=face,
                                key=("chev_l:" if st.k[apex] * dr > 0 else "chev_r:") + names[min(size, len(names) - 1)]))
    return out


def panel_meshes(panels, A, L):
    """Plate (front from the atlas, back with the grey silhouette) on two posts, behind the plate; size of the
    cell (the size of the chevron of the country)."""
    plates, posts = [], []
    puv = A.uv("post")
    for pn in panels:
        p, z, face = pn["p"], pn["z"], pn["face"]
        w, h = A.size[pn["key"]]
        lift = art.lift(pn["key"])
        right = np.array([-face[1], face[0]])
        plates += _plate(A, pn["key"], p, face, w, h, z + lift, L)
        for sgn in ((-1, 1) if w > 0.9 else (0,)):
            X, Z = L(*(p + right * sgn * w * 0.35 - face * (0.03 + 0.012)))
            posts.append(_post(X, Z, z - 0.4, z + lift + h - 0.05, 0.03, puv))
    return plates, posts


def dump(signs, panels, path):
    """List of placed signs (key, UTM, face) in a json, to review them (tools/sign_views.py)."""
    W = _M.WIN
    rows = [dict(key=x["key"], x=float(x["p"][0] + W["x0"]), y=float(x["p"][1] + W["y0"]), z=float(x["z"]),
                 fx=float(x["face"][0]), fy=float(x["face"][1]), w=float(x.get("w", 0)), mount=x.get("mount"), sub=x.get("sub") or None) for x in list(signs) + list(panels) if "p" in x]
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding="utf-8")
