"""Invented test map: generates data/ (DEM, orthophoto in blocks, OSM of roads and buildings) for a small, flat map
to test vegetation, buildings and the other visual layers quickly without downloading anything.

Usage:  .venv\\Scripts\\python.exe tools\\synth_map.py --map testbed
Then the normal chain: network.py, terrain_tex.py, trees.py, build_track.py --install (see docs/quickstart.md).

The scene (local coordinates, m from the SW corner; 2 x 2 km window):
- road T-1 in a U (300..1700 m, open to the north), village crossing T-2 (y = 1000) through the village and T-3
  north over a 35 m hill (view from above the trees);
- village «Villaprueba» along the T-2 with buildings of every type villages.py reads (houses, flats, terraced
  houses, detached houses, garages, church, industrial buildings, shops, sheds);
- stands of each species of TREE_SPECIES at the points of STANDS in the config (dark crown patches in the photo);
- lone crowns in the rectangles of DEHESA in the config, [(x0, y0, x1, y1) UTM, spacing m], like a wooded pasture;
- rock west of the T-1, to test rocks.py (ROCK below): a wall 16 m high two metres from the asphalt, a flat area of VIEWPOINTS
  in the middle of bare rock, and a cliff 14 m deep under the road;
- with CHM_SYNTH = dict(shift=(dx, dy), tunnels=[(x0, y0, x1, y1) UTM], clearings=[...]) in the config, invented
  measured heights in data/canopy (tools/canopy.py): the crowns of the photo 12-20 m tall, a gap over the roads, and
  in the tunnels crowns over the road both in the photo and in the data (16 m); in the clearings crowns over the road
  in the photo only (the data sees the road clear); all of it moved (dx, dy) m from the photo.

With SCENE = "river" in the config (maps/testbed/river.py, 1 x 1 km window) the scene is another one, to test water.py:
- a river 40 m wide that flows south and goes down 1.5 % in a valley 6 m deep, as two polygons that touch at y = 500 (their
  mean heights are 6 m apart), with its centreline in two ways that meet somewhere else (y = 430);
- R-1 crosses it on a bridge (y = 700) and R-2 on an embankment (y = 300, also in the DEM); R-3 joins both
  (network.py makes one road of the three); a lake.

With SCENE = "route" (maps/testbed/route.py, 3 x 3 km window) it is the one to test ROUTE['exact']: see route_scene().

With SCENE = "islands" (maps/testbed/islands.py, 1 x 1 km window), the one to test ROUNDABOUT_ISLANDS: see islands_scene().

With SCENE = "covered" (maps/testbed/covered.py, 2 x 1 km window), the junctions inside galleries and tunnels: see covered_scene().
"""
from __future__ import annotations

import json

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter, zoom

import mapcfg as M

WIN = M.WIN
X0, Y0 = WIN["x0"], WIN["y0"]
RNG = np.random.default_rng(3)
BASE_Z = 600.0
HILL = dict(at=(1000.0, 1350.0), h=35.0, sigma=200.0)


# ------------------------------------------------------------------------------ geometry of the scene
def arc(c, r, a0, a1, n):
    a = np.radians(np.linspace(a0, a1, n))
    return np.column_stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a)])


def line(p, q, step=10.0):
    p, q = np.asarray(p, float), np.asarray(q, float)
    n = max(2, int(np.ceil(np.linalg.norm(q - p) / step)) + 1)
    return p + np.linspace(0, 1, n)[:, None] * (q - p)


def u_pts():
    """T-1: U open to the north (300,1750) -> south -> (1700,1750), with exact vertices at the junctions with the T-2."""
    a, b, r = 300.0, 1700.0, 200.0
    segs = [line((a, 1750), (a, 1000)), line((a, 1000), (a, a + r)), arc((a + r, a + r), r, 180, 270, 12),
            line((a + r, a), (b - r, a)), arc((b - r, a + r), r, -90, 0, 12), line((b, a + r), (b, 1000)),
            line((b, 1000), (b, 1750))]
    return np.vstack([s_[:-1] for s_ in segs[:-1]] + [segs[-1]])


ROADS = {   # ref -> (class, name, local points)
    "T-1": ("secondary", "Carretera de circunvalación", u_pts()),
    "T-2": ("tertiary", "Calle Mayor", np.vstack([line((300, 1000), (1000, 1000))[:-1], line((1000, 1000), (1700, 1000))])),
    "T-3": ("tertiary", "Camino de la Loma", line((1000, 1000), (1000, 1650))),
}
HWS = {"primary": 4.0, "secondary": 3.5, "tertiary": 3.0}

# rock beside the T-1 (x = 300, half-width 3.5 m), local coordinates: (y from, y to, m it goes up or down)
ROCK = [(1150.0, 1400.0, 16.0), (1400.0, 1540.0, 4.0), (1540.0, 1720.0, -14.0)]
ROCK_X = (205.0, 294.0)

# scene "river": see the docstring
SCENE = getattr(M.C, "SCENE", "village")
RIVER = dict(half=20.0, y=(100.0, 500.0, 900.0), way=(40.0, 430.0, 960.0), slope=0.015, depth=6.0, bank=3.0)
BRIDGE = (700.0, 34.0)                                          # y of the R-1, half-length of the bridge
FILL_Y = 300.0                                                  # y of the R-2
LAKE = dict(at=(200.0, 500.0), r=(70.0, 45.0), z=BASE_Z + 2.0)
if SCENE == "river":
    ROADS = {
        "R-1": ("secondary", "Carretera del Puente", line((100, BRIDGE[0]), (850, BRIDGE[0]))),
        "R-2": ("tertiary", "Carretera del Terraplén", line((100, FILL_Y), (850, FILL_Y))),
        "R-3": ("tertiary", "Camino de la Vega", line((850, FILL_Y), (850, BRIDGE[0]))),
    }


def route_scene():
    """Roads of the scene "route", with few points, as in OSM: [(tags, local points)]. The route goes east along the E-1 (y =
    600), turns 45 degrees into the E-2 and 90 degrees into the E-3 (y = 1500), goes back west and closes a loop on the E-3.
    Its junctions: T, Y at 15 degrees, triangle, X with the two arms 10 m apart, pairs of roads on the same side 10 to 60 m
    apart (S-<m>), a road of a higher class, a small roundabout, a large one with split accesses, and roads that join 12, 18
    and 30 m from the route (A-12, A-18, A-30)."""
    out = []

    def road(ref, cls, *pts, **tags):
        out.append((dict(highway=cls, name=ref, surface="asphalt", **({"ref": ref} if not ref.startswith("calle") else {}), **tags),
                    np.array(pts, float)))
    pairs = [(700, 10), (1000, 16), (1300, 20), (1600, 25), (1900, 30), (2240, 60)]
    apart = [x + s * g / 2 for x, g in pairs for s in (-1, 1)]
    meets = sorted(apart + [200, 350, 500, 440, 450, 820, 1085, 1115, 1700, 2500])
    for a, b in ((200, 820), (820, 1700), (1700, 2500)):          # OSM splits a road in several ways
        road("E-1", "tertiary", *[(x, 600) for x in meets if a <= x <= b])
    road("E-1", "tertiary", (2500, 600), (2650, 590), (2900, 590))          # it goes on, out of the route
    for x, g in pairs:
        for s in (-1, 1):
            road(f"S-{g}", "tertiary", (x + s * g / 2, 600), (x + s * (g / 2 + 12), 550), (x + s * (g / 2 + 55), 420), (x + s * (g / 2 + 70), 250))
    road("T-1", "tertiary", (350, 600), (350, 700), (300, 950))
    road("Y-1", "tertiary", (500, 600), (500 + 150 * np.cos(np.pi / 12), 600 + 150 * np.sin(np.pi / 12)), (760, 760), (770, 1000))
    road("TR-1", "tertiary", (1100, 1000), (1100, 800), (1100, 645))
    road("TR-1", "tertiary", (1100, 645), (1090, 622), (1085, 600))
    road("TR-1", "tertiary", (1100, 645), (1110, 622), (1115, 600))
    road("X-1", "tertiary", (440, 600), (440, 750), (450, 1000))
    road("X-1", "tertiary", (450, 600), (450, 480), (450, 250))
    road("E-2", "secondary", (2500, 600), (2600, 700), (2700, 800), (2740, 950), (2740, 1200), (2740, 1500))
    road("E-2", "secondary", (2740, 1500), (2740, 1700), (2720, 2300))      # it goes on north; not in the map
    # E-3 west, with a small roundabout at x = 2000 and a large one at x = 1400
    ring = lambda cx, cy, r, n: np.column_stack([cx + r * np.cos(np.arange(n + 1) * 2 * np.pi / n), cy + r * np.sin(np.arange(n + 1) * 2 * np.pi / n)])
    small, big = ring(2000, 1500, 12, 12), ring(1400, 1500, 25, 24)
    big[-1], small[-1] = big[0], small[0]
    road("E-3", "tertiary", (2740, 1500), (2500, 1500), (2400, 1500), (2250, 1505), (2100, 1500), tuple(small[0]))
    road("E-3", "tertiary", *small, junction="roundabout")
    road("R-1", "tertiary", tuple(small[3]), (2000, 1600), (2010, 1900))
    road("P-1", "primary", (2400, 1500), (2400, 1650), (2420, 1900), (2420, 2400))
    road("E-3", "tertiary", tuple(small[6]), (1900, 1500), (1700, 1495), (1500, 1500))
    road("E-3", "tertiary", (1500, 1500), (1460, 1508), tuple(big[2]), oneway="yes")
    road("E-3", "tertiary", tuple(big[22]), (1460, 1492), (1500, 1500), oneway="yes")
    road("E-3", "tertiary", *big, junction="roundabout")
    road("G-1", "tertiary", tuple(big[18]), (1400, 1400), (1390, 1200))
    road("E-3", "tertiary", tuple(big[12]), (1300, 1500), (1180, 1500), (910, 1500), (640, 1500), (580, 1500), (450, 1500))
    for x, d in ((1180, 30), (910, 18), (640, 12)):
        road(f"A-{d}", "tertiary", (x, 1500), (x, 1500 - d))
        road(f"A-{d}", "tertiary", (x, 1500 - d), (x + 50, 1500 - d - 40), (x + 70, 1250))
        road(f"A-{d}", "tertiary", (x, 1500 - d), (x - 50, 1500 - d - 40), (x - 70, 1250))
    road("E-3", "tertiary", (450, 1500), (350, 1520), (270, 1600), (260, 1800), (330, 1980), (500, 2050), (580, 1980), (590, 1800),
         (580, 1500))
    return out


