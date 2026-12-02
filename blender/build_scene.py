"""Build the Blender scene for one stage from a physics layout JSON.

Run inside Blender (headless is fine)::

    blender -b --factory-startup --python blender/build_scene.py -- LAYOUT.json OUT.blend

The layout comes from ``python -m crane_sim export-layout`` and describes the
compiled MuJoCo model. This script creates:

* ``BODY_<body>``: one empty per moving MuJoCo body, at the body's world pose.
  The renderer drives these nodes with the poses streamed by the server.
* ``GRP_Static``: parent of everything that never moves.
* ``COL_<geom>``: one mesh per MuJoCo collision geom, with the same size and
  local pose (debug view and dimension checks only).
* ``JNT_<joint>``: empties at joint anchors; +Z points along the joint axis.
* ``SITE_<name>``: judgement and observation sites (e.g. ``SITE_DropZone``).
* ``VIS_*``: render geometry, styled after ``docs/references/`` (white
  cabinet, pink lighting, chrome three-finger claw).

Units are metres; the frame is Blender/MuJoCo Z-up. All mesh objects keep unit
scale (geometry is baked into the mesh), as the exporter requires.
"""

from __future__ import annotations

import json
import math
import sys

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector

# ----------------------------------------------------------------- inputs
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if len(argv) < 2:
    raise SystemExit("usage: blender -b --python build_scene.py -- LAYOUT.json OUT.blend")
LAYOUT_PATH, OUT_BLEND = argv[0], argv[1]
with open(LAYOUT_PATH, encoding="utf-8") as fh:
    L = json.load(fh)
S = L["scenario"]
BODIES = {b["name"]: b for b in L["bodies"]}

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0


def collection(name: str) -> bpy.types.Collection:
    c = bpy.data.collections.new(name)
    scene.collection.children.link(c)
    return c


C_VIS, C_COL, C_JNT, C_SITE, C_BODY = (collection(n) for n in ("VIS", "COL", "JNT", "SITE", "BODY"))

# -------------------------------------------------------------- materials
MATS: dict[str, bpy.types.Material] = {}


