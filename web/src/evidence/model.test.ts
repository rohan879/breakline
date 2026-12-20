import { describe, expect, it } from "vitest";

import {
  aiArmStats,
  claimStatus,
  commitUrl,
  engineSourcePath,
  hardwareLabel,
  evidenceResults,
  llmCostByArm,
  median,
  medianAsWorst,
  medianCensored,
  normaliseSummary,
  publicUrl,
  REPO_URL,
  robustnessSourcePath,
  sessionEventsPath,
  sessionSourcePath,
  simsToTargetByArm,
  sourceUrl,
  speedArmStats,
  splitUserValueRows,
  targetScore,
  userValueHeading,
  userValueSourcePath,
  userValueTeamCount,
  validationSourcePath,
  verificationSourcePath,
} from "./model";
import type {
  NormalisedAiContributionRow,
  NormalisedEvidenceSummary,
  NormalisedSpeedRow,
} from "./types";

function aiRow(overrides: Partial<NormalisedAiContributionRow>): NormalisedAiContributionRow {
  return {
    brief_id: "B1",
    arm: "ultrafast",
    seed: 0,
    simulations: 128,
    best_at: { "32": 0.4, "64": 0.6, "128": 0.8 },
    verified_best: 0.7,
    valid_rate: 1,
    repair_rate: 0.5,
    usd: 0.1,
    session_id: "s-0",
    ...overrides,
  };
}

function speedRow(overrides: Partial<NormalisedSpeedRow>): NormalisedSpeedRow {
  return {
    brief_id: "B1",
    arm: "ultrafast",
    seed: 0,
    model: "m",
    hardware: { cpu: "AMD", cores: 16, os: "Linux" },
    time_to_target_s: 10,
    target_score: 0.72,
    llm_s_per_round: 2,
    tok_s: 100,
    ttft_s: 0.2,
    ...overrides,
  };
}

function emptySummary(): NormalisedEvidenceSummary {
  return {
    generated_utc: "",
    git_sha: "",
    validation: [],
    engine: [],
    ai_contribution: [],
    speed: [],
    llm_micro: [],
    robustness: [],
    verification: [],
    cost_calibration: null,
    hydraulic_checks: [],
    user_value: [],
    claims: [],
  };
}

describe("evidence availability", () => {
  it("keeps missing, empty, metadata-only and pending reports out of results", () => {
    for (const raw of [
      null,
      {},
      { engine: [{}], cost_calibration: { note: "pending" } },
      { validation: [{ site_id: "bewdley", csi: null }] },
      {
        generated_utc: "2026-12-20",
        git_sha: "abc",
        cost_calibration: {},
        claims: [{ id: "C1", holds: null, numbers: "pending" }],
      },
    ]) {
      expect(evidenceResults(normaliseSummary(raw))).toBeNull();
    }
  });

  it("keeps partial results, zeroes, censored times and explicit negative results", () => {
    for (const partial of [
      { validation: [{ site_id: "bewdley", csi: 0 }] },
      { speed: [speedRow({ time_to_target_s: null })] },
      { cost_calibration: { within: false } },
      { claims: [{ id: "C1", holds: false }] },
      { claims: [{ id: "C7", holds: null, numbers: "not measured" }] },
    ]) {
      expect(evidenceResults(normaliseSummary(partial))).not.toBeNull();
    }
  });

  it("does not label a host without timing results as measured", () => {
    const mixed = normaliseSummary({
      engine: [{ host: "test", cores: 4 }],
      verification: [{ session_id: "test", ok: false }],
    });
    expect(evidenceResults(mixed)?.engine).toEqual([]);
    expect(evidenceResults(mixed)?.verification).toHaveLength(1);
  });
});

