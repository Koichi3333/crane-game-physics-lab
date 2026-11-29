"""Scenario definition: every tunable parameter of a stage lives here.

A scenario fully describes a stage (geometry, prizes, friction, claw strength,
timings).  It is loaded from YAML (``scenarios/*.yaml``), validated, and then
turned into an MJCF model by :mod:`crane_sim.model_builder`.  Parameters are
never changed while a play is in progress; changing them means building a new
model at reset time (spec §3 "difficulty design", §5).

All values are SI units (m, kg, s, N, N·m, rad unless the field name says
``_deg``).  World frame: right-handed, Z-up, X to the right, Y away from the
player (into the cabinet).
"""

from __future__ import annotations

import copy
import dataclasses
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, get_args, get_origin, get_type_hints

import yaml

Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]


class ScenarioError(ValueError):
    """Raised for invalid or inconsistent scenario parameters."""


@dataclass
class PhysicsOptions:
    timestep: float = 0.002
    gravity: float = 9.81
    integrator: Literal["implicitfast", "implicit", "Euler", "RK4"] = "implicitfast"
    #: elliptic cones showed ~0.05 mm/s creep of a box resting on the bars (see docs/decisions.md)
    cone: Literal["pyramidal", "elliptic"] = "pyramidal"
    impratio: float = 10.0
    iterations: int = 100
    #: physics steps per control tick (0.002 s * 10 = 50 Hz control loop)
    control_decimation: int = 10


@dataclass
class Cabinet:
    """Inner dimensions of the play field."""

    width: float = 0.80  # X
    depth: float = 0.65  # Y
    height: float = 0.75  # Z
    wall_thickness: float = 0.01
    wall_friction: float = 0.3


@dataclass
class Bars:
    """Bridge stage: two parallel bars running along X."""

    diameter: float = 0.025
    #: clear gap between the inner surfaces of the two bars
    gap: float = 0.13
    #: height of the bar axes
    height: float = 0.32
    length: float = 0.64
    #: width (Y) of the end stands that hold the bars
    stand_width: float = 0.26


@dataclass
class Deck:
    """Flat stage: a raised deck with a prize chute in the front-left corner."""

    height: float = 0.30
    #: chute opening in world XY: (x_min, x_max), (y_min, y_max)
    chute_x: Vec2 = (-0.39, -0.17)
    chute_y: Vec2 = (-0.315, -0.11)


@dataclass
class Prize:
    id: str = "prize_001"
    shape: Literal["box", "cylinder", "sphere", "plush"] = "box"
    #: full dimensions. box: (x, y, z); cylinder: (diameter, diameter, height);
    #: sphere: (diameter, diameter, diameter). Unused for plush (see ``kind``).
    size: Vec3 = (0.22, 0.16, 0.12)
    mass: float = 0.30
    #: centre-of-mass offset from the geometric centre, in the prize frame.
    #: For a plush: a shift of the centre of mass its parts give it.
    com_offset: Vec3 = (0.0, 0.0, 0.0)
    #: initial position of the geometric centre (world); for a plush, the
    #: centre of its main body part
    pos: Vec3 = (0.0, 0.0, 0.0)
    #: initial orientation, extrinsic XYZ Euler angles in degrees
    euler_deg: Vec3 = (0.0, 0.0, 0.0)
    #: plush kind (``crane_sim.plush.KINDS``) when ``shape`` is ``plush``
    kind: str = ""


@dataclass
class Friction:
    """Sliding friction per contact pair (spec §3: set per contact pair)."""

    prize_bar: float = 0.5
    prize_claw: float = 0.5
    prize_floor: float = 0.5
    prize_wall: float = 0.3
    prize_prize: float = 0.5
    #: torsional and rolling friction used for every prize pair
    torsional: float = 0.005
    rolling: float = 0.0001