HILLSIDE = (0.02, 0.09)                                         # slope to the east and to the north of the scene "islands"


def islands_scene():
    """Roads of the scene "islands": [(tags, local points)]. Two large roundabouts on a hillside. RA (radius 26 m): an access
    with a wide island (W-1), one so narrow that its island is only painted (N-1), one without ramps (S-1) and a normal one
    (M-1), which goes to RB (radius 20 m), where C-1 and C-2 arrive 26 m apart."""
    out = []

    def road(ref, cls, pts, **tags):
        out.append((dict(highway=cls, ref=ref, name=ref, surface="asphalt", **tags), np.array(pts, float)))

    roundabout = lambda ref, c, r, arms: split_roundabout(road, ref, c, r, arms)
    roundabout("RA", (370, 500), 26, [("W-1", "secondary", 180, 28, 55, [(230, 502), (150, 520), (90, 525)]),
                                      ("N-1", "tertiary", 90, 7, 24, [(372, 620), (420, 720), (520, 800), (640, 860)]),
                                      ("S-1", "tertiary", 270, 0, 0, [(370, 420), (330, 320), (240, 230), (130, 190)]),
                                      ("M-1", "secondary", 0, 20, 34, [(500, 497), (600, 497), (666, 500)])])
    roundabout("RB", (720, 500), 20, [("M-1", "secondary", 180, 18, 34, []),
                                      ("C-1", "tertiary", 40, 12, 28, [(830, 590), (900, 640), (930, 760)]),
                                      ("C-2", "tertiary", -36, 12, 28, [(830, 420), (900, 360), (930, 240)])])
    return out


def covered_scene():
    """Roads of the scene "covered": [(tags, local points)]. The GA-1 (y = 250) runs in an avalanche gallery at the foot of a
    ridge, and the TU-1 (y = 700) in a tunnel under a hill. Each one has a Y at about 25 degrees with a covered branch (GY-1, TY-1)
    and a T: the GT-1 enters the gallery in the open from the valley, and the TT-1 is a tunnel up to its own portal.
    To the east, without junctions: the TH-1 is a tunnel for OSM, but halfway up a hillside with almost no ground above; the TF-1
    goes through a thin spur in a short tunnel; and the PA-1, a primary road at 12 % along the edge of a slope, climbs over a second
    tunnel of the TU-1."""
    out = []

    def road(ref, cls, *pts, **tags):
        out.append((dict(highway=cls, ref=ref, name=ref, surface="asphalt", **tags), np.array(pts, float)))
    gal, tun = dict(tunnel="avalanche_protector"), dict(tunnel="yes", layer="-1")
    road("GA-1", "secondary", (0, 250), (250, 250))
    road("GA-1", "secondary", (250, 250), (450, 250), (620, 250), (760, 250), **gal)
    road("GA-1", "secondary", (760, 250), (2000, 250))
    road("GY-1", "tertiary", (450, 250), (400, 227), (350, 204), **gal)
    road("GY-1", "tertiary", (350, 204), (250, 158), (150, 130), (0, 120))
    road("GT-1", "tertiary", (620, 250), (620, 200), (620, 0))
    road("TU-1", "secondary", (0, 700), (300, 700))
    road("TU-1", "secondary", (300, 700), (450, 700), (600, 700), (740, 700), **tun)
    road("TU-1", "secondary", (740, 700), (1400, 700))
    road("TU-1", "secondary", (1400, 700), (1600, 700), **tun)
    road("TU-1", "secondary", (1600, 700), (2000, 700))
    road("TH-1", "secondary", (900, 480), (1000, 480))
    road("TH-1", "secondary", (1000, 480), (1200, 480), **tun)
    road("TH-1", "secondary", (1200, 480), (1300, 480))
    road("TF-1", "secondary", (1050, 880), (1200, 880))
    road("TF-1", "secondary", (1200, 880), (1300, 880), **tun)
    road("TF-1", "secondary", (1300, 880), (1390, 880))
    road("PA-1", "primary", (1500, 300), (1500, 1000))
    road("TY-1", "tertiary", (450, 700), (375, 665), (300, 630), **tun)
    road("TY-1", "tertiary", (300, 630), (200, 583), (0, 555))
    road("TT-1", "tertiary", (600, 700), (600, 780), (600, 880), **tun)
    road("TT-1", "tertiary", (600, 880), (600, 1000))
    return out


def covered_dem(X, Y):
    """The ridge over the gallery, with a gentle drop on its valley side, the hill of the tunnels, and to the east the hillside of
    the TH-1, the spur of the TF-1 and the ridge of the PA-1."""
    z = BASE_Z + 45 * np.exp(-((Y - 400) / 50) ** 2 / 2) * np.clip((X - 150) / 100, 0, 1) * np.clip((860 - X) / 100, 0, 1)
    z -= 3.0 * np.clip((246 - Y) / 15, 0, 1) * np.clip((X - 200) / 50, 0, 1) * np.clip((810 - X) / 50, 0, 1)
    inside = np.minimum.reduce([X - 304, 736 - X, Y - 590, 876 - Y])
    z += 45 * np.clip(inside / 45, 0, 1)
    ramp = lambda x0, x1, w: np.clip(np.minimum(X - x0, x1 - X) / w, 0, 1)
    z += np.interp(Y, [440, 472, 480, 530, 580, 650], [0, 0, 2.5, 28, 28, 0]) * ramp(990, 1210, 15)
    z += np.interp(Y, [856, 880, 910], [0, 11, 24]) * ramp(1202, 1298, 10)
    side = np.interp(X, [1498, 1525], [1.0, 0.7])                # the ground falls away beside the PA-1
    return z + np.interp(Y, [320, 770, 1000], [0, 54.0, 26.4]) * ramp(1402, 1598, 40) * side


def river_x(y):
    """x of the centreline of the river."""
    return 500.0 + 15.0 * np.sin((np.asarray(y, float) - 500.0) / 130.0)


def river_z(y):
    """Height of the water: it goes down to the south (600 m at y = 500)."""
    return BASE_Z + RIVER["slope"] * (np.asarray(y, float) - 500.0)


def river_rings():
    """The two polygons of the river, upstream first; they share the edge at y = RIVER["y"][1]."""
    out = []
    y0, y1, y2 = RIVER["y"]
    for a, b in ((y1, y2), (y0, y1)):
        y = np.linspace(a, b, int((b - a) / 10) + 1)
        x = river_x(y)
        q = np.vstack([np.column_stack([x - RIVER["half"], y]), np.column_stack([x + RIVER["half"], y])[::-1]])
        out.append(np.vstack([q, q[:1]]))
    return out


def lake_ring():
    a = np.radians(np.linspace(0, 360, 49))
    return np.column_stack([LAKE["at"][0] + LAKE["r"][0] * np.cos(a), LAKE["at"][1] + LAKE["r"][1] * np.sin(a)])


def river_ways():
    """[(OSM tags, local points)] of the water of the scene. The centreline goes downstream, as in OSM."""
    y0, y1, y2 = RIVER["way"]
    lines = [np.linspace(y2, y1, 40), np.linspace(y1, y0, 30)]
    return ([(dict(natural="water", water="river", name="Río Prueba"), q) for q in river_rings()]
            + [(dict(waterway="river", name="Río Prueba"), np.column_stack([river_x(y), y])) for y in lines]
            + [(dict(natural="water", water="lake", name="Laguna de Prueba"), lake_ring())])


def river_dem(X, Y):
    """Valley of the river (flat water, 1:bank sides), the embankment of the R-2 across it, and the lake in the plain."""
    plain = river_z(Y) + RIVER["depth"]
    d = np.abs(X - river_x(Y)) - RIVER["half"]
    z = np.minimum(river_z(Y) + np.maximum(d, 0) / RIVER["bank"], plain)
    z = np.maximum(z, np.minimum(river_z(FILL_Y) + 5.0 - np.maximum(np.abs(Y - FILL_Y) - 5.0, 0) / 1.5, plain))
    e = np.hypot((X - LAKE["at"][0]) / LAKE["r"][0], (Y - LAKE["at"][1]) / LAKE["r"][1])
    return np.where(e < 1.4, np.minimum(z, LAKE["z"] + np.maximum(e - 1, 0) * 12), z)


