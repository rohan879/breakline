// Evidence contract types come from the generated contracts (P3-D1). The
// normalised views below only widen fields the contract requires, because a
// partially filled summary.json may omit them before a section is generated.

import type {
  AiContributionRow,
  BenchmarkHardware,
  EvidenceSummary,
  SpeedEvidenceRow,
} from "../contracts";

export type { AiContributionRow, BenchmarkHardware, EvidenceSummary, SpeedEvidenceRow };

export interface ValidationRow {
  site_id: string;
  event_id: string;
  window: string;
  csi: number | null;
  hit_rate: number | null;
  far: number | null;
  bias: number | null;
  gauge_peak_error_m: number | null;
  mass_error_pct: number | null;
  plane_csi: number | null;
  image: string | null;
}

export interface EngineRow {
  site_id: string;
  host: string;
  cpu: string | null;
  cores: number | null;
  n: number | null;
  window: string | null;
  median_s: number | null;
  p95_s: number | null;
}

export type NormalisedAiContributionRow = Omit<
  AiContributionRow,
  "simulations" | "valid_rate" | "usd"
> & {
  simulations: number | null;
  valid_rate: number | null;
  usd: number | null;
};

export type NormalisedSpeedRow = Omit<SpeedEvidenceRow, "model"> & {
  model: string | null;
};

export interface LlmMicroRow {
  model: string;
  n: number | null;
  ttft_s_median: number | null;
  tok_s_median: number | null;
  latency_s_median: number | null;
}

export interface RobustnessScheme {
  run_id: string;
  protected_min: number | null;
  protected_median: number | null;
  protected_max: number | null;
}

export interface RobustnessRow {
  session_id: string;
  top_stays_first_share: number | null;
  kendall_tau_median: number | null;
  schemes: RobustnessScheme[];
}

export interface VerificationRow {
  session_id: string;
  runs: number | null;
  mismatches: number | null;
  ok: boolean | null;
}

export interface CostCalibration {
  computed_gbp?: number | null;
  reference_gbp?: number | null;
  factor?: number | null;
  within?: boolean | null;
  [key: string]: unknown;
}

export interface UserValueRow {
  participant: string;
  role: string;
  brief_id: string;
  arm: string;
  session_id: string;
  active_min: number | null;
  elapsed_min: number | null;
  configs_evaluated: number | null;
  first_feasible_min: number | null;
  best_screen: number | null;
  verified_best: number | null;
  interventions: number | null;
  match_manual_min: number | null;
}

export interface HydraulicCheckRow {
  check?: string;
  event_id?: string;
  value?: number | string | null;
  reference?: number | string | null;
  note?: string;
  [key: string]: unknown;
}

export interface ClaimRow {
  id: string;
  text: string;
  holds: boolean | null;
  numbers: string;
}

export type NormalisedEvidenceSummary = Omit<
  EvidenceSummary,
  | "validation"
  | "engine"
  | "ai_contribution"
  | "speed"
  | "llm_micro"
  | "robustness"
  | "verification"
  | "cost_calibration"
  | "hydraulic_checks"
  | "user_value"
  | "claims"
> & {
  validation: ValidationRow[];
  engine: EngineRow[];
  ai_contribution: NormalisedAiContributionRow[];
  speed: NormalisedSpeedRow[];
  llm_micro: LlmMicroRow[];
  robustness: RobustnessRow[];
  verification: VerificationRow[];
  cost_calibration: CostCalibration | null;
  hydraulic_checks: HydraulicCheckRow[];
  user_value: UserValueRow[];
  claims: ClaimRow[];
};
