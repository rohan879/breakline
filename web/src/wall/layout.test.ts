import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type {
  LlmCall,
  ProposalsReceived,
  RunRecord,
  Scheme,
  SessionEvent,
  SessionInfo,
} from "../contracts";
import { sessionA } from "../lib/__fixtures__/handwritten";
import { reduceAll } from "../lib/reducer";
import { buildWallSlots } from "./layout";
import { modelBadge } from "./tileInfo";

/** A recorded event log under `lib/__fixtures__/`. */
function readEvents(relative: string): SessionEvent[] {
  return readFileSync(
    fileURLToPath(new URL(`../lib/__fixtures__/${relative}`, import.meta.url)),
    "utf8",
  )
    .split("\n")
    .filter((line) => line.trim() !== "")
    .map((line) => JSON.parse(line) as SessionEvent);
}

describe("wall layout — AI session", () => {
  const view = reduceAll(sessionA);

  it("lays out round 1 as strategist rows by scheme columns", () => {
    const slots = buildWallSlots(view, 1);
    expect(slots).toHaveLength(16);

    // Row 0 = s1, row 1 = s2; columns follow proposal order.
    expect(slots[0]).toMatchObject({
      row: 0,
      col: 0,
      runId: "r-s1a",
      strategist: "s1",
      state: "feasible",
      pending: false,
      isBestOfRound: false,
      escalated: false,
    });
    expect(slots[1]).toMatchObject({
      row: 0,
      col: 1,
      runId: "r-s1b",
      strategist: "s1",
      state: "not_simulated",
      pending: false,
    });
    expect(slots[4]).toMatchObject({
      row: 1,
      col: 0,
      runId: "r-s2a",
      strategist: "s2",
      state: "infeasible",
      pending: false,
    });
    expect(slots[5]).toMatchObject({
      row: 1,
      col: 1,
      runId: "r-s2b",
      strategist: "s2",
      state: "feasible",
      pending: false,
      isBestOfRound: true,
      // escalated(round 1, s2) moves s2 to Opus for round 2, not round 1.
      escalated: false,
    });

    // Remaining cells are empty placeholders, not pending tiles.
    expect(slots.filter((slot) => slot.run !== undefined)).toHaveLength(4);
    expect(slots.filter((slot) => slot.pending)).toHaveLength(0);
    for (const slot of slots.slice(2, 4).concat(slots.slice(6))) {
      expect(slot.run).toBeUndefined();
      expect(slot.pending).toBe(false);
    }
  });

  it("shows pending tiles for a round in progress", () => {
    // Up to round.started(1) and the first proposals.received (s1).
    const partial = reduceAll(sessionA.slice(0, 4));
    const slots = buildWallSlots(partial, 1);
    const pending = slots.filter((slot) => slot.pending);
    // 2 strategists x 2 schemes per call, none simulated yet.
    expect(pending).toHaveLength(4);
    expect(slots[0]).toMatchObject({
      row: 0,
      col: 0,
      pending: true,
      state: "pending",
      strategist: "s1",
    });
    expect(slots[1]).toMatchObject({ row: 0, col: 1, pending: true });
    expect(slots[4]).toMatchObject({
      row: 1,
      col: 0,
      pending: true,
      strategist: "setback",
    });
    expect(slots[5]).toMatchObject({
      row: 1,
      col: 1,
      pending: true,
      strategist: "setback",
    });
  });

  it("leaves an empty grid for a completed round with 0 runs", () => {
    const slots = buildWallSlots(view, 2);
    expect(slots).toHaveLength(16);
    expect(slots.every((slot) => slot.run === undefined && !slot.pending)).toBe(
      true,
    );
  });

  it("returns an empty grid for a round that has not started", () => {
    const slots = buildWallSlots(view, 7);
    expect(slots).toHaveLength(16);
    expect(slots.every((slot) => slot.run === undefined && !slot.pending)).toBe(
      true,
    );
  });

  const info: SessionInfo = {
      session_id: "row-order-test",
      created_utc: "2026-12-17T10:00:00Z",
      site_id: "tiny",
      brief: { site_id: "tiny", event_id: "synth", budget_gbp: 2_000_000 },
      arm: {
        arm_id: "ultrafast",
        provider: "fireworks",
        proposer_model: "deepseek-v4p1-flash-1214-ultrafast",
        feedback: true,
        escalation: false,
        max_session_usd: 1,
        rounds: 2,
        strategists: 4,
        schemes_per_call: 1,
        seed: 1,
      },
      status: "completed",
    };
    const makeRun = (
      runId: string,
      schemeId: string,
      strategist: string,
      round: number,
    ): RunRecord => ({
      run_id: runId,
      scheme: {
        scheme_id: schemeId,
        label: schemeId,
        origin: {
          kind: "ai",
          strategist,
          model: "deepseek-v4p1-flash-1214-ultrafast",
          round,
        },
      },
      event_id: "synth",
      window: "screen",
      simulated: true,
      metrics: {
        properties_affected: 0,
        properties_flooded: 0,
        properties_protected: 1,
        priority_protected: 0,
        properties_newly_flooded: 0,
        newly_wet_area_m2: 0,
        deeper_area_m2: 0,
        downstream_stage_change_m: 0,
        cost_gbp: 1000,
        damage_gbp: 0,
        damage_avoided_gbp: 0,
        benefit_cost_ratio: null,
        within_budget: true,
        feasible: true,
        score: 1,
        mass_error_pct: 0,
      },
    });

  it("stars the round whose proposals came from Opus: the one after the escalated event (AI §5)", () => {
    const opusCall: LlmCall = {
      provider: "anthropic",
      model_requested: "claude-opus-5-5",
      model_served: "claude-opus-5-5",
      latency_s: 9,
      tokens_in: 100,
      tokens_out: 100,
      cost_usd: 0.1,
      ok: true,
    };
    const roundEvents = (round: number, seq: number, t: number): SessionEvent[] => [
      { seq, t, type: "round.started", round },
      {
        seq: seq + 1,
        t: t + 0.1,
        type: "proposals.received",
        round,
        strategist: "direct",
        // Escalated for round 3 only.
        call: round === 3 ? opusCall : null,
        schemes: [],
      },
      {
        seq: seq + 2,
        t: t + 0.2,
        type: "run.completed",
        round,
        record: makeRun(`run-direct-${round}`, `r0${round}-s0-0`, "direct", round),
      },
      {
        seq: seq + 3,
        t: t + 0.3,
        type: "proposals.received",
        round,
        strategist: "setback",
        call: null,
        schemes: [],
      },
      {
        seq: seq + 4,
        t: t + 0.4,
        type: "run.completed",
        round,
        record: makeRun(`run-setback-${round}`, `r0${round}-s1-0`, "setback", round),
      },
      {
        seq: seq + 5,
        t: t + 0.5,
        type: "round.completed",
        round,
        best_run_id: `run-direct-${round}`,
        best_score: 1,
        round_llm_s: 0.1,
        round_sim_s: 0.4,
      },
    ];
    const events: SessionEvent[] = [
      { seq: 0, t: 0, type: "session.started", session: { ...info, arm: { ...info.arm, rounds: 3, escalation: true } } },
      ...roundEvents(1, 1, 1),
      ...roundEvents(2, 7, 2),
      // CONTRACTS §6: escalated follows round.completed(2), before round 3.
      {
        seq: 13,
        t: 2.6,
        type: "escalated",
        round: 2,
        strategist: "direct",
        reason: "2 rounds without improvement; 2 of 2 schemes had critical diagnostics",
        model: "claude-opus-5-5",
      },
      ...roundEvents(3, 14, 3),
    ];
    const view = reduceAll(events);
    const starred = (round: number) =>
      buildWallSlots(view, round)
        .filter((slot) => slot.escalated)
        .map((slot) => slot.runId);

    expect(starred(1)).toEqual([]);
    expect(starred(2)).toEqual([]);
    expect(starred(3)).toEqual(["run-direct-3"]);
    // The starred round is the one whose call went to Opus.
    expect(view.rounds.find((r) => r.round === 3)!.calls.direct?.model_requested).toBe(
      "claude-opus-5-5",
    );
  });

  it("shows a pending tile for each of 8 schemes from one strategist (AI §5 allows schemes_per_call <= 8)", () => {
    const eight: SessionInfo = {
      ...info,
      arm: { ...info.arm, strategists: 1, schemes_per_call: 8 },
    };
    const proposal: Scheme[] = Array.from(
      { length: 8 },
      (_, k) => makeRun(`r01-s0-${k}`, `r01-s0-${k}`, "direct", 1).scheme,
    );
    const run = (seq: number, k: number): SessionEvent => ({
      seq,
      t: seq,
      type: "run.completed",
      round: 1,
      record: makeRun(`r01-s0-${k}`, `r01-s0-${k}`, "direct", 1),
    });
    const start: SessionEvent[] = [
      { seq: 0, t: 0, type: "session.started", session: eight },
      { seq: 1, t: 1, type: "round.started", round: 1 },
    ];
    const pendingCells = (events: SessionEvent[]) =>
      buildWallSlots(reduceAll(events), 1)
        .filter((s) => s.pending)
        .map((s) => s.index);
    const runCells = (events: SessionEvent[]) =>
      buildWallSlots(reduceAll(events), 1)
        .filter((s) => s.run !== undefined)
        .map((s) => `${s.index}:${s.runId}`);

    // Waiting for the call: 8 expected, in proposal order 4 per row.
    expect(pendingCells(start)).toEqual([0, 1, 2, 3, 4, 5, 6, 7]);

    const proposed: SessionEvent[] = [
      ...start,
      {
        seq: 2,
        t: 2,
        type: "proposals.received",
        round: 1,
        strategist: "direct",
        call: null,
        schemes: proposal,
      },
    ];
    const firstFour = [...proposed, run(3, 0), run(4, 1), run(5, 2), run(6, 3)];
    expect(pendingCells(firstFour)).toEqual([4, 5, 6, 7]);

    const six = [...firstFour, run(7, 5), run(8, 4)];
    expect(pendingCells(six)).toEqual([6, 7]);
    expect(runCells(six)).toEqual([
      "0:r01-s0-0",
      "1:r01-s0-1",
      "2:r01-s0-2",
      "3:r01-s0-3",
      "4:r01-s0-4",
      "5:r01-s0-5",
    ]);
  });

  it("stops the pending shimmer when the session fails or is cancelled mid-round", () => {
    const open: SessionEvent[] = [
      { seq: 0, t: 0, type: "session.started", session: info },
      { seq: 1, t: 0.1, type: "round.started", round: 1 },
      {
        seq: 2,
        t: 0.2,
        type: "proposals.received",
        round: 1,
        strategist: "direct",
        call: null,
        schemes: [],
      },
    ];
    expect(buildWallSlots(reduceAll(open), 1).some((s) => s.pending)).toBe(true);

    const failed = reduceAll([
      ...open,
      { seq: 3, t: 0.3, type: "session.failed", error: "provider down" },
    ]);
    expect(failed.status).toBe("failed");
    expect(buildWallSlots(failed, 1).some((s) => s.pending)).toBe(false);

    const cancelled = reduceAll([
      ...open,
      {
        seq: 3,
        t: 0.3,
        type: "session.completed",
        shortlist: [],
        cancelled: true,
        totals: {
          runs: 0,
          rounds: 1,
          llm_calls: 1,
          llm_s: 0.1,
          sim_s: 0,
          tokens_in: 0,
          tokens_out: 0,
          cost_usd: {},
        },
      },
    ]);
    expect(cancelled.status).toBe("cancelled");
    expect(buildWallSlots(cancelled, 1).some((s) => s.pending)).toBe(false);
  });

  it("gives each tile its strategist's call for the round, so the badge reads model_requested", () => {
    const real = JSON.parse(
      readFileSync(
        fileURLToPath(
          new URL("../lib/__fixtures__/bewdley-badge-calls.json", import.meta.url),
        ),
        "utf8",
      ),
    ) as { calls: { round: number; strategist: string; call: LlmCall }[] };
    const call = real.calls.find(
      (c) => c.round === 1 && c.strategist === "direct",
    )!.call;
    const record: RunRecord = {
      ...makeRun("run-direct-1", "r01-s0-0", "direct", 1),
      scheme: {
        scheme_id: "r01-s0-0",
        label: "r01-s0-0",
        origin: {
          kind: "ai",
          strategist: "direct",
          model: "accounts/fireworks/models/deepseek-v4p1-flash-1214",
          round: 1,
        },
      },
    };
    const events: SessionEvent[] = [
      { seq: 0, t: 0, type: "session.started", session: info },
      { seq: 1, t: 0.1, type: "round.started", round: 1 },
      {
        seq: 2,
        t: 0.2,
        type: "proposals.received",
        round: 1,
        strategist: "direct",
        call,
        schemes: [],
      },
      { seq: 3, t: 0.3, type: "run.completed", round: 1, record },
    ];
    const slot = buildWallSlots(reduceAll(events), 1)[0]!;
    expect(slot.call).toBe(call);
    expect(slot.run!.scheme.origin.model).toBe(
      "accounts/fireworks/models/deepseek-v4p1-flash-1214",
    );
    expect(modelBadge(slot.run!.scheme, slot.call)).toBe("UF");
  });

  it("fixes AI rows by strategist index s from scheme_id, not call arrival order (AI §3)", () => {
    const events: SessionEvent[] = [
      { seq: 0, t: 0, type: "session.started", session: info },
      { seq: 1, t: 0.1, type: "round.started", round: 1 },
      // Round 1: explorer (s=3) answers first, then direct (s=0).
      {
        seq: 2,
        t: 0.2,
        type: "proposals.received",
        round: 1,
        strategist: "explorer",
        call: null,
        schemes: [],
      },
      {
        seq: 3,
        t: 0.3,
        type: "run.completed",
        round: 1,
        record: makeRun("run-explorer-1", "r01-s3-0", "explorer", 1),
      },
      {
        seq: 4,
        t: 0.4,
        type: "proposals.received",
        round: 1,
        strategist: "direct",
        call: null,
        schemes: [],
      },
      {
        seq: 5,
        t: 0.5,
        type: "run.completed",
        round: 1,
        record: makeRun("run-direct-1", "r01-s0-0", "direct", 1),
      },
      {
        seq: 6,
        t: 0.6,
        type: "round.completed",
        round: 1,
        best_run_id: "run-direct-1",
        best_score: 1,
        round_llm_s: 0.2,
        round_sim_s: 0.4,
      },
      { seq: 7, t: 1.0, type: "round.started", round: 2 },
      // Round 2: direct answers first, then explorer.
      {
        seq: 8,
        t: 1.1,
        type: "proposals.received",
        round: 2,
        strategist: "direct",
        call: null,
        schemes: [],
      },
      {
        seq: 9,
        t: 1.2,
        type: "run.completed",
        round: 2,
        record: makeRun("run-direct-2", "r02-s0-0", "direct", 2),
      },
      {
        seq: 10,
        t: 1.3,
        type: "proposals.received",
        round: 2,
        strategist: "explorer",
        call: null,
        schemes: [],
      },
      {
        seq: 11,
        t: 1.4,
        type: "run.completed",
        round: 2,
        record: makeRun("run-explorer-2", "r02-s3-0", "explorer", 2),
      },
      {
        seq: 12,
        t: 1.5,
        type: "round.completed",
        round: 2,
        best_run_id: "run-direct-2",
        best_score: 1,
        round_llm_s: 0.2,
        round_sim_s: 0.4,
      },
    ];

    const round1 = buildWallSlots(reduceAll(events), 1);
    expect(round1[0]).toMatchObject({
      row: 0,
      col: 0,
      runId: "run-direct-1",
      strategist: "direct",
    });
    expect(round1[12]).toMatchObject({
      row: 3,
      col: 0,
      runId: "run-explorer-1",
      strategist: "explorer",
    });

    const round2 = buildWallSlots(reduceAll(events), 2);
    expect(round2[0]).toMatchObject({
      row: 0,
      col: 0,
      runId: "run-direct-2",
      strategist: "direct",
    });
    expect(round2[12]).toMatchObject({
      row: 3,
      col: 0,
      runId: "run-explorer-2",
      strategist: "explorer",
    });

    // Pending slots while round 2 runs use the fixed strategist index too:
    // explorer arrived first but sits in row 3; row 0 is direct.
    const pending = buildWallSlots(reduceAll(events.slice(0, 8)), 2);
    expect(pending[0]).toMatchObject({
      row: 0,
      col: 0,
      pending: true,
      strategist: "direct",
    });
    expect(pending[4]).toMatchObject({ row: 1, pending: true, strategist: "setback" });
    expect(pending[8]).toMatchObject({ row: 2, pending: true, strategist: "targeted" });
    expect(pending[12]).toMatchObject({ row: 3, pending: true, strategist: "explorer" });
  });
});

