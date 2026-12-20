import type {
  Brief,
  ClimateAllowance,
  SessionRequest,
  SiteManifest,
} from "../contracts";

export type ArmChoice =
  | "ultrafast"
  | "standard"
  | "frontier"
  | "nsga"
  | "random";

/** Arms offered by the brief panel (WEB §4.4). */
export const ARM_CHOICES: readonly ArmChoice[] = [
  "ultrafast",
  "standard",
  "frontier",
  "nsga",
  "random",
];

export const BUDGET_MIN_GBP = 1_000_000;
export const BUDGET_MAX_GBP = 40_000_000;
export const BUDGET_STEP_GBP = 500_000;
export const BUDGET_DEFAULT_GBP = 15_000_000;
export const DEFAULT_ROUNDS = 8;
export const DEFAULT_MAX_DOWNSTREAM_RISE_M = 0.05;
export const DEFAULT_SEED = 0;

export interface BriefForm {
  eventId: string;
  /** 0 means "None". */
  climateUpliftPct: number;
  budgetGbp: number;
  priorityAreas: string[];
  maxNewFloodedProperties: number;
  maxDownstreamRiseM: number;
  armId: ArmChoice;
  rounds: number;
  notes: string;
}

export interface BriefErrors {
  budget?: string;
  priorityAreas?: string;
}

export function defaultForm(manifest: SiteManifest): BriefForm {
  return {
    eventId: manifest.default_event,
    climateUpliftPct: 0,
    budgetGbp: BUDGET_DEFAULT_GBP,
    priorityAreas: [],
    maxNewFloodedProperties: 0,
    maxDownstreamRiseM: DEFAULT_MAX_DOWNSTREAM_RISE_M,
    armId: "ultrafast",
    rounds: DEFAULT_ROUNDS,
    notes: "",
  };
}

/** "None" plus the manifest allowances; keeps a parsed uplift not in the manifest selectable. */
export function climateOptions(
  manifest: SiteManifest,
  selectedPct = 0,
): ClimateAllowance[] {
  const options: ClimateAllowance[] = [
    { label: "None", uplift_pct: 0 },
    ...manifest.climate_allowances.map((allowance) => ({
      label: allowance.label,
      uplift_pct: allowance.uplift_pct,
    })),
  ];
  if (
    selectedPct !== 0 &&
    !options.some((option) => option.uplift_pct === selectedPct)
  ) {
    options.push({ label: `${selectedPct}%`, uplift_pct: selectedPct });
  }
  return options;
}

export interface AreaOption {
  id: string;
  name: string;
  propertyCount: number | null;
}

/** Manifest areas plus any selected parsed area id the manifest does not list. */
export function areaOptions(
  manifest: SiteManifest,
  selected: readonly string[],
): AreaOption[] {
  const options: AreaOption[] = manifest.areas.map((area) => ({
    id: area.id,
    name: area.name,
    propertyCount: area.property_count,
  }));
  for (const id of selected) {
    if (!options.some((option) => option.id === id)) {
      options.push({ id, name: id, propertyCount: null });
    }
  }
  return options;
}

export function validateBrief(form: BriefForm): BriefErrors {
  const errors: BriefErrors = {};
  if (!(form.budgetGbp > 0)) {
    errors.budget = "Budget must be above £0.";
  }
  if (form.priorityAreas.length === 0) {
    errors.priorityAreas = "Choose at least one priority area.";
  }
  return errors;
}

/** Clamp a parsed budget to the slider range and snap it to the £0.5M step (WEB §4.4). */
function clampBudget(gbp: number): number {
  const clamped = Math.min(BUDGET_MAX_GBP, Math.max(BUDGET_MIN_GBP, gbp));
  const snapped = Math.round(clamped / BUDGET_STEP_GBP) * BUDGET_STEP_GBP;
  return Math.min(BUDGET_MAX_GBP, Math.max(BUDGET_MIN_GBP, snapped));
}

export function buildBrief(siteId: string, form: BriefForm): Brief {
  return {
    site_id: siteId,
    event_id: form.eventId,
    climate_uplift_pct: form.climateUpliftPct,
    budget_gbp: form.budgetGbp,
    priority_areas: form.priorityAreas,
    max_new_flooded_properties: form.maxNewFloodedProperties,
    max_downstream_rise_m: form.maxDownstreamRiseM,
    notes: form.notes,
  };
}

/** The web sends only `{arm_id, rounds, seed}`; the server fills the rest (CONTRACTS §6a). */
export function buildSessionRequest(
  siteId: string,
  form: BriefForm,
): SessionRequest {
  return {
    brief: buildBrief(siteId, form),
    arm: {
      arm_id: form.armId,
      rounds: form.rounds,
      seed: DEFAULT_SEED,
    },
  };
}

/** Fill the form from a Nexus-parsed brief; arm and rounds are not part of a brief. */
export function applyParsedBrief(form: BriefForm, parsed: Brief): BriefForm {
  return {
    ...form,
    eventId: parsed.event_id,
    climateUpliftPct: parsed.climate_uplift_pct ?? 0,
    budgetGbp: clampBudget(parsed.budget_gbp),
    priorityAreas: [...(parsed.priority_areas ?? [])],
    maxNewFloodedProperties: parsed.max_new_flooded_properties ?? 0,
    maxDownstreamRiseM:
      parsed.max_downstream_rise_m ?? DEFAULT_MAX_DOWNSTREAM_RISE_M,
    notes: parsed.notes ?? "",
  };
}
