"""Fingerprints of the config: what network.json and the built track were made from.

- fingerprint(): the options network.py reads. network.py stores it in network.json ("inputs"), so the GUI can tell a
  config change that needs network.py again from one that does not (vegetation, signs, widths…).
- starts_fingerprint() / world_fingerprint(): the options that only change the starts, and everything else in the config.
  build_track.py stores both in build/inputs.json and relayout.py only the first, so the GUI can tell when updating the
  starts is enough (rebuild.ps1 -From layouts) and when the track has to be built.

No mapcfg here: it works on the namespace of any config.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import CodeType, ModuleType

from building_regions import RENAMED

OPTIONS = ("WINDOW", "CRS", "INCLUDE", "WAY_INCLUDE", "WAY_EXCLUDE", "X_CUT", "CUT", "SEGMENT", "ROUTE", "LINKS",
           "KEEP_ROUNDABOUTS", "ROUNDABOUT_MIN_R", "ROUNDABOUT_ISLANDS", "TRIANGLE_MAX", "PRUNE_WAY_SPURS", "PRUNE_CUT_STUBS", "TRANSITION_AUTO",
           "TRANSITIONS", "TRANSITION_STUB", "MIN_RADIUS", "SYNTH_ROADS", "SYNTH_TERRAIN")
# options read only by build_track.write_layouts (and the reference map): none of them changes the world KN5. TURN_PAD is
# not one of them (it changes meshes)
START_OPTIONS = ("LAYOUTS", "DEFAULT_LAYOUT", "LOOP", "AI_LINE", "TV_CAMERAS", "TRAFFIC", "LOOP_DESC", "EXTRA_DESC")
BUILT = "inputs.json"                  # in build/: {"world": fingerprint, "starts": fingerprint}
SPAWN = "svz_spawn_"                   # svz_spawn_<start>.kn5: the KN5 of a start; every other KN5 is the world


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


# ------------------------------------------------------------------------------------------------ the built track
def _code(c: CodeType):
    return [c.co_code.hex(), list(c.co_names), list(c.co_varnames), [_code(k) if isinstance(k, CodeType) else _value(k) for k in c.co_consts]]


def _value(v):
    """Like _norm, but stable between runs for what a config can also hold: functions (by their code), arrays, 1 and 1.0."""
    if isinstance(v, dict):
        return ["dict", [[str(k), _value(x)] for k, x in v.items()]]
    if isinstance(v, (set, frozenset)):
        return sorted((_value(x) for x in v), key=repr)
    if isinstance(v, (list, tuple)):
        return [_value(x) for x in v]
    if hasattr(v, "tolist"):                                      # numpy
        return _value(v.tolist())
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    if getattr(v, "__code__", None):
        return [_code(v.__code__), _value(v.__defaults__), _value(v.__kwdefaults__)]
    if callable(v):
        return getattr(v, "__qualname__", type(v).__name__)
    return type(v).__name__ if type(v).__repr__ is object.__repr__ else repr(v)


def _hash(vals: dict) -> str:
    return hashlib.sha1(json.dumps(vals, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _before_rename(name, v):
    """A value renamed with no effect on the track counts as the old one, so that neither a config rewritten by
    migrate_config.py nor one still with the old name is out of date."""
    if name == "BUILDING_STYLE":
        old = {new: was for was, new in RENAMED.items()}
        if isinstance(v, str):
            return old.get(v, v)
        if isinstance(v, dict) and v.get("base") in old:
            return dict(v, base=old[v["base"]])
    return v


def _names(cfg) -> dict:
    ns = cfg if isinstance(cfg, dict) else vars(cfg)
    return {k: v for k, v in ns.items() if not k.startswith("__") and not isinstance(v, ModuleType)}


def starts_fingerprint(cfg) -> str:
    return _hash({k: _value(v) for k, v in _names(cfg).items() if k in START_OPTIONS})


def world_fingerprint(cfg) -> str:
    """Everything in the config that is not a start option, its functions and helper values too. A missing option and one
    set to None are not the same here: for many of them None turns off what is on by default."""
    return _hash({k: _value(_before_rename(k, v)) for k, v in _names(cfg).items() if k not in START_OPTIONS})


def read_built(d: Path) -> dict:
    """Fingerprints of the built track of the map folder d; {} for a build of an older mapper."""
    try:
        v = json.loads((d / "build" / BUILT).read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def write_built(d: Path, **prints) -> None:
    (d / "build" / BUILT).write_text(json.dumps({**read_built(d), **prints}), encoding="utf-8")


def built_time(d: Path, world_only=True) -> float | None:
    """Date of the newest KN5 of the built track (without the starts', which relayout.py writes again), or None."""
    ts = [f.stat().st_mtime for f in (d / "build/track").glob("*/*.kn5") if not (world_only and f.name.startswith(SPAWN))]
    return max(ts) if ts else None


def config_changes(d: Path, cfg) -> tuple[bool, bool]:
    """(the world, the starts) of the built track come from another config than cfg. Without fingerprints (a build of an
    older mapper) it goes by the file dates, and any change counts as one of the world."""
    built = read_built(d)
    if built.get("world"):
        return built["world"] != world_fingerprint(cfg), built.get("starts") != starts_fingerprint(cfg)
    last = built_time(d, world_only=bool(built))     # once relayout.py has run, the starts' KN5 say nothing about the world
    return last is not None and (d / "config.py").stat().st_mtime > last, False


def adopt_built(d: Path, cfg) -> None:
    """A build without fingerprints (older mapper) that is up to date with its config gets those of that config. To be
    called before writing a new config or new starts."""
    if built_time(d) is not None and not read_built(d).get("world") and not config_changes(d, cfg)[0]:
        write_built(d, world=world_fingerprint(cfg), starts=starts_fingerprint(cfg))
