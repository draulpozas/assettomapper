"""Full track of the active map: grade lines, junctions, terrain, meshes, props, validation, KN5 and layouts.

Usage:  .venv\\Scripts\\python.exe tools\\build_track.py [--map <id>] [--install] [--check | --profiles]
Inputs: maps/<id>/network.json (network.py), data/dem (fetch_dem.py), build/tex|trees|vines (terrain_tex,
        trees, vineyards)
Output: maps/<id>/build/track/<TRACK_ID>/ (+ copy in AC with --install); --check: only grade lines and junctions;
        --profiles: only the steps in the carriageway (rebuild.ps1 and the app run it before the long ones): writes
        nothing, needs no LAYOUTS and ends with exit code KINK_EXIT if the build would stop
KN5 coordinates: X = east, Y = height, Z = south; origin at the centre of the window.
"""
from __future__ import annotations

import copy
import json
import shutil
import sys
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.ndimage import binary_erosion, gaussian_filter, gaussian_filter1d, map_coordinates, minimum_filter1d
from scipy.spatial import cKDTree

import dds
import kn5
import corridor
import gradeline
import roundabouts
import structures as SX
import surface
import widthmap
import asphalt as asph
from meshutil import orient_up, strip_tris, tex_grass, tile_noise

import mapcfg as M
import netinputs
import relayout
import providers
import ramps
import relief

ROOT = M.ROOT
TRACK_ID = M.C.TRACK_ID
TRACK_NAME = M.C.TRACK_NAME
TRACK_NAME_SHORT = M.C.TRACK_NAME_SHORT
TRAFFIC = getattr(M.C, "TRAFFIC", True)   # CSP traffic.json in each layout
# AI line (fast_lane.ai): only needed to race against AC's AI. Without it the track works for practice,
# time attack and multiplayer, and the build does not have to fit the loop onto the asphalt
AI_LINE = getattr(M.C, "AI_LINE", True)
EXT_EXTRA = ""          # ext_config sections of the build itself (tunnel lights: structures.EXT_TUNNEL)
WATER_MATS = []         # inland water materials (lakes, rivers: water.py) for CSP's Material_Water
BUILD = M.TRACK_BUILD
AC_TRACKS = M.AC_TRACKS
NET = M.network()
SECTIONS = NET["sections"]
WIN = NET["window"]
OX, OY = WIN["w"] / 2, WIN["h"] / 2   # KN5 origin at the centre of the window (floating point precision)
STEP = 2.0
CROWN = 0.02
DASH = 12.5
# The grade line has no limit by class: a road is as steep as its terrain (with 8 % on the primary ones, the one of a mountain pass
# ended up 35 m under the ground, and the ground was dug to it). The solver needs a number: 100 %
NO_LIMIT = 1.0
LANDING_GRADE = 0.12   # maximum grade 45 m from an already solved road that this one ends on (3 % next to it)
RING_GRADE = 0.04       # maximum grade of a roundabout ring
CLEAR_UNDER_M = 5.0     # free headroom at grade separations (grade_separation)
RANK = {"primary": 3, "secondary": 2, "tertiary": 1}
TURN_PAD = float(getattr(M.C, "TURN_PAD", 6.0))   # m by which the turning pad at a map end sticks out of the carriageway
VERGE_W = 4.0
VERGE_DROP = 0.30        # m the green verge drops over its 4 m (gentle ditch, ~7 %: one can get back onto the carriageway)


def log(*a):
    print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


# ------------------------------------------------------------------------------ base terrain
def load_dem():
    """(smoothed heights: function of the local coordinates, extent of the DEM)."""
    return relief.sampler(relief.smoothed()), relief.extent()


# ------------------------------------------------------------------------------ grade lines
def design_profile(t, gmax, anchors=(), ds=10.0, smooth=120.0, w_anchor=60.0, w=None):
    """Least squares against the terrain, |grade| <= gmax, smooth vertical curves and anchors (index, height).
    w: weight of the fit to the terrain per sample (almost 0 on bridges and tunnels: there the smooth curve rules)."""
    s_full = np.arange(len(t)) * STEP
    s_c = np.arange(0, s_full[-1] + ds, ds)
    if len(s_c) < 3:
        return t.copy()
    t_c = np.interp(s_c, s_full, t)
    n = len(s_c)
    wc = np.ones(n) if w is None else np.interp(s_c, s_full, w)
    nodes = [(min(int(round(idx * STEP / ds)), n - 1), z) for idx, z in anchors]
    g = np.full(n - 1, gmax) if np.isscalar(gmax) else np.interp(s_c[:-1] + ds / 2, s_full, gmax)
    z = np.interp(s_full, s_c, gradeline.solve(t_c, wc, nodes, g, ds, smooth, w_anchor, log))
    return gaussian_filter1d(z, 3, mode="nearest")


CORNER_MARGIN = 1.5   # m: minimum centreline radius = half-width of the class + this (round_corners)


def _circ_r(P):
    """Radius of the circle through each vertex and its two neighbours (inf at the ends)."""
    a, b, c = P[:-2], P[1:-1], P[2:]
    ab = np.linalg.norm(b - a, axis=1); bc = np.linalg.norm(c - b, axis=1); ca = np.linalg.norm(a - c, axis=1)
    cr = np.abs((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0])
    return np.r_[np.inf, ab * bc * ca / np.maximum(2 * cr, 1e-12), np.inf]


def round_corners(P, rmin, iters=60):
    """Rounds the centreline corners tighter than rmin (OSM street corners, radius 1-4 m): local smoothing
    only at those vertices and their neighbours, ends fixed (junctions). With the half-width larger than the radius, the
    inside of the curve folded over itself (asphalt spike) and, even with the loop undone, the two branches of the corner
    touched at a point 4 m apart on the centreline: a 20-40 cm fold at the inner vertex if the street climbs."""
    P = np.array(P, float)
    if len(P) < 7:
        return P, 0
    moved = np.zeros(len(P), bool)
    for _ in range(iters):
        bad = _circ_r(P) < rmin
        bad[:3] = bad[-3:] = False
        if not bad.any():
            break
        m = bad.copy()
        for k in (1, 2):
            m[k:] |= bad[:-k]; m[:-k] |= bad[k:]
        m[:2] = m[-2:] = False
        Q = P.copy()
        Q[1:-1][m[1:-1]] = 0.25 * P[:-2][m[1:-1]] + 0.5 * P[1:-1][m[1:-1]] + 0.25 * P[2:][m[1:-1]]
        P = Q; moved |= m
    return P, int(moved.sum())


def untangle(P, t, W=40):
    """Polyline parallel to the centreline (carriageway or verge edge) without the loops it forms on the inside of a
    curve tighter than its distance to the centreline: each loop is replaced by the point where it crosses itself. The
    mesh rows going to that edge converge in a fan at that point instead of crossing (formerly, at street corners
    of radius 3-5 m, a folded asphalt spike with 30-40 cm steps and slits). t: tangent of the centreline."""
    P = np.array(P, float)
    if len(P) < 4:
        return P
    back = np.flatnonzero((np.diff(P, axis=0) * t[:-1]).sum(1) <= 0)       # stretches of the edge going backwards
    done = -1
    for b in back:
        if b <= done:
            continue
        lo, hi = max(0, b - W), min(len(P) - 2, b + W)
        I = np.arange(lo, b + 1); J = np.arange(b, hi + 1)
        a0, a1 = P[I][:, None], P[I + 1][:, None]; b0, b1 = P[J][None], P[J + 1][None]
        da, db = a1 - a0, b1 - b0
        den = da[..., 0] * db[..., 1] - da[..., 1] * db[..., 0]
        w_ = b0 - a0
        ok_ = np.abs(den) > 1e-12
        den_ = np.where(ok_, den, 1.0)
        u = (w_[..., 0] * db[..., 1] - w_[..., 1] * db[..., 0]) / den_
        v = (w_[..., 0] * da[..., 1] - w_[..., 1] * da[..., 0]) / den_
        hit = ok_ & (u >= 0) & (u <= 1) & (v >= 0) & (v <= 1) & (J[None] >= I[:, None] + 2)
        if not hit.any():
            continue
        ii, jj = np.nonzero(hit)
        k = int(np.argmax(J[jj] - I[ii]))                                    # the largest loop
        i, j = I[ii[k]], J[jj[k]]
        X = P[i] + u[ii[k], jj[k]] * (P[i + 1] - P[i])
        P[i + 1:j + 1] = X
        done = j
    return P