describe("normaliseSummary", () => {
  it("accepts a partially filled summary and marks missing sections empty", () => {
    const summary = normaliseSummary({
      generated_utc: "2026-12-20T00:00:00Z",
      git_sha: "abc123",
      validation: [
        {
          site_id: "bewdley",
          event_id: "nov2000",
          window: "full",
          csi: 0.826,
          image: "evidence/validation_bewdley_nov2000.png",
        },
      ],
    });
    expect(summary).not.toBeNull();
    expect(summary?.validation).toHaveLength(1);
    expect(summary?.validation[0]?.csi).toBe(0.826);
    expect(summary?.validation[0]?.hit_rate).toBeNull();
    expect(summary?.engine).toEqual([]);
    expect(summary?.ai_contribution).toEqual([]);
    expect(summary?.speed).toEqual([]);
    expect(summary?.llm_micro).toEqual([]);
    expect(summary?.robustness).toEqual([]);
    expect(summary?.verification).toEqual([]);
    expect(summary?.cost_calibration).toBeNull();
    expect(summary?.hydraulic_checks).toEqual([]);
    expect(summary?.user_value).toEqual([]);
    expect(summary?.claims).toEqual([]);
  });

  it("rejects non-object JSON", () => {
    expect(normaliseSummary(null)).toBeNull();
    expect(normaliseSummary("[]")).toBeNull();
    expect(normaliseSummary([])).toBeNull();
  });

  it("keeps simulations as given and hardware as recorded", () => {
    const summary = normaliseSummary({
      ai_contribution: [
        { brief_id: "B1", arm: "ultrafast", seed: 0, simulations: 117 },
        { brief_id: "B1", arm: "ultrafast", seed: 1 },
      ],
      speed: [
        {
          brief_id: "B1",
          arm: "ultrafast",
          seed: 0,
          hardware: { cpu: "AMD Ryzen", cores: 24, os: "Linux" },
        },
        { brief_id: "B1", arm: "standard", seed: 0, hardware: null },
      ],
    });
    expect(summary?.ai_contribution[0]?.simulations).toBe(117);
    expect(summary?.ai_contribution[1]?.simulations).toBeNull();
    expect(summary?.speed[0]?.hardware).toEqual({
      cpu: "AMD Ryzen",
      cores: 24,
      os: "Linux",
    });
    expect(summary?.speed[1]?.hardware).toBeNull();
  });

  it("keeps the cost calibration object when present", () => {
    const summary = normaliseSummary({
      cost_calibration: {
        computed_gbp: 20100000,
        reference_gbp: 29000000,
        factor: 6,
        within: true,
      },
    });
    expect(summary?.cost_calibration?.factor).toBe(6);
    expect(summary?.cost_calibration?.within).toBe(true);
  });
});

describe("source links", () => {
  it("links to the repository file at the summary commit", () => {
    expect(sourceUrl("abc123", "bench/results/validation_bewdley.json")).toBe(
      "https://github.com/rohan879/breakline/blob/abc123/bench/results/validation_bewdley.json",
    );
    expect(sourceUrl("unknown", "bench/results/hydraulic_checks.json")).toBe(
      "https://github.com/rohan879/breakline/blob/main/bench/results/hydraulic_checks.json",
    );
  });

  it("derives the source file for each section from its row (EVALUATION §6)", () => {
    expect(validationSourcePath({ site_id: "bewdley" })).toBe(
      "bench/results/validation_bewdley.json",
    );
    expect(engineSourcePath({ site_id: "bewdley", host: "nixos" })).toBe(
      "bench/results/engine_bewdley_nixos.json",
    );
    expect(sessionSourcePath("bewdley-random-1")).toBe(
      "bench/results/sessions/bewdley-random-1/session.json",
    );
    expect(sessionEventsPath("bewdley-random-1")).toBe(
      "bench/results/sessions/bewdley-random-1/events.jsonl",
    );
    expect(robustnessSourcePath("bewdley-random-1")).toBe(
      "bench/results/robust_bewdley-random-1.json",
    );
    expect(verificationSourcePath("bewdley-random-1")).toBe(
      "bench/results/verify_bewdley-random-1.json",
    );
    expect(userValueSourcePath("P1")).toBe("bench/user_value/P1.json");
  });

  it("links a commit only when git_sha is usable", () => {
    expect(commitUrl("abc123")).toBe(
      "https://github.com/rohan879/breakline/commit/abc123",
    );
    expect(commitUrl("unknown")).toBe(REPO_URL);
    expect(commitUrl("")).toBe(REPO_URL);
  });

  it("resolves public evidence paths under the app base URL", () => {
    expect(publicUrl("/", "evidence/validation_bewdley_nov2000.png")).toBe(
      "/evidence/validation_bewdley_nov2000.png",
    );
    expect(publicUrl("./", "evidence/validation_bewdley_nov2000.png")).toBe(
      "./evidence/validation_bewdley_nov2000.png",
    );
  });
});

describe("claimStatus", () => {
  it("distinguishes the cancelled trial from missing data", () => {
    expect(claimStatus({ id: "C7", holds: null, numbers: "not measured" }, false)).toBe("not measured");
    expect(claimStatus({ id: "C7", holds: null, numbers: "pending" }, false)).toBe("pending");
  });
  it("maps holds to text and pending for null", () => {
    expect(claimStatus({ holds: true }, false)).toBe("holds");
    expect(claimStatus({ holds: false }, false)).toBe("does not hold");
    expect(claimStatus({ holds: null }, false)).toBe("pending");
  });

  it("reports C6 as n/a once robustness rows exist (no threshold)", () => {
    expect(claimStatus({ id: "C6", holds: null }, true)).toBe(
      "n/a (no threshold)",
    );
    expect(claimStatus({ id: "C6", holds: null }, false)).toBe("pending");
  });
});

