"""Build registry: which mapper version the last build of each map used.

Writes BUILDS.txt in the root of the workspace (the folder that holds maps/: this repository, or the maps' own
repository; see workspace.py), with one line per map: last build, mapper version (tag, or last master commit
included in its code), whether it came from a mapper branch with its own commits, how far behind master it is,
the commit of the maps repository and when it was installed in AC.

Data: the logs of tools/rebuild.ps1 (maps/<id>/rebuild_<date>.log) of ALL working copies (main and worktrees) of
the mapper repository and of the maps repository, so it does not matter in which one each map was built. A map
without a log (built before the script existed, or by hand) is estimated from the date of its installation in AC
and the history of the copy that holds its build; it is marked with *. Logs written before the English messages
(Spanish header, «=== fin:», «FALLO en») are still understood, and so are those written when the maps and the
mapper were one repository (their commit is then of the maps repository: shown as «old repo <commit>»).

Called by rebuild.ps1 at the end of every build (successful or not) and with -Registry. By hand:
    .venv\\Scripts\\python.exe tools\\build_registry.py
Needs no active map and does not import mapcfg.
"""
from __future__ import annotations

import datetime as dt
import re
import subprocess
from pathlib import Path

from workspace import ROOT, WORKSPACE, settings

HERE = ROOT
OUT_NAME = "BUILDS.txt"
# header written by rebuild.ps1; the Spanish form is that of the logs written before the English messages; the
# «; maps …» part is there when the maps are in a repository of their own
HEADER = re.compile(r"^=== (\S+) (?:from|desde) (\S+), (\d{4}-\d\d-\d\d \d\d:\d\d)\s+\((.+?), (?:branch|rama) ([^,)]+)"
                    r"(?:, (?:commit|código) ([0-9a-f]+))?( \+(?:uncommitted changes|cambios sin commit))?"
                    r"(?:; maps (.+?)(?:, branch ([^,)]+), commit ([0-9a-f]+)( \+uncommitted changes)?|, not in git))?\)")
END = ("=== end:", "=== fin:")
FAIL = ("FAILED in ", "FALLO en ")
INSTALLED = ("installed in AC", "instalado en AC")


def git(*args, cwd=HERE, check=True) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    except FileNotFoundError:                    # git is not installed
        if check:
            raise
        return ""
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip() if r.returncode == 0 else ""


def versioned() -> bool:
    """False for a zip download (or no git, or no master branch): there are no mapper versions to record."""
    return bool(git("rev-parse", "--verify", "--quiet", "master", check=False)) and not git("rev-parse", "--show-prefix",
                                                                                          check=False)


def main_root(cwd=HERE) -> Path | None:
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=cwd, check=False)
    return Path(common).parent if common else None


def worktrees(cwd=HERE) -> list[tuple[Path, str]]:
    out, path = [], None
    for line in git("worktree", "list", "--porcelain", cwd=cwd, check=False).splitlines():
        if line.startswith("worktree "):
            path = Path(line[9:])
        elif line.startswith("branch ") and path is not None:
            out.append((path, line[7:].replace("refs/heads/", "")))
        elif line == "detached" and path is not None:
            out.append((path, "(no branch)"))
    return out


# the maps repository: the workspace's own one, or None when the maps are in this repository (or not in git)
MAPS_REPO = main_root(WORKSPACE) if WORKSPACE != HERE else None
if MAPS_REPO is not None and MAPS_REPO.resolve() == (main_root() or HERE).resolve():
    MAPS_REPO = None


def has(c: str, cwd=HERE) -> bool:
    return bool(c) and subprocess.run(["git", "cat-file", "-e", f"{c}^{{commit}}"], cwd=cwd,
                                      capture_output=True).returncode == 0


def short(c: str, cwd=HERE) -> str:
    return git("rev-parse", "--short", c, cwd=cwd, check=False) or c[:7]


def commit_date(c: str, cwd=HERE) -> str:
    return git("show", "-s", "--format=%cs", c, cwd=cwd, check=False)


def head_at(copy: Path, when: str) -> str:
    """Commit the copy `copy` was at at that moment (HEAD history of that copy)."""
    c = git("rev-parse", f"HEAD@{{{when}}}", cwd=copy, check=False)
    return c or git("rev-list", "-1", f"--before={when}", "HEAD", cwd=copy, check=False)


