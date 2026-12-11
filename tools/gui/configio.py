"""Read a map's config.py and rewrite only the simple top-level assignments that change.

Same idea as tools/migrate_config.py: the file is tokenized, the value of each edited assignment is replaced in
place, and everything else (comments, functions, layout) stays byte for byte. An assignment can be edited only if
its value is a plain literal (numbers, strings, lists, tuples, dicts, sets, dict(...) / set(...) calls) with no
comment inside it. Code (tree_weights, computed values) is never touched.
"""
from __future__ import annotations

import ast
import builtins
import importlib.util
import io
import json
import re
import tokenize
from dataclasses import dataclass
from pathlib import Path

_CALLS = {"dict", "set", "frozenset", "tuple", "list"}


class ConfigError(ValueError):
    pass


# --------------------------------------------------------------------------------------------- plain values
def _ok(n: ast.AST) -> bool:
    if isinstance(n, ast.Constant):
        return True
    if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
        return all(_ok(e) for e in n.elts)
    if isinstance(n, ast.Dict):
        return all(k is not None and _ok(k) and _ok(v) for k, v in zip(n.keys, n.values))
    if isinstance(n, ast.UnaryOp):
        return isinstance(n.op, (ast.USub, ast.UAdd)) and _ok(n.operand)
    if isinstance(n, ast.BinOp):
        return isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)) and _ok(n.left) and _ok(n.right)
    if isinstance(n, ast.Call):
        return (isinstance(n.func, ast.Name) and n.func.id in _CALLS and all(_ok(a) for a in n.args)
                and all(k.arg is not None and _ok(k.value) for k in n.keywords))
    return False


def is_plain(expr: str) -> bool:
    try:
        return _ok(ast.parse(expr.strip(), mode="eval").body)
    except SyntaxError:
        return False


def safe_eval(expr: str):
    """Value of a plain literal expression (also dict(a=1) and set()); ConfigError if it is anything else."""
    if not is_plain(expr):
        raise ConfigError("only plain values are allowed: numbers, text, lists, tuples, {…}, dict(…), set(), None")
    env = {n: getattr(builtins, n) for n in _CALLS}
    return eval(compile(ast.parse(expr.strip(), mode="eval"), "<gui>", "eval"), {"__builtins__": {}}, env)


# ---------------------------------------------------------------------------------------------- formatting
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")


def _one(v, dict_call=False) -> str:
    if v is None or isinstance(v, bool):
        return repr(v)
    if isinstance(v, int):
        return repr(int(v))
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            raise ConfigError("nan / inf cannot be written")
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, tuple):
        return "(" + ", ".join(_one(e) for e in v) + ("," if len(v) == 1 else "") + ")"
    if isinstance(v, list):
        return "[" + ", ".join(_one(e) for e in v) + "]"
    if isinstance(v, (set, frozenset)):
        return "{" + ", ".join(_one(e) for e in sorted(v, key=repr)) + "}" if v else "set()"
    if isinstance(v, dict):
        if dict_call and v and all(isinstance(k, str) and _IDENT.match(k) for k in v):
            return "dict(" + ", ".join(f"{k}={_one(x)}" for k, x in v.items()) + ")"
        return "{" + ", ".join(f"{_one(k)}: {_one(x)}" for k, x in v.items()) + "}"
    raise ConfigError(f"cannot write a value of type {type(v).__name__}")


def fmt(v, dict_call=False, indent=0, width=110) -> str:
    """Python text of a plain value; containers longer than `width` go one item per line."""
    s = _one(v, dict_call)
    if len(s) + indent <= width or not isinstance(v, (list, tuple, set, frozenset, dict)) or not v:
        return s
    pad = " " * (indent + 4)
    if isinstance(v, dict):
        call = dict_call and all(isinstance(k, str) and _IDENT.match(k) for k in v)
        items = [(f"{k}=" if call else f"{_one(k)}: ") + fmt(x, False, indent + 4, width) for k, x in v.items()]
        o, c = ("dict(", ")") if call else ("{", "}")
    else:
        items = [fmt(e, False, indent + 4, width) for e in (sorted(v, key=repr) if isinstance(v, (set, frozenset)) else v)]
        o, c = ("(", ")") if isinstance(v, tuple) else ("[", "]") if isinstance(v, list) else ("{", "}")
    return o + "\n" + "".join(f"{pad}{it},\n" for it in items) + " " * indent + c


# ------------------------------------------------------------------------------------------------ reading
def decode_bytes(raw: bytes) -> tuple[str, bool]:
    bom = raw.startswith(b"\xef\xbb\xbf")
    return raw.decode("utf-8-sig"), bom