def split_roundabout(road, ref, c, r, arms, cls="secondary"):
    """A large roundabout as OSM draws it. road(name, class, points, **tags) adds a way. arms: (road, class, angle of the
    access, m between the ends of its ramps or 0, m from the ring to the tip, rest): with a gap, the entry and the exit are two
    one-way ways that meet at the tip (an island between them), and the rest of the road goes on from the tip."""
    on = lambda a, d=0.0: (c[0] + (r + d) * np.cos(a), c[1] + (r + d) * np.sin(a))
    cuts = []
    for name, cls_, deg, gap, length, rest in arms:
        a, h = np.radians(deg), gap / 2 / r
        if not gap:
            cuts.append(a)
            road(name, cls_, [on(a), *rest])
            continue
        cuts += [a - h, a + h]
        tip = on(a, length)
        # the traffic goes round anticlockwise: the exit comes before the entry
        road(name, cls_, [tip, on(a + 0.45 * h, 0.45 * length), on(a + h)], oneway="yes")
        road(name, cls_, [on(a - h), on(a - 0.45 * h, 0.45 * length), tip], oneway="yes")
        if rest:
            road(name, cls_, [tip, *rest])
    a = np.unique(np.round(np.r_[np.array(cuts) % (2 * np.pi), np.arange(24) * 2 * np.pi / 24], 6))
    a = a[np.r_[True, np.diff(a) > 0.04] | np.isin(a, np.round(np.array(cuts) % (2 * np.pi), 6))]
    ring = [on(v) for v in a]
    road(ref, cls, ring + ring[:1], junction="roundabout")


# ------------------------------------------------------------------------------ scene "village": the mountain to the north
# The window of testbed is 2 x 3 km: the plain with the village is the south 2 km (y < 1750, as it was), and to the north a
# sierra with a pass, a gorge with a river, a tunnel, bridges, a viaduct, a dam and a hamlet across a border.
# Roads of the mountain: (ref, class, name, [(x, y, z)]) with z the height of the road (None = the terrain); the DEM is
# cut and filled to them (as a real DEM has the platform of its roads), except on bridges and in tunnels.
SMALL_RA = ((300.0, 1000.0), 20.0)          # small roundabout of the T-1 and the T-2 (no islands)
BIG_RA = ((1700.0, 1000.0), 26.0)           # large roundabout with split accesses (ROUNDABOUT_ISLANDS)
# river: upstream first (the reservoir north of the dam, then the gorge, then the plain to the east edge)
RIVER_N = [(1650, 3200), (1655, 2900), (1652, 2700), (1655, 2480), (1622, 2420), (1585, 2360), (1620, 2300), (1655, 2240),
           (1655, 2060), (1690, 1960), (1760, 1900), (1880, 1865), (2000, 1855), (2150, 1850)]
RIVER_HALF = 12.0                           # m: half the width of the water
RIVER_PLAIN = dict(z=605.0, slope=0.004)    # height of the water at the downstream end, and slope in the plain
GORGE = dict(start=1990.0, full=2060.0, slope=0.02, floor=48.0, wall=2.5)   # y where the gorge starts; half-width of its floor
VALLEY = dict(floor=14.0, side=0.25)        # the river in the plain: a shallow valley
DAM_Y, DAM_H = 2900.0, 20.0                 # the dam across the gorge, and the reservoir level over the river below it
# a stream down the valley north of the pass to the river (a culvert under the P-1); its valley, 1:3 sides
STREAM = [(900, 2700), (1100, 2745), (1300, 2735), (1480, 2700), (1560, 2650), (1652, 2615)]
STREAM_TOP, STREAM_SIDE = 696.0, 0.35
SADDLE = (800.0, 2550.0)
PEAKS = [((150, 2650), 130.0, 180.0), ((1300, 2400), 110.0, 180.0)]
HAMLET = (1900.0, 2800.0)
VIEW_PARK = [(98, 2195), (123, 2195), (123, 2225), (98, 2225)]      # car park of a viewpoint at the second hairpin
DAM_PARK = [(1703, 2848), (1728, 2848), (1728, 2878), (1703, 2878)]  # car park at the end of the G-1, below the dam
CRAG = dict(at=(470.0, 2150.0), r=120.0, h=4.0, step=5.0)   # craggy hillside: knobs and ledges, crossed by the P-1
QUARRY = [(435, 2110, None), (445, 2140, None), (470, 2175, None), (505, 2210, None), (530, 2228, None)]  # spur up the crag
TRACK = [(280, 1000), (200, 1004), (120, 990), (40, 1000), (0, 1002)]  # dirt track through the beech wood
CAMERA = (1000.0, 300.0, "70")                  # on the straight of the U: 1 km of road before it both ways             # fixed speed camera on the T-1 (x, y, maxspeed)
BORDER_Y = [(-1500, 2565), (800, 2550), (1300, 2600), (1655, 2660), (3500, 2660)]   # Spain (south) / France (north)


def hairpin(c, r, a0, a1, n=8):
    return [tuple(q) for q in arc(c, r, a0, a1, n)]


def mountain_roads():
    """[(ref, class, name, [(x, y, z)], {tags of stretches})]: z None = terrain; the stretches are bridges and tunnels."""
    p1 = ([(300, 1750, None), (300, 1830, 596.0), (335, 1878, None)] + [(x, y, None) for x, y in hairpin((720, 2010), 20, -90, 90)]
          + [(x, y, None) for x, y in hairpin((150, 2210), 20, 270, 90)]
          + [(SADDLE[0], SADDLE[1], 715.0), (1000, 2720, None), (1250, 2800, None), (1500, 2760, None), (1590, 2640, None),
             (1630, 2540, None), (1640, 2536, 623.0), (1677, 2519, 623.0), (1695, 2510, None)])
    # heights of the hairpins: 7-8 % up to the pass, 8.5 % down to the gorge
    z_at = {(720, 1990): 628.0, (720, 2030): 631.0, (150, 2190): 674.0, (150, 2230): 678.0}
    p1 = [(x, y, z_at.get((round(x), round(y)), z)) for x, y, z in p1]
    g1 = [(1700, 1750, None), (1700, 1900, 615.5), (1700, 1925, 615.5), (1700, 1980, 615.5)]
    g1 += [(1697 if y < 2100 else 1695, y, river_z_at(y) + 2.5) for y in range(2060, 2880, 20)]   # 2.5 m over the water
    h1 = [(1375, 2780, None), (1381, 2815, None), (1420, 2828, None), (1560, 2800, 668.0), (1588, 2800, 668.0), (1716, 2800, 668.0), (1780, 2800, 668.0), (HAMLET[0], HAMLET[1], 667.0), (1990, 2802, None)]
    return [("P-1", "secondary", "Carretera del Puerto", p1, dict(bridge=[((1640, 2536), (1677, 2519))])),
            ("G-1", "tertiary", "Carretera de la Hoz", g1,
             dict(bridge=[((1700, 1925), (1700, 1980))], tunnel=[((1695, 2280), (1695, 2440))])),
            ("D 45", "tertiary", "Camino de Bourg-d'Essai", h1, dict(bridge=[((1588, 2800), (1716, 2800))])),
            ("Q-1", "tertiary", "Camino de la Cantera", QUARRY, {})]       # T-junction on the traverse of the P-1


def _dense(poly, step=2.0):
    poly = np.asarray(poly, float)
    return np.vstack([line(a, b, step)[:-1] for a, b in zip(poly[:-1], poly[1:])] + [poly[-1:]])


def river_line():
    """Dense centreline of the river (upstream first) and the height of its water at each point."""
    p = _dense(RIVER_N, 2.0)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    from_end = s[-1] - s
    z = RIVER_PLAIN["z"] + RIVER_PLAIN["slope"] * from_end
    g = p[:, 1] >= GORGE["start"]                      # in the gorge it goes down faster
    if g.any():
        i0 = np.flatnonzero(g)[-1]                     # the last point of the gorge (downstream)
        z[: i0 + 1] = z[i0] + GORGE["slope"] * (s[i0] - s[: i0 + 1])
    return p, z


def river_z_at(y):
    """Height of the water at the point of the river at that y (in the gorge)."""
    p, z = river_line()
    return float(z[np.argmin(np.abs(p[:, 1] - y) + 1e3 * (p[:, 1] < GORGE["start"]))])


def massif(X, Y):
    """The sierra: rises from y = 1800 to the ridge at y = 2550 (lower at the saddle), falls to the north; two peaks."""
    sx = 125.0 - 25.0 * np.exp(-((X - SADDLE[0]) / 250.0) ** 2)
    sx = np.where(X > 1720, sx * (1 - 0.5 * np.clip((X - 1720) / 60, 0, 1)), sx)      # lower east of the gorge
    t = np.clip((Y - 1800.0) / 750.0, 0, 1)
    n = np.clip((3000.0 - Y) / 450.0, 0, 1)
    f = np.where(Y <= 2550, 0.7 * t + 0.3 * t * t * (3 - 2 * t), 0.25 + 0.75 * n * n * (3 - 2 * n))
    z = sx * f
    for (px, py), h, sg in PEAKS:
        z = z + h * np.exp(-((X - px) ** 2 + (Y - py) ** 2) / (2 * sg ** 2))
    return z


def crag(X, Y):
    """Knobs of a few m and ledges (terraces CRAG["step"] m apart, mostly kept) on a patch of the hillside: rough ground
    for the junction of the Q-1 and the verges of the P-1 (narrowed verges, verges laid on rough terrain)."""
    (cx, cy), r = CRAG["at"], CRAG["r"]
    w = np.clip(1.4 - np.hypot(X - cx, Y - cy) / r, 0, 1)
    if not w.any():
        return np.zeros_like(X)
    n = gaussian_filter(np.random.default_rng(41).standard_normal(X.shape), 3.0)
    knobs = CRAG["h"] * n / max(n[w > 0].std(), 1e-6)
    base = massif(X, Y) + knobs
    ledges = np.floor(base / CRAG["step"]) * CRAG["step"] + CRAG["step"] * np.clip((base / CRAG["step"]) % 1 * 3 - 2, 0, 1)
    return w * (knobs + 0.8 * (ledges - base))


