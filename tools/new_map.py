"""Crea un mapa nuevo en maps/<id>/ a partir de maps/_template/config.py.

Uso:  .venv\\Scripts\\python.exe tools\\new_map.py <id> --center <lat> <lon> --size <ancho_km> <alto_km>
                                                [--name "Nombre"] [--crs EPSG:258xx] [--activate]
  <id>      nombre de carpeta y de pista en AC (minúsculas, sin espacios: p. ej. picos_europa)
  --center  centro de la ventana en grados (como lo da Google Maps: lat, lon)
  --size    tamaño de la ventana en km (p. ej. 27 x 13)
  --crs     por defecto el huso UTM ETRS89 que corresponde a la longitud (25829 / 25830 / 25831)
  --activate  deja el mapa como activo en maps/active.txt

Mapa lineal (modo pasillo, una carretera concreta):
       new_map.py <id> --route <lat> <lon> <lat> <lon> [<lat> <lon> ...] [--margin <km>] [--name "..."] [--activate]
  --route   puntos del tramo (al menos salida y llegada; añadir puntos intermedios si la carretera hace curvas
            grandes): la ventana es el rectángulo que los encierra más --margin km (2 por defecto), en km enteros,
            y la config sale con CORRIDOR activado
Después: fetch_osm, fetch_mdt05, fetch_pnoa, candidates_map (elegir vías), network... (ver CLAUDE.md).
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
# ASSETTOMAPPER_WORKSPACE=<carpeta>: el mapa se crea en <carpeta>/maps/ (como en mapcfg.py); la plantilla es la de este repo
WORKSPACE = Path(os.environ["ASSETTOMAPPER_WORKSPACE"]).resolve() if os.environ.get("ASSETTOMAPPER_WORKSPACE") else ROOT
MAPS = WORKSPACE / "maps"


def arg(name, n):
    if name not in sys.argv:
        return None
    i = sys.argv.index(name)
    vals = sys.argv[i + 1:i + 1 + n]
    if len(vals) < n:
        raise SystemExit(f"{name} necesita {n} valores")
    return vals


def main():
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        raise SystemExit(__doc__)
    mid = sys.argv[1]
    if not re.fullmatch(r"[a-z0-9_]+", mid):
        raise SystemExit("el id solo puede tener minúsculas, números y _")
    d = MAPS / mid
    if (d / "config.py").exists():
        raise SystemExit(f"{d} ya existe")
    route = None
    if "--route" in sys.argv:
        i = sys.argv.index("--route") + 1
        vals = []
        while i < len(sys.argv) and re.fullmatch(r"-?\d+(\.\d+)?", sys.argv[i]):
            vals.append(float(sys.argv[i])); i += 1
        if len(vals) < 4 or len(vals) % 2:
            raise SystemExit("--route necesita al menos dos puntos: <lat> <lon> <lat> <lon> ...")
        route = np.array(vals).reshape(-1, 2)          # (lat, lon)
        lat, lon = route[:, 0].mean(), route[:, 1].mean()
    else:
        c, s = arg("--center", 2), arg("--size", 2)
        if not c or not s:
            raise SystemExit("faltan --center <lat> <lon> y --size <ancho_km> <alto_km> (o --route)")
        lat, lon = float(c[0]), float(c[1])
        w, h = float(s[0]) * 1000, float(s[1]) * 1000
    crs = (arg("--crs", 1) or [None])[0]
    if crs is None:
        zone = int((lon + 180) // 6) + 1
        crs = f"EPSG:258{zone:02d}"
    from pyproj import Transformer
    tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    if route is not None:
        margin = float((arg("--margin", 1) or [2.0])[0]) * 1000
        xs, ys = tr.transform(route[:, 1], route[:, 0])
        bx0, by0 = min(xs) - margin, min(ys) - margin
        w = float(np.ceil((max(xs) + margin - bx0) / 1000) * 1000)
        h = float(np.ceil((max(ys) + margin - by0) / 1000) * 1000)
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        x0, y0 = round(cx - w / 2), round(cy - h / 2)
    else:
        x, y = tr.transform(lon, lat)
        x0, y0 = round(x - w / 2), round(y - h / 2)
    name = (arg("--name", 1) or [mid.replace("_", " ").title()])[0]
    t = (ROOT / "maps" / "_template" / "config.py").read_text(encoding="utf-8")
    for k, v in {"ID": mid, "NAME": name, "CRS": crs, "X0": f"{x0:.1f}", "Y0": f"{y0:.1f}",
                 "W": f"{w:.1f}", "H": f"{h:.1f}",
                 "CORRIDOR": "dict(detail=500.0, mid=1500.0, far_px=256, wall=None)" if route is not None else "None"}.items():
        t = t.replace("{{" + k + "}}", v)
    for sub in ("covers", "data", "build", "out"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    (d / "config.py").write_text(t, encoding="utf-8")
    if "--activate" in sys.argv:
        (MAPS / "active.txt").write_text(mid + "\n", encoding="utf-8")
    if route is not None:
        print("modo pasillo; puntos del tramo en UTM (para SEGMENT / LAYOUTS): "
              + ", ".join(f"({x:.0f}, {y:.0f})" for x, y in zip(xs, ys)))
    print(f"creado {d} ({crs}, esquina SO {x0:.0f}, {y0:.0f}, {w / 1000:.1f} x {h / 1000:.1f} km)"
          + (" — mapa activo" if "--activate" in sys.argv else f" — usa --map {mid}"))


if __name__ == "__main__":
    main()
