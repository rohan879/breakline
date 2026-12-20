import { useEffect, useState } from "react";
import {
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { DataSource } from "../datasource";
import type { SessionView } from "../lib/reducer";
import {
  MAIN_KEY,
  chartHasData,
  chartPoints,
  chartXLabel,
  comparisonKey,
  dotKey,
  mainSeriesEnd,
  mergeChartData,
  roundMarkers,
  type ChartRow,
  type ChartX,
  type ComparisonLine,
} from "./chart";
import { loadComparisonLines } from "./comparisons";

const COMPARISON_COLOURS = [
  "#f0883e",
  "#3fb950",
  "#58a6ff",
  "#ff7b72",
  "#d2a8ff",
];

export interface ProgressChartProps {
  view: SessionView;
  source: DataSource;
}

/**
 * Best feasible score over time as a step line, with a vertical marker at
 * each completed round (WEB §4.3). Toggle between seconds and simulations.
 * Other sessions in `index.json` with the same site, event, budget and
 * priority areas are drawn as dashed best-so-far lines labelled by arm.
 */
export function ProgressChart({ view, source }: ProgressChartProps) {
  const [x, setX] = useState<ChartX>("t");
  const markers = roundMarkers(view);
  const mainPoints = chartPoints(view.best);
  const mainEnd = mainSeriesEnd(view.best, markers, x);
  const info = view.info;

  const [comparisons, setComparisons] = useState<ComparisonLine[]>([]);

  useEffect(() => {
    if (info === undefined) {
      return;
    }
    const controller = new AbortController();
    let cancelled = false;
    const load = async () => {
      try {
        const index = await source.index();
        const lines = await loadComparisonLines(source, index, info, {
          signal: controller.signal,
        });
        if (!cancelled) {
          setComparisons(lines);
        }
      } catch {
        // Comparison lines are optional (WEB §4.3).
      }
    };
    void load();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [source, info]);

  const rows = mergeChartData(mainPoints, mainEnd, comparisons, x);
  const hasData = chartHasData(mainPoints, comparisons);

  // Dots only on a series' own best points, never on carried rows.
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

  // Dashed lines are labelled by arm; when several sessions share an arm the
  // short session-id suffix tells them apart.
  const armCounts = new Map<string, number>();
  for (const line of comparisons) {
    armCounts.set(line.arm, (armCounts.get(line.arm) ?? 0) + 1);
  }
  const labelOf = (line: ComparisonLine): string =>
    (armCounts.get(line.arm) ?? 0) > 1
      ? `${line.arm} ${line.sessionId.slice(-4)}`
      : line.arm;
  const colourOf = (index: number): string =>
    COMPARISON_COLOURS[index % COMPARISON_COLOURS.length]!;

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex items-center gap-1 text-xs">
        <button
          type="button"
          aria-pressed={x === "t"}
          className={`rounded border px-1.5 py-0.5 ${
            x === "t"
              ? "border-ultrafast text-text"
              : "border-panel text-muted"
          }`}
          onClick={() => setX("t")}
        >
          vs seconds
        </button>
        <button
          type="button"
          aria-pressed={x === "sims"}
          className={`rounded border px-1.5 py-0.5 ${
            x === "sims"
              ? "border-ultrafast text-text"
              : "border-panel text-muted"
          }`}
          onClick={() => setX("sims")}
        >
          vs simulations
        </button>
      </div>

      {!hasData ? (
        <p className="text-xs text-muted">No feasible scheme yet</p>
      ) : (
        <div className="h-32 w-full text-xs">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart
              data={rows}
              margin={{ top: 20, right: 16, bottom: 20, left: 0 }}
            >
              <XAxis
                dataKey={x}
                type="number"
                domain={[0, "dataMax"]}
                allowDecimals={x === "t"}
                stroke="#8b949e"
                tick={{ fill: "#8b949e", fontSize: 10 }}
                tickFormatter={(value: number) =>
                  x === "t"
                    ? String(Number(value.toFixed(2)))
                    : String(Math.round(value))
                }
                label={{
                  value: chartXLabel(x),
                  position: "insideBottom",
                  offset: -10,
                  fill: "#8b949e",
                  fontSize: 10,
                }}
              />
              <YAxis
                stroke="#8b949e"
                tick={{ fill: "#8b949e", fontSize: 10 }}
                tickFormatter={(value: number) => value.toFixed(2)}
                width={44}
              />
              <Tooltip
                contentStyle={{
                  background: "#161b22",
                  border: "1px solid #30363d",
                  fontSize: 11,
                }}
                labelFormatter={(value) =>
                  x === "t" ? `${Number(value).toFixed(2)} s` : `${value} sims`
                }
                formatter={(value, name) => [
                  Number(value).toFixed(2),
                  String(name),
                ]}
              />
              {markers.map((marker) => (
                <ReferenceLine
                  key={marker.round}
                  x={marker[x]}
                  ifOverflow="extendDomain"
                  stroke="#8b949e"
                  strokeDasharray="3 3"
                  label={{
                    value: `R${marker.round}`,
                    fill: "#8b949e",
                    fontSize: 9,
                    position: "top",
                  }}
                />
              ))}
              {comparisons.map((line, index) => (
                <Line
                  key={line.sessionId}
                  type="stepAfter"
                  dataKey={comparisonKey(line.sessionId)}
                  name={labelOf(line)}
                  stroke={colourOf(index)}
                  strokeWidth={1.5}
                  strokeDasharray="4 3"
                  connectNulls={false}
                  dot={makeDot(
                    comparisonKey(line.sessionId),
                    colourOf(index),
                  )}
                  isAnimationActive={false}
                />
              ))}
              <Line
                type="stepAfter"
                dataKey={MAIN_KEY}
                name="Best score"
                stroke="#a371f7"
                strokeWidth={2}
                connectNulls={false}
                dot={makeDot(MAIN_KEY, "#a371f7")}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
      {hasData && comparisons.length > 0 && (
        <div className="flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-muted">
          <span className="flex items-center gap-1">
            <span className="inline-block h-0.5 w-4 bg-ultrafast" />
            Best score
          </span>
          {comparisons.map((line, index) => (
            <span
              key={line.sessionId}
              className="flex items-center gap-1"
              title={line.sessionId}
            >
              <span
                className="inline-block h-0 w-4 border-t-2 border-dashed"
                style={{ borderColor: colourOf(index) }}
              />
              {labelOf(line)}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
