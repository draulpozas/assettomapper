"""Warning signs for speed cameras: for fun, the cameras themselves are not modelled.

Where they come from (data/osm/speed_cameras.json, providers/osm.py speed_cameras()):
  - fixed cameras: nodes highway=speed_camera (the limit is maxspeed=*; without it, 90 on a primary road, 70 elsewhere);
  - average-speed sections: relations type=enforcement + enforcement=average_speed, with the members `from`, `to` (and
    the `device` cameras, which are not fixed cameras of their own).
  Red-light cameras (enforcement=traffic_signals) are left out.

Signs (designs radar, radar_tramo and dist of countries/), on the driver's right, ADVANCE m before the camera (the section's `from` point) measured along the
road, in each direction (OSM rarely says which way a camera looks), only if that spot is outside a town and the road
has that much length behind it (a road that starts less than ADVANCE m before the camera gets none):
  - fixed camera: radar, with the speed (in Spain, S-991d with an R-301);
  - section: radar_tramo (S-991a) with the panel dist (S-810) under it giving the length of the section; only
    in the direction from `from` to `to`.
Only in the countries with those designs in their country.json (Spain).

Config (optional): SPEED_CAMERAS = dict(advance=1000, fixed=True, sections=True), or None for none.
"""
from __future__ import annotations

import json
import re

import numpy as np

import countries
import mapcfg as _M
import sign_text

ADVANCE = 1000.0       # m: distance from the sign to the camera
NEAR = 25.0            # m: a camera farther than this from every road of the map is not on it
SAME_SIGN = 150.0      # m: two signs of the same kind on a road and direction this close are one (a camera for each direction)
SECTION_MIN = 100.0    # m: a section shorter than this is not signed


def options():
    """SPEED_CAMERAS of the config with its defaults, or None if the map has them off."""
    v = getattr(_M.C, "SPEED_CAMERAS", {})
    if v is None or v is False:
        return None
    return dict(advance=ADVANCE, fixed=True, sections=True, **(v if isinstance(v, dict) else {}))


def _download():
    """The file of the map, downloaded if it is missing (optional: the build goes on without it)."""
    if _M.OSM_SPEEDCAMS.exists() or getattr(_M.C, "SYNTH_ROADS", None):
        return
    try:
        from providers import osm
        osm.speed_cameras()
    except SystemExit as e:
        print(f"WARNING: {_M.OSM_SPEEDCAMS.name} NOT downloaded, no speed camera signs: {e}")


def load(path=None):
    """(fixed, sections) in local coordinates. fixed = [(x, y, maxspeed | None)]; sections = [dict(frm=(x, y),
    to=(x, y), maxspeed)]. ([], []) if there is no file."""
    path = path or _M.OSM_SPEEDCAMS
    if path == _M.OSM_SPEEDCAMS:
        _download()
    if not path.exists():
        return [], []
    els = json.loads(path.read_text(encoding="utf-8")).get("elements", [])
    tr, W = _M.to_utm(), _M.WIN
    xy = {}
    for e in els:
        if e["type"] == "node":
            x, y = tr.transform(e["lon"], e["lat"])
            xy[e["id"]] = (x - W["x0"], y - W["y0"], e.get("tags") or {})
    skip, sections = set(), []
    for e in els:
        if e["type"] != "relation":
            continue
        t = e.get("tags") or {}
        mem = {}
        for m in e.get("members", []):
            if m["type"] == "node":
                mem.setdefault(m["role"], []).append(m["ref"])
                if t.get("enforcement") in ("average_speed", "traffic_signals"):
                    skip.add(m["ref"])               # cameras of a section or of a traffic light: not fixed ones
        if t.get("enforcement") == "average_speed" and mem.get("from") and mem.get("to"):
            a, b = xy.get(mem["from"][0]), xy.get(mem["to"][0])
            if a and b:
                sections.append(dict(frm=a[:2], to=b[:2], maxspeed=_speed(t.get("maxspeed"))))
    fixed = []
    for i, (x, y, t) in xy.items():
        if t.get("highway") == "speed_camera" and i not in skip and t.get("enforcement") != "traffic_signals":
            fixed.append((x, y, _speed(t.get("maxspeed"))))
    return fixed, sections


def _speed(v):
    m = re.match(r"\s*(\d+)", v or "")
    return int(m.group(1)) if m else None


