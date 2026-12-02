"""Generate the MJCF model for a scenario.

Design rules from the specification (§2) that this file enforces:

* X/Y gantry and Z lift are slide joints; the three fingers are independent
  hinge joints at azimuth 0°/120°/240° whose axes are tangential, each with
  its own finite-torque actuator (``forcerange = ±max_torque``).
* The lift is modelled as a winch: its actuator can only pull up
  (``forcerange = [0, F]``), so when the claw lands on a prize the "cable"
  goes slack and the claw rests on it with its own weight.
* Prizes are free bodies with explicit mass, inertia and centre of mass.
  They are never welded, re-parented or teleported.
* Every body has an explicit ``<inertial>``; visual-only geoms have
  ``contype=conaffinity=0`` and no mass, so nothing is counted twice.
* Friction is set per contact pair (prize-bar, prize-claw, prize-floor,
  prize-wall).  Dynamic contacts between a prize and the world/claw are
  excluded and replaced by explicit ``<pair>`` elements carrying the
  scenario's friction values.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from xml.sax.saxutils import quoteattr

import numpy as np

from . import plush
from .scenario import Prize, Scenario

PLUSH_RGBA = {"bear": "0.72 0.5 0.32 1", "bunny": "0.97 0.78 0.85 1", "panda": "0.95 0.95 0.93 1"}

FINGER_AZIMUTHS_DEG = (0.0, 120.0, 240.0)
N_FINGERS = 3


@dataclass
class GeomGroups:
    """Names of collision geoms grouped by role, used for friction pairs."""

    floor: list[str] = field(default_factory=list)
    walls: list[str] = field(default_factory=list)
    bars: list[str] = field(default_factory=list)
    claw: list[str] = field(default_factory=list)


def _f(*values: float) -> str:
    return " ".join(f"{v:.9g}" for v in values)


def euler_xyz_deg_to_quat(euler_deg: tuple[float, float, float]) -> np.ndarray:
    """Extrinsic X-then-Y-then-Z rotation (degrees) -> MuJoCo quaternion (w, x, y, z)."""
    rx, ry, rz = (math.radians(a) for a in euler_deg)

    def axis_quat(axis: int, angle: float) -> np.ndarray:
        q = np.zeros(4)
        q[0] = math.cos(angle / 2)
        q[1 + axis] = math.sin(angle / 2)
        return q

    q = quat_mul(axis_quat(2, rz), quat_mul(axis_quat(1, ry), axis_quat(0, rx)))
    return q / np.linalg.norm(q)


def quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array(
        [
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        ]
    )


def prize_inertia(prize: Prize) -> tuple[float, float, float]:
    """Diagonal inertia of a uniform solid (about its centre)."""
    m = prize.mass
    if prize.shape == "box":
        x, y, z = prize.size
        return (m * (y * y + z * z) / 12, m * (x * x + z * z) / 12, m * (x * x + y * y) / 12)
    if prize.shape == "cylinder":
        r, h = prize.size[0] / 2, prize.size[2]
        side = m * (3 * r * r + h * h) / 12
        return (side, side, m * r * r / 2)
    r = prize.size[0] / 2
    i = 2 * m * r * r / 5
    return (i, i, i)


def _prize_geom(prize: Prize, friction: str) -> str:
    """Collision geom of a prize; ``friction`` only applies to prize-prize contacts."""
    name = quoteattr(f"{prize.id}_col") + f' friction="{friction}"'
    if prize.shape == "box":
        size = _f(*(s / 2 for s in prize.size))
        return f'<geom name={name} class="col" type="box" size="{size}" rgba="0.85 0.62 0.32 1"/>'
    if prize.shape == "cylinder":
        size = _f(prize.size[0] / 2, prize.size[2] / 2)
        return f'<geom name={name} class="col" type="cylinder" size="{size}" rgba="0.95 0.55 0.65 1"/>'
    size = _f(prize.size[0] / 2)
    return f'<geom name={name} class="col" type="sphere" size="{size}" rgba="0.95 0.75 0.3 1"/>'


def prize_geom_names(prize: Prize) -> list[str]:
    """Collision geom names of a prize (one for simple shapes, one per part for a plush)."""
    if prize.shape == "plush":
        return [f"{prize.id}_col_{p.name}" for p in plush.kind(prize.kind).parts]
    return [f"{prize.id}_col"]


def _prize_body_xml(p: Prize, friction: str) -> str:
    """Inertial and geoms of one prize body."""
    if p.shape != "plush":
        return (
            f'<inertial pos="{_f(*p.com_offset)}" mass="{_f(p.mass)}" diaginertia="{_f(*prize_inertia(p))}"/>\n'
            f"      {_prize_geom(p, friction)}\n"
            f'      <site name={quoteattr("SITE_" + p.id + "_com")} pos="{_f(*p.com_offset)}" size="0.006" '
            f'group="4" rgba="0.8 0.2 0.2 1"/>'
        )
    k = plush.kind(p.kind)
    mp = plush.mass_properties(p.kind, p.mass)
    com = [a + b for a, b in zip(mp["ipos"], p.com_offset)]
    # the explicit inertial is what MuJoCo computed from the part masses; the
    # geoms themselves carry no mass, so nothing is counted twice
    # plush-to-plush contacts: fabric rolling resistance needs condim 6 (D20)
    fr = friction.split()
    friction = " ".join([fr[0], fr[1], _f(k.rolling)])
    geoms = plush.geom_xml(k, p.id, p.mass, friction, PLUSH_RGBA[k.name], with_mass=False, condim=6)
    return (
        f'<inertial pos="{_f(*com)}" quat="{_f(*mp["iquat"])}" mass="{_f(p.mass)}" '
        f'diaginertia="{_f(*mp["inertia"])}"/>\n      '
        + "\n      ".join(geoms)
        + f'\n      <site name={quoteattr("SITE_" + p.id + "_com")} pos="{_f(*com)}" size="0.006" '
        f'group="4" rgba="0.8 0.2 0.2 1"/>'
    )


def build_mjcf(scenario: Scenario) -> str:
    s = scenario
    c = s.claw
    cab = s.cabinet
    groups = GeomGroups()
    world: list[str] = []

    hw, hd, t = cab.width / 2, cab.depth / 2, cab.wall_thickness
    # ---------------------------------------------------------------- cabinet
    world.append(
        f'<geom name="floor" class="col" type="plane" size="{_f(hw, hd, 0.01)}" '
        f'material="floor_mat" friction="{_f(cab.wall_friction)}"/>'
    )
    groups.floor.append("floor")
    walls = {
        "wall_front": ((0, -hd - t / 2, cab.height / 2), (hw + t, t / 2, cab.height / 2)),
        "wall_back": ((0, hd + t / 2, cab.height / 2), (hw + t, t / 2, cab.height / 2)),
        "wall_left": ((-hw - t / 2, 0, cab.height / 2), (t / 2, hd, cab.height / 2)),
        "wall_right": ((hw + t / 2, 0, cab.height / 2), (t / 2, hd, cab.height / 2)),
    }
    for name, (pos, size) in walls.items():
        world.append(
            f'<geom name="{name}" class="col" type="box" pos="{_f(*pos)}" size="{_f(*size)}" '
            f'rgba="0.8 0.9 1 0.08" friction="{_f(cab.wall_friction)}"/>'
        )
        groups.walls.append(name)

    # ------------------------------------------------------------------ stage
    if s.stage == "bridge":
        b = s.bars
        r = b.diameter / 2
        by = s.bar_y
        half_len = b.length / 2
        for name, y in (("bar_front", -by), ("bar_back", by)):
            world.append(
                f'<geom name="{name}" class="col" type="capsule" '
                f'fromto="{_f(-half_len, y, b.height, half_len, y, b.height)}" size="{_f(r)}" '
                f'rgba="0.95 0.6 0.75 1" friction="{_f(c.friction)}"/>'
            )
            groups.bars.append(name)
        stand_h = b.height + r + 0.03
        stand_half_x = 0.02
        for name, sx in (("stand_left", -1), ("stand_right", 1)):
            x = sx * (half_len + stand_half_x - r)
            world.append(
                f'<geom name="{name}" class="col" type="box" pos="{_f(x, 0, stand_h / 2)}" '
                f'size="{_f(stand_half_x, b.stand_width / 2, stand_h / 2)}" rgba="0.96 0.96 0.97 1" '
                f'friction="{_f(cab.wall_friction)}"/>'
            )
            groups.walls.append(name)
    else:
        d = s.deck
        (cx0, cx1), (cy0, cy1) = d.chute_x, d.chute_y
        th = 0.01
        z = d.height - th
        pieces = {
            # everything to the right of the chute
            "deck_main": ((cx1, hw), (-hd, hd)),
            # behind the chute
            "deck_back": ((-hw, cx1), (cy1, hd)),
        }
        if cx0 > -hw + 1e-6:
            pieces["deck_left"] = ((-hw, cx0), (-hd, cy1))
        if cy0 > -hd + 1e-6:
            pieces["deck_front"] = ((cx0, cx1), (-hd, cy0))
        for name, ((x0, x1), (y0, y1)) in pieces.items():
            world.append(
                f'<geom name="{name}" class="col" type="box" '
                f'pos="{_f((x0 + x1) / 2, (y0 + y1) / 2, z)}" size="{_f((x1 - x0) / 2, (y1 - y0) / 2, th)}" '
                f'rgba="0.97 0.97 0.98 1" friction="{_f(cab.wall_friction)}"/>'
            )
            groups.floor.append(name)
        # chute walls below the deck so a dropped prize stays in the exit
        wt, hz = 0.005, (d.height - 2 * th) / 2
        chute_walls = {}
        if cx1 < hw - 1e-6:
            chute_walls["chute_wall_x"] = ((cx1 + wt, (cy0 + cy1) / 2), (wt, (cy1 - cy0) / 2))
        if cx0 > -hw + 1e-6:
            chute_walls["chute_wall_x0"] = ((cx0 - wt, (cy0 + cy1) / 2), (wt, (cy1 - cy0) / 2))
        if cy1 < hd - 1e-6:
            chute_walls["chute_wall_y"] = (((cx0 + cx1) / 2, cy1 + wt), ((cx1 - cx0) / 2 + 2 * wt, wt))
        if cy0 > -hd + 1e-6:
            chute_walls["chute_wall_y0"] = (((cx0 + cx1) / 2, cy0 - wt), ((cx1 - cx0) / 2 + 2 * wt, wt))
        for name, ((px, py), (sx, sy)) in chute_walls.items():
            world.append(
                f'<geom name="{name}" class="col" type="box" pos="{_f(px, py, hz)}" '
                f'size="{_f(sx, sy, hz)}" rgba="0.93 0.6 0.75 0.6" friction="{_f(cab.wall_friction)}"/>'
            )
            groups.walls.append(name)

    dz = s.drop_zone
    world.append(
        f'<site name="SITE_DropZone" type="box" group="4" rgba="0.2 0.8 0.4 0.15" '
        f'pos="{_f((dz.x[0] + dz.x[1]) / 2, (dz.y[0] + dz.y[1]) / 2, dz.z_boundary / 2)}" '
        f'size="{_f((dz.x[1] - dz.x[0]) / 2, (dz.y[1] - dz.y[0]) / 2, dz.z_boundary / 2)}"/>'
    )

    # ------------------------------------------------------------------- claw
    fingers: list[str] = []
    lo, hi = c.angle_range
    L = c.finger_length
    tx, tz = c.tip_offset
    fm = c.finger_mass
    # slender-rod inertia about the finger centre (link + hook approximated)
    i_rod = fm * L * L / 12 + fm * c.finger_radius**2 / 4
    i_axis = fm * c.finger_radius**2 / 2
    for i, az_deg in enumerate(FINGER_AZIMUTHS_DEG, start=1):
        az = math.radians(az_deg)
        px, py = c.pivot_radius * math.cos(az), c.pivot_radius * math.sin(az)
        link, tip = f"finger_{i}_link", f"finger_{i}_tip"
        groups.claw += [link, tip]
        fingers.append(
            f"""
        <body name="finger_{i}" pos="{_f(px, py, -c.hub_half_height)}" euler="0 0 {az:.9g}">
          <joint name="finger_{i}_hinge" type="hinge" axis="0 1 0" range="{_f(lo, hi)}"
                 damping="{_f(c.finger_damping)}" armature="{_f(c.finger_armature)}"/>
          <inertial pos="{_f(-tx / 3, 0, -L / 2 - tz / 3)}" mass="{_f(fm)}" diaginertia="{_f(i_rod, i_rod, i_axis)}"/>
          <geom name="{link}" class="col" type="capsule" fromto="{_f(0, 0, 0, 0, 0, -L)}"
                size="{_f(c.finger_radius)}" material="metal" friction="{_f(c.friction)}"/>
          <geom name="{tip}" class="col" type="capsule" fromto="{_f(0, 0, -L, -tx, 0, -L - tz)}"
                size="{_f(c.tip_radius)}" rgba="0.3 0.3 0.33 1" friction="{_f(c.friction)}"/>
        </body>"""
        )
    groups.claw.append("claw_hub")

    hub_i = c.hub_mass * (3 * c.hub_radius**2 + (2 * c.hub_half_height) ** 2) / 12
    carriage = f"""
    <body name="carriage_x" pos="{_f(0, 0, c.top_z)}">
      <joint name="gantry_x" type="slide" axis="1 0 0" range="{_f(*c.x_range)}"/>
      <inertial pos="0 0 0" mass="{_f(c.carriage_x_mass)}" diaginertia="0.01 0.01 0.01"/>
      <geom name="VIS_rail_x" class="vis" type="box" pos="0 0 0.04" size="{_f(0.015, hd, 0.01)}" material="metal"/>
      <body name="carriage_y">
        <joint name="gantry_y" type="slide" axis="0 1 0" range="{_f(*c.y_range)}"/>
        <inertial pos="0 0 0" mass="{_f(c.carriage_y_mass)}" diaginertia="0.005 0.005 0.005"/>
        <geom name="VIS_carriage" class="vis" type="box" pos="0 0 0.03" size="0.05 0.04 0.02" rgba="0.95 0.95 0.96 1"/>
        <body name="claw_head">
          <joint name="lift" type="slide" axis="0 0 1" range="{_f(-c.lift_travel, 0)}" damping="{_f(c.lift_damping)}"/>
          <inertial pos="0 0 0" mass="{_f(c.hub_mass)}" diaginertia="{_f(hub_i, hub_i, c.hub_mass * c.hub_radius**2 / 2)}"/>
          <geom name="claw_hub" class="col" type="cylinder" size="{_f(c.hub_radius, c.hub_half_height)}"
                rgba="0.97 0.97 0.98 1" friction="{_f(c.friction)}"/>
          <geom name="VIS_claw_band" class="vis" type="cylinder" pos="0 0 0.006"
                size="{_f(c.hub_radius + 0.001, 0.004)}" rgba="0.93 0.4 0.65 1"/>
          <geom name="VIS_claw_rod" class="vis" type="cylinder" pos="0 0 {_f(c.lift_travel / 2 + c.hub_half_height)}"
                size="{_f(0.008, c.lift_travel / 2)}" material="metal"/>
          <site name="SITE_ClawTip" pos="0 0 {_f(-c.hub_half_height - L - tz)}" size="0.004" group="4"/>{''.join(fingers)}
        </body>
      </body>
    </body>"""

    # ----------------------------------------------------------------- prizes
    fr = s.friction
    multi_prize_friction = _f(fr.prize_prize, fr.torsional, fr.rolling)
    prizes: list[str] = []
    for p in s.prizes:
        quat = euler_xyz_deg_to_quat(p.euler_deg)
        prizes.append(
            f"""
    <body name={quoteattr(p.id)} pos="{_f(*p.pos)}" quat="{_f(*quat)}">
      <freejoint name={quoteattr(p.id + '_free')}/>
      {_prize_body_xml(p, multi_prize_friction)}
    </body>"""
        )

    # --------------------------------------------------------------- contacts
    contacts: list[str] = []
    claw_bodies = ["claw_head"] + [f"finger_{i}" for i in range(1, N_FINGERS + 1)]
    for p in s.prizes:
        is_plush = p.shape == "plush"
        scale = plush.kind(p.kind).friction_scale if is_plush else 1.0
        # a plush resists rolling on the deck, walls and bars (soft fabric, D20);
        # against the claw it keeps the plain torsional pair (D03)
        roll = plush.kind(p.kind).rolling if is_plush else 0.0
        for body in ["world", *claw_bodies]:
            contacts.append(f'<exclude body1={quoteattr(p.id)} body2="{body}"/>')
        names_ = prize_geom_names(p)
        for pg in names_:
            tag = p.id if len(names_) == 1 else pg
            for role, names, mu in (
                ("floor", groups.floor, fr.prize_floor),
                ("wall", groups.walls, fr.prize_wall),
                ("bar", groups.bars, fr.prize_bar),
                ("claw", groups.claw, fr.prize_claw),
            ):
                mu = mu * scale
                rolling, condim = (roll, 6) if (roll and role != "claw") else (fr.rolling, 4)
                for g in names:
                    contacts.append(
                        f'<pair name={quoteattr(f"{tag}__{g}")} geom1={quoteattr(pg)} geom2="{g}" condim="{condim}" '
                        f'friction="{_f(mu, mu, fr.torsional, rolling, rolling)}"/>'
                    )

    # -------------------------------------------------------------- actuators
    acts = [
        f'<position name="act_x" joint="gantry_x" kp="{_f(c.xy_kp)}" kv="{_f(c.xy_kv)}" '
        f'ctrlrange="{_f(*c.x_range)}" forcerange="{_f(-c.xy_force_max, c.xy_force_max)}"/>',
        f'<position name="act_y" joint="gantry_y" kp="{_f(c.xy_kp)}" kv="{_f(c.xy_kv)}" '
        f'ctrlrange="{_f(*c.y_range)}" forcerange="{_f(-c.xy_force_max, c.xy_force_max)}"/>',
        # winch: pulls only (forcerange >= 0); commanding below the current
        # height lets the claw rest on whatever is underneath it.
        f'<position name="act_lift" joint="lift" kp="{_f(c.lift_kp)}" kv="{_f(c.lift_kv)}" '
        f'ctrlrange="{_f(-c.lift_travel - 0.05, 0.0)}" forcerange="{_f(0.0, c.lift_force_max)}"/>',
    ]
    for i in range(1, N_FINGERS + 1):
        acts.append(
            f'<position name="finger_{i}_act" joint="finger_{i}_hinge" kp="{_f(c.finger_kp)}" '
            f'kv="{_f(c.finger_kv)}" ctrlrange="{_f(lo, hi)}" '
            f'forcerange="{_f(-c.max_torque, c.max_torque)}"/>'
        )

    ph = s.physics
    nl = "\n    "
    return f"""<mujoco model={quoteattr('crane_physics_lab_' + s.name)}>
  <!-- Generated by crane_sim.model_builder from scenario '{s.name}' v{s.version}. Do not edit by hand. -->
  <compiler angle="radian" autolimits="true"/>
  <option timestep="{_f(ph.timestep)}" gravity="0 0 {_f(-ph.gravity)}" integrator="{ph.integrator}"
          cone="{ph.cone}" impratio="{_f(ph.impratio)}" iterations="{ph.iterations}">
    <flag multiccd="enable"/>
  </option>
  <visual>
    <global offwidth="1280" offheight="720"/>
    <quality shadowsize="2048"/>
  </visual>
  <asset>
    <texture name="grid" type="2d" builtin="checker" width="256" height="256" rgb1="0.92 0.92 0.94" rgb2="0.85 0.85 0.88"/>
    <material name="floor_mat" texture="grid" texrepeat="8 8"/>
    <material name="metal" rgba="0.75 0.76 0.78 1" specular="0.8" shininess="0.6"/>
  </asset>
  <default>
    <default class="col">
      <geom contype="1" conaffinity="1" group="0" condim="3" priority="0"/>
    </default>
    <default class="vis">
      <geom contype="0" conaffinity="0" group="1" mass="0"/>
    </default>
  </default>
  <worldbody>
    <light name="key" pos="0.3 -0.6 1.6" dir="-0.2 0.4 -1" diffuse="0.8 0.8 0.8" castshadow="true"/>
    <light name="fill" pos="-0.5 0.4 1.4" dir="0.3 -0.2 -1" diffuse="0.35 0.35 0.4" castshadow="false"/>
    <camera name="front" pos="0 -1.45 0.62" xyaxes="1 0 0 0 0.18 1"/>
    <camera name="side" pos="1.5 0 0.62" xyaxes="0 1 0 -0.18 0 1"/>
    <camera name="top" pos="0 0 1.9" xyaxes="1 0 0 0 1 0"/>
    {nl.join(world)}
    {carriage}
    {''.join(prizes)}
  </worldbody>
  <contact>
    {nl.join(contacts)}
  </contact>
  <actuator>
    {nl.join(acts)}
  </actuator>
</mujoco>
"""
