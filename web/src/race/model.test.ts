import { describe, expect, it } from "vitest";

import type {
  ArmConfig,
  DataIndex,
  RunMetrics,
  RunRecord,
  SessionEvent,
  SessionInfo,
} from "../contracts";
import { sessionA, sessionB } from "../lib/__fixtures__/handwritten";
import { reduceAll } from "../lib/reducer";
import {
  bestFourOfRound,
  clockAt,
  columnClock,
  dueEntries,
  finalBest,
  finalResultLabel,
  mergeTimeline,
  miniSlots,
  racePair,
  racePath,
  raceSummary,
  speedupText,
  targetScore,
  timeToTarget,
} from "./model";

function metrics(overrides: Partial<RunMetrics> = {}): RunMetrics {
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
    ...overrides,
  };
}

function sessionInfo(
  overrides: Partial<SessionInfo> = {},
): SessionInfo {
  return {
    session_id: "s",
    created_utc: "2026-12-19T00:00:00Z",
    site_id: "bewdley",
    brief: {
      site_id: "bewdley",
      event_id: "nov2000",
      climate_uplift_pct: 0,
      budget_gbp: 15_000_000,
      priority_areas: [],
      max_new_flooded_properties: 0,
      max_downstream_rise_m: 0.05,
      notes: "",
    },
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
    ...overrides,
  };
}

function started(seq: number, t: number, info?: SessionInfo): SessionEvent {
  return {
    seq,
    t,
    type: "session.started",
    session: info ?? sessionInfo(),
  };
}

function runEvent(
  seq: number,
  t: number,
  runId: string,
  score: number,
  opts: {
    feasible?: boolean;
    window?: "screen" | "full";
    simulated?: boolean;
    round?: number | null;
  } = {},
): SessionEvent {
  const record: RunRecord = {
    run_id: runId,
    scheme: {
      scheme_id: runId,
      label: runId,
      origin: { kind: "ai", strategist: "direct", round: opts.round ?? 1 },
    },
    event_id: "nov2000",
    window: opts.window ?? "screen",
    simulated: opts.simulated ?? true,
    metrics: metrics({ score, feasible: opts.feasible ?? true }),
    diagnostics: [],
  };
  return { seq, t, type: "run.completed", round: opts.round ?? 1, record };
}

function completed(seq: number, t: number): SessionEvent {
  return {
    seq,
    t,
    type: "session.completed",
    shortlist: [],
    totals: {
      runs: 0,
      rounds: 0,
      llm_calls: 0,
      llm_s: 0,
      sim_s: 0,
      tokens_in: 0,
      tokens_out: 0,
      cost_usd: {},
    },
    memo: null,
    cancelled: false,
  };
}

describe("default target (WEB §4.5)", () => {
  it("is the lower of the two sessions' final best feasible scores", () => {
    expect(targetScore([0.6857, 0.4])).toBe(0.4);
    expect(targetScore([-0.0901, -0.2])).toBe(-0.2);
    expect(targetScore([0])).toBe(0);
  });

  it("uses the one feasible best when the other session has none", () => {
    expect(targetScore([-0.0901, null])).toBe(-0.0901);
    expect(targetScore([null, 0.52])).toBe(0.52);
  });

  it("leaves the target unset when no session has a feasible score", () => {
    expect(targetScore([null, null])).toBeNull();
    expect(targetScore([])).toBeNull();
  });
});

