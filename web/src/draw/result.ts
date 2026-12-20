import type { AreaInfo, Brief, Diagnostic, Event, RunMetrics, RunRecord, Window } from "../contracts";
import { formatGbpCompact } from "../lib/format";
import type { BuildingState, XY } from "../stage/types";

/** Python `Brief` defaults (CONTRACTS §12). */
export const DEFAULT_MAX_NEW_FLOODED = 0;
export const DEFAULT_MAX_DOWNSTREAM_RISE_M = 0.05;

export interface SandboxBuilding {
  id: number;
  units: number;
  area_id: string | null;
  centroid: XY;
}

/**
 * Per-building state for "with your line" and "without" (do nothing), from the
 * logged `flooded_buildings` lists (never from the 5 cm BLF max layer, WEB §4.1).
 * Outbuildings (`units = 0`) stay neutral.
 */
export function compareStates(
  buildings: readonly SandboxBuilding[],
  runFlooded: readonly number[],
  baseFlooded: readonly number[],
): { withLine: Map<number, BuildingState>; without: Map<number, BuildingState> } {
  const units = new Map(buildings.map((b) => [b.id, b.units]));
  const run = new Set(runFlooded);
  const base = new Set(baseFlooded);
  const withLine = new Map<number, BuildingState>();
  const without = new Map<number, BuildingState>();
  for (const id of base) {
    if (!(units.get(id)! > 0)) continue;
    without.set(id, "flooded");
    withLine.set(id, run.has(id) ? "flooded" : "kept");
  }
  for (const id of run) {
    if (!(units.get(id)! > 0) || base.has(id)) continue;
    withLine.set(id, "newly");
  }
  return { withLine, without };
}

function plural(n: number, one: string, many: string): string {
  return n === 1 ? one : many;
}

/** The verdict in two serif lines, from the run's own metrics. */
export function verdictLines(metrics: RunMetrics): { dry: string; instead: string } {
  const p = metrics.properties_protected;
  const n = metrics.properties_newly_flooded;
  return {
    dry: p === 0 ? "None stay dry." : `${p} ${plural(p, "stays", "stay")} dry.`,
    instead: n === 0 ? "No one floods instead." : `${n} ${plural(n, "floods", "flood")} instead.`,
  };
}

export function areaNames(ids: Iterable<string>, areas: readonly AreaInfo[]): string[] {
  const set = new Set(ids);
  return areas.filter((a) => set.has(a.id)).map((a) => a.name);
}