def _near(X, Y, pts):
    """Distance from each point to a dense polyline, and the index of the nearest point of it."""
    from scipy.spatial import cKDTree
    d, i = cKDTree(pts).query(np.column_stack([X.ravel(), Y.ravel()]))
    return d.reshape(X.shape), i.reshape(X.shape)


def road_profile(pts):
    """Dense (x, y) and z of a mountain road: the given heights, linear between them; None ends take the terrain."""
    xy = np.array([(x, y) for x, y, _ in pts], float)
    seg = [line(a, b, 2.0) for a, b in zip(xy[:-1], xy[1:])]
    p = np.vstack([q[:-1] for q in seg] + [xy[-1:]])
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    sv = np.r_[0, np.cumsum([np.hypot(*(b - a)) for a, b in zip(xy[:-1], xy[1:])])]
    zv = np.array([np.nan if z is None else z for _, _, z in pts])
    return p, s, sv, zv


def _stretch_mask(p, stretches):
    m = np.zeros(len(p), bool)
    for a, b in stretches:
        ia, ib = (int(np.argmin(np.hypot(*(p - q).T))) for q in (a, b))
        m[min(ia, ib): max(ia, ib) + 1] = True
    return m


def mountain_dem(X, Y, z):
    """The north of the scene "village" over the terrain z of the plain: sierra, gorge, river, stream, reservoir, and the
    platforms of the roads. Returns the new z and the mountain roads with their heights [(ref, class, name, p, zr, tags)]."""
    z = z + massif(X, Y) + crag(X, Y)
    rp, rz = river_line()
    d, i = _near(X, Y, rp)
    zr = rz[i]
    g = np.clip((rp[i, 1] - GORGE["start"]) / (GORGE["full"] - GORGE["start"]), 0, 1)       # 0 plain .. 1 gorge
    floor = VALLEY["floor"] + g * (GORGE["floor"] - VALLEY["floor"])
    side = VALLEY["side"] + g * (GORGE["wall"] - VALLEY["side"])
    z = np.minimum(z, zr + 1.0 + np.maximum(d - floor, 0) * side)
    # the stream: a ravine from the ridge down to the river
    sp = _dense(STREAM, 2.0)
    ss = np.r_[0, np.cumsum(np.hypot(*np.diff(sp, axis=0).T))]
    end = float(rz[np.argmin(np.hypot(*(rp - sp[-1]).T))]) + 0.5
    sz = STREAM_TOP + (end - STREAM_TOP) * ss / ss[-1]
    ds, js = _near(X, Y, sp)
    z = np.minimum(z, sz[js] + np.maximum(ds - 3.0, 0) * STREAM_SIDE)
    # the platforms of the roads: cut and fill at 1:1.5 down to the natural ground, not on bridges nor in tunnels
    roads = []
    for ref, cls, name, pts, st in mountain_roads():
        p, s, sv, zv = road_profile(pts)
        for k in (0, -1):                                      # ends on the terrain
            if np.isnan(zv[k]):
                j = np.argmin(np.hypot(X - pts[k][0], Y - pts[k][1]))
                zv[k] = z.ravel()[j]
        ok = ~np.isnan(zv)
        zp = np.interp(s, sv[ok], zv[ok])
        skip = _stretch_mask(p, st.get("bridge", []) + st.get("tunnel", []))
        dr, ir = _near(X, Y, p[~skip])
        hw = 4.0 if cls == "secondary" else 3.5
        dd = np.maximum(dr - hw - 2.0, 0) / 0.67
        zz = zp[~skip][ir]
        z = np.clip(z, zz - dd, zz + dd)
        roads.append((ref, cls, name, p, zp, st))
    # the reservoir: a flat sheet north of the dam, as high as its walls let it
    lvl = river_z_at(DAM_Y) + DAM_H
    z = np.where((Y > DAM_Y + 4) & (z < lvl) & (d < GORGE["floor"] + 30), lvl, z)
    # the water of the river: its surface (the DEM of a real river)
    z = np.where((d < RIVER_HALF) & (rp[i, 1] < DAM_Y), np.minimum(z, zr), z)
    return z, roads


def village_ways():
    """Roads of the scene "village" as OSM ways [(tags, local points)]: the U of the T-1 with a small roundabout where the
    T-2 leaves it (west) and a large one with split accesses where the T-2 joins it again (east), the T-3 up the hill, and
    the mountain roads, cut into ways at their bridges and tunnels."""
    out = []

    def road(ref, cls, pts, **tags):
        out.append((dict(highway=cls, ref=ref, name=NAMES.get(ref, ref), surface="asphalt", **tags), np.array(pts, float)))
    (cx, cy), r = SMALL_RA
    ring = [(cx + r * np.cos(a), cy + r * np.sin(a)) for a in np.radians(np.arange(0, 360, 15))]
    road("RO-1", "secondary", ring + ring[:1], junction="roundabout")
    road("T-1", "secondary", line((300, 1750), (cx, cy + r)))
    a, b = 300.0, 1700.0
    (ex, ey), er = BIG_RA
    tip_s = ey - er - 45.0
    south = np.vstack([line((a, cy - r), (a, a + 200))[:-1], arc((a + 200, a + 200), 200, 180, 270, 12)[:-1],
                       line((a + 200, a), (b - 200, a))[:-1], arc((b - 200, a + 200), 200, -90, 0, 12)[:-1],
                       line((b, a + 200), (b, tip_s))])
    road("T-2", "tertiary", np.vstack([line((cx + r, cy), (1000, 1000))[:-1], line((1000, 1000), (ex - er - 34, ey))]))
    split_roundabout(road, "RO-2", BIG_RA[0], er,
                     [("T-2", "tertiary", 180, 20, 34, []),
                      ("T-1", "secondary", 270, 24, 45, [tuple(q) for q in south[::-1][1:]]),
                      ("T-1", "secondary", 90, 0, 0, [tuple(q) for q in line((ex, ey + er), (b, 1750))[1:]])])
    road("T-3", "tertiary", line((1000, 1000), (1000, 1650)))
    for ref, cls, name, pts, st in mountain_roads():
        xy = np.array([(x, y) for x, y, _ in pts], float)
        cuts = []                                       # (index of the first vertex, of the last, tags)
        for kind, tags in (("bridge", dict(bridge="yes", layer="1")), ("tunnel", dict(tunnel="yes", layer="-1"))):
            for p0, p1 in st.get(kind, []):
                i0, i1 = sorted(int(np.argmin(np.hypot(*(xy - q).T))) for q in (p0, p1))
                cuts.append((i0, i1, tags))
        k = 0
        for i0, i1, tags in sorted(cuts, key=lambda c: c[0]):
            if i0 > k:
                road(ref, cls, xy[k: i0 + 1])
            road(ref, cls, xy[i0: i1 + 1], **tags)
            k = i1
        road(ref, cls, xy[k:])
    out.append((dict(highway="track", name="Camino del Hayedo", surface="unpaved", tracktype="grade3"), np.array(TRACK, float)))
    return out


NAMES = {"T-1": "Carretera de circunvalación", "T-2": "Calle Mayor", "T-3": "Camino de la Loma", "RO-1": "Glorieta del Hayedo",
         "RO-2": "Glorieta del Polígono", "P-1": "Carretera del Puerto", "G-1": "Carretera de la Hoz",
         "D 45": "Camino de Bourg-d'Essai", "Q-1": "Camino de la Cantera"}
ROUTE_WAYS = (route_scene() if SCENE == "route" else islands_scene() if SCENE == "islands"
              else covered_scene() if SCENE == "covered"
              else village_ways() if SCENE == "village" else [])
if ROUTE_WAYS:
    ROADS = {}


def rect(cx, cy, w, d, ang=0.0):
    c, s = np.cos(ang), np.sin(ang)
    q = np.array([(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)])
    return q @ np.array([[c, s], [-s, c]]) + (cx, cy)


def ell(cx, cy, w, d, cut_w, cut_d, flip):
    """L-shaped plan: rectangle w x d with one corner (cut_w x cut_d) removed, towards the street (flip = -1 to the south)."""
    x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - d / 2, cy + d / 2
    if flip > 0:     # street to the south: the notch in the NE corner
        q = [(x0, y0), (x1, y0), (x1, y1 - cut_d), (x1 - cut_w, y1 - cut_d), (x1 - cut_w, y1), (x0, y1)]
    else:
        q = [(x0, y0), (x1 - cut_w, y0), (x1 - cut_w, y0 + cut_d), (x1, y0 + cut_d), (x1, y1), (x0, y1)]
    return np.array(q, float)


