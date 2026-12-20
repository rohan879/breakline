import type { DataIndex, SessionInfo } from "../contracts";
import {
  countsAsSimulation,
  type BestPoint,
  type SessionView,
} from "../lib/reducer";

export type ChartX = "t" | "sims";

export interface ChartPoint {
  t: number;
  sims: number;
  score: number;
}

export interface RoundMarker {
  round: number;
  /** Seconds since session start when the round completed. */
  t: number;
  /** §3 simulation count at that round.completed. */
  sims: number;
}

/** Points of the best-so-far step line (WEB §4.3). */
export function chartPoints(best: readonly BestPoint[]): ChartPoint[] {
  return best.map(({ t, sims, score }) => ({ t, sims, score }));
}

/**
 * A vertical marker at each completed round, with the §3 simulation count
 * reached by then (counted as in `best[].sims`: screen-window runs with
 * `simulated = true`, excluding `b-nothing`, `v-*` and duplicates).
 */
export function roundMarkers(view: SessionView): RoundMarker[] {
  const markers: RoundMarker[] = [];
  for (const round of view.rounds) {
    if (round.endedT === undefined) {
      continue;
    }
    const endedT = round.endedT;
    const sims = Object.values(view.runs).filter(
      (run) =>
        countsAsSimulation(run, view.baselineRunId) && run.t <= endedT,
    ).length;
    markers.push({ round: round.round, t: endedT, sims });
  }
  return markers;
}

/**
 * End of the main step line: the later of the last best point and the last
 * completed round marker (WEB §4.3), so the line never runs into the future
 * while a session is running or replaying. Null when neither exists.
 */
export function mainSeriesEnd(
  best: readonly BestPoint[],
  markers: readonly RoundMarker[],
  x: ChartX,
): number | null {
  let end: number | null = null;
  const last = best[best.length - 1];
  if (last !== undefined) {
    end = last[x];
  }
  for (const marker of markers) {
    end = end === null ? marker[x] : Math.max(end, marker[x]);
  }
  return end;
}

/** Axis label for the selected x measure. */
export function chartXLabel(x: ChartX): string {
  return x === "t" ? "Seconds since start" : "Simulations";
}

function sameAreas(a: readonly string[], b: readonly string[]): boolean {
  if (a.length !== b.length) {
    return false;
  }
  const sortedA = [...a].sort();
  const sortedB = [...b].sort();
  return sortedA.every((value, index) => value === sortedB[index]);
}

/**
 * Other sessions in `index.json` comparable to `current` (WEB §4.3): same
 * site, event, budget and priority areas, finished (completed or cancelled).
 */
export function matchingSessions(
  index: DataIndex,
  current: SessionInfo,
): SessionInfo[] {
  return index.sessions.filter((session) => {
    if (session.session_id === current.session_id) {
      return false;
    }
    if (session.status !== "completed" && session.status !== "cancelled") {
      return false;
    }
    if (session.site_id !== current.site_id) {
      return false;
    }
    if (session.brief.event_id !== current.brief.event_id) {
      return false;
    }
    if (session.brief.budget_gbp !== current.brief.budget_gbp) {
      return false;
    }
    return sameAreas(
      session.brief.priority_areas ?? [],
      current.brief.priority_areas ?? [],
    );
  });
}

export interface ComparisonLine {
  sessionId: string;
  arm: string;
  points: ChartPoint[];
}

/**
 * Whether the progress chart has anything to draw: a best point on the main
 * line or a comparison line. Round markers alone are not a series.
 */
export function chartHasData(
  main: readonly ChartPoint[],
  comparisons: readonly ComparisonLine[],
): boolean {
  return main.length > 0 || comparisons.length > 0;
}

/** Data key of the main best-so-far line in the chart rows. */
export const MAIN_KEY = "main";

/** Data key of a comparison line in the chart rows. */
export function comparisonKey(sessionId: string): string {
  return `c:${sessionId}`;
}

/** Per-row flag: the row is one of the series' own points (draw a dot). */
export function dotKey(seriesKey: string): string {
  return `${seriesKey}:dot`;
}

export type ChartRow = Record<string, number | boolean | null>;

/** Best-so-far line of another session; null when it has no feasible run. */
export function comparisonLine(
  info: SessionInfo,
  best: readonly BestPoint[],
): ComparisonLine | null {
  const points = chartPoints(best);
  if (points.length === 0) {
    return null;
  }
  return { sessionId: info.session_id, arm: info.arm.arm_id, points };
}

/**
 * Rows for the multi-series chart (WEB §4.3). Each series is a step line
 * carried from its own points up to its own end and null beyond it: the main
 * line to `mainEnd` (last best point or last completed round), each
 * comparison line to its own last point. `dotKey` flags mark the rows that
 * are a series' own points.
 */
export function mergeChartData(
  main: readonly ChartPoint[],
  mainEnd: number | null,
  comparisons: readonly ComparisonLine[],
  x: ChartX,
): ChartRow[] {
  const mainEndX = mainEnd ?? main[main.length - 1]?.[x] ?? null;
  const mainDots = new Set(main.map((point) => point[x]));
  const comparisonDots = comparisons.map(
    (line) => new Set(line.points.map((point) => point[x])),
  );

  const xs = new Set<number>();
  for (const point of main) {
    xs.add(point[x]);
  }
  if (mainEndX !== null) {
    xs.add(mainEndX);
  }
  for (const line of comparisons) {
    for (const point of line.points) {
      xs.add(point[x]);
    }
  }
  const sorted = [...xs].sort((a, b) => a - b);

  const valueAt = (
    points: readonly ChartPoint[],
    end: number | null,
    at: number,
  ): number | null => {
    if (end === null || at > end) {
      return null;
    }
    let value: number | null = null;
    for (const point of points) {
      if (point[x] <= at) {
        value = point.score;
      } else {
        break;
      }
    }
    return value;
  };

  return sorted.map((at) => {
    const row: ChartRow = {
      [x]: at,
      [MAIN_KEY]: valueAt(main, mainEndX, at),
      [dotKey(MAIN_KEY)]: mainDots.has(at),
    };
    comparisons.forEach((line, index) => {
      const key = comparisonKey(line.sessionId);
      const end = line.points[line.points.length - 1]?.[x] ?? null;
      row[key] = valueAt(line.points, end, at);
      row[dotKey(key)] = comparisonDots[index]!.has(at);
    });
    return row;
  });
}
