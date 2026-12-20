"""P-17 warning (narrowing of the carriageway), ADVANCE m before each place where the road gets narrower.

The width is the one the map uses (half-width per centreline point, `hwv`: measured on the orthophoto, class width, or
WIDTH_OVERRIDES). The narrowing is placed halfway down its transition. Where it drops by MIN_DROP m or more within DROP_WINDOW m in the direction of travel, the sign goes on the
driver's right ADVANCE m earlier along the road, in that direction only. The narrowing is the same on both sides (the
carriageway is symmetric about its centreline), so it is always the P-17 (both sides), never the P-17a / P-17b.

Not placed: inside a town (the sign or the narrowing), where the road has less than ADVANCE m behind the narrowing, on a
junction, or less than SAME_SIGN m from another one in that direction.

Config (optional): NARROWING_SIGNS = dict(advance=500, min_drop=0.3), or None for none.
"""
from __future__ import annotations

import numpy as np

import mapcfg as _M

ADVANCE = 500.0        # m: distance from the sign to the narrowing
MIN_DROP = 0.30        # m: narrowing of the carriageway (total width) that gets a sign
DROP_WINDOW = 50.0     # m: distance over which the drop is measured (a little more than widthmap.TAPER)
SAME_SIGN = 150.0      # m: narrowings this close in the same direction share one sign


def options():
    """NARROWING_SIGNS of the config with its defaults, or None if the map has them off."""
    v = getattr(_M.C, "NARROWING_SIGNS", {})
    if v is None or v is False:
        return None
    return {**dict(advance=ADVANCE, min_drop=MIN_DROP), **(v if isinstance(v, dict) else {})}


def narrowings(s, w, min_drop, window=DROP_WINDOW):
    """Positions (m, in the arrays' order) where the width w (total, m) along s gets narrower by min_drop or more within
    window m: for each run of samples with w[i] - w[i + window] >= min_drop, where w has gone half of its way down."""
    s, w = np.asarray(s, float), np.asarray(w, float)
    if len(s) < 3:
        return []
    ahead = np.minimum(np.searchsorted(s, s + window), len(s) - 1)
    hit = (w - w[ahead]) >= min_drop - 1e-9
    out, i = [], 0
    while i < len(s):
        if not hit[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(s) and hit[j + 1]:
            j += 1
        hi, lo = w[i], w[ahead[j]]
        k = i + int(np.argmax(w[i:ahead[j] + 1] <= (hi + lo) / 2))
        out.append(float(s[k]))
        i = j + 1
    return out


def signs(rds, town_of, log=print):
    """Signs (kind "tri", key "narrow") of the roads of signs.place; town_of = name of the town per sample of each (by id)."""
    cfg = options()
    if cfg is None:
        return []
    adv, drop = float(cfg["advance"]), float(cfg["min_drop"])
    out, seen = [], []
    st = dict(found=0, short=0, town=0, drop=0, dup=0)
    for rd in rds:
        hwv = getattr(rd, "hwv", None)
        if hwv is None or len(rd.s) < 3:
            continue
        w = 2.0 * np.asarray(hwv, float)
        town = town_of[id(rd)]
        for dr in (1, -1):
            s_t, w_t = (rd.s, w) if dr > 0 else (-rd.s[::-1], w[::-1])
            for e in narrowings(s_t, w_t, drop):
                s_e = e if dr > 0 else -e
                st["found"] += 1
                s = s_e - dr * adv
                if not 0.0 <= s <= rd.s[-1]:
                    st["short"] += 1
                    continue
                i = int(np.clip(np.searchsorted(rd.s, s), 0, len(rd.s) - 1))
                if town[i] or town[int(np.clip(np.searchsorted(rd.s, s_e), 0, len(rd.s) - 1))]:
                    st["town"] += 1
                    continue
                if not rd.keep[i]:
                    st["drop"] += 1
                    continue
                if any(r is rd and d == dr and abs(s_ - s) < SAME_SIGN for r, d, s_ in seen):
                    st["dup"] += 1
                    continue
                seen.append((rd, dr, s))
                out.append(dict(kind="tri", key="narrow", st=rd, i=i, dir=dr))
    log(f"narrowings: {st['found']} found -> {len(out)} signs"
        + "".join(f", {n} {why}" for n, why in ((st["short"], f"without {adv:.0f} m of road before them"),
                                                 (st["town"], "in a town"), (st["drop"], "on a junction"),
                                                 (st["dup"], "repeated")) if n))
    return out
