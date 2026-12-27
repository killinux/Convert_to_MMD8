"""Turn a mapped source rig (XPS import) into an MMD skeleton.

Order of work (``convert``):
  1. A-pose: T-posed arms are rotated down to the MMD rest angle and the pose is baked
     into the meshes and the rest pose.
  2. rename the mapped bones to their MMD names;
  3. build the MMD structure in edit mode: 全ての親 / センター / グルーブ / 腰, 上半身 and
     下半身 as siblings, straight leg chains, twist bones, 両目, IK bones;
  4. MMD Tools' own "Convert to a MMD Model" (root object, materials);
  5. MMD bone properties: IK constraints the way MMD Tools' importer writes them, eye
     grants, movable flags, bone order, display frames.
"""

import importlib
import math

import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import names

ARM_DOWN_DEG = 37.0        # rest angle of 腕 below the horizontal, measured on reference PMX models
T_POSE_BELOW = 25.0        # arms flatter than this are treated as a T-pose
IK_LOOP_FACTOR = 5         # Blender needs more IK iterations than MMD
KNEE_LIMIT = ((-math.pi, 0.0, 0.0), (math.radians(-0.5), 0.0, 0.0))   # PMX knee link limit
MOVABLE = ("全ての親", "センター", "グルーブ", "左足ＩＫ", "右足ＩＫ", "左つま先ＩＫ", "右つま先ＩＫ")
HAIR_WORDS = ("hair", "髪", "ponytail", "twintail", "braid", "bangs", "ahoge")


# ---------------------------------------------------------------- small helpers
def mmd(sub=""):
    """A module of the enabled MMD Tools, whatever repository it was installed from."""
    cls = getattr(bpy.types, "MMD_TOOLS_OT_convert_to_mmd_model", None)
    if cls is None:
        raise RuntimeError("MMD Tools 没有启用")
    pkg = cls.__module__.split(".operators")[0]
    return importlib.import_module(pkg + ("." + sub if sub else ""))


def has_mmd_tools():
    return getattr(bpy.types, "MMD_TOOLS_OT_convert_to_mmd_model", None) is not None


def set_active(context, obj, mode='OBJECT'):
    if context.object is not None and context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in context.view_layer.objects:
        o.select_set(False)
    obj.hide_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    if mode != 'OBJECT':
        bpy.ops.object.mode_set(mode=mode)


def skinned_meshes(arm):
    return [o for o in bpy.context.scene.objects if o.type == 'MESH'
            and any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers)]


def find_root(obj):
    while obj is not None:
        if getattr(obj, "mmd_type", "") == 'ROOT':
            return obj
        obj = obj.parent
    return None