def material(name, color, metallic=0.0, roughness=0.5, emission=None, strength=0.0, alpha=1.0, coat=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = (*color, 1.0)
    p.inputs["Metallic"].default_value = metallic
    p.inputs["Roughness"].default_value = roughness
    p.inputs["Coat Weight"].default_value = coat
    if emission is not None:
        p.inputs["Emission Color"].default_value = (*emission, 1.0)
        p.inputs["Emission Strength"].default_value = strength
    if alpha < 1.0:
        p.inputs["Alpha"].default_value = alpha
        m.surface_render_method = "BLENDED"
    MATS[name] = m
    return m


# colours are linear RGB
M_WHITE = material("White_Gloss", (0.7, 0.7, 0.72), roughness=0.25, coat=0.3)
M_WHITE_MATTE = material("White_Matte", (0.62, 0.62, 0.64), roughness=0.6)
M_PINK = material("Pink_Plastic", (0.85, 0.12, 0.38), roughness=0.35)
M_PINK_LIGHT = material("Pink_Light", (1.0, 0.2, 0.55), emission=(1.0, 0.1, 0.45), strength=1.0)
M_PINK_GLOW = material("Pink_Glow_Soft", (1.0, 0.45, 0.7), emission=(1.0, 0.3, 0.6), strength=0.6)
M_WHITE_LIGHT = material("White_Light", (1.0, 1.0, 1.0), emission=(1.0, 0.98, 0.95), strength=2.0)
M_GREEN_LIGHT = material("Green_Button", (0.2, 0.9, 0.3), emission=(0.2, 1.0, 0.3), strength=3.0)
M_ALU = material("Aluminium", (0.8, 0.8, 0.82), metallic=1.0, roughness=0.3)
M_CHROME = material("Chrome", (0.9, 0.9, 0.92), metallic=1.0, roughness=0.12)
M_DARK = material("Dark_Rubber", (0.03, 0.03, 0.035), roughness=0.7)
M_GLASS = material("Glass", (0.85, 0.92, 0.95), roughness=0.05, alpha=0.08)
M_ACRYLIC_PINK = material("Acrylic_Pink", (1.0, 0.6, 0.8), roughness=0.1, alpha=0.35)
M_FLOOR = material("Floor_White", (0.6, 0.55, 0.6), roughness=0.55)
M_PRIZE_BOX = material("Prize_Box_Lavender", (0.3, 0.22, 0.75), roughness=0.4)
M_PRIZE_BOX_TOP = material("Prize_Box_Cream", (0.85, 0.75, 0.55), roughness=0.4)
M_RIBBON = material("Ribbon_Pink", (0.9, 0.06, 0.25), roughness=0.3)
M_PLUSH_YELLOW = material("Plush_Yellow", (1.0, 0.8, 0.25), roughness=0.9)
M_ORANGE = material("Beak_Orange", (1.0, 0.4, 0.08), roughness=0.6)
M_EYE = material("Eye_Black", (0.01, 0.01, 0.01), roughness=0.2)
M_PRIZE_CYL = material("Prize_Pink", (0.95, 0.55, 0.65), roughness=0.5)
M_COL = material("Collision_Debug", (0.1, 0.9, 0.4), roughness=0.9, alpha=0.35)
# plush fabrics (linear RGB)
M_BEAR = material("Plush_Bear_Caramel", (0.48, 0.22, 0.08), roughness=1.0)
M_BEAR_LIGHT = material("Plush_Bear_Tan", (0.79, 0.58, 0.35), roughness=1.0)
M_BUNNY = material("Plush_Bunny_Pink", (0.96, 0.66, 0.74), roughness=1.0)
M_BUNNY_WHITE = material("Plush_Bunny_White", (0.9, 0.88, 0.86), roughness=1.0)
M_NOSE_PINK = material("Plush_Nose_Pink", (0.9, 0.18, 0.32), roughness=0.6)
M_PANDA_WHITE = material("Plush_Panda_White", (0.86, 0.86, 0.84), roughness=1.0)
M_PANDA_BLACK = material("Plush_Panda_Black", (0.025, 0.025, 0.03), roughness=1.0)
M_EYE_SHINE = material("Eye_Shine", (0.95, 0.95, 0.95), roughness=0.2)
M_BLUSH = material("Plush_Blush", (1.0, 0.35, 0.45), roughness=1.0)


# -------------------------------------------------------------- geometry
def _finish(name, bm, mat, parent, coll, smooth):
    me = bpy.data.meshes.new(name)
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    if smooth:
        me.shade_smooth()
        me.set_sharp_from_angle(angle=math.radians(40))
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    ob.parent = parent
    return ob


def _v(p):
    return Vector(p)


def box(name, size, center=(0, 0, 0), mat=M_WHITE, parent=None, rot=None, bevel=0.0, coll=C_VIS):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.LocRotScale(_v(center), rot, _v(size)))
    if bevel > 0:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=3, profile=0.5,
                        affect="EDGES", clamp_overlap=True)
    return _finish(name, bm, mat, parent, coll, smooth=bevel > 0)


def box_span(name, lo, hi, **kw):
    size = [h - l for l, h in zip(lo, hi)]
    center = [(l + h) / 2 for l, h in zip(lo, hi)]
    return box(name, size, center, **kw)


def _align_z(d: Vector) -> Quaternion:
    return Vector((0, 0, 1)).rotation_difference(d.normalized())


def cylinder(name, p0, p1, r, mat=M_CHROME, parent=None, segs=32, r2=None, coll=C_VIS, caps=True):
    p0, p1 = _v(p0), _v(p1)
    d = p1 - p0
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=caps, cap_tris=False, segments=segs, radius1=r,
                          radius2=r if r2 is None else r2, depth=d.length,
                          matrix=Matrix.LocRotScale((p0 + p1) / 2, _align_z(d), None))
    return _finish(name, bm, mat, parent, coll, smooth=True)


def sphere(name, center, r, mat, parent=None, scale=(1, 1, 1), coll=C_VIS, segs=32, rot=None):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=segs // 2, radius=r,
                              matrix=Matrix.LocRotScale(_v(center), rot, _v(scale)))
    return _finish(name, bm, mat, parent, coll, smooth=True)


def capsule(name, p0, p1, r, mat, parent=None, coll=C_VIS, segs=24):
    p0, p1 = _v(p0), _v(p1)
    d = p1 - p0
    bm = bmesh.new()
    rot = _align_z(d) if d.length > 1e-9 else None
    if d.length > 1e-9:
        bmesh.ops.create_cone(bm, cap_ends=False, cap_tris=False, segments=segs, radius1=r, radius2=r,
                              depth=d.length, matrix=Matrix.LocRotScale((p0 + p1) / 2, rot, None))
    for p in (p0, p1):
        bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=segs // 2, radius=r,
                                  matrix=Matrix.LocRotScale(p, rot, None))
    return _finish(name, bm, mat, parent, coll, smooth=True)


