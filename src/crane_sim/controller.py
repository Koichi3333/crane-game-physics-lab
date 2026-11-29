"""Claw state machine (spec §4).

Runs at the control rate (50 Hz by default) and only *commands* actuator
targets.  All transitions use simulation time, never wall-clock time, so the
behaviour is independent of rendering FPS and network latency.

The controller knows nothing about coins: whether a play may start is
decided by :mod:`crane_sim.game`.  It only exposes ``start_play`` (allowed
from the idle phase) and the AIM inputs.
"""

from __future__ import annotations

import math
from enum import Enum
from typing import Any

from .detection import AcquisitionJudge
from .model_builder import N_FINGERS
from .physics import PhysicsWorld


class Phase(str, Enum):
    WAIT_COIN = "WAIT_COIN"  # idle in game mode
    READY = "READY"  # idle in experiment mode (free trials)
    AIM = "AIM"
    DESCEND = "DESCEND"
    CLOSE = "CLOSE"
    LIFT = "LIFT"
    RETURN = "RETURN"
    RELEASE = "RELEASE"
    SETTLE = "SETTLE"
    RESULT = "RESULT"


IDLE_PHASES = (Phase.WAIT_COIN, Phase.READY)
#: below this distance (m) a gantry/lift target counts as reached
POS_TOL = 0.004
#: claw must stay "blocked" this long before the descent stops (s)
BLOCKED_HOLD = 0.06
#: how far below its current height the winch is commanded when the claw is
#: meant to keep resting on something (``claw.slack_takeup = 0``)
SLACK = 0.01


def _approach(cur: float, goal: float, max_step: float) -> float:
    if abs(goal - cur) <= max_step:
        return goal
    return cur + math.copysign(max_step, goal - cur)


