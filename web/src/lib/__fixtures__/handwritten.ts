import type {
  Brief,
  LlmCall,
  RunMetrics,
  RunRecord,
  Scheme,
  SessionEvent,
  SessionInfo,
  SessionTotals,
} from "../../contracts";

const brief: Brief = {
  site_id: "tiny",
  event_id: "nov2000",
  budget_gbp: 2_000_000,
  priority_areas: ["area-a"],
  max_new_flooded_properties: 0,
  max_downstream_rise_m: 0.05,
};

function metrics(overrides: Partial<RunMetrics>): RunMetrics {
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
    mass_error_pct: 0.1,
    ...overrides,
  };
}

function aiScheme(
  id: string,
  label: string,
  strategist: string,
  round: number,
): Scheme {
  return {
    scheme_id: id,
    label,
    origin: {
      kind: "ai",
      strategist,
      model: "deepseek-v4p1-flash-1214-ultrafast",
      round,
    },
  };
}

function screenRun(
  runId: string,
  scheme: Scheme,
  opts: {
    feasible: boolean;
    score: number;
    protectedProperties?: number;
    simulated?: boolean;
  },
): RunRecord {
  return {
    run_id: runId,
    scheme,
    event_id: "nov2000",
    window: "screen",
    simulated: opts.simulated ?? true,
    metrics: metrics({
      properties_affected: 12,
      properties_flooded: opts.feasible ? 4 : 9,
      properties_protected: opts.protectedProperties ?? 0,
      priority_protected: 0,
      properties_newly_flooded: 0,
      cost_gbp: opts.feasible ? 900_000 : 2_500_000,
      within_budget: opts.feasible,
      feasible: opts.feasible,
      score: opts.score,
    }),
    diagnostics: opts.feasible
      ? []
      : [
          {
            code: "over_budget",
            severity: "critical",
            source: "impacts",
            message: "Cost exceeds the brief budget",
          },
        ],
  };
}

function baselineRun(runId: string, window: "screen" | "full"): RunRecord {
  return {
    run_id: runId,
    scheme: { scheme_id: "b-nothing", label: "Do nothing", origin: { kind: "baseline" } },
    event_id: "nov2000",
    window,
    simulated: true,
    metrics: metrics({
      properties_affected: 12,
      properties_flooded: 9,
      properties_protected: 0,
      score: 0,
    }),
  };
}

function verifiedRun(runId: string, scheme: Scheme, score: number): RunRecord {
  return {
    run_id: runId,
    scheme,
    event_id: "nov2000",
    window: "full",
    simulated: true,
    metrics: metrics({
      properties_affected: 12,
      properties_flooded: 4,
      properties_protected: 5,
      score,
    }),
  };
}

function llmCall(): LlmCall {
  return {
    provider: "fireworks",
    model_requested: "auto",
    model_served: "deepseek-v4p1-flash-1214-ultrafast",
    latency_s: 2.4,
    ttft_s: 1.1,
    tokens_in: 900,
    tokens_cached: 0,
    tokens_out: 480,
    cost_usd: 0.001,
    ok: true,
  };
}

const sessionAInfo: SessionInfo = {
  session_id: "handwritten-a",
  created_utc: "2026-12-17T10:00:00Z",
  site_id: "tiny",
  brief,
  arm: {
    arm_id: "ultrafast",
    provider: "fireworks",
    proposer_model: "deepseek-v4p1-flash-1214-ultrafast",
    feedback: true,
    escalation: true,
    rounds: 2,
    strategists: 2,
    schemes_per_call: 2,
  },
  status: "completed",
  title: "Handwritten session A",
};

const s1a = aiScheme("s1-a", "Bank wall A", "s1", 1);
const s1b = aiScheme("s1-b", "Bank wall B", "s1", 1);
const s2a = aiScheme("s2-a", "Embankment A", "s2", 1);
const s2b = aiScheme("s2-b", "Embankment B", "s2", 1);

const rS1a = screenRun("r-s1a", s1a, {
  feasible: true,
  score: 12.5,
  protectedProperties: 3,
});
const rS2a = screenRun("r-s2a", s2a, { feasible: false, score: 0 });
// A duplicate reuses the original's metrics with simulated=false (AI.md dedup).
const rS1bDuplicate = screenRun("r-s1b", s1b, {
  feasible: true,
  score: 12.5,
  protectedProperties: 3,
  simulated: false,
});
const rS2b = screenRun("r-s2b", s2b, {
  feasible: true,
  score: 18.0,
  protectedProperties: 5,
});

const totalsA: SessionTotals = {
  runs: 7,
  rounds: 2,
  llm_calls: 2,
  llm_s: 2.4,
  sim_s: 2.5,
  tokens_in: 1800,
  tokens_out: 960,
  cost_usd: { fireworks: 0.002 },
};

/**
 * Session A: two rounds with interleaved events (proposals and run results
 * arrive as each call returns), a duplicate run with simulated=false, a
 * second round with 0 runs, an escalated event and a verification stage.
 */
