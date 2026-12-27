"""Glue for helper armatures (Easy Add Bone / Easy Ring Bone): make their chains part of the character.

Those add-ons build a *separate* armature, re-parent the mesh to it and leave the old
weights in place.  ``attach`` finishes the job: the vertices the new chains drive lose
their other weights, the helper is joined into the character armature, the chain roots
are parented to a body bone and, on an MMD model, the bone properties are refreshed.
"""

import bpy
from mathutils import Vector

from . import physics, skeleton

ANCHORS = ("頭", "首", "上半身2", "上半身", "下半身")


def unique_prefix(arm, base):
    """``base`` or ``base2``, ``base3``... so new chains never collide with existing bones."""
    have = [b.name for b in arm.data.bones]
    prefix, i = base, 1
    while any(n.startswith(prefix + "_") for n in have):
        i += 1
        prefix = "%s%d" % (base, i)
    return prefix


def character_of(obj):
    """The armature a mesh is skinned to (its first Armature modifier)."""
    if obj is None:
        return None
    if obj.type == 'ARMATURE':
        return obj
    for m in getattr(obj, "modifiers", ()):
        if m.type == 'ARMATURE' and m.object is not None:
            return m.object
    return None


def guess_parent(char, helper):
    """The body bone the helper's chains hang from: by name, else the nearest one."""
    bones = char.data.bones
    text = helper.name + " " + " ".join(b.name for b in helper.data.bones[:3])
    if physics.HAIR_RE.search(text) and "頭" in bones:
        return "頭"
    if physics.CLOTH_RE.search(text) and "下半身" in bones:
        return "下半身"
    roots = [b for b in helper.data.bones if b.parent is None]
    if not roots:
        return ""
    centre = sum((helper.matrix_world @ b.head_local for b in roots), Vector()) / len(roots)
    centre = char.matrix_world.inverted() @ centre
    best, best_d = "", 1e9
    for n in ANCHORS:
        b = bones.get(n)
        if b is not None:
            d = (centre - (b.head_local + b.tail_local) * 0.5).length
            if d < best_d:
                best, best_d = n, d
    return best or bones[0].name


def clean_weights(obj, chain_groups):
    """Vertices driven by the chain groups give up their other weights; returns their number."""
    groups = {g.index: g for g in obj.vertex_groups}
    chain = {g.index for g in obj.vertex_groups if g.name in chain_groups}
    if not chain:
        return 0
    drop, scale, n = {}, [], 0
    for v in obj.data.vertices:
        s = sum(g.weight for g in v.groups if g.group in chain)
        if s < 0.01:
            continue
        n += 1
        for g in v.groups:
            if g.group in chain:
                continue
            if s >= 0.99:
                drop.setdefault(g.group, []).append(v.index)
            else:
                scale.append((g.group, v.index, g.weight * (1.0 - s)))
    for gi, verts in drop.items():
        groups[gi].remove(verts)
    for gi, vi, w in scale:
        groups[gi].add([vi], w, 'REPLACE')
    return n


def attach(context, char, helper, parent_bone="", meshes=(), auto_weight=False):
    """Join ``helper`` into ``char``; returns a one-line report."""
    if helper is None or helper.type != 'ARMATURE' or helper == char:
        raise RuntimeError("请选中要并入的辅助骨架（不是角色骨架）")
    scene_meshes = [o for o in context.scene.objects if o.type == 'MESH']
    meshes = [o for o in meshes if o.type == 'MESH']
    if auto_weight and meshes:                  # Easy Ring Bone makes no weights: bone heat on the helper
        skeleton.set_active(context, helper)
        for o in meshes:
            o.select_set(True)
        bpy.ops.object.parent_set(type='ARMATURE_AUTO')
    bound = [o for o in scene_meshes if any(m.type == 'ARMATURE' and m.object == helper for m in o.modifiers)]
    targets = list(dict.fromkeys(bound + meshes))

    for b in list(helper.data.bones):           # a name the character already uses
        if b.name in char.data.bones:
            old, i = b.name, 1
            while "%s.%03d" % (old, i) in char.data.bones or "%s.%03d" % (old, i) in helper.data.bones:
                i += 1
            b.name = "%s.%03d" % (old, i)
            for o in targets:
                vg = o.vertex_groups.get(old)
                if vg is not None and o.vertex_groups.get(b.name) is None:
                    vg.name = b.name
    chain_names = {b.name for b in helper.data.bones}
    roots = [b.name for b in helper.data.bones if b.parent is None]
    parent_bone = parent_bone if parent_bone in char.data.bones else guess_parent(char, helper)

    cleaned = sum(clean_weights(o, chain_names) for o in targets)
    for o in targets:
        for m in [m for m in o.modifiers if m.type == 'ARMATURE' and m.object == helper]:
            o.modifiers.remove(m)
        if not any(m.type == 'ARMATURE' and m.object == char for m in o.modifiers):
            o.modifiers.new("Armature", 'ARMATURE').object = char
        if o.parent != char:
            mw = o.matrix_world.copy()
            o.parent, o.parent_type = char, 'OBJECT'
            o.matrix_world = mw

    skeleton.set_active(context, char)
    helper.select_set(True)
    bpy.ops.object.join()
    bpy.ops.object.mode_set(mode='EDIT')
    eb = char.data.edit_bones
    for n in roots:
        b = eb.get(n)
        if b is not None:
            b.use_connect = False
            b.parent = eb.get(parent_bone)
    bpy.ops.object.mode_set(mode='OBJECT')
    root = skeleton.find_root(char)
    if root is not None and skeleton.has_mmd_tools():
        skeleton.mmd_bone_setup(context, char, root)
    return "并入 %d 根骨骼（%d 条链）→ %s，%d 个顶点改由新骨骼驱动" % (
        len(chain_names), len(roots), parent_bone or "无父骨", cleaned)
