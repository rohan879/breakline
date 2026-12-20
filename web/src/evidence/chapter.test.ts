import { describe, expect, it } from "vitest";

import type { RunMetrics, RunRecord, SessionInfo } from "../contracts";
import { initialSessionView, type SessionView } from "../lib/reducer";
import {
  formatSeconds,
  foundClause,
  foundFigure,
  screenTiming,
  screenVsFull,
  screenVsFullSentence,
  windowHours,
} from "./chapter";

function metrics(o: Partial<RunMetrics>): RunMetrics {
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
    score: 0,
    mass_error_pct: 0,
    ...o,
  };
}

function run(id: string, o: Partial<RunRecord> = {}): SessionView["runs"][string] {
  return {
    run_id: id,
    scheme: { scheme_id: id, label: "Load Street short wall", origin: { kind: "ai" } },
    event_id: "nov2000",
    window: "screen",
    simulated: true,
    metrics: metrics({}),
    t: 0,
    round: null,
    ...o,
  };
}

function view(runs: SessionView["runs"][string][], shortlist: string[] = []): SessionView {
  return { ...initialSessionView(), runs: Object.fromEntries(runs.map((r) => [r.run_id, r])), shortlist };
}

describe("evidence chapter numbers", () => {
  it("event windows in hours", () => {
    expect(windowHours({ start_s: 115200, end_s: 136800 })).toBe(6);
    expect(windowHours({ start_s: 3600, end_s: 176400 })).toBe(48);
  });

  it("pairs the shortlisted verified run with its screening original", () => {
    const v = view(
      [
        run("r08-s2-3", { metrics: metrics({ score: -0.0901, properties_flooded: 163 }) }),
        run("v-r08-s2-3", { window: "full", metrics: metrics({ score: -0.0773, properties_flooded: 163 }) }),
        run("v-b-nothing", { window: "full" }),
      ],
      ["v-r08-s2-3"],
    );
    const pair = screenVsFull(v)!;
    expect(pair.screen.run_id).toBe("r08-s2-3");
    expect(pair.full.run_id).toBe("v-r08-s2-3");
    expect(screenVsFullSentence(pair, 6, 48)).toBe(
      "Load Street short wall: 163 flooded in both windows, 0 protected in both.",
    );
  });

  it("medians screening sim times, do-nothing included, verified runs not", () => {
    const v = view([
      run("b-nothing", { sim_wall_s: 1.5 }),
      run("r1", { sim_wall_s: 1.6 }),
      run("r2", { sim_wall_s: 1.8 }),
      run("dup", { simulated: false, sim_wall_s: null }),
      run("v-r1", { window: "full", sim_wall_s: 12 }),
    ]);
    expect(screenTiming(v)).toEqual({ medianS: 1.6, runs: 3 });
    expect(formatSeconds(1.6924)).toBe("1.69 s");
  });

  it("reports what each method found", () => {
    const info = {} as SessionInfo;
    const uf = { info, simulated: 46, feasible: 1, bestProtected: 0 };
    const std = { info, simulated: 51, feasible: 0, bestProtected: null };
    expect(foundFigure([uf, std])).toBe("1 of 46 · 0 of 51");
    expect(foundClause("Ultra-fast", uf)).toBe("Ultra-fast: 1 feasible, the best protects 0 properties.");
    expect(foundClause("Standard", std)).toBe("Standard: none feasible in 51.");
  });
});
