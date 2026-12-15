"""Renders tree sprites (2 side views and one top view, transparent background) from CC0 glTF models (or .blend).
Each root object of the file is treated as a different variant (Poly Haven groups several per file).

Usage (Blender headless, ABSOLUTE paths):
  blender -b --factory-startup -P tools/blender_sprites.py -- <model.gltf|.blend> <output_prefix> [resolution] [--top-only]
Output: <prefix>_<variant>_0.png, <prefix>_<variant>_90.png, <prefix>_<variant>_top.png (top view, north up,
framing = width from the json) and <prefix>.json (height/width in m). --top-only: only the top views (models already
rendered from the side: their side views do not change).
--leaf-mask: instead of the sprites, their leaf masks with the same camera (<prefix>_<variant>_<view>_leaf.png:
white = leaf, black = trunk and branches): trees.py tints only the crown (autumn tints without an orange trunk).
--quick: only view 0, with few samples (to look at a model while it is being made).
A root object with the property "foot" (tools/blender_proc_trees.py) stands on the origin: its views are centred on the
foot of the trunk instead of the crown. With "bare", also the same views without leaves (<prefix>_<variant>_<view>_bare).
"""
import json
import math
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
top_only = "--top-only" in argv
leaf_mask = "--leaf-mask" in argv
quick = "--quick" in argv
argv = [a for a in argv if a not in ("--top-only", "--leaf-mask", "--quick")]
src, prefix = argv[0], argv[1]
res = int(argv[2]) if len(argv) > 2 else 1024

if src.lower().endswith(".blend"):
    bpy.ops.wm.open_mainfile(filepath=src)
    for o in list(bpy.context.scene.objects):          # only the tree meshes (no cameras or lights from the file)
        if o.type in ("CAMERA", "LIGHT"):
            bpy.data.objects.remove(o)
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=src)


def root_of(o):
    while o.parent is not None:
        o = o.parent
    return o


def bbox(objs):
    mn = Vector((1e9, 1e9, 1e9)); mx = Vector((-1e9, -1e9, -1e9))
    for o in objs:
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            mn = Vector(map(min, mn, w)); mx = Vector(map(max, mx, w))
    return mn, mx


groups = {}
for o in bpy.context.scene.objects:
    if o.type == "MESH":
        groups.setdefault(root_of(o).name, []).append(o)
variants = []
for name, objs in groups.items():
    mn, mx = bbox(objs)
    if (mx - mn).z > 0.3:
        variants.append((name, objs, mn, mx))
variants.sort(key=lambda v: v[0])
print("VARIANTS", [v[0] for v in variants])

scene = bpy.context.scene
scene.render.engine = "CYCLES"


def use_gpu():
    """Cycles on the GPU if there is one (OptiX / CUDA / HIP): on the CPU a model of millions of polygons takes ~25 min."""
    try:
        pr = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
            try:
                pr.compute_device_type = kind
            except TypeError:
                continue
            pr.get_devices()
            devs = [d for d in pr.devices if d.type == kind]
            if devs:
                for d in pr.devices:
                    d.use = d.type == kind
                scene.cycles.device = "GPU"
                print("GPU", kind, [d.name for d in devs])
                return
    except Exception as e:
        print("no GPU:", e)


def is_leaf(m):
    """Leaf: material with a leaf name or with the alpha of a texture connected (leaf cards); bark: the rest (the
    glTF importer also sets HASHED on trunks and branches: the blend mode is no use)."""
    if any(k in m.name.lower() for k in ("leaf", "leaves", "foliage", "needle", "hoja")):
        return True
    if m.use_nodes:
        for nd in m.node_tree.nodes:
            if nd.type == "BSDF_PRINCIPLED" and nd.inputs["Alpha"].is_linked:
                return True
    return False


def to_mask(m):
    """White emission (leaf, with its alpha) or black (bark)."""
    leaf = is_leaf(m)
    nt = m.node_tree if m.use_nodes else None
    alpha = None
    if nt is not None:
        for nd in nt.nodes:
            if nd.type == "BSDF_PRINCIPLED" and nd.inputs["Alpha"].is_linked:
                alpha = nd.inputs["Alpha"].links[0].from_socket
    if nt is None:
        m.use_nodes = True; nt = m.node_tree
    out = next((nd for nd in nt.nodes if nd.type == "OUTPUT_MATERIAL"), None) or nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (1, 1, 1, 1) if leaf else (0, 0, 0, 1)
    em.inputs["Strength"].default_value = 1.0
    shader = em.outputs[0]
    if alpha is not None:
        tr = nt.nodes.new("ShaderNodeBsdfTransparent"); mx = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(alpha, mx.inputs[0]); nt.links.new(tr.outputs[0], mx.inputs[1]); nt.links.new(em.outputs[0], mx.inputs[2])
        shader = mx.outputs[0]
    nt.links.new(shader, out.inputs["Surface"])
    return leaf


