import { describe, expect, it } from "vitest";

import type { LlmCall, SessionEvent } from "../contracts";
import { reduceAll } from "../lib/reducer";
import { callThroughput, roundTimings } from "./timing";

function call(overrides: Partial<LlmCall>): LlmCall {
  return {
    provider: "fireworks",
    model_requested:
      "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast",
    model_served: "accounts/fireworks/models/deepseek-v4p1-flash-1214",
    latency_s: 2.0,
    ttft_s: 0.5,
    tokens_in: 100,
    tokens_out: 600,
    cost_usd: 0.001,
    ok: true,
    ...overrides,
  };
}

describe("round timing bars (WEB §4.3)", () => {
  it("computes per-call throughput as tokens_out / (latency_s − ttft_s) (WEB §3)", () => {
    expect(callThroughput(call({ latency_s: 2.0, ttft_s: 0.5, tokens_out: 600 }))).toBe(
      400,
    );
    expect(callThroughput(call({ ttft_s: null }))).toBeNull();
    expect(callThroughput(call({ latency_s: 1.0, ttft_s: 1.0 }))).toBeNull();
    expect(callThroughput(call({ latency_s: 1.0, ttft_s: 2.0 }))).toBeNull();
  });

  it("gives LLM and simulation seconds and calls per completed round", () => {
    const events: SessionEvent[] = [
      { seq: 0, t: 0, type: "round.started", round: 1 },
      {
        seq: 1,
        t: 1,
        type: "proposals.received",
        round: 1,
        strategist: "setback",
        call: call({ latency_s: 2.0, ttft_s: 0.5, tokens_out: 600 }),
        schemes: [],
      },
      {
        seq: 2,
        t: 1.5,
        type: "proposals.received",
        round: 1,
        strategist: "direct",
        call: null,
        schemes: [],
      },
      {
        seq: 3,
        t: 2,
        type: "round.completed",
        round: 1,
        best_run_id: null,
        best_score: null,
        round_llm_s: 1.25,
        round_sim_s: 3.5,
      },
      { seq: 4, t: 3, type: "round.started", round: 2 },
    ];
    const timings = roundTimings(reduceAll(events));
    expect(timings).toEqual([
      {
        round: 1,
        llmS: 1.25,
        simS: 3.5,
        calls: [
          {
            strategist: "setback",
            model: "DeepSeek V4.1 Flash Ultra-fast",
            ttftS: 0.5,
            tokPerS: 400,
          },
        ],
      },
    ]);
  });

  it("has no bars before a round completes", () => {
    const events: SessionEvent[] = [
      { seq: 0, t: 0, type: "round.started", round: 1 },
    ];
    expect(roundTimings(reduceAll(events))).toEqual([]);
  });
});
