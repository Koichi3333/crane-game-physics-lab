"""FastAPI app: one physics session per browser tab, driven in real time.

* ``GET  /api/stages``  available stages (scenario + exported assets)
* ``GET  /api/health``
* ``WS   /ws?session=<id>&stage=<name>``  game protocol (JSON messages)
* ``/assets/...``       exported GLB + manifest files
* ``/``                 built frontend (``frontend/dist``), when present

The server owns all state (spec §7). Each session runs its own loop: physics
in fixed 2 ms steps and control at 50 Hz, both from simulation time. Events
are pushed as soon as they happen, and the full state is broadcast at about
30 Hz. If the machine cannot keep up, the simulation runs slower than real
time and the state reports ``lag_ms``. The timestep never changes.

Reconnecting with the same session id resumes the same game. No coin is
consumed, and a disconnect during AIM stops the claw (spec §10).
"""

from __future__ import annotations

import asyncio
import json
import math
import secrets
import time
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from crane_sim import params as tunables
from crane_sim import plush
from crane_sim.game import MAX_PRIZES, Game
from crane_sim.scenario import Scenario

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL_VERSION = 1
STATE_HZ = 30.0
MAX_CATCHUP_TICKS = 10  # at most 0.2 s of simulation per loop iteration
MAX_SESSIONS = 8
SESSION_TTL_S = 600.0  # drop sessions that stay disconnected this long
MAX_MESSAGES_PER_S = 60.0
SIM_SPEEDS = (1.0, 0.5, 0.25, 0.1)  # experiment-mode slow motion
MAX_STEP_TICKS = 50  # one single-step request runs at most 1 s of simulation


def discover_stages(root: Path = ROOT) -> dict[str, Path]:
    """Stages that have both a scenario and exported assets."""
    out = {}
    for path in sorted((root / "scenarios").glob("*.yaml")):
        if (root / "assets" / path.stem / "manifest.json").exists():
            out[path.stem] = path
    return out


class RateLimiter:
    def __init__(self, rate: float, burst: float):
        self.rate, self.burst, self.tokens, self.t = rate, burst, burst, time.monotonic()

    def allow(self) -> bool:
        now = time.monotonic()
        self.tokens = min(self.burst, self.tokens + (now - self.t) * self.rate)
        self.t = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False


