"""Fingerprint of the config options that network.py reads.

network.py stores it in network.json ("inputs"), so the GUI can tell a config change that needs network.py again from
one that does not (vegetation, signs, widths…). No mapcfg here: it works on the namespace of any config.
"""
from __future__ import annotations

import hashlib
import json

OPTIONS = ("WINDOW", "CRS", "INCLUDE", "WAY_INCLUDE", "WAY_EXCLUDE", "X_CUT", "CUT", "SEGMENT", "ROUTE", "LINKS",
           "KEEP_ROUNDABOUTS", "ROUNDABOUT_MIN_R", "TRIANGLE_MAX", "PRUNE_WAY_SPURS", "PRUNE_CUT_STUBS", "TRANSITION_AUTO",
           "TRANSITIONS", "TRANSITION_STUB", "MIN_RADIUS", "SYNTH_ROADS", "SYNTH_TERRAIN")


def _norm(v):
    if isinstance(v, dict):
        return [[str(k), _norm(x)] for k, x in v.items()]          # the order can matter (order of the roads)
    if isinstance(v, (set, frozenset)):
        return sorted((_norm(x) for x in v), key=repr)
    if isinstance(v, (list, tuple)):
        return [_norm(x) for x in v]
    return v if isinstance(v, (str, int, float, bool)) or v is None else str(v)


def fingerprint(cfg) -> str:
    """cfg: the config module or its namespace dict. Options absent, None, False, 0 or empty count the same."""
    get = cfg.get if isinstance(cfg, dict) else lambda k: getattr(cfg, k, None)
    vals = {k: _norm(get(k)) for k in OPTIONS if get(k)}
    return hashlib.sha1(json.dumps(vals, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
