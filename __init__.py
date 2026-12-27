"""Convert to MMD 8 - one-click XPS -> MMD conversion for Blender 5.x.

It does not re-implement what other add-ons already do well; it drives them:
  * XPS Import/Export (io_xnalara)  - reading the .xps / .mesh model;
  * MMD Tools                       - the MMD model, materials, physics objects, PMX export;
  * Easy Add Bone / Easy Ring Bone / Easy Merge Bone (optional) - extra bone chains.
"""

bl_info = {
    "name": "Convert to MMD 8",
    "author": "killinux",
    "version": (0, 1, 0),
    "blender": (5, 0, 0),
    "location": "3D 视图 > 侧栏 (N) > MMD8",
    "description": "一键把 XPS 模型转成 MMD 模型（依赖 MMD Tools；导入依赖 XPS Import/Export）",
    "category": "Rigging",
}


def register():
    from . import ui
    ui.register()


def unregister():
    from . import ui
    ui.unregister()
