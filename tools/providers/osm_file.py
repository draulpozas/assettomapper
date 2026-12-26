"""A drawn .osm file (JOSM) that answers the Overpass queries of the toolkit, for the test maps (SCENE = "<file>.osm").

osm.fetch() asks here instead of the servers, with the text of the real query. So the data of the test map go through the
same filters as those of a real one, and a query that forgets something forgets it here too.

Only the part of Overpass QL that the toolkit writes is understood: node / way / relation (rel) with tag filters, a bounding
box, ids, `(w.set)`, `(r.set)`, `(pivot.set)`; unions; `is_in(lat,lon)`; `->.set`; and `out` with ids, tags, body, geom.
Anything else raises ValueError with the piece that it does not know: add it here with the query that needs it.

New objects of JOSM have negative ids, and here each one gets the same number without the sign. The tags `synth` and
`synth:*` (relief and photo, scene_osm.py) are left out of the answers: they do not exist in OpenStreetMap.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

KINDS = {"node": "node", "way": "way", "relation": "relation", "rel": "relation"}
ORDER = ("node", "way", "relation")


def is_synth(key):
    return key == "synth" or key.startswith("synth:")


class File:
    """nodes {id: (lon, lat, tags)}, ways {id: (node ids, tags)}, relations {id: ([(type, id, role)], tags)}; tags as drawn."""
    def __init__(self, path):
        self.path = Path(path)
        root = ET.parse(self.path).getroot()
        self.nodes, self.ways, self.relations = {}, {}, {}
        for e in root:
            if e.tag not in ORDER or e.get("action") == "delete" or e.get("visible") == "false":
                continue
            i = abs(int(e.get("id")))
            tags = {t.get("k"): t.get("v") for t in e.findall("tag")}
            into = self.of(e.tag)
            if i in into:
                raise ValueError(f"{self.path.name}: two objects of type {e.tag} with the id {i}")
            if e.tag == "node":
                into[i] = (float(e.get("lon")), float(e.get("lat")), tags)
            elif e.tag == "way":
                into[i] = ([abs(int(n.get("ref"))) for n in e.findall("nd")], tags)
            else:
                into[i] = ([(m.get("type"), abs(int(m.get("ref"))), m.get("role") or "") for m in e.findall("member")], tags)
        for i, (nds, _) in self.ways.items():
            lost = [n for n in nds if n not in self.nodes]
            if lost:
                raise ValueError(f"{self.path.name}: way {i} uses nodes that are not in the file: {lost[:5]}")

    def of(self, kind):
        return {"node": self.nodes, "way": self.ways, "relation": self.relations}[kind]

    def tags(self, kind, i):
        return self.of(kind)[i][-1]

    def points(self, way):
        """[(lon, lat)] of a way."""
        return [self.nodes[n][:2] for n in self.ways[way][0]]

    # ---------------------------------------------------------------- where the objects are
    def in_box(self, kind, i, box):
        s, w, n, e = box
        if kind == "node":
            lon, lat, _ = self.nodes[i]
            return s <= lat <= n and w <= lon <= e
        if kind == "way":
            p = self.points(i)
            return any(s <= y <= n and w <= x <= e for x, y in p) or any(_crosses(a, b, box) for a, b in zip(p[:-1], p[1:]))
        return any(j in self.of(k) and self.in_box(k, j, box) for k, j, _ in self.relations[i][0] if k != "relation")

    def around(self, lat, lon):
        """Ids of the relations whose area has the point inside."""
        import osm_areas
        out = set()
        for i, (_, tags) in self.relations.items():
            if tags.get("type") in ("boundary", "multipolygon"):
                m = osm_areas.members(self.element("relation", i, {"geom"}))
                if any(_inside(r, lon, lat) for r, _ in m["outer"]) and not any(_inside(r, lon, lat) for r, _ in m["inner"]):
                    out.add(i)
        return out

    # ---------------------------------------------------------------- as Overpass writes them
    def element(self, kind, i, mode):
        """The JSON of an object. mode: the words of its `out` (ids, tags, body, geom)."""
        out, geom = dict(type=kind, id=i), "geom" in mode
        full = not mode & {"ids", "tags"}                         # `out tags` and `out ids` leave the nodes and members out
        ll = lambda n: dict(lat=self.nodes[n][1], lon=self.nodes[n][0])
        if kind == "node":
            if geom or full:
                out.update(ll(i))
        elif kind == "way":
            if full:
                out["nodes"] = list(self.ways[i][0])
            if geom:
                out["geometry"] = [ll(n) for n in self.ways[i][0]]
        elif full:
            out["members"] = []
            for k, j, role in self.relations[i][0]:
                m = dict(type=k, ref=j, role=role)
                if geom and j in self.of(k):
                    if k == "node":
                        m.update(ll(j))
                    elif k == "way":
                        m["geometry"] = [ll(n) for n in self.ways[j][0]]
                out["members"].append(m)
        tags = {k: v for k, v in self.tags(kind, i).items() if not is_synth(k)}
        if tags and ("ids" not in mode or "tags" in mode):
            out["tags"] = tags
        return out

    def answer(self, query):
        """The answer to an Overpass query: {"elements": [...]}."""
        return dict(version=0.6, generator=f"AssettoMapper, from {self.path.name}", elements=_Query(self, query).run())


def _crosses(a, b, box):
    """The segment a-b (lon, lat) touches the box (Liang-Barsky)."""
    s, w, n, e = box
    t0, t1 = 0.0, 1.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    for p, q in ((-dx, a[0] - w), (dx, e - a[0]), (-dy, a[1] - s), (dy, n - a[1])):
        if p == 0:
            if q < 0:
                return False
        elif p < 0:
            t0 = max(t0, q / p)
        else:
            t1 = min(t1, q / p)
    return t0 <= t1


def _inside(ring, x, y):
    odd = False
    for (x0, y0), (x1, y1) in zip(ring[:-1], ring[1:]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) / (y1 - y0) * (x1 - x0):
            odd = not odd
    return odd


_STR = r'"((?:[^"\\]|\\.)*)"'
_FILTER = re.compile(rf'\[\s*(!?)\s*{_STR}\s*(?:(!?[=~])\s*{_STR}\s*(,\s*i)?)?\s*\]')
_NUM = r"-?\d+(?:\.\d+)?"
_BOX = re.compile(rf"\(\s*({_NUM})\s*,\s*({_NUM})\s*,\s*({_NUM})\s*,\s*({_NUM})\s*\)")
_IDS = re.compile(r"\(\s*(?:id\s*:\s*)?(\d+(?:\s*,\s*\d+)*)\s*\)")
_FROM = re.compile(r"\(\s*(w|r|pivot)\.(\w+)\s*\)")
_IS_IN = re.compile(rf"is_in\(\s*({_NUM})\s*,\s*({_NUM})\s*\)")
_INTO = re.compile(r"->\s*\.(\w+)")
_KIND = re.compile(r"(node|way|relation|rel)\b")
_SET = re.compile(r"\.(\w+)")
_OUT = re.compile(r"(?:\.(\w+)\s+)?out\b([^;]*)")
_SETTINGS = re.compile(r"(?:\[\s*\w+\s*:[^\]]*\]\s*)+;")
OUT_WORDS = {"ids", "tags", "body", "geom"}


class _Query:
    def __init__(self, file, text):
        self.f, self.t, self.i = file, text, 0
        self.sets, self.out = {"_": set()}, []                    # a set: {(kind, id)}; areas: ("area", id of the relation)

    def fail(self, why="not understood"):
        raise ValueError(f"Overpass query for {self.f.path.name}, {why}: {self.t[self.i:self.i + 80]!r} "
                         "(tools/providers/osm_file.py says what it knows)")

    def eat(self, rx):
        """The match of the pattern at the cursor (after the blanks), or None."""
        while self.i < len(self.t) and self.t[self.i].isspace():
            self.i += 1
        m = rx.match(self.t, self.i)
        if m:
            self.i = m.end()
        return m

    def need(self, char):
        if not self.eat(re.compile(re.escape(char))):
            self.fail(f"{char!r} expected")

    def run(self):
        self.eat(_SETTINGS)
        while True:
            self.eat(re.compile(""))
            if self.i >= len(self.t):
                return self.out
            m = self.eat(_OUT)
            if m:
                self.write(self.get(m[1] or "_"), set(m[2].split()))
            else:
                self.statement()
            self.need(";")

    def get(self, name):
        if name not in self.sets:
            self.fail(f"no set .{name}")
        return self.sets[name]

    def write(self, found, mode):
        if mode - OUT_WORDS:
            self.fail(f"unknown words in out: {sorted(mode - OUT_WORDS)}")
        for kind in ORDER:
            self.out += [self.f.element(kind, i, mode) for k, i in sorted(found) if k == kind]

    def statement(self):
        """One statement without its `;`. Its result goes to its ->.set, or to the default one, and is returned."""
        if self.eat(re.compile(r"\(")):    # a union
            found = set()
            while not self.eat(re.compile(r"\)")):
                found |= self.statement(); self.need(";")
        elif m := self.eat(_IS_IN):
            found = {("area", i) for i in self.f.around(float(m[1]), float(m[2]))}
        elif m := self.eat(_KIND):
            found = self.query(KINDS[m[1]])
        elif m := self.eat(_SET):
            found = self.get(m[1])
        else:
            self.fail()
        m = self.eat(_INTO)
        self.sets[m[1] if m else "_"] = found
        return found

    def query(self, kind):
        found = {i for i in self.f.of(kind)}
        while True:
            if m := self.eat(_FILTER):
                no, key, op, val, fold = m.groups()
                if no and op:
                    self.fail("a filter with ! and a value")
                rx = re.compile(re.sub(r"\\(.)", r"\1", val), re.I if fold else 0) if op and "~" in op else None

                def ok(t):
                    if op is None:
                        return (key in t) != bool(no)
                    hit = key in t and (bool(rx.search(t[key])) if rx else t[key] == val)
                    return hit != op.startswith("!")
                found = {i for i in found if ok(self.f.tags(kind, i))}
            elif m := self.eat(_BOX):
                box = tuple(map(float, m.groups()))
                found = {i for i in found if self.f.in_box(kind, i, box)}
            elif m := self.eat(_IDS):
                found &= {int(v) for v in m[1].split(",")}
            elif m := self.eat(_FROM):
                src = self.get(m[2])
                if m[1] == "pivot":
                    if kind != "relation":
                        self.fail("pivot of something that is not a relation")
                    found &= {i for k, i in src if k == "area"}
                elif m[1] == "w":
                    if kind != "node":
                        self.fail("(w.set) of something that is not a node")
                    found &= {n for k, i in src if k == "way" for n in self.f.ways[i][0]}
                else:
                    found &= {j for k, i in src if k == "relation" for t, j, _ in self.f.relations[i][0] if t == kind}
            else:
                return {(kind, i) for i in found}