describe("wall layout — baseline arms", () => {
  const baseInfo: SessionInfo = {
    session_id: "baseline-test",
    created_utc: "2026-12-17T10:00:00Z",
    site_id: "tiny",
    brief: { site_id: "tiny", event_id: "synth", budget_gbp: 2_000_000 },
    arm: {
      arm_id: "random",
      provider: "none",
      proposer_model: null,
      feedback: false,
      escalation: false,
      max_session_usd: 0,
      rounds: 1,
      strategists: 1,
      schemes_per_call: 16,
      seed: 1,
    },
    status: "completed",
  };

  function baselineRun(idx: number): RunRecord {
    return {
      run_id: `x${String(idx).padStart(4, "0")}`,
      scheme: {
        scheme_id: `random-${idx}`,
        label: `Random ${idx}`,
        origin: { kind: "random" },
      },
      event_id: "synth",
      window: "screen",
      simulated: true,
      metrics: {
        properties_affected: 0,
        properties_flooded: 0,
        properties_protected: idx,
        priority_protected: 0,
        properties_newly_flooded: 0,
        newly_wet_area_m2: 0,
        deeper_area_m2: 0,
        downstream_stage_change_m: 0,
        cost_gbp: 1000,
        damage_gbp: 0,
        damage_avoided_gbp: 0,
        benefit_cost_ratio: null,
        within_budget: true,
        feasible: true,
        score: idx,
        mass_error_pct: 0,
      },
    };
  }

  function baselineEvents(completed: number[], proposed = 16): SessionEvent[] {
    // CONTRACTS §6: one proposals.received carrying the round's schemes,
    // then one run.completed per scheme.
    const events: SessionEvent[] = [
      { seq: 0, t: 0, type: "session.started", session: baseInfo },
      { seq: 1, t: 0.1, type: "round.started", round: 1 },
      {
        seq: 2,
        t: 0.2,
        type: "proposals.received",
        round: 1,
        strategist: "random",
        call: null,
        schemes: Array.from(
          { length: proposed },
          (_, idx) => baselineRun(idx).scheme,
        ),
      },
    ];
    completed.forEach((idx, order) => {
      events.push({
        seq: 3 + order,
        t: 0.5 + order,
        type: "run.completed",
        round: 1,
        record: baselineRun(idx),
      });
    });
    return events;
  }

  it("orders baseline tiles by proposal order, 4 per row, even when runs finish out of order", () => {
    const view = reduceAll(
      baselineEvents([2, 0, 5, 1, 4, 3]).concat([
        {
          seq: 20,
          t: 9,
          type: "round.completed",
          round: 1,
          best_run_id: "x0005",
          best_score: 5,
          round_llm_s: 0,
          round_sim_s: 5,
        },
      ]),
    );
    const slots = buildWallSlots(view, 1);
    expect(slots[0]?.runId).toBe("x0000");
    expect(slots[1]?.runId).toBe("x0001");
    expect(slots[2]?.runId).toBe("x0002");
    expect(slots[3]?.runId).toBe("x0003");
    expect(slots[4]).toMatchObject({ row: 1, col: 0, runId: "x0004" });
    expect(slots[5]).toMatchObject({
      row: 1,
      col: 1,
      runId: "x0005",
      isBestOfRound: true,
    });
    expect(slots.filter((slot) => slot.run !== undefined)).toHaveLength(6);
    expect(slots.filter((slot) => slot.pending)).toHaveLength(0);
  });

  it("fills the remaining slots with pending tiles while a baseline round is running", () => {
    const view = reduceAll(baselineEvents([0, 1]));
    const slots = buildWallSlots(view, 1);
    expect(slots.filter((slot) => slot.run !== undefined)).toHaveLength(2);
    expect(slots.filter((slot) => slot.pending)).toHaveLength(14);
    expect(slots[0]?.runId).toBe("x0000");
    expect(slots[2]).toMatchObject({ pending: true, state: "pending" });
  });

  it("shows pending tiles only for proposed schemes still simulating in a short baseline round", () => {
    const fiveProposed = reduceAll(baselineEvents([0, 1], 5));
    expect(buildWallSlots(fiveProposed, 1).filter((s) => s.pending)).toHaveLength(3);
    const allDone = reduceAll(baselineEvents([0, 1, 2, 3, 4], 5));
    expect(buildWallSlots(allDone, 1).filter((s) => s.pending)).toHaveLength(0);
  });

  it("keeps a pending tile per submission when manual submissions share a scheme ID", () => {
    const manualInfo: SessionInfo = {
      ...baseInfo,
      arm: { ...baseInfo.arm, arm_id: "manual", schemes_per_call: 2 },
    };
    const same: Scheme = {
      scheme_id: "b01_460N_28E",
      label: "b01",
      origin: { kind: "user" },
    };
    const events: SessionEvent[] = [
      { seq: 0, t: 0, type: "session.started", session: manualInfo },
      { seq: 1, t: 0.1, type: "round.started", round: 1 },
      {
        seq: 2,
        t: 0.2,
        type: "proposals.received",
        round: 1,
        strategist: "manual",
        call: null,
        schemes: [same, same],
      },
      {
        seq: 3,
        t: 0.3,
        type: "run.completed",
        round: 1,
        record: { ...baselineRun(0), run_id: "m0000", scheme: same },
      },
    ];
    const one = buildWallSlots(reduceAll(events), 1);
    expect(one.filter((s) => s.run !== undefined).map((s) => s.runId)).toEqual(["m0000"]);
    expect(one.filter((s) => s.pending)).toHaveLength(1);

    const both = buildWallSlots(
      reduceAll([
        ...events,
        {
          seq: 4,
          t: 0.4,
          type: "run.completed",
          round: 1,
          record: { ...baselineRun(1), run_id: "m0001", scheme: same },
        },
      ]),
      1,
    );
    expect(both.filter((s) => s.pending)).toHaveLength(0);
  });

  /** Every tile sits in the cell of its scheme's proposal index, after every event. */
  function expectCellsFixed(events: SessionEvent[], round: number): number {
    let checks = 0;
    const proposedAt = events.findIndex(
      (e) => e.type === "proposals.received" && e.round === round,
    );
    const proposed = (events[proposedAt] as ProposalsReceived).schemes.map(
      (s) => s.scheme_id,
    );
    for (let i = proposedAt; i < events.length; i++) {
      const slots = buildWallSlots(reduceAll(events.slice(0, i + 1)), round);
      const open = !events.slice(0, i + 1).some(
        (e) => e.type === "round.completed" && e.round === round,
      );
      proposed.forEach((schemeId, cell) => {
        const slot = slots[cell]!;
        if (slot.run !== undefined) {
          expect(slot.run.scheme.scheme_id, `event ${i} cell ${cell}`).toBe(schemeId);
        } else {
          expect(slot.pending, `event ${i} cell ${cell}`).toBe(open);
        }
        checks++;
      });
    }
    return checks;
  }

  it("keeps each tile in its proposal-order cell as results arrive (recorded hybrid round 1)", () => {
    const events = readEvents("hybrid-ec6d-round1.jsonl");
    // x0007 finishes first but belongs in cell 7.
    const first = events.find((e) => e.type === "run.completed")!;
    expect(first.type === "run.completed" && first.record.run_id).toBe("x0007");
    expect(expectCellsFixed(events, 1)).toBe(16 * 18);
  });

  it("keeps the recorded tiny fixture in proposal order though outside-wall finishes first", () => {
    const events = readEvents("tiny-fixture/events.jsonl");
    expectCellsFixed(events, 1);
    const done = buildWallSlots(reduceAll(events), 1);
    expect(done.slice(0, 4).map((s) => s.run?.scheme.scheme_id)).toEqual([
      "east-wall",
      "east-embankment",
      "west-wall",
      "outside-wall",
    ]);
  });

  it("keeps different manual schemes that share a scheme ID in their own cells when the second finishes first", () => {
    const manualInfo: SessionInfo = {
      ...baseInfo,
      arm: { ...baseInfo.arm, arm_id: "manual", schemes_per_call: 2 },
    };
    const wallA: Scheme = {
      scheme_id: "wall",
      label: "wall",
      bank_elements: [
        { kind: "wall", bank: "left", from_ch_m: 0, to_ch_m: 40, setback_m: 0, crest_m_aod: 22 },
      ],
      origin: { kind: "user" },
    };
    const wallB: Scheme = {
      ...wallA,
      bank_elements: [
        { kind: "wall", bank: "right", from_ch_m: 100, to_ch_m: 160, setback_m: 8, crest_m_aod: 23 },
      ],
    };
    const result = (seq: number, runId: string, scheme: Scheme): SessionEvent => ({
      seq,
      t: seq,
      type: "run.completed",
      round: 1,
      record: { ...baselineRun(0), run_id: runId, scheme },
    });
    const proposed: SessionEvent[] = [
      { seq: 0, t: 0, type: "session.started", session: manualInfo },
      { seq: 1, t: 1, type: "round.started", round: 1 },
      {
        seq: 2,
        t: 2,
        type: "proposals.received",
        round: 1,
        strategist: "manual",
        call: null,
        schemes: [wallA, wallB],
      },
    ];
    const cells = (events: SessionEvent[]) =>
      buildWallSlots(reduceAll(events), 1)
        .slice(0, 2)
        .map((s) => s.runId ?? (s.pending ? "pending" : "empty"));

    expect(cells(proposed)).toEqual(["pending", "pending"]);
    const secondFirst = [...proposed, result(3, "m0001", wallB)];
    expect(cells(secondFirst)).toEqual(["pending", "m0001"]);
    expect(cells([...secondFirst, result(4, "m0000", wallA)])).toEqual([
      "m0000",
      "m0001",
    ]);
  });

  it("keeps identical manual submissions in their own cells whichever finishes first (m<n> numbering)", () => {
    const manualInfo: SessionInfo = {
      ...baseInfo,
      arm: { ...baseInfo.arm, arm_id: "manual", rounds: 2, schemes_per_call: 8 },
    };
    const same: Scheme = {
      scheme_id: "wall",
      label: "wall",
      origin: { kind: "user" },
    };
    const other: Scheme = { ...same, scheme_id: "first", label: "first" };
    let seq = 0;
    const ev = (e: Omit<SessionEvent, "seq" | "t">): SessionEvent =>
      ({ ...e, seq: seq, t: seq++ }) as SessionEvent;
    const result = (round: number, n: number, scheme: Scheme) =>
      ev({
        type: "run.completed",
        round,
        record: {
          ...baselineRun(0),
          run_id: `m${String(n).padStart(4, "0")}`,
          scheme,
        },
      } as SessionEvent);
    const round = (r: number, schemes: Scheme[]) => [
      ev({ type: "round.started", round: r } as SessionEvent),
      ev({
        type: "proposals.received",
        round: r,
        strategist: "manual",
        call: null,
        schemes,
      } as SessionEvent),
    ];
    const events: SessionEvent[] = [
      ev({ type: "session.started", session: manualInfo } as SessionEvent),
      // Round 1 takes m0000, so round 2's eight submissions are m0001-m0008.
      ...round(1, [other]),
      result(1, 0, other),
      ev({
        type: "round.completed",
        round: 1,
        best_run_id: "m0000",
        best_score: 0,
        round_llm_s: 0,
        round_sim_s: 1,
      } as SessionEvent),
      ...round(2, Array.from({ length: 8 }, () => same)),
    ];
    // The sixth submission (m0006) finishes first, then the rest in order.
    const finishOrder = [6, 1, 2, 3, 4, 5, 7, 8];
    const cellOfRun = new Map<string, number>();
    for (const n of finishOrder) {
      events.push(result(2, n, same));
      const slots = buildWallSlots(reduceAll(events), 2);
      for (const slot of slots) {
        if (slot.runId === undefined) continue;
        const first = cellOfRun.get(slot.runId) ?? slot.index;
        expect(slot.index, `${slot.runId} after m${n}`).toBe(first);
        cellOfRun.set(slot.runId, first);
      }
    }
    expect([...cellOfRun.entries()].sort()).toEqual(
      [1, 2, 3, 4, 5, 6, 7, 8].map((n) => [
        `m${String(n).padStart(4, "0")}`,
        n - 1,
      ]),
    );
  });

  it("shows no pending tiles once the recorded tiny fixture's four results are in, before round.completed", () => {
    const events = readEvents("tiny-fixture/events.jsonl");
    const roundEnd = events.findIndex((e) => e.type === "round.completed");
    const open = reduceAll(events.slice(0, roundEnd));
    const slots = buildWallSlots(open, 1);
    expect(slots.filter((s) => s.run !== undefined)).toHaveLength(4);
    expect(slots.filter((s) => s.pending)).toHaveLength(0);
    // Before any proposal arrives, the arm's 1 strategist x 4 schemes.
    const started = events.findIndex((e) => e.type === "round.started");
    expect(
      buildWallSlots(reduceAll(events.slice(0, started + 1)), 1).filter(
        (s) => s.pending,
      ),
    ).toHaveLength(4);
  });
});

