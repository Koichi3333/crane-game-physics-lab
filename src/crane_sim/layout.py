"""Export the compiled physics model as a layout JSON for the Blender scene builder.

The physics model is the source of truth for every collision shape, joint and
body origin. Blender reads this file to place ``COL_``/``JNT_``/``SITE_``
objects exactly where MuJoCo has them, and builds the decorative ``VIS_``
geometry around them. Blender's bundled Python has no PyYAML or MuJoCo, so
everything it needs is in this file.

All poses are in the MuJoCo world frame (Z-up, metres, quaternions wxyz) for
the scenario's initial state (claw at home, fingers at rest).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import mujoco

from . import plush
from .physics import PhysicsWorld
from .scenario import Scenario

LAYOUT_VERSION = 1

GEOM_TYPES = {
    mujoco.mjtGeom.mjGEOM_PLANE: "plane",
    mujoco.mjtGeom.mjGEOM_SPHERE: "sphere",
    mujoco.mjtGeom.mjGEOM_CAPSULE: "capsule",
    mujoco.mjtGeom.mjGEOM_CYLINDER: "cylinder",
    mujoco.mjtGeom.mjGEOM_BOX: "box",
}
JOINT_TYPES = {
    mujoco.mjtJoint.mjJNT_FREE: "free",
    mujoco.mjtJoint.mjJNT_SLIDE: "slide",
    mujoco.mjtJoint.mjJNT_HINGE: "hinge",
}

#: bodies whose pose the renderer must update every frame
MOVING_BODIES = ("carriage_x", "carriage_y", "claw_head", "finger_1", "finger_2", "finger_3")


def _r(values, n: int = 9) -> list[float]:
    return [round(float(v), n) for v in values]


def _geom_entry(m: mujoco.MjModel, g: int) -> dict[str, Any]:
    gtype = GEOM_TYPES.get(int(m.geom_type[g]))
    gname = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g) or ""
    if gtype is None:
        raise ValueError(f"unsupported geom type {m.geom_type[g]} for {gname}")
    return {
        "name": gname,
        "type": gtype,
        "size": _r(m.geom_size[g]),
        "pos": _r(m.geom_pos[g]),
        "quat_wxyz": _r(m.geom_quat[g]),
        "rgba": _r(m.geom_rgba[g], 4),
        "collides": bool(m.geom_contype[g] or m.geom_conaffinity[g]),
    }


def plush_templates() -> dict[str, Any]:
    """Every plush kind at the origin of its own body frame.

    The client clones these to show a plush dropped into the machine at run
    time (it is not in the stage's exported scene). Geoms come from a
    compiled model, so sizes and poses are MuJoCo's.
    """
    out = {}
    for k in plush.KINDS.values():
        prefix = f"TPL_{k.name}"
        geoms = "".join(plush.geom_xml(k, prefix, k.mass, "1 0.005 0.0001", "1 1 1 1"))
        m = mujoco.MjModel.from_xml_string(
            '<mujoco><default><default class="col"><geom/></default></default>'
            f'<worldbody><body name="{prefix}"><freejoint/>{geoms}</body></worldbody></mujoco>'
        )
        out[k.name] = {
            "label": k.label,
            "description": k.description,
            "node": prefix,
            "geoms": [_geom_entry(m, g) for g in range(m.ngeom)],
            "parts": [{"name": p.name, "type": p.type, "radius": p.radius, "p0": list(p.p0), "p1": list(p.p1)}
                      for p in k.parts],
        }
    return out


def build_layout(scenario: Scenario) -> dict[str, Any]:
    world = PhysicsWorld(scenario)
    m, d = world.model, world.data

    def name(obj: mujoco.mjtObj, i: int) -> str:
        return mujoco.mj_id2name(m, obj, i) or ""

    bodies = []
    for b in range(m.nbody):
        bname = name(mujoco.mjtObj.mjOBJ_BODY, b) or "world"
        geoms = [_geom_entry(m, g) for g in range(m.body_geomadr[b], m.body_geomadr[b] + m.body_geomnum[b])]
        joints = []
        for j in range(m.body_jntadr[b], m.body_jntadr[b] + m.body_jntnum[b]) if m.body_jntnum[b] else []:
            joints.append({
                "name": name(mujoco.mjtObj.mjOBJ_JOINT, j),
                "type": JOINT_TYPES[int(m.jnt_type[j])],
                "pos": _r(m.jnt_pos[j]),
                "axis": _r(m.jnt_axis[j]),
                "range": _r(m.jnt_range[j]) if m.jnt_limited[j] else None,
            })
        sites = [
            {"name": name(mujoco.mjtObj.mjOBJ_SITE, s), "pos": _r(m.site_pos[s]), "size": _r(m.site_size[s]),
             "quat_wxyz": _r(m.site_quat[s])}
            for s in range(m.nsite) if m.site_bodyid[s] == b
        ]
        bodies.append({
            "name": bname,
            "parent": name(mujoco.mjtObj.mjOBJ_BODY, int(m.body_parentid[b])) or "world" if b else None,
            "moving": bname in MOVING_BODIES or bname in world.prize_ids,
            "world_pos": _r(d.xpos[b]),
            "world_quat_wxyz": _r(d.xquat[b]),
            "geoms": geoms,
            "joints": joints,
            "sites": sites,
        })
    return {
        "layout_version": LAYOUT_VERSION,
        "scene": {"name": scenario.name, "version": scenario.version, "stage": scenario.stage},
        "units": "m",
        "frame": "MuJoCo world, right-handed Z-up, quaternions wxyz",
        "mujoco_version": mujoco.__version__,
        "scenario": scenario.to_dict(),
        "bodies": bodies,
        "prizes": [p.id for p in scenario.prizes],
        "prize_kinds": {p.id: p.kind for p in scenario.prizes if p.shape == "plush"},
        "plush_templates": plush_templates(),
    }


def write_layout(scenario: Scenario, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_layout(scenario), indent=1), encoding="utf-8")
    return path