describe("time to target (WEB §4.5)", () => {
  it("matches the hand calculation on the handwritten sessions", () => {
    // A's feasible screen scores: 12.5 at 2.5 s, 18.0 at 3.2 s (best 18.0);
    // B's: 7.5 at 1.5 s (best 7.5). Target = min(18.0, 7.5) = 7.5.
    // A first reaches 7.5 at its 2.5 s run (12.5); B at its 1.5 s run.
    const summary = raceSummary(sessionA, sessionB);
    expect(summary.target).toBe(7.5);
    expect(summary.a.reachedT).toBeCloseTo(2.5, 10);
    expect(summary.a.endT).toBeCloseTo(6.3, 10);
    expect(summary.b.reachedT).toBeCloseTo(1.5, 10);
    expect(summary.b.endT).toBeCloseTo(1.9, 10);
  });

  it("shows not reached when only one session has a feasible best", () => {
    const feasible: SessionEvent[] = [
      started(0, 0.0),
      runEvent(1, 2.0, "r01", -0.0901),
      completed(2, 5.0),
    ];
    const none: SessionEvent[] = [
      started(0, 0.0),
      runEvent(1, 1.0, "b-nothing", 0.0),
      runEvent(2, 3.0, "r01", 1.0, { feasible: false }),
      completed(3, 53.72),
    ];
    const summary = raceSummary(feasible, none);
    expect(summary.target).toBe(-0.0901);
    expect(summary.a.reachedT).toBeCloseTo(2.0, 10);
    expect(summary.b.reachedT).toBeNull();
    expect(speedupText(summary.a, summary.b, summary.target)).toBe(
      "reached at 2 s vs not reached",
    );
  });

  it("counts only scheme screen runs: not b-nothing, v-*, duplicates or infeasible", () => {
    // Negative target so the 0.0 baseline would cross it if it counted.
    const events: SessionEvent[] = [
      started(0, 0.5),
      runEvent(1, 1.0, "b-nothing", 0.0),
      runEvent(2, 2.0, "r-infeasible", 100, { feasible: false }),
      runEvent(3, 3.0, "r-dup", 5, { simulated: false }),
      runEvent(4, 4.0, "v-r01", 0.05, { window: "full", round: null }),
      runEvent(5, 5.0, "r01", -0.09),
      completed(6, 10.0),
    ];
    const clock = timeToTarget(events, -0.09);
    expect(clock.reachedT).toBeCloseTo(4.5, 10);
    expect(clock.endT).toBeCloseTo(9.5, 10);
  });

  it("reports not reached and the session length when no run crosses the target", () => {
    const events: SessionEvent[] = [
      started(0, 0.0),
      runEvent(1, 1.0, "b-nothing", 0.0),
      runEvent(2, 2.0, "r01", -0.5, { feasible: false }),
      completed(3, 12.0),
    ];
    const clock = timeToTarget(events, -0.09);
    expect(clock.reachedT).toBeNull();
    expect(clock.endT).toBeCloseTo(12.0, 10);
  });
});

describe("speedup text (WEB §4.5)", () => {
  it("formats the WEB §4.5 example", () => {
    expect(
      speedupText(
        { reachedT: 41, endT: 60 },
        { reachedT: 132, endT: 140 },
        0.6,
      ),
    ).toBe("reached at 41 s vs 132 s → 3.2× faster");
  });

  it("shows not reached for the censored side without a factor", () => {
    expect(
      speedupText(
        { reachedT: 29.399, endT: 54.18 },
        { reachedT: null, endT: 53.72 },
        -0.0901,
      ),
    ).toBe("reached at 29.4 s vs not reached");
  });

  it("handles an unset target and two censored sides", () => {
    expect(
      speedupText(
        { reachedT: null, endT: 10 },
        { reachedT: null, endT: 10 },
        null,
      ),
    ).toBe("no feasible run in either session");
    expect(
      speedupText(
        { reachedT: null, endT: 10 },
        { reachedT: null, endT: 10 },
        0.5,
      ),
    ).toBe("not reached vs not reached");
  });
});