def survey(arm, meshes):
    """({vertex group: weighted vertices}, lowest z, highest z) of the skin, in armature space."""
    counts = {}
    zmin, zmax = math.inf, -math.inf
    inv = arm.matrix_world.inverted()
    for o in meshes:
        me = o.data
        n = len(me.vertices)
        if not n:
            continue
        co = np.empty(n * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        m = np.array(inv @ o.matrix_world)
        z = co.reshape(-1, 3) @ m[2, :3] + m[2, 3]
        zmin, zmax = min(zmin, float(z.min())), max(zmax, float(z.max()))
        idx = {g.index: g.name for g in o.vertex_groups}
        for v in me.vertices:
            for g in v.groups:
                if g.weight > 1e-3:
                    nm = idx.get(g.group)
                    counts[nm] = counts.get(nm, 0) + 1
    if zmin > zmax:                      # no mesh: fall back to the bones
        zs = [b.head_local.z for b in arm.data.bones] or [0.0, 1.6]
        zmin, zmax = min(zs), max(zs)
    return counts, zmin, zmax


def hide_optional(arm):
    """XPS marks optional parts "+name" (shown) / "-name" (hidden); hide the hidden ones."""
    n = 0
    for o in skinned_meshes(arm):
        part = o.name.split("_", 1)[1] if o.name.split("_", 1)[0].isdigit() and "_" in o.name else o.name
        if part.startswith("-") and not o.hide_get():
            o.hide_set(True)
            o.hide_render = True
            n += 1
    return n


def hide_bone(arm, name, hide=True):
    pb = arm.pose.bones.get(name)
    if pb is None:
        return
    try:
        pb.hide = hide                   # Blender 5.0+
    except AttributeError:
        arm.data.bones[name].hide = hide


# ---------------------------------------------------------------- 0. transforms and floor
def _floor(arm, slots, meshes):
    """World height of the soles: the lowest skin vertex that follows a foot (or any, without feet)."""
    feet = set()
    for side, _jp in names.SIDES:
        b = arm.data.bones.get(slots.get(f"ankle.{side}", ""))
        if b is not None:
            feet.add(b.name)
            feet.update(c.name for c in b.children_recursive)
    lowest = math.inf
    for o in meshes:
        idx = {g.index for g in o.vertex_groups if g.name in feet}
        if feet and not idx:
            continue
        mw = o.matrix_world
        for v in o.data.vertices:
            if not feet or any(g.group in idx and g.weight > 0.3 for g in v.groups):
                lowest = min(lowest, (mw @ v.co).z)
    return 0.0 if lowest == math.inf else lowest


def settle(context, arm, slots):
    """Bake object transforms (the scaled-armature trap) into the data and stand the model on z = 0.
    Returns how far the model was lifted, in metres."""
    meshes = skinned_meshes(arm)
    floor = _floor(arm, slots, meshes)
    lift = Matrix.Translation((0.0, 0.0, -floor)) if abs(floor) > 0.002 else Matrix.Identity(4)
    ident = Matrix.Identity(4)

    def same(a, b):
        return all(abs(a[i][j] - b[i][j]) < 1e-6 for i in range(4) for j in range(4))

    if same(lift, ident) and same(arm.matrix_world, ident) and all(same(o.matrix_world, ident) for o in meshes):
        return 0.0
    set_active(context, arm)
    arm_m = lift @ arm.matrix_world
    mats = [(o, lift @ o.matrix_world) for o in meshes]
    done = set()
    for o, m in mats:
        if o.data.as_pointer() not in done:
            done.add(o.data.as_pointer())
            o.data.transform(m, shape_keys=True)
            o.data.update()
    arm.data.transform(arm_m)
    if arm.parent is None:
        arm.matrix_basis = ident
    for o, _m in mats:
        o.matrix_parent_inverse = ident
        o.matrix_basis = ident
    context.view_layer.update()
    if arm.parent is not None:
        arm.matrix_world = ident
    for o, _m in mats:
        if o.parent not in (None, arm):
            o.matrix_world = ident
    context.view_layer.update()
    return -floor if abs(floor) > 0.002 else 0.0


# ---------------------------------------------------------------- 1. A-pose
def arm_down_angle(arm, slots, side):
    """Degrees below the horizontal of the upper arm, or None when the arm is not mapped."""
    b = arm.data.bones
    up, fo = b.get(slots.get(f"arm.{side}", "")), b.get(slots.get(f"elbow.{side}", ""))
    if up is None or fo is None:
        return None
    d = fo.head_local - up.head_local
    if d.length < 1e-6:
        return None
    return math.degrees(math.atan2(-d.z, math.hypot(d.x, d.y)))


def _rotate_about_head(arm, name, quat):
    pb = arm.pose.bones[name]
    bpy.context.view_layer.update()
    m = pb.matrix.copy()
    head = m.to_translation()
    pb.matrix = Matrix.Translation(head) @ quat.to_matrix().to_4x4() @ Matrix.Translation(-head) @ m
    bpy.context.view_layer.update()


def _bake_pose(context, arm, meshes):
    """Make the current pose the rest pose, for the meshes and the armature."""
    dg = context.evaluated_depsgraph_get()
    posed, skipped = {}, []
    for o in meshes:
        n = len(o.data.vertices)
        ev = o.evaluated_get(dg).data
        if len(ev.vertices) != n:
            skipped.append(o.name)
            continue
        co = np.empty(n * 3, dtype=np.float32)
        ev.vertices.foreach_get("co", co)
        posed[o.name] = co
    for o in meshes:
        co = posed.get(o.name)
        if co is None:
            continue
        me = o.data
        if me.shape_keys:                # move every key by the same offset the basis moves
            old = np.empty(len(co), dtype=np.float32)
            me.vertices.foreach_get("co", old)
            delta = co - old
            for kb in me.shape_keys.key_blocks:
                k = np.empty(len(co), dtype=np.float32)
                kb.data.foreach_get("co", k)
                kb.data.foreach_set("co", k + delta)
        me.vertices.foreach_set("co", co)
        me.update()
    set_active(context, arm, 'POSE')
    bpy.ops.pose.armature_apply(selected=False)
    bpy.ops.object.mode_set(mode='OBJECT')
    return skipped


def to_apose(context, arm, slots, straighten=True):
    """Rotate T-posed upper arms down to ARM_DOWN_DEG (and straighten the elbows), then bake.
    Returns a short report, or "" when nothing had to change."""
    bones = arm.data.bones
    todo = []
    for side, _jp in names.SIDES:
        up, fo, wr = (slots.get(f"{k}.{side}", "") for k in ("arm", "elbow", "wrist"))
        if not (up in bones and fo in bones and wr in bones):
            continue
        d_up = bones[fo].head_local - bones[up].head_local
        d_fo = bones[wr].head_local - bones[fo].head_local
        if d_up.length < 1e-6 or d_fo.length < 1e-6:
            continue
        down = math.degrees(math.atan2(-d_up.z, math.hypot(d_up.x, d_up.y)))
        target = d_up.normalized()
        if down < T_POSE_BELOW:
            flat = Vector((d_up.x, d_up.y, 0.0))
            if flat.length < 1e-6:
                continue
            flat.normalize()
            a = math.radians(ARM_DOWN_DEG)
            target = Vector((flat.x * math.cos(a), flat.y * math.cos(a), -math.sin(a)))
        todo.append((side, up, fo, d_up, d_fo, target, down))
    if not todo:
        return ""
    set_active(context, arm)
    report = []
    for side, up, fo, d_up, d_fo, target, down in todo:
        q1 = d_up.rotation_difference(target)
        if q1.angle > math.radians(0.5):
            _rotate_about_head(arm, up, q1)
            report.append("%s 上臂 %.0f°→%.0f°" % (side, down, ARM_DOWN_DEG))
        if straighten:
            bent = q1 @ d_fo
            q2 = bent.rotation_difference(target)
            if q2.angle > math.radians(2.0):
                _rotate_about_head(arm, fo, q2)
                report.append("%s 手肘拉直 %.0f°" % (side, math.degrees(q2.angle)))
    if not report:
        return ""
    skipped = _bake_pose(context, arm, skinned_meshes(arm))
    if skipped:
        report.append("未烘焙(带生成型修改器): " + ", ".join(skipped))
    return "; ".join(report)


# ---------------------------------------------------------------- 2. rename
def rename_bones(arm, slots):
    """Rename every mapped bone to its MMD name; returns the new slot table."""
    bones = arm.data.bones
    plan = [(src, names.SLOT_NAMES[key], key) for key, src in slots.items()
            if src in bones and key in names.SLOT_NAMES]
    for src, dst, _key in plan:                      # move a stranger off the target name
        other = bones.get(dst)
        if other is not None and src != dst:
            other.name = dst + ".old"
    meshes = skinned_meshes(arm)
    out = {}
    for src, dst, key in plan:
        if src != dst:
            bones[src].name = dst
            for o in meshes:                         # Blender renames the groups too; make sure
                vg = o.vertex_groups.get(src)
                if vg is not None and o.vertex_groups.get(dst) is None:
                    vg.name = dst
        out[key] = dst
    # a single unmapped bone between two standard ones gets the usual in-between name
    for lo, hi, new in (("上半身", "上半身2", "上半身1"), ("上半身2", "首", "上半身3"), ("首", "頭", "首1")):
        b = bones.get(hi)
        between = []
        p = b.parent if b is not None else None
        while p is not None and p.name != lo:
            between.append(p)
            p = p.parent
        if p is not None and len(between) == 1 and new not in bones:
            old = between[0].name
            between[0].name = new
            for o in meshes:
                vg = o.vertex_groups.get(old)
                if vg is not None and o.vertex_groups.get(new) is None:
                    vg.name = new
    return out


# ---------------------------------------------------------------- 3. structure
def build_structure(context, arm, add_twist=True):
    """Edit-mode work on a rig whose mapped bones already carry their MMD names."""
    counts, zmin, zmax = survey(arm, skinned_meshes(arm))
    unit = max(zmax - zmin, 0.1) / 8.0            # an eighth of the body height
    set_active(context, arm, 'EDIT')
    eb = arm.data.edit_bones
    made = []

    def free(b):
        b.use_connect = False
        for c in b.children:
            c.use_connect = False

    def bone(name, head, tail, parent, deform=False):
        b = eb.get(name)
        if b is None:
            b = eb.new(name)
            made.append(name)
        free(b)
        b.head, b.tail = head, tail
        b.parent = eb.get(parent) if parent else None
        b.use_deform = deform
        return b

    upper = eb.get("上半身")
    if upper is None:
        bpy.ops.object.mode_set(mode='OBJECT')
        raise RuntimeError("没有 上半身：请先在「骨骼对应」里指定")
    waist_at = Vector((0.0, upper.head.y, upper.head.z))

    # control bones, placed like the reference PMX models: センター / グルーブ at 43 % of the
    # height, 腰 a little below and behind the waist
    height = unit * 8.0
    mid = zmin + height * 0.43
    bone("全ての親", Vector((0, 0, 0)), Vector((0, 0, unit)), None, counts.get("全ての親", 0) > 0)
    bone("センター", Vector((0, 0, mid)), Vector((0, 0, mid - unit * 0.4)), "全ての親")
    bone("グルーブ", Vector((0, 0, mid + height * 0.001)), Vector((0, 0, mid + unit * 0.4)), "センター")
    bone("腰", waist_at + Vector((0, height * 0.011, -height * 0.032)), waist_at, "グルーブ",
         counts.get("腰", 0) > 0)

    # 上半身 and 下半身 hang side by side under 腰
    free(upper)
    upper.parent = eb["腰"]
    lower = eb.get("下半身")
    if lower is None:
        lower = bone("下半身", waist_at, waist_at - Vector((0, 0, unit)), "腰")
    else:
        free(lower)
        lower.parent = eb["腰"]
        lower.head, lower.tail = waist_at, waist_at - Vector((0, 0, unit))

    for _side, jp in names.SIDES:
        # legs: 足 > ひざ > 足首 as one straight parent chain (IK walks it), toe target, IK bones
        leg, knee, ankle = (eb.get(jp + n) for n in ("足", "ひざ", "足首"))
        if leg is not None and knee is not None and ankle is not None:
            for b in (leg, knee, ankle):
                free(b)
            # 腰キャンセル takes back 腰's rotation, so a motion that sways 腰 (made on a
            # semi-standard model) does not twist the thighs and knees with the hips
            cancel = bone("腰キャンセル" + jp, leg.head.copy(), leg.head + Vector((0, 0, unit * 0.25)), "下半身")
            leg.parent, knee.parent, ankle.parent = cancel, leg, knee
            leg.tail, knee.tail = knee.head.copy(), ankle.head.copy()
            toe = eb.get(jp + "足先EX")
            if toe is not None:
                toe_at = toe.head.copy()
            elif (ankle.tail - ankle.head).length > unit * 0.1:
                toe_at = ankle.tail.copy()
            else:
                toe_at = Vector((ankle.head.x, ankle.head.y - unit * 0.6, min(ankle.head.z, zmin + unit * 0.1)))
            ankle.tail = toe_at
            leg.align_roll(Vector((0, -1, 0)))
            knee.align_roll(Vector((0, -1, 0)))
            bone(jp + "つま先", toe_at, toe_at + Vector((0, -unit * 0.2, 0)), jp + "足首")
            bone(jp + "足ＩＫ", ankle.head.copy(), ankle.head + Vector((0, unit * 0.5, 0)), "全ての親")
            bone(jp + "つま先ＩＫ", toe_at, toe_at + Vector((0, 0, -unit * 0.4)), jp + "足ＩＫ")

        # arms: 腕 > (腕捩) > ひじ > (手捩) > 手首
        sh, up, fo, wr = (eb.get(jp + n) for n in ("肩", "腕", "ひじ", "手首"))
        if up is not None and fo is not None and wr is not None:
            for b in (up, fo, wr):
                free(b)
            if sh is not None:
                free(sh)
                sh.tail = up.head.copy()
                up.parent = sh
            fo.parent, wr.parent = up, fo
            up.tail, fo.tail = fo.head.copy(), wr.head.copy()
            for twist, a, b in ((jp + "腕捩", up, fo), (jp + "手捩", fo, wr)):
                axis = b.head - a.head
                tw = eb.get(twist)
                if tw is None and not add_twist:
                    continue
                if tw is None:           # no twist bone in the source: an unweighted one mid-way
                    at = a.head.lerp(b.head, 0.5)
                    tw = bone(twist, at, at + axis * 0.25, a.name)
                else:                    # the source's own twist bone keeps its place and weights
                    free(tw)
                    tw.parent = a
                    tw.tail = tw.head + axis.normalized() * max(tw.length, unit * 0.2)
                b.parent = tw

    # 両目 above the head drives both eyes
    le, re_, head = eb.get("左目"), eb.get("右目"), eb.get("頭")
    if le is not None and re_ is not None and head is not None:
        at = Vector((0.0, (le.head.y + re_.head.y) * 0.5, zmax + unit * 0.3))
        bone("両目", at, at + Vector((0, -unit * 0.4, 0)), "頭")

    root = eb["全ての親"]
    for b in eb:
        if b.parent is None and b != root:
            b.use_connect = False
            b.parent = root
    bpy.ops.object.mode_set(mode='OBJECT')
    return made


# ---------------------------------------------------------------- 4. MMD Tools conversion
def to_mmd_model(context, arm, model_name, convert_materials=True):
    """MMD Tools' own conversion (root object, materials); returns the root object."""
    root = find_root(arm)
    if root is None:
        set_active(context, arm)
        bpy.ops.mmd_tools.convert_to_mmd_model(convert_material_nodes=convert_materials)
        root = find_root(arm)
    if root is None:
        raise RuntimeError("MMD Tools 转换失败：没有生成 MMD 模型根对象")
    root.name = model_name
    root.mmd_root.name = model_name
    for o in skinned_meshes(arm):                    # a second Armature modifier = double skinning
        mods = [m for m in o.modifiers if m.type == 'ARMATURE' and m.object == arm]
        for m in mods[1:]:
            o.modifiers.remove(m)
    return root


# ---------------------------------------------------------------- 5. MMD bone properties
def _add_ik(arm, link0, ik_bone, target, chain, loops, unit_angle, limit=None):
    """An IK constraint as MMD Tools' importer writes it, so its exporter reads it back."""
    pbs = arm.pose.bones
    pb, tb = pbs.get(link0), pbs.get(target)
    if pb is None or tb is None or ik_bone not in pbs:
        return False
    for c in [c for c in pb.constraints if c.type == 'IK' or c.name == "mmd_ik_limit_override"]:
        pb.constraints.remove(c)
    for c in [c for c in tb.constraints if c.name == "mmd_ik_target_override"]:
        tb.constraints.remove(c)
    c = tb.constraints.new('DAMPED_TRACK')
    c.name = "mmd_ik_target_override"
    c.mute, c.influence, c.target, c.subtarget = True, 0.0, arm, link0
    pb.mmd_bone.ik_rotation_constraint = unit_angle
    c = pb.constraints.new('IK')
    c.target, c.subtarget, c.chain_count, c.iterations = arm, ik_bone, chain, loops
    if limit is not None:
        convert = mmd("core.pmx.importer").PMXImporter.convertIKLimitAngles
        lo, hi = convert(limit[0], limit[1], pb.bone.matrix_local)
        pb.use_ik_limit_x = pb.use_ik_limit_y = pb.use_ik_limit_z = True
        pb.ik_min_x, pb.ik_min_y, pb.ik_min_z = lo
        pb.ik_max_x, pb.ik_max_y, pb.ik_max_z = hi
        c = pb.constraints.new('LIMIT_ROTATION')
        c.name, c.owner_space = "mmd_ik_limit_override", 'LOCAL'
        c.min_x, c.min_y, c.min_z = lo
        c.max_x, c.max_y, c.max_z = hi
        # Blender clamps ik_min to <= 0 and ik_max to >= 0; where that changed a value the
        # override constraint carries the real one (exactly what MMD Tools' importer does).
        c.use_limit_x = pb.ik_min_x != c.min_x or pb.ik_max_x != c.max_x
        c.use_limit_y = pb.ik_min_y != c.min_y or pb.ik_max_y != c.max_y
        c.use_limit_z = pb.ik_min_z != c.min_z or pb.ik_max_z != c.max_z
    return True


def _bone_order(arm):
    """Parents before children, standard bones first, IK bones after the chains they solve."""
    rank = {n: i for i, n in enumerate(_standard_order())}
    big = len(rank) + 1
    bones = arm.data.bones
    best = {}

    def subtree(b):
        r = rank.get(b.name, big)
        for c in b.children:
            r = min(r, subtree(c))
        best[b.name] = r
        return r

    roots = [b for b in bones if b.parent is None]
    for b in roots:
        subtree(b)
    out = []

    def walk(b):
        out.append(b.name)
        for c in sorted(b.children, key=lambda c: (rank.get(c.name, big) >= big and best[c.name] >= big,
                                                    best[c.name], c.name)):
            walk(c)

    for b in sorted(roots, key=lambda b: (best[b.name], b.name)):
        walk(b)
    return out


def _standard_order():
    out = ["全ての親", "センター", "グルーブ", "腰", "上半身", "上半身1", "上半身2", "上半身3", "首", "首1", "頭",
           "両目", "左目", "右目"]
    arm_part = ["肩", "腕", "腕捩", "ひじ", "手捩", "手首"] + [n for k, n, g in names.SIDE if g == "finger"]
    for _s, jp in names.SIDES:
        out += [jp + n for n in arm_part] + [jp + "胸"]
    out.append("下半身")
    for _s, jp in names.SIDES:
        out += ["腰キャンセル" + jp] + [jp + n for n in ("足", "ひざ", "足首", "足先EX", "つま先")]
    for _s, jp in names.SIDES:
        out += [jp + "足ＩＫ", jp + "つま先ＩＫ"]
    return out


def _display_frames(context, arm, root):
    """Bone collections named like MMD display frames, then let MMD Tools sync the frames."""
    fnbone = mmd("core.bone")
    tag = getattr(fnbone, "BONE_COLLECTION_CUSTOM_PROPERTY_NAME", "mmd_tools")
    special = getattr(fnbone, "BONE_COLLECTION_CUSTOM_PROPERTY_VALUE_SPECIAL", "special collection")
    cols = arm.data.collections
    for c in [c for c in cols if c.get(tag) != special]:     # rebuilt from scratch on every run
        cols.remove(c)
    L, R = "左", "右"
    arm_part = ["肩", "腕", "腕捩", "ひじ", "手捩", "手首"]
    fingers = [n for k, n, g in names.SIDE if g == "finger"]
    frames = [
        ("Root", ["全ての親"]),
        ("センター", ["センター", "グルーブ", "腰"]),
        ("ＩＫ", [s + n for s in (L, R) for n in ("足ＩＫ", "つま先ＩＫ")]),
        ("体(上)", ["上半身", "上半身1", "上半身2", "上半身3", "首", "首1", "頭", "両目", "左目", "右目",
                  "左胸", "右胸"]),
        ("腕", [s + n for s in (L, R) for n in arm_part]),
        ("指", [s + n for s in (L, R) for n in fingers]),
        ("体(下)", ["下半身"]),
        ("足", [s + n for s in (L, R) for n in ("足", "ひざ", "足首", "足先EX")]),
    ]
    bones = arm.data.bones
    placed = {"左つま先", "右つま先", "腰キャンセル左", "腰キャンセル右"}      # hidden helpers: in no frame
    for name, members in frames:
        members = [m for m in members if m in bones]
        if not members:
            continue
        col = cols.new(name)
        col[tag] = getattr(fnbone, "BONE_COLLECTION_CUSTOM_PROPERTY_VALUE_NORMAL", "normal collection")
        for m in members:
            col.assign(bones[m])
        placed.update(members)
    head = bones.get("頭")
    under_head = {b.name for b in head.children_recursive} if head else set()
    hair = [b.name for b in bones if b.name not in placed and b.name in under_head
            and any(w in b.name.lower() for w in HAIR_WORDS)]
    rest = [b.name for b in bones if b.name not in placed and b.name not in hair
            and not arm.pose.bones[b.name].is_mmd_shadow_bone]
    for name, members in (("髪", hair), ("その他", rest)):
        if members:
            col = cols.new(name)
            col[tag] = getattr(fnbone, "BONE_COLLECTION_CUSTOM_PROPERTY_VALUE_NORMAL", "normal collection")
            for m in members:
                col.assign(bones[m])
    set_active(context, arm)
    bpy.ops.mmd_tools.display_item_quick_setup(type='GROUP_LOAD')


def mmd_bone_setup(context, arm, root):
    """IK, grants, movable flags, bone order and display frames on a converted model."""
    pbs = arm.pose.bones
    fnmodel = mmd("core.model").FnModel
    fnbone = mmd("core.bone").FnBone

    # IK, written with a loop factor of 1 and then scaled like the importer does
    root.mmd_root.ik_loop_factor = 1
    n_ik = 0
    for _side, jp in names.SIDES:
        n_ik += _add_ik(arm, jp + "ひざ", jp + "足ＩＫ", jp + "足首", 2, 40, 2.0, KNEE_LIMIT)
        n_ik += _add_ik(arm, jp + "足首", jp + "つま先ＩＫ", jp + "つま先", 1, 3, 4.0)
        hide_bone(arm, jp + "つま先")
        if jp + "つま先" in pbs:
            pbs[jp + "つま先"].mmd_bone.is_tip = True
    fnmodel.change_mmd_ik_loop_factor(root, IK_LOOP_FACTOR)

    for pb in pbs:
        if pb.is_mmd_shadow_bone:
            continue
        pb.mmd_bone.name_j = pb.name
        pb.lock_location = (pb.name not in MOVABLE,) * 3

    for i, name in enumerate(_bone_order(arm)):      # ids before anything refers to a bone by id
        pbs[name].mmd_bone.bone_id = i

    # twist bones turn about the arm only
    for _side, jp in names.SIDES:
        for twist, a, b in ((jp + "腕捩", jp + "腕", jp + "ひじ"), (jp + "手捩", jp + "ひじ", jp + "手首")):
            if twist in pbs and a in pbs and b in pbs:
                axis = (arm.data.bones[b].head_local - arm.data.bones[a].head_local).normalized()
                mb = pbs[twist].mmd_bone
                mb.enabled_fixed_axis = True
                mb.fixed_axis = axis.xzy

    # 腰キャンセル: minus one times 腰's rotation, hidden
    for _side, jp in names.SIDES:
        name = "腰キャンセル" + jp
        if name in pbs and "腰" in pbs:
            mb = pbs[name].mmd_bone
            mb.has_additional_rotation = True
            mb.additional_transform_bone = "腰"
            mb.additional_transform_influence = -1.0
            hide_bone(arm, name)

    # 両目 turns both eyes
    if "両目" in pbs:
        for eye in ("左目", "右目"):
            if eye in pbs:
                mb = pbs[eye].mmd_bone
                mb.has_additional_rotation = True
                mb.additional_transform_bone = "両目"
                mb.additional_transform_influence = 1.0

    _display_frames(context, arm, root)
    fnbone.apply_additional_transformation(arm)
    return n_ik


# ---------------------------------------------------------------- the whole conversion
def convert(context, arm, slots, apose=True, add_twist=True, convert_materials=True):
    """Run steps 1-5; returns (root object, list of report lines)."""
    report = []
    missing = [names.SLOT_NAMES[k] for k in names.REQUIRED if slots.get(k, "") not in arm.data.bones]
    if missing:
        raise RuntimeError("缺少必需的骨骼对应: " + " ".join(missing))
    set_active(context, arm)
    if find_root(arm) is None:
        lifted = settle(context, arm, slots)
        if lifted:
            report.append("落地：模型整体上移 %.1f cm" % (lifted * 100.0))
    model_name = arm.name if arm.name not in ("Armature", "骨架") else (
        bpy.path.display_name_from_filepath(bpy.data.filepath) or "XPS Model")
    if apose:
        msg = to_apose(context, arm, slots)
        report.append("A-pose: " + (msg or "手臂已是 A-pose，未改动"))
    slots = rename_bones(arm, slots)
    report.append("重命名 %d 根骨骼" % len(slots))
    made = build_structure(context, arm, add_twist=add_twist)
    report.append("新建 %d 根骨骼: %s" % (len(made), " ".join(made)))
    root = to_mmd_model(context, arm, model_name, convert_materials)
    n_ik = mmd_bone_setup(context, arm, root)
    report.append("IK %d 组，骨骼 %d 根" % (n_ik, len(arm.data.bones)))
    hidden = hide_optional(arm)
    if hidden:
        report.append("隐藏 %d 个 XPS 可选部件（名字以 - 开头，导出时不带）" % hidden)
    set_active(context, arm)
    return root, report
