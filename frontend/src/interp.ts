/** Buffers 30 Hz server states and interpolates body poses for 60 FPS rendering. */
export interface BodyState {
  id: string;
  pos: number[];
  quat_wxyz: number[];
}

export interface StateMsg {
  type: "state";
  tick: number;
  time: number;
  phase: string;
  mode: string;
  stage?: string;
  scene: { name: string; version: number };
  bodies: BodyState[];
  claw: { x: number; y: number; z: number; fingers: number[] };
  controls_enabled: boolean;
  coin_accepted_now: boolean;
  obtained: number;
  coins_used: number;
  coins_refunded: number;
  play_id: number;
  prizes_remaining: number;
  experiment: { trials: number; obtained: number };
  last_seq: number;
  connected: boolean;
  lag_ms?: number;
  /** countdowns in simulation seconds; null when not running */
  timer?: { aim_timeout: number; aim_remaining: number | null; disconnect_remaining: number | null };
  /** current value of every tunable parameter (dotted path -> value) */
  params?: Record<string, number | number[]>;
  /** MuJoCo-frame translation of static geoms moved by a parameter (bar gap) */
  geom_offsets?: Record<string, number[]>;
  sim?: { paused: boolean; speed: number };
  /** plush id -> kind, for every plush in the machine (dropped-in ones included) */
  prize_kinds?: Record<string, string>;
  max_prizes?: number;
  /** experiment mode only */
  contacts?: Contact[];
  com?: Record<string, number[]>;
}

export interface Contact {
  body: string;
  other: string;
  pos: number[];
  /** force on `body` from `other`, world frame, N */
  force: number[];
}

export interface Tunable {
  path: string;
  label: string;
  group: string;
  min: number;
  max: number;
  step: number;
  unit: string;
  size: number;
  default: number | number[];
}

export interface Pose {
  pos: [number, number, number];
  quat: [number, number, number, number]; // w, x, y, z (MuJoCo order)
}

/** Normalised linear interpolation of quaternions along the short arc. */
export function nlerpQuat(a: readonly number[], b: readonly number[], t: number): [number, number, number, number] {
  const dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3];
  const s = dot < 0 ? -1 : 1;
  const q = [0, 1, 2, 3].map((i) => a[i] * (1 - t) + s * b[i] * t);
  const n = Math.hypot(q[0], q[1], q[2], q[3]) || 1;
  return [q[0] / n, q[1] / n, q[2] / n, q[3] / n];
}

export class StateBuffer {
  private states: { state: StateMsg; recv: number }[] = [];

  constructor(private readonly delay = 0.1, private readonly capacity = 30) {}

  /** Add a state; a simulation clock that goes backwards (stage rebuilt) clears the buffer. */
  push(state: StateMsg, recvWallSeconds: number): void {
    const last = this.states[this.states.length - 1];
    if (last && state.time < last.state.time - 1e-9) this.states = [];
    if (last && state.time === last.state.time) {
      last.state = state;
      return;
    }
    this.states.push({ state, recv: recvWallSeconds });
    if (this.states.length > this.capacity) this.states.shift();
  }

  get latest(): StateMsg | undefined {
    return this.states[this.states.length - 1]?.state;
  }

  clear(): void {
    this.states = [];
  }

  /** Simulation time to render at the given wall time (a little behind the newest state).
   *
   * The simulation clock runs at ``sim.speed`` times the wall clock and stops
   * while paused (experiment mode), so both the extrapolation and the delay
   * are scaled by that rate: a paused stage shows its newest state exactly. */
  renderTime(nowWallSeconds: number): number | undefined {
    const last = this.states[this.states.length - 1];
    if (!last) return undefined;
    const sim = last.state.sim;
    const rate = sim?.paused ? 0 : (sim?.speed ?? 1);
    const extrapolated = last.state.time + Math.min(nowWallSeconds - last.recv, 0.25) * rate;
    return extrapolated - this.delay * rate;
  }

  /** The newest buffered state at or before simulation time ``t`` (for contact overlays,
   * so they stay in step with the interpolated bodies). */
  stateAt(t: number): StateMsg | undefined {
    let found = this.states[0]?.state;
    for (const { state } of this.states) {
      if (state.time <= t + 1e-9) found = state;
      else break;
    }
    return found;
  }

  /** Interpolated poses at simulation time ``t`` (clamped to the buffered range). */
  poses(t: number): Map<string, Pose> {
    const out = new Map<string, Pose>();
    const n = this.states.length;
    if (!n) return out;
    let a = this.states[0].state;
    let b = a;
    if (t >= this.states[n - 1].state.time) {
      a = b = this.states[n - 1].state;
    } else {
      for (let i = 1; i < n; i++) {
        if (this.states[i].state.time >= t) {
          a = this.states[i - 1].state;
          b = this.states[i].state;
          break;
        }
      }
    }
    const span = b.time - a.time;
    const k = span > 0 ? Math.min(1, Math.max(0, (t - a.time) / span)) : 1;
    const bById = new Map(b.bodies.map((x) => [x.id, x]));
    for (const body of a.bodies) {
      const other = bById.get(body.id) ?? body;
      out.set(body.id, {
        pos: [0, 1, 2].map((i) => body.pos[i] * (1 - k) + other.pos[i] * k) as [number, number, number],
        quat: nlerpQuat(body.quat_wxyz, other.quat_wxyz, k),
      });
    }
    return out;
  }
}