def _limit(v, cls):
    """Number of the R-301: the OSM limit rounded to 10 (20 to 120); without it 90 on a primary road, 70 elsewhere."""
    if v is None:
        v = 90 if cls == "primary" else 70
    return int(np.clip(round(v / 10.0) * 10, 20, 120))


def _on_road(rds, q):
    """(road, sample) of the road of the map nearest to q (local), or None if none is within NEAR."""
    best = None
    for rd in rds:
        d, j = rd.tree.query(q)
        if d < NEAR and (best is None or d < best[0]):
            best = (d, rd, int(j))
    return best and best[1:]


def _toward(rd, j, q):
    """+1 / -1: the direction of rd that goes from sample j towards the point q."""
    a, b = rd.xy[max(j - 1, 0)], rd.xy[min(j + 1, len(rd.xy) - 1)]
    return 1 if float(np.dot(b - a, np.asarray(q) - rd.xy[j])) >= 0 else -1


def signs(rds, town_of, style_at, log=print):
    """Signs (kind "tri" of signs.place) before the cameras of the map. rds = roads of signs.place, town_of = name of
    the town per sample of each (by id), style_at = signs.style_at."""
    cfg = options()
    if cfg is None or not rds:
        return []
    fixed, sections = load()
    if not fixed and not sections:
        return []
    adv = float(cfg["advance"])
    out, st = [], dict(fixed=0, section=0, off=0, town=0, short=0, country=0, dup=0, drop=0)
    seen = []

    def put(rd, s_cam, dr, what, limit=None, length=None):
        """The sign of a camera at s_cam m of the road: its limit (km/h), or the length (m) of its section."""
        s = s_cam - dr * adv
        if not 0.0 <= s <= rd.s[-1]:
            st["short"] += 1
            return
        i = int(np.clip(np.searchsorted(rd.s, s), 0, len(rd.s) - 1))
        if not rd.keep[i]:
            st["drop"] += 1
            return
        if town_of[id(rd)][i]:
            st["town"] += 1
            return
        country = style_at(rd.xy[i])[0]
        if not countries.signs(country)["designs"].get("radar" if length is None else "radar_tramo"):
            st["country"] += 1
            return
        if length is None:
            key, sub = f"radar:{sign_text.speed_text(limit, country)}", []
        else:
            key, sub = "radar_tramo", [f"dist:{sign_text.section_text(length, country)}"]
        if any(r is rd and d == dr and k == key and abs(s_ - s) < SAME_SIGN for r, d, k, s_ in seen):
            st["dup"] += 1
            return
        seen.append((rd, dr, key, s))
        out.append(dict(kind="tri", key=key, st=rd, i=i, dir=dr, sub=sub))
        st[what] += 1

    if cfg["fixed"]:
        for x, y, v in fixed:
            hit = _on_road(rds, (x, y))
            if hit is None:
                st["off"] += 1
                continue
            rd, j = hit
            for dr in (1, -1):
                put(rd, rd.s[j], dr, "fixed", limit=_limit(v, rd.cls))
    if cfg["sections"]:
        for sec in sections:
            a = _on_road(rds, sec["frm"])
            if a is None:
                st["off"] += 1
                continue
            rd, j = a
            b = _on_road([rd], sec["to"])
            if b is not None and abs(rd.s[b[1]] - rd.s[j]) > 1.0:
                dr, length = (1 if rd.s[b[1]] > rd.s[j] else -1), abs(rd.s[b[1]] - rd.s[j])
            else:                                   # it ends on another road or outside the window: straight line
                dr = _toward(rd, j, sec["to"])
                length = 1.2 * float(np.hypot(*(np.subtract(sec["to"], sec["frm"]))))
            if length < SECTION_MIN:
                continue
            put(rd, rd.s[j], dr, "section", length=length)
    log(f"speed cameras: {len(fixed)} fixed + {len(sections)} sections in OSM -> {st['fixed']} + {st['section']} signs"
        + "".join(f", {n} {why}" for n, why in ((st["off"], "not on a road of the map"),
                                                   (st["short"], f"without {adv:.0f} m of road before them"),
                                                   (st["town"], "in a town"), (st["country"], "in a country without these signs"),
                                                   (st["drop"], "on a junction"), (st["dup"], "repeated")) if n))
    return out
