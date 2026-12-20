import type { ReactNode } from "react";

import { Panel } from "../app/Panel";
import { ArmScoreChart, CostChart, SpeedChart } from "./charts";
import { HONEST_FRAMING, PHYSICS_TESTS } from "./content";
import {
  EMPTY,
  fmt,
  fmtBool,
  fmtGbp,
  fmtInt,
  fmtMin,
  fmtPct,
  fmtSeconds,
  fmtUsd,
} from "./format";
import {
  aiArmStats,
  claimStatus,
  COST_CALIBRATION_PATH,
  engineSourcePath,
  hardwareLabel,
  HYDRAULIC_CHECKS_PATH,
  llmCostByArm,
  LLM_MICRO_PATH,
  publicUrl,
  robustnessSourcePath,
  sessionEventsPath,
  sessionSourcePath,
  simsToTargetByArm,
  speedArmStats,
  speedSessionId,
  splitUserValueRows,
  SUMMARY_PATH,
  targetScore,
  userValueHeading,
  userValueSourcePath,
  userValueTeamCount,
  validationSourcePath,
  verificationSourcePath,
} from "./model";
import type { ScoreStat } from "./model";
import { MeasureTag, SourceLink } from "./SourceLink";
import type {
  HydraulicCheckRow,
  NormalisedEvidenceSummary,
  UserValueRow,
} from "./types";

// summary.json is written after the commit it stamps, so it is never in that
// commit; link it at main instead (as REPORT.md).
const SUMMARY_REF = "main";

interface SectionProps {
  summary: NormalisedEvidenceSummary;
  base: string;
}

function Pending() {
  return <p className="text-muted">pending</p>;
}

const TH = "px-2 py-1 text-left font-semibold whitespace-nowrap";
const TD = "px-2 py-1 whitespace-nowrap";

function SectionHeader({
  title,
  kind,
}: {
  title: string;
  kind?: "measured" | "estimated";
}) {
  return (
    <div className="flex items-center gap-2">
      <span>{title}</span>
      {kind && <MeasureTag kind={kind} />}
    </div>
  );
}

function SummaryLink({
  summary,
  children,
}: {
  summary: NormalisedEvidenceSummary;
  children: ReactNode;
}) {
  return (
    <SourceLink gitSha={summary.git_sha} at={SUMMARY_REF} path={SUMMARY_PATH}>
      {children}
    </SourceLink>
  );
}

function scoreText(stat: ScoreStat | null): string {
  if (stat === null) {
    return EMPTY;
  }
  const median = stat.median === null ? "none" : fmt(stat.median);
  const min = stat.min === null ? "none" : fmt(stat.min);
  const max = stat.max === null ? "none" : fmt(stat.max);
  return `${median} (${min}–${max})`;
}

function feasibleText(stat: ScoreStat | null): string {
  return stat === null ? EMPTY : `${stat.feasible}/${stat.total}`;
}

function checkValue(value: HydraulicCheckRow["value"]): string {
  if (value === null || value === undefined) {
    return EMPTY;
  }
  return String(value);
}

