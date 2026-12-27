"""Rigid bodies and joints, created through MMD Tools.

Conventions follow the reference PMX models this was checked against (the "18" series):
  body   static capsules / a head sphere, group 0;
  hair   one dynamic capsule per bone, radius 0.2 x length, mass 1, damping 0.9 / 0.99,
         group 9 (hits the body, not hair / cloth / breast); joints at the bone heads,
         no translation, +-10 degrees on every axis, no springs;
  cloth  the same chain, group 11, +-20 degrees;
  breast one dynamic sphere per side, group 15 (hits nothing), +-10 degrees.
Every object made here carries the custom property ``c2m8`` so it can be removed again.
"""

import math
import re

import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import names
from .skeleton import find_root, mmd, set_active, skinned_meshes, survey

TAG = "c2m8"
HAIR_RE = re.compile(r"hair|髪|ponytail|twintail|pigtail|braid|bangs|fringe|ahoge|アホ毛|もみあげ|おさげ", re.I)
NOT_HAIR_RE = re.compile(r"facial|brow|lash|beard|mustache|眉|睫|まつ|髭|hairpin|hairband|headband", re.I)
CLOTH_RE = re.compile(r"skirt|スカート|coat|cloak|cape|mantle|shawl|veil|scar[ft]|drape|apron|robe|frill|sash"
                      r"|ribbon|sleeve|tassel|dress|cloth|(?<![a-z])tail", re.I)
SOFT = (1, 8, 9, 10, 11, 15)             # groups hair and cloth do not collide with


def _mask(no_collide):
    return [i in no_collide for i in range(16)]


PRESETS = {
    "hair": dict(group=9, mask=_mask(SOFT), mass=1.0, lin=0.9, ang=0.99, friction=0.0, limit=10.0),
    "cloth": dict(group=11, mask=_mask(SOFT), mass=1.0, lin=0.9, ang=0.99, friction=0.0, limit=20.0),
}
# (bone, shape, radius as a fraction of the body height, capsule lies across the body)
BODY = (
    ("頭", "SPHERE", 0.046, False), ("首", "CAPSULE", 0.030, False),
    ("上半身3", "CAPSULE", 0.055, True), ("上半身2", "CAPSULE", 0.062, True), ("上半身1", "CAPSULE", 0.062, True),
    ("上半身", "CAPSULE", 0.062, True), ("下半身", "CAPSULE", 0.066, True),
    ("左肩", "CAPSULE", 0.045, False), ("右肩", "CAPSULE", 0.045, False),
    ("左腕", "CAPSULE", 0.026, False), ("右腕", "CAPSULE", 0.026, False),
    ("左ひじ", "CAPSULE", 0.024, False), ("右ひじ", "CAPSULE", 0.024, False),
    ("左足", "CAPSULE", 0.048, False), ("右足", "CAPSULE", 0.048, False),
    ("左ひざ", "CAPSULE", 0.036, False), ("右ひざ", "CAPSULE", 0.036, False),
)
SHAPE = {"SPHERE": 0, "BOX": 1, "CAPSULE": 2}


def _capsule_euler(vec):
    """MMD Tools' capsule runs along its local Z; rotation mode is YXZ."""
    z = vec.normalized() if vec.length > 1e-6 else Vector((0, 0, 1))
    ref = Vector((1, 0, 0)) if abs(z.x) < 0.9 else Vector((0, 0, 1))
    y = z.cross(ref).normalized()
    x = y.cross(z).normalized()
    return Matrix((x, y, z)).transposed().to_euler('YXZ')