@dataclass
class Claw:
    """Gantry, lift and the three-finger claw (always three fingers)."""

    #: carriage rail height (claw head at the top of its travel)
    top_z: float = 0.70
    #: downward travel of the lift
    lift_travel: float = 0.36
    x_range: Vec2 = (-0.29, 0.29)
    y_range: Vec2 = (-0.22, 0.22)
    home: Vec2 = (-0.27, -0.20)
    speed_xy: float = 0.15
    speed_z: float = 0.15
    #: gantry acceleration limit (m/s^2); motors ramp instead of jerking
    accel_xy: float = 0.4

    hub_radius: float = 0.05
    hub_half_height: float = 0.025
    #: claw head mass; with the fingers this is the weight resting on a prize
    hub_mass: float = 0.6
    #: radial distance of the finger hinges from the claw axis
    pivot_radius: float = 0.045
    finger_length: float = 0.12
    #: inward hook at the end of each finger: (inward, down)
    tip_offset: Vec2 = (0.030, 0.025)
    finger_radius: float = 0.007
    tip_radius: float = 0.008
    finger_mass: float = 0.03

    #: finger angle convention: 0 = hanging straight down, + = closing (inward)
    angle_open: float = -0.65
    angle_rest: float = 0.0
    angle_close: float = 0.30
    angle_range: Vec2 = (-0.90, 0.30)
    finger_speed: float = 2.0  # rad/s of the commanded angle ramp

    #: maximum torque per finger joint (finite torque, spec §3: 0.15 N·m)
    max_torque: float = 0.15
    finger_kp: float = 1.5
    finger_kv: float = 0.02
    finger_damping: float = 0.005
    finger_armature: float = 0.0002

    #: lift winch: can only pull (cable), so the claw rests on what it touches
    lift_kp: float = 2000.0
    lift_kv: float = 40.0
    lift_damping: float = 10.0
    lift_force_max: float = 25.0
    #: lift tracking error that counts as "the claw is resting on something"
    blocked_error: float = 0.012
    #: after the descent stops, the winch reels in this much so the claw hangs
    #: from the cable again (fingers can close) instead of resting on its tips;
    #: 0 = the claw keeps resting on whatever stopped it
    slack_takeup: float = 0.02

    xy_kp: float = 3000.0
    xy_kv: float = 150.0
    xy_force_max: float = 60.0
    carriage_x_mass: float = 1.0
    carriage_y_mass: float = 0.6

    friction: float = 0.5  # claw vs non-prize geoms (bars, walls)


@dataclass
class Timing:
    aim_timeout: float = 30.0
    #: delay between opening the fingers and starting the descent
    open_delay: float = 0.4
    descend_timeout: float = 6.0
    close_time: float = 1.2
    lift_timeout: float = 6.0
    return_timeout: float = 8.0
    release_time: float = 1.0
    settle_min: float = 0.5
    settle_timeout: float = 5.0
    result_time: float = 1.0
    #: a move input keeps the claw moving this long unless refreshed
    move_hold: float = 0.3
    #: AIM auto-drops after this long without a connected client
    disconnect_grace: float = 60.0


@dataclass
class DropZone:
    """Acquisition volume.  A prize counts only when *all* of it is inside."""

    x: Vec2 = (-0.40, 0.40)
    y: Vec2 = (-0.325, 0.325)
    #: every point of the prize must be below this height
    z_boundary: float = 0.29
    #: XY tolerance for contact penetration (a prize leaning on a wall that
    #: bounds the zone sits a fraction of a millimetre inside the wall)
    xy_tolerance: float = 0.005
    settle_lin_vel: float = 0.03
    settle_ang_vel: float = 0.5
    settle_time: float = 0.3


