"""Field crops (cereal, maize, sunflower, lavender) as GrassFX grass, over the farmland parcels of OSM and the ones drawn by hand.

Config (maps/<id>/config.py):
  FIELD_CROPS = None | "auto" | dict(unknown=None)
      None: no field crops; "auto": the farmland parcels of OSM, with the crop they name (crop=wheat, maize, sunflower...);
      unknown = what a parcel that names none is: one of CATALOG; None = the commonest named one of the map (not lavender), or cereal;
      "none" = left alone. Where such a parcel overlaps vines, orchards, woods, meadows, houses or water, those win.
  CROP_ZONES (crops.py): the parcels drawn by hand with a crop of CATALOG count with any FIELD_CROPS, and all the zones win over OSM.
Only near the roads (GrassFX draws grass around the camera, 128 m at most). One kind of GrassFX grass per crop of
the map: A, B, C and D in the order of CATALOG (a track has five kinds in all, with the base: no more crops fit). The terrain triangles of a parcel get a material of their own
(svz_terrain_<bx>_<by>_<crop>, the same textures as the rest of the block), and a GrassFX adjustment gives that material its
kind of grass. Not the rectangles GrassFX also has (CENTER, SIZE): on a 13 km map they never showed, and by material the same crop did.
build_track.py calls split() on the terrain meshes and write_ext_config() calls extension(). The atlas of the plants is drawn here,
and it follows SEASON.

No mapcfg at import: the GUI uses the catalogue without an active map.
"""
from __future__ import annotations

import copy
import json

import numpy as np

import crops
import osm_areas
import seasons

# atlas rows (row 0 is the base grass: green, takes the colour of the ground) and size of the plants
CATALOG = {
    "cereal":  dict(row=1, rows=1, size=4.0, tidy=0.6),
    "maiz":    dict(row=2, rows=2, size=9.0, tidy=0.8),
    "girasol": dict(row=4, rows=1, size=7.0, tidy=0.8),
    "lavanda": dict(row=5, rows=1, size=3.5, tidy=0.8),
}
NONE = "none"
REACH = 140.0                     # m from the roads: farther than that no grass is drawn
ROAD_MARGIN = 8.0                 # m: no crop nearer than this to the road axis (the verges and the road are not field)
COLS, ROWS, CELL_PX = 8, 6, 128

_WORDS = {
    "cereal": "wheat barley oat oats rye triticale cereal cereals durum spelt trigo cebada avena centeno cereales grano frumento "
              "orzo avoine ble orge segale",
    "maiz": "maize corn maiz mais panizo",
    "girasol": "sunflower sunflowers girasol helianthus girasole tournesol",
    "lavanda": "lavender lavandin lavandula lavanda lavande lavandino espliego",
}
_KEYS = ("crop", "produce")


def classify(tags):
    """What an OSM farmland parcel grows: a crop of CATALOG, "unknown" (it does not say) or None (not a crop of ours: trees
    - see crops.py -, vegetables, several crops mixed). Vineyards and orchards are not looked at here."""
    if tags.get("landuse") != "farmland" or crops.classify(tags):
        return None
    found, said = [], False
    for k in _KEYS:
        for v in str(tags.get(k, "")).split(";"):
            if v.strip():
                said = True
                n = crops._norm(v).strip()
                c = next((c for c, w in _WORDS.items() if n in w.split() or n.rstrip("s") in w.split()), None)
                if c and c not in found:
                    found.append(c)
    if len(found) == 1:
        return found[0]
    return "unknown" if not said else None


def settings(cfg):
    """None (off) or dict(unknown)."""
    v = cfg.get("FIELD_CROPS") if isinstance(cfg, dict) else getattr(cfg, "FIELD_CROPS", None)
    if v is None or v is False:
        return None
    if isinstance(v, str) and v.lower() == "auto":
        return dict(unknown=None)
    if isinstance(v, dict):
        bad = set(v) - {"unknown"}
        if bad:
            raise SystemExit(f"FIELD_CROPS: unknown keys {', '.join(sorted(bad))} (only unknown)")
        u = v.get("unknown") or None
        if u not in (None, NONE, *CATALOG):
            raise SystemExit(f"FIELD_CROPS unknown = {u!r}: use one of {', '.join(CATALOG)}, or \"none\"")
        return dict(unknown=u)
    raise SystemExit(f'FIELD_CROPS = {v!r}: use None, "auto" or dict(unknown=)')


def _other_use(tags):
    """True for the areas that say better than a farmland without a crop what is there."""
    return (tags.get("landuse") in ("vineyard", "orchard", "forest", "residential", "meadow", "reservoir", "basin")
            or tags.get("natural") in ("wood", "scrub", "water", "bare_rock", "grassland")
            or (tags.get("landuse") == "farmland" and crops.classify(tags) is not None))