if leaf_mask:
    kinds = {m.name: to_mask(m) for m in bpy.data.materials}
    print("MATERIALS", kinds)

use_gpu()
scene.cycles.samples = 10 if quick else 48 if not leaf_mask else 4
scene.cycles.use_denoising = not leaf_mask
scene.cycles.max_bounces = 4
scene.cycles.transparent_max_bounces = 64       # overlapping leaf cards (procedural trees)
scene.render.film_transparent = True
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.view_settings.view_transform = "Standard"

world = bpy.data.worlds.new("w"); scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.55, 0.6, 0.7, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = 0.8
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
sun.data.energy = 3.0
scene.collection.objects.link(sun)

cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
cam.data.type = "ORTHO"
scene.collection.objects.link(cam)
scene.camera = cam

def png_size(path):
    """(width, height) of an already rendered PNG, or None: the masks come out at the exact size of their sprite."""
    import os
    import struct
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


def set_res(default_xy, path):
    xy = png_size(path) if leaf_mask else None
    scene.render.resolution_x, scene.render.resolution_y = xy or default_xy


info = []
for vi, (name, objs, mn, mx) in enumerate(variants):
    for _, others, _, _ in variants:
        for o in others:
            o.hide_render = o not in objs or o.name.endswith("_twigs")       # twigs: only in the bare views
    root = root_of(objs[0])
    foot = bool(root.get("foot"))
    if foot:
        rx, ry = max(-mn.x, mx.x), max(-mn.y, mx.y)
        mn, mx = Vector((-rx, -ry, 0.0)), Vector((rx, ry, mx.z))
    size = mx - mn
    height = size.z
    width = max(size.x, size.y)
    cx, cy = (mn.x + mx.x) / 2, (mn.y + mx.y) / 2
    scene.render.resolution_y = res
    scene.render.resolution_x = max(64, int(round(res * min(width / height, 2.0) / 8)) * 8)
    side_res = [scene.render.resolution_x, scene.render.resolution_y]
    # framing: full height; width from the aspect ratio of the image
    cam.data.ortho_scale = max(height, width) * 1.02
    for ang in (() if top_only else (0,) if quick else (0, 90)):
        a = math.radians(ang)
        cam.location = (cx + 200 * math.sin(a), cy - 200 * math.cos(a), mn.z + height / 2)
        cam.rotation_euler = (math.radians(90), 0, a)
        sun.rotation_euler = (math.radians(50), 0, a + math.radians(25))
        set_res(side_res, f"{prefix}_{vi}_{ang}.png")
        scene.render.filepath = f"{prefix}_{vi}_{ang}{'_leaf' if leaf_mask else ''}.png"
        bpy.ops.render.render(write_still=True)
    info.append({"name": name, "height": height, "width": width, "res": side_res})
    if quick and not root.get("bare"):
        continue
    if not quick:
        # top view: camera looking down, image x = +x of the model (what view 0 sees across, facing it),
        # image up = +y; square framing of the model width
        cam.data.ortho_scale = width * 1.02
        set_res((max(64, res // 2),) * 2, f"{prefix}_{vi}_top.png")
        cam.location = (cx, cy, mx.z + 200)
        cam.rotation_euler = (0, 0, 0)
        sun.rotation_euler = (math.radians(35), 0, math.radians(25))
        scene.render.filepath = f"{prefix}_{vi}_top{'_leaf' if leaf_mask else ''}.png"
        bpy.ops.render.render(write_still=True)
    if root.get("bare") and not leaf_mask and not top_only:
        for o in objs:
            o.hide_render = o.name.endswith("_leaves")
        for ang in (0,) if quick else (0, 90, "top"):
            if ang == "top":
                cam.data.ortho_scale = width * 1.02
                cam.location = (cx, cy, mx.z + 200); cam.rotation_euler = (0, 0, 0)
                sun.rotation_euler = (math.radians(35), 0, math.radians(25))
                scene.render.resolution_x = scene.render.resolution_y = max(64, res // 2)
            else:
                a = math.radians(ang)
                cam.data.ortho_scale = max(height, width) * 1.02
                cam.location = (cx + 200 * math.sin(a), cy - 200 * math.cos(a), mn.z + height / 2)
                cam.rotation_euler = (math.radians(90), 0, a)
                sun.rotation_euler = (math.radians(50), 0, a + math.radians(25))
                scene.render.resolution_x, scene.render.resolution_y = side_res
            scene.render.filepath = f"{prefix}_{vi}_{ang}_bare.png"
            bpy.ops.render.render(write_still=True)

if not top_only and not leaf_mask:
    json.dump(info, open(prefix + ".json", "w"), indent=1)
print("SPRITE_OK", prefix, len(info))
