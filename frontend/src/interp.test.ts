import { describe, expect, it } from "vitest";
import { StateBuffer, nlerpQuat, type StateMsg } from "./interp";

function state(time: number, x: number, quat = [1, 0, 0, 0]): StateMsg {
  return {
    type: "state", tick: Math.round(time / 0.002), time, phase: "AIM", mode: "game",
    scene: { name: "bridge", version: 1 },
    bodies: [{ id: "claw_head", pos: [x, 0, 0.7], quat_wxyz: quat }],
    claw: { x, y: 0, z: 0, fingers: [0, 0, 0] }, controls_enabled: true, coin_accepted_now: false,
    obtained: 0, coins_used: 1, coins_refunded: 0, play_id: 1, prizes_remaining: 1,
    experiment: { trials: 0, obtained: 0 }, last_seq: 0, connected: true,
  };
}

describe("StateBuffer", () => {
  it("interpolates between bracketing states", () => {
    const b = new StateBuffer(0.1);
    b.push(state(1.0, 0.0), 10);
    b.push(state(1.1, 0.1), 10.1);
    expect(b.poses(1.05).get("claw_head")!.pos[0]).toBeCloseTo(0.05, 12);
    expect(b.poses(5).get("claw_head")!.pos[0]).toBeCloseTo(0.1, 12); // clamped to newest
    expect(b.poses(0).get("claw_head")!.pos[0]).toBeCloseTo(0.0, 12); // clamped to oldest
  });

  it("renders slightly in the past and clears when the simulation restarts", () => {
    const b = new StateBuffer(0.1);
    b.push(state(2.0, 0.2), 20);
    expect(b.renderTime(20.05)).toBeCloseTo(1.95, 12);
    expect(b.renderTime(25)).toBeCloseTo(2.15, 12); // extrapolation capped at 0.25 s
    b.push(state(0.02, 0.0), 21); // stage reset: time went backwards
    expect(b.latest!.time).toBe(0.02);
    expect(b.poses(0.02).get("claw_head")!.pos[0]).toBe(0);
  });

  it("follows slow motion and stops while paused", () => {
    const b = new StateBuffer(0.1);
    const slow = { ...state(3.0, 0), sim: { paused: false, speed: 0.25 } };
    b.push(slow, 30);
    expect(b.renderTime(30.2)).toBeCloseTo(3.0 + 0.2 * 0.25 - 0.1 * 0.25, 12);
    b.push({ ...state(3.1, 0), sim: { paused: true, speed: 0.25 } }, 31);
    expect(b.renderTime(31.2)).toBeCloseTo(3.1, 12); // paused: exactly the newest state
    expect(b.stateAt(3.05)!.time).toBe(3.0);
    expect(b.stateAt(3.1)!.time).toBe(3.1);
    expect(b.stateAt(1)!.time).toBe(3.0); // before the buffer: the oldest state
  });

  it("nlerp takes the short arc and stays normalised", () => {
    const q = nlerpQuat([1, 0, 0, 0], [-Math.SQRT1_2, 0, 0, -Math.SQRT1_2], 0.5);
    expect(Math.hypot(...q)).toBeCloseTo(1, 12);
    expect(q[0]).toBeGreaterThan(0.9);
  });
});
