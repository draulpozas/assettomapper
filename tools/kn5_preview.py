"""Previews of the compiled track rendered in Blender (without opening AC), to compare before and after.

Usage:  .venv\\Scripts\\python.exe tools\\kn5_preview.py [--map <id>] [--tag before] [--only view,view] [--kn5 <file>] [--views <json>] [--blender <exe>]
Reads the KN5 files of maps/<id>/build/track/<TRACK_ID>/, takes the visible meshes closer than RANGE m to each camera,
converts their diffuse textures to PNG and launches tools/blender_preview.py (EEVEE). Output:
maps/<id>/out/preview/<view>[_<tag>].png.
Cameras: PREVIEW_VIEWS in the config, name -> dict(pos=(x, y) UTM, h=m above the terrain, look=(x, y) UTM, lh=m above
the terrain of the target point, fov=degrees); without them, one at driver height at each layout of LAYOUTS.
It is an approximation (no GrassFX, no CSP shading, no lights): good for shapes, colours and repetitions.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

import kn5
import mapcfg as M

RANGE = 900.0
BLENDER = M.BLENDER                                   # "blender" from settings.json
ROOT = Path(__file__).resolve().parents[1]
W, H = M.WIN["w"], M.WIN["h"]


def views():
    if "--views" in sys.argv:                                     # cameras in a json (e.g. tools/sign_views.py)
        return json.loads(Path(sys.argv[sys.argv.index("--views") + 1]).read_text(encoding="utf-8"))
    v = getattr(M.C, "PREVIEW_VIEWS", None)
    if v:
        return v
    out = {}
    for k, L in M.C.LAYOUTS.items():
        out[k] = dict(pos=L["utm"], h=1.3, look=L["toward"], lh=1.3)
    return out


def with_rock(photo, mask, detail, mult):
    """Photo of a 1 km block with the large rock grain of rocks.py (the fine grains are too small to be seen in it)."""
    n = 2048
    photo = np.asarray(photo.convert("RGB").resize((n, n))).astype(np.float32)
    w = np.asarray(mask.convert("RGBA").resize((n, n)))[..., 2:3] / 255.0
    k = max(8, int(round(n / 1000 / mult)))                  # pixels per repetition
    d = np.asarray(detail.convert("L").resize((k, k), Image.BOX)).astype(np.float32)
    i = (np.arange(n) * (1000 / n) * mult % 1 * k).astype(int) % k
    d = (d / d.mean())[np.ix_(i, i)][..., None]
    return Image.fromarray(np.clip(photo * (1 - w + w * d), 0, 255).astype(np.uint8))


def main():
    tag = sys.argv[sys.argv.index("--tag") + 1] if "--tag" in sys.argv else ""
    only = set(sys.argv[sys.argv.index("--only") + 1].split(",")) if "--only" in sys.argv else None
    blender = sys.argv[sys.argv.index("--blender") + 1] if "--blender" in sys.argv else BLENDER
    V = {k: v for k, v in views().items() if only is None or k in only}
    tmp = M.BUILD / "preview_tmp"
    (tmp / "tex").mkdir(parents=True, exist_ok=True)
    fresh = set()                                                  # textures already converted in this pass
    # cameras in Blender coordinates: x east, y north, z up, origin at the centre of the window
    cams = {}
    for k, v in V.items():
        p = np.array(v["pos"], float) - (M.WIN["x0"] + W / 2, M.WIN["y0"] + H / 2)
        q = np.array(v["look"], float) - (M.WIN["x0"] + W / 2, M.WIN["y0"] + H / 2)
        cams[k] = dict(pos=p.tolist(), h=v.get("h", 1.3), look=q.tolist(), lh=v.get("lh", v.get("h", 1.3)),
                       fov=v.get("fov", 60.0), z=v.get("z"), lz=v.get("lz"))     # z, lz: absolute heights (tunnels)
    centres = np.array([c["pos"] for c in cams.values()])
    meshes, mats, texs = {}, {}, {}
    if "--kn5" in sys.argv:                                       # another KN5 (e.g. a reference copy)
        files = [Path(sys.argv[sys.argv.index("--kn5") + 1])]
    else:
        files = [f for f in sorted(M.TRACK_BUILD.glob("*.kn5")) if "spawn" not in f.name]
    for f in files:
        k = kn5.read(f)
        tex_by_name = {t.name: t for t in k.textures}
        for nd in k.root.walk():
            if nd.cls != 2 or not nd.visible or not getattr(nd, "renderable", True) or nd.vertices is None:
                continue
            p = nd.vertices["pos"].astype(np.float64)
            xy = np.column_stack([p[:, 0], -p[:, 2]])                 # KN5 X = east, Z = south
            c = xy.mean(0); r = np.linalg.norm(xy - c, axis=1).max()
            if np.linalg.norm(centres - c, axis=1).min() > RANGE + r:
                continue
            m = k.materials[nd.material]
            mk = f"{f.stem}:{m.name}"
            if mk not in mats:
                tx = next((t for s, _, t in m.textures if s == "txDiffuse"), None)
                png = None
                if tx and tx in tex_by_name:
                    png = tmp / "tex" / (Path(tx).stem + ".png")
                    if png not in fresh:                     # always from this KN5 (same names, other content)
                        fresh.add(png)
                        try:
                            from io import BytesIO
                            im = Image.open(BytesIO(tex_by_name[tx].data))
                            tn = {s: n for s, _, n in m.textures}
                            mb = m.props.get("multB", (0.0,))[0]
                            if 0 < mb < 0.1 and tn.get("txMask") in tex_by_name and tn.get("txDetailB") in tex_by_name:
                                im = with_rock(im, *(Image.open(BytesIO(tex_by_name[tn[s]].data)) for s in ("txMask", "txDetailB")), mb)
                            im.save(png)
                        except Exception as e:                       # format PIL cannot read
                            print("texture not read", tx, e); png = None
                ks = {n: v[0] for n, v in m.props.items()}
                mats[mk] = dict(name=m.name, shader=m.shader, alpha=bool(m.alpha_tested or m.blend), blend=bool(m.blend), tex=str(png) if png else None,
                                diffuse=ks.get("ksDiffuse", 0.6), ambient=ks.get("ksAmbient", 0.4),
                                emissive=ks.get("ksEmissive", 0.0), mult=ks.get("diffuseMult", 1.0),
                                uvmult=ks.get("txDiffuse_mult", 1.0) if "txDiffuse_mult" in ks else 1.0)
            pos = np.column_stack([p[:, 0], -p[:, 2], p[:, 1]]).astype(np.float32)
            nrm = nd.vertices["normal"].astype(np.float32)
            nrm = np.column_stack([nrm[:, 0], -nrm[:, 2], nrm[:, 1]])
            uv = nd.vertices["uv"].astype(np.float32)
            tri = nd.indices.reshape(-1, 3).astype(np.int64)
            lst = meshes.setdefault(mk, [])
            lst.append((pos, nrm, uv, tri))
    arrays, man = {}, dict(materials={}, cams=cams)
    for i, (mk, lst) in enumerate(meshes.items()):
        off = np.cumsum([0] + [len(a[0]) for a in lst[:-1]])
        arrays[f"p{i}"] = np.concatenate([a[0] for a in lst]); arrays[f"n{i}"] = np.concatenate([a[1] for a in lst])
        arrays[f"u{i}"] = np.concatenate([a[2] for a in lst])
        arrays[f"t{i}"] = np.concatenate([a[3] + o for a, o in zip(lst, off)]).astype(np.int32)
        man["materials"][str(i)] = mats[mk]
    np.savez(tmp / "scene.npz", **arrays)
    # terrain height under each camera: Blender sets it with a ray against the scene
    out = M.OUT / "preview"; out.mkdir(parents=True, exist_ok=True)
    man["out"] = str(out); man["tag"] = tag
    (tmp / "scene.json").write_text(json.dumps(man, indent=1), encoding="utf-8")
    nv = sum(len(a) for k_, a in arrays.items() if k_[0] == "p")
    print(f"{len(meshes)} materials, {nv / 1e6:.2f} M vertices; rendering {len(cams)} views in Blender...")
    r = subprocess.run([blender, "-b", "--factory-startup", "-P", str(ROOT / "tools" / "blender_preview.py"), "--",
                        str(tmp / "scene.json"), str(tmp / "scene.npz")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    for ln in r.stdout.splitlines():
        if ln.startswith("PREVIEW") or "Error" in ln or "Traceback" in ln:
            print(ln)
    if r.returncode != 0:
        print(r.stdout[-3000:], r.stderr[-3000:])
        raise SystemExit("Blender failed")


if __name__ == "__main__":
    main()
