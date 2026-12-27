# Rigid bodies / joints must follow MMD Tools' visibility switches (installed add-on).
#   blender -b --python visibility_test.py -- <model.xps>
import sys

import bpy

XPS = sys.argv[sys.argv.index("--") + 1]
skeleton = sys.modules["bl_ext.user_default.convert_to_mmd8.skeleton"]
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.xps_tools.import_model(filepath=XPS)
arm = max((o for o in bpy.context.scene.objects if o.type == 'ARMATURE'), key=lambda o: len(o.data.bones))
skeleton.set_active(bpy.context, arm)
bpy.ops.c2m8.convert()
root = skeleton.find_root(arm)


def state(label):
    rigid = [o for o in root.children_recursive if getattr(o, "mmd_type", "") == 'RIGID_BODY']
    joint = [o for o in root.children_recursive if getattr(o, "mmd_type", "") == 'JOINT']
    print("W %-34s switches rigid=%-5s joint=%-5s | visible rigid %d/%d, joint %d/%d" % (
        label, root.mmd_root.show_rigid_bodies, root.mmd_root.show_joints,
        sum(1 for o in rigid if not o.hide_get()), len(rigid),
        sum(1 for o in joint if not o.hide_get()), len(joint)))


state("after one-click convert")
root.mmd_root.show_rigid_bodies = True
state("switch 显示刚体 on")
root.mmd_root.show_joints = True
state("switch 显示关节 on")
skeleton.set_active(bpy.context, arm)
bpy.ops.c2m8.physics(mode='REMOVE')
bpy.ops.c2m8.physics(mode='ALL')
state("removed + added again, switches on")
root.mmd_root.show_rigid_bodies = False
root.mmd_root.show_joints = False
state("both switches off")
skeleton.set_active(bpy.context, arm)
bpy.ops.c2m8.physics(mode='REMOVE')
bpy.ops.c2m8.physics(mode='ALL')
state("removed + added again, switches off")
