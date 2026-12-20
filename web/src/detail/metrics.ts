import type { Diagnostic, RunMetrics } from "../contracts";
import { formatGbpCompact, formatScore } from "../lib/format";

export interface MetricRow {
  key: keyof RunMetrics;
  label: string;
  value: string;
}

/** Integer with thin-space-free thousands grouping, e.g. 1,234. */
export function formatInteger(value: number): string {
  const rounded = Math.round(value);
  const sign = rounded < 0 ? "−" : "";
  const digits = Math.abs(rounded).toString();
  return sign + digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

function formatSigned(value: number, digits: number): string {
  const text = Math.abs(value).toFixed(digits);
  if (Number(text) === 0) {
    return text;
  }
  return `${value < 0 ? "−" : "+"}${text}`;
}

function formatPercent(value: number): string {
  if (value === 0) {
    return "0%";
  }
  if (Math.abs(value) < 0.001) {
    return `${value.toExponential(2)}%`;
  }
  return `${value.toFixed(3)}%`;
}

function formatBoolean(value: boolean): string {
  return value ? "Yes" : "No";
}

/**
 * Every `RunMetrics` field, formatted for the Detail metrics table (WEB §4.2).
 * Cost is shown as "£9.6M (screening ±50%)".
 */
export function metricRows(metrics: RunMetrics): MetricRow[] {
  return [
    {
      key: "score",
      label: "Score",
      value: formatScore(metrics.score),
    },
    {
      key: "feasible",
      label: "Feasible",
      value: formatBoolean(metrics.feasible),
    },
    {
      key: "properties_affected",
      label: "Properties affected",
      value: formatInteger(metrics.properties_affected),
    },
    {
      key: "properties_flooded",
      label: "Properties flooded",
      value: formatInteger(metrics.properties_flooded),
    },
    {
      key: "properties_protected",
      label: "Properties protected",
      value: formatInteger(metrics.properties_protected),
    },
    {
      key: "priority_protected",
      label: "Priority-area properties protected",
      value: formatInteger(metrics.priority_protected),
    },
    {
      key: "properties_newly_flooded",
      label: "Properties newly flooded",
      value: formatInteger(metrics.properties_newly_flooded),
    },
    {
      key: "newly_wet_area_m2",
      label: "Newly wet area",
      value: `${formatInteger(metrics.newly_wet_area_m2)} m²`,
    },
    {
      key: "deeper_area_m2",
      label: "Deeper area",
      value: `${formatInteger(metrics.deeper_area_m2)} m²`,
    },
    {
      key: "downstream_stage_change_m",
      label: "Downstream stage change",
      value: `${formatSigned(metrics.downstream_stage_change_m, 3)} m`,
    },
    {
      key: "cost_gbp",
      label: "Cost",
      value: `${formatGbpCompact(metrics.cost_gbp)} (screening ±50%)`,
    },
    {
      key: "damage_gbp",
      label: "Damage",
      value: formatGbpCompact(metrics.damage_gbp),
    },
    {
      key: "damage_avoided_gbp",
      label: "Damage avoided",
      value: formatGbpCompact(metrics.damage_avoided_gbp),
    },
    {
      key: "benefit_cost_ratio",
      label: "Benefit–cost ratio",
      value:
        metrics.benefit_cost_ratio === null
          ? "—"
          : Math.abs(metrics.benefit_cost_ratio) < 0.005
            ? "0.00"
            : metrics.benefit_cost_ratio.toFixed(2),
    },
    {
      key: "within_budget",
      label: "Within budget",
      value: formatBoolean(metrics.within_budget),
    },
    {
      key: "mass_error_pct",
      label: "Mass error",
      value: formatPercent(metrics.mass_error_pct),
    },
    {
      key: "csi",
      label: "CSI",
      value:
        metrics.csi === undefined || metrics.csi === null
          ? "—"
          : metrics.csi.toFixed(3),
    },
  ];
}

export interface FullWindowRow {
  key: keyof RunMetrics;
  label: string;
  screen: string;
  full: string;
}

/** Screen and verified full-window metrics side by side (WEB §4.2). */
export function fullWindowRows(
  screen: RunMetrics,
  full: RunMetrics,
): FullWindowRow[] {
  const fullByKey = new Map(metricRows(full).map((row) => [row.key, row.value]));
  return metricRows(screen).map((row) => ({
    key: row.key,
    label: row.label,
    screen: row.value,
    full: fullByKey.get(row.key) ?? "—",
  }));
}

const SEVERITY_RANK: Record<Diagnostic["severity"], number> = {
  critical: 3,
  warning: 2,
  info: 1,
};

/** Diagnostics with the highest severity first; ties keep log order. */
export function sortDiagnostics(
  diagnostics: readonly Diagnostic[] | undefined,
): Diagnostic[] {
  if (diagnostics === undefined) {
    return [];
  }
  return diagnostics
    .map((diagnostic, index) => ({ diagnostic, index }))
    .sort(
      (a, b) =>
        SEVERITY_RANK[b.diagnostic.severity] -
          SEVERITY_RANK[a.diagnostic.severity] || a.index - b.index,
    )
    .map((entry) => entry.diagnostic);
}