def parse_log(f: Path) -> dict | None:
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    if not lines:
        return None
    m = HEADER.match(lines[0])
    if not m:
        return None
    mp, frm, when, root, branch, commit, dirty, mroot, mbranch, mcommit, mdirty = m.groups()
    if frm in ("refmap", "layouts"):         # only the reference map, or only the starts: the world is not built
        return None
    fin = next((l for l in lines if l.startswith(END)), None)
    fail = next((l for l in lines if l.startswith(FAIL)), None)
    state = "ok" if fin else "failed" if fail else "running or interrupted"
    return dict(map=mp, when=when, root=Path(root), branch=branch.strip(), commit=commit, dirty=bool(dirty),
                maps_commit=mcommit, maps_dirty=bool(mdirty), maps_split=mroot is not None,
                state=state, installed=bool(fin and any(k in fin for k in INSTALLED)), log=f,
                detail=(fail.split(" ", 2)[2].split(" (")[0] if fail else ""))


def track_id(cfg: Path) -> str | None:
    m = re.search(r'^TRACK_ID\s*=\s*["\']([^"\']+)', cfg.read_text(encoding="utf-8", errors="replace"), re.M)
    return m.group(1) if m else None


def ac_tracks() -> Path | None:
    ac = settings().get("ac_root")
    return Path(ac) / "content" / "tracks" if ac else None


def newest_mtime(d: Path, pattern="*.kn5") -> float | None:
    """Date of the world KN5; not the starts' ones, which rebuild.ps1 -From layouts writes again without a build."""
    ts = [p.stat().st_mtime for p in d.glob(pattern) if not p.name.startswith("svz_spawn_")]
    return max(ts) if ts else None


def fmt(t: float | None) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M") if t else "-"


def version(commit: str) -> dict:
    """Last master commit contained in `commit` (of the mapper), own commits and what it lacks from master."""
    base = git("merge-base", commit, "master", check=False)
    if not base:
        return dict(base=None)
    own = int(git("rev-list", "--count", "--no-merges", f"{base}..{commit}", check=False) or 0)
    return dict(base=base, own=own)


def label(base: str) -> str:
    """Mapper version: its tag (v0.1.0, or v0.1.0-3-g1234abc after it), or commit and date."""
    d = git("describe", "--tags", base, check=False)
    return d or f"{short(base)} {commit_date(base)}"


def behind(base: str, mapid: str, split: bool) -> tuple[int, int]:
    """(later master commits that touch the common code, those that touch the map's folder: only when the map is in
    this repository). The rebuild script and this registry do not count: they do not change the track."""
    code = int(git("rev-list", "--count", "--no-merges", f"{base}..master", "--", "tools",
                   ":(exclude)tools/rebuild.ps1", ":(exclude)tools/build_registry.py", ":(exclude)tools/workspace.py",
                   check=False) or 0)
    mapc = 0 if split else int(git("rev-list", "--count", "--no-merges", f"{base}..master", "--", f"maps/{mapid}",
                                   check=False) or 0)
    return code, mapc


def maps_behind(mcommit: str, mapid: str) -> int:
    """Later commits of the maps repository (its current branch) that touch the map's folder."""
    return int(git("rev-list", "--count", "--no-merges", f"{mcommit}..HEAD", "--", f"maps/{mapid}", cwd=MAPS_REPO,
                   check=False) or 0)


def copies() -> list[tuple[Path, str]]:
    """Working copies that can hold maps: the mapper's and, if apart, the maps repository's (or the bare folder)."""
    out = list(worktrees())
    if WORKSPACE != HERE:
        ws = worktrees(WORKSPACE) if MAPS_REPO is not None else []
        out += ws or [(WORKSPACE, "(no git)")]
    seen, res = set(), []
    for p, b in out:
        k = str(p.resolve()).lower()
        if k not in seen:
            seen.add(k)
            res.append((p, b))
    return res


