"""Downloads the orthophoto (PNOA from IGN, CC-BY 4.0 scne.es, by default) in 1 km blocks of the window (+1 km margin).

Usage:  .venv\\Scripts\\python.exe tools\\fetch_ortho.py [--map <id>]   (old name: fetch_pnoa.py)
Output: maps/<id>/data/pnoa/blk_<bx>_<by>.jpg   (bx, by in local km from the SW corner of the window)
Inside the window: 2048 px (0.49 m/px). Outer ring: 512 px (1.95 m/px).
Corridor mode (CORRIDOR in the config, see corridor.py): the resolution of each block depends on the distance to the
roads of network.json (2048 / 1024 / CORRIDOR["far_px"]), so network.py has to be run first. The blocks beyond the cut of
the corridor (with HORIZON) are not downloaded.
Source: ORTHO in the config (default: IGN PNOA; "auto": the one of each country on its side); the sources are in
tools/providers/ortho.py. It ends with a warning if a road goes through a place without photo or relief (coverage.py).
"""
import time

import corridor
import coverage
import mapcfg as _M
from providers import ortho as _P

OUT = _M.PNOA
_W = _M.WIN
X0, Y0 = int(_W["x0"]), int(_W["y0"])
NBX, NBY = int(-(-_W["w"] // 1000)), int(-(-_W["h"] // 1000))

ROUNDS, RETRY_WAIT = 6, 10                              # rounds over the blocks that failed (the first included), s between them


def fetch(bx, by):
    f = OUT / f"blk_{bx}_{by}.jpg"
    inside = 0 <= bx < NBX and 0 <= by < NBY
    if corridor.ON:
        n = corridor.block_px(bx, by, inside)
    else:                                               # area: 2048 inside, 512 outside; all sea: SEA_PX
        n = corridor.SEA_PX if corridor.sea_frac(bx, by) >= 0.995 else 2048 if inside else 512
    n = _P.most_px(bx, by, n)
    if f.exists() and f.stat().st_size > 2000 and _P.fresh(f):
        from PIL import Image
        try:
            if Image.open(f).size[0] >= n:
                return "present"
        except Exception:
            pass
    x0, y0 = X0 + bx * 1000, Y0 + by * 1000
    why = ""
    for attempt in range(5):
        try:
            data = _P.block(x0, y0, n)
            tmp = f.with_suffix(".part"); tmp.write_bytes(data); tmp.replace(f)
            return "new"
        except Exception as e:
            why = str(e)
            time.sleep(3 * (attempt + 1))
    print(f"  block {bx}_{by} failed after 5 tries: {why}", flush=True)
    return "failed"


def main():
    from concurrent.futures import ThreadPoolExecutor
    OUT.mkdir(parents=True, exist_ok=True)
    todo = [(bx, by) for by in range(-1, NBY + 1) for bx in range(-1, NBX + 1) if corridor.kept(bx, by)]
    if corridor.CUT is not None:
        print(f"corridor cut at {corridor.CUT:.0f} m: {len(todo)} blocks of {(NBX + 2) * (NBY + 2)}")
    _P.prepare()
    res = {}
    if True:                                            # summary of resolutions
        px = [corridor.block_px(bx, by, 0 <= bx < NBX and 0 <= by < NBY) if corridor.ON else
              corridor.SEA_PX if corridor.sea_frac(bx, by) >= 0.995 else 2048 if 0 <= bx < NBX and 0 <= by < NBY else 512
              for bx, by in todo]
        px = [_P.most_px(bx, by, n) for (bx, by), n in zip(todo, px)]
        print((corridor.summary() if corridor.ON else "area") + ": blocks " + ", ".join(f"{n} px × {px.count(n)}" for n in sorted(set(px), reverse=True)))
    with ThreadPoolExecutor(6) as ex:
        for i, r in enumerate(ex.map(lambda t: fetch(*t), todo)):
            res[r] = res.get(r, 0) + 1
            if i % 25 == 0:
                print(f"{i + 1}/{len(todo)} {res}", flush=True)
    print("done", res)
    # the WMS gives 502 in bursts: more rounds for the failed ones; if any is still missing, error (incomplete textures)
    for rnd in range(ROUNDS - 1):
        if not res.get("failed"):
            break
        print(f"{res['failed']} block(s) failed: waiting {RETRY_WAIT} s, then trying them again (round {rnd + 2} of {ROUNDS})", flush=True)
        time.sleep(RETRY_WAIT)
        with ThreadPoolExecutor(3) as ex:
            r2 = list(ex.map(lambda t: fetch(*t), todo))
        res = {k: r2.count(k) for k in set(r2)}
        print(f"round {rnd + 2}:", res, flush=True)
    if res.get("failed"):
        raise SystemExit(f"{res['failed']} blocks not downloaded: run fetch_ortho.py again")
    coverage.report()


if __name__ == "__main__":
    main()
