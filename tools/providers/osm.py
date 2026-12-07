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

# servidores de Overpass: se prueba el siguiente en cada reintento (el principal da a menudo 502 / 504)
DEFAULT_URLS = ["https://overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
                "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
URLS = list(getattr(M.C, "OVERPASS_URLS", None) or DEFAULT_URLS)
URL = URLS[0]


def bbox(margin):
    """(sur, oeste, norte, este) en grados que cubre la ventana + margen (m)."""
    w = M.WIN
    tr = M.to_lonlat()
    xs = (w["x0"] - margin, w["x0"] + w["w"] + margin)
    ys = (w["y0"] - margin, w["y0"] + w["h"] + margin)
    pts = [tr.transform(x, y) for x in xs for y in ys]
    lon = [p[0] for p in pts]; lat = [p[1] for p in pts]
    return f"{min(lat):.4f},{min(lon):.4f},{max(lat):.4f},{max(lon):.4f}"


def fetch(query, out):
    if out.exists():
        print(f"{out.name}: ya está ({out.stat().st_size / 1e6:.1f} MB)")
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
        except Exception as e:                       # Overpass limita la carga: esperar y reintentar
            print(f"  reintento {attempt + 1}: {e}", flush=True)
            time.sleep(30 * (attempt + 1))
    else:
        raise SystemExit(f"no se pudo descargar {out.name} de Overpass")
    out.write_bytes(raw)
    print(f"{out.name}: {len(d['elements'])} elementos, {len(raw) / 1e6:.1f} MB")