@dataclass
class Session:
    id: str
    stage: str
    game: Game
    time_scale: float = 1.0
    sockets: set[WebSocket] = field(default_factory=set)
    task: asyncio.Task | None = None
    disconnected_since: float | None = None
    lag_ms: float = 0.0
    #: experiment-mode simulation control (always running at 1x in game mode)
    paused: bool = False
    speed: float = 1.0
    pending_steps: int = 0

    def hello(self) -> dict[str, Any]:
        s = self.game.scenario
        return {
            "type": "hello",
            "protocol": PROTOCOL_VERSION,
            "session_id": self.id,
            "stage": self.stage,
            "scene": {"name": s.name, "version": s.version},
            "manifest": f"/assets/{self.stage}/manifest.json",
            "control_hz": 1.0 / (s.physics.timestep * s.physics.control_decimation),
            "state_hz": STATE_HZ,
            "tunables": tunables.schema(self.game.base_scenario),
            "sim_speeds": list(SIM_SPEEDS),
            "plush_kinds": [{"kind": k.name, "label": k.label, "description": k.description}
                            for k in plush.KINDS.values()],
            "max_prizes": MAX_PRIZES,
        }

    def state(self) -> dict[str, Any]:
        self.sync_sim_control()
        st = self.game.state()
        st["lag_ms"] = round(self.lag_ms, 1)
        st["stage"] = self.stage
        st["sim"] = {"paused": self.paused, "speed": self.speed}
        return st

    def sync_sim_control(self) -> None:
        """Pause and slow motion exist only in experiment mode."""
        if self.game.mode != "experiment":
            self.paused, self.speed, self.pending_steps = False, 1.0, 0

    def sim_control(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        """``{"type": "sim_control", "pause": bool, "speed": float, "step": int}``;
        any subset of the fields. ``step`` runs that many control ticks
        (20 ms each) while paused."""
        def reject(reason: str) -> list[dict[str, Any]]:
            return [{"type": "event", "event": "input_rejected", "reason": reason}]

        if self.game.mode != "experiment":
            return reject("experiment_only")
        pause, speed, step = msg.get("pause"), msg.get("speed"), msg.get("step")
        if pause is not None and not isinstance(pause, bool):
            return reject("invalid_sim_control")
        if speed is not None and speed not in SIM_SPEEDS:
            return reject("invalid_sim_control")
        if step is not None and (isinstance(step, bool) or not isinstance(step, int)
                                 or not 1 <= step <= MAX_STEP_TICKS):
            return reject("invalid_sim_control")
        if step is not None and not (self.paused or pause):
            return reject("pause_first")
        if pause is not None:
            self.paused = pause
            if not pause:
                self.pending_steps = 0
        if speed is not None:
            self.speed = float(speed)
        if step is not None:
            self.pending_steps = min(MAX_STEP_TICKS, self.pending_steps + step)
        return [{"type": "event", "event": "sim_control", "paused": self.paused, "speed": self.speed},
                self.state()]

    async def send(self, ws: WebSocket, messages: list[dict[str, Any]]) -> None:
        for m in messages:
            await ws.send_text(json.dumps(m, allow_nan=False))

    async def broadcast(self, messages: list[dict[str, Any]]) -> None:
        for ws in list(self.sockets):
            try:
                await self.send(ws, messages)
            except Exception:  # noqa: BLE001 - a dead socket is cleaned up by its handler
                self.sockets.discard(ws)

    async def run(self) -> None:
        """Real-time loop: catch the simulation clock up with the wall clock.

        ``budget`` is simulation time owed to the wall clock (scaled by the
        slow-motion factor). Physics always advances in whole control ticks
        of fixed length; pausing only stops the clock.
        """
        g = self.game
        last = time.monotonic()
        budget = 0.0
        next_state = last
        while True:
            dt = g.scenario.physics.timestep * g.decimation
            now = time.monotonic()
            self.sync_sim_control()
            rate = self.time_scale * self.speed
            if not self.paused:
                budget += (now - last) * rate
            last = now
            n = min(int(budget / dt + 1e-9), MAX_CATCHUP_TICKS)
            budget -= n * dt
            if self.paused and self.pending_steps:
                n, self.pending_steps = self.pending_steps, 0
            events: list[dict[str, Any]] = []
            for _ in range(n):
                events += g.step(1)
            if budget >= dt:
                # overloaded: do not skip or stretch steps, report the delay
                self.lag_ms = budget * 1000.0 / rate
                budget = 0.0
            else:
                self.lag_ms = 0.0
            if events:
                await self.broadcast(events)
            if now >= next_state or (n and self.paused):
                next_state = now + 1.0 / STATE_HZ
                await self.broadcast([self.state()])
            await asyncio.sleep(max(0.0, min(dt / self.time_scale, next_state - time.monotonic())))


def create_app(time_scale: float = 1.0, root: Path = ROOT) -> FastAPI:
    """``time_scale`` > 1 runs the simulation faster than real time (tests only)."""
    stages = discover_stages(root)
    sessions: dict[str, Session] = {}

    async def reaper() -> None:
        while True:
            await asyncio.sleep(5.0)
            now = time.monotonic()
            for sid, s in list(sessions.items()):
                if s.disconnected_since is not None and now - s.disconnected_since > SESSION_TTL_S:
                    if s.task:
                        s.task.cancel()
                    sessions.pop(sid, None)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        task = asyncio.create_task(reaper())
        yield
        task.cancel()
        for s in sessions.values():
            if s.task:
                s.task.cancel()

    app = FastAPI(title="Crane Physics Lab", lifespan=lifespan)
    app.state.sessions = sessions

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "sessions": len(sessions), "protocol": PROTOCOL_VERSION}

    @app.get("/api/stages")
    def list_stages() -> dict[str, Any]:
        out = []
        for name, path in stages.items():
            s = Scenario.load(path)
            out.append({"name": name, "version": s.version, "description": s.description.strip(),
                        "manifest": f"/assets/{name}/manifest.json", "tunables": tunables.schema(s)})
        return {"stages": out, "default": "bridge" if "bridge" in stages else next(iter(stages), None)}

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        sid = ws.query_params.get("session") or ""
        session = sessions.get(sid)
        if session is None:
            stage = ws.query_params.get("stage") or "bridge"
            if stage not in stages:
                await ws.send_text(json.dumps({"type": "error", "reason": "unknown_stage", "stage": stage}))
                await ws.close(code=4404)
                return
            if len(sessions) >= MAX_SESSIONS:
                await ws.send_text(json.dumps({"type": "error", "reason": "too_many_sessions"}))
                await ws.close(code=4429)
                return
            session = Session(secrets.token_hex(8), stage, Game(Scenario.load(stages[stage])), time_scale)
            sessions[session.id] = session
            session.task = asyncio.create_task(session.run())
            replies = []
        else:
            replies = session.game.reconnect() if not session.game.connected else []
        session.sockets.add(ws)
        session.disconnected_since = None
        limiter = RateLimiter(MAX_MESSAGES_PER_S, MAX_MESSAGES_PER_S)
        try:
            await session.send(ws, [session.hello(), *[r for r in replies if r.get("type") == "event"],
                                    session.state()])
            while True:
                raw = await ws.receive_text()
                if not limiter.allow():
                    await session.send(ws, [{"type": "event", "event": "input_rejected", "reason": "rate_limited"}])
                    continue
                try:
                    msg = json.loads(raw, parse_constant=lambda c: math.nan)
                except ValueError:
                    await session.send(ws, [{"type": "event", "event": "input_rejected", "reason": "malformed"}])
                    continue
                if isinstance(msg, dict) and msg.get("type") == "set_stage":
                    out = await _set_stage(session, msg, stages)
                elif isinstance(msg, dict) and msg.get("type") == "sim_control":
                    out = session.sim_control(msg)
                elif isinstance(msg, dict) and msg.get("type") == "ping":
                    out = [{"type": "pong", "t": msg.get("t")}]
                else:
                    out = session.game.handle(msg)
                # replies carry the session's view of the state (stage, lag, sim control)
                out = [session.state() if m.get("type") == "state" else m for m in out]
                await session.send(ws, [_json_safe(m) for m in out])
        except WebSocketDisconnect:
            pass
        finally:
            session.sockets.discard(ws)
            if not session.sockets:
                session.game.disconnect()
                session.disconnected_since = time.monotonic()
                with suppress(Exception):
                    await ws.close()

    dist = root / "frontend" / "dist"
    app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    else:
        @app.get("/")
        def no_frontend() -> JSONResponse:
            return JSONResponse({"message": "frontend not built: run `npm run build` in frontend/ "
                                            "or use the Vite dev server (npm run dev)"})
    return app


async def _set_stage(session: Session, msg: dict[str, Any], stages: dict[str, Path]) -> list[dict[str, Any]]:
    stage = msg.get("stage")
    if stage not in stages:
        return [{"type": "event", "event": "input_rejected", "reason": "unknown_stage"}]
    out = session.game.change_stage(Scenario.load(stages[stage]))
    if any(m.get("event") == "stage_changed" for m in out):
        session.stage = stage
        out = [session.hello(), *out[:-1], session.state()]
    return out


def _json_safe(value: Any) -> Any:
    """Replace NaN/inf (never expected) so the socket never sends invalid JSON."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value