describe("medians", () => {
  it("computes the statistical median", () => {
    expect(median([3, 1, 2])).toBe(2);
    expect(median([1, 2, 3, 4])).toBe(2.5);
    expect(median([])).toBeNull();
  });

  it("treats null as censored (+inf) for time-to-target", () => {
    expect(medianCensored([10, 20, 30])).toEqual({ value: 20, censored: false });
    expect(medianCensored([10, null, null])).toEqual({
      value: null,
      censored: true,
    });
    expect(medianCensored([10, 20, null])).toEqual({
      value: 20,
      censored: false,
    });
    expect(medianCensored([10, 20, 30, null])).toEqual({
      value: 25,
      censored: false,
    });
    expect(medianCensored([10, 20, null, null])).toEqual({
      value: null,
      censored: true,
    });
    expect(medianCensored([])).toEqual({ value: null, censored: true });
  });

  it("treats a missing score as worst (−inf), matching #72 _score_median", () => {
    expect(medianAsWorst([0.4, 0.9, null])).toBe(0.4);
    expect(medianAsWorst([null, null, 0.5])).toBeNull();
    expect(medianAsWorst([null, 0.5])).toBeNull();
    expect(medianAsWorst([0.4, 0.9])).toBe(0.65);
    expect(medianAsWorst([])).toBeNull();
  });
});

describe("aiArmStats", () => {
  it("groups by brief and arm, one block per brief (EVALUATION §4)", () => {
    const rows = [
      aiRow({
        brief_id: "B1",
        seed: 0,
        best_at: { "32": 0.1, "64": 0.2, "128": 0.8 },
        verified_best: 0.7,
        usd: 1,
      }),
      aiRow({
        brief_id: "B1",
        seed: 1,
        best_at: { "32": 0.2, "64": 0.3, "128": 0.8 },
        verified_best: 0.6,
        usd: 2,
      }),
      aiRow({
        brief_id: "B1",
        seed: 2,
        best_at: { "32": 0.3, "64": 0.4, "128": 0.8 },
        verified_best: 0.8,
        usd: 3,
      }),
      aiRow({
        brief_id: "B2",
        seed: 0,
        best_at: { "32": 0.1, "64": 0.2, "128": 0.3 },
        verified_best: 0.3,
        usd: 1,
        session_id: "s-b2",
      }),
      aiRow({
        brief_id: "B1",
        arm: "random",
        seed: 0,
        best_at: { "32": 0.2, "64": 0.4, "128": 0.6 },
        verified_best: 0.5,
        repair_rate: null,
        usd: 0,
        session_id: "r-0",
      }),
    ];
    const blocks = aiArmStats(rows);
    expect(blocks.map((block) => block.brief_id)).toEqual(["B1", "B2"]);
    const b1 = blocks[0]!;
    expect(b1.arms.map((row) => row.arm)).toEqual(["ultrafast", "random"]);
    const uf = b1.arms[0]!;
    expect(uf.sessions).toBe(3);
    expect(uf.simulations).toEqual([128]);
    expect(uf.best128).toEqual({
      median: 0.8,
      min: 0.8,
      max: 0.8,
      feasible: 3,
      total: 3,
    });
    expect(uf.verifiedBest).toEqual({
      median: 0.7,
      min: 0.6,
      max: 0.8,
      feasible: 3,
      total: 3,
    });
    expect(uf.totalUsd).toBe(6);
    expect(uf.medianUsd).toBe(2);
    const rnd = b1.arms[1]!;
    expect(rnd.repairRateMedian).toBeNull();
    expect(rnd.best128).toEqual({
      median: 0.6,
      min: 0.6,
      max: 0.6,
      feasible: 1,
      total: 1,
    });
    const b2 = blocks[1]!;
    expect(b2.arms).toHaveLength(1);
    expect(b2.arms[0]?.sessions).toBe(1);
    expect(b2.arms[0]?.best128).toEqual({
      median: 0.3,
      min: 0.3,
      max: 0.3,
      feasible: 1,
      total: 1,
    });
  });

  it("counts a missing score as worst and reports feasible seeds (#72 _score_median)", () => {
    const blocks = aiArmStats([
      aiRow({
        seed: 0,
        best_at: { "32": 0.4, "64": 0.6, "128": 0.4 },
        verified_best: 0.4,
      }),
      aiRow({
        seed: 1,
        best_at: { "32": 0.5, "64": 0.7, "128": 0.9 },
        verified_best: 0.9,
      }),
      aiRow({
        seed: 2,
        best_at: { "32": null, "64": null, "128": null },
        verified_best: null,
      }),
    ]);
    const uf = blocks[0]!.arms[0]!;
    expect(uf.best128).toEqual({
      median: 0.4,
      min: null,
      max: 0.9,
      feasible: 2,
      total: 3,
    });
    expect(uf.verifiedBest).toEqual({
      median: 0.4,
      min: null,
      max: 0.9,
      feasible: 2,
      total: 3,
    });
    expect(uf.best32).toEqual({
      median: 0.4,
      min: null,
      max: 0.5,
      feasible: 2,
      total: 3,
    });
  });

  it("shows none when the median lands on a missing score", () => {
    const blocks = aiArmStats([
      aiRow({ seed: 0, best_at: { "128": null }, verified_best: null }),
      aiRow({ seed: 1, best_at: { "128": null }, verified_best: null }),
      aiRow({ seed: 2, best_at: { "128": 0.5 }, verified_best: 0.5 }),
    ]);
    const uf = blocks[0]!.arms[0]!;
    expect(uf.best128).toEqual({
      median: null,
      min: null,
      max: 0.5,
      feasible: 1,
      total: 3,
    });
    expect(uf.verifiedBest).toEqual({
      median: null,
      min: null,
      max: 0.5,
      feasible: 1,
      total: 3,
    });
  });
});

