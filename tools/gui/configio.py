"""Read a map's config.py and rewrite only the simple top-level assignments that change.

Same idea as tools/migrate_config.py: the file is tokenized, the value of each edited assignment is replaced in
place (in a dict or a list, only the entries that differ), and everything else (comments, functions, layout) stays
byte for byte. An assignment can be edited only if
its value is a plain literal (numbers, strings, lists, tuples, dicts, sets, dict(...) / set(...) calls) with no
comment inside it. Code (tree_weights, computed values) is never touched.
"""
from __future__ import annotations

import ast
import builtins
import difflib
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


# ------------------------------------------------------------------------------------------ editing single entries
def _offsets(text: str):
    """(line, utf-8 byte column) of an ast node -> character offset in text."""
    lines = text.splitlines(keepends=True) or [""]
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln))

    def off(line: int, col: int) -> int:
        return starts[line - 1] + len(lines[line - 1].encode("utf-8")[:col].decode("utf-8"))
    return off


def _same(a, b) -> bool:
    return repr(a) == repr(b)


def _entries(node: ast.AST, off):
    """[(entry start, entry end, value node)] of a dict literal, dict(k=...) call or list literal; None if not one."""
    if isinstance(node, ast.Dict):
        return [(off(k.lineno, k.col_offset), off(v.end_lineno, v.end_col_offset), v) for k, v in zip(node.keys, node.values)]
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "dict" and not node.args:
        return [(off(k.lineno, k.col_offset), off(k.value.end_lineno, k.value.end_col_offset), k.value) for k in node.keywords]
    if isinstance(node, ast.List):
        return [(off(e.lineno, e.col_offset), off(e.end_lineno, e.end_col_offset), e) for e in node.elts]
    return None


def _column(text: str, pos: int) -> int:
    return pos - (text.rfind("\n", 0, pos) + 1)


def _patch(text: str, node: ast.AST, off, old, new, edits: list) -> bool:
    """Collect in edits the (start, end, replacement) that turn old into new touching only the entries that differ.
    False = not possible this way (the whole value has to be rewritten)."""
    ent = _entries(node, off)
    if not ent or type(old) is not type(new) or not isinstance(old, (dict, list)) or not new:
        return False
    a = off(node.lineno, node.col_offset)
    multiline = "\n" in text[a:ent[-1][0]]
    is_call = isinstance(node, ast.Call)
    n = len(ent)
    if len(old) != n:                                      # duplicate keys in the literal
        return False
    changed, deleted, added = [], [], []                   # (index, old value, new value) / index / (key, value)
    if isinstance(old, dict):
        keys = list(old)
        kept = [k for k in keys if k in new]
        if list(new)[:len(kept)] != kept:                  # reordered, or a new key in the middle
            return False
        if is_call and not all(isinstance(k, str) and _IDENT.match(k) for k in new):
            return False
        for i, k in enumerate(keys):
            if k not in new:
                deleted.append(i)
            elif not _same(old[k], new[k]):
                changed.append((i, old[k], new[k]))
        added = [(k, new[k]) for k in new if k not in old]
    else:
        sm = difflib.SequenceMatcher(a=[repr(e) for e in old], b=[repr(e) for e in new], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "replace" and i2 - i1 == j2 - j1:
                changed += [(i, old[i], new[j1 + i - i1]) for i in range(i1, i2)]
            elif tag == "delete":
                deleted += list(range(i1, i2))
            elif tag == "insert" and i1 == n:
                added += [(None, v) for v in new[j1:j2]]
            elif tag != "equal":
                return False
    if len(deleted) == n:
        return False
    # nested dicts written as dict(...) stay that way in the entries added to this container
    call_style = any(isinstance(v, ast.Call) and getattr(v.func, "id", "") == "dict" for _, _, v in ent)
    for i, o, v in changed:
        node_i = ent[i][2]
        sub: list = []
        if _patch(text, node_i, off, o, v, sub):
            edits += sub
            continue
        s, e = off(node_i.lineno, node_i.col_offset), off(node_i.end_lineno, node_i.end_col_offset)
        as_call = isinstance(v, dict) and isinstance(node_i, ast.Call)
        edits.append((s, e, fmt(v, dict_call=as_call, indent=_column(text, ent[i][0]))))
    i = 0
    while i < n:                                           # runs of deleted entries, with their separators
        if i not in deleted:
            i += 1
            continue
        j = i
        while j + 1 < n and j + 1 in deleted:
            j += 1
        if j + 1 < n:
            edits.append((ent[i][0], ent[j + 1][0], ""))
        else:
            edits.append((ent[i - 1][1], ent[j][1], ""))
        i = j + 1
    if added:
        last = next(i for i in range(n - 1, -1, -1) if i not in deleted)
        pad = _column(text, ent[last][0])
        items = []
        for k, v in added:
            prefix = "" if k is None else f"{k}=" if is_call else f"{_one(k)}: "
            body = fmt(v, dict_call=call_style and isinstance(v, dict), indent=pad)
            if not multiline and "\n" in body:
                return False
            items.append(prefix + body)
        sep = ",\n" + " " * pad if multiline else ", "
        at = ent[last][1]
        edits.append((at, at, "".join(sep + it for it in items)))
    # a one-line value that grows too long is rewritten (one entry per line)
    if not multiline and len(new) > len(old) and _column(text, a) + len(_one(new, is_call)) > 110:
        return False
    return True


def patch_value(text: str, old, new) -> str | None:
    """The source of one value with only the differing entries rewritten, or None (then rewrite it whole)."""
    try:
        node = ast.parse(text, mode="eval").body
        edits: list = []
        if not _patch(text, node, _offsets(text), old, new, edits):
            return None
        for a, b, s in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
            text = text[:a] + s + text[b:]
        got = safe_eval(text)
    except (SyntaxError, ConfigError, ValueError, StopIteration):
        return None
    return text if repr(got) == repr(new) else None


# ------------------------------------------------------------------------------------------------ writing
def apply(src: str, changes: dict[str, object]) -> str:
    """New text of a config with these options set. Existing ones are rewritten in place (in a dict or a list only
    the entries that differ, when possible); new ones are appended."""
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
        text = st.text.replace("\r\n", "\n")
        new = patch_value(text, safe_eval(text), value)
        if new is None:
            new = fmt(value, dict_call=not text.lstrip().startswith("{"))
        edits.append((st.start, st.end, new))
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