@dataclass
class Scenario:
    name: str = "bridge"
    version: int = 1
    stage: Literal["bridge", "flat"] = "bridge"
    description: str = ""
    physics: PhysicsOptions = field(default_factory=PhysicsOptions)
    cabinet: Cabinet = field(default_factory=Cabinet)
    bars: Bars = field(default_factory=Bars)
    deck: Deck = field(default_factory=Deck)
    prizes: list[Prize] = field(default_factory=lambda: [Prize()])
    friction: Friction = field(default_factory=Friction)
    claw: Claw = field(default_factory=Claw)
    timing: Timing = field(default_factory=Timing)
    drop_zone: DropZone = field(default_factory=DropZone)

    # ------------------------------------------------------------------ io
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Scenario":
        scenario = _build(cls, data, "scenario")
        scenario.validate()
        return scenario

    @classmethod
    def load(cls, path: str | Path) -> "Scenario":
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        return cls.from_dict(data)

    def to_dict(self) -> dict[str, Any]:
        return _plain(dataclasses.asdict(self))

    def copy(self) -> "Scenario":
        return copy.deepcopy(self)

    def with_overrides(self, overrides: dict[str, Any]) -> "Scenario":
        """Return a new validated scenario with nested overrides applied.

        Example: ``s.with_overrides({"claw": {"max_torque": 0.02}})``.
        Prizes are overridden by index: ``{"prizes": {0: {"mass": 0.5}}}``.
        """
        data = self.to_dict()
        _merge(data, overrides)
        return Scenario.from_dict(data)

    # ------------------------------------------------------------ geometry
    @property
    def bar_y(self) -> float:
        """|y| of each bar axis."""
        return self.bars.gap / 2 + self.bars.diameter / 2

    def validate(self) -> None:
        errors: list[str] = []
        ids = [p.id for p in self.prizes]
        if not self.prizes:
            errors.append("at least one prize is required")
        if len(set(ids)) != len(ids):
            errors.append(f"duplicate prize ids: {ids}")
        for p in self.prizes:
            if p.shape == "plush":
                from .plush import KINDS  # noqa: PLC0415 - avoid an import cycle

                if p.kind not in KINDS:
                    errors.append(f"{p.id}: plush kind {p.kind!r} unknown (known: {sorted(KINDS)})")
                    continue
            elif p.kind:
                errors.append(f"{p.id}: kind is only used with shape plush")
            if not re.fullmatch(r"[A-Za-z0-9_]{1,40}", p.id):
                errors.append(f"{p.id!r}: prize ids use letters, digits and _ (at most 40)")
            if min(p.size) <= 0:
                errors.append(f"{p.id}: size must be positive")
            if not 0.01 <= p.mass <= 5.0:
                errors.append(f"{p.id}: mass {p.mass} kg out of range [0.01, 5]")
            half = _half_extents(p)
            for axis, (off, h) in enumerate(zip(p.com_offset, half)):
                if abs(off) >= h:
                    errors.append(
                        f"{p.id}: com_offset[{axis}]={off} must lie inside the prize (|off| < {h})"
                    )
        c = self.claw
        if c.max_torque <= 0:
            errors.append("claw.max_torque must be positive")
        lo, hi = c.angle_range
        for name in ("angle_open", "angle_rest", "angle_close"):
            v = getattr(c, name)
            if not lo <= v <= hi:
                errors.append(f"claw.{name}={v} outside angle_range {c.angle_range}")
        if not (c.angle_open < c.angle_rest <= c.angle_close):
            errors.append("claw angles must satisfy open < rest <= close")
        for name in ("x_range", "y_range"):
            r = getattr(c, name)
            if r[0] >= r[1]:
                errors.append(f"claw.{name} must be increasing")
        if not (c.x_range[0] <= c.home[0] <= c.x_range[1] and c.y_range[0] <= c.home[1] <= c.y_range[1]):
            errors.append("claw.home must lie inside the gantry range")
        if self.physics.timestep <= 0 or self.physics.control_decimation < 1:
            errors.append("invalid physics timestep / control_decimation")
        for name, value in dataclasses.asdict(self.friction).items():
            if value < 0:
                errors.append(f"friction.{name} must be >= 0")
        if self.stage == "bridge":
            b = self.bars
            if b.gap <= 0 or b.diameter <= 0:
                errors.append("bars.gap and bars.diameter must be positive")
            if b.height + b.diameter / 2 >= c.top_z - 0.15:
                errors.append("bars are too high for the claw")
        if errors:
            raise ScenarioError("; ".join(errors))

    def bridge_passable(self, prize: Prize | None = None) -> dict[str, Any]:
        """Check the spec rule that a physically passable posture exists.

        A box resting across the bars must not fit through flat (its span
        across the bars is wider than the gap) but must fit through in some
        orientation (its smallest dimension is narrower than the gap).
        """
        prize = prize or self.prizes[0]
        dims = sorted(prize.size)
        span = _span_along_y(prize)
        return {
            "gap": self.bars.gap,
            "span_across_bars": span,
            "rests_on_bars": span > self.bars.gap,
            "smallest_dimension": dims[0],
            "passable_orientation_exists": dims[0] < self.bars.gap,
        }


