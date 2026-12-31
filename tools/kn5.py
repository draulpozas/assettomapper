"""Reader/writer of Assetto Corsa's KN5 format (track/car models).

Structure (little-endian):
  "sc6969" · int32 version · [int32 extra if version > 5]
  textures:   int32 n · { int32 active, str name, uint32 size, bytes }
  materials:  int32 n · { str name, str shader, u8 blend, u8 alphaTested, int32 depthMode (v>4),
                          int32 nProps · { str, f32 A, f32[2] B, f32[3] C, f32[4] D },
                          int32 nTex · { str sampler, int32 slot, str texture } }
  root node (recursive):
    int32 class (1 = dummy, 2 = mesh, 3 = skinned mesh) · str name · int32 nChildren · u8 active
    dummy: f32[16] matrix (row-major, translation in the last row)
    mesh:  u8 shadows, u8 visible, u8 transparent,
           uint32 nVert · { f32[3] pos, f32[3] normal, f32[2] uv, f32[3] tangent }
           uint32 nIdx · uint16[]
           uint32 material · uint32 layer · f32 lodIn · f32 lodOut · f32[3] centre · f32 radius · u8 renderable
    children...
Strings: int32 length + UTF-8 bytes.
Coordinates in AC: X = east, Y = up, Z = SOUTH (Z = -north). Checked in the game: with Z = north the world comes out
mirrored (the geography flipped even though everything is consistent inside).
Front face: normal = cross(b - a, c - a) points outwards (validated with the reference track).
"""
from __future__ import annotations

import io
import struct
from dataclasses import dataclass, field

import numpy as np

VERTEX_DTYPE = np.dtype([("pos", "<f4", 3), ("normal", "<f4", 3), ("uv", "<f4", 2), ("tangent", "<f4", 3)])


@dataclass
class Texture:
    name: str
    data: bytes
    active: int = 1


@dataclass
class Material:
    name: str
    shader: str = "ksPerPixel"
    blend: int = 0
    alpha_tested: bool = False
    depth_mode: int = 0
    # name -> (A, (B2), (C3), (D4))
    props: dict = field(default_factory=dict)
    textures: list = field(default_factory=list)  # [(sampler, slot, texture_name)]

    def prop(self, name, a=0.0, b=(0, 0), c=(0, 0, 0), d=(0, 0, 0, 0)):
        self.props[name] = (a, tuple(b), tuple(c), tuple(d))
        return self


@dataclass
class Node:
    name: str
    cls: int = 1
    active: bool = True
    matrix: np.ndarray | None = None          # dummy
    children: list = field(default_factory=list)
    # mesh
    vertices: np.ndarray | None = None        # VERTEX_DTYPE
    indices: np.ndarray | None = None         # uint16
    material: int = 0
    cast_shadows: bool = True
    visible: bool = True
    transparent: bool = False
    layer: int = 0
    lod_in: float = 0.0
    lod_out: float = 0.0
    renderable: bool = True

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass
class Kn5:
    version: int = 5
    textures: list = field(default_factory=list)
    materials: list = field(default_factory=list)
    root: Node = field(default_factory=lambda: Node("root", matrix=np.eye(4, dtype=np.float32)))


# ------------------------------------------------------------------------------------------ reading
class _R:
    def __init__(self, b):
        self.f = io.BytesIO(b)

    def u8(self): return self.f.read(1)[0]
    def i32(self): return struct.unpack("<i", self.f.read(4))[0]
    def u32(self): return struct.unpack("<I", self.f.read(4))[0]
    def f32(self, n=1):
        v = struct.unpack(f"<{n}f", self.f.read(4 * n))
        return v[0] if n == 1 else v
    def s(self): return self.f.read(self.i32()).decode("utf-8", "replace")
    def raw(self, n): return self.f.read(n)


def read(path) -> Kn5:
    r = _R(open(path, "rb").read())
    assert r.raw(6) == b"sc6969", "not a KN5"
    k = Kn5(version=r.i32())
    if k.version > 5:
        r.i32()
    for _ in range(r.i32()):
        act = r.i32(); name = r.s(); size = r.u32()
        k.textures.append(Texture(name, r.raw(size), act))
    for _ in range(r.i32()):
        m = Material(r.s(), r.s(), r.u8(), bool(r.u8()))
        if k.version > 4:
            m.depth_mode = r.i32()
        for _ in range(r.i32()):
            pname = r.s()  # (the key is evaluated after the value in an assignment: read it first)
            m.props[pname] = (r.f32(), r.f32(2), r.f32(3), r.f32(4))
        for _ in range(r.i32()):
            m.textures.append((r.s(), r.i32(), r.s()))
        k.materials.append(m)
    k.root = _read_node(r)
    return k


