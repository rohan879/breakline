import type { RunRecord, Window } from "../contracts";
import type { SessionView } from "../lib/reducer";
import type { MethodResult } from "../session/randomCompare";
import { median } from "./model";

/** Hours in an event window. */
export function windowHours(window: Window): number {
  return (window.end_s - window.start_s) / 3600;
}

export interface ScreenVsFull {
  screen: RunRecord;
  full: RunRecord;
}

/**
 * The session's first shortlisted verified run (`v-<id>`) with its screening
 * original, both with metrics: does the 6 h screen agree with the full run?
 */
export function screenVsFull(view: SessionView): ScreenVsFull | null {
  const ids = [...view.shortlist, ...view.verified];
  for (const id of ids) {
    if (!id.startsWith("v-") || id === "v-b-nothing") continue;
    const full = view.runs[id];
    const screen = view.runs[id.slice(2)];
    if (full?.metrics && screen?.metrics) return { screen, full };
  }
  return null;
}

/** Median simulator wall time over the session's screening runs (do-nothing included, verified runs not). */
export function screenTiming(view: SessionView): { medianS: number; runs: number } | null {
  const times = Object.values(view.runs)
    .filter((run) => run.window === "screen" && typeof run.sim_wall_s === "number")
    .map((run) => run.sim_wall_s as number);
  const m = median(times);
  return m === null ? null : { medianS: m, runs: times.length };
}

function props(n: number): string {
  return `${n} ${n === 1 ? "property" : "properties"}`;
}

/** "1.69 s" with two decimals under 10 s. */
export function formatSeconds(s: number): string {
  return s < 10 ? `${s.toFixed(2)} s` : `${s.toFixed(1)} s`;
}

/** Plain sentence comparing the screening and full runs' outcomes. */
export function screenVsFullSentence(pair: ScreenVsFull, screenH: number, fullH: number): string {
  const s = pair.screen.metrics!;
  const f = pair.full.metrics!;
  const label = pair.screen.scheme.label ?? pair.screen.run_id;
  const flooded =
    s.properties_flooded === f.properties_flooded
      ? `${s.properties_flooded} flooded in both windows`
      : `${s.properties_flooded} flooded in ${screenH} h, ${f.properties_flooded} in ${fullH} h`;
  const kept =
    s.properties_protected === f.properties_protected
      ? `${s.properties_protected} protected in both`
      : `${s.properties_protected} protected in ${screenH} h, ${f.properties_protected} in ${fullH} h`;
  return `${label}: ${flooded}, ${kept}.`;
}

/** "1 of 46" per method: feasible screens of simulated screens. */
export function foundFigure(results: readonly MethodResult[]): string {
  return results.map((r) => `${r.feasible} of ${r.simulated}`).join(" · ");
}

/** One clause per method, e.g. "Ultra-fast: 1 feasible, protects 0." */
export function foundClause(name: string, r: MethodResult): string {
  if (r.feasible === 0) return `${name}: none feasible in ${r.simulated}.`;
  return `${name}: ${r.feasible} feasible, the best protects ${props(r.bestProtected ?? 0)}.`;
}
