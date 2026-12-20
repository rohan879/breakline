import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type {
  ArmId,
  DataIndex,
  RunMetrics,
  RunRecord,
  SessionEvent,
  SessionInfo,
} from "../contracts";
import { reduceAll } from "../lib/reducer";
import {
  MAIN_KEY,
  chartHasData,
  chartPoints,
  chartXLabel,
  comparisonKey,
  dotKey,
  mainSeriesEnd,
  mergeChartData,
  matchingSessions,
  roundMarkers,
  type ComparisonLine,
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

    // The main line ends at the last completed round on both axes.
    expect(mainSeriesEnd(view.best, markers, "t")).toBe(10);
    expect(mainSeriesEnd(view.best, markers, "sims")).toBe(2);
  });

  it("labels both x measures", () => {
    expect(chartXLabel("t")).toBe("Seconds since start");
    expect(chartXLabel("sims")).toBe("Simulations");
  });

  it("has no data when there is no best point and no comparison line", () => {
    // Round markers alone (no feasible run yet) still make rows, but the
    // chart shows its empty state instead of an empty plot.
    const markers = [{ round: 1, t: 2, sims: 1 }];
    const rows = mergeChartData([], mainSeriesEnd([], markers, "t"), [], "t");
    expect(rows.length).toBeGreaterThan(0);
    expect(chartHasData([], [])).toBe(false);
    expect(chartHasData([{ t: 1, sims: 1, score: -0.1 }], [])).toBe(true);
    expect(
      chartHasData([], [
        {
          sessionId: "other",
          arm: "standard",
          points: [{ t: 1, sims: 1, score: -0.2 }],
        },
      ]),
    ).toBe(true);
  });
});

function sessionInfo(
  sessionId: string,
  overrides: {
    siteId?: string;
    eventId?: string;
    budget?: number;
    areas?: string[];
    arm?: ArmId;
    status?: SessionInfo["status"];
  } = {},
): SessionInfo {
  return {
    session_id: sessionId,
    created_utc: "2026-12-19T00:00:00Z",
    site_id: overrides.siteId ?? "bewdley",
    brief: {
      site_id: overrides.siteId ?? "bewdley",
      event_id: overrides.eventId ?? "nov2000",
      climate_uplift_pct: 0,
      budget_gbp: overrides.budget ?? 15_000_000,
      priority_areas: overrides.areas ?? ["severnside_north", "beales_corner"],
      max_new_flooded_properties: 0,
      max_downstream_rise_m: 0.05,
      notes: "",
    },
    arm: {
      arm_id: overrides.arm ?? "ultrafast",
      provider: "fireworks",
      proposer_model: "m",
      feedback: true,
      escalation: true,
      max_session_usd: 1,
      rounds: 8,
      strategists: 4,
      schemes_per_call: 4,
      verify_top: 4,
      seed: 0,
    },
    status: overrides.status ?? "completed",
  };
}

describe("progress chart comparison lines (WEB §4.3)", () => {
  it("matches other sessions with the same site, event, budget and priority areas", () => {
    const current = sessionInfo("current");
    const index: DataIndex = {
      sites: [],
      sessions: [
        current,
        sessionInfo("same-reordered-areas", {
          areas: ["beales_corner", "severnside_north"],
          arm: "random",
        }),
        sessionInfo("cancelled", { status: "cancelled", arm: "nsga" }),
        sessionInfo("other-site", { siteId: "ironbridge" }),
        sessionInfo("other-event", { eventId: "oct1998" }),
        sessionInfo("other-budget", { budget: 10_000_000 }),
        sessionInfo("other-areas", { areas: ["beales_corner"] }),
        sessionInfo("running", { status: "running" }),
        sessionInfo("failed", { status: "failed" }),
      ],
    };
    expect(matchingSessions(index, current).map((s) => s.session_id)).toEqual([
      "same-reordered-areas",
      "cancelled",
    ]);
  });

  it("ends the main line at R8 (29.7 s) while a comparison runs to 67 s (session 40173eee)", () => {
    // Session 40173eee: its only feasible best is at 29.4 s; the R8 round
    // completes at 29.7 s. Comparison nsga ca5a runs to 67.3 s.
    const main = [
      { t: 29.4, sims: 1, score: 96.72, runId: "r08-s2-3" },
    ];
    const markers = [{ round: 8, t: 29.7, sims: 2 }];
    const lines: ComparisonLine[] = [
      {
        sessionId: "nsga-ca5a",
        arm: "nsga",
        points: [
          { t: 10, sims: 1, score: 5 },
          { t: 67.3, sims: 5, score: 60 },
        ],
      },
    ];
    const mainEnd = mainSeriesEnd(main, markers, "t");
    expect(mainEnd).toBe(29.7);

    const rows = mergeChartData(main, mainEnd, lines, "t");
    expect(rows.map((row) => row.t)).toEqual([10, 29.4, 29.7, 67.3]);
    // Main: value from its point to its end, null after; dot only at 29.4.
    expect(rows.map((row) => row[MAIN_KEY])).toEqual([
      null,
      96.72,
      96.72,
      null,
    ]);
    expect(rows.map((row) => row[dotKey(MAIN_KEY)])).toEqual([
      false,
      true,
      false,
      false,
    ]);
    // Comparison: carried between its own points, null after its last point.
    const key = comparisonKey("nsga-ca5a");
    expect(rows.map((row) => row[key])).toEqual([5, 5, 5, 60]);
    expect(rows.map((row) => row[dotKey(key)])).toEqual([
      true,
      false,
      false,
      true,
    ]);

    // Same ends on the simulations axis (best at sims 1, R8 marker at sims 2).
    const bySims = mergeChartData(main, 2, lines, "sims");
    expect(bySims.map((row) => row.sims)).toEqual([1, 2, 5]);
    expect(bySims.map((row) => row[MAIN_KEY])).toEqual([96.72, 96.72, null]);
    expect(bySims.map((row) => row[dotKey(MAIN_KEY)])).toEqual([
      true,
      false,
      false,
    ]);
    expect(bySims.map((row) => row[key])).toEqual([5, 5, 60]);
  });

  it("ends each series at its own last point without comparisons", () => {
    const main = [{ t: 1, sims: 1, score: -0.2 }];
    expect(mergeChartData(main, null, [], "t")).toEqual([
      { t: 1, main: -0.2, [dotKey(MAIN_KEY)]: true },
    ]);
  });
});
