"""Checks the test map drawn in an .osm: the answers to the Overpass queries (providers/osm_file.py), the relief of its tags
(scene_osm.py), and that a road drawn in a copy of maps/testbed/testbed.osm, as JOSM saves it, reaches the network with
nothing else changed. In a temporary workspace; builds nothing, downloads nothing.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_scene.py       (about 30 seconds)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

TOOLS = Path(__file__).resolve().parent
TESTBED = TOOLS.parent / "maps" / "testbed"
sys.path.insert(0, str(TOOLS))
WS = Path(tempfile.mkdtemp(prefix="scene_"))
DIR = WS / "maps" / "testbed"
os.environ["ASSETTOMAPPER_WORKSPACE"] = str(WS)
sys.argv = [sys.argv[0], "--map", "testbed"]
bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")


SMALL = """<?xml version='1.0' encoding='UTF-8'?>
<osm version='0.6' upload='never' generator='JOSM'>
  <node id='-1' lat='1.0' lon='1.0'><tag k='barrier' v='gate' /></node>
  <node id='-2' lat='1.0' lon='3.0' />
  <node id='-3' lat='3.0' lon='3.0' />
  <node id='-4' lat='3.0' lon='1.0' />
  <node id='-5' lat='9.0' lon='9.0'><tag k='place' v='village' /><tag k='synth' v='hill' /></node>
  <node id='-6' action='delete' lat='2.0' lon='2.0'><tag k='place' v='village' /></node>
  <way id='-7'><nd ref='-1' /><nd ref='-2' /><tag k='highway' v='primary_link' /><tag k='synth:width' v='5' /></way>
  <way id='-8'><nd ref='-2' /><nd ref='-3' /><nd ref='-4' /><nd ref='-1' /><tag k='highway' v='Primary' /></way>
  <relation id='-9'><member type='way' ref='-7' role='outer' /><member type='way' ref='-8' role='outer' />
    <tag k='type' v='boundary' /><tag k='name' v='A' /></relation>
