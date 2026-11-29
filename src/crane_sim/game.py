"""Game session: virtual coins, input validation and the play loop (spec §4, §7, §10).

Responsibilities are split on purpose:

* :class:`~crane_sim.physics.PhysicsWorld` - the only physical truth.
* :class:`~crane_sim.detection.AcquisitionJudge` - decides acquisitions from
  physical state only.
* :class:`~crane_sim.controller.ClawController` - claw state machine.
* :class:`Game` (this module) - coins, counters, message validation,
  connection handling.  It never touches prize state, and no coin rule can
  influence the physics result.

Messages are plain dicts (the JSON payloads of the future WebSocket API).
:meth:`Game.handle` validates one message and returns the replies; it is
always called between control ticks, so inputs take effect on a tick
boundary.  Everything is driven by simulation time.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .controller import IDLE_PHASES, ClawController, Phase
from .detection import AcquisitionJudge
from .physics import PhysicsDivergence, PhysicsWorld
from .scenario import Scenario, ScenarioError

MODES = ("game", "experiment")
MAX_REQUEST_ID_LEN = 64


@dataclass
class Credits:
    """Game-mode counters. Owned by the session, never by the physics."""

    #: coins consumed (a refunded coin is taken off again)
    coins_used: int = 0
    #: coins handed back because their play was interrupted by a physics error
    coins_refunded: int = 0
    play_id: int = 0
    obtained: int = 0
    obtained_ids: list[str] = field(default_factory=list)


@dataclass
class ExperimentCounters:
    """Experiment mode is free and keeps its own, independent counters."""

    trials: int = 0
    obtained: int = 0


@dataclass
class Play:
    play_id: int
    mode: str
    started_tick: int
    acquired: list[str] = field(default_factory=list)


def _reply_event(event: str, **kw: Any) -> dict[str, Any]:
    return {"type": "event", "event": event, **kw}


class Game:
    def __init__(self, scenario: Scenario, mode: str = "game"):
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}")
        self.base_scenario = scenario
        self.scenario = scenario
        self.mode = mode
        self.credits = Credits()
        self.experiment = ExperimentCounters()
        self.processed_requests: dict[str, dict[str, Any]] = {}
        self.last_seq = -1
        self.connected = True
        self.play: Play | None = None
        self.last_play: Play | None = None
        self.input_log: list[tuple[int, dict[str, Any]]] = []
        self.event_log: list[dict[str, Any]] = []
        #: physics steps since the session started (not reset by stage resets)
        self.ticks = 0
        self._build(scenario)

    # ------------------------------------------------------------ building
    def _build(self, scenario: Scenario) -> None:
        self.scenario = scenario
        self.physics = PhysicsWorld(scenario)
        self.judge = AcquisitionJudge(self.physics)
        idle = Phase.WAIT_COIN if self.mode == "game" else Phase.READY
        self.controller = ClawController(self.physics, self.judge, idle)
        self.controller.set_connected(self.connected)
        self.decimation = scenario.physics.control_decimation

    @property
    def phase(self) -> Phase:
        return self.controller.phase

    @property
    def tick(self) -> int:
        """Physics step count since the session started."""
        return self.ticks

    # ------------------------------------------------------------- stepping
    def step(self, control_ticks: int = 1) -> list[dict[str, Any]]:
        """Run ``control_ticks`` control periods; return emitted events."""
        out: list[dict[str, Any]] = []
        for _ in range(control_ticks):
            events = self.controller.tick()
            self.ticks += self.decimation
            try:
                self.physics.step(self.decimation)
            except PhysicsDivergence as exc:
                out += events + self._recover_from_error(str(exc))
                continue
            dropped, acquired = self.judge.update()
            for pid in dropped:
                events.append(_reply_event("prize_dropped", id=pid, time=round(self.physics.time, 6)))
            for rec in acquired:
                events += self._credit(rec.prize_id)
            for ev in events:
                if ev.get("event") == "phase" and ev.get("phase") == Phase.RESULT.value:
                    out_ev = self._finish_play()
                    events = events + out_ev
                    break
            out += events
        self.event_log += out
        return out

    def advance(self, seconds: float) -> list[dict[str, Any]]:
        n = int(round(seconds / (self.scenario.physics.timestep * self.decimation)))
        return self.step(n)

    def run_until(self, predicate, timeout: float) -> list[dict[str, Any]]:
        """Step until ``predicate(game)`` is true or ``timeout`` sim-seconds pass."""
        out: list[dict[str, Any]] = []
        end = self.physics.time + timeout
        while not predicate(self) and self.physics.time < end - 1e-9:
            out += self.step(1)
        return out

    def _credit(self, prize_id: str) -> list[dict[str, Any]]:
        play = self.play or self.last_play
        ev = _reply_event(
            "prize_acquired",
            id=prize_id,
            time=round(self.physics.time, 6),
            play_id=play.play_id if play else None,
            mode=play.mode if play else None,
        )
        if play is None:
            ev["note"] = "acquired before any play; not counted"
            return [ev]
        play.acquired.append(prize_id)
        if play.mode == "game":
            self.credits.obtained += 1
            self.credits.obtained_ids.append(prize_id)
        else:
            self.experiment.obtained += 1
        return [ev]

    def _finish_play(self) -> list[dict[str, Any]]:
        play = self.play
        if play is None:
            return []
        self.last_play, self.play = play, None
        events = [
            _reply_event(
                "play_result",
                play_id=play.play_id,
                mode=play.mode,
                acquired=list(play.acquired),
                success=bool(play.acquired),
                descend_stop=self.controller.stop_reason,
            )
        ]
        if not self.judge.remaining:
            events.append(
                _reply_event("stage_cleared", message="All prizes obtained. Reset the stage to restock.")
            )
        return events

    def _recover_from_error(self, detail: str) -> list[dict[str, Any]]:
        """Safe stop: rebuild the stage in its initial layout and return to idle.

        A game play interrupted by the error is refunded (the player did not
        get the play they paid for). Prizes already confirmed stay won.
        """
        play = self.play
        self.last_play, self.play = play or self.last_play, None
        self._build(self.scenario)
        events = [
            _reply_event(
                "error",
                reason="physics_divergence",
                detail=detail,
                play_id=play.play_id if play else None,
                recovered_phase=self.phase.value,
            )
        ]
        if play is not None and play.mode == "game":
            self.credits.coins_used -= 1
            self.credits.coins_refunded += 1
            events.append(
                _reply_event("coin_refunded", play_id=play.play_id, reason="physics_divergence",
                             coins_used=self.credits.coins_used, coins_refunded=self.credits.coins_refunded)
            )
        return events

    # ------------------------------------------------------------- messages
    def handle(self, msg: Any) -> list[dict[str, Any]]:
        """Validate and apply one client message; return replies.

        Rejected messages never change state; they get an ``input_rejected``
        or ``coin_rejected`` event with a reason.
        """
        self.input_log.append((self.tick, msg))
        if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
            return [_reply_event("input_rejected", reason="malformed")]
        handler = {
            "coin_insert": self._on_coin,
            "input": self._on_input,
            "trial_start": self._on_trial_start,
            "set_mode": self._on_set_mode,
            "reset": self._on_reset,
            "get_state": lambda m: [self.state()],
        }.get(msg["type"])
        if handler is None:
            return [_reply_event("input_rejected", reason="unknown_type")]
        return handler(msg)

    def _on_coin(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        rid = msg.get("request_id")
        if not isinstance(rid, str) or not 0 < len(rid) <= MAX_REQUEST_ID_LEN:
            return [_reply_event("coin_rejected", reason="invalid_request_id")]
        if rid in self.processed_requests:
            # resend of a request we already answered: same outcome, no new charge
            return [_reply_event("coin_duplicate", request_id=rid, original=self.processed_requests[rid]), self.state()]
        reason = None
        if self.mode != "game":
            reason = "experiment_mode_is_free"
        elif self.phase is not Phase.WAIT_COIN:
            reason = "play_in_progress"
        elif not self.judge.remaining:
            reason = "no_prizes_remaining"
        if reason:
            outcome = {"accepted": False, "reason": reason}
            self.processed_requests[rid] = outcome
            return [_reply_event("coin_rejected", request_id=rid, reason=reason)]
        # accept, count and start the play in one step (spec §10)
        self.credits.coins_used += 1
        self.credits.play_id += 1
        self.play = Play(self.credits.play_id, "game", self.tick)
        self.controller.start_play()
        outcome = {"accepted": True, "play_id": self.credits.play_id}
        self.processed_requests[rid] = outcome
        events = self.controller.events
        self.controller.events = []
        return [
            _reply_event("coin_accepted", request_id=rid, play_id=self.credits.play_id,
                         coins_used=self.credits.coins_used),
            *events,
            self.state(),
        ]

    def _on_trial_start(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        if self.mode != "experiment":
            return [_reply_event("input_rejected", reason="insert_coin_to_play")]
        if self.phase is not Phase.READY:
            return [_reply_event("input_rejected", reason="play_in_progress")]
        self.experiment.trials += 1
        self.play = Play(self.experiment.trials, "experiment", self.tick)
        self.controller.start_play()
        events = self.controller.events
        self.controller.events = []
        return [_reply_event("trial_started", trial=self.experiment.trials), *events, self.state()]

    def _on_input(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        seq = msg.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int):
            return [_reply_event("input_rejected", reason="invalid_seq")]
        if seq <= self.last_seq:
            return [_reply_event("input_rejected", reason="stale_seq", seq=seq, last_seq=self.last_seq)]
        self.last_seq = seq
        action = msg.get("action", "aim")
        if action not in ("aim", "drop"):
            return [_reply_event("input_rejected", reason="invalid_action", seq=seq)]
        move = msg.get("move", [0, 0])
        if (
            not isinstance(move, (list, tuple))
            or len(move) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > 1
                   for v in move)
        ):
            return [_reply_event("input_rejected", reason="invalid_move", seq=seq)]
        if self.phase is not Phase.AIM:
            reason = "insert_coin_first" if self.phase is Phase.WAIT_COIN else "not_aiming"
            if self.phase is Phase.READY:
                reason = "start_trial_first"
            return [_reply_event("input_rejected", reason=reason, seq=seq, phase=self.phase.value)]
        if action == "drop":
            self.controller.request_drop("player")
        elif move[0] == 0 and move[1] == 0:
            self.controller.stop_move()
        else:
            self.controller.set_move(float(move[0]), float(move[1]))
        events = self.controller.events
        self.controller.events = []
        return events

    def _on_set_mode(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        mode = msg.get("mode")
        if mode not in MODES:
            return [_reply_event("input_rejected", reason="invalid_mode")]
        if not self.controller.idle:
            return [_reply_event("input_rejected", reason="only_when_idle")]
        if mode == self.mode:
            return [self.state()]
        self.mode = mode
        # a fresh stage so experiment trials never change the game's layout
        self.play = self.last_play = None
        self._build(self.base_scenario if mode == "game" else self.scenario)
        return [_reply_event("mode_changed", mode=mode), self.state()]

    def _on_reset(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.controller.idle:
            return [_reply_event("input_rejected", reason="only_when_idle")]
        params = msg.get("params")
        scenario = self.scenario
        if params is not None:
            if self.mode != "experiment":
                return [_reply_event("input_rejected", reason="params_locked_in_game_mode")]
            if not isinstance(params, dict):
                return [_reply_event("input_rejected", reason="invalid_params")]
            try:
                scenario = self.base_scenario.with_overrides(params)
            except (ScenarioError, KeyError, IndexError, TypeError, ValueError) as exc:
                return [_reply_event("input_rejected", reason="invalid_params", detail=str(exc))]
        self.play = self.last_play = None
        self._build(scenario)  # coin counters are kept; only the stage restarts
        return [_reply_event("stage_reset"), self.state()]

    def change_stage(self, scenario: Scenario) -> list[dict[str, Any]]:
        """Switch to another stage (idle only). Coin counters belong to the
        session and are kept; the new stage starts from its initial layout."""
        if not self.controller.idle:
            return [_reply_event("input_rejected", reason="only_when_idle")]
        self.base_scenario = scenario
        self.play = self.last_play = None
        self._build(scenario)
        return [_reply_event("stage_changed", stage=scenario.name, version=scenario.version), self.state()]

    # ----------------------------------------------------------- connection
    def disconnect(self) -> list[dict[str, Any]]:
        self.input_log.append((self.tick, {"type": "_disconnect"}))
        self.connected = False
        self.controller.set_connected(False)
        return [_reply_event("disconnected", phase=self.phase.value)]

    def reconnect(self) -> list[dict[str, Any]]:
        """Resume the same session: full state, no coin is consumed."""
        self.input_log.append((self.tick, {"type": "_reconnect"}))
        self.connected = True
        self.controller.set_connected(True)
        return [_reply_event("reconnected"), self.state()]

    # ---------------------------------------------------------------- state
    def state(self) -> dict[str, Any]:
        ph = self.physics
        claw = ph.claw_state()
        return {
            "type": "state",
            "tick": self.tick,
            "time": round(ph.time, 6),
            "phase": self.phase.value,
            "mode": self.mode,
            "scene": {"name": self.scenario.name, "version": self.scenario.version},
            "bodies": [
                {"id": p.id, "pos": list(p.pos), "quat_wxyz": list(p.quat_wxyz)} for p in ph.body_poses()
            ],
            "claw": {
                "x": claw["x"],
                "y": claw["y"],
                "z": claw["z"],
                "fingers": claw["fingers"],
            },
            "controls_enabled": self.phase is Phase.AIM,
            "coin_accepted_now": self.mode == "game" and self.phase is Phase.WAIT_COIN and bool(self.judge.remaining),
            "obtained": self.credits.obtained,
            "coins_used": self.credits.coins_used,
            "coins_refunded": self.credits.coins_refunded,
            "play_id": self.credits.play_id,
            "prizes_remaining": len(self.judge.remaining),
            "experiment": {"trials": self.experiment.trials, "obtained": self.experiment.obtained},
            "last_seq": self.last_seq,
            "connected": self.connected,
        }

    # --------------------------------------------------------------- replay
    @classmethod
    def replay(cls, scenario: Scenario, log: list[tuple[int, dict[str, Any]]], until_tick: int,
               mode: str = "game") -> "Game":
        """Re-run a recorded session (same scenario, same tick-stamped inputs)."""
        game = cls(scenario, mode)
        pending = sorted(enumerate(log), key=lambda e: (e[1][0], e[0]))
        i = 0
        while True:
            while i < len(pending) and pending[i][1][0] <= game.tick:
                _, (_, msg) = pending[i]
                if msg.get("type") == "_disconnect":
                    game.disconnect()
                elif msg.get("type") == "_reconnect":
                    game.reconnect()
                else:
                    game.handle(msg)
                i += 1
            if game.tick >= until_tick:
                break
            game.step(1)
        return game


def is_idle(game: Game) -> bool:
    return game.phase in IDLE_PHASES
