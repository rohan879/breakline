import type { SessionView } from "../lib/reducer";
import { bestFeasibleRun } from "../session/search";
import { finalBest, type RaceSummary, type SessionClock } from "./model";

function secs(t: number): string {
  return `${t.toFixed(1)} s`;
}

function properties(n: number): string {
  if (n === 0) return "no properties";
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
 * The race's explanatory line in plain words (the target score stays on the
 * chart axis): what the defence that sets the target protects, when each
 * model reached it, and a speed multiple only when WEB §4.5 allows one (two
 * unequal positive times).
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
    return "Neither model found a defence that meets the brief, so there is no target to race to.";
  }
  const protects = protectedByTarget === null ? "" : `protects ${properties(protectedByTarget)}`;
  const what =
    feasibleA && feasibleB
      ? protects === ""
        ? "Both models found defences that meet the brief; the target is the weaker of their best, so both can reach it."
        : `Both models found defences that meet the brief; the target is the weaker of their best, so both can reach it, and it ${protects}.`
      : protects === ""
        ? "The only defence either model found that meets the brief."
        : `The only defence either model found that meets the brief ${protects}.`;
  return `${what} ${timingNote(a, b, nameA, nameB, feasibleA && feasibleB)}`;
}

function timingNote(
  a: SessionClock,
  b: SessionClock,
  nameA: string,
  nameB: string,
  bothFeasible: boolean,
): string {
  const aReached = a.reachedT !== null;
  const bReached = b.reachedT !== null;
  if (aReached && bReached) {
    const base = `${nameA} reached it at ${secs(a.reachedT!)}; ${nameB} at ${secs(b.reachedT!)}.`;
    if (a.reachedT! <= 0 || b.reachedT! <= 0 || a.reachedT === b.reachedT) return base;
    const faster = a.reachedT! < b.reachedT! ? nameA : nameB;
    const ratio = Math.max(a.reachedT!, b.reachedT!) / Math.min(a.reachedT!, b.reachedT!);
    return `${base} ${faster} got there ${ratio.toFixed(1)}× sooner.`;
  }
  const verb = bothFeasible ? "reached it" : "found it";
  if (aReached) return `${nameA} ${verb} at ${secs(a.reachedT!)}; ${nameB} never did.`;
  if (bReached) return `${nameB} ${verb} at ${secs(b.reachedT!)}; ${nameA} never did.`;
  return "Neither model reached it.";
}

/**
 * One line naming each arm's time waiting on the model, from the
 * `session.completed` totals; null until both recordings carry them.
 */
export function llmNote(
  a: SessionView | null,
  b: SessionView | null,
  nameA: string,
  nameB: string,
): string | null {
  const la = a?.totals?.llm_s;
  const lb = b?.totals?.llm_s;
  if (la === undefined || lb === undefined) return null;
  return `${nameA} spent ${secs(la)} waiting on the model, ${nameB} ${secs(lb)}.`;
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
