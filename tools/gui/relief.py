"""Shaded relief of the downloaded DEM as an image to lay over the map (no build). Written once to out/relief.png
and reused until the DEM changes."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer
from scipy.ndimage import gaussian_filter, map_coordinates

from configio import ConfigError

SIZE = 1600                 # px of the longest side


def make(d: Path, ns: dict) -> dict:
    """dict(bounds=[[south, west], [north, east]], zmin, zmax, made) of out/relief.png, making it if needed."""
    dem, meta_f = d / "data/dem/mdt05.npy", d / "data/dem/mdt05_meta.json"
    if not (dem.exists() and meta_f.exists()):
        raise ConfigError("no DEM yet: Download DEM first")
    png, side = d / "out" / "relief.png", d / "out" / "relief.json"
    if png.exists() and side.exists() and png.stat().st_mtime >= dem.stat().st_mtime:
        return dict(json.loads(side.read_text(encoding="utf-8")), made=False)
    meta = json.loads(meta_f.read_text(encoding="utf-8"))
    a = np.load(dem, mmap_mode="r")
    step = max(1, int(max(a.shape) // SIZE))
    h = np.asarray(a[::step, ::step], np.float32)          # row 0 = south
    res = meta["res"] * step
    x0, y0 = meta["x0"], meta["y0"]
    x1, y1 = x0 + (h.shape[1] - 1) * res, y0 + (h.shape[0] - 1) * res
    h = np.where(np.isfinite(h) & (h > -1000), h, 0.0)
    # light from the northwest on the smoothed relief, over a tint by altitude
    gy, gx = np.gradient(gaussian_filter(h, 0.8), res)
    k = 2.0                                                # vertical exaggeration
    n = np.stack([-k * gx, -k * gy, np.ones_like(h)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    light = np.array([-0.55, 0.55, 0.63])
    shade = np.clip(n @ (light / np.linalg.norm(light)), 0, 1)
    land = h[h > 0] if (h > 0).any() else h
    zlo, zhi = float(np.percentile(land, 2)), float(land.max())
    t = np.clip((h - zlo) / max(zhi - zlo, 1.0), 0, 1)
    stops = np.array([(0.38, 0.55, 0.35), (0.85, 0.77, 0.50), (0.62, 0.45, 0.32), (0.95, 0.95, 0.95)])
    rgb = np.stack([np.interp(t, (0.0, 0.35, 0.7, 1.0), stops[:, c]) for c in range(3)], -1)
    rgb = rgb * (0.35 + 0.85 * shade)[..., None]
    if meta.get("sea"):
        rgb = np.where((h <= 0)[..., None], np.array([0.45, 0.65, 0.85]), rgb)
    # Leaflet lays an image on a lat/lon box of the web Mercator map: resample the UTM grid onto it
    inv = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)
    edge = np.linspace(0, 1, 30)
    bx = np.r_[x0 + (x1 - x0) * edge, x0 + (x1 - x0) * edge, np.full(30, x0), np.full(30, x1)]
    by = np.r_[np.full(30, y0), np.full(30, y1), y0 + (y1 - y0) * edge, y0 + (y1 - y0) * edge]
    lon, lat = inv.transform(bx, by)
    west, east, south, north = float(min(lon)), float(max(lon)), float(min(lat)), float(max(lat))
    merc = lambda v: np.log(np.tan(np.pi / 4 + np.radians(v) / 2))      # noqa: E731
    mw, mh = np.radians(east - west), merc(north) - merc(south)
    W, H = (SIZE, max(2, int(SIZE * mh / mw))) if mw >= mh else (max(2, int(SIZE * mw / mh)), SIZE)
    lons = west + (east - west) * (np.arange(W) + 0.5) / W
    ys = merc(north) - mh * (np.arange(H) + 0.5) / H
    lats = np.degrees(2 * np.arctan(np.exp(ys)) - np.pi / 2)
    LON, LAT = np.meshgrid(lons, lats)
    X, Y = Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True).transform(LON, LAT)
    at = [(Y - y0) / res, (X - x0) / res]
    img = np.stack([map_coordinates(rgb[..., c], at, order=1, mode="nearest") for c in range(3)], -1)
    inside = (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)
    rgba = np.dstack([np.clip(img * 255, 0, 255).astype(np.uint8), np.where(inside, 255, 0).astype(np.uint8)])
    png.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, "RGBA").save(png, optimize=False)
    out = dict(bounds=[[south, west], [north, east]], zmin=round(float(h.min())), zmax=round(zhi))
    side.write_text(json.dumps(out), encoding="utf-8")
    return dict(out, made=True)
