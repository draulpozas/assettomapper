"""Where the maps are: the mapper's folder and the workspace (folder that holds maps/).

The mapper (this repository: code, assets, fonts, template) and the maps can live in different folders. The
workspace is, in this order:
  1. the environment variable ASSETTOMAPPER_WORKSPACE=<folder>;
  2. "workspace" in settings.json (root of this repository);
  3. this repository.
Maps are looked for in <workspace>/maps/<id>/; a map that is not there but is in this repository's maps/ (the
template, banco_pruebas) is taken from here, so the test map keeps working with a workspace set.

Imports nothing of the map: mapcfg.py, new_map.py, migrate_config.py, rebuild.ps1 and build_registry.py use it.
As a script it prints what rebuild.ps1 needs:
    .venv\\Scripts\\python.exe tools\\workspace.py [<map id>]
    -> line 1: workspace; line 2: folder of the map (if an id is given)
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def settings() -> dict:
    """settings.json of this PC (copy of settings.example.json; not in git), or {}."""
    f = ROOT / "settings.json"
    return json.loads(f.read_text(encoding="utf-8-sig")) if f.exists() else {}


def _workspace() -> Path:
    w = os.environ.get("ASSETTOMAPPER_WORKSPACE") or settings().get("workspace")
    return Path(w).resolve() if w else ROOT


WORKSPACE = _workspace()
MAPS = WORKSPACE / "maps"


def map_dir(map_id: str) -> Path:
    """Folder of a map: <workspace>/maps/<id>, or this repository's maps/<id> if only that one exists."""
    d = MAPS / map_id
    if not (d / "config.py").exists() and (ROOT / "maps" / map_id / "config.py").exists():
        return ROOT / "maps" / map_id
    return d


if __name__ == "__main__":
    print(WORKSPACE)
    if len(sys.argv) > 1:
        print(map_dir(sys.argv[1]))
