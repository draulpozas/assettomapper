"""Checks the advance signs of junctions (direction_signs.py, sign_art.draw_preavis) on invented roads, without
building a track or downloading anything. Takes about a minute.

Usage:  .venv\\Scripts\\python.exe tools\\selftest_signs.py [--keep <folder>]
  1. a roundabout with its whole ring, and others that do not touch the network listed before it: each arm at its
     place around the ring;
  2. a roundabout the network goes through as a plain junction (all the arms from one point of one side): each arm in
     the direction in which its road leaves;
  3. the drawings, in every style: on those signs, on arms close to each other or pointing back, with long names and on
     random junctions, no label touches another label, an arrow, the ring, the stem or the border;
  4. a sign whose labels do not collide keeps its plain layout.
--keep <folder> saves the signs of 1 to 3 (not the random ones) there as PNG.
"""
from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree

KEEP = Path(sys.argv[sys.argv.index("--keep") + 1]) if "--keep" in sys.argv else None
sys.argv = [sys.argv[0], "--map", "testbed"]          # any map: nothing of it is read

import direction_signs as ds                          # noqa: E402
import mapcfg as M                                    # noqa: E402
import roundabouts                                    # noqa: E402
import sign_art as art                                # noqa: E402
import signs                                          # noqa: E402

art.PPM_DIR = 150                                     # half the pixels of a build: the checks take a quarter of the time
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


def signs_of(strokes, towns, rings, style="es"):
    """Advance signs of direction_signs.place(): [spec]. towns: {name: (x, y)}, each at the far end of a road."""
    town_of = {}
    for st in strokes:
        lab = np.full(len(st.xy), "", object)
        for name, p in towns.items():
            lab[np.hypot(*(st.xy - p).T) < 120.0] = name
        town_of[id(st)] = lab
    roundabouts._RINGS = [dict(c=np.array(c, float), r=r) for c, r in rings]
    signs.towns = lambda: ([(n, *p) for n, p in towns.items()], [])
    signs.style_at = lambda xy: np.array([style], object)
    ds._place_kinds = lambda: {n: ("village", np.array(p)) for n, p in towns.items()}
    ds._exit_anchors = lambda *a: {}
    M.C.DIRECTION_TOWNS = None
    art.SPECS.clear()
    ds.place(strokes, town_of, log=lambda *a: None)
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
class Recorder:
    """Stands for ImageDraw: draws as it does and keeps the mask of every call."""

    def __init__(self, im, draw):
        self.draw, self.size, self.calls = draw, im.size, []

    def textlength(self, *a, **kw):
        return self.draw.textlength(*a, **kw)

    def __getattr__(self, kind):
        def call(*a, **kw):
            getattr(self.draw, kind)(*a, **kw)
            mask = Image.new("L", self.size, 0)
            solid = {k: (255 if k in ("fill", "outline") and v is not None else v) for k, v in kw.items()}
            getattr(ImageDraw.Draw(mask), kind)(*a, **solid)
            self.calls.append((kind, np.array(mask) > 127, mask.getbbox()))
        return call


def draw(sp):
    """(image, size in m, recorded calls, printed text) of an advance sign."""
    canvas, rec = art._canvas, []

    def recording(w, h):
        im, d = canvas(w, h)
        rec.append(Recorder(im, d))
        return im, rec[-1]

    art._canvas = recording
    try:
        A, out = art.Atlas(), io.StringIO()
        with contextlib.redirect_stdout(out):
            art.draw_preavis(A, "t", sp)
    finally:
        art._canvas = canvas
    return A.items[0][1], A.size["t"], rec[0].calls, out.getvalue()


