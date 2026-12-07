"""Renderiza sprites de árbol (2 vistas laterales y una cenital, fondo transparente) desde modelos glTF CC0 (o .blend).
Cada objeto raíz del archivo se trata como una variante distinta (Poly Haven agrupa varias por archivo).

Uso (Blender en modo headless, rutas ABSOLUTAS):
  blender -b --factory-startup -P tools/blender_sprites.py -- <modelo.gltf|.blend> <prefijo_salida> [resolución] [--top-only]
Salida: <prefijo>_<variante>_0.png, <prefijo>_<variante>_90.png, <prefijo>_<variante>_top.png (cenital, norte arriba,
encuadre = anchura del json) y <prefijo>.json (altura/anchura en m). --top-only: solo las cenitales (modelos ya
renderizados de lado: no cambia sus vistas laterales).
--leaf-mask: en vez de los sprites, sus máscaras de hojas con la misma cámara (<prefijo>_<variante>_<vista>_leaf.png:
blanco = hoja, negro = tronco y ramas): trees.py tiñe solo la copa (tintes de otoño sin tronco naranja).
"""
import json
import math
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
top_only = "--top-only" in argv
leaf_mask = "--leaf-mask" in argv
argv = [a for a in argv if a not in ("--top-only", "--leaf-mask")]
src, prefix = argv[0], argv[1]
res = int(argv[2]) if len(argv) > 2 else 1024

if src.lower().endswith(".blend"):
    bpy.ops.wm.open_mainfile(filepath=src)
    for o in list(bpy.context.scene.objects):          # solo las mallas del árbol (fuera cámaras y luces del archivo)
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
    """Cycles en la GPU si la hay (OptiX / CUDA / HIP): con la CPU un modelo de millones de polígonos tarda ~25 min."""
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
        print("sin GPU:", e)


def is_leaf(m):
    """Hoja: material con nombre de hoja o con el alfa de una textura conectado (tarjetas de hojas); corteza: lo demás
    (el importador de glTF pone HASHED también a troncos y ramas: el modo de mezcla no sirve)."""
    if any(k in m.name.lower() for k in ("leaf", "leaves", "foliage", "needle", "hoja")):
        return True
    if m.use_nodes:
        for nd in m.node_tree.nodes:
            if nd.type == "BSDF_PRINCIPLED" and nd.inputs["Alpha"].is_linked:
                return True
    return False


def to_mask(m):
    """Emisión blanca (hoja, con su alfa) o negra (corteza)."""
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
    print("MATERIALES", kinds)

use_gpu()
scene.cycles.samples = 48 if not leaf_mask else 4
scene.cycles.use_denoising = not leaf_mask
scene.cycles.max_bounces = 4
scene.cycles.transparent_max_bounces = 64       # tarjetas de hojas superpuestas (árboles procedurales)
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
    """(ancho, alto) de un PNG ya renderizado, o None: las máscaras salen al tamaño exacto de su sprite."""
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
            o.hide_render = o not in objs
    size = mx - mn
    height = size.z
    width = max(size.x, size.y)
    cx, cy = (mn.x + mx.x) / 2, (mn.y + mx.y) / 2
    scene.render.resolution_y = res
    scene.render.resolution_x = max(64, int(round(res * min(width / height, 2.0) / 8)) * 8)
    side_res = [scene.render.resolution_x, scene.render.resolution_y]
    # encuadre: alto completo; ancho según la relación de aspecto de la imagen
    cam.data.ortho_scale = max(height, width) * 1.02
    for ang in (() if top_only else (0, 90)):
        a = math.radians(ang)
        cam.location = (cx + 200 * math.sin(a), cy - 200 * math.cos(a), mn.z + height / 2)
        cam.rotation_euler = (math.radians(90), 0, a)
        sun.rotation_euler = (math.radians(50), 0, a + math.radians(25))
        set_res(side_res, f"{prefix}_{vi}_{ang}.png")
        scene.render.filepath = f"{prefix}_{vi}_{ang}{'_leaf' if leaf_mask else ''}.png"
        bpy.ops.render.render(write_still=True)
    # cenital: cámara mirando hacia abajo, x de la imagen = +x del modelo (lo que la vista 0 ve de frente a lo ancho),
    # arriba de la imagen = +y; encuadre cuadrado de la anchura del modelo
    cam.data.ortho_scale = width * 1.02
    set_res((max(64, res // 2),) * 2, f"{prefix}_{vi}_top.png")
    cam.location = (cx, cy, mx.z + 200)
    cam.rotation_euler = (0, 0, 0)
    sun.rotation_euler = (math.radians(35), 0, math.radians(25))
    scene.render.filepath = f"{prefix}_{vi}_top{'_leaf' if leaf_mask else ''}.png"
    bpy.ops.render.render(write_still=True)
    info.append({"name": name, "height": height, "width": width, "res": side_res})

if not top_only and not leaf_mask:
    json.dump(info, open(prefix + ".json", "w"), indent=1)
print("SPRITE_OK", prefix, len(info))
