import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type { SessionEvent } from "../contracts";
import { sessionA, sessionB } from "./__fixtures__/handwritten";
import { initialSessionView, reduce, reduceAll } from "./reducer";

function loadRecordedFixture(): SessionEvent[] {
  const path = fileURLToPath(
    new URL("./__fixtures__/tiny-fixture/events.jsonl", import.meta.url),
  );
  const text: string = readFileSync(path, "utf8");
  return text
    .split("\n")
    .filter((line: string) => line.trim() !== "")
    .map((line: string) => JSON.parse(line) as SessionEvent);
}

function deepFreeze<T>(value: T): T {
  if (value !== null && typeof value === "object") {
    Object.freeze(value);
    for (const key of Object.keys(value)) {
      deepFreeze((value as Record<string, unknown>)[key]);
    }
  }
  return value;
}

function screenRunCompleted(
  seq: number,
  t: number,
  runId: string,
  score: number,
): SessionEvent {
  return {
    seq,
    t,
    type: "run.completed",
    round: 1,
    record: {
      run_id: runId,
      scheme: { scheme_id: runId, label: runId, origin: { kind: "ai" } },
      event_id: "nov2000",
      window: "screen",
      simulated: true,
      metrics: {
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
        csi: null,
      },
      diagnostics: [],
    },
  };
}

