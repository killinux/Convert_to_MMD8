# Dump the structure of a PMX file with MMD Tools' own loader (no import into the scene).
#   blender -b --python pmx_dump.py -- <file.pmx> [bones|rigids|all]
import sys
from importlib import import_module

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
PATH = argv[0]
WHAT = argv[1] if len(argv) > 1 else "all"
cls = bpy.types.MMD_TOOLS_OT_convert_to_mmd_model
pmx = import_module(cls.__module__.split(".operators")[0] + ".core.pmx")
m = pmx.load(PATH)
ys = [v.co[1] for v in m.vertices]
print("P file=%s verts=%d faces=%d materials=%d textures=%d bones=%d morphs=%d rigids=%d joints=%d height=%.2f..%.2f" % (
    PATH.split("\\")[-1], len(m.vertices), len(m.faces), len(m.materials), len(m.textures), len(m.bones),
    len(m.morphs), len(m.rigids), len(m.joints), min(ys), max(ys)))
names = [b.name for b in m.bones]
if WHAT in ("bones", "all"):
    std = ("全ての親", "センター", "グルーブ", "腰", "下半身", "上半身", "上半身2", "上半身3", "首", "頭", "両目", "左目",
           "左肩", "左腕", "左腕捩", "左ひじ", "左手捩", "左手首", "左親指０", "左人指１", "左中指１", "左足", "左ひざ",
           "左足首", "左つま先", "左足先EX", "左足ＩＫ", "左つま先ＩＫ", "左足D", "左胸", "乳奶1", "左乳奶1")
    for i, b in enumerate(m.bones):
        if b.name in std or b.isIK:
            tail = b.displayConnection
            if isinstance(tail, int):
                tail = "->" + (names[tail] if 0 <= tail < len(names) else "-")
            else:
                tail = "(%.1f %.1f %.1f)" % tuple(tail)
            print("P bone %3d %-8s parent=%-8s pos=(%6.2f %6.2f %6.2f) tail=%-14s move=%d rot=%d vis=%d ctl=%d layer=%d%s%s" % (
                i, b.name, names[b.parent] if b.parent is not None and b.parent >= 0 else "-",
                b.location[0], b.location[1], b.location[2], tail, b.isMovable, b.isRotatable, b.visible,
                b.isControllable, b.transform_order,
                " grant=%s x%.2f" % (names[b.additionalTransform[0]], b.additionalTransform[1])
                if (b.hasAdditionalRotate or b.hasAdditionalLocation) and b.additionalTransform[0] >= 0 else "",
                " axis=%s" % [round(x, 2) for x in b.axis] if b.axis is not None else ""))
    for b in m.bones:
        if b.isIK:
            print("P IK %-8s target=%s loops=%d unit=%.3f links=%s" % (
                b.name, names[b.target], b.loopCount, b.rotationConstraint,
                [(names[l.target], None if l.maximumAngle is None else
                  [round(x, 3) for x in list(l.minimumAngle) + list(l.maximumAngle)]) for l in b.ik_links]))
    print("P frames:", [(f.name, len(f.data)) for f in m.display])
    print("P all bone names:", " | ".join(names))
if WHAT in ("rigids", "all"):
    for i, r in enumerate(m.rigids):
        print("P rigid %3d %-14s bone=%-10s type=%d mode=%d grp=%2d mask=%04x size=(%.2f %.2f %.2f) pos=(%6.2f %6.2f %6.2f) "
              "rot=(%5.1f %5.1f %5.1f) mass=%.2f damp=%.2f/%.2f fric=%.2f bounce=%.2f" % (
                  i, r.name, names[r.bone] if r.bone is not None and r.bone >= 0 else "-", r.type, r.mode,
                  r.collision_group_number, r.collision_group_mask, r.size[0], r.size[1], r.size[2],
                  r.location[0], r.location[1], r.location[2],
                  *(x * 57.29578 for x in r.rotation), r.mass, r.velocity_attenuation, r.rotation_attenuation,
                  r.friction, r.bounce))
    for i, j in enumerate(m.joints):
        print("P joint %3d %-14s %s -> %s pos=(%6.2f %6.2f %6.2f) rot=(%5.1f %5.1f %5.1f) lin=[%s|%s] ang=[%s|%s] "
              "spring=%s/%s" % (
                  i, j.name, m.rigids[j.src_rigid].name if j.src_rigid is not None and j.src_rigid >= 0 else "-",
                  m.rigids[j.dest_rigid].name if j.dest_rigid is not None and j.dest_rigid >= 0 else "-",
                  j.location[0], j.location[1], j.location[2], *(x * 57.29578 for x in j.rotation),
                  " ".join("%.2f" % x for x in j.minimum_location), " ".join("%.2f" % x for x in j.maximum_location),
                  " ".join("%.0f" % (x * 57.29578) for x in j.minimum_rotation),
                  " ".join("%.0f" % (x * 57.29578) for x in j.maximum_rotation),
                  [round(x, 1) for x in j.spring_constant], [round(x, 1) for x in j.spring_rotation_constant]))