def empty(name, parent=None, coll=C_BODY, display="PLAIN_AXES", size=0.03):
    ob = bpy.data.objects.new(name, None)
    ob.empty_display_type = display
    ob.empty_display_size = size
    coll.objects.link(ob)
    ob.parent = parent
    return ob


def set_pose(ob, pos, quat_wxyz):
    ob.rotation_mode = "QUATERNION"
    ob.location = pos
    ob.rotation_quaternion = Quaternion(quat_wxyz)


def text_mesh(name, body, size, center, mat, parent, depth=0.002):
    cu = bpy.data.curves.new(name + "_curve", type="FONT")
    cu.body = body
    cu.align_x = "CENTER"
    cu.align_y = "CENTER"
    cu.size = size
    cu.extrude = depth
    tmp = bpy.data.objects.new(name + "_tmp", cu)
    scene.collection.objects.link(tmp)
    me = bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(tmp)
    bpy.data.curves.remove(cu)
    # stand the text up, facing -Y (towards the player)
    me.transform(Matrix.LocRotScale(_v(center), Quaternion((1, 0, 0), math.radians(90)), None))
    me.materials.clear()
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    C_VIS.objects.link(ob)
    ob.parent = parent
    return ob


# ------------------------------------------------------------ root nodes
root = empty("GRP_Scene", coll=C_BODY)
root["scene_name"] = L["scene"]["name"]
root["scene_version"] = L["scene"]["version"]
root["layout_version"] = L["layout_version"]
static = empty("GRP_Static", coll=C_BODY)

body_nodes: dict[str, bpy.types.Object] = {"world": static}
for b in L["bodies"]:
    if not b["moving"]:
        continue
    ob = empty(f"BODY_{b['name']}", display="ARROWS", size=0.04)
    set_pose(ob, b["world_pos"], b["world_quat_wxyz"])
    ob["mj_body"] = b["name"]
    body_nodes[b["name"]] = ob

# ------------------------------------------------- collision + joint + site
def col_node(g, parent):
    """Collision mesh for one MuJoCo geom, posed in its body frame."""
    name, size = f"COL_{g['name']}", g["size"]
    if g["type"] == "box":
        ob = box(name, [2 * v for v in size], mat=M_COL, parent=parent, coll=C_COL)
    elif g["type"] == "plane":
        ob = box(name, (2 * size[0], 2 * size[1], 0.0), mat=M_COL, parent=parent, coll=C_COL)
    elif g["type"] == "sphere":
        ob = sphere(name, (0, 0, 0), size[0], M_COL, parent=parent, coll=C_COL, segs=24)
    elif g["type"] == "cylinder":
        ob = cylinder(name, (0, 0, -size[1]), (0, 0, size[1]), size[0], M_COL, parent, coll=C_COL)
    elif g["type"] == "capsule":
        ob = capsule(name, (0, 0, -size[1]), (0, 0, size[1]), size[0], M_COL, parent, coll=C_COL)
    else:
        raise SystemExit(f"unsupported geom type {g['type']}")
    set_pose(ob, g["pos"], g["quat_wxyz"])
    ob["mj_geom"] = g["name"]
    ob["mj_type"] = g["type"]
    ob["mj_size"] = size
    ob.hide_render = True
    return ob


for b in L["bodies"]:
    parent = body_nodes.get(b["name"], static)
    for g in b["geoms"]:
        if g["collides"]:
            col_node(g, parent)
    for j in b["joints"]:
        ob = empty(f"JNT_{j['name']}", parent=parent, coll=C_JNT,
                   display="SINGLE_ARROW" if j["type"] != "free" else "PLAIN_AXES", size=0.05)
        q = _align_z(_v(j["axis"])) if j["type"] != "free" else Quaternion()
        set_pose(ob, j["pos"], tuple(q))
        ob["mj_joint"] = j["name"]
        ob["mj_type"] = j["type"]

dz = S["drop_zone"]
site = empty("SITE_DropZone", parent=static, coll=C_SITE, display="CUBE", size=1.0)
site.location = ((dz["x"][0] + dz["x"][1]) / 2, (dz["y"][0] + dz["y"][1]) / 2, dz["z_boundary"] / 2)
site.scale = ((dz["x"][1] - dz["x"][0]) / 2, (dz["y"][1] - dz["y"][0]) / 2, dz["z_boundary"] / 2)
site["kind"] = "acquisition_zone"

