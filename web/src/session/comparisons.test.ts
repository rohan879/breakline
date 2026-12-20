import { describe, expect, it } from "vitest";

import type {
  DataIndex,
  RunMetrics,
  RunRecord,
  SessionEvent,
  SessionInfo,
} from "../contracts";
import type { DataSource } from "../datasource";
import { loadComparisonLines } from "./comparisons";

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
    event_id: "nov2000",
    window: "screen",
    simulated: true,
    metrics: metrics(score),
    diagnostics: [],
    frames_file: null,
  };
}

function bestEvent(score: number, t: number): SessionEvent {
  return {
    seq: 0,
    t,
    type: "run.completed",
    round: 1,
    record: runRecord("r1", score),
  };
}

function sessionInfo(sessionId: string): SessionInfo {
  return {
    session_id: sessionId,
    created_utc: "2026-12-19T00:00:00Z",
    site_id: "bewdley",
    brief: {
      site_id: "bewdley",
      event_id: "nov2000",
      climate_uplift_pct: 0,
      budget_gbp: 15_000_000,
      priority_areas: ["beales_corner"],
      max_new_flooded_properties: 0,
      max_downstream_rise_m: 0.05,
      notes: "",
    },
    arm: {
      arm_id: "ultrafast",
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
    status: "completed",
  };
}

interface StreamSpec {
  events?: SessionEvent[];
  fail?: boolean;
  stall?: boolean;
  delayMs?: number;
}

function fakeSource(
  streams: Record<string, StreamSpec>,
  stats: { active: number; maxActive: number },
): DataSource {
  const unused = async (): Promise<never> => {
    throw new Error("unused");
  };
  return {
    mode: "replay",
    index: unused,
    manifest: unused,
    assetUrl: () => "",
    event: unused,
    session: unused,
    frames: unused,
    eventsText: unused,
    events: async function* (sessionId, opts) {
      const spec = streams[sessionId] ?? {};
      stats.active++;
      stats.maxActive = Math.max(stats.maxActive, stats.active);
      try {
        if (spec.delayMs !== undefined) {
          await new Promise((resolve) => setTimeout(resolve, spec.delayMs));
        }
        if (spec.stall) {
          await new Promise<void>((_, reject) => {
            const onAbort = () => reject(new Error("aborted"));
            if (opts.signal.aborted) {
              onAbort();
            } else {
              opts.signal.addEventListener("abort", onAbort, { once: true });
            }
          });
        }
        for (const event of spec.events ?? []) {
          yield event;
        }
        if (spec.fail) {
          throw new Error("stream failed");
        }
      } finally {
        stats.active--;
      }
    },
  };
}

function indexOf(sessionIds: string[], current: string): DataIndex {
  return {
    sites: [],
    sessions: [current, ...sessionIds].map(sessionInfo),
  };
}

describe("comparison line loading (WEB §4.3)", () => {
  it("caps concurrent event streams at 4 and keeps index order", async () => {
    const ids = ["s1", "s2", "s3", "s4", "s5", "s6"];
    const stats = { active: 0, maxActive: 0 };
    const streams: Record<string, StreamSpec> = {};
    ids.forEach((id, i) => {
      streams[id] = {
        delayMs: 5,
        events: [bestEvent(10 + i, 1)],
      };
    });
    const lines = await loadComparisonLines(
      fakeSource(streams, stats),
      indexOf(ids, "current"),
      sessionInfo("current"),
    );
    expect(stats.maxActive).toBeLessThanOrEqual(4);
    expect(stats.maxActive).toBeGreaterThan(1);
    expect(lines.map((line) => line.sessionId)).toEqual(ids);
    expect(lines.map((line) => line.points[0]?.score)).toEqual([
      10, 11, 12, 13, 14, 15,
    ]);
  });

  it("drops only the failed session's line", async () => {
    const ids = ["ok-1", "broken", "ok-2"];
    const stats = { active: 0, maxActive: 0 };
    const streams: Record<string, StreamSpec> = {
      "ok-1": { events: [bestEvent(1, 1)] },
      broken: { events: [bestEvent(2, 1)], fail: true },
      "ok-2": { events: [bestEvent(3, 1)] },
    };
    const lines = await loadComparisonLines(
      fakeSource(streams, stats),
      indexOf(ids, "current"),
      sessionInfo("current"),
    );
    expect(lines.map((line) => line.sessionId)).toEqual(["ok-1", "ok-2"]);
  });

  it("drops a stalled stream after the timeout and keeps the others", async () => {
    const ids = ["ok", "stalled"];
    const stats = { active: 0, maxActive: 0 };
    const streams: Record<string, StreamSpec> = {
      ok: { events: [bestEvent(1, 1)] },
      stalled: { stall: true },
    };
    const started = Date.now();
    const lines = await loadComparisonLines(
      fakeSource(streams, stats),
      indexOf(ids, "current"),
      sessionInfo("current"),
      { timeoutMs: 20 },
    );
    expect(lines.map((line) => line.sessionId)).toEqual(["ok"]);
    expect(Date.now() - started).toBeLessThan(1000);
  });

  it("returns no lines when no session matches", async () => {
    const stats = { active: 0, maxActive: 0 };
    const lines = await loadComparisonLines(
      fakeSource({}, stats),
      { sites: [], sessions: [sessionInfo("current")] },
      sessionInfo("current"),
    );
    expect(lines).toEqual([]);
  });
});
