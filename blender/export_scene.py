"""Validate a stage .blend and export scene.glb, collision.glb and manifest.json.

    blender -b SCENE.blend --python-exit-code 1 --python blender/export_scene.py -- --out assets/<stage>

Checks (spec §6), reported together, failing the run on any error:

* every object uses a known prefix: VIS_, COL_, JNT_, SITE_, BODY_, GRP_
* VIS_/COL_ objects are meshes with applied (unit) scale; others are empties
* every VIS_/COL_ object hangs under exactly one BODY_ node or GRP_Static
* BODY_ nodes carry a unique ``mj_body``; COL_ nodes a unique ``mj_geom`` of a
  supported type
* the output files exist and are non-empty after export

The glTF exporter converts Blender's Z-up frame to glTF Y-up once
(``export_yup``); no other axis conversion is applied anywhere in this pipeline.
"""

from __future__ import annotations

import json
import os
import sys

import bpy

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if "--out" not in argv:
    raise SystemExit("usage: blender -b SCENE.blend --python export_scene.py -- --out DIR")
OUT = os.path.abspath(argv[argv.index("--out") + 1])
os.makedirs(OUT, exist_ok=True)

PREFIXES = ("VIS_", "COL_", "JNT_", "SITE_", "BODY_", "GRP_", "TPL_")
COL_TYPES = {"box", "plane", "sphere", "cylinder", "capsule"}
errors: list[str] = []
objects = list(bpy.data.objects)


def owner(ob):
    """The BODY_ node, TPL_ template or GRP_Static that an object moves with."""
    p = ob.parent
    while p is not None:
        if p.name.startswith(("BODY_", "TPL_")) or p.name == "GRP_Static":
            return p
        p = p.parent
    return None


# ------------------------------------------------------------- validation
bodies, geoms, templates = {}, {}, {}
for ob in objects:
    if not ob.name.startswith(PREFIXES):
        errors.append(f"{ob.name}: unknown name prefix (expected one of {', '.join(PREFIXES)})")
        continue
    is_mesh_kind = ob.name.startswith(("VIS_", "COL_"))
    if is_mesh_kind and ob.type != "MESH":
        errors.append(f"{ob.name}: VIS_/COL_ objects must be meshes, got {ob.type}")
    if not is_mesh_kind and ob.type != "EMPTY":
        errors.append(f"{ob.name}: {ob.name.split('_')[0]}_ objects must be empties, got {ob.type}")
    if is_mesh_kind:
        if any(abs(s - 1.0) > 1e-6 for s in ob.scale):
            errors.append(f"{ob.name}: unapplied scale {tuple(round(s, 4) for s in ob.scale)}")
        if owner(ob) is None:
            errors.append(f"{ob.name}: not parented under a BODY_ node, a TPL_ template or GRP_Static")
    if ob.name.startswith("BODY_"):
        b = ob.get("mj_body")
        if not b:
            errors.append(f"{ob.name}: missing custom property mj_body")
        elif b in bodies:
            errors.append(f"{ob.name}: duplicate body id {b} (also {bodies[b].name})")
        else:
            bodies[b] = ob
        if any(abs(s - 1.0) > 1e-6 for s in ob.scale):
            errors.append(f"{ob.name}: body nodes must have unit scale")
    if ob.name.startswith("TPL_"):
        if not ob.get("template_kind"):
            errors.append(f"{ob.name}: missing custom property template_kind")
        else:
            templates[ob["template_kind"]] = ob
        if any(abs(s - 1.0) > 1e-6 for s in ob.scale):
            errors.append(f"{ob.name}: template nodes must have unit scale")
    if ob.name.startswith("COL_"):
        g, t = ob.get("mj_geom"), ob.get("mj_type")
        if not g:
            errors.append(f"{ob.name}: missing custom property mj_geom")
        elif g in geoms:
            errors.append(f"{ob.name}: duplicate geom id {g}")
        else:
            geoms[g] = ob
        if t not in COL_TYPES:
            errors.append(f"{ob.name}: unsupported collision shape {t!r}")

scene_root = bpy.data.objects.get("GRP_Scene")
if scene_root is None or "scene_name" not in scene_root:
    errors.append("GRP_Scene with scene_name/scene_version is missing")
if bpy.data.objects.get("GRP_Static") is None:
    errors.append("GRP_Static is missing")
if not bodies:
    errors.append("no BODY_ nodes")

if errors:
    print("EXPORT FAILED:\n  " + "\n  ".join(errors))
    raise SystemExit(1)


# ----------------------------------------------------------------- export
def select(pred):
    bpy.ops.object.select_all(action="DESELECT")
    for ob in objects:
        ob.hide_set(False)
        ob.hide_viewport = False
        if pred(ob):
            ob.select_set(True)