def collect():
    wts = copies()
    maps, logs = {}, []
    for path, branch in wts:
        md = path / "maps"
        if not md.is_dir():
            continue
        for d in md.iterdir():
            if d.is_dir() and not d.name.startswith("_") and (d / "config.py").exists():
                maps.setdefault(d.name, []).append((path, branch))
            for f in d.glob("rebuild_*.log") if d.is_dir() else []:
                r = parse_log(f)
                if r:
                    logs.append(r)
    return wts, maps, logs


def estimate(mapid: str, cps, ac_dir: Path | None, tid: str | None):
    """Build without a log: the copy whose build matches the one installed in AC (or the newest one)."""
    ac_t = newest_mtime(ac_dir / tid) if ac_dir and tid and (ac_dir / tid).is_dir() else None
    cands = []
    for path, branch in cps:
        b = path / "maps" / mapid / "build" / "track" / (tid or mapid)
        t = newest_mtime(b) if b.is_dir() else None
        if t:
            cands.append((t, path, branch))
    if not cands:
        return None
    if ac_t:
        near = [c for c in cands if abs(c[0] - ac_t) < 1800]
        cands = near or cands
    t = max(c[0] for c in cands)
    same = [c for c in cands if abs(c[0] - t) < 120]
    # the same build seen from several copies (linked folder): the map's branch before the main copy
    same.sort(key=lambda c: (c[2] == "master", c[1] == main_root()))
    t, path, branch = same[0]
    when = fmt(t)
    commit = head_at(path, when)
    return dict(map=mapid, when=when, root=path, branch=branch, commit=commit or None, dirty=False, state="ok",
                maps_commit=None, maps_dirty=False, maps_split=False,
                installed=bool(ac_t and abs(ac_t - t) < 1800), log=None, detail="", estimated=True)