export function joinNames(names: readonly string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/** One plain sentence explaining the verdict. */
export function verdictSentence(
  metrics: RunMetrics,
  states: ReadonlyMap<number, BuildingState>,
  buildings: readonly SandboxBuilding[],
  areas: readonly AreaInfo[],
  subject = "Your line",
): string {
  const byId = new Map(buildings.map((b) => [b.id, b]));
  const kept: SandboxBuilding[] = [];
  const newly: SandboxBuilding[] = [];
  for (const [id, s] of states) {
    const b = byId.get(id);
    if (!b) continue;
    if (s === "kept") kept.push(b);
    if (s === "newly") newly.push(b);
  }
  const names = joinNames(areaNames(kept.flatMap((b) => (b.area_id ? [b.area_id] : [])), areas));
  const p = metrics.properties_protected;
  const n = metrics.properties_newly_flooded;
  const where = names ? ` in ${names}` : "";
  const keeps = `keeps ${p} ${plural(p, "property", "properties")} dry${where}`;
  const pushes = `pushes water onto ${newly.length} ${plural(newly.length, "building", "buildings")} elsewhere: ${n} ${plural(n, "property", "properties")} that stayed dry with no defence`;
  if (p > 0 && n > 0) return `${subject} ${keeps} but ${pushes}.`;
  if (p > 0) return `${subject} ${keeps} and floods no one else.`;
  if (n > 0) return `${subject} keeps no property dry and ${pushes}.`;
  return `${subject} changes no property's outcome in this flood.`;
}

/** Why the run fails the brief (IMPACTS §5), each reason from the metrics. Empty = meets it. */
export function briefFailures(metrics: RunMetrics, brief: Brief): string[] {
  const reasons: string[] = [];
  const maxNew = brief.max_new_flooded_properties ?? DEFAULT_MAX_NEW_FLOODED;
  const maxRise = brief.max_downstream_rise_m ?? DEFAULT_MAX_DOWNSTREAM_RISE_M;
  if (metrics.properties_newly_flooded > maxNew) {
    reasons.push(maxNew === 0 ? "no new flooding allowed" : `at most ${maxNew} newly flooded allowed`);
  }
  if (!metrics.within_budget) {
    reasons.push(`over the ${formatGbpCompact(brief.budget_gbp)} budget`);
  }
  if (metrics.downstream_stage_change_m > maxRise) {
    reasons.push(
      `raises the river downstream by ${metrics.downstream_stage_change_m.toFixed(2)} m (limit ${maxRise.toFixed(2)} m)`,
    );
  }
  if (!metrics.feasible && reasons.length === 0) reasons.push("fails a rule of your brief");
  return reasons;
}

/** "£12.75M" with the ±50% screening band as a range. */
export function costBand(costGbp: number): { cost: string; band: string } {
  return {
    cost: formatGbpCompact(costGbp),
    band: `${formatGbpCompact(costGbp * 0.5)}–${formatGbpCompact(costGbp * 1.5)}`,
  };
}

export interface Cluster {
  ids: number[];
  units: number;
  centroid: XY;
  areas: string[];
}

/** Single-link clusters of buildings within `linkM` metres, largest (by properties) first. */
export function clusterBuildings(buildings: readonly SandboxBuilding[], linkM = 120): Cluster[] {
  const parent = buildings.map((_, i) => i);
  const find = (i: number): number => (parent[i] === i ? i : (parent[i] = find(parent[i]!)));
  for (let i = 0; i < buildings.length; i++) {
    for (let j = i + 1; j < buildings.length; j++) {
      const a = buildings[i]!.centroid;
      const b = buildings[j]!.centroid;
      if (Math.hypot(a[0] - b[0], a[1] - b[1]) <= linkM) parent[find(i)] = find(j);
    }
  }
  const groups = new Map<number, SandboxBuilding[]>();
  buildings.forEach((b, i) => {
    const root = find(i);
    groups.set(root, [...(groups.get(root) ?? []), b]);
  });
  return [...groups.values()]
    .map((g) => ({
      ids: g.map((b) => b.id),
      units: g.reduce((s, b) => s + b.units, 0),
      centroid: [
        g.reduce((s, b) => s + b.centroid[0], 0) / g.length,
        g.reduce((s, b) => s + b.centroid[1], 0) / g.length,
      ] as XY,
      areas: [...new Set(g.flatMap((b) => (b.area_id ? [b.area_id] : [])))],
    }))
    .sort((a, b) => b.units - a.units || a.ids[0]! - b.ids[0]!);
}

export function buildingsInState(
  buildings: readonly SandboxBuilding[],
  states: ReadonlyMap<number, BuildingState>,
  state: BuildingState,
): SandboxBuilding[] {
  return buildings.filter((b) => states.get(b.id) === state);
}

export function diagnosticXY(d: Diagnostic): XY | null {
  const loc = d.location;
  if (!Array.isArray(loc)) return null;
  const [x, y] = loc;
  return typeof x === "number" && typeof y === "number" && Number.isFinite(x) && Number.isFinite(y) ? [x, y] : null;
}

/** Diagnostics that explain the result on the map: critical first, then warnings, with a location. */
export function pinnedDiagnostics(record: RunRecord): Diagnostic[] {
  const rank = { critical: 0, warning: 1, info: 2 } as const;
  return (record.diagnostics ?? [])
    .filter((d) => diagnosticXY(d) !== null && d.severity !== "info")
    .sort((a, b) => rank[a.severity] - rank[b.severity]);
}

/** Compiler rejections that stop a run from being simulated. */
export function blockingIssues(record: RunRecord): Diagnostic[] {
  if (record.simulated) return [];
  return (record.diagnostics ?? []).filter((d) => d.severity === "critical" && d.source === "compiler");
}

/** UTC instant of a window offset (seconds since the window start). */
export function windowTime(event: Event, window: Window, offsetS: number): Date {
  return new Date(Date.parse(event.start_utc) + (window.start_s + offsetS) * 1000);
}

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function hhmm(d: Date): string {
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
}

/** "06:00–12:00 Thu 2 Nov" for the screen window. */
export function windowLabel(event: Event, window: Window): string {
  const start = windowTime(event, window, 0);
  const end = windowTime(event, window, window.end_s - window.start_s);
  return `${hhmm(start)}–${hhmm(end)} ${DAYS[start.getUTCDay()]} ${start.getUTCDate()} ${MONTHS[start.getUTCMonth()]}`;
}

/** "06:00 Thu 2 Nov". */
export function timeDayLabel(d: Date): string {
  return `${hhmm(d)} ${DAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
}

/** "6 h" for a window length. */
export function windowHours(window: Window): string {
  const h = (window.end_s - window.start_s) / 3600;
  return `${Number.isInteger(h) ? h : h.toFixed(1)} h`;
}

/** The frame nearest the event's recorded peak. */
export function peakFrameIndex(event: Event, window: Window, frameTimesS: readonly number[]): number {
  const peak = Date.parse(event.peak_utc);
  let best = 0;
  let bestD = Infinity;
  frameTimesS.forEach((t, i) => {
    const d = Math.abs(windowTime(event, window, t).getTime() - peak);
    if (d < bestD) {
      best = i;
      bestD = d;
    }
  });
  return best;
}

export function dateLabel(utc: string): string {
  const d = new Date(utc);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}
