/** Pure helpers for the heads-up display and the experiment panel (unit tested). */
import type { Tunable } from "./interp";

/** Whole seconds left, rounded up, so "0" appears only when time is really up. */
export function countdownSeconds(remaining: number): number {
  return Math.max(0, Math.ceil(remaining - 1e-6));
}

/** Last seconds of the AIM countdown are highlighted and ticked. */
export const URGENT_SECONDS = 5;

export function isUrgent(remaining: number): boolean {
  return remaining <= URGENT_SECONDS;
}

/** Parameters whose value differs from the stage default (sent with a reset). */
export function changedParams(
  tunables: Tunable[],
  values: Record<string, number | number[]>,
): Record<string, number | number[]> {
  const out: Record<string, number | number[]> = {};
  for (const t of tunables) {
    const v = values[t.path];
    if (v === undefined) continue;
    const a = Array.isArray(v) ? v : [v];
    const d = Array.isArray(t.default) ? t.default : [t.default];
    if (a.some((x, i) => Math.abs(x - d[i]) > 1e-9)) out[t.path] = v;
  }
  return out;
}

/** Display a parameter value with as many decimals as its slider step needs. */
export function formatValue(value: number, step: number): string {
  const decimals = Math.max(0, Math.min(4, Math.ceil(-Math.log10(step) - 1e-9)));
  return value.toFixed(decimals);
}