# ---------------------------------------------------------------- cabinet
cab = S["cabinet"]
hw, hd, H, t = cab["width"] / 2, cab["depth"] / 2, cab["height"], cab["wall_thickness"]
outer_x, front_y, back_y = hw + 0.045, -hd - 0.045, hd + 0.045

# lower cabinet (below the play field, z < 0)
box_span("VIS_Cabinet_Base", (-outer_x, front_y, -0.80), (outer_x, back_y, -0.012), parent=static, bevel=0.012)
box_span("VIS_Cabinet_Plinth", (-outer_x + 0.02, front_y + 0.02, -0.84), (outer_x - 0.02, back_y - 0.02, -0.80),
         mat=M_DARK, parent=static)
for sx in (-1, 1):
    for sy in (-1, 1):
        cylinder(f"VIS_Caster_{'L' if sx < 0 else 'R'}{'F' if sy < 0 else 'B'}",
                 (sx * (outer_x - 0.07) - 0.015, sy * (back_y - 0.07), -0.885),
                 (sx * (outer_x - 0.07) + 0.015, sy * (back_y - 0.07), -0.885), 0.035, M_DARK, static)
# prize-out window (front, lower left) with a pink-lit recess
box_span("VIS_PrizeOut_Frame", (-0.33, front_y - 0.006, -0.66), (-0.05, front_y + 0.001, -0.40),
         mat=M_WHITE, parent=static, bevel=0.01)
box_span("VIS_PrizeOut_Recess", (-0.31, front_y - 0.007, -0.64), (-0.07, front_y + 0.002, -0.42),
         mat=M_PINK_GLOW, parent=static)
box_span("VIS_PrizeOut_Flap", (-0.31, front_y - 0.011, -0.64), (-0.07, front_y - 0.008, -0.42),
         mat=M_GLASS, parent=static)
# service door with key on the right
box_span("VIS_ServiceDoor", (0.04, front_y - 0.003, -0.72), (0.36, front_y + 0.001, -0.36),
         mat=M_WHITE_MATTE, parent=static, bevel=0.006)
cylinder("VIS_ServiceDoor_Lock", (0.32, front_y - 0.003, -0.54), (0.32, front_y - 0.009, -0.54), 0.01, M_CHROME, static)
# control panel with four direction buttons and the drop button
panel_y0, panel_y1 = front_y - 0.16, front_y + 0.01
box_span("VIS_ControlPanel", (-0.30, panel_y0, -0.14), (0.24, panel_y1, -0.05), parent=static, bevel=0.012)
box_span("VIS_ControlPanel_Plate", (-0.28, panel_y0 + 0.015, -0.05), (0.22, panel_y1 - 0.02, -0.045),
         mat=M_PINK, parent=static)
for i, x in enumerate((-0.22, -0.15, -0.08, -0.01)):
    cylinder(f"VIS_Button_Dir_{i + 1}", (x, panel_y0 + 0.08, -0.045), (x, panel_y0 + 0.08, -0.03), 0.024, M_DARK, static)
    cylinder(f"VIS_Button_Dir_{i + 1}_Cap", (x, panel_y0 + 0.08, -0.03), (x, panel_y0 + 0.08, -0.022), 0.02,
             M_PINK_LIGHT, static)
cylinder("VIS_Button_Drop", (0.12, panel_y0 + 0.08, -0.045), (0.12, panel_y0 + 0.08, -0.028), 0.032, M_DARK, static)
cylinder("VIS_Button_Drop_Cap", (0.12, panel_y0 + 0.08, -0.028), (0.12, panel_y0 + 0.08, -0.018), 0.027,
         M_GREEN_LIGHT, static)
# coin slot plate (front right)
box_span("VIS_CoinSlot_Plate", (0.27, front_y - 0.008, -0.30), (0.37, front_y + 0.001, -0.10),
         mat=M_CHROME, parent=static, bevel=0.004)
box_span("VIS_CoinSlot_Slot", (0.315, front_y - 0.010, -0.16), (0.325, front_y - 0.007, -0.11),
         mat=M_DARK, parent=static)
box_span("VIS_CoinSlot_Return", (0.30, front_y - 0.03, -0.27), (0.34, front_y - 0.007, -0.23),
         mat=M_DARK, parent=static, bevel=0.004)