def run_source(src: str, name: str = "config") -> dict:
    """Execute a config's text and return its namespace (like mapcfg does with the file)."""
    ns = {"__name__": name, "__file__": f"{name}.py"}
    exec(compile(src, f"{name}.py", "exec"), ns)
    return ns


@dataclass
class Stmt:
    name: str
    start: int            # offset of the value
    end: int
    text: str
    plain: bool           # value is a plain literal with no comment inside: can be rewritten


def scan(src: str) -> dict[str, Stmt]:
    """Top-level `NAME = value` statements (the last one wins when a name is assigned twice)."""
    starts = [0]
    for ln in io.StringIO(src).readlines():
        starts.append(starts[-1] + len(ln))

    def off(pos):
        return starts[pos[0] - 1] + pos[1]

    out: dict[str, Stmt] = {}
    line: list[tokenize.TokenInfo] = []
    for tk in tokenize.generate_tokens(io.StringIO(src).readline):
        if tk.type in (tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING):
            continue
        if tk.type in (tokenize.NEWLINE, tokenize.ENDMARKER):
            sig = [t for t in line if t.type not in (tokenize.NL, tokenize.COMMENT)]
            if (len(sig) >= 3 and sig[0].type == tokenize.NAME and sig[0].start[1] == 0
                    and sig[1].type == tokenize.OP and sig[1].string == "="):
                a, b = off(sig[2].start), off(sig[-1].end)
                text = src[a:b]
                inner_comment = any(t.type == tokenize.COMMENT and a <= off(t.start) < b for t in line)
                out[sig[0].string] = Stmt(sig[0].string, a, b, text, is_plain(text) and not inner_comment)
            line = []
            continue
        line.append(tk)
    return out


def load(path: Path) -> tuple[str, dict]:
    src, _ = decode_bytes(Path(path).read_bytes())
    return src, run_source(src, Path(path).parent.name)


# ------------------------------------------------------------------------------------------------ writing
def apply(src: str, changes: dict[str, object]) -> str:
    """New text of a config with these options set. Existing ones are rewritten in place; new ones are appended."""
    nl = "\r\n" if "\r\n" in src else "\n"
    stmts = scan(src)
    edits, added = [], []
    for name, value in changes.items():
        st = stmts.get(name)
        if st is None:
            added.append(f"{name} = {fmt(value, dict_call=isinstance(value, dict))}")
            continue
        if not st.plain:
            raise ConfigError(f"{name} is code or has comments inside its value: edit it by hand in config.py")
        edits.append((st.start, st.end, fmt(value, dict_call=not st.text.lstrip().startswith("{"))))
    for a, b, new in sorted(edits, reverse=True):
        src = src[:a] + new.replace("\n", nl) + src[b:]
    if added:
        if not src.endswith(("\n", "\r")):
            src += nl
        src += nl + "# ---- added by the GUI" + nl + nl.join(a.replace("\n", nl) for a in added) + nl
    return src


def _comparable(ns: dict) -> dict:
    return {k: repr(v) for k, v in ns.items() if not k.startswith("__") and not callable(v)
            and not isinstance(v, type(builtins))}


def verify(old_src: str, new_src: str, changes: dict[str, object]) -> None:
    """The new text compiles, the edited options have the requested values and nothing else changed."""
    try:
        new = run_source(new_src)
    except Exception as e:                    # noqa: BLE001
        raise ConfigError(f"the new config would not load: {e}") from e
    old = run_source(old_src)
    for k, v in changes.items():
        if repr(new.get(k, "<missing>")) != repr(v) and new.get(k, "<missing>") != v:
            raise ConfigError(f"{k}: written value does not read back as {v!r}")
    a, b = _comparable(old), _comparable(new)
    for k in set(a) | set(b):
        if k not in changes and a.get(k) != b.get(k):
            raise ConfigError(f"{k} changed by accident")
    for k, v in old.items():
        if callable(v) and not k.startswith("__") and k not in new:
            raise ConfigError(f"function {k} would disappear")


def save(path: Path, changes: dict[str, object]) -> list[str]:
    """Write the changes into a config file (keeps config.py.bak, the BOM and the line ends). Returns the names."""
    path = Path(path)
    raw = path.read_bytes()
    src, bom = decode_bytes(raw)
    new = apply(src, changes)
    verify(src, new, changes)
    if new == src:
        return []
    path.with_name(path.name + ".bak").write_bytes(raw)
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + new.encode("utf-8"))
    return list(changes)