def _span_along_y(p: Prize) -> float:
    """World-Y extent of a box prize in its initial orientation (extrinsic XYZ Euler)."""
    rx, ry, rz = (math.radians(a) for a in p.euler_deg)
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    # second row of R = Rz @ Ry @ Rx
    row_y = (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx)
    return sum(abs(r) * d for r, d in zip(row_y, p.size))


def _half_extents(p: Prize) -> Vec3:
    if p.shape == "plush":
        from .plush import bounds, kind  # noqa: PLC0415

        lo, hi = bounds(kind(p.kind))
        return tuple(float(min(-a, b)) for a, b in zip(lo, hi))  # type: ignore[return-value]
    if p.shape == "box":
        return (p.size[0] / 2, p.size[1] / 2, p.size[2] / 2)
    if p.shape == "cylinder":
        r = p.size[0] / 2
        return (r / math.sqrt(2), r / math.sqrt(2), p.size[2] / 2)
    r = p.size[0] / 2
    return (r / math.sqrt(3),) * 3  # type: ignore[return-value]


# ---------------------------------------------------------------- helpers
def _build(cls: type, data: Any, where: str) -> Any:
    if not isinstance(data, dict):
        raise ScenarioError(f"{where}: expected a mapping, got {type(data).__name__}")
    hints = get_type_hints(cls)
    known = {f.name for f in dataclasses.fields(cls)}
    unknown = set(data) - known
    if unknown:
        raise ScenarioError(f"{where}: unknown keys {sorted(unknown)}")
    kwargs = {}
    for name, value in data.items():
        kwargs[name] = _convert(hints[name], value, f"{where}.{name}")
    return cls(**kwargs)


def _convert(tp: Any, value: Any, where: str) -> Any:
    origin = get_origin(tp)
    if dataclasses.is_dataclass(tp):
        return _build(tp, value, where)
    if origin is list:
        (item_tp,) = get_args(tp)
        if not isinstance(value, list):
            raise ScenarioError(f"{where}: expected a list")
        return [_convert(item_tp, v, f"{where}[{i}]") for i, v in enumerate(value)]
    if origin is tuple:
        args = get_args(tp)
        if not isinstance(value, (list, tuple)) or len(value) != len(args):
            raise ScenarioError(f"{where}: expected {len(args)} numbers")
        return tuple(_convert(a, v, where) for a, v in zip(args, value))
    if origin is Literal:
        if value not in get_args(tp):
            raise ScenarioError(f"{where}: {value!r} not in {get_args(tp)}")
        return value
    if tp is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ScenarioError(f"{where}: expected a number")
        if not math.isfinite(value):
            raise ScenarioError(f"{where}: must be finite")
        return float(value)
    if tp is int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ScenarioError(f"{where}: expected an integer")
        return value
    if tp is str:
        if not isinstance(value, str):
            raise ScenarioError(f"{where}: expected a string")
        return value
    return value


def _plain(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_plain(v) for v in obj]
    return obj


def _merge(base: dict[str, Any], overrides: dict[str, Any]) -> None:
    for key, value in overrides.items():
        if key == "prizes" and isinstance(value, dict):
            for idx, patch in value.items():
                _merge(base["prizes"][int(idx)], patch)
        elif isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