# play-field floor, frame, glass and lights
box_span("VIS_Floor", (-hw, -hd, -0.012), (hw, hd, 0.0), mat=M_FLOOR, parent=static)
post = 0.025
for sx in (-1, 1):
    for sy in (-1, 1):
        x, y = sx * (hw + t + post / 2), sy * (hd + t + post / 2)
        box_span(f"VIS_Post_{'L' if sx < 0 else 'R'}{'F' if sy < 0 else 'B'}",
                 (x - post / 2, y - post / 2, -0.012), (x + post / 2, y + post / 2, H), mat=M_ALU, parent=static)
for sx in (-1, 1):  # pink LED columns on the front corners, like the references
    x = sx * (hw + t + post + 0.012)
    box_span(f"VIS_LED_Column_{'L' if sx < 0 else 'R'}", (x - 0.008, front_y + 0.004, -0.75), (x + 0.008, front_y + 0.03, H + 0.12),
             mat=M_PINK_LIGHT, parent=static)
glass = {
    "VIS_Glass_Front": ((-hw, -hd - t, 0.0), (hw, -hd, H)),
    "VIS_Glass_Back": ((-hw, hd, 0.0), (hw, hd + t, H)),
    "VIS_Glass_Left": ((-hw - t, -hd, 0.0), (-hw, hd, H)),
    "VIS_Glass_Right": ((hw, -hd, 0.0), (hw + t, hd, H)),
}
for name, (lo, hi) in glass.items():
    box_span(name, lo, hi, mat=M_GLASS, parent=static)
box_span("VIS_Header", (-outer_x, front_y, H), (outer_x, back_y, H + 0.15), parent=static, bevel=0.012)
box_span("VIS_Header_Light", (-outer_x + 0.04, front_y - 0.004, H + 0.025), (outer_x - 0.04, front_y + 0.01, H + 0.125),
         mat=M_PINK_LIGHT, parent=static)
M_TITLE = material("Title_Magenta", (0.55, 0.02, 0.22), roughness=0.3)
text_mesh("VIS_Header_Title", "CRANE PHYSICS LAB", 0.055, (0, front_y - 0.006, H + 0.075), M_TITLE, static)
for i, x in enumerate((-hw / 2, hw / 2)):
    box_span(f"VIS_Ceiling_Light_{i + 1}", (x - 0.12, -hd + 0.03, H - 0.006), (x + 0.12, hd - 0.03, H - 0.002),
             mat=M_WHITE_LIGHT, parent=static)

# gantry rails (static, along X) and motors
claw = S["claw"]
top_z = claw["top_z"]
rail_y = hd - 0.025
for sy in (-1, 1):
    cylinder(f"VIS_Gantry_Rail_{'F' if sy < 0 else 'B'}", (-hw, sy * rail_y, top_z + 0.04), (hw, sy * rail_y, top_z + 0.04),
             0.008, M_CHROME, static)
    box_span(f"VIS_Gantry_Motor_{'F' if sy < 0 else 'B'}", (hw - 0.06, sy * rail_y - 0.025, top_z + 0.02),
             (hw - 0.01, sy * rail_y + 0.025, top_z + 0.06), mat=M_DARK, parent=static)

# --------------------------------------------------------------- stage
if S["stage"] == "bridge":
    bars = S["bars"]
    r = bars["diameter"] / 2
    by = bars["gap"] / 2 + r
    half = bars["length"] / 2
    for name, y in (("Front", -by), ("Back", by)):
        # the bar gap is tunable in experiment mode: these nodes follow their geom (D16)
        bar = cylinder(f"VIS_Bar_{name}", (-half, y, bars["height"]), (half, y, bars["height"]), r, M_PINK, static,
                       segs=40)
        bar["follows_geom"] = f"bar_{name.lower()}"
        for sx in (-1, 1):
            cap = cylinder(f"VIS_Bar_{name}_Cap_{'L' if sx < 0 else 'R'}", (sx * (half - 0.03), y, bars["height"]),
                           (sx * (half + 0.0), y, bars["height"]), r + 0.002, M_CHROME, static, segs=40)
            cap["follows_geom"] = f"bar_{name.lower()}"
    for b in L["bodies"][0]["geoms"]:
        if b["name"].startswith("stand_"):
            sx, sy, sz = (2 * v for v in b["size"])
            box(f"VIS_Stand_{'Left' if b['pos'][0] < 0 else 'Right'}", (sx, sy, sz), b["pos"], parent=static, bevel=0.006)
