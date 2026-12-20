import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type { Diagnostic, RunMetrics, SessionEvent } from "../contracts";
import {
  formatInteger,
  fullWindowRows,
  metricRows,
  sortDiagnostics,
} from "./metrics";

function recordedRun(runId: string): RunMetrics {
  const path = fileURLToPath(
    new URL("../lib/__fixtures__/tiny-fixture/events.jsonl", import.meta.url),
  );
  for (const line of readFileSync(path, "utf8").split("\n")) {
    if (line.trim() === "") {
      continue;
    }
    const event = JSON.parse(line) as SessionEvent;
    if (
      event.type === "run.completed" &&
      event.record.run_id === runId &&
      event.record.metrics !== null
    ) {
      return event.record.metrics;
    }
  }
  throw new Error(`no recorded run ${runId}`);
}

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

describe("Detail metrics table", () => {
  it("formats cost as '£9.6M (screening ±50%)' (WEB §4.2)", () => {
    const rows = metricRows(metrics({ cost_gbp: 9_600_000 }));
    const cost = rows.find((row) => row.key === "cost_gbp");
    expect(cost?.value).toBe("£9.6M (screening ±50%)");
  });

  it("includes every RunMetrics field", () => {
    const keys = metricRows(metrics({})).map((row) => row.key);
    expect(new Set(keys)).toEqual(
      new Set([
        "properties_affected",
        "properties_flooded",
        "properties_protected",
        "priority_protected",
        "properties_newly_flooded",
        "newly_wet_area_m2",
        "deeper_area_m2",
        "downstream_stage_change_m",
        "cost_gbp",
        "damage_gbp",
        "damage_avoided_gbp",
        "benefit_cost_ratio",
        "within_budget",
        "feasible",
        "score",
        "mass_error_pct",
        "csi",
      ]),
    );
    expect(keys).toHaveLength(17);
  });

  it("formats the recorded tiny-fixture west-wall run.completed", () => {
    const rows = metricRows(recordedRun("west-wall"));
    const value = (key: keyof RunMetrics) =>
      rows.find((row) => row.key === key)?.value;
    expect(value("score")).toBe("-0.04");
    expect(value("cost_gbp")).toBe("£70k (screening ±50%)");
    expect(value("damage_gbp")).toBe("£323.1k");
    expect(value("damage_avoided_gbp")).toBe("−£29");
    expect(value("downstream_stage_change_m")).toBe("0.000 m");
    expect(value("mass_error_pct")).toBe("9.68e-6%");
    expect(value("benefit_cost_ratio")).toBe("0.00");
    expect(value("csi")).toBe("—");
    expect(value("feasible")).toBe("Yes");
  });

  it("formats integers with grouping", () => {
    expect(formatInteger(0)).toBe("0");
    expect(formatInteger(1234)).toBe("1,234");
    expect(formatInteger(1234567)).toBe("1,234,567");
  });
});

describe("full-window block (WEB §4.2)", () => {
  it("puts the verified full-window metrics side by side with the screen metrics", () => {
    const screen = metrics({
      properties_protected: 20,
      properties_flooded: 12,
      score: 39.2739,
      cost_gbp: 9_600_000,
    });
    const full = metrics({
      properties_protected: 18,
      properties_flooded: 11,
      score: 35.1,
      cost_gbp: 9_600_000,
    });
    const rows = fullWindowRows(screen, full);
    expect(rows.map((row) => row.label)).toEqual(
      metricRows(screen).map((row) => row.label),
    );
    const protectedRow = rows.find(
      (row) => row.label === "Properties protected",
    );
    expect(protectedRow?.screen).toBe("20");
    expect(protectedRow?.full).toBe("18");
    const costRow = rows.find((row) => row.label === "Cost");
    expect(costRow?.screen).toBe("£9.6M (screening ±50%)");
    expect(costRow?.full).toBe("£9.6M (screening ±50%)");
  });
});

describe("diagnostics list order", () => {
  it("puts the highest severity first and keeps log order on ties", () => {
    const diagnostics: Diagnostic[] = [
      { code: "no_benefit", severity: "warning", source: "impacts", message: "w1" },
      { code: "overtopped", severity: "critical", source: "impacts", message: "c1" },
      { code: "no_benefit", severity: "info", source: "impacts", message: "i1" },
      { code: "overtopped", severity: "critical", source: "engine", message: "c2" },
      { code: "no_benefit", severity: "warning", source: "impacts", message: "w2" },
    ];
    expect(sortDiagnostics(diagnostics).map((d) => d.message)).toEqual([
      "c1",
      "c2",
      "w1",
      "w2",
      "i1",
    ]);
    expect(sortDiagnostics(undefined)).toEqual([]);
  });
});