def material_names(path) -> list[str]:
    """Names of the materials, without loading the textures or the meshes."""
    with open(path, "rb") as f:
        r = _R(b"")
        r.f = f
        assert r.raw(6) == b"sc6969", "not a KN5"
        version = r.i32()
        if version > 5:
            r.i32()
        for _ in range(r.i32()):
            r.i32(); r.s()
            size = r.u32()
            f.seek(size, 1)
        names = []
        for _ in range(r.i32()):
            names.append(r.s())
            r.s(); r.raw(6 if version > 4 else 2)            # shader; blend, alpha test and depth mode
            for _ in range(r.i32()):
                r.s(); r.raw(40)
            for _ in range(r.i32()):
                r.s(); r.i32(); r.s()
        return names


def _read_node(r) -> Node:
    cls = r.i32(); name = r.s(); nch = r.i32(); act = bool(r.u8())
    n = Node(name, cls, act)
    if cls == 1:
        n.matrix = np.array(r.f32(16), np.float32).reshape(4, 4)
    elif cls in (2, 3):
        n.cast_shadows, n.visible, n.transparent = bool(r.u8()), bool(r.u8()), bool(r.u8())
        if cls == 3:
            raise NotImplementedError("skinned meshes not supported")
        nv = r.u32()
        n.vertices = np.frombuffer(r.raw(nv * VERTEX_DTYPE.itemsize), VERTEX_DTYPE).copy()
        ni = r.u32()
        n.indices = np.frombuffer(r.raw(ni * 2), "<u2").copy()
        n.material = r.u32(); n.layer = r.u32()
        n.lod_in, n.lod_out = r.f32(), r.f32()
        r.f32(4)  # bounding sphere
        n.renderable = bool(r.u8())
    for _ in range(nch):
        n.children.append(_read_node(r))
    return n


# ------------------------------------------------------------------------------------------ writing
def _s(b: io.BytesIO, s: str):
    e = s.encode("utf-8")
    b.write(struct.pack("<i", len(e))); b.write(e)


def write(k: Kn5, path):
    b = io.BytesIO()
    b.write(b"sc6969"); b.write(struct.pack("<i", k.version))
    if k.version > 5:
        b.write(struct.pack("<i", 0))
    b.write(struct.pack("<i", len(k.textures)))
    for t in k.textures:
        b.write(struct.pack("<i", t.active)); _s(b, t.name)
        b.write(struct.pack("<I", len(t.data))); b.write(t.data)
    b.write(struct.pack("<i", len(k.materials)))
    for m in k.materials:
        _s(b, m.name); _s(b, m.shader)
        b.write(struct.pack("<BB", m.blend, int(m.alpha_tested)))
        b.write(struct.pack("<i", m.depth_mode))
        b.write(struct.pack("<i", len(m.props)))
        for pn, (a, pb, pc, pd) in m.props.items():
            _s(b, pn); b.write(struct.pack("<10f", a, *pb, *pc, *pd))
        b.write(struct.pack("<i", len(m.textures)))
        for sampler, slot, tex in m.textures:
            _s(b, sampler); b.write(struct.pack("<i", slot)); _s(b, tex)
    _write_node(b, k.root)
    with open(path, "wb") as f:
        f.write(b.getvalue())


def _write_node(b, n: Node):
    b.write(struct.pack("<i", n.cls)); _s(b, n.name)
    b.write(struct.pack("<iB", len(n.children), int(n.active)))
    if n.cls == 1:
        m = np.eye(4, dtype=np.float32) if n.matrix is None else n.matrix
        b.write(np.asarray(m, "<f4").tobytes())
    else:
        v, ix = n.vertices, n.indices
        assert len(v) <= 65535, f"{n.name}: {len(v)} vertices (max 65535)"
        assert ix.max() < len(v)
        b.write(struct.pack("<BBB", int(n.cast_shadows), int(n.visible), int(n.transparent)))
        b.write(struct.pack("<I", len(v))); b.write(np.ascontiguousarray(v, VERTEX_DTYPE).tobytes())
        b.write(struct.pack("<I", len(ix))); b.write(np.asarray(ix, "<u2").tobytes())
        p = v["pos"]
        c = (p.min(0) + p.max(0)) / 2
        rad = float(np.sqrt(((p - c) ** 2).sum(1)).max())
        b.write(struct.pack("<IIff", n.material, n.layer, n.lod_in, n.lod_out))
        b.write(struct.pack("<4f", *c, rad)); b.write(struct.pack("<B", int(n.renderable)))
    for ch in n.children:
        _write_node(b, ch)


