import {
  Bar,
  BarChart,
  CartesianGrid,
  ErrorBar,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { fmt, fmtSeconds, fmtUsd } from "./format";
import type {
  ArmScoreStats,
  CostArmStats,
  ScoreStat,
  SpeedArmStats,
} from "./model";

const AXIS = { fill: "var(--color-muted)", fontSize: 12 };
const GRID = "var(--color-rule)";

interface ScoreDatum {
  arm: string;
  screening: number | null;
  screeningErr: [number, number] | null;
  verified: number | null;
  verifiedErr: [number, number] | null;
}

function errorBar(stat: ScoreStat | null): [number, number] | null {
  if (stat === null || stat.median === null || stat.min === null || stat.max === null) {
    return null;
  }
  return [stat.median - stat.min, stat.max - stat.median];
}

export function ArmScoreChart({ stats }: { stats: ArmScoreStats[] }) {
  const data: ScoreDatum[] = stats.map((row) => ({
    arm: row.arm,
    screening: row.best128?.median ?? null,
    screeningErr: errorBar(row.best128),
    verified: row.verifiedBest?.median ?? null,
    verifiedErr: errorBar(row.verifiedBest),
  }));
  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
          <CartesianGrid stroke={GRID} strokeDasharray="3 3" />
          <XAxis dataKey="arm" tick={AXIS} />
          <YAxis tick={AXIS} domain={["auto", "auto"]} />
          <Tooltip
            contentStyle={{ background: "var(--color-raised)", border: "1px solid var(--color-control)" }}
            labelStyle={{ color: "var(--color-text)" }}
            formatter={(value, name) => [
              typeof value === "number" ? fmt(value) : "none",
              name === "screening"
                ? "screening best@128 (median)"
                : "verified_best (median)",
            ]}
          />
          <Legend
            wrapperStyle={{ fontSize: 12, color: "var(--color-muted)" }}
            formatter={(value) =>
              value === "screening"
                ? "screening best@128 (median, min–max)"
                : "verified_best (median, min–max)"
            }
          />
          <Bar dataKey="screening" fill="#a371f7" isAnimationActive={false}>
            <ErrorBar dataKey="screeningErr" width={4} stroke="var(--color-text)" />
          </Bar>
          <Bar dataKey="verified" fill="#3fb950" isAnimationActive={false}>
            <ErrorBar dataKey="verifiedErr" width={4} stroke="var(--color-text)" />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

interface SpeedDatum {
  arm: string;
  seconds: number | null;
  reached: string;
}

export function SpeedChart({
  stats,
  target,
}: {
  stats: SpeedArmStats[];
  target: number | null;
}) {
  if (target === null) {
    return <p className="text-muted">pending (no feasible B1 score, target unset)</p>;
  }
  const data: SpeedDatum[] = stats.map((row) => ({
    arm: row.arm,
    seconds: row.timeToTarget.value,
    reached: `${row.reached}/${row.total} reached`,
  }));
  const censored = stats
    .filter((row) => row.timeToTarget.censored)
    .map((row) => row.arm);
  return (
    <div>
      <div className="h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={data}
            margin={{ top: 8, right: 16, bottom: 8, left: 0 }}
          >
            <CartesianGrid stroke={GRID} strokeDasharray="3 3" />
            <XAxis dataKey="arm" tick={AXIS} />
            <YAxis tick={AXIS} unit=" s" />
            <Tooltip
              contentStyle={{
                background: "var(--color-raised)",
                border: "1px solid var(--color-control)",
              }}
              labelStyle={{ color: "var(--color-text)" }}
              formatter={(value, name) => [
                typeof value === "number" ? fmtSeconds(value) : "not reached",
                name === "seconds"
                  ? "median time to target"
                  : String(name),
              ]}
            />
            <Bar
              dataKey="seconds"
              fill="#a371f7"
              isAnimationActive={false}
              label={{ fill: "var(--color-muted)", fontSize: 12, position: "top" }}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
      {censored.length > 0 && (
        <p className="mt-1 text-xs text-muted">
          Not reached (median censored, counted as +∞): {censored.join(", ")}
        </p>
      )}
    </div>
  );
}

interface CostDatum {
  arm: string;
  medianUsd: number | null;
  totalUsd: number;
}

export function CostChart({ stats }: { stats: CostArmStats[] }) {
  const data: CostDatum[] = stats.map((row) => ({
    arm: row.arm,
    medianUsd: row.medianUsd,
    totalUsd: row.totalUsd,
  }));
  return (
    <div className="h-56 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
          <CartesianGrid stroke={GRID} strokeDasharray="3 3" />
          <XAxis dataKey="arm" tick={AXIS} />
          <YAxis tick={AXIS} />
          <Tooltip
            contentStyle={{ background: "var(--color-raised)", border: "1px solid var(--color-control)" }}
            labelStyle={{ color: "var(--color-text)" }}
            labelFormatter={(label) => `arm ${String(label)}`}
            formatter={(value) => [
              typeof value === "number" ? fmtUsd(value) : "—",
              "median LLM USD per session",
            ]}
          />
          <Bar dataKey="medianUsd" fill="#f0883e" isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