def write():
    if not versioned():
        print("registry (BUILDS.txt) not written: the mapper is not a git repository with a master branch")
        return
    root = WORKSPACE if WORKSPACE != HERE else (main_root() or HERE)
    if MAPS_REPO is not None:
        root = MAPS_REPO
    wts, maps, logs = collect()
    ac_dir = ac_tracks()
    master = git("rev-parse", "master")
    rows, notes = [], []
    for mapid in sorted(maps):
        cps = maps[mapid]
        cfg = next((p / "maps" / mapid / "config.py" for p, _ in cps if (p / "maps" / mapid / "config.py").exists()))
        tid = track_id(cfg)
        mine = sorted((l for l in logs if l["map"] == mapid), key=lambda l: l["when"])
        ok = [l for l in mine if l["state"] == "ok"]
        last = ok[-1] if ok else estimate(mapid, cps, ac_dir, tid)
        ac_t = newest_mtime(ac_dir / tid) if ac_dir and tid and (ac_dir / tid).is_dir() else None
        if mine and mine[-1]["state"] != "ok" and (not last or mine[-1]["when"] > last["when"]):
            l = mine[-1]
            notes.append(f"{mapid}: the last attempt ({l['when']}, {l['root']}) "
                         + (f"failed in {l['detail']}" if l["state"] == "failed" else "is running or was interrupted")
                         + f". Log: {l['log']}")
        if not last:
            rows.append((mapid, "no build", "-", "-", "-", "-", fmt(ac_t)))
            continue
        commit = last["commit"] or (head_at(last["root"], last["when"]) if last["root"].exists() else "")
        star = "*" if last.get("estimated") else ""
        mc = "-"
        if last.get("maps_commit") and MAPS_REPO is not None:
            n = maps_behind(last["maps_commit"], mapid)
            mc = short(last["maps_commit"], cwd=MAPS_REPO) + (" +uncommitted" if last["maps_dirty"] else "") \
                + (f" ({n} newer)" if n else "")
        if not commit:
            rows.append((mapid, last["when"] + star, "?", last["branch"], "?", mc, fmt(ac_t)))
            continue
        v = version(commit)
        if not v["base"]:
            # a log of the time when maps and mapper were one repository: its commit is of the maps repository
            if MAPS_REPO is not None and has(commit, cwd=MAPS_REPO):
                ver = f"old repo {short(commit, cwd=MAPS_REPO)} {commit_date(commit, cwd=MAPS_REPO)}"
                rows.append((mapid, last["when"] + star, ver, "-", "rebuild", mc, fmt(ac_t)))
            else:
                rows.append((mapid, last["when"] + star, "?", last["branch"], "?", mc, fmt(ac_t)))
            continue
        ver = label(v["base"])
        own = "-" if v["own"] == 0 else f"{last['branch']} (+{v['own']})"
        if last["dirty"]:
            own = (own if own != "-" else last["branch"]) + " +uncommitted"
        code, mapc = behind(v["base"], mapid, bool(last.get("maps_split")))
        if v["base"] == master or (code == 0 and mapc == 0):
            lag = "up to date"
        else:
            parts = []
            if code:
                parts.append(f"{code} code")
            if mapc:
                parts.append(f"{mapc} map")
            lag = ", ".join(parts) if parts else "other maps only"
        if ac_t and last["when"] and fmt(ac_t) > last["when"] and not star:
            # installation newer than the last registered build: someone built without the script
            t_build = dt.datetime.strptime(last["when"], "%Y-%m-%d %H:%M").timestamp()
            if ac_t - t_build > 3600:
                notes.append(f"{mapid}: the track installed in AC ({fmt(ac_t)}) is newer than the last registered "
                             "build; it was built without rebuild.ps1 and its version is not recorded here.")
        rows.append((mapid, last["when"] + star, ver, own, lag, mc, fmt(ac_t)))

    head = ("MAP", "LAST BUILD", "MAPPER VERSION", "OWN BRANCH", "BEHIND MASTER", "MAPS COMMIT", "IN AC SINCE")
    w = [max(len(str(r[i])) for r in rows + [head]) for i in range(len(head))]
    line = lambda r: "  ".join(str(c).ljust(w[i]) for i, c in enumerate(r)).rstrip()
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    subj = git("show", "-s", "--format=%s", "master")
    out = [
        "ASSETTO CORSA MAPS: MAPPER VERSION OF EACH BUILD",
        f"Updated {now}. Rewritten by tools\\rebuild.ps1 (of the mapper) at the end of every build; to refresh it",
        "without building:",
        f"    powershell -ExecutionPolicy Bypass -File \"{HERE}\\tools\\rebuild.ps1\" -Registry",
        f"mapper: {HERE}",
        f"mapper master now: {label(master)}  \"{subj[:90]}\"",
    ]
    if MAPS_REPO is not None:
        out.append(f"maps: {MAPS_REPO}  (now {short('HEAD', cwd=MAPS_REPO)} {commit_date('HEAD', cwd=MAPS_REPO)})")
    lock = WORKSPACE / "mapper.lock"
    if WORKSPACE != HERE and lock.exists():
        want = next((l.strip() for l in lock.read_text(encoding="utf-8").splitlines()
                     if re.fullmatch(r"\s*[0-9a-f]{7,40}\s*", l)), "")
        state = "the mapper is there" if want and git("rev-parse", "HEAD").startswith(want) else "the mapper is elsewhere"
        out.append(f"mapper.lock: {label(want) if want and has(want) else want or '(empty)'}  ({state})")
    out += [
        "",
        "MAPPER VERSION = tag, or last master commit, of the mapper code of that build (\"old repo\": built when the",
        "    mapper and the maps were one repository; the commit is of the maps repository).",
        "OWN BRANCH = the build came from a mapper branch with its own commits that master does not have (+N commits).",
        "BEHIND MASTER = mapper master commits after its version that change the code (tools/) or the map's folder.",
        "    \"up to date\": rebuilding now would bring nothing new from master.",
        "MAPS COMMIT = commit of the maps repository of that build (N newer: later commits that change the map).",
        "",
        line(head),
        line(tuple("-" * x for x in w)),
        *[line(r) for r in rows],
    ]
    if any("*" in r[1] for r in rows):
        out += ["", "* no rebuild.ps1 log: estimated from the date of the build installed in AC and the history of the copy",
                "  that holds that build."]
    if notes:
        out += ["", "WARNINGS"] + [f"- {n}" for n in notes]
    out += ["", "Working copies (folder: branch):"] + [f"  {p}: {b}" for p, b in wts]
    f = root / OUT_NAME
    f.write_text("\n".join(out) + "\n", encoding="utf-8-sig")
    print(f"registry: {f}")


if __name__ == "__main__":
    write()
