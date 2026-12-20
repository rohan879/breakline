import { describe, expect, it } from "vitest";

import type { Brief, DataIndex, Diagnostic, RunMetrics, RunRecord, Scheme, SessionEvent, SessionInfo } from "../contracts";
import { reduceAll } from "../lib/reducer";
import { pickRandomComparison } from "./randomCompare";
import {
  aiOriginLine,
  failureReasons,
  feasibleSummary,
  featuredFailedRun,
  lineLength,
  lineMidpoint,
  OLDER_ROUND_FADE,
  payoffSentence,
  roundStrip,
  searchCounts,
  searchHeadline,
  searchLines,
  stageBuildings,
} from "./search";

const BRIEF: Brief = {
  site_id: "bewdley",
  event_id: "nov2000",
  climate_uplift_pct: 0,
  budget_gbp: 15_000_000,
  priority_areas: ["severnside_north"],
  max_new_flooded_properties: 0,
  max_downstream_rise_m: 0.05,
  notes: "",
};

function metrics(o: Partial<RunMetrics> = {}): RunMetrics {
  return {
    properties_affected: 0,
    properties_flooded: 0,
    properties_protected: 0,
    priority_protected: 0,
    properties_newly_flooded: 0,
    newly_wet_area_m2: 0,
    deeper_area_m2: 0,
    downstream_stage_change_m: 0,
    cost_gbp: 1_000_000,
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

function scheme(id: string, label = id): Scheme {
  return { scheme_id: id, label, origin: { kind: "ai", strategist: "direct", round: 1 } };
}

function record(id: string, o: Partial<RunRecord> = {}): RunRecord {
  return {
    run_id: id,
    scheme: scheme(id),
    event_id: "nov2000",
    window: "screen",
    simulated: true,
    metrics: metrics(),
    diagnostics: [],
    element_stats: [
      { index: 0, kind: "wall", length_m: 10, mean_height_m: 1, max_height_m: 1, footprint_cells: 1, line: [[0, 0], [10, 0]] },
    ],
    ...o,
  };
}

function info(o: Partial<SessionInfo> = {}): SessionInfo {
  return {
    session_id: "s",
    created_utc: "2026-12-19T00:00:00Z",
    site_id: "bewdley",
    brief: BRIEF,
    arm: {
      arm_id: "ultrafast",
      provider: "fireworks",
      proposer_model: null,
      feedback: true,
      escalation: true,
      max_session_usd: 1.5,
      rounds: 8,
      strategists: 4,
      schemes_per_call: 4,
      verify_top: 4,
      seed: 0,
    },
    status: "completed",
    title: "",
    ...o,
  };
}

let seq = 0;
function ev(t: number, body: Record<string, unknown>): SessionEvent {
  return { seq: seq++, t, ...body } as unknown as SessionEvent;
}
function run(t: number, round: number | null, r: RunRecord): SessionEvent {
  return ev(t, { type: "run.completed", round, record: r });
}

/** Two rounds: a do-nothing reference, failed, feasible, duplicate and rejected proposals. */
function session(): SessionEvent[] {
  seq = 0;
  return [
    ev(0, { type: "session.started", session: info() }),
    run(0.5, null, record("b-nothing", { metrics: metrics({ properties_flooded: 163, score: 0 }) })),
    ev(1, { type: "round.started", round: 1 }),
    ev(2, { type: "proposals.received", round: 1, strategist: "direct", call: null, schemes: [scheme("r01-s0-0"), scheme("r01-s0-1"), scheme("r01-s0-2")] }),
    run(3, 1, record("r01-s0-0", { metrics: metrics({ feasible: false, score: 145, within_budget: false, properties_protected: 107, properties_newly_flooded: 22, cost_gbp: 19_600_000 }) })),
    run(3.1, 1, record("r01-s0-1", { simulated: false, metrics: null })),
    run(3.2, 1, record("r01-s0-2", { metrics: metrics({ feasible: false, score: -5 }) })),
    ev(4, { type: "round.completed", round: 1, best_run_id: null, best_score: null, round_llm_s: 1, round_sim_s: 1 }),
    ev(4, { type: "round.started", round: 2 }),
    ev(5, { type: "proposals.received", round: 2, strategist: "direct", call: null, schemes: [scheme("r02-s0-0"), scheme("r02-s0-1")] }),
    // A higher score, but a duplicate (not simulated): never featured.
    run(6, 2, record("r02-s0-0", { simulated: false, metrics: metrics({ feasible: false, score: 999 }), element_stats: [] })),
    run(7, 2, record("r02-s0-1", { metrics: metrics({ feasible: true, score: -0.09, cost_gbp: 1_160_000 }) })),
    ev(8, { type: "round.completed", round: 2, best_run_id: "r02-s0-1", best_score: -0.09, round_llm_s: 1, round_sim_s: 1 }),
    // Verified full-window run: excluded from counts and the featured rule.
    run(9, null, record("v-r01-s0-0", { window: "full", metrics: metrics({ feasible: false, score: 500 }) })),
  ];
}

describe("search counts and headline", () => {
  it("counts proposals, simulated screens (EVALUATION §4) and feasible screens", () => {
    const counts = searchCounts(reduceAll(session()));
    expect(counts).toEqual({ ideas: 5, simulated: 3, feasible: 1 });
    expect(searchHeadline(counts)).toBe("5 ideas. 3 simulated. One passed.");
  });

  it("says none passed and pluralises", () => {
    expect(searchHeadline({ ideas: 1, simulated: 0, feasible: 0 })).toBe("1 idea. 0 simulated. None passed.");
    expect(searchHeadline({ ideas: 119, simulated: 46, feasible: 3 })).toBe("119 ideas. 46 simulated. 3 passed.");
  });
});

describe("featured failed run (payoff beat rule)", () => {
  it("is the highest-scoring simulated screen run that failed the brief", () => {
    expect(featuredFailedRun(reduceAll(session()))?.run_id).toBe("r01-s0-0");
  });

  it("takes the earlier run on a tied score", () => {
    seq = 100;
    const events = [
      ev(0, { type: "session.started", session: info() }),
      run(2, 1, record("late", { metrics: metrics({ feasible: false, score: 10 }) })),
      run(1, 1, record("early", { metrics: metrics({ feasible: false, score: 10 }) })),
    ];
    expect(featuredFailedRun(reduceAll(events))?.run_id).toBe("early");
  });

  it("is null when every simulated run passed", () => {
    seq = 200;
    const events = [ev(0, { type: "session.started", session: info() }), run(1, 1, record("ok"))];
    expect(featuredFailedRun(reduceAll(events))).toBeNull();
  });
});

describe("failure reasons (IMPACTS §5 feasibility)", () => {
  const diag = (o: Partial<Diagnostic>): Diagnostic => ({
    code: "crosses_building",
    severity: "critical",
    source: "compiler",
    element_index: 0,
    message: "Crosses 3 buildings at ch 1076 m",
    location: null,
    value: null,
    ...o,
  });

  it("names every limit the run broke, from its metrics and the brief", () => {
    const r = record("r", {
      metrics: metrics({ feasible: false, within_budget: false, cost_gbp: 19_600_000, properties_newly_flooded: 22, downstream_stage_change_m: 0.08 }),
      diagnostics: [
        diag({}),
        diag({ source: "impacts", message: "+22 properties newly flooded near ch 898 m" }),
        diag({ severity: "warning", message: "open end" }),
      ],
    });
    expect(failureReasons(r, BRIEF)).toEqual([
      "Floods 22 properties that stay dry without it; the brief allows 0.",
      "Costs £19.6M against a £15M budget.",
      "Raises the river downstream by 0.08 m; the brief allows 0.05 m.",
      "Crosses 3 buildings at ch 1076 m.",
    ]);
  });

  it("allows newly flooded properties up to the brief's limit", () => {
    const r = record("r", { metrics: metrics({ feasible: false, properties_newly_flooded: 2 }) });
    expect(failureReasons(r, { ...BRIEF, max_new_flooded_properties: 2 })).toEqual([]);
  });
});

describe("payoff and best-feasible copy", () => {
  it("states the featured run's numbers", () => {
    const r = record("r06-s0-0", {
      metrics: metrics({ feasible: false, within_budget: false, properties_protected: 107, properties_newly_flooded: 22 }),
    });
    expect(payoffSentence(r)).toBe(
      "The AI's best-looking idea would keep 107 properties dry, but flood 22 others and break the budget. The simulator caught it.",
    );
  });

  it("says a feasible run that protects nobody changes nothing", () => {
    const r = record("r08-s2-3", { metrics: metrics({ cost_gbp: 1_160_000 }) });
    expect(feasibleSummary(r, 163)).toBe(
      "Feasible, but it changes nothing: 163 properties still flood. 0 newly flooded · £1.2M, screening ±50%.",
    );
  });
});

describe("round strip", () => {
  it("lists each round's proposals, simulated count, feasible count and finish time", () => {
    const strip = roundStrip(reduceAll(session()), 0);
    expect(strip.map(({ round, endedT, proposals, simulated, feasible }) => ({ round, endedT, proposals, simulated, feasible }))).toEqual([
      { round: 1, endedT: 4, proposals: 3, simulated: 2, feasible: 0 },
      { round: 2, endedT: 8, proposals: 2, simulated: 1, feasible: 1 },
    ]);
    expect(strip[0]!.marks).toEqual(["failed", "failed", "unsimulated"]);
    expect(strip[1]!.marks).toEqual(["feasible", "unsimulated"]);
  });
});

describe("search lines", () => {
  it("styles lines by verdict, fades older rounds and marks the best feasible", () => {
    const lines = searchLines(reduceAll(session()), 2, null);
    const byRun = Object.fromEntries(lines.map((l) => [l.id.split("#")[0], l]));
    expect(byRun["r01-s0-0"]).toMatchObject({ style: "failed", fade: OLDER_ROUND_FADE });
    expect(byRun["r01-s0-1"]).toMatchObject({ style: "unsimulated", fade: OLDER_ROUND_FADE });
    expect(byRun["r02-s0-1"]).toMatchObject({ style: "best", fade: 0 });
    // Duplicates carry no compiled lines; the do-nothing and verified runs are not proposals in a round.
    expect(byRun["r02-s0-0"]).toBeUndefined();
    expect(byRun["b-nothing"]).toBeUndefined();
  });

  it("shows only rounds up to the current one; a highlighted run stays at full strength", () => {
    const lines = searchLines(reduceAll(session()), 1, "r01-s0-2");
    expect(lines.map((l) => l.id.split("#")[0])).toEqual(["r01-s0-0", "r01-s0-1", "r01-s0-2"]);
    expect(lines.find((l) => l.id.startsWith("r01-s0-2"))!.fade).toBe(0);
  });
});

describe("geometry helpers", () => {
  it("measures and halves a polyline", () => {
    expect(lineLength([[0, 0], [3, 4], [3, 10]])).toBe(11);
    expect(lineMidpoint([[0, 0], [3, 4], [3, 10]])).toEqual([3, 4.5]);
  });

  it("maps wall statuses onto stage building states", () => {
    expect([...stageBuildings(["none", "flooded", "protected", "newly_flooded"])]).toEqual([
      [1, "flooded"],
      [2, "kept"],
      [3, "newly"],
    ]);
  });
});

describe("AI origin line (WEB §4.2)", () => {
  it("names the strategist, round, session and parents", () => {
    const r = record("r", { scheme: { scheme_id: "r", label: "r", origin: { kind: "ai", strategist: "targeted", round: 8, parent_ids: ["r02-s1-0"] } } });
    expect(aiOriginLine(r, "40173eee")).toBe("targeted · round 8 · session 40173eee · from r02-s1-0");
  });

  it("falls back to the kind and the run's round, and omits absent parents", () => {
    const r = record("x0001", { scheme: { scheme_id: "x0001", label: "x0001", origin: { kind: "random" } } });
    expect(aiOriginLine({ ...r, round: 3 }, "s")).toBe("random · round 3 · session s");
  });
});

describe("random-search comparison pick", () => {
  it("takes the first completed random session on the same brief", () => {
    const index: DataIndex = {
      sites: [],
      sessions: [
        info({ session_id: "z-random", arm: { ...info().arm, arm_id: "random" } }),
        info({ session_id: "a-random", arm: { ...info().arm, arm_id: "random" } }),
        info({ session_id: "b-other-budget", arm: { ...info().arm, arm_id: "random" }, brief: { ...BRIEF, budget_gbp: 1 } }),
        info({ session_id: "c-nsga", arm: { ...info().arm, arm_id: "nsga" } }),
      ],
    };
    expect(pickRandomComparison(index, info())?.session_id).toBe("a-random");
    expect(pickRandomComparison({ ...index, sessions: [] }, info())).toBeNull();
  });
});
