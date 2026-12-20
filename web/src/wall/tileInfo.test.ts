import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type { LlmCall, RunRecord, Scheme, SchemeOrigin } from "../contracts";
import {
  firstCriticalMessage,
  modelBadge,
  strategistLabel,
  tileHasCanvas,
  tileState,
  topDiagnosticMessage,
} from "./tileInfo";

function scheme(overrides: Partial<Scheme>): Scheme {
  return {
    scheme_id: "r01-s1-0",
    label: "Test",
    origin: { kind: "ai" },
    ...overrides,
  };
}

function run(overrides: Partial<RunRecord>): RunRecord {
  return {
    run_id: "r01-s1-0",
    scheme: scheme({}),
    event_id: "nov2000",
    window: "screen",
    simulated: true,
    metrics: null,
    ...overrides,
  };
}

describe("model badges (WEB §4.1)", () => {
  it("maps AI models to UF, STD or OPUS", () => {
    expect(
      modelBadge(
        scheme({
          origin: {
            kind: "ai",
            model:
              "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast",
          },
        }),
      ),
    ).toBe("UF");
    expect(
      modelBadge(
        scheme({
          origin: { kind: "ai", model: "deepseek-v4p1-flash-1214" },
        }),
      ),
    ).toBe("STD");
    expect(
      modelBadge(
        scheme({ origin: { kind: "ai", model: "claude-opus-5-5" } }),
      ),
    ).toBe("OPUS");
  });

  it("says UF for the real ultrafast session's calls though the served model is the base model", () => {
    const real = JSON.parse(
      readFileSync(
        fileURLToPath(
          new URL("../lib/__fixtures__/bewdley-badge-calls.json", import.meta.url),
        ),
        "utf8",
      ),
    ) as {
      calls: { round: number; strategist: string; call: LlmCall }[];
      origins: { run_id: string; scheme_id: string; origin: SchemeOrigin }[];
    };
    const call = (round: number, strategist: string) =>
      real.calls.find((c) => c.round === round && c.strategist === strategist)!
        .call;

    // Round 1: every call went to the ultrafast router; the logged served
    // model (scheme.origin.model) is the base model, which alone reads STD.
    expect(real.origins.length).toBeGreaterThan(0);
    for (const { run_id, scheme_id, origin } of real.origins) {
      expect(origin.model, run_id).toBe(
        "accounts/fireworks/models/deepseek-v4p1-flash-1214",
      );
      const round1 = real.calls.find(
        (c) => c.round === 1 && c.strategist === origin.strategist,
      )!;
      expect(round1.call.model_requested).toContain("ultrafast");
      expect(
        modelBadge({ scheme_id, label: scheme_id, origin }, round1.call),
        run_id,
      ).toBe("UF");
    }

    // Round 3: direct was escalated to Opus (model_requested claude-opus-5-5).
    expect(call(3, "direct").model_requested).toBe("claude-opus-5-5");
    expect(
      modelBadge(
        scheme({
          origin: {
            kind: "ai",
            strategist: "direct",
            model: "accounts/fireworks/models/deepseek-v4p1-flash-1214",
          },
        }),
        call(3, "direct"),
      ),
    ).toBe("OPUS");
    // explorer in the same round stayed on the ultrafast router.
    expect(
      modelBadge(
        scheme({
          origin: {
            kind: "ai",
            strategist: "explorer",
            model: "accounts/fireworks/models/deepseek-v4p1-flash-1214",
          },
        }),
        call(3, "explorer"),
      ),
    ).toBe("UF");
  });

  it("maps baseline origins to NSGA and RAND", () => {
    expect(modelBadge(scheme({ origin: { kind: "nsga" } }))).toBe("NSGA");
    expect(modelBadge(scheme({ origin: { kind: "random" } }))).toBe("RAND");
    expect(modelBadge(scheme({ origin: { kind: "baseline" } }))).toBeNull();
    expect(modelBadge(scheme({ origin: { kind: "reference" } }))).toBeNull();
    expect(modelBadge(scheme({ origin: { kind: "ai", model: null } }))).toBeNull();
  });
});

describe("tile text", () => {
  it("labels the strategist or the arm", () => {
    expect(
      strategistLabel(
        run({ scheme: scheme({ origin: { kind: "ai", strategist: "setback" } }) }),
      ),
    ).toBe("setback");
    expect(
      strategistLabel(
        run({ scheme: scheme({ origin: { kind: "baseline" } }) }),
      ),
    ).toBe("Do nothing");
    expect(
      strategistLabel(run({ scheme: scheme({ origin: { kind: "random" } }) })),
    ).toBe("random");
    expect(
      strategistLabel(
        run({ scheme: scheme({ origin: { kind: "nsga" } }) }),
        "fallback",
      ),
    ).toBe("nsga");
  });

  it("derives tile state from simulated and feasibility", () => {
    expect(
      tileState(run({ simulated: false, metrics: null })),
    ).toBe("not_simulated");
    expect(
      tileState(
        run({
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
            within_budget: false,
            feasible: false,
            score: 0,
            mass_error_pct: 0,
          },
        }),
      ),
    ).toBe("infeasible");
    expect(
      tileState(
        run({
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
            score: 1,
            mass_error_pct: 0,
          },
        }),
      ),
    ).toBe("feasible");
  });

  it("renders the canvas for every simulated run, including infeasible ones (WEB §4.1)", () => {
    expect(tileHasCanvas("feasible")).toBe(true);
    expect(tileHasCanvas("infeasible")).toBe(true);
    expect(tileHasCanvas("not_simulated")).toBe(false);
    expect(tileHasCanvas("pending")).toBe(false);
  });

  it("picks the first critical message and the highest-severity diagnostic", () => {
    const withDiagnostics = run({
      diagnostics: [
        {
          code: "duplicate",
          severity: "info",
          source: "session",
          message: "Duplicate of r01-s1-0",
        },
        {
          code: "over_budget",
          severity: "critical",
          source: "impacts",
          message: "Cost exceeds the brief budget",
        },
        {
          code: "outflanked",
          severity: "critical",
          source: "impacts",
          message: "Water goes around the west end",
        },
      ],
    });
    expect(firstCriticalMessage(withDiagnostics)).toBe(
      "Cost exceeds the brief budget",
    );
    expect(topDiagnosticMessage(withDiagnostics)).toBe(
      "Cost exceeds the brief budget",
    );

    const warningOnly = run({
      diagnostics: [
        { code: "duplicate", severity: "info", source: "session", message: "info" },
        { code: "crest_too_low", severity: "warning", source: "compiler", message: "warn" },
      ],
    });
    expect(firstCriticalMessage(warningOnly)).toBeUndefined();
    expect(topDiagnosticMessage(warningOnly)).toBe("warn");
    expect(topDiagnosticMessage(run({}))).toBeUndefined();
  });
});