describe("session reducer", () => {
  it("starts idle and empty", () => {
    const view = initialSessionView();
    expect(view.status).toBe("idle");
    expect(view.info).toBeUndefined();
    expect(view.rounds).toEqual([]);
    expect(view.runs).toEqual({});
    expect(view.baselineRunId).toBeUndefined();
    expect(view.best).toEqual([]);
    expect(view.escalations).toEqual([]);
    expect(view.verified).toEqual([]);
    expect(view.shortlist).toEqual([]);
    expect(view.totals).toBeUndefined();
    expect(view.memo).toBeUndefined();
    expect(view.error).toBeUndefined();
  });

  it("reduces hand-written session A (interleaved rounds, duplicate, 0-run round, escalation, verification)", () => {
    const view = reduceAll(sessionA);

    expect(view.info?.session_id).toBe("handwritten-a");
    expect(view.status).toBe("completed");

    expect(view.rounds).toHaveLength(2);
    expect(view.rounds[0]).toMatchObject({
      round: 1,
      startedT: 0.5,
      endedT: 3.5,
      llmS: 1.5,
      simS: 1.3,
      runIds: ["r-s1a", "r-s2a", "r-s1b", "r-s2b"],
    });
    expect(view.rounds[0]?.calls.s1).toMatchObject({ ok: true });
    expect(view.rounds[0]?.calls.s2).toMatchObject({ ok: true });
    expect(view.rounds[1]).toMatchObject({
      round: 2,
      startedT: 4.1,
      endedT: 5.1,
      llmS: 0.9,
      simS: 0,
      runIds: [],
    });
    expect(view.rounds[1]?.calls.s1).toBeNull();

    expect(Object.keys(view.runs).sort()).toEqual([
      "b-nothing",
      "r-s1a",
      "r-s1b",
      "r-s2a",
      "r-s2b",
      "v-b-nothing",
      "v-r-s2b",
    ]);
    expect(view.runs["r-s1a"]).toMatchObject({ t: 2.5, round: 1 });
    expect(view.runs["b-nothing"]).toMatchObject({ t: 0.2, round: null });
    expect(view.runs["r-s1b"]?.simulated).toBe(false);
    expect(view.runs["v-r-s2b"]).toMatchObject({
      t: 6.2,
      round: null,
      window: "full",
    });

    expect(view.baselineRunId).toBe("b-nothing");

    // Only feasible, simulated screen runs beat the best; infeasible runs
    // still count as simulations, while the duplicate and verification runs
    // do not (WEB §3, EVALUATION §4).
    expect(view.best).toEqual([
      { t: 2.5, sims: 1, score: 12.5, runId: "r-s1a" },
      { t: 3.2, sims: 3, score: 18.0, runId: "r-s2b" },
    ]);

    expect(view.escalations).toHaveLength(1);
    expect(view.escalations[0]).toMatchObject({
      round: 1,
      strategist: "s2",
      model: "claude-opus-5-5",
    });

    expect(view.verified).toEqual(["v-b-nothing", "v-r-s2b"]);
    expect(view.shortlist).toEqual(["v-r-s2b"]);
    expect(view.totals).toMatchObject({ runs: 7, rounds: 2, llm_calls: 2 });
    expect(view.memo).toBe("Two rounds; round 2 produced no proposals.");
    expect(view.error).toBeUndefined();
  });

  it("tracks status through session A", () => {
    let view = initialSessionView();
    const statusAt: string[] = [];
    for (const event of sessionA) {
      view = reduce(view, event);
      statusAt.push(`${event.seq}:${view.status}`);
    }
    expect(statusAt[0]).toBe("0:running");
    expect(statusAt[13]).toBe("13:running");
    expect(statusAt[14]).toBe("14:verifying");
    expect(statusAt[16]).toBe("16:verifying");
    expect(statusAt[17]).toBe("17:completed");
  });

  it("reduces hand-written session B (cancelled after round 1)", () => {
    const view = reduceAll(sessionB);

    expect(view.info?.session_id).toBe("handwritten-b");
    expect(view.status).toBe("cancelled");
    expect(view.rounds).toHaveLength(1);
    expect(view.rounds[0]).toMatchObject({
      round: 1,
      startedT: 0.2,
      endedT: 1.8,
      llmS: 0.8,
      simS: 0.7,
      runIds: ["r-x0001"],
    });
    expect(view.baselineRunId).toBe("b-nothing");
    expect(view.best).toEqual([
      { t: 1.5, sims: 1, score: 7.5, runId: "r-x0001" },
    ]);
    expect(view.verified).toEqual([]);
    expect(view.shortlist).toEqual(["r-x0001"]);
    expect(view.totals).toMatchObject({ runs: 2, rounds: 1, llm_calls: 1 });
    expect(view.memo).toBeNull();
    expect(view.escalations).toEqual([]);
  });

  it("is pure: it does not mutate the previous state or its inputs", () => {
    const start = deepFreeze(initialSessionView());
    const snapshot = JSON.stringify(start);
    let view = start;
    for (const event of deepFreeze(sessionA)) {
      const previous = view;
      const previousSnapshot = JSON.stringify(previous);
      view = reduce(previous, event);
      expect(JSON.stringify(previous)).toBe(previousSnapshot);
      expect(view).not.toBe(previous);
    }
    expect(JSON.stringify(start)).toBe(snapshot);
  });

  it("reduces the recorded tiny fixture (P1-D2)", () => {
    const view = reduceAll(loadRecordedFixture());

    expect(view.info?.session_id).toBe("tiny-fixture");
    expect(view.info?.site_id).toBe("tiny");
    expect(view.status).toBe("completed");

    expect(view.rounds).toHaveLength(1);
    expect(view.rounds[0]?.round).toBe(1);
    expect(view.rounds[0]?.startedT).toBeCloseTo(0.442003, 6);
    expect(view.rounds[0]?.endedT).toBeCloseTo(0.980974, 6);
    expect(view.rounds[0]?.llmS).toBe(0);
    expect(view.rounds[0]?.simS).toBeCloseTo(1.542172722, 6);
    expect(view.rounds[0]?.calls).toEqual({ fixture: null });
    expect(view.rounds[0]?.runIds).toEqual([
      "outside-wall",
      "east-wall",
      "east-embankment",
      "west-wall",
    ]);

    expect(Object.keys(view.runs).sort()).toEqual([
      "b-nothing",
      "east-embankment",
      "east-wall",
      "outside-wall",
      "v-b-nothing",
      "v-west-wall",
      "west-wall",
    ]);
    expect(view.runs["b-nothing"]?.t).toBeCloseTo(0.4419, 6);
    expect(view.runs["b-nothing"]?.round).toBeNull();
    expect(view.runs["outside-wall"]).toMatchObject({
      simulated: false,
      round: 1,
      frames_file: null,
    });
    expect(view.runs["outside-wall"]?.metrics).toBeNull();
    expect(view.runs["east-wall"]?.frames_file).toBe("runs/east-wall.blf.gz");
    expect(view.runs["v-b-nothing"]).toMatchObject({
      round: null,
      window: "full",
    });
    expect(view.runs["v-west-wall"]).toMatchObject({
      round: null,
      window: "full",
    });
    expect(view.baselineRunId).toBe("b-nothing");

    // Only simulated screen runs count: the outside-domain run is not
    // simulated, and b-nothing and v-* are excluded (WEB §3, EVALUATION §4).
    expect(view.best).toHaveLength(2);
    expect(view.best[0]).toMatchObject({ sims: 1, score: -0.21, runId: "east-wall" });
    expect(view.best[0]?.t).toBeCloseTo(0.969654, 6);
    expect(view.best[1]).toMatchObject({
      sims: 3,
      score: -0.035,
      runId: "west-wall",
    });
    expect(view.best[1]?.t).toBeCloseTo(0.980171, 6);

    expect(view.escalations).toEqual([]);
    expect(view.verified).toEqual(["v-b-nothing", "v-west-wall"]);
    expect(view.shortlist).toEqual(["v-west-wall"]);
    expect(view.totals).toMatchObject({
      runs: 7,
      rounds: 1,
      llm_calls: 0,
      sim_s: 3.729299240000728,
    });
    expect(view.memo).toBeNull();
    expect(view.error).toBeUndefined();
  });

  it("appends a best point only when a feasible run beats the current best", () => {
    const view = reduceAll([
      screenRunCompleted(0, 1.0, "r1", 10),
      screenRunCompleted(1, 2.0, "r2", 8),
      screenRunCompleted(2, 3.0, "r3", 12),
    ]);
    expect(view.best).toEqual([
      { t: 1.0, sims: 1, score: 10, runId: "r1" },
      { t: 3.0, sims: 3, score: 12, runId: "r3" },
    ]);
  });
});