describe("final race result above the replay", () => {
  const a = { reachedT: 29.399, endT: 54.18 };
  const b = { reachedT: null, endT: 53.72 };
  const names = ["Ultra-fast", "Standard"] as const;

  it("has no verdict during loading", () => {
    expect(finalResultLabel(null, ...names)).toBeNull();
  });

  it("names the unsuccessful arm on either side without a ratio", () => {
    expect(finalResultLabel({ a, b, target: -0.09 }, ...names)).toBe(
      "Ultra-fast reached at 29.4 s · Standard not reached (no feasible run)",
    );
    expect(finalResultLabel({ a: b, b: a, target: -0.09 }, ...names)).toBe(
      "Ultra-fast not reached (no feasible run) · Standard reached at 29.4 s",
    );
  });

  it("separates no target from two final qualifying times", () => {
    expect(finalResultLabel({ a: b, b, target: null }, ...names)).toBe(
      "Ultra-fast vs Standard · no feasible run in either session",
    );
    expect(finalResultLabel({
      a: { reachedT: 41, endT: 60 }, b: { reachedT: 132, endT: 140 }, target: 0.6,
    }, ...names)).toBe("Ultra-fast vs Standard · reached at 41 s vs 132 s → 3.2× faster");
  });
});

describe("race pair (WEB §4.5)", () => {
  function index(sessions: SessionInfo[]): DataIndex {
    return { sites: [], sessions };
  }

  const standardArm: ArmConfig = { ...sessionInfo().arm, arm_id: "standard" };

  it("takes the ultrafast session as a and the other as b", () => {
    const pair = racePair(
      index([
        sessionInfo({
          session_id: "std",
          title: "race:b1-seed0",
          arm: standardArm,
        }),
        sessionInfo({ session_id: "uf", title: "B1 race:b1-seed0" }),
      ]),
    );
    expect(pair).toEqual({ a: "uf", b: "std" });
    expect(racePath(pair!)).toBe("/race?a=uf&b=std");
  });

  it("groups by the race:<pair> token inside different titles, including mid-string", () => {
    const pair = racePair(
      index([
        sessionInfo({ session_id: "x", title: "B1 showcase" }),
        sessionInfo({ session_id: "fast", title: "race:b1 ULTRA-FAST" }),
        sessionInfo({
          session_id: "other",
          title: "race:b2 standard",
          arm: standardArm,
        }),
        sessionInfo({ session_id: "slow", title: "B1 race:b1 standard", arm: standardArm }),
      ]),
    );
    expect(pair).toEqual({ a: "fast", b: "slow" });
  });

  it("ignores pairs that are not exactly two sessions with one ultrafast", () => {
    expect(
      racePair(
        index([
          sessionInfo({ session_id: "a", title: "race:p1" }),
          sessionInfo({ session_id: "b", title: "race:p1", arm: standardArm }),
          sessionInfo({ session_id: "c", title: "race:p1", arm: standardArm }),
        ]),
      ),
    ).toBeNull();
    expect(
      racePair(
        index([
          sessionInfo({ session_id: "a", title: "race:p1", arm: standardArm }),
          sessionInfo({ session_id: "b", title: "race:p1", arm: standardArm }),
        ]),
      ),
    ).toBeNull();
    expect(
      racePair(index([sessionInfo({ session_id: "a", title: "Showcase" })])),
    ).toBeNull();
  });

  it("picks the newest pair when several exist", () => {
    const pair = racePair(
      index([
        sessionInfo({
          session_id: "old-uf",
          title: "race:old",
          created_utc: "2026-12-19T00:00:00Z",
        }),
        sessionInfo({
          session_id: "old-std",
          title: "race:old",
          arm: standardArm,
          created_utc: "2026-12-19T00:00:00Z",
        }),
        sessionInfo({
          session_id: "new-uf",
          title: "race:new",
          created_utc: "2026-12-20T00:00:00Z",
        }),
        sessionInfo({
          session_id: "new-std",
          title: "race:new",
          arm: standardArm,
          created_utc: "2026-12-20T00:00:00Z",
        }),
      ]),
    );
    expect(pair).toEqual({ a: "new-uf", b: "new-std" });
  });
});

