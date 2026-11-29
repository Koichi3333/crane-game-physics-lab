"""MuJoCo wrapper: the single source of truth for physical state.

Nothing outside this module writes ``qpos``/``qvel`` of prizes.  The game
layer only sets actuator targets (``ctrl``) and reads state back.
"""

from __future__ import annotations

from dataclasses import dataclass

import mujoco
import numpy as np

from .model_builder import N_FINGERS, build_mjcf
from .scenario import Scenario


class PhysicsDivergence(RuntimeError):
    """Raised when the simulation produces NaN/inf or absurd values."""


@dataclass(frozen=True)
class FingerContact:
    finger: int  # 1..3
    other: str  # name of the body touched
    normal_force: float  # N
    pos: tuple[float, float, float]


@dataclass(frozen=True)
class BodyPose:
    id: str
    pos: tuple[float, float, float]
    quat_wxyz: tuple[float, float, float, float]


class PhysicsWorld:
    """Owns one ``MjModel``/``MjData`` built from a scenario."""

    def __init__(self, scenario: Scenario):
        self.scenario = scenario
        self.xml = build_mjcf(scenario)
        self.model = mujoco.MjModel.from_xml_string(self.xml)
        self.data = mujoco.MjData(self.model)
        m = self.model

        def jid(name: str) -> int:
            return mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, name)

        def aid(name: str) -> int:
            return mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, name)

        self.qadr_x = m.jnt_qposadr[jid("gantry_x")]
        self.qadr_y = m.jnt_qposadr[jid("gantry_y")]
        self.qadr_z = m.jnt_qposadr[jid("lift")]
        self.qadr_f = [m.jnt_qposadr[jid(f"finger_{i}_hinge")] for i in range(1, N_FINGERS + 1)]
        self.vadr_z = m.jnt_dofadr[jid("lift")]
        self.act_x, self.act_y, self.act_z = aid("act_x"), aid("act_y"), aid("act_lift")
        self.act_f = [aid(f"finger_{i}_act") for i in range(1, N_FINGERS + 1)]

        self.prize_ids = [p.id for p in scenario.prizes]
        self.prize_body = {
            p: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, p) for p in self.prize_ids
        }
        self.prize_qadr = {
            p: m.jnt_qposadr[jid(f"{p}_free")] for p in self.prize_ids
        }
        self.prize_vadr = {
            p: m.jnt_dofadr[jid(f"{p}_free")] for p in self.prize_ids
        }
        self.finger_body = {
            mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, f"finger_{i}"): i
            for i in range(1, N_FINGERS + 1)
        }
        self.head_body = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "claw_head")
        self._contact_force = np.zeros(6)
        self.reset()

    # ---------------------------------------------------------------- reset
    def reset(self) -> None:
        """Restore the scenario's initial configuration (claw at home, fingers at rest)."""
        c = self.scenario.claw
        mujoco.mj_resetData(self.model, self.data)
        d = self.data
        d.qpos[self.qadr_x] = c.home[0]
        d.qpos[self.qadr_y] = c.home[1]
        d.qpos[self.qadr_z] = 0.0
        for a in self.qadr_f:
            d.qpos[a] = c.angle_rest
        self.set_targets(c.home[0], c.home[1], 0.0, [c.angle_rest] * N_FINGERS)
        mujoco.mj_forward(self.model, d)

    # ------------------------------------------------------------- control
    def set_targets(self, x: float, y: float, z: float, fingers: list[float]) -> None:
        d = self.data
        d.ctrl[self.act_x] = x
        d.ctrl[self.act_y] = y
        d.ctrl[self.act_z] = z
        for a, q in zip(self.act_f, fingers):
            d.ctrl[a] = q

    #: MuJoCo warnings that mean the state blew up (MuJoCo then silently resets
    #: mjData, so the warning counter is the only trace left)
    _DIVERGENCE_WARNINGS = (
        mujoco.mjtWarning.mjWARN_BADQPOS,
        mujoco.mjtWarning.mjWARN_BADQVEL,
        mujoco.mjtWarning.mjWARN_BADQACC,
    )

    def step(self, n: int = 1) -> None:
        before = [self.data.warning[w].number for w in self._DIVERGENCE_WARNINGS]
        mujoco.mj_step(self.model, self.data, nstep=n)
        after = [self.data.warning[w].number for w in self._DIVERGENCE_WARNINGS]
        if after != before:
            raise PhysicsDivergence(f"MuJoCo reported an unstable state near t={self.data.time:.3f}")
        self.check_finite()

    def check_finite(self) -> None:
        d = self.data
        if not (np.all(np.isfinite(d.qpos)) and np.all(np.isfinite(d.qvel))):
            raise PhysicsDivergence(f"non-finite state at t={d.time:.3f}")
        if np.max(np.abs(d.qvel)) > 1e3:
            raise PhysicsDivergence(f"velocity blow-up at t={d.time:.3f}")
        for p in self.prize_ids:
            if d.xpos[self.prize_body[p]][2] < -0.05:
                raise PhysicsDivergence(f"{p} fell through the floor at t={d.time:.3f}")

    # --------------------------------------------------------------- state
    @property
    def time(self) -> float:
        return float(self.data.time)

    def claw_state(self) -> dict:
        d = self.data
        return {
            "x": float(d.qpos[self.qadr_x]),
            "y": float(d.qpos[self.qadr_y]),
            "z": float(d.qpos[self.qadr_z]),
            "z_vel": float(d.qvel[self.vadr_z]),
            "fingers": [float(d.qpos[a]) for a in self.qadr_f],
            "finger_torque": [float(d.actuator_force[a]) for a in self.act_f],
            "lift_force": float(d.actuator_force[self.act_z]),
        }

    def prize_pose(self, prize_id: str) -> BodyPose:
        a = self.prize_qadr[prize_id]
        q = self.data.qpos
        return BodyPose(
            prize_id,
            (float(q[a]), float(q[a + 1]), float(q[a + 2])),
            (float(q[a + 3]), float(q[a + 4]), float(q[a + 5]), float(q[a + 6])),
        )

    def prize_velocity(self, prize_id: str) -> tuple[float, float]:
        """(linear speed m/s, angular speed rad/s) of a prize."""
        v = self.data.qvel[self.prize_vadr[prize_id] : self.prize_vadr[prize_id] + 6]
        return float(np.linalg.norm(v[:3])), float(np.linalg.norm(v[3:]))

    def prize_points(self, prize_id: str) -> np.ndarray:
        """World coordinates of points that bound the prize's collision shape."""
        prize = next(p for p in self.scenario.prizes if p.id == prize_id)
        body = self.prize_body[prize_id]
        R = self.data.xmat[body].reshape(3, 3)
        c = self.data.xpos[body]
        if prize.shape == "box":
            hx, hy, hz = (s / 2 for s in prize.size)
            local = np.array(
                [[sx * hx, sy * hy, sz * hz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
            )
        elif prize.shape == "cylinder":
            r, hz = prize.size[0] / 2, prize.size[2] / 2
            ang = np.linspace(0, 2 * np.pi, 16, endpoint=False)
            ring = np.stack([r * np.cos(ang), r * np.sin(ang)], axis=1)
            local = np.vstack(
                [np.column_stack([ring, np.full(16, -hz)]), np.column_stack([ring, np.full(16, hz)])]
            )
        else:
            r = prize.size[0] / 2
            # a sphere's extremes along world axes do not depend on orientation
            return c + r * np.array(
                [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], float
            )
        return c + local @ R.T

    def finger_contacts(self) -> list[FingerContact]:
        """Contacts between each finger and anything else, with normal forces."""
        m, d = self.model, self.data
        out: list[FingerContact] = []
        for i in range(d.ncon):
            con = d.contact[i]
            b1, b2 = m.geom_bodyid[con.geom1], m.geom_bodyid[con.geom2]
            for fb, ob in ((b1, b2), (b2, b1)):
                finger = self.finger_body.get(int(fb))
                if finger is None:
                    continue
                mujoco.mj_contactForce(m, d, i, self._contact_force)
                name = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, int(ob)) or "world"
                out.append(
                    FingerContact(finger, name, float(abs(self._contact_force[0])), tuple(con.pos))
                )
        return out

    def claw_touching(self) -> set[str]:
        """Names of bodies currently touched by the claw head or any finger."""
        m, d = self.model, self.data
        claw = set(self.finger_body) | {self.head_body}
        touched: set[str] = set()
        for i in range(d.ncon):
            con = d.contact[i]
            b1, b2 = int(m.geom_bodyid[con.geom1]), int(m.geom_bodyid[con.geom2])
            for cb, ob in ((b1, b2), (b2, b1)):
                if cb in claw and ob not in claw:
                    touched.add(mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, ob) or "world")
        return touched

    def body_poses(self) -> list[BodyPose]:
        """Poses of every moving body for the renderer (MuJoCo world frame, wxyz)."""
        m, d = self.model, self.data
        names = ["carriage_x", "carriage_y", "claw_head"] + [
            f"finger_{i}" for i in range(1, N_FINGERS + 1)
        ] + self.prize_ids
        poses = []
        for n in names:
            b = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, n)
            poses.append(
                BodyPose(n, tuple(float(v) for v in d.xpos[b]), tuple(float(v) for v in d.xquat[b]))
            )
        return poses

    def state_vector(self) -> np.ndarray:
        """Full physical state for reproducibility checks."""
        d = self.data
        return np.concatenate([[d.time], d.qpos, d.qvel, d.act if d.act.size else []])
