import { describe, expect, it } from "vitest";
import { InputSequencer, combine, keyDirection, newCoinRequestId } from "./input";

describe("input", () => {
  it("maps keys to MuJoCo directions (right = +X, up = +Y into the cabinet)", () => {
    expect(keyDirection("ArrowRight")).toEqual([1, 0]);
    expect(keyDirection("KeyW")).toEqual([0, 1]);
    expect(keyDirection("ArrowDown")).toEqual([0, -1]);
    expect(keyDirection("Space")).toBeUndefined();
  });

  it("combines held directions into a vector of length <= 1", () => {
    const d = combine([[1, 0], [0, 1]]);
    expect(Math.hypot(...d)).toBeCloseTo(1, 12);
    expect(combine([[1, 0], [-1, 0]])).toEqual([0, 0]);
    expect(combine([[1, 0], [1, 0]])).toEqual([1, 0]);
  });

  it("never reuses a sequence number, also after syncing with the server", () => {
    const s = new InputSequencer();
    expect(s.move([1, 0]).seq).toBe(1);
    s.syncFromServer(10);
    expect(s.drop().seq).toBe(11);
    s.syncFromServer(3); // an old state cannot move the counter back
    expect(s.move([0, 1]).seq).toBe(12);
  });

  it("creates unique coin request ids", () => {
    const ids = new Set(Array.from({ length: 50 }, () => newCoinRequestId()));
    expect(ids.size).toBe(50);
  });
});
