"""Checks the advance signs of junctions (direction_signs.py, sign_junction.py, the design "advance") on invented roads, without
building a track or downloading anything. Takes about a minute.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_signs.py [--keep <folder>]
  1. a roundabout with its whole ring, and others that do not touch the network listed before it: each arm at its
     place around the ring;
  2. a roundabout the network goes through as a plain junction (all the arms from one point of one side): each arm in
     the direction in which its road leaves;
  3. the angles the arms are drawn at: apart from each other and from the stem, in order, moved as little as possible
     and without changing sides;
  4. the drawings, in every country with signs of its own: on the signs of 1 and 2, on arms close to each other or pointing back, with long names
     and on random junctions, no arrow merges with another or with the stem away from the middle, and no label touches
     another label, an arrow, the ring, the stem or the border;
  5. a sign whose arms are apart and whose labels do not collide keeps its plain layout;
  6. a country that does not have the advance sign or the arrows (null) gets none.
--keep <folder> saves the signs of 4 (not the random ones) there as PNG.
"""
from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageFilter
from scipy.spatial import cKDTree

KEEP = Path(sys.argv[sys.argv.index("--keep") + 1]) if "--keep" in sys.argv else None
sys.argv = [sys.argv[0], "--map", "testbed"]          # any map: nothing of it is read

import countries                                      # noqa: E402
import direction_signs as ds                          # noqa: E402
import mapcfg as M                                    # noqa: E402
import roundabouts                                    # noqa: E402
import sign_art as art                                # noqa: E402
import sign_design                                    # noqa: E402
import sign_junction                                  # noqa: E402
import signs                                          # noqa: E402

sign_design.PPM = 150                                   # half the pixels of a build: the checks take a quarter of the time
C = np.array([1000.0, 1000.0])                        # centre of the invented roundabout
R = 25.0
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print("   ok  " if ok else "   FAIL", msg)


# ------------------------------------------------------------------------------ invented roads
def bearing(deg):
    """Unit vector of a compass bearing (0 = north, 90 = east)."""
    return np.array([np.sin(np.radians(deg)), np.cos(np.radians(deg))])


def road(p0, p1, ref):
    L = float(np.linalg.norm(p1 - p0))
    s = np.r_[np.arange(0.0, L, 2.0), L]
    xy = p0 + (p1 - p0) * (s / L)[:, None]
    t = (p1 - p0) / L
    return SimpleNamespace(xy=xy, s=s, ref=ref, cls="primary", tree=cKDTree(xy), keep=np.ones(len(s), bool),
                           left=np.tile([-t[1], t[0]], (len(s), 1)), hw=3.0)


def placed(strokes, towns, rings, country="es"):
    """(advance signs, arrows) of direction_signs.place(). towns: {name: (x, y)}, each at the far end of a road."""
    town_of = {}
    for st in strokes:
        lab = np.full(len(st.xy), "", object)
        for name, p in towns.items():
            lab[np.hypot(*(st.xy - p).T) < 120.0] = name
        town_of[id(st)] = lab
    roundabouts._RINGS = [dict(c=np.array(c, float), r=r) for c, r in rings]
    signs.towns = lambda: ([(n, *p) for n, p in towns.items()], [])
    ds.style_at = lambda xy: np.array([country], object)
    ds._place_kinds = lambda: {n: ("village", np.array(p)) for n, p in towns.items()}
    ds._exit_anchors = lambda *a: {}
    M.C.DIRECTION_TOWNS = None
    art.SPECS.clear()
    return ds.place(strokes, town_of, log=lambda *a: None)


def signs_of(*a):
    """What the advance signs of placed() say: [spec]."""
    placed(*a)
    return [sp for kind, sp in art.SPECS.values() if kind == "pre"]


def angles(sp):
    return {b["names"][0]: b["th"] for b in sp["branches"]}


