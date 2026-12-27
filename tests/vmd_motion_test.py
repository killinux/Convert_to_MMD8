# Motion test with the INSTALLED add-on: convert an XPS model, play a VMD on it and on a reference
# PMX of the same character, compare the poses frame by frame; with "render" also simulate the
# physics (rigs built in the rest pose, a margin before the motion) and render both side by side.
#
#   blender -b --python vmd_motion_test.py -- <model.xps> <reference.pmx> <motion.vmd> <out dir> [render] [fit]
#
# "fit" plays the motion on the converted model as if it had been exported at the reference's
# height (motion translations grow by the height ratio).
import collections
import math
import os
import struct
import sys
import traceback

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
XPS, REF, VMD, OUT = argv[:4]
RENDER = "render" in argv[4:]
MARGIN = 30 if RENDER else 0             # frames for the physics to settle before the motion starts
os.makedirs(OUT, exist_ok=True)
skeleton = sys.modules["bl_ext.user_default.convert_to_mmd8.skeleton"]
scene = bpy.context.scene


def vmd_bones(path):
    """{bone name: key count} of a VMD file."""
    with open(path, "rb") as f:
        data = f.read()
    (n,) = struct.unpack_from("<I", data, 50)
    out = collections.OrderedDict()
    for i in range(n):
        off = 54 + i * 111
        name = data[off:off + 15].split(b"\x00")[0].decode("cp932", errors="replace")
        out[name] = out.get(name, 0) + 1
    return out


for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)

# ---- the converted model
bpy.ops.xps_tools.import_model(filepath=XPS)
mine = max((o for o in scene.objects if o.type == 'ARMATURE'), key=lambda o: len(o.data.bones))
skeleton.set_active(bpy.context, mine)
print("M convert", sorted(bpy.ops.c2m8.convert()))
for line in scene.c2m8.report.split("\n"):
    print("M   ", line)
mine_root = skeleton.find_root(mine)

# ---- the reference
before = set(scene.objects)
bpy.ops.mmd_tools.import_model(filepath=REF, types={'MESH', 'ARMATURE', 'PHYSICS', 'MORPHS'}, scale=0.08,
                               log_level='ERROR')
new = [o for o in scene.objects if o not in before]
ref_root = next(o for o in new if getattr(o, "mmd_type", "") == 'ROOT')
ref = next(o for o in new if o.type == 'ARMATURE')
ref_root.location.x = 1.5
MODELS = (("converted", mine_root, mine), ("reference", ref_root, ref))


def by_jp(arm):
    return {(pb.mmd_bone.name_j or pb.name): pb for pb in arm.pose.bones if not pb.is_mmd_shadow_bone}


def height(arm):
    zs = []
    for o in scene.objects:
        if o.type == 'MESH' and not o.hide_get() and any(m.type == 'ARMATURE' and m.object == arm
                                                         for m in o.modifiers):
            zs += [(o.matrix_world @ Vector(c)).z for c in o.bound_box]
    return max(zs) - min(zs)


A, B = by_jp(mine), by_jp(ref)
keyed = {n: c for n, c in vmd_bones(VMD).items() if c > 1}
print("M vmd: %d keyed bones (more than one key); missing in the converted model: %s; missing in the reference: %s" % (
    len(keyed), [n for n in keyed if n not in A], [n for n in keyed if n not in B]))
bpy.context.view_layer.update()
h_mine, h_ref = height(mine), height(ref)
fit = h_mine / h_ref if "fit" in argv[4:] else 1.0
print("M heights: converted %.3f m, reference %.3f m; motion translation scale on the converted model x%.3f" % (
    h_mine, h_ref, fit))

# ---- physics: built in the rest pose, before the motion comes in
driven = {}
if RENDER:
    for tag, root, arm in MODELS:
        try:
            skeleton.set_active(bpy.context, arm)
            bpy.ops.mmd_tools.build_rig()
            driven[tag] = [pb.name for pb in arm.pose.bones
                           if any(c.name == "mmd_tools_rigid_track" for c in pb.constraints)]
            print("M physics %-10s built in the rest pose: %d bones driven by rigid bodies" % (tag, len(driven[tag])))
        except Exception:
            traceback.print_exc()
            print("M physics %-10s BUILD FAILED" % tag)

for arm, k in ((mine, fit), (ref, 1.0)):
    skeleton.set_active(bpy.context, arm)
    r = bpy.ops.mmd_tools.import_vmd(filepath=VMD, scale=0.08 * k, margin=MARGIN, log_level='ERROR')
    print("M vmd on %-28s %s" % (arm.name, sorted(r)))
first, last = scene.frame_start, scene.frame_end
print("M frames %d..%d (margin %d)" % (first, last, MARGIN))

SEG = [("上半身", "上半身2"), ("上半身2", "首"), ("首", "頭"), ("左足", "右足"),
       ("左肩", "左腕"), ("左腕", "左ひじ"), ("左ひじ", "左手首"), ("左手首", "左中指１"),
       ("右肩", "右腕"), ("右腕", "右ひじ"), ("右ひじ", "右手首"), ("右手首", "右中指１"),
       ("左足", "左ひざ"), ("左ひざ", "左足首"), ("左足首", "左つま先"),
       ("右足", "右ひざ"), ("右ひざ", "右足首"), ("右足首", "右つま先")]
