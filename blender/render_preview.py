"""Render a preview image of a built stage (Cycles, CPU, headless).

    blender -b SCENE.blend --python blender/render_preview.py -- OUT.png [--samples 48] [--size 960x720]
"""

import math
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
out = argv[0]
samples = int(argv[argv.index("--samples") + 1]) if "--samples" in argv else 48
w, h = (int(v) for v in (argv[argv.index("--size") + 1] if "--size" in argv else "960x720").split("x"))

scene = bpy.context.scene
# the lift cable is stretched by the renderer at run time; hide it at rest pose
cable = bpy.data.objects.get("VIS_LiftCable")
if cable:
    cable.hide_render = True
for ob in bpy.data.objects:
    if ob.name.startswith(("COL_", "JNT_", "SITE_")):
        ob.hide_render = True

cam_data = bpy.data.cameras.new("PreviewCam")
cam_data.lens = 32
cam = bpy.data.objects.new("PreviewCam", cam_data)
scene.collection.objects.link(cam)
cam.location = (1.35, -2.05, 0.75)
target = Vector((0.0, 0.0, 0.05))
cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
scene.camera = cam

for name, loc, energy, size in (("Key", (1.5, -1.8, 2.2), 260, 1.5), ("Fill", (-1.8, -1.2, 1.4), 90, 2.0),
                                ("Top", (0, 0, 2.6), 120, 1.2)):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy, ld.size = energy, size
    lo = bpy.data.objects.new(name, ld)
    lo.location = loc
    lo.rotation_euler = (Vector((0, 0, 0.2)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(lo)

world = bpy.data.worlds.new("Studio")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.32, 0.32, 0.34, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.35
scene.world = world

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = samples
scene.cycles.use_denoising = True
scene.render.resolution_x, scene.render.resolution_y = w, h
scene.render.film_transparent = False
scene.view_settings.view_transform = "Standard"
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
print(f"rendered {out}")
