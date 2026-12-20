"""Snow of the winter season (SEASON = "winter"): visual only, nothing of it is physics.

Where it lies depends on the altitude (SNOW = dict(line=, full=): below `line` there is no snow, above `full` the ground
is white, in between the cover grows and the snow lies in patches with the grass showing through), on the aspect (the
line is lower on shady slopes), on the slope (the steep ones keep little) and on the hollows (they gather more).
terrain_tex.py paints it in the colour texture and trees.py picks snowy crowns for the evergreens at the same places. Both
read the same noise of the position (local metres), so the trees stand on the white patches that the terrain shows.

No mapcfg here: the GUI and the self-tests use this module without an active map.
"""
from __future__ import annotations

import numpy as np

import seasons

# (line, full) in m by biome: below the line no snow, above full the ground is white. Biomes that are missing here
# (the warm ones) have no snow unless the config says so.
TABLE = {
    "generic_mountains": (1000.0, 1400.0), "pyrenees": (1100.0, 1500.0),
    "spain_gredos": (1250.0, 1600.0), "spain_guadarrama": (1250.0, 1600.0),
    "spain_atlantic": (1200.0, 1600.0), "spain_iberico": (1300.0, 1650.0),
    "generic": (1300.0, 1700.0), "spain_rioja": (1400.0, 1800.0), "spain_interior": (1400.0, 1800.0),
    "sardinia_corsica": (1400.0, 1800.0),
}
SHADE_DROP = 100.0        # m: the line is this much lower on a north-facing slope
EDGE_NOISE = 100.0        # m: the line wanders +- this much from place to place
MAX_TREE_SHARE = 0.85     # share of the evergreens that carry snow where the ground is white
SNOW_RGB = (0.80, 0.83, 0.88)
TOP_CAP = 0.88            # the brightest the snow gets (CSP exposure burns whiter values)


def settings(cfg, lat: float, lon: float):
    """(line, full) of the map in m, or None for no snow. SNOW of the config: None = no snow, dict(line=, full=) =
    those altitudes (a missing key is taken from the biome); "auto" or not set = the table above for the biome of the map."""
    import biomes
    own = cfg.get("SNOW", "auto") if isinstance(cfg, dict) else getattr(cfg, "SNOW", "auto")
    if own is None:
        return None
    bid = biomes.propose(lat, lon)[0] if biomes.is_custom(cfg) else biomes.biome_id(cfg, (lat, lon))
    base = TABLE.get(bid)
    if own == "auto":
        return base
    if not isinstance(own, dict) or not set(own) <= {"line", "full"}:
        raise SystemExit(f"SNOW = {own!r}: use None or dict(line=<m>, full=<m>)")
    line = own.get("line") if own.get("line") is not None else (base[0] if base else None)
    full = own.get("full") if own.get("full") is not None else (base[1] if base else None)
    if line is None or full is None:
        raise SystemExit(f"SNOW = {own!r}: the biome {bid} has no default snow line, give line= and full=")
    if full <= line:
        raise SystemExit(f"SNOW = {own!r}: full must be higher than line")
    return float(line), float(full)


def _smooth(a):
    a = np.clip(a, 0, 1)
    return a * a * (3 - 2 * a)


def cover(x, y, z, shade, line: float, full: float, slope=None, curv=None):
    """Snow cover 0..1 at points (local m, altitude, shade 0..1, optionally slope tan and curvature in m: > 0 in a hollow)."""
    span = full - line
    edge = (seasons.spread(seasons.patch(x, y, 300.0, seed=31)) - 0.5) * 2 * min(EDGE_NOISE, 0.5 * span)
    drop = min(SHADE_DROP, 0.25 * span)               # a narrow band (a low test map) keeps its proportions
    c = np.clip((np.asarray(z, float) + edge + drop * np.asarray(shade, float) - line) / span, 0, 1)
    if slope is not None:
        c = c * (1 - 0.7 * _smooth((slope - 0.7) / 0.6))
    if curv is not None:
        c = np.clip(c + 0.12 * np.clip(curv / 3.0, -1, 1) * _smooth(c / 0.1), 0, 1)
    return c


def amount(x, y, c, soft: float = 0.15):
    """How white the ground is at (x, y), given its cover c: patches of ~40, 8 and 2.5 m, so that around the snow line
    the grass shows through between them and from the full line up it is all white."""
    n = seasons.spread(0.5 * seasons.patch(x, y, 40.0, seed=41) + 0.3 * seasons.patch(x, y, 8.0, seed=43)
                       + 0.2 * seasons.patch(x, y, 2.5, seed=47))
    return _smooth((1.15 * np.asarray(c, float) - n) / soft)


def tree_snowy(x, y, z, shade, line: float, full: float, r):
    """Which trees carry snow in their crown (r = chance 0..1 per tree): the ones that stand where the ground is white,
    most of them (the evergreens that are not covered look like the ordinary winter ones)."""
    c = np.minimum(1.0, 1.25 * cover(x, y, z, shade, line, full))
    return (amount(x, y, c) > 0.5) & (np.asarray(r) < MAX_TREE_SHARE)