describe("target and sims to target", () => {
  it("uses the target score from the speed rows (EVALUATION §5)", () => {
    expect(
      targetScore({
        ...emptySummary(),
        speed: [speedRow({ target_score: 0.72 })],
      }),
    ).toBe(0.72);
  });

  it("derives T = best - 0.1 * abs(best) from the highest feasible B1 best@128 (EVALUATION §5)", () => {
    const withBest = (best: number | null): NormalisedEvidenceSummary => ({
      ...emptySummary(),
      ai_contribution: [
        aiRow({ brief_id: "B1", best_at: { "128": best } }),
        aiRow({ brief_id: "B2", best_at: { "128": 2.0 } }),
      ],
    });
    expect(targetScore(withBest(0.5))).toBeCloseTo(0.45);
    expect(targetScore(withBest(-0.04))).toBeCloseTo(-0.044);
    expect(targetScore(withBest(0))).toBe(0);
    expect(targetScore(withBest(null))).toBeNull();
    expect(targetScore(emptySummary())).toBeNull();
  });

  it("uses the highest feasible score across B1 arms", () => {
    const summary: NormalisedEvidenceSummary = {
      ...emptySummary(),
      ai_contribution: [
        aiRow({ best_at: { "128": 0.5 } }),
        aiRow({ arm: "random", best_at: { "128": 0.8 } }),
        aiRow({ arm: "nsga", best_at: { "128": null } }),
      ],
    };
    expect(targetScore(summary)).toBeCloseTo(0.72);
  });

  it("returns null when speed rows carry no target (no feasible score)", () => {
    const summary: NormalisedEvidenceSummary = {
      ...emptySummary(),
      speed: [speedRow({ target_score: null, time_to_target_s: null })],
      ai_contribution: [aiRow({ best_at: { "128": null } })],
    };
    expect(targetScore(summary)).toBeNull();
  });

  it("formats hardware like #72's _hardware_label and never substitutes a host", () => {
    expect(hardwareLabel(null)).toBe("not recorded");
    expect(
      hardwareLabel({ cpu: "AMD Ryzen", cores: 24, os: "Linux-7.3.8" }),
    ).toBe("AMD Ryzen, 24 logical CPUs, Linux-7.3.8");
    expect(hardwareLabel({ cpu: null, cores: null, os: "Linux" })).toBe(
      "CPU unknown, CPU count unknown, Linux",
    );
  });

  it("uses only B1 rows, since T is defined on B1 (EVALUATION §5)", () => {
    const rows = [
      aiRow({
        brief_id: "B1",
        seed: 0,
        best_at: { "32": 0.2, "64": 0.3, "128": 0.3 },
      }),
      aiRow({
        brief_id: "B2",
        seed: 0,
        best_at: { "32": 0.9, "64": 0.9, "128": 0.9 },
        session_id: "s-b2",
      }),
      aiRow({
        brief_id: "B3",
        seed: 0,
        best_at: { "32": 0.9, "64": 0.9, "128": 0.9 },
        session_id: "s-b3",
      }),
    ];
    const [uf] = simsToTargetByArm(rows, 0.27);
    expect(uf).toEqual({
      arm: "ultrafast",
      sims: { value: 64, censored: false },
      reached: 1,
      total: 1,
    });
  });

  it("maps the target to the first 32/64/128 checkpoint (page's upper bound)", () => {
    const rows = [
      aiRow({ seed: 0, best_at: { "32": 0.5, "64": 0.8, "128": 0.9 } }),
      aiRow({ seed: 1, best_at: { "32": 0.7, "64": 0.8, "128": 0.9 } }),
      aiRow({ seed: 2, best_at: { "32": 0.5, "64": 0.6, "128": 0.7 } }),
    ];
    const [uf] = simsToTargetByArm(rows, 0.75);
    expect(uf?.sims).toEqual({ value: 64, censored: false });
    expect(uf?.reached).toBe(2);
    expect(uf?.total).toBe(3);
  });

  it("treats an unreached target as censored", () => {
    const rows = [
      aiRow({ seed: 0, best_at: { "32": 0.1, "64": 0.2, "128": 0.3 } }),
      aiRow({ seed: 1, best_at: { "32": 0.1, "64": 0.2, "128": 0.3 } }),
      aiRow({ seed: 2, best_at: { "32": 0.1, "64": 0.2, "128": 0.3 } }),
    ];
    const [uf] = simsToTargetByArm(rows, 0.75);
    expect(uf?.sims).toEqual({ value: null, censored: true });
    expect(uf?.reached).toBe(0);
  });

  it("returns no rows when the target is unknown or there are no B1 rows", () => {
    expect(simsToTargetByArm([aiRow({})], null)).toEqual([]);
    expect(simsToTargetByArm([aiRow({ brief_id: "B2" })], 0.5)).toEqual([]);
  });
});

