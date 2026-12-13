"""State of a rebuild, read from what rebuild.ps1 leaves on disk: the log (rebuild_<date>.log) and the files of each
step. Nothing is kept in memory, so it survives a page reload and also follows a build started from a terminal."""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import numpy as np

import shape

STEPS = ["osm", "dem", "horizon", "network", "ortho", "buildings", "widths", "terrain", "trees", "vines", "build", "layouts", "refmap"]
# typical minutes of each step (docs/pipeline.md), only to weigh the overall progress
WEIGHT = dict(osm=2, dem=1, horizon=8, network=0.5, ortho=25, buildings=30, widths=1.5, terrain=10, trees=5, vines=10,
              build=15, layouts=2, refmap=1)
# lines of build_track.py -> part of the track that is meshed from then on, and the fraction of the step (rough)
BUILD_MARKS = [("strokes,", None, 0.02), ("roads ready", "asphalt", 0.15), ("terrain:", "land", 0.4),
               ("guardrails:", "rails", 0.55), ("trees:", "woods", 0.6), ("villages:", "buildings", 0.75),
               ("signs:", "signs", 0.85), ("street lights:", "lights", 0.9), ("KN5:", "written", 0.98),
               ("installed in ", "installed", 1.0)]
HEADER = re.compile(r"^=== (\S+) from (\S+), (\d{4}-\d\d-\d\d \d\d:\d\d)")
START = re.compile(r"^=== (\w+)  (\d\d:\d\d:\d\d)$")
OK = re.compile(r"^--- (\w+) OK \(([\d.,]+) min\)")
COUNT = re.compile(r"^(\d+)/(\d+) ")


def held(f: Path) -> bool:
    """rebuild.ps1 keeps its log open (others may read it, not write): a running chain."""
    try:
        with open(f, "a"):
            return False
    except PermissionError:
        return True
    except OSError:
        return False


def latest_log(d: Path) -> Path | None:
    logs = sorted(d.glob("rebuild_*.log"), key=lambda f: f.stat().st_mtime)
    return logs[-1] if logs else None


def parse(f: Path) -> dict:
    """Steps of a log with their state (pending, running, done, warning, failed), and the build marks reached."""
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    head = HEADER.match(lines[0]) if lines else None
    start = dt.datetime.strptime(head[3], "%Y-%m-%d %H:%M") if head else dt.datetime.fromtimestamp(f.stat().st_mtime)
    planned, steps, marks, no_install = [], {}, [], False
    cur, frac, ended, installed, failed, clock = None, 0.0, False, False, None, start
    for ln in lines[1:]:
        if ln.startswith("Steps: "):
            planned = [s for s in ln[7:].split() if s in STEPS]
            no_install = "(not installed)" in ln
        elif m := START.match(ln):
            cur, frac = m[1], 0.0
            t = dt.datetime.combine(clock.date(), dt.time.fromisoformat(m[2]))
            if t < clock - dt.timedelta(minutes=2):              # past midnight
                t += dt.timedelta(days=1)
            clock = t
            steps[cur] = dict(status="running", since=t.timestamp(), minutes=None)
        elif (m := OK.match(ln)) and m[1] in steps:
            steps[m[1]].update(status="done", minutes=float(m[2].replace(",", ".")))
        elif ln.startswith("FAILED in "):
            failed = ln.split()[2]
            if failed in steps:
                steps[failed]["status"] = "failed"
        elif ln.startswith("WARNING: ") and " failed (exit code" in ln and cur in steps:
            steps[cur]["status"] = "warning"
        elif ln.startswith("=== end:"):
            ended, installed = True, ln.rstrip().endswith("installed in AC")
        elif cur in ("ortho", "terrain") and (m := COUNT.match(ln)) and int(m[2]):
            frac = int(m[1]) / int(m[2])
        elif cur == "build" and ln.startswith("["):
            msg = ln.split("] ", 1)[-1]
            for key, part, f_ in BUILD_MARKS:
                if msg.startswith(key) or (key == "strokes," and key in msg):
                    frac = max(frac, f_)
                    if part:
                        marks.append(part)
    if not planned:                                              # log of an older rebuild.ps1: what it has run
        planned = list(steps)
    return dict(log=f.name, start=start.timestamp(), planned=planned, steps=steps, current=cur, frac=frac, marks=marks,
                ended=ended, installed=installed, no_install=no_install, failed=failed, last=next((x for x in reversed(lines) if x.strip()), ""))