def faults(sp):
    """What touches what on the drawing of a sign: [text]."""
    _, _, calls, printed = draw(sp)
    out = [printed.strip()] if printed.strip() else []
    plate, calls = calls[:2], calls[2:]                  # the two rounded rectangles of the plate and its border
    x0, y0, x1, y1 = plate[1][2]
    m = int(0.02 * art.PPM_DIR * art.SS)                 # the border line
    inside = np.zeros_like(plate[1][1])
    inside[y0 + m:y1 - m, x0 + m:x1 - m] = True
    n_fixed = 3 if sp.get("ring") else 1                 # stem (and the two discs of the ring)
    fixed, arms = calls[:n_fixed], []
    for i, b in enumerate(sp["branches"]):               # per arm: shaft, head and then its label
        shaft, head, calls_i = calls[n_fixed], calls[n_fixed + 1], []
        del calls[n_fixed:n_fixed + 2]
        while len(calls) > n_fixed and calls[n_fixed][0] != "polygon":
            calls_i.append(calls.pop(n_fixed))
        label = np.zeros_like(inside)
        for _, mask, _ in calls_i:
            label |= mask
        arms.append((shaft[1] | head[1], label, (b.get("ref") or "") + " " + " ".join(b["names"])))
    ring = fixed[1][1] if sp.get("ring") else np.zeros_like(inside)
    for i, (arrow, label, name) in enumerate(arms):
        if (label & ~inside).any() or (arrow & ~inside).any():
            out.append(f"{name}: over the border")
        if (label & (fixed[0][1] | ring)).any():
            out.append(f"{name}: over the stem or the ring")
        for j, (arrow2, label2, name2) in enumerate(arms):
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
            wrong.append(f"{[round(b['th']) for b in sp['branches']]} ring={bool(sp.get('ring'))} {sp['style']}: {f[0]}")
        if KEEP and save:
            KEEP.mkdir(parents=True, exist_ok=True)
            draw(sp)[0].save(KEEP / f"{save}_{i}.png")
    check(not wrong, f"{what}: {len(specs)} signs, {len(wrong)} with something on top of a label")
    for w in wrong[:8]:
        print("        " + w)


def spec(style, ring, *arms):
    return dict(style=style, ring=ring, branches=[dict(th=float(th), ref=ref, cls="primary", names=list(names))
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

# ------------------------------------------------------------------------------ 3. drawings
print("3. drawings")
STYLES = ("es", "it", "ch")
LONG = ("Santa María la Real de Nieva del Camino", "Villanueva de los Infantes de Arriba", "Ejea de los Caballeros",
        "Harrigorriko mendatea", "Rio nell'Elba", "Sádaba", "Gordexola", "Ayegui")
check_drawings([dict(sp, style=st) for st in STYLES for sp in whole + crossed], "the signs of 1 and 2", "roads")
close = []
for st in STYLES:
    for ring in (False, True):
        for ths in ((-180, 180), (0, 4), (-60, -53), (-92, -84), (173, -176), (-3, 0, 3), (80, 85, 90),
                    (-125, -68, -62, 14), (-40, -35, 35, 40)):
            close.append(spec(st, ring, *[(th, f"M-{500 + i}", *LONG[i:i + 1 + (i % 3)]) for i, th in enumerate(ths)]))
        close.append(spec(st, ring, (-4, "", "Belvedere"), (0, "SP27"), (5, "", LONG[0])))   # no code, no destinations
        close.append(spec(st, ring, (168, "A-1208", LONG[2]), (-90, "NA-125", "Tudela")))
check_drawings(close, "close arms, arms pointing back and long names", "close")
rng = np.random.default_rng(1)
some = []
for _ in range(150):
    n = int(rng.integers(2, 5))
    some.append(spec(STYLES[int(rng.integers(3))], bool(rng.integers(2)),
                     *[(float(rng.uniform(-180, 180)), f"N-{int(rng.integers(1, 999))}" if rng.random() < 0.7 else "",
                        *rng.choice(LONG, int(rng.integers(0, 4)), replace=False).tolist()) for _ in range(n)]))
check_drawings(some, "random junctions")

# ------------------------------------------------------------------------------ 4. plain layout
print("4. signs whose labels do not collide")
f = art._font(art.PRE_CAP * art.PPM_DIR * art.SS / 0.716)
for ring in (False, True):
    sp = spec("es", ring, (-90, "M-456", "Navalosa"), (0, "M-123", "Los Pinares"), (80, "", "Santa María"))
    lay = art.preavis_layout(sp, f)
    length = (art.PRE_RR if ring else 0.0) + art.PRE_LB
    check([a["place"] for a in lay] == ["l", "a", "r"] and all(np.isclose(np.linalg.norm(a["e"]), length) for a in lay),
          f"{'roundabout' if ring else 'junction'}: arms of the normal length, each label on the side it points to")

print(f"{bad} checks failed" if bad else "all checks passed")
sys.exit(1 if bad else 0)