def export(path):
    bpy.ops.export_scene.gltf(
        filepath=path, export_format="GLB", use_selection=True, export_yup=True, export_apply=True,
        export_extras=True, export_cameras=False, export_lights=False, export_animations=False,
        export_materials="EXPORT",
    )


# make sure collections are visible so their objects can be selected
for layer_coll in bpy.context.view_layer.layer_collection.children:
    layer_coll.exclude = False
    layer_coll.hide_viewport = False

visual = os.path.join(OUT, "scene.glb")
collision = os.path.join(OUT, "collision.glb")
select(lambda o: o.name.startswith(("GRP_", "BODY_", "VIS_", "TPL_")))
export(visual)
select(lambda o: o.name.startswith(("GRP_Static", "BODY_", "COL_", "JNT_", "SITE_", "TPL_")))
export(collision)


# --------------------------------------------------------------- manifest
def r(values, n=9):
    return [round(float(v), n) for v in values]


def children_of(body_node, prefix):
    return sorted(o.name for o in objects if o.name.startswith(prefix) and owner(o) is body_node)


static = bpy.data.objects["GRP_Static"]
manifest = {
    "format_version": 1,
    "scene": {
        "name": scene_root["scene_name"],
        "version": int(scene_root["scene_version"]),
        "layout_version": int(scene_root.get("layout_version", 0)),
    },
    "units": "m",
    "coordinates": {
        "physics": "MuJoCo world: right-handed, Z-up (X right, Y into the cabinet); quaternions w,x,y,z",
        "gltf": "glTF / Three.js: right-handed, Y-up; quaternions x,y,z,w",
        "vector_physics_to_gltf": "(x, y, z) -> (x, z, -y)",
        "rotation_physics_to_gltf": "R_gl = C R_mj C^-1 with C = -90 deg about X; quaternion axis mapped like a vector",
        "glb_axis_conversion": "applied once by the Blender glTF exporter (export_yup)",
    },
    "assets": {"visual": "scene.glb", "collision": "collision.glb"},
    "static_node": "GRP_Static",
    "static_visual_nodes": children_of(static, "VIS_"),
    "bodies": [
        {
            "id": b,
            "node": node.name,
            "origin_offset": [0.0, 0.0, 0.0],
            "initial_pos": r(node.matrix_world.translation),
            "initial_quat_wxyz": r(node.matrix_world.to_quaternion()),
            "visual_nodes": children_of(node, "VIS_"),
            "collision_nodes": children_of(node, "COL_"),
            **({"kind": node["mj_kind"]} if node.get("mj_kind") else {}),
        }
        for b, node in sorted(bodies.items())
    ],
    "collision_geoms": [
        {"node": ob.name, "geom": g, "type": ob["mj_type"], "size": r(ob["mj_size"]),
         "body": owner(ob)["mj_body"] if owner(ob).name.startswith("BODY_") else "world"}
        for g, ob in sorted(geoms.items()) if not owner(ob).name.startswith("TPL_")
    ],
    # plush kinds the client can clone for a plush dropped in at run time
    "prize_templates": [
        {
            "kind": kind,
            "node": node.name,
            "visual_nodes": children_of(node, "VIS_"),
            "collision": [
                {"node": ob.name, "geom": ob["mj_geom"], "type": ob["mj_type"], "size": r(ob["mj_size"]),
                 "pos": r(ob.matrix_local.translation),
                 "quat_wxyz": r(ob.matrix_local.to_quaternion())}
                for ob in sorted(objects, key=lambda o: o.name)
                if ob.name.startswith("COL_") and owner(ob) is node
            ],
        }
        for kind, node in sorted(templates.items())
    ],
    "stretch": [
        {"node": ob.name, "from_body": owner(ob)["mj_body"], "to_body": ob["stretch_to_body"],
         "axis": "-Z of the from_body frame", "unit_length": 1.0}
        for ob in objects if ob.get("stretch_to_body")
    ],
    "static_follow": [
        {"node": ob.name, "geom": ob["follows_geom"]}
        for ob in sorted(objects, key=lambda o: o.name) if ob.get("follows_geom")
    ],
    "sites": [
        {"node": ob.name, "kind": ob.get("kind", ""), "center": r(ob.matrix_world.translation),
         "half_size": r(ob.scale)}
        for ob in objects if ob.name.startswith("SITE_")
    ],
    "generator": {"blender": bpy.app.version_string, "script": "blender/export_scene.py"},
}
with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as fh:
    json.dump(manifest, fh, indent=1)
    fh.write("\n")

missing = [p for p in (visual, collision, os.path.join(OUT, "manifest.json")) if not os.path.getsize(p)]
if missing:
    print(f"EXPORT FAILED: empty output {missing}")
    raise SystemExit(1)
print(f"exported {OUT}: {len(bodies)} bodies, {len(manifest['collision_geoms'])} collision geoms, "
      f"{len(templates)} plush templates")
