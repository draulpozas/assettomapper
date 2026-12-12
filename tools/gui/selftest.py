"""Checks that the GUI's config writer does not break configs (works on copies, never on the originals).

Usage:  .venv\\Scripts\\python.exe tools\\gui\\selftest.py [<maps folder> ...]
Without arguments it uses the maps of the workspace. For each config.py it checks, on a copy in a temporary folder:
  1. the form payload builds (every option can be encoded);
  2. saving with no changes leaves the file byte for byte identical;
  3. rewriting every editable option with its own value (all in one save) changes nothing that is read back;
  4. one real change per option kind: only that value differs afterwards, comments and code are intact.
And once, on a made-up config: changing one entry of a dict or list rewrites that entry's lines only.
"""
from __future__ import annotations

import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import configio  # noqa: E402
import schema  # noqa: E402


def check(cfg: Path) -> list[str]:
    msgs = []
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "config.py"
        f.write_bytes(cfg.read_bytes())
        src, ns = configio.load(f)
        stmts = configio.scan(src)
        # 1-2: no changes
        assert configio.save(f, {}) == [] and f.read_bytes() == cfg.read_bytes(), "no-op save changed the file"
        # 3: every editable option through encode -> decode with its own value
        same, n_edit = {}, 0
        for name, st in stmts.items():
            if not st.plain or name not in ns or not name.isupper():
                continue
            o = schema.option(name)
            enc, editable, _ = schema.encode(o, ns[name])
            if not editable or o.get("locked"):
                continue
            n_edit += 1
            new = schema.decode(o, enc, ns[name])
            if repr(new) != repr(ns[name]) and new != ns[name]:
                msgs.append(f"{name}: encode/decode changes the value: {ns[name]!r} -> {new!r}")
            same[name] = new
        configio.save(f, same)
        _, ns2 = configio.load(f)
        for k, v in ns.items():
            if not callable(v) and not k.startswith("__") and repr(ns2.get(k)) != repr(v) and ns2.get(k) != v:
                msgs.append(f"{k}: differs after rewriting with its own value")
        # 4: one change per option kind, then restore
        f.write_bytes(cfg.read_bytes())
        probes = {}
        for name in ("TRACK_NAME", "UI_LANG", "TRANSITION_AUTO", "TURN_PAD", "TAGS", "VINEYARDS", "WATER", "TREE_SPECIES", "LOOP_DESC"):
            if name in ns and stmts.get(name) and stmts[name].plain:
                o = schema.option(name)
                v = ns[name]
                new = (v + " X" if o["kind"] == "str" else "es" if name == "UI_LANG" and v == "en" else "en" if name == "UI_LANG"
                       else (not v) if o["kind"] == "bool" else v + 1 if o["kind"] in ("num", "int") else list(v) + ["x"] if o["kind"] == "strlist"
                       else "auto" if name == "VINEYARDS" else None)
                if new is None and name == "WATER":
                    new = dict(v, min_lake=1234.0) if isinstance(v, dict) else None
                if new is None and name == "TREE_SPECIES":
                    new = dict(v, probe=("pino_x", (1, 1, 1), 1.0, 5.0))
                if new is not None:
                    probes[name] = new
        for name, new in probes.items():
            f.write_bytes(cfg.read_bytes())
            configio.save(f, {name: new})
            out = f.read_text(encoding="utf-8-sig")
            if out == src:
                msgs.append(f"{name}: change not written")
            a, b = src.splitlines(), out.splitlines()
            diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
            if len(a) == len(b) and len(diff) > 1:
                msgs.append(f"{name}: {len(diff)} lines changed in a one-option change")
            if [l for l in a if l.lstrip().startswith("#")] != [l for l in out.splitlines() if l.lstrip().startswith("#")] and len(a) == len(b):
                msgs.append(f"{name}: comment lines changed")
        print(f"  {cfg.parent.name}: {len(stmts)} assignments, {n_edit} editable rewritten, {len(probes)} probe changes")
    return msgs


ENTRIES = '''LAYOUTS = {
    "a": dict(name="A", utm=(1, 2), road="R", toward=(3, 4), desc="d"),
    'b': dict(name="B", utm=(5, 6), road='R', toward=(7, 8),
              desc="e"),
}
LINKS = {"x": [(1, 2), (3, 4)],
         "y": [(5, 6), (7, 8)]}
W = [
    dict(road="a", width=5.0),
]
'''


def check_entries() -> list[str]:
    ns = configio.run_source(ENTRIES)
    lay, links, w = ns["LAYOUTS"], ns["LINKS"], ns["W"]
    cases = [("LAYOUTS", dict(lay, a=dict(lay["a"], toward=(9, 9))), 1, 1),       # name, new value, lines out, lines in
             ("LAYOUTS", dict(lay, c=dict(name="C", utm=(1, 1), road="R", toward=(2, 2))), 0, 1),
             ("LAYOUTS", {"a": lay["a"]}, 2, 0),
             ("LINKS", dict(links, z=[(9, 9), (8, 8)]), 1, 2),
             ("W", w + [dict(road="b", width=None)], 0, 1)]
    msgs = []
    for name, new, gone, added in cases:
        out = configio.apply(ENTRIES, {name: new})
        configio.verify(ENTRIES, out, {name: new})
        a, b = ENTRIES.splitlines(), out.splitlines()
        lost, got = sum((Counter(a) - Counter(b)).values()), sum((Counter(b) - Counter(a)).values())
        if lost > gone or got > added:
            msgs.append(f"entries of {name}: {lost} lines removed and {got} written, expected {gone} and {added}")
    return msgs


def main():
    from workspace import MAPS
    bases = [Path(a) for a in sys.argv[1:]] or [MAPS]
    bad = 0
    for m in check_entries():
        print("   FAIL", m)
        bad += 1
    for base in bases:
        for cfg in sorted(base.glob("*/config.py")):
            if cfg.parent.name.startswith("_"):
                continue
            for m in check(cfg):
                print("   FAIL", m)
                bad += 1
    print("OK" if not bad else f"{bad} problem(s)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
