"""Panel, settings and operators (sidebar tab "MMD8")."""

import traceback

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, PointerProperty,
                       StringProperty)
from bpy.types import Operator, Panel, PropertyGroup

from . import attach, names, physics, skeleton


# ---------------------------------------------------------------- data
class C2M8_Slot(PropertyGroup):
    key: StringProperty()
    mmd: StringProperty()
    group: StringProperty()
    bone: StringProperty(name="骨骼", description="源骨架里对应这根 MMD 骨骼的骨骼（留空 = 没有）")


class C2M8_Settings(PropertyGroup):
    apose: BoolProperty(
        name="T 姿势转 A 姿势", default=True,
        description="手臂接近水平时，把上臂转到 MMD 的 37° 并拉直手肘，再烘焙成新的静置姿势；已是 A 姿势则不动")
    add_twist: BoolProperty(
        name="补 腕捩 / 手捩", default=True,
        description="源骨架没有扭转骨时，在上臂和前臂中间各加一根（不带权重，动作里的捩骨旋转会传给下一节）")
    with_physics: BoolProperty(
        name="同时加物理", default=True,
        description="转换后直接添加身体碰撞体和头发 / 布料 / 胸的刚体、关节")
    convert_materials: BoolProperty(
        name="转成 MMD 材质", default=True,
        description="让 MMD Tools 把材质节点换成它的 MMD 着色器（关掉则保留 XPS 的材质节点）")
    show_body: BoolProperty(default=False)
    show_arm: BoolProperty(default=False)
    show_leg: BoolProperty(default=False)
    show_finger: BoolProperty(default=False)
    chain_name: StringProperty(
        name="骨骼名", default="hair",
        description="新骨骼链的名字前缀。带 hair 的按头发加物理，带 skirt / ribbon / tail 等的按布料")
    chain_preset: EnumProperty(
        name="类型", items=[("hair", "头发", "±10°，与身体碰撞"), ("cloth", "布料", "±20°，与身体碰撞")],
        default="hair")
    auto_weight: BoolProperty(
        name="给选中网格刷自动权重", default=False,
        description="并入前先用 Blender 的自动权重把选中的网格绑到辅助骨架上（Easy Ring Bone 不生成权重时用）")
    export_scale: FloatProperty(name="缩放", default=12.5, min=0.01, description="1 米 = 12.5 MMD 单位")
    report: StringProperty()


def active_armature(context):
    obj = context.active_object
    if obj is None:
        return None
    if obj.type == 'ARMATURE':
        return obj
    if getattr(obj, "mmd_type", "") == 'ROOT':
        return next((c for c in obj.children if c.type == 'ARMATURE'), None)
    return attach.character_of(obj) if obj.type == 'MESH' else None


def fill_slots(arm):
    family, found = names.identify([b.name for b in arm.data.bones])
    arm.c2m8_slots.clear()
    for key, mmd, group in names.all_slots():
        it = arm.c2m8_slots.add()
        it.key, it.mmd, it.group, it.bone = key, mmd, group, found.get(key, "")
    arm.c2m8_family = family
    return family, len(found)


def read_slots(arm):
    return {it.key: it.bone for it in arm.c2m8_slots if it.bone}


# ---------------------------------------------------------------- operators
class C2M8_OT_import_xps(Operator):
    bl_idname = "c2m8.import_xps"
    bl_label = "导入 XPS 模型"
    bl_description = "用 XPS Import/Export 插件导入 .xps / .mesh / .ascii 模型（不要缩放）"

    @classmethod
    def poll(cls, context):
        return getattr(bpy.types, "XPS_TOOLS_OT_import_model", None) is not None

    def execute(self, context):
        bpy.ops.xps_tools.import_model('INVOKE_DEFAULT')
        return {'FINISHED'}


class C2M8_OT_identify(Operator):
    bl_idname = "c2m8.identify"
    bl_label = "自动识别骨骼"
    bl_description = "按骨骼名识别（XPS 标准名 / Daz / Biped / UE / Mixamo），填好下面的对应表；识别错的可以手改"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return active_armature(context) is not None

    def execute(self, context):
        arm = active_armature(context)
        family, n = fill_slots(arm)
        missing = [names.SLOT_NAMES[k] for k in names.REQUIRED if not read_slots(arm).get(k)]
        if missing:
            self.report({'WARNING'}, "识别为 %s，%d 项；缺少必需项: %s" % (family or "?", n, " ".join(missing)))
        else:
            self.report({'INFO'}, "识别为 %s 骨架，对应上 %d / %d 项" % (family, n, len(arm.c2m8_slots)))
        return {'FINISHED'}