class Builder:
    def __init__(self, context, arm):
        self.context, self.arm = context, arm
        self.root = find_root(arm)
        if self.root is None:
            raise RuntimeError("还不是 MMD 模型：请先执行「一键转换」")
        self.fn = mmd("core.rigid_body").FnRigidBody
        fnmodel = mmd("core.model").FnModel
        self.rigid_parent = fnmodel.ensure_rigid_group_object(context, self.root)
        self.joint_parent = fnmodel.ensure_joint_group_object(context, self.root)
        self.joint_size = fnmodel.get_empty_display_size(self.root)
        self.meshes = skinned_meshes(arm)
        self.counts, zmin, zmax = survey(arm, self.meshes)
        self.height = max(zmax - zmin, 0.1)
        self.bodies = {o.mmd_rigid.bone: o for o in self.rigid_parent.children
                       if getattr(o, "mmd_type", "") == 'RIGID_BODY' and o.mmd_rigid.bone}
        self._points = None

    # ---- geometry
    def points(self, groups):
        """Armature-space positions of the vertices weighted >= 0.5 to any of ``groups``."""
        if self._points is None:
            self._points = {}
            inv = self.arm.matrix_world.inverted()
            for o in self.meshes:
                m = inv @ o.matrix_world
                idx = {g.index: g.name for g in o.vertex_groups}
                for v in o.data.vertices:
                    for g in v.groups:
                        if g.weight >= 0.5:
                            self._points.setdefault(idx.get(g.group), []).append(m @ v.co)
        out = []
        for g in groups:
            out.extend(self._points.get(g, ()))
        return out

    def region(self, name):
        """A body bone plus the helpers that move with it (twist bones, unmapped children)."""
        stop = set(names.SLOT_NAMES.values()) | {"上半身1", "上半身3", "首1", "両目"}
        out = [name]
        todo = list(self.arm.data.bones[name].children)
        while todo:
            b = todo.pop()
            if (b.name in stop and "捩" not in b.name) or HAIR_RE.search(b.name) or CLOTH_RE.search(b.name):
                continue
            out.append(b.name)
            todo.extend(b.children)
        return out

    def segment(self, name, members=None):
        b = self.arm.data.bones[name]
        head = b.head_local.copy()
        nxt = next((c for c in b.children if members and c.name in members), None)
        vec = (nxt.head_local - head) if nxt is not None else (b.tail_local - head)
        if vec.length < 1e-4:
            vec = b.tail_local - head
        return head, vec

    # ---- objects
    def rigid(self, name, bone, shape, location, rotation, size, mode, group, mask, mass, lin, ang, friction, kind):
        obj = self.fn.new_rigid_body_object(self.context, self.rigid_parent)
        self.fn.setup_rigid_body_object(
            obj, SHAPE[shape], location, rotation, Vector(size), mode,
            collision_group_number=group, collision_group_mask=mask, name=name, bone=bone,
            friction=friction, mass=mass, angular_damping=ang, linear_damping=lin, bounce=0.0)
        obj[TAG] = kind
        self.bodies[bone] = obj
        return obj

    def joint(self, name, location, a, b, limit_deg, kind):
        obj = self.fn.new_joint_object(self.context, self.joint_parent, self.joint_size)
        r = math.radians(limit_deg)
        zero = Vector((0, 0, 0))
        self.fn.setup_joint_object(
            obj, location, (0.0, 0.0, 0.0), a, b, zero, zero, Vector((r, r, r)), Vector((-r, -r, -r)),
            zero, zero, name)
        obj[TAG] = kind
        return obj

    def anchor(self, bone_name):
        """The body a chain hangs from: the nearest ancestor that has one, else a new static one."""
        b = self.arm.data.bones[bone_name].parent
        first = b
        while b is not None:
            if b.name in self.bodies:
                return self.bodies[b.name]
            b = b.parent
        if first is None:
            return None
        head, vec = self.segment(first.name)
        return self.rigid(first.name, first.name, "SPHERE", head + vec * 0.5, (0, 0, 0),
                          (self.height * 0.02, 0, 0), 0, 0, _mask((0, 10, 15)), 1.0, 0.5, 0.5, 0.5, "anchor")

    # ---- body
    def body(self):
        made = 0
        bones = self.arm.data.bones
        for name, shape, ratio, across in BODY:
            if name not in bones or name in self.bodies:
                continue
            head, vec = self.segment(name)
            pts = self.points(self.region(name))
            base = ratio * self.height
            if shape == "SPHERE":
                if len(pts) >= 20:
                    p = np.array(pts)
                    center = Vector(p.mean(axis=0))
                    r = float(np.percentile(np.linalg.norm(p - p.mean(axis=0), axis=1), 50))
                else:
                    center, r = head + vec * 0.5, base
                r = min(max(r, base * 0.8), base * 1.3)
                loc, rot, size = center, (0, 0, 0), (r, 0, 0)
            else:
                r = base
                if not across and len(pts) >= 20 and vec.length > 1e-4:     # limbs: measured thickness
                    axis = np.array(vec.normalized())
                    rel = np.array(pts) - np.array(head)
                    radial = rel - np.outer(rel @ axis, axis)
                    r = float(np.percentile(np.linalg.norm(radial, axis=1), 75))
                    r = min(max(r, base * 0.8), base * 1.4)
                loc = head + vec * 0.5
                if across:               # torso: the capsule lies left-right, as wide as the body
                    half = r * 1.4
                    if len(pts) >= 20:
                        half = max(half, float(np.percentile(np.abs(np.array(pts)[:, 0]), 95)))
                    rot = _capsule_euler(Vector((1, 0, 0)))
                    size = (r, max(2.0 * (half - r), 0.01), 0)
                    loc = Vector((0.0, loc.y, loc.z))
                else:
                    rot = _capsule_euler(vec)
                    size = (r, max(vec.length - r, vec.length * 0.35), 0)
            self.rigid(name, name, shape, loc, rot, size, 0, 0, _mask((0, 10, 15)), 1.0, 0.5, 0.5, 0.5, "body")
            made += 1
        return made

    # ---- chains
    def chains(self, members):
        bones = self.arm.data.bones
        kids = {n: [c.name for c in bones[n].children if c.name in members] for n in members}
        out = []

        def walk(n, cur):
            cur.append(n)
            if len(kids[n]) == 1:
                walk(kids[n][0], cur)
            else:
                out.append(cur)
                for c in kids[n]:
                    walk(c, [])

        for b in bones:                               # bone order keeps the result stable
            if b.name in members and (b.parent is None or b.parent.name not in members):
                walk(b.name, [])
        return out

    def chain_physics(self, members, preset):
        p = PRESETS[preset]
        rigids = joints = 0
        members = {n for n in members if n not in self.bodies}
        for chain in self.chains(members):
            while chain and self.counts.get(chain[-1], 0) == 0:      # unweighted tip bones
                chain.pop()
            prev = None
            for n in chain:
                head, vec = self.segment(n, members)
                r = max(0.2 * vec.length, 0.006 * self.height)
                body = self.rigid(n, n, "CAPSULE", head + vec * 0.5, _capsule_euler(vec),
                                  (r, max(vec.length - r, vec.length * 0.5), 0), 1, p["group"], p["mask"],
                                  p["mass"], p["lin"], p["ang"], p["friction"], preset)
                rigids += 1
                parent = prev or self.anchor(n)
                if parent is not None:
                    self.joint(n, head, parent, body, p["limit"], preset)
                    joints += 1
                prev = body
        return rigids, joints

    def named(self, regex, exclude=None, under=None):
        bones = self.arm.data.bones
        pool = bones[under].children_recursive if under and under in bones else bones
        std = set(names.SLOT_NAMES.values())
        return {b.name for b in pool if regex.search(b.name) and b.name not in std
                and not (exclude and exclude.search(b.name))
                and not self.arm.pose.bones[b.name].is_mmd_shadow_bone}

    def breast(self):
        made = 0
        bones = self.arm.data.bones
        for name in ("左胸", "右胸"):
            if name not in bones or name in self.bodies or self.counts.get(name, 0) == 0:
                continue
            pts = self.points([name])
            head, vec = self.segment(name)
            center = Vector(np.array(pts).mean(axis=0)) if len(pts) >= 10 else head + vec
            parent = self.anchor(name)
            body = self.rigid(name, name, "SPHERE", center, (0, 0, 0), (0.029 * self.height, 0, 0), 1, 15,
                              _mask(range(16)), 1.0, 0.5, 0.5, 0.5, "breast")
            if parent is not None:
                self.joint(name, head, parent, body, 10.0, "breast")
            made += 1
        return made