</osm>
"""


def queries(osm_file):
    f = WS / "small.osm"
    f.write_text(SMALL, encoding="utf-8")
    f = osm_file.File(f)
    ids = lambda q: [(e["type"], e["id"]) for e in f.answer(q)["elements"]]
    check(ids('way["highway"~"^(primary|primary_link)$"](0,0,5,5);out;') == [("way", 7)], "filter with a pattern")
    check(ids('way["highway"~"^primary",i](0,0,5,5);out;') == [("way", 7), ("way", 8)], "pattern without case")
    check(ids('way["highway"]["highway"!="Primary"](0,0,5,5);out;') == [("way", 7)], "two filters, one of them not equal")
    check(ids('way[!"highway"](0,0,5,5);out;') == [], "without a tag")
    check(ids('way["highway"](0.5,1.5,1.5,2.5);out;') == [("way", 7)], "a way that crosses the box with no node in it")
    check(ids('node["place"](0,0,10,10);out;') == [("node", 5)], "what was deleted in JOSM is not there")
    check(ids('(way["highway"](0,0,5,5);node["place"](0,0,10,10););out;') == [("node", 5), ("way", 7), ("way", 8)], "a union")
    check(ids('way["highway"="primary_link"](0,0,5,5)->.w;node(w.w)["barrier"="gate"];out;') == [("node", 1)], "nodes of a set of ways")
    check(ids('is_in(2.0,2.0)->.a;rel(pivot.a)["name"];out ids tags;') == [("relation", 9)], "areas with a point inside")
    check(ids("is_in(4.0,2.0)->.a;rel(pivot.a);out ids;") == [], "areas with it outside")
    e = f.answer('[out:json][timeout:9];way["highway"="primary_link"](0,0,5,5);out geom tags;')["elements"][0]
    check(e == dict(type="way", id=7, geometry=[dict(lat=1.0, lon=1.0), dict(lat=1.0, lon=3.0)], tags=dict(highway="primary_link")),
          "out geom tags: geometry, and no synth tags")
    e = f.answer("rel(9);out geom;")["elements"][0]
    check([len(m["geometry"]) for m in e["members"]] == [2, 4] and "members" not in f.answer("rel(9);out geom tags;")["elements"][0],
          "members of a relation: only without `tags`")
    for q in ('way["highway"](around:5,1,1);out;', "way.nothing;out;", 'way["highway"](0,0,5,5);out skel;', "foreach{};"):
        try:
            f.answer(q)
            check(False, f"must not be understood: {q}")
        except ValueError:
            check(True, f"says that it does not know {q}")


def draw():
    """The copy of testbed.osm with three more roads, as JOSM adds them (ids that go on downwards): one with a ref and heights, a
    street with only a name, and a track, which stays out. Returns the local points of the first one and its heights."""
    from pyproj import Transformer
    import mapcfg as M
    f = DIR / "testbed.osm"
    t = f.read_text(encoding="utf-8")
    import re
    last = max(int(v) for v in re.findall(r"id='-(\d+)'", t))
    T = Transformer.from_crs(M.CRS, "EPSG:4326", always_xy=True)
    body, nid = "", last

    def way(pts, tags, z=()):
        nonlocal body, nid
        refs = []
        for k, (x, y) in enumerate(pts):
            nid += 1; refs.append(nid)
            lon, lat = T.transform(x + M.WIN["x0"], y + M.WIN["y0"])
            ele = f"<tag k='ele' v='{z[k]}' />" if len(z) else ""
            body += f"  <node id='-{nid}' action='modify' visible='true' lat='{lat:.11f}' lon='{lon:.11f}'>{ele}</node>\n"
        nid += 1
        body += (f"  <way id='-{nid}' action='modify' visible='true'>" + "".join(f"<nd ref='-{r}' />" for r in refs)
                 + "".join(f"<tag k='{k}' v='{v}' />" for k, v in tags.items()) + "</way>\n")
    new, z = [(1000, 300), (1000, 220), (1000, 60)], [598.0, 604.0, 612.0]
    way(new, dict(highway="tertiary", ref="N-9", name="Carretera Nueva"), z)
    way([(900, 1000), (900, 1120), (880, 1240)], dict(highway="residential", name="Calle Nueva"))
    way([(1100, 1000), (1100, 1100)], dict(highway="track", name="Pista Nueva"))
    f.write_text(t.replace("</osm>", body + "</osm>"), encoding="utf-8")
    return new, z


def main():
    shutil.copytree(TESTBED, DIR, ignore=shutil.ignore_patterns("data", "build", "out", "__pycache__"))
    import mapcfg as M
    from providers import osm_file
    print("queries"); queries(osm_file)
    print("relief")
    before = json.loads((DIR / "network.json").read_text(encoding="utf-8"))
    head = (DIR / "testbed.osm").read_text(encoding="utf-8")[:300]
    check("upload='never'" in head, "testbed.osm is marked upload='never'")
    pts, z = draw()
    import scene_osm
    scene = scene_osm.Scene(M.SCENE_OSM)
    X, Y = np.meshgrid(np.arange(900, 1101, 5.0), np.arange(0, 401, 5.0))
    g, _, _ = scene.relief(X, Y, np.zeros(X.shape))
    at = lambda x, y: g[int(round(y / 5)), int(round((x - 900) / 5))]
    check(all(abs(at(*p) - v) < 0.3 for p, v in zip(pts, z)) and abs(at(1000, 140) - 608) < 0.3, "the ground goes up to the ele of a road")
    check(abs(at(1060, 60) - at(1100, 60)) < 1.0 < 612 - at(1100, 60), "and not far from it")
    print("a road drawn in JOSM")
    env = dict(os.environ, ASSETTOMAPPER_MAP="testbed", PYTHONIOENCODING="utf-8")
    code = "import sys; sys.path.insert(0, sys.argv.pop()); import synth_map as s; s.make_dem(); s.make_osm()"
    for cmd in (["-c", code, str(TOOLS)], [str(TOOLS / "network.py"), "--map", "testbed"]):
        r = subprocess.run([sys.executable, *cmd], env=env, capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            print(r.stdout[-2000:], r.stderr[-3000:])
        check(r.returncode == 0, f"{Path(cmd[0]).name if cmd[0] != '-c' else 'the data of the scene'} ends")
    net = json.loads((DIR / "network.json").read_text(encoding="utf-8"))
    names = {s["ref"] for s in net["strokes"]}
    check(names == {s["ref"] for s in before["strokes"]} | {"N-9", "Calle Nueva"}, f"the new roads are in the network, the track is not: {sorted(names)}")
    check((DIR / "config.py").read_bytes() == (TESTBED / "config.py").read_bytes(), "the config is the same")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(WS, ignore_errors=True)
    print("all right" if not bad else f"{bad} checks failed")
    sys.exit(bool(bad))