class C2M8_OT_convert(Operator):
    bl_idname = "c2m8.convert"
    bl_label = "一键转换 XPS → MMD"
    bl_description = "落地、转 A 姿势、改成 MMD 骨骼名、补控制骨 / IK / 両目，再交给 MMD Tools 转成 MMD 模型"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return active_armature(context) is not None and skeleton.has_mmd_tools()

    def execute(self, context):
        arm = active_armature(context)
        s = context.scene.c2m8
        if not read_slots(arm):
            fill_slots(arm)
        try:
            _root, report = skeleton.convert(context, arm, read_slots(arm), apose=s.apose,
                                             add_twist=s.add_twist, convert_materials=s.convert_materials)
            for it in arm.c2m8_slots:               # the slots now carry the MMD names
                if it.bone:
                    it.bone = it.mmd if it.mmd in arm.data.bones else ""
            if s.with_physics:
                report.append("物理: " + physics.add(context, arm))
        except RuntimeError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        except Exception as e:
            traceback.print_exc()
            self.report({'ERROR'}, "转换出错: %s（详见系统控制台）" % e)
            return {'CANCELLED'}
        s.report = "\n".join(report)
        for line in report:
            print("[MMD8]", line)
        self.report({'INFO'}, "转换完成：%d 根骨骼" % len(arm.data.bones))
        return {'FINISHED'}


class C2M8_OT_physics(Operator):
    bl_idname = "c2m8.physics"
    bl_label = "物理"
    bl_options = {'REGISTER', 'UNDO'}

    MODES = (
        ("ALL", "自动添加", "身体碰撞体 + 头发 / 布料链 + 胸（已有刚体的骨骼跳过）"),
        ("SELECTED", "选中的骨骼链", "给姿态模式里选中的骨骼（连同子骨骼）加链式物理"),
        ("REMOVE", "清除", "删除本插件加的全部刚体和关节"),
    )
    mode: EnumProperty(items=MODES, default="ALL")

    @classmethod
    def description(cls, context, properties):
        return {k: d for k, _n, d in cls.MODES}[properties.mode]

    @classmethod
    def poll(cls, context):
        arm = active_armature(context)
        return arm is not None and skeleton.find_root(arm) is not None

    def execute(self, context):
        arm = active_armature(context)
        s = context.scene.c2m8
        try:
            if self.mode == 'REMOVE':
                msg = "删除了 %d 个刚体 / 关节" % physics.remove(context, arm)
            elif self.mode == 'SELECTED':
                picked = set()
                for pb in (context.selected_pose_bones or ()):
                    picked.add(pb.name)
                    picked.update(c.name for c in pb.bone.children_recursive)
                if not picked:
                    self.report({'ERROR'}, "请先在姿态模式里选中骨骼链的第一根骨骼")
                    return {'CANCELLED'}
                msg = physics.add(context, arm, body=False, hair=False, cloth=False, breast=False,
                                  selected=picked, preset=s.chain_preset)
            else:
                msg = physics.add(context, arm)
        except RuntimeError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class C2M8_OT_export(Operator):
    bl_idname = "c2m8.export_pmx"
    bl_label = "导出 PMX"
    bl_description = "选中模型根对象并打开 MMD Tools 的 PMX 导出窗口"

    @classmethod
    def poll(cls, context):
        arm = active_armature(context)
        return (arm is not None and skeleton.find_root(arm) is not None
                and getattr(bpy.types, "MMD_TOOLS_OT_export_pmx", None) is not None)

    def execute(self, context):
        root = skeleton.find_root(active_armature(context))
        skeleton.set_active(context, root)
        bpy.ops.mmd_tools.export_pmx('INVOKE_DEFAULT', scale=context.scene.c2m8.export_scale,
                                     copy_textures_mode='SKIP_EXISTING', visible_meshes_only=True)
        return {'FINISHED'}