def state(d: Path, since: float | None = None, starting: bool = False) -> dict:
    """The last rebuild of a map (or the one that started after `since`)."""
    f = latest_log(d)
    if f is None or (since and f.stat().st_mtime < since - 1):
        return dict(run="starting" if starting else "none")
    p = parse(f)
    running = held(f) if not p["ended"] and not p["failed"] else False
    run = "done" if p["ended"] else "failed" if p["failed"] else "running" if running else "stopped"
    cur = p["current"]
    if run == "stopped" and cur in p["steps"] and p["steps"][cur]["status"] == "running":
        p["steps"][cur]["status"] = "failed"
    resume = p["failed"] or (cur if run == "stopped" else None)
    if resume is None and run == "stopped":
        resume = p["planned"][0] if p["planned"] else None
    plan = p["planned"]
    # -From network does not run the downloads of the photo and the cadastre: a chain that still had them to run
    # (it started before network, as «full» does) goes on with the full chain, which keeps what is on disk
    resume_full = resume == "network" and "ortho" in plan
    total = sum(WEIGHT[s] for s in plan) or 1
    done = 0.0
    for s in plan:
        st = p["steps"].get(s, {}).get("status")
        done += WEIGHT[s] * (1.0 if st in ("done", "warning") else p["frac"] if s == cur and st == "running" else 0.0)
    return dict(run=run, log=p["log"], start=p["start"], installed=p["installed"], no_install=p["no_install"], resume=resume, resume_full=resume_full, marks=p["marks"],
                last=p["last"][:300], pct=100 if run == "done" else int(100 * done / total),
                steps=[dict(id=s, status=p["steps"].get(s, {}).get("status", "pending"),
                            minutes=p["steps"].get(s, {}).get("minutes")) for s in plan])


# ------------------------------------------------------------------------------------------ the picture
def _since(st: dict, step: str, parsed_steps: dict) -> str:
    """'new' = done in this run, 'kept' = left by an earlier one (the run does not redo it), 'wait' = not yet."""
    ids = [s["id"] for s in st.get("steps", [])]
    if step not in ids:
        return "kept"
    s = next(x for x in st["steps"] if x["id"] == step)
    return "new" if s["status"] in ("done", "warning") else "wait"


def _blocks(files, rx: re.Pattern, newer: float | None) -> list[list[int]]:
    out = []
    for f in files:
        m = rx.match(f.name)
        if m and (newer is None or f.stat().st_mtime >= newer - 2):
            out.append([int(m[1]), int(m[2])])
    return out


def layers(d: Path, st: dict) -> dict:
    """What of the map exists so far: per block (orthophoto, terrain textures) and per layer, with its stamp."""
    f = latest_log(d)
    steps = parse(f)["steps"] if f and st.get("steps") else {}
    ids = [s["id"] for s in st.get("steps", [])]
    out = dict(blocks={}, layers={})
    for name, step, folder, rx in (("ortho", "ortho", d / "data/pnoa", re.compile(r"^blk_(-?\d+)_(-?\d+)\.jpg$")),
                                   ("terrain", "terrain", d / "build/tex", re.compile(r"^blk_(-?\d+)_(-?\d+)_d\.dds$"))):
        newer = None
        if step == "terrain" and step in ids:                    # textures of an earlier build are redone
            newer = steps.get(step, {}).get("since", float("inf"))
        out["blocks"][name] = _blocks(folder.glob("blk_*"), rx, newer) if folder.is_dir() else []
    files = dict(roads=("network", d / "network.json"), trees=("trees", d / "build/trees/instances.npz"),
                 vines=("vines", d / "build/vines/rows.npz"), buildings=("build", d / "data/osm/buildings.json"),
                 signs=("build", d / "out/signs.json"))
    for name, (step, path) in files.items():
        if not path.exists():
            continue
        how = _since(st, step, steps)
        if step == "build" and how == "wait" and name in st.get("marks", []):
            how = "new"
        if how == "new" and name == "signs" and path.stat().st_mtime < steps.get("build", {}).get("since", 0) - 2:
            how = "wait"                                          # the file of the previous build, not rewritten yet
        if how != "wait":
            out["layers"][name] = int(path.stat().st_mtime)
    return out


