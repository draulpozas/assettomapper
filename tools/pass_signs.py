"""Mountain pass signs («Puerto del Collado Alto / 1.773 m») at the summit, one per direction.

Where they come from: the OSM nodes with mountain_pass=yes or natural=saddle with a name closer than NEAR m to a
rendered road. They only get a sign if they really are the summit of that road:
  - the summit of the road profile (highest point within ± TOP_SNAP m of the node) is the highest point within
    ± TOP_WIN m;
  - the road climbs at least CLIMB m to it in the previous CLIMB_RANGE m on one of the two sides (otherwise, for the
    driver it is not a pass even if OSM tags it).
No name, no sign. Altitude: the OSM ele tag (normally the official one); without it, that of the profile.
Name: the OSM tags that the country says (pass.names of countries/<ISO>/country.json; in Spain, «name:es / name» if both
exist and are different, for the bilingual areas). Drawing: the design "pass" of the country (countries/).

Config (optional): PASS_SIGNS = dict(climb=100, add=[dict(at=(x, y) UTM, name="...", ele=1234)], remove=[(x, y)
UTM]) or PASS_SIGNS = None for none. A pass listed in PASSES (road -> pass of the reference map, chosen with the
user) does not need the minimum climb. The log lists the summits with a big climb that have no pass in OSM, in case
one deserves it (add it with add).
"""
from __future__ import annotations

import json
import re

import numpy as np

import countries
import mapcfg as _M
import sign_text

NEAR = 40.0          # m from the OSM node to the road
TOP_SNAP = 150.0     # m: the summit of the road is searched within ± this of the node
TOP_WIN = 300.0      # m: and it has to be the highest point within ± this
TOP_TOL = 2.0        # m of tolerance (almost flat profile at the top)
CLIMB = 100.0        # m of minimum climb to the summit on some side...
CLIMB_RANGE = 3000.0  # ...within these m
CAND_WIN = 1500.0    # m: candidates without OSM = the highest point within ± this, with CLIMB of climb on both sides
SIGN_PAST = 6        # samples (2 m): the sign, just past the summit in each direction
REMOVE_R = 200.0     # m: radius of a remove in the config


def _cfg():
    return getattr(_M.C, "PASS_SIGNS", dict())


def _listed():
    """Names of the passes of PASSES (reference map): road -> name or (name, (x, y))."""
    return {v[0] if isinstance(v, (tuple, list)) else v for v in getattr(_M.C, "PASSES", {}).values()}


def _ele(tag):
    m = re.match(r"\s*(-?\d+(?:[.,]\d+)?)", tag or "")
    return float(m.group(1).replace(",", ".")) if m else None


def osm_passes():
    """[(OSM tags, x, y, ele | None)] in local coordinates."""
    tr = _M.to_utm()
    W = _M.WIN
    out = []
    for e in json.loads(_M.OSM.read_text(encoding="utf-8"))["elements"]:
        t = e.get("tags") or {}
        if e["type"] != "node" or not t.get("name"):
            continue
        if t.get("mountain_pass") != "yes" and t.get("natural") != "saddle":
            continue
        x, y = tr.transform(e["lon"], e["lat"])
        out.append((t, x - W["x0"], y - W["y0"], _ele(t.get("ele"))))
    return out


def _summit(st, j, listed=False):
    """(index of the summit of the road near sample j, reason if it does not qualify). listed: no minimum climb."""
    s, z = st.s, st.z
    near = np.flatnonzero(np.abs(s - s[j]) <= TOP_SNAP)
    i = int(near[np.argmax(z[near])])
    win = np.abs(s - s[i]) <= TOP_WIN
    if z[i] < z[win].max() - TOP_TOL:
        return i, "not the summit of the road"
    climbs = []
    for dr in (1, -1):
        rng = (s - s[i]) * dr
        m = (rng > 0) & (rng <= CLIMB_RANGE)
        climbs.append(z[i] - z[m].min() if m.any() else 0.0)
    if not listed and max(climbs) < _cfg().get("climb", CLIMB):
        return i, f"climbs only {max(climbs):.0f} m"
    return i, None


def find(strokes, log=print):
    """[(stroke, summit index, OSM tags, ele)] and the list of rejects [(name, reason)]."""
    cfg = _cfg()
    W = _M.WIN
    rem = [np.array(p, float) - (W["x0"], W["y0"]) for p in cfg.get("remove", [])]
    cands = osm_passes()
    for a in cfg.get("add", []):
        x, y = np.array(a["at"], float) - (W["x0"], W["y0"])
        cands.append(({"name": a["name"], "name:es": a.get("name_es")}, x, y, a.get("ele")))
    found, skipped = [], []
    listed = _listed()
    for tags, x, y, ele in cands:
        name = tags["name"]
        if any(np.hypot(x - r[0], y - r[1]) < REMOVE_R for r in rem):
            skipped.append((name, "removed in the config"))
            continue
        hit = False
        for st in strokes:
            d, j = st.tree.query((x, y))
            if d > NEAR:
                continue
            hit = True
            i, why = _summit(st, int(j), name in listed or tags.get("name:es") in listed)
            if why:
                skipped.append((name, why))
                continue
            if any(f[0] is st and abs(st.s[f[1]] - st.s[i]) < 2 * TOP_WIN for f in found):
                continue                                   # the same pass (saddle and pass in two nodes)
            found.append((st, i, tags, ele))
        if not hit and cfg.get("add") and any(a["name"] == name for a in cfg["add"]):
            skipped.append((name, f"more than {NEAR:.0f} m from the roads"))
    return found, skipped


