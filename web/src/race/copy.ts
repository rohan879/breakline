import { formatScore } from "../lib/format";
import type { SessionView } from "../lib/reducer";
import { bestFeasibleRun } from "../session/search";
import { finalBest, type RaceSummary, type SessionClock } from "./model";

function secs(t: number): string {
  return `${t.toFixed(1)} s`;
}

function props(n: number): string {
  return `${n} ${n === 1 ? "property" : "properties"}`;
}

/** Properties kept dry by the run that set the target (the side whose final best equals it). */
export function targetProtected(
  target: number | null,
  finalA: SessionView | null,
  finalB: SessionView | null,
): number | null {
  if (target === null) return null;
  for (const view of [finalA, finalB]) {
    if (view !== null && finalBest(view) === target) {
      return bestFeasibleRun(view)?.metrics?.properties_protected ?? null;
    }
  }
  return null;
}

/**
 * The race's explanatory line: what the target is, what it protects, and the
 * speed comparison only when WEB §4.5 allows one (two unequal positive times).
 */
export function raceNote(
  summary: RaceSummary,
  nameA: string,
  nameB: string,
  feasibleA: boolean,
  feasibleB: boolean,
  protectedByTarget: number | null,
): string {
  const { target, a, b } = summary;
  if (target === null) {
    return "Neither model found a feasible line, so there is no target to race to.";
  }
  const score = formatScore(target).replace("-", "−");
  const what =
    feasibleA && feasibleB
      ? `Target ${score} is the lower of the two models' best feasible scores`
      : `Target ${score} is the best feasible score either model found`;
  const protects = protectedByTarget === null ? "" : `, and it protects ${props(protectedByTarget)}`;
  return `${what}${protects}. ${speedNote(a, b, nameA, nameB)}`;
}

function speedNote(a: SessionClock, b: SessionClock, nameA: string, nameB: string): string {
  if (a.reachedT === null && b.reachedT === null) return "No speed multiple: neither reached it.";
  if (a.reachedT === null) return `No speed multiple: ${nameA} never reached it.`;
  if (b.reachedT === null) return `No speed multiple: ${nameB} never reached it.`;
  if (a.reachedT <= 0 || b.reachedT <= 0 || a.reachedT === b.reachedT) {
    return `Both reached it (${secs(a.reachedT)} vs ${secs(b.reachedT)}); no speed multiple.`;
  }
  const faster = a.reachedT < b.reachedT ? nameA : nameB;
  const ratio = Math.max(a.reachedT, b.reachedT) / Math.min(a.reachedT, b.reachedT);
  return `${faster} reached it ${ratio.toFixed(1)}× sooner (${secs(a.reachedT)} vs ${secs(b.reachedT)}).`;
}

export interface SideResult {
  /** Big figure: the time to target, "not reached", or the running clock. */
  figure: string;
  caption: string;
  state: "reached" | "not_reached" | "running";
}

/** One side's result at the shared clock: revealed only once its time comes. */
export function sideResult(clock: SessionClock, clockT: number, hasFeasible: boolean, startT: number): SideResult {
  const elapsed = Math.max(0, clockT - startT);
  if (clock.reachedT !== null && elapsed >= clock.reachedT) {
    return { figure: secs(clock.reachedT), caption: "reached the target", state: "reached" };
  }
  if (elapsed >= clock.endT) {
    return {
      figure: "not reached",
      caption: hasFeasible ? "did not reach the target" : "no feasible run",
      state: "not_reached",
    };
  }
  return { figure: secs(elapsed), caption: "searching", state: "running" };
}