else:
    for b in L["bodies"][0]["geoms"]:
        if b["name"].startswith("deck_"):
            box(f"VIS_Deck_{b['name'][5:].title()}", [2 * v for v in b["size"]], b["pos"], mat=M_WHITE_MATTE,
                parent=static, bevel=0.002)
        if b["name"].startswith("chute_wall"):
            box(f"VIS_Chute_{b['name'][6:].title()}", [2 * v for v in b["size"]], b["pos"], mat=M_ACRYLIC_PINK,
                parent=static)
    deck = S["deck"]
    (cx0, cx1), (cy0, cy1) = deck["chute_x"], deck["chute_y"]
    box_span("VIS_Chute_Floor_Light", (cx0 + 0.005, cy0 + 0.005, 0.0), (cx1 - 0.005, cy1 - 0.005, 0.003),
             mat=M_PINK_GLOW, parent=static)

# ---------------------------------------------------------- moving bodies
bx = body_nodes["carriage_x"]
box_span("VIS_Carriage_X_Beam", (-0.015, -rail_y - 0.01, 0.03), (0.015, rail_y + 0.01, 0.05), mat=M_ALU, parent=bx)
for sy in (-1, 1):
    box_span(f"VIS_Carriage_X_Shoe_{'F' if sy < 0 else 'B'}", (-0.03, sy * rail_y - 0.02, 0.025),
             (0.03, sy * rail_y + 0.02, 0.055), mat=M_WHITE, parent=bx, bevel=0.003)

by_node = body_nodes["carriage_y"]
box_span("VIS_Carriage_Y_Block", (-0.045, -0.04, 0.022), (0.045, 0.04, 0.058), mat=M_WHITE, parent=by_node, bevel=0.005)
cable = cylinder("VIS_LiftCable", (0, 0, 0.0), (0, 0, -1.0), 0.009, M_CHROME, by_node, segs=20)
cable["stretch_to_body"] = "claw_head"

head = body_nodes["claw_head"]
hub_r, hub_hh = claw["hub_radius"], claw["hub_half_height"]
cylinder("VIS_ClawHub_Body", (0, 0, -hub_hh), (0, 0, 0.004), hub_r + 0.002, M_WHITE, head, segs=48)
sphere("VIS_ClawHub_Dome", (0, 0, 0.004), hub_r + 0.002, M_WHITE, head, scale=(1, 1, 0.38), segs=48)
cylinder("VIS_ClawHub_Band", (0, 0, -0.012), (0, 0, -0.004), hub_r + 0.004, M_PINK_LIGHT, head, segs=48)
cylinder("VIS_ClawHub_Bottom", (0, 0, -hub_hh - 0.003), (0, 0, -hub_hh), hub_r * 0.7, M_CHROME, head, segs=40)
cylinder("VIS_ClawHub_Collar", (0, 0, 0.012), (0, 0, 0.03), 0.014, M_CHROME, head, segs=24)

L_f, (tip_in, tip_down) = claw["finger_length"], claw["tip_offset"]
for i in (1, 2, 3):
    f = body_nodes[f"finger_{i}"]
    n = f"VIS_Claw_{i:02d}"
    cylinder(f"{n}_Knuckle", (0, -0.011, 0), (0, 0.011, 0), 0.01, M_CHROME, f, segs=24)
    box_span(f"{n}_Link", (-0.006, -0.008, -L_f), (0.006, 0.008, 0.0), mat=M_ALU, parent=f, bevel=0.003)
    # hook: a plate along the inward segment, then a rubber tip
    p0, p1 = Vector((0, 0, -L_f)), Vector((-tip_in, 0, -L_f - tip_down))
    d = p1 - p0
    hook_rot = Vector((0, 0, -1)).rotation_difference(d.normalized())
    box(f"{n}_Hook", (0.012, 0.016, d.length + 0.006), center=(p0 + p1) / 2, rot=hook_rot, mat=M_ALU, parent=f, bevel=0.003)
    capsule(f"{n}_Tip", p1 + d.normalized() * -0.004, p1, claw["tip_radius"] + 0.001, M_DARK, f)

