"""Mapa activo y rutas de trabajo.

Cada mapa vive en maps/<id>/ (ver maps/README.md):
    config.py        lo propio del mapa (ventana, vías, marcas, bucle de IA, salidas, vegetación...)
    network.json     red vial generada por network.py (editable)
    covers/          portadas de las salidas (<salida>.jpg)
    data/            descargas: osm/, pnoa/, dem/ (no va a git)
    build/           intermedios y la pista compilada (no va a git)
    out/             imágenes de diagnóstico (no va a git)
Lo compartido entre mapas está en assets/ (texturas CC0, modelos de Poly Haven, sprites de árboles).

Mapa activo: argumento --map <id>, o variable de entorno ASSETTOMAPPER_MAP, o maps/active.txt.
Espacio de trabajo: por defecto los mapas están en maps/ de este repo; con la variable de entorno
ASSETTOMAPPER_WORKSPACE=<carpeta> se usan los de <carpeta>/maps/ (assets/ sigue siendo el de este repo).
Ajustes de cada PC: settings.json en la raíz (copia de settings.example.json; no va a git):
    ac_root   instalación de AC (la variable de entorno AC_ROOT tiene prioridad)
    blender   ejecutable de Blender 4.2 (vistas previas y sprites; opcional)
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = Path(os.environ["ASSETTOMAPPER_WORKSPACE"]).resolve() if os.environ.get("ASSETTOMAPPER_WORKSPACE") else ROOT
MAPS = WORKSPACE / "maps"
ASSETS = ROOT / "assets"
CC0 = ASSETS / "cc0"                 # texturas de ambientCG
POLYHAVEN = ASSETS / "polyhaven"     # modelos de árboles
SPRITES = ASSETS / "sprites"         # renders de los árboles (blender_sprites.py)
FONT = str(ROOT / "fonts" / "LiberationSans-Bold.ttf")   # letra de señales y carteles (SIL OFL 1.1)


def _map_id() -> str:
    if "--map" in sys.argv:
        i = sys.argv.index("--map")
        if i + 1 >= len(sys.argv):
            raise SystemExit("--map necesita el id del mapa (carpeta de maps/)")
        return sys.argv[i + 1]
    if os.environ.get("ASSETTOMAPPER_MAP"):
        return os.environ["ASSETTOMAPPER_MAP"]
    f = MAPS / "active.txt"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    raise SystemExit("no hay mapa activo: usa --map <id> o escribe el id en maps/active.txt")


MAP_ID = _map_id()
DIR = MAPS / MAP_ID
if not (DIR / "config.py").exists():
    raise SystemExit(f"no existe {DIR / 'config.py'} (crea el mapa con tools/new_map.py)")
_spec = importlib.util.spec_from_file_location(f"map_{MAP_ID}", DIR / "config.py")
C = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(C)

# config options renamed in the English translation: the old name still works for one version, with a note
# (tools/migrate_config.py rewrites a config with the new names)
RENAMED = {"TALUD": "SLOPES"}
for _old, _new in RENAMED.items():
    if hasattr(C, _old):
        if not hasattr(C, _new):
            setattr(C, _new, getattr(C, _old))
        print(f"note: config option {_old} is now {_new} (the old name will be removed in the next version; "
              f"tools/migrate_config.py --map {MAP_ID} renames it)", file=sys.stderr)

# rutas del mapa
DATA = DIR / "data"
OSM_REAL = DATA / "osm" / "osm.json"             # vías, usos del suelo, pueblos, cumbres (fetch_osm.py)
# con vías inventadas (SYNTH_ROADS, tools/synth_roads.py) todo el código lee la copia con ellas añadidas
OSM = DATA / "osm" / ("osm_synth.json" if getattr(C, "SYNTH_ROADS", None) else "osm.json")
OSM_BUILDINGS = DATA / "osm" / "buildings.json"  # edificios y zonas residenciales (fetch_osm.py)
PNOA = DATA / "pnoa"                             # ortofoto por bloques de 1 km (fetch_pnoa.py)
DEM = DATA / "dem"                               # MDT05 de la ventana + 1 km (fetch_mdt05.py)
DEM_NPY = DEM / "mdt05.npy"                      # fila 0 = sur
DEM_META = DEM / "mdt05_meta.json"               # x0, y0 = centro del píxel SO; res; shape
NETWORK = DIR / "network.json"
COVERS = DIR / "covers"
OUT = DIR / "out"
BUILD = DIR / "build"
TRACK_BUILD = BUILD / "track" / C.TRACK_ID       # pista lista para copiar a AC
WIN = dict(C.WINDOW)
CRS = C.CRS

# ajustes de este PC (settings.json): instalación de AC y Blender
_settings = json.loads((ROOT / "settings.json").read_text(encoding="utf-8")) if (ROOT / "settings.json").exists() else {}
AC_ROOT = Path(os.environ.get("AC_ROOT", _settings.get("ac_root", r"C:\Program Files (x86)\Steam\steamapps\common\assettocorsa")))
BLENDER = _settings.get("blender", r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe")
AC_TRACKS = AC_ROOT / "content" / "tracks"
AC_BACKGROUNDS = AC_ROOT / "extension" / "backgrounds"

OUT.mkdir(parents=True, exist_ok=True)


def network() -> dict:
    """Red vial del mapa (network.json); la ventana sale de config.py."""
    if not NETWORK.exists():
        raise SystemExit(f"falta {NETWORK}: ejecuta tools/network.py --map {MAP_ID}")
    return json.loads(NETWORK.read_text(encoding="utf-8"))


_SP_NAME = None


def osm_ref(tags) -> str:
    """ref de una vía de OSM (la primera si hay varias); si no tiene y su nombre es «Strada provinciale N» (Italia,
    tramos a los que OSM no puso ref), SPN."""
    global _SP_NAME
    ref = tags.get("ref", "").split(";")[0].strip()
    if not ref and tags.get("name"):
        if _SP_NAME is None:
            import re
            _SP_NAME = re.compile(r"^strada provinciale\s+(\d+\s*[a-z]*)$", re.I)
        m = _SP_NAME.match(tags["name"].strip())
        if m:
            ref = "SP" + m.group(1).replace(" ", "")
    return ref


def to_utm():
    """Transformador lon/lat -> CRS del mapa (always_xy)."""
    from pyproj import Transformer
    return Transformer.from_crs("EPSG:4326", CRS, always_xy=True)


def to_lonlat():
    from pyproj import Transformer
    return Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)
