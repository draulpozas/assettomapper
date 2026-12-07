"""Descarga la ortofoto PNOA (IGN, CC-BY 4.0 scne.es) por bloques de 1 km de la ventana (+1 km de margen).

Uso:  .venv\\Scripts\\python.exe tools\\fetch_pnoa.py [--map <id>]
Salida: maps/<id>/data/pnoa/blk_<bx>_<by>.jpg   (bx, by en km locales desde la esquina SO de la ventana)
Dentro de la ventana: 2048 px (0,49 m/px). Anillo exterior: 512 px (1,95 m/px).
Modo pasillo (CORRIDOR en la config, ver corridor.py): la resolución de cada bloque va por distancia a las vías de
network.json (2048 / 1024 / CORRIDOR["far_px"]), así que hay que ejecutar network.py antes.
Fuente: ORTHO en la config (por defecto PNOA del IGN); las fuentes están en tools/providers/ortho.py.
"""
import time

import corridor
import mapcfg as _M
from providers import ortho as _P

OUT = _M.PNOA
_W = _M.WIN
X0, Y0 = int(_W["x0"]), int(_W["y0"])
NBX, NBY = int(-(-_W["w"] // 1000)), int(-(-_W["h"] // 1000))


def fetch(bx, by):
    f = OUT / f"blk_{bx}_{by}.jpg"
    inside = 0 <= bx < NBX and 0 <= by < NBY
    if corridor.ON:
        n = corridor.block_px(bx, by, inside)
    else:                                               # área: 2048 dentro, 512 fuera; todo mar: SEA_PX
        n = corridor.SEA_PX if corridor.sea_frac(bx, by) >= 0.995 else 2048 if inside else 512
    if f.exists() and f.stat().st_size > 2000:
        from PIL import Image
        try:
            if Image.open(f).size[0] >= n:
                return "ya"
        except Exception:
            pass
    x0, y0 = X0 + bx * 1000, Y0 + by * 1000
    for attempt in range(5):
        try:
            data = _P.block(x0, y0, n)
            tmp = f.with_suffix(".part"); tmp.write_bytes(data); tmp.replace(f)
            return "nuevo"
        except Exception as e:
            time.sleep(3 * (attempt + 1))
    return "fallo"


def main():
    from concurrent.futures import ThreadPoolExecutor
    OUT.mkdir(parents=True, exist_ok=True)
    todo = [(bx, by) for by in range(-1, NBY + 1) for bx in range(-1, NBX + 1)]
    if _P.needs_match():
        _P.colour_match()
    res = {}
    if True:                                            # resumen de resoluciones
        px = [corridor.block_px(bx, by, 0 <= bx < NBX and 0 <= by < NBY) if corridor.ON else
              corridor.SEA_PX if corridor.sea_frac(bx, by) >= 0.995 else 2048 if 0 <= bx < NBX and 0 <= by < NBY else 512
              for bx, by in todo]
        print((corridor.summary() if corridor.ON else "área") + ": bloques " + ", ".join(f"{n} px × {px.count(n)}" for n in sorted(set(px), reverse=True)))
    with ThreadPoolExecutor(6) as ex:
        for i, r in enumerate(ex.map(lambda t: fetch(*t), todo)):
            res[r] = res.get(r, 0) + 1
            if i % 25 == 0:
                print(f"{i + 1}/{len(todo)} {res}", flush=True)
    print("fin", res)
    # el WMS da 502 a rachas: otras rondas para los que fallaron; si aún falta alguno, error (texturas incompletas)
    for rnd in range(3):
        if not res.get("fallo"):
            break
        time.sleep(60)
        with ThreadPoolExecutor(3) as ex:
            r2 = list(ex.map(lambda t: fetch(*t), todo))
        res = {k: r2.count(k) for k in set(r2)}
        print(f"ronda {rnd + 2}:", res, flush=True)
    if res.get("fallo"):
        raise SystemExit(f"{res['fallo']} bloques sin descargar: volver a ejecutar fetch_pnoa.py")


if __name__ == "__main__":
    main()
