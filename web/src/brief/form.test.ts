import { describe, expect, it } from "vitest";

import type { Brief, SiteManifest } from "../contracts";
import {
  ARM_CHOICES,
  BUDGET_DEFAULT_GBP,
  BUDGET_MAX_GBP,
  BUDGET_MIN_GBP,
  BUDGET_STEP_GBP,
  applyParsedBrief,
  buildBrief,
  buildSessionRequest,
  climateOptions,
  defaultForm,
  validateBrief,
} from "./form";

const MANIFEST = {
  site_id: "bewdley",
  name: "Bewdley",
  events: ["nov2000", "oct1998"],
  default_event: "nov2000",
  climate_allowances: [
    { label: "2050s central", uplift_pct: 15 },
    { label: "2080s higher central", uplift_pct: 40 },
  ],
  areas: [
    {
      id: "beales_corner",
      name: "Beales Corner",
      building_count: 9,
      property_count: 34,
      bank: "left",
      chainage_m: [0, 100],
    },
    {
      id: "load_street",
      name: "Load Street",
      building_count: 2,
      property_count: 40,
      bank: "right",
      chainage_m: [100, 200],
    },
  ],
} as SiteManifest;

describe("brief form defaults", () => {
  it("uses the WEB §4.4 defaults", () => {
    const form = defaultForm(MANIFEST);
    expect(form).toEqual({
      eventId: "nov2000",
      climateUpliftPct: 0,
      budgetGbp: BUDGET_DEFAULT_GBP,
      priorityAreas: [],
      maxNewFloodedProperties: 0,
      maxDownstreamRiseM: 0.05,
      armId: "ultrafast",
      rounds: 8,
      notes: "",
    });
    expect(BUDGET_DEFAULT_GBP).toBe(15_000_000);
    expect(BUDGET_MIN_GBP).toBe(1_000_000);
    expect(BUDGET_MAX_GBP).toBe(40_000_000);
    expect(BUDGET_STEP_GBP).toBe(500_000);
  });

  it("offers the arms and climate options from the spec and manifest", () => {
    expect(ARM_CHOICES).toEqual([
      "ultrafast",
      "standard",
      "frontier",
      "nsga",
      "random",
    ]);
    expect(climateOptions(MANIFEST)).toEqual([
      { label: "None", uplift_pct: 0 },
      { label: "2050s central", uplift_pct: 15 },
      { label: "2080s higher central", uplift_pct: 40 },
    ]);
  });
});

describe("brief validation", () => {
  it("requires a budget above zero", () => {
    const form = {
      ...defaultForm(MANIFEST),
      budgetGbp: 0,
      priorityAreas: ["beales_corner"],
    };
    expect(validateBrief(form)).toEqual({ budget: "Budget must be above £0." });
  });

  it("requires at least one priority area", () => {
    expect(validateBrief(defaultForm(MANIFEST))).toEqual({
      priorityAreas: "Choose at least one priority area.",
    });
  });

  it("accepts a valid form", () => {
    const form = {
      ...defaultForm(MANIFEST),
      priorityAreas: ["beales_corner"],
    };
    expect(validateBrief(form)).toEqual({});
  });
});

describe("building the request", () => {
  it("sends only arm_id, rounds and seed for the arm (CONTRACTS §6a)", () => {
    const form = {
      ...defaultForm(MANIFEST),
      eventId: "oct1998",
      climateUpliftPct: 15,
      budgetGbp: 12_500_000,
      priorityAreas: ["beales_corner", "load_street"],
      maxNewFloodedProperties: 3,
      maxDownstreamRiseM: 0.1,
      armId: "standard" as const,
      rounds: 4,
    };
    const request = buildSessionRequest("bewdley", form);
    expect(Object.keys(request.arm).sort()).toEqual([
      "arm_id",
      "rounds",
      "seed",
    ]);
    expect(request.arm).toEqual({ arm_id: "standard", rounds: 4, seed: 0 });
    expect(request.brief).toEqual({
      site_id: "bewdley",
      event_id: "oct1998",
      climate_uplift_pct: 15,
      budget_gbp: 12_500_000,
      priority_areas: ["beales_corner", "load_street"],
      max_new_flooded_properties: 3,
      max_downstream_rise_m: 0.1,
      notes: "",
    });
  });

  it("builds the brief without arm fields", () => {
    const form = {
      ...defaultForm(MANIFEST),
      priorityAreas: ["beales_corner"],
    };
    expect(buildBrief("bewdley", form)).toEqual({
      site_id: "bewdley",
      event_id: "nov2000",
      climate_uplift_pct: 0,
      budget_gbp: 15_000_000,
      priority_areas: ["beales_corner"],
      max_new_flooded_properties: 0,
      max_downstream_rise_m: 0.05,
      notes: "",
    });
  });
});

describe("applying a parsed brief", () => {
  const parsed: Brief = {
    site_id: "bewdley",
    event_id: "oct1998",
    climate_uplift_pct: 40,
    budget_gbp: 22_000_000,
    priority_areas: ["load_street"],
    max_new_flooded_properties: 2,
    max_downstream_rise_m: 0.02,
    notes: "protect the town",
  };

  it("fills the form and keeps the arm and rounds", () => {
    const form = applyParsedBrief(
      { ...defaultForm(MANIFEST), armId: "frontier", rounds: 3 },
      parsed,
    );
    expect(form).toEqual({
      eventId: "oct1998",
      climateUpliftPct: 40,
      budgetGbp: 22_000_000,
      priorityAreas: ["load_street"],
      maxNewFloodedProperties: 2,
      maxDownstreamRiseM: 0.02,
      armId: "frontier",
      rounds: 3,
      notes: "protect the town",
    });
  });

  it("keeps an uplift that is not a manifest allowance selectable", () => {
    const form = applyParsedBrief(defaultForm(MANIFEST), {
      ...parsed,
      climate_uplift_pct: 27,
    });
    expect(form.climateUpliftPct).toBe(27);
    expect(climateOptions(MANIFEST, form.climateUpliftPct)).toEqual([
      { label: "None", uplift_pct: 0 },
      { label: "2050s central", uplift_pct: 15 },
      { label: "2080s higher central", uplift_pct: 40 },
      { label: "27%", uplift_pct: 27 },
    ]);
  });

  it("clamps the budget to the slider range", () => {
    const high = applyParsedBrief(defaultForm(MANIFEST), {
      ...parsed,
      budget_gbp: 90_000_000,
    });
    expect(high.budgetGbp).toBe(BUDGET_MAX_GBP);
    const low = applyParsedBrief(defaultForm(MANIFEST), {
      ...parsed,
      budget_gbp: 500_000,
    });
    expect(low.budgetGbp).toBe(BUDGET_MIN_GBP);
  });

  it("snaps the parsed budget to the £0.5M slider step", () => {
    const form = applyParsedBrief(defaultForm(MANIFEST), {
      ...parsed,
      budget_gbp: 12_300_000,
    });
    expect(form.budgetGbp).toBe(12_500_000);
    expect(form.budgetGbp % BUDGET_STEP_GBP).toBe(0);
  });
});