def buildings():
    """[(local ring, OSM tags)] and places of worship."""
    out = []
    rng = np.random.default_rng(5)
    # old town: two rows on each side of the T-2 between x = 760 and 1240 (terraced houses, flats, row houses)
    for side in (1, -1):
        for row, (dy0, dd) in enumerate(((9.0, 11.0), (30.0, 10.0))):
            x = 760.0
            while x < 1240:
                if abs(x - 1000) < 14:                     # the T-3 and the square
                    x = 1014.0 if x < 1000 else x + 4; continue
                w = rng.uniform(8, 14)
                if side > 0 and row == 0 and 1030 <= x <= 1090:   # church plot
                    x = 1094.0; continue
                d = dd + rng.uniform(-2, 3)
                cy = 1000 + side * (dy0 + d / 2)
                r = rng.random()
                if row == 0 and r < 0.18:
                    tg = {"building": "apartments", "building:levels": str(rng.integers(3, 5))}
                    if rng.random() < 0.5:
                        tg["roof:shape"] = "flat"
                elif row == 0 and r < 0.30:
                    tg = {"building": "terrace", "building:levels": "2"}
                elif r < 0.42 and w > 10:
                    poly = ell(x + w / 2, cy, w, d, w * 0.45, d * 0.4, side)
                    out.append((poly, {"building": "house", "building:levels": "2"})); x += w + rng.uniform(0, 1.5); continue
                elif row == 1 and r < 0.55:
                    tg = {"building": rng.choice(["garage", "shed", "barn"])}
                    w = min(w, 8); d = min(d, 7)
                    cy = 1000 + side * (dy0 + d / 2)
                else:
                    tg = {"building": "house"}
                    if rng.random() < 0.5:
                        tg["building:levels"] = str(rng.choice([1, 2, 2, 3]))
                out.append((rect(x + w / 2, cy, w, d), tg))
                x += w + (rng.uniform(0, 1.0) if row == 0 else rng.uniform(1, 4))
    # church on the square, north of the village crossing (with its place of worship)
    out.append((rect(1062, 1024, 30, 15), {"building": "church", "name": "Iglesia de San Prueba"}))
    worship = [(1062.0, 1024.0)]
    # detached houses with a garden on the outskirts (west and east of the old town)
    for x in list(np.arange(660, 750, 24)) + list(np.arange(1270, 1360, 24)):
        for side in (1, -1):
            if rng.random() < 0.15:
                continue
            w, d = rng.uniform(9, 13), rng.uniform(8, 11)
            tg = {"building": rng.choice(["detached", "house", "detached"]), "building:levels": str(rng.choice([1, 2]))}
            if rng.random() < 0.5:
                tg["roof:shape"] = "hipped"
            out.append((rect(x, 1000 + side * rng.uniform(22, 30), w, d, rng.uniform(-0.15, 0.15)), tg))
            if rng.random() < 0.5:                           # garage or garden shed
                out.append((rect(x + w / 2 + 3, 1000 + side * 42, 4.5, 6), {"building": "garage"}))
    # industrial estate south of the T-2, to the east: industrial buildings, warehouses, shops, farm shed and canopy
    ind = [((1450, 940), (40, 22), {"building": "industrial"}), ((1510, 940), (28, 22), {"building": "warehouse"}),
           ((1570, 945), (34, 18), {"building": "commercial", "roof:shape": "flat"}),
           ((1470, 880), (50, 26), {"building": "warehouse"}), ((1550, 885), (36, 30), {"building": "industrial"}),
           ((1400, 950), (18, 14), {"building": "retail", "roof:shape": "flat"}),
           ((1630, 940), (14, 9), {"building": "roof"}),
           ((1440, 820), (30, 14), {"building": "agricultural"}), ((1500, 820), (22, 12), {"building": "barn"}),
           ((1545, 820), (12, 8), {"building": "farm_auxiliary"})]
    for (cx, cy), (w, d), tg in ind:
        out.append((rect(cx, cy, w, d), tg))
    # isolated farm next to the T-1 (south): farmhouse, barn and sheds
    for (cx, cy), (w, d), tg in [((800, 335), (14, 10), {"building": "farm"}), ((825, 340), (20, 9), {"building": "barn"}),
                                 ((790, 352), (8, 5), {"building": "shed"})]:
        out.append((rect(cx, cy + 20, w, d), tg))
    # set back from the T-1 (y = 300, half-width 3 m), to test barriers.py: facades at (x, m from the edge of the asphalt)
    for x, dist in BARRIER_HOUSES:
        out.append((rect(x, 300 - 3 - dist - 4, 11, 8), {"building": "house", "building:levels": "2"}))
    # the hamlet across the border, along the D 45 (y = 2800) on the east rim of the gorge, with a small chapel
    hr = np.random.default_rng(8)
    for x in (1845, 1868, 1890, 1935, 1958, 1980):
        for side in (1, -1):
            if hr.random() < 0.2:
                continue
            w, d = hr.uniform(8, 12), hr.uniform(8, 11)
            tg = {"building": hr.choice(["house", "house", "farm", "barn"]), "building:levels": str(hr.choice([1, 2, 2]))}
            out.append((rect(x, HAMLET[1] + side * hr.uniform(14, 20), w, d, hr.uniform(-0.1, 0.1)), tg))
    out.append((rect(1913, 2822, 14, 8), {"building": "chapel"}))
    worship.append((1913.0, 2822.0))
    return out, worship


BARRIER_HOUSES = [(600, 8), (720, 15), (850, 35), (990, 45), (1100, 18), (1135, 16), (1180, 20)]


def fields():
    """Crop parcels of the config (FIELDS): [(OSM tags, local ring, spacing, angle)]."""
    return [(t, np.array(list(p) + [p[0]], float), s, a) for t, p, s, a in getattr(M.C, "FIELDS", [])]


def field_marks(ring, spacing, angle):
    """What is seen of a parcel in the photo: crown centres (two spacings) or row segments (one)."""
    from matplotlib.path import Path
    a = np.radians(angle)
    u, v = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    c = ring[:-1].mean(0); R = np.hypot(*(ring.max(0) - ring.min(0)))
    along = spacing[1] if len(spacing) > 1 else 1.0
    I, J = np.meshgrid(np.arange(-int(R / along), int(R / along) + 1), np.arange(-int(R / spacing[0]), int(R / spacing[0]) + 1))
    P = c + I.ravel()[:, None] * along * u + J.ravel()[:, None] * spacing[0] * v
    return P[Path(ring).contains_points(P, radius=0) & (np.abs(P - c) < np.ptp(ring, axis=0) / 2 - 2).all(1)], u


# ------------------------------------------------------------------------------ DEM
def _noise(draw, shape):
    """draw(shape) from the scene's generator for the square of the window and from another one for what a taller window
    adds to the north: so the south of a window that grew to the north is drawn as it was."""
    ny, nx = shape
    if ny <= nx:
        return draw(shape)
    rest = getattr(np.random.default_rng(31), draw.__name__)((ny - nx, nx))
    return np.vstack([draw((nx, nx)), rest])


def make_dem():
    res = 5.0
    nx, ny = int((WIN["w"] + 2000) / res), int((WIN["h"] + 2000) / res)
    xs = -1000 + (np.arange(nx) + 0.5) * res
    ys = -1000 + (np.arange(ny) + 0.5) * res
    X, Y = np.meshgrid(xs, ys)                                   # row 0 = south
    hx, hy = HILL["at"]
    z = BASE_Z + HILL["h"] * np.exp(-((X - hx) ** 2 + (Y - hy) ** 2) / (2 * HILL["sigma"] ** 2))
    z += 2.0 * gaussian_filter(_noise(RNG.standard_normal, X.shape), 30)    # gentle undulation of a few m
    if SCENE == "route":                                            # long hills: the roads cross them sideways and head-on
        z += 5 * np.sin(X / 130) * np.cos(Y / 170)
    z += 0.015 * (X - 1000) + 0.006 * (Y - 1000)                    # very slight general slope
    if SCENE == "village":
        bumps = 1.2 * gaussian_filter(np.random.default_rng(6).standard_normal(X.shape), 1.2) / 0.23
        for y0, y1, h in ROCK:
            inside = np.clip(np.minimum(Y - y0, y1 - Y) / 25.0, 0, 1)
            face = np.clip((ROCK_X[1] - X) * 1.7 / abs(h), 0, 1) * np.clip((X - 130.0) / 75.0, 0, 1)
            z += inside * face * (h + bumps * (X < ROCK_X[1] - 10))
    if SCENE == "islands":
        z = BASE_Z + HILLSIDE[0] * (X - 500) + HILLSIDE[1] * (Y - 500) + 2.0 * np.sin(X / 60) * np.cos(Y / 45)
    if SCENE == "covered":
        z = covered_dem(X, Y)
    if SCENE == "river":
        z = river_dem(X, Y) + 0.1 * gaussian_filter(np.random.default_rng(4).standard_normal(X.shape), 1)
    if SCENE == "village":
        z, _ = mountain_dem(X, Y, z)
    M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(M.DEM_NPY, z.astype(np.float32))
    M.DEM_META.write_text(json.dumps(dict(crs=M.CRS, x0=X0 - 1000 + res / 2, y0=Y0 - 1000 + res / 2, res=res,
                                          shape=[ny, nx], window=WIN, sea=False, source="invented (synth_map.py)"),
                                     indent=1), encoding="utf-8")
    return z, -1000 + res / 2, -1000 + res / 2, res


