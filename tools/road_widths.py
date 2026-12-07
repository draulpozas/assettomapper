"""Ancho real del asfalto medido en la ortofoto PNOA (0,49 m/px): tramos de ancho constante por vía.

Cada 10 m del eje (network.json, sin los 40 m junto a los cruces) se toma un perfil transversal. Los perfiles se
agrupan por ~500 m, se alinean entre sí (el eje de OSM va desplazado unos metros) y se mide la mediana del grupo, en la
que sombras, coches y entradas a fincas se promedian: el asfalto es la banda menos saturada cerca del eje y sus bordes,
el salto más fuerte de brillo + saturación a cada lado (borde con la cuneta o línea blanca de borde).
Después los grupos contiguos con anchos parecidos se funden en tramos (la carretera suele tener un ancho estable; un
cambio claro y mantenido, como al entrar en un pueblo o urbanización, abre un tramo nuevo).

Uso:  .venv\\Scripts\\python.exe tools\\road_widths.py [--map <id>]
Salida: maps/<id>/widths.json  {vía: [[x, y, ancho_m], ...]} UTM, un punto por grupo de ~500 m con el ancho de su
        tramo (en git, editable; build_track.py lo usa si existe: cada punto del eje toma el ancho del punto de
        widths.json más cercano a lo largo de la vía, con transición de 40 m en los cambios) y
        maps/<id>/out/anchos.png (sección media de cada grupo con los bordes medidos, para comprobarlo a ojo).
"""
from __future__ import annotations

import json

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates, uniform_filter1d

import mapcfg as M

NET = M.network()
WIN = NET["window"]
SECTIONS = NET["sections"]
HALF = 12.0             # m a cada lado del eje en la medida
PAD = 4.0               # m más de perfil para poder alinear
DO = 0.25               # m entre muestras del perfil
STEP = 10.0             # m entre perfiles
GROUP = 500.0           # m por grupo medido
GAP_J = 40.0            # m sin perfiles junto a un cruce
MERGE = 2.5             # m: grupos contiguos más parecidos que esto son el mismo tramo
MIN_SEG = 6             # grupos (~3 km): ningún tramo de ancho propio más corto (correcciones a mano: WIDTH_OVERRIDES)
W_MIN, W_MAX = 3.6, 13.0
OUT = M.DIR / "widths.json"

_blocks = {}


def _blk(bx, by):
    if (bx, by) not in _blocks:
        f = M.PNOA / f"blk_{bx}_{by}.jpg"
        _blocks[(bx, by)] = np.asarray(Image.open(f).convert("RGB"), np.float32) / 255 if f.exists() else None
    return _blocks[(bx, by)]


def ortho(x, y):
    """RGB (0..1) de la ortofoto en puntos locales (bilineal); NaN fuera de los bloques descargados."""
    x = np.asarray(x, float); y = np.asarray(y, float)
    out = np.full(x.shape + (3,), np.nan)
    bx = np.floor(x / 1000).astype(int); by = np.floor(y / 1000).astype(int)
    for kx, ky in set(zip(bx.ravel().tolist(), by.ravel().tolist())):
        im = _blk(kx, ky)
        if im is None:
            continue
        m = (bx == kx) & (by == ky)
        n = im.shape[0]
        c = (x[m] - kx * 1000) / 1000 * n - 0.5; r = (ky * 1000 + 1000 - y[m]) / 1000 * n - 0.5
        out[m] = np.stack([map_coordinates(im[..., k], [r, c], order=1, mode="nearest") for k in range(3)], -1)
    return out


def hsv(rgb):
    mx = rgb.max(-1); mn = rgb.min(-1)
    return (mx - mn) / (mx + 1e-6), mx


