# Play the same VMD on the converted XPS model and on a reference PMX of the same character,
# compare limb directions frame by frame and render both side by side.
#   blender -b --python c2m8_vmd_test.py -- <repo parent> <model.xps> <reference.pmx> <motion.vmd> <out dir>
import math
import os
import sys
import traceback

sys.dont_write_bytecode = True
import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
PARENT, XPS, REF, VMD, OUT = argv[:5]
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, PARENT)
import Convert_to_MMD8  # noqa: E402
from Convert_to_MMD8 import skeleton  # noqa: E402

if getattr(bpy.types, "C2M8_OT_convert", None) is None:
    Convert_to_MMD8.register()
scene = bpy.context.scene
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)

# ---- mine
bpy.ops.xps_tools.import_model(filepath=XPS)
mine = max((o for o in scene.objects if o.type == 'ARMATURE'), key=lambda o: len(o.data.bones))
skeleton.set_active(bpy.context, mine)
scene.c2m8.with_physics = False
print("V convert", sorted(bpy.ops.c2m8.convert()))
mine_root = skeleton.find_root(mine)

# ---- reference
before = set(scene.objects)
bpy.ops.mmd_tools.import_model(filepath=REF, types={'MESH', 'ARMATURE', 'MORPHS'}, scale=0.08, log_level='ERROR')
new = [o for o in scene.objects if o not in before]
ref_root = next(o for o in new if getattr(o, "mmd_type", "") == 'ROOT')
ref = next(o for o in new if o.type == 'ARMATURE')
ref_root.location.x = 1.7


def height(arm):
    zs = []
    for o in scene.objects:
        if o.type == 'MESH' and any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers):
            zs += [(o.matrix_world @ Vector(c)).z for c in o.bound_box]
    return max(zs) - min(zs)


bpy.context.view_layer.update()
print("V heights: mine %.3f m, reference %.3f m" % (height(mine), height(ref)))

for arm in (mine, ref):
    skeleton.set_active(bpy.context, arm)
    try:
        r = bpy.ops.mmd_tools.import_vmd(filepath=VMD, scale=0.08, margin=0, log_level='ERROR')
        act = arm.animation_data.action if arm.animation_data else None
        print("V vmd on %-10s %s action=%s" % (arm.name, sorted(r), act.name if act else None))
    except Exception:
        traceback.print_exc()
print("V frames %d..%d" % (scene.frame_start, scene.frame_end))


def by_jp(arm):
    return {(pb.mmd_bone.name_j or pb.name): pb for pb in arm.pose.bones if not pb.is_mmd_shadow_bone}


SEG = [("上半身", "上半身2"), ("首", "頭"),
       ("左腕", "左ひじ"), ("左ひじ", "左手首"), ("左手首", "左中指１"),
       ("右腕", "右ひじ"), ("右ひじ", "右手首"), ("右手首", "右中指１"),
       ("左足", "左ひざ"), ("左ひざ", "左足首"), ("右足", "右ひざ"), ("右ひざ", "右足首")]
PALM = [("左手首", "左人指１", "左小指１"), ("右手首", "右人指１", "右小指１")]
A, B = by_jp(mine), by_jp(ref)
missing = sorted({n for s in SEG + PALM for n in s if n not in A or n not in B})
print("V bones missing in one of the models:", missing)


def direction(m, a, b):
    return (m[b].head - m[a].head).normalized()


def palm(m, w, i, p):
    return (m[i].head - m[w].head).cross(m[p].head - m[w].head).normalized()


frames = [scene.frame_start + int((scene.frame_end - scene.frame_start) * k / 13.0) for k in range(1, 13)]
worst = {}
total = {}
for f in [0] + frames:
    scene.frame_set(f)
    bpy.context.view_layer.update()
    for s in SEG:
        if any(n in missing for n in s):
            continue
        ang = math.degrees(direction(A, *s).angle(direction(B, *s), 0.0))
        key = "%s→%s" % s
        if f == 0:
            print("V rest  %-14s %5.1f°" % (key, ang))
            continue
        worst[key] = max(worst.get(key, 0.0), ang)
        total[key] = total.get(key, 0.0) + ang
    for s in PALM:
        if any(n in missing for n in s):
            continue
        ang = math.degrees(palm(A, *s).angle(palm(B, *s), 0.0))
        key = s[0] + " 掌面"
        if f == 0:
            print("V rest  %-14s %5.1f°" % (key, ang))
            continue
        worst[key] = max(worst.get(key, 0.0), ang)
        total[key] = total.get(key, 0.0) + ang
for key in worst:
    print("V motion %-14s mean %5.1f°  max %5.1f°  (%d frames)" % (key, total[key] / len(frames), worst[key],
                                                                    len(frames)))

# ---- pictures: both models, textured, front view
scene.render.engine = 'BLENDER_WORKBENCH'
sh = scene.display.shading
sh.light = 'STUDIO'
sh.color_type = 'TEXTURE'
scene.render.resolution_x, scene.render.resolution_y = 1500, 1000
scene.view_settings.view_transform = 'Standard'
world = bpy.data.worlds.new("w")
world.color = (0.2, 0.2, 0.22)
scene.world = world
cam_data = bpy.data.cameras.new("cam")
cam_data.type = 'ORTHO'
cam_data.ortho_scale = 3.9
cam = bpy.data.objects.new("cam", cam_data)
scene.collection.objects.link(cam)
cam.location = (0.85, -8.0, 0.95)
cam.rotation_euler = (math.radians(90), 0.0, 0.0)
scene.camera = cam
for o in scene.objects:                       # rigid bodies / joints / empties stay out of the picture
    if o.type != 'MESH' or getattr(o, "mmd_type", "") in ('RIGID_BODY', 'JOINT'):
        o.hide_render = o.type != 'CAMERA'
for f in [0] + frames[1::3]:
    scene.frame_set(f)
    scene.render.filepath = os.path.join(OUT, "vmd_%04d.png" % f)
    bpy.ops.render.render(write_still=True)
    print("V picture", scene.render.filepath)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "c2m8_vmd.blend"))