# ------------------------------------------------------------------------------ OSM
def make_osm(blds, worship):
    T = M.to_lonlat()
    def geom(p):
        lon, lat = T.transform(p[:, 0] + X0, p[:, 1] + Y0)
        return [{"lat": float(a), "lon": float(o)} for o, a in zip(lon, lat)]
    els, nid = [], 1
    for tags, p in ROUTE_WAYS:
        els.append(dict(type="way", id=nid, tags=tags, geometry=geom(p))); nid += 1
    for ref, (cls, name, p) in ROADS.items():
        if SCENE == "river" and ref == "R-1":                       # three segments: the one in the middle is the bridge
            xb = float(river_x(BRIDGE[0])); a, b = (xb - BRIDGE[1], BRIDGE[0]), (xb + BRIDGE[1], BRIDGE[0])
            for q, extra in ((line(p[0], a), {}), (line(a, b), dict(bridge="yes", layer="1")), (line(b, p[-1]), {})):
                els.append(dict(type="way", id=nid, geometry=geom(q),
                                tags=dict(highway=cls, ref=ref, name=name, surface="asphalt", **extra)))
                nid += 1
            continue
        els.append(dict(type="way", id=nid, tags=dict(highway=cls, ref=ref, name=name, surface="asphalt"), geometry=geom(p)))
        nid += 1
    # OSM forests with their leaf type (tree_weights(forest=...)) in the stands
    for sp, (ux, uy), r in getattr(M.C, "STANDS", []):
        leaf = "needleleaved" if sp in ("pino", "abeto", "alerce", "enebro") else "broadleaved"
        ring = arc((ux - X0, uy - Y0), r, 0, 360, 24)
        els.append(dict(type="way", id=nid, tags=dict(landuse="forest", leaf_type=leaf), geometry=geom(ring))); nid += 1
    for tags, ring, _, _ in fields():
        els.append(dict(type="way", id=nid, tags=tags, geometry=geom(ring))); nid += 1
    if SCENE == "river":
        for tags, q in river_ways():
            els.append(dict(type="way", id=nid, tags=tags, geometry=geom(q))); nid += 1
    elif SCENE == "village":
        lon, lat = T.transform(1000 + X0, 1000 + Y0)
        els.append(dict(type="node", id=nid, lat=lat, lon=lon, tags=dict(place="village", name="Villaprueba"))); nid += 1
        res_ring = np.array([(640, 940), (1370, 940), (1370, 1060), (640, 1060), (640, 940)], float)
        els.append(dict(type="way", id=nid, tags=dict(landuse="residential"), geometry=geom(res_ring))); nid += 1
        for tags, q in mountain_areas():
            if len(q) == 1:
                lon, lat = T.transform(q[0][0] + X0, q[0][1] + Y0)
                els.append(dict(type="node", id=nid, lat=float(lat), lon=float(lon), tags=tags))
            else:
                els.append(dict(type="way", id=nid, tags=tags, geometry=geom(np.asarray(q, float))))
            nid += 1
    (M.DATA / "osm").mkdir(parents=True, exist_ok=True)
    M.OSM.write_text(json.dumps({"elements": els}), encoding="utf-8")
    bels = []
    for poly, tg in blds:
        bels.append(dict(type="way", id=nid, tags=tg, geometry=geom(np.vstack([poly, poly[:1]])))); nid += 1
    for x, y in worship:
        lon, lat = T.transform(x + X0, y + Y0)
        bels.append(dict(type="node", id=nid, lat=lat, lon=lon, tags=dict(amenity="place_of_worship", religion="christian")))
        nid += 1
    M.OSM_BUILDINGS.write_text(json.dumps({"elements": bels}), encoding="utf-8")
    for f in ("dams.json", "water_areas.json", "viewpoints.json"):                   # no dams, rivers or car parks
        (M.DATA / "osm" / f).write_text('{"elements": []}', encoding="utf-8")
    if SCENE == "village":
        write_mountain_extras(geom, nid)


def river_outline():
    """Outline of the water of the river from the dam to past the east edge, as OSM draws a wide river."""
    p, _ = river_line()
    p = p[p[:, 1] < DAM_Y][::5]
    t = np.gradient(p, axis=0)
    t /= np.hypot(*t.T)[:, None]
    n = np.column_stack([-t[:, 1], t[:, 0]])
    a, b = p + RIVER_HALF * n, p - RIVER_HALF * n
    return np.vstack([a, b[::-1], a[:1]])


def mountain_areas():
    """[(tags, local points)] of the north of the scene "village" for osm.json (one point: a node)."""
    reservoir = [(1601, DAM_Y + 3), (1709, DAM_Y + 3), (1706, 3250), (1594, 3250), (1601, DAM_Y + 3)]
    hamlet = [(1835, 2765), (1995, 2765), (1995, 2840), (1835, 2840), (1835, 2765)]
    rp = [q for q in RIVER_N if q[1] < DAM_Y]
    return [(dict(natural="water", water="river", name="Río Prueba"), river_outline()),
            (dict(waterway="river", name="Río Prueba"), [(1655, DAM_Y)] + rp),
            (dict(natural="water", water="reservoir", name="Embalse de la Hoz"), reservoir),
            (dict(waterway="stream", name="Arroyo del Puerto"), STREAM),
            (dict(place="hamlet", name="Bourg-d'Essai"), [HAMLET]),
            (dict(landuse="residential"), hamlet),
            (dict(mountain_pass="yes", natural="saddle", name="Puerto de Prueba", ele="715", **{"name:fr": "Col d'Essai"}), [SADDLE]),
            (dict(natural="peak", name="Pico Mayor", ele="839"), [PEAKS[0][0]]),
            (dict(natural="peak", name="Pico de la Hoz", ele="764"), [PEAKS[1][0]])]


def write_mountain_extras(geom, nid):
    """dams.json, viewpoints.json, speed_cameras.json and boundaries.json of the scene "village": as fetch_osm.py would
    write them, with what the scene has (the reservoir dam, two car parks with views, a speed camera, a border)."""
    T = M.to_lonlat()

    def node(i, x, y, tags):
        lon, lat = T.transform(x + X0, y + Y0)
        return dict(type="node", id=i, lat=float(lat), lon=float(lon), tags=tags)
    way = lambda i, tags, q: dict(type="way", id=i, tags=tags, geometry=geom(np.asarray(q, float)))
    rp = [(1655, DAM_Y)] + [q for q in RIVER_N if q[1] < DAM_Y]
    dams = [way(nid + 1, dict(waterway="dam", name="Presa de la Hoz"), [(1592, DAM_Y + 2), (1718, DAM_Y + 2)]),
            way(nid + 2, dict(waterway="river", name="Río Prueba"), rp),
            way(nid + 3, dict(waterway="stream", name="Arroyo del Puerto"), STREAM)]
    (M.DATA / "osm" / "dams.json").write_text(json.dumps({"elements": dams}), encoding="utf-8")
    views = [way(nid + 4, dict(amenity="parking", parking="surface"), VIEW_PARK + VIEW_PARK[:1]),
             node(nid + 5, 110, 2210, dict(tourism="viewpoint", name="Mirador del Puerto")),
             way(nid + 6, dict(amenity="parking", parking="surface"), DAM_PARK + DAM_PARK[:1])]
    (M.DATA / "osm" / "viewpoints.json").write_text(json.dumps({"elements": views}), encoding="utf-8")
    cams = [node(nid + 7, CAMERA[0], CAMERA[1], dict(highway="speed_camera", maxspeed=CAMERA[2]))]
    M.OSM_SPEEDCAMS.write_text(json.dumps({"elements": cams}), encoding="utf-8")
    south = [(-1500, -1500), (3500, -1500)] + BORDER_Y[::-1] + [(-1500, -1500)]
    north = BORDER_Y + [(3500, 4500), (-1500, 4500), BORDER_Y[0]]
    rels = []
    for k, (ring, iso, name) in enumerate(((south, "ES-NC", "Navarra"), (north, "FR-NAQ", "Nouvelle-Aquitaine"))):
        g = geom(np.vstack([line(a, b, 50.0)[:-1] for a, b in zip(ring[:-1], ring[1:])] + [np.array(ring[-1:], float)]))
        rels.append(dict(type="relation", id=nid + 10 + k, members=[dict(type="way", ref=nid + 20 + k, role="outer", geometry=g)],
                         tags={"boundary": "administrative", "admin_level": "4", "ISO3166-2": iso, "name": name,
                               "type": "boundary"}))
    (M.DATA / "osm" / "boundaries.json").write_text(json.dumps({"elements": rels, "national": True}), encoding="utf-8")


# ------------------------------------------------------------------------------ power lines
# (voltage, cables, [(x, y, power, material)]) in local coordinates, to test powerlines.py. None = vertex without a node
POWER = [
    # 220 kV on towers across the map and the U road: strip without trees
    (220000, 6, [(x, y, "tower", None) for x, y in ((80, 620), (420, 700), (820, 760), (1220, 850), (1620, 880), (1920, 960))]),
    # 15 kV without material, with an angle and a vertex without tags half way
    (15000, 3, [(360, 1150, "pole", None), (470, 1150, "pole", None), (590, 1150, None, None), (710, 1180, "pole", None),
                (780, 1290, "pole", None), (800, 1400, "pole", None)]),
    # a pole on the asphalt of the T-3 (moved off it), up the hill
    (20000, 3, [(890, 1450, "pole", None), (1001.5, 1452, "pole", None), (1110, 1455, "pole", None)]),
    # 66 kV: starts at an untagged end (not drawn) and ends at a substation portal
    (66000, 3, [(1330, 250, None, None), (1450, 330, "tower", None), (1570, 450, "tower", None), (1660, 590, "tower", None),
                (1760, 700, "portal", None)]),
    # low voltage on wooden poles and a metal one
    (400, 2, [(620, 870, "pole", "wood"), (665, 872, "pole", "wood"), (710, 876, "pole", "wood"), (755, 880, "pole", "steel")]),
]


def make_power():
    T = M.to_lonlat()
    def ll(x, y):
        lon, lat = T.transform(x + X0, y + Y0)
        return dict(lat=round(float(lat), 7), lon=round(float(lon), 7))
    els, nid = [], 1
    for kv, cables, pts in POWER if SCENE == "village" else []:
        els.append(dict(type="way", id=nid, tags=dict(power="line", voltage=str(kv), cables=str(cables)),
                        geometry=[ll(x, y) for x, y, _, _ in pts])); nid += 1
        for x, y, what, mat in pts:
            if what:
                els.append(dict(type="node", id=nid, tags=dict(power=what, **({"material": mat} if mat else {})), **ll(x, y)))
                nid += 1
    M.OSM_POWER.write_text(json.dumps({"elements": els}), encoding="utf-8")