describe("shared race clock (WEB §4.5)", () => {
  it("merges both event logs by time, a before b on ties", () => {
    const timeline = mergeTimeline(
      [started(0, 0), runEvent(1, 2, "r01", 1)],
      [started(0, 0), runEvent(1, 2, "r01", 1), completed(2, 3)],
    );
    expect(timeline.map((entry) => [entry.side, entry.event.t])).toEqual([
      ["a", 0],
      ["b", 0],
      ["a", 2],
      ["b", 2],
      ["b", 3],
    ]);
  });

  it("yields only the events due at the shared clock time", () => {
    const timeline = mergeTimeline(
      [started(0, 0), runEvent(1, 2, "r01", 1), completed(2, 4)],
      [started(0, 0), completed(1, 3)],
    );
    const first = dueEntries(timeline, 0, 2.0);
    expect(first.entries).toHaveLength(3);
    expect(first.next).toBe(3);
    const rest = dueEntries(timeline, first.next, 4.0);
    expect(rest.entries).toHaveLength(2);
    expect(rest.next).toBe(5);
  });

  it("advances one clock at the chosen speed, capped at the last event", () => {
    expect(clockAt(10_000, 2, 100)).toBe(20);
    expect(clockAt(100_000, 2, 54.18)).toBe(54.18);
    expect(clockAt(1, Infinity, 54.18)).toBe(54.18);
  });

  it("stops a finished column's clock at its own last event", () => {
    expect(columnClock(30, 53.72)).toBe(30);
    expect(columnClock(54.18, 53.72)).toBe(53.72);
  });
});

describe("miniature wall (WEB §4.5)", () => {
  function roundEvents(): SessionEvent[] {
    const info = sessionInfo();
    return [
      started(0, 0, info),
      { seq: 1, t: 0.1, type: "round.started", round: 1 },
      runEvent(2, 1.0, "r01-s0-0", 100, { feasible: false }),
      runEvent(3, 1.5, "r01-s0-1", 5, { feasible: true }),
      runEvent(4, 1.8, "r01-s0-2", 9, { feasible: true }),
      runEvent(5, 1.6, "r01-s0-3", 9, { feasible: true }),
      runEvent(6, 2.0, "r01-s0-4", 1, { feasible: true }),
      {
        seq: 7,
        t: 2.1,
        type: "round.completed",
        round: 1,
        best_run_id: "r01-s0-3",
        best_score: 9,
        round_llm_s: 1,
        round_sim_s: 1,
      },
    ];
  }

  it("picks the current round's best four: feasible first, score, then earlier", () => {
    const view = reduceAll(roundEvents());
    expect(bestFourOfRound(view, 1).map((run) => run.run_id)).toEqual([
      "r01-s0-3",
      "r01-s0-2",
      "r01-s0-1",
      "r01-s0-4",
    ]);
  });

  it("lays the four out in a 2 x 2 grid with the round's best highlighted", () => {
    const view = reduceAll(roundEvents());
    const slots = miniSlots(view, 1);
    expect(slots.map((slot) => [slot.row, slot.col])).toEqual([
      [0, 0],
      [0, 1],
      [1, 0],
      [1, 1],
    ]);
    expect(slots.map((slot) => slot.runId)).toEqual([
      "r01-s0-3",
      "r01-s0-2",
      "r01-s0-1",
      "r01-s0-4",
    ]);
    expect(slots.map((slot) => slot.isBestOfRound)).toEqual([
      true,
      false,
      false,
      false,
    ]);
    expect(slots.every((slot) => slot.state === "feasible")).toBe(true);
  });

  it("leaves unused cells empty before a round has four runs", () => {
    const view = reduceAll(roundEvents().slice(0, 4));
    const slots = miniSlots(view, 1);
    expect(slots.filter((slot) => slot.run !== undefined)).toHaveLength(2);
    expect(slots[2]!.run).toBeUndefined();
    expect(slots[3]!.run).toBeUndefined();
  });
});

describe("final best (EVALUATION §4 best@128)", () => {
  it("is the last best-so-far point of the session", () => {
    expect(finalBest(reduceAll(sessionA))).toBe(18.0);
    expect(finalBest(reduceAll(sessionB))).toBe(7.5);
    expect(finalBest(reduceAll([started(0, 0)]))).toBeNull();
  });
});