class ClawController:
    def __init__(self, physics: PhysicsWorld, judge: AcquisitionJudge, idle_phase: Phase = Phase.WAIT_COIN):
        self.physics = physics
        self.judge = judge
        self.s = physics.scenario
        self.dt = self.s.physics.timestep * self.s.physics.control_decimation
        self.idle_phase = idle_phase
        self.phase = idle_phase
        self.phase_time = 0.0  # time spent in the current phase (s)
        self.connected = True
        self.move = (0.0, 0.0)
        self.move_until = -1.0
        self.aim_elapsed = 0.0
        self.disconnected_elapsed = 0.0
        self.descend_started = False
        self.blocked_time = 0.0
        self.stop_reason: str | None = None
        self.settle_rest_time = 0.0
        c = self.s.claw
        self.tx, self.ty, self.tz = c.home[0], c.home[1], 0.0
        self.vx = self.vy = 0.0  # commanded gantry velocity (m/s)
        self.tf = [c.angle_rest] * N_FINGERS
        self.finger_goal = c.angle_rest
        self.events: list[dict[str, Any]] = []
        self.push_targets()

    # ------------------------------------------------------------ helpers
    @property
    def idle(self) -> bool:
        return self.phase in IDLE_PHASES

    def _emit(self, event: str, **kw: Any) -> None:
        self.events.append({"type": "event", "event": event, "time": round(self.physics.time, 6), **kw})

    def _enter(self, phase: Phase, reason: str | None = None) -> None:
        self.phase = phase
        self.phase_time = 0.0
        payload: dict[str, Any] = {"phase": phase.value}
        if reason:
            payload["reason"] = reason
        self._emit("phase", **payload)

    def _drive_velocity(self, direction: tuple[float, float]) -> None:
        """Move the XY target toward ``direction * speed`` with an acceleration limit."""
        c, dt = self.s.claw, self.dt
        goal = (direction[0] * c.speed_xy, direction[1] * c.speed_xy)
        dvx, dvy = goal[0] - self.vx, goal[1] - self.vy
        dv = math.hypot(dvx, dvy)
        max_dv = c.accel_xy * dt
        if dv > max_dv:
            dvx, dvy = dvx / dv * max_dv, dvy / dv * max_dv
        self.vx, self.vy = self.vx + dvx, self.vy + dvy
        nx = min(max(self.tx + self.vx * dt, c.x_range[0]), c.x_range[1])
        ny = min(max(self.ty + self.vy * dt, c.y_range[0]), c.y_range[1])
        # hitting the end of the rail stops that axis
        if nx != self.tx + self.vx * dt:
            self.vx = 0.0
        if ny != self.ty + self.vy * dt:
            self.vy = 0.0
        self.tx, self.ty = nx, ny

    def _drive_to(self, gx: float, gy: float) -> bool:
        """Accelerate/decelerate the XY target to (gx, gy); True once it is there."""
        c, dt = self.s.claw, self.dt
        dx, dy = gx - self.tx, gy - self.ty
        dist = math.hypot(dx, dy)
        speed = math.hypot(self.vx, self.vy)
        if dist <= max(speed * dt, 1e-6) and speed <= c.accel_xy * dt * 2:
            self.tx, self.ty, self.vx, self.vy = gx, gy, 0.0, 0.0
            return True
        # largest speed from which we can still stop within ``dist``
        v_stop = math.sqrt(2 * c.accel_xy * dist)
        target_speed = min(c.speed_xy, v_stop)
        scale = target_speed / c.speed_xy
        self._drive_velocity((dx / dist * scale, dy / dist * scale))
        return False

    def push_targets(self) -> None:
        self.physics.set_targets(self.tx, self.ty, self.tz, self.tf)

    def sync_targets_to_state(self) -> None:
        st = self.physics.claw_state()
        self.tx, self.ty, self.tz = st["x"], st["y"], st["z"]
        self.vx = self.vy = 0.0

    def set_idle_phase(self, phase: Phase) -> None:
        assert self.idle and phase in IDLE_PHASES
        self.idle_phase = phase
        if self.phase != phase:
            self._enter(phase)

    # ------------------------------------------------------------- inputs
    def start_play(self) -> None:
        if not self.idle:
            raise RuntimeError(f"cannot start a play in {self.phase}")
        self.aim_elapsed = 0.0
        self.disconnected_elapsed = 0.0
        self.move = (0.0, 0.0)
        self.move_until = -1.0
        self.sync_targets_to_state()
        self._enter(Phase.AIM)

    def set_move(self, dx: float, dy: float) -> None:
        """Hold a move direction for ``timing.move_hold`` seconds (AIM only)."""
        if self.phase is not Phase.AIM:
            raise RuntimeError("move is only accepted in AIM")
        n = math.hypot(dx, dy)
        if n > 1.0:
            dx, dy = dx / n, dy / n
        self.move = (dx, dy)
        self.move_until = self.physics.time + self.s.timing.move_hold

    def stop_move(self) -> None:
        self.move = (0.0, 0.0)
        self.move_until = -1.0

    def request_drop(self, reason: str = "player") -> None:
        if self.phase is not Phase.AIM:
            raise RuntimeError("drop is only accepted in AIM")
        self.stop_move()
        self.vx = self.vy = 0.0  # the gantry stops where its target is
        self.descend_started = False
        self.blocked_time = 0.0
        self.stop_reason = None
        self._enter(Phase.DESCEND, reason)

    def set_connected(self, connected: bool) -> None:
        self.connected = connected
        if not connected:
            self.stop_move()
        else:
            self.disconnected_elapsed = 0.0

    # --------------------------------------------------------------- tick
    def tick(self) -> list[dict[str, Any]]:
        """Advance the state machine by one control period; return new events."""
        dt = self.dt
        c, tm = self.s.claw, self.s.timing
        st = self.physics.claw_state()
        self.phase_time += dt
        ph = self.phase

        if ph is Phase.AIM:
            held = self.physics.time < self.move_until and self.connected
            self._drive_velocity(self.move if held else (0.0, 0.0))
            if self.connected:
                self.aim_elapsed += dt
                if self.aim_elapsed >= tm.aim_timeout:
                    self._emit("timeout", phase="AIM")
                    self.request_drop("aim_timeout")
            else:
                self.disconnected_elapsed += dt
                if self.disconnected_elapsed >= tm.disconnect_grace:
                    self._emit("timeout", phase="AIM", reason="disconnected")
                    self.request_drop("disconnect_timeout")

        elif ph is Phase.DESCEND:
            self.finger_goal = c.angle_open
            if not self.descend_started and self.phase_time >= tm.open_delay:
                self.descend_started = True
                self.tz = st["z"]
            if self.descend_started:
                bottom = -c.lift_travel
                self.tz = max(self.tz - c.speed_z * dt, bottom - SLACK)
                # the winch can only pull: resting on something => z lags the target
                if st["z"] - self.tz > c.blocked_error:
                    self.blocked_time += dt
                else:
                    self.blocked_time = 0.0
                reason = None
                if st["z"] <= bottom + POS_TOL:
                    reason = "limit"
                elif self.blocked_time >= BLOCKED_HOLD:
                    reason = "contact"
                elif self.phase_time >= tm.descend_timeout:
                    reason = "timeout"
                    self._emit("timeout", phase="DESCEND")
                if reason:
                    self.stop_reason = reason
                    # the winch stops paying out and takes up the slack
                    self.tz = max(st["z"] - SLACK, bottom - SLACK) if c.slack_takeup <= 0 else min(
                        st["z"] + c.slack_takeup, 0.0)
                    self._emit("descend_stopped", reason=reason, z=round(st["z"], 5),
                               touching=sorted(self.physics.claw_touching()))
                    self._enter(Phase.CLOSE, reason)

        elif ph is Phase.CLOSE:
            self.finger_goal = c.angle_close
            if self.phase_time >= tm.close_time:
                self.tz = st["z"]
                self._enter(Phase.LIFT)

        elif ph is Phase.LIFT:
            self.tz = _approach(self.tz, 0.0, c.speed_z * dt)
            if st["z"] >= -POS_TOL and self.tz == 0.0:
                self._enter(Phase.RETURN)
            elif self.phase_time >= tm.lift_timeout:
                self._emit("timeout", phase="LIFT")
                self._enter(Phase.RETURN, "lift_timeout")

        elif ph is Phase.RETURN:
            hx, hy = c.home
            arrived = self._drive_to(hx, hy)
            if arrived and math.hypot(st["x"] - hx, st["y"] - hy) < POS_TOL:
                self._enter(Phase.RELEASE)
            elif self.phase_time >= tm.return_timeout:
                self._emit("timeout", phase="RETURN")
                self._enter(Phase.RELEASE, "return_timeout")

        elif ph is Phase.RELEASE:
            self.finger_goal = c.angle_open
            if self.phase_time >= tm.release_time:
                self.finger_goal = c.angle_rest
                self.settle_rest_time = 0.0
                self._enter(Phase.SETTLE)

        elif ph is Phase.SETTLE:
            self.settle_rest_time = self.settle_rest_time + dt if self.judge.all_at_rest() else 0.0
            settled = self.phase_time >= tm.settle_min and self.settle_rest_time >= self.s.drop_zone.settle_time
            if settled or self.phase_time >= tm.settle_timeout:
                if not settled:
                    self._emit("timeout", phase="SETTLE")
                self._enter(Phase.RESULT, None if settled else "settle_timeout")

        elif ph is Phase.RESULT:
            if self.phase_time >= tm.result_time:
                self._enter(self.idle_phase)

        # fingers: ramp the commanded angle; the actuator torque is still capped
        step = c.finger_speed * dt
        self.tf = [_approach(q, self.finger_goal, step) for q in self.tf]
        self.push_targets()
        out, self.events = self.events, []
        return out