def parcels(cfg, osm_file, to_utm, win):
    """(parcels, others), crops.Parcel in local coordinates (m from the window's SW corner): the farmland with a crop, the ones that
    name it first (named), after the ones drawn by hand (zone), and the areas of something else: the other zones, where no parcel of
    OSM counts, and the ones where only a parcel that does not name its crop gives way (see _other_use)."""
    opt = settings(cfg)
    o = np.array([win["x0"], win["y0"]], float)
    zs = [crops.Parcel(z["crop"], np.array(z["poly"], float) - o, zone=z) for z in crops.settings(cfg)[1]]
    mine, others = [p for p in zs if p.crop in CATALOG], [p for p in zs if p.crop not in CATALOG]
    if not opt:
        return mine, others
    out = []
    for e in json.loads(osm_file.read_text(encoding="utf-8"))["elements"]:
        tags = e.get("tags", {})
        c = classify(tags)
        if not c and not _other_use(tags):
            continue
        outer, inner = osm_areas.rings(e)
        loc = [[np.column_stack(to_utm.transform([p[0] for p in r], [p[1] for p in r])) - o for r in rs if len(r) >= 4]
               for rs in (outer, inner)]
        (out if c else others).extend(crops.Parcel(c, r, loc[1], osm_id=e.get("id"), named=c != "unknown") for r in loc[0])
    named = [p.crop for p in out if p.named]
    unknown = opt["unknown"] or max([c for c in CATALOG if c != "lavanda"], key=named.count)      # none named: the first, cereal
    for p in out:
        if not p.named:
            p.crop = unknown
    return mine + sorted((p for p in out if p.crop != NONE), key=lambda p: not p.named), others


class Fields:
    """The parcels with a crop of the active map, and which points of the terrain are theirs."""
    def __init__(self, ps=None, road=None, others=(), vines=None):
        if ps is None:
            import mapcfg as M
            ps, others = parcels(M.C, M.OSM, M.to_utm(), M.WIN)
            if ps:
                import vineyards                            # the vines found in the photo, also where OSM has no vineyard
                road = np.vstack([np.array(s["pts"]) for s in M.network()["strokes"]])
                vines = vineyards.in_vineyard() if getattr(M.C, "VINEYARDS", None) else None
        self.parcels, self.others, self.vines, self.area = ps, others, vines, {}     # area: m2 per crop, filled by split()
        if ps:
            from scipy.spatial import cKDTree
            self.road = cKDTree(road)

    def crop_at(self, x, y):
        """For each point (local m), the index of its crop in CATALOG, or -1: inside a parcel, within REACH of a road and off it."""
        out = np.full(len(x), -1)
        d = self.road.query(np.column_stack([x, y]), distance_upper_bound=REACH)[0]
        near = np.flatnonzero((d <= REACH) & (d >= ROAD_MARGIN))
        if not len(near):
            return out
        x, y = x[near], y[near]
        lo, hi = (x.min(), y.min()), (x.max(), y.max())
        here = lambda ps: [p for p in ps if (p.poly.max(0) >= lo).all() and (p.poly.min(0) <= hi).all()]
        ps, others = here(self.parcels), here(self.others)
        kind, osm = np.full(len(x), -1), np.ones(len(x), bool)          # osm: no zone drawn by hand there
        for p in others:
            if p.zone:
                osm &= ~p.contains(x, y)
        free = osm.copy()                                               # free: nothing else is known to be there
        if any(not p.named for p in ps):
            for p in others:
                free &= ~p.contains(x, y)
            if self.vines:
                free &= ~self.vines(x, y)
        for p in ps:
            kind[(kind < 0) & p.contains(x, y) & (True if p.zone else osm if p.named else free)] = list(CATALOG).index(p.crop)
        out[near] = kind
        return out

    def split(self, node, to_local):
        """[(crop or None, mesh)]: the terrain mesh cut by crop, by the centre of each triangle. The vertices keep the normals of the
        whole mesh, so the light shows no seam. to_local(X, Z) of the KN5 -> local (x, y)."""
        if not self.parcels:
            return [(None, node)]
        tris = node.indices.reshape(-1, 3).astype(np.int64)
        x, y = to_local(node.vertices["pos"][:, 0].astype(float), node.vertices["pos"][:, 2].astype(float))
        tx, ty = x[tris], y[tris]
        kind = self.crop_at(tx.mean(1), ty.mean(1))
        if (kind < 0).all():
            return [(None, node)]
        area = np.abs((tx[:, 1] - tx[:, 0]) * (ty[:, 2] - ty[:, 0]) - (tx[:, 2] - tx[:, 0]) * (ty[:, 1] - ty[:, 0])) / 2
        out = []
        for c in np.unique(kind):
            name = list(CATALOG)[c] if c >= 0 else None
            used, idx = np.unique(tris[kind == c], return_inverse=True)
            n = copy.copy(node)
            n.name = f"{node.name}_{name}" if name else node.name
            n.vertices, n.indices = node.vertices[used], idx.reshape(-1).astype(np.uint16)
            out.append((name, n))
            if name:
                self.area[name] = self.area.get(name, 0.0) + float(area[kind == c].sum())
        return out

    def summary(self):
        return (f"field crops: {len(self.parcels)} parcels ({sum(not p.named for p in self.parcels)} without a crop in OSM); terrain within {REACH:g} m of the roads: "
                + (", ".join(f"{c} {a / 1e4:.1f} ha" for c, a in sorted(self.area.items())) or "none"))