def _sample(n: int, limit: int) -> np.ndarray:
    return np.arange(n) if n <= limit else np.random.default_rng(1).choice(n, limit, replace=False)


def scene(d: Path, ns: dict, want: list[str]) -> dict:
    """Geometry of the picture in local metres: the blocks of the real shape of the map and the layers asked for."""
    from pyproj import Transformer
    W, H, ox, oy = (ns["WINDOW"][k] for k in ("w", "h", "x0", "y0"))
    out = dict(w=W, h=H, layers={})
    xy, strokes = np.zeros((0, 2)), []
    net = d / "network.json"
    if net.exists():
        data = json.loads(net.read_text(encoding="utf-8"))
        off = (data["window"]["x0"] - ox, data["window"]["y0"] - oy)
        strokes = [np.asarray(s["pts"], float) + off for s in data["strokes"]]
        xy = np.vstack(strokes) if strokes else xy
    cor = ns.get("CORRIDOR") if isinstance(ns.get("CORRIDOR"), dict) else None
    if cor:
        cfg = shape.corridor_cfg(cor)
        out["blocks"] = [[bx, by, "detail" if px >= 2048 else "mid" if px >= 1024 else "far"]
                         for bx, by, px, _ in shape.blocks(xy, W, H, cfg)] if len(xy) else []
    else:
        out["blocks"] = [[bx, by, "detail"] for by in range(int(np.ceil(H / 1000))) for bx in range(int(np.ceil(W / 1000)))]
    inside = lambda a: a[(a[:, 0] > -1000) & (a[:, 0] < W + 1000) & (a[:, 1] > -1000) & (a[:, 1] < H + 1000)]   # noqa: E731
    ints = lambda a: np.round(a).astype(int).tolist()      # noqa: E731
    tr = None

    def local(lon, lat):
        nonlocal tr
        tr = tr or Transformer.from_crs("EPSG:4326", ns["CRS"], always_xy=True)
        x, y = tr.transform(lon, lat)
        return np.column_stack([np.asarray(x) - ox, np.asarray(y) - oy])

    for name in want:
        try:
            if name == "roads":
                got = [ints(np.vstack([s[::5], s[-1:]])) for s in strokes]
            elif name == "trees":
                with np.load(d / "build/trees/instances.npz", allow_pickle=True) as z:
                    i = _sample(len(z["x"]), 6000)
                    got = ints(np.column_stack([z["x"][i], z["y"][i]]))
            elif name == "vines":
                with np.load(d / "build/vines/rows.npz") as z:
                    pts, lens = z["pts"], z["lens"]
                    ends = np.cumsum(lens)
                    i = _sample(len(lens), 2500)
                    got = [ints(np.array([pts[ends[k] - lens[k]], pts[ends[k] - 1]])) for k in i]
            elif name == "buildings":
                els = json.loads((d / "data/osm/buildings.json").read_text(encoding="utf-8"))["elements"]
                at = []
                for e in els:
                    g = e.get("geometry") or e.get("bounds") or e
                    if isinstance(g, list):
                        at.append((g[0]["lon"], g[0]["lat"]))
                    elif "lon" in g:
                        at.append((g["lon"], g["lat"]))
                    elif "minlon" in g:
                        at.append((g["minlon"], g["minlat"]))
                i = _sample(len(at), 9000)
                p = np.array(at, float)[i] if at else np.zeros((0, 2))
                got = ints(inside(local(p[:, 0], p[:, 1]))) if len(p) else []
            elif name == "signs":
                rows = json.loads((d / "out/signs.json").read_text(encoding="utf-8"))
                a = np.array([(r["x"], r["y"]) for r in rows], float).reshape(-1, 2) - [ox, oy]
                got = ints(a[_sample(len(a), 3000)])
            else:
                continue
        except (OSError, KeyError, ValueError):                   # being written by the step right now
            continue
        out["layers"][name] = got
    return out
