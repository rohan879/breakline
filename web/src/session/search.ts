import type { Brief, RunRecord } from "../contracts";
import { formatGbpCompact } from "../lib/format";
import { countsAsSimulation, type SessionView } from "../lib/reducer";
import type { BuildingState, LineStyle, StageLine, XY } from "../stage/types";
import type { BuildingStatus } from "../wall/buildingStatus";
import type { WallRun } from "../wall/layout";
import { topDiagnosticMessage } from "../wall/tileInfo";

/** Ideas proposed, screens simulated (EVALUATION §4 rule) and feasible screens so far. */
export interface SearchCounts {
  ideas: number;
  simulated: number;
  feasible: number;
}

export function searchCounts(view: SessionView): SearchCounts {
  let ideas = 0;
  for (const round of view.rounds) {
    for (const schemes of Object.values(round.proposed)) {
      ideas += schemes.length;
    }
  }
  let simulated = 0;
  let feasible = 0;
  for (const run of Object.values(view.runs)) {
    if (countsAsSimulation(run, view.baselineRunId)) {
      simulated++;
      if (run.metrics?.feasible) feasible++;
    }
  }
  return { ideas, simulated, feasible };
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** J11 headline, e.g. "119 ideas. 46 simulated. One passed." */
export function searchHeadline(counts: SearchCounts, searching = false): string {
  const passed =
    counts.feasible === 0
      ? searching
        ? "None passed yet."
        : "None passed."
      : counts.feasible === 1
        ? "One passed."
        : `${counts.feasible} passed.`;
  return `${plural(counts.ideas, "idea", "ideas")}. ${counts.simulated} simulated. ${passed}`;
}

/**
 * The payoff beat's featured run: the highest-scoring simulated screen run
 * that failed the brief (earliest on a tie). Chosen by rule, never by id.
 */
export function featuredFailedRun(view: SessionView): WallRun | null {
  let best: WallRun | null = null;
  for (const run of Object.values(view.runs)) {
    if (!countsAsSimulation(run, view.baselineRunId)) continue;
    const m = run.metrics;
    if (m === null || m.feasible) continue;
    if (
      best === null ||
      m.score > best.metrics!.score ||
      (m.score === best.metrics!.score && run.t < best.t)
    ) {
      best = run;
    }
  }
  return best;
}

/** Best feasible screen run so far (the reducer's best-so-far series). */
export function bestFeasibleRun(view: SessionView): WallRun | null {
  const last = view.best[view.best.length - 1];
  return last === undefined ? null : (view.runs[last.runId] ?? null);
}

function metres(value: number): string {
  return `${value.toFixed(2)} m`;
}

/**
 * Every reason a simulated run failed the brief, from its metrics and the
 * brief's limits (IMPACTS §5 feasibility), plus the compiler's critical
 * findings (the compiler half of feasibility).
 */
export function failureReasons(run: RunRecord, brief: Brief): string[] {
  const m = run.metrics;
  if (m === null) return [];
  const reasons: string[] = [];
  const maxNew = brief.max_new_flooded_properties ?? 0;
  if (m.properties_newly_flooded > maxNew) {
    reasons.push(
      `Floods ${plural(m.properties_newly_flooded, "property", "properties")} that stay dry without it; the brief allows ${maxNew}.`,
    );
  }
  if (!m.within_budget) {
    reasons.push(
      `Costs ${formatGbpCompact(m.cost_gbp)} against a ${formatGbpCompact(brief.budget_gbp)} budget.`,
    );
  }
  const maxRise = brief.max_downstream_rise_m ?? 0.05;
  if (m.downstream_stage_change_m > maxRise) {
    reasons.push(
      `Raises the river downstream by ${metres(m.downstream_stage_change_m)}; the brief allows ${metres(maxRise)}.`,
    );
  }
  for (const d of run.diagnostics ?? []) {
    if (d.severity === "critical" && d.source === "compiler") {
      reasons.push(`${d.message}.`);
    }
  }
  return reasons;
}

/** The payoff sentence, from the featured run's own numbers. */
export function payoffSentence(run: RunRecord): string {
  const m = run.metrics!;
  const parts: string[] = [];
  if (m.properties_newly_flooded > 0) {
    parts.push(`flood ${m.properties_newly_flooded} others`);
  }
  if (!m.within_budget) parts.push("break the budget");
  const keeps = `would keep ${plural(m.properties_protected, "property", "properties")} dry`;
  const but = parts.length > 0 ? `, but ${parts.join(" and ")}` : ", but fails the brief";
  return `The AI's best-looking idea ${keeps}${but}. The simulator caught it.`;
}

/** Copy for the best-feasible card; never claims protection the run did not give. */
export function feasibleSummary(run: RunRecord, doNothingFlooded: number | null): string {
  const m = run.metrics!;
  const cost = `${formatGbpCompact(m.cost_gbp)}, screening ±50%`;
  if (m.properties_protected === 0 && m.properties_newly_flooded === 0) {
    const still =
      doNothingFlooded === null
        ? ""
        : ` ${plural(doNothingFlooded, "property", "properties")} still flood.`;
    return `Feasible, but it changes nothing:${still} 0 newly flooded · ${cost}.`;
  }
  return `Feasible: ${m.properties_protected} stay dry, ${m.properties_newly_flooded} newly flooded · ${cost}.`;
}

export type ProposalMark = "failed" | "feasible" | "unsimulated" | "pending";

export interface RoundStripEntry {
  round: number;
  /** Seconds since session start when the round completed; null while running. */
  endedT: number | null;
  proposals: number;
  simulated: number;
  feasible: number;
  marks: ProposalMark[];
}

function runMark(run: RunRecord): ProposalMark {
  if (!run.simulated) return "unsimulated";
  return run.metrics?.feasible ? "feasible" : "failed";
}

/** One entry per round: proposal marks in arrival order, counts and finish time. */
export function roundStrip(view: SessionView, startT: number): RoundStripEntry[] {
  return view.rounds.map((round) => {
    const proposals = Object.values(round.proposed).reduce((n, s) => n + s.length, 0);
    const marks: ProposalMark[] = [];
    let simulated = 0;
    let feasible = 0;
    for (const runId of round.runIds) {
      const run = view.runs[runId];
      if (run === undefined) continue;
      const mark = runMark(run);
      marks.push(mark);
      if (countsAsSimulation(run, view.baselineRunId)) {
        simulated++;
        if (mark === "feasible") feasible++;
      }
    }
    // Simulated first, then the rest, so the counts read left to right.
    const order: Record<ProposalMark, number> = { failed: 0, feasible: 0, unsimulated: 1, pending: 2 };
    marks.sort((a, b) => order[a] - order[b]);
    while (marks.length < proposals) marks.push("pending");
    return {
      round: round.round,
      endedT: round.endedT === undefined ? null : Math.max(0, round.endedT - startT),
      proposals,
      simulated,
      feasible,
      marks,
    };
  });
}

/** A stage line with an optional fade (0 = full, 1 = gone) for older rounds. */
export type SearchLine = StageLine & { fade?: number };

/** Fade applied to lines from rounds before the current one. */
export const OLDER_ROUND_FADE = 0.65;

function styleOf(run: RunRecord): LineStyle {
  if (!run.simulated) return "unsimulated";
  return run.metrics?.feasible ? "feasible" : "failed";
}

/** Coordinates of each compiled element of a run (`ElementStats.line`). */
export function runLines(run: RunRecord): XY[][] {
  const out: XY[][] = [];
  for (const stats of run.element_stats ?? []) {
    const line = stats.line;
    if (line !== undefined && line !== null && line.length >= 2) {
      out.push(line.map(([x, y]) => [x, y] as XY));
    }
  }
  return out;
}

/**
 * The AI's proposals as stage lines up to `uptoRound`: failed, feasible or
 * not simulated (duplicates have no compiled lines and are skipped). Rounds
 * before `uptoRound` fade; `highlight` (and the best feasible run) draw as
 * "best" at full strength.
 */
export function searchLines(
  view: SessionView,
  uptoRound: number,
  highlight: string | null,
): SearchLine[] {
  const bestId = bestFeasibleRun(view)?.run_id ?? null;
  const lines: SearchLine[] = [];
  for (const round of view.rounds) {
    if (round.round > uptoRound) continue;
    for (const runId of round.runIds) {
      const run = view.runs[runId];
      if (run === undefined) continue;
      const strong = runId === highlight || runId === bestId;
      const style: LineStyle = runId === bestId || (runId === highlight && run.metrics?.feasible) ? "best" : styleOf(run);
      const fade = strong || round.round === uptoRound ? 0 : OLDER_ROUND_FADE;
      runLines(run).forEach((coords, i) => {
        lines.push({ id: `${runId}#${i}`, coords, style, fade });
      });
    }
  }
  return lines;
}

/** Wall/building status names mapped onto the stage's building states. */
export function stageBuildings(
  statuses: readonly BuildingStatus[] | null,
): Map<number, BuildingState> {
  const out = new Map<number, BuildingState>();
  if (statuses === null) return out;
  statuses.forEach((status, id) => {
    if (status === "flooded") out.set(id, "flooded");
    else if (status === "protected") out.set(id, "kept");
    else if (status === "newly_flooded") out.set(id, "newly");
  });
  return out;
}

/** Length of a polyline in metres. */
export function lineLength(coords: readonly XY[]): number {
  let total = 0;
  for (let i = 1; i < coords.length; i++) {
    total += Math.hypot(coords[i]![0] - coords[i - 1]![0], coords[i]![1] - coords[i - 1]![1]);
  }
  return total;
}

/** Point halfway along a polyline, for anchored labels. */
export function lineMidpoint(coords: readonly XY[]): XY | null {
  if (coords.length === 0) return null;
  const half = lineLength(coords) / 2;
  let walked = 0;
  for (let i = 1; i < coords.length; i++) {
    const a = coords[i - 1]!;
    const b = coords[i]!;
    const seg = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (walked + seg >= half && seg > 0) {
      const f = (half - walked) / seg;
      return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
    }
    walked += seg;
  }
  return coords[coords.length - 1]!;
}

/**
 * Origin line for an AI proposal's Under-the-hood sheet (WEB §4.2), e.g.
 * "targeted · round 8 · session 40173eee · from r02-s1-0".
 */
export function aiOriginLine(run: RunRecord & { round?: number | null }, sessionId: string): string {
  const origin = run.scheme.origin;
  const parts = [
    origin.strategist ?? origin.kind,
    `round ${origin.round ?? run.round ?? "—"}`,
    `session ${sessionId}`,
  ];
  const parents = origin.parent_ids ?? [];
  if (parents.length > 0) {
    parts.push(`from ${parents.join(", ")}`);
  }
  return parts.join(" · ");
}

/** Tile reason line: the top diagnostic, or the feasible verdict. */
export function tileReason(run: RunRecord): string | null {
  const m = run.metrics;
  if (run.simulated && m !== null && m.feasible) {
    return m.properties_protected === 0 && m.properties_newly_flooded === 0
      ? "Feasible · changes nothing"
      : "Feasible";
  }
  return topDiagnosticMessage(run) ?? null;
}