# ------------------------------------------------------------------------------------------ utilities
def make_mesh(name, pos, uv, tris, material, normals=None, **kw) -> Node:
    """Creates a mesh with computed normals and tangents. tris: (n,3) with front face by cross(b-a, c-a)."""
    pos = np.asarray(pos, np.float32); uv = np.asarray(uv, np.float32); tris = np.asarray(tris, np.int64)
    # drop degenerate triangles (repeated indices or zero area)
    tris = tris[(tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])]
    a, bb, c = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    area = np.linalg.norm(np.cross(bb - a, c - a), axis=1)
    tris = tris[area > 1e-8]
    a, bb, c = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    fn = np.cross(bb - a, c - a)
    nrm = np.zeros_like(pos)
    for k in range(3):
        np.add.at(nrm, tris[:, k], fn)
    if normals is not None:            # imposed normals (e.g. "spherical" ones on trees)
        nrm = np.asarray(normals, np.float32).copy()
    ln = np.linalg.norm(nrm, axis=1, keepdims=True)
    nrm = np.where(ln > 1e-6, nrm / np.maximum(ln, 1e-12), np.array([0, 1, 0], np.float32))  # never null normals
    # tangent (direction of +u)
    duv1, duv2 = uv[tris[:, 1]] - uv[tris[:, 0]], uv[tris[:, 2]] - uv[tris[:, 0]]
    e1, e2 = bb - a, c - a
    den = duv1[:, 0] * duv2[:, 1] - duv2[:, 0] * duv1[:, 1]
    den = np.where(np.abs(den) < 1e-12, 1e-12, den)
    ft = (e1 * duv2[:, 1:2] - e2 * duv1[:, 1:2]) / den[:, None]
    tan = np.zeros_like(pos)
    for k in range(3):
        np.add.at(tan, tris[:, k], ft)
    tan -= nrm * (tan * nrm).sum(1, keepdims=True)
    lt = np.linalg.norm(tan, axis=1, keepdims=True)
    # fallback tangent: any vector perpendicular to the normal
    alt = np.cross(nrm, np.where(np.abs(nrm[:, 1:2]) < 0.9, [[0, 1, 0]], [[1, 0, 0]]))
    alt /= np.linalg.norm(alt, axis=1, keepdims=True)
    tan = np.where(lt > 1e-6, tan / np.maximum(lt, 1e-12), alt)
    assert np.isfinite(nrm).all() and np.isfinite(tan).all() and np.isfinite(pos).all() and np.isfinite(uv).all(), name
    v = np.zeros(len(pos), VERTEX_DTYPE)
    v["pos"], v["normal"], v["uv"], v["tangent"] = pos, nrm, uv, tan
    return Node(name, cls=2, vertices=v, indices=tris.reshape(-1).astype(np.uint16), material=material,
                matrix=None, **kw)


def dummy(name, position, forward, up=(0, 1, 0)) -> Node:
    """Oriented dummy: rows = X axis (right), Y (up), Z (forward), translation."""
    f = np.asarray(forward, float); f /= np.linalg.norm(f)
    u = np.asarray(up, float)
    r = np.cross(u, f); r /= np.linalg.norm(r)
    u = np.cross(f, r)
    m = np.eye(4, dtype=np.float32)
    m[0, :3], m[1, :3], m[2, :3], m[3, :3] = r, u, f, position
    return Node(name, cls=1, matrix=m)


def summary(k: Kn5) -> str:
    out = [f"KN5 v{k.version}: {len(k.textures)} textures, {len(k.materials)} materials"]
    for m in k.materials[:12]:
        out.append(f"  mat {m.name!r} shader={m.shader} blend={m.blend} props={ {p: v[0] for p, v in m.props.items()} } tex={m.textures}")
    nodes = list(k.root.walk())
    meshes = [n for n in nodes if n.cls == 2]
    out.append(f"  nodes={len(nodes)} meshes={len(meshes)} vertices={sum(len(n.vertices) for n in meshes)}")
    return "\n".join(out)
