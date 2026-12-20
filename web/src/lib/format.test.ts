import { describe, expect, it } from "vitest";

import type { RunMetrics } from "../contracts";
import { formatGbpCompact, formatScore, formatTileFooter } from "./format";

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
    mass_error_pct: 0,
    ...overrides,
  };
}

describe("tile formatting", () => {
  it("formats the tile footer as score · +protected · −newly flooded · £cost", () => {
    // WEB §4.1 footer order and separators.
    expect(
      formatTileFooter(
        metrics({
          score: 18,
          properties_protected: 5,
          properties_newly_flooded: 0,
          cost_gbp: 9_600_000,
        }),
      ),
    ).toBe("18.00 · +5 · −0 · £9.6M");
  });

  it("formats cost compactly", () => {
    expect(formatGbpCompact(0)).toBe("£0");
    expect(formatGbpCompact(950)).toBe("£950");
    expect(formatGbpCompact(950_000)).toBe("£950k");
    expect(formatGbpCompact(2_000_000)).toBe("£2M");
    expect(formatGbpCompact(9_600_000)).toBe("£9.6M");
    expect(formatGbpCompact(1_260_000)).toBe("£1.3M");
  });

  it("formats scores to two decimals", () => {
    expect(formatScore(12.5)).toBe("12.50");
    expect(formatScore(0)).toBe("0.00");
  });
});