def edges(S, V, offs):
    """Bordes del asfalto en una sección media: centro = tramo de 3 m menos saturado a menos de 4 m del eje; a cada
    lado, el salto más fuerte de brillo + saturación entre 1,8 y 7 m del centro. (izq, der, fuerza) o None."""
    k3 = int(3.0 / DO)
    sm = uniform_filter1d(S, k3)
    cand = np.flatnonzero(np.abs(offs) <= 4.0)
    c = cand[np.argmin(sm[cand])]
    G = (np.abs(np.gradient(uniform_filter1d(V, 2))) + np.abs(np.gradient(uniform_filter1d(S, 2)))) / DO
    k0, k1 = int(1.8 / DO), int(7.0 / DO)
    left = np.arange(max(1, c - k1), c - k0 + 1); right = np.arange(c + k0, min(len(offs) - 1, c + k1 + 1))
    if len(left) < 4 or len(right) < 4:
        return None
    lo = left[np.argmax(G[left])]; hi = right[np.argmax(G[right])]
    # líneas continuas (las de borde; la central discontinua no sobrevive a la mediana): picos estrechos de brillo
    # poco saturados. Si hay dos dentro de la banda, el asfalto va de una a otra (+0,15 m por fuera de cada una,
    # como las pinta la textura de la calzada)
    base = uniform_filter1d(V, int(1.5 / DO))
    pk = np.flatnonzero((V - base > 0.05) & (S < 0.16)
                        & (V >= np.roll(V, 1)) & (V >= np.roll(V, -1)))
    pk = pk[(pk > lo - int(1.0 / DO)) & (pk < hi + int(1.0 / DO))]
    if len(pk) >= 2 and 4.5 <= offs[pk[-1]] - offs[pk[0]] <= 12.0:
        # arcén asfaltado por fuera de las líneas: mismo gris que entre ellas, hasta 2,5 m
        inner = np.arange(pk[0] + 2, pk[-1] - 1)
        ref_s, ref_v = np.median(S[inner]), np.median(V[inner])
        def grow(i, step):
            last, miss, j = i + step * int(0.15 / DO), 0, i + step * 2          # pasada la propia línea
            while 0 < j < len(offs) - 1 and abs(j - i) * DO <= 2.5:
                if abs(V[j] - ref_v) < 0.05 and S[j] < ref_s + 0.03:
                    last, miss = j, 0
                else:
                    miss += 1
                    if miss * DO >= 0.5:
                        break
                j += step
            return last
        return float(offs[grow(pk[0], -1)]), float(offs[grow(pk[-1], 1)]), float(min(G[lo], G[hi])) + 1.0
    return float(offs[lo]), float(offs[hi]), float(min(G[lo], G[hi]))


