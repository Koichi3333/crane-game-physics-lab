/** Keyboard / button input -> protocol messages (spec §4: arrows/WASD + Space, C for coin). */
export type Direction = [number, number]; // MuJoCo X (right), Y (into the cabinet)

const KEY_DIRS: Record<string, Direction> = {
  ArrowLeft: [-1, 0], KeyA: [-1, 0],
  ArrowRight: [1, 0], KeyD: [1, 0],
  ArrowUp: [0, 1], KeyW: [0, 1],
  ArrowDown: [0, -1], KeyS: [0, -1],
};

export function keyDirection(code: string): Direction | undefined {
  return KEY_DIRS[code];
}

/** Combine every held direction into one move vector with |v| <= 1. */
export function combine(held: Iterable<Direction>): Direction {
  let x = 0;
  let y = 0;
  for (const [dx, dy] of held) {
    x += dx;
    y += dy;
  }
  x = Math.max(-1, Math.min(1, x));
  y = Math.max(-1, Math.min(1, y));
  const n = Math.hypot(x, y);
  return n > 1 ? [x / n, y / n] : [x, y];
}

/** Produces sequenced input messages; the server rejects any seq it has seen. */
export class InputSequencer {
  constructor(private seq = 0) {}

  /** Continue after the server's last accepted sequence number (reconnect). */
  syncFromServer(lastSeq: number): void {
    this.seq = Math.max(this.seq, lastSeq);
  }

  move(dir: Direction) {
    return { type: "input", seq: ++this.seq, move: [dir[0], dir[1]], action: "aim" as const };
  }

  drop() {
    return { type: "input", seq: ++this.seq, move: [0, 0], action: "drop" as const };
  }
}

let coinCounter = 0;
export function newCoinRequestId(): string {
  coinCounter += 1;
  return `c-${Date.now().toString(36)}-${coinCounter}`;
}