LABEL = {("左足", "右足"): "骨盆横线"}
PALM = [("左手首", "左人指１", "左小指１"), ("右手首", "右人指１", "右小指１")]


def world(arm, pb):
    return arm.matrix_world @ pb.head


def direction(arm, m, a, b):
    return (world(arm, m[b]) - world(arm, m[a])).normalized()


def palm(arm, m, w, i, p):
    return (world(arm, m[i]) - world(arm, m[w])).cross(world(arm, m[p]) - world(arm, m[w])).normalized()


def stretch(arm, names):
    """How far the physics-driven bones sit from where their parent bone would put them (metres)."""
    worst = 0.0
    for n in names:
        pb = arm.pose.bones[n]
        if pb.parent is None:
            continue
        expect = pb.parent.matrix @ pb.parent.bone.matrix_local.inverted() @ pb.bone.head_local
        worst = max(worst, (pb.head - expect).length)
    return worst


if RENDER:
    rbw = scene.rigidbody_world
    if rbw is not None:
        rbw.enabled = True
        rbw.point_cache.frame_start, rbw.point_cache.frame_end = first, last
    scene.render.engine = 'BLENDER_WORKBENCH'
    sh = scene.display.shading
    sh.light, sh.color_type = 'STUDIO', 'TEXTURE'
    scene.render.resolution_x, scene.render.resolution_y = 1280, 720
    scene.render.image_settings.file_format = 'PNG'
    scene.view_settings.view_transform = 'Standard'
    world_ = bpy.data.worlds.new("w")
    world_.color = (0.22, 0.22, 0.24)
    scene.world = world_
    cam_data = bpy.data.cameras.new("cam")
    cam_data.type = 'ORTHO'
    cam_data.ortho_scale = 3.7
    cam = bpy.data.objects.new("cam", cam_data)
    scene.collection.objects.link(cam)
    cam.location = (0.75, -8.0, 0.98)
    cam.rotation_euler = (math.radians(90), 0.0, 0.0)
    scene.camera = cam
    for x, text in ((0.0, "MMD8"), (1.5, "Reference PMX")):
        cu = bpy.data.curves.new(text, 'FONT')
        cu.body, cu.align_x, cu.size = text, 'CENTER', 0.09
        t = bpy.data.objects.new(text, cu)
        scene.collection.objects.link(t)
        t.location = (x, 0.0, 1.95)
        t.rotation_euler = (math.radians(90), 0.0, 0.0)
    frames_dir = os.path.join(OUT, "frames")
    os.makedirs(frames_dir, exist_ok=True)

stats = collections.OrderedDict()
reach = {"converted": 0.0, "reference": 0.0}
pulled = {"converted": 0.0, "reference": 0.0}
measured = 0
for f in range(first, last + 1):
    scene.frame_set(f)                       # every frame in order: the simulation steps with it
    if f <= first + MARGIN - 1:
        continue
    if RENDER:
        scene.render.filepath = os.path.join(frames_dir, "%04d.png" % (f - first - MARGIN + 1))
        bpy.ops.render.render(write_still=True)
        for tag, _root, arm in MODELS:
            pulled[tag] = max(pulled[tag], stretch(arm, driven.get(tag, ())))
    if (f - first) % 3:
        continue
    measured += 1
    for s in SEG:
        if any(n not in A or n not in B for n in s):
            continue
        ang = math.degrees(direction(mine, A, *s).angle(direction(ref, B, *s), 0.0))
        stats.setdefault(LABEL.get(s, "%s→%s" % s), []).append((ang, f))
    for s in PALM:
        if any(n not in A or n not in B for n in s):
            continue
        ang = math.degrees(palm(mine, A, *s).angle(palm(ref, B, *s), 0.0))
        stats.setdefault(s[0] + " 掌面", []).append((ang, f))
    for tag, arm, m in (("converted", mine, A), ("reference", ref, B)):
        for side in ("左", "右"):
            if side + "足首" in m and side + "足ＩＫ" in m:
                d = (world(arm, m[side + "足首"]) - world(arm, m[side + "足ＩＫ"])).length
                reach[tag] = max(reach[tag], d)
for key, vals in stats.items():
    worst = max(vals)
    print("M pose %-14s mean %5.1f°  max %5.1f° (frame %d)" % (key, sum(v for v, _f in vals) / len(vals),
                                                                worst[0], worst[1]))
print("M IK: largest gap between 足首 and 足ＩＫ - converted %.1f cm, reference %.1f cm (%d frames)" % (
    reach["converted"] * 100, reach["reference"] * 100, measured))
if RENDER:
    print("M physics: largest pull of a physics bone away from its joint - converted %.1f cm, reference %.1f cm" % (
        pulled["converted"] * 100, pulled["reference"] * 100))
    print("M rendered %d frames to %s" % (last - first - MARGIN + 1, frames_dir))
print("M done")