# ------------------------------------------------------------------------------ car parks
# off the road: one with two aisles behind the houses of the T-2, one without aisles on the slope of the T-3, one of gravel; and by
# the T-1, one next to the road with its bays drawn. (tags, points) in local coordinates, for car_parks.py
CAR_PARKS = [
    (dict(amenity="parking", parking="surface", surface="asphalt"), [(722, 1050), (756, 1050), (790, 1052), (788, 1085), (722, 1084)]),
    (dict(amenity="parking", parking="surface"), [(1042, 1056), (1088, 1060), (1085, 1090), (1040, 1086)]),
    (dict(amenity="parking", parking="surface", surface="gravel"), [(925, 1105), (956, 1108), (954, 1132), (926, 1130)]),
    (dict(amenity="parking", parking="surface"), [(860, 305), (895, 305), (895, 318), (860, 318)]),
    (dict(amenity="parking", parking="underground"), [(1500, 960), (1540, 960), (1540, 985), (1500, 985)]),
]
CAR_BAYS = [[(x, 312.5), (x + 2.5, 312.5), (x + 2.5, 317.5), (x, 317.5)] for x in np.arange(862.5, 892, 2.5)]
CAR_WAYS = [(dict(highway="service"), [(747, 1000), (747, 1059), (747, 1075)]),
            (dict(highway="service", service="parking_aisle"), [(747, 1059), (726, 1059), (726, 1075), (747, 1075), (785, 1075), (785, 1059), (747, 1059)]),
            (dict(highway="service"), [(1000, 1071), (1020, 1070), (1041, 1071)]),
            (dict(highway="service"), [(1000, 1118), (950, 1118)])]


def make_car_parks():
    """car_parks.json (tools/car_parks.py), and the ways into them in osm.json."""
    T = M.to_lonlat()

    def geom(q):
        lon, lat = T.transform(np.array([p[0] for p in q], float) + X0, np.array([p[1] for p in q], float) + Y0)
        return [dict(lat=round(float(a), 7), lon=round(float(o), 7)) for o, a in zip(lon, lat)]
    way = lambda i, tags, q: dict(type="way", id=i, tags=tags, geometry=geom(q))  # noqa: E731
    els = []
    if SCENE == "village":
        els = [way(910001 + i, tg, q + q[:1]) for i, (tg, q) in enumerate(CAR_PARKS)]
        els += [way(910101 + i, dict(amenity="parking_space"), q + q[:1]) for i, q in enumerate(CAR_BAYS)]
        d = json.loads(M.OSM.read_text(encoding="utf-8"))
        d["elements"] += [way(910201 + i, tg, q) for i, (tg, q) in enumerate(CAR_WAYS)]
        M.OSM.write_text(json.dumps(d), encoding="utf-8")
        f = M.DATA / "osm" / "viewpoints.json"            # the same car parks, as each query of fetch_osm.py gets them
        d = json.loads(f.read_text(encoding="utf-8"))
        els += [e for e in d["elements"] if e.get("tags", {}).get("amenity") == "parking"]
        d["elements"] += els[:len(CAR_PARKS)]
        f.write_text(json.dumps(d), encoding="utf-8")
    M.OSM_CARPARKS.write_text(json.dumps({"elements": els}), encoding="utf-8")


# ------------------------------------------------------------------------------ walls and fences
# (tags, points) in local coordinates, to test barriers.py
BARRIERS = [
    (dict(barrier="wall"), [(1712, 1300), (1712, 1500)]),                                     # untyped, in the country
    (dict(barrier="wall"), [(1320, 312), (1420, 312)]),                                       # untyped, beside houses
    (dict(barrier="wall", height="2.5", wall="concrete"), [(1425, 312), (1475, 312)]),
    (dict(barrier="fence"), [(1250, 260), (1250, 345)]),                                      # crosses the T-1
    (dict(barrier="fence", fence_type="chain_link"), [(1340, 301.5), (1470, 301.5)]),         # on the asphalt
    (dict(barrier="retaining_wall"), [(291, 1100), (291, 1300)]),
    (dict(barrier="hedge"), [(312, 1350), (312, 1450)]),
    (dict(barrier="fence", fence_type="railing"), [(1520, 312), (1620, 312)]),                # a footway and a gate
    (dict(barrier="fence", fence_type="wire"), [(1712, 1520), (1712, 1680)]),                 # a track crosses it
]
BARRIER_GATE = (1545, 312)
FOOTWAY = [(1580, 303), (1580, 330)]


def make_barriers():
    T = M.to_lonlat()
    def geom(p):
        p = np.asarray(p, float)
        lon, lat = T.transform(p[:, 0] + X0, p[:, 1] + Y0)
        return [{"lat": round(float(a), 7), "lon": round(float(o), 7)} for o, a in zip(lon, lat)]
    els = []
    if SCENE == "village":
        for i, (tags, p) in enumerate(BARRIERS):
            els.append(dict(type="way", id=i + 1, tags=tags, geometry=geom(p)))
        els.append(dict(type="node", id=100, tags=dict(barrier="gate"), **geom([BARRIER_GATE])[0]))
        els.append(dict(type="way", id=101, tags=dict(highway="footway"), geometry=geom(FOOTWAY)))
        els.append(dict(type="way", id=102, tags=dict(highway="path"), geometry=geom([(1690, 1600), (1735, 1600)])))
    M.OSM_BARRIERS.write_text(json.dumps({"elements": els}), encoding="utf-8")


# ------------------------------------------------------------------------------ orthophoto
NARROW = ("G-1", GORGE["full"], 2.5)        # the G-1 is 5 m wide in the gorge (WIDTH_OVERRIDES of the config says so too)


def asphalt():
    """[(half-width, local points)] of the asphalt seen in the photo: every road but tunnels and tracks."""
    out = [(HWS[c], p) for c, _, p in ROADS.values()]
    for tg, p in ROUTE_WAYS:
        if tg["highway"] not in HWS or tg.get("tunnel") == "yes":
            continue
        if tg.get("ref") == NARROW[0] and p[:, 1].max() > NARROW[1]:
            cut = p[:, 1] > NARROW[1]
            out += [(HWS[tg["highway"]], np.vstack([p[~cut], [(p[cut][0][0], NARROW[1])]])), (NARROW[2], p[cut])] \
                if (~cut).any() else [(NARROW[2], p)]
            continue
        out.append((HWS[tg["highway"]], p))
    return out


def mountain_ground(field, GX, GY, dem):
    """The ground of the north in the patchwork of the photo: meadows and scrub on the sierra instead of fields, and how
    much bare rock (0..1) each cell has: the gorge walls, the cuts of the roads and the tops of the peaks."""
    z, x0, y0, res = dem
    i = np.clip(((GY - y0) / res).round().astype(int), 0, z.shape[0] - 1)
    j = np.clip(((GX - x0) / res).round().astype(int), 0, z.shape[1] - 1)
    gy, gx = np.gradient(z, res)
    slope = np.hypot(gx, gy)[i, j]
    zz = z[i, j]
    hill = np.clip(massif(GX, GY) / 25.0, 0, 1) * (GY > 1760)
    mr = np.random.default_rng(23)
    meadow = np.array([(0.42, 0.46, 0.27), (0.38, 0.42, 0.25), (0.47, 0.47, 0.31), (0.35, 0.37, 0.24)])
    mcol = meadow[mr.integers(0, 4, field.shape[:2])] * mr.uniform(0.94, 1.06, field.shape[:2])[..., None]
    mcol = gaussian_filter(mcol, (2, 2, 0))
    field = field * (1 - hill[..., None]) + mcol * hill[..., None]
    rock = (np.clip((slope - 0.75) / 0.5, 0, 1) + np.clip((zz - 790.0) / 60.0, 0, 1) * 0.55) * (GY > 1760)
    return field, np.clip(rock, 0, 1)


