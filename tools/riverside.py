"""Riverside trees (config TREE_RIVERS): which species grow next to fresh water, how far from it and how often.

Beside a river, stream or lake a tree becomes a riverside one with a probability that fades out with the distance to the
shore (BANDS); the others keep the species of the biome. How many trees there are does not change: the photo says that.
No mapcfg here: the GUI and tools/selftest_riverside.py use this module without an active map. The water itself (distance
to the shore, kind and height) comes from water.shore(); trees.py does the mixing.
"""
from __future__ import annotations

import numpy as np

# kind of water -> (m from the shore, probability next to it). Canals, irrigation ponds, sewage works and pools: none
BANDS = {"river": (30.0, 1.0),
         "stream": (12.0, 0.9),
         "dry_stream": (6.0, 0.4),         # intermittent=yes: most of the streams of a dry country
         "lake": (15.0, 0.8),
         "reservoir": (8.0, 0.2)}          # its level goes up and down: the shore is usually bare
FULL = 1 / 3                # share of the band with the whole probability; from there it fades to 0 at its edge
BANK = 6.0                  # m: the species of the water's edge, mixed with those behind from BANK - 2 to BANK + 2
ABOVE = 4.0                 # m over the water: higher up (the top of a gully) the trees are those of the biome
COAST = 150.0               # m from the sea: no riverside trees
POND = 10000.0              # m²: a smaller reservoir, or water that OSM does not describe, is an irrigation pond
DRY_POPLAR = 0.03           # share of their poplars that the biomes keep away from the water

# biomes -> (water's edge, behind): species -> weight. A species without a model of its own is the closest one there is:
# bramble and reeds = borde_ribera, oleander = matorral, white poplar = chopo, elm = frondosa
_INTERIOR = (dict(sauce=0.45, aliso=0.30, borde_ribera=0.25), dict(chopo=0.65, fresno=0.35))
_MEDITERRANEAN = (dict(taray=0.45, borde_ribera=0.35, matorral=0.20), dict(chopo=0.50, fresno=0.25, frondosa=0.25))
_MOUNTAIN = (dict(sauce=0.55, aliso=0.45), dict(abedul=0.60, abeto=0.40))
SPECIES = {
    "spain_interior": _INTERIOR, "spain_gredos": _INTERIOR, "spain_guadarrama": _INTERIOR, "spain_rioja": _INTERIOR,
    "spain_iberico": _INTERIOR, "spain_dehesa": _INTERIOR,
    "spain_mediterranean": _MEDITERRANEAN, "spain_southeast": _MEDITERRANEAN, "italy_tuscan": _MEDITERRANEAN,
    "sardinia_corsica": _MEDITERRANEAN,
    "spain_atlantic": (dict(aliso=0.60, sauce=0.40), dict(fresno=0.45, avellano=0.25, roble=0.30)),
    "pyrenees": _MOUNTAIN, "generic_mountains": _MOUNTAIN,
    "generic": (dict(sauce=1.0), dict(chopo=0.5, frondosa=0.5)),
}


def settings(cfg_value) -> dict | None:
    """TREE_RIVERS of the config -> dict(reach), or None (off)."""
    if cfg_value is None:
        return None
    reach = float(dict(cfg_value or {}).get("reach", 1.0))
    return dict(reach=reach) if reach > 0 else None


def names(biome: str) -> list[str]:
    """The riverside species of a biome."""
    return list(dict.fromkeys(k for part in SPECIES[biome] for k in part))


def kind_of(tags: dict, area: float | None = None) -> str | None:
    """Kind of water (a key of BANDS) of the OSM tags of a line (area None) or of an outline; None: no riverside trees."""
    dry = tags.get("intermittent") == "yes"
    stream = "dry_stream" if dry else "stream"
    if area is None:
        if tags.get("tunnel", "no") != "no" or tags.get("covered") == "yes":
            return None
        return {"river": "river", "stream": stream}.get(tags.get("waterway"))
    if tags.get("salt") == "yes" or tags.get("tidal") == "yes":
        return None
    w = tags.get("water", "")
    if w in ("river", "stream"):
        return "river" if w == "river" else stream
    if w == "reservoir":
        return "reservoir" if area >= POND else None
    if w in ("lake", "lagoon", "oxbow") or (not w and area >= POND and not tags.get("name", "").lower().startswith("balsa")):
        return "dry_stream" if dry else "lake"         # a seasonal lagoon: as little as a seasonal stream
    return None


def strength(kind: str, d, reach: float = 1.0):
    """Probability (0..1) of a riverside tree at d m from the shore of a kind of water."""
    band, top = BANDS[kind]
    u = np.clip((np.asarray(d, float) / (band * reach) - FULL) / (1 - FULL), 0, 1)
    return top * (1 - u * u * (3 - 2 * u))


def mix(biome: str, d, sp, take, rng, patch=None):
    """Changes in place the species sp of the trees of the mask `take`, at d m from the shore. patch(species, index) -> 0..1:
    smooth noise, so that each species comes in groups."""
    k = np.flatnonzero(take)
    if not len(k):
        return
    bank = rng.random(len(k)) < np.clip((BANK + 2 - np.asarray(d, float)[k]) / 4, 0, 1)
    for part, table in ((bank, SPECIES[biome][0]), (~bank, SPECIES[biome][1])):
        i = k[part]
        if not len(i):
            continue
        W = np.stack([w * (np.ones(len(i)) if patch is None else 0.15 + 2.0 * patch(s, i) ** 2) for s, w in table.items()], 1)
        W = np.cumsum(W / W.sum(1, keepdims=True), 1)
        pick = np.minimum((W < rng.random(len(i))[:, None]).sum(1), len(table) - 1)
        sp[i] = np.array(list(table), object)[pick]
