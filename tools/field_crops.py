"""Field crops (cereal, maize, sunflower) as GrassFX grass: the crop of each farmland parcel of OSM, painted over the parcel.

Config (maps/<id>/config.py):
  FIELD_CROPS = None | "auto" | dict(unknown=None)
      None: no field crops; "auto": the farmland parcels of OSM that say their crop (crop=wheat, maize, sunflower...);
      unknown = what a farmland parcel without a crop is: None = left alone, or one of CATALOG.
Only near the roads (GrassFX draws grass around the camera, 128 m at most). One kind of GrassFX grass per crop: A cereal,
B maize, C sunflower (D is free; a track has five kinds in all). The terrain triangles of a parcel get a material of their own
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

# config of GrassFX, atlas rows (row 0 is the base grass: green, takes the colour of the ground) and size of the plants
CATALOG = {
    "cereal":  dict(cfg="A", group=0, row=1, rows=1, size=4.0, tidy=0.6),
    "maiz":    dict(cfg="B", group=1, row=2, rows=2, size=9.0, tidy=0.8),
    "girasol": dict(cfg="C", group=2, row=4, rows=1, size=7.0, tidy=0.8),
}
NONE = "none"
REACH = 140.0                     # m from the roads: farther than that no grass is drawn
ROAD_MARGIN = 8.0                 # m: no crop nearer than this to the road axis (the verges and the road are not field)
COLS, ROWS, CELL_PX = 8, 5, 128

_WORDS = {
    "cereal": "wheat barley oat oats rye triticale cereal cereals durum spelt trigo cebada avena centeno cereales grano frumento "
              "orzo avoine ble orge segale",
    "maiz": "maize corn maiz mais panizo",
    "girasol": "sunflower sunflowers girasol helianthus girasole tournesol",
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


def parcels(cfg, osm_file, to_utm, win):
    """[crops.Parcel] in local coordinates (m from the window's SW corner) of the farmland parcels with a crop."""
    opt = settings(cfg)
    if not opt:
        return []
    o = np.array([win["x0"], win["y0"]], float)
    out = []
    for e in json.loads(osm_file.read_text(encoding="utf-8"))["elements"]:
        c = classify(e.get("tags", {}))
        if c == "unknown":
            c = opt["unknown"]
        if not c or c == NONE:
            continue
        outer, inner = osm_areas.rings(e)
        loc = [[np.column_stack(to_utm.transform([p[0] for p in r], [p[1] for p in r])) - o for r in rs] for rs in (outer, inner)]
        out += [crops.Parcel(c, r, loc[1], osm_id=e["id"]) for r in loc[0] if len(r) >= 4]
    return out


class Fields:
    """The parcels with a crop of the active map, and which points of the terrain are theirs."""
    def __init__(self, ps=None, road=None):
        if ps is None:
            import mapcfg as M
            ps = parcels(M.C, M.OSM, M.to_utm(), M.WIN)
            road = np.vstack([np.array(s["pts"]) for s in M.network()["strokes"]]) if ps else None
        self.parcels, self.area = ps, {}                    # area: m2 of terrain per crop, filled by split()
        if ps:
            from scipy.spatial import cKDTree
            self.road = cKDTree(road)

    def crop_at(self, x, y):
        """For each point (local m), the index of its crop in CATALOG, or -1: inside a parcel, within REACH of a road and off it."""
        out = np.full(len(x), -1)
        for p in self.parcels:
            out[(out < 0) & p.contains(x, y)] = list(CATALOG).index(p.crop)
        i = np.flatnonzero(out >= 0)
        if len(i):
            d = self.road.query(np.column_stack([x[i], y[i]]))[0]
            out[i[(d > REACH) | (d < ROAD_MARGIN)]] = -1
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
        return (f"field crops: {len(self.parcels)} parcels; terrain within {REACH:g} m of the roads: "
                + (", ".join(f"{c} {a / 1e4:.1f} ha" for c, a in sorted(self.area.items())) or "none"))


# -------------------------------------------------------------------------------------------------------- atlas
def atlas(season="autumn", seed=1):
    """(ROWS x COLS) cells of CELL_PX: row 0 base grass (pure green: GrassFX takes the colour of the ground), 1 cereal,
    2-3 maize (one piece two cells tall), 4 sunflower. RGBA uint8. Dry colours with SEASON != "summer"."""
    from PIL import Image, ImageDraw, ImageFilter
    C = CELL_PX
    dry = season != "summer"
    rng = np.random.default_rng(seed)
    im = Image.new("RGBA", (C * COLS, C * ROWS), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    for c in range(COLS):
        x0 = c * C
        for _ in range(14):
            x = x0 + rng.uniform(16, 112)
            d.line([(x, C - 1), (x + rng.uniform(-12, 12), rng.uniform(20, 80))], fill=(0, int(rng.uniform(150, 255)), 0, 255), width=4)
        for _ in range(16):                                              # cereal: golden stem and ear (greener when it is not summer: no)
            x, top, l = x0 + rng.uniform(14, 114), C + rng.uniform(8, 40), rng.uniform(-8, 8)
            g = rng.uniform(0.8, 1.1); col = (int(190 * g), int(150 * g), int(75 * g), 255)
            d.line([(x, 2 * C - 1), (x + l, top)], fill=col, width=3)
            d.ellipse([x + l - 4, top - 6, x + l + 4, top + 22], fill=(int(205 * g), int(165 * g), int(85 * g), 255))
        base, x = 4 * C - 1, x0 + C / 2                                  # maize
        leaf = (112, 92, 40) if dry else (70, 115, 38)
        d.line([(x, base), (x, 2 * C + 14)], fill=(120, 100, 50, 255) if dry else (95, 120, 45, 255), width=7)
        for i in range(9):
            y, s, e = base - 20 - i * 22, 1 if i % 2 else -1, rng.uniform(38, 58)
            d.polygon([(x, y), (x + s * e * .6, y - 26), (x + s * e, y - 4), (x + s * e * .55, y - 17)],
                      fill=(leaf[0] + int(rng.uniform(0, 25)), leaf[1], leaf[2], 255))
        base, top = 5 * C - 1, 4 * C + 30                                 # sunflower
        d.line([(x, base), (x, top)], fill=(110, 95, 50, 255) if dry else (90, 120, 50, 255), width=5)
        for s, y in ((-1, 70), (1, 88), (-1, 105)):
            d.ellipse([x + s * 34 - 18, 4 * C + y - 9, x + s * 34 + 18, 4 * C + y + 9], fill=(105, 95, 45, 255) if dry else (75, 115, 45, 255))
        d.ellipse([x - 26, top - 24, x + 26, top + 28], fill=(150, 110, 25, 255) if dry else (225, 170, 25, 255))
        d.ellipse([x - 12, top - 10, x + 12, top + 14], fill=(55, 38, 20, 255) if dry else (70, 45, 22, 255))
    a = np.array(im)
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
    (out_dir / TEXTURE_FILE).write_bytes(dds.encode_bc(atlas(getattr(M.C, "SEASON", "autumn")), "DXT5"))
    s = f"\n[EXTRA_FX]\nFORCE_GRASSFX_GBUFFER_PASS = 1\n"
    for c in used:
        k = CATALOG[c]
        s += f"\n[GRASS_FX_TEXTURE_GROUP_{k['group']}]\n" + "".join(f"PIECE_{i} = {i + 1}, {k['row']}, 1, {k['rows']}\n" for i in range(COLS))
    for c in used:
        k = CATALOG[c]
        s += (f"\n[GRASS_FX_CONFIGURATION_{k['cfg']}]\nMASK_MAIN_THRESHOLD = -1\nMASK_RED_THRESHOLD = 0\nMASK_MIN_LUMINANCE = -1\n"
              f"MASK_MAX_LUMINANCE = 1\nSHAPE_SIZE = {k['size']:g}\nSHAPE_TIDY = {k['tidy']:g}\nSHAPE_CUT = 0\nTEXTURE_BASE_CHANCE = 0.02\n"
              f"TEXTURE_GROUP_{k['group']}_CHANCE = 1\n")
    for c in used:
        s += f"\n[GRASS_FX_ADJUSTMENT_...]\nMATERIALS = {', '.join(mats[c])}\nMAP = {CATALOG[c]['cfg']}\n"
    return f"TEXTURE = {TEXTURE_FILE}\nTEXTURE_GRID = {COLS}, {ROWS}\n", s