class Stroke:
    def __init__(self, d):
        self.id, self.ref, self.cls = d["id"], d["ref"], d["cls"]
        self.ends = d["ends"]
        self.ring = bool(d.get("ring", False))              # arc of a whole roundabout (network.py)
        self.route = bool(d.get("route", False))            # the route, with ROUTE['exact']: the main road of its junctions
        self.exit_s = {}                                    # end -> s where it fully leaves the main road (junctions)
        self.xy = np.array(d["pts"], float)
        self.rounded = 0                                   # vertices moved when rounding tight corners
        if not self.ring:
            self.xy, self.rounded = round_corners(self.xy, SECTIONS[self.cls]["hw"] + CORNER_MARGIN)
        seg = np.linalg.norm(np.diff(self.xy, axis=0), axis=1)
        self.s = np.concatenate([[0], np.cumsum(seg)])
        t = np.gradient(self.xy, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-12
        self.t = t
        self.left = np.column_stack([-t[:, 1], t[:, 0]])
        head = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
        self.k = gaussian_filter1d(np.gradient(head) / np.maximum(np.gradient(self.s), 1e-6), 2)
        sec = SECTIONS[self.cls]
        # half-width per point: measured on the orthophoto (widths.json, tools/road_widths.py) or the class's.
        # hw = the road's maximum (clearances); the carriageway is generated with hw and scaled row by row by q = hwv / hw
        self.hwv = widthmap.halfwidths(self.ref, self.xy, sec["hw"])
        self.hw_raw = widthmap.raw(self.ref, self.xy, sec["hw"])       # without the transitions: it decides the bumpiness level
        self.hw = float(self.hwv.max())
        self.q = self.hwv / self.hw
        self.z = None
        self._edges = {}; self._cusp = {}
        self.tree = cKDTree(self.xy)
        self.keep = np.ones(len(self.xy), bool)          # samples that are meshed (trimmed at junctions)
        # rows of the carriageway mesh: those of keep plus the ones going JUNCTION_OVERLAP m into the main road (below
        # its surface), so no gap is left between the edge of the main road and the first row
        self.mesh_keep = np.ones(len(self.xy), bool)
        self.verge_skip = {+1: np.zeros(len(self.xy), bool), -1: np.zeros(len(self.xy), bool)}
        # rows without a verge because that side still runs inside another carriageway (junctions): they get a sunk verge (verge_mesh)
        self.verge_sunk = {+1: np.zeros(len(self.xy), bool), -1: np.zeros(len(self.xy), bool)}
        self.verge_w = {+1: np.full(len(self.xy), 99.0), -1: np.full(len(self.xy), 99.0)}   # free width (junctions)
        self.zover = None                                  # heights forced by the main carriageway
        self.e = np.zeros(len(self.xy))                    # superelevation (surface.superelevation)
        self.structs = []                                  # bridges and tunnels (structures.py)
        self.splits = {}                                   # end -> entry and exit apart at a large roundabout (ramps.py)
        SX._init_flags(self)

    def edge_xy(self, side, extra=None):
        """Points of the edge side (±1) at hwv (+ extra, m per row) from the centreline, without loops on the inside
        of tight curves (untangle). The carriageway and verge columns go from the centreline (or the edge) to these points."""
        if extra is None:
            if side not in self._edges:
                raw = self.xy + (side * self.hwv)[:, None] * self.left
                E = untangle(raw, self.t)
                # rows whose edge has merged into a single point (inner vertex of a tight corner)
                grp = np.full(len(E), -1)
                ch = np.flatnonzero(np.linalg.norm(E - raw, axis=1) > 1e-9)
                g = -1
                for k, i in enumerate(ch):
                    if k == 0 or i != ch[k - 1] + 1 or np.linalg.norm(E[i] - E[ch[k - 1]]) > 1e-9:
                        g += 1
                    grp[i] = g
                self._edges[side] = E; self._cusp[side] = grp
            return self._edges[side]
        return untangle(self.xy + (side * (self.hwv + extra))[:, None] * self.left, self.t)

    def cusp_z(self, side):
        """Single height (per row; NaN elsewhere) of the edge at the inner vertices of tight corners, where
        several rows end at the same point (edge_xy): the mean of their edge heights with the surface offset.
        With each row's own, the same point differed by up to 40 cm between triangles (step at the corner)."""
        self.edge_xy(side)
        grp = self._cusp[side]
        zc = np.full(len(self.xy), np.nan)
        for g in range(grp.max() + 1):
            rows = np.flatnonzero(grp == g)
            ze = self.edge_z(rows, side) + surface.displacement(self, self.s[rows], np.array([side * self.hw]),
                                                                 self.surf_fade[rows])[:, 0]
            zc[rows] = ze.mean()
        return zc

    def lat_z(self, idx, o):
        """Height of the carriageway (without irregularities) at the lateral distance or from the centreline (+ left).
        In the rows of a join (zover: plane of the main road and transition to the own grade line, up to 120 m from
        the junction) that of those columns, like the mesh: with the own grade line, verges, guardrails and signs ended
        up to 0.4 m above or below the asphalt next to junctions."""
        z = self.z[idx] + surface.section(self.e[idx], o)
        if self.zover is None:
            return z
        idx_b, o_b = np.broadcast_arrays(np.asarray(idx), np.asarray(o, float))
        zo = self.zover[idx_b]
        ok = ~np.isnan(zo).any(-1)
        if not ok.any():
            return z
        z = np.array(np.broadcast_to(z, idx_b.shape), float)
        hw = self.hwv[idx_b][ok]; oo = o_b[ok]
        oc = np.clip(oo, -hw, hw)
        u = (oc / hw + 1) * 2                                  # columns at -1, -1/2, 0, 1/2, 1 half-width
        i0 = np.clip(np.floor(u).astype(int), 0, 3); f = u - i0
        zr = zo[ok]; k = np.arange(len(i0))
        zz = zr[k, i0] * (1 - f) + zr[k, i0 + 1] * f
        e = self.e[idx_b][ok]
        z[ok] = zz + surface.section(e, oo) - surface.section(e, oc)      # outside the edge, the section continues
        return z if z.ndim else float(z)

    def edge_z(self, idx, side):
        return self.lat_z(idx, side * self.hwv[idx])

    def surface_z(self, idx, lateral):
        return self.z[idx] - CROWN * np.minimum(np.abs(lateral), self.hwv[idx])


def _steepest(st):
    """Steepest grade of a road, in 50 m."""
    k = min(25, len(st.z) - 1)
    return float(np.abs(st.z[k:] - st.z[:-k]).max() / max(k * STEP, 1.0))


def solve_profiles(strokes, sample, nodes):
    # whole roundabouts first: they are the main road of all their branches (and almost flat)
    base = sorted(strokes, key=lambda st: (not st.ring, not st.route, -RANK[st.cls], -st.s[-1]))
    # a road ending in the middle of another of equal or higher rank is solved after it (otherwise the main road
    # gets anchored to the height of the secondary: a secondary solved before its main road in a test map); cycles: base order.
    # An exact route (ROUTE['exact']) is the main road of those that end on it, whatever their class
    deps = {}
    for st in base:
        dd = set()
        for k, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            q = st.xy[0 if k == 0 else -1]
            for o in base:
                if o is st or (RANK[o.cls] < RANK[st.cls] and not (o.route and not st.route)) or (st.ring and not o.ring):
                    continue
                d, j = o.tree.query(q)
                if d < 15 and 3 < j < len(o.xy) - 4:
                    dd.add(id(o))
        deps[id(st)] = dd
    order, left = [], list(base)
    while left:
        done = {id(o) for o in order}
        st = next((o for o in left if deps[id(o)] <= done), left[0])
        order.append(st); left.remove(st)
    solved = []
    for st in order:
        st._tied = []                                 # (place in anchors, road it rests on, its row, m under it): retie
        lat = [-(st.hw - 1), 0, st.hw - 1]
        z_nat = np.mean([sample(st.xy[:, 0] + o * st.left[:, 0], st.xy[:, 1] + o * st.left[:, 1]) for o in lat], axis=0)
        anchors = []
        for k, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            idx = 0 if k == 0 else len(st.xy) - 1
            for o in solved:
                d, j = o.tree.query(st.xy[idx])
                if d < 15:
                    anchors.append((idx, float(o.z[j]))); st._tied.append((len(anchors) - 1, o, int(j), 0.0))
                    # while the secondary runs right next to the main road (oblique junction, Y), its grade line is
                    # that of the main road: anchors along the overlap; otherwise, on leaving it the difference
                    # between the two grade lines has to be corrected at once (1 m kink at a 15° Y)
                    step = 1 if k == 0 else -1
                    i = idx + step
                    while 0 < i < len(st.xy) - 1 and abs(st.s[i] - st.s[idx]) < 80:
                        d2, j2 = o.tree.query(st.xy[i])
                        if d2 > o.hw + st.hw + 1.0:
                            break
                        if abs(st.s[i] - st.s[idx]) >= 5 and i % 2 == 0:
                            anchors.append((i, float(o.z[j2]) - CROWN * min(d2, o.hw)))
                            st._tied.append((len(anchors) - 1, o, int(j2), CROWN * min(d2, o.hw)))
                        i += step
                    break
        # roads already solved that end on this stroke (in the middle of its course)
        for o in solved:
            for k, n in enumerate(o.ends):
                if not isinstance(n, int):
                    continue
                oi = 0 if k == 0 else len(o.xy) - 1
                d, j = st.tree.query(o.xy[oi])
                if d < 15 and all(abs(j - a) > 5 for a, _ in anchors):
                    anchors.append((int(j), float(o.z[oi]))); st._tied.append((len(anchors) - 1, o, oi, 0.0))
        # landing at the ends that lead into an already solved road: 3 % for the first 15 m, transition up to 45 m
        gmax = np.full(len(st.xy), RING_GRADE if st.ring else NO_LIMIT)
        for k, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            idx = 0 if k == 0 else len(st.xy) - 1
            if any(o.tree.query(st.xy[idx])[0] < 15 for o in solved):
                dj = np.abs(st.s - st.s[idx])
                landing = np.where(dj < 45, 0.03 + (LANDING_GRADE - 0.03) * np.clip((dj - 15) / 30, 0, 1), NO_LIMIT)
                gmax = np.minimum(gmax, landing)
        gmax = _follow(st, gmax, anchors)
        z_ref, w_fit = SX.profile_inputs(st, z_nat)
        zr = gaussian_filter1d(z_ref, 4, mode="nearest")
        if st.ring and not anchors and st.ends[0] == st.ends[-1] or st.ring and not anchors and                 any(o.ring and set(o.ends) == set(st.ends) for o in strokes if o is not st):
            # first half of a roundabout: both ends at the same height (the other half closes the ring almost
            # flat; otherwise it alone has to make up the height difference this one leaves)
            zm = float((zr[0] + zr[-1]) / 2)
            anchors = [(0, zm), (len(st.xy) - 1, zm)]
        st.z = design_profile(zr, gmax, anchors, w=w_fit)
        # ends tied to two already solved roads with more height difference than the landings allow (short
        # stretch between a junction and a roundabout): repeated with a steeper grade; otherwise the join
        # would have to make up the difference at once (1.9 m kink)
        ends_a = [(i, z) for i, z in anchors if i in (0, len(st.xy) - 1)]
        need = abs(ends_a[0][1] - ends_a[-1][1]) / max(st.s[-1], 1.0) if len(ends_a) == 2 else 0.0
        for f in (1.3, 1.7, 2.2):
            res = max([abs(st.z[i] - z) for i, z in ends_a] or [0.0])
            if res < 0.5 or st.ring or need < 0.85 * float(np.median(gmax)):
                break
            g0 = float(gmax.min())
            gmax = np.maximum(gmax, np.minimum(gmax * f, 0.20))
            st.z = design_profile(zr, gmax, anchors, w=w_fit)
            log(f"  grade line {st.ref}: does not reach both of its ends ({res:.1f} m) with {g0 * 100:.0f} % next to them: "
                f"up to {float(gmax.min()) * 100:.0f} %")
        st._pargs = (zr, gmax, list(anchors), w_fit)
        st.dev = st.z - z_nat
        solved.append(st)
        log(f"  grade line {st.ref:7} {st.s[-1] / 1000:5.2f} km  {st.z.min():5.0f}-{st.z.max():5.0f} m  "
            f"deviation p95 {np.percentile(np.abs(st.dev), 95):4.1f} m  max grade {_steepest(st) * 100:2.0f} %  anchors {len(anchors)}")
    grade_separation(order, nodes)
    retie(solved)
    return order


def _follow(st, gmax, anchors):
    """gmax with room for the anchors along a road that this one runs right next to (a Y): if that one goes down at 10 %, the landing of
    3 % would leave this one above it."""
    if st.ring:
        return gmax
    by_road = {}
    for k, o, _j, _under in st._tied:
        by_road.setdefault((id(o), anchors[k][0] > len(st.xy) // 2), []).append(anchors[k])
    gmax = gmax.copy()
    for lst in by_road.values():
        lst = sorted(lst)
        for (i, zi), (j, zj) in zip(lst, lst[1:]):
            need = abs(zj - zi) / max(st.s[j] - st.s[i], STEP)
            if j - i > 1:                                      # (two rows apart, the crown alone would count as a grade)
                a, b = max(0, i - 5), j + 6
                gmax[a:b] = np.maximum(gmax[a:b], min(1.1 * need + 0.01, 0.30))
    return gmax


def retie(solved):
    """grade_separation raises roads that were already solved. Those that rest on them (solved later) are solved again with the new
    heights: otherwise the join has to make up the difference at once (0.5 m kink)."""
    for st in solved:
        t, gmax, anchors, w = st._pargs
        new = list(anchors)
        for k, o, j, under in st._tied:
            new[k] = (new[k][0], float(o.z[j]) - under)
        moved = max([abs(a[1] - b[1]) for a, b in zip(anchors, new)] or [0.0])
        if moved < 0.02:
            continue
        gmax = _follow(st, gmax, new)
        st._pargs = (t, gmax, new, w)
        z = design_profile(t, gmax, new, w=w)
        st.dev = st.dev + z - st.z
        st.z = z
        log(f"  grade line {st.ref}: solved again, the road it joins has moved {moved:.1f} m at a grade separation")


def grade_separation(strokes, nodes):
    """Roads that overlap in plan without a junction in the network (one passes over the other): the upper one (the one
    on a bridge or covered viaduct; otherwise the higher one) is redone once with anchors at the height of the lower one
    plus the headroom, and where it has no structure a bridge is added."""
    # only real junctions (nodes where some road ends), not the intermediate vertices of the network
    ends = {e for st in strokes for e in st.ends if isinstance(e, int)}
    npts = np.array([(n["x"], n["y"]) for n in nodes if n["id"] in ends]) if nodes else np.zeros((0, 2))
    ntree = cKDTree(npts) if len(npts) else None
    # GRADE_SEP_REMOVE (config): UTM points where an overlap in plan is NOT a grade separation (forks where
    # the carriageways touch beyond 30 m from the node, e.g. with widths measured on the orthophoto)
    no_sep = np.array([(x - WIN["x0"], y - WIN["y0"]) for x, y in getattr(M.C, "GRADE_SEP_REMOVE", [])]).reshape(-1, 2)
    def near(st, i, k=20):
        return [s_ for s_ in st.structs if s_.i0 - k <= i <= s_.i1 + k]
    def struct_at(st, i):
        # the structures within +-40 m (OSM splits the crossing into pieces: gallery on layer -1 and bridge on layer 1
        # in a row): the bridge rules if there is one
        lst = near(st, i)
        return next((s_ for s_ in lst if s_.osm_kind in ("bridge", "cbridge")), lst[0] if lst else None)
    def kind_at(st, i):
        s_ = struct_at(st, i)
        return s_.osm_kind if s_ is not None else None
    def layer_at(st, i):
        ls = []
        for s_ in near(st, i):
            try:
                ls.append(int(s_.tags.get("layer", 0)))
            except ValueError:
                pass
        return max(ls) if ls else 0
    extra = {id(st): [] for st in strokes}
    for a in strokes:
        for b in strokes:
            if a is b:
                continue
            d, j = b.tree.query(a.xy)
            ov = (d < a.hwv + b.hwv[j] + 0.5) & a.keep & b.keep[j]
            if ntree is not None:
                ov &= ntree.query(a.xy)[0] > 30
            idx = np.flatnonzero(ov)
            if not len(idx):
                continue
            for r in np.split(idx, np.flatnonzero(np.diff(idx) > 2) + 1):
                if len(r) < 2:
                    continue
                ka, kb = kind_at(a, int(r[len(r) // 2])), kind_at(b, int(j[r[len(r) // 2]]))
                if "tunnel" in (ka, kb):
                    continue                                  # under a tunnel there is no conflict
                ia, ib = int(r[len(r) // 2]), int(j[r[len(r) // 2]])
                la, lb = layer_at(a, ia), layer_at(b, ib)
                mound = False
                if la != lb:                                  # the OSM layer rules
                    if la < lb:
                        continue
                elif kb == "gallery" and ka is None:
                    mound = True                              # a passes over b's gallery, on a mound
                elif ka == "gallery" and kb is None:
                    continue                                  # handled from b
                else:
                    bridge_a, bridge_b = ka in ("bridge", "cbridge"), kb in ("bridge", "cbridge")
                    if bridge_b and not bridge_a:
                        continue                              # handled from b
                    if not bridge_a and not bridge_b and a.z[r].mean() < b.z[j[r]].mean():
                        continue
                    # no bridge, gallery or layer in OSM and almost at the same height: two roads touching at grade
                    # without a node in the network (links running next to a provincial road), not an overpass
                    if not bridge_a and not bridge_b and abs(a.z[r].mean() - b.z[j[r]].mean()) < 4.0:
                        log(f"  overlap at grade without a structure in OSM: {a.ref} / {b.ref} (UTM "
                            f"{a.xy[r[0], 0] + WIN['x0']:.0f} {a.xy[r[0], 1] + WIN['y0']:.0f}): no overpass")
                        continue
                if ka == "gallery" and not mound:             # a gallery passing over another road goes high
                    struct_at(a, ia).osm_kind = "cbridge"; ka = "cbridge"
                clear = (SX.T_CROWN + SX.T_COVER + 0.5) if mound else CLEAR_UNDER_M + (SX.CB_THICK if ka == "cbridge" else 1.2)
                target = b.z[j[r]] + clear
                if np.all(a.z[r] >= target - 0.2):
                    continue
                if len(no_sep) and cKDTree(no_sep).query(a.xy[r])[0].min() < 80:
                    log(f"  grade separation discarded (GRADE_SEP_REMOVE): {a.ref} / {b.ref} at UTM "
                        f"{a.xy[r[0], 0] + WIN['x0']:.0f} {a.xy[r[0], 1] + WIN['y0']:.0f}")
                    continue
                if mound:
                    # artificial tunnel on b under everything a occupies up high (the crossing and its ramps, with its
                    # embankment): rows of b within half-widths + 2 x headroom of the rows of a between the ramps
                    ramp = int(clear / 0.10 / STEP)
                    rr = np.arange(max(0, r[0] - ramp), min(len(a.xy), r[-1] + ramp + 1))
                    near_b = b.tree.query_ball_point(a.xy[rr], a.hw + b.hw + 2 * clear)
                    jb = np.unique([q for lst in near_b for q in lst])
                    t0, t1 = int(jb.min()), int(jb.max())
                    tags = dict(struct_at(b, ib).tags)
                    keep_ = []
                    for s_ in b.structs:                      # the overlapping pieces are trimmed
                        if s_.i1 < t0 or s_.i0 > t1:
                            keep_.append(s_); continue
                        if s_.i0 < t0 - 2:
                            keep_.append(SX.Struct(b, s_.i0, t0 - 1, s_.osm_kind, dict(s_.tags), force=s_.force))
                        if s_.i1 > t1 + 2:
                            keep_.append(SX.Struct(b, t1 + 1, s_.i1, s_.osm_kind, dict(s_.tags), force=s_.force))
                    keep_.append(SX.Struct(b, t0, t1, "tunnel", tags, force="tunnel"))
                    b.structs = sorted(keep_, key=lambda s_: s_.i0)
                    ka = "mound"
                extra[id(a)].append((r, target, ka, b, clear))
    for a in strokes:
        if not extra[id(a)]:
            continue
        anchors = list(a._pargs[2])
        for r, target, ka, b, clear in extra[id(a)]:
            anchors += [(int(i), float(z)) for i, z in zip(r[::3], target[::3])]
            if ka is None:                                    # new bridge over the other road (not on a mound)
                pad = int((b.hw + 6) / STEP)
                a.structs.append(SX.Struct(a, max(0, r[0] - pad), min(len(a.xy) - 1, r[-1] + pad), "bridge",
                                           {"name": f"over {b.ref}"}))
            log(f"  grade separation: {a.ref} over {b.ref} ({(r[-1] - r[0]) * STEP:.0f} m, UTM "
                f"{a.xy[r[0], 0] + WIN['x0']:.0f} {a.xy[r[0], 1] + WIN['y0']:.0f}): {a.ref} >= {clear:.1f} m above")
        a.structs.sort(key=lambda s_: s_.i0)
        a._pargs = (a._pargs[0], a._pargs[1], anchors, a._pargs[3])
        a.z = design_profile(*a._pargs[:3], w=a._pargs[3])

def _smooth01(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def find_main(st, strokes, p_end):
    """Main road at a stroke end: the highest-ranking one passing through the junction."""
    # whole roundabout (two halves with the same two ends): its accesses end on it, on the nearest half, even next to the
    # cut between the halves; and at the cut there is no junction (an access less than 15 m away was taken as the main
    # road and left a step across the ring)
    whole = [o for o in strokes if o.ring and any(p is not o and p.ring and set(p.ends) == set(o.ends) for p in strokes)]
    if st in whole:
        return None
    if whole and not st.ring:
        d, o = min(((float(o.tree.query(p_end)[0]), o) for o in whole), key=lambda x: x[0])
        if d < 1.5:
            return o
    best = None
    for o in strokes:
        if o is st:
            continue
        d, j = o.tree.query(p_end)
        if d > 15:
            continue
        passing = 8 < j < len(o.xy) - 9
        score = (2 if passing else 0) + (1 if passing and o.route and d < 2 else 0) + RANK[o.cls] * 0.1 + (0.5 if (RANK[o.cls], o.s[-1]) > (RANK[st.cls], st.s[-1]) else 0)
        if best is None or score > best[0]:
            best = (score, o, j, passing)
    if best is None:
        return None
    _, main, j, passing = best
    if not passing:
        # two strokes continuing end to end (the same road changes name, a through-town street...): there is no
        # junction nor main road; each ends at the node and they join (without this the smaller one was trimmed 120 m)
        i_st = int(st.tree.query(p_end)[1])
        t_st = st.t[i_st] * (1 if i_st > len(st.xy) // 2 else -1)          # leaving st by that end
        t_mn = main.t[j] * (1 if j < len(main.xy) // 2 else -1)            # entering main by its own
        if float(np.dot(t_st, t_mn)) > np.cos(np.radians(45)):
            return None
    if not passing and (RANK[main.cls], main.s[-1]) < (RANK[st.cls], st.s[-1]):
        return None    # where ends meet, this stroke is the main one
    return main


BLEND = 20.0   # m of transition from the height of the main road to the own grade line
JUNCTION_OVERLAP = 1.5   # m the secondary's mesh goes under the main road (no gaps)
BLEND_GRADE = 0.04   # maximum grade added in the transition (if the height difference is large, it is lengthened)


FILL_SINK = 0.012   # m the fills sit below the carriageways they attach to (no flicker where they overlap)


def _along(st, j, al):
    """Row next to j on the side of al (along-track offset from row j) and the weight of that row."""
    j2 = np.clip(j + np.where(al >= 0, 1, -1), 0, len(st.xy) - 1)
    ds = np.abs(st.s[j2] - st.s[j])
    return j2, np.where(ds > 1e-6, np.clip(np.abs(al) / np.maximum(ds, 1e-6), 0, 1), 0.0)


def _surface_z(st, q):
    """Theoretical height of st's carriageway at the points q (n, 2): that of its nearest row with the lateral clipped to
    the edge (plane of the main road if the row has one, camber if not), and distance from q to the carriageway (outside
    the edge or past an end)."""
    _, j = st.tree.query(q)
    rel = q - st.xy[j]
    la = (rel * st.left[j]).sum(1); al = (rel * st.t[j]).sum(1)
    hw = st.hwv[j]
    lc = np.clip(la, -hw, hw)

    def at(jj):
        z = st.z[jj] - CROWN * np.abs(lc)
        if st.zover is not None:
            ok = ~np.isnan(st.zover[jj]).any(1)
            if ok.any():
                u = (lc[ok] / hw[ok] + 1) * 2                   # columns at -1, -1/2, 0, 1/2, 1 half-width
                i0 = np.clip(np.floor(u).astype(int), 0, 3); f = u - i0
                zo = st.zover[jj[ok]]
                k = np.arange(len(i0))
                z[ok] = zo[k, i0] * (1 - f) + zo[k, i0 + 1] * f
        return z
    # between the nearest row and the next one along (with only the nearest, up to 1 m × the grade off: 9 cm on 8 %)
    j2, w = _along(st, j, al)
    z = at(j) * (1 - w) + at(j2) * w
    past = np.where(j == 0, np.maximum(-al, 0), 0) + np.where(j == len(st.xy) - 1, np.maximum(al, 0), 0)
    return z, np.hypot(np.maximum(np.abs(la) - hw, 0), past)


def _blend_z(a, b, q):
    """Height of a fill between carriageways a and b: that of each at its edge, weighted by the distance to the other."""
    za, da = _surface_z(a, q)
    zb, db = _surface_z(b, q)
    w = (db + 1e-3) / (da + db + 2e-3)
    return w * za + (1 - w) * zb


def _fill(poly, zfun, center, step=0.7):
    """Asphalt fill with outline poly (need not be convex nor star-shaped): outline every 0.5 m and interior
    points every step m, Delaunay triangulation without the triangles leaving the outline, and height zfun at
    each vertex. A fan from a corner with the height interpolated along the outline overlapped itself
    on concave outlines and ended up to 40 cm below the carriageways (at several junctions of a test map)."""
    from matplotlib.path import Path as MPath
    from scipy.spatial import Delaunay, cKDTree
    P = np.asarray(poly, float)
    keep = np.r_[True, np.linalg.norm(np.diff(P, axis=0), axis=1) > 1e-3]
    P = P[keep]
    if len(P) > 1 and np.linalg.norm(P[0] - P[-1]) < 1e-3:
        P = P[:-1]
    if len(P) < 3:
        return None
    B = []
    for p0, p1 in zip(P, np.roll(P, -1, axis=0)):
        n = max(1, int(np.ceil(np.linalg.norm(p1 - p0) / 0.5)))
        B.append(p0 + (p1 - p0) * (np.arange(n) / n)[:, None])
    B = np.vstack(B)
    path = MPath(np.vstack([P, P[:1]]), closed=True); tb = cKDTree(B)
    lo, hi = P.min(0), P.max(0)
    gx, gy = np.meshgrid(np.arange(lo[0] + step / 2, hi[0], step), np.arange(lo[1] + step / 2, hi[1], step))
    G = np.column_stack([gx.ravel(), gy.ravel()])
    if len(G):
        G = G[path.contains_points(G)]
        G = G[tb.query(G)[0] > 0.3] if len(G) else G
    pts = np.vstack([B, G])
    pts = pts[np.unique(np.round(pts, 3), axis=0, return_index=True)[1]]
    try:
        tri = Delaunay(pts).simplices
    except Exception:
        return None
    S0, S1 = P, np.roll(P, -1, axis=0)
    def on_edge(X):                                   # within 2 cm of some side of the outline
        d = S1 - S0
        u = np.clip(((X[:, None, :] - S0[None]) * d[None]).sum(2) / ((d * d).sum(1)[None] + 1e-12), 0, 1)
        return (np.linalg.norm(X[:, None, :] - (S0[None] + u[..., None] * d[None]), axis=2) < 0.02).any(1)
    inside = lambda X: path.contains_points(X) | on_edge(X)
    mids = ((pts[tri] + pts[np.roll(tri, -1, axis=1)]) / 2).reshape(-1, 2)
    ok = inside(pts[tri].mean(1)) & inside(mids).reshape(-1, 3).all(1)
    tri = tri[ok]
    if not len(tri):
        return None
    return dict(poly=P, z=zfun(P) - FILL_SINK, zfun=zfun, center=np.asarray(center, float),
                mesh=(pts, zfun(pts) - FILL_SINK, tri), bnd=B, zb=zfun(B) - FILL_SINK)


def _on_asphalt(q, strokes, fillets, pad, own=None):
    """Points q lying on a meshed carriageway (less than pad m outside its edge) or inside a fill."""
    from matplotlib.path import Path as MPath
    hit = np.zeros(len(q), bool)
    for o in strokes:
        d, j = o.tree.query(q)
        lat = np.abs(((q - o.xy[j]) * o.left[j]).sum(1))
        # past the end of the mesh there is no asphalt (formerly the edge of an elbow disc, ahead of the end of both
        # roads, counted as asphalt and got no verge: a 25 cm step around it)
        u = ((q - o.xy[j]) * o.t[j]).sum(1)
        mk = np.r_[False, o.mesh_keep, False]
        first = ~mk[j]; last = ~mk[j + 2]                 # row with no meshed neighbour before / after
        past = (first & (u < -0.3)) | (last & (u > 0.3))
        hit |= (lat < o.hwv[j] + pad) & (d < o.hwv[j] + 3) & o.mesh_keep[j] & ~past
    for f in fillets:
        if f is own:
            continue
        m = np.linalg.norm(q - f["center"], axis=1) < max(60, f.get("reach", 0) + 5)
        if m.any():
            hm = np.zeros(len(q), bool)
            hm[m] = MPath(f["poly"]).contains_points(q[m])
            hit |= hm
    return hit


def fillet_edges(strokes, fillets):
    """Free edge of each fill (the one not under any carriageway or other fill), its outward normal and the
    verge width that fits: a green verge (fillet_verge_mesh) and the terrain slope (build_terrain) go there,
    as at the edge of any road. Without this, next to the fills the terrain sank under a 3 m strip and
    a 0.2-3 m step was left on leaving the asphalt at junctions."""
    from matplotlib.path import Path as MPath
    from scipy.spatial import cKDTree
    for f in fillets:
        if bored(f):
            continue
        B = f["bnd"]; n = len(B)
        t = np.roll(B, -1, axis=0) - np.roll(B, 1, axis=0)
        t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
        area = 0.5 * np.sum(B[:, 0] * np.roll(B[:, 1], -1) - np.roll(B[:, 0], -1) * B[:, 1])
        nrm = np.column_stack([t[:, 1], -t[:, 0]]) * (1.0 if area > 0 else -1.0)      # outwards
        maxw = np.full(n, VERGE_W)
        exposed = ~_on_asphalt(B, strokes, fillets, 0.1, own=f)
        own = MPath(f["poly"])
        blocked = lambda q, f=f, own=own: _on_asphalt(q, strokes, fillets, 0.4, own=f) | own.contains_points(q)
        w = _edge_widths(B, nrm, exposed, blocked, True)
        f["edge"] = dict(exposed=exposed, nrm=nrm, w=w)


def fillet_verge_mesh(f):
    """Green verge along the free edge of a fill: same section as verge_mesh (drops VERGE_DROP over VERGE_W)."""
    e = f.get("edge")
    if e is None:
        return []
    ok = e["exposed"] & (e["w"] >= 0.35)
    closed = f.get("closed", True)
    if not closed:
        ok = ok.copy()
    if ok.all() or not ok.any() or not closed:
        start = 0
    else:
        start = int(np.flatnonzero(~ok)[0])                    # go round the closed outline from a point without a verge
    order = np.roll(np.arange(len(ok)), -start)
    out = []
    idx = order[ok[order]]
    pos_ = np.flatnonzero(ok[order])
    for run in np.split(idx, np.flatnonzero(np.diff(pos_) > 1) + 1):
        if len(run) < 2:
            continue
        if ok.all() and closed:
            run = np.r_[run, run[:1]]
        w = e["w"][run]
        widths = [np.zeros(len(run)), np.minimum(0.5, w * 0.5), w]
        V = np.zeros((len(run), 3, 3))
        for c, ww in enumerate(widths):
            q = f["bnd"][run] + ww[:, None] * e["nrm"][run]
            V[:, c, 0], V[:, c, 2] = L(q[:, 0], q[:, 1])
            V[:, c, 1] = f["zb"][run] + FILL_SINK - VERGE_DROP * ww / VERGE_W
        vp = V.reshape(-1, 3)
        out.append((vp, None, orient_up(vp, strip_tris(len(run), 3))))
    return out


APRON_R = 30.0   # m around each junction in which the outline of the asphalt patch is followed (apron_edges)
APRON_H = 0.25   # m: step of the patch grid


def _strip_poly(a, b):
    """Polygon of a strip between two edges (n, 2): a going out and b coming back."""
    return np.vstack([a, b[::-1]])


def apron_edges(strokes, fillets):
    """Verge on the real outline of each junction's asphalt patch (union of carriageways and fills) where it is not
    already covered by the verge of a road or a fill: where several carriageways meet (a branch entering a roundabout,
    a tight Y, a secondary opening out) the visible edge jumps from one to another and each one's verge was removed
    because it clashes with the other's asphalt, with a 20-30 cm step down to the terrain. Returns edges in the fills'
    format (bnd, zb, edge, closed) for fillet_verge_mesh and build_terrain, plus the patch (mask) to know what is asphalt."""
    from matplotlib.path import Path as MPath
    from scipy.spatial import cKDTree
    import contourpy
    nodes = {n["id"]: np.array((n["x"], n["y"])) for n in NET["nodes"]}
    centers = []
    for st in strokes:
        for nd in st.ends:
            if isinstance(nd, int) and all(np.linalg.norm(nodes[nd] - c) > 20 for c in centers):
                centers.append(nodes[nd])
    out = []
    radius = lambda st: 1 / np.maximum(np.abs(st.k), 1e-4)
    for c in centers:
        near = [st.free[j] for st in strokes for d, j in [st.tree.query(c)] if d < 5]
        if near and min(near) == 2:
            continue                                              # inside a tunnel
        R = APRON_R
        gx = np.arange(c[0] - R, c[0] + R + 1e-9, APRON_H); gy = np.arange(c[1] - R, c[1] + R + 1e-9, APRON_H)
        X, Y = np.meshgrid(gx, gy); G = np.column_stack([X.ravel(), Y.ravel()])
        A = np.zeros(len(G), bool); V = np.zeros(len(G), bool)
        zA = np.full(len(G), -np.inf)
        for st in strokes:
            near = np.flatnonzero(np.all(np.abs(st.xy - c) < R + 8, axis=1))
            if not len(near):
                continue
            for side in (1, -1):
                inner = (st.k * side) > 0
                maxw = np.minimum(np.where(inner, np.clip(0.8 * radius(st) - st.hwv, 0.6, VERGE_W), VERGE_W), st.verge_w[side])
                okv = st.keep & ~st.verge_skip[side] & ~st.no_verge & (maxw >= 0.35)
                rv = near[okv[near]]
                for run in np.split(rv, np.flatnonzero(np.diff(rv) > 1) + 1):
                    if len(run) < 2:
                        continue
                    e0 = st.xy[run] + (side * st.hwv[run])[:, None] * st.left[run]
                    e1 = st.xy[run] + (side * (st.hwv[run] + maxw[run]))[:, None] * st.left[run]
                    V |= MPath(_strip_poly(e0, e1)).contains_points(G)
            ra = near[st.mesh_keep[near]]
            for run in np.split(ra, np.flatnonzero(np.diff(ra) > 1) + 1):
                if len(run) < 2:
                    continue
                l_ = st.xy[run] + st.hwv[run][:, None] * st.left[run]
                r_ = st.xy[run] - st.hwv[run][:, None] * st.left[run]
                m = MPath(_strip_poly(l_, r_)).contains_points(G)
                if m.any():
                    A |= m
                    z_, _ = _surface_z(st, G[m])
                    zA[m] = np.maximum(zA[m], z_)
        for f in fillets + out:
            if np.linalg.norm(f["center"] - c) > R + max(40, f.get("reach", 0)):
                continue
            if "mesh" in f:
                m = MPath(f["poly"]).contains_points(G)
                if m.any():
                    A |= m
                    mp_, mz_, _ = f["mesh"]
                    dk, jk = cKDTree(mp_).query(G[m], k=3); wk = 1 / (dk + 0.05) ** 2
                    zA[m] = np.maximum(zA[m], (wk * mz_[jk]).sum(1) / wk.sum(1) + FILL_SINK)
            e = f.get("edge")
            if e is not None:
                okv = e["exposed"] & (e["w"] >= 0.35)
                for k in np.flatnonzero(okv & np.roll(okv, -1))[:: 1]:
                    k2 = (k + 1) % len(okv)
                    if not f.get("closed", True) and k2 == 0:
                        continue
                    a_ = f["bnd"][[k, k2]]; b_ = a_ + e["w"][[k, k2], None] * e["nrm"][[k, k2]]
                    V |= MPath(_strip_poly(a_, b_)).contains_points(G)
        if not A.any():
            continue
        Am = A.reshape(X.shape); Vm = V.reshape(X.shape); Zm = zA.reshape(X.shape)
        def look(M, q, default=False):
            i = np.round((q[:, 1] - gy[0]) / APRON_H).astype(int); j = np.round((q[:, 0] - gx[0]) / APRON_H).astype(int)
            ok = (i >= 0) & (i < M.shape[0]) & (j >= 0) & (j < M.shape[1])
            r = np.full(len(q), default, dtype=M.dtype)
            r[ok] = M[i[ok], j[ok]]
            return r
        lines = contourpy.contour_generator(gx, gy, Am.astype(float)).lines(0.5)
        for ln in lines:
            ln = np.asarray(ln, float)
            if len(ln) < 4:
                continue
            closed = np.linalg.norm(ln[0] - ln[-1]) < 1e-6
            seg = np.linalg.norm(np.diff(ln, axis=0), axis=1); sl = np.r_[0, np.cumsum(seg)]
            if sl[-1] < 2:
                continue
            ss = np.arange(0, sl[-1], 0.5)
            B = np.column_stack([np.interp(ss, sl, ln[:, 0]), np.interp(ss, sl, ln[:, 1])])
            from scipy.ndimage import uniform_filter1d
            B = uniform_filter1d(B, 3, axis=0, mode="wrap" if closed else "nearest")     # without the grid's staircase
            t = np.gradient(B, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
            nrm = np.column_stack([t[:, 1], -t[:, 0]])
            flip = look(Am, B + 0.4 * nrm) & ~look(Am, B - 0.4 * nrm)
            nrm[flip] *= -1
            zb = look(Zm, B - 0.2 * nrm, -np.inf)
            # the grid outline lies ±APRON_H/2 from the real edge: the verge starts a little under the asphalt
            B = B - 0.12 * nrm
            exposed = (~look(Am, B + 0.4 * nrm) & ~look(Vm, B + 0.4 * nrm) & np.isfinite(zb)
                       & (np.linalg.norm(B - c, axis=1) < R - VERGE_W - 1))
            if not exposed.any():
                continue
            blocked = lambda q: look(Am, q) | look(Vm, q)
            w = _edge_widths(B, nrm, exposed, blocked, closed)
            if not (w >= 0.35).any():
                continue
            out.append(dict(bnd=B, zb=np.where(np.isfinite(zb), zb, 0.0) - FILL_SINK, center=c.copy(), closed=closed,
                            edge=dict(exposed=exposed, nrm=nrm, w=w),
                            # for the terrain, the patch shrunk by 0.75 m: the 25 cm one marked as asphalt points just
                            # outside the edge of a fill, which lost their slope and their ceiling (55 cm step)
                            mask=(gx[0], gy[0], binary_erosion(Am, iterations=3))))
    return out


def _edge_widths(B, nrm, exposed, blocked, closed=True):
    """Verge width at each point of an edge: up to where something else starts (blocked), without folds on concave parts
    (the outer edge advances in the direction of the inner one), without coming near another stretch of the edge and without crossing."""
    from scipy.spatial import cKDTree
    n = len(B)
    free = np.full(n, VERGE_W); prev = 0.0
    for frac in (0.03, 0.08, 0.2, 0.35, 0.5, 0.65, 0.8, 1.0):
        hit = blocked(B + (frac * VERGE_W) * nrm)
        free = np.where(hit & (free >= VERGE_W), prev * VERGE_W * 0.85, free)
        prev = frac
    nb = lambda a, k: np.roll(a, k) if closed else np.r_[a[:1], a[:-1]] if k == 1 else np.r_[a[1:], a[-1:]]
    free = np.minimum(free, np.minimum(nb(free, 1), nb(free, -1)))
    w = np.where(exposed, free, 0.0)
    nxt = (lambda a: np.roll(a, -1, axis=0)) if closed else (lambda a: np.r_[a[1:], a[-1:]])
    dB = nxt(B) - B
    both = exposed & nxt(exposed)
    tB = cKDTree(B)
    for _ in range(40):
        O = B + w[:, None] * nrm
        dO = nxt(O) - O
        fold = both & ((dO * dB).sum(1) < 0.3 * (dB * dB).sum(1)) & ((w > 0.05) | (nxt(w) > 0.05))
        close = exposed & (w > 0.05) & (tB.query(O)[0] < 0.9 * w)
        a, b = B[:, None, :], O[:, None, :]; c, d = B[None, :, :], O[None, :, :]
        cr = lambda p, q, r: (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])
        X_ = (cr(a, b, c) * cr(a, b, d) < -1e-9) & (cr(c, d, a) * cr(c, d, b) < -1e-9)
        X_ &= (w[:, None] > 0.05) & (w[None, :] > 0.05)
        cross = X_.any(1)
        if not fold.any() and not close.any() and not cross.any():
            break
        prev_fold = np.r_[False, fold[:-1]] if not closed else np.roll(fold, 1)
        w = np.where(fold | prev_fold | close | cross, w * 0.8, w)
    return w


def resolve_junctions(strokes):
    """General join (any angle):
    - the secondary takes the height of the extended plane of the main carriageway (camber and grade included);
    - whatever lies wholly inside the main road is removed;
    - smooth transition of BLEND m to its own grade line after leaving the main road;
    - corner fills from the point where each edge of the secondary crosses the edge of the main road; at an access with
      its entry and exit apart (ROUNDABOUT_ISLANDS), the fills up to its ramps instead (ramps.py)."""
    fillets = []
    split = ramps.accesses(); corners = {}                # access -> its normal corner fills, if it cannot be split
    for st in strokes:
        if st.zover is None:
            st.zover = np.full((len(st.xy), 5), np.nan)
        st.joins = {}                       # row -> (distance from that end, ref of the main road): surface_kinks()
    offs_rel = np.array([-1, -0.5, 0, 0.5, 1])
    for st in strokes:
        for k, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            end_i = 0 if k == 0 else len(st.xy) - 1
            main = find_main(st, strokes, st.xy[end_i])
            if main is None:
                continue
            gmain = np.gradient(main.z, main.s)
            dist = np.abs(st.s - st.s[end_i])
            rows = np.where(dist < 120)[0]
            rows = rows[np.argsort(dist[rows])]
            lat = np.zeros((len(rows), 5)); zpl = np.zeros((len(rows), 5)); jm = np.zeros((len(rows), 5), int)
            offs = offs_rel[None, :] * st.hwv[rows][:, None]          # columns per row (variable width)
            for c in range(5):
                p = st.xy[rows] + offs[:, c, None] * st.left[rows]
                _, jj = main.tree.query(p)
                la = ((p - main.xy[jj]) * main.left[jj]).sum(1)
                al = ((p - main.xy[jj]) * main.t[jj]).sum(1)
                # plane of the main road: centreline height + local grade along + transverse camber
                zpl[:, c] = main.z[jj] + gmain[jj] * al - CROWN * np.abs(la)
                # projection beyond the end of the main road: it is not inside it even if near its extended
                # centreline (a secondary starting at the end of the main road and continuing in line with it:
                # a road after a roundabout; the lower cap sank it 0.85 m at 100 m)
                past = ((jj == 0) & (al < -2.0)) | ((jj == len(main.xy) - 1) & (al > 2.0))
                lat[:, c] = np.where(past, 1e6, np.abs(la)); jm[:, c] = jj
            mhw = main.hwv[jm]                                        # half-width of the main road at each point
            inside_all = (lat < mhw + 0.2).all(1)
            out_all = (lat > mhw + 0.05).all(1)
            # trim of what lies wholly inside the main road (contiguous initial stretch)
            first_out = int(np.argmax(~inside_all)) if (~inside_all).any() else len(rows)
            st.keep[rows[:first_out]] = False
            # the mesh does go into the main road up to JUNCTION_OVERLAP m from its edge: trimming by whole rows
            # (every 1 m, oblique to the edge) left 1-1.5 m strips without asphalt between the two roads
            deep = (lat < mhw - JUNCTION_OVERLAP).all(1)
            first_sh = int(np.argmax(~deep)) if (~deep).any() else len(rows)
            st.mesh_keep[rows[:max(first_sh - 1, 0)]] = False      # one more row: they go every 2 m
            exit_r = int(np.argmax(out_all)) if out_all.any() else len(rows) - 1
            s_exit = dist[rows[exit_r]]
            if out_all.any():
                # where the secondary fully leaves the main road: the painted give way / STOP ends there (at an
                # oblique or tangent entry, like a roundabout's, the trim leaves rows still on the main road's lane
                # and the give way was painted in the middle of the ring)
                st.exit_s[k] = float(st.s[rows[exit_r]])
            # heights: inside the main road, its plane (2 cm below); on leaving, the own grade line with its
            # grade, correcting only the height difference at the exit point (fading out over BLEND m)
            sink = -0.02 * (1 - _smooth01((lat - (mhw - 0.6)) / 1.2))
            own = st.z[rows][:, None] - CROWN * np.abs(offs)
            plane = zpl + sink
            delta = plane[exit_r] - own[exit_r]
            # longer transition if the height difference is large (<= BLEND_GRADE of added grade)
            blend = float(np.clip(np.abs(delta).max() / BLEND_GRADE * 1.5, BLEND, max(BLEND, 118.0 - s_exit)))
            if blend > BLEND + 1:
                log(f"  long join: {st.ref} into {main.ref}, height difference {np.abs(delta).max():.2f} m -> {blend:.0f} m")
            w = _smooth01((dist[rows] - s_exit) / blend)[:, None]
            beyond = (dist[rows] > s_exit)[:, None]
            zz = np.where(beyond, own + delta[None, :] * (1 - w), plane)
            # vertical curve at the exit: same grade as the main road's plane at the edge,
            # blending into its own over LC m (h(x) = a·x·(1 - x/LC)², h(0)=0, h'(0)=a, h(LC)=h'(LC)=0)
            if 0 < exit_r < len(rows) - 2:
                LC = 16.0
                dd = dist[rows[exit_r]] - dist[rows[exit_r - 1]] + 1e-6
                g_in = (plane[exit_r] - plane[exit_r - 1]) / dd
                d2 = dist[rows[exit_r + 1]] - dist[rows[exit_r]] + 1e-6
                g_own = (zz[exit_r + 1] - zz[exit_r]) / d2
                x = np.clip(dist[rows] - s_exit, 0, LC)[:, None]
                h = (g_in - g_own)[None, :] * x * (1 - x / LC) ** 2
                zz = np.where(beyond, zz + h, zz)
            # never above the main carriageway where they overlap (only up to the exit from the main road)
            cap = (lat < mhw) & (dist[rows] <= s_exit + 2.0)[:, None]
            zz = np.where(cap, np.minimum(zz, zpl - 0.01), zz)
            cur = st.zover[rows]
            st.zover[rows] = np.where(np.isnan(cur), zz, np.minimum(cur, zz))
            for r in np.flatnonzero(dist[rows] <= s_exit + blend + STEP):       # where this join shapes the surface
                row, d = int(rows[r]), float(dist[rows[r]])
                if d < st.joins.get(row, (np.inf, ""))[0]:
                    st.joins[row] = (d, main.ref)
            # verges of the secondary: on each side, none while its edge runs inside the main road (formerly both until
            # it fully left: in a tight Y the outer edge was 15 m in the air, without a verge and with a step)
            for c, side in ((4, +1), (0, -1)):
                ins_c = lat[:, c] < mhw[:, c] + 0.3
                k_c = int(np.argmax(~ins_c)) if (~ins_c).any() else len(rows)
                st.verge_skip[side][rows[:min(k_c + 1, len(rows))]] = True
                st.verge_sunk[side][rows[:min(k_c + 1, len(rows))]] = True
            # corner fills on each side
            for c, sgn in ((4, +1), (0, -1)):
                outc = np.where(lat[:, c] > mhw[:, c])[0]
                if not len(outc):
                    continue
                iC = outc[0]
                rC = rows[iC]
                jC = jm[iC, c]
                C = st.xy[rC] + offs[iC, c] * st.left[rC]
                side_main = np.sign(((C - main.xy[jC]) * main.left[jC]).sum()) or 1.0
                rA = rows[np.argmin(np.abs(dist[rows] - (dist[rC] + 7.0)))]
                A = st.xy[rA] + offs_rel[c] * st.hwv[rA] * st.left[rA]
                along = np.sign(np.dot(sgn * st.left[rC], main.t[jC])) or 1.0
                ext = 7.0 / max(abs(np.dot(st.t[rC], main.left[jC])), 0.25)   # longer at sharp angles
                jB = int(np.clip(jC + along * round(min(ext, 25.0) / STEP), 0, len(main.xy) - 1))
                B = main.xy[jB] + side_main * main.hwv[jB] * main.left[jB]
                # corner: where the secondary's edge really crosses the main road's edge (interpolated between
                # the last row inside and the first outside). The foot of the perpendicular from C left a wedge without
                # asphalt between the fill and the secondary at oblique junctions or with a curved main road (roundabouts)
                if iC > 0:
                    rP = rows[iC - 1]
                    E0 = st.xy[rP] + offs[iC - 1, c] * st.left[rP]
                    l0, l1 = lat[iC - 1, c] - mhw[iC - 1, c], lat[iC, c] - mhw[iC, c]
                    f_ = float(np.clip(-l0 / max(l1 - l0, 1e-6), 0, 1)) if l0 < 0 else 0.0
                    Cm = E0 + f_ * (C - E0)
                else:
                    Cm = main.xy[jC] + side_main * main.hwv[jC] * main.left[jC]
                tt = np.linspace(0, 1, 12)[:, None]
                curve = (1 - tt) ** 2 * A + 2 * (1 - tt) * tt * Cm + tt ** 2 * B
                poly = np.vstack([Cm, curve])
                # side against the secondary: its edge (rows between C and A) if it departs from the chord Cm-A (curved
                # secondary): the chord left a slit between the fill and the carriageway
                rr_ = rows[iC:np.flatnonzero(rows == rA)[0]] if (rows == rA).any() else rows[:0]
                if len(rr_) > 1:
                    Es = st.xy[rr_] + (offs_rel[c] * st.hwv[rr_])[:, None] * st.left[rr_]
                    ch = A - Cm; nrm = np.array([-ch[1], ch[0]]) / (np.linalg.norm(ch) + 1e-9)
                    sd = (Es - Cm) @ nrm
                    if np.abs(sd).max() > 0.03 and (np.sign(sd[np.abs(sd) > 0.03]) == np.sign(sd[np.argmax(np.abs(sd))])).all():
                        poly = np.vstack([Cm, Es, curve])
                # side on the main road: its edge, not the chord B-Cm, if the edge bends towards the main road (concave
                # side of a curve): the chord lay outside the asphalt
                js = np.arange(jB, jC, -1 if jB > jC else 1)[1:]
                if len(js):
                    Ej = main.xy[js] + side_main * main.hwv[js][:, None] * main.left[js]
                    ch = B - Cm; nrm = np.array([-ch[1], ch[0]]) / (np.linalg.norm(ch) + 1e-9)
                    toward_A = np.sign(np.dot(A - Cm, nrm)) or 1.0
                    sd = ((Ej - Cm) @ nrm) * toward_A
                    if (sd < -0.03).all():
                        poly = np.vstack([poly, Ej])
                f_ = _fill(poly, lambda X, a_=main, b_=st: _blend_z(a_, b_, X), Cm)
                if f_ is not None:
                    f_["join"] = (st, end_i, main)               # covered.py: the corner of a junction in a gallery or tunnel
                    (corners.setdefault((st.id, k), []) if (st.id, k) in split else fillets).append(f_)
    if split:
        fillets += split_accesses(strokes, split, corners)
    fillets += elbow_fills(strokes)
    return fillets


def split_accesses(strokes, split, corners):
    """Accesses of the large roundabouts with the entry and the exit apart (ramps.py): returns their fills, and leaves
    in st.splits what the terrain, the island, the marks and the AI need. Between the tip and the ring the road has no
    irregularities, guardrail nor wall, like at any join."""
    out, done = [], 0
    for st in strokes:
        for k, n in enumerate(st.ends):
            if (st.id, k) not in split:
                continue
            main = find_main(st, strokes, st.xy[0 if k == 0 else -1])
            halves = [o for o in strokes if main is not None and main.ring and o.ring and set(o.ends) == set(main.ends)]
            acc = split[st.id, k]
            d = np.abs(st.s - st.s[0 if k == 0 else -1])
            rows = d <= d[st.tree.query(acc["tip"])[1]] + 1e-6
            part = np.isnan(st.zover).any(1) & rows                # a ramp longer than the join
            st.zover[part] = (st.z[:, None] - CROWN * np.abs(np.array([-1, -0.5, 0, 0.5, 1])[None, :] * st.hwv[:, None]))[part]
            f = ramps.split(st, k, halves, acc, _fill, CROWN) if len(halves) == 2 else None
            why = "no room for its ramps"
            if f is not None:
                # where the road bends sharply at the tip, the ramps would have a step that stops the build
                step = max(float(np.abs(np.diff(ln.zover[ln.ride], 2, axis=0)).max(initial=0)) for ln in st.splits[k]["lanes"].values())
                if step > KINK_MAX:
                    del st.splits[k]
                    f, why = None, f"its ramps would have a step of {step:.2f} m"
            if f is None:
                log(f"  roundabout: {st.ref} keeps a single access at UTM {st.xy[0 if k == 0 else -1][0] + WIN['x0']:.0f} "
                    f"{st.xy[0 if k == 0 else -1][1] + WIN['y0']:.0f}: {why}")
                out += corners.get((st.id, k), [])
                continue
            st.no_rail |= rows; st.splits[k]["rows"] = rows
            out += f; done += 1
    log(f"roundabout accesses with the entry and the exit apart: {done}")
    return out


def elbow_fills(strokes):
    """Node where two roads end at an angle and none passes through (they continue end to end, or one
    enters by the end of the other): the outer side of the elbow was left without asphalt (two cases in a junction
    test map). A fan with the half-width as radius, like the corner fills."""
    ends = {}
    for st in strokes:
        for k, n in enumerate(st.ends):
            if isinstance(n, int):
                ends.setdefault(n, []).append((st, 0 if k == 0 else len(st.xy) - 1))
    out = []
    for n, lst in ends.items():
        if len(lst) != 2:
            continue
        (a, ia), (b, ib) = lst
        if a is b:
            continue
        if any(o is not a and o is not b and 8 < o.tree.query(a.xy[ia])[1] < len(o.xy) - 9
               and o.tree.query(a.xy[ia])[0] < o.hw + 1 for o in strokes):
            continue                                                    # another road passes through: there is already a main road
        # also if they continue almost straight: the end rows of the two do not coincide (0.1 m slit between the
        # two halves of a roundabout ring)
        # disc with the half-width as radius around the node (covers the outer side of the elbow and what is left past the
        # end of one of the two; inside it stays under both carriageways)
        P = (a.xy[ia] + b.xy[ib]) / 2
        R = float(max(a.hwv[ia], b.hwv[ib]))
        ang = np.linspace(0, 2 * np.pi, 33)
        ring = P + R * np.column_stack([np.cos(ang), np.sin(ang)])
        f_ = _fill(ring[:-1], lambda X, a_=a, b_=b: _blend_z(a_, b_, X), P)
        if f_ is not None:
            f_["join"] = (b, ib, a)
            out.append(f_)
    return out


def bored(f):
    """True for a corner fill of a junction inside a tunnel: the terrain is on top of the vault, not around the asphalt."""
    if "join" not in f:
        return False
    st, i, main = f["join"]
    return bool(st.free[st.tree.query(f["center"])[1]] == 2 and main.free[main.tree.query(f["center"])[1]] == 2)


def verge_conflicts(strokes, fillets):
    """Removes the verges that fall on asphalt: other roads, the road itself at hairpins, or corner fills."""
    from matplotlib.path import Path as MPath
    paths = [MPath(f["poly"]) for f in fillets]
    for st in strokes:
        radius = 1 / np.maximum(np.abs(st.k), 1e-4)
        for side in (1, -1):
            inner = (st.k * side) > 0
            maxw = np.where(inner, np.clip(0.8 * radius - st.hwv, 0.6, VERGE_W), VERGE_W)
            # free width per row: the verge is trimmed up to where another carriageway or a corner fill
            # starts (formerly it was removed entirely and a step down to the terrain was left at junctions)
            free = maxw.copy()
            prev = 0.0
            far = np.zeros(len(st.xy), bool)          # on a carriageway at another height (hairpin, overpass)
            for frac in (0.03, 0.08, 0.2, 0.35, 0.5, 0.65, 0.8, 1.0):
                o_ = side * (st.hwv + frac * maxw)
                pts = st.xy + o_[:, None] * st.left
                hit_any = np.zeros(len(st.xy), bool)
                for o in strokes:
                    d, j = o.tree.query(pts)
                    lat = np.abs(((pts - o.xy[j]) * o.left[j]).sum(1))
                    # 0.15 m outside the other carriageway (formerly 0.4: in a tight Y the verges of both cancelled out
                    # and a strip without a verge was left with a step down to the terrain)
                    hit = (lat < o.hwv[j] + 0.15) & (d < o.hwv[j] + 3) & o.keep[j]
                    if o is not st:
                        hit &= (o.free[j] != 2) | (st.free == 2)       # over a tunnel, the verge goes on
                    if o is st:
                        hit &= np.abs(j - np.arange(len(pts))) > 30
                    hit_any |= hit
                    far |= hit & (np.abs(o.z[j] - st.z) > 0.5)
                for pth, f in zip(paths, fillets):
                    m = np.linalg.norm(pts - f["center"], axis=1) < max(40, f.get("reach", 0) + 5)
                    if m.any():
                        hm = np.zeros(len(pts), bool)
                        hm[m] = pth.contains_points(pts[m], radius=0.5)
                        hit_any |= hm
                free = np.where(hit_any & (free >= maxw), prev * maxw * 0.85, free)
                prev = frac
            free = minimum_filter1d(free, 5, mode="nearest")
            st.verge_w[side] = free
            st.verge_skip[side] |= free < 0.35
            # next to a junction, where the verge is on asphalt at the same height (the other road or a fill), sunk verge
            # (verge_mesh sunk): covered by that asphalt, it covers the tip of the fill where its verge ends
            if fillets:
                dcf, _ = cKDTree(np.array([f["center"] for f in fillets])).query(st.xy)
                st.verge_sunk[side] |= (free < 0.35) & ~far & (dcf < 25)


# ------------------------------------------------------------------------------ road meshes
def L(x, y):
    """Local (east, north) -> KN5 (X, Z). AC uses Z towards the SOUTH (right-handed system): Z = -north."""
    return x - OX, OY - y


def W(X, Z):
    """KN5 (X, Z) -> local (east, north)."""
    return X + OX, OY - Z


CHUNK_ROWS = 150   # 300 m per mesh: AC culls meshes by their bounding sphere; short pieces = no disappearing


def chunked(idx):
    """Contiguous stretches of indices, split into pieces of CHUNK_ROWS rows (with one row of overlap)."""
    out = []
    for run in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1):
        if len(run) < 2:
            continue
        for a in range(0, len(run) - 1, CHUNK_ROWS):
            out.append(run[a:a + CHUNK_ROWS + 1])
    return out


def _cusp_cols(st, r, i0, f, Z, offs):
    """Edge columns of a carriageway grid (rows interpolated i0 + f from the rows r): single height at the
    inner vertices of tight corners (Stroke.cusp_z)."""
    f = np.asarray(f).reshape(-1)
    for side, c in ((1, int(np.argmax(offs))), (-1, int(np.argmin(offs)))):
        zc = st.cusp_z(side)[r]
        a, b = zc[i0], zc[i0 + 1]
        v = np.where(f < 1e-9, a, np.where(f > 1 - 1e-9, b, np.where(np.isfinite(a) & np.isfinite(b), a, np.nan)))
        Z[:, c] = np.where(np.isfinite(v), v, Z[:, c])
    return Z


def road_mesh(st, rows=None):
    """Carriageway: rows of surface.mesh_rows (every 1 m, the 2 m samples interpolated) and columns at the edges and wheel tracks, with the
    theoretical section (camber or the main road's plane at junctions) plus the surface irregularities (surface.py)."""
    base = np.array([-st.hw, -st.hw / 2, 0, st.hw / 2, st.hw])
    offs = surface.columns(st.hw)
    pieces = []
    mk = getattr(st, "mesh_keep", st.keep)
    idx = np.where(mk if rows is None else mk & rows)[0]
    if len(idx) < 2:
        return pieces
    for r in chunked(idx):
        Zb = st.z[r][:, None] + surface.section(st.e[r][:, None], base[None, :] * st.q[r][:, None])
        if st.zover is not None:
            Zb = np.where(np.isnan(st.zover[r]), Zb, st.zover[r])
        n = len(r)
        uu = surface.mesh_rows(st, st.s[r])
        i0 = np.minimum(np.floor(uu).astype(int), n - 2); f = (uu - i0)[:, None]
        lerp = lambda A: A[i0] * (1 - f) + A[i0 + 1] * f
        xy = lerp(st.xy[r]); left = lerp(st.left[r]); left /= np.linalg.norm(left, axis=1, keepdims=True)
        sf = lerp(st.s[r][:, None])[:, 0]; fade = lerp(st.surf_fade[r][:, None])[:, 0]
        qf = lerp(st.q[r][:, None])[:, 0]                        # lateral scale per row (variable width)
        Zf = lerp(Zb)
        Z = np.stack([np.interp(offs, base, row) for row in Zf]) + surface.displacement(st, sf, offs, fade)
        Z = _cusp_cols(st, r, i0, f, Z, offs)
        m, nc = len(uu), len(offs)
        P = np.zeros((m, nc, 3)); UV = np.zeros((m, nc, 2))
        EL, ER = lerp(st.edge_xy(1)[r]), lerp(st.edge_xy(-1)[r])      # edges without loops in tight curves
        for c, o in enumerate(offs):
            q_ = xy + (abs(o) / st.hw) * ((EL if o > 0 else ER) - xy)
            P[:, c, 0], P[:, c, 2] = L(q_[:, 0], q_[:, 1])
            P[:, c, 1] = Z[:, c]
            UV[:, c, 0] = (o + st.hw) / (2 * st.hw)
            UV[:, c, 1] = sf / DASH
        pos = P.reshape(-1, 3); uv = UV.reshape(-1, 2)
        pieces.append((pos, uv, orient_up(pos, strip_tris(m, nc))))
    return pieces


def road_grid(st):
    """Full carriageway grid by contiguous stretches: [(s (m,), offs (nc,), P (m, nc, 3) in the KN5)].
    Same interpolation as road_mesh: the decals (decals.py) reuse its exact vertices."""
    base = np.array([-st.hw, -st.hw / 2, 0, st.hw / 2, st.hw])
    offs = surface.columns(st.hw)
    out = []
    idx = np.where(st.keep)[0]
    for r in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1):
        if len(r) < 2:
            continue
        Zb = st.z[r][:, None] + surface.section(st.e[r][:, None], base[None, :] * st.q[r][:, None])
        if st.zover is not None:
            Zb = np.where(np.isnan(st.zover[r]), Zb, st.zover[r])
        n = len(r)
        uu = surface.mesh_rows(st, st.s[r])
        i0 = np.minimum(np.floor(uu).astype(int), n - 2); f = (uu - i0)[:, None]
        lerp = lambda A: A[i0] * (1 - f) + A[i0 + 1] * f
        xy = lerp(st.xy[r]); left = lerp(st.left[r]); left /= np.linalg.norm(left, axis=1, keepdims=True)
        sf = lerp(st.s[r][:, None])[:, 0]; fade = lerp(st.surf_fade[r][:, None])[:, 0]
        qf = lerp(st.q[r][:, None])[:, 0]                        # lateral scale per row (variable width)
        Z = np.stack([np.interp(offs, base, row) for row in lerp(Zb)]) + surface.displacement(st, sf, offs, fade)
        Z = _cusp_cols(st, r, i0, f, Z, offs)
        P = np.zeros((len(uu), len(offs), 3))
        EL, ER = lerp(st.edge_xy(1)[r]), lerp(st.edge_xy(-1)[r])      # the same vertices as road_mesh
        for c, o in enumerate(offs):
            q_ = xy + (abs(o) / st.hw) * ((EL if o > 0 else ER) - xy)
            P[:, c, 0], P[:, c, 2] = L(q_[:, 0], q_[:, 1])
            P[:, c, 1] = Z[:, c]
        out.append((sf, offs, P, fade))
    return out


VERGE_SUNK = 0.04    # m below the normal height of the sunk verge at junctions


def verge_mesh(st, side, sunk=False):
    """Verge on one side of the road. sunk=True: that of the rows where that side still runs inside another carriageway
    (verge_sunk), VERGE_SUNK lower: it is covered by the other road's asphalt and by the fills, and shows only at
    the tip of the fill, where its verge ends and there used to be nothing (the terrain, on a 2.5 m grid, was up to
    45 cm below the edge)."""
    radius = 1 / np.maximum(np.abs(st.k), 1e-4)
    inner = (st.k * side) > 0
    maxw = np.where(inner, np.clip(0.8 * radius - st.hwv, 0.6, VERGE_W), VERGE_W)
    if sunk:
        sk = st.verge_sunk[side]
        sk = sk | np.r_[False, sk[:-1]] | np.r_[sk[1:], False]      # one more row: joins up with the normal verge
        ok = st.keep & sk & ~st.no_verge
    else:
        maxw = np.minimum(maxw, st.verge_w[side])
        ok = st.keep & ~st.verge_skip[side] & ~st.no_verge
    wg = getattr(st, "verge_wedge", {}).get(side)
    if wg is not None:          # wedge_verges: the normal one keeps its first and last row (they join up), the sunk none
        ok = ok & ~(wg if sunk else wg & np.r_[False, wg[:-1]] & np.r_[wg[1:], False])
    idx = np.where(ok)[0]
    out = []
    if len(idx) < 2:
        return out
    E_all, V_all = st.edge_xy(side), st.edge_xy(side, maxw)        # edge and outer edge without loops (untangle)
    for run in chunked(idx):
        widths = [np.zeros(len(run)), np.minimum(0.5, maxw[run] * 0.5), maxw[run]]
        drops = [0.0, -VERGE_DROP * widths[1] / VERGE_W, -VERGE_DROP * maxw[run] / VERGE_W]
        E_, V_ = E_all[run], V_all[run]
        if sunk:
            drops = [d_ - VERGE_SUNK for d_ in drops]
        V = np.zeros((len(run), 3, 3)); U = np.zeros((len(run), 3, 2))
        edge_z = st.edge_z(run, side)
        # the verge edge follows the deformed edge of the carriageway (no step)
        d_edge = surface.displacement(st, st.s[run], np.array([side * st.hw]), st.surf_fade[run])[:, 0]
        zc = st.cusp_z(side)[run]                    # inner vertex of a tight corner: the carriageway's height
        cz = np.isfinite(zc)
        edge_z = np.where(cz, zc - d_edge, edge_z)
        for c, (ww, dz) in enumerate(zip(widths, drops)):
            dz = dz + d_edge * (1.0, 0.5, 0.0)[c]
            q_ = E_ + (ww / np.maximum(maxw[run], 1e-6))[:, None] * (V_ - E_)
            V[:, c, 0], V[:, c, 2] = L(q_[:, 0], q_[:, 1])
            V[:, c, 1] = edge_z + dz
            U[:, c, 0] = (st.hwv[run] + ww) / 4.0
            U[:, c, 1] = st.s[run] / 4.0
        vp = V.reshape(-1, 3)
        out.append((vp, U.reshape(-1, 2), orient_up(vp, strip_tris(len(run), 3))))
    return out


def sink_fills(strokes, fillets):
    """Corner fills under the finished carriageways: their heights (_blend_z) are those of the theoretical surface, and
    the carriageway meshes then get their irregularities (surface.displacement, a few cm), so where the asphalt dips the
    fill, only FILL_SINK under it, showed through as grey shards over the edge line (a junction of Mijares). Lowers
    each vertex of a fill that lies on a carriageway to FILL_SINK + 1 cm under its final surface. Returns the vertices
    lowered."""
    n = 0
    for f in fillets:
        if "mesh" not in f:
            continue
        pts, zs, tri = f["mesh"]
        pts = np.asarray(pts, float); zs = np.array(zs, float)
        reach = max(40, f.get("reach", 0) + 10)
        for o in strokes:
            if np.min(np.linalg.norm(o.xy - f["center"], axis=1)) > reach:
                continue
            _d, j = o.tree.query(pts)
            rel = pts - o.xy[j]
            la = (rel * o.left[j]).sum(1); al = (rel * o.t[j]).sum(1)
            ins = (np.abs(la) < o.hwv[j]) & o.keep[j] & (o.free[j] == 0)
            ins &= ~(((j == 0) & (al < 0)) | ((j == len(o.xy) - 1) & (al > 0)))
            for ii in np.array_split(np.flatnonzero(ins), max(1, int(np.ceil(ins.sum() / 400)))):
                if not len(ii):
                    continue
                jj = j[ii]
                j2, w = _along(o, jj, al[ii])
                z = o.lat_z(jj, la[ii]) * (1 - w) + o.lat_z(j2, la[ii]) * w
                D = surface.displacement(o, o.s[jj] + al[ii], la[ii] * o.hw / o.hwv[jj], o.surf_fade[jj])
                z = z + D[np.arange(len(ii)), np.arange(len(ii))] - FILL_SINK - 0.01
                n += int((zs[ii] > z).sum())
                zs[ii] = np.minimum(zs[ii], z)
        f["mesh"] = (pts, zs, tri)
    return n


WEDGE_DROP = 1.5     # m: a lower carriageway up to this much below the edge gets a wedge verge down to it
WEDGE_TUCK = 0.4     # m the wedge verge goes on under the lower carriageway


def wedge_verges(strokes, fillets):
    """Verge between the edge of a carriageway and a LOWER one (or a corner fill) that runs within VERGE_W of it: an
    acute junction, where the two edges close in at different heights. The normal verge is trimmed there (or
    skipped), and the sunk one went from this edge down across the lower asphalt: where the lower one was more than
    VERGE_SUNK below, it stood up to 20 cm above it; and where the height difference was over 0.5 m there was no verge
    at all, and the higher edge stood up to 0.9 m above the terrain between them (a junction of Mijares). This one goes
    from the edge (column 0) straight to the edge of the lower carriageway (column 1, just under it) and WEDGE_TUCK m
    on under it (column 2): a slope that closes the gap and never stands above the other asphalt. Sets st.verge_wedge
    (rows that the normal and the sunk verge leave out). Returns [(name, pos, tris)] (not draped: they lie on
    carriageways, not on the terrain)."""
    from matplotlib.path import Path as MPath
    fz = []
    for f in fillets:
        if "mesh" in f:
            fz.append((f, MPath(f["poly"]), cKDTree(f["mesh"][0])))
    offs = np.arange(0.0, 2 * VERGE_W + 1e-6, 0.05)          # up to 2 VERGE_W: the end rows of a wedge
    out = []
    for st in strokes:
        st.verge_wedge = {+1: np.zeros(len(st.xy), bool), -1: np.zeros(len(st.xy), bool)}
        radius = 1 / np.maximum(np.abs(st.k), 1e-4)
        for side in (1, -1):
            inner = (st.k * side) > 0
            maxw = np.where(inner, np.clip(0.8 * radius - st.hwv, 0.6, VERGE_W), VERGE_W)
            cand = np.flatnonzero(st.keep & ~st.no_verge & (st.verge_w[side] < maxw - 0.05) & (st.free == 0))
            if not len(cand):
                continue
            E_all = st.edge_xy(side)
            E = E_all[cand]
            nrm = side * st.left[cand]
            Q = E[:, None, :] + offs[None, :, None] * nrm[:, None, :]          # (rows, offsets, 2)
            QQ = Q.reshape(-1, 2)
            zhit = np.full(len(QQ), np.nan)                                   # height of the other carriageway there
            for o in strokes:
                lo, hi = o.xy.min(0) - o.hwv.max() - 1, o.xy.max(0) + o.hwv.max() + 1
                m = np.all((QQ >= lo) & (QQ <= hi), 1)
                if not m.any():
                    continue
                q = QQ[m]
                d, j = o.tree.query(q)
                rel = q - o.xy[j]
                la = (rel * o.left[j]).sum(1); al = (rel * o.t[j]).sum(1)
                ins = (np.abs(la) < o.hwv[j]) & o.keep[j] & (o.free[j] == 0)
                ins &= ~(((j == 0) & (al < 0)) | ((j == len(o.xy) - 1) & (al > 0)))     # past an end
                if o is st:
                    rr = np.repeat(cand, len(offs))[m]
                    ins &= np.abs(j - rr) > 30
                if not ins.any():
                    continue
                z = np.full(len(q), np.nan)
                z[ins] = o.lat_z(j[ins], np.clip(la[ins], -o.hwv[j[ins]], o.hwv[j[ins]]))
                zz = zhit[m]
                zhit[m] = np.where(np.isnan(zz), z, np.fmin(zz, z))
            for f, pth, tr in fz:
                m = np.linalg.norm(QQ - f["center"], axis=1) < max(40, f.get("reach", 0) + 5)
                if not m.any():
                    continue
                ins = np.zeros(len(QQ), bool)
                ins[m] = pth.contains_points(QQ[m])
                if not ins.any():
                    continue
                dk, jk = tr.query(QQ[ins], k=3); wk = 1 / (dk + 0.05) ** 2
                z = (wk * f["mesh"][1][jk]).sum(1) / wk.sum(1)
                zhit[ins] = np.fmin(zhit[ins], z)
            zhit = zhit.reshape(len(cand), len(offs))
            hit = np.isfinite(zhit)
            first = np.where(hit.any(1), np.argmax(hit, 1), -1)
            # the edge as the verge has it (the deformed edge of the carriageway, inner vertex of tight corners)
            d_edge = surface.displacement(st, st.s[cand], np.array([side * st.hw]), st.surf_fade[cand])[:, 0]
            zc = st.cusp_z(side)[cand]
            ze = np.where(np.isfinite(zc), zc, st.edge_z(cand, side) + d_edge)
            ok = first >= 0
            k = np.clip(first, 0, len(offs) - 1)
            g = offs[k]
            z1 = zhit[np.arange(len(cand)), k]
            ok &= (z1 < ze - VERGE_SUNK) & (z1 > ze - WEDGE_DROP)
            # within the verge width; and one row more at each end, wherever the lower one is (the trimmed verge there
            # can be narrower still, and the wedge has to reach it)
            core = ok & (g <= maxw[cand])
            nxt = np.zeros(len(cand), bool)
            pos = {r: i for i, r in enumerate(cand)}
            for i in np.flatnonzero(core):
                for r2 in (cand[i] - 1, cand[i] + 1):
                    i2 = pos.get(r2)
                    if i2 is not None and ok[i2]:
                        nxt[i2] = True
            ok = core | nxt
            # under the other carriageway WEDGE_TUCK m further on (its height there, or the slope carried on)
            k2 = np.clip(first + int(round(WEDGE_TUCK / 0.05)), 0, len(offs) - 1)
            z2 = zhit[np.arange(len(cand)), k2]
            z2 = np.where(np.isfinite(z2), z2, z1) - 0.04
            rows = cand[ok]
            if len(rows) < 2:
                continue
            st.verge_wedge[side][rows] = True
            gi = dict(zip(cand[ok], np.c_[g[ok], z1[ok], z2[ok], ze[ok]]))
            for pi, run in enumerate(chunked(rows)):
                V = np.zeros((len(run), 3, 3))
                for i_, r in enumerate(run):
                    g_, z1_, z2_, ze_ = gi[r]
                    e_ = E_all[r]; n_ = side * st.left[r]
                    for c, (w_, z_) in enumerate(((0.0, ze_), (max(g_, 0.02), z1_ - 0.02),
                                                  (max(g_, 0.02) + WEDGE_TUCK, z2_))):
                        X_, Z_ = L(*(e_ + w_ * n_))
                        V[i_, c] = (X_, z_, Z_)
                vp_ = V.reshape(-1, 3)
                out.append((f"1GRASS_verge_wedge_{st.id}_{'L' if side > 0 else 'R'}{pi}", vp_,
                            orient_up(vp_, strip_tris(len(run), 3))))
    return out


VERGE_COVER = 0.04   # m the outer edge of the verge sits above the terrain


def drape_verge(p, tz, cover=VERGE_COVER):
    """Verge (rows of 3 columns: asphalt edge, 0.5 m, width) resting on the finished terrain: the inner edge
    stays on the asphalt and the outer one VERGE_COVER above the terrain (the middle column on the line between the
    two and never below the terrain). With the design height, where the terrain mixes the slopes of two roads at
    different heights (junction corners) the outer edge hung up to 1 m above it."""
    P = np.asarray(p, float).reshape(-1, 3, 3).copy()
    x, y = W(P[:, :, 0], P[:, :, 2])
    h = tz(x, y)
    zin = P[:, 0, 1]
    zo = np.where(np.isfinite(h[:, 2]), h[:, 2] + cover, P[:, 2, 1])
    w1 = np.hypot(P[:, 1, 0] - P[:, 0, 0], P[:, 1, 2] - P[:, 0, 2])
    w2 = np.hypot(P[:, 2, 0] - P[:, 0, 0], P[:, 2, 2] - P[:, 0, 2])
    zm = zin + (zo - zin) * w1 / np.maximum(w2, 1e-6)
    zm = np.where(np.isfinite(h[:, 1]), np.maximum(zm, h[:, 1] + cover), zm)
    P[:, 1, 1] = zm; P[:, 2, 1] = zo
    return P.reshape(-1, 3)


VERGE_ROUGH = 0.35   # m the terrain may stray from the straight section of the verge before the verge is narrowed
VERGE_MIN_W = 0.5    # m narrowest verge (it still covers the edge of the asphalt, whose terrain is sunk)
VERGE_TOL = 0.02     # m the outer edge may stray from the terrain between two of its vertices
VERGE_STEP = 0.25    # m shortest piece of outer edge when it is split to follow the terrain
SKIRT_DEPTH = 0.10   # m the skirt under the outer edge goes into the terrain


def narrow_verge(p, tz, cover=VERGE_COVER, rough=VERGE_ROUGH):
    """Narrows the verge (rows of 3 columns) where the terrain under it is too rough for a plane strip: on a rocky
    hillside a 4 m verge hid the rocks under a smooth sheet whose edge crossed them, up to 3 m above the terrain. Each
    row keeps the widest width whose straight section (asphalt edge -> terrain at the outer edge) stays within `rough`
    of the terrain, never under VERGE_MIN_W; along the road the width only changes gradually."""
    P = np.asarray(p, float).reshape(-1, 3, 3).copy()
    E, V = P[:, 0], P[:, 2]
    w0 = np.hypot(V[:, 0] - E[:, 0], V[:, 2] - E[:, 2])
    if not len(P) or w0.max() <= VERGE_MIN_W:
        return P.reshape(-1, 3)
    fr = (0.25, 0.5, 0.75, 1.0)
    best = np.minimum(w0, VERGE_MIN_W)
    found = np.zeros(len(P), bool)
    for f in (1.0, 0.8, 0.65, 0.5, 0.38, 0.28, 0.2, 0.14):
        w = np.clip(w0 * f, np.minimum(w0, VERGE_MIN_W), None)
        h = np.stack([tz(*W(E[:, 0] + (V[:, 0] - E[:, 0]) * (w * t / np.maximum(w0, 1e-6)),
                            E[:, 2] + (V[:, 2] - E[:, 2]) * (w * t / np.maximum(w0, 1e-6)))) for t in fr], 1)
        zo = h[:, -1] + cover
        line = E[:, 1:2] + (zo - E[:, 1])[:, None] * np.array(fr)[None]
        dev = np.nanmax(np.abs(h[:, :-1] - line[:, :-1]), 1)
        ok = ~found & (~np.isfinite(dev) | (dev <= rough))
        best[ok] = w[ok]; found |= ok
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    best = uniform_filter1d(minimum_filter1d(best, 5, mode="nearest"), 3, mode="nearest")   # never wider than a row allows
    if np.all(best >= w0 - 1e-6):
        return P.reshape(-1, 3)
    k = (best / np.maximum(w0, 1e-6))[:, None]
    wm = np.hypot(P[:, 1, 0] - E[:, 0], P[:, 1, 2] - E[:, 2])
    km = (np.minimum(wm, best * 0.5) / np.maximum(w0, 1e-6))[:, None]
    P[:, 2, [0, 2]] = E[:, [0, 2]] + (V[:, [0, 2]] - E[:, [0, 2]]) * k
    P[:, 1, [0, 2]] = E[:, [0, 2]] + (V[:, [0, 2]] - E[:, [0, 2]]) * km
    return P.reshape(-1, 3)


def densify_verge(p, tz, tol=VERGE_TOL, step=VERGE_STEP):
    """Adds rows to a verge (rows of 3 columns, an open strip) where the terrain between two of them strays more than
    `tol` from the straight outer edge: its vertices every ~2 m were laid on the terrain, but between them the edge
    hung over the dips of a rough hillside, up to 3 m. The new rows are halfway between the old ones (the inner
    column stays on the chord of the asphalt edge, like the carriageway mesh); drape_verge then lays them."""
    P = np.asarray(p, float).reshape(-1, 3, 3)
    for _ in range(5):
        if len(P) < 2:
            break
        O = P[:, 2]
        seg = np.hypot(*(O[1:, [0, 2]] - O[:-1, [0, 2]]).T)
        g0 = tz(*W(O[:, 0], O[:, 2]))
        dev = np.zeros(len(P) - 1)
        for t in (0.25, 0.5, 0.75):
            q = O[:-1] * (1 - t) + O[1:] * t
            dev = np.maximum(dev, np.nan_to_num(np.abs(tz(*W(q[:, 0], q[:, 2])) - (g0[:-1] * (1 - t) + g0[1:] * t))))
        cut = np.flatnonzero((dev > tol) & (seg > step))
        if not len(cut):
            break
        P = np.insert(P, cut + 1, (P[cut] + P[cut + 1]) / 2, axis=0)
    return P.reshape(-1, 3)


def verge_skirt(p, tz, depth=SKIRT_DEPTH):
    """Short vertical skirt from the outer edge of a draped verge (which sits VERGE_COVER above the terrain, so as
    not to flicker with it) down to `depth` under the terrain: without it the 4 cm step showed as a gap with a shadow
    under it on bare ground, which has no grass to hide it. Visual only (no physics); its normals point up, so it is
    lit like the ground. Returns (pos, tris, normals) or None."""
    P = np.asarray(p, float).reshape(-1, 3, 3)
    if len(P) < 2:
        return None
    O = P[:, 2]
    h = tz(*W(O[:, 0], O[:, 2]))
    B = O.copy()
    B[:, 1] = np.where(np.isfinite(h), np.minimum(h, O[:, 1] - VERGE_COVER), O[:, 1] - VERGE_COVER) - depth
    pos = np.vstack([O, B]); n = len(O)
    i = np.arange(n - 1)
    tris = np.vstack([np.column_stack([i, i + 1, n + i]), np.column_stack([i + 1, n + i + 1, n + i])])
    out = O - P[:, 1]; out[:, 1] = 0
    a, b, c = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    fn = np.cross(b - a, c - a)
    o_ = out[np.r_[i, i]]
    flip = (fn * o_).sum(1) < 0                       # front face outwards, towards whoever looks at it
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return pos, tris, np.tile([0.0, 1.0, 0.0], (len(pos), 1))


def fillet_mesh(fillets):
    pos, tris = [], []
    for f in fillets:
        base = len(pos)
        pts, zs, tri = f["mesh"]
        for (x, y), z in zip(pts, zs):
            pos.append([*L(x, y), z])
        tris += (np.asarray(tri) + base).tolist()
    if not pos:
        return None
    P = np.array(pos, float)[:, [0, 2, 1]]   # (east, north, height) -> KN5 (X, Y, Z)
    return P, P[:, [0, 2]] / 6.0, orient_up(P, np.array(tris))


def mapend_meshes(st, end_i):
    """Turning pad and concrete barrier at the end of a road at the edge of the map."""
    t = st.t[end_i] * (1 if end_i == len(st.xy) - 1 else -1)   # outwards
    left = np.array([-t[1], t[0]])
    p = st.xy[end_i]; z0 = st.z[end_i]
    back = st.xy[max(0, end_i - 10)] if end_i > 0 else st.xy[min(len(st.xy) - 1, 10)]
    grade = (z0 - st.z[max(0, end_i - 10)] if end_i > 0 else z0 - st.z[min(len(st.xy) - 1, 10)]) / (np.linalg.norm(p - back) + 1e-6)
    R = st.hwv[end_i] + TURN_PAD
    c = p - t * (R * 0.4)
    ang = np.linspace(0, 2 * np.pi, 33)[:-1]
    ring = c + R * np.column_stack([np.cos(ang), np.sin(ang)])
    def zf(q):
        return z0 + grade * np.dot(q - p, t) - 0.02
    pos = [[*L(*c), zf(c)]] + [[*L(*q), zf(q)] for q in ring]
    tris = [[0, 1 + i, 1 + (i + 1) % 32] for i in range(32)]
    P = np.array(pos)[:, [0, 2, 1]]
    pad = (P, P[:, [0, 2]] / 6.0, orient_up(P, np.array(tris)))
    # barrier: 140° arc ahead, 0.8 m high
    a0 = np.arctan2(t[1], t[0])
    arc = np.linspace(a0 - np.radians(70), a0 + np.radians(70), 15)
    wall_pos, wall_tris = [], []
    for i, a in enumerate(arc):
        q = c + (R + 0.3) * np.array([np.cos(a), np.sin(a)])
        zq = zf(q)
        for dz in (-0.3, 0.8):
            wall_pos.append([*L(*q), zq + dz])
    nv = len(wall_pos)
    for i in range(len(arc) - 1):
        a, b = 2 * i, 2 * i + 2
        wall_tris += [[a, a + 1, b], [b, a + 1, b + 1]]                         # face 1
        wall_tris += [[nv + a, nv + b, nv + a + 1], [nv + b, nv + b + 1, nv + a + 1]]  # face 2 (own vertices)
    W = np.array(wall_pos)[:, [0, 2, 1]]
    W = np.vstack([W, W])
    uvw = np.column_stack([np.arange(len(W)) // 2 * 0.5, (np.arange(len(W)) % 2) * 1.0])
    return pad, (W, uvw, np.array(wall_tris))


# ------------------------------------------------------------------------------ terrain
SHOULDER_REACH = 60.0     # m from the centreline up to where the terrain adapts to the road
MAX_SIDE_SLOPE = 0.22     # target cross slope of the embankment outside the ditch (flat ground)
# SIDE_FOLLOW (config, 0 = off): the terrain next to the road keeps the natural slope and only the height difference
# between the road and the natural ground at the end of the verge fades out with distance (before: it blended with the
# horizontal plane of the road level, which on a hillside left a flat ledge of tens of metres: no drop-off, no steep flank)
SIDE_FOLLOW = bool(getattr(M.C, "SIDE_FOLLOW", True))


def TERRAIN_DROP(rel):
    """Drop of the terrain under the green verge relative to the carriageway edge (6 cm below the verge mesh: where
    there is no verge, e.g. at junctions, the jump on leaving the asphalt is minimal)."""
    return 0.08 + VERGE_DROP * np.clip(rel, 0, VERGE_W) / VERGE_W


def cols_z(zc, h_w, lat):
    """Height of the real surface at the lateral position lat (clipped to ± h_w) from its 5 columns (zc[..., 5]
    at -1, -½, 0, ½, 1 × h_w)."""
    zc = np.asarray(zc, float)
    u = np.clip(np.asarray(lat, float) / np.maximum(h_w, 1e-6), -1, 1) * 2 + 2
    i0 = np.clip(np.floor(u).astype(int), 0, 3); f = u - i0
    a = np.take_along_axis(zc, i0[..., None], -1)[..., 0]; b = np.take_along_axis(zc, i0[..., None] + 1, -1)[..., 0]
    return a * (1 - f) + b * f


def shoulder_z(z_r, h_w, rel, e=0.0, lat=0.0, zc=None):
    """Terrain height next to the carriageway: 0.25 m below the asphalt (rel < 0) and, from the edge, TERRAIN_DROP below it
    (under the gentle ditch up to VERGE_W). Formerly it dropped 0.25 m up to 0.5 m outside the edge: where there is no
    verge (junctions) a 25 cm step was left on leaving the asphalt.
    e, lat: superelevation of the nearest centreline point and signed lateral distance (to know which edge it is).
    zc: real heights of the row at its 5 columns (with the join plane zover): with them, each edge at its own height."""
    side = np.where(np.asarray(lat) >= 0, 1.0, -1.0)
    if zc is not None:
        z_edge = cols_z(zc, h_w, side * h_w)
        z = z_edge - TERRAIN_DROP(rel)
        under = cols_z(zc, h_w, lat) - (0.08 + 0.17 * np.clip(-np.asarray(rel) / 1.5, 0, 1))
        return np.where(rel < 0.0, under, z)
    z_edge = z_r + surface.section(e, side * h_w)
    z = z_edge - TERRAIN_DROP(rel)
    # under the asphalt: 0.25 m, except in the last 1.5 m before the edge (from 0.08 to 0.25): with the 2.5-5 m grid, the
    # inner vertex at 0.25 m dragged the edge terrain 20 cm down where there is no verge to cover it
    under = z_r + surface.section(e, np.clip(lat, -h_w, h_w)) - (0.08 + 0.17 * np.clip(-np.asarray(rel) / 1.5, 0, 1))
    return np.where(rel < 0.0, under, z)


def terrain_sampler(tiles, holes=None):
    """Exact height of the terrain mesh (same triangulation as strip_tris) in local coordinates. With holes
    (structures.portal_holes), NaN in the removed cells."""
    lut = {(int(round(tx)), int(round(ty))): (res, H) for tx, ty, res, X, Y, H in tiles}
    def f(x, y):
        x = np.asarray(x, float); y = np.asarray(y, float)
        shp = x.shape; x = x.ravel(); y = y.ravel()
        out = np.full(len(x), np.nan)
        tx = (np.floor(x / 250) * 250).astype(int); ty = (np.floor(y / 250) * 250).astype(int)
        key = tx.astype(np.int64) * 1_000_003 + ty
        order = np.argsort(key, kind="stable")
        for grp in np.split(order, np.flatnonzero(np.diff(key[order])) + 1):
            if not len(grp):
                continue
            k_ = (int(tx[grp[0]]), int(ty[grp[0]]))
            if k_ not in lut:
                continue
            res, H = lut[k_]
            n = H.shape[0]
            u = (x[grp] - k_[0]) / res; v = (y[grp] - k_[1]) / res
            j = np.clip(np.floor(u).astype(int), 0, n - 2); i = np.clip(np.floor(v).astype(int), 0, n - 2)
            fu = u - j; fv = v - i
            a, b, c, d = H[i, j], H[i, j + 1], H[i + 1, j], H[i + 1, j + 1]
            out[grp] = np.where(fu + fv <= 1, a + (b - a) * fu + (c - a) * fv,
                                d + (c - d) * (1 - fu) + (b - d) * (1 - fv))
            if holes is not None and k_ in holes:
                out[grp] = np.where(holes[k_][i, j], np.nan, out[grp])
        return out.reshape(shp)
    return f


def build_terrain(sample, ext, strokes, fillets=(), shore=None, aprons=(), rock=None, steps=()):
    """250 m tiles with resolution by distance to the roads, adapted to the grade lines. rock: rocks.Mask, for the rugged
    hillsides away from the roads (relief.py); None = the smoothed DEM everywhere. steps: points (n, 2) of the steps of
    the viewpoints, which need a fine grid."""
    import slopes
    strokes = [*strokes, *ramps.all_lanes(strokes)]          # the ramps of the split accesses count as roads
    def eff_z(st):
        # centreline height equivalent to the real surface: at joins, the main road's plane (zover) by
        # columns; outside them, the own grade line
        if st.zover is None:
            return st.z
        offs = np.array([-1, -0.5, 0, 0.5, 1])[None, :] * st.hwv[:, None]
        Zb = st.z[:, None] + surface.section(st.e[:, None], offs)
        Zb = np.where(np.isnan(st.zover), Zb, st.zover)
        return np.min(Zb + CROWN * np.abs(offs), axis=1)
    def cols(st):
        # real height of the surface at its 5 columns: at a join the main road's plane tilts the secondary
        # sideways and with a single centreline height (the minimum) the high edge stood up to 0.6 m above the terrain
        offs = np.array([-1, -0.5, 0, 0.5, 1])[None, :] * st.hwv[:, None]
        Zb = st.z[:, None] + surface.section(st.e[:, None], offs)
        return Zb if st.zover is None else np.where(np.isnan(st.zover), Zb, st.zover)
    # only the samples that are meshed: the trimmed stretch of a secondary inside the main road does not exist
    # as carriageway and its own (lower) grade line sank the terrain around the junction
    keep = np.concatenate([st.keep for st in strokes])
    xy = np.vstack([st.xy for st in strokes])[keep]
    zr = np.concatenate([eff_z(st) for st in strokes])[keep]
    zc = np.vstack([cols(st) for st in strokes])[keep]
    hw = np.concatenate([st.hwv for st in strokes])[keep]
    lf = np.vstack([st.left for st in strokes])[keep]
    ee = np.concatenate([st.e for st in strokes])[keep]
    # bridges and tunnels (structures.py): their rows do not adapt the terrain. Under a deck the natural terrain stays
    # (with the abutments' earth cones) below the bottom of the deck; over a tunnel, the natural one, which
    # covers the tube. The other rules only see the normal rows.
    fr_all = np.concatenate([st.free for st in strokes])[keep]
    zb_all = np.concatenate([st.zb for st in strokes])[keep]
    wf_all = np.concatenate([np.where(st.free == 2, SX.tunnel_width(st), st.hwv + SX.CORNICE["viaduct"] + SX.PARAPET_T + 0.3)
                             for st in strokes])[keep]
    tree_all = cKDTree(xy)
    has_free = bool((fr_all > 0).any())
    # first / last row of each free stretch (-1 / +1): there only the points on the inner side of the portal
    # or abutment count (otherwise the natural hillside covered the carriageway continuing outside: cutting, gallery next to the tunnel)
    def _ends(st):
        f = st.free > 0
        e = np.zeros(len(f), np.int8)
        e[f & ~np.r_[False, f[:-1]]] = -1
        e[f & ~np.r_[f[1:], False]] = 1
        return e
    end_all = np.concatenate([_ends(st) for st in strokes])[keep]
    t_all = np.vstack([st.t for st in strokes])[keep]
    nf = fr_all == 0
    xy_all = xy
    keep_n = [st.keep & (st.free == 0) for st in strokes]
    xy, zr, hw, lf, ee, zc = xy[nf], zr[nf], hw[nf], lf[nf], ee[nf], zc[nf]
    # walls (slopes.detect_walls): distance from the edge to the face and whether it is a retaining wall, per side
    def wall_arr(side, up):
        return np.concatenate([(st.wall_up[side] if up else st.wall[side]) if hasattr(st, "wall")
                               else (np.zeros(len(st.xy), bool) if up else np.full(len(st.xy), np.nan))
                               for st in strokes])[keep][nf]
    woL, woR, wuL, wuR = wall_arr(1, False), wall_arr(-1, False), wall_arr(1, True), wall_arr(-1, True)
    whL = np.concatenate([st.wall_h[1] if hasattr(st, "wall_h") else np.zeros(len(st.xy)) for st in strokes])[keep][nf]
    wkL, wkR = (np.concatenate([st.wall_rock[sd] if hasattr(st, "wall_rock") else np.zeros(len(st.xy), bool)
                                for st in strokes])[keep][nf] for sd in (1, -1))
    whR = np.concatenate([st.wall_h[-1] if hasattr(st, "wall_h") else np.zeros(len(st.xy)) for st in strokes])[keep][nf]
    wmask = np.isfinite(woL) | np.isfinite(woR)
    has_wall = bool(wmask.any())
    wtree = cKDTree(xy[wmask]) if has_wall else None
    # turning pads at the map ends (mapend_meshes): the terrain goes below
    pads = []
    for st in strokes:
        for kk, nd in enumerate(st.ends):
            if nd == "mapend":
                end_i = 0 if kk == 0 else len(st.xy) - 1
                t = st.t[end_i] * (1 if end_i == len(st.xy) - 1 else -1)
                p = st.xy[end_i]; z0 = st.z[end_i]
                back = st.xy[max(0, end_i - 10)] if end_i > 0 else st.xy[min(len(st.xy) - 1, 10)]
                zb_ = st.z[max(0, end_i - 10)] if end_i > 0 else st.z[min(len(st.xy) - 1, 10)]
                grade = (z0 - zb_) / (np.linalg.norm(p - back) + 1e-6)
                R = st.hwv[end_i] + TURN_PAD
                pads.append((p - t * (R * 0.4), R, p, t, z0, grade))
    tree = cKDTree(xy)
    from matplotlib.path import Path as _MP
    # free edges of the corner fills (fillet_edges): height of the asphalt edge
    fe = [(f["bnd"][f["edge"]["exposed"]], f["zb"][f["edge"]["exposed"]] + FILL_SINK) for f in list(fillets) + list(aprons)
          if "edge" in f]
    fe = [(a, b) for a, b in fe if len(a)]
    fe_tree = cKDTree(np.vstack([a for a, _ in fe])) if fe else None
    fe_z = np.concatenate([b for _, b in fe]) if fe else None
    # one tree per piece of ~50 m of road (to mix profiles where several meet). By pieces and not by whole
    # road: at a hairpin both arms are the same road and the nearest one hid the other (the slope of the
    # upper arm stuck out above the lower arm, up to 1.7 m at hairpins)
    stroke_trees = []
    base_i = 0
    CH = 25
    for st, kn in zip(strokes, keep_n):
        n_s = int(kn.sum())
        for c0 in range(0, n_s, CH):
            c1 = min(n_s, c0 + CH + 1)                   # one sample of overlap between pieces
            if c1 - c0 < 2 and c0 > 0:
                continue
            sxy = xy[base_i + c0:base_i + c1]
            stroke_trees.append(((*sxy.min(0), *sxy.max(0)), cKDTree(sxy), base_i + c0, c1 - c0))
        base_i += n_s
    # junctions: 2.5 m tiles so the terrain closely follows the edges where there is no verge
    nodes_xy = {n["id"]: (n["x"], n["y"]) for n in NET["nodes"]}
    jpts = np.array([nodes_xy[nd] for st in strokes for nd in st.ends if isinstance(nd, int)]).reshape(-1, 2)
    x0, y0, x1, y1 = ext
    x0, y0 = np.ceil(x0 / 250) * 250, np.ceil(y0 / 250) * 250
    x1, y1 = np.floor(x1 / 250) * 250, np.floor(y1 / 250) * 250
    nat = sample
    if rock is not None:
        nat = relief.Rugged(sample, xy_all, np.concatenate([st.hwv for st in strokes])[keep], rock, shore)
    plan = []
    for ty in np.arange(y0, y1, 250):
        for tx in np.arange(x0, x1, 250):
            cx, cy = tx + 125, ty + 125
            if not corridor.kept(tx // 1000, ty // 1000):
                continue                                         # beyond the cut of the corridor: the horizon ring
            d, _ = tree_all.query([cx, cy])
            d -= 177
            inside = -50 < cx < WIN["w"] + 50 and -50 < cy < WIN["h"] + 50
            dj = np.min(np.hypot(jpts[:, 0] - cx, jpts[:, 1] - cy)) if len(jpts) else 1e9
            res = 2.5 if dj < 200 else 5.0 if d < 60 else 10.0 if d < 700 else (20.0 if inside else 40.0)
            if res > 5.0 and shore is not None and shore.query([cx, cy])[0] < 177 + 30:
                # lake shore (water.py): fine; in the far background of corridor mode, 10 m
                res = 10.0 if corridor.ON and d > corridor.MID else 5.0
            if has_wall and wtree.query([cx, cy])[0] < 180:
                res = 2.5                                    # walls: fine grid so the step stays behind them
            if len(steps) and np.min(np.hypot(steps[:, 0] - cx, steps[:, 1] - cy)) < 180:
                res = 2.5                                    # and those of the viewpoints between two arms of a hairpin
            if corridor.ON and res == 20.0 and d > corridor.MID:
                res = 40.0                                   # corridor mode: cheap background far from the stretch
            plan.append((tx, ty, res, d))
    if rock is not None:
        n0 = sum((int(250 / p[2]) + 1) ** 2 for p in plan)
        fine = nat.fine([p[:3] for p in plan])
        plan = [(tx, ty, relief.FINE_RES if (tx, ty) in fine else res, d) for tx, ty, res, d in plan]
        n1 = sum((int(250 / p[2]) + 1) ** 2 for p in plan)
        log(f"relief: {len(fine)} tiles of rock with a {relief.FINE_RES:.0f} m mesh; terrain vertices {n0 / 1e6:.2f} -> "
            f"{n1 / 1e6:.2f} M")
    tiles = []
    for tx, ty, res, d in plan:
        n = int(250 / res) + 1
        gx = np.linspace(tx, tx + 250, n); gy = np.linspace(ty, ty + 250, n)
        X, Y = np.meshgrid(gx, gy)
        H = nat(X, Y)
        Hnat = H
        if d < 60 + 177 + 60:
            # points whose nearest neighbour is a bridge or tunnel row (own rules, at the end)
            fp = np.zeros(X.size, bool)
            if has_free:
                da, ia = tree_all.query(np.column_stack([X.ravel(), Y.ravel()]), distance_upper_bound=SHOULDER_REACH)
                okf = np.isfinite(da); ia = np.minimum(ia, len(fr_all) - 1)
                u_ = ((np.column_stack([X.ravel(), Y.ravel()]) - xy_all[ia]) * t_all[ia]).sum(1)
                out_ = ((end_all[ia] == -1) & (u_ < 0)) | ((end_all[ia] == 1) & (u_ > 0))
                fp = okf & (fr_all[ia] > 0) & ~out_
            fpg = fp.reshape(X.shape)
            dd, ii = tree.query(np.column_stack([X.ravel(), Y.ravel()]), distance_upper_bound=SHOULDER_REACH)
            dd = dd.reshape(X.shape); ii = ii.reshape(X.shape)
            nr = np.isfinite(dd)
            iic = np.minimum(ii, len(zr) - 1)
            z_r = np.where(nr, zr[iic], 0); h_w = np.where(nr, hw[iic], 3)
            if fp.any():
                # a road that passes over a tunnel rules there, not the tunnel: with the natural terrain, its edge was left in the air
                over = fpg & (fr_all[ia] == 2).reshape(X.shape) & nr & (z_r > zb_all[ia].reshape(X.shape) + SX.T_COVER)
                fp &= ~over.ravel(); fpg = fp.reshape(X.shape)
            else:
                over = None
            rel = dd - h_w
            lat = ((X - xy[iic, 0]) * lf[iic, 0] + (Y - xy[iic, 1]) * lf[iic, 1])
            e_r = np.where(nr, ee[iic], 0.0)
            z_c = zc[iic]
            band = shoulder_z(z_r, h_w, rel, e_r, lat, z_c)
            # transition to the natural terrain: longer the bigger the height difference, so that the slope
            # does not exceed ~MAX_SIDE_SLOPE where possible (on the flat a gentle, drivable ditch is left)
            foot = cols_z(z_c, h_w, np.where(lat >= 0, 1.0, -1.0) * h_w) - TERRAIN_DROP(VERGE_W)
            if SIDE_FOLLOW:
                # offset of the road against the natural ground where the verge ends (same normal), which then fades out
                sd_ = np.where(lat >= 0, 1.0, -1.0) * (h_w + VERGE_W)
                Hv = sample(xy[iic, 0] + sd_ * lf[iic, 0], xy[iic, 1] + sd_ * lf[iic, 1])
                off_ = np.where(nr, foot - Hv, 0.0)
                D = np.clip(1.5 * np.abs(off_) / MAX_SIDE_SLOPE, 14.0, SHOULDER_REACH - 10.0)
            else:
                D = np.clip(1.5 * np.abs(H - foot) / MAX_SIDE_SLOPE, 14.0, SHOULDER_REACH - 10.0)
            # under a deck, the abutment's earth cone at 3:2 (not a gentle embankment filling the span)
            D = np.where(fpg, np.clip(1.5 * np.abs(H - foot), 4.0, 40.0), D)
            bl = 1 - np.clip((np.where(nr, rel, 999) - VERGE_W) / D, 0, 1)
            bl = bl * bl * (3 - 2 * bl)
            Hs = np.where(rel <= VERGE_W, band, H + bl * off_ if SIDE_FOLLOW else bl * foot + (1 - bl) * H)
            if has_wall:
                # wall: platform (verge and ditch) up to the change and, behind it, the natural terrain without a slope
                # (retaining: above the toe; supporting: below). The step of one cell stays
                # behind the face of the wall (retaining) or under its coping (supporting).
                wo = np.where(lat >= 0, woL[iic], woR[iic]); wu = np.where(lat >= 0, wuL[iic], wuR[iic])
                wpt = nr & np.isfinite(wo)
                if wpt.any():
                    sw = np.nan_to_num(wo) + np.where(wu, res, 0.0)
                    # retaining: behind, a 1:1 slope rises from the top of the wall to the natural terrain
                    wh = np.where(lat >= 0, whL[iic], whR[iic])
                    ztop = foot + TERRAIN_DROP(VERGE_W) + wh
                    behind = np.minimum(np.maximum(H, ztop - 0.3), ztop + np.maximum(rel - sw, 0.0))
                    # natural rock (slopes.rock_faces covers the step): the hillside as it is, lower at the ends
                    wk = np.where(lat >= 0, wkL[iic], wkR[iic])
                    k_end = np.clip((wh - slopes.W_HMIN) / max(slopes.W_HMAX - slopes.W_HMIN, 0.1), 0, 1)
                    behind = np.where(wk, np.minimum(np.maximum(H, foot),
                                                     ztop + np.maximum(rel - sw, 0.0) * (1 + 40 * k_end ** 2)), behind)
                    Hw = np.where(rel <= sw, np.where(rel <= VERGE_W, band, foot),
                                  np.where(wu, behind, np.minimum(H, foot - 0.5)))
                    Hs = np.where(wpt, Hw, Hs)
            H = np.where(nr, Hs, H)
            # several roads nearby (junctions, forks): inside the verge bands the profiles of all of them
            # are mixed by distance (continuous slope from one edge to another, no cliffs), and under the asphalt of
            # each one the terrain always stays below it
            PP = np.column_stack([X.ravel(), Y.ravel()])
            num = np.zeros(len(PP)); den = np.zeros(len(PP)); ceilu = np.full(len(PP), np.inf)
            cands = []; minrel = np.full(len(PP), np.inf)          # candidate ceilings (nearest edge)
            for (sx0, sy0, sx1, sy1), trs, base_i, n_s in stroke_trees:
                if sx0 - 20 > gx[-1] or sx1 + 20 < gx[0] or sy0 - 20 > gy[-1] or sy1 + 20 < gy[0]:
                    continue
                ds, js = trs.query(PP, distance_upper_bound=12.0)
                ok = np.isfinite(ds)
                if not ok.any():
                    continue
                jj = base_i + np.minimum(js, n_s - 1)
                rel_s = ds - hw[jj]
                lat_s = ((PP - xy[jj]) * lf[jj]).sum(1)
                z_s = shoulder_z(zr[jj], hw[jj], rel_s, ee[jj], lat_s, zc[jj])
                if has_wall:
                    wo_s = np.where(lat_s >= 0, woL[jj], woR[jj]); wu_s = np.where(lat_s >= 0, wuL[jj], wuR[jj])
                    sw_s = np.where(np.isfinite(wo_s), np.nan_to_num(wo_s) + np.where(wu_s, res, 0.0), np.inf)
                else:
                    sw_s = np.inf
                inb = ok & (rel_s <= np.minimum(VERGE_W, sw_s))
                w = np.where(inb, 1.0 / (np.maximum(rel_s, 0) + 0.3) ** 2, 0.0)
                num += np.where(inb, w * z_s, 0.0); den += w
                # ceiling up to one grid cell from the edge: the terrain triangles crossing the edge
                # cannot stick out above the carriageway even if the outer vertex faces another road
                # (up to the cell's diagonal, res·√2: a triangle joins a vertex under the asphalt with another up to
                # 7 m away in the 5 m grid; in a cutting, with the hillside 6 m above the road, it stuck out at the edge)
                cm = ok & (rel_s < np.minimum(res * 1.42 + 0.5, sw_s))
                cands.append((cm, rel_s, z_s)); minrel = np.where(ok, np.minimum(minrel, np.maximum(rel_s, 0)), minrel)
            near_f = [(f, _MP(f["poly"])) for f in fillets if not bored(f) and
                      max(abs(f["center"][0] - (tx + 125)), abs(f["center"][1] - (ty + 125))) < 160 + f.get("reach", 0)]
            near_a = [a_ for a_ in aprons
                      if abs(a_["center"][0] - (tx + 125)) < 170 and abs(a_["center"][1] - (ty + 125)) < 170]
            if (near_f or near_a) and fe_tree is not None:
                ds, js = fe_tree.query(PP, distance_upper_bound=VERGE_W + 1)
                ok = np.isfinite(ds)
                if ok.any():
                    outside = ok.copy()
                    for f, pth in near_f:
                        outside[ok] &= ~pth.contains_points(PP[ok])
                    for a_ in near_a:                       # junction asphalt patch (apron_edges)
                        mx0, my0, Am_ = a_["mask"]
                        ii = np.round((PP[:, 1] - my0) / APRON_H).astype(int); jj_ = np.round((PP[:, 0] - mx0) / APRON_H).astype(int)
                        inb_ = (ii >= 0) & (ii < Am_.shape[0]) & (jj_ >= 0) & (jj_ < Am_.shape[1])
                        hit_ = np.zeros(len(PP), bool); hit_[inb_] = Am_[ii[inb_], jj_[inb_]]
                        outside &= ~hit_
                    js = np.minimum(js, len(fe_z) - 1)
                    z_s = fe_z[js] - TERRAIN_DROP(ds)
                    inb = outside & (ds <= VERGE_W)
                    w = np.where(inb, 1.0 / (ds + 0.3) ** 2, 0.0)
                    num += np.where(inb, w * z_s, 0.0); den += w
                    cm = outside & (ds < res * 1.42 + 0.5)
                    cands.append((cm, ds, z_s)); minrel = np.where(outside, np.minimum(minrel, ds), minrel)
            # ceiling: only that of the nearest edge (± 0.75 m). With that of all edges within one cell,
            # between two roads at different heights (corner of a junction on a hillside) the lower one's slope flattened the
            # terrain next to the higher one: a step of up to 1.2 m on leaving the corner fill
            for cm, rel_s, z_s in cands:
                cm = cm & (np.maximum(rel_s, 0) <= minrel + 0.75)
                ceilu = np.where(cm, np.minimum(ceilu, z_s), ceilu)
            Hf = H.ravel()
            Hf = np.where((den > 0) & ~fp, num / np.maximum(den, 1e-12), Hf)
            ceilu = np.where(fp, np.inf, ceilu)
            H = np.minimum(Hf, ceilu).reshape(X.shape)
            if fp.any():
                Hf = H.ravel().copy(); Hn = Hnat.ravel()
                j_ = ia[fp]; lat_ok = da[fp] <= wf_all[j_]
                deck = fr_all[j_] == 1
                # deck: what was computed (abutment cone or natural), below the bottom of the deck
                hb = np.where(lat_ok, np.minimum(Hf[fp], zb_all[j_] - SX.UNDER_CLEAR), Hf[fp])
                # tunnel: natural terrain, and at least T_COVER over the crown above the tube
                # (all the corners of the cells that touch the tube: from one over it to a low one beside it, the ground cut it)
                ht = np.where(da[fp] <= wf_all[j_] + SX.tube_margin(res), np.maximum(Hn[fp], zb_all[j_] + SX.T_COVER), Hn[fp])
                Hf[fp] = np.where(deck, hb, ht)
                H = Hf.reshape(X.shape)
            if over is not None and over.any():                    # (a tunnel right under that road stays covered)
                tube = over & (da <= wf_all[ia] + SX.tube_margin(res)).reshape(X.shape)
                H = np.where(tube, np.maximum(H, zb_all[ia].reshape(X.shape) + SX.T_COVER), H)
            for c_, R_, p_, t_, z0_, g_ in pads:
                dpad = np.hypot(X - c_[0], Y - c_[1])
                if dpad.min() < R_ + 2:
                    zpad = z0_ + g_ * ((X - p_[0]) * t_[0] + (Y - p_[1]) * t_[1]) - 0.02
                    H = np.where(dpad < R_ + res + 0.5, np.minimum(H, zpad - 0.25), H)
            # junction corner fills: inside, the terrain 0.25 m below their surface
            if near_f:
                Hf2 = H.ravel().copy()
                for f, pth in near_f:
                    inside = pth.contains_points(PP)
                    if inside.any():
                        mp_, mz_, _ = f["mesh"]
                        dk, jk = cKDTree(mp_).query(PP[inside], k=3)
                        wk = 1 / (dk + 0.05) ** 2
                        Hf2[inside] = np.minimum(Hf2[inside], (wk * mz_[jk]).sum(1) / wk.sum(1) + FILL_SINK - 0.25)
                H = Hf2.reshape(X.shape)
        tiles.append((tx, ty, res, X, Y, H))
    return tiles


CLAMP_SOFT = 4       # passes of clamp_under_roads that lower the terrain only by what sticks out


def clamp_under_roads(tiles, strokes, fillets=(), margin=0.08, passes=3, extra=()):
    """Safety net after build_terrain: where the terrain (its real triangulation) lies above a carriageway
    vertex, lowers the four vertices of the cell containing it to margin m below it. Covers what escapes
    build_terrain's rules (deep cuttings in curves with a 5 m grid, hairpins). It lowers them first by what sticks out, and
    flat to that height only where it is not enough: flat, on a road at 12 % 1 cm too much left the asphalt 0.7 m in the
    air. Returns the terrain vertices lowered. margin 0.08 (formerly 0.25): with the terrain 8 cm from the edge where there is
    no verge, the sunk edge of the surface triggered it and left 25 cm holes next to the asphalt at junctions."""
    lut = {(int(round(tx)), int(round(ty))): (res, H) for tx, ty, res, X, Y, H in tiles}
    pts = []
    for st in strokes:
        for p, u, t in road_mesh(st, st.free == 0):        # without decks or tunnels (free terrain there)
            gx, gy = W(p[:, 0], p[:, 2]); pts.append(np.column_stack([gx, gy, p[:, 1]]))
    for f in fillets:
        fm = None if bored(f) else fillet_mesh([f])
        if fm:
            p = fm[0]; gx, gy = W(p[:, 0], p[:, 2]); pts.append(np.column_stack([gx, gy, p[:, 1]]))
    for p in extra:                                   # other drivable surfaces (viewpoint parking areas)
        pts.append(np.asarray(p, float))
    P = np.vstack(pts)
    total = 0
    for n_ in range(CLAMP_SOFT + passes):
        h = terrain_sampler(tiles)(P[:, 0], P[:, 1])
        bad = np.isfinite(h) & (h > P[:, 2] - 0.03)
        if not bad.any():
            break
        P, h = P[bad], h[bad]                             # the terrain only goes down: the other vertices stay clear
        before = {}
        for (x, y, z), hk in zip(P, h):
            key = int(np.floor(x / 250) * 250), int(np.floor(y / 250) * 250)
            if key not in lut:
                continue
            res, H = lut[key]
            if key not in before:
                before[key] = H.copy()
            n = H.shape[0]
            j = int(np.clip(np.floor((x - key[0]) / res), 0, n - 2)); i = int(np.clip(np.floor((y - key[1]) / res), 0, n - 2))
            c0, cell = before[key][i:i + 2, j:j + 2], H[i:i + 2, j:j + 2]
            low = np.minimum(c0, z - margin)
            if n_ < CLAMP_SOFT:                           # only by what is left over, as far as that is enough
                low = np.maximum(low, c0 - (hk - z + margin))
            total += int((cell > low).sum())
            np.minimum(cell, low, out=cell)
    return total


def corridor_walls(ext, tz, mat, below=30.0, above=60.0, piece=400.0):
    """Invisible wall with collision following the outline CORRIDOR["wall"] m from the roads (corridor mode), in pieces
    of ~piece m (small bounding spheres). From below m under the terrain to above m over it."""
    out = []
    for li, pl in enumerate(corridor.wall_polylines(ext)):
        seg = np.linalg.norm(np.diff(pl, axis=0), axis=1)
        s_ = np.r_[0, np.cumsum(seg)]
        su = np.arange(0, s_[-1], 5.0)
        q = np.column_stack([np.interp(su, s_, pl[:, 0]), np.interp(su, s_, pl[:, 1])])
        z = tz(q[:, 0], q[:, 1])
        z = np.where(np.isfinite(z), z, np.nanmean(z) if np.isfinite(z).any() else 0.0)
        step = int(piece / 5.0)
        for pi, a in enumerate(range(0, len(q) - 1, step)):
            b = min(a + step, len(q) - 1)
            qq, zz = q[a:b + 1], z[a:b + 1]
            X, Zk = L(qq[:, 0], qq[:, 1])
            pos = np.vstack([np.column_stack([X, zz - below, Zk]), np.column_stack([X, zz + above, Zk])])
            n = len(qq); tris = []
            for i in range(n - 1):
                tris += [[i, n + i, i + 1], [i + 1, n + i, n + i + 1], [i, i + 1, n + i], [i + 1, n + i + 1, n + i]]
            nd = kn5.make_mesh(f"1WALL_corridor_{li}_{pi}", pos, np.zeros((len(pos), 2)), np.array(tris), mat)
            nd.visible = True; nd.renderable = False; nd.cast_shadows = False
            out.append(nd)
    return out


def tile_mesh(X, Y, H, skirt, bx, by, hole=None, floor=None, patch=None):
    """floor(x, y): the skirt does not go below it (structures.tube_top: over a shallow tunnel it hung inside the tube). patch: ground
    in front of a tunnel portal in the removed cells (structures.portal_holes), [(4, 3) corners]."""
    n = X.shape[0]
    pos = np.column_stack([*L(X.ravel(), Y.ravel()), H.ravel()])[:, [0, 2, 1]]
    uv = block_uv(X.ravel(), Y.ravel(), bx, by)
    tris = strip_tris(n, n)
    if hole is not None:                        # tunnel portals: removed cells (structures.portal_holes)
        tris = tris[np.r_[~hole.ravel(), ~hole.ravel()]]
    tris = orient_up(pos, tris)
    # skirt: single-sided vertical strip facing out of the tile, with its own vertices
    # (covers the cracks between resolutions seen from the neighbouring tile; shares no normals)
    edges = [np.arange(n), np.arange(n) * n + n - 1, (n - 1) * n + np.arange(n)[::-1], (np.arange(n) * n)[::-1]]
    centre = pos[:, [0, 2]].mean(0)
    sp, su, st = [], [], []
    base = len(pos)
    for e in edges:
        top = pos[e]; bot = top.copy(); bot[:, 1] -= skirt
        if floor is not None:
            bot[:, 1] = np.minimum(top[:, 1], np.maximum(bot[:, 1], floor(X.ravel()[e], Y.ravel()[e])))
        m = len(e)
        idx0 = base + sum(len(x) for x in sp)
        sp.append(np.vstack([top, bot])); su.append(np.vstack([uv[e], uv[e]]))
        for i in range(m - 1):
            a, b, c, d = idx0 + i, idx0 + i + 1, idx0 + m + i, idx0 + m + i + 1
            # orient outwards: normal (cross) with a horizontal component opposite to the centre
            p0, p1, p2 = top[i], top[i + 1], bot[i]
            nrm = np.cross(p1 - p0, p2 - p0)
            mid = (p0[[0, 2]] + p1[[0, 2]]) / 2 - centre
            if nrm[0] * mid[0] + nrm[2] * mid[1] >= 0:
                st += [[a, b, c], [b, d, c]]
            else:
                st += [[a, c, b], [b, c, d]]
    for c in patch or ():
        idx0 = base + sum(len(x) for x in sp)
        p = np.column_stack([*L(c[:, 0], c[:, 1]), c[:, 2]])[:, [0, 2, 1]]
        sp.append(p); su.append(block_uv(c[:, 0], c[:, 1], bx, by))
        st += [[idx0 + q for q in t] for t in orient_up(p, np.array([[0, 1, 2], [1, 3, 2]]))]
    pos = np.vstack([pos] + sp); uv = np.vstack([uv] + su)
    return pos, uv, np.vstack([tris, np.array(st)])


# ------------------------------------------------------------------------------ sea
SEA_MARGIN = float(getattr(M.C, "SEA_MARGIN", 6000.0))   # m of sea beyond the window (horizon)
SEA_LEVEL = 0.0


def has_sea():
    return bool(json.loads(M.DEM_META.read_text(encoding="utf-8")).get("sea"))


def sea_meshes():
    """Sea surface (height SEA_LEVEL) in 1 km tiles where the DEM goes below sea level, and in the whole band
    of SEA_MARGIN m around the DEM. No physics (the sea bed is the terrain). -> [(name, pos, uv, tris)]"""
    meta = json.loads(M.DEM_META.read_text(encoding="utf-8"))
    h = np.load(M.DEM_NPY); r = meta["res"]
    k0 = int(np.ceil(SEA_MARGIN / 1000))
    nbx, nby = int(np.ceil(WIN["w"] / 1000)), int(np.ceil(WIN["h"] / 1000))
    n = 11                                                       # vertices per side (every 100 m)
    g = np.linspace(0, 1000, n)
    out = []
    for by in range(-k0, nby + k0):
        for bx in range(-k0, nbx + k0):
            c0 = int(np.floor((WIN["x0"] + bx * 1000 - meta["x0"]) / r)); r0 = int(np.floor((WIN["y0"] + by * 1000 - meta["y0"]) / r))
            sub = h[max(r0, 0):max(r0 + int(1000 / r) + 1, 0), max(c0, 0):max(c0 + int(1000 / r) + 1, 0)]
            full = sub.shape == (int(1000 / r) + 1, int(1000 / r) + 1)
            if full and sub.min() > SEA_LEVEL + 0.5:
                continue                                         # tile entirely on land
            X, Y = np.meshgrid(bx * 1000 + g, by * 1000 + g)
            Xk, Zk = L(X.ravel(), Y.ravel())
            pos = np.column_stack([Xk, np.full(Xk.shape, SEA_LEVEL), Zk])
            uv = np.column_stack([X.ravel() / 40.0, Y.ravel() / 40.0])
            tris = orient_up(pos, strip_tris(n, n))
            out.append((f"SEA_{bx}_{by}", pos, uv, tris))
    return out


# ------------------------------------------------------------------------------ textures
ROAD_TONE = {"primary": (0.27, 0.0), "secondary": (0.31, 0.0), "tertiary": (0.33, 0.0)}   # (grey, patches: 0 = no patches; the texture repeats every 12.5 m)


def asphalt_base():
    from PIL import Image
    f = next((M.CC0 / "Asphalt033").glob("*_Color.jpg"))
    a = np.asarray(Image.open(f).convert("L").resize((256, 256), Image.LANCZOS)).astype(np.float32) / 255
    return a / a.mean()      # normalised aggregate grain (mean 1), ~2 m per repeat


def block_uv(x, y, bx, by):
    """UV of a 1 km block: u towards the east, v = 0 at the north edge (like the orthophoto)."""
    return np.column_stack([np.clip((x - bx * 1000) / 1000, 0, 1), np.clip((by * 1000 + 1000 - y) / 1000, 0, 1)])


def road_roughness():
    return max(0.0, float(getattr(M.C, "ROAD_ROUGHNESS", 1.0)))


def road_layers(plain=False):
    """Layers of the asphalt grain (asphalt.py): the carriageway texture (12.5 m long) or the square one of the junctions (6 m)."""
    return asph.layers(7001 if plain else 7000, (1024, 1024) if plain else (asph.H, asph.W))


def tex_road(width, edge_line, center, rng, cls="secondary", lines=True, worn=False, age=0.5, plain=False):
    L = asph.half(road_layers(plain))
    col0 = asph.colour(L, width, age, road_roughness(), tracks=not plain)
    h, w = col0.shape[:2]
    _, patchy = ROAD_TONE.get(cls, (0.31, 0.2))
    z = h / 1024.0                                         # the noise scales below were made for 1024 rows
    g = col0[..., 0] * (1 + 0.05 * tile_noise((h, w), [30 * z, 8 * z], rng))
    px = w / width; py = h / DASH
    u = (np.arange(w) + 0.5) / px - width / 2
    # sealing patches (darker) and worn edges (lighter)
    if patchy > 0:
        for _ in range(int(6 * patchy) + 1):
            pu0 = rng.uniform(-width / 2, width / 2 - 1.0); pw = rng.uniform(0.6, 2.2)
            pv0 = rng.integers(0, h); ph = int(rng.uniform(0.8, 4.0) * py)
            m = (u > pu0) & (u < pu0 + pw)
            rows = np.arange(pv0, pv0 + ph) % h
            g[np.ix_(rows, m)] *= rng.uniform(0.78, 0.9)
    edge = np.clip((np.abs(u) - (width / 2 - 0.35)) / 0.35, 0, 1)
    g = g * (1 + 0.12 * edge[None, :] * (0.5 + tile_noise((h, w), [3 * z], rng)))
    col = np.dstack([g, col0[..., 1] / col0[..., 0] * g, col0[..., 2] / col0[..., 0] * g])
    if lines:
        paint = np.zeros((h, w), bool)
        if edge_line:
            paint[:, np.abs(np.abs(u) - edge_line) < 0.06] = True
        if center == "dashed":
            dash = np.zeros(h, bool); dash[: int(3.5 * py)] = True
            paint[np.ix_(dash, np.abs(u) < 0.05)] = True
        wear = np.clip(0.75 + 0.3 * tile_noise((h, w), [6 * z, 1.2 * z], rng), 0.3, 1)[..., None]
        if worn:
            from markings import worn_paint
            wear *= 0.8 * worn_paint((h, w), rng, py)[..., None]
        col = np.where(paint[..., None], 0.82 * wear + col * (1 - wear), col)
    return (np.clip(col, 0, 1) * 255).astype(np.uint8)


def tex_road_old(width, edge_line, center, rng):
    h, w = 1024, 512
    n = tile_noise((h, w), [20, 4, 1.0, 0.5], rng, [0.6, 0.5, 0.5, 0.8])
    g = 0.30 + 0.045 * n
    g = np.where(rng.random((h, w)) > 0.985, g + 0.12, g)
    col = np.dstack([g, g * 0.99, g * 0.97])
    px = w / width; py = h / DASH
    u = (np.arange(w) + 0.5) / px - width / 2         # metres from the centreline
    paint = np.zeros((h, w), bool)
    if edge_line:
        paint[:, np.abs(np.abs(u) - edge_line) < 0.06] = True
    if center == "dashed":
        dash = np.zeros(h, bool); dash[: int(3.5 * py)] = True
        paint[np.ix_(dash, np.abs(u) < 0.05)] = True
    wear = np.clip(0.85 + 0.25 * tile_noise((h, w), [6, 1.2], rng), 0.4, 1)[..., None]
    col = np.where(paint[..., None], 0.88 * wear + col * (1 - wear), col)
    if edge_line and width / 2 > edge_line + 0.3:   # paved hard shoulder somewhat lighter
        col = np.where((np.abs(u) > edge_line + 0.06)[None, :, None], col * 1.06, col)
    col = np.clip(col, 0, 1)
    return np.dstack([col * 255, np.full((h, w), 255)]).astype(np.uint8)


def tex_concrete(rng):
    n = tile_noise((256, 256), [8, 2, 0.6], rng)
    g = np.clip(0.72 + 0.04 * n, 0, 1)
    img = np.dstack([g, g, g * 0.98]); img[110:146, :, :] *= np.array([0.85, 0.2, 0.15])  # red stripe
    return np.dstack([np.clip(img, 0, 1) * 255, np.full((256, 256), 255)]).astype(np.uint8)


def material(name, tex, amb=0.45, dif=0.45, spec=0.05, exp=15, nm=None):
    m = kn5.Material(name, shader="ksPerPixelNM" if nm else "ksPerPixel").prop("ksAmbient", amb).prop("ksDiffuse", dif) \
        .prop("ksSpecular", spec).prop("ksSpecularEXP", exp).prop("ksEmissive").prop("ksAlphaRef")
    m.textures = [("txDiffuse", 0, tex)] + ([("txNormal", 1, nm)] if nm else [])
    return m


# ------------------------------------------------------------------------------ track data
# Fine roughness of the carriageway as the car feels it (the macro bumps are geometry, surface.py): a tiny sinusoidal
# displacement of the contact patch and a light vibration, both scaled by ROAD_ROUGHNESS (0 = glass, 1 = default).
ROAD_FEEL = dict(SIN_HEIGHT=0.0006, SIN_LENGTH=0.18, VIBRATION_GAIN=0.05, VIBRATION_LENGTH=0.45)


def surfaces_ini():
    r = road_roughness()
    out = SURFACES
    for k, v in ROAD_FEEL.items():
        out = out.replace(f"@{k}@", f"{v * r if k in ('SIN_HEIGHT', 'VIBRATION_GAIN') else v:.4g}")
    return out


# No WALL surface: as in Kunos' tracks, the 1WALL_* must not be a drivable surface (if they are,
# the bodywork goes through them); this way AC treats them as walls.
SURFACES = """[SURFACE_0]
KEY=ROAD
FRICTION=0.99
DAMPING=0
WAV=
WAV_PITCH=0
FF_EFFECT=NULL
DIRT_ADDITIVE=0
IS_VALID_TRACK=1
BLACK_FLAG_TIME=0
SIN_HEIGHT=@SIN_HEIGHT@
SIN_LENGTH=@SIN_LENGTH@
IS_PITLANE=0
VIBRATION_GAIN=@VIBRATION_GAIN@
VIBRATION_LENGTH=@VIBRATION_LENGTH@

[SURFACE_1]
KEY=GRASS
FRICTION=0.65
DAMPING=0.03
WAV=grass.wav
WAV_PITCH=0
FF_EFFECT=0
DIRT_ADDITIVE=1
IS_VALID_TRACK=0
BLACK_FLAG_TIME=0
SIN_HEIGHT=0.03
SIN_LENGTH=0.6
IS_PITLANE=0
VIBRATION_GAIN=0.15
VIBRATION_LENGTH=0.6

[SURFACE_2]
KEY=KERB
FRICTION=0.92
DAMPING=0
WAV=kerb.wav
WAV_PITCH=1.3
FF_EFFECT=1
DIRT_ADDITIVE=0
IS_VALID_TRACK=1
BLACK_FLAG_TIME=0
SIN_HEIGHT=0
SIN_LENGTH=0
IS_PITLANE=0
VIBRATION_GAIN=0.2
VIBRATION_LENGTH=1.0

[SURFACE_3]
KEY=DIRT
FRICTION=0.75
DAMPING=0.03
_EXT_SURFACE_TYPE=SAND
WAV=sand.wav
WAV_PITCH=0
FF_EFFECT=0
DIRT_ADDITIVE=1
IS_VALID_TRACK=0
BLACK_FLAG_TIME=0
SIN_HEIGHT=0.02
SIN_LENGTH=0.5
IS_PITLANE=0
VIBRATION_GAIN=0.12
VIBRATION_LENGTH=0.5

"""


# data credits: OpenStreetMap + the sources the config uses (providers.credits); DATA_CREDITS in the config replaces them
CREDITS = providers.credits()


# generated sentences of the track description (ui_track.json), in the language of the map's own texts (UI_LANG)
UI_TEXT = {
    "en": dict(stage=" {km:.1f} km from start to finish", stage_ai="; out-and-back AI line of {km:.1f} km",
               roads=" {km:.0f} km of road", loop=" {km:.1f} km loop ({desc}) with AI line", also="; also {}",
               and_traffic=" and traffic", with_traffic=" with traffic",
               assets="CC0 textures from ambientCG and CC0 models from Poly Haven.",
               version=" Generated by AssettoMapper, version {v}."),
    "es": dict(stage=" {km:.1f} km de salida a llegada", stage_ai="; línea de IA de ida y vuelta de {km:.1f} km",
               roads=" {km:.0f} km de carretera", loop=" Bucle de {km:.1f} km ({desc}) con línea de IA",
               also="; además {}", and_traffic=" y tráfico", with_traffic=" con tráfico",
               assets="texturas CC0 de ambientCG y modelos CC0 de Poly Haven.",
               version=" Generado por AssettoMapper, versión {v}."),
}
UI_LANG = getattr(M.C, "UI_LANG", "en")
if UI_LANG not in UI_TEXT:
    raise SystemExit(f"UI_LANG = {UI_LANG!r}: unknown language (known: {', '.join(UI_TEXT)})")


def mapper_version():
    """AssettoMapper version of this code: git tag (v0.3.2, or v0.3.2-6-g571b18c after it), else the VERSION file."""
    import subprocess
    root = Path(__file__).resolve().parent.parent
    try:
        v = subprocess.run(["git", "describe", "--tags", "--always"], cwd=root, capture_output=True,
                           text=True, timeout=10).stdout.strip()
        if v:
            return v.lstrip("v")
    except (OSError, subprocess.SubprocessError):
        pass
    f = root / "VERSION"
    return f.read_text(encoding="utf-8").strip().lstrip("v") if f.exists() else "unknown"


def _ascii(s):
    import unicodedata
    return unicodedata.normalize("NFKD", s.replace("©", "(c)")).encode("ascii", "ignore").decode("ascii")


def write_ext_config(terrain_mats):
    (BUILD / "extension").mkdir(parents=True, exist_ok=True)
    cfg = f"""[ABOUT]
AUTHOR = AssettoMapper
VERSION = 0.5
DESCRIPTION = {TRACK_NAME}. {_ascii(CREDITS)}.

[GRASS_FX]
GRASS_MATERIALS = {", ".join(terrain_mats)}
OCCLUDING_MESHES = 1ROAD_?
MASK_MAIN_THRESHOLD = 0.25
MASK_RED_THRESHOLD = 0.15
MASK_MIN_LUMINANCE = -1.0
MASK_MAX_LUMINANCE = 1.0
SHAPE_SIZE = 1.2
SHAPE_TIDY = 0.0
SHAPE_CUT = 0.0
SHAPE_WIDTH = 1.0
"""
    import field_crops
    fx = field_crops.extension(BUILD / "extension", terrain_mats)
    if fx:                                                  # field crops: atlas, kinds of grass and their materials
        cfg += fx[0]
    if has_sea() or WATER_MATS:
        # sea surface with CSP's water material (Material_Water template from materials_track.ini, like
        # the lakes of Kunos' tracks); without CSP the blue ksPerPixel of svz_sea remains
        cfg += "\n[INCLUDE: common/materials_track.ini]\n"
    if has_sea() or WATER_MATS:
        # a single section: two [Material_Water] with the same name override each other in CSP's ini (with sea, the inland
        # water also goes as SEA: small lakes)
        mats = (["svz_sea"] if has_sea() else []) + list(WATER_MATS)
        cfg += f"""
[Material_Water]
Materials = {", ".join(mats)}
Type = {"SEA" if has_sea() else "LAKE"}
UseRecommendedTextures = 1
UseRecommendedDetailTexture = 1
UseNormalMapTwice = 1
"""
    if fx:
        cfg += fx[1]
    (BUILD / "extension" / "ext_config.ini").write_text(cfg, encoding="utf-8")


SECTOR_W = 9000.0     # m of width of each world KN5 (east-west strips)
SHARED_TEX = 4e6      # bytes: a texture from this size on (the atlases) is not copied into several KN5
HOUSE_CELL = 500.0    # m: the houses of a cell are one mesh per material (each mesh is a draw call)
RIVER_CELL = 500.0    # m: the same for the ribbons of rivers and streams


def join_rivers(parts):
    """The ribbons of rivers and streams (pieces of 240 m) of water.meshes joined by cells of RIVER_CELL m; the rest as is."""
    import road_props
    out, cells = [], {}
    for nm, P, U, T in parts:
        if nm.startswith("WATER_river_"):
            c = np.floor((P[:, :2].min(0) + P[:, :2].max(0)) / 2 / RIVER_CELL).astype(int)
            cells.setdefault(tuple(c.tolist()), []).append((P, U, np.asarray(T)))
        else:
            out.append((nm, P, U, T))
    for (cx, cy), lst in sorted(cells.items()):
        for i, (P, U, T) in enumerate(road_props.merge(lst, 60000, tile=1e9)):
            out.append((f"WATER_river_{cx}_{cy}_{i}", P, U, T))
    return out


def write_sectors(k):
    """Splits the world into several KN5 by X strips (centroid of each mesh): smaller files, each with
    only its materials and textures. The meshes of a material with a big texture (the atlases of trees and signs) that
    several strips would carry go together to one more KN5, so that AC loads that texture once.
    AC loads them all from models*.ini. Returns the file names."""
    n_sec = max(1, int(np.ceil(WIN["w"] / SECTOR_W)))
    edges = -OX + SECTOR_W * np.arange(1, n_sec)

    def sector(nd):
        return n_sec if nd.material in shared else strip(nd)

    def strip(nd):
        return int(np.searchsorted(edges, float(nd.vertices["pos"][:, 0].mean())))

    big = {t.name for t in k.textures if len(t.data) >= SHARED_TEX}
    where = {}                                           # big texture -> strips that would have it
    for nd in k.root.walk():
        if nd.cls == 2:
            for t in {t for (_, _, t) in k.materials[nd.material].textures} & big:
                where.setdefault(t, set()).add(strip(nd))
    many = {t for t, s in where.items() if len(s) > 1}
    shared = {i for i, m in enumerate(k.materials) if many & {t for (_, _, t) in m.textures}}
    if shared:
        size = {t.name: len(t.data) for t in k.textures}
        log(f"textures in one KN5 instead of several: {', '.join(sorted(many))} "
            f"({sum(size[t] * (len(where[t]) - 1) for t in many) / 1e6:.0f} MB less)")
    files = []
    for si in range(n_sec + bool(shared)):
        used = {}

        def copy_tree(node):
            if node.cls == 2:
                if sector(node) != si:
                    return None
                if node.material not in used:
                    used[node.material] = len(used)
                new = copy.copy(node)
                new.material = used[node.material]
                return new
            kids = [c for c in (copy_tree(ch) for ch in node.children) if c is not None]
            if not kids and node is not k.root:
                return None
            new = copy.copy(node)
            new.children = kids
            return new

        sub = kn5.Kn5(version=k.version)
        sub.root = copy_tree(k.root)
        sub.root.name = f"{TRACK_ID}_{si}"
        sub.materials = [k.materials[m] for m, _ in sorted(used.items(), key=lambda kv: kv[1])]
        names = {t for m in sub.materials for (_, _, t) in m.textures}
        sub.textures = [t for t in k.textures if t.name in names]
        fn = f"{TRACK_ID}_{si}.kn5" if n_sec > 1 else f"{TRACK_ID}.kn5"
        kn5.write(sub, BUILD / fn)
        files.append(fn)
    return files


AC_BACKGROUNDS = M.AC_BACKGROUNDS


def install():
    """Copies the track to AC and puts the covers as backgrounds of CSP's loading screen
    (extension/backgrounds/<track>_9NN.jpg and <track>__<layout>_901.jpg). Without them, CSP uses the player's
    screenshots of that track (Documents/Assetto Corsa/screens), which can be anything."""
    import layouts as lay
    import cover as cv
    dst = AC_TRACKS / TRACK_ID
    locked = []
    def _copy(src, d):
        """Copies; a file Content Manager has open is left if it is already the same as the new one."""
        try:
            return shutil.copy2(src, d)
        except PermissionError:
            if Path(d).exists() and Path(d).read_bytes() == Path(src).read_bytes():
                return d
            locked.append(str(d))
    try:
        if dst.exists():
            shutil.rmtree(dst)
    except PermissionError as e:                     # Content Manager open with the track: copied over
        log(f"cannot delete the installed track ({e.filename}): copying over it")
        keep = {p.relative_to(BUILD) for p in BUILD.rglob("*")}
        for p in sorted(dst.rglob("*"), reverse=True):   # remove what is no longer in the build
            if p.relative_to(dst) not in keep:
                try:
                    p.unlink() if p.is_file() else p.rmdir()
                except OSError:
                    pass
    shutil.copytree(BUILD, dst, copy_function=_copy, dirs_exist_ok=True)
    if locked:
        raise SystemExit("locked files (Content Manager or AC open?), close them and repeat the installation: "
                         + ", ".join(locked))
    log(f"installed in {dst}")
    if not AC_BACKGROUNDS.is_dir():
        return
    for f in AC_BACKGROUNDS.glob(f"{TRACK_ID}_*.jpg"):      # only ours (track prefix)
        f.unlink()
    n = 0
    for name in lay.LAYOUTS:
        cover = cv.find(M.COVERS, name)
        if cover is None:
            continue
        im = cv.fit(cover, (1920, 1080))
        n += 1
        im.save(AC_BACKGROUNDS / f"{TRACK_ID}_{900 + n}.jpg", quality=90)
        if name != lay.DEFAULT_LAYOUT:
            im.save(AC_BACKGROUNDS / f"{TRACK_ID}__{name}_901.jpg", quality=90)
    log(f"loading backgrounds: {n} covers in {AC_BACKGROUNDS}")


def _road_nodes_from(files):
    """1ROAD meshes of the world KN5 already written (for relayout.py), file by file."""
    for f in files:
        k_ = kn5.read(BUILD / f)
        for nd in k_.root.walk():
            if getattr(nd, "cls", 0) == 2 and nd.name.startswith("1ROAD"):
                yield nd
        del k_


def write_layouts(strokes, terrain_mats, world=(f"{TRACK_ID}.kn5",), road_nodes=None):
    """A shared world KN5 + per layout: KN5 with the grid, models_*.ini, data/, ai/, map.png and ui/.
    road_nodes: 1ROAD meshes of the world (if not given, read from the written KN5) to fit the AI line."""
    import layouts as lay
    nodes = {n["id"]: (n["x"], n["y"]) for n in NET["nodes"]}
    lp = lay.loop_path(strokes, nodes) if AI_LINE else None
    if lp is None:
        log("no AI line (AI_LINE = False in the config)")
    else:
        _fit_ai(lp, road_nodes, world, ramps.on_island(strokes))
    _write_layouts(strokes, terrain_mats, world, lp, nodes)


def _fit_ai(lp, road_nodes, world, off_limits=None):
    import layouts as lay
    log(f"AI line: {len(lp['xy'])} points; looking for the carriageway under the loop")
    cover = lay.RoadCover(lay.road_triangles(road_nodes if road_nodes is not None else _road_nodes_from(world), lp["xy"]), off_limits)
    log(f"AI line: {len(cover.tri)} carriageway triangles; fitting")
    moved, trimmed, bad = lay.fit_to_road(lp, cover)
    log(f"AI line on the physical carriageway: {moved} points moved onto the asphalt, {trimmed} edges trimmed, {bad} without asphalt")
    if bad:
        for i in lp["bad"][:20]:
            x, y = lp["xy"][i]
            log(f"   AI point {i} without asphalt: local ({x:.0f}, {y:.0f}), UTM ({x + WIN['x0']:.0f}, {y + WIN['y0']:.0f})")
        raise SystemExit("AI line with points without carriageway below: AC would close on loading it")


def _write_layouts(strokes, terrain_mats, world, lp, nodes):
    import cover as cv
    import layouts as lay
    traffic = lay.traffic_json(strokes, nodes, L) if TRAFFIC else None
    write_ext_config(terrain_mats)
    with open(BUILD / "extension" / "ext_config.ini", "a", encoding="utf-8") as f:
        f.write(lay.EXT_LIGHTS)
        f.write(EXT_EXTRA)
    scale = 10.0
    wpx, hpx = int(WIN["w"] / scale), int(WIN["h"] / scale)
    net_km = sum(st.s[-1] for st in strokes) / 1000
    lon, lat = M.to_lonlat().transform(WIN["x0"] + WIN["w"] / 2, WIN["y0"] + WIN["h"] / 2)
    geotags = [f"{lat:.3f}", f"{lon:.3f}"]
    for name, d in lay.LAYOUTS.items():
        # the default layout goes at the root (data/, ai/, map.png, ui/ui_track.json, models.ini): AC and CM load it
        # even if no layout is chosen; the others in subfolders with models_<layout>.ini
        default = name == lay.DEFAULT_LAYOUT
        ld = BUILD if default else BUILD / name
        (ld / "data").mkdir(parents=True, exist_ok=True)
        if lp is not None:
            (ld / "ai").mkdir(parents=True, exist_ok=True)
        elif (ld / "ai").is_dir():
            shutil.rmtree(ld / "ai")                      # from an earlier build with AI
        ui = BUILD / "ui" if default else BUILD / "ui" / name
        ui.mkdir(parents=True, exist_ok=True)
        dums, (fx, fy), _ = lay.spawn_on_road(strokes, name, L, kn5)
        ks = kn5.Kn5(version=6); ks.root.name = f"svz_spawn_{name}"
        ks.root.children += dums
        kn5.write(ks, BUILD / f"svz_spawn_{name}.kn5")
        models = list(world) + [f"svz_spawn_{name}.kn5"]
        (BUILD / ("models.ini" if default else f"models_{name}.ini")).write_text(
            "".join(f"[MODEL_{i}]\nFILE={f}\nPOSITION=0,0,0\nROTATION=0,0,0\n\n" for i, f in enumerate(models)),
            encoding="ascii")
        loop_len = lay.write_ai(ld / "ai" / "fast_lane.ai", lp, L) if lp is not None else None
        if traffic is not None:
            (ld / "data" / "traffic.json").write_text(json.dumps(traffic, separators=(",", ":")), encoding="utf-8")
        else:
            (ld / "data" / "traffic.json").unlink(missing_ok=True)      # from an earlier build with traffic (relayout.py)
        (ld / "data" / "surfaces.ini").write_text(surfaces_ini(), encoding="ascii")
        (ld / "data" / "lighting.ini").write_text("[LIGHTING]\nSUN_PITCH_ANGLE=45\nSUN_HEADING_ANGLE=0\n", encoding="ascii")
        (ld / "data" / "map.ini").write_text(
            f"[PARAMETERS]\nWIDTH={wpx}\nHEIGHT={hpx}\nX_OFFSET={OX}\nZ_OFFSET={OY}\nMARGIN=0\nSCALE_FACTOR={scale}\nDRAWING_SIZE=10\n",
            encoding="ascii")
        # in-game map: the whole network, the loop highlighted (north up: row = (height - north) / scale)
        fig = plt.figure(figsize=(wpx / 100, hpx / 100), dpi=100)
        ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, wpx); ax.set_ylim(0, hpx); ax.axis("off")
        for st in strokes:
            ax.plot(st.xy[:, 0] / scale, st.xy[:, 1] / scale, color="#bbbbbb", lw=3, solid_capstyle="round")
        if lp is not None:
            ax.plot(lp["xy"][:, 0] / scale, lp["xy"][:, 1] / scale, color="white", lw=5, solid_capstyle="round")
        fig.savefig(ld / "map.png", transparent=True); plt.close(fig)
        # UI: outline and preview with the start marked
        fig, ax = plt.subplots(figsize=(3.55, 3.55), dpi=100)
        for st in strokes:
            ax.plot(st.xy[:, 0], st.xy[:, 1], color="white", lw=1.0, alpha=0.6)
        if lp is not None:
            ax.plot(lp["xy"][:, 0], lp["xy"][:, 1], color="white", lw=2.2)
        ax.set_aspect("equal"); ax.axis("off")
        fig.savefig(ui / "outline.png", transparent=True); plt.close(fig)
        fig, ax = plt.subplots(figsize=(3.55, 3.55), dpi=100)
        fig.patch.set_facecolor("#2a3a2a"); ax.set_facecolor("#2a3a2a")
        for st in strokes:
            ax.plot(st.xy[:, 0], st.xy[:, 1], color={"primary": "#d62828", "secondary": "#f08c2a"}.get(st.cls, "#ffd23f"), lw=1.6)
        ax.plot([fx], [fy], "o", color="white", ms=9, mec="black")
        ax.set_aspect("equal"); ax.axis("off"); ax.set_title(f"{TRACK_NAME} · {d['name']}", color="white", fontsize=10)
        fig.savefig(ui / "preview.png"); plt.close(fig)
        # cover: the player's screenshot for this start (covers/<layout>.jpg) or the photo of the map (covers/cover.jpg)
        cover = cv.find(M.COVERS, name)               # its own, else the cover of the whole map
        if cover is not None:
            cv.fit(cover, (1280, 720)).save(ui / "preview.png")    # centred 16:9 crop
        # start with A→B timing (finish in LAYOUTS)
        stage = lay.stage_length(lp, name) if lp is not None else lay.stage_length_roads(strokes, name)
        t = UI_TEXT[UI_LANG]
        if stage:
            what = (t["stage"].format(km=stage / 1000)
                    + (t["stage_ai"].format(km=loop_len / 1000) if loop_len else "")
                    + (t["and_traffic"] if TRAFFIC else "") + ". ")
        elif loop_len is None:
            what = t["roads"].format(km=net_km) + (t["with_traffic"] if TRAFFIC else "") + ". "
        else:
            extra = t["also"].format(M.C.EXTRA_DESC) if M.C.EXTRA_DESC else ""
            what = (t["loop"].format(km=loop_len / 1000, desc=M.C.LOOP_DESC) + (t["and_traffic"] if TRAFFIC else "")
                    + extra + ": " + t["roads"].format(km=net_km).lstrip() + ". ")
        meta = {"name": f"{TRACK_NAME_SHORT} · {d['name']}",
                "description": d["desc"] + what + f"{CREDITS}; " + t["assets"]
                + t["version"].format(v=mapper_version()),
                "tags": list(M.C.TAGS) + (["point to point"] if stage and "point to point" not in M.C.TAGS else []),
                "geotags": geotags,
                "country": M.C.COUNTRY, "city": M.C.CITY, "length": str(int(stage or loop_len or net_km * 1000)), "width": "6-8.5",
                "pitboxes": "12", "run": d.get("run", "A to B" if stage else "Freeroam"), "author": "AssettoMapper",
                "version": "0.5", "year": 2026}
        (ui / "ui_track.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"layout {name}: start at ({fx:.0f}, {fy:.0f})"
            + (f", A→B stretch {stage / 1000:.2f} km" if stage else "")
            + (f", AI loop {loop_len / 1000:.1f} km, {len(lp['xy'])} points, {lp['off_road']} off the loop's roads "
               "before fitting" if lp is not None else ", no AI"))


# ------------------------------------------------------------------------------ validation
def validate(strokes, tiles, road_nodes, fillets, holes=None):
    h_at = terrain_sampler(tiles, holes)
    worst = []
    for n in road_nodes:
        p = n.vertices["pos"]; t = n.indices.reshape(-1, 3).astype(int)
        pts = np.vstack([p, p[t].mean(1), (p[t[:, 0]] + p[t[:, 1]]) / 2])
        gx, gy = W(pts[:, 0], pts[:, 2])
        gap = pts[:, 1] - h_at(gx, gy)
        bad = gap < 0.02
        k_ = int(np.nanargmin(gap)) if np.isfinite(gap).any() else 0
        worst.append((n.name, np.nanmin(gap), int(np.nansum(bad)), (gx[k_] + WIN["x0"], gy[k_] + WIN["y0"])))
    nbad = sum(w[2] for w in worst)
    log(f"validation: road points with terrain above: {nbad}; minimum clearance {min(w[1] for w in worst):.2f} m")
    for name, g, b, (ux, uy) in sorted(worst, key=lambda w: w[1])[:5]:
        log(f"   {name}: min clearance {g:.2f} m, {b} points (UTM {ux:.0f} {uy:.0f})")
    return nbad


def junction_report(strokes):
    """Steps and kinks at the joins."""
    worst = []
    for st in strokes:
        offs = np.array([-1, -0.5, 0, 0.5, 1]) * st.hw
        for k, n in enumerate(st.ends):
            if not isinstance(n, int):
                continue
            end_i = 0 if k == 0 else len(st.xy) - 1
            main = find_main(st, strokes, st.xy[end_i])
            if main is None:
                continue
            dist = np.abs(st.s - st.s[end_i])
            rows = np.where((dist < 60) & st.keep)[0]
            rows = rows[np.argsort(dist[rows])]
            if len(rows) < 4:
                continue
            Z = np.where(np.isnan(st.zover[rows]), st.z[rows][:, None] - CROWN * np.abs(offs), st.zover[rows])
            above, below = 0.0, 0.0
            gmain = np.gradient(main.z, main.s)
            for c, o in enumerate(offs):
                p = st.xy[rows] + o * st.left[rows]
                _, jj = main.tree.query(p)
                la = np.abs(((p - main.xy[jj]) * main.left[jj]).sum(1))
                al = ((p - main.xy[jj]) * main.t[jj]).sum(1)
                inside = la < main.hw - 0.1
                if inside.any():
                    zm = main.z[jj] + gmain[jj] * al - CROWN * la
                    diff = Z[:, c] - zm
                    above = max(above, float(diff[inside].max()))
                    below = min(below, float(diff[inside].min()))
            kink = float(np.abs(np.diff(Z, 2, axis=0)).max())
            worst.append((st.ref, n, above, below, kink))
    log("joins (secondary relative to the main road):  max above | max below | max kink (2nd diff. every 2 m)")
    for ref, n, a, b, kk in worst:
        flag = "  <-- check" if a > 0.005 or b < -0.05 or kk > 0.06 else ""
        log(f"   {ref:7} junction {n:3}: {a:+.3f} m | {b:+.3f} m | {kk:.3f} m{flag}")
    return worst


KINK_WARN = 0.08    # m: 2nd difference (every 2 m) of the final surface from which a warning is given
KINK_MAX = 0.25     # m: from here on the build stops (step or bump in the carriageway)
KINK_GROUP = 20.0   # m: kinks of a road closer than this are one line of the report (that of the worst)
KINK_WARNS = 10     # warnings listed (the worst); every kink over KINK_MAX is listed
KINK_EXIT = 3       # exit code of --profiles when the build would stop (any other failure ends with another one)


def surface_kinks(strokes):
    """Kinks of the final surface (grade line + junction planes zover) along the WHOLE road, at the 5 columns:
    a bump the join leaves far from the junction did not show up in the joins report. Lists every place over KINK_MAX
    (fixing only the worst one of each road would show the next one in the following build), then the worst warnings."""
    offs_rel = np.array([-1, -0.5, 0, 0.5, 1])
    bad = []
    for st in [*strokes, *ramps.all_lanes(strokes)]:        # and along both ramps of the split accesses
        rows = np.flatnonzero(st.ride if isinstance(st, ramps.Lane) else st.keep)
        if len(rows) < 5:
            continue
        offs = offs_rel[None, :] * st.hwv[rows][:, None]
        Z = st.z[rows][:, None] - CROWN * np.abs(offs)
        if st.zover is not None:
            Z = np.where(np.isnan(st.zover[rows]), Z, st.zover[rows])
        run = np.r_[True, np.diff(rows) == 1]               # only consecutive rows (not across the trim)
        d2 = np.abs(Z[2:] - 2 * Z[1:-1] + Z[:-2]).max(1)
        d2[~(run[2:] & run[1:-1])] = 0
        for k in np.flatnonzero(d2 > KINK_WARN):
            i = int(rows[k + 1])
            join = getattr(st, "joins", {}).get(i, (0, ""))[1]
            bad.append((float(d2[k]), st.ref, float(getattr(st, "road_s", st.s)[i]), st.xy[i] + [WIN["x0"], WIN["y0"]], join))
    if not bad:
        log(f"carriageway kinks: none > {KINK_WARN:.2f} m (2nd diff. every 2 m)")
        return
    found = []                                              # worst first, one per place of each road
    for b in sorted(bad, key=lambda b: (-b[0], b[1], b[2])):
        if all(f[1] != b[1] or np.linalg.norm(f[3] - b[3]) >= KINK_GROUP for f in found):
            found.append(b)
    errors = [f for f in found if f[0] > KINK_MAX]
    for v, ref, s_, (ux, uy), join in errors + [f for f in found if f[0] <= KINK_MAX][:KINK_WARNS]:
        # tools/gui/progress.py reads these lines: what is added goes after «<-- ERROR»
        log(f"   kink {v:.2f} m on {ref} at {s_:.0f} m (UTM {ux:.0f} {uy:.0f})" + ("  <-- ERROR" if v > KINK_MAX else "")
            + (f"  joins {join}" if join and join != ref else ""))
    if errors:
        raise SystemExit(f"kink of {errors[0][0]:.2f} m in the carriageway (> {KINK_MAX} m): step or bump")


def junction_views(strokes, fillets, out):
    """Overhead view of each junction with the asphalt mesh, to check by eye."""
    centers = []
    for f in fillets:
        if all(np.linalg.norm(f["center"] - c) > 25 for c in centers):
            centers.append(f["center"])
    if not centers:
        return
    n = len(centers); cols = min(n, 5); rows = int(np.ceil(n / cols))
    fig, axs = plt.subplots(rows, cols, figsize=(4 * cols, 4 * rows), dpi=110, squeeze=False)
    # meshes only once, in local coordinates; each view draws only the triangles within 50 m of the junction
    # (formerly each view drew the whole network: ~1 h and several GB of memory with 58 junctions)
    layers = []
    for st in strokes:
        for p, u, t in road_mesh(st):
            layers.append((np.column_stack(W(p[:, 0], p[:, 2])), t, 0.2, "#555"))
        for side in (1, -1):
            for p, u, t in verge_mesh(st, side):
                layers.append((np.column_stack(W(p[:, 0], p[:, 2])), t, 0.2, "#4a8a3a"))
    fm = fillet_mesh(fillets)
    if fm:
        p, u, t = fm
        layers.append((np.column_stack(W(p[:, 0], p[:, 2])), t, 0.4, "#d62828"))
    for ax, c in zip(axs.ravel(), centers):
        for q, t, lw, col in layers:
            near = (np.abs(q[t] - c).max(axis=(1, 2)) < 50)
            if near.any():
                ax.triplot(q[:, 0], q[:, 1], t[near], lw=lw, color=col)
        ax.set_xlim(c[0] - 35, c[0] + 35); ax.set_ylim(c[1] - 35, c[1] + 35); ax.set_aspect("equal")
        ax.set_xticks([]); ax.set_yticks([])
    for ax in axs.ravel()[n:]:
        ax.axis("off")
    fig.suptitle("Junctions: asphalt (grey), verges (green), corner fills (red)")
    fig.tight_layout(); fig.savefig(out); plt.close(fig)


# ------------------------------------------------------------------------------ main
def profiles(sample, picture=None):
    """Grade lines and junctions: all that decides the heights of the carriageway, for the build, --check and
    --profiles. picture: file for the profiles of the structures. Returns (strokes, fillets)."""
    strokes = [Stroke(d) for d in NET["strokes"]]
    log(f"{len(strokes)} strokes, {sum(s.s[-1] for s in strokes) / 1000:.1f} km")
    SX.detect(strokes)
    SX.inner_ends(strokes, sample)
    strokes = solve_profiles(strokes, sample, NET["nodes"])
    SX.classify(strokes, sample, log)
    if picture:
        SX.plot(strokes, sample, picture)
    return strokes, resolve_junctions(strokes)


def main():
    only_profiles = "--profiles" in sys.argv
    # before anything is built: what would make the layouts, at the end, fail or leave a track AC cannot load
    if not only_profiles:                               # the app runs it before there is any start
        relayout.check_config(full_build=True, ai_line="--check" not in sys.argv)
    rng = np.random.default_rng(7)
    sample, ext = load_dem()
    global EXT_EXTRA, WATER_MATS
    strokes, fillets = profiles(sample, None if only_profiles else M.OUT / "structures.png")
    if only_profiles:
        try:
            surface_kinks(strokes)
        except SystemExit as e:
            log(e)
            sys.exit(KINK_EXIT)
        return
    verge_conflicts(strokes, fillets)
    fillet_edges(strokes, fillets)
    aprons = apron_edges(strokes, fillets)
    log(f"junction outlines: {sum(int((a['edge']['exposed'] & (a['edge']['w'] >= 0.35)).sum()) for a in aprons) * 0.5:.0f} m "
        f"of verge added on {len(aprons)} edges")
    import rocks
    import slopes
    slopes.detect_walls(strokes, sample, log)
    import viewpoints
    vp = viewpoints.Pads(strokes)
    log(vp.summary())
    import car_parks
    lots = car_parks.CarParks(strokes, vp.pads, [(f["mesh"][0], f["mesh"][2]) for f in fillets])   # those off the road, and the bays
    log(lots.summary())
    surface.prepare(strokes, {n["id"]: (n["x"], n["y"]) for n in NET["nodes"]}, log)
    surface.set_ages(strokes, log)
    for st in strokes:
        surface.superelevation(st)
    log("superelevation: max " + ", ".join(f"{st.ref} {np.abs(st.e).max() * 100:.1f} %" for st in strokes))
    log(f"corner fills: {len(fillets)}")
    junction_report(strokes)
    surface_kinks(strokes)
    if "--check" in sys.argv:
        junction_views(strokes, fillets, M.OUT / "junctions.png")
        return

    k = kn5.Kn5(version=6)
    TEX = M.BUILD / "tex"
    k.textures = []
    def add_tex(name, data):
        k.textures.append(kn5.Texture(name, data))
    import markings as mk
    # one colour texture per class and age (the ones in use); the normal map of the aggregate is shared by all of them
    bins_by_cls = {}
    for st in strokes:
        bins_by_cls.setdefault(st.cls, set()).update(np.unique(st.age_bin).tolist())
    worn_cls = sorted({st.cls for st in strokes if (surface.paint(st, st.s) == surface.WORN).any()})    # level 5: worn lines
    for cls, sec in SECTIONS.items():
        for b in sorted(bins_by_cls.get(cls, ())):
            age = surface.AGE_BIN_AGES[b]
            for ek in ("e", "n"):        # with / without edge lines; the centre line is a separate mesh (markings.py)
                add_tex(f"svz_road_{cls}_{ek}_a{b}.dds", dds.encode_bc(tex_road(2 * sec["hw"], sec["edge_line"] if ek == "e" else None,
                                                                                  None, rng, cls, age=age), "DXT1"))
            if cls in worn_cls:
                add_tex(f"svz_road_{cls}_w_a{b}.dds", dds.encode_bc(tex_road(2 * sec["hw"], sec["edge_line"], None,
                                                                              np.random.default_rng(29), cls, worn=True, age=age), "DXT1"))
    # normal maps are stored uncompressed: DXT1 cannot hold a 2-D noise and draws 4 x 4 squares
    rgba = lambda n: np.dstack([n, np.full(n.shape[:2], 255, np.uint8)])
    add_tex("svz_road_nm.dds", dds.encode(rgba(asph.normal_map(road_layers(), road_roughness()))))
    add_tex("svz_asphalt_plain.dds", dds.encode_bc(tex_road(6.0, None, None, rng, "secondary", lines=False, plain=True), "DXT1"))
    add_tex("svz_asphalt_plain_nm.dds", dds.encode(rgba(asph.normal_map(road_layers(True), road_roughness()))))
    add_tex("svz_concrete.dds", dds.encode_bc(tex_concrete(rng)[..., :3], "DXT1"))
    for key in "RGBA":
        add_tex(f"svz_detail_{key}.dds", (TEX / f"detail_{key}.dds").read_bytes())
    add_tex("svz_flat_nm.dds", (TEX / "flat_nm.dds").read_bytes())
    mats = {"concrete": material("svz_concrete", "svz_concrete.dds", amb=0.25, dif=0.25, spec=0.05, exp=10),
            "plain": material("svz_asphalt_plain", "svz_asphalt_plain.dds", amb=0.25, dif=0.25, spec=0.08, exp=25,
                              nm="svz_asphalt_plain_nm.dds")}
    for cls in SECTIONS:
        for b in sorted(bins_by_cls.get(cls, ())):
            for ek in ("e", "n", "w") if cls in worn_cls else ("e", "n"):
                tx = f"svz_road_{cls}_{ek}_a{b}"
                mats[f"{cls}_{ek}_a{b}"] = material(tx, tx + ".dds", amb=0.25, dif=0.25, spec=0.08, exp=25, nm="svz_road_nm.dds")
                # inside the tunnels: almost no ambient light (there is no sky); the CSP luminaires provide it
                mats[f"{cls}_{ek}_a{b}_t"] = material(tx + "_tun", tx + ".dds", amb=0.06, dif=0.25, spec=0.08, exp=25,
                                                      nm="svz_road_nm.dds")
    names = list(mats)
    k.materials = [mats[n] for n in names]
    mid = {n: i for i, n in enumerate(names)}
    terrain_mats = []

    def block_mat(bx, by):
        """ksMultilayer_fresnel_nm material of the 1 km block (autumn photo + mask + 4 CC0 grains)."""
        key = f"blk_{bx}_{by}"
        if key in mid:
            return mid[key]
        add_tex(f"svz_{key}_d.dds", (TEX / f"{key}_d.dds").read_bytes())
        add_tex(f"svz_{key}_m.dds", (TEX / f"{key}_m.dds").read_bytes())
        m = kn5.Material(f"svz_terrain_{bx}_{by}", shader="ksMultilayer_fresnel_nm")
        for pn, val in (("ksAmbient", 0.23), ("ksDiffuse", 0.2), ("ksSpecular", 0.0), ("ksSpecularEXP", 5.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.0), ("multR", 1 / 2.0), ("multG", 1 / 3.0),
                        ("multB", 1 / (rocks.GRAIN_M if rocks.GROUND else 4.0)), ("multA", 1 / 2.5), ("magicMult", 1.0),
                        ("fresnelC", 0.0), ("fresnelEXP", 2.0), ("fresnelMaxLevel", 0.0), ("tarmacSpecularMultiplier", 0.0),
                        ("detailNMMult", 0.0)):
            m.prop(pn, val)
        m.textures = [("txDiffuse", 0, f"svz_{key}_d.dds"), ("txMask", 1, f"svz_{key}_m.dds"),
                      ("txDetailR", 2, "svz_detail_R.dds"), ("txDetailG", 3, "svz_detail_G.dds"),
                      ("txDetailB", 4, "svz_detail_B.dds"), ("txDetailA", 5, "svz_detail_A.dds"),
                      ("txDetailNM", 21, "svz_flat_nm.dds")]
        k.materials.append(m)
        mid[key] = len(k.materials) - 1
        terrain_mats.append(m.name)
        return mid[key]

    def crop_mat(bx, by, crop):
        """The material of the block again, under the name by which GrassFX gives it the plants of the crop (field_crops.py)."""
        key = f"blk_{bx}_{by}_{crop}"
        if key not in mid:
            m = copy.copy(k.materials[block_mat(bx, by)])
            m.name += f"_{crop}"
            k.materials.append(m)
            mid[key] = len(k.materials) - 1
            terrain_mats.append(m.name)
        return mid[key]
    def bare_mat(bx, by):
        """The material of the block again, left out of terrain_mats (GRASS_MATERIALS): no grass or crops (dirt.NoGrass)."""
        key = f"blk_{bx}_{by}_bare"
        if key not in mid:
            m = copy.copy(k.materials[block_mat(bx, by)])
            m.name = f"svz_nograss_{bx}_{by}"
            k.materials.append(m)
            mid[key] = len(k.materials) - 1
        return mid[key]
    root = k.root; root.name = TRACK_ID
    roads = kn5.Node("ROADS"); verges = kn5.Node("VERGES"); terr = kn5.Node("TERRAIN"); misc = kn5.Node("MISC")
    root.children += [roads, verges, terr, misc]

    pending_verges = []                  # verges: meshed after the terrain (drape_verge)
    log(f"corner fills under the finished asphalt: {sink_fills(strokes, fillets)} vertices lowered")
    wedges = wedge_verges(strokes, fillets)            # before verge_mesh: it leaves their rows out
    pending_verges += wedges
    log(f"wedge verges down to a lower carriageway: {sum(len(p_) // 3 for _n, p_, _t in wedges)} rows")
    for st in strokes:
        tun = st.free == 2
        tun_x = tun | np.r_[tun[1:], False] | np.r_[False, tun[:-1]]      # one row of overlap with the outside carriageway
        spl = ramps.rows(st) & ~tun                        # beside the ramps of a split access: no edge lines
        spl_x = spl | ((np.r_[spl[1:], False] | np.r_[False, spl[:-1]]) & ~tun)
        for rows, tag, suf in ((~tun & ~spl, "", ""), (spl_x, "SPLIT_", ""), (tun_x, "TUN_", "_t")):
            if not (rows & st.keep).any():
                continue
            for state, stag, line in ((surface.PAINTED, "", "e"), (surface.WORN, "WORN_", "w"), (surface.BARE, "BARE_", "n")):
                pi = 0
                for ab in sorted(bins_by_cls[st.cls]):          # one piece per stretch of each age of asphalt
                    for p, u, t in road_mesh(st, rows & surface.paint_rows(st, state) & surface.age_rows(st, ab)):
                        s_mid = float(np.mean(u[:, 1])) * DASH          # v = s / DASH: the edge lines may go by stretches
                        ek = line if bool(mk.edges_at(st, s_mid)) and tag != "SPLIT_" else "n"
                        roads.children.append(kn5.make_mesh(f"1ROAD_{tag}{stag}{st.ref}_{st.id}_{pi}", p, u, t,
                                                            mid[f"{st.cls}_{ek}_a{ab}{suf}"]))
                        pi += 1
        for side in (1, -1):
            for pi, (p, u, t) in enumerate(verge_mesh(st, side)):
                pending_verges.append((f"1GRASS_verge_{st.id}_{'L' if side > 0 else 'R'}{pi}", p, t))
            for pi, (p, u, t) in enumerate(verge_mesh(st, side, sunk=True)):
                pending_verges.append((f"1GRASS_verge_sunk_{st.id}_{'L' if side > 0 else 'R'}{pi}", p, t))
    for fi, f in enumerate(fillets):
        fm = fillet_mesh([f])
        if fm:
            roads.children.append(kn5.make_mesh(f"1ROAD_{'TUN_' if bored(f) else ''}junction_{fi}", *fm, mid["plain"]))
        for pi, (p, _u, t) in enumerate(fillet_verge_mesh(f)):
            pending_verges.append((f"1GRASS_verge_junction_{fi}_{pi}", p, t))
    for ai, a_ in enumerate(aprons):
        for pi, (p, _u, t) in enumerate(fillet_verge_mesh(a_)):
            pending_verges.append((f"1GRASS_verge_apron_{ai}_{pi}", p, t))
    ne = 0
    fills = [(f["mesh"][0], f["mesh"][2]) for f in fillets]     # asphalt that is not a carriageway, for the viewpoints
    for st in strokes:
        for kk, n in enumerate(st.ends):
            if n == "mapend":
                (pp, pu, pt), (wp, wu, wt) = mapend_meshes(st, 0 if kk == 0 else len(st.xy) - 1)
                misc.children.append(kn5.make_mesh(f"1ROAD_turnaround_{ne}", pp, pu, pt, mid["plain"]))
                fills.append((np.column_stack(W(pp[:, 0], pp[:, 2])), pt))
                misc.children.append(kn5.make_mesh(f"1WALL_end_{ne}", wp, wu, wt, mid["concrete"]))
                ne += 1
    log(f"roads ready; {ne} map ends")

    # surface decals: broken potholes, patches, alligator cracking, edge cracks and sealing (no physics)
    import decals as dc
    import road_props as rp0
    atl = dc.draw_atlas()
    add_tex("svz_decals.dds", dds.encode_bc((np.clip(atl.img, 0, 1) * 255).astype(np.uint8), "DXT5"))
    mdc = kn5.Material("svz_decals", alpha_tested=True)
    for pn, val in (("ksAmbient", 0.25), ("ksDiffuse", 0.25), ("ksSpecular", 0.08), ("ksSpecularEXP", 25.0),
                    ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
        mdc.prop(pn, val)
    mdc.textures = [("txDiffuse", 0, "svz_decals.dds")]
    k.materials.append(mdc); mid["decals"] = len(k.materials) - 1
    # those of the very bad roads, with soft edges: only in the maps that have them
    worn = dc.draw_worn_atlas() if any(st.surf_lv.max() > surface.BROKEN for st in strokes) else None
    if worn is not None:
        add_tex("svz_worn.dds", dds.encode_bc((np.clip(worn.img, 0, 1) * 255).astype(np.uint8), "DXT5"))
        mwo = material("svz_worn", "svz_worn.dds", amb=0.25, dif=0.25, spec=0.03, exp=15)
        mwo.blend = 1; mwo.depth_mode = 1                # no depth writing: they overlap
        k.materials.append(mwo); mid["worn"] = len(k.materials) - 1
    dnode = kn5.Node("ROAD_DECALS"); root.children.append(dnode)
    drng = np.random.default_rng(17)
    dparts, wparts, dcount = [], [], {}
    for st in strokes:
        out_, soft_, cnt_ = dc.place(st, road_grid(st), atl, drng, worn)
        dparts += out_; wparts += soft_
        for k_, v_ in cnt_.items():
            dcount[k_] = dcount.get(k_, 0) + v_
    for i, (p, u, t) in enumerate(rp0.merge(dparts, 30000, tile=250.0)):
        nd = kn5.make_mesh(f"DECALS_{i}", p, u, t, mid["decals"])
        nd.lod_out = 150.0; nd.cast_shadows = False
        dnode.children.append(nd)
    for i, (p, u, t) in enumerate(rp0.merge(wparts, 30000, tile=250.0)):
        nd = kn5.make_mesh(f"WORN_{i}", p, u, t, mid["worn"])
        nd.lod_out = 400.0; nd.cast_shadows = False; nd.transparent = True
        dnode.children.append(nd)
    log("surface decals: " + ", ".join(f"{k_} {v_}" for k_, v_ in sorted(dcount.items())))

    # fallen leaves on the asphalt in autumn, under the deciduous trees of the roadside (ROAD_LEAVES; no physics)
    import seasons
    leaves = getattr(M.C, "ROAD_LEAVES", "auto")
    if leaves is not None and leaves != "auto" and not isinstance(leaves, dict):
        raise SystemExit(f"ROAD_LEAVES = {leaves!r}: use None, \"auto\" or dict(density=1.0, reach=12.0)")
    ltrees = dc.load_leaf_trees(M.BUILD) if leaves is not None and seasons.get(M.C) == "autumn" else None
    if ltrees is not None:
        lopt = leaves if isinstance(leaves, dict) else {}
        lat_ = dc.draw_leaf_atlas()
        add_tex("svz_leaves.dds", dds.encode_bc((np.clip(lat_.img, 0, 1) * 255).astype(np.uint8), "DXT5"))
        mlv = kn5.Material("svz_leaves", alpha_tested=True)
        for pn, val in (("ksAmbient", 0.3), ("ksDiffuse", 0.3), ("ksSpecular", 0.02), ("ksSpecularEXP", 10.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            mlv.prop(pn, val)
        mlv.textures = [("txDiffuse", 0, "svz_leaves.dds")]
        k.materials.append(mlv); mid["leaves"] = len(k.materials) - 1
        lrng = np.random.default_rng(19)
        lparts = []
        for st in strokes:
            lparts += dc.place_leaves(st, road_grid(st), lat_, lrng, ltrees, float(lopt.get("density", 1.0)),
                                      float(lopt.get("reach", dc.LEAF_REACH)))
        for i, (p, u, t) in enumerate(rp0.merge(lparts, 30000, tile=250.0)):
            nd = kn5.make_mesh(f"LEAVES_{i}", p, u, t, mid["leaves"])
            nd.lod_out = 120.0; nd.cast_shadows = False
            dnode.children.append(nd)
        log(f"fallen leaves: {len(lparts)} patches under {len(ltrees[1])} trees")

    import water
    wat = water.Water(sample, strokes)
    tiles = build_terrain(sample, ext, strokes, fillets, shore=wat.shore(), aprons=aprons,
                          rock=rocks.load(log) if rocks.RELIEF else None, steps=vp.step_points())
    if water.ON:
        log(wat.summary() + f"; terrain sunk under the water: {wat.carve(tiles)} vertices")
        for ln in wat.report():
            log(ln)
    vp_pads, vp_walls = vp.meshes(tiles, fills)
    if vp.pads:
        log(f"viewpoints: terrain levelled at {vp.terrain(tiles)} vertices")
        for ln in vp.step_report():
            log(ln)
        # open edges of the flat areas: a strip of earth down to the terrain, like a verge (no step 15 cm high)
        for i_, (e_, n_, z_) in enumerate(vp.edges()):
            cols = [e_ + n_ * w_ for w_ in (0.0, 0.5, viewpoints.EDGE_W)]
            p_ = np.stack([np.column_stack([*L(c_[:, 0], c_[:, 1])[:1], z_, L(c_[:, 0], c_[:, 1])[1]]) for c_ in cols], 1)
            pending_verges.append((f"1GRASS_verge_pad_{i_}", p_.reshape(-1, 3), None))
    # car parks off the road: after the flat areas, on the terrain with the roads in it
    lot_meshes, n_ = lots.meshes(tiles, terrain_sampler(tiles))
    if lot_meshes:
        log(lots.summary() + f"; terrain levelled at {n_} vertices")
        for i_, (e_, nrm_, z_) in enumerate(lots.edges()):
            cols = [e_ + nrm_ * w_ for w_ in (0.0, 0.5, car_parks.EDGE_W)]
            p_ = np.stack([np.column_stack([*L(c_[:, 0], c_[:, 1])[:1], z_, L(c_[:, 0], c_[:, 1])[1]]) for c_ in cols], 1)
            pending_verges.append((f"1GRASS_verge_park_{i_}", p_.reshape(-1, 3), None))
    # pads: their vertices, the midpoints of their triangles and of their sides, for the terrain's safety net (the same
    # points as validate(): an edge of the flat area next to a cut slope)
    pad_pts = [np.vstack([P_, P_[T_].mean(1)] + [(P_[T_[:, a_]] + P_[T_[:, b_]]) / 2 for a_, b_ in ((0, 1), (1, 2), (2, 0))])
               for P_, U_, T_, s_ in [*vp_pads, *lot_meshes]]
    nlow = clamp_under_roads(tiles, strokes, fillets, extra=pad_pts)
    log(f"terrain lowered under the carriageway (safety net): {nlow} vertices")
    tz_v = terrain_sampler(tiles)
    skirts = {}                                          # (bx, by, 250 m tile) -> [(pos, tris, normals)]
    n_narrow = n_rows0 = n_rows1 = 0
    for name, p, t in pending_verges:
        # the sunk one, under the others also on the outside (where it crosses a fill's verge)
        cover = VERGE_COVER / 2 if "_sunk_" in name else VERGE_COVER
        n_rows0 += len(p) // 3
        if "_wedge_" in name:                             # on carriageways, not on the terrain: as it is
            lx, ly = W(p[:, 0], p[:, 2])
            bx, by = int(np.floor(lx.mean() / 1000)), int(np.floor(ly.mean() / 1000))
            verges.children.append(kn5.make_mesh(name, p, block_uv(lx, ly, bx, by), t, block_mat(bx, by)))
            n_rows1 += len(p) // 3
            continue
        if "_sunk_" not in name:                          # the sunk one lies under another carriageway
            q = narrow_verge(p, tz_v, cover)
            n_narrow += int(np.any(np.abs(q - p) > 1e-6, axis=1).reshape(-1, 3).any(1).sum())
            p = q
        p = drape_verge(densify_verge(drape_verge(p, tz_v, cover), tz_v), tz_v, cover)
        n_rows1 += len(p) // 3
        t = orient_up(p, strip_tris(len(p) // 3, 3))
        lx, ly = W(p[:, 0], p[:, 2])
        bx, by = int(np.floor(lx.mean() / 1000)), int(np.floor(ly.mean() / 1000))
        verges.children.append(kn5.make_mesh(name, p, block_uv(lx, ly, bx, by), t, block_mat(bx, by)))
        sk = verge_skirt(p, tz_v)
        if sk is not None:                                # merged by 250 m tiles: AC culls a mesh by its bounding sphere
            skirts.setdefault((bx, by, int(np.floor(lx.mean() / 250)), int(np.floor(ly.mean() / 250))), []).append(sk)
    nsk = 0
    for (bx, by, _tx, _ty), lst in sorted(skirts.items()):
        acc, nv = [], 0
        for item in lst + [None]:
            if item is None or (acc and nv + len(item[0]) > 60000):
                pos = np.vstack([a[0] for a in acc]); nrm = np.vstack([a[2] for a in acc])
                tris, o = [], 0
                for a in acc:
                    tris.append(a[1] + o); o += len(a[0])
                lx, ly = W(pos[:, 0], pos[:, 2])
                nd = kn5.make_mesh(f"VERGE_SKIRT_{bx}_{by}_{nsk}", pos, block_uv(lx, ly, bx, by), np.vstack(tris),
                                   block_mat(bx, by), normals=nrm)
                nd.cast_shadows = False
                verges.children.append(nd); nsk += 1
                acc, nv = [], 0
            if item is not None:
                acc.append(item); nv += len(item[0])
    log(f"verges: {n_rows0} rows laid on the terrain as {n_rows1} (split where it is rough); {n_narrow} rows narrowed "
        f"on rough ground; skirts under their outer edge: {nsk} meshes")
    # group tiles into 1 km blocks (or less if they exceed 65k vertices)
    fronts = {}
    holes = SX.portal_holes(tiles, strokes, fronts)
    tube = SX.tube_top(strokes)
    if holes:
        log(f"tunnel portals: {sum(int(h.sum()) for h in holes.values())} terrain cells removed")
    blocks = {}
    for tx, ty, res, X, Y, H in tiles:
        blocks.setdefault((int(tx // 1000), int(ty // 1000)), []).append(
            ((int(tx // 500), int(ty // 500)), res, X, Y, H, holes.get((int(round(tx)), int(round(ty)))),
             fronts.get((int(round(tx)), int(round(ty))))))
    nverts = 0
    rmask = rocks.load(log) if rocks.FACES else None
    houses = None
    if rmask is not None:
        import villages
        houses = villages.footprint_mask(margin=rocks.KeepOut.HOUSE)
    keep_rock = rocks.KeepOut(strokes, vp.pads + lots.areas(), houses)
    faces = slopes.Faces(strokes, natural=sample, rock=rmask, keep_out=keep_rock)
    import field_crops
    fields = field_crops.Fields()
    import dirt
    earth = dirt.Dirt(TEX)                                  # bare earth: its own surface for the physics (1DIRT_*)
    import vineyards
    nograss = dirt.NoGrass(vines=vineyards.in_vineyard() if getattr(M.C, "VINEYARDS", None) else None,
                           wet=lambda x, y: water.wet(x, y, sample))   # no grass or crops in vineyards or water
    for (bx, by), lst in sorted(blocks.items()):
        acc_p, acc_u, acc_t, cnt, part = [], [], [], 0, 0
        def flush():
            nonlocal acc_p, acc_u, acc_t, cnt, part
            if acc_p:
                whole = kn5.make_mesh(f"1GRASS_terrain_{bx}_{by}_{part}", np.vstack(acc_p), np.vstack(acc_u), np.vstack(acc_t),
                                      block_mat(bx, by))
                for bare, piece in nograss.split(whole, W):
                    for crop, mesh in fields.split(piece, W) if not bare else [(None, piece)]:
                        if crop:
                            mesh.material = crop_mat(bx, by, crop)
                            terr.children.append(mesh)
                            continue                        # a crop stays grass, whatever the colour of the photo
                        for kind, m_ in earth.split(mesh, W, bx, by):
                            if bare or kind != "grass":     # vineyard, water, earth or rock: no GrassFX material (grass is by colour)
                                m_.material = bare_mat(bx, by)
                            terr.children.append(m_)
                part += 1
            acc_p, acc_u, acc_t, cnt = [], [], [], 0
        # meshes of 500 m at most: in high mountains a 1 km block with 800 m of height difference exceeds the bounding
        # sphere AC accepts
        lst = sorted(lst, key=lambda e: e[0])
        last_q = None
        for q_, res, X, Y, H, hole, front in lst:
            if last_q is not None and q_ != last_q:
                flush()
            last_q = q_
            p, u, t = tile_mesh(X, Y, H, skirt=2.0 if res <= 10 and not rocks.RELIEF else 6.0, bx=bx, by=by, hole=hole,
                                floor=tube, patch=front)
            # slope faces next to the roads and natural walls: their own mesh (slopes.py)
            p, u, t = faces.split(p, u, t, W, ngrid=X.shape[0] ** 2, block=(bx, by), works=res <= 5.0)
            if cnt + len(p) > 65000:
                flush()
            acc_t.append(t + cnt); acc_p.append(p); acc_u.append(u); cnt += len(p)
            nverts += len(p)
        flush()
    log(f"terrain: {len(tiles)} tiles, {nverts / 1e6:.2f} M vertices, {len(terr.children)} meshes")
    if fields.parcels:
        log(fields.summary())
    if earth.total:
        log(earth.summary())
    if nograss.total:
        log(nograss.summary())
    if faces.parts:
        # one material per type and 1 km block: grey with the brightness of that block's orthophoto
        for (kind, (bx_, by_)), parts in sorted(faces.parts.items()):
            key_ = f"talud_{kind}_{bx_}_{by_}"
            add_tex(f"svz_{key_}.dds", dds.encode_bc(slopes.texture(kind, bx_, by_), "DXT1"))
            k.materials.append(material(f"svz_{key_}", f"svz_{key_}.dds", amb=0.24, dif=0.26, spec=0.02, exp=8))
            mid[key_] = len(k.materials) - 1
            for i, (p, u, t) in enumerate(rp0.merge(parts, 60000, tile=500.0)):
                terr.children.append(kn5.make_mesh(f"1GRASS_{key_}_{i}", p, u, t, mid[key_]))
        log(faces.summary())

    def rock_materials(cen):
        import terrain_tex
        alb, nrm_ = rocks.saved_texture()
        add_tex("svz_rock_nm.dds", dds.encode_bc(nrm_, "DXT1"))
        for c_, rgb_ in enumerate(cen):
            img_ = np.clip(alb[..., None] * rgb_ * terrain_tex.WARM * rocks.FACE_LIGHT, 0, 1)
            add_tex(f"svz_rock_{c_}.dds", dds.encode_bc((img_ * 255).astype(np.uint8), "DXT1"))
            k.materials.append(material(f"svz_rock_{c_}", f"svz_rock_{c_}.dds", amb=0.23, dif=0.24, spec=0.02, exp=8,
                                        nm="svz_rock_nm.dds"))
            mid[f"rock_{c_}"] = len(k.materials) - 1
    rock_cen = None                                   # colours of the rock: materials rock_0, rock_1...
    if rmask is not None:
        faces.natural_parts += [(np.column_stack([*L(P_[:, 0], P_[:, 1]), P_[:, 2]])[:, [0, 2, 1]], T_, U_)
                                for P_, T_, U_ in slopes.rock_faces(strokes, terrain_sampler(tiles))]
        if faces.natural_parts:
            rock_cen, groups_ = faces.natural_meshes(W)
            rock_materials(rock_cen)
            for (c_, wall_), parts in sorted(groups_.items()):
                for i, (p, u, t) in enumerate(rp0.merge(parts, 60000, tile=500.0)):
                    terr.children.append(kn5.make_mesh(f"{'1WALL' if wall_ else '1GRASS'}_rock_{c_}_{i}", p, u, t, mid[f"rock_{c_}"]))
        log(faces.natural_summary())
    if has_sea():
        from PIL import Image as _Im
        sea_rgb = np.zeros((64, 64, 3), np.uint8); sea_rgb[...] = (22, 64, 88)
        add_tex("svz_sea.dds", dds.encode_bc(sea_rgb, "DXT1"))
        nm_ = np.zeros((64, 64, 3), np.uint8); nm_[...] = (128, 128, 255)
        add_tex("svz_sea_nm.dds", dds.encode_bc(nm_, "DXT1"))
        msea = kn5.Material("svz_sea", shader="ksPerPixel")
        for pn, val in (("ksAmbient", 0.35), ("ksDiffuse", 0.35), ("ksSpecular", 0.9), ("ksSpecularEXP", 120.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.0)):
            msea.prop(pn, val)
        msea.textures = [("txDiffuse", 0, "svz_sea.dds")]
        k.materials.append(msea); mid["sea"] = len(k.materials) - 1
        snode = kn5.Node("SEA"); root.children.append(snode)
        for nm, p_, u_, t_ in sea_meshes():
            nd = kn5.make_mesh(nm, p_, u_, t_, mid["sea"]); nd.cast_shadows = False
            snode.children.append(nd)
        log(f"sea: {len(snode.children)} tiles of 1 km at height {SEA_LEVEL} m (+{SEA_MARGIN / 1000:.0f} km around)")
    import horizon
    if horizon.ON:                       # background relief ring (horizon.py): no physics, no shadows
        tx0, ty0 = np.ceil(ext[0] / 250) * 250, np.ceil(ext[1] / 250) * 250
        tx1, ty1 = np.floor(ext[2] / 250) * 250, np.floor(ext[3] / 250) * 250
        want = (horizon.INNER[0] * 1000, horizon.INNER[1] * 1000, (horizon.INNER[2] + 1) * 1000, (horizon.INNER[3] + 1) * 1000)
        if (tx0, ty0, tx1, ty1) != tuple(float(v) for v in want):
            raise SystemExit(f"horizon: the terrain covers {(tx0, ty0, tx1, ty1)} and the ring starts at {want}: "
                             "there would be a gap between the two")
        add_tex("svz_hz_mask.dds", (TEX / "hz_mask.dds").read_bytes())
        hnode = kn5.Node("HORIZON"); root.children.append(hnode)
        hv = 0; hmat = {}
        for nm, p_, u_, t_, (hx, hy) in horizon.meshes(L):
            key = f"hz_{hx}_{hy}"
            if key in hmat:
                nd = kn5.make_mesh(nm, p_, u_, t_, hmat[key]); nd.cast_shadows = False
                hnode.children.append(nd); hv += len(p_)
                continue
            add_tex(f"svz_{key}_d.dds", (TEX / f"{key}_d.dds").read_bytes())
            m = kn5.Material(f"svz_horizon_{hx}_{hy}", shader="ksMultilayer_fresnel_nm")
            for pn, val in (("ksAmbient", 0.23), ("ksDiffuse", 0.2), ("ksSpecular", 0.0), ("ksSpecularEXP", 5.0),
                            ("ksEmissive", 0.0), ("ksAlphaRef", 0.0), ("multR", 1 / 2.0), ("multG", 1 / 3.0),
                            ("multB", 1 / 4.0), ("multA", 1 / 2.5), ("magicMult", 1.0), ("fresnelC", 0.0),
                            ("fresnelEXP", 2.0), ("fresnelMaxLevel", 0.0), ("tarmacSpecularMultiplier", 0.0),
                            ("detailNMMult", 0.0)):
                m.prop(pn, val)
            m.textures = [("txDiffuse", 0, f"svz_{key}_d.dds"), ("txMask", 1, "svz_hz_mask.dds"),
                          ("txDetailR", 2, "svz_detail_R.dds"), ("txDetailG", 3, "svz_detail_G.dds"),
                          ("txDetailB", 4, "svz_detail_B.dds"), ("txDetailA", 5, "svz_detail_A.dds"),
                          ("txDetailNM", 21, "svz_flat_nm.dds")]
            k.materials.append(m); hmat[key] = len(k.materials) - 1     # outside GRASS_MATERIALS (CSP)
            nd = kn5.make_mesh(nm, p_, u_, t_, hmat[key]); nd.cast_shadows = False
            hnode.children.append(nd); hv += len(p_)
        log(f"horizon: {len(hnode.children)} meshes, {hv / 1e6:.2f} M vertices, {horizon.KM} km ring at "
            f"{horizon.RES:.0f} m")
    # asphalt -> terrain step where there is no verge (junctions): terrain 0.3 m from the edge against the edge height
    tz_ = terrain_sampler(tiles); steps = []
    for st in strokes:
        for side in (1, -1):
            rows = np.flatnonzero(st.keep & st.verge_skip[side] & ~st.verge_sunk[side]  # without sunk or wedge verge
                                  & ~getattr(st, "verge_wedge", {}).get(side, np.zeros(len(st.xy), bool)))
            if len(rows):
                q = st.xy[rows] + (side * (st.hwv[rows] + 0.3))[:, None] * st.left[rows]
                on_other = np.zeros(len(q), bool)          # points on asphalt (another road or fill): do not count
                for f in fillets:
                    if np.min(np.linalg.norm(q - f["center"], axis=1)) < max(40, f.get("reach", 0)):
                        from matplotlib.path import Path as _MP
                        on_other |= _MP(f["poly"]).contains_points(q, radius=0.3) | _MP(f["poly"]).contains_points(q, radius=-0.3)
                for o in strokes:
                    if o is st:
                        continue
                    d_, j_ = o.tree.query(q)
                    on_other |= (d_ < o.hwv[j_] + 0.2) & o.keep[j_] & (o.free[j_] != 2)
                if (~on_other).any():
                    steps.append((st.edge_z(rows, side) - tz_(q[:, 0], q[:, 1]))[~on_other])
    if steps:
        st_ = np.concatenate(steps); st_ = st_[np.isfinite(st_)]
        log(f"step on leaving the asphalt without a verge: median {np.median(st_):.2f} m, p95 {np.percentile(st_, 95):.2f} m, "
            f"max {st_.max():.2f} m ({len(st_)} points)")

    # road markings (roads with lines according to the orthophoto; solid where there is no overtaking visibility)
    mrng = np.random.default_rng(23)
    add_tex("svz_center.dds", dds.encode_bc((np.clip(mk.center_atlas(mrng), 0, 1) * 255).astype(np.uint8), "DXT5"))
    marr, mcells = mk.marks_atlas(mrng)
    add_tex("svz_marks.dds", dds.encode_bc((np.clip(marr, 0, 1) * 255).astype(np.uint8), "DXT5"))
    add_tex("svz_studs.dds", dds.encode_bc(np.full((16, 16, 3), 235, np.uint8), "DXT1"))
    line_mats = [("svz_center", "svz_center.dds"), ("svz_marks", "svz_marks.dds")]
    if worn_cls:
        add_tex("svz_center_worn.dds", dds.encode_bc((np.clip(mk.center_atlas(np.random.default_rng(31), True), 0, 1) * 255).astype(np.uint8), "DXT5"))
        line_mats.append(("svz_center_worn", "svz_center_worn.dds"))
    for nm_, tex_ in line_mats:
        m_ = kn5.Material(nm_, alpha_tested=True)
        for pn, val in (("ksAmbient", 0.27), ("ksDiffuse", 0.27), ("ksSpecular", 0.1), ("ksSpecularEXP", 30.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            m_.prop(pn, val)
        m_.textures = [("txDiffuse", 0, tex_)]
        k.materials.append(m_); mid[nm_] = len(k.materials) - 1
    k.materials.append(material("svz_studs", "svz_studs.dds", amb=0.3, dif=0.3, spec=0.6, exp=60)); mid["svz_studs"] = len(k.materials) - 1
    node_pts = [np.array((n["x"], n["y"])) for n in NET["nodes"]
                if any(n["id"] in [e for e in st_.ends if isinstance(e, int)] for st_ in strokes)]
    strips, worn_strips, marks_p, stud_p = [], [], [], []
    stats = []
    for st in strokes:
        grids = road_grid(st)
        if mk.center(st):
            types = mk.line_types(st, mk.no_passing(st, tz_, None), node_pts)
            for Q, UV in mk.center_meshes(st, grids, types, None):
                strips.append(mk.grid_mesh(Q, UV))
            for Q, UV in mk.center_meshes(st, grids, types, None, surface.WORN):
                worn_strips.append(mk.grid_mesh(Q, UV))
            for Q, UV in mk.return_arrows(st, grids, types, mcells):
                marks_p.append(mk.grid_mesh(Q, UV))
            cont = np.mean((types[1] == mk.CONT) | (types[-1] == mk.CONT))
            stats.append(f"{st.ref} {cont * 100:.0f} %")
        for Q, UV in mk.junction_marks(st, grids, strokes, find_main, mcells):
            marks_p.append(mk.grid_mesh(Q, UV))
        for Q, UV in roundabouts.marks(st, grids, mcells, mk.rect_world):
            marks_p.append(mk.grid_mesh(Q, UV))
        # the edge line is painted in the texture at edge_line / class hw of the half-width, and the carriageway is
        # stretched to st.hwv: the column of the grid (in units of st.hw) where the line lies is edge_line * st.hw / class hw
        stud_p += mk.studs(st, grids, L, SECTIONS[st.cls]["edge_line"] * st.hw / SECTIONS[st.cls]["hw"])
        if st.splits:
            strips += [mk.grid_mesh(Q, UV) for Q, UV in ramps.paint(st, SECTIONS[st.cls]["edge_line"] if mk.edges(st) else None, L)]
            marks_p += [mk.grid_mesh(Q, UV) for Q, UV in ramps.give_way(st, mk.rect_world, mcells["yield"], L)]
    mnode = kn5.Node("ROAD_MARKINGS"); root.children.append(mnode)
    for nm_, parts_, mat_, lod_ in (("MARK_CENTER", strips, "svz_center", 450.0), ("MARK_CENTER_WORN", worn_strips, "svz_center_worn", 450.0),
                                    ("MARK_SYMBOLS", marks_p, "svz_marks", 200.0),
                                    ("MARK_STUDS", stud_p, "svz_studs", 350.0)):
        for i, (p, u, t) in enumerate(rp0.merge(parts_, 30000, tile=250.0)):
            nd = kn5.make_mesh(f"{nm_}_{i}", p, u, t, mid[mat_])
            nd.lod_out = lod_; nd.cast_shadows = False
            mnode.children.append(nd)
    log(f"road markings: solid centre line (some direction) {', '.join(stats)}; symbols {len(marks_p)}; cat's eyes {len(stud_p)}")

    # invisible perimeter wall at the terrain edge (of the cut, in a corridor that is cut)
    wp, wt = [], []
    for a, b in corridor.outline(ext, 20.0):
        base = len(wp)
        for q in (a, b):
            for z in (0.0, 1800.0):
                wp.append([*L(*q), z])
        wt += [[base, base + 1, base + 2], [base + 2, base + 1, base + 3], [base, base + 2, base + 1], [base + 2, base + 3, base + 1]]
    Wp = np.array(wp)[:, [0, 2, 1]]
    wall = kn5.make_mesh("1WALL_perimeter", Wp, np.zeros((len(Wp), 2)), np.array(wt), mid["concrete"])
    wall.visible = True; wall.renderable = False; wall.cast_shadows = False
    misc.children.append(wall)
    # corridor mode: invisible wall CORRIDOR["wall"] m from the roads (does not let one out into the low-resolution background)
    cw = corridor_walls(ext, terrain_sampler(tiles), mid["concrete"])
    misc.children += cw
    if corridor.ON:
        log(corridor.summary() + (f"; corridor wall: {len(cw)} meshes" if cw else ""))

    # roundabouts: red and white kerb of the central island (roundabouts.py), with collision and mountable
    kbs = roundabouts.kerb_mesh(strokes, terrain_sampler(tiles), L)
    isl = ramps.island_meshes(strokes, _fill, L)
    if kbs or isl:
        add_tex("svz_kerb.dds", dds.encode_bc(roundabouts.kerb_texture(), "DXT1"))
        k.materials.append(material("svz_kerb", "svz_kerb.dds", amb=0.3, dif=0.3, spec=0.05, exp=10))
        for i, kb in enumerate(kbs):
            kn = kn5.make_mesh(f"1KERB_roundabout_{i}", *kb, len(k.materials) - 1)
            kn.lod_out = 800.0
            misc.children.append(kn)
        log(f"roundabouts: {len(roundabouts.rings())} in OSM with radius >= {roundabouts.MIN_R:.0f} m; kerb on the ones passed through")
    if isl:
        for i, (kb, _) in enumerate(isl):
            kn = kn5.make_mesh(f"1KERB_island_{i}", *kb, len(k.materials) - 1)
            kn.lod_out = 800.0
            misc.children.append(kn)
        add_tex("svz_paving.dds", dds.encode_bc(ramps.paving_texture(np.random.default_rng(37)), "DXT1"))
        k.materials.append(material("svz_paving", "svz_paving.dds", amb=0.3, dif=0.3, spec=0.05, exp=10))
        for i, (_, pv) in enumerate(isl):
            if pv is not None:
                kn = kn5.make_mesh(f"1KERB_island_top_{i}", *pv, len(k.materials) - 1)
                kn.lod_out = 800.0
                misc.children.append(kn)
    hat = ramps.hatch(strokes, _fill, L)
    if hat:
        add_tex("svz_hatch.dds", dds.encode_bc(ramps.hatch_texture(), "DXT5"))
        m_ = kn5.Material("svz_hatch", alpha_tested=True)
        for pn, val in (("ksAmbient", 0.27), ("ksDiffuse", 0.27), ("ksSpecular", 0.1), ("ksSpecularEXP", 30.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            m_.prop(pn, val)
        m_.textures = [("txDiffuse", 0, "svz_hatch.dds")]
        k.materials.append(m_)
        for i, h_ in enumerate(hat):
            nd = kn5.make_mesh(f"MARK_HATCH_{i}", *h_, len(k.materials) - 1)
            nd.lod_out = 450.0; nd.cast_shadows = False
            mnode.children.append(nd)
    if isl or hat:
        log(f"roundabout islands: {len(isl)} with a kerb, {len(hat)} painted areas")

    # bridges and tunnels (structures.py): decks, parapets, abutments, piers, culverts, tubes, portals and luminaires
    import road_props as rp
    sparts, slamps = SX.meshes(strokes, wat.ground, fillets)           # the piers in the water reach the bed
    sparts += slopes.wall_parts(strokes, terrain_sampler(tiles))
    sparts += [q_ for q_ in wat.dam_parts() if corridor.on_ground(q_[2][:, 0], q_[2][:, 1]).all()]
    sparts += vp_walls
    for i_, (P_, U_, T_, surf_) in enumerate(vp_pads):          # drivable parking areas of the viewpoints
        X_, Z_ = L(P_[:, 0], P_[:, 1])
        roads.children.append(kn5.make_mesh(f"1ROAD_PAD_{i_}", np.column_stack([X_, P_[:, 2], Z_]), U_, T_, mid["plain"]))
    for i_, (P_, U_, T_, paved_) in enumerate(lot_meshes):      # car parks off the road: asphalt, or the photo of the terrain
        X_, Z_ = L(P_[:, 0], P_[:, 1])
        pos_, c_ = np.column_stack([X_, P_[:, 2], Z_]), np.floor(P_[T_][:, :, :2].mean(1) / 1000).astype(int)
        for b_, (bx, by) in enumerate([(0, 0)] if paved_ else np.unique(c_, axis=0).tolist()):
            t_ = T_ if paved_ else T_[(c_ == (bx, by)).all(1)]
            v_, t_ = np.unique(t_, return_inverse=True)
            uv_, mat_ = (U_[v_], mid["plain"]) if paved_ else (block_uv(P_[v_, 0], P_[v_, 1], bx, by), block_mat(bx, by))
            roads.children.append(kn5.make_mesh(f"1ROAD_PARK_{i_}_{b_}", pos_[v_], uv_, t_.reshape(-1, 3), mat_))
    bays = lots.paint(vp_pads)
    if bays:
        add_tex("svz_bays.dds", dds.encode_bc((np.clip(car_parks.texture(np.random.default_rng(41)), 0, 1) * 255).astype(np.uint8), "DXT5"))
        m_ = kn5.Material("svz_bays", alpha_tested=True)
        for pn, val in (("ksAmbient", 0.27), ("ksDiffuse", 0.27), ("ksSpecular", 0.1), ("ksSpecularEXP", 30.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            m_.prop(pn, val)
        m_.textures = [("txDiffuse", 0, "svz_bays.dds")]
        k.materials.append(m_)
        flat_ = [(np.column_stack([*L(P_[:, 0], P_[:, 1]), P_[:, 2]])[:, [0, 2, 1]], U_, T_) for P_, U_, T_ in bays]
        for i_, (p_, u_, t_) in enumerate(rp.merge(flat_, 30000, tile=250.0)):
            nd = kn5.make_mesh(f"MARK_BAYS_{i_}", p_, u_, t_, len(k.materials) - 1)
            nd.lod_out = 300.0; nd.cast_shadows = False
            mnode.children.append(nd)
        log(f"car parks: {lots.nbays} bays painted, {len(bays)} lines")
    wmeshes = []
    for nm_, *m_ in wat.meshes(terrain_sampler(tiles, holes)):
        m_ = corridor.trim(*m_)                             # beyond the cut of a corridor there is no bed for the water
        if m_ is not None:
            wmeshes.append((nm_, *m_))
    wmeshes = join_rivers(wmeshes)
    if wmeshes:
        add_tex("svz_water.dds", dds.encode_bc(np.full((64, 64, 3), (30, 66, 72), np.uint8), "DXT1"))
        mw = kn5.Material("svz_water", shader="ksPerPixel")
        for pn, val in (("ksAmbient", 0.3), ("ksDiffuse", 0.3), ("ksSpecular", 0.8), ("ksSpecularEXP", 100.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.0)):
            mw.prop(pn, val)
        mw.textures = [("txDiffuse", 0, "svz_water.dds")]
        k.materials.append(mw); mid["water"] = len(k.materials) - 1
        wnode_ = kn5.Node("WATER"); root.children.append(wnode_)
        for nm_, P_, U_, T_ in wmeshes:
            X_, Z_ = L(P_[:, 0], P_[:, 1])
            nd = kn5.make_mesh(nm_, np.column_stack([X_, P_[:, 2], Z_]), U_, T_, mid["water"])
            nd.cast_shadows = False
            wnode_.children.append(nd)
        WATER_MATS = ["svz_water"]
        log(f"water: {len(wmeshes)} surface meshes")
    if sparts or slamps:
        smid = {}
        for nm_, img in SX.textures(np.random.default_rng(31)).items():
            add_tex(f"svz_str_{nm_}.dds", dds.encode_bc(img, "DXT1"))
            amb_, dif_ = SX.MAT_LIGHT[nm_]
            k.materials.append(material(f"svz_str_{nm_}", f"svz_str_{nm_}.dds", amb=amb_, dif=dif_, spec=0.05, exp=12))
            smid[nm_] = len(k.materials) - 1
        stn = kn5.Node("STRUCTURES"); root.children.append(stn)
        groups = {}
        # everything non-drivable visible from both sides (low walls, parapets, walls, undersides of galleries and covered
        # viaducts): one passes under or behind it; the copy is visual only
        sparts = SX.split_parts(SX._both(sparts, mats=None))
        for mat_, role, P_, U_, T_ in sparts:
            X_, Z_ = L(P_[:, 0], P_[:, 1])
            groups.setdefault((mat_, role), []).append((np.column_stack([X_, P_[:, 2], Z_]), U_, T_))
        for (mat_, role), lst in sorted(groups.items()):
            pref = {"wall": "1WALL_STR", "road": "1ROAD_STR", "vis": "STR"}[role]
            for i, (p, u, t) in enumerate(rp.merge(lst, 30000)):
                stn.children.append(kn5.make_mesh(f"{pref}_{mat_}_{i}", p, u, t, smid[mat_]))
        for i, (P_, U_, T_) in enumerate(slamps):        # one mesh per luminaire: CSP puts a light in each
            X_, Z_ = L(P_[:, 0], P_[:, 1])
            nd = kn5.make_mesh(f"SVZ_TLAMP_{i}", np.column_stack([X_, P_[:, 2], Z_]), U_, T_, smid["tunnel_lamp"])
            nd.cast_shadows = False; nd.lod_out = 1500.0
            stn.children.append(nd)
        if SX.has_tunnels(strokes):
            EXT_EXTRA = SX.EXT_TUNNEL
        log(f"structures: {len(stn.children)} meshes, {len(slamps)} tunnel luminaires")

    # road furniture: guardrails on drops and edge posts
    add_tex("svz_guardrail.dds", dds.encode_bc(rp.tex_guardrail(), "DXT1"))
    add_tex("svz_delineator.dds", dds.encode_bc(rp.tex_delineator(), "DXT1"))
    mats_extra = {"guardrail": material("svz_guardrail", "svz_guardrail.dds", amb=0.3, dif=0.3, spec=0.4, exp=40),
                  "delineator": material("svz_delineator", "svz_delineator.dds", amb=0.3, dif=0.3, spec=0.1, exp=10)}
    for nm, m in mats_extra.items():
        k.materials.append(m); mid[nm] = len(k.materials) - 1
    propn = kn5.Node("PROPS"); root.children.append(propn)
    beams_all, posts_all, walls_all, delis, rail_sides = [], [], [], [], []
    gr_len = stone_len = 0.0
    import stone_rails                                   # granite blocks on the narrow, worn roads above a large drop
    stone_opt, stones_all = stone_rails.options(), []
    tz = terrain_sampler(tiles)
    space = rp.RoadSpace(strokes, fillets)
    for st in strokes:
        sides = rp.guardrail_sides(st, tz, sample, space)
        rail_sides.append(sides)
        stone = stone_rails.choose(st, sides, sample, stone_opt)
        b_, p_, w_ = rp.guardrail_meshes(st, stone_rails.metal(sides, stone), L)
        beams_all += b_; posts_all += p_; walls_all += w_
        b_, w_ = stone_rails.meshes(st, stone, L)
        stones_all += b_; walls_all += w_
        stone_len += sum(m.sum() for m in stone.values()) * STEP
        gr_len += sum(m.sum() for m in sides.values()) * STEP
        delis += rp.delineators(st, L, space=space, skip=stone)
    for i, (p, u, t) in enumerate(rp.merge(beams_all, 20000)):
        propn.children.append(kn5.make_mesh(f"GUARDRAIL_{i}", p, u, t, mid["guardrail"]))
    for i, (p, u, t) in enumerate(rp.merge(posts_all, 20000)):
        propn.children.append(kn5.make_mesh(f"GUARDRAIL_POSTS_{i}", p, u, t, mid["guardrail"]))
    if stones_all:
        add_tex("svz_stone_rail.dds", dds.encode_bc(stone_rails.texture(), "DXT1"))
        k.materials.append(material("svz_stone_rail", "svz_stone_rail.dds", amb=0.3, dif=0.3, spec=0.03, exp=8))
        mid["stone_rail"] = len(k.materials) - 1
    for i, (p, u, t) in enumerate(rp.merge(stones_all, 20000)):
        propn.children.append(kn5.make_mesh(f"GUARDRAIL_STONE_{i}", p, u, t, mid["stone_rail"]))
    for i, (p, u, t) in enumerate(rp.merge(walls_all, 20000)):
        wnode = kn5.make_mesh(f"1WALL_guardrail_{i}", p, u, t, mid["concrete"])
        wnode.visible = True; wnode.renderable = False; wnode.cast_shadows = False   # Kunos convention: physics yes, drawing no
        propn.children.append(wnode)
    for i, (p, u, t) in enumerate(rp.merge(delis, 20000)):
        dn = kn5.make_mesh(f"DELINEATORS_{i}", p, u, t, mid["delineator"])
        dn.lod_out = 600.0
        propn.children.append(dn)
    log(f"guardrails: {gr_len / 1000:.1f} km ({stone_len / 1000:.1f} km of stone); edge posts: {len(delis) // 2}")

    # fences and housing estate gates (config FENCES / GATES)
    import roadside
    if roadside.FENCES or roadside.GATES:
        rmid = {}
        for nm, (img, alpha) in roadside.textures().items():
            add_tex(f"svz_rs_{nm}.dds", dds.encode_bc(img, "DXT5" if alpha else "DXT1"))
            m = material(f"svz_rs_{nm}", f"svz_rs_{nm}.dds", amb=0.28, dif=0.3, spec=0.05, exp=12)
            if alpha:
                m.alpha_tested = True; m.prop("ksAlphaRef", 0.5)
            k.materials.append(m); rmid[nm] = len(k.materials) - 1
        rs_parts = roadside.fence_meshes(strokes, tz, space) + roadside.gate_meshes(strokes, tz)
        groups = {}
        for mat, P, U, T, coll in rs_parts:
            X, Z = L(P[:, 0], P[:, 1])
            groups.setdefault((mat, coll), []).append((np.column_stack([X, P[:, 2], Z]), U, T))
        for (mat, coll), lst in sorted(groups.items()):
            for i, (p, u, t) in enumerate(rp.merge(lst, 30000)):
                nd = kn5.make_mesh(f"{'1WALL_rs' if coll else 'RS'}_{mat}_{i}", p, u, t, rmid[mat])
                nd.lod_out = 900.0
                propn.children.append(nd)
        log(f"fences and gates: {len(rs_parts)} pieces")

    # overhead power lines (powerlines.py): towers, poles, cables and the collision of their feet
    import powerlines
    got = powerlines.plan(sample)
    if got:
        parts, walls, text = powerlines.meshes(got, tz, [(st.xy, st.z, st.hwv) for st in strokes])
        for nm, img in powerlines.textures().items():
            alpha = nm in powerlines.ALPHA
            add_tex(f"svz_{nm}.dds", dds.encode_bc(img, "DXT5" if alpha else "DXT1", sharp_alpha=0.5 if alpha else None)
                    if alpha else dds.encode_bc(img[..., :3], "DXT1"))
            m = material(f"svz_{nm}", f"svz_{nm}.dds", amb=0.28, dif=0.3, spec=0.1, exp=20)
            if alpha:
                m.alpha_tested = True; m.prop("ksAlphaRef", 0.5)
            k.materials.append(m); mid[nm] = len(k.materials) - 1
        powern = kn5.Node("POWER_LINES"); root.children.append(powern)
        groups = {}
        for mat, lod_, P, U, T in parts:
            X, Z = L(P[:, 0], P[:, 1])
            Q = np.column_stack([X, P[:, 2], Z])
            # long cables: split their triangles by zones, or the mesh would be too large to be drawn
            cell = np.floor(Q[T].mean(1)[:, [0, 2]] / 500).astype(int)
            for c in np.unique(cell, axis=0):
                t = T[(cell == c).all(1)]
                use, t = np.unique(t, return_inverse=True)
                groups.setdefault((mat, lod_), []).append((Q[use], U[use], t.reshape(-1, 3)))
        for (mat, lod_), lst in sorted(groups.items()):
            for i, (p, u, t) in enumerate(rp.merge(lst, 30000, tile=500.0)):
                nd = kn5.make_mesh(f"POWER_{mat}_{int(lod_)}_{i}", p, u, t, mid[mat])
                nd.lod_out = lod_; nd.cast_shadows = mat != "pw_cable"
                powern.children.append(nd)
        posts = []
        for P, T in walls:
            X, Z = L(P[:, 0], P[:, 1])
            posts.append((np.column_stack([X, P[:, 2], Z]), np.zeros((len(P), 2)), T))
        for i, (p, u, t) in enumerate(rp.merge(posts, 20000)):
            wnode = kn5.make_mesh(f"1WALL_power_{i}", p, u, t, mid["concrete"])
            wnode.visible = True; wnode.renderable = False; wnode.cast_shadows = False
            powern.children.append(wnode)
        log(text)

    # fences, low walls and walls (barriers.py): OSM, the fill next to houses and the new FENCES, placed before the trees,
    # which stay clear of them; their meshes come after the signs
    import barriers
    bdrops = []
    if vp.pads:
        bdrops.append(("viewpoint", vp.drop))
    if lots.lots:
        bdrops.append(("car park", lambda x, y: lots.drop(x, y, 0.3)))
    if wat.lakes or wat.flows:
        bdrops.append(("water", wat.drop))
    if any(st.splits for st in strokes):
        bdrops.append(("ramp", ramps.drop(0.8)))
    barrier_lines, bgone, bplan = barriers.build(strokes, tz, space, rail_sides, bdrops)

    # vertical signage (placed before the trees, which keep the view of the signs free; drawn further down)
    import signs as sg_
    sgl = sg_.place(strokes, find_main, tz)
    cst = sg_.place.stats
    log(f"curves: {cst['curve']} curve signs ({cst['advise']} with advisory speed, {cst['hidden']} for a hidden "
        f"curve), {cst['series']} for a series of curves")
    import region_signs as rs_                             # before the pass signs, which move away from them
    rsl = rs_.place(strokes, log)
    import pass_signs as ps_                               # mountain passes: at the summit, one per direction
    sgl += ps_.place(strokes, log, avoid=rsl)
    clear = sg_.Clearance(strokes, fillets)                 # no post on the asphalt (tight curves, junctions)
    chev = sg_.chevron_panels(strokes, clear)
    import direction_signs as ds_                          # advance signs (with the signs) and arrows at junctions
    dpre, darr = ds_.place(strokes, sg_.place.town_of, clear, log)
    sgl += dpre

    # loose rocks and outcrops (stones.py)
    stone_drop = None
    if rocks.STONES > 0:
        import barriers
        import lush
        import stones
        import villages
        import vineyards
        t0 = time.time()
        smask = rocks.load(log)
        no_ = [keep_rock, vineyards.in_vineyard(), villages.footprint_mask() if M.OSM_BUILDINGS.exists() else None,
               ramps.drop(stones.EDGE_BIG) if any(st.splits for st in strokes) else None,
               wat.drop if wat.lakes or wat.flows else None,
               (lambda x, y: barriers.tree_mask(barrier_lines, x, y)) if barrier_lines else None]
        no_ = [f_ for f_ in no_ if f_ is not None]
        seen = [(x["p"], x["face"]) for x in list(sgl) + list(chev) + list(rsl) if "p" in x and "face" in x]
        seen = tuple(np.array([np.asarray(e_[i_], float)[:2] for e_ in seen]).reshape(-1, 2) for i_ in (0, 1))
        sq = stones.place(smask, strokes, terrain_sampler(tiles, holes), amount=rocks.STONES,
                          drop=lambda x, y: np.logical_or.reduce([f_(x, y) for f_ in no_]),
                          sight=lambda x, y: lush.sign_free(seen, x, y))
        if len(sq["x"]):
            if rock_cen is None:
                rock_cen, _ = rocks.tints(smask.tint_at(sq["x"], sq["y"]))
                rock_materials(rock_cen)
            drawn, solid = stones.meshes(sq, lambda x, y: cKDTree(rock_cen).query(smask.tint_at(x, y))[1])
            snode = kn5.Node("ROCKS"); root.children.append(snode)

            def to_kn5(P_):
                return np.column_stack([*L(P_[:, 0], P_[:, 1]), P_[:, 2]])[:, [0, 2, 1]]
            nvs = 0
            for ((i_, j_), large, c_), parts in drawn.items():
                for n_, (P_, N_, uv_, T_) in enumerate(parts):
                    node = kn5.make_mesh(f"ROCKS_{'L' if large else 'S'}_{i_}_{j_}_{c_}_{n_}", to_kn5(P_), uv_, T_,
                                         mid[f"rock_{c_}"], normals=np.column_stack([N_[:, 0], N_[:, 2], -N_[:, 1]]))
                    node.lod_out = 600.0 if large else 150.0
                    node.cast_shadows = large
                    snode.children.append(node); nvs += len(P_)
            for i, (p, u, t) in enumerate(rp.merge([(to_kn5(P_), np.zeros((len(P_), 2)), T_) for P_, T_ in solid], 20000,
                                                   tile=250.0)):
                node = kn5.make_mesh(f"1WALL_rocks_{i}", p, u, t, mid["concrete"])
                node.visible = True; node.renderable = False; node.cast_shadows = False      # physics only, as guardrails
                snode.children.append(node)
            stone_drop = stones.drop_trees(sq)
            log(f"loose rocks: {len(sq['x'])}, {len(solid)} of them with collision, {nvs / 1e6:.2f} M vertices "
                f"({time.time() - t0:.1f} s)")
        else:
            log("loose rocks: 0")

    # round rocks on the banks of rivers, streams and lakes (bank_rocks.py)
    if water.ROCKS > 0 and (wat.lakes or wat.flows or wat.rivers):
        import barriers
        import bank_rocks
        import vineyards
        import villages
        t0 = time.time()
        smask = rocks.load(log)                        # their colour: that of the rock of the map (None: grey)
        no_ = [keep_rock, vineyards.in_vineyard(), villages.footprint_mask() if M.OSM_BUILDINGS.exists() else None,
               ramps.drop(0.8) if any(st.splits for st in strokes) else None,
               (lambda x, y: barriers.tree_mask(barrier_lines, x, y)) if barrier_lines else None]
        no_ = [f_ for f_ in no_ if f_ is not None]
        hw_ = np.concatenate([st.hwv[st.keep] for st in strokes])
        bq = bank_rocks.place(wat.banks(), terrain_sampler(tiles, holes), amount=water.ROCKS,
                              drop=lambda x, y: np.logical_or.reduce([f_(x, y) for f_ in no_]),
                              road=(wat.all_roads, hw_))
        if len(bq["x"]):
            if rock_cen is None:
                rock_cen = rocks.tints(smask.tint_at(bq["x"], bq["y"]))[0] if smask is not None else np.array([[0.55, 0.53, 0.50]])
                rock_materials(rock_cen)
            rtree_ = cKDTree(rock_cen)
            tint_ = (lambda x, y: rtree_.query(smask.tint_at(x, y))[1]) if smask is not None else (lambda x, y: np.zeros(len(x), int))
            drawn, solid = bank_rocks.meshes(bq, tint_)
            bnode = kn5.Node("BANKROCKS"); root.children.append(bnode)
            nvb = 0
            for ((i_, j_), c_), parts in drawn.items():
                for n_, (P_, N_, uv_, T_) in enumerate(parts):
                    node = kn5.make_mesh(f"BANKROCKS_{i_}_{j_}_{c_}_{n_}", np.column_stack([*L(P_[:, 0], P_[:, 1]), P_[:, 2]])[:, [0, 2, 1]],
                                         uv_, T_, mid[f"rock_{c_}"], normals=np.column_stack([N_[:, 0], N_[:, 2], -N_[:, 1]]))
                    node.lod_out = 300.0
                    node.cast_shadows = False
                    bnode.children.append(node); nvb += len(P_)
            for i, (p, u, t) in enumerate(rp.merge([(np.column_stack([*L(P_[:, 0], P_[:, 1]), P_[:, 2]])[:, [0, 2, 1]],
                                                     np.zeros((len(P_), 2)), T_) for P_, T_ in solid], 20000, tile=250.0)):
                node = kn5.make_mesh(f"1WALL_bankrocks_{i}", p, u, t, mid["concrete"])
                node.visible = True; node.renderable = False; node.cast_shadows = False      # physics only, as guardrails
                bnode.children.append(node)
            bank_drop = bank_rocks.drop_trees(bq)
            if bank_drop is not None:
                prev_ = stone_drop
                stone_drop = bank_drop if prev_ is None else (lambda x, y, a_=prev_, b_=bank_drop: a_(x, y) | b_(x, y))
            log(f"bank rocks: {len(bq['x'])} ({int(bq['wet'].sum())} in the water), {len(solid)} of them with collision, "
                f"{nvb / 1e6:.2f} M vertices ({time.time() - t0:.1f} s)")
        else:
            log("bank rocks: 0")

    # trees: crossed planes with the atlas rendered in Blender
    atlas = M.BUILD / "trees" / "atlas.dds"
    if atlas.exists() and (M.BUILD / "trees" / "instances.npz").exists():
        import tree_mesh
        add_tex("svz_trees.dds", atlas.read_bytes())
        mt = kn5.Material("svz_trees", shader="ksTree", alpha_tested=True)
        for pn, val in (("ksAmbient", 0.22), ("ksDiffuse", 0.2), ("ksSpecular", 0.0), ("ksSpecularEXP", 10.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            mt.prop(pn, val)
        mt.textures = [("txDiffuse", 0, "svz_trees.dds")]
        k.materials.append(mt); mid["trees"] = len(k.materials) - 1
        scrub = M.BUILD / "trees" / "scrub.dds"        # the bushes have their own atlas
        if scrub.exists():
            add_tex("svz_scrub.dds", scrub.read_bytes())
            ms = kn5.Material("svz_scrub", shader="ksTree", alpha_tested=True)
            ms.props, ms.textures = dict(mt.props), [("txDiffuse", 0, "svz_scrub.dds")]
            k.materials.append(ms); mid["scrub"] = len(k.materials) - 1
        vegn = kn5.Node("VEGETATION"); root.children.append(vegn)
        ntrees = 0
        import vineyards
        drops = [vineyards.in_vineyard()]
        if M.OSM_BUILDINGS.exists():                   # no trees inside houses
            import villages
            drops.append(villages.footprint_mask())
        if vp.pads:                                    # nor inside the viewpoints
            drops.append(vp.drop)
        if lots.lots:                                  # nor in the car parks off the road
            drops.append(lots.drop)
        if any(st.splits for st in strokes):           # nor on the ramps of the split accesses
            drops.append(ramps.drop(0.5))
        if stone_drop is not None:                     # nor on the rocks
            drops.append(stone_drop)
        if rmask is not None:                          # nor through the rock next to the road
            drops.append(slopes.rock_foot(strokes))
        if wat.lakes or wat.flows:                     # nor in the lakes and wide rivers
            drops.append(wat.drop)
        if barrier_lines:                              # nor in the fences and walls
            drops.append(lambda x, y: barriers.tree_mask(barrier_lines, x, y))
        drops = [d_ for d_ in drops if d_ is not None]
        def drop_fn(x, y):
            return np.logical_or.reduce([d_(x, y) for d_ in drops])
        nvt = 0
        import lush                                    # leafy road edges (TREE_LUSH): not in front of the signs
        sv = [(x["p"], x["face"]) for x in list(sgl) + list(chev) + list(rsl) if "p" in x and "face" in x]
        sv = (np.array([np.asarray(p_, float)[:2] for p_, _ in sv]).reshape(-1, 2),
              np.array([np.asarray(f_, float)[:2] for _, f_ in sv]).reshape(-1, 2))
        trees_ = tree_mesh.prepare(terrain_sampler(tiles), drop=drop_fn if drops else None,
                                   drop_lush=lambda x_, y_: lush.sign_free(sv, x_, y_))
        reach = getattr(M.C, "TREE_COLLISION", 10.0)
        if reach:                                      # solid trunks near the asphalt; before the meshes, which they shift
            t0 = time.time()
            asphalt = []
            for nd in root.walk():
                if nd.cls == 2 and nd.name.startswith("1ROAD") and not nd.name.startswith("1ROAD_TUN"):
                    p_ = nd.vertices["pos"].astype(float)
                    asphalt.append(np.column_stack([p_[:, 0] + OX, OY - p_[:, 2]])[nd.indices.reshape(-1, 3).astype(int)])
            prisms, cs = tree_mesh.trunk_prisms(trees_, L, np.concatenate(asphalt), reach)
            coll = kn5.Node("TREE_COLLISION"); root.children.append(coll)
            for name, p, t in prisms:
                node = kn5.make_mesh(name, p, np.zeros((len(p), 2)), t, mid["concrete"])
                node.visible = True; node.renderable = False; node.cast_shadows = False      # physics only, as guardrails
                coll.children.append(node)
            log(f"trunks with collision: {cs['trunks']} ({cs['triangles']} triangles, {len(prisms)} meshes), "
                f"{cs['too_close']} left out closer than {tree_mesh.COLL_GAP:.0f} m to the asphalt, "
                f"{cs['unmeasured']} with the radius from the height (trunk not seen in the sprite); trunk drawn "
                f"{cs['error_typical'] * 100:.0f} cm from its prism (median), up to {cs['error'] * 100:.0f} cm "
                f"({time.time() - t0:.1f} s)")
            if cs["no_source"]:
                log(f"   {cs['no_source']} of them with an atlas from an older version: run trees again to stand each "
                    "prism on the drawn trunk")
        for name, p, u, t, nr, is_near, nt in tree_mesh.tree_groups(L, P=trees_):
            node = kn5.make_mesh(name, p, u, t, mid["scrub" if name.startswith("SCRUB") else "trees"], normals=nr)
            node.lod_out = 900.0 if is_near else 2500.0
            node.cast_shadows = is_near
            if name.startswith("SCRUB_N") and getattr(M.C, "TREE_LUSH", {}) is not None:
                node.lod_out = 300.0                   # bushes near the road: seen close only, no shadow
                node.cast_shadows = False
            vegn.children.append(node)
            ntrees += nt; nvt += len(p)
        log(f"trees: {ntrees} in {len(vegn.children)} meshes, {nvt / 1e6:.2f} M vertices")
        nroof = vroof = 0                              # branch tunnel: crowns over the road (trees.roof)
        for name, p, u, t, nr, nc in tree_mesh.roof_groups(L, terrain_sampler(tiles),
                                                            drop=lambda x_, y_: lush.sign_free(sv, x_, y_)):
            node = kn5.make_mesh(name, p, u, t, mid["trees"], normals=nr)
            node.lod_out = 600.0
            node.cast_shadows = True
            vegn.children.append(node)
            nroof += nc; vroof += len(p)
        if nroof:
            log(f"roof over the road: {nroof} cards, {vroof} vertices")

    # vineyard: rows of autumn vines over the real rows of the orthophoto
    vines = M.BUILD / "vines"
    if (vines / "rows.npz").exists() and (vines / "vines.dds").exists():
        import vineyards
        add_tex("svz_vines.dds", (vines / "vines.dds").read_bytes())
        mv = kn5.Material("svz_vines", shader="ksTree", alpha_tested=True)
        for pn, val in (("ksAmbient", 0.24), ("ksDiffuse", 0.22), ("ksSpecular", 0.0), ("ksSpecularEXP", 10.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            mv.prop(pn, val)
        mv.textures = [("txDiffuse", 0, "svz_vines.dds")]
        k.materials.append(mv); mid["vines"] = len(k.materials) - 1
        vinen = kn5.Node("VINEYARD"); root.children.append(vinen)
        nv = 0
        for name, p, u, t, nr in vineyards.vine_groups(L, terrain_sampler(tiles)):
            node = kn5.make_mesh(name, p, u, t, mid["vines"], normals=nr)
            node.lod_out = 400.0
            node.cast_shadows = False
            vinen.children.append(node)
            nv += len(p)
        log(f"vineyard: {nv / 1e6:.2f} M vertices in {len(vinen.children)} meshes")

    # villages: stone and rendered houses with clay-tile roofs over the OSM footprints, churches with towers
    bfile = M.OSM_BUILDINGS
    if bfile.exists() and bfile.read_bytes()[:1] == b"{":
        import villages
        road_xy = np.vstack([st.xy for st in strokes])
        road_hw = np.concatenate([st.hwv for st in strokes])
        parts, nb, dropped = villages.village_meshes(terrain_sampler(tiles), road_xy, road_hw)
        vm = {}
        for nm, img in villages.textures({p_[0] for p_ in parts}).items():     # only the textures that are used
            add_tex(f"svz_bld_{nm}.dds", dds.encode_bc(img, "DXT1"))
            k.materials.append(material(f"svz_bld_{nm}", f"svz_bld_{nm}.dds", amb=0.24, dif=0.26,
                                        spec=0.06 if nm.startswith("roof") else 0.03, exp=12))
            vm[nm] = len(k.materials) - 1
        groups = {}
        for mat, P, uv, t in parts:
            c = P.mean(0)
            groups.setdefault((mat, int(np.floor(c[0] / HOUSE_CELL)), int(np.floor(c[1] / HOUSE_CELL))), []).append((P, uv, t))
        bn = kn5.Node("VILLAGES"); root.children.append(bn)
        for (mat, gx, gy), lst in sorted(groups.items()):
            chunks, cur, cnt = [], [], 0
            for P, uv, t in lst:
                if cnt + len(P) > 60000 and cur:
                    chunks.append(cur); cur, cnt = [], 0
                cur.append((P, uv, t + cnt)); cnt += len(P)
            if cur:
                chunks.append(cur)
            for ci, ch in enumerate(chunks):
                P = np.vstack([c[0] for c in ch]); U = np.vstack([c[1] for c in ch]); T = np.vstack([c[2] for c in ch])
                X, Z = L(P[:, 0], P[:, 1])
                pos = np.column_stack([X, P[:, 2], Z])
                # walls with collision (WALL); roofs visual only
                nm = f"{'BLD_ROOF' if mat.startswith('roof') else '1WALL_bld_' + mat}_{gx}_{gy}_{ci}"
                node = kn5.make_mesh(nm, pos, U, T, vm[mat])
                node.lod_out = 3000.0
                bn.children.append(node)
        log(f"villages: {nb} buildings ({dropped} discarded for standing on the carriageway), {len(bn.children)} meshes, "
            f"{len(vm)} materials")

    A = sg_.draw_atlas([k_ for x in sgl for k_ in [x["key"]] + x.get("sub", [])] + [x["key"] for x in chev]
                       + [k_ for x in darr for k_ in x["keys"]])
    add_tex("svz_signs.dds", dds.encode_bc(np.asarray(A.img), "DXT5"))
    log(f"sign atlas: {A.img.width} x {A.H} px" + (f", large signs at {A.scale:.0%} to fit"
                                                        if A.scale < 1 else ""))
    ms = kn5.Material("svz_signs", alpha_tested=True)
    for pn, val in (("ksAmbient", 0.3), ("ksDiffuse", 0.3), ("ksSpecular", 0.1), ("ksSpecularEXP", 20.0),
                    ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
        ms.prop(pn, val)
    ms.textures = [("txDiffuse", 0, "svz_signs.dds")]
    k.materials.append(ms); mid["signs"] = len(k.materials) - 1
    plates, sposts = sg_.meshes(sgl, A, L, clear)
    n_mv = sum(bool(x.get("moved")) for x in sgl); n_dr = sum(bool(x.get("dropped")) for x in sgl)
    n_sm = sum(bool(x.get("small")) for x in sgl)
    from collections import Counter
    why = Counter(x["why"] for x in sgl if x.get("dropped"))       # why there was no room
    sgl = [x for x in sgl if not x.get("dropped")]
    log(f"signs that stood on the carriageway, another sign or a tunnel / bridge: {n_mv} moved along the road, "
        f"{n_sm} of small size, {n_dr} removed"
        + (" (" + ", ".join(f"{k_}: {v_}" for k_, v_ in sorted(why.items())) + ")" if n_dr else ""))
    cpl, cpo = sg_.panel_meshes(chev, A, L)
    plates += cpl; sposts += cpo
    log(f"chevron panels: {len(chev)}")
    apl, apo = ds_.meshes(darr, A, L)
    plates += apl; sposts += apo
    chev = chev + darr                                      # in signs.json
    sn = kn5.Node("SIGNS"); root.children.append(sn)
    for i, (p, u, t) in enumerate(rp.merge(plates + sposts, 20000)):
        node = kn5.make_mesh(f"SIGNS_{i}", p, u, t, mid["signs"])
        node.lod_out = 700.0
        sn.children.append(node)
    cnt = {}
    for x in sgl:
        cnt[x["key"].split(":")[0]] = cnt.get(x["key"].split(":")[0], 0) + 1
    log(f"signs: {len(sgl)} " + ", ".join(f"{k_} {v_}" for k_, v_ in sorted(cnt.items())))

    # region signs (entry to country / community / province / district): automatic at boundary crossings
    # (common catalogue countries/<ISO>/) or REGION_SIGNS of maps/<id>/config.py
    if rsl:
        RA = rs_.draw_atlas({x["key"] for x in rsl})
        add_tex("svz_region_signs.dds", dds.encode_bc(np.asarray(RA.img), "DXT5"))
        mr = kn5.Material("svz_region_signs", alpha_tested=True)
        for pn, val in (("ksAmbient", 0.3), ("ksDiffuse", 0.3), ("ksSpecular", 0.1), ("ksSpecularEXP", 20.0),
                        ("ksEmissive", 0.0), ("ksAlphaRef", 0.5)):
            mr.prop(pn, val)
        mr.textures = [("txDiffuse", 0, "svz_region_signs.dds")]
        k.materials.append(mr); mid["region_signs"] = len(k.materials) - 1
        rpl, rpo = rs_.meshes(rsl, RA, L, ground=terrain_sampler(tiles))
        for i, (p, u, t) in enumerate(rp.merge(rpl + rpo, 20000)):
            node = kn5.make_mesh(f"REGION_SIGNS_{i}", p, u, t, mid["region_signs"])
            node.lod_out = 900.0
            sn.children.append(node)
        log("region signs: " + ", ".join(f"{x['key']} ({x['road']} s={x['s']:.0f})" for x in rsl))
    sg_.dump(sgl, chev + rsl, M.OUT / "signs.json")      # to review them with tools/sign_views.py

    # fences, low walls and walls: clear of the sign posts, which do not move
    import barriers
    posts = [p_[0][:, [0, 2]] for p_ in sposts + (rpo if rsl else [])]
    posts = np.column_stack(W(*np.vstack(posts).T)) if posts else np.zeros((0, 2))
    barrier_lines = barriers.clear_posts(barrier_lines, posts, bgone)
    for text in barriers.summary(barrier_lines, bgone, bplan):
        log(text)
    bparts = barriers.meshes(barrier_lines)
    if bparts:
        import roadside
        tex = dict(roadside.textures())
        tex.update(roadside.barrier_textures({p_[0] for p_ in bparts}))
        bmid = {}
        for nm in sorted({p_[0] for p_ in bparts}):
            img, alpha = tex[nm]
            file_ = f"svz_bar_{nm.replace(':', '_')}"
            add_tex(f"{file_}.dds", dds.encode_bc(img, "DXT5" if alpha else "DXT1"))
            m = material(file_, f"{file_}.dds", amb=0.28, dif=0.3, spec=0.05, exp=12)
            if alpha:
                m.alpha_tested = True; m.prop("ksAlphaRef", 0.5)
            k.materials.append(m); bmid[nm] = len(k.materials) - 1
        groups = {}
        for mat, lod_, P, U, T, coll in bparts:
            X, Z = L(P[:, 0], P[:, 1])
            groups.setdefault((mat, coll, lod_), []).append((np.column_stack([X, P[:, 2], Z]), U, T))
        barn = kn5.Node("BARRIERS"); root.children.append(barn)
        ntri = 0
        for (mat, coll, lod_), lst in sorted(groups.items()):
            for i, (p, u, t) in enumerate(rp.merge(lst, 30000)):
                name = f"{'1WALL_bar' if coll else 'BAR'}_{mat.replace(':', '_')}_{int(lod_)}_{i}"
                nd = kn5.make_mesh(name, p, u, t, bmid[mat])
                nd.lod_out = lod_
                barn.children.append(nd)
                ntri += len(t)
        log(f"barriers: {len(barn.children)} meshes, {ntri / 1000:.0f} k triangles")


    road_nodes = [n for n in roads.children + misc.children if n.cls == 2 and n.name.startswith("1ROAD")]
    validate(strokes, tiles, [n for n in road_nodes if not n.name.startswith("1ROAD_TUN")], fillets, holes)
    junction_views(strokes, fillets, M.OUT / "junctions.png")

    # street lighting in towns: lamp posts with luminaires; CSP turns on one light per head at night
    import layouts as lay
    import signs as sg2
    lamps = lay.streetlights(strokes, sg2.towns()[1])
    lamps = [q_ for q_ in lamps if not lots.drop(*q_[0], 0.5)]          # none in the way into a car park
    metal, heads = lay.lamp_meshes(lamps, L)
    add_tex("svz_lamp_metal.dds", dds.encode_bc(np.full((16, 16, 3), (92, 96, 98), np.uint8), "DXT1"))
    add_tex("svz_lamp_glass.dds", dds.encode_bc(np.full((16, 16, 3), (235, 225, 200), np.uint8), "DXT1"))
    k.materials.append(material("svz_lamp_metal", "svz_lamp_metal.dds", amb=0.3, dif=0.3, spec=0.3, exp=30))
    mid["lamp_metal"] = len(k.materials) - 1
    k.materials.append(material("svz_lamp_glass", "svz_lamp_glass.dds", amb=0.4, dif=0.4, spec=0.2, exp=20))
    mid["lamp_glass"] = len(k.materials) - 1
    ln = kn5.Node("STREETLIGHTS"); root.children.append(ln)
    for i, (p, u, t) in enumerate(rp.merge(metal, 30000)):
        nd = kn5.make_mesh(f"SVZ_POLES_{i}", p, u, t, mid["lamp_metal"]); nd.lod_out = 1200.0; ln.children.append(nd)
    for i, (p, u, t) in enumerate(heads):
        nd = kn5.make_mesh(f"SVZ_LAMP_{i}", p, u, t, mid["lamp_glass"]); nd.lod_out = 2500.0; ln.children.append(nd)
    log(f"street lights: {len(lamps)}")

    # sound vertex data: nothing non-finite, unit normals and tangents, no degenerate triangles
    bad = []
    for nd in k.root.walk():
        if nd.cls != 2:
            continue
        v = nd.vertices; t = nd.indices.reshape(-1, 3)
        ok = all(np.isfinite(v[f]).all() for f in ("pos", "normal", "uv", "tangent"))
        ok &= bool((np.abs(np.linalg.norm(v["normal"], axis=1) - 1) < 1e-3).all())
        ok &= bool((np.abs(np.linalg.norm(v["tangent"], axis=1) - 1) < 1e-3).all())
        ok &= not ((t[:, 0] == t[:, 1]) | (t[:, 1] == t[:, 2]) | (t[:, 0] == t[:, 2])).any()
        if nd.renderable and nd.visible:          # small visible meshes: AC culls them by bounding sphere
            pc = v["pos"]; c = (pc.min(0) + pc.max(0)) / 2
            if np.sqrt(((pc - c) ** 2).sum(1)).max() > 800:
                ok = False
        if not ok:
            bad.append(nd.name)
    log(f"vertex data: {'OK' if not bad else 'FAILING ' + ', '.join(bad[:10])}")
    for nm_ in bad[:10]:
        nd = next(n for n in k.root.walk() if n.name == nm_)
        v = nd.vertices; pc = v["pos"]; c = (pc.min(0) + pc.max(0)) / 2
        log(f"   {nm_}: finite {all(np.isfinite(v[f]).all() for f in ('pos', 'normal', 'uv', 'tangent'))}, "
            f"radius {np.sqrt(((pc - c) ** 2).sum(1)).max():.0f} m, vertices {len(v)}")
    if bad:
        raise SystemExit("invalid vertices: the KN5 is not written")
    # everything generated (water, trees, houses, structures, signs...) inside the track's terrain: only the
    # horizon ring and the sea (background) go outside. Whatever sticks out over the horizon floats or is cut off (El Villar sheet)
    tx0, ty0 = np.ceil(ext[0] / 250) * 250, np.ceil(ext[1] / 250) * 250
    tx1, ty1 = np.floor(ext[2] / 250) * 250, np.floor(ext[3] / 250) * 250
    outside = []
    for nd in k.root.walk():
        if nd.cls != 2 or nd.name.startswith(("HORIZON_", "SEA_")):
            continue
        cable = nd.name.startswith("POWER_pw_cable")        # it may cross a corner of the cut between two supports
        pc = nd.vertices["pos"]
        if not len(pc):
            continue
        x_, y_ = pc[:, 0] + OX, OY - pc[:, 2]
        over = max(tx0 - x_.min(), ty0 - y_.min(), x_.max() - tx1, y_.max() - ty1)
        if over <= 1.0 and corridor.CUT is not None and not cable:      # the cut of a corridor: 30 m of room (edge of a house, of a sheet)
            gone = [(x_ + a_, y_ + b_) for a_ in (-30, 0, 30) for b_ in (-30, 0, 30) if a_ or b_]
            far_ = np.logical_and.reduce([~corridor.on_ground(p_, q_) for p_, q_ in gone])
            over = 30.0 if far_.any() else over
        if over > 1.0:
            outside.append((over, nd.name))
    if outside:
        outside.sort(reverse=True)
        log("outside the terrain: " + ", ".join(f"{n} ({o:.0f} m)" for o, n in outside[:10]))
        raise SystemExit("meshes outside the track's terrain (only the horizon and the sea may go out): the KN5 is not written")
    log("everything inside the terrain (except horizon and sea): OK")

    (M.BUILD / netinputs.BUILT).unlink(missing_ok=True)
    if BUILD.exists():
        shutil.rmtree(BUILD)
    BUILD.mkdir(parents=True)
    world = write_sectors(k)
    # grade lines before the layouts: if the AI line fails, relayout.py can redo them without repeating the build
    np.savez_compressed(M.BUILD / "profiles.npz", **{f"s{st.id}": np.column_stack([st.xy, st.z, st.e]) for st in strokes})
    netinputs.write_built(M.DIR, world=M.INPUTS["world"])
    write_layouts(strokes, terrain_mats, world, road_nodes)
    log("KN5: " + ", ".join(f"{f} {(BUILD / f).stat().st_size / 1e6:.0f} MB" for f in world))

    if "--install" in sys.argv:
        install()
    netinputs.write_built(M.DIR, starts=M.INPUTS["starts"])


if __name__ == "__main__":
    main()
