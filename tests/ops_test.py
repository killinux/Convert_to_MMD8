# Operator-level test of Convert_to_MMD8 (registered straight from the repo, nothing installed).
#   blender -b --python c2m8_ops_test.py -- <repo parent dir> <model.xps> <out dir>
import os
import sys
import traceback

sys.dont_write_bytecode = True
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
PARENT, XPS, OUT = argv[0], argv[1], argv[2]
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, PARENT)
import Convert_to_MMD8  # noqa: E402
from Convert_to_MMD8 import physics, skeleton  # noqa: E402

if getattr(bpy.types, "C2M8_OT_convert", None) is None:
    Convert_to_MMD8.register()
print("O registered:", [n for n in dir(bpy.types) if n.startswith("C2M8_")])

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.xps_tools.import_model(filepath=XPS)
arm = max((o for o in bpy.context.scene.objects if o.type == 'ARMATURE'), key=lambda o: len(o.data.bones))
skeleton.set_active(bpy.context, arm)


def step(label, fn):
    try:
        r = fn()
        print("O %-22s %s" % (label, r))
        return True
    except Exception:
        traceback.print_exc()
        print("O %-22s FAILED" % label)
        return False


step("identify", lambda: (sorted(bpy.ops.c2m8.identify()), arm.c2m8_family,
                          sum(1 for it in arm.c2m8_slots if it.bone)))
step("convert", lambda: sorted(bpy.ops.c2m8.convert()))
for line in bpy.context.scene.c2m8.report.split("\n"):
    print("O   report:", line)
root = skeleton.find_root(arm)
rigid_n = lambda: sum(1 for o in root.children_recursive if getattr(o, "mmd_type", "") == 'RIGID_BODY')  # noqa: E731
joint_n = lambda: sum(1 for o in root.children_recursive if getattr(o, "mmd_type", "") == 'JOINT')  # noqa: E731
print("O after convert: bones=%d rigid=%d joint=%d" % (len(arm.data.bones), rigid_n(), joint_n()))
step("physics remove", lambda: (sorted(bpy.ops.c2m8.physics(mode='REMOVE')), rigid_n(), joint_n()))
step("physics all", lambda: (sorted(bpy.ops.c2m8.physics(mode='ALL')), rigid_n(), joint_n()))

# Easy Add Bone on a small accessory mesh, attached automatically
if getattr(bpy.types, "OBJECT_OT_strand_bones_generate", None) is not None:
    ear = next(o for o in bpy.context.scene.objects if o.type == 'MESH' and "Earrings" in o.name)
    before = len(arm.data.bones)
    skeleton.set_active(bpy.context, ear)
    bpy.context.scene.c2m8.chain_name = "earring"
    bpy.context.scene.strand_bones.bone_count = 2
    if step("easy add bone", lambda: sorted(bpy.ops.c2m8.easy_add_bone())):
        new = [b.name for b in arm.data.bones if b.name.startswith("earring")]
        idx = {g.index: g.name for g in ear.vertex_groups}
        tot = {}
        for v in ear.data.vertices:
            for g in v.groups:
                if g.weight > 1e-3:
                    tot[idx[g.group]] = tot.get(idx[g.group], 0) + 1
        print("O   bones %d -> %d, new %s, parents %s" % (
            before, len(arm.data.bones), new, sorted({arm.data.bones[n].parent.name for n in new
                                                      if arm.data.bones[n].parent
                                                      and not arm.data.bones[n].parent.name.startswith("earring")})))
        print("O   earrings mesh: parent=%s modifiers=%s weighted groups=%s" % (
            ear.parent.name, [(m.type, m.object.name if m.object else None) for m in ear.modifiers], tot))
        print("O   armatures in scene:", [o.name for o in bpy.context.scene.objects if o.type == 'ARMATURE'])
        skeleton.set_active(bpy.context, arm, 'POSE')
        bpy.ops.pose.select_all(action='DESELECT')
        for n in new:
            b = arm.data.bones[n]
            if b.parent is None or not b.parent.name.startswith("earring"):
                try:
                    arm.pose.bones[n].select = True
                except AttributeError:
                    b.select = True
        step("physics selected", lambda: (sorted(bpy.ops.c2m8.physics(mode='SELECTED')), rigid_n(), joint_n()))
        bpy.ops.object.mode_set(mode='OBJECT')

skeleton.set_active(bpy.context, root)
out = os.path.join(OUT, "c2m8_ops.pmx")
res = bpy.ops.mmd_tools.export_pmx(filepath=out, scale=12.5, copy_textures_mode='NONE', log_level='ERROR')
pmx = skeleton.mmd("core.pmx")
m = pmx.load(out)
bad = [(b.name, m.bones[b.parent].name) for i, b in enumerate(m.bones) if b.parent is not None and b.parent >= i]
print("O export %s: bones=%d rigids=%d joints=%d ik=%d parent-order errors=%s frames=%s" % (
    sorted(res), len(m.bones), len(m.rigids), len(m.joints), sum(1 for b in m.bones if b.isIK), bad[:4],
    [(f.name, len(f.data)) for f in m.display]))
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "c2m8_ops.blend"))
print("O saved")
