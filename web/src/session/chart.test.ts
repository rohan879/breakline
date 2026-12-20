import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type {
  RunMetrics,
  RunRecord,
  SessionEvent,
} from "../contracts";
import { reduceAll } from "../lib/reducer";
import {
  chartPoints,
  chartSeries,
  chartXLabel,
  roundMarkers,
} from "./chart";

function loadRecordedFixture(): SessionEvent[] {
  const path = fileURLToPath(
    new URL("../lib/__fixtures__/tiny-fixture/events.jsonl", import.meta.url),
  );
  return readFileSync(path, "utf8")
    .split("\n")
    .filter((line) => line.trim() !== "")
    .map((line) => JSON.parse(line) as SessionEvent);
}

function metrics(score: number): RunMetrics {
  return {
    properties_affected: 0,
    properties_flooded: 0,
    properties_protected: 0,
    priority_protected: 0,
    properties_newly_flooded: 0,
    newly_wet_area_m2: 0,
    deeper_area_m2: 0,
    downstream_stage_change_m: 0,
    cost_gbp: 0,
    damage_gbp: 0,
    damage_avoided_gbp: 0,
    benefit_cost_ratio: null,
    within_budget: true,
    feasible: true,
    score,
    mass_error_pct: 0,
  };
}

function runRecord(runId: string, score: number): RunRecord {
  return {
    run_id: runId,
    scheme: {
      scheme_id: runId,
      label: runId,
      origin: { kind: "ai", strategist: "direct", model: "m", round: 1 },
    },
    event_id: "e",
    window: "screen",
    simulated: true,
    metrics: metrics(score),
    diagnostics: [],
    frames_file: null,
  };
}

/** Two rounds; round 2 improves nothing and ends at t = 10 s. */
function twoRoundNoImprovement(): SessionEvent[] {
  return [
    { seq: 0, t: 0, type: "round.started", round: 1 },
    {
      seq: 1,
      t: 1,
      type: "run.completed",
      round: 1,
      record: runRecord("r1", -0.21),
    },
    {
      seq: 2,
      t: 2,
      type: "round.completed",
      round: 1,
      best_run_id: "r1",
      best_score: -0.21,
      round_llm_s: 0,
      round_sim_s: 1,
    },
    { seq: 3, t: 3, type: "round.started", round: 2 },
    {
      seq: 4,
      t: 9,
      type: "run.completed",
      round: 2,
      record: runRecord("r2", -0.33),
    },
    {
      seq: 5,
      t: 10,
      type: "round.completed",
      round: 2,
      best_run_id: "r1",
      best_score: -0.21,
      round_llm_s: 0,
      round_sim_s: 1,
    },
  ];
}

describe("progress chart data", () => {
  it("builds the step line from the best series of the tiny fixture", () => {
    const view = reduceAll(loadRecordedFixture());
    const points = chartPoints(view.best);

    // east-wall (-0.21) then west-wall (-0.035) beat the current best; the
    // do-nothing, verification and not-simulated runs never appear.
    expect(points.map((p) => p.score)).toEqual([-0.21, -0.035]);
    expect(points.map((p) => p.sims)).toEqual([1, 3]);
    expect(points[0]?.t).toBeCloseTo(0.9697, 4);
    expect(points[1]?.t).toBeCloseTo(0.9802, 4);
  });

  it("marks each completed round at its end time and simulation count (WEB §4.3)", () => {
    const view = reduceAll(loadRecordedFixture());
    const markers = roundMarkers(view);
    expect(markers).toEqual([
      { round: 1, t: view.rounds[0]?.endedT, sims: 3 },
    ]);
    expect(markers[0]?.t).toBeCloseTo(0.980974, 6);
    // An open round has no end marker.
    const open = { ...view, rounds: [{ ...view.rounds[0]!, endedT: undefined }] };
    expect(roundMarkers(open)).toEqual([]);
  });

  it("keeps markers for rounds after the last improvement (M1) and plots them on the sims axis (M2)", () => {
    const view = reduceAll(twoRoundNoImprovement());
    const markers = roundMarkers(view);
    expect(markers).toEqual([
      { round: 1, t: 2, sims: 1 },
      { round: 2, t: 10, sims: 2 },
    ]);

    // The step line is carried to the end of the session on both axes.
    const byTime = chartSeries(view.best, markers, "t");
    expect(byTime.map((p) => [p.t, p.score])).toEqual([
      [1, -0.21],
      [10, -0.21],
    ]);
    const bySims = chartSeries(view.best, markers, "sims");
    expect(bySims.map((p) => [p.sims, p.score])).toEqual([
      [1, -0.21],
      [2, -0.21],
    ]);
  });

  it("labels both x measures", () => {
    expect(chartXLabel("t")).toBe("Seconds since start");
    expect(chartXLabel("sims")).toBe("Simulations");
  });
});
