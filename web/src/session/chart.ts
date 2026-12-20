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
 * Data for the step line: the best points, plus the last best carried to the
 * end of the session so the line spans every round marker.
 */
export function chartSeries(
  best: readonly BestPoint[],
  markers: readonly RoundMarker[],
  x: ChartX,
): ChartPoint[] {
  const points = chartPoints(best);
  const last = points[points.length - 1];
  if (last === undefined) {
    return points;
  }
  let maxX = last[x];
  for (const marker of markers) {
    maxX = Math.max(maxX, marker[x]);
  }
  if (maxX > last[x]) {
    points.push({ ...last, [x]: maxX });
  }
  return points;
}

/** Axis label for the selected x measure. */
export function chartXLabel(x: ChartX): string {
  return x === "t" ? "Seconds since start" : "Simulations";
}
