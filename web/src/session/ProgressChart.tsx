import { useState } from "react";
import {
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { SessionView } from "../lib/reducer";
import { chartSeries, chartXLabel, roundMarkers, type ChartX } from "./chart";

export interface ProgressChartProps {
  view: SessionView;
}

/**
 * Best feasible score over time as a step line, with a vertical marker at
 * each completed round (WEB §4.3). Toggle between seconds and simulations.
 */
export function ProgressChart({ view }: ProgressChartProps) {
  const [x, setX] = useState<ChartX>("t");
  const markers = roundMarkers(view);
  const points = chartSeries(view.best, markers, x);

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

      {points.length === 0 ? (
        <p className="text-xs text-muted">No feasible run yet.</p>
      ) : (
        <div className="h-44 w-full text-xs">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart
              data={points}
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
                formatter={(value) => [Number(value).toFixed(2), "Best score"]}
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
              <Line
                type="stepAfter"
                dataKey="score"
                stroke="#a371f7"
                strokeWidth={2}
                dot={{ r: 2, fill: "#a371f7" }}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
