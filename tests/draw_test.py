# Run the panel's draw() against a strict mock layout in several states (installed add-on).
#   blender -b --python c2m8_draw_test.py -- <model.xps>
import sys
import traceback

import bpy

XPS = sys.argv[sys.argv.index("--") + 1]
ui = sys.modules["bl_ext.user_default.convert_to_mmd8.ui"]
ICONS = set(bpy.types.UILayout.bl_rna.functions["label"].parameters["icon"].enum_items.keys())
log = []


class OpProps:
    def __setattr__(self, k, v):
        object.__setattr__(self, k, v)


class Mock:
    scale_y = 1.0
    enabled = True
    alignment = 'EXPAND'

    def _icon(self, kw):
        ic = kw.get("icon")
        if ic is not None and ic not in ICONS:
            raise ValueError("unknown icon %r" % ic)

    def box(self, **kw):
        return Mock()

    row = column = box

    def split(self, **kw):
        return Mock()

    def label(self, text="", **kw):
        self._icon(kw)
        log.append("label: " + text)

    def prop(self, data, name, **kw):
        self._icon(kw)
        if not hasattr(data, name):
            raise AttributeError("prop %r missing on %r" % (name, data))
        log.append("prop: " + name)

    def prop_search(self, data, name, sdata, sname, **kw):
        if not hasattr(data, name) or not hasattr(sdata, sname):
            raise AttributeError("prop_search %r / %r" % (name, sname))
        log.append("search: " + (data.mmd if hasattr(data, "mmd") else name))

    def operator(self, idname, **kw):
        self._icon(kw)
        mod, fn = idname.split(".")
        getattr(getattr(bpy.ops, mod), fn).get_rna_type()       # raises when the operator does not exist
        log.append("operator: " + idname)
        return OpProps()


class Fake:
    layout = Mock()


def draw(label):
    log.clear()
    try:
        ui.C2M8_PT_main.draw(Fake(), bpy.context)
        print("D %-34s ok: %d items, %d operators, %d slot fields" % (
            label, len(log), sum(1 for x in log if x.startswith("operator")),
            sum(1 for x in log if x.startswith("search"))))
    except Exception:
        traceback.print_exc()
        print("D %-34s FAILED" % label)


for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
draw("nothing selected")
bpy.ops.xps_tools.import_model(filepath=XPS)
arm = max((o for o in bpy.context.scene.objects if o.type == 'ARMATURE'), key=lambda o: len(o.data.bones))
for o in bpy.context.view_layer.objects:
    o.select_set(False)
arm.select_set(True)
bpy.context.view_layer.objects.active = arm
draw("armature, not identified")
bpy.ops.c2m8.identify()
draw("identified, groups closed")
s = bpy.context.scene.c2m8
s.show_body = s.show_arm = s.show_leg = s.show_finger = True
draw("identified, groups open")
print("D operators shown:", sorted({x.split(": ")[1] for x in log if x.startswith("operator")}))
bpy.ops.c2m8.convert()
draw("converted, with report")
print("D report lines:", [x[7:] for x in log if x.startswith("label: ") and ("：" in x or ":" in x[7:])][:8])
for op in ("c2m8.import_xps", "c2m8.identify", "c2m8.convert", "c2m8.physics", "c2m8.export_pmx",
           "c2m8.easy_add_bone", "c2m8.attach"):
    mod, fn = op.split(".")
    print("D poll %-20s %s" % (op, getattr(getattr(bpy.ops, mod), fn).poll()))
