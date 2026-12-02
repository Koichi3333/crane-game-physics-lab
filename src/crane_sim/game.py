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
import random
from dataclasses import dataclass, field
from typing import Any

from .controller import IDLE_PHASES, ClawController, Phase
from . import params as tunables
from . import plush
from .detection import AcquisitionJudge
from .physics import PhysicsDivergence, PhysicsWorld
from .scenario import Scenario, ScenarioError

MODES = ("game", "experiment")
MAX_REQUEST_ID_LEN = 64
#: prizes in the machine at most (each plush adds a body and its contact pairs;
#: 20 plush in a heap still run at about 2x real time on a 2 vCPU host, D20)
MAX_PRIZES = 20
#: heights (m) of a dropped-in plush's lowest point before it is lowered into
#: place; a higher one is tried when the spot is occupied there (a tall heap)
DROP_IN_TOPS = (0.48, 0.58, 0.68)
#: it is lowered until it would touch something, then falls this far (m)
DROP_IN_FALL = 0.02
#: a dropped-in plush is tilted up to this many degrees (it was tossed in)
DROP_IN_TILT_DEG = 15.0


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
        #: ids of prizes dropped in by add_prize (removed again by a reset)
        self.added: list[str] = []
        #: random drop-in spots and tilts; seeded, so a replay is identical
        self.rng = random.Random(0)
        self._build(scenario)

    # ------------------------------------------------------------ building
    def _without_added(self, scenario: Scenario) -> Scenario:
        if not self.added:
            return scenario
        data = scenario.to_dict()
        data["prizes"] = [p for p in data["prizes"] if p["id"] not in self.added]
        return Scenario.from_dict(data)

    def _build(self, scenario: Scenario) -> None:
        self.added = [pid for pid in getattr(self, "added", []) if any(p.id == pid for p in scenario.prizes)]
        self.scenario = scenario
        self.physics = PhysicsWorld(scenario)
        self.judge = AcquisitionJudge(self.physics)
        idle = Phase.WAIT_COIN if self.mode == "game" else Phase.READY
        self.controller = ClawController(self.physics, self.judge, idle)
        self.controller.set_connected(self.connected)
        self.decimation = scenario.physics.control_decimation
        #: translation of static geoms that an experiment parameter moved (D16)
        self.geom_offsets = tunables.geom_offsets(self.base_scenario, scenario)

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
        self._build(self._without_added(self.scenario))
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
            "add_prize": self._on_add_prize,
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
        self._build(self.base_scenario if mode == "game" else self._without_added(self.scenario))
        return [_reply_event("mode_changed", mode=mode), self.state()]

    def _on_reset(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.controller.idle:
            return [_reply_event("input_rejected", reason="only_when_idle")]
        params = msg.get("params")
        scenario = self._without_added(self.scenario)
        if params is not None:
            if self.mode != "experiment":
                return [_reply_event("input_rejected", reason="params_locked_in_game_mode")]
            if not isinstance(params, dict):
                return [_reply_event("input_rejected", reason="invalid_params")]
            try:
                scenario = self.base_scenario.with_overrides(tunables.to_overrides(self.base_scenario, params))
                tunables.geom_offsets(self.base_scenario, scenario)  # visuals must be able to follow
            except (ScenarioError, KeyError, IndexError, TypeError, ValueError) as exc:
                return [_reply_event("input_rejected", reason="invalid_params", detail=str(exc))]
        self.play = self.last_play = None
        self._build(scenario)  # coin counters are kept; only the stage restarts
        return [_reply_event("stage_reset"), self.state()]

    def _on_add_prize(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        """Drop a plush into the machine (idle only; spec §5 stage conditions).

        The model is regenerated with one more free body, and the state of
        everything already in the machine carries over unchanged
        (:meth:`PhysicsWorld.transfer_state`). The plush appears above the
        play field, tilted, and falls under gravity. It may not appear over
        the exit, and a plush that lands in the exit while no play is running
        is not credited to anyone.
        """
        def reject(reason: str, **kw: Any) -> list[dict[str, Any]]:
            return [_reply_event("input_rejected", reason=reason, **kw)]

        if not self.controller.idle:
            return reject("only_when_idle")
        kind = msg.get("kind")
        if not isinstance(kind, str) or kind not in plush.KINDS:
            return reject("invalid_kind", known=sorted(plush.KINDS))
        if len(self.scenario.prizes) >= MAX_PRIZES:
            return reject("machine_full", max=MAX_PRIZES)
        k = plush.KINDS[kind]
        pos = msg.get("pos")
        if pos is not None:
            if (not isinstance(pos, (list, tuple)) or len(pos) != 2
                    or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                               for v in pos)):
                return reject("invalid_pos")
            spots = [(float(pos[0]), float(pos[1]))]
            reason = self._spot_problem(k, *spots[0])
            if reason:
                return reject(reason)
        else:
            spots = [s for s in (self._random_spot() for _ in range(40)) if not self._spot_problem(k, *s)]
        n = 1
        while f"{kind}_{n:03d}" in {p.id for p in self.scenario.prizes}:
            n += 1
        pid = f"{kind}_{n:03d}"
        tilt = DROP_IN_TILT_DEG
        euler = [self.rng.uniform(-tilt, tilt), self.rng.uniform(-tilt, tilt), self.rng.uniform(-180, 180)]
        for x, y in spots:
            for top in DROP_IN_TOPS:
                data = self.scenario.to_dict()
                data["prizes"].append({"id": pid, "shape": "plush", "kind": kind, "mass": k.mass,
                                       "pos": [x, y, top + plush.rest_height(k)], "euler_deg": euler})
                scenario = Scenario.from_dict(data)
                world = PhysicsWorld(scenario)
                world.transfer_state(self.physics)
                # lowered from above until just over whatever is below (the deck
                # or a heap of plush), then it falls
                if world.lower_until_contact(pid, clearance=DROP_IN_FALL):
                    break
            else:
                continue
            self._adopt(scenario, world)
            self.added.append(pid)
            pos = world.prize_pose(pid).pos
            return [_reply_event("prize_added", id=pid, kind=kind, pos=[round(v, 4) for v in pos]), self.state()]
        return reject("no_room")

    def _random_spot(self) -> tuple[float, float]:
        c = self.scenario.claw
        return (self.rng.uniform(*c.x_range), self.rng.uniform(*c.y_range))

    def _spot_problem(self, k: plush.PlushKind, x: float, y: float) -> str | None:
        """Why a plush cannot be dropped in at (x, y), or None."""
        cab = self.scenario.cabinet
        r = plush.footprint_radius(k)
        if abs(x) > cab.width / 2 - r or abs(y) > cab.depth / 2 - r:
            return "outside_play_field"
        if self.scenario.stage == "flat":
            # the whole footprint must stay clear of the chute opening. (On the
            # bridge the exit is the pit under the bars: a plush dropped beside
            # the bars falls in, is judged acquired and credited to no play.)
            (x0, x1), (y0, y1) = self.scenario.deck.chute_x, self.scenario.deck.chute_y
            nx, ny = min(max(x, x0), x1), min(max(y, y0), y1)
            if math.hypot(x - nx, y - ny) < r + 0.01:
                return "over_exit"
        return None

    def _adopt(self, scenario: Scenario, world: PhysicsWorld) -> None:
        """Switch to a rebuilt model that continues the current state (idle only)."""
        old_judge = self.judge
        self.scenario = scenario
        self.physics = world
        self.judge = AcquisitionJudge(world)
        self.judge.passed = set(old_judge.passed)
        self.judge.acquired = dict(old_judge.acquired)
        idle = self.controller.phase
        self.controller = ClawController(world, self.judge, idle)
        self.controller.set_connected(self.connected)
        # a prize settling in the exit from now on belongs to no play
        self.last_play = None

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
        out = {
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
            "timer": self.timer(),
            "params": tunables.values(self.scenario),
            "geom_offsets": self.geom_offsets,
            "prize_kinds": {p.id: p.kind for p in self.scenario.prizes if p.shape == "plush"},
            "max_prizes": MAX_PRIZES,
        }
        if self.mode == "experiment":
            # what the physics is doing, for the experiment view (spec §5)
            out["contacts"] = ph.contacts()
            out["com"] = ph.centres_of_mass()
        return out

    def timer(self) -> dict[str, Any]:
        """Countdowns in simulation seconds (None when not running)."""
        c, tm = self.controller, self.scenario.timing
        aiming = self.phase is Phase.AIM
        return {
            "aim_timeout": tm.aim_timeout,
            "aim_remaining": round(max(0.0, tm.aim_timeout - c.aim_elapsed), 3) if aiming else None,
            "disconnect_remaining": (
                round(max(0.0, tm.disconnect_grace - c.disconnected_elapsed), 3)
                if aiming and not self.connected else None
            ),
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
