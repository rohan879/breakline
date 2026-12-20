import { describe, expect, it } from "vitest";

import type { LlmCall, Scheme } from "../contracts";
import { displayRationale, modelLabel, originLine } from "./rationale";

function call(overrides: Partial<LlmCall> = {}): LlmCall {
  return {
    provider: "fireworks",
    model_requested:
      "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast",
    model_served: "accounts/fireworks/models/deepseek-v4p1-flash-1214",
    latency_s: 1.2,
    ttft_s: 0.8,
    tokens_in: 100,
    tokens_out: 200,
    cost_usd: 0.001,
    ok: true,
    ...overrides,
  };
}

function scheme(origin: Scheme["origin"]): Scheme {
  return { scheme_id: "r03-s1-0", label: "Scheme", origin };
}

describe("rationale origin line (WEB §4.2)", () => {
  it("suppresses only missing text and the exact placeholder", () => {
    expect(displayRationale(undefined)).toBeNull();
    expect(displayRationale("")).toBeNull();
    expect(displayRationale("Placeholder")).toBeNull();
    expect(displayRationale("Placeholder for a gate")).toBe("Placeholder for a gate");
  });

  it("formats strategist · model · round · from parent (spec example)", () => {
    const line = originLine(
      scheme({
        kind: "ai",
        strategist: "setback",
        model: "accounts/fireworks/models/deepseek-v4p1-flash-1214",
        round: 3,
        parent_ids: ["r02-s1-0"],
      }),
      call(),
    );
    expect(line).toBe(
      "setback · DeepSeek V4.1 Flash Ultra-fast · round 3 · from r02-s1-0",
    );
  });

  it("falls back to the origin model without a call and omits empty parts", () => {
    expect(
      originLine(
        scheme({
          kind: "ai",
          strategist: "direct",
          model: "accounts/fireworks/models/deepseek-v4p1-flash-1214",
          round: 1,
          parent_ids: [],
        }),
        null,
      ),
    ).toBe("direct · DeepSeek V4.1 Flash · round 1");
    expect(
      originLine(scheme({ kind: "baseline", strategist: null, model: null })),
    ).toBe("Do nothing");
    expect(
      originLine(scheme({ kind: "random", strategist: "random", round: 2 })),
    ).toBe("random · round 2");
  });

  it("labels known models and strips Fireworks account prefixes", () => {
    expect(
      modelLabel("accounts/fireworks/models/deepseek-v4p1-flash-1214"),
    ).toBe("DeepSeek V4.1 Flash");
    expect(
      modelLabel(
        "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast",
      ),
    ).toBe("DeepSeek V4.1 Flash Ultra-fast");
    expect(modelLabel("claude-opus-5-5")).toBe("Claude Opus 5.5");
    expect(modelLabel("accounts/fireworks/models/other-model")).toBe(
      "other-model",
    );
  });
});