def plush_visual(tag, kind, parts, parent):
    """Plush toy around its collision parts (+1 mm of fluff), face toward -Y."""
    P = {p["name"]: p for p in parts}
    fur, light = {"bear": (M_BEAR, M_BEAR_LIGHT), "bunny": (M_BUNNY, M_BUNNY_WHITE),
                  "panda": (M_PANDA_WHITE, M_PANDA_WHITE)}[kind]
    for p in parts:
        mat = fur
        if kind == "bunny" and p["name"] == "tail":
            mat = M_BUNNY_WHITE
        elif kind == "panda" and p["name"].split("_")[0] in ("ear", "arm", "leg"):
            mat = M_PANDA_BLACK
        if p["type"] == "sphere":
            sphere(f"{tag}_{p['name'].title()}", p["p0"], p["radius"] + 0.001, mat, parent, segs=28)
        else:
            capsule(f"{tag}_{p['name'].title()}", p["p0"], p["p1"], p["radius"] + 0.001, mat, parent, segs=20)
    h = P["head"]
    hx, hy, hz = h["p0"]
    hr = h["radius"]
    if kind == "panda":
        # black eye patches, tilted outward, with a shine; a white muzzle and black nose
        for k, sx in enumerate((-1, 1)):
            c = (hx + sx * hr * 0.4, hy - hr * 0.86, hz + hr * 0.1)
            sphere(f"{tag}_Eye_Patch_{k + 1}", c, hr * 0.27, M_PANDA_BLACK, parent, scale=(0.8, 0.42, 1.15),
                   segs=16, rot=Quaternion((0.0, 1.0, 0.0), sx * math.radians(-30)))
            sphere(f"{tag}_Eye_{k + 1}", (c[0] + sx * 0.002, c[1] - hr * 0.1, c[2] + 0.003), 0.0035, M_EYE_SHINE,
                   parent, segs=12)
        sphere(f"{tag}_Muzzle", (hx, hy - hr * 0.82, hz - hr * 0.3), hr * 0.38, M_PANDA_WHITE, parent,
               scale=(1.0, 0.7, 0.75))
        sphere(f"{tag}_Nose", (hx, hy - hr * 1.07, hz - hr * 0.16), 0.0065, M_PANDA_BLACK, parent,
               scale=(1.3, 1.0, 0.9), segs=14)
        for side in ("l", "r"):
            leg = P[f"leg_{side}"]
            lx, ly, lz = leg["p1"]
            sphere(f"{tag}_Pad_{side.upper()}", (lx, ly - leg["radius"] * 0.9, lz), leg["radius"] * 0.6,
                   M_BEAR_LIGHT, parent, scale=(1.0, 0.4, 1.0), segs=16)
        return
    for k, sx in enumerate((-1, 1)):
        sphere(f"{tag}_Eye_{k + 1}", (hx + sx * hr * 0.38, hy - hr * 0.88, hz + hr * 0.16), 0.0055, M_EYE, parent,
               segs=14)
    if kind == "bear":
        sphere(f"{tag}_Muzzle", (hx, hy - hr * 0.8, hz - hr * 0.28), hr * 0.42, light, parent, scale=(1.0, 0.7, 0.8))
        sphere(f"{tag}_Nose", (hx, hy - hr * 1.07, hz - hr * 0.13), 0.0065, M_EYE, parent, scale=(1.3, 1.0, 0.9),
               segs=14)
        for side in ("l", "r"):
            e = P[f"ear_{side}"]
            ex, ey, ez = e["p0"]
            sphere(f"{tag}_Ear_Inner_{side.upper()}", (ex, ey - e["radius"] * 0.6, ez), e["radius"] * 0.62, light,
                   parent, scale=(1.0, 0.45, 1.0), segs=16)
            leg = P[f"leg_{side}"]
            lx, ly, lz = leg["p1"]
            sphere(f"{tag}_Pad_{side.upper()}", (lx, ly - leg["radius"] * 0.9, lz), leg["radius"] * 0.72, light,
                   parent, scale=(1.0, 0.4, 1.0), segs=16)
        bx, by, bz = P["body"]["p0"]
        br = P["body"]["radius"]
        sphere(f"{tag}_Belly", (bx, by - br * 0.72, bz - br * 0.05), br * 0.6, light, parent, scale=(1.0, 0.45, 1.1))
        # a ribbon bow at the neck
        neck = (hx, hy - hr * 0.62, hz - hr * 0.86)
        for k, sx in enumerate((-1, 1)):
            sphere(f"{tag}_Bow_{k + 1}", (neck[0] + sx * 0.012, neck[1], neck[2]), 0.011, M_RIBBON, parent,
                   scale=(1.0, 0.5, 0.7), segs=16)
        sphere(f"{tag}_Bow_Knot", neck, 0.0055, M_RIBBON, parent, segs=12)
    else:
        sphere(f"{tag}_Nose", (hx, hy - hr * 1.0, hz - hr * 0.12), 0.005, M_NOSE_PINK, parent, segs=14)
        for k, sx in enumerate((-1, 1)):
            sphere(f"{tag}_Cheek_{k + 1}", (hx + sx * hr * 0.55, hy - hr * 0.78, hz - hr * 0.2), hr * 0.18, M_BLUSH,
                   parent, scale=(1.0, 0.35, 0.7), segs=14)
        for side in ("l", "r"):
            e = P[f"ear_{side}"]
            d = Vector((0, -e["radius"] * 0.55, 0))
            capsule(f"{tag}_Ear_Inner_{side.upper()}", Vector(e["p0"]) + d, Vector(e["p1"]) + d, e["radius"] * 0.6,
                    M_NOSE_PINK, parent, segs=14)
        bx, by, bz = P["body"]["p1"]
        sphere(f"{tag}_Belly", (bx, by - 0.02, bz - 0.012), 0.022, light, parent, scale=(1.0, 0.5, 1.2))


