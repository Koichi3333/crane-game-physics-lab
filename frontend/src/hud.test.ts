import { describe, expect, it } from "vitest";
import { changedParams, countdownSeconds, formatValue, isUrgent } from "./hud";
import type { Tunable } from "./interp";

const t = (path: string, def: number | number[], size = 1): Tunable => ({
  path, label: path, group: "g", min: -1, max: 1, step: 0.01, unit: "", size, default: def,
});

describe("hud", () => {
  it("counts down in whole seconds, rounding up", () => {
    expect(countdownSeconds(30)).toBe(30);
    expect(countdownSeconds(29.98)).toBe(30);
    expect(countdownSeconds(0.01)).toBe(1);
    expect(countdownSeconds(0)).toBe(0);
    expect(countdownSeconds(-1)).toBe(0);
    expect(isUrgent(5)).toBe(true);
    expect(isUrgent(5.1)).toBe(false);
  });

  it("sends only parameters that differ from the defaults", () => {
    const ts = [t("a", 0.5), t("b", [0, 0, 0], 3), t("c", 0.1)];
    expect(changedParams(ts, { a: 0.5, b: [0, 0, 0], c: 0.1 })).toEqual({});
    expect(changedParams(ts, { a: 0.4, b: [0, 0.01, 0], c: 0.1 })).toEqual({ a: 0.4, b: [0, 0.01, 0] });
  });

  it("formats values to the slider precision", () => {
    expect(formatValue(0.15, 0.005)).toBe("0.150");
    expect(formatValue(0.5, 0.05)).toBe("0.50");
    expect(formatValue(1, 1)).toBe("1");
  });
});
