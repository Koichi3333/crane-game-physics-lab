"""Plush prizes: rigid clusters of spheres and capsules (spec §3, first approximation).

A plush toy is one free body made of several collision primitives (body,
head, ears, arms, legs). Each part carries a share of the mass, so the centre
of mass and the inertia follow the shape: a big, bean-filled head makes a
plush top-heavy. MuJoCo computes the mass properties from the parts
(:func:`mass_properties`), and the model builder writes them out as an
explicit ``<inertial>``.

Three kinds are defined:

* ``bear``: a round, sitting bear with a wide body and a low centre of mass.
* ``bunny``: a slim bunny with a heavy head and long ears. The fingers find
  little to hold below the head, it tips easily, and its smooth fabric has
  less friction (``friction_scale``).
* ``panda``: a big, round, heavy panda. The hooks close around a wide belly.

All three are heavy for the claw's finite finger torque, so a plush often
comes up in the claw and then slips out under its own weight (D20).

The body frame origin is the centre of the main body part; +Z is up when the
plush sits upright, and its face looks toward -Y (the player).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

Vec3 = tuple[float, float, float]


@dataclass(frozen=True)
class Part:
    name: str
    type: str  # "sphere" or "capsule"
    radius: float
    #: sphere: centre; capsule: first end point (body frame)
    p0: Vec3
    #: capsule: second end point (unused for spheres)
    p1: Vec3 = (0.0, 0.0, 0.0)
    #: relative density (stuffing vs bean-filled parts)
    density: float = 1.0


@dataclass(frozen=True)
class PlushKind:
    name: str
    label: str
    parts: tuple[Part, ...]
    #: total mass used when a scenario does not override it (kg)
    mass: float
    #: multiplies the scenario's friction for this plush (fabric)
    friction_scale: float
    description: str
    #: rolling resistance of the soft fabric (m): a plush flattens where it
    #: touches the deck or another plush, and this resists rolling, so plush
    #: can rest on each other in a heap (D20). Rigid parts alone roll like balls.
    rolling: float = 0.020


def _mirror(name: str, type_: str, r: float, p0: Vec3, p1: Vec3 = (0.0, 0.0, 0.0), density: float = 1.0):
    """A left/right pair of parts (x mirrored)."""
    return tuple(
        Part(f"{name}_{side}", type_, r, (s * p0[0], p0[1], p0[2]), (s * p1[0], p1[1], p1[2]), density)
        for side, s in (("l", -1.0), ("r", 1.0))
    )


BEAR = PlushKind(
    name="bear",
    label="Bear",
    parts=(
        Part("body", "sphere", 0.044, (0.0, 0.0, 0.0)),
        Part("head", "sphere", 0.036, (0.0, -0.004, 0.066)),
        *_mirror("ear", "sphere", 0.013, (0.026, 0.0, 0.096)),
        *_mirror("arm", "capsule", 0.013, (0.034, -0.012, 0.016), (0.050, -0.030, -0.012)),
        # legs and tail reach the same height as the bottom of the body: it sits
        *_mirror("leg", "capsule", 0.016, (0.022, -0.020, -0.028), (0.026, -0.052, -0.028)),
        Part("tail", "sphere", 0.012, (0.0, 0.036, -0.032)),
    ),
    mass=0.16,
    friction_scale=1.0,
    description="Round sitting bear: wide body, low centre of mass.",
)

BUNNY = PlushKind(
    name="bunny",
    label="Bunny",
    parts=(
        Part("body", "capsule", 0.030, (0.0, 0.0, -0.012), (0.0, 0.0, 0.022)),
        # bean-filled head: most of the mass sits high up
        Part("head", "sphere", 0.038, (0.0, 0.0, 0.088), density=3.0),
        *_mirror("ear", "capsule", 0.010, (0.014, 0.004, 0.116), (0.024, 0.010, 0.150)),
        *_mirror("foot", "sphere", 0.015, (0.018, -0.024, -0.027)),
        Part("tail", "sphere", 0.014, (0.0, 0.030, -0.028)),
    ),
    mass=0.22,
    friction_scale=0.50,
    description="Slim bunny with a heavy head, long ears and smooth fabric: top-heavy and slippery.",
)

PANDA = PlushKind(
    name="panda",
    label="Panda",
    parts=(
        # bigger and rounder than the bear: the hooks find little under its belly
        Part("body", "sphere", 0.050, (0.0, 0.0, 0.0)),
        Part("head", "sphere", 0.042, (0.0, -0.006, 0.074)),
        *_mirror("ear", "sphere", 0.014, (0.031, 0.0, 0.107)),
        *_mirror("arm", "capsule", 0.016, (0.040, -0.014, 0.022), (0.054, -0.034, -0.008)),
        # legs and tail reach the same height as the bottom of the body: it sits
        *_mirror("leg", "capsule", 0.019, (0.026, -0.024, -0.031), (0.030, -0.058, -0.031)),
        Part("tail", "sphere", 0.012, (0.0, 0.042, -0.038)),
    ),
    mass=0.25,
    friction_scale=1.0,
    description="Big, round, heavy panda: its weight often pulls it out of the claw.",
)

KINDS: dict[str, PlushKind] = {k.name: k for k in (BEAR, BUNNY, PANDA)}


def kind(name: str) -> PlushKind:
    try:
        return KINDS[name]
    except KeyError:
        raise ValueError(f"unknown plush kind {name!r} (known: {sorted(KINDS)})") from None


def part_volume(p: Part) -> float:
    sphere = 4.0 / 3.0 * math.pi * p.radius**3
    if p.type == "sphere":
        return sphere
    length = float(np.linalg.norm(np.subtract(p.p1, p.p0)))
    return sphere + math.pi * p.radius**2 * length


def part_masses(k: PlushKind, total: float) -> list[float]:
    """Mass of each part, proportional to volume x relative density."""
    w = [part_volume(p) * p.density for p in k.parts]
    s = sum(w)
    return [total * x / s for x in w]


def bounds(k: PlushKind) -> tuple[np.ndarray, np.ndarray]:
    """Axis-aligned bounding box of the parts in the body frame (lo, hi)."""
    pts = []
    for p in k.parts:
        for c in ([p.p0] if p.type == "sphere" else [p.p0, p.p1]):
            pts.append(np.asarray(c) - p.radius)
            pts.append(np.asarray(c) + p.radius)
    arr = np.array(pts)
    return arr.min(axis=0), arr.max(axis=0)


def rest_height(k: PlushKind) -> float:
    """Height of the body origin above a flat surface the plush sits on upright."""
    return float(-bounds(k)[0][2])


def bounding_radius(k: PlushKind) -> float:
    """Radius of a sphere around the body origin that contains every part."""
    r = 0.0
    for p in k.parts:
        for c in ([p.p0] if p.type == "sphere" else [p.p0, p.p1]):
            r = max(r, float(np.linalg.norm(c)) + p.radius)
    return r


def footprint_radius(k: PlushKind) -> float:
    """Horizontal radius around the body origin that contains every part (any yaw)."""
    r = 0.0
    for p in k.parts:
        for c in ([p.p0] if p.type == "sphere" else [p.p0, p.p1]):
            r = max(r, math.hypot(c[0], c[1]) + p.radius)
    return r


def geom_xml(k: PlushKind, prefix: str, total_mass: float, friction: str, rgba: str,
             with_mass: bool = True, condim: int | None = None) -> list[str]:
    """``<geom>`` elements of one plush. Geom names are ``{prefix}_col_{part}``."""
    out = []
    cd = f' condim="{condim}"' if condim else ""
    for p, m in zip(k.parts, part_masses(k, total_mass)):
        name = f"{prefix}_col_{p.name}"
        if p.type == "sphere":
            shape = f'type="sphere" size="{p.radius:.9g}" pos="{" ".join(f"{v:.9g}" for v in p.p0)}"'
        else:
            ft = " ".join(f"{v:.9g}" for v in (*p.p0, *p.p1))
            shape = f'type="capsule" size="{p.radius:.9g}" fromto="{ft}"'
        mass = f' mass="{m:.9g}"' if with_mass else ' mass="0"'
        out.append(f'<geom name="{name}" class="col" {shape}{mass}{cd} friction="{friction}" rgba="{rgba}"/>')
    return out


@lru_cache(maxsize=32)
def mass_properties(kind_name: str, total_mass: float) -> dict[str, tuple[float, ...]]:
    """Centre of mass, principal inertia and its frame, computed by MuJoCo from the parts."""
    import mujoco  # local import: plush.py is also read by tools without MuJoCo

    k = kind(kind_name)
    geoms = "".join(geom_xml(k, "p", total_mass, "1 0.005 0.0001", "1 1 1 1"))
    xml = (
        '<mujoco><default><default class="col"><geom/></default></default>'
        f'<worldbody><body name="p"><freejoint/>{geoms}</body></worldbody></mujoco>'
    )
    m = mujoco.MjModel.from_xml_string(xml)
    return {
        "mass": (float(m.body_mass[1]),),
        "ipos": tuple(float(v) for v in m.body_ipos[1]),
        "iquat": tuple(float(v) for v in m.body_iquat[1]),
        "inertia": tuple(float(v) for v in m.body_inertia[1]),
    }