TEMPLATES = L.get("plush_templates", {})
for pid in L["prizes"]:
    node = body_nodes[pid]
    spec = next(p for p in S["prizes"] if p["id"] == pid)
    tag = "VIS_Prize_" + pid.split("_")[-1]
    sx, sy, sz = spec["size"]
    if spec["shape"] == "plush":
        node["mj_kind"] = spec["kind"]
        plush_visual(f"VIS_Prize_{pid}", spec["kind"], TEMPLATES[spec["kind"]]["parts"], node)
    elif spec["shape"] == "box":
        box(tag, (sx, sy, sz), mat=M_PRIZE_BOX, parent=node, bevel=0.004)
        box(f"{tag}_Lid", (sx + 0.001, sy + 0.001, 0.02), center=(0, 0, sz / 2 - 0.0099), mat=M_PRIZE_BOX_TOP, parent=node)
        box(f"{tag}_Ribbon_X", (sx + 0.002, 0.018, sz + 0.002), mat=M_RIBBON, parent=node)
        box(f"{tag}_Ribbon_Y", (0.018, sy + 0.002, sz + 0.002), mat=M_RIBBON, parent=node)
        for k, s in enumerate((-1, 1)):
            sphere(f"{tag}_Bow_{k + 1}", (s * 0.018, 0, sz / 2 + 0.006), 0.016, M_RIBBON, node, scale=(1.0, 0.6, 0.45))
    elif spec["shape"] == "sphere":
        r = sx / 2
        sphere(tag, (0, 0, 0), r, M_PLUSH_YELLOW, node)
        cylinder(f"{tag}_Beak", (0, -r + 0.004, 0.0), (0, -r - 0.014, 0.0), 0.011, M_ORANGE, node, r2=0.0, segs=20)
        for k, s in enumerate((-1, 1)):
            sphere(f"{tag}_Eye_{k + 1}", (s * 0.016, -r * 0.88, 0.014), 0.0055, M_EYE, node, segs=16)
            sphere(f"{tag}_Wing_{k + 1}", (s * r * 0.9, 0, -0.005), 0.016, M_PLUSH_YELLOW, node, scale=(0.5, 1.0, 1.2))
    else:
        cylinder(tag, (0, 0, -sz / 2), (0, 0, sz / 2), sx / 2, M_PRIZE_CYL, node, segs=40)

# ------------------------------------------------- plush templates
# One copy of every plush kind at the origin, not part of the stage: the client
# clones it for a plush dropped into the machine at run time.
for kind, tpl in sorted(TEMPLATES.items()):
    root_t = empty(tpl["node"], coll=C_BODY, display="SPHERE", size=0.02)
    root_t["template_kind"] = kind
    root_t.location = (0.0, 0.0, -1.0)  # out of sight in Blender; the client poses clones itself
    plush_visual(f"VIS_{tpl['node']}", kind, tpl["parts"], root_t)
    for g in tpl["geoms"]:
        col_node(g, root_t)

# ------------------------------------------------------------------ save
bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND, compress=True)
print(f"saved {OUT_BLEND}: {len(bpy.data.objects)} objects")
