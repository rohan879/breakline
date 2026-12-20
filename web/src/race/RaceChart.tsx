import {
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { armLabel } from "../app/landing";
import type { SessionInfo } from "../contracts";
import { formatScore } from "../lib/format";
import type { SessionView } from "../lib/reducer";
import {
  MAIN_KEY,
  chartPoints,
  comparisonKey,
  comparisonLine,
  dotKey,
  mergeChartData,
  type ChartRow,
} from "../session/chart";
import { speedupText, type RaceSummary } from "./model";

const A_COLOUR = "#a371f7";
const B_COLOUR = "#f0883e";

export interface RaceChartProps {
  viewA: SessionView;
  viewB: SessionView;
  infoA: SessionInfo | null;
  infoB: SessionInfo | null;
  summary: RaceSummary | null;
  /** Race length in seconds: the last event of either session. */
  maxT: number;
}

/**
 * Best feasible score over time of both sessions on one chart (WEB §4.5),
 * with the target score as a horizontal line and the time-to-target text.
 */
export function RaceChart({
  viewA,
  viewB,
  infoA,
  infoB,
  summary,
  maxT,
}: RaceChartProps) {
  const aPoints = chartPoints(viewA.best);
  const bLine = infoB !== null ? comparisonLine(infoB, viewB.best) : null;
  const comparisons = bLine !== null ? [bLine] : [];
  const aEnd = aPoints[aPoints.length - 1]?.t ?? null;
  const rows = mergeChartData(aPoints, aEnd, comparisons, "t");
  const target = summary?.target ?? null;

  const makeDot =
    (seriesKey: string, colour: string) =>
    (props: {
      cx?: number | null;
      cy?: number | null;
      payload?: ChartRow;
    }) => {
      const row = props.payload;
      if (
        row?.[dotKey(seriesKey)] !== true ||
        props.cx === null ||
        props.cx === undefined ||
        props.cy === null ||
        props.cy === undefined
      ) {
        return null;
      }
      return <circle cx={props.cx} cy={props.cy} r={2} fill={colour} />;
    };

  const aName = infoA !== null ? armLabel(infoA.arm.arm_id) : "a";
  const bName = infoB !== null ? armLabel(infoB.arm.arm_id) : "b";
  const bKey = bLine !== null ? comparisonKey(bLine.sessionId) : null;

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="h-64 w-full text-xs">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart
            data={rows}
            margin={{ top: 16, right: 16, bottom: 24, left: 0 }}
          >
            <XAxis
              dataKey="t"
              type="number"
              domain={[0, Math.max(maxT, 1)]}
              allowDecimals
              stroke="#8b949e"
              tick={{ fill: "#8b949e", fontSize: 10 }}
              tickFormatter={(value: number) =>
                String(Number(value.toFixed(1)))
              }
              label={{
                value: "Seconds since start",
                position: "insideBottom",
                offset: -12,
                fill: "#8b949e",
                fontSize: 10,
              }}
            />
            <YAxis
              stroke="#8b949e"
              tick={{ fill: "#8b949e", fontSize: 10 }}
              tickFormatter={(value: number) => value.toFixed(2)}
              width={48}
            />
            <Tooltip
              contentStyle={{
                background: "#161b22",
                border: "1px solid #30363d",
                fontSize: 11,
              }}
              labelFormatter={(value) => `${Number(value).toFixed(1)} s`}
              formatter={(value, name) => [Number(value).toFixed(2), String(name)]}
            />
            {target !== null && (
              <ReferenceLine
                y={target}
                ifOverflow="extendDomain"
                stroke="#8b949e"
                strokeDasharray="4 3"
                label={{
                  value: `target ${formatScore(target)}`,
                  fill: "#8b949e",
                  fontSize: 10,
                  position: "insideTopLeft",
                }}
              />
            )}
            {bLine !== null && bKey !== null && (
              <Line
                type="stepAfter"
                dataKey={bKey}
                name={bName}
                stroke={B_COLOUR}
                strokeWidth={2}
                connectNulls={false}
                dot={makeDot(bKey, B_COLOUR)}
                isAnimationActive={false}
              />
            )}
            <Line
              type="stepAfter"
              dataKey={MAIN_KEY}
              name={aName}
              stroke={A_COLOUR}
              strokeWidth={2}
              connectNulls={false}
              dot={makeDot(MAIN_KEY, A_COLOUR)}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
      {summary !== null && (
        <p data-testid="race-summary" className="text-sm text-text">
          {speedupText(summary.a, summary.b, summary.target)}
        </p>
      )}
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[10px] text-muted">
        <span className="flex items-center gap-1">
          <span
            className="inline-block h-0.5 w-4"
            style={{ backgroundColor: A_COLOUR }}
          />
          {aName}
        </span>
        <span className="flex items-center gap-1">
          <span
            className="inline-block h-0.5 w-4"
            style={{ backgroundColor: B_COLOUR }}
          />
          {bName}
          {bLine === null && " (no feasible run)"}
        </span>
      </div>
    </div>
  );
}