export const sessionA: SessionEvent[] = [
  { seq: 0, t: 0.0, type: "session.started", session: sessionAInfo },
  {
    seq: 1,
    t: 0.2,
    type: "run.completed",
    round: null,
    record: baselineRun("b-nothing", "screen"),
  },
  { seq: 2, t: 0.5, type: "round.started", round: 1 },
  {
    seq: 3,
    t: 2.0,
    type: "proposals.received",
    round: 1,
    strategist: "s1",
    call: llmCall(),
    schemes: [s1a, s1b],
  },
  { seq: 4, t: 2.5, type: "run.completed", round: 1, record: rS1a },
  {
    seq: 5,
    t: 2.8,
    type: "proposals.received",
    round: 1,
    strategist: "s2",
    call: llmCall(),
    schemes: [s2a, s2b],
  },
  { seq: 6, t: 3.0, type: "run.completed", round: 1, record: rS2a },
  { seq: 7, t: 3.1, type: "run.completed", round: 1, record: rS1bDuplicate },
  { seq: 8, t: 3.2, type: "run.completed", round: 1, record: rS2b },
  {
    seq: 9,
    t: 3.5,
    type: "round.completed",
    round: 1,
    best_run_id: "r-s2b",
    best_score: 18.0,
    round_llm_s: 1.5,
    round_sim_s: 1.3,
  },
  {
    seq: 10,
    t: 4.0,
    type: "escalated",
    round: 1,
    strategist: "s2",
    reason: "low score",
    model: "claude-opus-5-5",
  },
  { seq: 11, t: 4.1, type: "round.started", round: 2 },
  {
    seq: 12,
    t: 5.0,
    type: "proposals.received",
    round: 2,
    strategist: "s1",
    call: null,
    schemes: [],
    parse_errors: ["proposer returned invalid JSON"],
  },
  {
    seq: 13,
    t: 5.1,
    type: "round.completed",
    round: 2,
    best_run_id: null,
    best_score: null,
    round_llm_s: 0.9,
    round_sim_s: 0.0,
  },
  {
    seq: 14,
    t: 5.5,
    type: "verification.started",
    run_ids: ["v-b-nothing", "v-r-s2b"],
  },
  {
    seq: 15,
    t: 6.0,
    type: "run.completed",
    round: null,
    record: baselineRun("v-b-nothing", "full"),
  },
  {
    seq: 16,
    t: 6.2,
    type: "run.completed",
    round: null,
    record: verifiedRun("v-r-s2b", s2b, 17.2),
  },
  {
    seq: 17,
    t: 6.3,
    type: "session.completed",
    shortlist: ["v-r-s2b"],
    totals: totalsA,
    memo: "Two rounds; round 2 produced no proposals.",
    cancelled: false,
  },
];

const sessionBInfo: SessionInfo = {
  session_id: "handwritten-b",
  created_utc: "2026-12-17T11:00:00Z",
  site_id: "tiny",
  brief,
  arm: {
    arm_id: "ultrafast",
    provider: "fireworks",
    proposer_model: "deepseek-v4p1-flash-1214-ultrafast",
    feedback: true,
    escalation: false,
    rounds: 8,
    strategists: 1,
    schemes_per_call: 2,
  },
  status: "cancelled",
  title: "Handwritten session B",
};

const x0001 = aiScheme("x0001", "Cancelled round scheme", "s1", 1);
const rX0001 = screenRun("r-x0001", x0001, {
  feasible: true,
  score: 7.5,
  protectedProperties: 2,
});

const totalsB: SessionTotals = {
  runs: 2,
  rounds: 1,
  llm_calls: 1,
  llm_s: 0.8,
  sim_s: 0.7,
  tokens_in: 900,
  tokens_out: 480,
  cost_usd: { fireworks: 0.001 },
};

/**
 * Session B: cancelled after round 1. The shortlist holds the screen-window
 * run IDs so far and the session emits no verification stage (CONTRACTS §6).
 */
export const sessionB: SessionEvent[] = [
  { seq: 0, t: 0.0, type: "session.started", session: sessionBInfo },
  {
    seq: 1,
    t: 0.1,
    type: "run.completed",
    round: null,
    record: baselineRun("b-nothing", "screen"),
  },
  { seq: 2, t: 0.2, type: "round.started", round: 1 },
  {
    seq: 3,
    t: 1.0,
    type: "proposals.received",
    round: 1,
    strategist: "s1",
    call: llmCall(),
    schemes: [x0001],
  },
  { seq: 4, t: 1.5, type: "run.completed", round: 1, record: rX0001 },
  {
    seq: 5,
    t: 1.8,
    type: "round.completed",
    round: 1,
    best_run_id: "r-x0001",
    best_score: 7.5,
    round_llm_s: 0.8,
    round_sim_s: 0.7,
  },
  {
    seq: 6,
    t: 1.9,
    type: "session.completed",
    shortlist: ["r-x0001"],
    totals: totalsB,
    memo: null,
    cancelled: true,
  },
];