# -------------------------------------------------------------------------------------------------------- atlas
def atlas(season="autumn", seed=1):
    """(ROWS x COLS) cells of CELL_PX: row 0 base grass (pure green: GrassFX takes the colour of the ground), 1 cereal,
    2-3 maize (one piece two cells tall), 4 sunflower, 5 lavender. RGBA uint8. Dry colours in autumn and winter, green cereal and no lavender flowers in spring, no flowers in winter. Strong colours, with plants in
    shadow behind the lit ones and dark feet: the light of the game and the mips wash out anything softer."""
    from PIL import Image, ImageDraw, ImageFilter
    C = CELL_PX
    dry = season in ("autumn", "winter")
    spring = season == "spring"
    cer = ((120, 170, 55), (105, 160, 50), (150, 205, 85)) if spring else ((225, 165, 50), (215, 145, 35), (255, 210, 95))  # cereal: green shoots in spring
    rng = np.random.default_rng(seed)
    im = Image.new("RGBA", (C * COLS, C * ROWS), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    tone = lambda c, g: (*(int(min(255, v * g)) for v in c), 255)
    stem = (185, 135, 60) if dry else (95, 150, 45)
    leaf = (190, 140, 60) if dry else (90, 165, 40)
    petal, heart = ((200, 135, 25), (60, 35, 15)) if dry else ((255, 200, 15), (65, 35, 12))
    for c in range(COLS):
        x0 = c * C
        for _ in range(14):
            x = x0 + rng.uniform(16, 112)
            d.line([(x, C - 1), (x + rng.uniform(-12, 12), rng.uniform(20, 80))], fill=(0, int(rng.uniform(150, 255)), 0, 255), width=4)
        for g in [0.45] * 7 + [0.75] * 5 + [1.0] * 8:                    # cereal: golden stem and ear, the ones in shadow behind
            x, top, l = x0 + rng.uniform(14, 114), C + rng.uniform(8, 40), rng.uniform(-8, 8)
            g *= rng.uniform(0.9, 1.05)
            d.line([(x, 2 * C - 1), (x + l, top)], fill=tone(cer[0], g), width=3)
            d.ellipse([x + l - 5, top - 6, x + l + 5, top + 22], fill=tone(cer[1], g))
            d.ellipse([x + l - 4, top - 5, x + l + 1, top + 18], fill=tone(cer[2], g))                     # its lit side
        base, x = 4 * C - 1, x0 + C / 2                                  # maize
        for g in (0.5, 1.0):                                              # leaves in shadow, then the lit ones
            if g == 1.0:
                d.line([(x, base), (x, 2 * C + 14)], fill=tone(stem, 0.6), width=8)
                d.line([(x - 2, base), (x - 2, 2 * C + 14)], fill=tone(stem, 1.1), width=3)
            for i in range(9):
                y, s, e = base - 20 - i * 22 - (0 if g == 1.0 else 11), 1 if (i % 2) == (g == 1.0) else -1, rng.uniform(38, 58)
                k = g * rng.uniform(0.85, 1.1)
                d.polygon([(x, y), (x + s * e * .6, y - 26), (x + s * e, y - 4), (x + s * e * .55, y - 15)], fill=tone(leaf, k * 0.6))
                d.polygon([(x, y), (x + s * e * .6, y - 26), (x + s * e, y - 4), (x + s * e * .58, y - 20)], fill=tone(leaf, k * 1.15))
        for a in (-12, -4, 5, 13):                                        # its tassel
            d.line([(x, 2 * C + 22), (x + a, 2 * C + 3)], fill=(235, 195, 95, 255), width=3)
        top = 4 * C + 30                                                  # sunflower
        d.line([(x, 5 * C - 1), (x, top)], fill=tone(stem, 0.9), width=6)
        for s, y in ((-1, 70), (1, 88), (-1, 105)):
            d.ellipse([x + s * 34 - 20, 4 * C + y - 9, x + s * 34 + 20, 4 * C + y + 11], fill=tone(leaf, 0.5))
            d.ellipse([x + s * 34 - 18, 4 * C + y - 9, x + s * 34 + 18, 4 * C + y + 4], fill=tone(leaf, 1.05))
        for i in range(32):                                               # two rings of petals, the one behind darker
            u, r, g = 2 * np.pi * i / 16 + (i >= 16) * np.pi / 16, 29 - 4 * (i >= 16), 1.0 if i >= 16 else 0.72
            q = lambda a, k: (x + k * np.cos(a), top + 2 + k * np.sin(a))
            d.polygon([q(u - .28, 12), q(u - .12, r * .8), q(u, r), q(u + .12, r * .8), q(u + .28, 12)], fill=tone(petal, g))
        d.ellipse([x - 13, top - 11, x + 13, top + 15], fill=tone(heart, 1.0))
        d.ellipse([x - 7, top - 6, x + 5, top + 6], fill=tone(heart, 1.7))
        # lavender: a low bush full of spikes; in flower in summer and autumn only (winter: dull grey-green, spring: fresh green)
        bush, flower = ((95, 125, 70), (140, 75, 225)) if season in ("summer", "autumn") else \
            ((105, 112, 85), (118, 118, 92)) if season == "winter" else ((100, 140, 72), (112, 150, 88))
        for g in [0.5] * 12 + [0.78] * 10 + [1.05] * 12:
            f = rng.uniform(-1, 1)
            foot, tip, top = x + f * 16, x + f * 54, 5 * C + 12 + 40 * f * f + rng.uniform(0, 22)
            g *= rng.uniform(0.9, 1.08)
            d.line([(foot, 6 * C - 1), (tip, top + 20)], fill=tone(bush, g), width=3)
            d.ellipse([tip - 5, top, tip + 5, top + 36], fill=tone(flower, g))
            d.ellipse([tip - 4, top + 2, tip, top + 26], fill=tone(flower, g * 1.3))
    a = np.array(im)
    for r0, n in ((1, 1), (2, 2), (4, 1), (5, 1)):                                                               # dark feet of the crops
        h = np.linspace(1, 0, C * n)[:, None, None]
        rows = slice(r0 * C, (r0 + n) * C)
        a[rows, :, :3] = a[rows, :, :3] * np.clip(0.45 + 1.4 * h, 0, 1)
    rgb = np.array(Image.fromarray(a[..., :3]).filter(ImageFilter.MaxFilter(9))); m = a[..., 3] == 0   # colour where alpha is 0
    a[m, :3] = rgb[m]                                                                                    # (else mips darken edges)
    return a


# ------------------------------------------------------------------------------------------------ ext_config
TEXTURE_FILE = "grass_fx_fields.dds"


def extension(out_dir, terrain_mats):
    """Writes the atlas to out_dir and returns (lines for [GRASS_FX], sections for the end of ext_config.ini), or None when no
    terrain material is of a crop."""
    import dds
    import mapcfg as M
    mats = {c: [m for m in terrain_mats if m.endswith(f"_{c}")] for c in CATALOG}
    used = [c for c in CATALOG if mats[c]]
    if not used:
        return None
    (out_dir / TEXTURE_FILE).write_bytes(dds.encode_bc(atlas(seasons.get(M.C)), "DXT5"))
    s = f"\n[EXTRA_FX]\nFORCE_GRASSFX_GBUFFER_PASS = 1\n"
    # kinds and texture groups numbered by the crops of this map, with no gaps: with only groups 0 and 3, CSP drew nothing of group 3
    for g, c in enumerate(used):
        k = CATALOG[c]
        s += f"\n[GRASS_FX_TEXTURE_GROUP_{g}]\n" + "".join(f"PIECE_{i} = {i + 1}, {k['row']}, 1, {k['rows']}\n" for i in range(COLS))
    for g, c in enumerate(used):
        k = CATALOG[c]
        s += (f"\n[GRASS_FX_CONFIGURATION_{'ABCD'[g]}]\nMASK_MAIN_THRESHOLD = -1\nMASK_RED_THRESHOLD = 0\nMASK_MIN_LUMINANCE = -1\n"
              f"MASK_MAX_LUMINANCE = 1\nSHAPE_SIZE = {k['size']:g}\nSHAPE_TIDY = {k['tidy']:g}\nSHAPE_CUT = 0\nTEXTURE_BASE_CHANCE = 0.02\n"
              f"TEXTURE_GROUP_{g}_CHANCE = 1\n")
    for g, c in enumerate(used):
        s += f"\n[GRASS_FX_ADJUSTMENT_...]\nMATERIALS = {', '.join(mats[c])}\nMAP = {'ABCD'[g]}\n"
    return f"TEXTURE = {TEXTURE_FILE}\nTEXTURE_GRID = {COLS}, {ROWS}\n", s
