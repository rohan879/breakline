import type {
  BenchmarkHardware,
  ClaimRow,
  CostCalibration,
  EngineRow,
  LlmMicroRow,
  NormalisedAiContributionRow,
  NormalisedEvidenceSummary,
  NormalisedSpeedRow,
  RobustnessScheme,
  RobustnessRow,
  UserValueRow,
  ValidationRow,
  VerificationRow,
} from "./types";

export const REPO_URL = "https://github.com/rohan879/breakline";

const ARM_ORDER = [
  "ultrafast",
  "standard",
  "frontier",
  "oneshot",
  "random",
  "nsga",
  "hybrid",
  "manual",
  "ea",
  "nothing",
];

function armRank(arm: string): number {
  const index = ARM_ORDER.indexOf(arm);
  return index === -1 ? ARM_ORDER.length : index;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function records(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.filter(isRecord) : [];
}

function str(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function strOrNull(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function bool(value: unknown): boolean | null {
  return typeof value === "boolean" ? value : null;
}

function normaliseValidation(row: Record<string, unknown>): ValidationRow {
  return {
    site_id: str(row.site_id),
    event_id: str(row.event_id),
    window: str(row.window),
    csi: num(row.csi),
    hit_rate: num(row.hit_rate),
    far: num(row.far),
    bias: num(row.bias),
    gauge_peak_error_m: num(row.gauge_peak_error_m),
    mass_error_pct: num(row.mass_error_pct),
    plane_csi: num(row.plane_csi),
    image: strOrNull(row.image),
  };
}

function normaliseEngine(row: Record<string, unknown>): EngineRow {
  return {
    site_id: str(row.site_id),
    host: str(row.host),
    cpu: strOrNull(row.cpu),
    cores: num(row.cores),
    n: num(row.n),
    window: strOrNull(row.window),
    median_s: num(row.median_s),
    p95_s: num(row.p95_s),
  };
}

function normaliseAiContribution(
  row: Record<string, unknown>,
): NormalisedAiContributionRow {
  const bestAt: Record<string, number | null> = {};
  if (isRecord(row.best_at)) {
    for (const [key, value] of Object.entries(row.best_at)) {
      bestAt[key] = num(value);
    }
  }
  return {
    brief_id: str(row.brief_id),
    arm: str(row.arm),
    seed: typeof row.seed === "number" ? row.seed : 0,
    simulations: num(row.simulations),
    best_at: bestAt,
    verified_best: num(row.verified_best),
    valid_rate: num(row.valid_rate),
    repair_rate: num(row.repair_rate),
    usd: num(row.usd),
    session_id: str(row.session_id),
  };
}

function normaliseHardware(value: unknown): BenchmarkHardware | null {
  if (!isRecord(value)) {
    return null;
  }
  return {
    cpu: strOrNull(value.cpu),
    cores: num(value.cores),
    os: str(value.os),
  };
}

function normaliseSpeed(row: Record<string, unknown>): NormalisedSpeedRow {
  return {
    brief_id: str(row.brief_id),
    arm: str(row.arm),
    seed: typeof row.seed === "number" ? row.seed : 0,
    model: strOrNull(row.model),
    hardware: normaliseHardware(row.hardware),
    time_to_target_s: num(row.time_to_target_s),
    target_score: num(row.target_score),
    llm_s_per_round: num(row.llm_s_per_round),
    tok_s: num(row.tok_s),
    ttft_s: num(row.ttft_s),
  };
}

function normaliseLlmMicro(row: Record<string, unknown>): LlmMicroRow {
  return {
    model: str(row.model),
    n: num(row.n),
    ttft_s_median: num(row.ttft_s_median),
    tok_s_median: num(row.tok_s_median),
    latency_s_median: num(row.latency_s_median),
  };
}

function normaliseRobustness(row: Record<string, unknown>): RobustnessRow {
  const schemes: RobustnessScheme[] = records(row.schemes).map((item) => ({
    run_id: str(item.run_id),
    protected_min: num(item.protected_min),
    protected_median: num(item.protected_median),
    protected_max: num(item.protected_max),
  }));
  return {
    session_id: str(row.session_id),
    top_stays_first_share: num(row.top_stays_first_share),
    kendall_tau_median: num(row.kendall_tau_median),
    schemes,
  };
}

function normaliseVerification(row: Record<string, unknown>): VerificationRow {
  return {
    session_id: str(row.session_id),
    runs: num(row.runs),
    mismatches: num(row.mismatches),
    ok: bool(row.ok),
  };
}

function normaliseUserValue(row: Record<string, unknown>): UserValueRow {
  return {
    participant: str(row.participant),
    role: str(row.role, "team"),
    brief_id: str(row.brief_id),
    arm: str(row.arm),
    session_id: str(row.session_id),
    active_min: num(row.active_min),
    elapsed_min: num(row.elapsed_min),
    configs_evaluated: num(row.configs_evaluated),
    first_feasible_min: num(row.first_feasible_min),
    best_screen: num(row.best_screen),
    verified_best: num(row.verified_best),
    interventions: num(row.interventions),
    match_manual_min: num(row.match_manual_min),
  };
}

function normaliseClaim(row: Record<string, unknown>): ClaimRow {
  return {
    id: str(row.id),
    text: str(row.text),
    holds: bool(row.holds),
    numbers: str(row.numbers),
  };
}

/**
 * Turn the raw summary.json into a complete EvidenceSummary. A partially
 * filled file (sections not yet generated) gets empty sections; a file that is
 * not a JSON object yields null.
 */
export function normaliseSummary(
  raw: unknown,
): NormalisedEvidenceSummary | null {
  if (!isRecord(raw)) {
    return null;
  }
  const cost = raw.cost_calibration;
  const costCalibration = isRecord(cost) && (
    num(cost.computed_gbp) !== null || num(cost.reference_gbp) !== null ||
    num(cost.factor) !== null || bool(cost.within) !== null
  ) ? (cost as CostCalibration) : null;
  return {
    generated_utc: str(raw.generated_utc),
    git_sha: str(raw.git_sha),
    validation: records(raw.validation).map(normaliseValidation),
    engine: records(raw.engine).map(normaliseEngine),
    ai_contribution: records(raw.ai_contribution).map(normaliseAiContribution),
    speed: records(raw.speed).map(normaliseSpeed),
    llm_micro: records(raw.llm_micro).map(normaliseLlmMicro),
    robustness: records(raw.robustness).map(normaliseRobustness),
    verification: records(raw.verification).map(normaliseVerification),
    cost_calibration: costCalibration,
    hydraulic_checks: records(
      raw.hydraulic_checks,
    ) as NormalisedEvidenceSummary["hydraulic_checks"],
    user_value: records(raw.user_value).map(normaliseUserValue),
    claims: records(raw.claims).map(normaliseClaim),
  };
}

/** A report can contain metadata and empty rows before benchmarks finish. */
export function evidenceResults(
  summary: NormalisedEvidenceSummary | null,
): NormalisedEvidenceSummary | null {
  if (!summary) return null;
  const hasNumber = (row: object) =>
    Object.values(row).some((value) => typeof value === "number");
  const results = {
    ...summary,
    validation: summary.validation.filter((row) => row.image || hasNumber(row)),
    engine: summary.engine.filter((row) => row.median_s !== null || row.p95_s !== null),
    ai_contribution: summary.ai_contribution.filter((row) =>
      row.session_id || row.simulations !== null || hasNumber(row.best_at) ||
      row.verified_best !== null || row.valid_rate !== null || row.repair_rate !== null ||
      row.usd !== null,
    ),
    // A recorded arm with a null time is a censored result.
    speed: summary.speed.filter((row) => row.arm && row.brief_id),
    llm_micro: summary.llm_micro.filter(hasNumber),
    robustness: summary.robustness.filter((row) =>
      hasNumber(row) || row.schemes.some(hasNumber),
    ),
    verification: summary.verification.filter((row) => row.ok !== null || hasNumber(row)),
    hydraulic_checks: summary.hydraulic_checks.filter((row) => row.value != null),
    user_value: summary.user_value.filter(hasNumber),
    claims: summary.claims.filter((row) => row.id !== ""),
  };
  const { claims, cost_calibration, ...sections } = results;
  const available =
    Object.values(sections).some((rows) => Array.isArray(rows) && rows.length > 0) ||
    cost_calibration !== null ||
    claims.some((claim) => claimStatus(claim, false) !== "pending");
  return available ? results : null;
}

export function sourceUrl(gitSha: string, path: string): string {
  const ref = gitSha !== "" && gitSha !== "unknown" ? gitSha : "main";
  return `${REPO_URL}/blob/${ref}/${path}`;
}

export function validationSourcePath(row: Pick<ValidationRow, "site_id">): string {
  return `bench/results/validation_${row.site_id}.json`;
}

export function engineSourcePath(
  row: Pick<EngineRow, "site_id" | "host">,
): string {
  return `bench/results/engine_${row.site_id}_${row.host}.json`;
}

export function sessionSourcePath(sessionId: string): string {
  return `bench/results/sessions/${sessionId}/session.json`;
}

/** Session metrics are computed from the event log, not from session.json. */
export function sessionEventsPath(sessionId: string): string {
  return `bench/results/sessions/${sessionId}/events.jsonl`;
}

export function commitUrl(gitSha: string): string {
  return gitSha !== "" && gitSha !== "unknown"
    ? `${REPO_URL}/commit/${gitSha}`
    : REPO_URL;
}

export function robustnessSourcePath(sessionId: string): string {
  return `bench/results/robust_${sessionId}.json`;
}

export function verificationSourcePath(sessionId: string): string {
  return `bench/results/verify_${sessionId}.json`;
}

export function userValueSourcePath(participant: string): string {
  return `bench/user_value/${participant}.json`;
}

export const COST_CALIBRATION_PATH = "bench/results/cost_calibration.json";
export const HYDRAULIC_CHECKS_PATH = "bench/results/hydraulic_checks.json";
export const LLM_MICRO_PATH = "bench/results/llm_micro.json";
export const SUMMARY_PATH = "bench/results/summary.json";

export function publicUrl(base: string, path: string): string {
  const prefix = base.endsWith("/") ? base : `${base}/`;
  return `${prefix}${path.replace(/^\/+/, "")}`;
}

export type ClaimStatus =
  | "holds"
  | "does not hold"
  | "pending"
  | "not measured"
  | "n/a (no threshold)";

export function claimStatus(
  claim: Pick<ClaimRow, "holds"> & { id?: string; numbers?: string },
  robustnessPresent: boolean,
): ClaimStatus {
  if (claim.id === "C7" && claim.holds === null && claim.numbers === "not measured") {
    return "not measured";
  }
  if (claim.id === "C6" && claim.holds === null) {
    return robustnessPresent ? "n/a (no threshold)" : "pending";
  }
  if (claim.holds === null) {
    return "pending";
  }
  return claim.holds ? "holds" : "does not hold";
}

export function median(values: number[]): number | null {
  if (values.length === 0) {
    return null;
  }
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  if (sorted.length % 2 === 1) {
    return sorted[middle] ?? null;
  }
  const left = sorted[middle - 1];
  const right = sorted[middle];
  if (left === undefined || right === undefined) {
    return null;
  }
  return (left + right) / 2;
}

export interface CensoredMedian {
  value: number | null;
  censored: boolean;
}

/** Median where null means censored (+inf), as in EVALUATION §5. */
export function medianCensored(values: (number | null)[]): CensoredMedian {
  if (values.length === 0) {
    return { value: null, censored: true };
  }
  const ordered = [...values].sort((a, b) => {
    if (a === null) {
      return 1;
    }
    if (b === null) {
      return -1;
    }
    return a - b;
  });
  const middle = Math.floor(ordered.length / 2);
  if (ordered.length % 2 === 1) {
    const value = ordered[middle] ?? null;
    return value === null
      ? { value: null, censored: true }
      : { value, censored: false };
  }
  const left = ordered[middle - 1] ?? null;
  const right = ordered[middle] ?? null;
  if (left === null || right === null) {
    return { value: null, censored: true };
  }
  return { value: (left + right) / 2, censored: false };
}

/**
 * Median of scores where a missing score counts as worst (−∞), the same rule
 * as #72's `_score_median`. Returns null ("none") when the median lands on a
 * missing score.
 */
export function medianAsWorst(values: (number | null)[]): number | null {
  if (values.length === 0) {
    return null;
  }
  const sorted = [...values].sort((a, b) => {
    if (a === null) {
      return b === null ? 0 : -1;
    }
    if (b === null) {
      return 1;
    }
    return a - b;
  });
  const middle = Math.floor(sorted.length / 2);
  if (sorted.length % 2 === 1) {
    return sorted[middle] ?? null;
  }
  const left = sorted[middle - 1] ?? null;
  const right = sorted[middle] ?? null;
  if (left === null || right === null) {
    return null;
  }
  return (left + right) / 2;
}

export interface ScoreStat {
  median: number | null;
  min: number | null;
  max: number | null;
  feasible: number;
  total: number;
}

function scoreStat(values: (number | null)[]): ScoreStat | null {
  if (values.length === 0) {
    return null;
  }
  const present = values.filter((value): value is number => value !== null);
  return {
    median: medianAsWorst(values),
    min: values.some((value) => value === null)
      ? null
      : present.length > 0
        ? Math.min(...present)
        : null,
    max: present.length > 0 ? Math.max(...present) : null,
    feasible: present.length,
    total: values.length,
  };
}

export interface ArmScoreStats {
  arm: string;
  sessions: number;
  /** Distinct simulation counts actually used by the arm's sessions. */
  simulations: number[];
  best32: ScoreStat | null;
  best64: ScoreStat | null;
  best128: ScoreStat | null;
  verifiedBest: ScoreStat | null;
  validRateMedian: number | null;
  repairRateMedian: number | null;
  totalUsd: number;
  medianUsd: number | null;
}

export interface BriefArmStats {
  brief_id: string;
  arms: ArmScoreStats[];
}

function groupByArm<T extends { arm: string }>(
  rows: T[],
): Map<string, T[]> {
  const groups = new Map<string, T[]>();
  for (const row of rows) {
    const list = groups.get(row.arm);
    if (list === undefined) {
      groups.set(row.arm, [row]);
    } else {
      list.push(row);
    }
  }
  return new Map(
    [...groups.entries()].sort(([a], [b]) => armRank(a) - armRank(b) || a.localeCompare(b)),
  );
}

/** EVALUATION §4 compares arms brief by brief, so stats are grouped by (brief, arm). */
export function aiArmStats(
  rows: NormalisedAiContributionRow[],
): BriefArmStats[] {
  const byBrief = new Map<string, NormalisedAiContributionRow[]>();
  for (const row of rows) {
    const list = byBrief.get(row.brief_id);
    if (list === undefined) {
      byBrief.set(row.brief_id, [row]);
    } else {
      list.push(row);
    }
  }
  return [...byBrief.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([briefId, briefRows]) => ({
      brief_id: briefId,
      arms: [...groupByArm(briefRows).entries()].map(([arm, items]) => ({
        arm,
        sessions: items.length,
        simulations: [
          ...new Set(
            items
              .map((row) => row.simulations)
              .filter((value): value is number => value !== null),
          ),
        ].sort((a, b) => a - b),
        best32: scoreStat(items.map((row) => row.best_at["32"] ?? null)),
        best64: scoreStat(items.map((row) => row.best_at["64"] ?? null)),
        best128: scoreStat(items.map((row) => row.best_at["128"] ?? null)),
        verifiedBest: scoreStat(items.map((row) => row.verified_best)),
        validRateMedian: median(
          items
            .map((row) => row.valid_rate)
            .filter((value): value is number => value !== null),
        ),
        repairRateMedian: median(
          items
            .map((row) => row.repair_rate)
            .filter((value): value is number => value !== null),
        ),
        totalUsd: items.reduce((sum, row) => sum + (row.usd ?? 0), 0),
        medianUsd: median(
          items
            .map((row) => row.usd)
            .filter((value): value is number => value !== null),
        ),
      })),
    }));
}

/**
 * Target score T = best - 0.1 * abs(best) over the highest feasible B1
 * best@128 (EVALUATION §5). Null when there is no feasible score.
 */
export function targetScore(
  summary: NormalisedEvidenceSummary,
): number | null {
  if (summary.speed.length > 0) {
    return (
      summary.speed.find((row) => row.target_score !== null)?.target_score ??
      null
    );
  }
  const b1 = summary.ai_contribution
    .filter((row) => row.brief_id === "B1")
    .map((row) => row.best_at["128"])
    .filter((value): value is number => value !== null && value !== undefined);
  if (b1.length === 0) {
    return null;
  }
  const best = Math.max(...b1);
  return best - 0.1 * Math.abs(best);
}

/** Mirrors #72's `_hardware_label`; never substitutes another host. */
export function hardwareLabel(hardware: BenchmarkHardware | null): string {
  if (hardware === null) {
    return "not recorded";
  }
  const cpu =
    hardware.cpu !== null && hardware.cpu !== "" ? hardware.cpu : "CPU unknown";
  const count =
    hardware.cores !== null
      ? `${hardware.cores} logical CPUs`
      : "CPU count unknown";
  return `${cpu}, ${count}, ${hardware.os !== "" ? hardware.os : "OS unknown"}`;
}

const SIM_CHECKPOINTS = [32, 64, 128] as const;

export interface SimsToTarget {
  arm: string;
  sims: CensoredMedian;
  reached: number;
  total: number;
}

/**
 * First checkpoint (32/64/128) whose best_at reaches the target, over the B1
 * rows only: EVALUATION §5 defines T on B1.
 */
export function simsToTargetByArm(
  rows: NormalisedAiContributionRow[],
  target: number | null,
): SimsToTarget[] {
  if (target === null) {
    return [];
  }
  const b1 = rows.filter((row) => row.brief_id === "B1");
  if (b1.length === 0) {
    return [];
  }
  return [...groupByArm(b1).entries()].map(([arm, items]) => {
    const perSeed = items.map((row) => {
      for (const n of SIM_CHECKPOINTS) {
        const value = row.best_at[String(n)];
        if (value !== null && value !== undefined && value >= target) {
          return n;
        }
      }
      return null;
    });
    return {
      arm,
      sims: medianCensored(perSeed),
      reached: perSeed.filter((value) => value !== null).length,
      total: perSeed.length,
    };
  });
}

export interface SpeedArmStats {
  arm: string;
  model: string | null;
  /** Hardware labels of the arm's rows, in order, without duplicates. */
  hardware: string[];
  timeToTarget: CensoredMedian;
  reached: number;
  total: number;
  llmSMedian: number | null;
  tokSMedian: number | null;
  ttftSMedian: number | null;
}

function medianNullable(values: (number | null)[]): number | null {
  return median(
    values.filter((value): value is number => value !== null),
  );
}

export function speedArmStats(rows: NormalisedSpeedRow[]): SpeedArmStats[] {
  return [...groupByArm(rows).entries()].map(([arm, items]) => {
    const times = items.map((row) => row.time_to_target_s);
    return {
      arm,
      model: items.find((row) => row.model !== null)?.model ?? null,
      hardware: [
        ...new Set(items.map((row) => hardwareLabel(row.hardware))),
      ],
      timeToTarget: medianCensored(times),
      reached: times.filter((value) => value !== null).length,
      total: times.length,
      llmSMedian: medianNullable(items.map((row) => row.llm_s_per_round)),
      tokSMedian: medianNullable(items.map((row) => row.tok_s)),
      ttftSMedian: medianNullable(items.map((row) => row.ttft_s)),
    };
  });
}

export interface CostArmStats {
  arm: string;
  sessions: number;
  totalUsd: number;
  medianUsd: number | null;
}

export function llmCostByArm(
  rows: NormalisedAiContributionRow[],
): CostArmStats[] {
  return [...groupByArm(rows).entries()].map(([arm, items]) => ({
    arm,
    sessions: items.length,
    totalUsd: items.reduce((sum, row) => sum + (row.usd ?? 0), 0),
    medianUsd: median(
      items
        .map((row) => row.usd)
        .filter((value): value is number => value !== null),
    ),
  }));
}

export function userValueTeamCount(
  rows: Pick<UserValueRow, "participant" | "role">[],
): number {
  return new Set(
    rows
      .filter((row) => row.role === "team")
      .map((row) => row.participant),
  ).size;
}

/** EVALUATION §8: professional rows are reported separately, never pooled. */
export function splitUserValueRows<
  T extends Pick<UserValueRow, "role">,
>(rows: T[]): { team: T[]; professional: T[] } {
  return {
    team: rows.filter((row) => row.role === "team"),
    professional: rows.filter((row) => row.role !== "team"),
  };
}

export function userValueHeading(teamCount: number): string {
  return `Team-run trial: ${teamCount} team members, not practising flood engineers; same simulator in both arms`;
}

/** Match a speed row to its session file through the shared B1 rows (§4/§5). */
export function speedSessionId(
  row: NormalisedSpeedRow,
  aiRows: NormalisedAiContributionRow[],
): string | null {
  const match = aiRows.find(
    (item) =>
      item.brief_id === row.brief_id &&
      item.arm === row.arm &&
      item.seed === row.seed,
  );
  return match?.session_id ?? null;
}
