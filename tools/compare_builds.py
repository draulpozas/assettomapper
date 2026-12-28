"""Tells whether two builds of a map are the same, file by file, and inside the KN5 which meshes, materials and textures are not.

For a change of the code that should not alter the result (faster code, a refactor): build, save the state, change the code,
build again and compare. The version of the mapper written in ui_track.json does not count.

Usage:  .venv\\Scripts\\python.exe tools\\compare_builds.py --map <id> --save before
        .venv\\Scripts\\python.exe tools\\compare_builds.py --map <id> --against before
Reads:  maps/<id>/build/track/<TRACK_ID>/
Writes: maps/<id>/out/build_<tag>.json (--save). --against ends with exit code 1 if anything is different.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import kn5

VERSION = re.compile(r"(AssettoMapper, \w+) [^\s\"]+")     # build_track.UI_TEXT: "... AssettoMapper, version 0.4.0-2-g0458b53."


def digest(*parts) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(p if isinstance(p, bytes) else repr(p).encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()[:16]


def inside(path) -> dict:
    """{"mesh NAME" | "material NAME" | "texture NAME": digest} of a KN5."""
    k = kn5.read(path)
    out = {}

    def put(key, value):                                  # names can repeat
        name, n = key, 2
        while key in out:
            key = f"{name} #{n}"; n += 1
        out[key] = value
    for t in k.textures:
        put(f"texture {t.name}", digest(t.data))
    for m in k.materials:
        put(f"material {m.name}", digest(m.shader, m.blend, m.alpha_tested, m.depth_mode, m.props, m.textures))
    for n in k.root.walk():
        if n.cls == 2:                                    # the material by its name: its number changes when another one comes before
            put(f"mesh {n.name}", digest(n.vertices.tobytes(), n.indices.tobytes(), k.materials[n.material].name, n.cast_shadows,
                                         n.visible, n.transparent, n.layer, n.lod_in, n.lod_out, n.renderable))
    return out


def snapshot(folder: Path) -> dict:
    """{relative path: {"file": digest, "inside": inside() of a KN5}} of a built track."""
    out = {}
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        data = f.read_bytes()
        if f.name == "ui_track.json":
            data = VERSION.sub(r"\1", data.decode("utf-8")).encode("utf-8")
        got = out[f.relative_to(folder).as_posix()] = {"file": digest(data)}
        del data
        if f.suffix == ".kn5":
            got["inside"] = inside(f)
    return out


def differences(a: dict, b: dict) -> list[str]:
    """Lines that say what is different from a to b."""
    out = []
    for f in sorted(set(a) | set(b)):
        if f not in b or f not in a:
            out.append(f"{f}: {'missing' if f not in b else 'new'}")
        elif a[f]["file"] != b[f]["file"]:
            out.append(f"{f}: different")
            u, v = a[f].get("inside"), b[f].get("inside")
            if u is None or v is None:
                continue
            for word, keys in (("missing", [k for k in u if k not in v]), ("new", [k for k in v if k not in u]),
                               ("changed", [k for k in u if k in v and u[k] != v[k]])):
                out += [f"    {word}: {k}" for k in keys[:20]]
                if len(keys) > 20:
                    out.append(f"    {word}: and {len(keys) - 20} more")
            if u == v:
                out.append("    the same meshes, materials and textures, in another order or in other groups")
    return out


def main():
    ap = argparse.ArgumentParser(description="Tells whether two builds of a map are the same.")
    ap.add_argument("--map", help="map id")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--save", metavar="TAG", help="save the state of the current build as TAG")
    g.add_argument("--against", metavar="TAG", help="compare the current build with the state saved as TAG")
    a = ap.parse_args()
    import mapcfg as M                                    # reads --map
    if not M.TRACK_BUILD.is_dir():
        raise SystemExit(f"{M.MAP_ID} has no built track ({M.TRACK_BUILD}): build it first")
    f = M.OUT / f"build_{a.save or a.against}.json"
    if a.against and not f.exists():
        raise SystemExit(f"{f} does not exist: save it first with --save {a.against}")
    now = snapshot(M.TRACK_BUILD)
    if a.save:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(now, indent=0), encoding="utf-8")
        print(f"{len(now)} files saved in {f}")
        return
    diff = differences(json.loads(f.read_text(encoding="utf-8")), now)
    print("\n".join(diff) if diff else f"the same build: {len(now)} files")
    raise SystemExit(1 if diff else 0)


if __name__ == "__main__":
    main()
