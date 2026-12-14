"""Rewrites a map's config.py with the option names and values of the English version.

Usage:  .venv\\Scripts\\python.exe tools\\migrate_config.py [--map <id> | --all] [--dry-run]

Renames (the old names still work for one version, with a note in the log):
  TALUD                                       -> SLOPES
  BUILDING_STYLE "castilian" / "rioja" /      -> "spain_castile" / "spain_rioja" /
                 "sierra" / "whitewashed" /      "spain_mountains_central" / "spain_mediterranean" /
                 "tuscan"                        "italy_tuscan" (also as base= of a dict, like the next ones)
  BUILDING_STYLE "castellano" / "riojano" /   -> "spain_castile" / "spain_rioja" /
                 "alpino"                        "alpine"
  BUILDING_STYLE "mediterranean" /            -> "italy_tuscan"
                 "mediterraneo"
  BRIDGE_STYLE, STRUCTURES and WALLS styles   -> "piedra" -> "stone", "hormigon" -> "concrete"

Only those names and values change: comments, layout and everything else stay as they are. The old file is kept
next to it as config.py.bak (unless --dry-run, which only shows the changes). Without --map / --all it uses the
active map (ASSETTOMAPPER_MAP or maps/active.txt), like the other scripts.
"""
from __future__ import annotations

import difflib
import io
import os
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
from building_regions import ALIASES  # noqa: E402
from workspace import MAPS, map_dir  # noqa: E402

OPTIONS = {"TALUD": "SLOPES"}
# option (top-level assignment) -> {old string value: new}
VALUES = {
    "BUILDING_STYLE": ALIASES,
    "BRIDGE_STYLE": {"piedra": "stone", "hormigon": "concrete"},
    "STRUCTURES": {"piedra": "stone", "hormigon": "concrete"},
    "WALLS": {"piedra": "stone", "hormigon": "concrete"},
}


def migrate(src: str) -> tuple[str, list[str]]:
    """New text of a config and the list of changes made."""
    lines = io.StringIO(src).readlines()
    edits = []                                   # (row, col_start, col_end, new text)
    notes = []
    option = None                                # option assigned by the current top-level statement
    toks = tokenize.generate_tokens(io.StringIO(src).readline)
    first = True                                 # first token of a logical line
    for tk in toks:
        if tk.type in (tokenize.NEWLINE, tokenize.ENDMARKER):
            first = True
            continue
        if tk.type in (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT):
            continue
        if first:
            first = False
            option = tk.string if tk.type == tokenize.NAME and tk.start[1] == 0 else None
            if option in OPTIONS:
                option = OPTIONS[option]
        if tk.type == tokenize.NAME and tk.string in OPTIONS and tk.start[1] == 0:
            edits.append((tk.start[0], tk.start[1], tk.end[1], OPTIONS[tk.string]))
            notes.append(f"line {tk.start[0]}: {tk.string} -> {OPTIONS[tk.string]}")
        elif tk.type == tokenize.STRING and option in VALUES and tk.start[0] == tk.end[0]:
            body = tk.string.lstrip("rRbBuUfF")
            q = body[0]
            value = body[1:-1]
            new = VALUES[option].get(value)
            if new and body[-1] == q and q in "'\"" and not body.startswith(q * 3):
                pre = tk.string[:len(tk.string) - len(body)]
                edits.append((tk.start[0], tk.start[1], tk.end[1], f"{pre}{q}{new}{q}"))
                notes.append(f"line {tk.start[0]}: {option} \"{value}\" -> \"{new}\"")
    for row, c0, c1, new in sorted(edits, reverse=True):
        ln = lines[row - 1]
        lines[row - 1] = ln[:c0] + new + ln[c1:]
    return "".join(lines), notes


def _map_ids() -> list[str]:
    if "--all" in sys.argv:
        return sorted(p.parent.name for p in MAPS.glob("*/config.py") if not p.parent.name.startswith("_"))
    if "--map" in sys.argv:
        i = sys.argv.index("--map")
        if i + 1 >= len(sys.argv):
            raise SystemExit("--map needs the map id (folder in maps/)")
        return [sys.argv[i + 1]]
    if os.environ.get("ASSETTOMAPPER_MAP"):
        return [os.environ["ASSETTOMAPPER_MAP"]]
    f = MAPS / "active.txt"
    if f.exists():
        return [f.read_text(encoding="utf-8").strip()]
    raise SystemExit("no active map: use --map <id>, --all or write the id in maps/active.txt")


def main():
    dry = "--dry-run" in sys.argv
    for map_id in _map_ids():
        cfg = map_dir(map_id) / "config.py"
        if not cfg.exists():
            raise SystemExit(f"{cfg} does not exist")
        raw = cfg.read_bytes()
        src = raw.decode("utf-8-sig")
        new, notes = migrate(src)
        if not notes:
            print(f"{map_id}: nothing to change")
            continue
        print(f"{map_id}: {len(notes)} change(s)")
        for n in notes:
            print("  " + n)
        if dry:
            sys.stdout.writelines(difflib.unified_diff(src.splitlines(keepends=True), new.splitlines(keepends=True),
                                                       f"{map_id}/config.py", f"{map_id}/config.py (new)"))
            continue
        bak = cfg.with_name("config.py.bak")
        bak.write_bytes(raw)
        cfg.write_bytes((b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b"") + new.encode("utf-8"))
        print(f"  written; the old file is in {bak}")


if __name__ == "__main__":
    main()