def stroke_groups(st):
    """Medidas por grupo de una vía: (s, p, lista de dict(s, w, off, strength, strip))."""
    p = np.array(st["pts"], float)
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1); s = np.r_[0, np.cumsum(seg)]
    t = np.gradient(p, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-12
    left = np.column_stack([-t[:, 1], t[:, 0]])
    nodes = np.array([(n["x"], n["y"]) for n in NET["nodes"]]).reshape(-1, 2)
    offs = np.arange(-HALF - PAD, HALF + PAD + 1e-6, DO)
    core = np.abs(offs) <= HALF + 1e-6
    S_all, V_all, C_all, at = [], [], [], []
    for sv in np.arange(5.0, s[-1] - 5.0, STEP):
        i = min(int(np.searchsorted(s, sv)), len(p) - 1)
        if len(nodes) and np.min(np.hypot(*(nodes - p[i]).T)) < GAP_J:
            continue                                       # cruces (de paso o en los extremos)
        rgb = ortho(p[i][0] + offs * left[i][0], p[i][1] + offs * left[i][1])
        if np.isnan(rgb).any():
            continue
        sat, val = hsv(rgb)
        S_all.append(sat); V_all.append(val); C_all.append(rgb); at.append(sv)
    out = []
    if len(at) < 10:
        return s, p, out
    S_all, V_all, C_all, at = np.array(S_all), np.array(V_all), np.array(C_all), np.array(at)
    ng = max(1, int(round((at[-1] - at[0]) / GROUP)))
    for g in np.array_split(np.arange(len(at)), ng):
        if len(g) < 10:
            continue
        shift = np.zeros(len(g), int)
        rng_ = range(-int(PAD / DO), int(PAD / DO) + 1)
        for _ in range(2):                                 # alinear cada perfil con la mediana del grupo
            tmpl = np.median([np.roll(S_all[j], -sh) for j, sh in zip(g, shift)], 0)[core]
            for q, j in enumerate(g):
                errs = [np.abs(np.roll(S_all[j], -sh)[core] - tmpl).mean() for sh in rng_]
                shift[q] = list(rng_)[int(np.argmin(errs))]
        Sm = np.median([np.roll(S_all[j], -sh) for j, sh in zip(g, shift)], 0)[core]
        Vm = np.median([np.roll(V_all[j], -sh) for j, sh in zip(g, shift)], 0)[core]
        Cm = np.median([np.roll(C_all[j], -sh, axis=0) for j, sh in zip(g, shift)], 0)[core]
        r = edges(Sm, Vm, offs[core])
        if r is None or not (W_MIN <= r[1] - r[0] <= W_MAX) or r[2] < 0.08:
            out.append(dict(s=float(at[g].mean()), w=None, strip=Cm, r=r))
            continue
        out.append(dict(s=float(at[g].mean()), w=r[1] - r[0], off=float(np.median(shift)) * DO + 0.5 * (r[0] + r[1]),
                        strength=r[2], strip=Cm, r=r))
    return s, p, out


def segments(groups, default):
    """Funde grupos contiguos de ancho parecido en tramos de ancho constante (mediana de sus medidas). Devuelve la
    lista de anchos por grupo (los grupos sin medida toman el del tramo vecino)."""
    vals = [g["w"] for g in groups]
    idx = [i for i, v in enumerate(vals) if v is not None]
    if len(idx) < 2:
        return [default] * len(groups)
    segs = [[i] for i in idx]
    def med(sg):
        return float(np.median([vals[i] for i in sg]))
    while len(segs) > 1:
        d = [abs(med(a) - med(b)) for a, b in zip(segs[:-1], segs[1:])]
        k = int(np.argmin(d))
        if d[k] >= MERGE:
            break
        segs[k] = segs[k] + segs.pop(k + 1)
    if all(len(sg) == 1 for sg in segs):                # todo disperso, sin tramos claros: un ancho, la mediana
        return [float(np.median([vals[i] for i in idx]))] * len(groups)
    # tramos cortos (menos de MIN_SEG grupos: un cruce, una travesía corta, medidas ruidosas): el más corto se une a
    # su vecino más parecido, hasta que todos tienen la longitud mínima (un ancho cada varios km)
    val = [med(sg) for sg in segs]
    while len(segs) > 1:
        short = [k for k in range(len(segs)) if len(segs[k]) < MIN_SEG]
        if not short:
            break
        k = min(short, key=lambda q: len(segs[q]))
        nb = [q for q in (k - 1, k + 1) if 0 <= q < len(segs)]
        tgt = min(nb, key=lambda q: abs(val[q] - val[k]))
        segs[tgt] = sorted(segs[tgt] + segs[k])
        val[tgt] = med(segs[tgt]) if len(segs[k]) >= len(segs[tgt]) else val[tgt]
        del segs[k]; del val[k]
    # tramos vecinos que han quedado parecidos al quitar los sueltos: uno solo
    k = 0
    while k < len(segs) - 1:
        if abs(val[k] - val[k + 1]) < MERGE:
            segs[k] = segs[k] + segs[k + 1]
            core = [i for i in segs[k] if i in idx]
            val[k] = float(np.median([val[k]] * len(segs[k]) if not core else [vals[i] for i in core]))
            del segs[k + 1]; del val[k + 1]
        else:
            k += 1
    val = [med(sg) for sg in segs]                   # ancho de cada tramo: mediana de todas sus medidas
    w_of = {}
    for sg, v in zip(segs, val):
        for i in sg:
            w_of[i] = v
    out = []
    for i in range(len(groups)):
        j = min(w_of, key=lambda q: abs(q - i))
        out.append(w_of[j])
    return out


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    out, diag = {}, []
    for st in NET["strokes"]:
        default = 2 * SECTIONS[st["cls"]]["hw"]
        s, p, groups = stroke_groups(st)
        if not groups:
            print(f"{st['ref']:16} {s[-1] / 1000:5.2f} km  sin perfiles: ancho por defecto {default:.1f} m")
            continue
        ws = segments(groups, default)
        pts = out.setdefault(st["ref"], [])
        for g, w in zip(groups, ws):
            x = np.interp(g["s"], s, p[:, 0]); y = np.interp(g["s"], s, p[:, 1])
            pts.append([round(float(x + WIN["x0"]), 1), round(float(y + WIN["y0"]), 1), round(w, 2)])
            diag.append((st["ref"], g, w))
        meas = " ".join(f"{g['w']:.1f}" if g["w"] else "·" for g in groups)
        tr = []
        for w in ws:
            if not tr or abs(tr[-1][0] - w) > 1e-6:
                tr.append([w, 0])
            tr[-1][1] += 1
        print(f"{st['ref']:16} {s[-1] / 1000:5.2f} km  medidas cada ~{GROUP:.0f} m: {meas}")
        print(f"{'':16} tramos: " + ", ".join(f"{w:.1f} m ×{n}" for w, n in tr) + f"  (por defecto {default:.1f} m)")
    OUT.write_text(json.dumps(dict(_doc="Ancho del asfalto (m) medido en la ortofoto PNOA por tools/road_widths.py: "
                                        "vía -> [[x, y, ancho], ...] UTM, un punto por ~500 m con el ancho de su tramo. "
                                        "Se puede editar a mano.", widths=out), ensure_ascii=False), encoding="utf-8")
    print(f"escrito {OUT}")
    nc = 6; nr = int(np.ceil(len(diag) / nc))
    fig, axs = plt.subplots(nr, nc, figsize=(18, 2.6 * nr), squeeze=False)
    for ax in axs.ravel():
        ax.axis("off")
    o = np.arange(-HALF, HALF + 1e-6, DO)
    for ax, (ref, g, w) in zip(axs.ravel(), diag):
        ax.imshow(np.repeat(np.clip(g["strip"], 0, 1)[:, None, :], 60, 1), extent=(0, 15, o[0], o[-1]),
                  origin="lower", aspect="auto")
        if g["r"] is not None:
            for e in g["r"][:2]:
                ax.axhline(e, color="red" if g["w"] else "orange", lw=1.2)
        ax.set_title(f"{ref} km {g['s'] / 1000:.1f}: " + (f"{g['w']:.1f} m" if g["w"] else "sin medida")
                     + f" → {w:.1f}", fontsize=8)
    fig.tight_layout()
    fig.savefig(M.OUT / "anchos.png", dpi=75)
    print(f"diagnóstico: {M.OUT / 'anchos.png'} (sección media de cada grupo con los bordes medidos)")


if __name__ == "__main__":
    main()