class C2M8_OT_easy_add_bone(Operator):
    bl_idname = "c2m8.easy_add_bone"
    bl_label = "给选中网格加骨骼链"
    bl_description = ("用 Easy Add Bone 给选中的网格（头发束、飘带、尾巴）每一块生成一条骨骼链，"
                      "然后自动并入角色骨架：清掉旧权重、挂到头或身体上")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (getattr(bpy.types, "OBJECT_OT_strand_bones_generate", None) is not None
                and any(o.type == 'MESH' for o in context.selected_objects))

    def execute(self, context):
        meshes = [o for o in context.selected_objects if o.type == 'MESH']
        char = attach.character_of(meshes[0])
        if char is None:
            self.report({'ERROR'}, "选中的网格没有绑定到角色骨架")
            return {'CANCELLED'}
        if context.object is not None and context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        easy = context.scene.strand_bones
        easy.name_prefix = attach.unique_prefix(char, context.scene.c2m8.chain_name or "hair")
        # Easy Add Bone would weight a "small part" to the nearest other chain (the right
        # earring to the left one's bones); here every loose part gets its own chain.
        easy.ignore_small = False
        before = {o.name for o in context.scene.objects if o.type == 'ARMATURE'}
        bpy.ops.object.strand_bones_generate()
        helper = next((o for o in context.scene.objects if o.type == 'ARMATURE' and o.name not in before), None)
        if helper is None:
            self.report({'ERROR'}, "Easy Add Bone 没有生成骨架（网格里没有条状的块？）")
            return {'CANCELLED'}
        try:
            msg = attach.attach(context, char, helper, meshes=meshes)
        except RuntimeError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class C2M8_OT_attach(Operator):
    bl_idname = "c2m8.attach"
    bl_label = "并入选中的辅助骨架"
    bl_description = ("把 Easy Add Bone / Easy Ring Bone 生成的独立骨架并入角色骨架。"
                      "选中辅助骨架（要刷自动权重就再加选网格）；场景里有多个角色时再加选角色骨架")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(o.type == 'ARMATURE' for o in context.selected_objects)

    def execute(self, context):
        sel = list(context.selected_objects)
        arms = [o for o in sel if o.type == 'ARMATURE']
        meshes = [o for o in sel if o.type == 'MESH']

        def is_char(o):
            return skeleton.find_root(o) is not None or any(it.bone for it in o.c2m8_slots)

        chars = [o for o in arms if is_char(o)]
        if not chars:
            chars = [c for c in (attach.character_of(m) for m in meshes) if c is not None and c not in arms]
        if not chars:
            chars = [o for o in context.scene.objects if o.type == 'ARMATURE' and o not in arms and is_char(o)]
        if len(set(chars)) != 1:
            self.report({'ERROR'}, "找不到唯一的角色骨架：请把角色骨架也一起选中")
            return {'CANCELLED'}
        char = chars[0]
        helpers = [o for o in arms if o != char]
        if not helpers:
            self.report({'ERROR'}, "请选中要并入的辅助骨架")
            return {'CANCELLED'}
        msgs = []
        try:
            for h in helpers:
                msgs.append(attach.attach(context, char, h, meshes=meshes,
                                          auto_weight=context.scene.c2m8.auto_weight))
        except RuntimeError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        self.report({'INFO'}, "；".join(msgs))
        return {'FINISHED'}


# ---------------------------------------------------------------- panel
def _draw_slots(box, s, arm):
    items = list(arm.c2m8_slots)
    for group, label in names.GROUPS:
        rows = [it for it in items if it.group == group]
        prop = "show_" + group
        opened = getattr(s, prop)
        head = box.row()
        head.prop(s, prop, text="%s  %d/%d" % (label, sum(1 for it in rows if it.bone), len(rows)),
                  icon='TRIA_DOWN' if opened else 'TRIA_RIGHT', emboss=False)
        if not opened:
            continue
        col = box.column(align=True)
        i = 0
        while i < len(rows):
            it = rows[i]
            pair = it.key.endswith(".L") and i + 1 < len(rows) and rows[i + 1].key == it.key[:-1] + "R"
            split = col.split(factor=0.24, align=True)
            split.label(text=it.mmd[1:] if pair else it.mmd)
            sub = split.row(align=True)
            sub.prop_search(it, "bone", arm.data, "bones", text="")
            if pair:
                sub.prop_search(rows[i + 1], "bone", arm.data, "bones", text="")
            i += 2 if pair else 1