describe("speedArmStats", () => {
  it("aggregates time to target per arm with censoring and medians of per-round metrics", () => {
    const rows = [
      speedRow({ seed: 0, time_to_target_s: 10, tok_s: 100 }),
      speedRow({ seed: 1, time_to_target_s: 20, tok_s: 200 }),
      speedRow({ seed: 2, time_to_target_s: 30, tok_s: 300 }),
      speedRow({ arm: "standard", seed: 0, time_to_target_s: 40, tok_s: 50 }),
      speedRow({ arm: "standard", seed: 1, time_to_target_s: null, tok_s: 60 }),
      speedRow({ arm: "standard", seed: 2, time_to_target_s: null, tok_s: 70 }),
    ];
    const stats = speedArmStats(rows);
    expect(stats.map((row) => row.arm)).toEqual(["ultrafast", "standard"]);
    const uf = stats[0]!;
    expect(uf.timeToTarget).toEqual({ value: 20, censored: false });
    expect(uf.reached).toBe(3);
    expect(uf.total).toBe(3);
    expect(uf.tokSMedian).toBe(200);
    expect(uf.model).toBe("m");
    expect(uf.hardware).toEqual(["AMD, 16 logical CPUs, Linux"]);
    const std = stats[1]!;
    expect(std.timeToTarget).toEqual({ value: null, censored: true });
    expect(std.reached).toBe(1);
    expect(std.total).toBe(3);
  });
});

describe("cost and user value", () => {
  it("aggregates LLM USD per arm", () => {
    const stats = llmCostByArm([
      aiRow({ arm: "ultrafast", usd: 1 }),
      aiRow({ arm: "ultrafast", usd: 3 }),
      aiRow({ arm: "random", usd: 0 }),
    ]);
    expect(stats).toEqual([
      { arm: "ultrafast", sessions: 2, totalUsd: 4, medianUsd: 2 },
      { arm: "random", sessions: 1, totalUsd: 0, medianUsd: 0 },
    ]);
  });

  it("counts distinct team participants for the C7 heading", () => {
    const rows = [
      { participant: "P1", role: "team" },
      { participant: "P1", role: "team" },
      { participant: "P2", role: "team" },
      { participant: "E1", role: "professional" },
    ];
    expect(userValueTeamCount(rows)).toBe(2);
    expect(userValueHeading(2)).toBe(
      "Team-run trial: 2 team members, not practising flood engineers; same simulator in both arms",
    );
  });

  it("separates professional rows from team rows (EVALUATION §8)", () => {
    const rows = [
      { participant: "P1", role: "team" },
      { participant: "P2", role: "team" },
      { participant: "E1", role: "professional" },
    ];
    const split = splitUserValueRows(rows);
    expect(split.team.map((row) => row.participant)).toEqual(["P1", "P2"]);
    expect(split.professional.map((row) => row.participant)).toEqual(["E1"]);
  });
});