describe("wall layout — recorded ultrafast rounds", () => {
  it("never gives best-of-round to a duplicate (Ironbridge e21ce98c round 8)", () => {
    const view = reduceAll(readEvents("ultrafast-e21ce98c-round8.jsonl"));
    const duplicate = view.runs["r08-s2-3"]!;
    expect(duplicate.simulated).toBe(false);
    expect(duplicate.metrics!.feasible).toBe(true);
    expect(duplicate.metrics!.score).toBeCloseTo(-0.0673, 4);

    const slots = buildWallSlots(view, 8);
    const best = slots.filter((s) => s.isBestOfRound);
    expect(best.map((s) => s.runId)).toEqual(["r08-s1-2"]);
    expect(best[0]!.state).toBe("feasible"); // the green tile is drawn
    expect(view.runs["r08-s1-2"]!.metrics!.score).toBeCloseTo(-0.138, 3);
  });

  it("shows no pending tiles for calls that returned 0 schemes (Bewdley 40173eee round 3)", () => {
    const events = readEvents("ultrafast-40173eee-round3.jsonl");
    const failed = events.filter(
      (e) => e.type === "proposals.received" && e.call?.ok === false,
    );
    expect(failed.map((e) => e.type === "proposals.received" && e.strategist)).toEqual(
      expect.arrayContaining(["direct", "setback"]),
    );
    // All 8 runs in, round not yet completed.
    const roundEnd = events.findIndex((e) => e.type === "round.completed");
    const slots = buildWallSlots(reduceAll(events.slice(0, roundEnd)), 3);
    expect(slots.filter((s) => s.run !== undefined)).toHaveLength(8);
    expect(slots.filter((s) => s.pending)).toHaveLength(0);
    // Rows 0 (direct) and 1 (setback) are empty, not "simulating".
    expect(slots.slice(0, 8).every((s) => s.run === undefined && !s.pending)).toBe(true);
  });
});