export function ClaimsSection({ summary }: SectionProps) {
  const robustnessPresent = summary.robustness.length > 0;
  return (
    <Panel label="Claims">
      <SectionHeader title="Claims and their tests" />
      {summary.claims.length === 0 ? (
        <Pending />
      ) : (
        <table className="mt-2 w-full text-text">
          <thead>
            <tr className="text-muted">
              <th className={TH}>Claim</th>
              <th className={TH}>Statement</th>
              <th className={TH}>Holds</th>
              <th className={TH}>Numbers</th>
            </tr>
          </thead>
          <tbody>
            {summary.claims.map((claim) => (
              <tr key={claim.id} className="border-t border-rule align-top">
                <td className={TD}>{claim.id}</td>
                <td className={`${TD} whitespace-normal`}>{claim.text}</td>
                <td className={TD}>
                  {claimStatus(claim, robustnessPresent)}
                </td>
                <td className={`${TD} whitespace-normal`}>
                  <SummaryLink summary={summary}>
                    {claim.numbers}
                  </SummaryLink>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}

export function ValidationSection({ summary, base }: SectionProps) {
  const images = [
    ...new Set(
      summary.validation
        .map((row) => row.image)
        .filter((image): image is string => image !== null && image !== ""),
    ),
  ];
  return (
    <Panel label="Validation">
      <SectionHeader title="Recorded flood replay" kind={summary.validation.length ? "measured" : undefined} />
      {summary.validation.length === 0 ? (
        <Pending />
      ) : (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-text">
            <thead>
              <tr className="text-muted">
                <th className={TH}>Site</th>
                <th className={TH}>Event</th>
                <th className={TH}>Window</th>
                <th className={TH}>CSI</th>
                <th className={TH}>Hit rate</th>
                <th className={TH}>FAR</th>
                <th className={TH}>Bias</th>
                <th className={TH}>Gauge peak error (m)</th>
                <th className={TH}>Mass error (%)</th>
                <th className={TH}>Plane CSI</th>
                <th className={TH}>Source</th>
              </tr>
            </thead>
            <tbody>
              {summary.validation.map((row, index) => {
                const source = validationSourcePath(row);
                return (
                  <tr
                    key={`${row.site_id}-${row.event_id}-${row.window}-${index}`}
                    className="border-t border-rule"
                  >
                    <td className={TD}>{row.site_id}</td>
                    <td className={TD}>{row.event_id}</td>
                    <td className={TD}>{row.window}</td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmt(row.csi)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmt(row.hit_rate)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmt(row.far)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmt(row.bias)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmt(row.gauge_peak_error_m)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmt(row.mass_error_pct, 4)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmt(row.plane_csi)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {source}
                      </SourceLink>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="mt-3 text-xs text-muted">
        <strong className="text-text">Honest framing:</strong> {HONEST_FRAMING}
      </p>
      <div className="mt-4">
        <SectionHeader title="Physics test definitions" />
        <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-text">
          {PHYSICS_TESTS.map((test) => (
            <li key={test.name}>
              <SourceLink
                gitSha={summary.git_sha}
                at={SUMMARY_REF}
                path={`${test.file}#L${test.line}`}
              >
                {test.name}
              </SourceLink>
            </li>
          ))}
        </ul>
      </div>
      {images.length > 0 && (
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          {images.map((image) => (
            <figure key={image} className="rounded border border-rule p-2">
              <a
                href={publicUrl(base, image)}
                target="_blank"
                rel="noreferrer"
              >
                <img
                  src={publicUrl(base, image)}
                  alt={`Recorded flood overlay ${image}`}
                  className="w-full rounded"
                />
              </a>
              <figcaption className="mt-1 text-xs text-muted">
                {image}
              </figcaption>
            </figure>
          ))}
        </div>
      )}
      <div className="mt-6">
        <SectionHeader title="Hydraulic checks" kind={summary.hydraulic_checks.length ? "measured" : undefined} />
        {summary.hydraulic_checks.length === 0 ? (
          <Pending />
        ) : (
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-text">
              <thead>
                <tr className="text-muted">
                  <th className={TH}>Check</th>
                  <th className={TH}>Event</th>
                  <th className={TH}>Value</th>
                  <th className={TH}>Reference</th>
                  <th className={TH}>Note</th>
                </tr>
              </thead>
              <tbody>
                {summary.hydraulic_checks.map((row, index) => (
                  <tr
                    key={`${row.check ?? "check"}-${index}`}
                    className="border-t border-rule align-top"
                  >
                    <td className={TD}>{row.check ?? EMPTY}</td>
                    <td className={TD}>{row.event_id ?? EMPTY}</td>
                    <td className={TD}>
                      <SourceLink
                        gitSha={summary.git_sha}
                        path={HYDRAULIC_CHECKS_PATH}
                      >
                        {checkValue(row.value)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink
                        gitSha={summary.git_sha}
                        path={HYDRAULIC_CHECKS_PATH}
                      >
                        {checkValue(row.reference)}
                      </SourceLink>
                    </td>
                    <td className={`${TD} whitespace-normal`}>
                      {row.note ?? EMPTY}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Panel>
  );
}

export function EngineSection({ summary }: SectionProps) {
  return (
    <Panel label="Engine speed">
      <SectionHeader title="Batch simulation timing" kind={summary.engine.length ? "measured" : undefined} />
      {summary.engine.length === 0 ? (
        <Pending />
      ) : (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-text">
            <thead>
              <tr className="text-muted">
                <th className={TH}>Site</th>
                <th className={TH}>Host</th>
                <th className={TH}>CPU</th>
                <th className={TH}>Cores</th>
                <th className={TH}>Schemes</th>
                <th className={TH}>Window</th>
                <th className={TH}>Median (s)</th>
                <th className={TH}>p95 (s)</th>
                <th className={TH}>Source</th>
              </tr>
            </thead>
            <tbody>
              {summary.engine.map((row, index) => {
                const source = engineSourcePath(row);
                return (
                  <tr
                    key={`${row.site_id}-${row.host}-${index}`}
                    className="border-t border-rule"
                  >
                    <td className={TD}>{row.site_id}</td>
                    <td className={TD}>{row.host}</td>
                    <td className={TD}>{row.cpu ?? EMPTY}</td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmtInt(row.cores)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmtInt(row.n)}
                      </SourceLink>
                    </td>
                    <td className={TD}>{row.window ?? EMPTY}</td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmt(row.median_s, 3)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmt(row.p95_s, 3)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {source}
                      </SourceLink>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <div className="mt-6">
        <SectionHeader title="LLM microbenchmark" kind={summary.llm_micro.length ? "measured" : undefined} />
        {summary.llm_micro.length === 0 ? (
          <Pending />
        ) : (
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-text">
              <thead>
                <tr className="text-muted">
                  <th className={TH}>Model</th>
                  <th className={TH}>n</th>
                  <th className={TH}>TTFT (s)</th>
                  <th className={TH}>Tokens/s</th>
                  <th className={TH}>Latency (s)</th>
                </tr>
              </thead>
              <tbody>
                {summary.llm_micro.map((row, index) => (
                  <tr
                    key={`${row.model}-${index}`}
                    className="border-t border-rule"
                  >
                    <td className={TD}>{row.model}</td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={LLM_MICRO_PATH}>
                        {fmtInt(row.n)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={LLM_MICRO_PATH}>
                        {fmt(row.ttft_s_median)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={LLM_MICRO_PATH}>
                        {fmt(row.tok_s_median)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={LLM_MICRO_PATH}>
                        {fmt(row.latency_s_median)}
                      </SourceLink>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Panel>
  );
}

export function AiContributionSection({ summary }: SectionProps) {
  const briefs = aiArmStats(summary.ai_contribution);
  const target = targetScore(summary);
  const sims = simsToTargetByArm(summary.ai_contribution, target);
  return (
    <Panel label="AI contribution">
      <SectionHeader
        title="Median best feasible score per arm and brief, with min–max bars"
        kind="measured"
      />
      {summary.ai_contribution.length === 0 ? (
        <Pending />
      ) : (
        <>
          {briefs.map((block) => (
            <div key={block.brief_id} className="mt-4">
              <h3 className="text-sm font-semibold text-text">
                Brief {block.brief_id}
              </h3>
              <div className="mt-2">
                <ArmScoreChart stats={block.arms} />
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-text">
                  <thead>
                    <tr className="text-muted">
                      <th className={TH}>Arm</th>
                      <th className={TH}>Sessions</th>
                      <th className={TH}>Simulations used</th>
                      <th className={TH}>
                        Screening best@128 median (min–max)
                      </th>
                      <th className={TH}>Feasible seeds</th>
                      <th className={TH}>verified_best median (min–max)</th>
                      <th className={TH}>Feasible seeds</th>
                      <th className={TH}>Valid rate</th>
                      <th className={TH}>Repair rate</th>
                      <th className={TH}>Total USD</th>
                    </tr>
                  </thead>
                  <tbody>
                    {block.arms.map((row) => (
                      <tr key={row.arm} className="border-t border-rule">
                        <td className={TD}>{row.arm}</td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {row.sessions}
                          </SummaryLink>
                        </td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {row.simulations.length === 0
                              ? EMPTY
                              : row.simulations.join(", ")}
                          </SummaryLink>
                        </td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {scoreText(row.best128)}
                          </SummaryLink>
                        </td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {feasibleText(row.best128)}
                          </SummaryLink>
                        </td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {scoreText(row.verifiedBest)}
                          </SummaryLink>
                        </td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {feasibleText(row.verifiedBest)}
                          </SummaryLink>
                        </td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {fmt(row.validRateMedian)}
                          </SummaryLink>
                        </td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {row.repairRateMedian === null
                              ? EMPTY
                              : fmt(row.repairRateMedian)}
                          </SummaryLink>
                        </td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {fmtUsd(row.totalUsd)}
                          </SummaryLink>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
          <div className="mt-4">
            <SectionHeader
              title={
                target === null
                  ? "Simulations to reach the target score (B1, checkpoint bound ≤ 32 / 64 / 128)"
                  : `Simulations to reach the target score ${fmt(target)} (B1, checkpoint bound ≤ 32 / 64 / 128)`
              }
              kind="measured"
            />
            {sims.length === 0 ? (
              <Pending />
            ) : (
              <div className="mt-2 overflow-x-auto">
                <table className="w-full text-text">
                  <thead>
                    <tr className="text-muted">
                      <th className={TH}>Arm</th>
                      <th className={TH}>Median sims to target (checkpoint)</th>
                      <th className={TH}>Seeds reaching target</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sims.map((row) => (
                      <tr key={row.arm} className="border-t border-rule">
                        <td className={TD}>{row.arm}</td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {row.sims.censored || row.sims.value === null
                              ? "not reached"
                              : `≤ ${fmtInt(row.sims.value)}`}
                          </SummaryLink>
                        </td>
                        <td className={TD}>
                          <SummaryLink summary={summary}>
                            {row.reached}/{row.total}
                          </SummaryLink>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
          <div className="mt-4">
            <SectionHeader
              title="Per-session results (screening and verified side by side)"
              kind="measured"
            />
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-text">
                <thead>
                  <tr className="text-muted">
                    <th className={TH}>Brief</th>
                    <th className={TH}>Arm</th>
                    <th className={TH}>Seed</th>
                    <th className={TH}>Simulations</th>
                    <th className={TH}>best@32</th>
                    <th className={TH}>best@64</th>
                    <th className={TH}>best@128</th>
                    <th className={TH}>verified_best</th>
                    <th className={TH}>Valid rate</th>
                    <th className={TH}>Repair rate</th>
                    <th className={TH}>USD</th>
                    <th className={TH}>Session</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.ai_contribution.map((row) => {
                    const eventsPath = sessionEventsPath(row.session_id);
                    const sessionPath = sessionSourcePath(row.session_id);
                    return (
                      <tr
                        key={`${row.brief_id}-${row.arm}-${row.seed}`}
                        className="border-t border-rule"
                      >
                        <td className={TD}>{row.brief_id}</td>
                        <td className={TD}>{row.arm}</td>
                        <td className={TD}>{row.seed}</td>
                        <td className={TD}>
                          <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                            {fmtInt(row.simulations)}
                          </SourceLink>
                        </td>
                        <td className={TD}>
                          <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                            {fmt(row.best_at["32"] ?? null)}
                          </SourceLink>
                        </td>
                        <td className={TD}>
                          <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                            {fmt(row.best_at["64"] ?? null)}
                          </SourceLink>
                        </td>
                        <td className={TD}>
                          <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                            {fmt(row.best_at["128"] ?? null)}
                          </SourceLink>
                        </td>
                        <td className={TD}>
                          <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                            {fmt(row.verified_best)}
                          </SourceLink>
                        </td>
                        <td className={TD}>
                          <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                            {fmt(row.valid_rate)}
                          </SourceLink>
                        </td>
                        <td className={TD}>
                          <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                            {row.repair_rate === null
                              ? EMPTY
                              : fmt(row.repair_rate)}
                          </SourceLink>
                        </td>
                        <td className={TD}>
                          <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                            {fmtUsd(row.usd)}
                          </SourceLink>
                        </td>
                        <td className={TD}>
                          <SourceLink gitSha={summary.git_sha} path={sessionPath}>
                            {row.session_id}
                          </SourceLink>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </Panel>
  );
}

export function SpeedSection({ summary }: SectionProps) {
  const stats = speedArmStats(summary.speed);
  const target = targetScore(summary);
  return (
    <Panel label="Speed race">
      <SectionHeader
        title={
          target === null
            ? "Time to target score per arm"
            : `Time to target score (${fmt(target)}) per arm`
        }
        kind="measured"
      />
      {summary.speed.length === 0 ? (
        <Pending />
      ) : (
        <>
          <div className="mt-2">
            <SpeedChart stats={stats} target={target} />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-text">
              <thead>
                <tr className="text-muted">
                  <th className={TH}>Arm</th>
                  <th className={TH}>Model</th>
                  <th className={TH}>Hardware</th>
                  <th className={TH}>Median time to target</th>
                  <th className={TH}>Reached</th>
                  <th className={TH}>LLM s per round</th>
                  <th className={TH}>Tokens/s</th>
                  <th className={TH}>TTFT (s)</th>
                </tr>
              </thead>
              <tbody>
                {stats.map((row) => (
                  <tr key={row.arm} className="border-t border-rule">
                    <td className={TD}>{row.arm}</td>
                    <td className={TD}>{row.model ?? EMPTY}</td>
                    <td className={TD}>
                      <SummaryLink summary={summary}>
                        {row.hardware.join("; ")}
                      </SummaryLink>
                    </td>
                    <td className={TD}>
                      {target === null ? (
                        "pending"
                      ) : (
                        <SummaryLink summary={summary}>
                          {row.timeToTarget.censored ||
                          row.timeToTarget.value === null
                            ? "not reached"
                            : fmtSeconds(row.timeToTarget.value)}
                        </SummaryLink>
                      )}
                    </td>
                    <td className={TD}>
                      {target === null ? (
                        "pending"
                      ) : (
                        <SummaryLink summary={summary}>
                          {row.reached}/{row.total}
                        </SummaryLink>
                      )}
                    </td>
                    <td className={TD}>
                      <SummaryLink summary={summary}>
                        {fmt(row.llmSMedian)}
                      </SummaryLink>
                    </td>
                    <td className={TD}>
                      <SummaryLink summary={summary}>
                        {fmt(row.tokSMedian)}
                      </SummaryLink>
                    </td>
                    <td className={TD}>
                      <SummaryLink summary={summary}>
                        {fmt(row.ttftSMedian)}
                      </SummaryLink>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-text">
              <thead>
                <tr className="text-muted">
                  <th className={TH}>Brief</th>
                  <th className={TH}>Arm</th>
                  <th className={TH}>Seed</th>
                  <th className={TH}>Model</th>
                  <th className={TH}>Hardware</th>
                  <th className={TH}>Time to target</th>
                  <th className={TH}>Session</th>
                </tr>
              </thead>
              <tbody>
                {summary.speed.map((row) => {
                  const sessionId = speedSessionId(
                    row,
                    summary.ai_contribution,
                  );
                  return (
                    <tr
                      key={`${row.brief_id}-${row.arm}-${row.seed}`}
                      className="border-t border-rule"
                    >
                      <td className={TD}>{row.brief_id}</td>
                      <td className={TD}>{row.arm}</td>
                      <td className={TD}>{row.seed}</td>
                      <td className={TD}>{row.model ?? EMPTY}</td>
                      <td className={TD}>
                        {sessionId === null ? (
                          <SummaryLink summary={summary}>
                            {hardwareLabel(row.hardware)}
                          </SummaryLink>
                        ) : (
                          <SourceLink
                            gitSha={summary.git_sha}
                            path={sessionSourcePath(sessionId)}
                          >
                            {hardwareLabel(row.hardware)}
                          </SourceLink>
                        )}
                      </td>
                      <td className={TD}>
                        {target === null ? (
                          "pending"
                        ) : sessionId === null ? (
                          <SummaryLink summary={summary}>
                            {fmtSeconds(row.time_to_target_s)}
                          </SummaryLink>
                        ) : (
                          <SourceLink
                            gitSha={summary.git_sha}
                            path={sessionEventsPath(sessionId)}
                          >
                            {fmtSeconds(row.time_to_target_s)}
                          </SourceLink>
                        )}
                      </td>
                      <td className={TD}>
                        {sessionId === null ? (
                          <SummaryLink summary={summary}>summary.json</SummaryLink>
                        ) : (
                          <SourceLink
                            gitSha={summary.git_sha}
                            path={sessionSourcePath(sessionId)}
                          >
                            {sessionId}
                          </SourceLink>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Panel>
  );
}

export function RobustnessSection({ summary }: SectionProps) {
  return (
    <Panel label="Robustness and verification">
      <SectionHeader title="Robustness under perturbation" kind={summary.robustness.length ? "measured" : undefined} />
      {summary.robustness.length === 0 ? (
        <Pending />
      ) : (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-text">
            <thead>
              <tr className="text-muted">
                <th className={TH}>Session</th>
                <th className={TH}>Top stays first</th>
                <th className={TH}>Median Kendall tau</th>
                <th className={TH}>Schemes (protected min–max, median)</th>
                <th className={TH}>Source</th>
              </tr>
            </thead>
            <tbody>
              {summary.robustness.map((row) => {
                const source = robustnessSourcePath(row.session_id);
                return (
                  <tr key={row.session_id} className="border-t border-rule">
                    <td className={TD}>{row.session_id}</td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmtPct(row.top_stays_first_share)}
                      </SourceLink>
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {fmt(row.kendall_tau_median)}
                      </SourceLink>
                    </td>
                    <td className={`${TD} whitespace-normal`}>
                      {row.schemes.length === 0
                        ? EMPTY
                        : row.schemes.map((scheme, index) => (
                            <span key={scheme.run_id}>
                              {index > 0 ? ", " : ""}
                              <SourceLink
                                gitSha={summary.git_sha}
                                path={source}
                              >
                                {`${scheme.run_id}: ${fmt(scheme.protected_min)}–${fmt(scheme.protected_max)} (median ${fmt(scheme.protected_median)})`}
                              </SourceLink>
                            </span>
                          ))}
                    </td>
                    <td className={TD}>
                      <SourceLink gitSha={summary.git_sha} path={source}>
                        {source}
                      </SourceLink>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <div className="mt-6">
        <SectionHeader title="Verification (C5)" kind={summary.verification.length ? "measured" : undefined} />
        {summary.verification.length === 0 ? (
          <Pending />
        ) : (
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-text">
              <thead>
                <tr className="text-muted">
                  <th className={TH}>Session</th>
                  <th className={TH}>Runs</th>
                  <th className={TH}>Mismatches</th>
                  <th className={TH}>OK</th>
                </tr>
              </thead>
              <tbody>
                {summary.verification.map((row) => {
                  const source = verificationSourcePath(row.session_id);
                  return (
                    <tr key={row.session_id} className="border-t border-rule">
                      <td className={TD}>{row.session_id}</td>
                      <td className={TD}>
                        <SourceLink gitSha={summary.git_sha} path={source}>
                          {fmtInt(row.runs)}
                        </SourceLink>
                      </td>
                      <td className={TD}>
                        <SourceLink gitSha={summary.git_sha} path={source}>
                          {fmtInt(row.mismatches)}
                        </SourceLink>
                      </td>
                      <td className={TD}>
                        <SourceLink gitSha={summary.git_sha} path={source}>
                          {fmtBool(row.ok)}
                        </SourceLink>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Panel>
  );
}

export function CostSection({ summary }: SectionProps) {
  const stats = llmCostByArm(summary.ai_contribution);
  const calibration = summary.cost_calibration;
  return (
    <Panel label="Cost">
      <SectionHeader title="Scheme cost model calibration" kind={calibration ? "estimated" : undefined} />
      {calibration === null ? (
        <Pending />
      ) : (
        <div className="mt-2 flex flex-wrap gap-4 text-text">
          <span>
            Computed{" "}
            <SourceLink
              gitSha={summary.git_sha}
              path={COST_CALIBRATION_PATH}
            >
              {fmtGbp(calibration.computed_gbp ?? null)}
            </SourceLink>
          </span>
          <span>
            Reference{" "}
            <SourceLink
              gitSha={summary.git_sha}
              path={COST_CALIBRATION_PATH}
            >
              {fmtGbp(calibration.reference_gbp ?? null)}
            </SourceLink>
          </span>
          <span>
            Factor{" "}
            <SourceLink
              gitSha={summary.git_sha}
              path={COST_CALIBRATION_PATH}
            >
              {fmt(calibration.factor ?? null, 1)}
            </SourceLink>
          </span>
          <span>
            Within band{" "}
            <SourceLink
              gitSha={summary.git_sha}
              path={COST_CALIBRATION_PATH}
            >
              {fmtBool(calibration.within ?? null)}
            </SourceLink>
          </span>
        </div>
      )}
      <div className="mt-6">
        <SectionHeader title="LLM USD per arm" kind={summary.ai_contribution.length ? "measured" : undefined} />
        {summary.ai_contribution.length === 0 ? (
          <Pending />
        ) : (
          <>
            <div className="mt-2">
              <CostChart stats={stats} />
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-text">
                <thead>
                  <tr className="text-muted">
                    <th className={TH}>Arm</th>
                    <th className={TH}>Sessions</th>
                    <th className={TH}>Total USD</th>
                    <th className={TH}>Median USD</th>
                  </tr>
                </thead>
                <tbody>
                  {stats.map((row) => (
                    <tr key={row.arm} className="border-t border-rule">
                      <td className={TD}>{row.arm}</td>
                      <td className={TD}>
                        <SummaryLink summary={summary}>
                          {row.sessions}
                        </SummaryLink>
                      </td>
                      <td className={TD}>
                        <SummaryLink summary={summary}>
                          {fmtUsd(row.totalUsd)}
                        </SummaryLink>
                      </td>
                      <td className={TD}>
                        <SummaryLink summary={summary}>
                          {fmtUsd(row.medianUsd)}
                        </SummaryLink>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </Panel>
  );
}

function UserValueTable({
  summary,
  rows,
}: {
  summary: NormalisedEvidenceSummary;
  rows: UserValueRow[];
}) {
  return (
    <div className="mt-2 overflow-x-auto">
      <table className="w-full text-text">
        <thead>
          <tr className="text-muted">
            <th className={TH}>Participant</th>
            <th className={TH}>Role</th>
            <th className={TH}>Brief</th>
            <th className={TH}>Arm</th>
            <th className={TH}>Session</th>
            <th className={TH}>Active min</th>
            <th className={TH}>Elapsed min</th>
            <th className={TH}>Configs evaluated</th>
            <th className={TH}>First feasible min</th>
            <th className={TH}>Best screen</th>
            <th className={TH}>verified_best</th>
            <th className={TH}>Interventions</th>
            <th className={TH}>Match manual min</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => {
            const recordPath = userValueSourcePath(row.participant);
            const eventsPath = sessionEventsPath(row.session_id);
            const sessionPath = sessionSourcePath(row.session_id);
            const isManual = row.arm === "manual";
            const timingPath = isManual ? eventsPath : recordPath;
            return (
              <tr
                key={`${row.participant}-${row.arm}-${index}`}
                className="border-t border-rule"
              >
                <td className={TD}>
                  <SourceLink gitSha={summary.git_sha} path={recordPath}>
                    {row.participant}
                  </SourceLink>
                </td>
                <td className={TD}>{row.role}</td>
                <td className={TD}>{row.brief_id}</td>
                <td className={TD}>{row.arm}</td>
                <td className={TD}>
                  <SourceLink gitSha={summary.git_sha} path={sessionPath}>
                    {row.session_id}
                  </SourceLink>
                </td>
                <td className={TD}>
                  <SourceLink gitSha={summary.git_sha} path={timingPath}>
                    {fmtMin(row.active_min)}
                  </SourceLink>
                </td>
                <td className={TD}>
                  <SourceLink gitSha={summary.git_sha} path={timingPath}>
                    {fmtMin(row.elapsed_min)}
                  </SourceLink>
                </td>
                <td className={TD}>
                  <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                    {fmtInt(row.configs_evaluated)}
                  </SourceLink>
                </td>
                <td className={TD}>
                  <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                    {fmtMin(row.first_feasible_min)}
                  </SourceLink>
                </td>
                <td className={TD}>
                  <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                    {fmt(row.best_screen)}
                  </SourceLink>
                </td>
                <td className={TD}>
                  <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                    {fmt(row.verified_best)}
                  </SourceLink>
                </td>
                <td className={TD}>
                  <SourceLink gitSha={summary.git_sha} path={timingPath}>
                    {fmtInt(row.interventions)}
                  </SourceLink>
                </td>
                <td className={TD}>
                  {isManual ? (
                    EMPTY
                  ) : (
                    <SourceLink gitSha={summary.git_sha} path={eventsPath}>
                      {fmtMin(row.match_manual_min)}
                    </SourceLink>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function UserValueSection({ summary }: SectionProps) {
  if (summary.user_value.length === 0) {
    const c7 = summary.claims.find((claim) => claim.id === "C7");
    return (
      <Panel label="User value (C7)">
        {c7 && claimStatus(c7, false) === "not measured" ? (
          <p className="text-muted">
            Not measured. The team cancelled the trial with 0 participants.
            No time or quality comparison was made.
          </p>
        ) : (
          <Pending />
        )}
      </Panel>
    );
  }
  const { team, professional } = splitUserValueRows(summary.user_value);
  const teamCount = userValueTeamCount(summary.user_value);
  return (
    <Panel label="User value (C7)">
      {team.length > 0 && (
        <>
          <SectionHeader title={userValueHeading(teamCount)} kind="measured" />
          <UserValueTable summary={summary} rows={team} />
        </>
      )}
      {professional.length > 0 && (
        <div className={team.length > 0 ? "mt-6" : ""}>
          <SectionHeader
            title="Professional volunteer: practising flood engineer; reported separately, not pooled with team rows"
            kind="measured"
          />
          <UserValueTable summary={summary} rows={professional} />
        </div>
      )}
    </Panel>
  );
}