def make_ortho(blds, dem=None):
    M.PNOA.mkdir(parents=True, exist_ok=True)
    stands = [((ux - X0, uy - Y0), r) for _, (ux, uy), r in getattr(M.C, "STANDS", [])]
    # patchwork of fields (crop, stubble, meadow, fallow) on a 10 m grid for the whole map + 1 km
    g = 10.0
    n, ny = int((WIN["w"] + 2000) / g), int((WIN["h"] + 2000) / g)
    seeds = RNG.uniform(-1000, WIN["w"] + 1000, (260, 2))
    cols = np.array([(0.62, 0.55, 0.38), (0.55, 0.52, 0.33), (0.48, 0.50, 0.30), (0.66, 0.58, 0.44),
                     (0.52, 0.45, 0.33), (0.44, 0.47, 0.28)])
    pcol = cols[RNG.integers(0, len(cols), len(seeds))] * RNG.uniform(0.92, 1.08, (len(seeds), 1))
    gx = -1000 + (np.arange(n) + 0.5) * g
    GX, GY = np.meshgrid(gx, -1000 + (np.arange(ny) + 0.5) * g)
    from scipy.spatial import cKDTree
    _, owner = cKDTree(seeds).query(np.column_stack([GX.ravel(), GY.ravel()]))
    field = pcol[owner].reshape(ny, n, 3)                        # row 0 = south
    rock = np.zeros((ny, n))
    if SCENE == "village" and dem is not None:
        field, rock = mountain_ground(field, GX, GY, dem)
    # crowns: forest patches in the stands (high density in the centre with clearings) and loose trees
    cov = np.zeros((ny, n))
    for (cx, cy), r in stands:
        d = np.hypot(GX - cx, GY - cy) / r
        cov = np.maximum(cov, np.clip(1.25 - d, 0, 1))
    cov *= 1 - np.clip(rock * 2, 0, 1)                           # no wood on the cliffs
    blob = gaussian_filter(_noise(RNG.random, (ny, n)), 1.5)
    blob = (blob - blob.min()) / (blob.max() - blob.min())
    cov = np.clip(cov * (0.55 + 0.9 * blob), 0, 1)
    for by in range(-1, int(WIN["h"] // 1000) + 1):
        for bx in range(-1, int(WIN["w"] // 1000) + 1):
            inside = 0 <= bx < WIN["w"] // 1000 and 0 <= by < WIN["h"] // 1000
            px = 2048 if inside else 512
            # piece of the 10 m grid of this block (row 0 = south) -> image (row 0 = north)
            i0, j0 = int((by * 1000 + 1000) / g), int((bx * 1000 + 1000) / g)
            sub = field[i0:i0 + 100, j0:j0 + 100][::-1]
            sc = cov[i0:i0 + 100, j0:j0 + 100][::-1]
            img = zoom(sub, (px / 100, px / 100, 1), order=0)
            c = zoom(sc, px / 100, order=1)
            tex = gaussian_filter(RNG.standard_normal((px, px)), px / 1024) * 0.04
            img = img * (1 + tex[..., None])
            if rock.any():                                       # bare rock of the gorge and the peaks, fading out
                rk_ = zoom(rock[i0:i0 + 100, j0:j0 + 100][::-1], px / 100, order=1)
                spot = gaussian_filter(np.random.default_rng(100 * (bx + 1) + by + 8).random((px, px)), px / 400)
                spot = (spot - spot.min()) / (spot.max() - spot.min())
                a_ = np.clip((rk_ - 0.35 + 0.6 * (spot - 0.5)) * 3, 0, 1)[..., None]
                img = img * (1 - a_) + np.array((0.66, 0.63, 0.58)) * (0.8 + 0.35 * spot)[..., None] * a_
            # crowns: dark green with crown grain (~3 m)
            grain = gaussian_filter(RNG.random((px, px)), px / 1000 * 1.2)
            grain = (grain - grain.min()) / (grain.max() - grain.min())
            canopy = (c * 1.2 - 0.25 + 0.5 * (grain - 0.5)) > 0.35
            img[canopy] = np.array((0.16, 0.22, 0.11)) * (0.75 + 0.5 * grain[canopy])[:, None]
            im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
            dr = ImageDraw.Draw(im)
            s = px / 1000.0
            def P(q):
                return [((x - bx * 1000) * s, (by * 1000 + 1000 - y) * s) for x, y in q]
            rnd = np.random.default_rng(9)
            for tg, ring, sp, ang in fields():                   # crops: bare soil with dark crowns or rows
                dr.polygon(P(ring), fill=(168, 142, 108))
                if tg.get("landuse") == "farmland":              # fields: GrassFX grass, nothing to see in the photo
                    continue
                marks, u = field_marks(ring, sp, ang)
                for q in marks:
                    if len(sp) > 1:
                        q = q + rnd.normal(0, 0.2, 2); r = min(sp) * rnd.uniform(0.30, 0.38)
                        dr.ellipse(P([(q[0] - r, q[1] + r), (q[0] + r, q[1] - r)]), fill=(62, 68, 44))
                    else:
                        dr.line(P([q - 0.5 * u, q + 0.5 * u]), fill=(84, 88, 60), width=max(1, int(0.3 * sp[0] * s)))
            if SCENE == "village":                               # light broken rock, with some scrub
                rk = np.random.default_rng(21)
                dr.polygon(P([(ROCK_X[0], ROCK[0][0]), (ROCK_X[1], ROCK[0][0]), (ROCK_X[1], ROCK[-1][1]), (ROCK_X[0], ROCK[-1][1])]),
                           fill=(176, 166, 150))
                for qx, qy, r, c_ in zip(rk.uniform(*ROCK_X, 500), rk.uniform(ROCK[0][0], ROCK[-1][1], 500), rk.uniform(0.8, 3.5, 500),
                                         rk.uniform(0, 1, 500)):
                    dr.ellipse(P([(qx - r, qy + r), (qx + r, qy - r)]), fill=(70, 82, 48) if c_ < 0.35 else (int(140 + 50 * c_), int(132 + 47 * c_), int(120 + 40 * c_)))
            rd = np.random.default_rng(13)
            for (x0, y0, x1, y1), sp_ in getattr(M.C, "DEHESA", []):   # lone crowns, 3-7 m of radius
                gx_, gy_ = np.meshgrid(np.arange(x0, x1, sp_), np.arange(y0, y1, sp_))
                q_ = np.column_stack([gx_.ravel(), gy_.ravel()]) - (X0, Y0) + rd.uniform(-0.4, 0.4, (gx_.size, 2)) * sp_
                for (qx, qy), r in zip(q_, rd.uniform(3.0, 7.0, len(q_))):
                    dr.ellipse(P([(qx - r, qy + r), (qx + r, qy - r)]), fill=(44, 56, 30))
            if SCENE == "river":
                for ring in river_rings() + [lake_ring()]:
                    dr.polygon(P(ring), fill=(58, 84, 92))
            if SCENE == "village":                               # water, car parks and dam of the north
                for tg, q in mountain_areas():
                    if tg.get("natural") == "water":
                        dr.polygon(P(q), fill=(58, 84, 92))
                    elif tg.get("waterway") == "stream":
                        dr.line(P(q), fill=(62, 80, 78), width=max(1, int(3 * s)))
                for q in (VIEW_PARK, DAM_PARK):
                    dr.polygon(P(q), fill=(132, 126, 114))
                for tg, q in CAR_PARKS[:4]:
                    dr.polygon(P(q), fill=(150, 138, 116) if tg.get("surface") == "gravel" else (96, 96, 94))
                dr.line(P([(1592, DAM_Y + 2), (1718, DAM_Y + 2)]), fill=(176, 172, 164), width=max(1, int(7 * s)))
            for hw, p in asphalt():
                dr.line(P(p), fill=(78, 78, 76), width=max(1, int(2 * hw * s)))
            for tg, p in ROUTE_WAYS:                             # dirt tracks
                if tg["highway"] == "track":
                    dr.line(P(p), fill=(164, 140, 106), width=max(1, int(3.5 * s)))
            for poly, _ in blds:                                 # plots (the photo is not seen under the houses)
                dr.polygon(P(poly), fill=(120, 112, 96))
            rc = np.random.default_rng(17)
            for x0, y0, x1, y1 in CHM.get("tunnels", []) + CHM.get("clearings", []):   # crowns over the asphalt
                gx_, gy_ = np.meshgrid(np.arange(x0, x1, 2.5), np.arange(y0, y1, 2.5))
                for qx, qy, r in zip(gx_.ravel() - X0, gy_.ravel() - Y0, rc.uniform(1.6, 2.6, gx_.size)):
                    c_ = rc.uniform(36, 52)
                    dr.ellipse(P([(qx - r, qy + r), (qx + r, qy - r)]), fill=(int(c_), int(c_ * 1.3), int(c_ * 0.7)))
            im.save(M.PNOA / f"blk_{bx}_{by}.jpg", quality=90)


CHM = getattr(M.C, "CHM_SYNTH", None) or {}


def make_chm():
    """Invented measured heights (CHM_SYNTH): data/canopy/chm.npy and chm.json as tools/canopy.py writes them."""
    if not CHM:
        return
    from scipy.spatial import cKDTree
    res = 2.5
    x0, y1 = X0 - 200.0, Y0 + WIN["h"] + 200.0
    nx, ny = int((WIN["w"] + 400) / res), int((WIN["h"] + 400) / res)
    dx, dy = CHM.get("shift", (0.0, 0.0))
    # the truth at the cell centres, moved: data(x) = truth(x - shift)
    X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) * res - dx - X0, y1 - (np.arange(ny) + 0.5) * res - dy - Y0)
    cov = np.zeros(X.shape)
    for _, (ux, uy), r in getattr(M.C, "STANDS", []):
        if r > 50:
            cov = np.maximum(cov, np.clip(1.25 - np.hypot(X - (ux - X0), Y - (uy - Y0)) / r, 0, 1))
    grain = gaussian_filter(np.random.default_rng(19).random(X.shape), 1.2)
    grain = (grain - grain.min()) / (grain.max() - grain.min())
    h = np.where(cov * 1.2 - 0.25 + 0.5 * (grain - 0.5) > 0.35, 12.0 + 8.0 * grain, 0.0)
    lines = asphalt()
    road = np.vstack([np.vstack([line(a, b, 2.0) for a, b in zip(p[:-1], p[1:])]) for _, p in lines])
    hw = np.concatenate([np.full(sum(len(line(a, b, 2.0)) for a, b in zip(p[:-1], p[1:])), w) for w, p in lines])
    d, i = cKDTree(road).query(np.column_stack([X.ravel(), Y.ravel()]))
    gap = (d - hw[i] < 1.5).reshape(X.shape)
    h[gap] = 0.0
    for a0, b0, a1, b1 in CHM.get("tunnels", []):
        h[(X >= a0 - X0) & (X <= a1 - X0) & (Y >= b0 - Y0) & (Y <= b1 - Y0)] = 16.0
    out = np.round(h).astype(np.int16)
    f = M.DATA / "canopy"
    f.mkdir(parents=True, exist_ok=True)
    (f / "chm.json").write_text(json.dumps(dict(crs=M.CRS, x0=float(x0), y1=float(y1), res=res,
                                                source="invented (synth_map.py)")), encoding="utf-8")
    np.save(f / "chm.npy", out)
    print(f"invented measured heights: {nx} x {ny} cells, moved {dx:+.1f} {dy:+.1f} m from the photo")


def main():
    blds, worship = buildings() if SCENE == "village" else ([], [])
    dem = make_dem()
    make_osm(blds, worship)
    make_power()
    make_barriers()
    make_car_parks()
    make_ortho(blds, dem)
    make_chm()
    print(f"invented map {M.MAP_ID}: {len(blds)} buildings, {len(getattr(M.C, 'STANDS', []))} stands -> {M.DATA}")


if __name__ == "__main__":
    main()
