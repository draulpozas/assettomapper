"""Invented test maps: generates data/ (DEM, orthophoto in blocks, OSM of roads and buildings) for a small map, to test
the mapper quickly without downloading anything.

Usage:  .venv\\Scripts\\python.exe tools\\synth_map.py --map testbed
Then the normal chain: network.py, terrain_tex.py, trees.py, build_track.py --install (see docs/quickstart.md).

With SCENE = "<file>.osm" in the config (testbed: maps/testbed/testbed.osm) the scene is drawn in that file, which is edited
with JOSM: docs/testbed.md. The relief and the photo come from its tags (scene_osm.py), and data/osm/ from the queries of
fetch_osm.py, which the file answers instead of the Overpass servers (providers/osm_file.py).

The other scenes are in the code, for the selftests that need their exact geometry. Without SCENE (maps/testbed/lush.py),
in local coordinates (m from the SW corner; 2 x 2 km window): road T-1 in a U (300..1700 m, open to the north), T-2 across it
(y = 1000) and T-3 north over a 35 m hill. In any scene, from the config:
- stands of each species of TREE_SPECIES at the points of STANDS (dark crown patches in the photo; in an .osm they are the
  woods drawn in it);
- crop parcels (FIELDS; in an .osm, those drawn with synth:spacing);
- lone crowns in the rectangles of DEHESA, [(x0, y0, x1, y1) UTM, spacing m], like a wooded pasture;
- with CHM_SYNTH = dict(shift=(dx, dy), tunnels=[(x0, y0, x1, y1) UTM], clearings=[...]), invented
  measured heights in data/canopy (tools/canopy.py): the crowns of the photo 12-20 m tall, a gap over the roads, and
  in the tunnels crowns over the road both in the photo and in the data (16 m); in the clearings crowns over the road
  in the photo only (the data sees the road clear); all of it moved (dx, dy) m from the photo.

With SCENE = "river" in the config (maps/testbed/river.py, 1 x 1 km window), the one to test water.py:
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
import scene_osm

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
HWS = {"trunk": 4.5, "primary": 4.0, "secondary": 3.5, "tertiary": 3.0, "unclassified": 2.75, "residential": 2.75,
       "living_street": 2.5, "service": 2.0}            # half-width of the asphalt in the photo

# scene "river": see the docstring
SCENE = getattr(M.C, "SCENE", None)
DRAWN = scene_osm.Scene(M.SCENE_OSM) if M.SCENE_OSM else None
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


ROUTE_WAYS = (route_scene() if SCENE == "route" else islands_scene() if SCENE == "islands"
              else covered_scene() if SCENE == "covered" else DRAWN.roads() if DRAWN else [])
if ROUTE_WAYS:
    ROADS = {}


def fields():
    """Crop parcels, of the .osm or of the config (FIELDS): [(OSM tags, local ring, spacing, angle)]."""
    if DRAWN:
        return DRAWN.fields()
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


WAVES = 30                                                          # cells: size of the undulation of the plain


def make_dem():
    """Writes the DEM. Returns what the photo needs: (heights, x and y of the first cell, resolution, m of each cell that come
    from hills with meadows, height of the plain); the last two are None without an .osm."""
    res = 5.0
    nx, ny = int((WIN["w"] + 2000) / res), int((WIN["h"] + 2000) / res)
    xs = -1000 + (np.arange(nx) + 0.5) * res
    ys = -1000 + (np.arange(ny) + 0.5) * res
    X, Y = np.meshgrid(xs, ys)                                   # row 0 = south
    waves = gaussian_filter(_noise(RNG.standard_normal, X.shape), WAVES)
    hx, hy = HILL["at"]
    z = BASE_Z + HILL["h"] * np.exp(-((X - hx) ** 2 + (Y - hy) ** 2) / (2 * HILL["sigma"] ** 2))
    z += 2.0 * waves                                                # gentle undulation
    if SCENE == "route":                                            # long hills: the roads cross them sideways and head-on
        z += 5 * np.sin(X / 130) * np.cos(Y / 170)
    z += 0.015 * (X - 1000) + 0.006 * (Y - 1000)                    # very slight general slope
    if SCENE == "islands":
        z = BASE_Z + HILLSIDE[0] * (X - 500) + HILLSIDE[1] * (Y - 500) + 2.0 * np.sin(X / 60) * np.cos(Y / 45)
    if SCENE == "covered":
        z = covered_dem(X, Y)
    if SCENE == "river":
        z = river_dem(X, Y) + 0.1 * gaussian_filter(np.random.default_rng(4).standard_normal(X.shape), 1)
    meadow = base = None
    if DRAWN:
        z, meadow, base = DRAWN.relief(X, Y, waves * 2 * np.sqrt(np.pi) * WAVES)
    M.DEM.mkdir(parents=True, exist_ok=True)
    np.save(M.DEM_NPY, z.astype(np.float32))
    M.DEM_META.write_text(json.dumps(dict(crs=M.CRS, x0=X0 - 1000 + res / 2, y0=Y0 - 1000 + res / 2, res=res,
                                          shape=[ny, nx], window=WIN, sea=False, source="invented (synth_map.py)"),
                                     indent=1), encoding="utf-8")
    return z, -1000 + res / 2, -1000 + res / 2, res, meadow, base


# ------------------------------------------------------------------------------ OSM
def make_osm():
    """data/osm/: the answers of the .osm to the queries of a real map, or the elements of a scene of the code."""
    (M.DATA / "osm").mkdir(parents=True, exist_ok=True)
    if DRAWN:
        import fetch_osm
        from providers import osm
        for f in (M.DATA / "osm").glob("*.json"):
            f.unlink()
        fetch_osm.main()
        osm.dams()
        osm.viewpoints()
        return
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
    M.OSM.write_text(json.dumps({"elements": els}), encoding="utf-8")
    for f in (M.OSM_BUILDINGS, M.OSM_POWER, M.OSM_BARRIERS, *(M.DATA / "osm" / f for f in ("dams.json", "water_areas.json", "viewpoints.json"))):
        f.write_text('{"elements": []}', encoding="utf-8")


# ------------------------------------------------------------------------------ orthophoto
def asphalt():
    """[(half-width, local points)] of the asphalt seen in the photo: every road but tunnels and tracks."""
    out = [(HWS[c], p) for c, _, p in ROADS.values()]
    for tg, p in ROUTE_WAYS:
        cls = tg["highway"].removesuffix("_link")
        if cls in HWS and tg.get("tunnel", "no") != "yes":
            out.append((float(tg["synth:width"]) / 2 if "synth:width" in tg else HWS[cls], p))
    return out


def mountain_ground(field, GX, GY, dem):
    """The ground of the mountains of the .osm in the patchwork of the photo: meadows and scrub instead of fields, and how much
    bare rock (0..1) each cell has: the walls of the gorges, the cuts of the roads and the tops of the peaks."""
    z, x0, y0, res, meadow_, base = dem
    i = np.clip(((GY - y0) / res).round().astype(int), 0, z.shape[0] - 1)
    j = np.clip(((GX - x0) / res).round().astype(int), 0, z.shape[1] - 1)
    gy, gx = np.gradient(z, res)
    slope = np.hypot(gx, gy)[i, j]
    zz, high = z[i, j], meadow_[i, j]
    hill = np.clip(high / 25.0, 0, 1)
    mr = np.random.default_rng(23)
    meadow = np.array([(0.42, 0.46, 0.27), (0.38, 0.42, 0.25), (0.47, 0.47, 0.31), (0.35, 0.37, 0.24)])
    mcol = meadow[mr.integers(0, 4, field.shape[:2])] * mr.uniform(0.94, 1.06, field.shape[:2])[..., None]
    mcol = gaussian_filter(mcol, (2, 2, 0))
    field = field * (1 - hill[..., None]) + mcol * hill[..., None]
    rock = (np.clip((slope - 0.75) / 0.5, 0, 1) + np.clip((zz - base - 190.0) / 60.0, 0, 1) * 0.55) * np.clip(high, 0, 1)
    return field, np.clip(rock, 0, 1)


def wood_cover(X, Y, min_r=0.0):
    """Density of the crowns (0..1) of the woods wider than min_r: those of the .osm, or the STANDS of the config."""
    if DRAWN:
        return DRAWN.cover(X, Y, min_r)
    cov = np.zeros(X.shape)
    for _, (ux, uy), r in getattr(M.C, "STANDS", []):
        if r > min_r:
            cov = np.maximum(cov, np.clip(1.25 - np.hypot(X - (ux - X0), Y - (uy - Y0)) / r, 0, 1))
    return cov


def rock_spots(ring):
    """Light broken rock with some scrub: [(x, y, radius, colour)] on an area of bare rock, one every 100 m2."""
    from matplotlib.path import Path
    rk = np.random.default_rng(21)
    lo, hi = ring.min(0), ring.max(0)
    n = int(np.prod(hi - lo) / 101.4)
    x, y, r, c = rk.uniform(lo[0], hi[0], n), rk.uniform(lo[1], hi[1], n), rk.uniform(0.8, 3.5, n), rk.uniform(0, 1, n)
    ok = Path(ring).contains_points(np.column_stack([x, y]))
    return [(*q, (70, 82, 48) if q[3] < 0.35 else (int(140 + 50 * q[3]), int(132 + 47 * q[3]), int(120 + 40 * q[3])))
            for q in zip(x[ok], y[ok], r[ok], c[ok])]


def make_ortho(dem):
    blds = DRAWN.buildings() if DRAWN else []
    paint = DRAWN.paint() if DRAWN else []
    M.PNOA.mkdir(parents=True, exist_ok=True)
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
    if DRAWN:
        field, rock = mountain_ground(field, GX, GY, dem)
    # crowns: forest patches in the stands (high density in the centre with clearings) and loose trees
    cov = wood_cover(GX, GY)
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
            rd = np.random.default_rng(13)
            for (x0, y0, x1, y1), sp_ in getattr(M.C, "DEHESA", []):   # lone crowns, 3-7 m of radius
                gx_, gy_ = np.meshgrid(np.arange(x0, x1, sp_), np.arange(y0, y1, sp_))
                q_ = np.column_stack([gx_.ravel(), gy_.ravel()]) - (X0, Y0) + rd.uniform(-0.4, 0.4, (gx_.size, 2)) * sp_
                for (qx, qy), r in zip(q_, rd.uniform(3.0, 7.0, len(q_))):
                    dr.ellipse(P([(qx - r, qy + r), (qx + r, qy - r)]), fill=(44, 56, 30))
            if SCENE == "river":
                for ring in river_rings() + [lake_ring()]:
                    dr.polygon(P(ring), fill=(58, 84, 92))
            for q, colour, wide in paint:                        # the .osm: rock, scrub, water, car parks, dams
                if wide:
                    dr.line(P(q), fill=colour, width=max(1, int(wide * s)))
                elif colour != "rock":
                    dr.polygon(P(q), fill=colour)
                else:
                    dr.polygon(P(q), fill=(176, 166, 150))
                    for qx, qy, r, _, c_ in rock_spots(q):
                        dr.ellipse(P([(qx - r, qy + r), (qx + r, qy - r)]), fill=c_)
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
    cov = wood_cover(X, Y, 50.0)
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
    dem = make_dem()
    make_osm()
    make_ortho(dem)
    make_chm()
    print(f"invented map {M.MAP_ID}{f' from {M.SCENE_OSM.name}' if DRAWN else ''} -> {M.DATA}")


if __name__ == "__main__":
    main()
