"""Lado Blender de tools/proc_trees.py: monta las variantes de un árbol procedural (v<k>.npz: ramas y tarjetas de hojas)
con sus materiales (corteza, hojas con transparencia y algo de translucidez) y guarda un .blend con una raíz por
variante, listo para tools/blender_sprites.py.

  blender -b --factory-startup -P tools/blender_proc_trees.py -- <carpeta> <salida.blend> <nombre>
"""
import glob
import os
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
folder, out, name = argv[0], argv[1], argv[2]
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def mesh(nm, V, F, UV):
    me = bpy.data.meshes.new(nm)
    me.vertices.add(len(V)); me.vertices.foreach_set("co", V.ravel())
    me.loops.add(F.size); me.loops.foreach_set("vertex_index", F.ravel())
    me.polygons.add(len(F)); me.polygons.foreach_set("loop_start", np.arange(0, F.size, 3))
    me.polygons.foreach_set("loop_total", np.full(len(F), 3))
    me.update(calc_edges=True)
    uv = me.uv_layers.new(name="UVMap")
    uv.data.foreach_set("uv", UV[F.ravel()].ravel())
    return me


def mat_bark():
    m = bpy.data.materials.new("bark"); m.use_nodes = True
    nt = m.node_tree; b = nt.nodes["Principled BSDF"]
    tx = nt.nodes.new("ShaderNodeTexImage"); tx.image = bpy.data.images.load(os.path.join(folder, "bark.png"))
    nt.links.new(tx.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.9
    return m


def mat_leaf():
    m = bpy.data.materials.new("leaf"); m.use_nodes = True
    nt = m.node_tree; b = nt.nodes["Principled BSDF"]
    tx = nt.nodes.new("ShaderNodeTexImage"); tx.image = bpy.data.images.load(os.path.join(folder, "leaf.png"))
    nt.links.new(tx.outputs["Color"], b.inputs["Base Color"])
    nt.links.new(tx.outputs["Alpha"], b.inputs["Alpha"])
    b.inputs["Roughness"].default_value = 0.7
    # algo de luz a través de la hoja (las copas a contraluz no salen negras)
    tr = nt.nodes.new("ShaderNodeBsdfTranslucent")
    nt.links.new(tx.outputs["Color"], tr.inputs["Color"])
    mix = nt.nodes.new("ShaderNodeMixShader"); mix.inputs[0].default_value = 0.25
    outn = nt.nodes["Material Output"]
    nt.links.new(b.outputs[0], mix.inputs[1]); nt.links.new(tr.outputs[0], mix.inputs[2])
    # la transparencia también para la parte translúcida
    tp = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix2 = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(tx.outputs["Alpha"], mix2.inputs[0])
    nt.links.new(tp.outputs[0], mix2.inputs[1]); nt.links.new(mix.outputs[0], mix2.inputs[2])
    nt.links.new(mix2.outputs[0], outn.inputs["Surface"])
    try:
        m.blend_method = "HASHED"
    except Exception:
        pass
    return m


mb, ml = mat_bark(), mat_leaf()
for k, f in enumerate(sorted(glob.glob(os.path.join(folder, "v*.npz")))):
    d = np.load(f)
    root = bpy.data.objects.new(f"{name}_v{k}", None)
    scene.collection.objects.link(root)
    for part, (V, F, UV, mt) in (("bark", (d["bv"], d["bf"], d["buv"], mb)), ("leaves", (d["lv"], d["lf"], d["luv"], ml))):
        me = mesh(f"{name}_v{k}_{part}", V, F, UV)
        me.materials.append(mt)
        ob = bpy.data.objects.new(f"{name}_v{k}_{part}", me)
        ob.parent = root
        scene.collection.objects.link(ob)
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=out)
print("BLEND_OK", out)
