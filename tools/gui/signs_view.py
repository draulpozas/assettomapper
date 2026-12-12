"""Direction signs for the GUI, without building: direction_signs.py --json over network.json and osm.json, run in
another process (it works on one map, like every script of tools/)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from pyproj import Transformer

import configio
from configio import ConfigError

TOOLS = Path(__file__).resolve().parents[1]
_CACHE: dict = {}


def _run(d: Path, mid: str, args: list[str]) -> dict:
    files = (d / "config.py", d / "network.json", d / "data/osm/osm.json")
    if not files[1].exists():
        raise ConfigError("no network.json yet: run network.py")
    if not files[2].exists():
        raise ConfigError("no data/osm/osm.json: download OSM first")
    key = (mid, str(d), tuple(args), tuple(f.stat().st_mtime for f in files))
    if key not in _CACHE:
        r = subprocess.run([sys.executable, str(TOOLS / "direction_signs.py"), "--map", mid, "--json", *args],
                           cwd=TOOLS.parent, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                           creationflags=0x4000 | 0x08000000 if os.name == "nt" else 0)      # BelowNormal, no window
        if r.returncode:
            raise ConfigError("direction_signs.py failed: " + (r.stderr or r.stdout).strip()[-600:])
        if len(_CACHE) > 40:
            _CACHE.clear()
        _CACHE[key] = json.loads(r.stdout.strip().splitlines()[-1])
    return _CACHE[key]


def info(d: Path, mid: str, body: dict) -> dict:
    """Junctions with signs for the towns of body['towns'] (default: DIRECTION_TOWNS of the config), in lat/lon; with
    body['candidates'] also the towns that could be chosen."""
    src, ns = configio.load(d / "config.py")
    stmts = configio.scan(src)
    saved = [str(t) for t in (ns.get("DIRECTION_TOWNS") or [])]
    towns = body.get("towns")
    towns = saved if towns is None else [str(t) for t in towns]
    inv = Transformer.from_crs(ns["CRS"], "EPSG:4326", always_xy=True)

    def ll(q):
        lon, lat = inv.transform(q[0], q[1])
        return [round(float(lat), 6), round(float(lon), 6)]

    res = _run(d, mid, ["--towns", json.dumps(towns, ensure_ascii=False)])
    out = dict(saved=saved, towns=towns, in_file="DIRECTION_TOWNS" in ns, log=res["log"],
               editable=not ("DIRECTION_TOWNS" in ns and ("DIRECTION_TOWNS" not in stmts or not stmts["DIRECTION_TOWNS"].plain)),
               junctions=[dict(ll=ll(j["utm"]), ring=j["ring"],
                               branches=[dict(ref=b["ref"], dests=b["dests"], way=[ll(q) for q in b["way"]])
                                         for b in j["branches"]]) for j in res["junctions"]])
    if body.get("candidates"):
        c = _run(d, mid, ["--candidates"])
        out["candidates"] = [dict(t, ll=ll(t["utm"])) for t in c["towns"]]
    return out
