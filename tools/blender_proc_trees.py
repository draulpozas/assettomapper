"""Blender side of tools/proc_trees.py: assembles the variants of a procedural tree (v<k>.npz: branches and leaf cards)
with their materials (bark, leaves with transparency and some translucency) and saves a .blend with one root per
variant, ready for tools/blender_sprites.py.

  blender -b --factory-startup -P tools/blender_proc_trees.py -- <folder> <output.blend> <name>
"""
import glob
import json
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
    col = tx.outputs["Color"]
    if os.path.exists(os.path.join(folder, "bark_top.png")):          # another bark high up (attribute "top", 0..1)
        t2 = nt.nodes.new("ShaderNodeTexImage"); t2.image = bpy.data.images.load(os.path.join(folder, "bark_top.png"))
        at = nt.nodes.new("ShaderNodeAttribute"); at.attribute_name = "top"
        mx = nt.nodes.new("ShaderNodeMixRGB")
        nt.links.new(at.outputs["Fac"], mx.inputs[0])
        nt.links.new(col, mx.inputs[1]); nt.links.new(t2.outputs["Color"], mx.inputs[2])
        col = mx.outputs[0]
    nt.links.new(col, b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.9
    return m


def mat_leaf(file="leaf.png", nm="leaf"):
    m = bpy.data.materials.new(nm); m.use_nodes = True
    nt = m.node_tree; b = nt.nodes["Principled BSDF"]
    tx = nt.nodes.new("ShaderNodeTexImage"); tx.image = bpy.data.images.load(os.path.join(folder, file))
    col = tx.outputs["Color"]
    if os.path.exists(os.path.join(folder, "forms.json")):            # tint of each card (attribute "shade")
        at = nt.nodes.new("ShaderNodeAttribute"); at.attribute_name = "shade"
        mu = nt.nodes.new("ShaderNodeVectorMath"); mu.operation = "MULTIPLY"
        nt.links.new(col, mu.inputs[0]); nt.links.new(at.outputs["Vector"], mu.inputs[1])
        col = mu.outputs[0]
    nt.links.new(col, b.inputs["Base Color"])
    nt.links.new(tx.outputs["Alpha"], b.inputs["Alpha"])
    b.inputs["Roughness"].default_value = 0.7
    # some light through the leaf (backlit crowns do not come out black)
    tr = nt.nodes.new("ShaderNodeBsdfTranslucent")
    nt.links.new(col, tr.inputs["Color"])
    mix = nt.nodes.new("ShaderNodeMixShader"); mix.inputs[0].default_value = 0.25
    outn = nt.nodes["Material Output"]
    nt.links.new(b.outputs[0], mix.inputs[1]); nt.links.new(tr.outputs[0], mix.inputs[2])
    # transparency also for the translucent part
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
twig = mat_leaf("twig.png", "leaf_twig") if os.path.exists(os.path.join(folder, "twig.png")) else None


def pick(V, F, UV, shade, keep):
    """The triangles F[keep] with their own vertices."""
    i, inv = np.unique(F[keep], return_inverse=True)
    return V[i], inv.reshape(-1, 3).astype(np.int32), UV[i], shade[i]


forms = os.path.join(folder, "forms.json")                            # species with forms (tree_grow.py)
forms = json.load(open(forms)) if os.path.exists(forms) else []
for k, f in enumerate(sorted(glob.glob(os.path.join(folder, "v*.npz")))):
    d = np.load(f)
    root = bpy.data.objects.new(f"{name}_v{k:02d}", None)
    scene.collection.objects.link(root)
    if forms:
        root["foot"] = True                                           # the foot of the trunk is the origin
        root["bare"] = forms[k]["deciduous"]
    parts = [("bark", d["bv"], d["bf"], d["buv"], None, mb)]
    if not forms or not forms[k]["deciduous"]:
        parts.append(("leaves", d["lv"], d["lf"], d["luv"], d["shade"] if "shade" in d else None, ml))
    else:                                                             # what falls, what stays, and twigs (only in "bare")
        stays = d["stays"][d["lf"][:, 0]]
        card = np.arange(len(stays)) // 2
        for part, keep, mt in (("leaves", ~stays, ml), ("evergreen", stays, ml), ("twigs", ~stays & (card % 3 == 0), twig)):
            if keep.any():
                parts.append((part, *pick(d["lv"], d["lf"], d["luv"], d["shade"], keep), mt))
    for part, V, F, UV, shade, mt in parts:
        me = mesh(f"{name}_v{k:02d}_{part}", V, F, UV)
        me.materials.append(mt)
        if part == "bark" and "top" in d:
            me.attributes.new("top", "FLOAT", "POINT").data.foreach_set("value", d["top"])
            me.polygons.foreach_set("use_smooth", np.ones(len(F), bool))
        if shade is not None:
            me.attributes.new("shade", "FLOAT_VECTOR", "POINT").data.foreach_set(
                "vector", (np.ones_like(shade) if part == "twigs" else shade).ravel())
        ob = bpy.data.objects.new(f"{name}_v{k:02d}_{part}", me)
        ob.parent = root
        scene.collection.objects.link(ob)
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=out)
print("BLEND_OK", out)