def candidates(strokes, found):
    """Summits of the network with CLIMB of climb on both sides that have no pass: [(x, y UTM, height)]."""
    W = _M.WIN
    out = []
    from scipy.ndimage import maximum_filter1d
    for st in strokes:
        s, z = st.s, st.z
        step = max(float(np.median(np.diff(s))), 0.5)
        peak = z >= maximum_filter1d(z, size=2 * int(CAND_WIN / step) + 1, mode="nearest")
        last = -1e9
        for i in np.flatnonzero(peak):
            if s[i] - last < CAND_WIN:                     # landing at the top: a single one
                continue
            ok = True
            for dr in (1, -1):
                rng = (s - s[i]) * dr
                m = (rng > 0) & (rng <= CLIMB_RANGE)
                ok &= bool(m.any()) and z[i] - z[m].min() >= CLIMB
            if ok and not any(f[0] is st and abs(s[f[1]] - s[i]) < CAND_WIN for f in found):
                out.append((st.xy[i][0] + W["x0"], st.xy[i][1] + W["y0"], float(z[i])))
                last = s[i]
    return out


AVOID = 35.0         # m along the road between the pass sign and a region sign in the same direction


def place(strokes, log=print, avoid=()):
    """Signs (kind "pass", like those of signs.place) at the summit of each pass, one per direction. avoid = region
    signs (region_signs.place): if one falls on the summit (a pass on the border), the pass sign goes AVOID m after
    it. The country and the language of each sign are those of the place where it ends up."""
    if _cfg() is None:
        return []
    from signs import style_at
    found, skipped = find(strokes, log)
    out, names = [], []
    for st, i, tags, ele in found:
        e = int(round(ele if ele is not None else float(st.z[i])))
        for dr in (1, -1):
            k = i + dr * SIGN_PAST
            for r in avoid:
                ds = (r["s"] - st.s[min(max(k, 0), len(st.s) - 1)]) * dr
                if r.get("road") == st.ref and abs(ds) < AVOID and np.dot(r["face"], -st.t[i] * dr) > 0.5:
                    k = int(np.argmin(np.abs(st.s - (r["s"] + dr * AVOID))))
            if 0 <= k < len(st.xy) and st.keep[k]:
                country = style_at(st.xy[k])[0]            # on a border, each sign is of the country it stands in
                if not countries.signs(country)["designs"].get("pass"):
                    continue                               # that country has no signs of passes
                key = f"pass:{country}:{sign_text.osm_name(tags, country)}|{e}"
                out.append(dict(kind="pass", key=key, st=st, i=int(k), dir=dr))
        names.append(f"{tags['name']} {e} m")
    log(f"passes: {len(names)} with a sign" + (f" ({', '.join(names)})" if names else "")
        + (f"; rejected: " + ", ".join(f"{n} ({w})" for n, w in skipped) if skipped else ""))
    cand = candidates(strokes, found)
    if cand:
        log("passes: summits without a pass in OSM (add them with PASSES add if they deserve it): "
            + ", ".join(f"({x:.0f}, {y:.0f}) {z:.0f} m" for x, y, z in cand[:12]))
    return out


if __name__ == "__main__":                       # quick check without a build: profile = smoothed DEM
    from scipy.ndimage import gaussian_filter, gaussian_filter1d, map_coordinates
    from scipy.spatial import cKDTree

    meta = json.loads(_M.DEM_META.read_text(encoding="utf-8"))
    import relief
    h = relief.smoothed()
    W = _M.WIN

    class S:
        pass

    sts = []
    for d in _M.network()["strokes"]:
        p = np.array(d["pts"], float)
        sg = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
        s = np.arange(0, sg[-1], 2.0)
        if len(s) < 3:
            continue
        st = S()
        st.xy = np.column_stack([np.interp(s, sg, p[:, 0]), np.interp(s, sg, p[:, 1])])
        st.s = s
        x, y = st.xy[:, 0] + W["x0"], st.xy[:, 1] + W["y0"]
        z = map_coordinates(h, [(y - meta["y0"]) / meta["res"], (x - meta["x0"]) / meta["res"]], order=1,
                            mode="nearest")
        st.z = gaussian_filter1d(z, 10)
        st.tree = cKDTree(st.xy)
        st.keep = np.ones(len(s), bool)
        sts.append(st)
    for r in place(sts):
        print(r["key"], r["dir"])