def sync_visibility(root):
    """Rigid bodies and joints follow MMD Tools' own switches (Model Setup > Visibility), which are
    off on a new model - the same as after a PMX import.  New objects are created visible, so
    without this the switch says "hidden" while the bodies cover the model."""
    show_rigid, show_joint = root.mmd_root.show_rigid_bodies, root.mmd_root.show_joints
    for o in root.children_recursive:
        kind = getattr(o, "mmd_type", "")
        if kind == 'RIGID_BODY':
            o.hide_set(not show_rigid)
        elif kind == 'JOINT':
            o.hide_set(not show_joint)


def add(context, arm, body=True, hair=True, cloth=True, breast=True, selected=(), preset="hair"):
    """Returns a one-line report."""
    b = Builder(context, arm)
    parts = []
    if body:
        parts.append("身体 %d" % b.body())
    if hair:
        r, j = b.chain_physics(b.named(HAIR_RE, NOT_HAIR_RE, under="頭"), "hair")
        parts.append("头发 %d 刚体 / %d 关节" % (r, j))
    if cloth:
        r, j = b.chain_physics(b.named(CLOTH_RE, HAIR_RE), "cloth")
        parts.append("布料 %d / %d" % (r, j))
    if breast:
        parts.append("胸 %d" % b.breast())
    if selected:
        r, j = b.chain_physics(set(selected), preset)
        parts.append("选中骨骼 %d / %d" % (r, j))
    sync_visibility(b.root)
    set_active(context, arm)
    return "，".join(parts)


def remove(context, arm):
    root = find_root(arm)
    if root is None:
        return 0
    doomed = [o for o in root.children_recursive if TAG in o.keys()
              and getattr(o, "mmd_type", "") in ('RIGID_BODY', 'JOINT')]
    for o in doomed:
        data = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.meshes.remove(data)
    return len(doomed)
