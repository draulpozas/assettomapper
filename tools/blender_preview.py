"""Blender side of tools/kn5_preview.py: builds the exported scene (one mesh per material with its normals) and
renders each camera with EEVEE.

  blender -b --factory-startup -P tools/blender_preview.py -- <scene.json> <scene.npz>
"""
import json
import math
import sys

import bpy
import numpy as np
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
man = json.load(open(argv[0], encoding="utf-8"))
arr = np.load(argv[1])

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in {e.identifier for e in
                                                                       bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items} else "BLENDER_EEVEE"
scene.render.resolution_x, scene.render.resolution_y = 1600, 900
scene.render.image_settings.file_format = "PNG"
scene.view_settings.view_transform = "AgX" if "AgX" in [i.identifier for i in scene.view_settings.bl_rna.properties["view_transform"].enum_items] else "Filmic"
try:
    scene.eevee.taa_render_samples = 16
    scene.eevee.use_shadows = True
    scene.eevee.shadow_resolution_scale = 1.0
except Exception:
    pass

# sky and sun (afternoon, from the south-west, like AC's default mid-afternoon sun)
world = bpy.data.worlds.new("w"); scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes["Background"]
sky = world.node_tree.nodes.new("ShaderNodeTexSky")
try:
    sky.sky_type = "NISHITA"; sky.sun_elevation = math.radians(38); sky.sun_rotation = math.radians(215)
    sky.sun_disc = False
except Exception:
    pass
world.node_tree.links.new(sky.outputs[0], bg.inputs[0])
bg.inputs[1].default_value = 0.35
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
sun.data.energy = 4.0
sun.data.angle = math.radians(1.0)
sun.rotation_euler = (math.radians(52), 0, math.radians(215 - 180))
scene.collection.objects.link(sun)


def material(i, d):
    m = bpy.data.materials.new(f"m{i}_{d['name']}")
    m.use_nodes = True
    nt = m.node_tree
    m.use_backface_culling = True               # like AC: back faces are not drawn
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.85
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.15
    if d["tex"]:
        im = bpy.data.images.load(d["tex"])
        tx = nt.nodes.new("ShaderNodeTexImage"); tx.image = im
        tx.interpolation = "Linear"
        if d.get("uvmult", 1.0) != 1.0:
            uvn = nt.nodes.new("ShaderNodeUVMap"); mp = nt.nodes.new("ShaderNodeMapping")
            mp.inputs["Scale"].default_value = (d["uvmult"], d["uvmult"], 1)
            nt.links.new(uvn.outputs[0], mp.inputs[0]); nt.links.new(mp.outputs[0], tx.inputs[0])
        nt.links.new(tx.outputs["Color"], bsdf.inputs["Base Color"])
        if d["alpha"]:
            nt.links.new(tx.outputs["Alpha"], bsdf.inputs["Alpha"])
            try:
                m.blend_method = "CLIP"; m.alpha_threshold = 0.5
            except Exception:
                pass
            try:
                m.surface_render_method = "BLENDED" if d.get("blend") else "DITHERED"
            except Exception:
                pass
    else:
        bsdf.inputs["Base Color"].default_value = (0.5, 0.5, 0.5, 1)
    if d.get("emissive", 0) > 0.5:
        bsdf.inputs["Emission Strength"].default_value = 0.0
    if d["shader"] == "ksTree":                 # crowns: some translucency and no shine
        bsdf.inputs["Roughness"].default_value = 1.0
    return m


objs = []
for i, d in man["materials"].items():
    p, n, u, t = arr[f"p{i}"], arr[f"n{i}"], arr[f"u{i}"], arr[f"t{i}"]
    me = bpy.data.meshes.new(f"me{i}")
    me.vertices.add(len(p)); me.vertices.foreach_set("co", p.ravel())
    me.loops.add(t.size); me.loops.foreach_set("vertex_index", t.ravel())
    me.polygons.add(len(t)); me.polygons.foreach_set("loop_start", np.arange(0, t.size, 3))
    me.polygons.foreach_set("loop_total", np.full(len(t), 3))
    me.update(calc_edges=True)
    uvl = me.uv_layers.new(name="UVMap")
    uvv = u[t.ravel()].copy(); uvv[:, 1] = 1.0 - uvv[:, 1]           # DirectX -> OpenGL
    uvl.data.foreach_set("uv", uvv.ravel())
    me.polygons.foreach_set("use_smooth", np.ones(len(t), bool))
    try:
        me.normals_split_custom_set_from_vertices(n.astype(np.float64))
    except Exception as e:
        print("normals", e)
    # faces in AC order (visible face = cross(b - a, c - a)); the change to Blender (x, -z, y) is a rotation, not a
    # mirror: the winding is kept (they used to be flipped and the terrain, seen from below, did not show)
    me.materials.append(material(i, d))
    ob = bpy.data.objects.new(f"ob{i}", me)
    if d.get("blend"):                          # overlapping decals: they would cast shadows on each other
        ob.visible_shadow = False
    scene.collection.objects.link(ob)
    objs.append(ob)

dg = bpy.context.evaluated_depsgraph_get()


trees_ob = {ob.name for ob, (i, d) in zip(objs, man["materials"].items()) if d["shader"] == "ksTree"}


def ground(x, y):
    """Ground height (not counting the tree crowns)."""
    z = 5000.0
    for _ in range(50):
        hit, loc, _n, _i, ob, _m = scene.ray_cast(dg, Vector((x, y, z)), Vector((0, 0, -1)))
        if not hit:
            return 0.0
        if ob.name not in trees_ob:
            return loc.z
        z = loc.z - 0.01
    return 0.0


cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
cam.data.clip_start = 0.3; cam.data.clip_end = 6000
scene.collection.objects.link(cam); scene.camera = cam
for k, c in man["cams"].items():
    px, py = c["pos"]; lx, ly = c["look"]
    p = Vector((px, py, c["z"] if c.get("z") is not None else ground(px, py) + c["h"]))
    q = Vector((lx, ly, c["lz"] if c.get("lz") is not None else ground(lx, ly) + c["lh"]))
    cam.location = p
    cam.rotation_euler = (q - p).to_track_quat("-Z", "Y").to_euler()
    cam.data.angle = math.radians(c["fov"])
    scene.render.filepath = f"{man['out']}/{k}{'_' + man['tag'] if man['tag'] else ''}.png"
    bpy.ops.render.render(write_still=True)
    print("PREVIEW", scene.render.filepath)
