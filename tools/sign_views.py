"""Vistas de cerca de las señales colocadas, renderizadas desde el KN5 compilado (sin abrir AC).

Uso:  .venv\\Scripts\\python.exe tools\\sign_views.py [--map <id>] [--tag x] [--kinds curve_r,town,chev_l:it,...] [--mount wall,deck] [--n 1]
Lee maps/<id>/out/senales.json (lo escribe build_track.py), elige n señales de cada clase y pone dos cámaras por
señal: de frente (desde donde llega el conductor) y por detrás en oblicuo (reverso y poste). Renderiza con
kn5_preview.py y junta las vistas en maps/<id>/out/senales_3d[_<tag>].png.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import mapcfg as M

ROOT = Path(__file__).resolve().parents[1]


def main():
    tag = sys.argv[sys.argv.index("--tag") + 1] if "--tag" in sys.argv else ""
    n = int(sys.argv[sys.argv.index("--n") + 1]) if "--n" in sys.argv else 1
    kinds = sys.argv[sys.argv.index("--kinds") + 1].split(",") if "--kinds" in sys.argv else None
    f = M.OUT / "signs.json"
    if not f.exists() and (M.OUT / "senales.json").exists():     # written by builds before the English names
        f = M.OUT / "senales.json"
    rows = json.loads(f.read_text(encoding="utf-8"))
    pick, seen = [], {}
    mounts = sys.argv[sys.argv.index("--mount") + 1].split(",") if "--mount" in sys.argv else None
    rows = [r for r in rows if mounts is None or r.get("mount") in mounts]
    for r in rows:
        kind = r["key"].split(":")[0] if kinds is None else next((k for k in kinds if r["key"].startswith(k)), None)
        if kind is not None and seen.get(kind, 0) < n:
            seen[kind] = seen.get(kind, 0) + 1
            pick.append(r)
    views = {}
    for k, r in enumerate(pick):
        P = np.array([r["x"], r["y"]]); f = np.array([r["fx"], r["fy"]]); rt = np.array([-f[1], f[0]])
        big = r["key"].split(":")[0] in ("town", "townend")
        d = 9.0 + 3.0 * r.get("w", 0) if big or r.get("w") else 7.0      # carteles de región: más lejos
        views[f"s{k:02d}_frente"] = dict(pos=(P + f * d - rt * 1.0).tolist(), h=1.8, look=P.tolist(), lh=2.0, fov=40)
        views[f"s{k:02d}_detras"] = dict(pos=(P - f * 4.5 - rt * 2.5).tolist(), h=1.8, look=P.tolist(), lh=1.8, fov=50)
        if r.get("mount"):                    # en túnel o puente: cotas absolutas (el terreno queda encima / debajo)
            for v in (views[f"s{k:02d}_frente"], views[f"s{k:02d}_detras"]):
                v.update(z=r["z"] + 1.3, lz=r["z"] + 2.2)
    vf = M.BUILD / "sign_views.json"
    vf.write_text(json.dumps(views), encoding="utf-8")
    py = sys.executable
    cmd = [py, str(ROOT / "tools" / "kn5_preview.py"), "--map", M.MAP_ID, "--views", str(vf)] + (["--tag", tag] if tag else [])
    subprocess.run(cmd, check=True)
    # hoja de contacto: una fila por señal (frente | detrás)
    tw = 640
    imgs = []
    for k, r in enumerate(pick):
        row = []
        for side in ("frente", "detras"):
            f = M.OUT / "preview" / (f"s{k:02d}_{side}" + (f"_{tag}" if tag else "") + ".png")
            im = Image.open(f).convert("RGB")
            row.append(im.resize((tw, int(im.height * tw / im.width))))
        imgs.append((r["key"], row))
    th = imgs[0][1][0].height
    sheet = Image.new("RGB", (2 * tw, (th + 28) * len(imgs)), (255, 255, 255))
    d = ImageDraw.Draw(sheet); font = ImageFont.truetype(M.FONT, 18)
    for j, (key, row) in enumerate(imgs):
        y = j * (th + 28)
        d.text((8, y + 4), key, font=font, fill=(0, 0, 0))
        for i, im in enumerate(row):
            sheet.paste(im, (i * tw, y + 28))
    out = M.OUT / (f"signs_3d_{tag}.png" if tag else "signs_3d.png")
    sheet.save(out)
    print(out)


if __name__ == "__main__":
    main()