def off(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


def check_angles(specs, expected, tol):
    """expected: {town one arrives from: {town: angle on the sign}}."""
    for start, want in expected.items():
        sp = next((sp for sp in specs if set(angles(sp)) == set(want)), None)
        got = angles(sp) if sp else {}
        check(sp is not None and all(off(got[n], want[n]) <= tol for n in want),
              f"arriving from {start}: " + ", ".join(f"{n} {got.get(n, float('nan')):.0f} (want {w})"
                                                    for n, w in want.items()))


# ------------------------------------------------------------------------------ what is really drawn
def laid(sp):
    """(px per m, its layout (sign_design.laid), measures of its junction, printed text) of an advance sign."""
    d, out = art._direction("pre", sp), io.StringIO()
    with contextlib.redirect_stdout(out):
        got = sign_design.laid(d["design"], sp["country"], d["values"], arms=d["arms"])
    return sign_design.PPM * sign_design.SS, got, d["design"]["content"]["junction"], out.getvalue()


def grow(mask):
    """mask grown by 2 px (filtering only its bounding box: the images are big)."""
    y, x = np.nonzero(mask)
    box = np.s_[max(y.min() - 2, 0):y.max() + 3, max(x.min() - 2, 0):x.max() + 3]
    out = mask.copy()
    out[box] = np.array(Image.fromarray(mask[box]).filter(ImageFilter.MaxFilter(5)))
    return out


def faults(sp):
    """What touches what on the drawing of a sign: [text]."""
    k, (w, h, (x, y, piece)), dg, printed = laid(sp)
    out = [printed.strip()] if printed.strip() else []
    masks = {}
    for what in dict.fromkeys(["stem", "ring", *(i[0] for i in piece.items)]):       # each part by itself
        im = sign_design.canvas(w * sign_design.PPM, h * sign_design.PPM)[0]
        sign_design.paint(im, [i for i in piece.items if i[0] == what], k, x, y)
        masks[what] = np.asarray(im.getchannel("A")) > 127
    stem, ring, inside = masks["stem"], masks["ring"], np.zeros_like(masks["stem"])
    m = int(0.04 * k)                                    # the border line
    inside[m:-m, m:-m] = True
    arms = [(masks["arm", i], masks.get(("label", i), np.zeros_like(inside)), (b.get("ref") or "") + " " + " ".join(b["names"]))
            for i, b in enumerate(sp["branches"])]
    # where arrows may meet: the ring, or where lines SEP_STEM apart still overlap
    r0 = dg["ring"] if sp.get("ring") else 0.0
    cy, cx = (v.mean() for v in np.nonzero(ring)) if r0 else (np.nonzero(stem)[0].min(), np.nonzero(stem)[1].mean())
    meet = max(r0 + dg["width"] / 2 if r0 else 0.0, (dg["width"] + 0.02) / (2 * np.sin(np.radians(sign_junction.SEP_STEM / 2)))) * k + 3
    yy, xx = np.indices(inside.shape)
    away = np.hypot(xx - cx, yy - cy) > meet
    grown = [grow(a) for a, _, _ in arms]                # arrows closer than 2 px are one to the eye
    for i, (arrow, label, name) in enumerate(arms):
        if (label & ~inside).any() or (arrow & ~inside).any():
            out.append(f"{name}: over the border")
        if (label & (stem | ring)).any():
            out.append(f"{name}: over the stem or the ring")
        if (grown[i] & stem & away).any():
            out.append(f"{name}: arrow merges with the stem")
        for j, (arrow2, label2, name2) in enumerate(arms):
            if j > i and (grown[i] & arrow2 & away).any():
                out.append(f"{name}: arrow merges with that of {name2}")
            if (label & arrow2).any():
                out.append(f"{name}: over the arrow of {name2}")
            if j > i and (label & label2).any():
                out.append(f"{name}: over the label of {name2}")
    if (ring & ~inside).any():
        out.append("ring over the border")
    return out


def check_drawings(specs, what, save=None):
    wrong = []
    for i, sp in enumerate(specs):
        f = faults(sp)
        if f:
            wrong.append(f"{[round(b['th']) for b in sp['branches']]} ring={bool(sp.get('ring'))} {sp['country']}: {f[0]}")
        if KEEP and save:
            KEEP.mkdir(parents=True, exist_ok=True)
            art.SPECS["t"] = ("pre", sp)
            art.picture("t")[0].save(KEEP / f"{save}_{i}.png")
    check(not wrong, f"{what}: {len(specs)} signs, {len(wrong)} with merged arrows or something on a label")
    for w in wrong[:8]:
        print("        " + w)


def spec(country, ring, *arms):
    return dict(country=country, ring=ring, branches=[dict(th=float(th), ref=ref, cls="primary", names=list(names))
                                                  for th, ref, *names in arms])


# ------------------------------------------------------------------------------ 1. whole ring
print("1. whole roundabout, after two that do not touch the network")
ARMS = {"Sur": 180, "Oeste": 270, "Nordeste": 30}
strokes = [road(C + bearing(b) * R, C + bearing(b) * 600.0, f"M-{100 + i}") for i, b in enumerate(ARMS.values())]
towns = {n: tuple(C + bearing(b) * 580.0) for n, b in ARMS.items()}
far = [((30000.0, 30000.0), 20.0), ((-20000.0, 5000.0), 40.0)]
whole = signs_of(strokes, towns, far + [(C, R)])
check(len(whole) == 3 and all(sp["ring"] for sp in whole), f"{len(whole)} advance signs, all of a roundabout")
graph = ds.Graph(strokes)
check(len(graph.ring_of) == 1 and all(np.allclose(rb["c"], C) for rb in graph.ring_of.values()),
      "the node takes the roundabout it lies on")
check_angles(whole, {"Sur": {"Oeste": -90, "Nordeste": 30}, "Oeste": {"Nordeste": -60, "Sur": 90},
                     "Nordeste": {"Sur": -30, "Oeste": 60}}, 3.0)

# ------------------------------------------------------------------------------ 2. ring crossed as a junction
print("2. roundabout crossed as a plain junction (arms from one point on its east side)")
P = C + (R, 0.0)
ARMS = {"Sur": 180, "Norte": 0, "Este": 90}
towns = {n: tuple(P + bearing(b) * 580.0) for n, b in ARMS.items()}
want = {"Sur": {"Norte": 0, "Este": 90}, "Norte": {"Este": -90, "Sur": 0}, "Este": {"Sur": -90, "Norte": 90}}
through = [road(P + bearing(180) * 600.0, P + bearing(0) * 600.0, "M-200"), road(P, P + bearing(90) * 600.0, "M-201")]
split = [road(P, P + bearing(b) * 600.0, f"M-{300 + i}") for i, b in enumerate(ARMS.values())]
crossed = []
for name, strokes in (("a road through it and one ending on it", through), ("three roads ending on it", split)):
    print(" ", name)
    got = signs_of(strokes, towns, far + [(C, R)])
    check(len(got) == 3 and all(sp["ring"] for sp in got), f"{len(got)} advance signs, all of a roundabout")
    check_angles(got, want, 3.0)
    crossed += got

# ------------------------------------------------------------------------------ 3. drawn angles
print("3. angles the arms are drawn at")
for th, sep, want in (((-90, 0, 80), 38, (-90, 0, 80)), ((-3, 0, 3), 38, (-38, 0, 38)), ((3, 8), 38, (0, 38)),
                      ((-8, -3), 38, (-38, 0)), ((-3, 3), 38, (-19, 19)), ((40, 46), 38, (24, 62)),
                      ((-176, 180), 28, (-152, 152)), ((170, 178), 28, (124, 152)), ((8, 3), 38, (38, 0))):
    got = sign_junction._spread(th, sep)
    check(np.allclose(got, want, atol=1e-6), f"{list(th)} at {sep} degrees: {[round(float(x), 1) for x in got]}")
rng = np.random.default_rng(2)
wrong = []
for _ in range(2000):
    th = rng.uniform(-180, 180, int(rng.integers(2, 8)))
    if rng.random() < 0.5:                               # all close to each other
        th = np.clip(th / 10 + rng.uniform(-170, 170), -180, 180)
    sep = float(rng.choice([sign_junction.SEP, sign_junction.SEP_RING]))
    x = np.array(sign_junction._spread(th, sep))
    d = np.diff(x[np.argsort(th, kind="stable")])
    sides = max((th < -sign_junction.STRAIGHT).sum(), (th > sign_junction.STRAIGHT).sum())
    fits = (sides - 1) * sep <= 180 - sign_junction.SEP_STEM   # the arms of each side fit in it
    if (d < min(sep, (360 - 2 * sign_junction.SEP_STEM) / (len(th) - 1)) - 1e-6).any() or abs(x).max() > (
            180 - sign_junction.SEP_STEM + 1e-6) or (fits and (((th > sign_junction.STRAIGHT) & (x < -1e-6)).any()
                                                          or ((th < -sign_junction.STRAIGHT) & (x > 1e-6)).any())):
        wrong.append([round(float(v)) for v in th])
check(not wrong, f"2000 random junctions of 2 to 7 arms: apart, in order, on their side ({len(wrong)} wrong)")
for w in wrong[:5]:
    print("       ", w)

# ------------------------------------------------------------------------------ 4. drawings
print("4. drawings")
COUNTRIES = []                                         # one of each group with the same signs
for c in countries.with_signs():
    if not any(countries.signs(c) == countries.signs(o) for o in COUNTRIES):
        COUNTRIES.append(c)
LONG = ("Santa María la Real de Nieva del Camino", "Villanueva de los Infantes de Arriba", "Ejea de los Caballeros",
        "Harrigorriko mendatea", "Rio nell'Elba", "Sádaba", "Gordexola", "Ayegui")
check_drawings([dict(sp, country=c) for c in COUNTRIES for sp in whole + crossed], "the signs of 1 and 2", "roads")
close = []
for c in COUNTRIES:
    for ring in (False, True):
        for ths in ((-180, 180), (0, 4), (-60, -53), (-92, -84), (173, -176), (-3, 0, 3), (80, 85, 90),
                    (-125, -68, -62, 14), (-40, -35, 35, 40), (10, 35), (-179, 179), (152, 178),
                    (-20, -10, 0, 10, 20), (100, 130, 150, 170, 178)):
            close.append(spec(c, ring, *[(th, f"M-{500 + i}", *LONG[i:i + 1 + (i % 3)]) for i, th in enumerate(ths)]))
        close.append(spec(c, ring, (-4, "", "Belvedere"), (0, "SP27"), (5, "", LONG[0])))   # no code, no destinations
        close.append(spec(c, ring, (168, "A-1208", LONG[2]), (-90, "NA-125", "Tudela")))
check_drawings(close, "close arms, arms pointing back and long names", "close")
rng = np.random.default_rng(1)
some = []
for _ in range(150):
    n = int(rng.integers(2, 6))
    some.append(spec(("es", "it", "ch")[int(rng.integers(3))], bool(rng.integers(2)),
                     *[(float(rng.uniform(-180, 180)), f"N-{int(rng.integers(1, 999))}" if rng.random() < 0.7 else "",
                        *rng.choice(LONG, int(rng.integers(0, 4)), replace=False).tolist()) for _ in range(n)]))
check_drawings(some, "random junctions")
spread, sign_junction._spread = sign_junction._spread, lambda th, sep, stem=None: list(th)     # the check itself: real angles
merged = [faults(spec("es", ring, (0, "M-1", "Ayegui"), (12, "M-2", "Sádaba"), (-172, "M-3", "Gordexola")))
          for ring in (False, True)]
sign_junction._spread = spread
check(all(any("merges with that" in w for w in f) and any("with the stem" in w for w in f) for f in merged),
      "with the arms left at their angles, the merged arrows are found")

# ------------------------------------------------------------------------------ 5. plain layout
print("5. signs whose arms are apart and whose labels do not collide")
label = SimpleNamespace(w=1.2, h=0.17, first=0.085, last=0.085, ink=[(0.0, 0.0, 1.2, 0.17)])
for ring in (0.0, 0.28):
    ths = (-90, 0, 80)
    got, fits = sign_junction.layout([dict(th=th, label=dict.fromkeys(("left", "center", "right"), label)) for th in ths],
                                     dict(width=0.14, arm=0.70, stem=0.60, ring=ring, gap=0.102, clear=0.051))
    check(fits and all(np.allclose(a["u"], bearing(th), atol=0, rtol=1e-12) for a, th in zip(got, ths))
          and [a["place"] for a in got] == ["l", "a", "r"] and all(np.isclose(np.linalg.norm(a["e"]), ring + 0.70) for a in got),
          f"{'roundabout' if ring else 'junction'}: real angles, normal length, each label on the side it points to")

# ------------------------------------------------------------------------------ 6. a country without them
print("6. a country without advance signs or without arrows")
known = countries.signs
for gone, kinds in (("advance", {"arrow"}), ("arrow_l", {"pre"})):
    countries.signs = lambda c: known(c) | dict(designs=known(c)["designs"] | {gone: None})
    strokes = [road(C + bearing(b) * 600.0, C, f"M-{400 + i}") for i, b in enumerate((180, 0, 90))]
    pre, arrows = placed(strokes, {n: tuple(C + bearing(b) * 580.0) for n, b in (("Sur", 180), ("Norte", 0), ("Este", 90))}, [])
    got = {kind for kind, some in (("pre", pre), ("arrow", arrows)) if some}
    check(got == kinds, f"without {gone}: only {' '.join(sorted(got))}")
countries.signs = known

print(f"{bad} checks failed" if bad else "all checks passed")
sys.exit(1 if bad else 0)
