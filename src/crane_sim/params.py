"""Parameters that experiment mode may change (spec §5).

The registry is the only way the network API can modify a scenario: every
override is checked against it, so a client cannot change, for example, the
cabinet size or the drop zone. Changes are applied by rebuilding the model at
reset, which keeps mass and inertia consistent.

Paths are dotted: ``friction.prize_bar``, ``prizes.0.mass``. A vector
parameter (``prizes.0.com_offset``) takes a list of three numbers.

Only one geometric parameter is exposed, the bar gap. It moves two static
geoms without changing their shape, so the client can follow it by
translating the exported nodes (see :func:`geom_offsets` and D16).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

import mujoco

from .model_builder import build_mjcf
from .scenario import Scenario


class ParamError(ValueError):
    """An override that is unknown, out of range or of the wrong type."""


@dataclass(frozen=True)
class Tunable:
    path: str
    label: str
    group: str
    min: float
    max: float
    step: float
    unit: str = ""
    #: number of components (1 for a scalar, 3 for a vector)
    size: int = 1
    #: only offered on stages of this kind (None: every stage)
    stage: str | None = None


TUNABLES: tuple[Tunable, ...] = (
    Tunable("friction.prize_bar", "Prize - bar", "Friction", 0.0, 1.5, 0.05, stage="bridge"),
    Tunable("friction.prize_claw", "Prize - claw", "Friction", 0.0, 1.5, 0.05),
    Tunable("friction.prize_floor", "Prize - floor / deck", "Friction", 0.0, 1.5, 0.05),
    Tunable("prizes.0.mass", "Prize mass", "Prize", 0.02, 1.5, 0.01, "kg"),
    Tunable("prizes.0.com_offset", "Centre of mass offset", "Prize", -0.05, 0.05, 0.005, "m", size=3),
    Tunable("claw.max_torque", "Finger torque limit", "Claw", 0.005, 0.5, 0.005, "N·m"),
    Tunable("claw.speed_xy", "Gantry speed", "Claw", 0.05, 0.4, 0.01, "m/s"),
    Tunable("claw.speed_z", "Lift speed", "Claw", 0.05, 0.3, 0.01, "m/s"),
    Tunable("bars.gap", "Bar gap", "Stage", 0.06, 0.20, 0.005, "m", stage="bridge"),
)
BY_PATH = {t.path: t for t in TUNABLES}


def tunables_for(scenario: Scenario) -> list[Tunable]:
    return [t for t in TUNABLES if t.stage in (None, scenario.stage)]


def _get(data: Any, path: str) -> Any:
    for part in path.split("."):
        data = data[int(part)] if isinstance(data, (list, tuple)) else data[part]
    return data


def values(scenario: Scenario) -> dict[str, Any]:
    """Current value of every tunable offered on this stage."""
    data = scenario.to_dict()
    out = {}
    for t in tunables_for(scenario):
        v = _get(data, t.path)
        out[t.path] = [float(x) for x in v] if t.size > 1 else float(v)
    return out


def schema(base: Scenario) -> list[dict[str, Any]]:
    """Description of the tunables for the client, with the stage defaults."""
    defaults = values(base)
    return [{**asdict(t), "default": defaults[t.path]} for t in tunables_for(base)]


def flatten(params: Any, prefix: str = "") -> dict[str, Any]:
    """``{"claw": {"max_torque": 1}}`` and ``{"claw.max_torque": 1}`` both
    become ``{"claw.max_torque": 1}``. Prize indices may be ints or strings."""
    if not isinstance(params, dict):
        raise ParamError("params must be an object")
    out: dict[str, Any] = {}
    for key, value in params.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            out.update(flatten(value, f"{path}."))
        else:
            out[path] = value
    return out


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def to_overrides(scenario: Scenario, params: Any) -> dict[str, Any]:
    """Validate client params against the registry and return nested overrides
    for :meth:`Scenario.with_overrides`. Raises :class:`ParamError`."""
    allowed = {t.path: t for t in tunables_for(scenario)}
    overrides: dict[str, Any] = {}
    for path, value in flatten(params).items():
        t = allowed.get(path)
        if t is None:
            raise ParamError(f"{path} is not tunable on this stage")
        comps = value if t.size > 1 else [value]
        if not isinstance(comps, (list, tuple)) or len(comps) != t.size or not all(map(_number, comps)):
            raise ParamError(f"{path} needs {t.size} finite number(s)")
        for c in comps:
            if not t.min - 1e-12 <= c <= t.max + 1e-12:
                raise ParamError(f"{path}={c} outside [{t.min}, {t.max}]")
        node = overrides
        parts = path.split(".")
        for part in parts[:-1]:
            key: Any = int(part) if part.isdigit() else part
            node = node.setdefault(key, {})
        node[parts[-1]] = [float(c) for c in comps] if t.size > 1 else float(comps[0])
    return overrides


def geom_offsets(base: Scenario, modified: Scenario) -> dict[str, list[float]]:
    """Translation (MuJoCo world frame) of every static geom that moved.

    The client applies it to the exported collision node and to every visual
    node that follows the geom (``manifest.static_follow``). A static geom
    that changed size, type or orientation cannot be followed this way, so it
    raises :class:`ParamError`.
    """
    if base is modified:
        return {}
    a = mujoco.MjModel.from_xml_string(build_mjcf(base))
    b = mujoco.MjModel.from_xml_string(build_mjcf(modified))

    def static(m: mujoco.MjModel) -> dict[str, int]:
        out = {}
        for g in range(m.ngeom):
            name = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g)
            if name and m.geom_bodyid[g] == 0:
                out[name] = g
        return out

    ga, gb = static(a), static(b)
    if set(ga) != set(gb):
        raise ParamError("the change adds or removes static geometry")
    offsets = {}
    for name, ia in ga.items():
        ib = gb[name]
        same_shape = (
            a.geom_type[ia] == b.geom_type[ib]
            and all(abs(x - y) < 1e-9 for x, y in zip(a.geom_size[ia], b.geom_size[ib]))
            and all(abs(x - y) < 1e-9 for x, y in zip(a.geom_quat[ia], b.geom_quat[ib]))
        )
        if not same_shape:
            raise ParamError(f"static geom {name} changes shape; the visuals cannot follow it")
        d = [float(y - x) for x, y in zip(a.geom_pos[ia], b.geom_pos[ib])]
        if max(abs(v) for v in d) > 1e-9:
            offsets[name] = [round(v, 9) for v in d]
    return offsets
