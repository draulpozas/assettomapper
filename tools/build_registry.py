"""Build registry: which mapper version the last build of each map used.

Writes BUILDS.txt in the root of the main copy (the repository's, not a worktree's), with one line per map: last
build, version (last master commit included in its code), whether it came from a branch with its own commits, how
far behind master it is and when it was installed in AC.

Data: the logs of tools/rebuild.ps1 (maps/<id>/rebuild_<date>.log) of ALL working copies of the repository (main
and worktrees), so it does not matter in which one each map was built. A map without a log (built before the
script existed, or by hand) is estimated from the date of its installation in AC and the history of the copy that
holds its build; it is marked with *. Logs written before the English messages (Spanish header, «=== fin:»,
«FALLO en») are still understood.

Called by rebuild.ps1 at the end of every build (successful or not) and with -Registry. By hand:
    .venv\\Scripts\\python.exe tools\\build_registry.py
Needs no active map and does not import mapcfg.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
OUT_NAME = "BUILDS.txt"
# header written by rebuild.ps1; the Spanish form is that of the logs written before the English messages
HEADER = re.compile(r"^=== (\S+) (?:from|desde) (\S+), (\d{4}-\d\d-\d\d \d\d:\d\d)\s+\((.+?), (?:branch|rama) ([^,)]+)"
                    r"(?:, (?:commit|código) ([0-9a-f]+))?( \+(?:uncommitted changes|cambios sin commit))?\)")
END = ("=== end:", "=== fin:")
FAIL = ("FAILED in ", "FALLO en ")
INSTALLED = ("installed in AC", "instalado en AC")


def git(*args, cwd=HERE, check=True) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip() if r.returncode == 0 else ""


def main_root() -> Path:
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    return common.parent


def worktrees() -> list[tuple[Path, str]]:
    out, path = [], None
    for line in git("worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = Path(line[9:])
        elif line.startswith("branch ") and path is not None:
            out.append((path, line[7:].replace("refs/heads/", "")))
        elif line == "detached" and path is not None:
            out.append((path, "(no branch)"))
    return out


def short(c: str) -> str:
    return git("rev-parse", "--short", c, check=False) or c[:7]


def commit_date(c: str) -> str:
    return git("show", "-s", "--format=%cs", c, check=False)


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
    mp, frm, when, root, branch, commit, dirty = m.groups()
    if frm == "refmap":                      # rebuild.ps1 -From refmap: only the reference map, not a build
        return None
    fin = next((l for l in lines if l.startswith(END)), None)
    fail = next((l for l in lines if l.startswith(FAIL)), None)
    state = "ok" if fin else "failed" if fail else "running or interrupted"
    return dict(map=mp, when=when, root=Path(root), branch=branch.strip(), commit=commit, dirty=bool(dirty),
                state=state, installed=bool(fin and any(k in fin for k in INSTALLED)), log=f,
                detail=(fail.split(" ", 2)[2].split(" (")[0] if fail else ""))


def track_id(cfg: Path) -> str | None:
    m = re.search(r'^TRACK_ID\s*=\s*["\']([^"\']+)', cfg.read_text(encoding="utf-8", errors="replace"), re.M)
    return m.group(1) if m else None


def ac_tracks(root: Path) -> Path | None:
    s = root / "settings.json"
    if not s.exists():
        return None
    ac = json.loads(s.read_text(encoding="utf-8")).get("ac_root")
    return Path(ac) / "content" / "tracks" if ac else None


def newest_mtime(d: Path, pattern="*.kn5") -> float | None:
    ts = [p.stat().st_mtime for p in d.glob(pattern)]
    return max(ts) if ts else None


def fmt(t: float | None) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M") if t else "-"


def version(commit: str) -> dict:
    """Last master commit contained in `commit`, own commits and what it lacks from master."""
    base = git("merge-base", commit, "master", check=False)
    if not base:
        return dict(base=None)
    own = int(git("rev-list", "--count", "--no-merges", f"{base}..{commit}", check=False) or 0)
    return dict(base=base, own=own)


def behind(base: str, mapid: str) -> tuple[int, int]:
    """(later master commits that touch the common code, those that touch the map's folder). The rebuild script and
    this registry do not count: they do not change the track."""
    code = int(git("rev-list", "--count", "--no-merges", f"{base}..master", "--", "tools",
                   ":(exclude)tools/rebuild.ps1", ":(exclude)tools/build_registry.py", check=False) or 0)
    mapc = int(git("rev-list", "--count", "--no-merges", f"{base}..master", "--", f"maps/{mapid}", check=False) or 0)
    return code, mapc


def collect():
    wts = worktrees()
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


def estimate(mapid: str, copies, ac_dir: Path | None, tid: str | None):
    """Build without a log: the copy whose build matches the one installed in AC (or the newest one)."""
    ac_t = newest_mtime(ac_dir / tid) if ac_dir and tid and (ac_dir / tid).is_dir() else None
    cands = []
    for path, branch in copies:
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
                installed=bool(ac_t and abs(ac_t - t) < 1800), log=None, detail="", estimated=True)


def write():
    root = main_root()
    wts, maps, logs = collect()
    ac_dir = ac_tracks(root)
    master = git("rev-parse", "master")
    rows, notes = [], []
    for mapid in sorted(maps):
        copies = maps[mapid]
        cfg = next((p / "maps" / mapid / "config.py" for p, _ in copies if (p / "maps" / mapid / "config.py").exists()))
        tid = track_id(cfg)
        mine = sorted((l for l in logs if l["map"] == mapid), key=lambda l: l["when"])
        ok = [l for l in mine if l["state"] == "ok"]
        last = ok[-1] if ok else estimate(mapid, copies, ac_dir, tid)
        ac_t = newest_mtime(ac_dir / tid) if ac_dir and tid and (ac_dir / tid).is_dir() else None
        if mine and mine[-1]["state"] != "ok" and (not last or mine[-1]["when"] > last["when"]):
            l = mine[-1]
            notes.append(f"{mapid}: the last attempt ({l['when']}, {l['root']}) "
                         + (f"failed in {l['detail']}" if l["state"] == "failed" else "is running or was interrupted")
                         + f". Log: {l['log']}")
        if not last:
            rows.append((mapid, "no build", "-", "-", "-", fmt(ac_t)))
            continue
        commit = last["commit"] or (head_at(last["root"], last["when"]) if last["root"].exists() else "")
        star = "*" if last.get("estimated") else ""
        if not commit:
            rows.append((mapid, last["when"] + star, "?", last["branch"], "?", fmt(ac_t)))
            continue
        v = version(commit)
        if not v["base"]:
            rows.append((mapid, last["when"] + star, "?", last["branch"], "?", fmt(ac_t)))
            continue
        ver = f"{short(v['base'])} {commit_date(v['base'])}"
        own = "-" if v["own"] == 0 else f"{last['branch']} (+{v['own']})"
        if last["dirty"]:
            own = (own if own != "-" else last["branch"]) + " +uncommitted"
        code, mapc = behind(v["base"], mapid)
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
        rows.append((mapid, last["when"] + star, ver, own, lag, fmt(ac_t)))

    head = ("MAP", "LAST BUILD", "VERSION (master)", "OWN BRANCH", "BEHIND MASTER", "IN AC SINCE")
    w = [max(len(str(r[i])) for r in rows + [head]) for i in range(len(head))]
    line = lambda r: "  ".join(str(c).ljust(w[i]) for i, c in enumerate(r)).rstrip()
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    subj = git("show", "-s", "--format=%s", "master")
    out = [
        "ASSETTO CORSA MAPS: MAPPER VERSION OF EACH BUILD",
        f"Updated {now}. Rewritten by tools\\rebuild.ps1 at the end of every build; to refresh it without building:",
        "    powershell -ExecutionPolicy Bypass -File tools\\rebuild.ps1 -Registry",
        f"master now: {short(master)} {commit_date(master)}  \"{subj[:90]}\"",
        "",
        "VERSION = last master commit included in the code of that build.",
        "OWN BRANCH = the build came from a branch with its own commits that master does not have (+N commits).",
        "BEHIND MASTER = master commits after its version that change the code (tools/) or the map's folder.",
        "\"up to date\": rebuilding now would bring nothing new from master.",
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