class C2M8_PT_main(Panel):
    bl_label = "Convert to MMD 8"
    bl_idname = "C2M8_PT_main"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "MMD8"

    def draw(self, context):
        layout = self.layout
        s = context.scene.c2m8
        arm = active_armature(context)
        if not skeleton.has_mmd_tools():
            layout.label(text="需要先启用 MMD Tools", icon='ERROR')

        box = layout.box()
        box.label(text="1  导入", icon='IMPORT')
        if getattr(bpy.types, "XPS_TOOLS_OT_import_model", None) is not None:
            box.operator("c2m8.import_xps", icon='FILE_FOLDER')
        else:
            box.label(text="未启用 XPS Import/Export", icon='INFO')

        box = layout.box()
        box.label(text="2  转换", icon='ARMATURE_DATA')
        if arm is None:
            box.label(text="请选中骨架", icon='INFO')
        else:
            row = box.row(align=True)
            row.operator("c2m8.identify", icon='ZOOM_SELECTED')
            if len(arm.c2m8_slots):
                row.label(text="  %s  %d/%d" % (arm.c2m8_family or "?", sum(1 for it in arm.c2m8_slots if it.bone),
                                                len(arm.c2m8_slots)))
                _draw_slots(box, s, arm)
            col = box.column(align=True)
            col.prop(s, "apose")
            col.prop(s, "add_twist")
            col.prop(s, "with_physics")
            row = box.row()
            row.scale_y = 1.5
            row.operator("c2m8.convert", icon='PLAY')
            if s.report:
                col = box.column(align=True)
                for line in s.report.split("\n"):
                    col.label(text=line)

        box = layout.box()
        box.label(text="3  物理", icon='PHYSICS')
        row = box.row(align=True)
        row.operator("c2m8.physics", text="自动添加").mode = 'ALL'
        row.operator("c2m8.physics", text="清除", icon='TRASH').mode = 'REMOVE'
        row = box.row(align=True)
        row.operator("c2m8.physics", text="选中的骨骼链").mode = 'SELECTED'
        row.prop(s, "chain_preset", text="")
        root = skeleton.find_root(arm) if arm is not None else None
        if root is not None:             # the same switches as MMD Tools > Model Setup > Visibility
            row = box.row(align=True)
            row.prop(root.mmd_root, "show_rigid_bodies", toggle=True, text="显示刚体", icon='RIGID_BODY')
            row.prop(root.mmd_root, "show_joints", toggle=True, text="显示关节", icon='RIGID_BODY_CONSTRAINT')

        box = layout.box()
        box.label(text="4  导出", icon='EXPORT')
        row = box.row(align=True)
        row.operator("c2m8.export_pmx", icon='FILE_TICK')
        row.prop(s, "export_scale", text="")

        box = layout.box()
        box.label(text="补骨骼（Easy 系列插件）", icon='BONE_DATA')
        if getattr(bpy.types, "OBJECT_OT_strand_bones_generate", None) is not None:
            row = box.row(align=True)
            row.operator("c2m8.easy_add_bone", icon='STRANDS')
            row.prop(s, "chain_name", text="")
        else:
            box.label(text="未启用 Easy Add Bone", icon='INFO')
        col = box.column(align=True)
        col.operator("c2m8.attach", icon='AUTOMERGE_ON')
        col.prop(s, "auto_weight")
        if getattr(bpy.types, "EASY_MERGE_BONE_OT_merge", None) is not None:
            box.operator("easy_merge_bone.merge", text="合并选中的骨骼（Easy Merge Bone）", icon='AUTOMERGE_OFF')


classes = (C2M8_Slot, C2M8_Settings, C2M8_OT_import_xps, C2M8_OT_identify, C2M8_OT_convert, C2M8_OT_physics,
           C2M8_OT_export, C2M8_OT_easy_add_bone, C2M8_OT_attach, C2M8_PT_main)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.c2m8 = PointerProperty(type=C2M8_Settings)
    bpy.types.Object.c2m8_slots = CollectionProperty(type=C2M8_Slot)
    bpy.types.Object.c2m8_family = StringProperty()


def unregister():
    del bpy.types.Object.c2m8_family
    del bpy.types.Object.c2m8_slots
    del bpy.types.Scene.c2m8
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
