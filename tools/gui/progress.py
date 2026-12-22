"""State of a rebuild, read from what rebuild.ps1 leaves on disk: the log (rebuild_<date>.log) and the files of each
step. Nothing is kept in memory, so it survives a page reload and also follows a build started from a terminal."""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import numpy as np

import shape

STEPS = ["osm", "dem", "network", "horizon", "ortho", "buildings", "widths", "profiles", "terrain", "extras", "trees", "vines", "build", "layouts", "refmap"]
# typical minutes of each step (docs/pipeline.md), only to weigh the overall progress
WEIGHT = dict(osm=2, dem=1, horizon=8, network=0.5, ortho=25, buildings=30, widths=1.5, profiles=0.5, terrain=10, extras=0.5, trees=5, vines=10,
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


# ------------------------------------------------------------------------- errors and warnings, for the map
STAMP = re.compile(r"^\[\d\d:\d\d:\d\d\] ")
EXIT = re.compile(r"^\[exit code (-?\d+)\]$")
NUM = r"(-?\d+(?:\.\d+)?)"
UTM = re.compile(r"UTM\s*\(?\s*" + NUM + r"\s*,?\s+" + NUM)         # (UTM x y), (UTM x, y, …), UTM (x, y), UTM x y
PAIR = re.compile(r"\(\s*" + NUM + r"\s*,\s*" + NUM + r"\s*\)")          # the fatal messages of network.py have no «UTM»
NEAR = 150.0        # m: a warning this close to an error, naming the same road, is shown with it
SAME = 20.0         # m: errors (or warnings) closer than this share one marker
# (level, message, explanation); the first match wins. Groups a and b are road names. A line with a position and no
# rule here is information: it is not drawn. tools/gui/selftest.py fails if a script stops printing one of these.
RULES = [(level, re.compile(rx), why) for level, rx, why in (
    ("error", r"kink (?P<v>[\d.]+) m on (?P<a>.+?) at [\d.]+ m .*<-- ERROR",
     "A step or bump of {v} m in the road: the build stops above 0.25 m."),
    ("error", r"AI point \d+ without asphalt",
     "The AI line has no asphalt under it here: Assetto Corsa would close on loading the track."),
    ("error", r"no path between \(", "The OpenStreetMap roads do not connect these two points."),
    ("error", r"SEGMENT: (?P<a>.+?) does not pass near \(", "This point of SEGMENT is not on its road."),
    ("error", r"<-- ERROR", "The build stops at this point."),
    ("warning", r"kink [\d.]+ m on (?P<a>.+?) at [\d.]+ m", "A small bump, below the limit that stops the build."),
    ("warning", r"overlap at grade without a structure in OSM: (?P<a>.+?) / (?P<b>.+?) \(UTM",
     "Two roads overlap here, with no junction or bridge in OpenStreetMap."),
    ("warning", r"long join: (?P<a>.+?) into (?P<b>.+?), height difference",
     "A join with a height difference, spread over a longer stretch."),
    ("warning", r"ROAD_(?P<a>.+?)_\d+_\d+: min clearance .*, [1-9]\d* points", "The terrain reaches the road here."),
    ("warning", r"route: (?P<a>.+?) and (?P<b>.+?) stay one road", "No room to part these two roads of the route."),
    ("warning", r"route: detour of", "A detour of the route was left out here."),
    ("warning", r"WARNING: no photo on [\d.]+ km of (?P<a>.+?) \(UTM", "The aerial photo is blank next to this road."),
    ("warning", r"WARNING: no relief on [\d.]+ km of (?P<a>.+?) \(UTM", "The elevation model has nothing under this road."),
    ("warning", r"^\s+(?P<v>[\d.]+) m at UTM", "The route runs {v} m away from its OpenStreetMap line here."),
)]
JOINS = re.compile(r"\bkink .*\sjoins (?P<j>.+?)\s*$")     # the road a step joins (build_track.surface_kinks)


def position(line: str) -> tuple[float, float] | None:
    """The first UTM point a line names."""
    m = UTM.search(line) or (PAIR.search(line) if ("no path between (" in line or "does not pass near (" in line) else None)
    return (float(m[1]), float(m[2])) if m else None


def _road(name: str | None, roads) -> str | None:
    """A name of the log as a road of network.json. Mesh names carry a tag before the road."""
    if not name or not roads:
        return name
    return name if name in roads else max((r for r in roads if r and name.endswith(r)), key=len, default=None)


def issues(lines: list[str], roads=(), step: str = "") -> list[dict]:
    """Errors, warnings and information of the output of a rebuild (its log), of network.py or of build_track.py, as
    dict(level, step, text, why, x, y, roads), and for a kink also v (m) and joins; x and y are UTM, or None.
    It only reads the text of the lines, so any
    step that prints the same messages is covered. A failed run with no error that has a position adds its last
    message as an error without one."""
    out, seen, last, failed = [], set(), "", None

    def add(level, text, why, at, names=(), **more):
        key = (text, at)
        if key not in seen:
            seen.add(key)
            out.append(dict(level=level, step=step, text=text, why=why, x=at[0] if at else None,
                            y=at[1] if at else None, roads=[r for r in names if r], **more))

    for raw in lines:
        ln = STAMP.sub("", raw.rstrip())
        if m := START.match(ln):
            step = m[1]
            continue
        if ln.startswith("FAILED in "):
            failed = ln.split()[2]
            continue
        if m := EXIT.match(ln):
            failed = failed or (step if m[1] != "0" else None)
            continue
        if not ln.strip() or ln.startswith("Log: "):
            continue
        last = ln.strip()
        hit = next(((lv, m, why) for lv, rx, why in RULES if (m := rx.search(ln))), None)
        at = position(ln)
        if hit is None:
            if at:
                add("info", ln.strip(), "", at)
            continue
        level, m, why = hit
        g = m.groupdict()
        names = [_road(g.get("a"), roads), _road(g.get("b"), roads)]
        why = why.format(v=g.get("v"))
        if "no path between (" in ln:                                # both of its ends
            for x, y in PAIR.findall(ln) or [(None, None)]:
                add(level, ln.strip(), why, (float(x), float(y)) if x else None, names)
        else:
            more = {}
            if "kink " in ln:
                j = JOINS.search(ln)
                more = dict(v=g.get("v"), joins=_road(j["j"], roads) if j else None)
            add(level, ln.strip(), why, at, names, **more)
    if failed is not None and last and not any(i["level"] == "error" and i["x"] is not None for i in out):
        step = failed
        add("error", last, "The step stopped with this message.", None)
    return out


def _dist(a: dict, b: dict) -> float:
    return ((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2) ** 0.5


def marks(items: list[dict]) -> tuple[list[dict], list[dict]]:
    """(markers, errors without a position) of the items of issues(). Errors closer than SAME share a marker, and so do
    warnings. An error marker carries the warnings within NEAR that name one of its roads (all of them, if its lines name
    none) and the roads they name besides: a hint of what meets there, not the cause. «long join» has no position: it is
    related when it names a road of the error and a road already named by a warning next to it."""
    warnings = [i for i in items if i["level"] == "warning" and i["x"] is not None]
    out = []
    for level in ("error", "warning"):
        groups: list[list[dict]] = []
        for i in items:
            if i["level"] != level or i["x"] is None:
                continue
            g = next((g for g in groups if _dist(g[0], i) < SAME), None)
            if g is None:
                groups.append([i])
            else:
                g.append(i)
        for g in groups:
            m = dict(level=level, x=g[0]["x"], y=g[0]["y"], lines=g, related=[], near=[])
            if level == "error":
                own = {r for i in g for r in i["roads"]}
                rel = [w for w in warnings if (not own or own & set(w["roads"])) and any(_dist(w, i) <= NEAR for i in g)]
                near = ({r for w in rel for r in w["roads"]} | {i["joins"] for i in g if i.get("joins")}) - own
                rel += [w for w in items if w["level"] == "warning" and w["x"] is None
                        and own & set(w["roads"]) and near & set(w["roads"])]
                m.update(related=rel, near=sorted(near) if own else [])
            out.append(m)
    return out, [i for i in items if i["level"] == "error" and i["x"] is None]


def verdict_log(d: Path) -> Path | None:
    """The log whose errors stand: the newest rebuild that failed or that got through the step build. A chain that does
    not reach build (-From layouts), a stopped one and one still running say nothing new about the errors of the build."""
    for f in sorted(d.glob("rebuild_*.log"), key=lambda f: f.stat().st_mtime, reverse=True):
        text = f.read_text(encoding="utf-8", errors="replace")
        if "\nFAILED in " in text or "\n--- build OK" in text:
            return f
    return None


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
                         for bx, by, px, _ in shape.blocks(xy, W, H, cfg, shape.config_cut(ns))] if len(xy) else []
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
