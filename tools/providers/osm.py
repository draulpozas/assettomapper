"""OpenStreetMap through the Overpass API.

The list of servers can be set per map with OVERPASS_URLS = [url, ...] in config.py (default: the public ones below);
each retry uses the next server in the list.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request

import mapcfg as M

# Overpass servers: the next one is tried on each retry (the main one often gives 502 / 504)
CREDIT = "Roads, land use and buildings © OpenStreetMap contributors (ODbL)"      # required by the ODbL
DEFAULT_URLS = ["https://overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
                "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
URLS = list(getattr(M.C, "OVERPASS_URLS", None) or DEFAULT_URLS)
URL = URLS[0]


def bbox(margin):
    """(south, west, north, east) in degrees covered by the window + margin (m)."""
    w = M.WIN
    tr = M.to_lonlat()
    xs = (w["x0"] - margin, w["x0"] + w["w"] + margin)
    ys = (w["y0"] - margin, w["y0"] + w["h"] + margin)
    pts = [tr.transform(x, y) for x in xs for y in ys]
    lon = [p[0] for p in pts]; lat = [p[1] for p in pts]
    return f"{min(lat):.4f},{min(lon):.4f},{max(lat):.4f},{max(lon):.4f}"


def fetch(query, out):
    if out.exists():
        print(f"{out.name}: already there ({out.stat().st_size / 1e6:.1f} MB)")
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".overpassql").write_text(query, encoding="utf-8")
    data = urllib.parse.urlencode({"data": query}).encode()
    for attempt in range(8):
        try:
            req = urllib.request.Request(URLS[attempt % len(URLS)], data=data, headers={"User-Agent": "AssettoMapper-osm-tool/0.1"})
            raw = urllib.request.urlopen(req, timeout=300).read()
            d = json.loads(raw)
            break
        except Exception as e:                       # Overpass limits the load: wait and retry
            print(f"  retry {attempt + 1}: {e}", flush=True)
            time.sleep(30 * (attempt + 1))
    else:
        raise SystemExit(f"could not download {out.name} from Overpass")
    out.write_bytes(raw)
    print(f"{out.name}: {len(d['elements'])} elements, {len(raw) / 1e6:.1f} MB")
