import type { Diagnostic, LlmCall, RunRecord, Scheme } from "../contracts";
import type { TileState } from "./layout";

export type ModelBadge = "UF" | "STD" | "OPUS" | "NSGA" | "RAND";

/**
 * Model badge for the tile header (WEB §4.1).
 *
 * `Scheme.origin.model` is the served model (AI §4), which for an Ultra-fast
 * router call is the base model; the request says which arm was asked, so
 * the call's `model_requested` decides. Without a call (older logs), fall
 * back to the origin model.
 */
export function modelBadge(
  scheme: Scheme,
  call?: LlmCall | null,
): ModelBadge | null {
  const origin = scheme.origin;
  if (origin.kind === "nsga") {
    return "NSGA";
  }
  if (origin.kind === "random") {
    return "RAND";
  }
  const requested = call?.model_requested;
  const model =
    typeof requested === "string" && requested !== ""
      ? requested
      : origin.model;
  if (origin.kind !== "ai" || model === null || model === undefined) {
    return null;
  }
  const lower = model.toLowerCase();
  if (lower.includes("opus") || lower.includes("claude")) {
    return "OPUS";
  }
  if (lower.includes("ultrafast") || lower.includes("ultra-fast")) {
    return "UF";
  }
  return "STD";
}

/** Strategist name shown in the tile header. */
export function strategistLabel(run: RunRecord, fallback?: string): string {
  const origin = run.scheme.origin;
  if (origin.strategist !== undefined && origin.strategist !== null && origin.strategist !== "") {
    return origin.strategist;
  }
  if (origin.kind === "baseline") {
    return "Do nothing";
  }
  if (origin.kind === "random" || origin.kind === "nsga") {
    return origin.kind;
  }
  return fallback ?? origin.kind;
}

export function tileState(
  run: RunRecord,
): Exclude<TileState, "pending"> {
  if (!run.simulated) {
    return "not_simulated";
  }
  if (run.metrics === null || !run.metrics.feasible) {
    return "infeasible";
  }
  return "feasible";
}

/**
 * WEB §4.1: every simulated run renders the map canvas, including infeasible
 * ones; only `simulated = false` runs have no canvas.
 */
export function tileHasCanvas(state: TileState): boolean {
  return state === "feasible" || state === "infeasible";
}

const SEVERITY_RANK: Record<Diagnostic["severity"], number> = {
  critical: 3,
  warning: 2,
  info: 1,
};

/** First diagnostic with severity `critical`, if any. */
export function firstCriticalMessage(run: RunRecord): string | undefined {
  return run.diagnostics?.find((d) => d.severity === "critical")?.message;
}

/** Highest-severity diagnostic message, first in log order on ties. */
export function topDiagnosticMessage(run: RunRecord): string | undefined {
  let best: Diagnostic | undefined;
  for (const diagnostic of run.diagnostics ?? []) {
    if (
      best === undefined ||
      SEVERITY_RANK[diagnostic.severity] > SEVERITY_RANK[best.severity]
    ) {
      best = diagnostic;
    }
  }
  return best?.message;
}
